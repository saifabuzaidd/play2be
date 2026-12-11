extends BaseObjectiveHandler
## SORT_CLASSIFY: place items into the zone (ring around an anchor prop) of the group they belong to.
## payload.zones = [{zone_id, label, anchor_entity, anchor_index, radius, accepts: [ids], required_count}]
## Done when every zone holds its required_count of accepted items AND no zone holds a misplaced item
## (a misplaced block can be mined back, which removes it from ctx.placed_voxels).

const ZONE_COLORS: Array[Color] = [Color(0.98, 0.76, 0.25), Color(0.35, 0.78, 1.0), Color(0.55, 0.95, 0.5), Color(1.0, 0.5, 0.6)]


func get_type() -> String:
	return "SORT_CLASSIFY"


func get_icon() -> String:
	return "🗂️"


func get_color() -> Color:
	return Color(0.98, 0.76, 0.25)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 فكّر في خصائص كل خامة... بتلمع؟ بتوصل الحرارة؟ تنتمي لأنهي مجموعة؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var zones: Array = objective.get("payload", {}).get("zones", [])
	if zones.is_empty():
		return progress(0, 1)
	var items := placed_items(ctx)
	var current := 0
	var required := 0
	var misplaced := 0
	var per_zone: Array = []
	for z in zones:
		var need := maxi(1, int(z.get("required_count", 1)))
		required += need
		var center: Variant = anchor_of(ctx, str(z.get("anchor_entity", "")), int(z.get("anchor_index", 0)))
		var counts := {"good": 0, "wrong": 0}
		if center != null:
			counts = count_in_zone(items, center, float(z.get("radius", 2.0)), z.get("accepts", []))
		current += mini(int(counts["good"]), need)
		misplaced += int(counts["wrong"])
		per_zone.append({"zone_id": z.get("zone_id", ""), "label": z.get("label", ""), "count": counts["good"], "required": need, "wrong": counts["wrong"]})
	var res := capped(current, required, current >= required and misplaced == 0)
	res["misplaced"] = misplaced
	res["zones"] = per_zone
	return res


func placement_expected(objective: Dictionary) -> Array:
	var out: Array = []
	for z in objective.get("payload", {}).get("zones", []):
		for id in z.get("accepts", []):
			if not out.has(id):
				out.append(id)
	return out


func placement_feedback(objective: Dictionary, ctx: Dictionary, item_id: String, position: Vector3, _progressed: bool) -> Dictionary:
	var zones: Array = objective.get("payload", {}).get("zones", [])
	var zi := zone_at(zones, ctx, position)
	var name := ItemRegistry.display_name(item_id)
	if zi == -1:
		if placement_expected(objective).has(item_id):
			return {"info_text": "📦 حط %s جوّه دايرة المجموعة اللي ينتمي لها" % name}
		return super.placement_feedback(objective, ctx, item_id, position, false)
	var zone: Dictionary = zones[zi]
	if (zone.get("accepts", []) as Array).has(item_id):
		var res := evaluate(objective, ctx)
		var zone_state: Dictionary = res["zones"][zi]
		return {"success_text": "✅ %s مكانه صح في «%s» (%d/%d)" % [name, zone.get("label", ""), mini(int(zone_state["count"]), int(zone_state["required"])), int(zone_state["required"])]}
	return {
		"error": "wrong_zone",
		"text": "🤔 %s مش من مجموعة «%s»... فكّر في خصايصه، واكسره وحطه في المكان الصح" % [name, zone.get("label", "")],
		"details": {"placed": item_id, "zone_id": zone.get("zone_id", "")},
	}


func penalize_no_progress() -> bool:
	return false


func waypoint_candidates(objective: Dictionary, ctx: Dictionary) -> Array:
	var zones: Array = objective.get("payload", {}).get("zones", [])
	var res := evaluate(objective, ctx)
	var out: Array = []
	for i in zones.size():
		var st: Dictionary = res.get("zones", [])[i] if i < (res.get("zones", []) as Array).size() else {}
		if int(st.get("count", 0)) < int(st.get("required", 1)) or int(st.get("wrong", 0)) > 0:
			var center: Variant = anchor_of(ctx, str(zones[i].get("anchor_entity", "")), int(zones[i].get("anchor_index", 0)))
			if center != null:
				out.append(center)
	return out


func protected_entities(objective: Dictionary) -> Array:
	var out: Array = []
	for z in objective.get("payload", {}).get("zones", []):
		out.append(str(z.get("anchor_entity", "")))
	return out


func zone_markers(objective: Dictionary, ctx: Dictionary) -> Array:
	var zones: Array = objective.get("payload", {}).get("zones", [])
	var res := evaluate(objective, ctx)
	var out: Array = []
	for i in zones.size():
		var z: Dictionary = zones[i]
		var center: Variant = anchor_of(ctx, str(z.get("anchor_entity", "")), int(z.get("anchor_index", 0)))
		if center == null:
			continue
		var st: Dictionary = res["zones"][i]
		out.append({
			"zone_id": str(z.get("zone_id", "zone_%d" % i)),
			"label": "🗂️ %s  %d/%d" % [z.get("label", ""), mini(int(st["count"]), int(st["required"])), int(st["required"])],
			"position": center, "radius": float(z.get("radius", 2.0)), "color": ZONE_COLORS[i % ZONE_COLORS.size()],
		})
	return out
