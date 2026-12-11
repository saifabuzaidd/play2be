"""Teacher-facing analytics built on top of telemetry-only skills.

* ``classroom_overview``  - KPIs (avg mastery %, active students, quests completed) + struggling concepts.
* ``classroom_csv``       - UTF-8 (BOM) CSV class report that opens correctly in Excel with Arabic text.
* ``student_report``      - data for the printable student progress summary.
* ``recommendations``     - weakest-skill driven quest suggestions for individual assignment.
"""
from __future__ import annotations

import csv
import io
import time
from typing import Any

from app.services.contracts import SKILL_KEYS
from app.services.skills import SKILL_LABELS_AR, compute_skills, quest_progress
from app.services.storage import Storage, get_storage

ACTIVE_WINDOW_SEC = 7 * 24 * 3600
STRUGGLE_EVENTS = ("misconception_triggered", "error", "hint_shown", "hint_requested", "quest_failed")


def _concept_of(record: dict[str, Any] | None, quest_id: str) -> str:
    if not record:
        return quest_id
    quest = record.get("quest", {})
    feedback = quest.get("pedagogical_feedback", {})
    return (
        str(feedback.get("concept_tested") or "").strip()
        or str(quest.get("meta", {}).get("core_concept") or "").strip()
        or record.get("title")
        or quest_id
    )


def student_summary(student: dict[str, Any], storage: Storage | None = None) -> dict[str, Any]:
    storage = storage or get_storage()
    uuid = student.get("student_uuid")
    skills = compute_skills(uuid, storage)
    last_seen = storage.last_seen(uuid) if uuid else None
    return {
        **student,
        "joined": bool(uuid),
        "last_seen": last_seen,
        "active": bool(last_seen and time.time() - last_seen <= ACTIVE_WINDOW_SEC),
        "mastery_pct": skills["mastery_pct"],
        "radar": skills["radar"],
        "skills": skills["skills"],
        "stats": skills["stats"],
        "completed_count": len(skills["completed_quests"]),
        "completed_quests": skills["completed_quests"],
    }


def struggling_concepts(students: list[dict[str, Any]], storage: Storage | None = None, limit: int = 5) -> list[dict[str, Any]]:
    storage = storage or get_storage()
    concepts: dict[str, dict[str, Any]] = {}
    records: dict[str, dict[str, Any] | None] = {}
    for student in students:
        uuid = student.get("student_uuid")
        if not uuid:
            continue
        for event in storage.events_for(uuid, STRUGGLE_EVENTS):
            quest_id = event.get("quest_id") or ""
            if not quest_id:
                continue
            if quest_id not in records:
                records[quest_id] = storage.get_quest(quest_id)
            concept = _concept_of(records[quest_id], quest_id)
            entry = concepts.setdefault(
                concept,
                {"concept": concept, "errors": 0, "hints": 0, "failures": 0, "students": set(), "quests": set(), "items": {}},
            )
            kind = event["event_type"]
            if kind in ("misconception_triggered", "error"):
                entry["errors"] += 1
                item = str((event.get("payload") or {}).get("item_id") or "")
                if item:
                    entry["items"][item] = entry["items"].get(item, 0) + 1
            elif kind == "quest_failed":
                entry["failures"] += 1
            else:
                entry["hints"] += 1
            entry["students"].add(uuid)
            entry["quests"].add(quest_id)
    ranked = []
    for entry in concepts.values():
        score = entry["errors"] + 0.5 * entry["hints"] + 2 * entry["failures"]
        top_items = sorted(entry["items"].items(), key=lambda kv: -kv[1])[:3]
        ranked.append(
            {
                "concept": entry["concept"],
                "struggle_score": round(score, 1),
                "errors": entry["errors"],
                "hints": entry["hints"],
                "failures": entry["failures"],
                "students_affected": len(entry["students"]),
                "quest_ids": sorted(entry["quests"]),
                "common_mistakes": [{"item_id": k, "count": v} for k, v in top_items],
            }
        )
    ranked.sort(key=lambda r: (-r["struggle_score"], r["concept"]))
    return [r for r in ranked if r["struggle_score"] > 0][:limit]


def classroom_overview(classroom_id: str, storage: Storage | None = None) -> dict[str, Any]:
    storage = storage or get_storage()
    classroom = storage.get_classroom(classroom_id)
    if classroom is None:
        raise KeyError(classroom_id)
    roster = storage.roster(classroom_id)
    summaries = [student_summary(s, storage) for s in roster]
    count = len(summaries)
    avg_mastery = round(sum(s["mastery_pct"] for s in summaries) / count, 1) if count else 0.0
    skill_avgs = []
    for index, key in enumerate(SKILL_KEYS):
        values = [s["radar"][index]["value"] for s in summaries]
        skill_avgs.append({"key": key, "label": SKILL_LABELS_AR[key], "value": round(sum(values) / count, 1) if count else 0.0})
    assigned = storage._all(  # noqa: SLF001 - read-only helper query
        "SELECT DISTINCT quest_id FROM assignments WHERE classroom_id = ? OR student_id IN (SELECT student_id FROM students WHERE classroom_id = ?)",
        (classroom_id, classroom_id),
    )
    assigned_ids = [row["quest_id"] for row in assigned]
    quest_rows = []
    for quest_id in assigned_ids:
        record = storage.get_quest(quest_id)
        if record is None:
            continue
        done = sum(1 for s in summaries if quest_id in s["completed_quests"])
        quest_rows.append({"quest_id": quest_id, "title": record["title"], "completed_by": done, "class_size": count})
    return {
        "classroom": classroom,
        "kpis": {
            "avg_mastery_pct": avg_mastery,
            "active_students": sum(1 for s in summaries if s["active"]),
            "joined_students": sum(1 for s in summaries if s["joined"]),
            "student_count": count,
            "quests_completed": sum(s["completed_count"] for s in summaries),
            "assigned_quests": len(quest_rows),
        },
        "skill_averages": skill_avgs,
        "struggling_concepts": struggling_concepts(roster, storage),
        "students": summaries,
        "assigned_quests": quest_rows,
    }


CSV_HEADER = [
    "المقعد", "رقم الطالب", "اسم الطالب", "انضم للعبة", "آخر نشاط", "مهام مكتملة", "خطوات منجزة", "أخطاء", "تلميحات",
    "الدقة %", *[SKILL_LABELS_AR[k] for k in SKILL_KEYS], "الإتقان %",
]


def classroom_csv(classroom_id: str, storage: Storage | None = None) -> str:
    overview = classroom_overview(classroom_id, storage)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    room = overview["classroom"]
    writer.writerow(["تقرير الفصل", room["name"], "كود الانضمام", room["join_code"], "المادة", room.get("subject_name") or "", "الصف", room.get("grade_name") or ""])
    k = overview["kpis"]
    writer.writerow(["متوسط الإتقان %", k["avg_mastery_pct"], "طلاب نشطون", k["active_students"], "مهام مكتملة", k["quests_completed"]])
    writer.writerow([])
    writer.writerow(CSV_HEADER)
    for s in overview["students"]:
        last = time.strftime("%Y-%m-%d %H:%M", time.localtime(s["last_seen"])) if s["last_seen"] else "-"
        writer.writerow(
            [
                s.get("seat") or "",
                s["student_id"],
                s["display_name"],
                "نعم" if s["joined"] else "لا",
                last,
                s["completed_count"],
                s["stats"]["objectives_completed"],
                s["stats"]["misconceptions"],
                s["stats"]["hints_shown"],
                s["stats"]["accuracy_pct"],
                *[r["value"] for r in s["radar"]],
                s["mastery_pct"],
            ]
        )
    if overview["struggling_concepts"]:
        writer.writerow([])
        writer.writerow(["أكثر المفاهيم صعوبة", "درجة الصعوبة", "أخطاء", "تلميحات", "طلاب متأثرون"])
        for c in overview["struggling_concepts"]:
            writer.writerow([c["concept"], c["struggle_score"], c["errors"], c["hints"], c["students_affected"]])
    return "\ufeff" + buffer.getvalue()


def recommendations(student: dict[str, Any], storage: Storage | None = None, limit: int = 3) -> dict[str, Any]:
    storage = storage or get_storage()
    skills = compute_skills(student.get("student_uuid"), storage)
    weakest = min(skills["radar"], key=lambda r: (r["value"], SKILL_KEYS.index(r["key"])))
    done = set(skills["completed_quests"])
    assigned = {row["quest_id"] for row in storage.assignments_for_student(student)}
    classroom = storage.get_classroom(student["classroom_id"]) if student.get("classroom_id") else None
    candidates = []
    for quest in storage.list_quests():
        if quest["status"] != "approved" or quest["quest_id"] in done:
            continue
        reward = int((quest.get("skill_rewards") or {}).get(weakest["key"], 0))
        if reward <= 0:
            continue
        subject_bonus = 1 if classroom and quest.get("subject_id") == classroom.get("subject_id") else 0
        candidates.append(
            {
                "quest_id": quest["quest_id"],
                "title": quest["title"],
                "core_concept": quest.get("core_concept", ""),
                "difficulty": quest.get("difficulty"),
                "skill_reward": reward,
                "already_assigned": quest["quest_id"] in assigned,
                "_rank": (quest["quest_id"] in assigned, -subject_bonus, -reward, quest["title"]),
            }
        )
    candidates.sort(key=lambda c: c["_rank"])
    for c in candidates:
        c.pop("_rank")
    return {
        "student_id": student["student_id"],
        "weakest_skill": {"key": weakest["key"], "label": weakest["label"], "value": weakest["value"]},
        "reason": f"أضعف مهارة حاليًا هي «{weakest['label']}» ({weakest['value']}%) حسب أداء الطالب داخل اللعبة.",
        "quests": candidates[:limit],
    }


def student_report(student: dict[str, Any], storage: Storage | None = None) -> dict[str, Any]:
    storage = storage or get_storage()
    summary = student_summary(student, storage)
    classroom = storage.get_classroom(student["classroom_id"]) if student.get("classroom_id") else None
    history = []
    for entry in quest_progress(student.get("student_uuid"), storage).values():
        best = entry.get("best") or {}
        history.append(
            {
                "quest_id": entry["quest_id"],
                "title": entry["title"],
                "status": entry["status"],
                "attempts": entry["attempts"],
                "accuracy_pct": round(100 * best.get("accuracy", 0), 1) if best else None,
                "hints": best.get("hints") if best else entry["hints"],
                "errors": best.get("errors") if best else entry["errors"],
                "time_sec": best.get("time_sec") if best else None,
            }
        )
    strongest = max(summary["radar"], key=lambda r: r["value"]) if summary["radar"] else None
    return {
        "student": {k: summary[k] for k in ("student_id", "display_name", "avatar", "seat", "joined", "last_seen")},
        "classroom": classroom,
        "mastery_pct": summary["mastery_pct"],
        "radar": summary["radar"],
        "stats": summary["stats"],
        "history": history,
        "strongest_skill": strongest,
        "recommendation": recommendations(student, storage),
        "generated_at": time.time(),
    }
