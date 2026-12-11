"""Shared tenant-isolation helpers for the /api/v1 routers."""
from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException

from app.api.routes.platform import current_session, get_platform_service, school_staff_session
from app.services.platform_service import Session
from app.services.storage import get_storage

STUDENT_ROLES = {"student", "student_lab"}


def staff_school_id(session: Session) -> str:
    """School of a principal/teacher session; never taken from client input."""
    if session.school_id:
        return str(session.school_id)
    try:
        return get_platform_service()._school_for_actor(session.role, session.subject_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def require_active_school(school_id: str) -> None:
    status = get_platform_service().entitlements(school_id)
    if status.get("status") != "ACTIVE" or status.get("expired"):
        raise HTTPException(status_code=403, detail="school access is suspended or the subscription has expired")


def staff_context(session: Session = Depends(school_staff_session)) -> tuple[Session, str]:
    school_id = staff_school_id(session)
    require_active_school(school_id)
    return session, school_id


def student_context(session: Session = Depends(current_session)) -> tuple[Session, dict[str, Any]]:
    if session.role not in STUDENT_ROLES:
        raise HTTPException(status_code=403, detail="student session required")
    if not session.school_id:
        raise HTTPException(status_code=403, detail="student session is not bound to a school")
    require_active_school(str(session.school_id))
    student = get_storage().resolve_student(session.subject_id)
    if not student or not student.get("student_uuid"):
        raise HTTPException(status_code=401, detail="student identity is unavailable")
    return session, student


def classroom_school(classroom_id: str) -> str | None:
    row = get_storage()._one("SELECT school_id FROM classrooms WHERE classroom_id = ?", (classroom_id,))
    return row["school_id"] if row else None


def student_school(student_id: str) -> str | None:
    row = get_storage()._one(
        "SELECT c.school_id AS school_id FROM students s JOIN classrooms c ON c.classroom_id = s.classroom_id "
        "WHERE s.student_id = ? OR s.student_uuid = ?",
        (student_id, student_id),
    )
    return row["school_id"] if row else None


def assert_quest_owned(quest_id: str, school_id: str) -> dict[str, Any]:
    """404 (never 403) for other tenants' quests so ids cannot be probed across schools."""
    record = get_storage().get_quest(quest_id)
    if record is None or record.get("school_id") != school_id:
        raise HTTPException(status_code=404, detail="quest not found")
    return record
