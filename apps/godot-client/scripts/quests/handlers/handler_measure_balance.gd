extends BaseObjectiveHandler
## MEASURE_BALANCE: two comparison zones ("pans") must hold exact counts (EXACT) or an exact
## proportion (RATIO: c0 : c1 == a : b for a whole k >= 1).
## payload = {mode: "EXACT"|"RATIO", ratio: [a, b], zones: [{zone_id, label, anchor_entity,
##            anchor_index, radius, item_ids: [ids], target_count}] x2}


func get_type() -> String:
	return "MEASURE_BALANCE"


func get_icon() -> String:
	return "⚖️"


func get_color() -> Color:
	return Color(0.85, 0.5, 1.0)


func socratic_text(objective: Dictionary) -> String:
	if str(objective.get("payload", {}).get("mode", "EXACT")) == "RATIO":
		return "🤔 النسبة ثابتة: لو زودت الكفة دي، لازم التانية تزيد بنفس المضاعف... عدّيت كويس؟"
	return "🤔 قارن الكفتين: كل كفة محتاجة عدد معين بالظبط، مش أكتر ولا أقل."


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var zones: Array = p.get("zones", [])
	if zones.size() != 2:
		return progress(0, 1)
	var items := placed_items(ctx)
	var counts: Array[int] = []
	var wrong := 0
	for z in zones:
		var center: Variant = anchor_of(ctx, str(z.get("anchor_entity", "")), int(z.get("anchor_index", 0)))
		var c := {"good": 0, "wrong": 0}
		if center != null:
			c = count_in_zone(items, center, float(z.get("radius", 2.0)), z.get("item_ids", []))
		counts.append(int(c["good"]))
		wrong += int(c["wrong"])
	var res: Dictionary
	if str(p.get("mode", "EXACT")) == "RATIO":
		var ratio: Array = p.get("ratio", [1, 1])
		var a := maxi(1, int(ratio[0]))
		var b := maxi(1, int(ratio[1]))
		var proportional := counts[0] > 0 and counts[0] % a == 0 and counts[0] * b == counts[1] * a
		res = capped(mini(counts[0], a) + mini(counts[1], b), a + b, proportional and wrong == 0)
		res["target_text"] = "%d : %d" % [a, b]
		res["overshoot"] = false
	else:
		var t0 := int(zones[0].get("target_count", 1))
		var t1 := int(zones[1].get("target_count", 1))
		res = capped(mini(counts[0], t0) + mini(counts[1], t1), t0 + t1, counts[0] == t0 and counts[1] == t1 and wrong == 0)
		res["target_text"] = "%d : %d" % [t0, t1]
		res["overshoot"] = counts[0] > t0 or counts[1] > t1
	res["counts"] = counts
	res["wrong"] = wrong
	res["ratio_text"] = "%d : %d" % [counts[0], counts[1]]
	return res


func placement_expected(objective: Dictionary) -> Array:
	var out: Array = []
	for z in objective.get("payload", {}).get("zones", []):
		for id in z.get("item_ids", []):
			if not out.has(id):
				out.append(id)
	return out


func penalize_no_progress() -> bool:
	return false


func placement_feedback(objective: Dictionary, ctx: Dictionary, item_id: String, position: Vector3, _progressed: bool) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var zones: Array = p.get("zones", [])
	var zi := zone_at(zones, ctx, position)
	var name := ItemRegistry.display_name(item_id)
	if zi == -1:
		if placement_expected(objective).has(item_id):
			return {"info_text": "⚖️ حط %s جوّه دايرة الكفة" % name}
		return super.placement_feedback(objective, ctx, item_id, position, false)
	var zone: Dictionary = zones[zi]
	if not (zone.get("item_ids", []) as Array).has(item_id):
		return {"error": "wrong_pan", "text": "🤔 %s مش مكانه في «%s»" % [name, zone.get("label", "")], "details": {"placed": item_id, "zone_id": zone.get("zone_id", "")}}
	var res := evaluate(objective, ctx)
	if bool(res.get("overshoot", false)):
		return {"error": "balance_overshoot", "text": "⚖️ الكفتين دلوقتي %s والمطلوب %s — شيل الزيادة" % [res["ratio_text"], res["target_text"]], "details": {"counts": res["ratio_text"]}}
	return {"info_text": "⚖️ الكفتين دلوقتي %s — المطلوب %s" % [res["ratio_text"], res["target_text"]]}


func waypoint_candidates(objective: Dictionary, ctx: Dictionary) -> Array:
	var zones: Array = objective.get("payload", {}).get("zones", [])
	var res := evaluate(objective, ctx)
	var counts: Array = res.get("counts", [0, 0])
	var out: Array = []
	for i in zones.size():
		var center: Variant = anchor_of(ctx, str(zones[i].get("anchor_entity", "")), int(zones[i].get("anchor_index", 0)))
		if center != null and (i >= counts.size() or int(counts[i]) < int(zones[i].get("target_count", 1))):
			out.append(center)
	return out


func protected_entities(objective: Dictionary) -> Array:
	var out: Array = []
	for z in objective.get("payload", {}).get("zones", []):
		out.append(str(z.get("anchor_entity", "")))
	return out


func zone_markers(objective: Dictionary, ctx: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	var zones: Array = p.get("zones", [])
	var res := evaluate(objective, ctx)
	var counts: Array = res.get("counts", [0, 0])
	var ratio: Array = p.get("ratio", [])
	var out: Array = []
	for i in zones.size():
		var z: Dictionary = zones[i]
		var center: Variant = anchor_of(ctx, str(z.get("anchor_entity", "")), int(z.get("anchor_index", 0)))
		if center == null:
			continue
		var want := str(ratio[i]) + " جزء" if str(p.get("mode", "EXACT")) == "RATIO" and i < ratio.size() else str(z.get("target_count", 1))
		out.append({
			"zone_id": str(z.get("zone_id", "pan_%d" % i)),
			"label": "⚖️ %s  %d (المطلوب %s)" % [z.get("label", ""), int(counts[i]) if i < counts.size() else 0, want],
			"position": center, "radius": float(z.get("radius", 2.0)), "color": Color(0.85, 0.5, 1.0) if i == 0 else Color(1.0, 0.75, 0.35),
		})
	return out
