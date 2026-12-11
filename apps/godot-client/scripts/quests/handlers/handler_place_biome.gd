extends BaseObjectiveHandler
## PLACE_BIOME: place `target_prop` on top of `surface_voxel_required` `required_count` times.


func get_type() -> String:
	return "PLACE_BIOME"


func get_icon() -> String:
	return "🌱"


func get_color() -> Color:
	return Color(0.45, 0.95, 0.55)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 كل نبات بيحب نوع أرض معين... الأرض اللي اخترتها مناسبة؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var target := str(p.get("target_prop", ""))
	var surface := str(p.get("surface_voxel_required", ""))
	var good := 0
	var wrong := 0
	for prop in ctx["placed_props"]:
		if prop["id"] != target:
			continue
		if prop["surface"] == surface:
			good += 1
		else:
			wrong += 1
	var res := progress(good, int(p.get("required_count", 1)))
	res["wrong_surface"] = wrong
	return res


func placement_expected(objective: Dictionary) -> Array:
	return [str(objective.get("payload", {}).get("target_prop", ""))]


func live_feedback(objective: Dictionary, result: Dictionary) -> Dictionary:
	if int(result.get("wrong_surface", 0)) > 0:
		var target := str(objective.get("payload", {}).get("target_prop", ""))
		return {"error": "biome_wrong_surface", "text": "🌱 %s مش مرتاح في المكان ده... جرّب أرض تانية" % ItemRegistry.display_name(target), "details": {"target": target}}
	return {}


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	return [str(objective.get("payload", {}).get("surface_voxel_required", ""))]
