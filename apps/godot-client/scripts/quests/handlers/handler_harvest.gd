extends BaseObjectiveHandler
## HARVEST: inventory[normalized target] >= required_count (quest-scoped pickups in ctx.gathered).


func get_type() -> String:
	return "HARVEST"


func get_icon() -> String:
	return "⛏️"


func get_color() -> Color:
	return Color(0.35, 0.9, 1.0)


func socratic_text(_objective: Dictionary) -> String:
	return "🤔 فكّر: الحاجة اللي بتدور عليها شكلها ولونها عامل إزاي؟ بص حوالين العلامة كويس."


func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	var p: Dictionary = objective.get("payload", {})
	return progress(int(ctx["gathered"].get(p.get("target_id", ""), 0)), int(p.get("required_count", 1)))


func waypoint_candidates(objective: Dictionary, _ctx: Dictionary) -> Array:
	return [str(objective.get("payload", {}).get("target_id", ""))]
