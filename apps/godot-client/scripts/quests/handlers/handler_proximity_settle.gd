extends BaseObjectiveHandler
## PROXIMITY_SETTLE: every rule must hold. NEAR: d <= max_distance. FAR_FROM: d >= min_distance.
## Completion additionally needs a dwell time (QuestManager tick), see requires_dwell().


func get_type() -> String:
	return "PROXIMITY_SETTLE"


func get_icon() -> String:
	return "📍"


func get_color() -> Color:
	return Color(0.55, 1.0, 0.45)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 المسافة مهمة! قرّب أكتر من الهدف واستنى لحظة مكانك."


func requires_dwell() -> bool:
	return true


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var rules: Array = objective.get("payload", {}).get("proximity_rules", [])
	var distance_fn: Callable = ctx.get("proximity_distance", Callable())
	var satisfied := 0
	var nearest := INF
	for rule in rules:
		var d: float = float(distance_fn.call(str(rule.get("target_entity", "")))) if distance_fn.is_valid() else INF
		nearest = minf(nearest, d)
		var ok := false
		if str(rule.get("rule", "NEAR")) == "FAR_FROM":
			ok = d >= float(rule.get("min_distance", rule.get("max_distance", 4.0)))
		else:
			ok = d <= float(rule.get("max_distance", 4.0))
		if ok:
			satisfied += 1
	var required := maxi(1, rules.size())
	return {"current": satisfied, "required": required, "done": satisfied >= required, "in_range": satisfied >= required, "distance": nearest}


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	var out: Array = []
	for rule in objective.get("payload", {}).get("proximity_rules", []):
		if str(rule.get("rule", "NEAR")) == "NEAR":
			out.append(str(rule.get("target_entity", "")))
	return out


func protected_entities(objective: Dictionary) -> Array:
	var out: Array = []
	for rule in objective.get("payload", {}).get("proximity_rules", []):
		out.append(str(rule.get("target_entity", "")))
	return out


func context_prompt(objective: Dictionary, ctx: Dictionary, _player_pos: Vector3) -> String:
	return "⏳ خليك هنا لحظة..." if bool(evaluate(objective, ctx).get("in_range", false)) else ""
