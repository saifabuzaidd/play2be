"""Zero-trust school, teacher, student, guardian, lab and super-admin APIs."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.core.config import SERVICE_DIR
from app.services.code_service import failed_attempt_limiter
from app.services.platform_service import PlatformService, Session, ensure_bootstrap_secrets
from app.services.storage import ConflictError, get_storage

router = APIRouter(tags=["zero-trust platform"])
_auth_router = APIRouter(prefix="/auth", tags=["authentication"])
_student_router = APIRouter(prefix="/student", tags=["student access"])
_admin_router = APIRouter(prefix="/super-admin", tags=["super-admin"])
_platform: PlatformService | None = None


def get_platform_service() -> PlatformService:
    global _platform
    storage = get_storage()
    if _platform is not None and _platform.storage is storage:
        return _platform
    secrets = ensure_bootstrap_secrets(SERVICE_DIR / ".env")
    _platform = PlatformService(
        storage,
        code_pepper=secrets["PLAY2BE_ACCESS_CODE_PEPPER"],
        device_secret=secrets["PLAY2BE_DEVICE_SECRET"],
        super_admin_password=secrets["SUPER_ADMIN_PASSWORD"],
    )
    return _platform


class SchoolSignup(BaseModel):
    school_name: str = Field(min_length=2, max_length=160)
    governorate: str = Field(min_length=2, max_length=80)
    city: str = Field(min_length=2, max_length=80)
    school_type: str = Field(pattern="^(government|private|international)$")
    principal_name: str = Field(min_length=2, max_length=100)
    login_name: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=10, max_length=256)


class LoginBody(BaseModel):
    login_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class TeacherRegister(BaseModel):
    invite_code: str
    display_name: str = Field(min_length=2, max_length=100)
    login_name: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=10, max_length=256)


class RotateInvite(BaseModel):
    kind: str = Field(pattern="^(TCH|PAR)$")


class TeacherApproval(BaseModel):
    classroom_ids: list[str] = Field(min_length=1, max_length=100)


class ClassroomCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    grade_id: str = Field(min_length=1, max_length=32)
    subject_id: str = Field(min_length=1, max_length=32)
    section: str = Field(default="A", min_length=1, max_length=2)
    teacher_id: str | None = None


class StudentIssue(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)
    avatar: str | None = Field(default=None, max_length=120)


class StudentLogin(BaseModel):
    access_code: str
    pin: str = Field(pattern="^[0-9]{4}$")
    device_fingerprint: str = Field(pattern="^[0-9a-fA-F]{64}$")
    lab_pin: str | None = None


class StudentTelemetryEvent(BaseModel):
    event_type: str = Field(min_length=1, max_length=64)
    quest_id: str | None = Field(default=None, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    client_ts: float | None = None


class StudentTelemetryBatch(BaseModel):
    events: list[StudentTelemetryEvent] = Field(min_length=1, max_length=200)


class ParentRegister(BaseModel):
    parent_code: str
    class_code: str
    student_code: str
    display_name: str = Field(min_length=2, max_length=100)
    login_name: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=10, max_length=256)


class GuardianDecision(BaseModel):
    approve: bool


class CheckinDecision(BaseModel):
    approve: bool


class SchoolUpdate(BaseModel):
    plan: str | None = Field(default=None, pattern="^[A-Z][A-Z0-9_]{1,31}$")
    expires_at: float | None = None
    bonus_ai_credits: int | None = Field(default=None, ge=0, le=100000)
    status: str | None = Field(default=None, pattern="^(ACTIVE|SUSPENDED)$")


class AdminLogin(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class GradeCatalogEntry(BaseModel):
    grade_id: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=2, max_length=100)
    code: str = Field(min_length=1, max_length=8)
    stage: str = Field(pattern="^(PRIMARY|PREPARATORY)$")
    sort_order: int = Field(ge=0, le=1000)
    is_active: bool = False


class GradeActivation(BaseModel):
    is_active: bool


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _code_rate_limit(key: str) -> None:
    if not failed_attempt_limiter.allowed(key):
        raise HTTPException(status_code=429, detail="too many failed code attempts; try again in 10 minutes")


def _bad_code(key: str, exc: Exception) -> HTTPException:
    failed_attempt_limiter.record_failure(key)
    return HTTPException(status_code=400, detail="invalid or expired code")


def _login_throttle(request: Request, kind: str, name: str) -> str:
    """Brute-force guard keyed by client address + account; raises 429 once the window is exhausted."""
    key = f"login:{kind}:{_client_key(request)}:{name.strip().lower()}"
    if not failed_attempt_limiter.allowed(key):
        raise HTTPException(status_code=429, detail="too many failed sign-in attempts; try again in 10 minutes")
    return key


def _login_result(key: str, result: Any, detail: str) -> Any:
    if result is None:
        failed_attempt_limiter.record_failure(key)
        raise HTTPException(status_code=401, detail=detail)
    failed_attempt_limiter.clear(key)
    return result


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'"))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=400, detail="request could not be completed")


def current_session(authorization: str | None = Header(default=None)) -> Session:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="bearer session required")
    token = authorization[7:].strip()
    session = get_platform_service().resolve_session(token)
    if not session:
        raise HTTPException(status_code=401, detail="session is invalid or expired")
    return session


def principal_session(session: Session = Depends(current_session)) -> Session:
    if session.role != "principal":
        raise HTTPException(status_code=403, detail="principal role required")
    return session


def school_staff_session(session: Session = Depends(current_session)) -> Session:
    if session.role not in {"principal", "teacher"}:
        raise HTTPException(status_code=403, detail="school staff role required")
    return session


def super_admin_session(session: Session = Depends(current_session)) -> Session:
    if session.role != "super_admin":
        raise HTTPException(status_code=403, detail="super-admin session required")
    return session


@router.post("/schools/signup", status_code=201)
def school_signup(body: SchoolSignup) -> dict[str, Any]:
    try:
        return get_platform_service().create_school(**body.model_dump())
    except (ValueError, ConflictError) as exc:
        raise _map_error(exc) from exc


@_auth_router.post("/principal/login")
def principal_login(body: LoginBody, request: Request) -> dict[str, Any]:
    key = _login_throttle(request, "principal", body.login_name)
    result = get_platform_service().principal_login(body.login_name, body.password)
    return _login_result(key, result, "invalid credentials or account unavailable")


@_auth_router.post("/teacher/register", status_code=202)
def teacher_register(body: TeacherRegister, request: Request) -> dict[str, Any]:
    key = _client_key(request)
    _code_rate_limit(key)
    try:
        result = get_platform_service().teacher_register(body.invite_code, body.display_name, body.login_name, body.password)
    except (ValueError, KeyError) as exc:
        raise _bad_code(key, exc) from exc
    except ConflictError as exc:
        raise _map_error(exc) from exc
    failed_attempt_limiter.clear(key)
    return result


@_auth_router.post("/teacher/login")
def teacher_login(body: LoginBody, request: Request) -> dict[str, Any]:
    key = _login_throttle(request, "teacher", body.login_name)
    result = get_platform_service().teacher_login(body.login_name, body.password)
    return _login_result(key, result, "invalid credentials, pending approval, or school unavailable")


@_auth_router.post("/guardian/login")
def guardian_login(body: LoginBody, request: Request) -> dict[str, Any]:
    key = _login_throttle(request, "guardian", body.login_name)
    result = get_platform_service().guardian_login(body.login_name, body.password)
    return _login_result(key, result, "invalid credentials or guardian approval pending")


@_auth_router.post("/logout")
def logout(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    if authorization and authorization.lower().startswith("bearer "):
        get_platform_service().revoke_session(authorization[7:].strip())
    return {"logged_out": True}


@router.get("/school/pending-teachers")
def pending_teachers(session: Session = Depends(principal_session)) -> dict[str, Any]:
    return {"teachers": get_platform_service().principal_pending_teachers(session.subject_id)}


@router.post("/school/teachers/{teacher_id}/approve")
def approve_teacher(teacher_id: str, body: TeacherApproval, session: Session = Depends(principal_session)) -> dict[str, Any]:
    try:
        return get_platform_service().approve_teacher(session.subject_id, teacher_id, body.classroom_ids)
    except (KeyError, ValueError, ConflictError) as exc:
        raise _map_error(exc) from exc


@router.post("/school/invites/rotate")
def rotate_invite(body: RotateInvite, session: Session = Depends(principal_session)) -> dict[str, str]:
    try:
        return {"kind": body.kind, "code": get_platform_service().rotate_invite(session.subject_id, body.kind)}
    except (KeyError, ValueError) as exc:
        raise _map_error(exc) from exc


@router.get("/school/classrooms")
def list_school_classrooms(session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    service = get_platform_service()
    try:
        school_id = service._school_for_actor(session.role, session.subject_id)
    except PermissionError as exc:
        raise _map_error(exc) from exc
    rows = service.storage.classrooms()
    rows = [row for row in rows if row.get("school_id") == school_id]
    if session.role == "teacher":
        assigned = {row["classroom_id"] for row in service.storage._all("SELECT classroom_id FROM teacher_classrooms WHERE teacher_id=?", (session.subject_id,))}
        rows = [row for row in rows if row["classroom_id"] in assigned]
    return {"classrooms": rows}


@router.post("/school/classrooms", status_code=201)
def create_classroom(body: ClassroomCreate, session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    try:
        return get_platform_service().create_classroom(session, **body.model_dump())
    except (ValueError, ConflictError, KeyError, PermissionError) as exc:
        raise _map_error(exc) from exc


@router.post("/school/classrooms/{classroom_id}/students", status_code=201)
def issue_student(classroom_id: str, body: StudentIssue, session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    try:
        return get_platform_service().issue_student_credentials(session, classroom_id, body.display_name, body.avatar)
    except (ValueError, ConflictError, KeyError, PermissionError) as exc:
        raise _map_error(exc) from exc


@router.get("/school/classrooms/{classroom_id}/students")
def list_classroom_students(classroom_id: str, session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    service = get_platform_service()
    try:
        school_id = service._school_for_actor(session.role, session.subject_id)
    except PermissionError as exc:
        raise _map_error(exc) from exc
    room = service.storage._one("SELECT school_id FROM classrooms WHERE classroom_id=?", (classroom_id,))
    if not room or room["school_id"] != school_id:
        raise HTTPException(status_code=404, detail="classroom not found")
    if session.role == "teacher" and not service._teacher_can_access_class(session.subject_id, classroom_id):
        raise HTTPException(status_code=403, detail="teacher is not assigned to this classroom")
    safe_students = []
    for student in service.storage.roster(classroom_id):
        credential = service.storage._one("SELECT device_hash FROM student_credentials WHERE student_id=?", (student["student_id"],))
        safe_students.append({
            "student_id": student["student_id"], "display_name": student["display_name"],
            "avatar": student.get("avatar"), "seat": student.get("seat"),
            "device_bound": bool(credential and credential.get("device_hash")),
            "has_credentials": credential is not None,
        })
    return {"students": safe_students}


@router.post("/school/students/{student_id}/credentials")
def rotate_student_credentials(student_id: str, session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    try:
        return get_platform_service().reset_student_credentials(session, student_id)
    except (KeyError, ValueError, ConflictError, PermissionError) as exc:
        raise _map_error(exc) from exc


@router.post("/school/students/{student_id}/reset-device")
def reset_student_device(student_id: str, session: Session = Depends(school_staff_session)) -> dict[str, bool]:
    try:
        get_platform_service().reset_student_device(session, student_id)
    except (KeyError, PermissionError) as exc:
        raise _map_error(exc) from exc
    return {"reset": True}


@router.post("/school/classrooms/{classroom_id}/lab-sessions", status_code=201)
def start_lab(classroom_id: str, session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    try:
        return get_platform_service().start_lab_session(session, classroom_id)
    except (KeyError, PermissionError) as exc:
        raise _map_error(exc) from exc


@router.get("/school/lab-sessions/{lab_id}/check-ins")
def lab_checkins(lab_id: str, session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    try:
        return {"check_ins": get_platform_service().pending_lab_checkins(session, lab_id)}
    except (KeyError, PermissionError) as exc:
        raise _map_error(exc) from exc


@router.post("/school/lab-sessions/{lab_id}/check-ins/{checkin_id}")
def decide_lab_checkin(lab_id: str, checkin_id: str, body: CheckinDecision, session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    try:
        return get_platform_service().decide_lab_checkin(session, lab_id, checkin_id, body.approve)
    except (KeyError, PermissionError, ConflictError) as exc:
        raise _map_error(exc) from exc


@router.get("/school/pending-guardians")
def pending_guardians(session: Session = Depends(principal_session)) -> dict[str, Any]:
    try:
        return {"guardians": get_platform_service().pending_guardians(session.subject_id)}
    except KeyError as exc:
        raise _map_error(exc) from exc


@router.post("/school/guardians/{guardian_id}/decision")
def decide_guardian(guardian_id: str, body: GuardianDecision, session: Session = Depends(principal_session)) -> dict[str, Any]:
    try:
        return get_platform_service().decide_guardian(session.subject_id, guardian_id, body.approve)
    except (KeyError, ConflictError) as exc:
        raise _map_error(exc) from exc


@router.get("/school/entitlements")
def school_entitlements(session: Session = Depends(school_staff_session)) -> dict[str, Any]:
    try:
        school_id = get_platform_service()._school_for_actor(session.role, session.subject_id)
        return get_platform_service().entitlements(school_id)
    except (KeyError, PermissionError) as exc:
        raise _map_error(exc) from exc


@_student_router.post("/login")
def student_login(body: StudentLogin, request: Request) -> dict[str, Any]:
    key = _client_key(request)
    _code_rate_limit(key)
    try:
        result = get_platform_service().student_login(body.access_code, body.pin, body.device_fingerprint, body.lab_pin)
    except ValueError as exc:
        raise _bad_code(key, exc) from exc
    except KeyError as exc:
        failed_attempt_limiter.record_failure(key)
        raise HTTPException(status_code=401, detail="invalid code, PIN, or lab session") from exc
    except PermissionError as exc:
        message = str(exc)
        if message == "device_locked":
            message = "هذا الحساب مرتبط بجهاز المنزل. اطلب من معلمك إعادة ضبط قفل الجهاز أو استخدم رمز معمل نشط."
        raise HTTPException(status_code=403, detail=message) from exc
    except ConflictError as exc:
        raise _map_error(exc) from exc
    failed_attempt_limiter.clear(key)
    return result


@_student_router.post("/telemetry")
def student_telemetry(body: StudentTelemetryBatch, session: Session = Depends(current_session)) -> dict[str, int]:
    if session.role not in {"student", "student_lab"}:
        raise HTTPException(status_code=403, detail="student session required")
    if not session.school_id or get_platform_service().entitlements(session.school_id).get("status") != "ACTIVE":
        raise HTTPException(status_code=403, detail="school access is suspended or expired")
    student = get_platform_service().storage.resolve_student(session.subject_id)
    if not student or not student.get("student_uuid"):
        raise HTTPException(status_code=401, detail="student identity is unavailable")
    safe_events = []
    for event in body.events:
        safe_events.append({"student_uuid": student["student_uuid"], **event.model_dump()})
    return {"stored": get_platform_service().storage.add_events(safe_events)}


@_student_router.get("/lab-check-in")
def poll_lab_checkin(ticket: str = Query(min_length=32, max_length=128)) -> dict[str, Any]:
    try:
        return get_platform_service().poll_lab_checkin(ticket)
    except (ValueError, KeyError, ConflictError) as exc:
        raise _map_error(exc) from exc


@_auth_router.post("/parent/register", status_code=202)
def parent_register(body: ParentRegister, request: Request) -> dict[str, Any]:
    key = _client_key(request)
    _code_rate_limit(key)
    try:
        result = get_platform_service().parent_register(
            body.parent_code, body.class_code, body.student_code, display_name=body.display_name,
            login_name=body.login_name, password=body.password,
        )
    except ValueError as exc:
        raise _bad_code(key, exc) from exc
    except KeyError as exc:
        failed_attempt_limiter.record_failure(key)
        raise HTTPException(status_code=400, detail="invalid or expired code combination") from exc
    except PermissionError as exc:
        raise _map_error(exc) from exc
    except ConflictError as exc:
        raise _map_error(exc) from exc
    failed_attempt_limiter.clear(key)
    return result


@_admin_router.post("/login")
def admin_login(body: AdminLogin, request: Request) -> dict[str, Any]:
    key = _login_throttle(request, "super_admin", "root")
    result = get_platform_service().super_admin_login(body.password)
    return _login_result(key, result, "invalid super-admin password")


@_admin_router.get("/overview")
def admin_overview(_session: Session = Depends(super_admin_session)) -> dict[str, Any]:
    return get_platform_service().admin_overview()


@_admin_router.get("/schools")
def admin_schools(search: str | None = Query(None, max_length=100), plan: str | None = Query(None, pattern="^[A-Z][A-Z0-9_]{1,31}$"),
                  _session: Session = Depends(super_admin_session)) -> dict[str, Any]:
    return {"schools": get_platform_service().admin_schools(search, plan)}


@_admin_router.patch("/schools/{school_id}")
def admin_update_school(school_id: str, body: SchoolUpdate, _session: Session = Depends(super_admin_session)) -> dict[str, Any]:
    try:
        updates = body.model_dump(exclude_unset=True)
        if "expires_at" in body.model_fields_set and body.expires_at is None:
            updates["clear_expiry"] = True
        return get_platform_service().admin_update_school(school_id, **updates)
    except (KeyError, ValueError) as exc:
        raise _map_error(exc) from exc


@_admin_router.get("/grade-catalog")
def admin_grade_catalog(_session: Session = Depends(super_admin_session)) -> dict[str, Any]:
    return {"grade_levels": get_platform_service().storage.grade_catalog()}


@_admin_router.post("/grade-catalog", status_code=201)
def admin_register_grade(body: GradeCatalogEntry, _session: Session = Depends(super_admin_session)) -> dict[str, Any]:
    try:
        entry = get_platform_service().storage.register_grade_level(**body.model_dump())
    except (KeyError, ValueError) as exc:
        raise _map_error(exc) from exc
    except Exception as exc:
        if "UNIQUE constraint" in str(exc):
            raise HTTPException(status_code=409, detail="grade ID or code already exists") from exc
        raise
    return {"grade_level": entry}


@_admin_router.patch("/grade-catalog/{grade_id}/active")
def admin_set_grade_active(grade_id: str, body: GradeActivation, _session: Session = Depends(super_admin_session)) -> dict[str, Any]:
    try:
        get_platform_service().storage.set_grade_level_active(grade_id, body.is_active)
    except (KeyError, ConflictError) as exc:
        raise _map_error(exc) from exc
    return {"grade_id": grade_id, "is_active": body.is_active}


router.include_router(_auth_router)
router.include_router(_student_router)
router.include_router(_admin_router)
