"""Skill radar, class heatmap and guardian views under /api/v1 (tenant-scoped, no cross-school access)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.api.routes.platform import current_session, get_platform_service
from app.api.v1.deps import classroom_school, staff_context
from app.services import skills
from app.services.storage import get_storage

router = APIRouter(tags=["insights"])


def _student_skills(storage, student: dict[str, Any]) -> dict[str, Any]:
    result = skills.compute_skills(student["student_uuid"], storage)
    return {"student_id": student["student_id"], "display_name": student["display_name"], "avatar": student.get("avatar"),
            "radar": result["radar"], "skills": result["skills"], "mastery_pct": result["mastery_pct"],
            "completed_quests": result["completed_quests"], "quests": result["quests"], "stats": result["stats"]}


@router.get("/school/classrooms/{classroom_id}/skills")
def classroom_skills(classroom_id: str, ctx=Depends(staff_context)) -> dict[str, Any]:
    """Per-student 5-axis radar plus the class heatmap matrix (students x axes) and class average."""
    session, school_id = ctx
    if classroom_school(classroom_id) != school_id:
        raise HTTPException(status_code=404, detail="classroom not found")
    service = get_platform_service()
    if session.role == "teacher" and not service._teacher_can_access_class(session.subject_id, classroom_id):
        raise HTTPException(status_code=403, detail="teacher is not assigned to this classroom")
    storage = get_storage()
    students = [_student_skills(storage, s) for s in storage.roster(classroom_id)]
    axes = list(skills.SKILL_KEYS)
    average = {a: (round(sum(s["skills"][a] for s in students) / len(students), 1) if students else 0.0) for a in axes}
    heatmap = [{"student_id": s["student_id"], "display_name": s["display_name"], "values": {r["key"]: r["value"] for r in s["radar"]}} for s in students]
    labels = {r["key"]: r["label"] for s in students[:1] for r in s["radar"]} or dict(skills.SKILL_LABELS_AR)
    return {"classroom_id": classroom_id, "axes": axes, "labels": labels, "students": students, "heatmap": heatmap, "class_average": average}


@router.get("/guardian/children")
def guardian_children(session=Depends(current_session)) -> dict[str, Any]:
    """The approved guardian's linked child only: radar and completed-quest history."""
    if session.role != "guardian":
        raise HTTPException(status_code=403, detail="guardian session required")
    storage = get_storage()
    row = storage._one("SELECT student_id, status FROM platform_guardians WHERE guardian_id = ?", (session.subject_id,))
    if not row or row["status"] != "APPROVED":
        raise HTTPException(status_code=403, detail="guardian is not approved")
    student = storage._one("SELECT student_id, display_name, avatar, student_uuid FROM students WHERE student_id = ?", (row["student_id"],))
    if not student:
        raise HTTPException(status_code=404, detail="student not found")
    return {"children": [_student_skills(storage, student)]}
