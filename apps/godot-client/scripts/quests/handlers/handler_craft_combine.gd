extends BaseObjectiveHandler
## CRAFT_COMBINE: craft the output at the station prop ([C]). Ingredient / station checks run in
## QuestManager.notify_crafted (they consume inventory); this handler only counts the results.


func get_type() -> String:
	return "CRAFT_COMBINE"


func get_icon() -> String:
	return "🔨"


func get_color() -> Color:
	return Color(1.0, 0.55, 0.2)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 قبل ما تصنع: معاك كل المكونات؟ وإنت واقف جنب مكان التصنيع الصح؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	return progress(int(ctx["crafted"].get(p.get("output_entity_id", ""), 0)), int(p.get("required_count", 1)))


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	return [str(objective.get("payload", {}).get("craft_station_prop", ""))]


func protected_entities(objective: Dictionary) -> Array:
	return [str(objective.get("payload", {}).get("craft_station_prop", ""))]


func context_prompt(objective: Dictionary, ctx: Dictionary, player_pos: Vector3) -> String:
	var p: Dictionary = objective.get("payload", {})
	var fn: Callable = ctx.get("proximity_distance", Callable())
	if fn.is_valid() and float(fn.call(str(p.get("craft_station_prop", "")), player_pos)) <= 3.5:
		return "[C] اصنع %s" % ItemRegistry.display_name(str(p.get("output_entity_id", "")))
	return ""
