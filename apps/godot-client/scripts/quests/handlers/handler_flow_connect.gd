extends BaseObjectiveHandler
## FLOW_CONNECT: build one continuous path of unit blocks from a source anchor to a target anchor.
## payload = {source_entity, source_index, target_entity, target_index, unit_ids: [ids], max_units,
##            connect_radius, estimated_units}
## Graph: placed unit voxels are nodes, 26-neighbour cells (distance <= 1.75) are edges. BFS starts at
## every node within connect_radius of the source; done when a reached node is within connect_radius
## of the target and no more than max_units blocks are used.


func get_type() -> String:
	return "FLOW_CONNECT"


func get_icon() -> String:
	return "💧"


func get_color() -> Color:
	return Color(0.3, 0.7, 1.0)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 الميه محتاجة طريق متصل من غير ولا فتحة... فين بالظبط المكان اللي المسار بيتقطع فيه؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var required := maxi(2, int(p.get("estimated_units", 5)))
	var src: Variant = anchor_of(ctx, str(p.get("source_entity", "")), int(p.get("source_index", 0)))
	var dst: Variant = anchor_of(ctx, str(p.get("target_entity", "")), int(p.get("target_index", 0)))
	if src == null or dst == null:
		return capped(0, required, false)
	var units: Array = p.get("unit_ids", [])
	var radius := float(p.get("connect_radius", 1.8))
	var max_units := int(p.get("max_units", required + 4))
	var cells := {}
	for grid in ctx["placed_voxels"]:
		if units.has(ctx["placed_voxels"][grid]):
			cells[grid] = true
	var seen := {}
	var queue: Array = []
	for cell in cells:
		if flat_distance(_world(cell), src) <= radius:
			seen[cell] = true
			queue.append(cell)
	var connected := false
	var total := maxf(0.001, flat_distance(src, dst))
	var best := total
	while not queue.is_empty():
		var c: Vector3i = queue.pop_back()
		var d_target := flat_distance(_world(c), dst)
		best = minf(best, d_target)
		if d_target <= radius:
			connected = true
		for offset in NEIGHBORS_26:
			var n: Vector3i = c + offset
			if cells.has(n) and not seen.has(n):
				seen[n] = true
				queue.append(n)
	var over_budget := cells.size() > max_units
	var done := connected and not over_budget
	var reach := clampf((total - best) / total, 0.0, 1.0) if not seen.is_empty() else 0.0
	var res := capped(roundi(reach * float(required)), required, done)
	res.merge({"connected": connected, "touching_source": not seen.is_empty(), "used_units": cells.size(), "max_units": max_units, "over_budget": over_budget})
	return res


func placement_expected(objective: Dictionary) -> Array:
	return objective.get("payload", {}).get("unit_ids", []).duplicate()


func penalize_no_progress() -> bool:
	return false


func placement_feedback(objective: Dictionary, ctx: Dictionary, item_id: String, position: Vector3, progressed: bool) -> Dictionary:
	var base := super.placement_feedback(objective, ctx, item_id, position, progressed)
	if not base.is_empty():
		return base
	var res := evaluate(objective, ctx)
	if not bool(res.get("touching_source", false)):
		return {"info_text": "💧 ابدأ المسار من جنب %s" % ItemRegistry.display_name(str(objective.get("payload", {}).get("source_entity", "")))}
	return {}


func live_feedback(_objective: Dictionary, result: Dictionary) -> Dictionary:
	if bool(result.get("over_budget", false)):
		return {
			"error": "flow_over_budget",
			"text": "💧 استخدمت %d بلوك والمسموح %d — فيه طريق أقصر للميه؟" % [int(result.get("used_units", 0)), int(result.get("max_units", 0))],
			"details": {"used": result.get("used_units", 0), "max": result.get("max_units", 0)},
		}
	return {}


func waypoint_candidates(objective: Dictionary, ctx: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	var res := evaluate(objective, ctx)
	var key := "target" if bool(res.get("touching_source", false)) else "source"
	var pos: Variant = anchor_of(ctx, str(p.get(key + "_entity", "")), int(p.get(key + "_index", 0)))
	return [pos] if pos != null else []


func protected_entities(objective: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	return [str(p.get("source_entity", "")), str(p.get("target_entity", ""))]


func zone_markers(objective: Dictionary, ctx: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	var res := evaluate(objective, ctx)
	var out: Array = []
	var src: Variant = anchor_of(ctx, str(p.get("source_entity", "")), int(p.get("source_index", 0)))
	var dst: Variant = anchor_of(ctx, str(p.get("target_entity", "")), int(p.get("target_index", 0)))
	var radius := float(p.get("connect_radius", 1.8))
	if src != null:
		out.append({"zone_id": "flow_source", "label": "💧 المنبع", "position": src, "radius": radius, "color": Color(0.3, 0.7, 1.0)})
	if dst != null:
		var label := "🌱 الهدف ✅" if bool(res.get("connected", false)) else "🌱 الهدف  %d/%d بلوك" % [int(res.get("used_units", 0)), int(res.get("max_units", 0))]
		out.append({"zone_id": "flow_target", "label": label, "position": dst, "radius": radius, "color": Color(0.45, 0.95, 0.5)})
	return out


static func _world(cell: Vector3i) -> Vector3:
	return Vector3(cell.x, cell.y, cell.z)
