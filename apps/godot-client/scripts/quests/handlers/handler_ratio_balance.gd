extends BaseObjectiveHandler
## RATIO_BALANCE: gathered counts must equal k * ratio_parts for one common k >= 1.


func get_type() -> String:
	return "RATIO_BALANCE"


func get_icon() -> String:
	return "⚖️"


func get_color() -> Color:
	return Color(0.85, 0.5, 1.0)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 النسبة يعني كل جزء من ده قصاده كام جزء من التاني؟ راجع الأعداد اللي معاك."


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var entries: Array = objective.get("payload", {}).get("target_inventory_ratios", [])
	if entries.size() < 2:
		return progress(0, 1)
	var counts: Array[int] = []
	var parts: Array[int] = []
	var total_parts := 0
	for e in entries:
		counts.append(int(ctx["gathered"].get(e["item_id"], 0)))
		parts.append(maxi(1, int(e["ratio_parts"])))
		total_parts += parts[-1]
	var k := -1
	var exact := true
	for i in counts.size():
		if counts[i] % parts[i] != 0:
			exact = false
			break
		var ki := counts[i] / parts[i]
		if k == -1:
			k = ki
		elif ki != k:
			exact = false
			break
	var done := exact and k >= 1
	var prog := 0
	var overshoot := false
	var min_batches := 1 << 30
	for i in counts.size():
		min_batches = mini(min_batches, counts[i] / parts[i])
	for i in counts.size():
		prog += mini(counts[i], parts[i])
		if counts[i] > parts[i] * maxi(1, min_batches):
			overshoot = true
	return {
		"current": total_parts if done else mini(prog, total_parts - 1), "required": total_parts, "done": done,
		"overshoot": overshoot and not done, "ratio_text": _join(counts), "target_text": _join(parts),
	}


func live_feedback(_objective: Dictionary, result: Dictionary) -> Dictionary:
	if bool(result.get("overshoot", false)):
		return {"error": "ratio_overshoot", "text": "⚖️ النسبة دلوقتي %s — راجع الأعداد" % str(result.get("ratio_text", "")), "details": {"ratio": result.get("ratio_text", "")}}
	return {}


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	var out: Array = []
	for e in objective.get("payload", {}).get("target_inventory_ratios", []):
		out.append(str(e.get("item_id", "")))
	return out


static func _join(values: Array[int]) -> String:
	var parts := PackedStringArray()
	for v in values:
		parts.append(str(v))
	return ":".join(parts)
