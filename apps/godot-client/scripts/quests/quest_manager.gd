class_name QuestManager
extends Node
## QuestManager: stages ONE validated quest at a time and evaluates it reactively.
##
## - Quest delivery comes only from GameManager (EventBus.quest_payload_ready); a quest is staged
##   once per GameManager.quest_serial, so there is no double load / duplicate spawn.
## - No scene-tree polling: evaluation runs in response to VoxelManager / Player / HUD signals.
##   `_process` only advances the quest timer and emits a 0.5 s tick that drives timed hints,
##   the time limit, PROXIMITY dwell and waypoint refresh.
## - Every objective type is a plugin (scripts/quests/handlers/*, ObjectiveHandlerRegistry):
##   evaluation, wrong-action feedback, Socratic text, waypoint targets, prompts and zone rings all
##   come from the handler. QuestManager owns the world, the ctx snapshot and telemetry only.
## - Audio is never played from here: gameplay moments are emitted on EventBus and AudioManager
##   reacts (objective_completed, wrong_action_triggered, hint_triggered, quest_completed, ...).
## - All spawned quest entities live under one top-level `QuestRoot` and are torn down on restage.
## - Gameplay is fully offline; telemetry is buffered through EventTracker and uploaded by
##   GameManager at safe transitions (option A).

const WaypointBeaconScript = preload("res://scripts/ui/waypoint_beacon.gd")

# ---- legacy signals (kept for compatibility with older UI code) ------------------------------
signal quest_loaded(quest: Variant)
signal quest_progressed(quest: Variant)
signal quest_completed(quest: Variant)
signal quest_info_loaded(title: String, description: String)
signal objective_progress_updated(step_index: int, total_steps: int, description: String)
signal quest_completed_signal(quest_id: String, rewards: Array)
signal misconception_triggered(feedback_text: String)
signal hint_unlocked(hint_text: String)
signal quest_failed(reason: String)
signal sign_read(story_text: String, hint_text: String)
signal target_waypoint_updated(target_position: Vector3, show_marker: bool)

# ---- HUD signals ---------------------------------------------------------------------------------
signal quest_staged(view: Dictionary)
signal objective_state_changed(index: int, current: int, required: int, done: bool)
signal active_objective_changed(index: int)
signal timer_ticked(elapsed_sec: int, limit_sec: int)
signal context_prompt_changed(text: String)
signal socratic_prompt(text: String)
signal feedback_toast(text: String, kind: String)
signal quest_completed_detail(summary: Dictionary)

const TICK_SEC := 0.5
const PROXIMITY_DWELL_SEC := 1.0
const SIGN_RANGE := 4.0
const STATION_RANGE := 3.5
const ERROR_STREAK_FOR_SOCRATIC := 2
const MISCONCEPTION_COOLDOWN_SEC := 8.0
const VOXEL_DIR := "res://prefabs/voxels/"

var voxel_manager: VoxelManager
var hud: Node
var player: Node3D

var current_quest: Dictionary = {}
var quest_source: String = ""
var objectives: Array = []
var objective_index: int = 0
var objective_states: Array = []  # [{current, required, done}]
var anchor_pos: Vector3 = Vector3.ZERO
var landmark_id: String = ""

var quest_timer: float = 0.0
var is_running: bool = false
var is_finished: bool = false

var ctx: Dictionary = {}
var entity_props: Dictionary = {}     # entity_id -> Array[Node3D] (live instances)
var entity_voxels: Dictionary = {}    # entity_id -> Array[Vector3i] (live cells)
var spawn_positions: Dictionary = {}  # entity_id -> Array[Vector3] in spawn order (stable anchors)

var _staged_serial: int = 0
var _stage_count: int = 0
var _quest_root: Node3D
var _beacon: Node3D
var _zone_layer: ZoneMarkerLayer
var _tick_accum: float = 0.0
var _last_second: int = -1
var _hint_pointer: int = 0
var _hints_shown: int = 0
var _hints_requested: int = 0
var _error_count: int = 0
var _attempt_number: int = 1
var _attempt_counts: Dictionary = {}


func quest_id_for_attempt() -> String:
	return str(current_quest.get("quest_id", ""))

var _error_streak: int = 0
var _misconception_times: Dictionary = {}
var _dwell_time: float = 0.0
var _context_prompt: String = ""
var _waypoint_pos: Vector3 = Vector3.ZERO
var _waypoint_visible: bool = false
var _voxel_types: Dictionary = {}


func _ready() -> void:
	add_to_group("quest_manager")
	set_process(false)
	_quest_root = Node3D.new()
	_quest_root.name = "QuestRoot"
	_quest_root.top_level = true
	add_child(_quest_root)
	_beacon = WaypointBeaconScript.new()
	_beacon.name = "WaypointBeacon"
	_beacon.top_level = true
	add_child(_beacon)
	_zone_layer = ZoneMarkerLayer.new()
	_zone_layer.name = "ZoneMarkers"
	add_child(_zone_layer)
	EventBus.quest_payload_ready.connect(_on_quest_payload_ready)
	EventBus.quest_unavailable.connect(_on_quest_unavailable)
	_connect_world.call_deferred()


func _connect_world() -> void:
	voxel_manager = get_tree().get_first_node_in_group("voxel_manager") as VoxelManager
	hud = get_tree().get_first_node_in_group("hud")
	player = get_tree().get_first_node_in_group("player") as Node3D
	if voxel_manager:
		if not voxel_manager.voxel_mined.is_connected(_on_voxel_mined):
			voxel_manager.voxel_mined.connect(_on_voxel_mined)
		if not voxel_manager.block_placed.is_connected(_on_block_placed):
			voxel_manager.block_placed.connect(_on_block_placed)
	if player and player.has_signal("position_changed"):
		if not player.is_connected("position_changed", _on_player_moved):
			player.connect("position_changed", _on_player_moved)
	# A quest may have been delivered before this scene finished loading.
	if GameManager.quest_serial > _staged_serial and not GameManager.current_quest.is_empty():
		_stage(GameManager.current_quest, GameManager.current_source, GameManager.quest_serial)


static func _handler(objective: Dictionary) -> BaseObjectiveHandler:
	return ObjectiveHandlerRegistry.for_objective(objective)


# ==============================================================================================
# Loading / staging
# ==============================================================================================

func _on_quest_payload_ready(_quest: Dictionary, _source: String) -> void:
	# Defer so every listener sees the same frame; staging reads the authoritative GameManager copy.
	_stage_pending.call_deferred()


func _stage_pending() -> void:
	if GameManager.quest_serial > _staged_serial and voxel_manager != null:
		_stage(GameManager.current_quest, GameManager.current_source, GameManager.quest_serial)


func _on_quest_unavailable(reason: String) -> void:
	if is_running:
		return
	_set_waypoint(Vector3.ZERO, false)
	_set_context_prompt("")
	_zone_layer.sync([])
	feedback_toast.emit(reason, "info")


## Manual/legacy entry point (editor tools, tests). Validates before staging.
func load_quest_from_json(json_string: String) -> bool:
	var parsed := QuestParser.parse_document(json_string)
	if not parsed["ok"]:
		push_error("[QuestManager] Invalid quest JSON: %s" % parsed["error"])
		return false
	var result := QuestParser.validate(parsed["data"])
	if not result["ok"]:
		push_error("[QuestManager] Quest rejected: %s" % str(result["errors"]))
		return false
	_stage(result["quest"], "manual", maxi(_staged_serial + 1, GameManager.quest_serial))
	return true


func _stage(quest: Dictionary, source: String, serial: int) -> void:
	_staged_serial = serial
	_stage_count += 1
	_teardown()
	current_quest = quest
	quest_source = source
	objectives = quest.get("objectives", [])
	objective_index = 0
	objective_states = []
	for obj in objectives:
		objective_states.append({"current": 0, "required": 1, "done": false})
	var env: Dictionary = quest.get("environment_setup", {})
	landmark_id = str(env.get("landmark_id", "tent_spawn"))
	anchor_pos = QuestParser.landmark_position(landmark_id)
	_reset_context()
	_spawn_environment(env)
	_grant_initial_inventory(env)

	quest_timer = 0.0
	_tick_accum = 0.0
	_last_second = -1
	_hint_pointer = 0
	_hints_shown = 0
	_hints_requested = 0
	_error_count = 0
	_attempt_counts[quest_id_for_attempt()] = int(_attempt_counts.get(quest_id_for_attempt(), 0)) + 1
	_attempt_number = int(_attempt_counts[quest_id_for_attempt()])
	_error_streak = 0
	_dwell_time = 0.0
	_misconception_times.clear()
	is_finished = false
	is_running = true
	set_process(true)
	GameManager.mark_quest_started()

	_evaluate_all(false)
	var meta: Dictionary = quest.get("meta", {})
	var view := get_quest_view()
	quest_staged.emit(view)
	quest_info_loaded.emit(str(meta.get("title", quest.get("title", ""))), str(meta.get("core_concept", "")))
	quest_loaded.emit(quest)
	_announce_active_objective()
	EventBus.quest_started.emit(str(quest.get("quest_id", "")))
	_track("quest_started", {"source": source, "landmark_id": landmark_id, "objectives": objectives.size()})
	print("[QuestManager] Staged quest '%s' from %s at %s (stage #%d)" % [quest.get("quest_id", ""), source, landmark_id, _stage_count])


func _reset_context() -> void:
	ctx = {
		"gathered": {},
		"dug": [],
		"placed_voxels": {},
		"placed_props": [],
		"crafted": {},
		"signs_read": {},
		"sequence_progress": {},
		"proximity_distance": Callable(self, "_distance_to_entity"),
		"anchor_position": Callable(self, "get_anchor_position"),
	}


func _teardown() -> void:
	if voxel_manager:
		for id in entity_voxels:
			for grid in entity_voxels[id]:
				voxel_manager.remove_voxel(grid)
	entity_voxels.clear()
	entity_props.clear()
	spawn_positions.clear()
	for child in _quest_root.get_children():
		child.queue_free()
	_zone_layer.clear()
	_set_waypoint(Vector3.ZERO, false)
	_set_context_prompt("")
	is_running = false
	set_process(false)


func _spawn_environment(env: Dictionary) -> void:
	var spawns: Array = env.get("spawns", [])
	var landmark_ground := GameManager.get_ground_height(anchor_pos.x, anchor_pos.z, anchor_pos.y)
	var elevated := anchor_pos.y > landmark_ground + 1.0
	var indestructible_ids := _protected_entity_ids()
	for spawn in spawns:
		var id := str(spawn.get("entity_id", ""))
		var gp: Dictionary = spawn.get("grid_position", {})
		var offset := Vector3(float(gp.get("x", 0.0)), float(gp.get("y", 0.0)), float(gp.get("z", 0.0)))
		var world_x := anchor_pos.x + offset.x
		var world_z := anchor_pos.z + offset.z
		var base_y := anchor_pos.y if elevated else GameManager.get_ground_height(world_x, world_z, anchor_pos.y)
		if not spawn_positions.has(id):
			spawn_positions[id] = []
		if ItemRegistry.is_voxel(id):
			var grid := Vector3i(roundi(world_x), roundi(base_y + 0.25) + maxi(0, roundi(offset.y)), roundi(world_z))
			spawn_positions[id].append(Vector3(grid))
			_spawn_voxel(id, grid)
		else:
			var prop_pos := Vector3(world_x, base_y + maxf(0.0, offset.y), world_z)
			spawn_positions[id].append(prop_pos)
			_spawn_prop(id, prop_pos, float(spawn.get("rotation_y", 0.0)), indestructible_ids.has(id))


func _protected_entity_ids() -> Dictionary:
	## Entities the player must interact with but must not destroy (declared by each handler).
	var ids := {"sign": true}
	for obj in objectives:
		for id in _handler(obj).protected_entities(obj):
			if str(id) != "":
				ids[str(id)] = true
	# Harvest targets stay harvestable even if also used elsewhere.
	for obj in objectives:
		if str(obj.get("type", "")) == "HARVEST":
			ids.erase(str(obj.get("payload", {}).get("target_id", "")))
	return ids


func _spawn_voxel(id: String, grid: Vector3i) -> void:
	var vtype := _voxel_type(id)
	if vtype == null or voxel_manager == null:
		push_warning("[QuestManager] Cannot spawn voxel '%s'" % id)
		return
	# Never stack two quest voxels in the same cell.
	var guard := 0
	while voxel_manager.get_voxel_at(grid) != null and guard < 4:
		grid.y += 1
		guard += 1
	if voxel_manager.place_voxel(grid, vtype, true):
		if not entity_voxels.has(id):
			entity_voxels[id] = []
		entity_voxels[id].append(grid)
		var node := voxel_manager.get_voxel_at(grid)
		if node:
			node.set_meta("quest_entity", true)


func _spawn_prop(id: String, pos: Vector3, rotation_y: float, indestructible: bool) -> void:
	var instance := WorldBuilder.instantiate_prop(id)
	if instance == null:
		push_warning("[QuestManager] Cannot spawn prop '%s'" % id)
		return
	instance.name = "%s_%d" % [id, _quest_root.get_child_count()]
	instance.set_meta("entity_id", id)
	instance.set_meta("item_drop_id", id)
	instance.set_meta("is_prop", true)
	instance.set_meta("quest_entity", true)
	if id == "sign":
		instance.set_meta("is_sign", true)
	if indestructible:
		instance.set_meta("indestructible", true)
	_quest_root.add_child(instance)
	instance.global_position = pos
	instance.rotation_degrees.y = rotation_y
	instance.add_to_group("quest_entities")
	if voxel_manager:
		voxel_manager.register_prop(instance)
	if not entity_props.has(id):
		entity_props[id] = []
	entity_props[id].append(instance)
	instance.tree_exiting.connect(_on_prop_exiting.bind(id, instance))


func _on_prop_exiting(id: String, node: Node3D) -> void:
	if entity_props.has(id):
		entity_props[id].erase(node)


func _voxel_type(id: String) -> VoxelType:
	if _voxel_types.has(id):
		return _voxel_types[id]
	var path := VOXEL_DIR + id + "_voxel.tres"
	var res: VoxelType = load(path) as VoxelType if ResourceLoader.exists(path) else null
	_voxel_types[id] = res
	return res


func _grant_initial_inventory(env: Dictionary) -> void:
	if hud == null:
		return
	if hud.has_method("clear_inventory"):
		hud.clear_inventory()
	for item in env.get("initial_inventory", []):
		var item_id := str(item.get("item_id", item.get("id", "")))
		if item_id != "":
			hud.add_item(item_id, int(item.get("amount", 1)))


# ==============================================================================================
# Reactive gameplay notifications
# ==============================================================================================

## Single source of truth for pickups (voxels, harvested props, VoxelResources).
func _on_voxel_mined(voxel_id: String, item_drop_id: String, grid_pos: Vector3i) -> void:
	var id := ItemRegistry.resolve_id(item_drop_id if item_drop_id != "" else voxel_id)
	if id == "":
		return
	# Keep the entity index in sync (quest voxel removed from the world).
	if entity_voxels.has(id):
		entity_voxels[id].erase(grid_pos)
	if not is_running:
		return
	ctx["placed_voxels"].erase(grid_pos)
	_remove_placed_prop(id, grid_pos)
	ctx["gathered"][id] = int(ctx["gathered"].get(id, 0)) + 1
	ctx["dug"].append([id, grid_pos.y])
	if _check_misconception(id, "mined"):
		_refresh_presentation()
		return
	_evaluate_all(true)
	_refresh_presentation()


## A player-placed prop that was broken again no longer counts toward zones / biomes.
func _remove_placed_prop(id: String, grid_pos: Vector3i) -> void:
	var props: Array = ctx["placed_props"]
	var best := -1
	var best_d := 1.01
	var at := Vector3(grid_pos)
	for i in props.size():
		if props[i]["id"] != id:
			continue
		var pos: Vector3 = props[i]["pos"]
		var d := BaseObjectiveHandler.flat_distance(pos, at)
		if d <= best_d and absf(pos.y - at.y) <= 1.6:
			best_d = d
			best = i
	if best != -1:
		props.remove_at(best)


## Player placements only (VoxelManager.block_placed is not emitted for quest staging).
func _on_block_placed(node: Node3D, item_id: String, surface_id: String, grid_pos: Vector3i) -> void:
	if not is_running:
		return
	var id := ItemRegistry.resolve_id(item_id)
	if id == "":
		return
	var surface := ItemRegistry.resolve_id(surface_id) if surface_id != "" else ""
	var pos := node.global_position if is_instance_valid(node) and node.is_inside_tree() else Vector3(grid_pos)
	if ItemRegistry.is_voxel(id):
		ctx["placed_voxels"][grid_pos] = id
		pos = Vector3(grid_pos)
	else:
		ctx["placed_props"].append({"id": id, "surface": surface, "pos": pos})
	if _check_misconception(id, "placed"):
		_refresh_presentation()
		return
	var obj := _active_objective()
	var index_before := objective_index
	var progress_before := _current_progress()
	var action_fb := {}
	if not obj.is_empty():
		action_fb = _handler(obj).apply_action(obj, ctx, {"kind": "placed", "item_id": id, "position": pos})
	_evaluate_all(true)
	if not action_fb.is_empty():
		_apply_feedback(action_fb)
	elif not obj.is_empty() and is_running:
		var progressed := objective_index != index_before or _current_progress() > progress_before
		_apply_feedback(_handler(obj).placement_feedback(obj, ctx, id, pos, progressed))
	_track("item_placed", {"item_id": id, "surface": surface, "pos": [snappedf(pos.x, 0.1), snappedf(pos.y, 0.1), snappedf(pos.z, 0.1)], "objective_index": index_before})
	_refresh_presentation()


## Legacy hook (VoxelManager used to call this directly).
func notify_block_placed(node: Node3D, prop_or_voxel_id: String, surface_below_id: String = "", grid_pos: Vector3i = Vector3i.ZERO) -> void:
	_on_block_placed(node, prop_or_voxel_id, surface_below_id, grid_pos)


## Legacy no-ops kept so older callers do not crash.
func notify_inventory_changed(_new_inventory: Dictionary) -> void:
	pass


func notify_item_used(_item_id: String) -> void:
	pass


## Player pressed [C]. `station_id` is the raw id under the crosshair (may be empty).
func notify_crafted(selected_item: String, station_id: String = "", craft_pos: Vector3 = Vector3.ZERO) -> void:
	if not is_running:
		return
	var obj := _active_objective()
	if obj.is_empty() or str(obj.get("type", "")) != "CRAFT_COMBINE":
		# Not a crafting step: treat as a gentle error only if the player insists.
		_register_error("craft_not_needed", {"selected": selected_item})
		feedback_toast.emit("🛠️ مفيش حاجة محتاجة تتصنع في الخطوة دي", "info")
		return
	var p: Dictionary = obj.get("payload", {})
	var station := str(p.get("craft_station_prop", ""))
	var at_station := ItemRegistry.resolve_id(station_id) == station
	var from := craft_pos if craft_pos != Vector3.ZERO else (player.global_position if player else craft_pos)
	if not at_station and player:
		at_station = _distance_to_entity(station, player.global_position) <= STATION_RANGE
	if not at_station:
		_register_error("craft_wrong_station", {"station": station_id})
		feedback_toast.emit("📍 لازم تكون جنب %s عشان تصنع" % ItemRegistry.display_name(station), "warning")
		return
	var missing: Array = []
	for ing in p.get("ingredients", []):
		var ing_id := str(ing.get("id", ""))
		if hud == null or not hud.has_item(ing_id, int(ing.get("count", 1))):
			missing.append("%s ×%d" % [ItemRegistry.display_name(ing_id), int(ing.get("count", 1))])
	if not missing.is_empty():
		_register_error("craft_missing_ingredients", {"missing": missing})
		feedback_toast.emit("🎒 ناقصك: " + "، ".join(missing), "warning")
		return
	for ing in p.get("ingredients", []):
		if _check_misconception(str(ing.get("id", "")), "crafted"):
			return
	for ing in p.get("ingredients", []):
		hud.use_item(str(ing.get("id", "")), int(ing.get("count", 1)))
	var output := str(p.get("output_entity_id", ""))
	ctx["crafted"][output] = int(ctx["crafted"].get(output, 0)) + 1
	if hud:
		hud.add_item(output, 1)
	EventBus.item_interacted.emit("crafted", output, from)
	feedback_toast.emit("✨ صنعت %s!" % ItemRegistry.display_name(output), "success")
	_track("craft_success", {"output": output, "station": station, "pos": [from.x, from.y, from.z]})
	_evaluate_all(true)
	_refresh_presentation()


## Player pressed [F] without hitting an interactable: activate a station of the active step
## (SEQUENCE_ORDER etc. via handler.apply_action), otherwise read the nearest quest sign.
func try_interact(player_pos: Vector3, max_distance: float = SIGN_RANGE) -> bool:
	if not is_running:
		return false
	var obj := _active_objective()
	if not obj.is_empty():
		var fb := _handler(obj).apply_action(obj, ctx, {"kind": "activate", "item_id": "", "position": player_pos})
		if bool(fb.get("consumed", false)):
			var ok := not fb.has("error")
			_track("station_activated", {"objective_id": obj.get("objective_id", ""), "station": fb.get("activated", ""), "correct": ok})
			if ok and str(fb.get("activated", "")) != "":
				EventBus.item_interacted.emit("activated", str(fb["activated"]), player_pos)
			_evaluate_all(true)
			_apply_feedback(fb)
			_refresh_presentation()
			return ok
	var nearest: Node3D = null
	var best := max_distance
	for id in entity_props:
		for node in entity_props[id]:
			if is_instance_valid(node) and node.has_meta("is_sign"):
				var d := _flat_distance(player_pos, node.global_position)
				if d <= best:
					best = d
					nearest = node
	if nearest == null:
		feedback_toast.emit("🔎 قرّب من اللافتة أو المحطة عشان تتفاعل معاها", "info")
		return false
	return _read_sign(str(nearest.get_meta("entity_id", "sign")), nearest.global_position)


func _read_sign(sign_id: String, sign_pos: Vector3 = Vector3.ZERO) -> bool:
	# Find the first unfinished DISCOVER_SIGN objective (current one first).
	var target_index := -1
	for i in range(objective_index, objectives.size()):
		if str(objectives[i].get("type", "")) == "DISCOVER_SIGN" and not objective_states[i]["done"]:
			target_index = i
			break
	if target_index == -1:
		# Re-reading a sign is always allowed (story recap), no progress.
		var recap := _first_sign_text(sign_id)
		if recap != "":
			EventBus.item_interacted.emit("sign_read", sign_id, sign_pos)
			sign_read.emit(recap, "")
			return true
		return false
	var obj: Dictionary = objectives[target_index]
	var p: Dictionary = obj.get("payload", {})
	var seq: Array = p.get("sequence_list", [])
	var oid := str(obj.get("objective_id", ""))
	var read_count := int(ctx["signs_read"].get(oid, 0))
	var story := str(p.get("story_text", ""))
	var next_hint := ""
	if not seq.is_empty():
		var step: Dictionary = seq[mini(read_count, seq.size() - 1)]
		var expected := str(step.get("sign_id", "sign"))
		if bool(p.get("enforce_sequence", true)) and expected != sign_id:
			_register_error("sign_out_of_order", {"expected": expected, "read": sign_id})
			feedback_toast.emit("📜 اللافتة دي مش عليها الدور... دوّر على اللي قبلها", "warning")
			return false
		story = str(step.get("story_text", story))
		next_hint = str(step.get("next_hint", ""))
	EventBus.item_interacted.emit("sign_read", sign_id, sign_pos)
	if target_index != objective_index:
		# Reading ahead is fine for the story, but progress only counts on the active step.
		sign_read.emit(story, next_hint)
		return true
	ctx["signs_read"][oid] = read_count + 1
	sign_read.emit(story, next_hint)
	_track("sign_read", {"objective_id": oid, "sign_id": sign_id, "page": read_count + 1})
	_evaluate_all(true)
	_refresh_presentation()
	return true


func _first_sign_text(sign_id: String) -> String:
	for obj in objectives:
		if str(obj.get("type", "")) != "DISCOVER_SIGN":
			continue
		var p: Dictionary = obj.get("payload", {})
		for step in p.get("sequence_list", []):
			if str(step.get("sign_id", "")) == sign_id:
				return str(step.get("story_text", ""))
		if str(p.get("sign_id", "")) == sign_id:
			return str(p.get("story_text", ""))
	return ""


func _on_player_moved(pos: Vector3) -> void:
	if not is_running:
		return
	var obj := _active_objective()
	_set_context_prompt("" if obj.is_empty() else _handler(obj).context_prompt(obj, ctx, pos))


## "💡 تلميح" button / [H].
func request_hint() -> void:
	if not is_running:
		return
	_hints_requested += 1
	var hints: Array = current_quest.get("hints", [])
	if _hint_pointer < hints.size():
		var text := str(hints[_hint_pointer].get("text", ""))
		_hint_pointer += 1
		_hints_shown += 1
		hint_unlocked.emit(text)
		EventBus.hint_triggered.emit(text, "request")
		_track("hint_requested", {"hint_index": _hint_pointer - 1, "objective_index": objective_index})
		return
	var obj := _active_objective()
	var text := _handler(obj).socratic_text(obj) if not obj.is_empty() else BaseObjectiveHandler.DEFAULT_SOCRATIC
	socratic_prompt.emit(text)
	EventBus.hint_triggered.emit(text, "socratic")
	_track("hint_requested", {"hint_index": -1, "objective_index": objective_index, "socratic": true})


## Quick travel [T]: a safe spot near the quest landmark.
func get_quick_travel_position() -> Vector3:
	var pos := anchor_pos + Vector3(0.0, 0.0, 6.0)
	var ground := GameManager.get_ground_height(pos.x, pos.z, anchor_pos.y)
	if anchor_pos.y > ground + 1.0:
		ground = anchor_pos.y
	pos.y = ground + 1.2
	return pos


func notify_quick_travel(from_pos: Vector3) -> void:
	_track("quick_travel", {"from": [from_pos.x, from_pos.y, from_pos.z], "distance": _flat_distance(from_pos, anchor_pos)})


# ==============================================================================================
# Timer tick (the only per-frame work)
# ==============================================================================================

func _process(delta: float) -> void:
	quest_timer += delta
	_tick_accum += delta
	if _tick_accum >= TICK_SEC:
		_tick_accum -= TICK_SEC
		_on_tick()


func _on_tick() -> void:
	if not is_running:
		return
	var second := int(quest_timer)
	var limit := int(current_quest.get("constraints", {}).get("time_limit_sec", 0))
	if second != _last_second:
		_last_second = second
		timer_ticked.emit(second, limit)
	# Timed Socratic hints (sorted by trigger time in the validator).
	var hints: Array = current_quest.get("hints", [])
	while _hint_pointer < hints.size() and quest_timer >= float(hints[_hint_pointer].get("trigger_time_sec", 0.0)):
		var text := str(hints[_hint_pointer].get("text", ""))
		_hint_pointer += 1
		_hints_shown += 1
		hint_unlocked.emit(text)
		EventBus.hint_triggered.emit(text, "timer")
		_track("hint_shown", {"hint_index": _hint_pointer - 1, "trigger": "timer"})
	if limit > 0 and quest_timer >= float(limit):
		_finish_failed("⌛ الوقت خلص! جرّب تاني وإنت مركز في الخطوات.")
		return
	# Dwell-based steps (PROXIMITY_SETTLE).
	var obj := _active_objective()
	if not obj.is_empty() and _handler(obj).requires_dwell():
		var res := _handler(obj).evaluate(obj, ctx)
		_dwell_time = _dwell_time + TICK_SEC if bool(res.get("in_range", false)) else 0.0
		if _dwell_time >= PROXIMITY_DWELL_SEC:
			_evaluate_all(true)
	_refresh_waypoint()


# ==============================================================================================
# Evaluation
# ==============================================================================================

func _active_objective() -> Dictionary:
	if objective_index < 0 or objective_index >= objectives.size():
		return {}
	return objectives[objective_index]


func _current_progress() -> int:
	if objective_index >= objective_states.size():
		return 0
	return int(objective_states[objective_index]["current"])


func _evaluate_objective(i: int) -> Dictionary:
	var obj: Dictionary = objectives[i]
	var handler := _handler(obj)
	var res := handler.evaluate(obj, ctx)
	if handler.requires_dwell():
		# Only the active step can be "settled", and only after the dwell time.
		var settled := i == objective_index and bool(res.get("in_range", false)) and _dwell_time >= PROXIMITY_DWELL_SEC
		res["done"] = settled
		res["current"] = res["required"] if settled else mini(int(res["current"]), int(res["required"]) - 1)
	return res


func _evaluate_all(from_gameplay: bool) -> void:
	if objectives.is_empty():
		return
	var advanced := true
	while advanced and is_running:
		advanced = false
		for i in objectives.size():
			if objective_states[i]["done"]:
				continue  # completed steps stay completed (no regressions in the checklist)
			if i > objective_index:
				# Future steps show live counters but do not complete before their turn.
				var preview := _evaluate_objective(i)
				_update_state(i, mini(int(preview["current"]), int(preview["required"])), int(preview["required"]), false)
				continue
			var res := _evaluate_objective(i)
			_update_state(i, int(res["current"]), int(res["required"]), bool(res["done"]))
			if i == objective_index:
				if from_gameplay:
					_apply_feedback(_handler(objectives[i]).live_feedback(objectives[i], res))
				if res["done"]:
					_complete_objective(i)
					advanced = true
					break


func _update_state(i: int, current: int, required: int, done: bool) -> void:
	var st: Dictionary = objective_states[i]
	if st["current"] == current and st["required"] == required and st["done"] == done:
		return
	var progressed := current > int(st["current"])
	if progressed and i == objective_index:
		_error_streak = 0
	st["current"] = current
	st["required"] = required
	st["done"] = done
	objective_state_changed.emit(i, current, required, done)
	if progressed and i == objective_index:
		EventBus.objective_progressed.emit(str(current_quest.get("quest_id", "")), str(objectives[i].get("objective_id", "")), current, required)


func _complete_objective(i: int) -> void:
	var obj: Dictionary = objectives[i]
	_track("objective_completed", {"objective_id": obj.get("objective_id", ""), "type": obj.get("type", ""), "index": i, "time_sec": snappedf(quest_timer, 0.1)})
	quest_progressed.emit(current_quest)
	objective_index = i + 1
	_dwell_time = 0.0
	_error_streak = 0
	EventBus.objective_completed.emit(str(current_quest.get("quest_id", "")), str(obj.get("objective_id", "")), i)
	if objective_index >= objectives.size():
		_finish_success()
		return
	feedback_toast.emit("✅ " + str(obj.get("title", "خطوة")) + " — برافو!", "success")
	_announce_active_objective()


func _announce_active_objective() -> void:
	var obj := _active_objective()
	if obj.is_empty():
		return
	active_objective_changed.emit(objective_index)
	objective_progress_updated.emit(objective_index + 1, objectives.size(), str(obj.get("title", obj.get("description", ""))))
	_refresh_presentation()


## Routes a handler feedback dictionary to telemetry + HUD (+ audio through EventBus).
func _apply_feedback(fb: Dictionary) -> void:
	if fb.is_empty():
		return
	if fb.has("error"):
		_register_error(str(fb["error"]), fb.get("details", {}))
		if str(fb.get("text", "")) != "":
			feedback_toast.emit(str(fb["text"]), "warning")
		return
	if str(fb.get("success_text", "")) != "":
		feedback_toast.emit(str(fb["success_text"]), "success")
	elif str(fb.get("info_text", "")) != "":
		feedback_toast.emit(str(fb["info_text"]), "info")


## Forbidden items / misconceptions_map entries. Returns true when the action was a misconception.
func _check_misconception(item_id: String, action: String) -> bool:
	var feedback: Dictionary = current_quest.get("pedagogical_feedback", {})
	var mis_map: Dictionary = feedback.get("misconceptions_map", {})
	var forbidden: Array = current_quest.get("constraints", {}).get("forbidden_items", [])
	if not forbidden.has(item_id) and not mis_map.has(item_id):
		return false
	var now := quest_timer
	if now - float(_misconception_times.get(item_id, -100.0)) < MISCONCEPTION_COOLDOWN_SEC:
		return forbidden.has(item_id)
	_misconception_times[item_id] = now
	var text := str(mis_map.get(item_id, "🤔 استنى! تفتكر %s مناسب للمهمة دي؟ فكّر في خصايصه." % ItemRegistry.display_name(item_id)))
	misconception_triggered.emit(text)
	EventBus.wrong_action_triggered.emit("misconception", {"item_id": item_id, "action": action})
	EventBus.hint_triggered.emit(text, "misconception")
	_error_count += 1
	_track("misconception_triggered", {"item_id": item_id, "action": action, "forbidden": forbidden.has(item_id), "objective_index": objective_index})
	return forbidden.has(item_id)


func _register_error(kind: String, details: Dictionary) -> void:
	_error_count += 1
	_error_streak += 1
	var props := details.duplicate()
	props["kind"] = kind
	props["objective_index"] = objective_index
	_track("error", props)
	EventBus.wrong_action_triggered.emit(kind, props)
	if _error_streak >= ERROR_STREAK_FOR_SOCRATIC:
		_error_streak = 0
		var obj := _active_objective()
		var text := _handler(obj).socratic_text(obj) if not obj.is_empty() else BaseObjectiveHandler.DEFAULT_SOCRATIC
		socratic_prompt.emit(text)
		EventBus.hint_triggered.emit(text, "socratic")
		_track("socratic_prompt", {"objective_index": objective_index, "kind": kind})


# ==============================================================================================
# Completion
# ==============================================================================================

func _finish_success() -> void:
	is_running = false
	is_finished = true
	set_process(false)
	_set_waypoint(Vector3.ZERO, false)
	_set_context_prompt("")
	_zone_layer.sync([])
	var quest_id := str(current_quest.get("quest_id", ""))
	var first_time := not GameManager.is_quest_completed(quest_id)
	var rewards: Array = current_quest.get("rewards", [])
	var reward_view: Array = []
	for reward in rewards:
		var rid := str(reward.get("item_id", ""))
		var amount := int(reward.get("amount", 1))
		if hud:
			hud.add_item(rid, amount)
		reward_view.append({"id": rid, "name": ItemRegistry.display_name(rid), "amount": amount})
	var skills: Dictionary = current_quest.get("skill_rewards", {})
	var feedback: Dictionary = current_quest.get("pedagogical_feedback", {})
	var summary := {
		"quest_id": quest_id,
		"title": str(current_quest.get("meta", {}).get("title", "")),
		"success_message": str(feedback.get("global_success_message", "برافو!")),
		"concept": str(feedback.get("concept_tested", "")),
		"rewards": reward_view,
		"skills": skills if first_time else {},
		"first_time": first_time,
		"time_sec": int(quest_timer),
		"hints_used": _hints_shown,
		"errors": _error_count,
		"source": quest_source,
	}
	_track("quest_completed", {
		"skill_rewards": skills, "time_sec": int(quest_timer), "hints_used": _hints_shown,
		"hints_requested": _hints_requested, "errors": _error_count, "first_time": first_time, "source": quest_source,
		"objective_types": _objective_types(),
	})
	quest_completed.emit(current_quest)
	quest_completed_signal.emit(quest_id, rewards)
	quest_completed_detail.emit(summary)
	EventBus.quest_completed.emit(quest_id, summary)
	GameManager.report_quest_finished(quest_id, true, skills)


func _finish_failed(reason: String) -> void:
	is_running = false
	is_finished = true
	set_process(false)
	_set_waypoint(Vector3.ZERO, false)
	_set_context_prompt("")
	_zone_layer.sync([])
	_track("quest_failed", {"reason": reason, "time_sec": int(quest_timer), "objective_index": objective_index, "errors": _error_count})
	quest_failed.emit(reason)
	GameManager.report_quest_finished(str(current_quest.get("quest_id", "")), false, {})


func _objective_types() -> Array:
	var out: Array = []
	for obj in objectives:
		out.append(str(obj.get("type", "")))
	return out


# ==============================================================================================
# World presentation: waypoint beacon, zone rings, context prompt
# ==============================================================================================

func _refresh_presentation() -> void:
	_refresh_waypoint()
	_refresh_zone_markers()
	if player and is_running:
		_on_player_moved(player.global_position)


func _refresh_zone_markers() -> void:
	var obj := _active_objective()
	if obj.is_empty() or not is_running:
		_zone_layer.sync([])
		return
	_zone_layer.sync(_handler(obj).zone_markers(obj, ctx))


func _refresh_waypoint() -> void:
	var obj := _active_objective()
	if obj.is_empty() or not is_running:
		_set_waypoint(Vector3.ZERO, false)
		return
	var from := player.global_position if player else anchor_pos
	var target := anchor_pos
	var best := INF
	for candidate in _handler(obj).waypoint_candidates(obj, ctx):
		var pos: Variant = candidate if candidate is Vector3 else _nearest_entity_position(str(candidate), from)
		if pos != null and _flat_distance(from, pos) < best:
			best = _flat_distance(from, pos)
			target = pos
	_set_waypoint(target, true)


func _set_waypoint(pos: Vector3, show: bool) -> void:
	var changed := show != _waypoint_visible or (show and pos.distance_squared_to(_waypoint_pos) > 0.01)
	_waypoint_pos = pos
	_waypoint_visible = show
	if not changed:
		return
	if is_instance_valid(_beacon):
		if show:
			var obj := _active_objective()
			_beacon.call("move_to", pos, _handler(obj).get_color() if not obj.is_empty() else Color(0.4, 0.75, 1.0))
		else:
			_beacon.call("hide_beacon")
	target_waypoint_updated.emit(pos, show)
	EventBus.waypoint_moved.emit(pos, show)


func _color_for(obj_type: String) -> Color:
	return ObjectiveHandlerRegistry.get_handler(obj_type).get_color()


func get_waypoint() -> Dictionary:
	return {"position": _waypoint_pos, "visible": _waypoint_visible}


# ==============================================================================================
# Spatial helpers
# ==============================================================================================

func _flat_distance(a: Vector3, b: Vector3) -> float:
	return Vector2(a.x - b.x, a.z - b.z).length()


func _nearest_entity_position(id: String, from: Vector3) -> Variant:
	var best := INF
	var result: Variant = null
	if entity_props.has(id):
		for node in entity_props[id]:
			if is_instance_valid(node):
				var d := _flat_distance(from, node.global_position)
				if d < best:
					best = d
					result = node.global_position
	if entity_voxels.has(id) and voxel_manager:
		for grid in entity_voxels[id]:
			var wp := voxel_manager.grid_to_world(grid)
			var d := _flat_distance(from, wp)
			if d < best:
				best = d
				result = wp
	return result


## Used by handlers (PROXIMITY_SETTLE, prompts) through ctx.proximity_distance.
func _distance_to_entity(id: String, from: Variant = null) -> float:
	var origin: Vector3 = from if from is Vector3 else (player.global_position if player else anchor_pos)
	var pos: Variant = _nearest_entity_position(id, origin)
	return INF if pos == null else _flat_distance(origin, pos)


## Stable anchor of the `index`-th spawn of `entity_id` (zone centres, stations, flow ends).
## Used by handlers through ctx.anchor_position. Returns null when the quest has no such spawn.
func get_anchor_position(entity_id: String, index: int = 0) -> Variant:
	var list: Array = spawn_positions.get(entity_id, [])
	if index < 0 or index >= list.size():
		return null
	return list[index]


func _set_context_prompt(text: String) -> void:
	if text == _context_prompt:
		return
	_context_prompt = text
	context_prompt_changed.emit(text)


## Tightened telemetry contract: every event carries the mandatory fields from telemetry_schema.json.
func _track(event_name: String, props: Dictionary) -> void:
	var enriched := props.duplicate(true)
	var active := _active_objective()
	enriched["schema_version"] = int(ContractLoader.load_contract("telemetry_schema.json").get("schema_version", 2))
	enriched["session_mode"] = GameManager.session_mode
	enriched["mechanic_type"] = str(active.get("type", ""))
	enriched["attempt_number"] = _attempt_number
	enriched["hint_used"] = _hint_pointer > 0
	enriched["duration_ms"] = int(quest_timer * 1000.0)
	var is_error := event_name == "error" or event_name == "misconception_triggered"
	enriched["is_correct"] = bool(props.get("correct", not is_error))
	if is_error:
		enriched["distractor_id"] = str(props.get("item_id", props.get("kind", "")))
	EventTracker.record_event(event_name, enriched, str(current_quest.get("quest_id", "")))


# ==============================================================================================
# Views for HUD / hub / tests
# ==============================================================================================

func get_quest_view() -> Dictionary:
	var meta: Dictionary = current_quest.get("meta", {})
	var lm := QuestParser.get_landmark(landmark_id)
	var obj_view: Array = []
	for i in objectives.size():
		var obj: Dictionary = objectives[i]
		var st: Dictionary = objective_states[i]
		obj_view.append({
			"id": obj.get("objective_id", ""), "type": obj.get("type", ""), "icon": _handler(obj).get_icon(),
			"title": str(obj.get("title", "")), "description": str(obj.get("description", "")),
			"current": st["current"], "required": st["required"], "done": st["done"],
		})
	return {
		"quest_id": current_quest.get("quest_id", ""),
		"title": str(meta.get("title", current_quest.get("title", ""))),
		"core_concept": str(meta.get("core_concept", "")),
		"category": str(meta.get("category", "")),
		"complexity": str(meta.get("complexity_level", "")),
		"landmark_id": landmark_id,
		"landmark_name": str(lm.get("name", landmark_id)),
		"time_limit": int(current_quest.get("constraints", {}).get("time_limit_sec", 0)),
		"objectives": obj_view,
		"active_index": objective_index,
		"source": quest_source,
	}


func get_spawn_stats() -> Dictionary:
	var props := 0
	for id in entity_props:
		for node in entity_props[id]:
			if is_instance_valid(node):
				props += 1
	var voxels := 0
	for id in entity_voxels:
		voxels += entity_voxels[id].size()
	return {"props": props, "voxels": voxels, "root_children": _quest_root.get_child_count(), "stage_count": _stage_count}


func get_debug_state() -> Dictionary:
	var active := _active_objective()
	return {
		"quest_id": current_quest.get("quest_id", ""),
		"source": quest_source,
		"staged_serial": _staged_serial,
		"stage_count": _stage_count,
		"objective_index": objective_index,
		"active_type": str(active.get("type", "")),
		"objective_states": objective_states.duplicate(true),
		"running": is_running,
		"finished": is_finished,
		"gathered": ctx.get("gathered", {}).duplicate(),
		"sequence_progress": ctx.get("sequence_progress", {}).duplicate(),
		"placed_voxels": ctx.get("placed_voxels", {}).size(),
		"placed_props": ctx.get("placed_props", []).size(),
		"waypoint": get_waypoint(),
		"zone_markers": _zone_layer.get_debug_state(),
		"context_prompt": _context_prompt,
		"anchor": anchor_pos,
		"elapsed": quest_timer,
		"hints_shown": _hints_shown,
		"errors": _error_count,
	}


## Last evaluation result of the active step (tests / HUD tooling).
func evaluate_active() -> Dictionary:
	var obj := _active_objective()
	return {} if obj.is_empty() else _evaluate_objective(objective_index)


func find_entity_nodes(id: String) -> Array:
	var out: Array = []
	for node in entity_props.get(id, []):
		if is_instance_valid(node):
			out.append(node)
	return out


func find_entity_voxels(id: String) -> Array:
	return entity_voxels.get(id, []).duplicate()
