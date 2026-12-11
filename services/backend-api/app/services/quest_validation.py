"""Quest validation and normalization.

Two layers:
1. JSON-Schema structural validation against ``packages/contracts/quest_schema.json``.
2. Semantic normalization that mirrors ``apps/godot-client/scripts/quests/quest_parser.gd``:
   landmark check with fallback, clamping of relative offsets, canonical 39-asset IDs,
   auto-injection of spawns / inventory for every objective target, skill reward clamping.

``validate_quest`` never mutates its input. It returns the normalized copy plus a report.
Errors make a quest unusable; warnings/fixes are informational and shown to the teacher.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from jsonschema import Draft202012Validator

from app.services.contracts import ENGINE_OBJECTIVE_TYPES, SKILL_KEYS, Contracts, get_contracts, normalize_id


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings, "fixes": self.fixes}


class QuestValidationError(ValueError):
    def __init__(self, report: ValidationReport):
        super().__init__("; ".join(report.errors) or "invalid quest")
        self.report = report


_QUEST_ID_RE = re.compile(r"[^a-z0-9_]+")

# Required payload keys per objective type (any one of the alternatives in a tuple suffices).
_REQUIRED_PAYLOAD: dict[str, list[tuple[str, ...]]] = {
    "HARVEST": [("target_id",), ("required_count",)],
    "DISCOVER_SIGN": [("sign_id", "sequence_list", "target_id")],
    "CRAFT_COMBINE": [("output_entity_id", "target_id"), ("craft_station_prop", "station_id")],
    "PROXIMITY_SETTLE": [("proximity_rules", "target_entity", "target_id", "target_prop")],
    "ROUTE_BUILD": [("max_allowed_units", "required_count")],
    "PLACE_BIOME": [("target_prop",), ("surface_voxel_required",)],
    "VOXEL_DIG": [("target_voxel_id",), ("expected_volume",)],
    "RATIO_BALANCE": [("target_inventory_ratios",)],
    "PLACE_VOXEL": [("target_id", "target_voxel_id")],
    "GEOMETRY_BUILD": [("geometry_rules",)],
    "SORT_CLASSIFY": [("zones", "target_id")],
    "SEQUENCE_ORDER": [("sequence", "sequence_list")],
    "FLOW_CONNECT": [("source_entity", "source_id"), ("target_entity", "target_id")],
    "MEASURE_BALANCE": [("zones",)],
}

# Default zone anchors when the author did not name one (all are canonical props).
_DEFAULT_ZONE_ANCHORS = ("pot_large", "rock_smallFlatA", "rock_smallFlatB", "stone_largeA")
ZONE_RADIUS_MIN, ZONE_RADIUS_MAX, ZONE_RADIUS_DEFAULT = 1.0, 4.0, 2.0


def _schema_errors(quest: dict[str, Any], contracts: Contracts) -> list[str]:
    validator = Draft202012Validator(contracts.schema)
    messages = []
    for err in sorted(validator.iter_errors(quest), key=lambda e: list(e.absolute_path)):
        location = "/".join(str(p) for p in err.absolute_path) or "<root>"
        messages.append(f"schema: {location}: {err.message}")
    return messages[:25]


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


class _SpawnPlanner:
    """Deterministic free-slot allocator inside the primary [-4, 4] ring around the landmark."""

    def __init__(self, spawns: list[dict[str, Any]], lo: float, hi: float):
        self.used = {(round(_num(s["grid_position"]["x"])), round(_num(s["grid_position"]["z"]))) for s in spawns}
        self.candidates: list[tuple[int, int]] = []
        # Zone / station disks (x, z, radius) that later injected spawns must stay out of.
        self.reserved: list[tuple[float, float, float]] = []
        lo_i, hi_i = int(lo), int(hi)
        cells = [(x, z) for x in range(lo_i, hi_i + 1) for z in range(lo_i, hi_i + 1)]
        # Closest cells first (ring order), ties broken deterministically.
        cells.sort(key=lambda c: (max(abs(c[0]), abs(c[1])), abs(c[0]) + abs(c[1]), c[0], c[1]))
        self.candidates = [c for c in cells if c != (0, 0)]

    def reserve(self, x: float, z: float, radius: float) -> None:
        self.reserved.append((float(x), float(z), float(radius)))

    def _outside_reserved(self, cell: tuple[int, int]) -> bool:
        return all(((cell[0] - x) ** 2 + (cell[1] - z) ** 2) ** 0.5 >= r + 1.0 for x, z, r in self.reserved)

    def next_slot(self) -> tuple[int, int]:
        for cell in self.candidates:
            if cell not in self.used and self._outside_reserved(cell):
                self.used.add(cell)
                return cell
        wider = self.slot_where(self._outside_reserved)
        return wider if wider is not None else (0, 0)

    def slot_where(self, accept: Any, bound: int = 8) -> tuple[int, int] | None:
        """First free cell (ring order, up to ±bound) for which ``accept(cell)`` holds."""
        cells = [(x, z) for x in range(-bound, bound + 1) for z in range(-bound, bound + 1) if (x, z) != (0, 0)]
        cells.sort(key=lambda c: (max(abs(c[0]), abs(c[1])), abs(c[0]) + abs(c[1]), c[0], c[1]))
        for cell in cells:
            if cell in self.used:
                continue
            if accept(cell):
                self.used.add(cell)
                return cell
        return None

    def slot_far_from(self, points: list[tuple[float, float]], min_sep: float, bound: int = 8) -> tuple[int, int] | None:
        """First free cell (ring order, up to ±bound) at least ``min_sep`` away from every point."""
        return self.slot_where(lambda c: all(((c[0] - px) ** 2 + (c[1] - pz) ** 2) ** 0.5 >= min_sep for px, pz in points), bound)


def validate_quest(raw_quest: Any, *, contracts: Contracts | None = None) -> tuple[dict[str, Any], ValidationReport]:
    contracts = contracts or get_contracts()
    report = ValidationReport()
    if not isinstance(raw_quest, dict):
        report.errors.append("quest must be a JSON object")
        return {}, report

    quest = copy.deepcopy(raw_quest)

    # ---- identity -----------------------------------------------------------------------------
    quest_id = str(quest.get("quest_id", "")).strip()
    clean_id = _QUEST_ID_RE.sub("_", quest_id.lower()).strip("_")
    if not clean_id:
        report.errors.append("quest_id is missing")
    elif clean_id != quest_id:
        report.fixes.append(f"quest_id normalized '{quest_id}' -> '{clean_id}'")
    quest["quest_id"] = clean_id

    meta = quest.setdefault("meta", {})
    if not isinstance(meta, dict):
        meta = quest["meta"] = {}
    if not meta.get("title"):
        meta["title"] = quest.get("title") or clean_id
        report.fixes.append("meta.title filled from top-level title")
    if not meta.get("category") and quest.get("category"):
        meta["category"] = quest["category"]
    meta.setdefault("complexity_level", "MEDIUM")
    meta.setdefault("core_concept", "")
    meta.setdefault("icon_id", "icon_default")
    quest.setdefault("title", meta["title"])

    # ---- skill rewards (0..15 ints, all five keys) --------------------------------------------------
    skills_in = quest.get("skill_rewards") if isinstance(quest.get("skill_rewards"), dict) else {}
    skills: dict[str, int] = {}
    for key in SKILL_KEYS:
        value = max(0, min(15, _int(skills_in.get(key, 0))))
        if key in skills_in and value != skills_in.get(key):
            report.fixes.append(f"skill_rewards.{key} clamped to {value}")
        skills[key] = value
    if not skills_in:
        skills = {key: 5 for key in SKILL_KEYS}
        report.fixes.append("skill_rewards missing; defaulted to 5 per skill")
    quest["skill_rewards"] = skills

    # ---- prerequisites ------------------------------------------------------------------------------
    prereq = quest.setdefault("prerequisites", {})
    if not isinstance(prereq, dict):
        prereq = quest["prerequisites"] = {}
    req_ids = prereq.get("required_quest_ids") or []
    prereq["required_quest_ids"] = [str(q).strip() for q in req_ids if str(q).strip() and str(q).strip() != clean_id]
    prereq.setdefault("required_tool_id", None)
    prereq["min_player_level"] = max(1, _int(prereq.get("min_player_level", 1), 1))

    # ---- environment / landmark ------------------------------------------------------------------------
    env = quest.setdefault("environment_setup", {})
    if not isinstance(env, dict):
        env = quest["environment_setup"] = {}
    landmark_id = str(env.get("landmark_id") or env.get("zone_id") or "").strip()
    if landmark_id not in contracts.landmarks:
        fallback = contracts.default_landmark_id
        report.warnings.append(f"landmark '{landmark_id or '<empty>'}' unknown; using '{fallback}'")
        landmark_id = fallback
    env["landmark_id"] = landmark_id

    spawns: list[dict[str, Any]] = []
    for index, spawn in enumerate(env.get("spawns") or []):
        if not isinstance(spawn, dict):
            report.warnings.append(f"spawns[{index}] ignored (not an object)")
            continue
        resolved = contracts.canonical(spawn.get("entity_id", ""))
        if resolved is None:
            report.warnings.append(f"spawns[{index}] '{spawn.get('entity_id')}' is not one of the 39 assets; removed")
            continue
        canonical, kind = resolved
        gp = spawn.get("grid_position") if isinstance(spawn.get("grid_position"), dict) else {}
        pos = {}
        for axis in ("x", "y", "z"):
            value = _num(gp.get(axis, 0.0))
            clamped = max(contracts.offset_min, min(contracts.offset_max, value))
            if clamped != value:
                report.fixes.append(f"spawns[{index}].{axis} clamped {value} -> {clamped}")
            pos[axis] = clamped
        spawns.append(
            {
                "entity_type": kind,
                "entity_id": canonical,
                "grid_position": pos,
                "rotation_y": _num(spawn.get("rotation_y", 0.0)),
            }
        )

    inventory: dict[str, int] = {}
    for item in env.get("initial_inventory") or []:
        if not isinstance(item, dict):
            continue
        resolved = contracts.canonical(item.get("item_id") or item.get("id"))
        if resolved is None:
            report.warnings.append(f"initial_inventory '{item.get('item_id') or item.get('id')}' unknown; removed")
            continue
        inventory[resolved[0]] = inventory.get(resolved[0], 0) + max(1, _int(item.get("amount", 1), 1))

    clear_area = env.get("clear_area") if isinstance(env.get("clear_area"), dict) else {}
    env["clear_area"] = {"radius": max(0.0, min(20.0, _num(clear_area.get("radius", 8.0), 8.0)))}

    planner = _SpawnPlanner(spawns, contracts.primary_min, contracts.primary_max)
    # Placement items are consumed (blocks stay in the world), so demand accumulates across objectives.
    author_inventory = dict(inventory)
    demand: dict[str, int] = {}
    # Anchors already claimed by a zone / station: (id(spawn), x, z, radius).
    anchor_disks: list[tuple[int, float, float, float]] = []

    def spawn_count(entity_id: str) -> int:
        return sum(1 for s in spawns if s["entity_id"] == entity_id)

    def ensure_spawn(entity_id: str, count: int, reason: str) -> None:
        resolved = contracts.canonical(entity_id)
        if resolved is None:
            return
        canonical, kind = resolved
        missing = count - spawn_count(canonical)
        for _ in range(max(0, missing)):
            x, z = planner.next_slot()
            spawns.append(
                {
                    "entity_type": kind,
                    "entity_id": canonical,
                    "grid_position": {"x": float(x), "y": 0.0, "z": float(z)},
                    "rotation_y": 0.0,
                }
            )
        if missing > 0:
            report.fixes.append(f"injected {missing} spawn(s) of '{canonical}' for {reason}")

    def ensure_inventory(entity_id: str, count: int, reason: str) -> None:
        resolved = contracts.canonical(entity_id)
        if resolved is None:
            return
        canonical = resolved[0]
        demand[canonical] = demand.get(canonical, 0) + max(0, count)
        target = max(author_inventory.get(canonical, 0), demand[canonical])
        if inventory.get(canonical, 0) < target:
            report.fixes.append(f"initial_inventory '{canonical}' raised to {target} for {reason}")
            inventory[canonical] = target

    def canonical_or_error(raw: Any, where: str) -> str:
        resolved = contracts.canonical(raw)
        if resolved is None:
            report.errors.append(f"{where}: '{raw}' is not one of the 39 canonical assets")
            return normalize_id(raw)
        return resolved[0]

    def spawn_of(entity_id: str, index: int) -> dict[str, Any] | None:
        matches = [s for s in spawns if s["entity_id"] == entity_id]
        return matches[index] if 0 <= index < len(matches) else None

    def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

    def anchor_clear(point: tuple[float, float], spawn: dict[str, Any], others: list[tuple[float, float]], min_sep: float, radius: float) -> bool:
        """Same-objective spacing + clearance from other objectives' zones/stations and from every other spawn."""
        if any(_dist(point, o) < min_sep for o in others):
            return False
        claimed = {sid for sid, _x, _z, _r in anchor_disks}
        for sid, ax, az, ar in anchor_disks:
            if sid != id(spawn) and _dist(point, (ax, az)) < radius + ar + 1.0:
                return False
        for other in spawns:
            if other is spawn or id(other) in claimed:
                continue
            gp = other["grid_position"]
            if _dist(point, (float(gp["x"]), float(gp["z"]))) < radius + 1.0:
                return False
        return True

    def place_anchor(entity_id: str, index: int, others: list[tuple[float, float]], min_sep: float, reason: str, radius: float = 1.0) -> tuple[float, float]:
        """Guarantee spawn #index of entity_id exists, is min_sep from same-objective anchors and does not overlap other zones/props."""
        ensure_spawn(entity_id, index + 1, reason)
        spawn = spawn_of(entity_id, index)
        if spawn is None:
            return (0.0, 0.0)
        gp = spawn["grid_position"]
        here = (float(gp["x"]), float(gp["z"]))
        already = next((d for d in anchor_disks if d[0] == id(spawn)), None)
        if already is not None and all(_dist(here, o) >= min_sep for o in others):
            return here  # the same instance anchors several objectives: keep it where it is
        if not anchor_clear(here, spawn, others, min_sep, radius):
            cell = planner.slot_where(lambda c: anchor_clear((float(c[0]), float(c[1])), spawn, others, min_sep, radius))
            if cell is None:
                report.errors.append(f"{reason}: cannot separate anchors by {min_sep} inside the ±8 area")
            else:
                gp["x"], gp["z"] = float(cell[0]), float(cell[1])
                report.fixes.append(f"{reason}: anchor '{entity_id}'#{index} moved to ({cell[0]}, {cell[1]}) to keep zones apart")
                here = (float(cell[0]), float(cell[1]))
        anchor_disks.append((id(spawn), here[0], here[1], radius))
        planner.reserve(here[0], here[1], radius)
        return here

    def anchor_index_of(entry: dict[str, Any], key: str = "anchor_index") -> int:
        return max(0, min(5, _int(entry.get(key, 0), 0)))

    def zone_radius(entry: dict[str, Any]) -> float:
        return max(ZONE_RADIUS_MIN, min(ZONE_RADIUS_MAX, _num(entry.get("radius", ZONE_RADIUS_DEFAULT), ZONE_RADIUS_DEFAULT)))

    def canonical_list(values: Any, where: str) -> list[str]:
        if isinstance(values, (str, dict)):
            values = [values]
        out: list[str] = []
        for value in values or []:
            raw = value.get("id") or value.get("item_id") if isinstance(value, dict) else value
            resolved = contracts.canonical(raw)
            if resolved is None:
                report.warnings.append(f"{where}: '{raw}' is not one of the 39 canonical assets; removed")
                continue
            if resolved[0] not in out:
                out.append(resolved[0])
        return out

    def normalize_zones(raw_zones: Any, where: str, obj_id: str, *, count_key: str) -> list[dict[str, Any]]:
        zones: list[dict[str, Any]] = []
        anchors: list[tuple[float, float]] = []
        usage: dict[str, int] = {}
        for z_index, zone in enumerate(raw_zones if isinstance(raw_zones, list) else []):
            if not isinstance(zone, dict):
                report.errors.append(f"{where}.zones[{z_index}] is not an object")
                continue
            raw_anchor = zone.get("anchor_entity") or zone.get("container_id") or zone.get("anchor_id")
            if not raw_anchor:
                raw_anchor = _DEFAULT_ZONE_ANCHORS[z_index % len(_DEFAULT_ZONE_ANCHORS)]
                report.fixes.append(f"{where}.zones[{z_index}]: anchor_entity missing; using '{raw_anchor}'")
            anchor = canonical_or_error(raw_anchor, f"{where}.zones[{z_index}].anchor_entity")
            # Two zones on the same prop id use different instances of it.
            index = max(anchor_index_of(zone), usage.get(anchor, 0))
            usage[anchor] = index + 1
            radius = zone_radius(zone)
            pos = place_anchor(anchor, index, anchors, 2 * radius + 1.0, f"{obj_id} zone {z_index + 1}", radius=radius)
            anchors.append(pos)
            clean = {
                "zone_id": str(zone.get("zone_id") or f"zone_{z_index + 1}"),
                "label": str(zone.get("label") or zone.get("zone_id") or f"منطقة {z_index + 1}"),
                "anchor_entity": anchor,
                "anchor_index": index,
                "radius": radius,
            }
            if count_key == "required_count":
                clean["accepts"] = canonical_list(zone.get("accepts") or zone.get("item_ids"), f"{where}.zones[{z_index}].accepts")
                clean["required_count"] = max(1, _int(zone.get("required_count", 1), 1))
                if not clean["accepts"]:
                    report.errors.append(f"{where}.zones[{z_index}]: 'accepts' must list at least one canonical item")
            else:
                clean["item_ids"] = canonical_list(zone.get("item_ids") or zone.get("accepts"), f"{where}.zones[{z_index}].item_ids")
                clean["target_count"] = max(0, _int(zone.get("target_count", 1), 1))
                if not clean["item_ids"]:
                    report.errors.append(f"{where}.zones[{z_index}]: 'item_ids' must list at least one canonical item")
            zones.append(clean)
        return zones

    # ---- objectives ---------------------------------------------------------------------------------------
    objectives_out: list[dict[str, Any]] = []
    raw_objectives = quest.get("objectives")
    if not isinstance(raw_objectives, list) or not raw_objectives:
        report.errors.append("objectives must be a non-empty array")
        raw_objectives = []

    seen_ids: set[str] = set()
    for index, objective in enumerate(raw_objectives):
        where = f"objectives[{index}]"
        if not isinstance(objective, dict):
            report.errors.append(f"{where} is not an object")
            continue
        obj = copy.deepcopy(objective)
        obj_type = str(obj.get("type", "")).strip().upper()
        obj["type"] = obj_type
        if obj_type not in ENGINE_OBJECTIVE_TYPES:
            report.errors.append(f"{where}: unsupported objective type '{obj_type}'")
            continue
        obj_id = str(obj.get("objective_id") or obj.get("id") or f"step_{index + 1}").strip()
        if obj_id in seen_ids:
            obj_id = f"{obj_id}_{index + 1}"
            report.fixes.append(f"{where}: duplicate id renamed to {obj_id}")
        seen_ids.add(obj_id)
        obj["objective_id"] = obj_id
        obj["id"] = obj_id
        obj.setdefault("title", obj.get("description", obj_id))
        obj.setdefault("description", obj["title"])
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        obj["payload"] = payload

        for alternatives in _REQUIRED_PAYLOAD.get(obj_type, []):
            if not any(key in payload for key in alternatives):
                report.errors.append(f"{where} ({obj_type}): payload needs '{' or '.join(alternatives)}'")

        if obj_type == "HARVEST":
            target = canonical_or_error(payload.get("target_id", ""), f"{where}.target_id")
            count = max(1, _int(payload.get("required_count", 1), 1))
            payload.update(target_id=target, required_count=count)
            payload["item_type"] = "voxel" if target in contracts.voxels else "prop"
            ensure_spawn(target, count, f"{obj_id} (HARVEST x{count})")

        elif obj_type == "DISCOVER_SIGN":
            seq = payload.get("sequence_list") or []
            clean_seq = []
            for step in seq:
                step = step if isinstance(step, dict) else {"sign_id": str(step)}
                step["sign_id"] = canonical_or_error(step.get("sign_id", "sign"), f"{where}.sequence_list.sign_id")
                step.setdefault("story_text", payload.get("story_text", ""))
                clean_seq.append(step)
            sign_id = canonical_or_error(payload.get("sign_id") or (clean_seq[0]["sign_id"] if clean_seq else "sign"), f"{where}.sign_id")
            payload["sign_id"] = sign_id
            if not payload.get("story_text") and clean_seq:
                payload["story_text"] = clean_seq[0].get("story_text", "")
            if not payload.get("story_text"):
                report.warnings.append(f"{where}: DISCOVER_SIGN has no story_text")
            payload["sequence_list"] = clean_seq
            payload["enforce_sequence"] = bool(payload.get("enforce_sequence", True))
            ensure_spawn(sign_id, 1, f"{obj_id} (DISCOVER_SIGN)")

        elif obj_type == "CRAFT_COMBINE":
            output = canonical_or_error(payload.get("output_entity_id") or payload.get("target_id"), f"{where}.output_entity_id")
            station = canonical_or_error(payload.get("craft_station_prop") or payload.get("station_id"), f"{where}.craft_station_prop")
            count = max(1, _int(payload.get("required_count", 1), 1))
            payload.update(output_entity_id=output, craft_station_prop=station, required_count=count)
            ingredients = []
            for ing in payload.get("ingredients") or []:
                if isinstance(ing, dict):
                    ing_id = canonical_or_error(ing.get("id") or ing.get("item_id"), f"{where}.ingredients")
                    ing_count = max(1, _int(ing.get("count", ing.get("amount", 1)), 1))
                    ingredients.append({"id": ing_id, "count": ing_count})
                    ensure_inventory(ing_id, ing_count * count, f"{obj_id} ingredients")
            payload["ingredients"] = ingredients
            ensure_spawn(station, 1, f"{obj_id} (craft station)")

        elif obj_type == "PROXIMITY_SETTLE":
            rules = payload.get("proximity_rules") or []
            if not rules and (payload.get("target_entity") or payload.get("target_id") or payload.get("target_prop")):
                rules = [
                    {
                        "target_entity": payload.get("target_entity") or payload.get("target_id") or payload.get("target_prop"),
                        "rule": payload.get("rule", "NEAR"),
                        "max_distance": _num(payload.get("max_distance", 4.0), 4.0),
                    }
                ]
            clean_rules = []
            for rule in rules:
                if not isinstance(rule, dict):
                    continue
                target = canonical_or_error(rule.get("target_entity") or rule.get("target_id"), f"{where}.proximity_rules.target_entity")
                kind = str(rule.get("rule", "NEAR")).upper()
                if kind not in ("NEAR", "FAR_FROM"):
                    report.fixes.append(f"{where}: rule '{kind}' replaced by NEAR")
                    kind = "NEAR"
                clean_rule = {"target_entity": target, "rule": kind}
                clean_rule["max_distance"] = max(0.5, _num(rule.get("max_distance", 4.0), 4.0))
                if "min_distance" in rule:
                    clean_rule["min_distance"] = max(0.0, _num(rule.get("min_distance"), 0.0))
                clean_rules.append(clean_rule)
                ensure_spawn(target, 1, f"{obj_id} (proximity target)")
            payload["core_entity"] = "player"
            payload["proximity_rules"] = clean_rules
            if not clean_rules:
                report.errors.append(f"{where}: PROXIMITY_SETTLE needs at least one rule")

        elif obj_type == "ROUTE_BUILD":
            units = max(2, _int(payload.get("max_allowed_units", payload.get("required_count", 4)), 4))
            unit_id = canonical_or_error(payload.get("unit_id") or "sandstone", f"{where}.unit_id")
            payload.update(max_allowed_units=units, unit_id=unit_id)
            payload.setdefault("required_length", units)
            ensure_inventory(unit_id, units, f"{obj_id} (route units)")

        elif obj_type == "PLACE_BIOME":
            target = canonical_or_error(payload.get("target_prop"), f"{where}.target_prop")
            surface = canonical_or_error(payload.get("surface_voxel_required"), f"{where}.surface_voxel_required")
            count = max(1, _int(payload.get("required_count", 1), 1))
            if surface not in contracts.voxels:
                report.errors.append(f"{where}: surface_voxel_required must be a voxel")
            payload.update(target_prop=target, surface_voxel_required=surface, required_count=count)
            ensure_inventory(target, count, f"{obj_id} (props to place)")
            ensure_spawn(surface, count, f"{obj_id} (surface pads)")

        elif obj_type == "VOXEL_DIG":
            target = canonical_or_error(payload.get("target_voxel_id"), f"{where}.target_voxel_id")
            volume = max(1, _int(payload.get("expected_volume", 1), 1))
            payload.update(target_voxel_id=target, expected_volume=volume)
            payload["min_depth_y"] = _num(payload.get("min_depth_y", 100.0), 100.0)
            ensure_spawn(target, volume, f"{obj_id} (dig volume)")

        elif obj_type == "RATIO_BALANCE":
            clean = []
            for entry in payload.get("target_inventory_ratios") or []:
                if isinstance(entry, dict):
                    item = canonical_or_error(entry.get("item_id") or entry.get("id"), f"{where}.target_inventory_ratios")
                    parts = max(1, _int(entry.get("ratio_parts", 1), 1))
                    clean.append({"item_id": item, "ratio_parts": parts})
                    ensure_spawn(item, parts, f"{obj_id} (ratio)")
            if len(clean) < 2:
                report.errors.append(f"{where}: RATIO_BALANCE needs two target_inventory_ratios entries")
            payload["target_inventory_ratios"] = clean

        elif obj_type == "PLACE_VOXEL":
            key = "target_id" if "target_id" in payload else "target_voxel_id"
            target = canonical_or_error(payload.get(key), f"{where}.{key}")
            payload[key] = target
            count = max(1, _int(payload.get("required_count", 1), 1))
            payload["required_count"] = count
            ensure_inventory(target, count, f"{obj_id} (items to place)")

        elif obj_type == "SORT_CLASSIFY":
            raw_zones = payload.get("zones")
            if not raw_zones and payload.get("target_id"):
                # Legacy single-target form -> one container zone.
                raw_zones = [{"zone_id": "zone_1", "label": "الصندوق", "anchor_entity": payload.get("container_id") or "pot_large",
                              "accepts": [payload.get("target_id")], "required_count": payload.get("required_count", 1)}]
                report.fixes.append(f"{where}: legacy SORT_CLASSIFY target_id converted to a zone")
            zones = normalize_zones(raw_zones, where, obj_id, count_key="required_count")
            if not zones:
                report.errors.append(f"{where}: SORT_CLASSIFY needs at least one zone")
            needed: dict[str, int] = {}
            for zone in zones:
                if zone.get("accepts"):
                    first = zone["accepts"][0]
                    needed[first] = needed.get(first, 0) + zone["required_count"]
            for item in payload.get("items") or []:
                if isinstance(item, dict):
                    item_id = canonical_or_error(item.get("id") or item.get("item_id"), f"{where}.items")
                    needed[item_id] = max(needed.get(item_id, 0), max(1, _int(item.get("count", item.get("amount", 1)), 1)))
            for item_id, count in needed.items():
                ensure_inventory(item_id, count, f"{obj_id} (items to sort)")
            payload.pop("target_id", None)
            payload["zones"] = zones
            payload["items"] = [{"id": k, "count": v} for k, v in needed.items()]
            payload["required_count"] = sum(z.get("required_count", 0) for z in zones)

        elif obj_type == "SEQUENCE_ORDER":
            raw_seq = payload.get("sequence") or payload.get("sequence_list") or []
            mode = str(payload.get("mode", "ACTIVATE")).upper()
            if mode not in ("ACTIVATE", "PLACE"):
                report.fixes.append(f"{where}: mode '{mode}' replaced by ACTIVATE")
                mode = "ACTIVATE"
            steps: list[dict[str, Any]] = []
            usage: dict[str, int] = {}
            placed_needed: dict[str, int] = {}
            activation_radius = max(1.5, min(6.0, _num(payload.get("activation_radius", 3.5), 3.5)))
            station_points: dict[tuple[str, int], tuple[float, float]] = {}
            for s_index, step in enumerate(raw_seq if isinstance(raw_seq, list) else []):
                step = step if isinstance(step, dict) else {"target_entity": str(step)}
                raw_target = step.get("target_entity") or step.get("item_id") or step.get("target_id") or step.get("sign_id")
                target = canonical_or_error(raw_target, f"{where}.sequence[{s_index}]")
                clean = {"step_id": str(step.get("step_id") or f"s{s_index + 1}"), "label": str(step.get("label") or "")}
                if mode == "ACTIVATE":
                    index = anchor_index_of(step) if "anchor_index" in step else usage.get(target, 0)
                    usage[target] = max(usage.get(target, 0), index + 1)
                    if (target, index) not in station_points:
                        # Stations sit further apart than the activation radius so each [F] press is unambiguous.
                        station_points[(target, index)] = place_anchor(
                            target, index, list(station_points.values()), activation_radius + 0.5,
                            f"{obj_id} (sequence target {s_index + 1})", radius=1.0,
                        )
                    clean.update(target_entity=target, anchor_index=index)
                else:
                    placed_needed[target] = placed_needed.get(target, 0) + 1
                    clean.update(item_id=target)
                if not clean["label"]:
                    clean["label"] = f"الخطوة {s_index + 1}"
                steps.append(clean)
            for item_id, count in placed_needed.items():
                ensure_inventory(item_id, count, f"{obj_id} (sequence items)")
            if len(steps) < 2:
                report.errors.append(f"{where}: SEQUENCE_ORDER needs at least two steps")
            payload.pop("sequence_list", None)
            payload.update(mode=mode, sequence=steps, reset_on_error=bool(payload.get("reset_on_error", True)))
            payload["activation_radius"] = activation_radius

        elif obj_type == "FLOW_CONNECT":
            source = canonical_or_error(payload.get("source_entity") or payload.get("source_id"), f"{where}.source_entity")
            target = canonical_or_error(payload.get("target_entity") or payload.get("target_id"), f"{where}.target_entity")
            source_index = anchor_index_of(payload, "source_index")
            target_index = anchor_index_of(payload, "target_index")
            if source == target and source_index == target_index:
                target_index = source_index + 1
                report.fixes.append(f"{where}: source and target were the same instance; target uses instance #{target_index}")
            units = canonical_list(payload.get("unit_ids") or payload.get("unit_id") or ["sandstone"], f"{where}.unit_ids")
            radius = max(1.0, min(3.0, _num(payload.get("connect_radius", 1.8), 1.8)))
            src = place_anchor(source, source_index, [], 0.0, f"{obj_id} source", radius=1.5)
            dst = place_anchor(target, target_index, [src], 5.0, f"{obj_id} target", radius=1.5)
            distance = ((src[0] - dst[0]) ** 2 + (src[1] - dst[1]) ** 2) ** 0.5
            estimate = max(2, int(distance + 0.999))
            max_units = _int(payload.get("max_units", payload.get("max_allowed_units", estimate + 4)), estimate + 4)
            if max_units < estimate:
                report.fixes.append(f"{where}: max_units raised {max_units} -> {estimate + 2} (anchors are {distance:.1f} apart)")
                max_units = estimate + 2
            if units:
                ensure_inventory(units[0], max_units, f"{obj_id} (flow units)")
            else:
                report.errors.append(f"{where}: FLOW_CONNECT needs at least one canonical unit id")
            for key in ("source_id", "target_id", "unit_id", "max_allowed_units"):
                payload.pop(key, None)
            payload.update(
                source_entity=source, source_index=source_index, target_entity=target, target_index=target_index,
                unit_ids=units, max_units=max_units, connect_radius=radius, estimated_units=estimate,
            )

        elif obj_type == "MEASURE_BALANCE":
            zones = normalize_zones(payload.get("zones"), where, obj_id, count_key="target_count")
            mode = str(payload.get("mode", "EXACT")).upper()
            if mode not in ("EXACT", "RATIO"):
                report.fixes.append(f"{where}: mode '{mode}' replaced by EXACT")
                mode = "EXACT"
            if len(zones) != 2:
                report.errors.append(f"{where}: MEASURE_BALANCE needs exactly two comparison zones (got {len(zones)})")
            ratio = payload.get("ratio") if isinstance(payload.get("ratio"), list) else []
            ratio = [max(1, _int(r, 1)) for r in ratio[:2]]
            if mode == "RATIO" and len(ratio) != 2:
                ratio = [max(1, z.get("target_count", 1)) for z in zones[:2]] or [1, 1]
                report.fixes.append(f"{where}: ratio derived from zone target counts {ratio}")
            needed: dict[str, int] = {}
            for z_index, zone in enumerate(zones):
                if mode == "EXACT" and zone["target_count"] < 1:
                    zone["target_count"] = 1
                    report.fixes.append(f"{where}.zones[{z_index}]: target_count raised to 1")
                if mode == "RATIO" and z_index < len(ratio):
                    zone["target_count"] = ratio[z_index] * 2
                if zone.get("item_ids"):
                    first = zone["item_ids"][0]
                    needed[first] = needed.get(first, 0) + zone["target_count"] + 1  # one spare to allow a mistake
            for item_id, count in needed.items():
                ensure_inventory(item_id, count, f"{obj_id} (balance items)")
            payload.update(mode=mode, zones=zones)
            if mode == "RATIO":
                payload["ratio"] = ratio
            else:
                payload.pop("ratio", None)

        objectives_out.append(obj)

    quest["objectives"] = objectives_out
    env["spawns"] = spawns
    env["initial_inventory"] = [{"id": k, "item_id": k, "amount": v} for k, v in inventory.items()]

    # ---- constraints / feedback / hints / rewards ---------------------------------------------------------
    constraints = quest.setdefault("constraints", {})
    if not isinstance(constraints, dict):
        constraints = quest["constraints"] = {}
    constraints["time_limit_sec"] = max(0, _int(constraints.get("time_limit_sec", 600), 600))
    constraints["allowed_zones"] = [landmark_id]
    forbidden = []
    for item in constraints.get("forbidden_items") or []:
        resolved = contracts.canonical(item)
        if resolved:
            forbidden.append(resolved[0])
    constraints["forbidden_items"] = sorted(set(forbidden))

    feedback = quest.setdefault("pedagogical_feedback", {})
    if not isinstance(feedback, dict):
        feedback = quest["pedagogical_feedback"] = {}
    feedback.setdefault("concept_tested", meta.get("core_concept", ""))
    feedback.setdefault("global_success_message", "برافو عليك! خلصت المهمة بنجاح!")
    mis = feedback.get("misconceptions_map") if isinstance(feedback.get("misconceptions_map"), dict) else {}
    feedback["misconceptions_map"] = {normalize_id(k): str(v) for k, v in mis.items()}

    hints = []
    for hint in quest.get("hints") or []:
        if isinstance(hint, dict) and str(hint.get("text", "")).strip():
            hints.append({"trigger_time_sec": max(0.0, _num(hint.get("trigger_time_sec", 0))), "text": str(hint["text"])})
    quest["hints"] = sorted(hints, key=lambda h: h["trigger_time_sec"])

    rewards = []
    for reward in quest.get("rewards") or []:
        if not isinstance(reward, dict):
            continue
        resolved = contracts.canonical(reward.get("item_id") or reward.get("id"))
        if resolved is None:
            report.warnings.append(f"reward '{reward.get('item_id') or reward.get('id')}' unknown; removed")
            continue
        rewards.append({"id": resolved[0], "item_id": resolved[0], "amount": max(1, _int(reward.get("amount", 1), 1))})
    quest["rewards"] = rewards

    # Structural check last, against the normalized document (what Godot will actually receive).
    report.errors.extend(_schema_errors(quest, contracts))
    return quest, report


def validate_or_raise(raw_quest: Any) -> tuple[dict[str, Any], ValidationReport]:
    quest, report = validate_quest(raw_quest)
    if not report.ok:
        raise QuestValidationError(report)
    return quest, report
