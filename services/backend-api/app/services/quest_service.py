"""Quest lifecycle: generate (Gemini) -> validate -> archive/draft -> teacher approve/activate -> game fetch."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.services.gemini_client import GeminiClient, GeminiError
from app.services.quest_validation import QuestValidationError, ValidationReport, validate_quest
from app.services.skills import quest_progress
from app.services import config_store
from app.services.storage import Storage, get_storage

PROMPT_PLACEHOLDER = "{{TEACHER_LESSON_TEXT}}"
_SAFE_FILE_RE = re.compile(r"[^a-z0-9_]+")
DIFFICULTIES = ("EASY", "MEDIUM", "HARD")


class ActiveQuestCache:
    """RAM copy of the active quest so GET /api/quests/active never touches disk on the hot path."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._quest: dict[str, Any] | None = None
        self._version = 0

    def set(self, quest: dict[str, Any], version: int) -> None:
        with self._lock:
            self._quest = json.loads(json.dumps(quest))
            self._version = version

    def get(self) -> tuple[dict[str, Any] | None, int]:
        with self._lock:
            return (json.loads(json.dumps(self._quest)) if self._quest else None), self._version

    def clear(self) -> None:
        with self._lock:
            self._quest, self._version = None, 0


active_cache = ActiveQuestCache()


def load_prompt_template(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    template = settings.prompt_path.read_text(encoding="utf-8")
    if PROMPT_PLACEHOLDER not in template:
        raise RuntimeError(f"prompt template is missing {PROMPT_PLACEHOLDER}")
    return template


def build_prompt(lesson_text: str, settings: Settings | None = None) -> str:
    # Escape quotes so the lesson cannot break out of the quoted slot in the prompt.
    safe = lesson_text.replace("\\", "\\\\").replace('"', '\\"').strip()
    return load_prompt_template(settings).replace(PROMPT_PLACEHOLDER, safe)


def archive_quest(quest: dict[str, Any], settings: Settings | None = None) -> Path:
    settings = settings or get_settings()
    settings.archive_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    name = _SAFE_FILE_RE.sub("_", quest.get("quest_id", "quest").lower()) or "quest"
    path = settings.archive_dir / f"{stamp}_{name}.json"
    path.write_text(json.dumps(quest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_sample_quest(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    raw = json.loads(settings.sample_quest_path.read_text(encoding="utf-8"))
    quest, report = validate_quest(raw)
    if not report.ok:  # pragma: no cover - guarded by tests
        raise RuntimeError(f"bundled sample quest is invalid: {report.errors}")
    return quest


def generate_quest(
    lesson_text: str,
    *,
    student_id: str | None = None,
    subject_id: str | None = None,
    grade_id: str | None = None,
    difficulty: str | None = None,
    teacher_id: str | None = None,
    school_id: str | None = None,
    client: GeminiClient | None = None,
    storage: Storage | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    storage = storage or get_storage()
    client = client or GeminiClient(settings)
    context_lines = []
    if not subject_id or not grade_id:
        raise ValueError("subject_id and grade_id are required for curriculum-aligned generation")
    subject = storage.get_subject(subject_id) if subject_id else None
    grade = storage.get_grade(grade_id) if grade_id else None
    if subject is None:
        raise ValueError("unknown subject_id")
    if grade is None:
        raise ValueError("grade_id is not an active permitted grade level")
    if subject:
        context_lines.append(f"المادة: {subject['name']}")
    if grade:
        context_lines.append(f"الصف الدراسي: {grade['name']}")
    if difficulty and difficulty.upper() in DIFFICULTIES:
        context_lines.append(f"مستوى الصعوبة المطلوب (complexity_level): {difficulty.upper()}")
    lesson_for_prompt = lesson_text if not context_lines else lesson_text + " — " + "، ".join(context_lines)
    prompt = build_prompt(lesson_for_prompt, settings)

    attempts: list[dict[str, Any]] = []
    quest: dict[str, Any] = {}
    report = ValidationReport()
    for attempt in range(2):
        raw = client.generate_json(prompt)
        curriculum_problems: list[str] = []
        if grade_id:
            try:
                _check_curriculum(raw, grade_id, subject_id, storage)
            except config_store.CurriculumViolation as violation:
                if attempt == 1:
                    raise
                curriculum_problems = list(violation.problems)
        if curriculum_problems:
            report = ValidationReport()
            report.errors.extend(curriculum_problems)
            attempts.append({"attempt": attempt + 1, "errors": report.errors})
        else:
            quest, report = validate_quest(raw)
            attempts.append({"attempt": attempt + 1, "errors": report.errors})
            if report.ok:
                break
        # One corrective retry carrying the exact validator feedback.
        prompt = (
            build_prompt(lesson_for_prompt, settings)
            + "\n\n### VALIDATION FEEDBACK FROM THE PREVIOUS ATTEMPT (fix every item, keep all other rules):\n- "
            + "\n- ".join(report.errors[:15])
        )
    if not report.ok:
        raise QuestValidationError(report)

    if difficulty and difficulty.upper() in DIFFICULTIES:
        quest.setdefault("meta", {})["complexity_level"] = difficulty.upper()
    archive_path = archive_quest(quest, settings)
    storage.upsert_quest(
        quest,
        status="draft",
        source="gemini",
        report=report.as_dict(),
        lesson_text=lesson_text,
        student_id=student_id,
        subject_id=subject_id,
        grade_id=grade_id,
        teacher_id=teacher_id,
        school_id=school_id,
    )
    return {
        "quest": quest,
        "status": "draft",
        "report": report.as_dict(),
        "attempts": attempts,
        "archive_file": archive_path.name,
    }


def _check_curriculum(raw: dict[str, Any], grade_id: str, subject_id: str | None, storage: Storage) -> None:
    """Grade-curriculum gate that runs before structural validation (CurriculumViolation -> HTTP 422)."""
    config_store.enforce_curriculum(raw, grade_id, storage=storage, subject_id=subject_id)


def import_quest(
    raw: dict[str, Any],
    *,
    source: str = "import",
    storage: Storage | None = None,
    subject_id: str | None = None,
    grade_id: str | None = None,
    teacher_id: str | None = None,
    school_id: str | None = None,
) -> dict[str, Any]:
    storage = storage or get_storage()
    if grade_id:
        _check_curriculum(raw, grade_id, subject_id, storage)
    quest, report = validate_quest(raw)
    if not report.ok:
        raise QuestValidationError(report)
    storage.upsert_quest(
        quest, status="draft", source=source, report=report.as_dict(), subject_id=subject_id, grade_id=grade_id,
        teacher_id=teacher_id, school_id=school_id,
    )
    return {"quest": quest, "status": "draft", "report": report.as_dict()}


def activate_quest(
    *, quest_id: str | None = None, quest: dict[str, Any] | None = None, storage: Storage | None = None
) -> dict[str, Any]:
    storage = storage or get_storage()
    report: dict[str, Any] = {}
    if quest is not None:
        normalized, rep = validate_quest(quest)
        if not rep.ok:
            raise QuestValidationError(rep)
        storage.upsert_quest(normalized, status="approved", source="import", report=rep.as_dict())
        quest_id = normalized["quest_id"]
        report = rep.as_dict()
    if not quest_id:
        raise KeyError("quest_id")
    record = storage.get_quest(quest_id)
    if record is None:
        raise KeyError(quest_id)
    # Re-validate the stored document: contracts may have changed since it was drafted.
    normalized, rep = validate_quest(record["quest"])
    if not rep.ok:
        raise QuestValidationError(rep)
    storage.upsert_quest(normalized, status="approved", source=record["source"], report=rep.as_dict())
    version = storage.activate(quest_id)
    active_cache.set(normalized, version)
    return {"quest": normalized, "status": "approved", "version": version, "report": report or rep.as_dict()}


def get_active(
    storage: Storage | None = None, settings: Settings | None = None, *, student_uuid: str | None = None
) -> dict[str, Any]:
    """Next quest for the game: the student's oldest unfinished assignment, else the global active quest, else the sample."""
    storage = storage or get_storage()
    if student_uuid:
        assigned = next_assigned_quest(student_uuid, storage)
        if assigned is not None:
            return assigned
    quest, version = active_cache.get()
    if quest is None:
        pointer = storage.get_active_pointer()
        if pointer:
            record = storage.get_quest(pointer["quest_id"])
            if record:
                active_cache.set(record["quest"], pointer["version"])
                quest, version = active_cache.get()
    if quest is not None:
        return {"quest": quest, "source": "active", "version": version}
    return {"quest": load_sample_quest(settings), "source": "sample", "version": 0}


# ---- Level 2 human-in-the-loop: review / edit / approve / assign ------------------------------------

def _story_objective(quest: dict[str, Any]) -> dict[str, Any] | None:
    return next((o for o in quest.get("objectives", []) if o.get("type") == "DISCOVER_SIGN"), None)


def review_fields(quest: dict[str, Any]) -> dict[str, Any]:
    """The teacher-editable surface of a quest, as shown in the review modal."""
    meta = quest.get("meta", {})
    story = _story_objective(quest)
    return {
        "title": meta.get("title", ""),
        "core_concept": meta.get("core_concept", ""),
        "story_text": (story or {}).get("payload", {}).get("story_text", ""),
        "hints": [{"trigger_time_sec": h.get("trigger_time_sec", 0), "text": h.get("text", "")} for h in quest.get("hints", [])],
        "difficulty": meta.get("complexity_level", "MEDIUM"),
        "success_message": quest.get("pedagogical_feedback", {}).get("global_success_message", ""),
    }


def apply_edits(quest: dict[str, Any], edits: dict[str, Any]) -> dict[str, Any]:
    doc = json.loads(json.dumps(quest))
    meta = doc.setdefault("meta", {})
    feedback = doc.setdefault("pedagogical_feedback", {})
    if edits.get("title") is not None:
        title = str(edits["title"]).strip()
        if title:
            meta["title"] = title
            doc["title"] = title
    if edits.get("core_concept") is not None:
        old = meta.get("core_concept", "")
        meta["core_concept"] = str(edits["core_concept"]).strip()
        if not feedback.get("concept_tested") or feedback.get("concept_tested") == old:
            feedback["concept_tested"] = meta["core_concept"]
    if edits.get("difficulty") is not None:
        level = str(edits["difficulty"]).upper()
        if level not in DIFFICULTIES:
            raise ValueError("difficulty must be EASY, MEDIUM or HARD")
        meta["complexity_level"] = level
    if edits.get("success_message") is not None and str(edits["success_message"]).strip():
        feedback["global_success_message"] = str(edits["success_message"]).strip()
    if edits.get("story_text") is not None:
        text = str(edits["story_text"]).strip()
        story = _story_objective(doc)
        if story is not None:
            payload = story.setdefault("payload", {})
            payload["story_text"] = text
            for step in payload.get("sequence_list") or []:
                if isinstance(step, dict):
                    step["story_text"] = text
                    break
        elif text:
            # The teacher wrote a story: open the quest with a readable sign (validator injects the spawn).
            doc.setdefault("objectives", []).insert(
                0,
                {
                    "objective_id": "story_sign",
                    "type": "DISCOVER_SIGN",
                    "title": "اقرأ لافتة القصة",
                    "description": "روح للافتة واقرأ الحكاية قبل ما تبدأ.",
                    "payload": {"sign_id": "sign", "story_text": text},
                },
            )
    if edits.get("hints") is not None:
        hints = []
        for index, hint in enumerate(edits["hints"]):
            if isinstance(hint, str):
                hint = {"text": hint, "trigger_time_sec": 60 * (index + 1)}
            if isinstance(hint, dict) and str(hint.get("text", "")).strip():
                hints.append({"trigger_time_sec": float(hint.get("trigger_time_sec") or 60 * (index + 1)), "text": str(hint["text"]).strip()})
        doc["hints"] = hints
    return doc


def edit_quest(quest_id: str, edits: dict[str, Any], storage: Storage | None = None) -> dict[str, Any]:
    storage = storage or get_storage()
    record = storage.get_quest(quest_id)
    if record is None:
        raise KeyError(quest_id)
    base = edits.get("quest") if isinstance(edits.get("quest"), dict) else record["quest"]
    base = dict(base)
    base["quest_id"] = quest_id  # the id is the library key and cannot be renamed by an edit
    edited = apply_edits(base, edits)
    effective_grade = edits.get("grade_id") or record.get("grade_id")
    if effective_grade:
        _check_curriculum(edited, effective_grade, edits.get("subject_id") or record.get("subject_id"), storage)
    normalized, report = validate_quest(edited)
    if not report.ok:
        raise QuestValidationError(report)
    storage.upsert_quest(
        normalized,
        status=record["status"],
        source=record["source"],
        report=report.as_dict(),
        subject_id=edits.get("subject_id"),
        grade_id=edits.get("grade_id"),
    )
    if (storage.get_active_pointer() or {}).get("quest_id") == quest_id:
        active_cache.set(normalized, storage.get_active_pointer()["version"])
    updated = storage.get_quest(quest_id) or {}
    return {**updated, "review": review_fields(normalized)}


def approve_quest(quest_id: str, storage: Storage | None = None) -> dict[str, Any]:
    storage = storage or get_storage()
    record = storage.get_quest(quest_id)
    if record is None:
        raise KeyError(quest_id)
    normalized, report = validate_quest(record["quest"])
    if not report.ok:
        raise QuestValidationError(report)
    storage.upsert_quest(normalized, status="approved", source=record["source"], report=report.as_dict())
    return storage.get_quest(quest_id) or {}


def assign_quest(
    quest_id: str,
    *,
    classroom_ids: list[str] | None = None,
    student_ids: list[str] | None = None,
    reason: str | None = None,
    make_global_active: bool = False,
    storage: Storage | None = None,
) -> dict[str, Any]:
    """Approve (if needed) and assign to whole classes and/or individual students ("✅ اعتماد وإسناد")."""
    storage = storage or get_storage()
    classroom_ids = [c for c in (classroom_ids or []) if c]
    student_ids = [s for s in (student_ids or []) if s]
    if not classroom_ids and not student_ids and not make_global_active:
        raise ValueError("choose at least one classroom or student")
    for cid in classroom_ids:
        if storage.get_classroom(cid) is None:
            raise LookupError(f"classroom not found: {cid}")
    for sid in student_ids:
        if storage.resolve_student(sid) is None:
            raise LookupError(f"student not found: {sid}")
    approve_quest(quest_id, storage)
    created = 0
    for cid in classroom_ids:
        created += int(storage.add_assignment(quest_id, classroom_id=cid, reason=reason or "class"))
    for sid in student_ids:
        student = storage.resolve_student(sid) or {}
        created += int(storage.add_assignment(quest_id, student_id=student.get("student_id", sid), reason=reason or "individual"))
    version = None
    if make_global_active:
        version = activate_quest(quest_id=quest_id, storage=storage)["version"]
    record = storage.get_quest(quest_id) or {}
    return {"quest_id": quest_id, "created": created, "assignments": record.get("assignments", []), "badge": record.get("badge"), "version": version}


def delete_quest(quest_id: str, storage: Storage | None = None) -> None:
    storage = storage or get_storage()
    was_active = (storage.get_active_pointer() or {}).get("quest_id") == quest_id
    storage.delete_quest(quest_id)
    if was_active:
        active_cache.clear()


# ---- templates (built-in sample/custom quests; work without a Gemini key) ------------------------------

def _template_files(settings: Settings | None = None) -> list[Path]:
    settings = settings or get_settings()
    files = [settings.sample_quest_path]
    seed_dir = settings.sample_quest_path.parent / "seed_quests"
    if seed_dir.is_dir():
        files.extend(sorted(seed_dir.glob("*.json")))
    return [f for f in files if f.is_file()]


def list_templates(settings: Settings | None = None) -> list[dict[str, Any]]:
    out = []
    for path in _template_files(settings):
        try:
            quest, report = validate_quest(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
        if not report.ok:
            continue
        meta = quest.get("meta", {})
        out.append(
            {
                "template_id": quest["quest_id"],
                "title": meta.get("title", quest["quest_id"]),
                "core_concept": meta.get("core_concept", ""),
                "difficulty": meta.get("complexity_level", "MEDIUM"),
                "objective_types": sorted({o["type"] for o in quest.get("objectives", [])}),
                "file": path.name,
            }
        )
    return out


def create_from_template(
    template_id: str,
    *,
    subject_id: str | None = None,
    grade_id: str | None = None,
    teacher_id: str | None = None,
    school_id: str | None = None,
    storage: Storage | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    for path in _template_files(settings):
        raw = json.loads(path.read_text(encoding="utf-8"))
        quest, report = validate_quest(raw)
        if report.ok and quest["quest_id"] == template_id:
            copy_doc = json.loads(json.dumps(raw))
            copy_doc["quest_id"] = f"{template_id}_{secrets.token_hex(2)}"
            return import_quest(copy_doc, source="template", storage=storage, subject_id=subject_id, grade_id=grade_id, teacher_id=teacher_id, school_id=school_id)
    raise KeyError(template_id)


# ---- student-facing (game) ------------------------------------------------------------------------------

STATUS_AR = {"new": "جديدة", "in_progress": "قيد التنفيذ", "completed": "مكتملة"}


def student_quests(student_uuid: str, storage: Storage | None = None) -> dict[str, Any]:
    """Teacher-assigned quests for the QuestStoryHub, including the full documents for offline caching."""
    storage = storage or get_storage()
    student = storage.resolve_student(student_uuid)
    if student is None:
        return {"student": None, "classroom": None, "quests": []}
    progress = quest_progress(student.get("student_uuid"), storage)
    classroom = storage.get_classroom(student["classroom_id"]) if student.get("classroom_id") else None
    subjects = {s["subject_id"]: s["name"] for s in storage.subjects()}
    quests = []
    for assignment in storage.assignments_for_student(student):
        record = storage.get_quest(assignment["quest_id"])
        if record is None or record["status"] != "approved":
            continue
        entry = progress.get(assignment["quest_id"])
        status = entry["status"] if entry else "new"
        subject_id = record.get("subject_id") or (classroom or {}).get("subject_id")
        quests.append(
            {
                "quest_id": record["quest_id"],
                "assignment_id": assignment["assignment_id"],
                "title": record["title"],
                "subject_id": subject_id,
                "subject_name": subjects.get(subject_id or "", ""),
                "difficulty": record.get("difficulty") or "MEDIUM",
                "core_concept": record.get("core_concept", ""),
                "status": status,
                "status_ar": STATUS_AR[status],
                "assigned_at": assignment["assigned_at"],
                "via": "classroom" if assignment.get("classroom_id") else "individual",
                "quest": record["quest"],
            }
        )
    public_student = {k: student.get(k) for k in ("student_id", "display_name", "avatar", "seat", "classroom_id")}
    return {"student": public_student, "classroom": classroom, "quests": quests}


def next_assigned_quest(student_uuid: str, storage: Storage | None = None) -> dict[str, Any] | None:
    listing = student_quests(student_uuid, storage)
    for entry in listing["quests"]:
        if entry["status"] != "completed":
            return {"quest": entry["quest"], "source": "assigned", "version": int(entry["assignment_id"])}
    return None


def seed_from_directory(directory: Path, storage: Storage | None = None) -> dict[str, Any]:
    """Import every valid *.json quest in a folder as a draft (used for the supplied tasks/)."""
    storage = storage or get_storage()
    summary: dict[str, Any] = {"imported": [], "rejected": []}
    for path in sorted(directory.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            result = import_quest(raw, source="seed", storage=storage)
            summary["imported"].append({"file": path.name, "quest_id": result["quest"]["quest_id"], "fixes": len(result["report"]["fixes"])})
        except (QuestValidationError, json.JSONDecodeError) as exc:
            errors = exc.report.errors if isinstance(exc, QuestValidationError) else [str(exc)]
            summary["rejected"].append({"file": path.name, "errors": errors[:5]})
    return summary


__all__ = [
    "GeminiError",
    "QuestValidationError",
    "activate_quest",
    "active_cache",
    "apply_edits",
    "approve_quest",
    "assign_quest",
    "build_prompt",
    "create_from_template",
    "delete_quest",
    "edit_quest",
    "generate_quest",
    "get_active",
    "import_quest",
    "list_templates",
    "load_sample_quest",
    "next_assigned_quest",
    "review_fields",
    "seed_from_directory",
    "student_quests",
]
