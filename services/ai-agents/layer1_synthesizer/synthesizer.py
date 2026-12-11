"""Layer 1 - deterministic parametric quest synthesizer ($0, no network, well under 10 ms).

Builds a contract-valid quest from a curriculum unit stored in the DB (``curriculum_rules.units``) and the canonical
``prefab_registry.json``. Every mechanic comes from the rule's ``allowed_objective_types``; assets, landmarks, limits and the
Arabic unit titles all come from the database, so there is no hardcoded business data here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.services import config_store

_REGISTRY: dict[str, set[str]] | None = None


def _registry() -> dict[str, set[str]]:
    global _REGISTRY
    if _REGISTRY is None:
        doc = json.loads((get_settings().contracts_dir / "prefab_registry.json").read_text(encoding="utf-8-sig"))

        def ids(items):
            return {str(i.get("id") if isinstance(i, dict) else i).lower() for i in items}
        _REGISTRY = {"props": ids(doc["props"]), "voxels": ids(doc["voxels"])}
    return _REGISTRY


class SynthesisError(ValueError):
    pass


def _pools(rule: dict[str, Any], unit: dict[str, Any]) -> tuple[list[str], list[str]]:
    reg = _registry()
    pool = [a.lower() for a in (unit.get("asset_ids") or rule["asset_ids"])]
    voxels = [a for a in pool if a in reg["voxels"]]
    props = [a for a in pool if a in reg["props"] and a != "sign"]
    for extra in sorted(reg["voxels"]):
        if len(voxels) < 2 and extra not in voxels:
            voxels.append(extra)
    for extra in sorted(reg["props"]):
        if len(props) < 2 and extra not in props and extra != "sign":
            props.append(extra)
    return voxels, props


def _seed(unit_id: str, variant: int) -> int:
    return int(hashlib.sha256(f"{unit_id}:{variant}".encode()).hexdigest()[:8], 16)


def _build_objective(kind: str, v: list[str], p: list[str], story: str, n: int) -> dict[str, Any]:
    a, b = v[0], v[1]
    pa, pb = p[0], p[1]
    count = 2 + n % 2
    builders = {
        "DISCOVER_SIGN": lambda: {"sign_id": "sign", "story_text": story, "sequence_list": [{"sign_id": "sign", "story_text": story, "next_hint": "كمّل للهدف اللي بعده."}], "enforce_sequence": True},
        "HARVEST": lambda: {"target_id": a, "required_count": count},
        "CRAFT_COMBINE": lambda: {"output_entity_id": pb, "craft_station_prop": pa, "required_count": 1},
        "PROXIMITY_SETTLE": lambda: {"core_entity": "player", "proximity_rules": [{"target_entity": pa, "rule": "NEAR", "max_distance": 3.0}, {"target_entity": pb, "rule": "FAR", "max_distance": 6.0}]},
        "ROUTE_BUILD": lambda: {"unit_id": a, "max_allowed_units": 5, "required_length": 4, "start_entity": pa, "end_entity": pb},
        "PLACE_BIOME": lambda: {"target_prop": pb, "surface_voxel_required": a, "required_count": 1},
        "VOXEL_DIG": lambda: {"target_voxel_id": a, "expected_volume": 2, "min_depth_y": -1.5},
        "RATIO_BALANCE": lambda: {"target_inventory_ratios": [{"item_id": a, "ratio_parts": 1}, {"item_id": b, "ratio_parts": 2}]},
        "PLACE_VOXEL": lambda: {"target_voxel_id": a, "required_count": count},
        "GEOMETRY_BUILD": lambda: {"required_items": [{"id": a, "count": 8}], "geometry_rules": {"is_closed_shape": True, "expected_perimeter": 8}, "validation_error_text": "📐 الشكل لسه مش مقفول، كمّل الضلع الناقص."},
        "SORT_CLASSIFY": lambda: {"zones": [{"zone_id": "zone_a", "label": "المجموعة الأولى", "anchor_entity": pa, "anchor_index": 0, "radius": 2.5, "accepts": [a], "required_count": 1},
                                            {"zone_id": "zone_b", "label": "المجموعة التانية", "anchor_entity": pb, "anchor_index": 0, "radius": 2.5, "accepts": [b], "required_count": 1}]},
        "SEQUENCE_ORDER": lambda: {"mode": "ACTIVATE", "reset_on_error": True, "activation_radius": 3.5,
                                   "sequence": [{"step_id": "s1", "label": "الخطوة الأولى", "target_entity": pa, "anchor_index": 0}, {"step_id": "s2", "label": "الخطوة التانية", "target_entity": pb, "anchor_index": 0}]},
        "FLOW_CONNECT": lambda: {"source_entity": pa, "source_index": 0, "target_entity": pb, "target_index": 0, "unit_ids": [a], "estimated_units": 4, "max_units": 6},
        "MEASURE_BALANCE": lambda: {"mode": "EXACT", "zones": [{"zone_id": "zone_a", "label": "الأولى", "anchor_entity": pa, "anchor_index": 0, "radius": 2.5, "item_ids": [a], "target_count": 2},
                                                               {"zone_id": "zone_b", "label": "التانية", "anchor_entity": pb, "anchor_index": 0, "radius": 2.5, "item_ids": [b], "target_count": 2}]},
    }
    if kind not in builders:
        raise SynthesisError(f"no synthesizer builder for objective type {kind}")
    return {"type": kind, "title": kind, "description": "", "payload": builders[kind]()}


def synthesize(storage, grade_id: str, subject_id: str, unit_id: str | None = None, *, variant: int = 0) -> dict[str, Any]:
    rules = config_store.curriculum_rules(storage, grade_id, subject_id)
    if not rules:
        raise SynthesisError(f"no curriculum rules for {grade_id}/{subject_id}")
    rule = rules[0]
    units = rule["units"]
    unit = next((u for u in units if u["unit_id"] == unit_id), None) if unit_id else units[_seed(grade_id + subject_id, variant) % len(units)]
    if unit is None:
        raise SynthesisError(f"unknown unit {unit_id}")
    allowed = list(rule["allowed_objective_types"])
    wanted = [t for t in unit.get("objective_types", []) if t in allowed] or allowed
    kinds = list(dict.fromkeys(["DISCOVER_SIGN"] + wanted if "DISCOVER_SIGN" in allowed else wanted))[: int(rule["max_objectives_per_quest"])]
    voxels, props = _pools(rule, unit)
    landmark = (unit.get("landmark_ids") or rule["landmark_ids"])[0]
    story = f"{unit['title_ar']}: {unit['lesson_ar']}"
    objectives = []
    for i, kind in enumerate(kinds, 1):
        o = _build_objective(kind, voxels, props, story, _seed(unit["unit_id"], variant) + i)
        o["id"] = f"step_{i}_{kind.lower()}"
        o["title"] = f"{unit['title_ar']} - الخطوة {i}"
        o["description"] = unit["lesson_ar"]
        objectives.append(o)
    spawns = [{"entity_type": "PROP", "entity_id": "sign", "grid_position": {"x": 0, "y": 0, "z": 0}, "rotation_y": 0}]
    for idx, pid in enumerate(dict.fromkeys(props[:3])):
        spawns.append({"entity_type": "PROP", "entity_id": pid, "grid_position": {"x": 3 if idx % 2 == 0 else -3, "y": 0, "z": 1 + idx}, "rotation_y": 0})
    for idx, vid in enumerate(dict.fromkeys(voxels[:3])):
        spawns.append({"entity_type": "VOXEL", "entity_id": vid, "grid_position": {"x": 2 - idx * 2, "y": -1, "z": -2}, "rotation_y": 0})
    needed = {str(v).lower() for o in objectives for v in (o["payload"].get(k) for k in ("target_id", "target_voxel_id", "target_prop", "output_entity_id")) if v}
    distractor = next((a for a in rule["asset_ids"] if a.lower() not in needed and a.lower() not in {voxels[0], voxels[1]}), None) or next((a for a in sorted(_registry()["voxels"]) if a not in needed), "basalt")
    return {
        "quest_id": f"synth_{grade_id}_{subject_id}_{unit['unit_id']}_{variant}",
        "title": unit["title_ar"], "description": unit["lesson_ar"], "category": "MATERIAL_SCIENCE",
        "meta": {"title": unit["title_ar"], "category": "MATERIAL_SCIENCE", "complexity_level": "EASY" if int(unit.get("difficulty", 1)) <= 1 else "MEDIUM",
                 "core_concept": unit["lesson_ar"], "icon_id": "icon_default", "grade_id": grade_id, "subject_id": subject_id},
        "skill_rewards": {"engineering": 4, "logic": 5, "creativity": 3, "mathematics": 4, "planning": 5},
        "prerequisites": {"required_quest_ids": [], "required_tool_id": None, "min_player_level": 1},
        "environment_setup": {"landmark_id": landmark, "spawns": spawns, "initial_inventory": [], "clear_area": {"radius": 8}},
        "constraints": {"time_limit_sec": int(unit.get("time_limit_minutes", rule["time_limit_minutes"])) * 60, "allowed_zones": [landmark], "forbidden_items": [distractor]},
        "pedagogical_feedback": {"concept_tested": unit["lesson_ar"], "global_success_message": "برافو! خلّصت المهمة وفهمت الفكرة.",
                                 "misconceptions_map": {distractor: f"ليه شايف إن «{distractor}» مناسب هنا؟ قارن خصائصه بالمطلوب في المهمة وبعدين قرّر."}},
        "hints": [{"trigger_time_sec": 30, "text": "ابدأ بقراءة اللوحة كويس، إيه الفكرة الأساسية فيها؟"}, {"trigger_time_sec": 90, "text": "راجع الهدف الحالي: إيه اللي ناقصك عشان تكمّله؟"}],
        "objectives": objectives,
        "rewards": [{"id": "gold", "item_id": "gold", "amount": 10}],
    }
