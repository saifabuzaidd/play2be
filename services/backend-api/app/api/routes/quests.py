from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.services import quest_service
from app.services.contracts import ENGINE_OBJECTIVE_TYPES, get_contracts
from app.services.gemini_client import GeminiError, GeminiNotConfigured
from app.services.quest_validation import QuestValidationError, validate_quest
from app.services.storage import get_storage
from app.api.routes.platform import Session, current_session, get_platform_service

router = APIRouter(prefix="/quests", tags=["quests"])

GEMINI_MISSING_AR = (
    "مفتاح Gemini غير مُعد على الخادم. أضف GEMINI_API_KEY في ملف services/backend-api/.env ثم أعد تشغيل الخادم، "
    "أو استخدم القوالب الجاهزة / استيراد مهمة مخصصة."
)


class GenerateRequest(BaseModel):
    lesson_text: str = Field(min_length=3, max_length=8000)
    student_id: str | None = None
    subject_id: str = Field(min_length=1, max_length=32)
    grade_id: str = Field(min_length=1, max_length=32)
    difficulty: str | None = None
    teacher_id: str | None = None


class ActivateRequest(BaseModel):
    quest_id: str | None = None
    quest: dict[str, Any] | None = None


class EditRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    core_concept: str | None = Field(default=None, max_length=400)
    story_text: str | None = Field(default=None, max_length=2000)
    hints: list[Any] | None = Field(default=None, max_length=8)
    difficulty: str | None = None
    success_message: str | None = Field(default=None, max_length=400)
    subject_id: str | None = None
    grade_id: str | None = None
    quest: dict[str, Any] | None = None


class AssignRequest(BaseModel):
    classroom_ids: list[str] = Field(default_factory=list)
    student_ids: list[str] = Field(default_factory=list)
    reason: str | None = Field(default=None, max_length=200)
    make_global_active: bool = False


class TemplateRequest(BaseModel):
    template_id: str
    subject_id: str | None = None
    grade_id: str | None = None
    teacher_id: str | None = None


def _validation_http(exc: QuestValidationError) -> HTTPException:
    return HTTPException(status_code=422, detail={"message": "quest failed validation", **exc.report.as_dict()})


@router.post("/generate")
def generate(req: GenerateRequest) -> dict[str, Any]:
    """Teacher lesson -> Gemini (server-side key) -> validated draft saved to SQLite + tasks_archive/."""
    try:
        result = quest_service.generate_quest(
            req.lesson_text,
            student_id=req.student_id,
            subject_id=req.subject_id,
            grade_id=req.grade_id,
            difficulty=req.difficulty,
            teacher_id=req.teacher_id,
        )
        result["review"] = quest_service.review_fields(result["quest"])
        return result
    except GeminiNotConfigured as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "message_ar": GEMINI_MISSING_AR, "code": "gemini_not_configured"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    except GeminiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/validate")
def validate(quest: dict[str, Any]) -> dict[str, Any]:
    normalized, report = validate_quest(quest)
    return {"quest": normalized if report.ok else None, "report": report.as_dict()}


@router.post("")
def import_quest(
    quest: dict[str, Any],
    subject_id: str | None = None,
    grade_id: str | None = None,
    teacher_id: str | None = None,
) -> dict[str, Any]:
    """Custom quest import (teacher-authored JSON). Auto-repaired and saved as a draft for review."""
    try:
        result = quest_service.import_quest(quest, subject_id=subject_id, grade_id=grade_id, teacher_id=teacher_id)
        result["review"] = quest_service.review_fields(result["quest"])
        return result
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc


@router.get("")
def list_quests(
    search: str | None = Query(None, max_length=120),
    subject_id: str | None = None,
    grade_id: str | None = None,
    status: str | None = Query(None, pattern="^(draft|approved|active)$"),
) -> dict[str, Any]:
    storage = get_storage()
    quests = storage.list_quests(search=search, subject_id=subject_id, grade_id=grade_id, status=status)
    return {"quests": quests, "active": storage.get_active_pointer()}


@router.get("/templates")
def list_templates() -> dict[str, Any]:
    """Built-in sample/seed quests usable without a Gemini key."""
    return {"templates": quest_service.list_templates()}


@router.post("/from-template")
def from_template(req: TemplateRequest) -> dict[str, Any]:
    try:
        result = quest_service.create_from_template(req.template_id, subject_id=req.subject_id, grade_id=req.grade_id, teacher_id=req.teacher_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="template not found") from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    result["review"] = quest_service.review_fields(result["quest"])
    return result


@router.get("/registry")
def registry() -> dict[str, Any]:
    """Canonical 39-asset whitelist + landmarks (used by the portal's custom quest editor)."""
    contracts = get_contracts()
    return {
        "props": sorted(contracts.props.values()),
        "voxels": sorted(contracts.voxels.values()),
        "landmarks": sorted(contracts.landmarks.keys()),
        "objective_types": sorted(ENGINE_OBJECTIVE_TYPES),
    }


@router.post("/activate")
def activate(req: ActivateRequest) -> dict[str, Any]:
    """Teacher approval: marks the quest approved and makes it the one the game fetches at its next safe sync."""
    if not req.quest_id and req.quest is None:
        raise HTTPException(status_code=422, detail="provide quest_id or quest")
    try:
        return quest_service.activate_quest(quest_id=req.quest_id, quest=req.quest)
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"quest not found: {req.quest_id}") from exc


@router.get("/active")
def get_active(student_uuid: str | None = Query(None, max_length=64), session: Session = Depends(current_session)) -> dict[str, Any]:
    """Polled by the game only at startup and safe transitions (option A).

    With ``student_uuid`` the student's oldest unfinished assignment wins; otherwise the global
    active quest; otherwise the bundled sample.
    """
    if session.role not in {"student", "student_lab"}:
        raise HTTPException(status_code=403, detail="student session required")
    if not session.school_id or get_platform_service().entitlements(session.school_id).get("status") != "ACTIVE":
        raise HTTPException(status_code=403, detail="school access is suspended or expired")
    student = get_storage().resolve_student(session.subject_id)
    if not student or not student.get("student_uuid"):
        raise HTTPException(status_code=401, detail="student identity is unavailable")
    # Ignore any client-supplied UUID; the bearer session is the source of truth.
    return quest_service.get_active(student_uuid=str(student["student_uuid"]))


@router.post("/active")
def set_active_legacy(quest: dict[str, Any]) -> dict[str, Any]:
    """Legacy endpoint kept for older tooling: validates, stores and activates a full quest document."""
    try:
        return quest_service.activate_quest(quest=quest)
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc


@router.get("/{quest_id}")
def get_quest(quest_id: str) -> dict[str, Any]:
    record = get_storage().get_quest(quest_id)
    if record is None:
        raise HTTPException(status_code=404, detail="quest not found")
    return {**record, "review": quest_service.review_fields(record["quest"])}


@router.put("/{quest_id}")
def edit_quest(quest_id: str, req: EditRequest) -> dict[str, Any]:
    """Review & Edit modal: title, core concept, sign story_text, hints, difficulty (re-validated + repaired)."""
    try:
        return quest_service.edit_quest(quest_id, req.model_dump())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="quest not found") from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/{quest_id}/approve")
def approve_quest(quest_id: str) -> dict[str, Any]:
    try:
        return quest_service.approve_quest(quest_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="quest not found") from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc


@router.post("/{quest_id}/assign")
def assign_quest(quest_id: str, req: AssignRequest) -> dict[str, Any]:
    """"✅ اعتماد وإسناد": approve + bulk class and/or individual student assignment."""
    if get_storage().get_quest(quest_id) is None:
        raise HTTPException(status_code=404, detail="quest not found")
    try:
        return quest_service.assign_quest(
            quest_id,
            classroom_ids=req.classroom_ids,
            student_ids=req.student_ids,
            reason=req.reason,
            make_global_active=req.make_global_active,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/{quest_id}/assignments/{assignment_id}")
def unassign(quest_id: str, assignment_id: int) -> dict[str, Any]:
    storage = get_storage()
    if not any(a["assignment_id"] == assignment_id for a in storage.assignments_for_quest(quest_id)):
        raise HTTPException(status_code=404, detail="assignment not found")
    storage.delete_assignment(assignment_id)
    record = storage.get_quest(quest_id) or {}
    return {"deleted": assignment_id, "badge": record.get("badge"), "assignments": record.get("assignments", [])}


@router.delete("/{quest_id}")
def delete_quest(quest_id: str) -> dict[str, Any]:
    try:
        quest_service.delete_quest(quest_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="quest not found") from exc
    return {"deleted": quest_id}
