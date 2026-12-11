"""School structure: grades, subjects, teacher profiles, classrooms (join codes), class analytics.

Game-facing endpoints (no PII leaves the server except first names on the seat picker):
    GET  /api/classrooms/join/{code}         -> classroom summary + seats
    POST /api/classrooms/join/{code}/claim   -> anonymous student_uuid for the chosen seat
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.services import analytics
from app.services.storage import ConflictError, get_storage

school_router = APIRouter(prefix="/school", tags=["school"])
teachers_router = APIRouter(prefix="/teachers", tags=["teachers"])
classrooms_router = APIRouter(prefix="/classrooms", tags=["classrooms"])


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} not found")


def _conflict(exc: ConflictError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


# ---- grades / subjects ------------------------------------------------------------------------------

class GradeBody(BaseModel):
    grade_id: str | None = Field(default=None, max_length=32)
    name: str = Field(min_length=2, max_length=80)
    code: str = Field(min_length=1, max_length=4)
    sort_order: int | None = None


class SubjectBody(BaseModel):
    subject_id: str | None = Field(default=None, max_length=32)
    name: str = Field(min_length=2, max_length=80)
    code: str = Field(min_length=2, max_length=6)
    color: str | None = Field(default=None, max_length=16)


@school_router.get("")
def school_catalog() -> dict[str, Any]:
    storage = get_storage()
    return {"grades": storage.grades(), "subjects": storage.subjects(), "teachers": storage.teachers()}


@school_router.get("/grades")
def list_grades() -> dict[str, Any]:
    return {"grades": get_storage().grades()}


@school_router.post("/grades")
def create_grade(body: GradeBody) -> dict[str, Any]:
    raise HTTPException(status_code=403, detail="grade levels are managed through the curated catalog")


@school_router.put("/grades/{grade_id}")
def update_grade(grade_id: str, body: GradeBody) -> dict[str, Any]:
    raise HTTPException(status_code=403, detail="grade levels are managed through the curated catalog")


@school_router.delete("/grades/{grade_id}")
def delete_grade(grade_id: str) -> dict[str, Any]:
    try:
        get_storage().delete_grade(grade_id)
    except ConflictError as exc:
        raise _conflict(exc) from exc
    except KeyError as exc:
        raise _not_found("grade") from exc
    return {"deleted": grade_id}


@school_router.get("/subjects")
def list_subjects() -> dict[str, Any]:
    return {"subjects": get_storage().subjects()}


@school_router.post("/subjects")
def create_subject(body: SubjectBody) -> dict[str, Any]:
    return {"subject": get_storage().save_subject(body.subject_id, body.name, body.code, body.color)}


@school_router.put("/subjects/{subject_id}")
def update_subject(subject_id: str, body: SubjectBody) -> dict[str, Any]:
    if get_storage().get_subject(subject_id) is None:
        raise _not_found("subject")
    return {"subject": get_storage().save_subject(subject_id, body.name, body.code, body.color)}


@school_router.delete("/subjects/{subject_id}")
def delete_subject(subject_id: str) -> dict[str, Any]:
    try:
        get_storage().delete_subject(subject_id)
    except ConflictError as exc:
        raise _conflict(exc) from exc
    except KeyError as exc:
        raise _not_found("subject") from exc
    return {"deleted": subject_id}


# ---- teachers -------------------------------------------------------------------------------------------

class TeacherBody(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=80)
    school_name: str | None = Field(default=None, max_length=120)
    subject_id: str | None = Field(default=None, max_length=32)
    avatar: str | None = Field(default=None, max_length=120)


@teachers_router.get("")
def list_teachers() -> dict[str, Any]:
    return {"teachers": get_storage().teachers()}


@teachers_router.post("")
def create_teacher(body: TeacherBody) -> dict[str, Any]:
    if not body.display_name:
        raise HTTPException(status_code=422, detail="display_name is required")
    return {"teacher": get_storage().save_teacher(None, body.model_dump())}


@teachers_router.get("/{teacher_id}")
def get_teacher(teacher_id: str) -> dict[str, Any]:
    storage = get_storage()
    teacher = storage.get_teacher(teacher_id)
    if teacher is None:
        raise _not_found("teacher")
    return {"teacher": teacher, "classrooms": storage.classrooms(teacher_id)}


@teachers_router.put("/{teacher_id}")
def update_teacher(teacher_id: str, body: TeacherBody) -> dict[str, Any]:
    if get_storage().get_teacher(teacher_id) is None:
        raise _not_found("teacher")
    return {"teacher": get_storage().save_teacher(teacher_id, body.model_dump())}


@teachers_router.delete("/{teacher_id}")
def delete_teacher(teacher_id: str) -> dict[str, Any]:
    try:
        get_storage().delete_teacher(teacher_id)
    except ConflictError as exc:
        raise _conflict(exc) from exc
    except KeyError as exc:
        raise _not_found("teacher") from exc
    return {"deleted": teacher_id}


# ---- classrooms -----------------------------------------------------------------------------------------

class ClassroomBody(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    grade_id: str | None = None
    subject_id: str | None = None
    section: str | None = Field(default=None, max_length=2)
    teacher_id: str | None = None


class StudentIn(BaseModel):
    display_name: str = Field(min_length=2, max_length=60)
    avatar: str | None = Field(default=None, max_length=120)


class StudentsBulk(BaseModel):
    students: list[StudentIn] = Field(min_length=1, max_length=60)


class ClaimBody(BaseModel):
    student_id: str = Field(min_length=1, max_length=32)


@classrooms_router.get("")
def list_classrooms(teacher_id: str | None = None) -> dict[str, Any]:
    return {"classrooms": get_storage().classrooms(teacher_id)}


@classrooms_router.post("")
def create_classroom(body: ClassroomBody) -> dict[str, Any]:
    if not body.grade_id or not body.subject_id:
        raise HTTPException(status_code=422, detail="grade_id and subject_id are required")
    try:
        return {"classroom": get_storage().save_classroom(None, body.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# Join endpoints are declared before /{classroom_id} so the literal segment wins.
@classrooms_router.get("/join/{join_code}")
def join_lookup(join_code: str) -> dict[str, Any]:
    storage = get_storage()
    room = storage.classroom_by_code(join_code)
    if room is None:
        raise _not_found("classroom")
    seats = [
        {
            "student_id": s["student_id"],
            "display_name": s["display_name"],
            "avatar": s.get("avatar"),
            "seat": s.get("seat"),
            "claimed": bool(s.get("student_uuid")),
        }
        for s in storage.roster(room["classroom_id"])
    ]
    public_room = {k: room.get(k) for k in ("classroom_id", "name", "join_code", "grade_name", "subject_name", "subject_code", "teacher_name", "section")}
    return {"classroom": public_room, "seats": seats}


@classrooms_router.post("/join/{join_code}/claim")
def join_claim(join_code: str, body: ClaimBody) -> dict[str, Any]:
    storage = get_storage()
    room = storage.classroom_by_code(join_code)
    if room is None:
        raise _not_found("classroom")
    student = storage.resolve_student(body.student_id)
    if student is None or student.get("classroom_id") != room["classroom_id"]:
        raise HTTPException(status_code=404, detail="seat not found in this classroom")
    claimed = storage.claim_seat(student["student_id"])
    return {
        "student_uuid": claimed["student_uuid"],
        "student": {k: claimed.get(k) for k in ("student_id", "display_name", "avatar", "seat")},
        "classroom": {k: room.get(k) for k in ("classroom_id", "name", "join_code", "subject_name", "grade_name")},
    }


@classrooms_router.get("/{classroom_id}")
def get_classroom(classroom_id: str) -> dict[str, Any]:
    storage = get_storage()
    room = storage.get_classroom(classroom_id)
    if room is None:
        raise _not_found("classroom")
    return {"classroom": room, "students": storage.roster(classroom_id)}


@classrooms_router.put("/{classroom_id}")
def update_classroom(classroom_id: str, body: ClassroomBody) -> dict[str, Any]:
    try:
        return {"classroom": get_storage().save_classroom(classroom_id, body.model_dump())}
    except KeyError as exc:
        raise _not_found("classroom") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@classrooms_router.delete("/{classroom_id}")
def delete_classroom(classroom_id: str) -> dict[str, Any]:
    try:
        get_storage().delete_classroom(classroom_id)
    except KeyError as exc:
        raise _not_found("classroom") from exc
    return {"deleted": classroom_id}


@classrooms_router.get("/{classroom_id}/students")
def classroom_students(classroom_id: str) -> dict[str, Any]:
    storage = get_storage()
    if storage.get_classroom(classroom_id) is None:
        raise _not_found("classroom")
    return {"students": storage.roster(classroom_id)}


@classrooms_router.post("/{classroom_id}/students")
def add_students(classroom_id: str, body: StudentsBulk) -> dict[str, Any]:
    storage = get_storage()
    if storage.get_classroom(classroom_id) is None:
        raise _not_found("classroom")
    created = [storage.add_student(s.display_name, classroom_id=classroom_id, avatar=s.avatar) for s in body.students]
    return {"created": created, "students": storage.roster(classroom_id)}


@classrooms_router.get("/{classroom_id}/overview")
def classroom_overview(classroom_id: str) -> dict[str, Any]:
    try:
        return analytics.classroom_overview(classroom_id)
    except KeyError as exc:
        raise _not_found("classroom") from exc


@classrooms_router.get("/{classroom_id}/report.csv")
def classroom_report_csv(classroom_id: str, download: bool = Query(True)) -> Response:
    try:
        text = analytics.classroom_csv(classroom_id)
    except KeyError as exc:
        raise _not_found("classroom") from exc
    room = get_storage().get_classroom(classroom_id) or {}
    filename = f"play2be_{room.get('join_code', classroom_id)}_report.csv"
    headers = {"Content-Disposition": f"{'attachment' if download else 'inline'}; filename*=UTF-8''{quote(filename)}"}
    return Response(content=text.encode("utf-8"), media_type="text/csv; charset=utf-8", headers=headers)
