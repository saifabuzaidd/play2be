"""Talent map aggregation from offline-buffered Godot telemetry (stealth assessment).

Skills are earned **only** from gameplay telemetry posted to ``POST /api/telemetry/event``.
Generating, approving or assigning a quest never changes a student's radar.

For every quest the student completes, each skill earns::

    points = base_reward × accuracy × hint_factor
    base_reward = skill_rewards[skill] from the server-side approved quest (0..15)
    accuracy    = objectives / (objectives + errors)          (errors = misconceptions + wrong actions)
    hint_factor = max(0.5, 1 − 0.1 × hints)                   (timed + requested hints)

Only the best attempt per quest counts (replays cannot inflate the map). Radar values are
``points / RADAR_FULL_SCALE`` as a percentage, so a brand-new student starts at 0 on every axis.
"""
from __future__ import annotations

from typing import Any

from app.services.contracts import SKILL_KEYS
from app.services.storage import Storage, get_storage

SKILL_LABELS_AR = {
    "engineering": "هندسة",
    "logic": "منطق",
    "creativity": "إبداع",
    "mathematics": "رياضيات",
    "planning": "تخطيط",
}
RADAR_FULL_SCALE = 45.0  # three flawless max-reward quests fill an axis
HINT_PENALTY = 0.1
MIN_HINT_FACTOR = 0.5
ERROR_EVENTS = ("misconception_triggered", "error")
HINT_EVENTS = ("hint_shown", "hint_requested")
TRACKED_EVENTS = ("quest_started", "objective_completed", "quest_completed", "quest_failed", *ERROR_EVENTS, *HINT_EVENTS)


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def accuracy_of(objectives: int, errors: int) -> float:
    objectives = max(1, objectives)
    return objectives / (objectives + max(0, errors))


def hint_factor_of(hints: int) -> float:
    return max(MIN_HINT_FACTOR, 1.0 - HINT_PENALTY * max(0, hints))


def radar_value(points: float) -> int:
    return int(min(100, round(points * 100.0 / RADAR_FULL_SCALE)))


def quest_progress(student_uuid: str | None, storage: Storage | None = None) -> dict[str, dict[str, Any]]:
    """Per-quest attempt history for one anonymous uuid, replayed from telemetry in arrival order."""
    storage = storage or get_storage()
    progress: dict[str, dict[str, Any]] = {}
    if not student_uuid:
        return progress
    documents: dict[str, dict[str, Any]] = {}

    def doc_for(quest_id: str) -> dict[str, Any]:
        if quest_id not in documents:
            record = storage.get_quest(quest_id) if quest_id else None
            documents[quest_id] = (record or {}).get("quest", {})
        return documents[quest_id]

    for event in storage.events_for(student_uuid, TRACKED_EVENTS):
        quest_id = event.get("quest_id") or ""
        if not quest_id:
            continue
        entry = progress.setdefault(
            quest_id,
            {
                "quest_id": quest_id,
                "status": "in_progress",
                "attempts": 0,
                "completions": 0,
                "failures": 0,
                "objectives_completed": 0,
                "errors": 0,
                "hints": 0,
                "best": None,
                "last_ts": None,
                "_current": {"objectives": 0, "errors": 0, "hints": 0},
            },
        )
        kind = event["event_type"]
        current = entry["_current"]
        entry["last_ts"] = event.get("received_at")
        if kind == "quest_started":
            entry["attempts"] += 1
            entry["_current"] = {"objectives": 0, "errors": 0, "hints": 0}
        elif kind == "objective_completed":
            current["objectives"] += 1
            entry["objectives_completed"] += 1
        elif kind in ERROR_EVENTS:
            current["errors"] += 1
            entry["errors"] += 1
        elif kind in HINT_EVENTS:
            current["hints"] += 1
            entry["hints"] += 1
        elif kind == "quest_failed":
            entry["failures"] += 1
            entry["_current"] = {"objectives": 0, "errors": 0, "hints": 0}
        elif kind == "quest_completed":
            payload = event.get("payload") or {}
            entry["completions"] += 1
            entry["attempts"] = max(entry["attempts"], entry["completions"])
            entry["status"] = "completed"
            document = doc_for(quest_id)
            # Server-side approved rewards win over anything the client sends.
            rewards = document.get("skill_rewards") or payload.get("skill_rewards") or {}
            objective_count = len(document.get("objectives", [])) or current["objectives"] or 1
            errors = max(current["errors"], _int(payload.get("errors")))
            hints = max(current["hints"], _int(payload.get("hints_used")))
            accuracy = accuracy_of(objective_count, errors)
            factor = hint_factor_of(hints)
            scores = {}
            for key in SKILL_KEYS:
                base = max(0, min(15, _int(rewards.get(key, 0))))
                scores[key] = round(base * accuracy * factor, 2)
            attempt = {
                "accuracy": round(accuracy, 3),
                "hint_factor": round(factor, 2),
                "errors": errors,
                "hints": hints,
                "time_sec": _int(payload.get("time_sec")),
                "scores": scores,
                "total": round(sum(scores.values()), 2),
            }
            if entry["best"] is None or attempt["total"] > entry["best"]["total"]:
                entry["best"] = attempt
            entry["_current"] = {"objectives": 0, "errors": 0, "hints": 0}
    for entry in progress.values():
        entry.pop("_current", None)
        title = doc_for(entry["quest_id"]).get("meta", {}).get("title")
        entry["title"] = title or entry["quest_id"]
    return progress


def compute_skills(student_uuid: str | None, storage: Storage | None = None) -> dict[str, Any]:
    storage = storage or get_storage()
    progress = quest_progress(student_uuid, storage)
    raw_points = {key: 0.0 for key in SKILL_KEYS}
    completed: list[str] = []
    totals = {"objectives_completed": 0, "misconceptions": 0, "hints_shown": 0}
    accuracies: list[float] = []
    for quest_id, entry in progress.items():
        totals["objectives_completed"] += entry["objectives_completed"]
        totals["misconceptions"] += entry["errors"]
        totals["hints_shown"] += entry["hints"]
        if entry["best"] is not None:
            completed.append(quest_id)
            accuracies.append(entry["best"]["accuracy"])
            for key in SKILL_KEYS:
                raw_points[key] += entry["best"]["scores"][key]
    points = {key: int(round(raw_points[key])) for key in SKILL_KEYS}
    radar = [
        {"key": key, "label": SKILL_LABELS_AR[key], "points": points[key], "value": radar_value(raw_points[key])}
        for key in SKILL_KEYS
    ]
    mastery = round(sum(r["value"] for r in radar) / len(radar), 1) if radar else 0.0
    totals["accuracy_pct"] = round(100.0 * sum(accuracies) / len(accuracies), 1) if accuracies else 0.0
    return {
        "skills": points,
        "radar": radar,
        "mastery_pct": mastery,
        "completed_quests": completed,
        "quests": list(progress.values()),
        "stats": totals,
        "scale": {"full_scale_points": RADAR_FULL_SCALE, "hint_penalty": HINT_PENALTY, "min_hint_factor": MIN_HINT_FACTOR},
    }
