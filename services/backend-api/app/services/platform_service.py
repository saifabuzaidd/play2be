"""School identity and zero-trust access services for Play2Be v1.

This layer is additive to the legacy quest/telemetry tables. Access codes are
validated (including checksum) before any database lookup and persisted only as
keyed digests. Passwords/PINs use salted PBKDF2; opaque session tokens are stored
as SHA-256 digests. The service intentionally does not send student names into
telemetry.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services.code_service import (
    FailedAttemptLimiter,
    code_digest,
    generate_code,
    hash_device_fingerprint,
    hash_pin,
    require_valid_code,
    verify_pin,
)
from app.core.db import integrity_errors, table_columns
from app.services import config_store
from app.services.storage import ConflictError, Storage, _new_id

SCHOOL_TYPES = {"government", "private", "international"}

_PLATFORM_SCHEMA = """
CREATE TABLE IF NOT EXISTS schools (
 school_id TEXT PRIMARY KEY, name TEXT NOT NULL, governorate TEXT NOT NULL, city TEXT NOT NULL,
 school_type TEXT NOT NULL, plan TEXT NOT NULL DEFAULT 'FREE_TRIAL', status TEXT NOT NULL DEFAULT 'ACTIVE',
 subscription_expires_at REAL, bonus_ai_credits INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS principals (
 principal_id TEXT PRIMARY KEY, school_id TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
 login_name TEXT NOT NULL UNIQUE, password_salt TEXT NOT NULL, password_hash TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS platform_invites (
 invite_id TEXT PRIMARY KEY, school_id TEXT NOT NULL, kind TEXT NOT NULL, code_hash TEXT NOT NULL UNIQUE,
 active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, rotated_at REAL
);
CREATE TABLE IF NOT EXISTS platform_teachers (
 teacher_id TEXT PRIMARY KEY, school_id TEXT NOT NULL, display_name TEXT NOT NULL, login_name TEXT NOT NULL UNIQUE,
 password_salt TEXT NOT NULL, password_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
 created_at REAL NOT NULL, approved_at REAL
);
CREATE TABLE IF NOT EXISTS teacher_classrooms (
 teacher_id TEXT NOT NULL, classroom_id TEXT NOT NULL, PRIMARY KEY(teacher_id, classroom_id)
);
CREATE TABLE IF NOT EXISTS student_credentials (
 student_id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, pin_salt TEXT NOT NULL, pin_hash TEXT NOT NULL,
 device_hash TEXT, created_at REAL NOT NULL, access_enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS class_access_codes (
 classroom_id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS platform_guardians (
 guardian_id TEXT PRIMARY KEY, school_id TEXT NOT NULL, student_id TEXT NOT NULL, display_name TEXT NOT NULL,
 login_name TEXT NOT NULL UNIQUE, password_salt TEXT NOT NULL, password_hash TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL', created_at REAL NOT NULL, approved_at REAL
);
CREATE TABLE IF NOT EXISTS lab_sessions (
 lab_id TEXT PRIMARY KEY, classroom_id TEXT NOT NULL, teacher_id TEXT NOT NULL, pin_salt TEXT NOT NULL,
 pin_hash TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE'
);
CREATE TABLE IF NOT EXISTS lab_checkins (
 checkin_id TEXT PRIMARY KEY, lab_id TEXT NOT NULL, student_id TEXT NOT NULL, ticket_hash TEXT NOT NULL UNIQUE,
 status TEXT NOT NULL DEFAULT 'PENDING', created_at REAL NOT NULL, decided_at REAL,
 UNIQUE(lab_id, student_id)
);
CREATE TABLE IF NOT EXISTS platform_sessions (
 token_hash TEXT PRIMARY KEY, role TEXT NOT NULL, subject_id TEXT NOT NULL, school_id TEXT,
 expires_at REAL NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS school_ai_usage (
 school_id TEXT NOT NULL, month_key TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(school_id, month_key)
);
CREATE INDEX IF NOT EXISTS idx_platform_teachers_school ON platform_teachers(school_id, status);
CREATE INDEX IF NOT EXISTS idx_guardians_student ON platform_guardians(student_id, status);
CREATE INDEX IF NOT EXISTS idx_sessions_subject ON platform_sessions(subject_id, expires_at);
"""


def _password_hash(password: str, salt: bytes | None = None) -> tuple[str, str]:
    if len(password) < 10 or len(password) > 256:
        raise ValueError("password must be between 10 and 256 characters")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000, dklen=32)
    import base64
    return base64.b64encode(salt).decode("ascii"), base64.b64encode(digest).decode("ascii")


def _verify_password(password: str, salt_b64: str, digest_b64: str) -> bool:
    import base64
    try:
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(digest_b64, validate=True)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000, dklen=32)
    return hmac.compare_digest(actual, expected)


def ensure_bootstrap_secrets(env_path: Path) -> dict[str, str]:
    """Create strong one-time credentials/secrets in .env without logging their values."""
    names = ("SUPER_ADMIN_PASSWORD", "PLAY2BE_ACCESS_CODE_PEPPER", "PLAY2BE_DEVICE_SECRET")
    parsed: dict[str, str] = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            raw = line.strip()
            if not raw or raw.startswith("#") or "=" not in raw:
                continue
            key, value = raw.split("=", 1)
            if key in names and value.strip():
                parsed[key] = value.strip().strip('"').strip("'")
    additions: list[str] = []
    for name in names:
        existing = os.getenv(name, "").strip() or parsed.get(name, "")
        if not existing:
            existing = secrets.token_urlsafe(36 if name == "SUPER_ADMIN_PASSWORD" else 48)
            additions.append(f"{name}={existing}")
        parsed[name] = existing
        os.environ[name] = existing
    if additions:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        with env_path.open("a", encoding="utf-8", newline="\n") as stream:
            if env_path.stat().st_size:
                stream.write("\n")
            stream.write("\n".join(additions) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    return parsed


@dataclass(frozen=True)
class Session:
    role: str
    subject_id: str
    school_id: str | None


class PlatformService:
    def __init__(
        self,
        storage: Storage,
        *,
        code_pepper: str | bytes,
        device_secret: str | bytes,
        super_admin_password: str,
        limiter: FailedAttemptLimiter | None = None,
    ):
        self.storage = storage
        self.conn = storage._conn
        self.code_pepper = code_pepper
        self.device_secret = device_secret
        self.super_admin_password = super_admin_password
        self.limiter = limiter or FailedAttemptLimiter()
        self.conn.executescript(_PLATFORM_SCHEMA)
        self.conn.commit()
        self._add_legacy_columns()
        config_store.ensure_config(storage)

    def _add_legacy_columns(self) -> None:
        columns = table_columns(self.conn, self.storage.dialect, "classrooms")
        if "school_id" not in columns:
            self.conn.execute("ALTER TABLE classrooms ADD COLUMN school_id TEXT")
        self.conn.commit()

    def _insert(self, sql: str, values: tuple[Any, ...]) -> None:
        with self.storage._tx() as conn:
            conn.execute(sql, values)

    @staticmethod
    def _month_key() -> str:
        return time.strftime("%Y-%m", time.gmtime())

    def _issue_session(self, role: str, subject_id: str, school_id: str | None) -> str:
        token = secrets.token_urlsafe(36)
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        self._insert(
            "INSERT INTO platform_sessions(token_hash, role, subject_id, school_id, expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (token_hash, role, subject_id, school_id, time.time() + 8 * 3600, time.time()),
        )
        return token

    def resolve_session(self, token: str) -> Session | None:
        token_hash = hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()
        row = self.storage._one(
            "SELECT role, subject_id, school_id FROM platform_sessions WHERE token_hash = ? AND expires_at > ?",
            (token_hash, time.time()),
        )
        return Session(row["role"], row["subject_id"], row["school_id"]) if row else None

    def revoke_session(self, token: str) -> None:
        token_hash = hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()
        with self.storage._tx() as conn:
            conn.execute("DELETE FROM platform_sessions WHERE token_hash = ?", (token_hash,))

    def create_school(self, *, school_name: str, governorate: str, city: str, school_type: str,
                      principal_name: str, login_name: str, password: str) -> dict[str, Any]:
        if school_type not in SCHOOL_TYPES:
            raise ValueError("school_type must be government, private, or international")
        if not all(x.strip() for x in (school_name, governorate, city, principal_name, login_name)):
            raise ValueError("school, location, principal, and login fields are required")
        if self.storage._one("SELECT 1 FROM principals WHERE lower(login_name) = lower(?)", (login_name,)):
            raise ConflictError("login name is already registered")
        salt, digest = _password_hash(password)
        school_id, principal_id = _new_id("sch"), _new_id("prn")
        now = time.time()
        teacher_code, parent_code = generate_code("TCH"), generate_code("PAR")
        with self.storage._tx() as conn:
            conn.execute(
                "INSERT INTO schools(school_id,name,governorate,city,school_type,plan,status,created_at) VALUES(?,?,?,?,?,?,'ACTIVE',?)",
                (school_id, school_name.strip(), governorate.strip(), city.strip(), school_type, config_store.default_plan_id(), now),
            )
            conn.execute(
                "INSERT INTO principals(principal_id,school_id,display_name,login_name,password_salt,password_hash,created_at) VALUES(?,?,?,?,?,?,?)",
                (principal_id, school_id, principal_name.strip(), login_name.strip(), salt, digest, now),
            )
            for kind, code in (("TCH", teacher_code), ("PAR", parent_code)):
                conn.execute(
                    "INSERT INTO platform_invites(invite_id,school_id,kind,code_hash,created_at) VALUES(?,?,?,?,?)",
                    (_new_id("inv"), school_id, kind, code_digest(code, self.code_pepper), now),
                )
        return {
            "school": {"school_id": school_id, "name": school_name.strip(), "governorate": governorate.strip(),
                       "city": city.strip(), "school_type": school_type, "plan": config_store.default_plan_id()},
            "principal_id": principal_id,
            "teacher_invite_code": teacher_code,
            "parent_invite_code": parent_code,
        }

    def principal_login(self, login_name: str, password: str) -> dict[str, Any] | None:
        row = self.storage._one(
            "SELECT * FROM principals WHERE lower(login_name) = lower(?)", (login_name.strip(),)
        )
        if not row or not _verify_password(password, row["password_salt"], row["password_hash"]):
            return None
        school = self.storage._one("SELECT * FROM schools WHERE school_id = ?", (row["school_id"],))
        if not school or school["status"] != "ACTIVE" or (school["subscription_expires_at"] and school["subscription_expires_at"] <= time.time()):
            return None
        token = self._issue_session("principal", row["principal_id"], row["school_id"])
        return {"access_token": token, "token_type": "bearer", "expires_in": 28800, "school": self._public_school(school)}

    def teacher_register(self, code: str, display_name: str, login_name: str, password: str) -> dict[str, Any]:
        canonical = require_valid_code(code, "TCH")
        digest = code_digest(canonical, self.code_pepper)
        invite = self.storage._one(
            "SELECT school_id FROM platform_invites WHERE kind='TCH' AND code_hash=? AND active=1", (digest,)
        )
        if not invite:
            raise KeyError("invalid invite code")
        if self.storage._one("SELECT 1 FROM platform_teachers WHERE lower(login_name)=lower(?)", (login_name,)):
            raise ConflictError("login name is already registered")
        salt, password_hash = _password_hash(password)
        teacher_id = _new_id("t")
        self._insert(
            "INSERT INTO platform_teachers(teacher_id,school_id,display_name,login_name,password_salt,password_hash,created_at) VALUES(?,?,?,?,?,?,?)",
            (teacher_id, invite["school_id"], display_name.strip(), login_name.strip(), salt, password_hash, time.time()),
        )
        return {"teacher_id": teacher_id, "status": "PENDING_APPROVAL", "message": "بانتظار موافقة مدير المدرسة"}

    def teacher_login(self, login_name: str, password: str) -> dict[str, Any] | None:
        row = self.storage._one("SELECT * FROM platform_teachers WHERE lower(login_name)=lower(?)", (login_name.strip(),))
        if not row or row["status"] != "APPROVED" or not _verify_password(password, row["password_salt"], row["password_hash"]):
            return None
        school = self.storage._one("SELECT status FROM schools WHERE school_id=?", (row["school_id"],))
        if not school or school["status"] != "ACTIVE":
            return None
        school_full = self.storage._one("SELECT subscription_expires_at FROM schools WHERE school_id=?", (row["school_id"],))
        if school_full and school_full["subscription_expires_at"] and school_full["subscription_expires_at"] <= time.time():
            return None
        token = self._issue_session("teacher", row["teacher_id"], row["school_id"])
        return {"access_token": token, "token_type": "bearer", "expires_in": 28800, "teacher_id": row["teacher_id"]}

    def principal_pending_teachers(self, principal_id: str) -> list[dict[str, Any]]:
        p = self.storage._one("SELECT school_id FROM principals WHERE principal_id=?", (principal_id,))
        if not p:
            raise KeyError("principal")
        return self.storage._all(
            "SELECT teacher_id,display_name,login_name,status,created_at FROM platform_teachers WHERE school_id=? AND status='PENDING_APPROVAL' ORDER BY created_at",
            (p["school_id"],),
        )

    def approve_teacher(self, principal_id: str, teacher_id: str, classroom_ids: list[str]) -> dict[str, Any]:
        principal = self.storage._one("SELECT school_id FROM principals WHERE principal_id=?", (principal_id,))
        teacher = self.storage._one("SELECT * FROM platform_teachers WHERE teacher_id=?", (teacher_id,))
        if not principal or not teacher or principal["school_id"] != teacher["school_id"]:
            raise KeyError("teacher")
        if teacher["status"] != "PENDING_APPROVAL":
            raise ConflictError("teacher is not pending approval")
        if not classroom_ids:
            raise ValueError("teacher approval requires at least one classroom assignment")
        for classroom_id in classroom_ids:
            room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (classroom_id,))
            if not room or room["school_id"] != principal["school_id"]:
                raise ValueError("classroom is not in this school")
        school = self.storage._one("SELECT name FROM schools WHERE school_id=?", (principal["school_id"],))
        now = time.time()
        with self.storage._tx() as conn:
            conn.execute("UPDATE platform_teachers SET status='APPROVED',approved_at=? WHERE teacher_id=?", (now, teacher_id))
            conn.execute(
                "INSERT OR IGNORE INTO teachers(teacher_id,display_name,school_name,subject_id,avatar,created_at) VALUES(?,?,?,NULL,'avatars/teacher.jpg',?)",
                (teacher_id, teacher["display_name"], school["name"], now),
            )
            for index, classroom_id in enumerate(classroom_ids):
                conn.execute("INSERT OR IGNORE INTO teacher_classrooms(teacher_id,classroom_id) VALUES(?,?)", (teacher_id, classroom_id))
                conn.execute("UPDATE classrooms SET teacher_id=COALESCE(teacher_id,?) WHERE classroom_id=?", (teacher_id, classroom_id))
        return {"teacher_id": teacher_id, "status": "APPROVED", "classroom_ids": classroom_ids}

    def rotate_invite(self, principal_id: str, kind: str) -> str:
        kind = kind.upper()
        if kind not in {"TCH", "PAR"}:
            raise ValueError("invite kind must be TCH or PAR")
        principal = self.storage._one("SELECT school_id FROM principals WHERE principal_id=?", (principal_id,))
        if not principal:
            raise KeyError("principal")
        code = generate_code(kind)
        with self.storage._tx() as conn:
            conn.execute("UPDATE platform_invites SET active=0,rotated_at=? WHERE school_id=? AND kind=? AND active=1", (time.time(), principal["school_id"], kind))
            conn.execute("INSERT INTO platform_invites(invite_id,school_id,kind,code_hash,created_at) VALUES(?,?,?,?,?)", (_new_id("inv"), principal["school_id"], kind, code_digest(code, self.code_pepper), time.time()))
        return code

    def _school_for_actor(self, role: str, subject_id: str) -> str:
        if role == "principal":
            row = self.storage._one("SELECT school_id FROM principals WHERE principal_id=?", (subject_id,))
        elif role == "teacher":
            row = self.storage._one("SELECT school_id FROM platform_teachers WHERE teacher_id=? AND status='APPROVED'", (subject_id,))
        else:
            row = None
        if not row:
            raise PermissionError("approved school account required")
        school = self.storage._one("SELECT status,subscription_expires_at FROM schools WHERE school_id=?", (row["school_id"],))
        if not school or school["status"] != "ACTIVE" or (school["subscription_expires_at"] and school["subscription_expires_at"] <= time.time()):
            raise PermissionError("school is suspended or subscription has expired")
        return row["school_id"]

    def create_classroom(self, session: Session, *, name: str, grade_id: str, subject_id: str, section: str,
                         teacher_id: str | None = None) -> dict[str, Any]:
        school_id = self._school_for_actor(session.role, session.subject_id)
        school = self.storage._one("SELECT * FROM schools WHERE school_id=? AND status='ACTIVE'", (school_id,))
        if not school:
            raise PermissionError("school is not active")
        if not self.storage.get_grade(grade_id):
            raise ValueError("grade_id is not an active permitted grade level")
        if not self.storage.get_subject(subject_id):
            raise ValueError("unknown subject_id")
        if session.role == "teacher":
            teacher_id = session.subject_id
        elif teacher_id:
            candidate = self.storage._one("SELECT school_id,status FROM platform_teachers WHERE teacher_id=?", (teacher_id,))
            if not candidate or candidate["school_id"] != school_id or candidate["status"] != "APPROVED":
                raise ValueError("teacher must be approved in this school")
        policy = config_store.plan_for_school(self.storage, school)
        class_code = generate_code("CLS")
        # Quota check and insert share one transaction/lock so concurrent requests cannot overshoot the plan.
        with self.storage._tx() as conn:
            count = conn.execute("SELECT COUNT(*) AS n FROM classrooms WHERE school_id=?", (school_id,)).fetchone()["n"]
            if count >= policy["max_classrooms"]:
                raise ConflictError("classroom quota reached for current plan")
            room = self.storage.save_classroom(None, {"name": name, "grade_id": grade_id, "subject_id": subject_id, "section": section, "teacher_id": teacher_id})
            conn.execute("UPDATE classrooms SET school_id=? WHERE classroom_id=?", (school_id, room["classroom_id"]))
            conn.execute("INSERT INTO class_access_codes(classroom_id,code_hash,created_at) VALUES(?,?,?)", (room["classroom_id"], code_digest(class_code, self.code_pepper), time.time()))
            if teacher_id:
                conn.execute("INSERT OR IGNORE INTO teacher_classrooms(teacher_id,classroom_id) VALUES(?,?)", (teacher_id, room["classroom_id"]))
        return {"classroom": self.storage.get_classroom(room["classroom_id"]), "class_code": class_code}

    def _teacher_can_access_class(self, teacher_id: str, classroom_id: str) -> bool:
        return bool(self.storage._one("SELECT 1 FROM teacher_classrooms WHERE teacher_id=? AND classroom_id=?", (teacher_id, classroom_id)))

    def issue_student_credentials(self, session: Session, classroom_id: str, display_name: str, avatar: str | None = None) -> dict[str, Any]:
        school_id = self._school_for_actor(session.role, session.subject_id)
        room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (classroom_id,))
        if not room or room["school_id"] != school_id:
            raise KeyError("classroom")
        if session.role == "teacher" and not self._teacher_can_access_class(session.subject_id, classroom_id):
            raise PermissionError("teacher is not assigned to this classroom")
        school = self.storage._one("SELECT * FROM schools WHERE school_id=?", (school_id,))
        policy = config_store.plan_for_school(self.storage, school)
        with self.storage._tx() as conn:
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM students s JOIN classrooms c ON c.classroom_id=s.classroom_id WHERE c.school_id=?", (school_id,)
            ).fetchone()["n"]
            if total >= policy["max_students"]:
                raise ConflictError("student quota reached for current plan")
            student = self.storage.add_student(display_name, classroom_id=classroom_id, avatar=avatar)
        access_code, pin = generate_code("P2B"), f"{secrets.randbelow(10_000):04d}"
        salt, pin_hash_value = hash_pin(pin)
        self._insert(
            "INSERT INTO student_credentials(student_id,code_hash,pin_salt,pin_hash,created_at) VALUES(?,?,?,?,?)",
            (student["student_id"], code_digest(access_code, self.code_pepper), salt, pin_hash_value, time.time()),
        )
        return {"student": {k: student.get(k) for k in ("student_id", "display_name", "avatar", "seat")}, "access_code": access_code, "pin": pin}

    def reset_student_credentials(self, session: Session, student_id: str) -> dict[str, Any]:
        school_id = self._school_for_actor(session.role, session.subject_id)
        student = self.storage._one("SELECT * FROM students WHERE student_id=?", (student_id,))
        if not student or not student.get("classroom_id"):
            raise KeyError("student")
        room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (student["classroom_id"],))
        if not room or room["school_id"] != school_id:
            raise PermissionError("student is outside this school")
        if session.role == "teacher" and not self._teacher_can_access_class(session.subject_id, student["classroom_id"]):
            raise PermissionError("teacher is not assigned to this classroom")
        access_code, pin = generate_code("P2B"), f"{secrets.randbelow(10_000):04d}"
        salt, pin_hash_value = hash_pin(pin)
        existing = self.storage._one("SELECT student_id FROM student_credentials WHERE student_id=?", (student_id,))
        with self.storage._tx() as conn:
            if existing:
                conn.execute(
                    "UPDATE student_credentials SET code_hash=?,pin_salt=?,pin_hash=?,access_enabled=1,created_at=? WHERE student_id=?",
                    (code_digest(access_code, self.code_pepper), salt, pin_hash_value, time.time(), student_id),
                )
            else:
                conn.execute(
                    "INSERT INTO student_credentials(student_id,code_hash,pin_salt,pin_hash,created_at) VALUES(?,?,?,?,?)",
                    (student_id, code_digest(access_code, self.code_pepper), salt, pin_hash_value, time.time()),
                )
        return {"student": {k: student.get(k) for k in ("student_id", "display_name", "avatar", "seat")}, "access_code": access_code, "pin": pin}

    def reset_student_device(self, session: Session, student_id: str) -> None:
        school_id = self._school_for_actor(session.role, session.subject_id)
        student = self.storage._one("SELECT classroom_id FROM students WHERE student_id=?", (student_id,))
        if not student or not student["classroom_id"]:
            raise KeyError("student")
        room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (student["classroom_id"],))
        if not room or room["school_id"] != school_id:
            raise PermissionError("student is outside this school")
        if session.role == "teacher" and not self._teacher_can_access_class(session.subject_id, student["classroom_id"]):
            raise PermissionError("teacher is not assigned to this classroom")
        with self.storage._tx() as conn:
            conn.execute("UPDATE student_credentials SET device_hash=NULL WHERE student_id=?", (student_id,))

    def start_lab_session(self, session: Session, classroom_id: str) -> dict[str, Any]:
        school_id = self._school_for_actor(session.role, session.subject_id)
        room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (classroom_id,))
        if not room or room["school_id"] != school_id:
            raise KeyError("classroom")
        if session.role == "teacher" and not self._teacher_can_access_class(session.subject_id, classroom_id):
            raise PermissionError("teacher is not assigned to this classroom")
        pin = f"{secrets.randbelow(1_000_000):06d}"
        salt, digest = self._hash_lab_pin(pin)
        lab_id, now = _new_id("lab"), time.time()
        school = self.storage._one("SELECT * FROM schools WHERE school_id=?", (school_id,))
        policy = config_store.plan_for_school(self.storage, school)
        with self.storage._tx() as conn:
            running = conn.execute(
                "SELECT COUNT(*) AS n FROM lab_sessions l JOIN classrooms c ON c.classroom_id=l.classroom_id "
                "WHERE c.school_id=? AND l.status='ACTIVE' AND l.expires_at>?", (school_id, now)
            ).fetchone()["n"]
            if running >= policy["max_concurrent_labs"]:
                raise ConflictError("concurrent lab limit reached for current plan")
            conn.execute("INSERT INTO lab_sessions(lab_id,classroom_id,teacher_id,pin_salt,pin_hash,created_at,expires_at) VALUES(?,?,?,?,?,?,?)",
                         (lab_id, classroom_id, session.subject_id, salt, digest, now, now + 45 * 60))
        return {"lab_id": lab_id, "pin": pin, "expires_at": now + 45 * 60}

    @staticmethod
    def _hash_lab_pin(pin: str) -> tuple[str, str]:
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode("ascii"), salt, 310_000, dklen=32)
        import base64
        return base64.b64encode(salt).decode("ascii"), base64.b64encode(digest).decode("ascii")

    @staticmethod
    def _verify_lab_pin(pin: str, salt: str, digest: str) -> bool:
        import base64
        try:
            salt_raw = base64.b64decode(salt, validate=True)
            expected = base64.b64decode(digest, validate=True)
        except (ValueError, TypeError):
            return False
        actual = hashlib.pbkdf2_hmac("sha256", pin.encode("ascii"), salt_raw, 310_000, dklen=32)
        return hmac.compare_digest(actual, expected)

    def student_login(self, access_code: str, pin: str, device_fingerprint: str, lab_pin: str | None = None) -> dict[str, Any]:
        # Check code shape/checksum before any storage lookup.
        canonical = require_valid_code(access_code, "P2B")
        device_hash = hash_device_fingerprint(device_fingerprint, self.device_secret)
        if lab_pin is not None and (len(lab_pin) != 6 or not lab_pin.isdigit()):
            raise ValueError("lab PIN must be six digits")
        credential = self.storage._one(
            "SELECT * FROM student_credentials WHERE code_hash=? AND access_enabled=1",
            (code_digest(canonical, self.code_pepper),),
        )
        if not credential or not verify_pin(pin, credential["pin_salt"], credential["pin_hash"]):
            raise KeyError("credentials")
        student = self.storage.resolve_student(credential["student_id"])
        if not student or not student.get("classroom_id"):
            raise KeyError("credentials")
        room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (student["classroom_id"],))
        school_id = room["school_id"] if room else None
        school = self.storage._one("SELECT status,subscription_expires_at FROM schools WHERE school_id=?", (school_id,)) if school_id else None
        if not school or school["status"] != "ACTIVE" or (school["subscription_expires_at"] and school["subscription_expires_at"] <= time.time()):
            raise PermissionError("school is suspended or subscription has expired")
        if lab_pin is not None:
            labs = self.storage._all(
                "SELECT * FROM lab_sessions WHERE classroom_id=? AND status='ACTIVE' AND expires_at>? ORDER BY created_at DESC",
                (student["classroom_id"], time.time()),
            )
            lab = next((row for row in labs if self._verify_lab_pin(lab_pin, row["pin_salt"], row["pin_hash"])), None)
            if lab is None:
                raise KeyError("lab session")
            ticket = secrets.token_urlsafe(32)
            try:
                self._insert(
                    "INSERT INTO lab_checkins(checkin_id,lab_id,student_id,ticket_hash,created_at) VALUES(?,?,?,?,?)",
                    (_new_id("chk"), lab["lab_id"], student["student_id"], hashlib.sha256(ticket.encode("ascii")).hexdigest(), time.time()),
                )
            except integrity_errors() as exc:
                raise ConflictError("student already checked in to this lab") from exc
            return {"status": "PENDING_APPROVAL", "ticket": ticket, "message": "بانتظار موافقة المعلم"}
        if credential["device_hash"] and not hmac.compare_digest(credential["device_hash"], device_hash):
            raise PermissionError("device_locked")
        if not credential["device_hash"]:
            with self.storage._tx() as conn:
                conn.execute("UPDATE student_credentials SET device_hash=? WHERE student_id=? AND device_hash IS NULL", (device_hash, student["student_id"]))
            latest = self.storage._one("SELECT device_hash FROM student_credentials WHERE student_id=?", (student["student_id"],))
            if not latest or not hmac.compare_digest(latest["device_hash"], device_hash):
                raise PermissionError("device_locked")
        claimed = self.storage.claim_seat(student["student_id"])
        token = self._issue_session("student", student["student_id"], school_id)
        return {"status": "AUTHENTICATED", "access_token": token, "token_type": "bearer", "expires_in": 28800,
                "student_uuid": claimed["student_uuid"], "student": {k: claimed.get(k) for k in ("student_id", "display_name", "avatar", "seat", "classroom_id")},
                "entitlements": self.entitlements(school_id)}

    def pending_lab_checkins(self, session: Session, lab_id: str) -> list[dict[str, Any]]:
        if session.role not in {"teacher", "principal"}:
            raise PermissionError("teacher or principal session required")
        lab = self.storage._one("SELECT * FROM lab_sessions WHERE lab_id=?", (lab_id,))
        if not lab:
            raise KeyError("lab session")
        school_id = self._school_for_actor(session.role, session.subject_id)
        room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (lab["classroom_id"],))
        if not room or room["school_id"] != school_id:
            raise PermissionError("lab session is outside this school")
        if session.role == "teacher" and lab["teacher_id"] != session.subject_id:
            raise PermissionError("teacher did not create this lab session")
        return self.storage._all(
            "SELECT c.checkin_id,c.student_id,s.display_name,c.status,c.created_at FROM lab_checkins c JOIN students s ON s.student_id=c.student_id WHERE c.lab_id=? AND c.status='PENDING' ORDER BY c.created_at",
            (lab_id,),
        )

    def decide_lab_checkin(self, session: Session, lab_id: str, checkin_id: str, approve: bool) -> dict[str, Any]:
        pending = {row["checkin_id"]: row for row in self.pending_lab_checkins(session, lab_id)}
        if checkin_id not in pending:
            raise KeyError("pending check-in")
        status = "APPROVED" if approve else "REJECTED"
        with self.storage._tx() as conn:
            conn.execute("UPDATE lab_checkins SET status=?,decided_at=? WHERE checkin_id=? AND status='PENDING'", (status, time.time(), checkin_id))
        return {"checkin_id": checkin_id, "status": status}

    def poll_lab_checkin(self, ticket: str) -> dict[str, Any]:
        if len(ticket) < 32:
            raise ValueError("invalid check-in ticket")
        ticket_hash = hashlib.sha256(ticket.encode("ascii", "ignore")).hexdigest()
        row = self.storage._one(
            "SELECT c.*,l.classroom_id,l.expires_at AS lab_expires FROM lab_checkins c JOIN lab_sessions l ON l.lab_id=c.lab_id WHERE c.ticket_hash=?",
            (ticket_hash,),
        )
        if not row:
            raise KeyError("check-in")
        if row["status"] == "PENDING":
            return {"status": "PENDING_APPROVAL"}
        if row["status"] == "REJECTED":
            return {"status": "REJECTED"}
        if row["status"] != "APPROVED" or row["lab_expires"] <= time.time():
            raise ConflictError("lab session is no longer active")
        with self.storage._tx() as conn:
            changed = conn.execute("UPDATE lab_checkins SET status='USED' WHERE checkin_id=? AND status='APPROVED'", (row["checkin_id"],)).rowcount
        if not changed:
            raise ConflictError("check-in ticket has already been used")
        student = self.storage.resolve_student(row["student_id"])
        claimed = self.storage.claim_seat(row["student_id"])
        room = self.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (row["classroom_id"],))
        token = self._issue_session("student_lab", row["student_id"], room["school_id"] if room else None)
        return {"status": "AUTHENTICATED", "access_token": token, "token_type": "bearer", "expires_in": 28800,
                "student_uuid": claimed["student_uuid"], "student": {k: student.get(k) for k in ("student_id", "display_name", "avatar", "seat", "classroom_id")},
                "entitlements": self.entitlements(room["school_id"] if room else "")}

    def parent_register(self, parent_code: str, class_code: str, student_code: str, *, display_name: str,
                        login_name: str, password: str) -> dict[str, Any]:
        # Validate every public token's prefix and checksum before any database lookup.
        parent_code = require_valid_code(parent_code, "PAR")
        class_code = require_valid_code(class_code, "CLS")
        student_code = require_valid_code(student_code, "P2B")
        invite = self.storage._one("SELECT school_id FROM platform_invites WHERE kind='PAR' AND active=1 AND code_hash=?", (code_digest(parent_code, self.code_pepper),))
        class_row = self.storage._one("SELECT c.classroom_id,c.school_id FROM class_access_codes a JOIN classrooms c ON c.classroom_id=a.classroom_id WHERE a.active=1 AND a.code_hash=?", (code_digest(class_code, self.code_pepper),))
        credential = self.storage._one("SELECT student_id FROM student_credentials WHERE access_enabled=1 AND code_hash=?", (code_digest(student_code, self.code_pepper),))
        if not invite or not class_row or not credential or class_row["school_id"] != invite["school_id"]:
            raise KeyError("codes")
        school = self.storage._one("SELECT status,subscription_expires_at FROM schools WHERE school_id=?", (invite["school_id"],))
        if not school or school["status"] != "ACTIVE" or (school["subscription_expires_at"] and school["subscription_expires_at"] <= time.time()):
            raise PermissionError("school is suspended or subscription has expired")
        student = self.storage._one("SELECT classroom_id FROM students WHERE student_id=?", (credential["student_id"],))
        if not student or student["classroom_id"] != class_row["classroom_id"]:
            raise KeyError("codes")
        if self.storage._one("SELECT 1 FROM platform_guardians WHERE lower(login_name)=lower(?)", (login_name,)):
            raise ConflictError("login name is already registered")
        salt, digest = _password_hash(password)
        guardian_id = _new_id("grd")
        self._insert(
            "INSERT INTO platform_guardians(guardian_id,school_id,student_id,display_name,login_name,password_salt,password_hash,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (guardian_id, invite["school_id"], credential["student_id"], display_name.strip(), login_name.strip(), salt, digest, time.time()),
        )
        return {"guardian_id": guardian_id, "status": "PENDING_APPROVAL", "message": "بانتظار موافقة مدير المدرسة"}

    def pending_guardians(self, principal_id: str) -> list[dict[str, Any]]:
        principal = self.storage._one("SELECT school_id FROM principals WHERE principal_id=?", (principal_id,))
        if not principal:
            raise KeyError("principal")
        return self.storage._all(
            "SELECT g.guardian_id,g.display_name,g.login_name,g.student_id,s.display_name AS student_name,g.status,g.created_at FROM platform_guardians g JOIN students s ON s.student_id=g.student_id WHERE g.school_id=? AND g.status='PENDING_APPROVAL' ORDER BY g.created_at",
            (principal["school_id"],),
        )

    def decide_guardian(self, principal_id: str, guardian_id: str, approve: bool) -> dict[str, Any]:
        principal = self.storage._one("SELECT school_id FROM principals WHERE principal_id=?", (principal_id,))
        guardian = self.storage._one("SELECT * FROM platform_guardians WHERE guardian_id=?", (guardian_id,))
        if not principal or not guardian or principal["school_id"] != guardian["school_id"]:
            raise KeyError("guardian")
        if guardian["status"] != "PENDING_APPROVAL":
            raise ConflictError("guardian request is not pending")
        if approve:
            count = self.storage._one("SELECT COUNT(*) AS n FROM platform_guardians WHERE student_id=? AND status='APPROVED'", (guardian["student_id"],))["n"]
            if count >= 2:
                raise ConflictError("a student may have at most two approved guardians")
        status = "APPROVED" if approve else "REJECTED"
        with self.storage._tx() as conn:
            conn.execute("UPDATE platform_guardians SET status=?,approved_at=? WHERE guardian_id=?", (status, time.time() if approve else None, guardian_id))
        return {"guardian_id": guardian_id, "status": status}

    def guardian_login(self, login_name: str, password: str) -> dict[str, Any] | None:
        row = self.storage._one("SELECT * FROM platform_guardians WHERE lower(login_name)=lower(?)", (login_name.strip(),))
        if not row or row["status"] != "APPROVED" or not _verify_password(password, row["password_salt"], row["password_hash"]):
            return None
        school = self.storage._one("SELECT status,subscription_expires_at FROM schools WHERE school_id=?", (row["school_id"],))
        if not school or school["status"] != "ACTIVE" or (school["subscription_expires_at"] and school["subscription_expires_at"] <= time.time()):
            return None
        token = self._issue_session("guardian", row["guardian_id"], row["school_id"])
        return {"access_token": token, "token_type": "bearer", "expires_in": 28800, "guardian_id": row["guardian_id"]}

    def entitlements(self, school_id: str) -> dict[str, Any]:
        school = self.storage._one("SELECT * FROM schools WHERE school_id=?", (school_id,))
        if not school:
            raise KeyError("school")
        policy = config_store.plan_for_school(self.storage, school)
        used = self.storage._one("SELECT used FROM school_ai_usage WHERE school_id=? AND month_key=?", (school_id, self._month_key()))
        is_expired = bool(school["subscription_expires_at"] and school["subscription_expires_at"] <= time.time())
        status = "SUSPENDED" if school["status"] != "ACTIVE" or is_expired else "ACTIVE"
        return {"plan": policy["plan_id"], "plan_name_ar": policy["name_ar"], "status": status, "expired": is_expired,
                "worlds": config_store.active_world_keys(self.storage),
                "max_classes": policy["max_classrooms"], "max_classrooms": policy["max_classrooms"],
                "max_students": policy["max_students"], "max_concurrent_labs": policy["max_concurrent_labs"],
                "custom_audio_enabled": policy["custom_audio_enabled"],
                "monthly_ai_limit": policy["monthly_ai_quests"] + school["bonus_ai_credits"],
                "monthly_ai_used": used["used"] if used else 0,
                "usage": self.usage(school_id),
                "subscription_expires_at": school["subscription_expires_at"]}

    def usage(self, school_id: str) -> dict[str, int]:
        classes = self.storage._one("SELECT COUNT(*) AS n FROM classrooms WHERE school_id=?", (school_id,))["n"]
        students = self.storage._one(
            "SELECT COUNT(*) AS n FROM students s JOIN classrooms c ON c.classroom_id=s.classroom_id WHERE c.school_id=?", (school_id,))["n"]
        labs = self.storage._one(
            "SELECT COUNT(*) AS n FROM lab_sessions l JOIN classrooms c ON c.classroom_id=l.classroom_id "
            "WHERE c.school_id=? AND l.status='ACTIVE' AND l.expires_at>?", (school_id, time.time()))["n"]
        return {"classrooms": classes, "students": students, "active_labs": labs}

    def consume_ai_credit(self, school_id: str) -> dict[str, Any]:
        """Atomically reserve one AI quest for the month (check + increment in one transaction)."""
        month = self._month_key()
        with self.storage._tx() as conn:
            school = conn.execute("SELECT * FROM schools WHERE school_id=?", (school_id,)).fetchone()
            if not school:
                raise KeyError("school")
            if school["status"] != "ACTIVE" or (school["subscription_expires_at"] and school["subscription_expires_at"] <= time.time()):
                raise PermissionError("school is suspended or subscription has expired")
            policy = config_store.plan_for_school(self.storage, dict(school))
            limit = policy["monthly_ai_quests"] + school["bonus_ai_credits"]
            row = conn.execute("SELECT used FROM school_ai_usage WHERE school_id=? AND month_key=?", (school_id, month)).fetchone()
            if (row["used"] if row else 0) >= limit:
                raise ConflictError("monthly AI generation quota reached")
            conn.execute(
                "INSERT INTO school_ai_usage(school_id,month_key,used) VALUES(?,?,1) ON CONFLICT(school_id,month_key) DO UPDATE SET used=used+1",
                (school_id, month),
            )
        return self.entitlements(school_id)

    def release_ai_credit(self, school_id: str) -> None:
        """Give back a reserved credit when generation failed before producing a quest."""
        with self.storage._tx() as conn:
            conn.execute("UPDATE school_ai_usage SET used=used-1 WHERE school_id=? AND month_key=? AND used>0", (school_id, self._month_key()))

    def _public_school(self, row: dict[str, Any]) -> dict[str, Any]:
        return {key: row.get(key) for key in ("school_id", "name", "governorate", "city", "school_type", "plan", "status", "subscription_expires_at")}

    def super_admin_login(self, password: str) -> dict[str, Any] | None:
        if not hmac.compare_digest(password, self.super_admin_password):
            return None
        token = self._issue_session("super_admin", "global", None)
        return {"access_token": token, "token_type": "bearer", "expires_in": 28800}

    def admin_overview(self) -> dict[str, Any]:
        schools = self.storage._one("SELECT COUNT(*) AS n FROM schools")["n"]
        active = self.storage._one("SELECT COUNT(*) AS n FROM schools WHERE status='ACTIVE'")["n"]
        teachers = self.storage._one("SELECT COUNT(*) AS n FROM platform_teachers WHERE status='APPROVED'")["n"]
        students = self.storage._one("SELECT COUNT(*) AS n FROM student_credentials")["n"]
        pending = self.storage._one("SELECT COUNT(*) AS n FROM platform_teachers WHERE status='PENDING_APPROVAL'")["n"]
        return {"schools": schools, "active_schools": active, "approved_teachers": teachers, "students": students, "pending_teachers": pending}

    def admin_schools(self, query: str | None = None, plan: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM schools WHERE 1=1"
        args: list[Any] = []
        if query:
            sql += " AND (name LIKE ? OR governorate LIKE ? OR city LIKE ?)"
            args.extend([f"%{query}%"] * 3)
        if plan:
            sql += " AND plan=?"
            args.append(plan.upper())
        rows = self.storage._all(sql + " ORDER BY created_at DESC", tuple(args))
        out = []
        for row in rows:
            usage = self.storage._one("SELECT used FROM school_ai_usage WHERE school_id=? AND month_key=?", (row["school_id"], self._month_key()))
            out.append({**self._public_school(row), "bonus_ai_credits": row["bonus_ai_credits"], "ai_credits_used": usage["used"] if usage else 0,
                        "plan_limits": config_store.plan_for_school(self.storage, row), "usage": self.usage(row["school_id"])})
        return out

    def admin_update_school(self, school_id: str, *, plan: str | None = None, expires_at: float | None = None,
                            clear_expiry: bool = False, bonus_ai_credits: int | None = None,
                            status: str | None = None) -> dict[str, Any]:
        if plan is not None and config_store.get_plan(self.storage, plan) is None:
            raise ValueError("unknown subscription plan")
        if status is not None and status.upper() not in {"ACTIVE", "SUSPENDED"}:
            raise ValueError("status must be ACTIVE or SUSPENDED")
        if bonus_ai_credits is not None and not 0 <= bonus_ai_credits <= 100_000:
            raise ValueError("bonus_ai_credits is out of range")
        current = self.storage._one("SELECT * FROM schools WHERE school_id=?", (school_id,))
        if not current:
            raise KeyError("school")
        values = (plan.upper() if plan else current["plan"], status.upper() if status else current["status"],
                  None if clear_expiry else (expires_at if expires_at is not None else current["subscription_expires_at"]),
                  bonus_ai_credits if bonus_ai_credits is not None else current["bonus_ai_credits"], school_id)
        with self.storage._tx() as conn:
            conn.execute("UPDATE schools SET plan=?,status=?,subscription_expires_at=?,bonus_ai_credits=? WHERE school_id=?", values)
        return self._public_school(self.storage._one("SELECT * FROM schools WHERE school_id=?", (school_id,)))

    def _public_school(self, row: dict[str, Any]) -> dict[str, Any]:
        return {key: row.get(key) for key in ("school_id", "name", "governorate", "city", "school_type", "plan", "status", "subscription_expires_at")}
