from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from app.services import analytics, quest_service
from app.services.skills import compute_skills
from app.services.storage import get_storage

telemetry_router = APIRouter(prefix="/telemetry", tags=["telemetry"])
students_router = APIRouter(prefix="/students", tags=["students"])

_UUID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
MAX_BATCH = 500


class TelemetryEvent(BaseModel):
    student_uuid: str
    event_type: str = Field(min_length=1, max_length=64)
    quest_id: str | None = Field(default=None, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    client_ts: float | None = None

    @field_validator("student_uuid")
    @classmethod
    def _anon_uuid(cls, value: str) -> str:
        # Only opaque anonymous identifiers are accepted from the game (no names/emails).
        if not _UUID_RE.match(value):
            raise ValueError("student_uuid must be an opaque anonymous id")
        return value


class TelemetryBatch(BaseModel):
    events: list[TelemetryEvent] = Field(min_length=1, max_length=MAX_BATCH)


@telemetry_router.post("/event")
def post_event(body: dict[str, Any]) -> dict[str, Any]:
    """Accepts a single event or a batch ``{"events": [...]}`` flushed by the game after a quest."""
    try:
        events = TelemetryBatch(**body).events if "events" in body else [TelemetryEvent(**body)]
    except Exception as exc:  # pydantic ValidationError -> 422
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    stored = get_storage().add_events([e.model_dump() for e in events])
    return {"stored": stored}


@telemetry_router.get("/recent")
def recent(limit: int = Query(50, ge=1, le=500), student_uuid: str | None = None) -> dict[str, Any]:
    return {"events": get_storage().recent_events(limit, student_uuid)}


class LinkRequest(BaseModel):
    student_id: str
    student_uuid: str | None = None


class StudentCreate(BaseModel):
    display_name: str = Field(min_length=2, max_length=60)
    classroom_id: str | None = None
    avatar: str | None = Field(default=None, max_length=120)


class StudentUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=60)
    classroom_id: str | None = None
    avatar: str | None = Field(default=None, max_length=120)
    seat: int | None = Field(default=None, ge=1, le=99)


@students_router.get("")
def list_students(classroom_id: str | None = None) -> dict[str, Any]:
    storage = get_storage()
    roster = storage.roster(classroom_id)
    linked = {s["student_uuid"] for s in roster if s.get("student_uuid")}
    devices = storage.known_uuids()
    all_linked = {s["student_uuid"] for s in storage.roster() if s.get("student_uuid")}
    for student in roster:
        device = next((d for d in devices if d["student_uuid"] == student.get("student_uuid")), None)
        student["connected"] = device is not None
        student["last_seen"] = device["last_seen"] if device else None
    unlinked = [d for d in devices if d["student_uuid"] not in linked and d["student_uuid"] not in all_linked]
    return {"students": roster, "unlinked_devices": unlinked}


@students_router.post("")
def create_student(body: StudentCreate) -> dict[str, Any]:
    try:
        return {"student": get_storage().add_student(body.display_name, classroom_id=body.classroom_id, avatar=body.avatar)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="classroom not found") from exc


@students_router.post("/link")
def link_student(req: LinkRequest) -> dict[str, Any]:
    try:
        return {"student": get_storage().link_student(req.student_id, req.student_uuid)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="student not found") from exc


@students_router.put("/{student_id}")
def update_student(student_id: str, body: StudentUpdate) -> dict[str, Any]:
    try:
        return {"student": get_storage().update_student(student_id, body.model_dump())}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="student not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@students_router.delete("/{student_id}")
def delete_student(student_id: str) -> dict[str, Any]:
    try:
        get_storage().delete_student(student_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="student not found") from exc
    return {"deleted": student_id}


def _roster_student(student_id: str) -> dict[str, Any]:
    student = get_storage().resolve_student(student_id)
    if student is None:
        raise HTTPException(status_code=404, detail="student not found")
    return student


@students_router.get("/{student_id}/quests")
def student_quests(student_id: str) -> dict[str, Any]:
    """Game hub (QuestStoryHub tab 1): assigned quests with status جديدة / قيد التنفيذ / مكتملة and full documents."""
    if not _UUID_RE.match(student_id) and get_storage().resolve_student(student_id) is None:
        raise HTTPException(status_code=404, detail="student not found")
    return quest_service.student_quests(student_id)


@students_router.get("/{student_id}/recommendations")
def student_recommendations(student_id: str) -> dict[str, Any]:
    return analytics.recommendations(_roster_student(student_id))


@students_router.get("/{student_id}/report")
def student_report(student_id: str) -> dict[str, Any]:
    return analytics.student_report(_roster_student(student_id))


@students_router.get("/{student_id}/skills")
def student_skills(student_id: str) -> dict[str, Any]:
    """student_id may be a roster id (teacher view) or the anonymous game uuid."""
    storage = get_storage()
    student = storage.resolve_student(student_id)
    if student is not None:
        uuid = student.get("student_uuid")
    elif _UUID_RE.match(student_id):
        uuid = student_id
    else:
        raise HTTPException(status_code=404, detail="student not found")
    return {"student_id": student_id, "student_uuid": uuid, **compute_skills(uuid, storage)}
