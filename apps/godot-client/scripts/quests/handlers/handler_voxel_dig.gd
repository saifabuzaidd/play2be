extends BaseObjectiveHandler
## VOXEL_DIG: excavated voxels matching target_voxel_id with grid y <= min_depth_y >= expected_volume.


func get_type() -> String:
	return "VOXEL_DIG"


func get_icon() -> String:
	return "🕳️"


func get_color() -> Color:
	return Color(0.35, 0.9, 1.0)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 يمكن اللي بتدور عليه مدفون أعمق... جرّب تحفر لتحت."


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var target := str(p.get("target_voxel_id", ""))
	var max_y := float(p.get("min_depth_y", 100.0))
	var n := 0
	for entry in ctx["dug"]:
		if entry[0] == target and float(entry[1]) <= max_y:
			n += 1
	return progress(n, int(p.get("expected_volume", 1)))


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	return [str(objective.get("payload", {}).get("target_voxel_id", ""))]
