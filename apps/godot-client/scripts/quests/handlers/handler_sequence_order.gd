extends BaseObjectiveHandler
## SEQUENCE_ORDER: perform steps in a strict order.
##   mode ACTIVATE: walk to each station (anchor prop) and press [F] in order.
##   mode PLACE:    place the listed items one after another in order.
## payload = {mode, sequence: [{step_id, label, target_entity, anchor_index} | {step_id, label, item_id}],
##            reset_on_error: bool, activation_radius: float}
## The cursor lives in ctx.sequence_progress[objective_id] and only apply_action() moves it.


func get_type() -> String:
	return "SEQUENCE_ORDER"


func get_icon() -> String:
	return "🔢"


func get_color() -> Color:
	return Color(1.0, 0.62, 0.85)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 الترتيب مهم! إيه الخطوة اللي لازم تحصل الأول عشان اللي بعدها ينفع؟"


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var seq: Array = objective.get("payload", {}).get("sequence", [])
	var cursor := _cursor(objective, ctx)
	var res := progress(cursor, maxi(1, seq.size()))
	res["next_label"] = str(seq[cursor].get("label", "")) if cursor < seq.size() else ""
	return res


func apply_action(objective: Dictionary, ctx: Dictionary, action: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	var seq: Array = p.get("sequence", [])
	var cursor := _cursor(objective, ctx)
	if cursor >= seq.size():
		return {}
	var mode := str(p.get("mode", "ACTIVATE"))
	var kind := str(action.get("kind", ""))
	if mode == "ACTIVATE" and kind == "activate":
		return _activate(objective, ctx, seq, cursor, action.get("position", Vector3.ZERO))
	if mode == "PLACE" and kind == "placed":
		var item_id := str(action.get("item_id", ""))
		var expected := str(seq[cursor].get("item_id", ""))
		if item_id == expected:
			return _advance(objective, ctx, seq, cursor)
		for step in seq:
			if str(step.get("item_id", "")) == item_id:
				return _wrong(objective, ctx, str(seq[cursor].get("label", "")), {"placed": item_id, "expected": expected})
	return {}


func _activate(objective: Dictionary, ctx: Dictionary, seq: Array, cursor: int, player_pos: Vector3) -> Dictionary:
	var radius := float(objective.get("payload", {}).get("activation_radius", 3.5))
	var best := -1
	var best_d := radius
	for i in seq.size():
		var pos: Variant = anchor_of(ctx, str(seq[i].get("target_entity", "")), int(seq[i].get("anchor_index", 0)))
		if pos == null:
			continue
		var d := flat_distance(player_pos, pos)
		if d <= best_d:
			best_d = d
			best = i
	if best == -1:
		return {}
	if _same_station(seq[best], seq[cursor]):
		return _advance(objective, ctx, seq, cursor)
	for i in cursor:
		if _same_station(seq[best], seq[i]):
			return {"consumed": true, "info_text": "✔️ «%s» اتعملت خلاص... الخطوة الجاية: «%s»" % [seq[i].get("label", ""), seq[cursor].get("label", "")]}
	return _wrong(objective, ctx, str(seq[cursor].get("label", "")), {"activated": seq[best].get("step_id", ""), "expected": seq[cursor].get("step_id", "")})


func _advance(objective: Dictionary, ctx: Dictionary, seq: Array, cursor: int) -> Dictionary:
	ctx["sequence_progress"][str(objective.get("objective_id", ""))] = cursor + 1
	var label := str(seq[cursor].get("label", ""))
	var text := "✅ %s" % label
	if cursor + 1 < seq.size():
		text += " — اللي بعدها: «%s»" % str(seq[cursor + 1].get("label", ""))
	return {"consumed": true, "success_text": text, "activated": str(seq[cursor].get("target_entity", seq[cursor].get("item_id", "")))}


func _wrong(objective: Dictionary, ctx: Dictionary, expected_label: String, details: Dictionary) -> Dictionary:
	var reset := bool(objective.get("payload", {}).get("reset_on_error", true))
	if reset:
		ctx["sequence_progress"][str(objective.get("objective_id", ""))] = 0
	details["reset"] = reset
	var text := "🔁 مش دي الخطوة اللي عليها الدور! الترتيب مهم"
	text += " — هنبدأ من الأول." if reset else " — الخطوة المطلوبة: «%s»" % expected_label
	return {"consumed": true, "error": "sequence_wrong_order", "text": text, "details": details}


func placement_expected(objective: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	if str(p.get("mode", "ACTIVATE")) != "PLACE":
		return []
	var out: Array = []
	for step in p.get("sequence", []):
		out.append(str(step.get("item_id", "")))
	return out


## Order mistakes are reported by apply_action(); only foreign items are flagged here.
func placement_feedback(objective: Dictionary, ctx: Dictionary, item_id: String, position: Vector3, _progressed: bool) -> Dictionary:
	if placement_expected(objective).has(item_id):
		return {}
	return super.placement_feedback(objective, ctx, item_id, position, true)


func waypoint_candidates(objective: Dictionary, ctx: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	var seq: Array = p.get("sequence", [])
	var cursor := _cursor(objective, ctx)
	if cursor >= seq.size() or str(p.get("mode", "ACTIVATE")) != "ACTIVATE":
		return []
	var pos: Variant = anchor_of(ctx, str(seq[cursor].get("target_entity", "")), int(seq[cursor].get("anchor_index", 0)))
	return [pos] if pos != null else [str(seq[cursor].get("target_entity", ""))]


func protected_entities(objective: Dictionary) -> Array:
	var out: Array = []
	for step in objective.get("payload", {}).get("sequence", []):
		if step.has("target_entity"):
			out.append(str(step["target_entity"]))
	return out


func context_prompt(objective: Dictionary, ctx: Dictionary, player_pos: Vector3) -> String:
	var p: Dictionary = objective.get("payload", {})
	var seq: Array = p.get("sequence", [])
	var cursor := _cursor(objective, ctx)
	if cursor >= seq.size():
		return ""
	if str(p.get("mode", "ACTIVATE")) == "PLACE":
		return "🔢 الخطوة %d: حط %s" % [cursor + 1, ItemRegistry.display_name(str(seq[cursor].get("item_id", "")))]
	var radius := float(p.get("activation_radius", 3.5))
	for step in seq:
		var pos: Variant = anchor_of(ctx, str(step.get("target_entity", "")), int(step.get("anchor_index", 0)))
		if pos != null and flat_distance(player_pos, pos) <= radius:
			return "[F] فعّل «%s»" % str(step.get("label", ""))
	return ""


func zone_markers(objective: Dictionary, ctx: Dictionary) -> Array:
	var p: Dictionary = objective.get("payload", {})
	if str(p.get("mode", "ACTIVATE")) != "ACTIVATE":
		return []
	var seq: Array = p.get("sequence", [])
	var cursor := _cursor(objective, ctx)
	var out: Array = []
	for i in seq.size():
		var pos: Variant = anchor_of(ctx, str(seq[i].get("target_entity", "")), int(seq[i].get("anchor_index", 0)))
		if pos == null:
			continue
		var state := "✅" if i < cursor else ("👉" if i == cursor else "⏳")
		out.append({
			"zone_id": str(seq[i].get("step_id", "s%d" % i)), "label": "%s %d. %s" % [state, i + 1, seq[i].get("label", "")],
			"position": pos, "radius": 1.2, "color": Color(0.5, 1.0, 0.55) if i < cursor else get_color(),
		})
	return out


func _cursor(objective: Dictionary, ctx: Dictionary) -> int:
	return int(ctx.get("sequence_progress", {}).get(str(objective.get("objective_id", "")), 0))


static func _same_station(a: Dictionary, b: Dictionary) -> bool:
	return str(a.get("target_entity", "")) == str(b.get("target_entity", "")) and int(a.get("anchor_index", 0)) == int(b.get("anchor_index", 0))
