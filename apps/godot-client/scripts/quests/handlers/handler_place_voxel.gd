extends BaseObjectiveHandler
## PLACE_VOXEL: place `required_count` blocks/props of the target id anywhere in the quest area.


func get_type() -> String:
	return "PLACE_VOXEL"


func get_icon() -> String:
	return "🧊"


func get_color() -> Color:
	return Color(0.4, 0.75, 1.0)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 راجع نوع البلوك اللي اخترته... هو ده المطلوب فعلًا؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	return progress(placed_count(_target(p), ctx), int(p.get("required_count", 1)))


func placement_expected(objective: Dictionary) -> Array:
	return [_target(objective.get("payload", {}))]


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	var out: Array = []
	if str(p.get("surface_voxel_required", "")) != "":
		out.append(str(p["surface_voxel_required"]))
	return out


static func _target(p: Dictionary) -> String:
	return str(p.get("target_id", p.get("target_voxel_id", "")))
