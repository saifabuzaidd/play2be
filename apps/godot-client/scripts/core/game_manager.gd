extends Node
## GameManager (autoload): session owner.
##
## Responsibilities
## - Single startup quest load (API -> user:// cache -> bundled res:// fallback). QuestManager
##   never loads quests by itself; it consumes EventBus.quest_payload_ready exactly once per serial.
## - Option A sync policy: network calls only at safe transitions (startup, quest end, victory
##   "continue", manual refresh, idle polling while no quest is active).
## - Anonymous student identity (random token, no PII) and local progress (completed quests,
##   skill totals) persisted in user://play2be_profile.cfg.
## - Prerequisite chaining (prerequisites.required_quest_ids).
## - Graphics presets and a cheap terrain height helper.

const PROFILE_PATH := "user://play2be_profile.cfg"
const CACHE_PATH := "user://quest_cache.json"
const LIBRARY_INDEX := "user://quest_library_index.json"
const LOCAL_QUESTS_INDEX := "res://data/story/local_quests_index.json"
const BUNDLED_DEFAULT_QUEST := "res://data/quests/test_quest.json"
const IDLE_POLL_SEC := 20.0
const UUID_PATTERN := "^[A-Za-z0-9_-]{6,64}$"
const SKILL_KEYS: Array[String] = ["engineering", "logic", "creativity", "mathematics", "planning"]
const GRAPHICS_PRESETS: Array[String] = ["low", "medium", "high"]

enum State { BOOTING, PLAYING, VICTORY, FAILED, WAITING, LOCKED }

var state: State = State.BOOTING
var student_uuid: String = ""
var is_class_joined: bool = false
var student_classroom_id: String = ""
var student_display_name: String = ""
var plan_entitlements: Dictionary = {}
## "home" (4-digit student PIN) or "lab" (6-digit lab_session_pin); set by the join overlay.
var session_mode: String = "home"
var completed_quests: Array = []
var skill_totals: Dictionary = {}
var graphics_preset: String = "balanced"

var current_quest: Dictionary = {}
var current_source: String = ""
var current_version: int = 0
## Incremented on every delivery; QuestManager stages a quest only when serial increases.
var quest_serial: int = 0
var connection_state: String = "offline"
var last_validation: Dictionary = {}

var _sync_reason: String = ""
var _chain_target: Dictionary = {}
var _poll_timer: Timer
var _terrain: Node = null
var _profile := ConfigFile.new()
var _uuid_regex := RegEx.new()
var _session_recorded := false


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	_uuid_regex.compile(UUID_PATTERN)
	_load_profile()
	_poll_timer = Timer.new()
	_poll_timer.wait_time = IDLE_POLL_SEC
	_poll_timer.timeout.connect(_on_idle_poll)
	add_child(_poll_timer)
	NetworkBridge.quest_received.connect(_on_quest_received)
	NetworkBridge.quest_request_failed.connect(_on_quest_request_failed)
	EventBus.connection_state_changed.connect(func(s: String) -> void: connection_state = s)
	_boot.call_deferred()


func _boot() -> void:
	await get_tree().process_frame
	apply_graphics_preset(graphics_preset, false)
	if "--autotest" in OS.get_cmdline_user_args():
		start_session()
		var runner_script: Script = load("res://tests/e2e_runner.gd")
		if runner_script:
			var runner: Node = runner_script.new()
			runner.name = "E2ERunner"
			get_tree().root.add_child(runner)


# ------------------------------------------------------------------------------------------
# Public API (HUD / QuestManager / tests)
# ------------------------------------------------------------------------------------------

## Manual "🔄 تحديث المهمة" button: an explicit, user-initiated safe transition.
func request_refresh() -> void:
	_record_session_start()
	EventTracker.flush()
	_sync("manual")


## Start from the main menu after any optional class join or story-hub choice.
func start_session() -> void:
	_record_session_start()
	_sync("startup")
	EventTracker.flush()


func _record_session_start() -> void:
	if _session_recorded:
		return
	_session_recorded = true
	EventTracker.record_event("session_started", {"build": ProjectSettings.get_setting("application/config/name", "Play2Be"), "graphics": graphics_preset})


## Victory overlay "continue" button.
func continue_after_victory() -> void:
	EventTracker.flush()
	if not _chain_target.is_empty() and _missing_prerequisites(_chain_target).is_empty():
		var target := _chain_target
		_chain_target = {}
		_deliver(target, "active")
		return
	_sync("continue")


## Fail overlay "retry" button: restage the same quest locally (no network needed).
func retry_quest() -> void:
	if not current_quest.is_empty():
		_deliver(current_quest, current_source)


## Called by QuestManager when the quest ends.
func report_quest_finished(quest_id: String, success: bool, skill_rewards: Dictionary) -> void:
	if success:
		if not completed_quests.has(quest_id):
			completed_quests.append(quest_id)
			var gains := {}
			for key in SKILL_KEYS:
				var gain := clampi(int(skill_rewards.get(key, 0)), 0, 15)
				gains[key] = gain
				skill_totals[key] = int(skill_totals.get(key, 0)) + gain
			EventBus.skills_gained.emit(gains)
		_save_profile()
		state = State.VICTORY
	else:
		state = State.FAILED
	EventBus.quest_finished.emit(quest_id, success)
	# Quest end is a safe transition: upload the buffered telemetry now.
	EventTracker.flush()


func is_quest_completed(quest_id: String) -> bool:
	return completed_quests.has(quest_id)


func is_quest_active() -> bool:
	return state == State.PLAYING


func mark_quest_started() -> void:
	state = State.PLAYING
	_poll_timer.stop()


func set_menu_paused(paused: bool) -> void:
	if paused:
		_poll_timer.stop()
	elif state == State.WAITING or state == State.LOCKED:
		_poll_timer.start()


## Persist the opaque, server-issued student identifier after a classroom seat is claimed.
func bind_student_uuid(server_uuid: String, classroom_id: String = "") -> bool:
	if not _uuid_regex.search(server_uuid):
		return false
	student_uuid = server_uuid
	is_class_joined = classroom_id != ""
	student_classroom_id = classroom_id
	_save_profile()
	EventTracker.record_event("student_joined_class", {})
	return true


func accept_student_session(session: Dictionary, mode: String = "home") -> bool:
	if str(session.get("status", "")) != "AUTHENTICATED":
		return false
	var token := str(session.get("access_token", "")).strip_edges()
	var student: Dictionary = session.get("student", {}) if session.get("student") is Dictionary else {}
	var server_uuid := str(session.get("student_uuid", ""))
	if token == "" or not bind_student_uuid(server_uuid, str(student.get("classroom_id", ""))):
		return false
	session_mode = "lab" if mode == "lab" else "home"
	NetworkBridge.set_access_token(token)
	student_display_name = str(student.get("display_name", ""))
	plan_entitlements = session.get("entitlements", {}) if session.get("entitlements") is Dictionary else {}
	EventTracker.record_event("student_authenticated", {"plan": str(plan_entitlements.get("plan", "FREE"))})
	return true


func clear_student_session() -> void:
	NetworkBridge.clear_access_token()
	student_display_name = ""
	session_mode = "home"
	plan_entitlements.clear()


func get_device_fingerprint() -> String:
	var device_id := OS.get_unique_id().strip_edges()
	if device_id == "":
		device_id = str(_profile.get_value("device", "seed", ""))
		if device_id == "":
			var crypto := Crypto.new()
			device_id = crypto.generate_random_bytes(32).hex_encode()
			_profile.set_value("device", "seed", device_id)
			_profile.save(PROFILE_PATH)
	var hasher := HashingContext.new()
	if hasher.start(HashingContext.HASH_SHA256) != OK:
		return ""
	if hasher.update(device_id.to_utf8_buffer()) != OK:
		return ""
	return hasher.finish().hex_encode()


## A student can only switch campaigns between quests; every selected document is validated offline.
func select_approved_quest(raw_quest: Dictionary, source: String = "hub") -> Dictionary:
	if is_quest_active():
		return {"ok": false, "message": "أكمل المهمة الحالية قبل اختيار رحلة أخرى."}
	_record_session_start()
	var result := QuestParser.validate(raw_quest)
	last_validation = result
	if not bool(result.get("ok", false)):
		return {"ok": false, "message": "المهمة لا تجتاز فحص السلامة المحلي."}
	var quest: Dictionary = result["quest"]
	var missing := _missing_prerequisites(quest)
	if not missing.is_empty():
		for prereq_id in missing:
			var prereq := _find_local_quest(str(prereq_id))
			if not prereq.is_empty():
				_chain_target = quest
				_store_in_library(quest)
				_deliver(prereq, "chain")
				return {"ok": true, "message": "بدأت المهمة التمهيدية المطلوبة."}
		return {"ok": false, "message": "أكمل أولاً المهمة التمهيدية: %s" % ", ".join(missing)}
	_chain_target = {}
	current_version = 0
	_sync_reason = "hub"
	_store_in_library(quest)
	_write_cache(quest)
	_deliver(quest, source)
	return {"ok": true, "message": "بدأت الرحلة."}


## Validated on-device catalog for offline story-hub use.
func get_local_quest_catalog() -> Array:
	var records: Array = []
	var seen: Dictionary = {}
	_collect_local_catalog(_library_ids(), records, seen)
	var bundled_ids: Array = []
	for entry in _bundled_index().get("bundled", []):
		if entry is Dictionary:
			bundled_ids.append(str(entry.get("quest_id", "")))
	_collect_local_catalog(bundled_ids, records, seen)
	return records


func find_local_quest(quest_id: String) -> Dictionary:
	return _find_local_quest(quest_id)


func _collect_local_catalog(ids: Array, records: Array, seen: Dictionary) -> void:
	for quest_id in ids:
		var quest := _find_local_quest(str(quest_id))
		if quest.is_empty():
			continue
		var qid := str(quest.get("quest_id", ""))
		if qid == "" or seen.has(qid):
			continue
		seen[qid] = true
		var meta: Dictionary = quest.get("meta", {})
		records.append({
			"quest_id": qid,
			"title": str(meta.get("title", qid)),
			"core_concept": str(meta.get("core_concept", "")),
			"objective_count": quest.get("objectives", []).size(),
		})


## Explicit index of bundled quests (no directory scanning anywhere in the client).
func _bundled_index() -> Dictionary:
	return _read_json_file(LOCAL_QUESTS_INDEX)


## Index of quests cached on this device from the backend (flat files under user://).
func _library_ids() -> Array:
	var doc := _read_json_file(LIBRARY_INDEX)
	var ids: Variant = doc.get("quest_ids", [])
	return ids if ids is Array else []


func _bundled_path(quest_id: String) -> String:
	for entry in _bundled_index().get("bundled", []):
		if entry is Dictionary and str(entry.get("quest_id", "")) == quest_id:
			return str(entry.get("path", ""))
	return ""


func _library_path(quest_id: String) -> String:
	return "user://quest_library_%s.json" % quest_id.validate_filename()


## Height of the Terrain3D surface at (x, z); returns `fallback` when unavailable.
func get_ground_height(x: float, z: float, fallback: float = 0.0) -> float:
	if not is_instance_valid(_terrain):
		_terrain = _find_terrain()
	if not is_instance_valid(_terrain):
		return fallback
	var data: Variant = _terrain.get("data")
	if data == null or not (data as Object).has_method("get_height"):
		return fallback
	var h: float = (data as Object).call("get_height", Vector3(x, 0.0, z))
	if is_nan(h) or is_inf(h):
		return fallback
	return h


func cycle_graphics_preset() -> String:
	var index := (GRAPHICS_PRESETS.find(graphics_preset) + 1) % GRAPHICS_PRESETS.size()
	apply_graphics_preset(GRAPHICS_PRESETS[index])
	return graphics_preset


func apply_graphics_preset(preset: String, persist: bool = true) -> void:
	if not GRAPHICS_PRESETS.has(preset):
		preset = "medium"
	graphics_preset = preset
	var scene := get_tree().current_scene
	if scene:
		var light := scene.find_child("DirectionalLight3D", true, false) as DirectionalLight3D
		if light:
			match preset:
				"low":
					light.shadow_enabled = true
					light.directional_shadow_mode = DirectionalLight3D.SHADOW_ORTHOGONAL
					light.directional_shadow_max_distance = 70.0
				"medium":
					light.shadow_enabled = true
					light.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_2_SPLITS
					light.directional_shadow_max_distance = 130.0
				"high":
					light.shadow_enabled = true
					light.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_4_SPLITS
					light.directional_shadow_max_distance = 220.0
		var world_env := scene.find_child("WorldEnvironment", true, false) as WorldEnvironment
		if world_env and world_env.environment:
			var env := world_env.environment
			env.ssao_enabled = preset != "low"
			env.volumetric_fog_enabled = preset != "low"
			env.glow_enabled = preset != "low"
	if persist:
		_save_profile()
	EventBus.graphics_preset_changed.emit(preset)


# ------------------------------------------------------------------------------------------
# Sync / delivery
# ------------------------------------------------------------------------------------------

func _sync(reason: String) -> void:
	_sync_reason = reason
	NetworkBridge.fetch_active_quest(student_uuid)


func _on_idle_poll() -> void:
	# Idle polling is allowed only while no quest is being played.
	if state == State.PLAYING:
		_poll_timer.stop()
		return
	_sync("poll")


func _on_quest_received(raw_quest: Dictionary, source: String, version: int) -> void:
	var result := QuestParser.validate(raw_quest)
	last_validation = result
	if not result["ok"]:
		push_warning("[GameManager] Server quest rejected by client validator: %s" % str(result["errors"]))
		EventTracker.record_event("quest_rejected", {"errors": result["errors"]}, str(raw_quest.get("quest_id", "")))
		_use_offline_fallback()
		return
	var quest: Dictionary = result["quest"]
	_store_in_library(quest)
	_write_cache(quest)
	var quest_id := str(quest.get("quest_id", ""))
	var same_as_current := quest_id == str(current_quest.get("quest_id", "")) and version == current_version

	if _sync_reason == "poll" and same_as_current:
		return
	if same_as_current and state == State.PLAYING:
		EventBus.toast_requested.emit("✅ المهمة الحالية هي أحدث مهمة من المعلم", "info")
		return
	if is_quest_completed(quest_id) and (_sync_reason == "continue" or _sync_reason == "poll"):
		_enter_waiting("⏳ خلّصت كل المهام المتاحة! مستنيين المعلم يبعت مهمة جديدة...")
		current_version = version
		return
	current_version = version
	_resolve_and_deliver(quest, source)


func _on_quest_request_failed(reason: String) -> void:
	print("[GameManager] Quest sync (%s) failed: %s -> offline rules" % [_sync_reason, reason])
	if reason == "no_quest":
		if current_quest.is_empty():
			_use_offline_fallback()
		else:
			_enter_waiting("⏳ مفيش مهمة نشطة دلوقتي. مستنيين المعلم...")
		return
	if _sync_reason == "manual":
		EventBus.toast_requested.emit("🟡 مش قادرين نوصل للمعلم دلوقتي — هنكمل أوفلاين", "warning")
	if current_quest.is_empty() or state == State.WAITING:
		if current_quest.is_empty():
			_use_offline_fallback()
		elif _sync_reason != "poll":
			_poll_timer.start()
	elif _sync_reason == "continue":
		_enter_waiting("🟡 أوفلاين: هنحاول نجيب المهمة الجاية لما يرجع الاتصال")


func _use_offline_fallback() -> void:
	var cached := _read_json_file(CACHE_PATH)
	if not cached.is_empty():
		var res := QuestParser.validate(cached)
		if res["ok"]:
			_resolve_and_deliver(res["quest"], "cache")
			return
	var bundled := _read_json_file(BUNDLED_DEFAULT_QUEST)
	var result := QuestParser.validate(bundled)
	last_validation = result
	if result["ok"]:
		_resolve_and_deliver(result["quest"], "bundled")
	else:
		push_error("[GameManager] Bundled fallback quest is invalid: %s" % str(result["errors"]))
		_enter_waiting("⚠️ مفيش مهمة صالحة متاحة")


func _resolve_and_deliver(quest: Dictionary, source: String) -> void:
	var missing := _missing_prerequisites(quest)
	if missing.is_empty():
		_chain_target = {}
		_deliver(quest, source)
		return
	# Chain: play the first missing prerequisite we have locally, then return to the target.
	for prereq_id in missing:
		var prereq := _find_local_quest(prereq_id)
		if not prereq.is_empty():
			_chain_target = quest
			EventBus.toast_requested.emit("🔗 لازم تخلّص مهمة تمهيدية الأول", "info")
			_deliver(prereq, "chain")
			return
	state = State.LOCKED
	EventBus.quest_unavailable.emit("🔒 المهمة دي محتاجة تخلّص الأول: %s" % ", ".join(missing))
	_poll_timer.start()


func _deliver(quest: Dictionary, source: String) -> void:
	current_quest = quest
	current_source = source
	quest_serial += 1
	state = State.BOOTING
	EventBus.quest_payload_ready.emit(quest, source)


func _enter_waiting(message: String) -> void:
	state = State.WAITING
	EventBus.quest_unavailable.emit(message)
	_poll_timer.start()


func _missing_prerequisites(quest: Dictionary) -> Array:
	var missing: Array = []
	var prereq: Dictionary = quest.get("prerequisites", {}) if quest.get("prerequisites") is Dictionary else {}
	for qid in prereq.get("required_quest_ids", []):
		if not completed_quests.has(str(qid)):
			missing.append(str(qid))
	return missing


func _find_local_quest(quest_id: String) -> Dictionary:
	var candidates: Array[String] = [_library_path(quest_id)]
	var bundled := _bundled_path(quest_id)
	if bundled != "":
		candidates.append(bundled)
	for path in candidates:
		var doc := _read_json_file(path)
		if not doc.is_empty():
			var res := QuestParser.validate(doc)
			if res["ok"]:
				return res["quest"]
	return {}


func _store_in_library(quest: Dictionary) -> void:
	var quest_id := str(quest.get("quest_id", "quest"))
	var file := FileAccess.open(_library_path(quest_id), FileAccess.WRITE)
	if file == null:
		return
	file.store_string(JSON.stringify(quest))
	file.close()
	var ids := _library_ids()
	if not ids.has(quest_id):
		ids.append(quest_id)
	var index := FileAccess.open(LIBRARY_INDEX, FileAccess.WRITE)
	if index:
		index.store_string(JSON.stringify({"quest_ids": ids}))
		index.close()


func _write_cache(quest: Dictionary) -> void:
	var file := FileAccess.open(CACHE_PATH, FileAccess.WRITE)
	if file:
		file.store_string(JSON.stringify(quest))


func _read_json_file(path: String) -> Dictionary:
	if not FileAccess.file_exists(path):
		return {}
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
	return parsed if parsed is Dictionary else {}


# ------------------------------------------------------------------------------------------
# Profile (anonymous)
# ------------------------------------------------------------------------------------------

func _load_profile() -> void:
	_profile.load(PROFILE_PATH)
	student_uuid = str(_profile.get_value("student", "uuid", ""))
	is_class_joined = bool(_profile.get_value("school", "joined", false))
	student_classroom_id = str(_profile.get_value("school", "classroom_id", ""))
	if not _uuid_regex.search(student_uuid):
		student_uuid = _generate_uuid()
		is_class_joined = false
		student_classroom_id = ""
	var override := OS.get_environment("PLAY2BE_STUDENT_ID").strip_edges()
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--student-id="):
			override = arg.substr(13).strip_edges()
	if override != "" and _uuid_regex.search(override):
		student_uuid = override
	completed_quests = Array(_profile.get_value("progress", "completed_quests", []))
	skill_totals = _profile.get_value("progress", "skills", {})
	graphics_preset = str(_profile.get_value("settings", "graphics_preset", "medium"))
	if graphics_preset == "balanced":
		graphics_preset = "medium"
	if "--reset-progress" in OS.get_cmdline_user_args():
		completed_quests = []
		skill_totals = {}
	_save_profile()


func _save_profile() -> void:
	_profile.set_value("student", "uuid", student_uuid)
	_profile.set_value("school", "joined", is_class_joined)
	_profile.set_value("school", "classroom_id", student_classroom_id)
	_profile.set_value("progress", "completed_quests", completed_quests)
	_profile.set_value("progress", "skills", skill_totals)
	_profile.set_value("settings", "graphics_preset", graphics_preset)
	_profile.save(PROFILE_PATH)


func _generate_uuid() -> String:
	var crypto := Crypto.new()
	return "p2b_" + crypto.generate_random_bytes(12).hex_encode()


func _find_terrain() -> Node:
	var scene := get_tree().current_scene
	if scene == null:
		return null
	for node in scene.find_children("*", "Terrain3D", true, false):
		return node
	return null
