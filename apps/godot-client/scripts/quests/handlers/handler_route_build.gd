extends BaseObjectiveHandler
## ROUTE_BUILD: a connected chain of player-placed unit blocks (26-neighbourhood so ramps count)
## of `required_length`, using at most `max_allowed_units` blocks.


func get_type() -> String:
	return "ROUTE_BUILD"


func get_icon() -> String:
	return "🧱"


func get_color() -> Color:
	return Color(0.95, 0.78, 0.45)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 الطريق لازم يكون متصل من غير فراغات، وعدد الطوب محدود... تفتكر أقصر طريق إيه؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var unit_id := str(p.get("unit_id", "sandstone"))
	var max_units := int(p.get("max_allowed_units", 4))
	var required := int(p.get("required_length", max_units))
	var cells := {}
	for grid in ctx["placed_voxels"]:
		if ctx["placed_voxels"][grid] == unit_id:
			cells[grid] = true
	var largest := largest_component(cells)
	var over_budget := cells.size() > max_units
	return {
		"current": mini(largest, required), "required": required,
		"done": largest >= required and not over_budget,
		"used_units": cells.size(), "max_units": max_units, "over_budget": over_budget,
	}


func placement_expected(objective: Dictionary) -> Array:
	return [str(objective.get("payload", {}).get("unit_id", ""))]


## Every connected block counts toward the route, so a placement is never "no progress".
func penalize_no_progress() -> bool:
	return false


func live_feedback(_objective: Dictionary, result: Dictionary) -> Dictionary:
	if bool(result.get("over_budget", false)):
		return {
			"error": "route_over_budget",
			"text": "🧱 استخدمت %d طوبة والمسموح %d — في طريق أقصر؟" % [int(result.get("used_units", 0)), int(result.get("max_units", 0))],
			"details": {"used": result.get("used_units", 0), "max": result.get("max_units", 0)},
		}
	return {}


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	var out: Array = []
	for key in ["start_entity", "end_entity", "target_entity"]:
		if str(p.get(key, "")) != "":
			out.append(str(p[key]))
	return out
