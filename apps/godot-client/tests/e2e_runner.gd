extends Node
## End-to-end autotest. Added to the root by GameManager when launched with `-- --autotest`.
##
## Flow (Option A: network only at safe transitions):
##   startup sync -> quest staged once -> waypoint on first objective -> read sign ->
##   harvest copper x2 + coal x2 -> settle near pot -> victory + rewards ->
##   telemetry flushed to FastAPI -> verified with GET /api/v1/telemetry/recent -> frame timing.
## Auth: --student-code= --student-pin= (or PLAY2BE_E2E_STUDENT_CODE/PIN); optional --staff-token= for /telemetry/recent.
## Prints `E2E:` lines; exits 0 on pass, 1 on failure.

const STAGE_TIMEOUT_SEC := 20.0
const STEP_TIMEOUT_SEC := 8.0
const FRAME_SAMPLES := 120

var _student_token: String = ""
var _failures: Array[String] = []
var _passes: int = 0
var _qm: Node
var _hud: Node
var _vm: Node
var _player: Node3D
var _completed_summary: Dictionary = {}
var _start_unix: float = 0.0


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	_run.call_deferred()


func _log(msg: String) -> void:
	print("E2E: " + msg)


func _check(cond: bool, label: String) -> bool:
	if cond:
		_passes += 1
		_log("PASS " + label)
	else:
		_failures.append(label)
		_log("FAIL " + label)
	return cond


func _arg(name: String, env_name: String) -> String:
	var prefix := "--%s=" % name
	for a in OS.get_cmdline_user_args():
		if str(a).begins_with(prefix):
			return str(a).substr(prefix.length())
	return OS.get_environment(env_name)


## Test harness only: authenticates the e2e student against POST /api/v1/student/login and hands the
## bearer token to NetworkBridge so quest fetch and telemetry flush are authorised.
func _authenticate() -> bool:
	var code := _arg("student-code", "PLAY2BE_E2E_STUDENT_CODE")
	var pin := _arg("student-pin", "PLAY2BE_E2E_STUDENT_PIN")
	if code == "" or pin == "":
		_log("no --student-code/--student-pin (or PLAY2BE_E2E_STUDENT_CODE/PIN) supplied")
		return false
	var http := HTTPRequest.new()
	http.timeout = 10.0
	add_child(http)
	var body := JSON.stringify({"access_code": code, "pin": pin, "device_fingerprint": "play2be-e2e-device".sha256_text()})
	var err := http.request(NetworkBridge.base_url + "/api/v1/student/login", PackedStringArray(["Content-Type: application/json"]), HTTPClient.METHOD_POST, body)
	if err != OK:
		http.queue_free()
		return false
	var res: Array = await http.request_completed
	http.queue_free()
	if int(res[0]) != HTTPRequest.RESULT_SUCCESS or int(res[1]) != 200:
		_log("student login failed result=%d code=%d" % [int(res[0]), int(res[1])])
		return false
	var data: Variant = JSON.parse_string((res[3] as PackedByteArray).get_string_from_utf8())
	if not (data is Dictionary) or str(data.get("access_token", "")) == "":
		return false
	_student_token = str(data["access_token"])
	NetworkBridge.set_access_token(_student_token)
	var server_uuid := str(data.get("student_uuid", ""))
	var server_classroom := str(data.get("student", {}).get("classroom_id", ""))
	if server_uuid != "":
		_check(GameManager.bind_student_uuid(server_uuid, server_classroom), "student UUID bound to authenticated server identity")
	return true


func _frames(n: int) -> void:
	for i in n:
		await get_tree().process_frame


func _wait_until(cond: Callable, timeout_sec: float) -> bool:
	var t := 0.0
	while t < timeout_sec:
		if cond.call():
			return true
		await get_tree().process_frame
		t += get_process_delta_time()
	return bool(cond.call())


func _teleport(pos: Vector3) -> void:
	_player.global_position = pos
	if _player is CharacterBody3D:
		(_player as CharacterBody3D).velocity = Vector3.ZERO
	if _player.has_method("_emit_position"):
		_player.call("_emit_position", true)
	else:
		_player.emit_signal("position_changed", pos)


func _run() -> void:
	_start_unix = Time.get_unix_time_from_system() - 30.0
	_log("start student=%s api=%s" % [GameManager.student_uuid, NetworkBridge.base_url])
	var tree := get_tree()
	var auth_ok: bool = await _authenticate()
	_check(auth_ok, "student authenticated via /api/v1/student/login")
	if auth_ok:
		GameManager._sync("e2e_auth")

	# --- world references ---------------------------------------------------------------
	await _wait_until(func() -> bool: return tree.get_first_node_in_group("quest_manager") != null, 10.0)
	_qm = tree.get_first_node_in_group("quest_manager")
	_hud = tree.get_first_node_in_group("hud")
	_vm = tree.get_first_node_in_group("voxel_manager")
	_player = tree.get_first_node_in_group("player") as Node3D
	if not _check(_qm != null and _hud != null and _vm != null and _player != null, "world nodes found (QuestManager, HUD, VoxelManager, Player)"):
		_finish()
		return
	_qm.connect("quest_completed_detail", func(s: Dictionary) -> void: _completed_summary = s)

	# Dismiss the start menu exactly like the Play button does.
	var menu := tree.current_scene.get_node_or_null("UI/StartMenuCanvas/FullScreenControl/StartMenu")
	if menu and menu.has_method("_on_play_pressed"):
		menu.call("_on_play_pressed")
	await _frames(2)

	# --- 1. Server sync: classroom quests present, other classroom's quest absent ---------
	var quest_a := _arg("quest-id", "PLAY2BE_E2E_QUEST_A")
	var quest_b := _arg("second-quest-id", "PLAY2BE_E2E_QUEST_B")
	var quest_x := _arg("excluded-quest-id", "PLAY2BE_E2E_QUEST_X")
	var listing: Dictionary = await _get_json("/api/v1/student/quests")
	var ids: Array = []
	for entry in listing.get("quests", []):
		ids.append(str(entry.get("quest_id", "")))
	_log("student/quests ids %s" % str(ids))
	_check(ids.has(quest_a), "GET /student/quests contains quest_a (%s)" % quest_a)
	_check(ids.has(quest_b), "GET /student/quests contains quest_b (%s)" % quest_b)
	_check(not ids.has(quest_x), "classroom isolation: other classroom's quest absent")
	var active: Dictionary = await _get_json("/api/v1/quest/active")
	_check(str(active.get("source", "")) == "assigned" and str(active.get("quest", {}).get("quest_id", "")) == quest_a, "GET /quest/active = assigned quest_a (source=%s)" % str(active.get("source", "")))
	var staged := await _wait_until(func() -> bool: return int(_qm.get_spawn_stats()["stage_count"]) >= 1 and str(GameManager.current_quest.get("quest_id", "")) == quest_a, STAGE_TIMEOUT_SEC)
	_check(staged, "quest_a staged in Godot")
	_check(GameManager.current_source == "assigned", "game quest came from server assignment (source=%s)" % GameManager.current_source)
	_check(str(GameManager.current_quest.get("quest_id", "")) == quest_a, "active quest id in RAM = %s" % GameManager.current_quest.get("quest_id", ""))
	await _frames(30)
	var stats: Dictionary = _qm.get_spawn_stats()
	_log("spawn stats %s" % str(stats))
	var spawns: Array = GameManager.current_quest.get("environment_setup", {}).get("spawns", [])
	var exp_props := 0
	var exp_voxels := 0
	for s in spawns:
		if ItemRegistry.is_voxel(str(s.get("entity_id", ""))):
			exp_voxels += 1
		else:
			exp_props += 1
	_check(int(stats["props"]) == exp_props, "props spawned once (%d/%d)" % [int(stats["props"]), exp_props])
	_check(int(stats["voxels"]) == exp_voxels, "voxels spawned once (%d/%d)" % [int(stats["voxels"]), exp_voxels])
	_check(int(stats["root_children"]) == exp_props, "QuestRoot holds only this quest's props (%d)" % int(stats["root_children"]))
	var wp: Dictionary = _qm.get_waypoint()
	_check(bool(wp["visible"]), "waypoint beacon visible on first objective")
	var hud_state: Dictionary = _hud.get_debug_state()
	_check(str(hud_state["connection"]).contains("متصل"), "HUD shows connected-to-teacher status")
	_check(hud_state["rows"].size() == _qm.objectives.size(), "HUD checklist has %d rows" % _qm.objectives.size())

	# --- 2. Play quest_a dynamically from its own objectives ------------------------------
	for i in range(_qm.objectives.size()):
		var obj: Dictionary = _qm.objectives[i]
		var otype := str(obj.get("type", ""))
		var pl: Dictionary = obj.get("payload", {})
		_log("objective %d %s %s" % [i, otype, str(pl)])
		if otype == "DISCOVER_SIGN":
			var signs: Array = _qm.find_entity_nodes(str(pl.get("sign_id", "sign")))
			if not _check(signs.size() >= 1, "sign spawned for objective %d" % i):
				break
			_teleport((signs[0] as Node3D).global_position + Vector3(0, 1.0, 2.0))
			await _frames(3)
			_qm.try_interact(_player.global_position)
			await _frames(3)
			if _hud.has_method("_close_dialog"):
				_hud.call("_close_dialog")
		elif otype == "HARVEST":
			var tid := str(pl.get("target_id", ""))
			for grid in _qm.find_entity_voxels(tid):
				_teleport(_vm.grid_to_world(grid) + Vector3(0, 1.5, 1.5))
				await _frames(2)
				_vm.damage_voxel(grid, 99)
				await _frames(3)
		elif otype == "CRAFT_COMBINE":
			var station := str(pl.get("craft_station_prop", ""))
			var st_nodes: Array = _qm.find_entity_nodes(station)
			if not _check(st_nodes.size() >= 1, "craft station '%s' spawned" % station):
				break
			_teleport((st_nodes[0] as Node3D).global_position + Vector3(1.0, 1.0, 0.0))
			await _frames(3)
			for n in int(pl.get("required_count", 1)):
				_qm.notify_crafted(str(pl.get("output_entity_id", "")), station)
				await _frames(2)
		else:
			_check(false, "objective type %s not supported by e2e driver" % otype)
			break
		await _frames(5)
		_check(bool(_qm.objective_states[i]["done"]), "objective %d (%s) completed" % [i, otype])
	var fin := await _wait_until(func() -> bool: return bool(_qm.is_finished), STEP_TIMEOUT_SEC)
	_check(fin, "quest_a finished")
	await _frames(10)
	_check(not _completed_summary.is_empty(), "quest_completed_detail emitted")
	_check(bool(_hud.get_debug_state()["victory_visible"]), "victory overlay visible")
	_check(GameManager.is_quest_completed(quest_a), "GameManager recorded completion of quest_a")

	# --- 7. Telemetry flushed to FastAPI --------------------------------------------------
	var flushed := await _wait_until(_telemetry_drained, 15.0)
	_check(flushed, "telemetry buffer flushed (pending=%d)" % EventTracker.pending_count())
	var events: Array = await _fetch_recent_events()
	var types := {}
	for e in events:
		types[str(e.get("event_type", ""))] = true
	_log("server event types %s" % str(types.keys()))
	for t in ["quest_started", "objective_completed", "quest_completed"]:
		_check(types.has(t), "FastAPI stored '%s'" % t)

	# --- 8. Frame timing -------------------------------------------------------------------
	var total := 0.0
	var worst := 0.0
	var proc_total := 0.0
	for i in FRAME_SAMPLES:
		var t0 := Time.get_ticks_usec()
		await get_tree().process_frame
		var dt := float(Time.get_ticks_usec() - t0) / 1000.0
		total += dt
		worst = maxf(worst, dt)
		proc_total += Performance.get_monitor(Performance.TIME_PROCESS) * 1000.0
	_log("FRAME avg=%.2fms (%.1f FPS) worst=%.2fms monitor_process_avg=%.2fms samples=%d (headless dummy renderer; Engine.max_fps=%d)" % [total / FRAME_SAMPLES, 1000.0 / maxf(total / FRAME_SAMPLES, 0.001), worst, proc_total / FRAME_SAMPLES, FRAME_SAMPLES, Engine.max_fps])
	_check(total / FRAME_SAMPLES <= 17.5, "average frame time within 60 FPS budget (<=17.5 ms)")
	_finish()


func _telemetry_drained() -> bool:
	if EventTracker.pending_count() > 0 and not EventTracker.is_flushing():
		EventTracker.flush()
	return EventTracker.pending_count() == 0 and not EventTracker.is_flushing()


func _fetch_recent_events() -> Array:
	var http := HTTPRequest.new()
	http.timeout = 8.0
	add_child(http)
	var url := "%s/api/v1/telemetry/recent?limit=200&student_uuid=%s" % [NetworkBridge.base_url, GameManager.student_uuid]
	var staff := _arg("staff-token", "PLAY2BE_E2E_STAFF_TOKEN")
	var hdrs := PackedStringArray(["Authorization: Bearer " + (staff if staff != "" else _student_token)])
	if http.request(url, hdrs) != OK:
		http.queue_free()
		return []
	var res: Array = await http.request_completed
	http.queue_free()
	if int(res[0]) != HTTPRequest.RESULT_SUCCESS or int(res[1]) != 200:
		_log("recent events request failed result=%d code=%d" % [int(res[0]), int(res[1])])
		return []
	var data: Variant = JSON.parse_string((res[3] as PackedByteArray).get_string_from_utf8())
	if data is Dictionary:
		return data.get("events", [])
	return []


func _finish() -> void:
	_log("RESULT passed=%d failed=%d %s" % [_passes, _failures.size(), "OK" if _failures.is_empty() else str(_failures)])
	EventTracker.flush()
	await _frames(5)
	get_tree().quit(0 if _failures.is_empty() else 1)


func _get_json(path: String) -> Dictionary:
	var http := HTTPRequest.new()
	http.timeout = 10.0
	add_child(http)
	if http.request(NetworkBridge.base_url + path, PackedStringArray(["Authorization: Bearer " + _student_token])) != OK:
		http.queue_free()
		return {}
	var res: Array = await http.request_completed
	http.queue_free()
	if int(res[0]) != HTTPRequest.RESULT_SUCCESS or int(res[1]) != 200:
		_log("GET %s failed result=%d code=%d" % [path, int(res[0]), int(res[1])])
		return {}
	var data: Variant = JSON.parse_string((res[3] as PackedByteArray).get_string_from_utf8())
	return data if data is Dictionary else {}
