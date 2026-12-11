"""Layer 2 - pedagogical lesson-to-quest author.

Builds the grade-constrained Arabic prompt, calls the Layer 3 router, applies deterministic auto-repair, enforces the DB curriculum
rules, validates against the canonical contracts and performs at most one bounded repair retry through ``contract_repair_ar.txt``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.services import config_store
from app.services.quest_validation import validate_quest

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
SOCRATIC = "ليه شايف إن «{item}» مناسب هنا؟ قارن خصائصه بالمطلوب في المهمة وبعدين قرّر."


class AuthorFailure(RuntimeError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _template(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def curriculum_context(storage, grade_id: str, subject_id: str) -> dict[str, Any]:
    rules = config_store.curriculum_rules(storage, grade_id, subject_id)
    if not rules:
        raise AuthorFailure([f"no curriculum rules for {grade_id}/{subject_id}"])
    rule = rules[0]
    grade = storage.get_grade(grade_id) or {}
    subject = storage.get_subject(subject_id) or {}
    return {
        "grade_id": grade_id, "subject_id": subject_id, "grade_name": grade.get("name", grade_id), "subject_name": subject.get("name", subject_id),
        "allowed_types": list(rule["allowed_objective_types"]), "landmarks": list(rule["landmark_ids"]), "assets": list(rule["asset_ids"]),
        "max_objectives": int(rule["max_objectives_per_quest"]), "time_limit_sec": int(rule["time_limit_minutes"]) * 60,
        "units": [{"unit_id": u["unit_id"], "title_ar": u["title_ar"]} for u in rule["units"]],
    }


def _fill(template: str, values: dict[str, str]) -> str:
    out = template
    for key, value in values.items():
        out = out.replace("{" + key + "}", value)
    return out


def build_author_prompt(ctx: dict[str, Any], lesson_text: str, difficulty: str | None) -> str:
    safe = lesson_text.replace("\\", "\\\\").replace('"', '\\"').strip()
    return _fill(_template("pedagogical_author_ar.txt"), {
        "GRADE_NAME": ctx["grade_name"], "GRADE_ID": ctx["grade_id"], "SUBJECT_NAME": ctx["subject_name"], "SUBJECT_ID": ctx["subject_id"],
        "DIFFICULTY": (difficulty or "MEDIUM").upper(), "MAX_OBJECTIVES": str(ctx["max_objectives"]), "TIME_LIMIT_SEC": str(ctx["time_limit_sec"]),
        "ALLOWED_TYPES": ", ".join(ctx["allowed_types"]), "LANDMARKS": ", ".join(ctx["landmarks"]), "ASSETS": ", ".join(ctx["assets"]),
        "UNITS": json.dumps(ctx["units"], ensure_ascii=False), "LESSON_TEXT": safe,
    })


def build_repair_prompt(ctx: dict[str, Any], quest: dict[str, Any], errors: list[str]) -> str:
    return _fill(_template("contract_repair_ar.txt"), {
        "GRADE_NAME": ctx["grade_name"], "GRADE_ID": ctx["grade_id"], "SUBJECT_NAME": ctx["subject_name"], "SUBJECT_ID": ctx["subject_id"],
        "ALLOWED_TYPES": ", ".join(ctx["allowed_types"]), "LANDMARKS": ", ".join(ctx["landmarks"]), "ASSETS": ", ".join(ctx["assets"]),
        "MAX_OBJECTIVES": str(ctx["max_objectives"]), "TIME_LIMIT_SEC": str(ctx["time_limit_sec"]),
        "ERRORS": "\n".join(f"- {e}" for e in errors[:20]), "PREVIOUS_JSON": json.dumps(quest, ensure_ascii=False),
    })


def _required_ids(quest: dict[str, Any]) -> set[str]:
    needed: set[str] = set()
    for objective in quest.get("objectives", []):
        payload = objective.get("payload") or {}
        for key in ("target_id", "target_voxel_id", "target_prop", "output_entity_id", "surface_voxel_required", "unit_id"):
            if payload.get(key):
                needed.add(str(payload[key]).lower())
    return needed


def auto_repair(quest: dict[str, Any], ctx: dict[str, Any]) -> list[str]:
    """Deterministic fixes applied before any retry. Returns human-readable notes of what changed."""
    notes: list[str] = []
    env = quest.setdefault("environment_setup", {})
    if env.get("landmark_id") not in ctx["landmarks"]:
        env["landmark_id"] = ctx["landmarks"][0]
        notes.append("landmark replaced with the first grade-allowed landmark")
    quest["objectives"] = (quest.get("objectives") or [])[: ctx["max_objectives"]]
    constraints = quest.setdefault("constraints", {})
    limit = constraints.get("time_limit_sec")
    if not isinstance(limit, (int, float)) or limit > ctx["time_limit_sec"]:
        constraints["time_limit_sec"] = ctx["time_limit_sec"]
        notes.append("time limit clamped to the grade limit")
    constraints.setdefault("allowed_zones", [env["landmark_id"]])
    needed = _required_ids(quest)
    allowed = {a.lower() for a in ctx["assets"]}
    forbidden = [f for f in (constraints.get("forbidden_items") or []) if str(f).lower() in allowed and str(f).lower() not in needed]
    if not forbidden:
        distractor = next((a for a in ctx["assets"] if a.lower() not in needed), None)
        if distractor:
            forbidden = [distractor]
            notes.append("intentional distractor added to forbidden_items")
    constraints["forbidden_items"] = forbidden
    feedback = quest.setdefault("pedagogical_feedback", {})
    mmap = feedback.setdefault("misconceptions_map", {})
    for item in forbidden:
        if not str(mmap.get(item, "")).strip():
            mmap[item] = SOCRATIC.format(item=item)
            notes.append(f"Socratic hint added for {item}")
    if len(quest.get("hints") or []) < 2:
        quest["hints"] = list(quest.get("hints") or []) + [
            {"trigger_time_sec": 30, "text": "ابدأ بقراءة اللوحة كويس، إيه الفكرة الأساسية فيها؟"},
            {"trigger_time_sec": 90, "text": "راجع الهدف الحالي: إيه اللي ناقصك عشان تكمّله؟"},
        ][len(quest.get("hints") or []):]
        notes.append("progressive Socratic hints completed")
    skills = quest.setdefault("skill_rewards", {})
    for axis in ("engineering", "logic", "creativity", "mathematics", "planning"):
        skills.setdefault(axis, 0)
    return notes


def check(quest: dict[str, Any], ctx: dict[str, Any], storage) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    try:
        config_store.enforce_curriculum(quest, ctx["grade_id"], storage=storage, subject_id=ctx["subject_id"])
    except config_store.CurriculumViolation as violation:
        return None, None, list(violation.problems)
    normalized, report = validate_quest(quest)
    if not report.ok:
        return None, report.as_dict(), list(report.errors)
    return normalized, report.as_dict(), []


async def author_quest(router, storage, lesson_text: str, *, grade_id: str, subject_id: str, difficulty: str | None = None,
                       school_id: str | None = None) -> dict[str, Any]:
    ctx = curriculum_context(storage, grade_id, subject_id)
    attempts: list[dict[str, Any]] = []
    prompt = build_author_prompt(ctx, lesson_text, difficulty)
    last_errors: list[str] = []
    for attempt in (1, 2):
        answer = await router.complete(prompt, school_id=school_id, kind="quest_author" if attempt == 1 else "quest_repair")
        quest = answer["json"]
        notes = auto_repair(quest, ctx)
        normalized, report, errors = check(quest, ctx, storage)
        attempts.append({"attempt": attempt, "provider": answer["provider_id"], "errors": errors, "repairs": notes})
        if not errors:
            if difficulty:
                normalized.setdefault("meta", {})["complexity_level"] = difficulty.upper()
            return {"quest": normalized, "report": report, "attempts": attempts, "provider_id": answer["provider_id"], "model": answer["model"]}
        last_errors = errors
        prompt = build_repair_prompt(ctx, quest, errors)
    raise AuthorFailure(last_errors)
