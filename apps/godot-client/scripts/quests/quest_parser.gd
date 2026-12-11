class_name QuestParser
extends RefCounted
## Quest JSON parsing + deterministic validation/normalisation (offline, no network).
##
## Mirrors services/backend-api/app/services/quest_validation.py so that a quest approved on
## the server stages identically in the client, and a hand-edited/bundled quest is repaired
## the same way:
## - landmark_id must exist in res://data/contracts/landmarks.json (fallback: default landmark)
## - spawn grid_position offsets are clamped to [-10, 10]
## - entity IDs must be one of the 39 canonical assets (others removed)
## - every objective target must exist in spawns or initial_inventory (auto-injected into free
##   cells of the primary [-4, 4] ring when missing)
## - skill_rewards clamped to 0..15, hints sorted, rewards/forbidden items canonicalised.

## Supported objective types come from capabilities_manifest.json (single source of truth).
static func supported_types() -> Array[String]:
	var out: Array[String] = []
	for mode in ContractLoader.load_contract("capabilities_manifest.json").get("modes", []):
		out.append(str(mode.get("type", "")))
	return out
const SKILL_KEYS: Array[String] = ["engineering", "logic", "creativity", "mathematics", "planning"]

static var _landmark_doc: Dictionary = {}


static func parse_document(json_string: String) -> Dictionary:
	var json := JSON.new()
	var error: Error = json.parse(json_string)
	if error != OK:
		return {"ok": false, "error": json.get_error_message(), "data": null}
	if not json.data is Dictionary:
		return {"ok": false, "error": "Quest JSON root must be an object.", "data": null}
	return {"ok": true, "error": "", "data": json.data}


static func get_landmarks() -> Dictionary:
	if _landmark_doc.is_empty():
		_landmark_doc = ContractLoader.load_contract("landmarks.json")
		if _landmark_doc.is_empty():
			_landmark_doc = {"landmarks": {}}
	return _landmark_doc


static func get_landmark(landmark_id: String) -> Dictionary:
	var lms: Dictionary = get_landmarks().get("landmarks", {})
	return lms.get(landmark_id, {})


static func landmark_position(landmark_id: String) -> Vector3:
	var lm := get_landmark(landmark_id)
	var pos: Array = lm.get("pos", [150.0, 0.0, -4.5])
	if pos.size() < 3:
		return Vector3(150.0, 0.0, -4.5)
	return Vector3(float(pos[0]), float(pos[1]), float(pos[2]))


## Validate + normalise. Never mutates `raw`.
## Returns {ok: bool, quest: Dictionary, errors: Array, warnings: Array, fixes: Array}.
static func validate(raw: Variant) -> Dictionary:
	var report := {"ok": false, "quest": {}, "errors": [], "warnings": [], "fixes": []}
	if not raw is Dictionary or (raw as Dictionary).is_empty():
		report["errors"].append("quest must be a JSON object")
		return report
	var quest: Dictionary = (raw as Dictionary).duplicate(true)
	var errors: Array = report["errors"]
	var warnings: Array = report["warnings"]
	var fixes: Array = report["fixes"]

	# ---- identity -------------------------------------------------------------------------
	var quest_id := str(quest.get("quest_id", "")).strip_edges()
	var clean_id := _clean_quest_id(quest_id)
	if clean_id == "":
		errors.append("quest_id is missing")
	elif clean_id != quest_id:
		fixes.append("quest_id normalized '%s' -> '%s'" % [quest_id, clean_id])
	quest["quest_id"] = clean_id

	var meta: Dictionary = quest.get("meta") if quest.get("meta") is Dictionary else {}
	if str(meta.get("title", "")) == "":
		meta["title"] = str(quest.get("title")) if quest.get("title") != null else clean_id
	if str(meta.get("category", "")) == "" and quest.get("category") != null:
		meta["category"] = quest["category"]
	if not meta.has("complexity_level"): meta["complexity_level"] = "MEDIUM"
	if not meta.has("core_concept"): meta["core_concept"] = ""
	if not meta.has("icon_id"): meta["icon_id"] = "icon_default"
	quest["meta"] = meta
	if not quest.has("title"): quest["title"] = meta["title"]

	# ---- skills -----------------------------------------------------------------------------
	var skills_in: Dictionary = quest.get("skill_rewards") if quest.get("skill_rewards") is Dictionary else {}
	var skills := {}
	for key in SKILL_KEYS:
		skills[key] = clampi(_to_int(skills_in.get(key, 0), 0), 0, 15)
	if skills_in.is_empty():
		for key in SKILL_KEYS:
			skills[key] = 5
		fixes.append("skill_rewards missing; defaulted to 5 per skill")
	quest["skill_rewards"] = skills

	# ---- prerequisites --------------------------------------------------------------------------
	var prereq: Dictionary = quest.get("prerequisites") if quest.get("prerequisites") is Dictionary else {}
	var req_ids: Array = []
	var raw_req: Variant = prereq.get("required_quest_ids", [])
	if raw_req is Array:
		for q in raw_req:
			var qs := str(q).strip_edges()
			if qs != "" and qs != clean_id:
				req_ids.append(qs)
	prereq["required_quest_ids"] = req_ids
	if not prereq.has("required_tool_id"): prereq["required_tool_id"] = null
	prereq["min_player_level"] = maxi(1, _to_int(prereq.get("min_player_level", 1), 1))
	quest["prerequisites"] = prereq

	# ---- environment / landmark -------------------------------------------------------------------
	var lm_doc := get_landmarks()
	var landmarks: Dictionary = lm_doc.get("landmarks", {})
	var bounds: Dictionary = lm_doc.get("offset_bounds", {})
	var off_min := float(bounds.get("min", -10.0))
	var off_max := float(bounds.get("max", 10.0))
	var prim_min := int(bounds.get("primary_target_min", -4.0))
	var prim_max := int(bounds.get("primary_target_max", 4.0))

	var env: Dictionary = quest.get("environment_setup") if quest.get("environment_setup") is Dictionary else {}
	var landmark_id := ""
	if env.get("landmark_id") != null:
		landmark_id = str(env.get("landmark_id")).strip_edges()
	elif env.get("zone_id") != null:
		landmark_id = str(env.get("zone_id")).strip_edges()
	if not landmarks.has(landmark_id):
		var fallback := str(lm_doc.get("default_landmark_id", "tent_spawn"))
		warnings.append("landmark '%s' unknown; using '%s'" % [landmark_id if landmark_id != "" else "<empty>", fallback])
		landmark_id = fallback
	env["landmark_id"] = landmark_id

	var spawns: Array = []
	var raw_spawns: Variant = env.get("spawns", [])
	if raw_spawns is Array:
		var index := 0
		for spawn in raw_spawns:
			if not spawn is Dictionary:
				warnings.append("spawns[%d] ignored (not an object)" % index)
				index += 1
				continue
			var canonical := ItemRegistry.canonical(spawn.get("entity_id", ""))
			if canonical == "":
				warnings.append("spawns[%d] '%s' is not one of the 39 assets; removed" % [index, str(spawn.get("entity_id"))])
				index += 1
				continue
			var gp: Dictionary = spawn.get("grid_position") if spawn.get("grid_position") is Dictionary else {}
			var pos := {}
			for axis in ["x", "y", "z"]:
				var value := _to_float(gp.get(axis, 0.0), 0.0)
				var clamped := clampf(value, off_min, off_max)
				if clamped != value:
					fixes.append("spawns[%d].%s clamped %s -> %s" % [index, axis, value, clamped])
				pos[axis] = clamped
			spawns.append({
				"entity_type": "VOXEL" if ItemRegistry.is_voxel(canonical) else "PROP",
				"entity_id": canonical,
				"grid_position": pos,
				"rotation_y": _to_float(spawn.get("rotation_y", 0.0), 0.0),
			})
			index += 1

	var inventory := {}
	var raw_inv: Variant = env.get("initial_inventory", [])
	if raw_inv is Array:
		for item in raw_inv:
			if not item is Dictionary:
				continue
			var inv_id := ItemRegistry.canonical(item.get("item_id", item.get("id", "")))
			if inv_id == "":
				warnings.append("initial_inventory '%s' unknown; removed" % str(item.get("item_id", item.get("id"))))
				continue
			inventory[inv_id] = int(inventory.get(inv_id, 0)) + maxi(1, _to_int(item.get("amount", 1), 1))

	var clear_area: Dictionary = env.get("clear_area") if env.get("clear_area") is Dictionary else {}
	env["clear_area"] = {"radius": clampf(_to_float(clear_area.get("radius", 8.0), 8.0), 0.0, 20.0)}

	# Free-slot planner: ring order around the landmark, (0,0) reserved.
	var used := {}
	for s in spawns:
		used[Vector2i(roundi(s["grid_position"]["x"]), roundi(s["grid_position"]["z"]))] = true
	var cells: Array = []
	for x in range(prim_min, prim_max + 1):
		for z in range(prim_min, prim_max + 1):
			if x != 0 or z != 0:
				cells.append(Vector2i(x, z))
	cells.sort_custom(_ring_order)
	var planner := {"used": used, "cells": cells}

	# ---- objectives ---------------------------------------------------------------------------------
	var objectives_out: Array = []
	var raw_objectives: Variant = quest.get("objectives", [])
	if not raw_objectives is Array or (raw_objectives as Array).is_empty():
		errors.append("objectives must be a non-empty array")
		raw_objectives = []
	var seen_ids := {}
	var oi := 0
	for objective in raw_objectives:
		var where := "objectives[%d]" % oi
		oi += 1
		if not objective is Dictionary:
			errors.append("%s is not an object" % where)
			continue
		var obj: Dictionary = (objective as Dictionary).duplicate(true)
		var obj_type := str(obj.get("type", "")).strip_edges().to_upper()
		obj["type"] = obj_type
		if not supported_types().has(obj_type):
			errors.append("%s: unsupported objective type '%s'" % [where, obj_type])
			continue
		var obj_id := ""
		if obj.get("objective_id") != null:
			obj_id = str(obj.get("objective_id")).strip_edges()
		elif obj.get("id") != null:
			obj_id = str(obj.get("id")).strip_edges()
		if obj_id == "":
			obj_id = "step_%d" % oi
		if seen_ids.has(obj_id):
			obj_id = "%s_%d" % [obj_id, oi]
			fixes.append("%s: duplicate id renamed to %s" % [where, obj_id])
		seen_ids[obj_id] = true
		obj["objective_id"] = obj_id
		obj["id"] = obj_id
		if not obj.has("title"): obj["title"] = str(obj.get("description", obj_id))
		if not obj.has("description"): obj["description"] = obj["title"]
		var p: Dictionary = obj.get("payload") if obj.get("payload") is Dictionary else {}

		match obj_type:
			"HARVEST":
				var target := _canon_or_error(p.get("target_id", ""), where + ".target_id", errors)
				var count := maxi(1, _to_int(p.get("required_count", 1), 1))
				p["target_id"] = target
				p["required_count"] = count
				p["item_type"] = "voxel" if ItemRegistry.is_voxel(target) else "prop"
				_ensure_spawn(spawns, planner, target, count, obj_id + " (HARVEST)", fixes)
			"DISCOVER_SIGN":
				var clean_seq: Array = []
				var raw_seq: Variant = p.get("sequence_list", [])
				if raw_seq is Array:
					for step in raw_seq:
						var st: Dictionary = (step as Dictionary).duplicate(true) if step is Dictionary else {"sign_id": str(step)}
						st["sign_id"] = _canon_or_error(st.get("sign_id", "sign"), where + ".sequence_list.sign_id", errors)
						if not st.has("story_text"):
							st["story_text"] = str(p.get("story_text", ""))
						clean_seq.append(st)
				var raw_sign: Variant = p.get("sign_id", clean_seq[0]["sign_id"] if not clean_seq.is_empty() else "sign")
				var sign_id := _canon_or_error(raw_sign, where + ".sign_id", errors)
				p["sign_id"] = sign_id
				if str(p.get("story_text", "")) == "" and not clean_seq.is_empty():
					p["story_text"] = str(clean_seq[0].get("story_text", ""))
				if str(p.get("story_text", "")) == "":
					warnings.append("%s: DISCOVER_SIGN has no story_text" % where)
				p["sequence_list"] = clean_seq
				p["enforce_sequence"] = bool(p.get("enforce_sequence", true))
				_ensure_spawn(spawns, planner, sign_id, 1, obj_id + " (DISCOVER_SIGN)", fixes)
			"CRAFT_COMBINE":
				var output := _canon_or_error(p.get("output_entity_id", p.get("target_id", "")), where + ".output_entity_id", errors)
				var station := _canon_or_error(p.get("craft_station_prop", p.get("station_id", "")), where + ".craft_station_prop", errors)
				var count := maxi(1, _to_int(p.get("required_count", 1), 1))
				p["output_entity_id"] = output
				p["craft_station_prop"] = station
				p["required_count"] = count
				var ingredients: Array = []
				var raw_ing: Variant = p.get("ingredients", [])
				if raw_ing is Array:
					for ing in raw_ing:
						if ing is Dictionary:
							var ing_id := _canon_or_error(ing.get("id", ing.get("item_id", "")), where + ".ingredients", errors)
							var ing_count := maxi(1, _to_int(ing.get("count", ing.get("amount", 1)), 1))
							ingredients.append({"id": ing_id, "count": ing_count})
							_ensure_inventory(inventory, ing_id, ing_count * count, obj_id + " ingredients", fixes)
				p["ingredients"] = ingredients
				_ensure_spawn(spawns, planner, station, 1, obj_id + " (craft station)", fixes)
			"PROXIMITY_SETTLE":
				var rules: Array = []
				var raw_rules: Variant = p.get("proximity_rules", [])
				if raw_rules is Array:
					rules = raw_rules
				var single: Variant = p.get("target_entity", p.get("target_id", p.get("target_prop", null)))
				if rules.is_empty() and single != null:
					rules = [{"target_entity": single, "rule": p.get("rule", "NEAR"), "max_distance": _to_float(p.get("max_distance", 4.0), 4.0)}]
				var clean_rules: Array = []
				for rule in rules:
					if not rule is Dictionary:
						continue
					var target := _canon_or_error(rule.get("target_entity", rule.get("target_id", "")), where + ".proximity_rules.target_entity", errors)
					var kind := str(rule.get("rule", "NEAR")).to_upper()
					if kind != "NEAR" and kind != "FAR_FROM":
						fixes.append("%s: rule '%s' replaced by NEAR" % [where, kind])
						kind = "NEAR"
					var clean_rule := {"target_entity": target, "rule": kind, "max_distance": maxf(0.5, _to_float(rule.get("max_distance", 4.0), 4.0))}
					if rule.has("min_distance"):
						clean_rule["min_distance"] = maxf(0.0, _to_float(rule.get("min_distance"), 0.0))
					clean_rules.append(clean_rule)
					_ensure_spawn(spawns, planner, target, 1, obj_id + " (proximity target)", fixes)
				p["core_entity"] = "player"
				p["proximity_rules"] = clean_rules
				if clean_rules.is_empty():
					errors.append("%s: PROXIMITY_SETTLE needs at least one rule" % where)
			"ROUTE_BUILD":
				var units := maxi(2, _to_int(p.get("max_allowed_units", p.get("required_count", 4)), 4))
				var unit_id := _canon_or_error(p.get("unit_id", "sandstone"), where + ".unit_id", errors)
				p["max_allowed_units"] = units
				p["unit_id"] = unit_id
				if not p.has("required_length"):
					p["required_length"] = units
				p["required_length"] = clampi(_to_int(p["required_length"], units), 2, units)
				_ensure_inventory(inventory, unit_id, units, obj_id + " (route units)", fixes)
			"PLACE_BIOME":
				var target := _canon_or_error(p.get("target_prop", ""), where + ".target_prop", errors)
				var surface := _canon_or_error(p.get("surface_voxel_required", ""), where + ".surface_voxel_required", errors)
				var count := maxi(1, _to_int(p.get("required_count", 1), 1))
				if surface != "" and not ItemRegistry.is_voxel(surface):
					errors.append("%s: surface_voxel_required must be a voxel" % where)
				p["target_prop"] = target
				p["surface_voxel_required"] = surface
				p["required_count"] = count
				_ensure_inventory(inventory, target, count, obj_id + " (props to place)", fixes)
				_ensure_spawn(spawns, planner, surface, count, obj_id + " (surface pads)", fixes)
			"VOXEL_DIG":
				var target := _canon_or_error(p.get("target_voxel_id", ""), where + ".target_voxel_id", errors)
				var volume := maxi(1, _to_int(p.get("expected_volume", 1), 1))
				p["target_voxel_id"] = target
				p["expected_volume"] = volume
				p["min_depth_y"] = _to_float(p.get("min_depth_y", 100.0), 100.0)
				_ensure_spawn(spawns, planner, target, volume, obj_id + " (dig volume)", fixes)
			"RATIO_BALANCE":
				var clean: Array = []
				var raw_ratios: Variant = p.get("target_inventory_ratios", [])
				if raw_ratios is Array:
					for entry in raw_ratios:
						if entry is Dictionary:
							var item := _canon_or_error(entry.get("item_id", entry.get("id", "")), where + ".target_inventory_ratios", errors)
							var parts := maxi(1, _to_int(entry.get("ratio_parts", 1), 1))
							clean.append({"item_id": item, "ratio_parts": parts})
							_ensure_spawn(spawns, planner, item, parts, obj_id + " (ratio)", fixes)
				if clean.size() < 2:
					errors.append("%s: RATIO_BALANCE needs two target_inventory_ratios entries" % where)
				p["target_inventory_ratios"] = clean
			"PLACE_VOXEL":
				var key := "target_id" if p.has("target_id") else "target_voxel_id"
				var target := _canon_or_error(p.get(key, ""), "%s.%s" % [where, key], errors)
				var count := maxi(1, _to_int(p.get("required_count", 1), 1))
				p[key] = target
				p["required_count"] = count
				_ensure_inventory(inventory, target, count, obj_id + " (items to place)", fixes)
			"SORT_CLASSIFY":
				var raw_zones: Variant = p.get("zones", [])
				if (not raw_zones is Array or (raw_zones as Array).is_empty()) and p.has("target_id"):
					raw_zones = [{"zone_id": "zone_1", "label": "الصندوق", "anchor_entity": p.get("container_id", "pot_large"), "accepts": [p["target_id"]], "required_count": p.get("required_count", 1)}]
					fixes.append("%s: legacy SORT_CLASSIFY target converted to a zone" % where)
				var zones := _clean_zones(raw_zones, "accepts", "required_count", where, spawns, planner, errors, fixes)
				if zones.is_empty(): errors.append("%s: SORT_CLASSIFY needs at least one zone" % where)
				var needed := {}
				for zone in zones:
					for item_id in zone["accepts"]:
						needed[item_id] = maxi(int(needed.get(item_id, 0)), int(zone["required_count"]))
				for item in p.get("items", []):
					if item is Dictionary:
						var item_id := _canon_or_error(item.get("id", item.get("item_id", "")), where + ".items", errors)
						needed[item_id] = maxi(int(needed.get(item_id, 0)), maxi(1, _to_int(item.get("count", item.get("amount", 1)), 1)))
				var clean_items: Array = []
				var total_required := 0
				for item_id in needed:
					_ensure_inventory(inventory, str(item_id), int(needed[item_id]), obj_id + " (items to sort)", fixes)
					clean_items.append({"id": str(item_id), "count": int(needed[item_id])})
				for zone in zones: total_required += int(zone["required_count"])
				p.erase("target_id")
				p["zones"] = zones
				p["items"] = clean_items
				p["required_count"] = total_required
			"GEOMETRY_BUILD":
				var rules_g: Dictionary = p.get("geometry_rules") if p.get("geometry_rules") is Dictionary else {}
				p["geometry_rules"] = rules_g
				var req_items: Array = []
				var raw_req_items: Variant = p.get("required_items", [])
				if raw_req_items is Array:
					for ri in raw_req_items:
						if ri is Dictionary:
							var rid := _canon_or_error(ri.get("id", ri.get("item_id", "")), where + ".required_items", errors)
							var rc := maxi(1, _to_int(ri.get("count", 1), 1))
							req_items.append({"id": rid, "count": rc})
							_ensure_inventory(inventory, rid, rc, obj_id + " (geometry items)", fixes)
					p["required_items"] = req_items
					if req_items.is_empty():
						errors.append("%s: GEOMETRY_BUILD needs required_items" % where)
			"SEQUENCE_ORDER":
				var mode := str(p.get("mode", "ACTIVATE")).to_upper()
				if mode != "ACTIVATE" and mode != "PLACE":
					fixes.append("%s: invalid sequence mode replaced by ACTIVATE" % where)
					mode = "ACTIVATE"
				var raw_sequence: Variant = p.get("sequence", p.get("sequence_list", []))
				var sequence: Array = []
				var use_count := {}
				var radius := clampf(_to_float(p.get("activation_radius", 3.5), 3.5), 1.5, 6.0)
				if raw_sequence is Array:
					for si in (raw_sequence as Array).size():
						var step: Dictionary = (raw_sequence[si] as Dictionary).duplicate(true) if raw_sequence[si] is Dictionary else {"target_entity": str(raw_sequence[si])}
						var raw_target: Variant = step.get("target_entity", step.get("item_id", step.get("target_id", step.get("sign_id", ""))))
						var target := _canon_or_error(raw_target, "%s.sequence[%d]" % [where, si], errors)
						var clean_step := {"step_id": str(step.get("step_id", "s%d" % (si + 1))), "label": str(step.get("label", "الخطوة %d" % (si + 1)))}
						if mode == "ACTIVATE":
							if not ItemRegistry.is_prop(target): errors.append("%s.sequence[%d]: ACTIVATE target must be a prop" % [where, si])
							var anchor_index := maxi(0, _to_int(step.get("anchor_index", use_count.get(target, 0)), 0))
							use_count[target] = maxi(int(use_count.get(target, 0)), anchor_index + 1)
							_ensure_spawn_index(spawns, planner, target, anchor_index, obj_id + " sequence station", fixes)
							clean_step["target_entity"] = target
							clean_step["anchor_index"] = anchor_index
						else:
							clean_step["item_id"] = target
							use_count[target] = int(use_count.get(target, 0)) + 1
							_ensure_inventory(inventory, target, int(use_count[target]), obj_id + " sequence items", fixes)
						sequence.append(clean_step)
				if sequence.size() < 2: errors.append("%s: SEQUENCE_ORDER needs at least two steps" % where)
				p.erase("sequence_list")
				p["mode"] = mode
				p["sequence"] = sequence
				p["reset_on_error"] = bool(p.get("reset_on_error", true))
				p["activation_radius"] = radius
			"FLOW_CONNECT":
				var source := _canon_or_error(p.get("source_entity", p.get("source_id", "")), where + ".source_entity", errors)
				var target := _canon_or_error(p.get("target_entity", p.get("target_id", "")), where + ".target_entity", errors)
				var source_index := maxi(0, _to_int(p.get("source_index", 0), 0))
				var target_index := maxi(0, _to_int(p.get("target_index", 0), 0))
				if source == target and source_index == target_index:
					target_index += 1
					fixes.append("%s: source/target anchor duplicated; target index advanced" % where)
				_ensure_spawn_index(spawns, planner, source, source_index, obj_id + " flow source", fixes)
				_ensure_spawn_index(spawns, planner, target, target_index, obj_id + " flow target", fixes)
				var unit_ids: Array[String] = []
				var raw_units: Variant = p.get("unit_ids", p.get("unit_id", ["sandstone"]))
				if raw_units is String: raw_units = [raw_units]
				if raw_units is Array:
					for raw_unit in raw_units:
						var unit := ItemRegistry.canonical(raw_unit)
						if unit != "" and not unit_ids.has(unit): unit_ids.append(unit)
				if unit_ids.is_empty():
					unit_ids.append("sandstone")
					fixes.append("%s: defaulted flow unit to sandstone" % where)
				var radius := clampf(_to_float(p.get("connect_radius", 1.8), 1.8), 1.0, 3.0)
				var src_pos := _spawn_offset(spawns, source, source_index)
				var dst_pos := _spawn_offset(spawns, target, target_index)
				var estimate := maxi(2, ceili(Vector2(src_pos.x - dst_pos.x, src_pos.z - dst_pos.z).length()))
				var max_units := maxi(estimate, _to_int(p.get("max_units", p.get("max_allowed_units", estimate + 4)), estimate + 4))
				if max_units < estimate + 2:
					max_units = estimate + 2
					fixes.append("%s: max_units raised to allow a connected path" % where)
				_ensure_inventory(inventory, unit_ids[0], max_units, obj_id + " flow units", fixes)
				p["source_entity"] = source
				p["source_index"] = source_index
				p["target_entity"] = target
				p["target_index"] = target_index
				p["unit_ids"] = unit_ids
				p["connect_radius"] = radius
				p["estimated_units"] = estimate
				p["max_units"] = max_units
			"MEASURE_BALANCE":
				var zones := _clean_zones(p.get("zones", []), "item_ids", "target_count", where, spawns, planner, errors, fixes)
				var mode := str(p.get("mode", "EXACT")).to_upper()
				if mode != "EXACT" and mode != "RATIO":
					mode = "EXACT"
					fixes.append("%s: invalid balance mode replaced by EXACT" % where)
				if zones.size() != 2: errors.append("%s: MEASURE_BALANCE needs exactly two zones" % where)
				var ratio: Array = []
				if p.get("ratio") is Array:
					for value in p["ratio"]:
						if ratio.size() < 2: ratio.append(maxi(1, _to_int(value, 1)))
				if mode == "RATIO" and ratio.size() != 2:
					ratio = [int(zones[0].get("target_count", 1)) if zones.size() > 0 else 1, int(zones[1].get("target_count", 1)) if zones.size() > 1 else 1]
					fixes.append("%s: ratio inferred from zone counts" % where)
				for zi in zones.size():
					var zone: Dictionary = zones[zi]
					if mode == "RATIO": zone["target_count"] = int(ratio[zi]) * 2
					var count_needed := int(zone["target_count"]) + 1
					for item_id in zone["item_ids"]:
						_ensure_inventory(inventory, str(item_id), count_needed, obj_id + " balance items", fixes)
				p["mode"] = mode
				p["zones"] = zones
				if mode == "RATIO": p["ratio"] = ratio
				else: p.erase("ratio")
		obj["payload"] = p
		objectives_out.append(obj)

	quest["objectives"] = objectives_out
	env["spawns"] = spawns
	var inv_out: Array = []
	for k in inventory:
		inv_out.append({"id": k, "item_id": k, "amount": inventory[k]})
	env["initial_inventory"] = inv_out
	quest["environment_setup"] = env
	
	# ---- constraints / feedback / hints / rewards ------------------------------------------------------
	var constraints: Dictionary = quest.get("constraints") if quest.get("constraints") is Dictionary else {}
	constraints["time_limit_sec"] = maxi(0, _to_int(constraints.get("time_limit_sec", 600), 600))
	constraints["allowed_zones"] = [landmark_id]
	var forbidden: Array = []
	var raw_forbidden: Variant = constraints.get("forbidden_items", [])
	if raw_forbidden is Array:
		for item in raw_forbidden:
			var fid := ItemRegistry.canonical(item)
			if fid != "" and not forbidden.has(fid):
				forbidden.append(fid)
	forbidden.sort()
	constraints["forbidden_items"] = forbidden
	quest["constraints"] = constraints
	
	var feedback: Dictionary = quest.get("pedagogical_feedback") if quest.get("pedagogical_feedback") is Dictionary else {}
	if not feedback.has("concept_tested"): feedback["concept_tested"] = str(meta.get("core_concept", ""))
	if str(feedback.get("global_success_message", "")) == "":
		feedback["global_success_message"] = "برافو عليك! خلصت المهمة بنجاح!"
	var mis_out := {}
	var mis_in: Variant = feedback.get("misconceptions_map", {})
	if mis_in is Dictionary:
		for k in mis_in:
			mis_out[ItemRegistry.normalize_id(str(k))] = str(mis_in[k])
	feedback["misconceptions_map"] = mis_out
	quest["pedagogical_feedback"] = feedback
	
	var hints: Array = []
	var raw_hints: Variant = quest.get("hints", [])
	if raw_hints is Array:
		for hint in raw_hints:
			if hint is Dictionary and str(hint.get("text", "")).strip_edges() != "":
				hints.append({"trigger_time_sec": maxf(0.0, _to_float(hint.get("trigger_time_sec", 0), 0.0)), "text": str(hint["text"])})
	hints.sort_custom(_hint_order)
	quest["hints"] = hints
	
	var rewards: Array = []
	var raw_rewards: Variant = quest.get("rewards", [])
	if raw_rewards is Array:
		for reward in raw_rewards:
			if not reward is Dictionary:
				continue
			var rid := ItemRegistry.canonical(reward.get("item_id", reward.get("id", "")))
			if rid == "":
				warnings.append("reward '%s' unknown; removed" % str(reward.get("item_id", reward.get("id"))))
				continue
			rewards.append({"id": rid, "item_id": rid, "amount": maxi(1, _to_int(reward.get("amount", 1), 1))})
	quest["rewards"] = rewards
	
	report["quest"] = quest
	report["ok"] = errors.is_empty()
	return report
	
	
	# ---- helpers ---------------------------------------------------------------------------------------
	
static func _ring_order(a: Vector2i, b: Vector2i) -> bool:
	var ka := [maxi(absi(a.x), absi(a.y)), absi(a.x) + absi(a.y), a.x, a.y]
	var kb := [maxi(absi(b.x), absi(b.y)), absi(b.x) + absi(b.y), b.x, b.y]
	for i in 4:
		if ka[i] != kb[i]:
			return ka[i] < kb[i]
	return false
	
	
static func _hint_order(a: Dictionary, b: Dictionary) -> bool:
	return float(a["trigger_time_sec"]) < float(b["trigger_time_sec"])
	
	
static func _clean_quest_id(raw_id: String) -> String:
	var out := ""
	var last_us := false
	for ch in raw_id.to_lower():
		var ok := (ch >= "a" and ch <= "z") or (ch >= "0" and ch <= "9") or ch == "_"
		if ok:
			out += ch
			last_us = ch == "_"
		elif not last_us:
			out += "_"
			last_us = true
	while out.begins_with("_"):
		out = out.substr(1)
	while out.ends_with("_"):
		out = out.substr(0, out.length() - 1)
	return out
	
	
static func _canon_or_error(raw: Variant, where: String, errors: Array) -> String:
	var canonical := ItemRegistry.canonical(raw)
	if canonical == "":
		errors.append("%s: '%s' is not one of the 39 canonical assets" % [where, str(raw)])
		return ItemRegistry.normalize_id(str(raw))
	return canonical
	
	
static func _clean_zones(raw_zones: Variant, accepted_key: String, count_key: String, where: String, spawns: Array, planner: Dictionary, errors: Array, fixes: Array) -> Array:
	var clean: Array = []
	if not raw_zones is Array:
		return clean
	var anchor_usage := {}
	for zi in (raw_zones as Array).size():
		var raw: Variant = raw_zones[zi]
		if not raw is Dictionary:
			continue
		var zone: Dictionary = raw
		var anchor := _canon_or_error(zone.get("anchor_entity", "pot_large"), "%s.zones[%d].anchor_entity" % [where, zi], errors)
		if not ItemRegistry.is_prop(anchor):
			errors.append("%s.zones[%d]: zone anchor must be a prop" % [where, zi])
		var anchor_index := maxi(0, _to_int(zone.get("anchor_index", anchor_usage.get(anchor, 0)), 0))
		anchor_usage[anchor] = maxi(int(anchor_usage.get(anchor, 0)), anchor_index + 1)
		_ensure_spawn_index(spawns, planner, anchor, anchor_index, "%s zone %d" % [where, zi + 1], fixes)
		var ids: Array = []
		var raw_ids: Variant = zone.get(accepted_key, [])
		if raw_ids is String:
			raw_ids = [raw_ids]
		if raw_ids is Array:
			for raw_id in raw_ids:
				var item_id := ItemRegistry.canonical(raw_id)
				if item_id == "":
					errors.append("%s.zones[%d].%s: '%s' is not canonical" % [where, zi, accepted_key, str(raw_id)])
				elif not ids.has(item_id):
					ids.append(item_id)
		if ids.is_empty():
			errors.append("%s.zones[%d]: %s needs at least one asset" % [where, zi, accepted_key])
		var cleaned := {
			"zone_id": str(zone.get("zone_id", "zone_%d" % (zi + 1))),
			"label": str(zone.get("label", "منطقة %d" % (zi + 1))),
			"anchor_entity": anchor,
			"anchor_index": anchor_index,
			"radius": clampf(_to_float(zone.get("radius", 2.0), 2.0), 1.0, 4.0),
			accepted_key: ids,
			count_key: maxi(1, _to_int(zone.get(count_key, 1), 1)),
		}
		clean.append(cleaned)
	return clean
	
	
static func _ensure_spawn_index(spawns: Array, planner: Dictionary, entity_id: String, anchor_index: int, reason: String, fixes: Array) -> void:
	_ensure_spawn(spawns, planner, entity_id, anchor_index + 1, reason, fixes)
	
	
static func _spawn_offset(spawns: Array, entity_id: String, anchor_index: int) -> Vector3:
	var found := 0
	for spawn in spawns:
		if str(spawn.get("entity_id", "")) != entity_id:
			continue
		if found == anchor_index:
			var gp: Dictionary = spawn.get("grid_position", {})
			return Vector3(_to_float(gp.get("x", 0.0), 0.0), _to_float(gp.get("y", 0.0), 0.0), _to_float(gp.get("z", 0.0), 0.0))
		found += 1
	return Vector3.ZERO
	
	
static func _ensure_spawn(spawns: Array, planner: Dictionary, entity_id: String, count: int, reason: String, fixes: Array) -> void:
	if ItemRegistry.canonical(entity_id) == "":
		return
	var existing := 0
	for s in spawns:
		if s["entity_id"] == entity_id:
			existing += 1
	var missing := count - existing
	for i in maxi(0, missing):
		var cell := Vector2i.ZERO
		for c in planner["cells"]:
			if not planner["used"].has(c):
				cell = c
				planner["used"][c] = true
				break
		spawns.append({
			"entity_type": "VOXEL" if ItemRegistry.is_voxel(entity_id) else "PROP",
			"entity_id": entity_id,
			"grid_position": {"x": float(cell.x), "y": 0.0, "z": float(cell.y)},
			"rotation_y": 0.0,
		})
	if missing > 0:
		fixes.append("injected %d spawn(s) of '%s' for %s" % [missing, entity_id, reason])
	
	
static func _ensure_inventory(inventory: Dictionary, entity_id: String, count: int, reason: String, fixes: Array) -> void:
	if ItemRegistry.canonical(entity_id) == "":
		return
	if int(inventory.get(entity_id, 0)) < count:
		fixes.append("initial_inventory '%s' raised to %d for %s" % [entity_id, count, reason])
		inventory[entity_id] = count
	
	
static func _to_int(value: Variant, default_value: int) -> int:
	match typeof(value):
		TYPE_INT:
			return value
		TYPE_FLOAT:
			return roundi(value)
		TYPE_STRING:
			if (value as String).is_valid_float():
				return roundi((value as String).to_float())
	return default_value
	
	
static func _to_float(value: Variant, default_value: float) -> float:
	match typeof(value):
		TYPE_INT, TYPE_FLOAT:
			return float(value)
		TYPE_STRING:
			if (value as String).is_valid_float():
				return (value as String).to_float()
	return default_value
