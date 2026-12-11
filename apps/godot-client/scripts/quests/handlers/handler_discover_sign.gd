extends BaseObjectiveHandler
## DISCOVER_SIGN: read quest signs (optionally in a strict order). Reading happens in
## QuestManager.try_interact -> _read_sign, which increments ctx.signs_read[objective_id].


func get_type() -> String:
	return "DISCOVER_SIGN"


func get_icon() -> String:
	return "📜"


func get_color() -> Color:
	return Color(1.0, 0.82, 0.25)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 فيه لافتات لازم تتقري بالترتيب... أنهي واحدة المفروض تبدأ بيها؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var seq: Array = objective.get("payload", {}).get("sequence_list", [])
	return progress(int(ctx["signs_read"].get(objective.get("objective_id", ""), 0)), maxi(1, seq.size()))


func waypoint_candidates(objective: Dictionary, ctx: Dictionary) -> Array:
	return [_next_sign_id(objective, ctx)]


func protected_entities(objective: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	var ids: Array = [str(p.get("sign_id", "sign"))]
	for step in p.get("sequence_list", []):
		ids.append(str(step.get("sign_id", "sign")))
	return ids


func context_prompt(objective: Dictionary, ctx: Dictionary, player_pos: Vector3) -> String:
	var fn: Callable = ctx.get("proximity_distance", Callable())
	if not fn.is_valid():
		return ""
	for sign_id in protected_entities(objective):
		if float(fn.call(str(sign_id), player_pos)) <= 4.0:
			return "[F] اقرأ اللافتة"
	return ""


func _next_sign_id(objective: Dictionary, ctx: Dictionary) -> String:
	var p: Dictionary = objective.get("payload", {})
	var seq: Array = p.get("sequence_list", [])
	if seq.is_empty():
		return str(p.get("sign_id", "sign"))
	var idx := mini(int(ctx["signs_read"].get(str(objective.get("objective_id", "")), 0)), seq.size() - 1)
	return str(seq[idx].get("sign_id", "sign"))
