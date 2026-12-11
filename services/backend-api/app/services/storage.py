"""SQLite persistence for the school, quests, assignments, telemetry and the (anonymous) roster.

Only anonymous ``student_uuid`` values come from the game. Display names live in the
teacher-side roster; the game receives a server-issued opaque uuid when a student claims a
seat with the classroom join code (COPPA-friendly V1 boundary, no accounts on the device).

Schema evolution is additive: ``_migrate`` adds missing columns to databases created by
earlier versions, so an existing ``play2be.db`` keeps all of its quests and telemetry.
"""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.core.config import get_settings
from app.core.db import ConnectionFactory, get_connection_factory, parse_database_url, table_columns

_SCHEMA = """
CREATE TABLE IF NOT EXISTS quests (
    quest_id     TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    category     TEXT,
    landmark_id  TEXT,
    status       TEXT NOT NULL DEFAULT 'draft',
    source       TEXT NOT NULL DEFAULT 'import',
    lesson_text  TEXT,
    student_id   TEXT,
    document     TEXT NOT NULL,
    report       TEXT,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS active_quest (
    slot         INTEGER PRIMARY KEY CHECK (slot = 1),
    quest_id     TEXT NOT NULL,
    version      INTEGER NOT NULL,
    activated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS telemetry (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    student_uuid TEXT NOT NULL,
    quest_id     TEXT,
    event_type   TEXT NOT NULL,
    payload      TEXT,
    client_ts    REAL,
    received_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_telemetry_student ON telemetry(student_uuid);
CREATE TABLE IF NOT EXISTS students (
    student_id   TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    avatar       TEXT,
    student_uuid TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS grades (
    grade_id     TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    code         TEXT NOT NULL,
    sort_order   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS grade_levels (
    grade_id     TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    code         TEXT NOT NULL UNIQUE,
    stage        TEXT NOT NULL CHECK (stage IN ('PRIMARY', 'PREPARATORY')),
    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS subjects (
    subject_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    code         TEXT NOT NULL,
    color        TEXT
);
CREATE TABLE IF NOT EXISTS teachers (
    teacher_id   TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    school_name  TEXT,
    subject_id   TEXT,
    avatar       TEXT,
    created_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS classrooms (
    classroom_id TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    grade_id     TEXT NOT NULL,
    subject_id   TEXT NOT NULL,
    section      TEXT NOT NULL DEFAULT 'A',
    teacher_id   TEXT,
    join_code    TEXT NOT NULL UNIQUE,
    created_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    quest_id      TEXT NOT NULL,
    classroom_id  TEXT,
    student_id    TEXT,
    assigned_at   REAL NOT NULL,
    reason        TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_assignment_target
    ON assignments(quest_id, IFNULL(classroom_id, ''), IFNULL(student_id, ''));
"""

# Additive migrations for databases created before the school model existed.
_MIGRATIONS: dict[str, dict[str, str]] = {
    "students": {"classroom_id": "TEXT", "seat": "INTEGER", "created_at": "REAL"},
    "quests": {"subject_id": "TEXT", "grade_id": "TEXT", "difficulty": "TEXT", "teacher_id": "TEXT", "school_id": "TEXT"},
}

DEFAULT_GRADES = (
    ("g4", "الصف الرابع الابتدائي", "4", "PRIMARY", 4),
    ("g5", "الصف الخامس الابتدائي", "5", "PRIMARY", 5),
    ("g6", "الصف السادس الابتدائي", "6", "PRIMARY", 6),
    ("g7", "الصف الأول الإعدادي", "7", "PREPARATORY", 7),
)

DEFAULT_SUBJECTS = (
    ("sci", "علوم", "SCI", "#2a9d8f"),
    ("math", "رياضيات", "MATH", "#e9c46a"),
    ("soc", "دراسات اجتماعية", "SOC", "#f4a261"),
    ("ict", "تكنولوجيا المعلومات", "ICT", "#457b9d"),
)

AVATARS = ("avatars/boy1.png", "avatars/boy2.png", "avatars/boy3.png", "avatars/girl1.png", "avatars/girl2.png")
QUEST_STATUSES = ("draft", "approved")
_CODE_RE = re.compile(r"[^A-Z0-9]+")


class ConflictError(ValueError):
    """Raised when a delete/update would break referential integrity (mapped to HTTP 409)."""


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


def new_student_uuid() -> str:
    """Opaque anonymous identifier handed to the game when a seat is claimed."""
    return f"p2b_{secrets.token_hex(10)}"


class Storage:
    def __init__(self, db_path: Path | None = None, factory: ConnectionFactory | None = None):
        """``db_path`` pins a SQLite file (tests, tools); otherwise ``DATABASE_URL`` selects the dialect."""
        if factory is None:
            if db_path is not None:
                factory = ConnectionFactory(parse_database_url(f"sqlite:///{db_path}", default_sqlite_path=db_path))
            else:
                factory = get_connection_factory(default_sqlite_path=get_settings().db_path)
        self.factory = factory
        self.dialect = factory.dialect
        self.db_path = factory.config.sqlite_path if factory.dialect == "sqlite" else Path(factory.config.redacted_url)
        self._lock = threading.RLock()
        self._conn = factory()
        self._conn.executescript(_SCHEMA)
        self._migrate()
        self._seed()
        self._conn.commit()

    # ---- bootstrap --------------------------------------------------------------------------------
    def _columns(self, table: str) -> set[str]:
        return table_columns(self._conn, self.dialect, table)

    def _migrate(self) -> None:
        for table, columns in _MIGRATIONS.items():
            present = self._columns(table)
            for column, kind in columns.items():
                if column not in present:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")

    def _count(self, table: str) -> int:
        return int(self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    def _seed(self) -> None:
        if self._count("grade_levels") == 0:
            self._conn.executemany(
                "INSERT INTO grade_levels(grade_id, name, code, stage, is_active, sort_order) VALUES (?, ?, ?, ?, 1, ?)",
                DEFAULT_GRADES,
            )
        if self._count("grades") == 0:
            self._conn.executemany(
                "INSERT INTO grades(grade_id, name, code, sort_order) VALUES (?, ?, ?, ?)",
                [(grade_id, name, code, sort_order) for grade_id, name, code, _stage, sort_order in DEFAULT_GRADES],
            )
        for legacy in self._conn.execute("SELECT grade_id, name, code, sort_order FROM grades").fetchall():
            stage = "PRIMARY" if str(legacy["code"]) in {"1", "2", "3", "4", "5", "6"} else "PREPARATORY"
            self._conn.execute(
                "INSERT OR IGNORE INTO grade_levels(grade_id, name, code, stage, is_active, sort_order) VALUES (?, ?, ?, ?, 0, ?)",
                (legacy["grade_id"], legacy["name"], legacy["code"], stage, legacy["sort_order"]),
            )
        if self._count("subjects") == 0:
            self._conn.executemany("INSERT INTO subjects(subject_id, name, code, color) VALUES (?, ?, ?, ?)", DEFAULT_SUBJECTS)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def _all(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    # ---- grades / subjects ----------------------------------------------------------------------
    def grades(self) -> list[dict[str, Any]]:
        return self._all(
            "SELECT grade_id, name, code, sort_order FROM grade_levels WHERE is_active = 1 ORDER BY sort_order, grade_id"
        )

    def get_grade(self, grade_id: str) -> dict[str, Any] | None:
        return self._one(
            "SELECT grade_id, name, code, sort_order FROM grade_levels WHERE grade_id = ? AND is_active = 1",
            (grade_id,),
        )

    def grade_catalog(self) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM grade_levels ORDER BY sort_order, grade_id")

    def register_grade_level(self, grade_id: str, name: str, code: str, stage: str, sort_order: int, is_active: bool = False) -> dict[str, Any]:
        stage = stage.upper()
        if stage not in {"PRIMARY", "PREPARATORY"}:
            raise ValueError("stage must be PRIMARY or PREPARATORY")
        if not grade_id.strip() or not name.strip() or not code.strip():
            raise ValueError("grade_id, name and code are required")
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO grade_levels(grade_id,name,code,stage,is_active,sort_order) VALUES(?,?,?,?,?,?)",
                (grade_id.strip(), name.strip(), code.strip(), stage, int(is_active), int(sort_order)),
            )
            conn.execute(
                "INSERT INTO grades(grade_id,name,code,sort_order) VALUES(?,?,?,?)",
                (grade_id.strip(), name.strip(), code.strip(), int(sort_order)),
            )
        return self._one("SELECT * FROM grade_levels WHERE grade_id=?", (grade_id.strip(),)) or {}

    def save_grade(self, grade_id: str | None, name: str, code: str, sort_order: int | None = None) -> dict[str, Any]:
        if not grade_id or not self.get_grade(grade_id):
            raise ValueError("grade levels are managed through the curated grade_levels catalog")
        code = _CODE_RE.sub("", code.upper()) or "0"
        with self._tx() as conn:
            existing = conn.execute("SELECT sort_order FROM grade_levels WHERE grade_id = ? AND is_active = 1", (grade_id,)).fetchone()
            if sort_order is None:
                sort_order = existing["sort_order"]
            conn.execute("UPDATE grade_levels SET name = ?, code = ?, sort_order = ? WHERE grade_id = ?", (name, code, sort_order, grade_id))
            conn.execute("INSERT OR REPLACE INTO grades(grade_id, name, code, sort_order) VALUES (?, ?, ?, ?)", (grade_id, name, code, sort_order))
        return self.get_grade(grade_id) or {}

    def set_grade_level_active(self, grade_id: str, is_active: bool) -> None:
        if not is_active and self._one("SELECT 1 FROM classrooms WHERE grade_id = ? LIMIT 1", (grade_id,)):
            raise ConflictError("grade level is used by a classroom")
        with self._tx() as conn:
            changed = conn.execute("UPDATE grade_levels SET is_active = ? WHERE grade_id = ?", (int(is_active), grade_id)).rowcount
            if not changed:
                raise KeyError(grade_id)

    def delete_grade(self, grade_id: str) -> None:
        if self._one("SELECT 1 FROM classrooms WHERE grade_id = ?", (grade_id,)):
            raise ConflictError("grade is used by a classroom")
        raise ConflictError("grade levels are catalog entries and cannot be deleted")

    def subjects(self) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM subjects ORDER BY rowid")

    def get_subject(self, subject_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM subjects WHERE subject_id = ?", (subject_id,))

    def save_subject(self, subject_id: str | None, name: str, code: str, color: str | None = None) -> dict[str, Any]:
        subject_id = subject_id or _new_id("sub")
        code = _CODE_RE.sub("", code.upper())[:6] or "SUBJ"
        with self._tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO subjects(subject_id, name, code, color) VALUES (?, ?, ?, ?)",
                (subject_id, name, code, color),
            )
        return self.get_subject(subject_id) or {}

    def delete_subject(self, subject_id: str) -> None:
        if self._one("SELECT 1 FROM classrooms WHERE subject_id = ?", (subject_id,)):
            raise ConflictError("subject is used by a classroom")
        with self._tx() as conn:
            if not conn.execute("DELETE FROM subjects WHERE subject_id = ?", (subject_id,)).rowcount:
                raise KeyError(subject_id)

    # ---- teachers -----------------------------------------------------------------------------------
    def teachers(self) -> list[dict[str, Any]]:
        return self._all(
            """SELECT t.*, (SELECT COUNT(*) FROM classrooms c WHERE c.teacher_id = t.teacher_id) AS classroom_count
               FROM teachers t ORDER BY t.created_at"""
        )

    def get_teacher(self, teacher_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM teachers WHERE teacher_id = ?", (teacher_id,))

    def save_teacher(self, teacher_id: str | None, fields: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_teacher(teacher_id) if teacher_id else None
        teacher_id = teacher_id or _new_id("t")
        merged = {**(existing or {}), **{k: v for k, v in fields.items() if v is not None}}
        with self._tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO teachers(teacher_id, display_name, school_name, subject_id, avatar, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    teacher_id,
                    merged.get("display_name") or "معلم",
                    merged.get("school_name"),
                    merged.get("subject_id"),
                    merged.get("avatar") or "avatars/teacher.jpg",
                    (existing or {}).get("created_at") or time.time(),
                ),
            )
        return self.get_teacher(teacher_id) or {}

    def delete_teacher(self, teacher_id: str) -> None:
        if self._one("SELECT 1 FROM classrooms WHERE teacher_id = ?", (teacher_id,)):
            raise ConflictError("teacher still owns classrooms")
        with self._tx() as conn:
            if not conn.execute("DELETE FROM teachers WHERE teacher_id = ?", (teacher_id,)).rowcount:
                raise KeyError(teacher_id)

    # ---- classrooms -------------------------------------------------------------------------------
    def _build_join_code(self, subject_id: str, grade_id: str, section: str) -> str:
        subject = self._conn.execute("SELECT code FROM subjects WHERE subject_id = ?", (subject_id,)).fetchone()
        grade = self._conn.execute("SELECT code FROM grade_levels WHERE grade_id = ?", (grade_id,)).fetchone()
        subj_code = subject["code"] if subject else "CLS"
        grade_code = grade["code"] if grade else "0"
        sect = _CODE_RE.sub("", section.upper())[:2] or "A"
        return f"{subj_code}-{grade_code}{sect}"

    def _unique_join_code(self, base: str, ignore_classroom: str | None = None) -> str:
        code, n = base, 2
        while True:
            row = self._conn.execute("SELECT classroom_id FROM classrooms WHERE join_code = ?", (code,)).fetchone()
            if row is None or row["classroom_id"] == ignore_classroom:
                return code
            code, n = f"{base}{n}", n + 1

    _CLASSROOM_SELECT = """
        SELECT c.*, g.name AS grade_name, s.name AS subject_name, s.code AS subject_code, s.color AS subject_color,
               t.display_name AS teacher_name,
               (SELECT COUNT(*) FROM students st WHERE st.classroom_id = c.classroom_id) AS student_count
        FROM classrooms c
        LEFT JOIN grade_levels g ON g.grade_id = c.grade_id
        LEFT JOIN subjects s ON s.subject_id = c.subject_id
        LEFT JOIN teachers t ON t.teacher_id = c.teacher_id
    """

    def classrooms(self, teacher_id: str | None = None) -> list[dict[str, Any]]:
        if teacher_id:
            return self._all(self._CLASSROOM_SELECT + " WHERE c.teacher_id = ? ORDER BY c.created_at", (teacher_id,))
        return self._all(self._CLASSROOM_SELECT + " ORDER BY c.created_at")

    def get_classroom(self, classroom_id: str) -> dict[str, Any] | None:
        return self._one(self._CLASSROOM_SELECT + " WHERE c.classroom_id = ?", (classroom_id,))

    def classroom_by_code(self, join_code: str) -> dict[str, Any] | None:
        code = _CODE_RE.sub("", join_code.upper())
        for room in self.classrooms():
            if _CODE_RE.sub("", room["join_code"]) == code:
                return room
        return None

    def save_classroom(self, classroom_id: str | None, fields: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_classroom(classroom_id) if classroom_id else None
        if classroom_id and existing is None:
            raise KeyError(classroom_id)
        merged = {**(existing or {}), **{k: v for k, v in fields.items() if v is not None}}
        grade_id, subject_id = merged.get("grade_id"), merged.get("subject_id")
        if not self.get_grade(str(grade_id)):
            raise ValueError("unknown grade_id")
        if not self.get_subject(str(subject_id)):
            raise ValueError("unknown subject_id")
        if merged.get("teacher_id") and not self.get_teacher(str(merged["teacher_id"])):
            raise ValueError("unknown teacher_id")
        section = str(merged.get("section") or "A")
        classroom_id = classroom_id or _new_id("c")
        with self._tx() as conn:
            structural_change = existing is None or any(
                str(existing.get(k)) != str(merged.get(k)) for k in ("grade_id", "subject_id", "section")
            )
            if structural_change:
                code = self._unique_join_code(self._build_join_code(subject_id, grade_id, section), classroom_id)
            else:
                code = existing["join_code"]
            subject_name = (self.get_subject(subject_id) or {}).get("name", "")
            grade_name = (self.get_grade(grade_id) or {}).get("name", "")
            name = merged.get("name") or f"{subject_name} - {grade_name} ({section})"
            conn.execute(
                """INSERT OR REPLACE INTO classrooms(classroom_id, name, grade_id, subject_id, section, teacher_id, join_code, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (classroom_id, name, grade_id, subject_id, section, merged.get("teacher_id"), code, (existing or {}).get("created_at") or time.time()),
            )
        return self.get_classroom(classroom_id) or {}

    def delete_classroom(self, classroom_id: str) -> None:
        with self._tx() as conn:
            if not conn.execute("DELETE FROM classrooms WHERE classroom_id = ?", (classroom_id,)).rowcount:
                raise KeyError(classroom_id)
            # Students keep their telemetry/uuid; they simply leave the class.
            conn.execute("UPDATE students SET classroom_id = NULL, seat = NULL WHERE classroom_id = ?", (classroom_id,))
            conn.execute("DELETE FROM assignments WHERE classroom_id = ?", (classroom_id,))

    # ---- roster -----------------------------------------------------------------------------------
    def roster(self, classroom_id: str | None = None) -> list[dict[str, Any]]:
        if classroom_id:
            return self._all(
                "SELECT * FROM students WHERE classroom_id = ? ORDER BY seat, CAST(student_id AS INTEGER), student_id", (classroom_id,)
            )
        return self._all("SELECT * FROM students ORDER BY CAST(student_id AS INTEGER), student_id")

    def resolve_student(self, student_id: str) -> dict[str, Any] | None:
        """Accepts a roster id or an anonymous uuid; returns the roster row or None."""
        return self._one("SELECT * FROM students WHERE student_id = ? OR student_uuid = ?", (student_id, student_id))

    def _next_student_id(self) -> str:
        row = self._conn.execute(
            "SELECT MAX(CAST(student_id AS INTEGER)) FROM students WHERE student_id GLOB '[0-9]*'"
        ).fetchone()
        return str(int(row[0] or 1) + 1)

    def add_student(self, display_name: str, *, classroom_id: str | None = None, avatar: str | None = None) -> dict[str, Any]:
        if classroom_id and not self.get_classroom(classroom_id):
            raise KeyError(classroom_id)
        with self._tx() as conn:
            student_id = self._next_student_id()
            seat = None
            if classroom_id:
                current = conn.execute("SELECT MAX(seat) FROM students WHERE classroom_id = ?", (classroom_id,)).fetchone()[0]
                seat = int(current or 0) + 1
            chosen_avatar = avatar or AVATARS[int(student_id) % len(AVATARS)]
            conn.execute(
                "INSERT INTO students(student_id, display_name, avatar, classroom_id, seat, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (student_id, display_name.strip(), chosen_avatar, classroom_id, seat, time.time()),
            )
        return self.resolve_student(student_id) or {}

    def update_student(self, student_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        current = self._one("SELECT * FROM students WHERE student_id = ?", (student_id,))
        if current is None:
            raise KeyError(student_id)
        if fields.get("classroom_id") and not self.get_classroom(fields["classroom_id"]):
            raise ValueError("unknown classroom_id")
        merged = {**current, **{k: v for k, v in fields.items() if v is not None}}
        with self._tx() as conn:
            conn.execute(
                "UPDATE students SET display_name = ?, avatar = ?, classroom_id = ?, seat = ? WHERE student_id = ?",
                (merged["display_name"], merged.get("avatar"), merged.get("classroom_id"), merged.get("seat"), student_id),
            )
        return self.resolve_student(student_id) or {}

    def delete_student(self, student_id: str) -> None:
        with self._tx() as conn:
            if not conn.execute("DELETE FROM students WHERE student_id = ?", (student_id,)).rowcount:
                raise KeyError(student_id)
            conn.execute("DELETE FROM assignments WHERE student_id = ?", (student_id,))

    def link_student(self, student_id: str, student_uuid: str | None) -> dict[str, Any]:
        with self._tx() as conn:
            if student_uuid:
                conn.execute("UPDATE students SET student_uuid = NULL WHERE student_uuid = ?", (student_uuid,))
            updated = conn.execute(
                "UPDATE students SET student_uuid = ? WHERE student_id = ?", (student_uuid, student_id)
            ).rowcount
            if not updated:
                raise KeyError(student_id)
        return self.resolve_student(student_id) or {}

    def claim_seat(self, student_id: str) -> dict[str, Any]:
        """Return the student's anonymous uuid, issuing one on first claim (same uuid on every device)."""
        student = self._one("SELECT * FROM students WHERE student_id = ?", (student_id,))
        if student is None:
            raise KeyError(student_id)
        if not student.get("student_uuid"):
            with self._tx() as conn:
                conn.execute("UPDATE students SET student_uuid = ? WHERE student_id = ?", (new_student_uuid(), student_id))
        return self.resolve_student(student_id) or {}

    # ---- quests -----------------------------------------------------------------------------------
    def upsert_quest(
        self,
        quest: dict[str, Any],
        *,
        status: str,
        source: str,
        report: dict[str, Any] | None = None,
        lesson_text: str | None = None,
        student_id: str | None = None,
        subject_id: str | None = None,
        grade_id: str | None = None,
        teacher_id: str | None = None,
        school_id: str | None = None,
    ) -> None:
        now = time.time()
        meta = quest.get("meta", {})
        with self._tx() as conn:
            existing = conn.execute("SELECT * FROM quests WHERE quest_id = ?", (quest["quest_id"],)).fetchone()
            created = existing["created_at"] if existing else now
            # Never downgrade an approved quest to draft on re-import.
            if existing and existing["status"] == "approved" and status == "draft":
                status = "approved"

            def keep(column: str, value: Any) -> Any:
                if value is not None:
                    return value
                return existing[column] if existing else None

            conn.execute(
                """INSERT OR REPLACE INTO quests
                   (quest_id, title, category, landmark_id, status, source, lesson_text, student_id, document, report,
                    created_at, updated_at, subject_id, grade_id, difficulty, teacher_id, school_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    quest["quest_id"],
                    meta.get("title") or quest.get("title") or quest["quest_id"],
                    meta.get("category"),
                    quest.get("environment_setup", {}).get("landmark_id"),
                    status,
                    source,
                    keep("lesson_text", lesson_text),
                    keep("student_id", student_id),
                    json.dumps(quest, ensure_ascii=False),
                    json.dumps(report or {}, ensure_ascii=False),
                    created,
                    now,
                    keep("subject_id", subject_id),
                    keep("grade_id", grade_id),
                    meta.get("complexity_level") or "MEDIUM",
                    keep("teacher_id", teacher_id),
                    keep("school_id", school_id),
                ),
            )

    def get_quest(self, quest_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM quests WHERE quest_id = ?", (quest_id,)).fetchone()
        if not row:
            return None
        item = self._row_to_quest(row, full=True)
        item["assignments"] = self.assignments_for_quest(quest_id)
        item["badge"] = self._badge(item, self.get_active_pointer())
        return item

    def list_quests(
        self,
        *,
        search: str | None = None,
        subject_id: str | None = None,
        grade_id: str | None = None,
        status: str | None = None,
        school_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM quests ORDER BY updated_at DESC").fetchall()
            active = self.get_active_pointer()
            counts = {
                r["quest_id"]: r["n"]
                for r in self._conn.execute("SELECT quest_id, COUNT(*) AS n FROM assignments GROUP BY quest_id").fetchall()
            }
        needle = (search or "").strip().lower()
        out = []
        for row in rows:
            item = self._row_to_quest(row, full=False)
            if school_id is not None and item.get("school_id") != school_id:
                continue
            item["is_active"] = bool(active and active["quest_id"] == row["quest_id"])
            item["assignment_count"] = counts.get(row["quest_id"], 0)
            item["badge"] = self._badge(item, active)
            if subject_id and item.get("subject_id") != subject_id:
                continue
            if grade_id and item.get("grade_id") != grade_id:
                continue
            if status and item["badge"] != status:
                continue
            if needle and needle not in " ".join(
                str(item.get(k) or "") for k in ("title", "quest_id", "core_concept", "category", "lesson_text")
            ).lower():
                continue
            out.append(item)
        return out

    @staticmethod
    def _badge(item: dict[str, Any], active: dict[str, Any] | None) -> str:
        """Library badge: draft (مسودة) / approved (معتمدة) / active (نشطة = live or assigned)."""
        if item["status"] != "approved":
            return "draft"
        if (active and active.get("quest_id") == item["quest_id"]) or item.get("assignment_count") or item.get("assignments"):
            return "active"
        return "approved"

    def set_status(self, quest_id: str, status: str) -> None:
        with self._tx() as conn:
            conn.execute("UPDATE quests SET status = ?, updated_at = ? WHERE quest_id = ?", (status, time.time(), quest_id))

    def delete_quest(self, quest_id: str) -> None:
        with self._tx() as conn:
            if not conn.execute("DELETE FROM quests WHERE quest_id = ?", (quest_id,)).rowcount:
                raise KeyError(quest_id)
            conn.execute("DELETE FROM assignments WHERE quest_id = ?", (quest_id,))
            conn.execute("DELETE FROM active_quest WHERE quest_id = ?", (quest_id,))

    @staticmethod
    def _row_to_quest(row: sqlite3.Row, *, full: bool) -> dict[str, Any]:
        keys = row.keys()
        item: dict[str, Any] = {
            "quest_id": row["quest_id"],
            "title": row["title"],
            "category": row["category"],
            "landmark_id": row["landmark_id"],
            "status": row["status"],
            "source": row["source"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "subject_id": row["subject_id"] if "subject_id" in keys else None,
            "grade_id": row["grade_id"] if "grade_id" in keys else None,
            "difficulty": (row["difficulty"] if "difficulty" in keys else None) or "MEDIUM",
            "teacher_id": row["teacher_id"] if "teacher_id" in keys else None,
            "school_id": row["school_id"] if "school_id" in keys else None,
            "lesson_text": row["lesson_text"],
        }
        document = json.loads(row["document"])
        meta = document.get("meta", {})
        item["objective_count"] = len(document.get("objectives", []))
        item["objective_types"] = sorted({str(o.get("type", "")) for o in document.get("objectives", [])})
        item["skill_rewards"] = document.get("skill_rewards", {})
        item["core_concept"] = meta.get("core_concept", "")
        if full:
            item["quest"] = document
            item["report"] = json.loads(row["report"] or "{}")
        return item

    # ---- assignments ----------------------------------------------------------------------------
    def add_assignment(self, quest_id: str, *, classroom_id: str | None = None, student_id: str | None = None, reason: str | None = None) -> bool:
        if not classroom_id and not student_id:
            raise ValueError("assignment needs a classroom or a student")
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO assignments(quest_id, classroom_id, student_id, assigned_at, reason) VALUES (?, ?, ?, ?, ?)",
                (quest_id, classroom_id, student_id, time.time(), reason),
            )
            return cur.rowcount > 0

    def assignments_for_quest(self, quest_id: str) -> list[dict[str, Any]]:
        return self._all(
            """SELECT a.*, c.name AS classroom_name, c.join_code, s.display_name AS student_name
               FROM assignments a
               LEFT JOIN classrooms c ON c.classroom_id = a.classroom_id
               LEFT JOIN students s ON s.student_id = a.student_id
               WHERE a.quest_id = ? ORDER BY a.assigned_at""",
            (quest_id,),
        )

    def assignments_for_student(self, student: dict[str, Any]) -> list[dict[str, Any]]:
        """Direct + classroom assignments for one roster row, oldest first, one row per quest."""
        rows = self._all(
            """SELECT a.* FROM assignments a
               WHERE a.student_id = ? OR (a.classroom_id IS NOT NULL AND a.classroom_id = ?)
               ORDER BY a.assigned_at, a.assignment_id""",
            (student["student_id"], student.get("classroom_id") or "__none__"),
        )
        seen: set[str] = set()
        out = []
        for row in rows:
            if row["quest_id"] in seen:
                continue
            seen.add(row["quest_id"])
            out.append(row)
        return out

    def delete_assignment(self, assignment_id: int) -> None:
        with self._tx() as conn:
            if not conn.execute("DELETE FROM assignments WHERE assignment_id = ?", (assignment_id,)).rowcount:
                raise KeyError(assignment_id)

    # ---- activation -------------------------------------------------------------------------------
    def activate(self, quest_id: str) -> int:
        with self._tx() as conn:
            current = conn.execute("SELECT version FROM active_quest WHERE slot = 1").fetchone()
            version = (current["version"] if current else 0) + 1
            conn.execute(
                "INSERT OR REPLACE INTO active_quest(slot, quest_id, version, activated_at) VALUES (1, ?, ?, ?)",
                (quest_id, version, time.time()),
            )
            conn.execute("UPDATE quests SET status = 'approved', updated_at = ? WHERE quest_id = ?", (time.time(), quest_id))
        return version

    def get_active_pointer(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT quest_id, version, activated_at FROM active_quest WHERE slot = 1").fetchone()
        return dict(row) if row else None

    def clear_active(self) -> None:
        with self._tx() as conn:
            conn.execute("DELETE FROM active_quest")

    # ---- telemetry --------------------------------------------------------------------------------
    def add_events(self, events: list[dict[str, Any]]) -> int:
        now = time.time()
        rows = [
            (
                e["student_uuid"],
                e.get("quest_id"),
                e["event_type"],
                json.dumps(e.get("payload") or {}, ensure_ascii=False),
                e.get("client_ts"),
                now,
            )
            for e in events
        ]
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO telemetry(student_uuid, quest_id, event_type, payload, client_ts, received_at) VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def recent_events(self, limit: int = 50, student_uuid: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM telemetry"
        args: tuple[Any, ...] = ()
        if student_uuid:
            sql += " WHERE student_uuid = ?"
            args = (student_uuid,)
        sql += " ORDER BY id DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, args + (limit,)).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"] or "{}")} for r in rows]

    def recent_events_for_school(self, school_id: str, limit: int = 50, student_uuid: str | None = None) -> list[dict[str, Any]]:
        """Telemetry restricted to students whose classroom belongs to ``school_id``."""
        sql = ("SELECT t.* FROM telemetry t JOIN students s ON s.student_uuid = t.student_uuid "
               "JOIN classrooms c ON c.classroom_id = s.classroom_id WHERE c.school_id = ?")
        args: tuple[Any, ...] = (school_id,)
        if student_uuid:
            sql += " AND t.student_uuid = ?"
            args += (student_uuid,)
        sql += " ORDER BY t.id DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, args + (limit,)).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"] or "{}")} for r in rows]

    def events_for(self, student_uuid: str, event_types: tuple[str, ...]) -> list[dict[str, Any]]:
        marks = ",".join("?" for _ in event_types)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM telemetry WHERE student_uuid = ? AND event_type IN ({marks}) ORDER BY id",
                (student_uuid, *event_types),
            ).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"] or "{}")} for r in rows]

    def last_seen(self, student_uuid: str) -> float | None:
        row = self._one("SELECT MAX(received_at) AS t FROM telemetry WHERE student_uuid = ?", (student_uuid,))
        return row["t"] if row else None

    def known_uuids(self) -> list[dict[str, Any]]:
        return self._all(
            "SELECT student_uuid, COUNT(*) AS events, MAX(received_at) AS last_seen FROM telemetry GROUP BY student_uuid ORDER BY last_seen DESC"
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_storage: Storage | None = None
_storage_lock = threading.Lock()


def get_storage() -> Storage:
    global _storage
    with _storage_lock:
        if _storage is None:
            _storage = Storage()
        return _storage


def reset_storage(db_path: Path | None = None) -> Storage:
    """Test helper: swap the singleton (e.g. to a tmp database)."""
    global _storage
    with _storage_lock:
        if _storage is not None:
            _storage.close()
        _storage = Storage(db_path) if db_path is not None else Storage()
        return _storage
