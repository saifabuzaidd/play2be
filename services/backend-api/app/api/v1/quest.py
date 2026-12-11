"""School-scoped quest authoring + the student's active quest. Every record is bound to the caller's school_id."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.routes.platform import _map_error, get_platform_service
from app.api.routes.quests import AssignRequest, EditRequest, GenerateRequest, TemplateRequest, GEMINI_MISSING_AR
from app.api.v1.deps import (
    assert_quest_owned,
    classroom_school,
    staff_context,
    student_context,
    student_school,
)
from app.services import ai_engine
from app.services import config_store, quest_service
from app.services.contracts import ENGINE_OBJECTIVE_TYPES, get_contracts
from app.services.gemini_client import GeminiError, GeminiNotConfigured
from app.services.quest_validation import QuestValidationError, validate_quest
from app.services.storage import get_storage

router = APIRouter(prefix="/quest", tags=["quest"])


def _validation_http(exc: QuestValidationError) -> HTTPException:
    return HTTPException(status_code=422, detail={"message": "quest failed validation", **exc.report.as_dict()})


def _curriculum_http(exc: config_store.CurriculumViolation) -> HTTPException:
    return HTTPException(status_code=422, detail={"message": "quest violates the grade curriculum", "problems": exc.problems})


class SynthRequest(BaseModel):
    grade_id: str = Field(min_length=1, max_length=32)
    subject_id: str = Field(min_length=1, max_length=32)
    unit_id: str | None = Field(default=None, max_length=64)
    variant: int = Field(default=0, ge=0, le=999)


@router.post("/synthesize")
def synthesize(req: SynthRequest, ctx=Depends(staff_context)) -> dict[str, Any]:
    """Layer 1: deterministic, zero-cost parametric quest from a DB curriculum unit (no AI credit consumed)."""
    session, school_id = ctx
    storage = get_storage()
    try:
        raw = ai_engine.synth_mod.synthesize(storage, req.grade_id, req.subject_id, req.unit_id, variant=req.variant)
        result = quest_service.import_quest(
            raw, source="synth", subject_id=req.subject_id, grade_id=req.grade_id,
            teacher_id=session.subject_id if session.role == "teacher" else None, school_id=school_id,
        )
    except config_store.CurriculumViolation as exc:
        raise _curriculum_http(exc) from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    except (ai_engine.synth_mod.SynthesisError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result["review"] = quest_service.review_fields(result["quest"])
    return result


@router.post("/generate")
def generate(req: GenerateRequest, ctx=Depends(staff_context)) -> dict[str, Any]:
    """Layer 2 + 3: AI lesson-to-quest authoring through the DB-driven provider router."""
    session, school_id = ctx
    storage = get_storage()
    if config_store.get_ai_mode(storage) == "ZERO_AI_EMERGENCY":
        raise HTTPException(status_code=503, detail={"message": "AI generation is disabled by the platform operator", "code": "ai_disabled"})
    if not req.subject_id or not req.grade_id:
        raise HTTPException(status_code=422, detail="subject_id and grade_id are required")
    service = get_platform_service()
    try:
        service.consume_ai_credit(school_id)  # atomic quota check + reservation
    except Exception as exc:
        raise _map_error(exc) from exc
    router_ = ai_engine.get_router(storage)
    try:
        authored = ai_engine.run_sync(
            ai_engine.author_mod.author_quest(router_, storage, req.lesson_text, grade_id=req.grade_id, subject_id=req.subject_id,
                                              difficulty=req.difficulty, school_id=school_id))
        quest = authored["quest"]
        archive = quest_service.archive_quest(quest)
        storage.upsert_quest(
            quest, status="draft", source="ai", report=authored["report"], lesson_text=req.lesson_text, student_id=req.student_id,
            subject_id=req.subject_id, grade_id=req.grade_id,
            teacher_id=session.subject_id if session.role == "teacher" else None, school_id=school_id,
        )
    except (ai_engine.router_mod.NoProviderAvailable, ai_engine.router_mod.AIDisabled) as exc:
        service.release_ai_credit(school_id)
        raise HTTPException(status_code=503, detail={"message": str(exc), "message_ar": GEMINI_MISSING_AR, "code": exc.code}) from exc
    except ai_engine.router_mod.BudgetExceeded as exc:
        service.release_ai_credit(school_id)
        raise HTTPException(status_code=503, detail={"message": str(exc), "code": exc.code}) from exc
    except ai_engine.author_mod.AuthorFailure as exc:
        service.release_ai_credit(school_id)
        raise HTTPException(status_code=422, detail={"message": "generated quest failed the grade contract after one repair attempt", "problems": exc.problems}) from exc
    except (ai_engine.router_mod.AIError, ValueError) as exc:
        service.release_ai_credit(school_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    result = {"quest": quest, "status": "draft", "report": authored["report"], "attempts": authored["attempts"],
              "provider_id": authored["provider_id"], "archive_file": archive.name}
    result["review"] = quest_service.review_fields(quest)
    result["entitlements"] = service.entitlements(school_id)
    return result


@router.post("/validate")
def validate(quest: dict[str, Any], ctx=Depends(staff_context)) -> dict[str, Any]:
    normalized, report = validate_quest(quest)
    return {"quest": normalized if report.ok else None, "report": report.as_dict()}


@router.post("")
def import_quest(
    quest: dict[str, Any],
    subject_id: str | None = None,
    grade_id: str | None = None,
    ctx=Depends(staff_context),
) -> dict[str, Any]:
    session, school_id = ctx
    try:
        result = quest_service.import_quest(
            quest,
            subject_id=subject_id,
            grade_id=grade_id,
            teacher_id=session.subject_id if session.role == "teacher" else None,
            school_id=school_id,
        )
    except config_store.CurriculumViolation as exc:
        raise _curriculum_http(exc) from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    result["review"] = quest_service.review_fields(result["quest"])
    return result


@router.get("")
def list_quests(
    search: str | None = Query(None, max_length=120),
    subject_id: str | None = None,
    grade_id: str | None = None,
    status: str | None = Query(None, pattern="^(draft|approved|active)$"),
    ctx=Depends(staff_context),
) -> dict[str, Any]:
    _, school_id = ctx
    quests = get_storage().list_quests(search=search, subject_id=subject_id, grade_id=grade_id, status=status, school_id=school_id)
    return {"quests": quests}


@router.get("/templates")
def list_templates(ctx=Depends(staff_context)) -> dict[str, Any]:
    return {"templates": quest_service.list_templates()}


@router.post("/from-template")
def from_template(req: TemplateRequest, ctx=Depends(staff_context)) -> dict[str, Any]:
    session, school_id = ctx
    try:
        result = quest_service.create_from_template(
            req.template_id,
            subject_id=req.subject_id,
            grade_id=req.grade_id,
            teacher_id=session.subject_id if session.role == "teacher" else None,
            school_id=school_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="template not found") from exc
    except config_store.CurriculumViolation as exc:
        raise _curriculum_http(exc) from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    result["review"] = quest_service.review_fields(result["quest"])
    return result


@router.get("/registry")
def registry(ctx=Depends(staff_context)) -> dict[str, Any]:
    contracts = get_contracts()
    return {
        "props": sorted(contracts.props.values()),
        "voxels": sorted(contracts.voxels.values()),
        "landmarks": sorted(contracts.landmarks.keys()),
        "objective_types": sorted(ENGINE_OBJECTIVE_TYPES),
    }


@router.get("/active")
def get_active(ctx=Depends(student_context)) -> dict[str, Any]:
    """Game poll: the student's oldest unfinished assignment, else the bundled sample. Identity comes from the bearer session."""
    _, student = ctx
    return quest_service.get_active(student_uuid=str(student["student_uuid"]))


@router.get("/{quest_id}")
def get_quest(quest_id: str, ctx=Depends(staff_context)) -> dict[str, Any]:
    record = assert_quest_owned(quest_id, ctx[1])
    return {**record, "review": quest_service.review_fields(record["quest"])}


@router.put("/{quest_id}")
def edit_quest(quest_id: str, req: EditRequest, ctx=Depends(staff_context)) -> dict[str, Any]:
    assert_quest_owned(quest_id, ctx[1])
    try:
        return quest_service.edit_quest(quest_id, req.model_dump())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="quest not found") from exc
    except config_store.CurriculumViolation as exc:
        raise _curriculum_http(exc) from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/{quest_id}/approve")
def approve_quest(quest_id: str, ctx=Depends(staff_context)) -> dict[str, Any]:
    assert_quest_owned(quest_id, ctx[1])
    try:
        return quest_service.approve_quest(quest_id)
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc


@router.post("/{quest_id}/assign")
def assign_quest(quest_id: str, req: AssignRequest, ctx=Depends(staff_context)) -> dict[str, Any]:
    session, school_id = ctx
    assert_quest_owned(quest_id, school_id)
    if req.make_global_active:
        raise HTTPException(status_code=403, detail="only the platform operator can make a quest globally active")
    service = get_platform_service()
    for classroom_id in req.classroom_ids:
        if classroom_school(classroom_id) != school_id:
            raise HTTPException(status_code=404, detail=f"classroom not found: {classroom_id}")
        if session.role == "teacher" and not service._teacher_can_access_class(session.subject_id, classroom_id):
            raise HTTPException(status_code=403, detail="classroom is not assigned to this teacher")
    for student_id in req.student_ids:
        if student_school(student_id) != school_id:
            raise HTTPException(status_code=404, detail=f"student not found: {student_id}")
    try:
        return quest_service.assign_quest(
            quest_id,
            classroom_ids=req.classroom_ids,
            student_ids=req.student_ids,
            reason=req.reason,
            make_global_active=False,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except QuestValidationError as exc:
        raise _validation_http(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/{quest_id}/assignments/{assignment_id}")
def unassign(quest_id: str, assignment_id: int, ctx=Depends(staff_context)) -> dict[str, Any]:
    assert_quest_owned(quest_id, ctx[1])
    storage = get_storage()
    if not any(a["assignment_id"] == assignment_id for a in storage.assignments_for_quest(quest_id)):
        raise HTTPException(status_code=404, detail="assignment not found")
    storage.delete_assignment(assignment_id)
    record = storage.get_quest(quest_id) or {}
    return {"deleted": assignment_id, "badge": record.get("badge"), "assignments": record.get("assignments", [])}


@router.delete("/{quest_id}")
def delete_quest(quest_id: str, ctx=Depends(staff_context)) -> dict[str, Any]:
    assert_quest_owned(quest_id, ctx[1])
    quest_service.delete_quest(quest_id)
    return {"deleted": quest_id}
