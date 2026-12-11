extends BaseObjectiveHandler
## GEOMETRY_BUILD: required item counts + optional closed-loop rule (graph BFS, degree >= 2 and a
## single connected component on the XZ footprint) + optional exact perimeter.


func get_type() -> String:
	return "GEOMETRY_BUILD"


func get_icon() -> String:
	return "📐"


func get_color() -> Color:
	return Color(0.6, 0.85, 1.0)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 الشكل لازم يكون مقفول تمامًا... فيه ضلع ناقص؟ عدّ الجوانب."


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var rules: Dictionary = p.get("geometry_rules", {})
	var required := 0
	var current := 0
	var ids := {}
	for item in p.get("required_items", []):
		var need := int(item.get("count", 1))
		required += need
		current += mini(placed_count(str(item.get("id", "")), ctx), need)
		ids[str(item.get("id", ""))] = true
	var footprint := {}
	for grid in ctx["placed_voxels"]:
		if ids.has(ctx["placed_voxels"][grid]):
			footprint[Vector2i(grid.x, grid.z)] = true
	for prop in ctx["placed_props"]:
		if ids.has(prop["id"]):
			var pos: Vector3 = prop["pos"]
			footprint[Vector2i(roundi(pos.x), roundi(pos.z))] = true
	var shape_ok := true
	if bool(rules.get("is_closed_shape", false)):
		shape_ok = is_closed_loop(footprint)
	if rules.has("expected_perimeter"):
		shape_ok = shape_ok and footprint.size() == int(rules["expected_perimeter"])
	var done := current >= maxi(1, required) and shape_ok
	var res := capped(current, required, done)
	res["shape_ok"] = shape_ok
	return res


func placement_expected(objective: Dictionary) -> Array:
	var out: Array = []
	for item in objective.get("payload", {}).get("required_items", []):
		out.append(str(item.get("id", "")))
	return out


func live_feedback(objective: Dictionary, result: Dictionary) -> Dictionary:
	if int(result.get("current", 0)) >= int(result.get("required", 1)) - 1 and not bool(result.get("shape_ok", true)):
		return {"error": "geometry_open_shape", "text": str(objective.get("payload", {}).get("validation_error_text", "📐 الشكل لسه مش مقفول")), "details": {}}
	return {}


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	var surface := str(objective.get("payload", {}).get("surface_voxel_required", ""))
	return [surface] if surface != "" else []
