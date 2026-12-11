class_name BaseObjectiveHandler
extends RefCounted
## Plugin contract for ONE objective `type` (see ARCHITECTURE.md -> "Add a new quest type").
##
## A handler is pure, deterministic GDScript: it never touches the scene tree, never polls and
## never plays audio. QuestManager owns the world and calls the hooks below only in reaction to
## gameplay signals (mined / placed / crafted / sign read / [F] activate / moved / 0.5 s tick).
##
## The `ctx` snapshot every hook receives (owned by QuestManager):
##   gathered:            {item_id: int}             quest-scoped pickups
##   dug:                 Array[[item_id, grid_y]]   excavated voxels
##   placed_voxels:       {Vector3i: item_id}        player-placed blocks still in the world
##   placed_props:        Array[{id, surface, pos}]  player-placed props still in the world
##   crafted:             {item_id: int}
##   signs_read:          {objective_id: int}
##   sequence_progress:   {objective_id: int}        SEQUENCE_ORDER cursor (mutated by apply_action)
##   proximity_distance:  Callable(entity_id, from: Vector3 = player) -> float   nearest flat distance
##   anchor_position:     Callable(entity_id, index: int) -> Vector3 | null      nth spawn of an entity
##
## Every evaluate() result is {current: int, required: int, done: bool, ...extra}.

const NEIGHBORS_26: Array[Vector3i] = [
	Vector3i(-1, -1, -1), Vector3i(-1, -1, 0), Vector3i(-1, -1, 1), Vector3i(-1, 0, -1), Vector3i(-1, 0, 0),
	Vector3i(-1, 0, 1), Vector3i(-1, 1, -1), Vector3i(-1, 1, 0), Vector3i(-1, 1, 1), Vector3i(0, -1, -1),
	Vector3i(0, -1, 0), Vector3i(0, -1, 1), Vector3i(0, 0, -1), Vector3i(0, 0, 1), Vector3i(0, 1, -1),
	Vector3i(0, 1, 0), Vector3i(0, 1, 1), Vector3i(1, -1, -1), Vector3i(1, -1, 0), Vector3i(1, -1, 1),
	Vector3i(1, 0, -1), Vector3i(1, 0, 0), Vector3i(1, 0, 1), Vector3i(1, 1, -1), Vector3i(1, 1, 0), Vector3i(1, 1, 1)
]
const NEIGHBORS_XZ: Array[Vector2i] = [Vector2i(1, 0), Vector2i(-1, 0), Vector2i(0, 1), Vector2i(0, -1)]
const DEFAULT_SOCRATIC := "🤔 ارجع اقرا وصف الخطوة الحالية كويس... إيه المطلوب بالظبط؟"


# ==============================================================================================
# Identity
# ==============================================================================================

## The objective `type` string this handler owns (e.g. "HARVEST"). Must be unique.
func get_type() -> String:
	return ""


## Checklist / hub icon.
func get_icon() -> String:
	return "🎯"


## Waypoint beacon + zone ring colour.
func get_color() -> Color:
	return Color(0.4, 0.75, 1.0)


## Socratic nudge used after repeated mistakes or when no timed hint is left.
func socratic_text(_objective: Dictionary) -> String:
	return DEFAULT_SOCRATIC


# ==============================================================================================
# Evaluation
# ==============================================================================================

## Deterministic progress. Never mutates ctx.
func evaluate(_objective: Dictionary, _ctx: Dictionary) -> Dictionary:
	return progress(0, 1)


## True when completion also needs the player to stay in range for a dwell time (PROXIMITY_SETTLE).
func requires_dwell() -> bool:
	return false


## State transition for interactive mechanics. `action` = {kind: "placed"|"activate", item_id, position}.
## May mutate the handler's own ctx sub-state (e.g. ctx.sequence_progress). Returns feedback:
##   {}                                          not handled
##   {"consumed": true, ...}                     the action belonged to this objective
##   {"error": kind, "text": String, "details"}  wrong action (QuestManager registers + buzzes)
##   {"success_text": String} / {"info_text": String}
func apply_action(_objective: Dictionary, _ctx: Dictionary, _action: Dictionary) -> Dictionary:
	return {}


## Feedback for a placement on the ACTIVE objective after evaluation. `progressed` = the step moved forward.
## Default: placing something that is not part of this step is a wrong action; a correct item that
## did not move the step forward is logged (silently) as a no-progress placement.
func placement_feedback(objective: Dictionary, _ctx: Dictionary, item_id: String, _position: Vector3, progressed: bool) -> Dictionary:
	var expected := placement_expected(objective)
	if expected.is_empty():
		return {}
	if not expected.has(item_id):
		return {"error": "wrong_item_placed", "text": "🤔 %s مش هو المطلوب في الخطوة دي" % ItemRegistry.display_name(item_id), "details": {"placed": item_id}}
	if not progressed and penalize_no_progress():
		return {"error": "no_progress_placement", "text": "", "details": {"placed": item_id}}
	return {}


## Live, non-revealing feedback after any gameplay evaluation of the active step ({} = none).
func live_feedback(_objective: Dictionary, _result: Dictionary) -> Dictionary:
	return {}


## Item ids the player is expected to place during this step ([] = placing is not part of it).
func placement_expected(_objective: Dictionary) -> Array:
	return []


func penalize_no_progress() -> bool:
	return true


# ==============================================================================================
# World presentation
# ==============================================================================================

## Waypoint candidates: Array of entity id Strings (nearest instance wins) and/or Vector3 positions.
## An empty array falls back to the quest landmark.
func waypoint_candidates(_objective: Dictionary, _ctx: Dictionary) -> Array:
	return []


## Entity ids the player must interact with but must never destroy.
func protected_entities(_objective: Dictionary) -> Array:
	return []


## On-screen context prompt near relevant entities ("" = none).
func context_prompt(_objective: Dictionary, _ctx: Dictionary, _player_pos: Vector3) -> String:
	return ""


## Ground rings + floating labels for zone mechanics:
## Array of {zone_id, label, position: Vector3, radius: float, color: Color}.
func zone_markers(_objective: Dictionary, _ctx: Dictionary) -> Array:
	return []


# ==============================================================================================
# Shared static helpers (pure)
# ==============================================================================================

static func progress(current: int, required: int) -> Dictionary:
	required = maxi(1, required)
	return {"current": mini(current, required), "required": required, "done": current >= required}


## Progress that must not show "full" before the step is actually done.
static func capped(current: int, required: int, done: bool) -> Dictionary:
	required = maxi(1, required)
	return {"current": required if done else mini(current, required - 1), "required": required, "done": done}


static func flat_distance(a: Vector3, b: Vector3) -> float:
	return Vector2(a.x - b.x, a.z - b.z).length()


static func placed_count(item_id: String, ctx: Dictionary) -> int:
	var n := 0
	for grid in ctx["placed_voxels"]:
		if ctx["placed_voxels"][grid] == item_id:
			n += 1
	for prop in ctx["placed_props"]:
		if prop["id"] == item_id:
			n += 1
	return n


## Every player-placed item still in the world: Array[{id, pos: Vector3}].
static func placed_items(ctx: Dictionary) -> Array:
	var out: Array = []
	for grid in ctx["placed_voxels"]:
		var g: Vector3i = grid
		out.append({"id": str(ctx["placed_voxels"][grid]), "pos": Vector3(g.x, g.y, g.z)})
	for prop in ctx["placed_props"]:
		out.append({"id": str(prop["id"]), "pos": prop["pos"]})
	return out


static func anchor_of(ctx: Dictionary, entity_id: String, index: int) -> Variant:
	var fn: Callable = ctx.get("anchor_position", Callable())
	if not fn.is_valid():
		return null
	return fn.call(entity_id, index)


## Counts placed items inside a zone disk: {good, wrong, ids: {id: n}}.
static func count_in_zone(items: Array, center: Vector3, radius: float, accepted: Array) -> Dictionary:
	var good := 0
	var wrong := 0
	var ids := {}
	for item in items:
		if flat_distance(item["pos"], center) <= radius + 0.01:
			ids[item["id"]] = int(ids.get(item["id"], 0)) + 1
			if accepted.has(item["id"]):
				good += 1
			else:
				wrong += 1
	return {"good": good, "wrong": wrong, "ids": ids}


## Index of the zone (in `zones`) whose disk contains `pos`, or -1.
static func zone_at(zones: Array, ctx: Dictionary, pos: Vector3) -> int:
	var best := -1
	var best_d := INF
	for i in zones.size():
		var z: Dictionary = zones[i]
		var center: Variant = anchor_of(ctx, str(z.get("anchor_entity", "")), int(z.get("anchor_index", 0)))
		if center == null:
			continue
		var d := flat_distance(pos, center)
		if d <= float(z.get("radius", 2.0)) + 0.01 and d < best_d:
			best_d = d
			best = i
	return best


static func largest_component(cells: Dictionary) -> int:
	var seen := {}
	var best := 0
	for start in cells:
		if seen.has(start):
			continue
		var size := 0
		var queue: Array = [start]
		seen[start] = true
		while not queue.is_empty():
			var cell: Vector3i = queue.pop_back()
			size += 1
			for offset in NEIGHBORS_26:
				var n: Vector3i = cell + offset
				if cells.has(n) and not seen.has(n):
					seen[n] = true
					queue.append(n)
		best = maxi(best, size)
	return best


## Graph BFS on the XZ footprint: every node degree >= 2 AND a single connected component.
static func is_closed_loop(footprint: Dictionary) -> bool:
	if footprint.size() < 4:
		return false
	for cell in footprint:
		var degree := 0
		for d in NEIGHBORS_XZ:
			if footprint.has(cell + d):
				degree += 1
		if degree < 2:
			return false
	var start: Vector2i = footprint.keys()[0]
	var seen := {start: true}
	var queue: Array = [start]
	while not queue.is_empty():
		var c: Vector2i = queue.pop_back()
		for d in NEIGHBORS_XZ:
			var n: Vector2i = c + d
			if footprint.has(n) and not seen.has(n):
				seen[n] = true
				queue.append(n)
	return seen.size() == footprint.size()
