extends Node
## NetworkBridge (autoload): the only place that talks HTTP to the Play2Be backend.
##
## Option A boundary: gameplay never waits on the network. Requests are issued only at
## safe transitions (startup, quest end, "continue", manual refresh, idle polling while no
## quest is active) by GameManager / EventTracker. Each request uses its own short-lived
## HTTPRequest node, so a telemetry upload never blocks a quest fetch.

signal quest_received(quest: Dictionary, source: String, version: int)
signal quest_request_failed(reason: String)
signal telemetry_posted(accepted: int)
signal telemetry_post_failed(reason: String)

const CONFIG_PATH := "res://data/network_config.json"
const DEFAULT_BASE_URL := "http://127.0.0.1:8000"
const ACTIVE_QUEST_PATH := "/api/v1/quest/active"
const TELEMETRY_PATH := "/api/v1/student/telemetry"

var base_url: String = DEFAULT_BASE_URL
## Generous enough to survive the first heavy frames (Terrain3D + scene load) at startup.
var request_timeout_sec: float = 8.0
var api_version: String = "v1"
var telemetry_flush_interval_sec: float = 30.0
var is_online: bool = false
var last_error: String = ""
## Kept in memory only; bearer credentials are never written to the student profile.
var access_token: String = ""
var _fetch_in_flight: bool = false


func _ready() -> void:
	_load_config()
	base_url = _resolve_base_url()


var _config_base_url: String = DEFAULT_BASE_URL


## data/network_config.json (one line) supplies defaults; --api= and PLAY2BE_API_URL still override.
func _load_config() -> void:
	if not FileAccess.file_exists(CONFIG_PATH):
		return
	var cfg: Variant = JSON.parse_string(FileAccess.get_file_as_string(CONFIG_PATH))
	if not cfg is Dictionary:
		push_warning("[NetworkBridge] invalid network_config.json; using defaults")
		return
	_config_base_url = str(cfg.get("base_url", DEFAULT_BASE_URL)).strip_edges().trim_suffix("/")
	api_version = str(cfg.get("api_version", api_version))
	request_timeout_sec = float(cfg.get("timeout_sec", request_timeout_sec))
	telemetry_flush_interval_sec = float(cfg.get("telemetry_flush_interval_sec", telemetry_flush_interval_sec))


func _resolve_base_url() -> String:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--api="):
			return arg.substr(6).strip_edges().trim_suffix("/")
	var env_url := OS.get_environment("PLAY2BE_API_URL").strip_edges()
	if env_url != "":
		return env_url.trim_suffix("/")
	return _config_base_url


func is_fetching() -> bool:
	return _fetch_in_flight


func set_access_token(token: String) -> void:
	access_token = token.strip_edges()


func clear_access_token() -> void:
	access_token = ""


## Fetch the teacher-approved active quest. Emits quest_received or quest_request_failed.
func fetch_active_quest(student_uuid: String = "") -> void:
	if _fetch_in_flight:
		return
	_fetch_in_flight = true
	EventBus.connection_state_changed.emit("syncing")
	var http := _make_request_node()
	http.request_completed.connect(_on_fetch_completed.bind(http))
	var url := base_url + ACTIVE_QUEST_PATH
	var headers := PackedStringArray(["Accept: application/json"])
	if access_token != "":
		headers.append("Authorization: Bearer " + access_token)
	if student_uuid != "":
		url += "?student_uuid=" + student_uuid.uri_encode()
	var err := http.request(url, headers)
	if err != OK:
		_fetch_in_flight = false
		http.queue_free()
		_mark_offline("request_error_%d" % err)
		quest_request_failed.emit(last_error)


func _on_fetch_completed(result: int, code: int, _headers: PackedStringArray, body: PackedByteArray, http: HTTPRequest) -> void:
	_fetch_in_flight = false
	http.queue_free()
	if result != HTTPRequest.RESULT_SUCCESS or code != 200:
		_mark_offline("http_result_%d_code_%d" % [result, code])
		quest_request_failed.emit(last_error)
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if not parsed is Dictionary:
		_mark_offline("invalid_json")
		quest_request_failed.emit(last_error)
		return
	var doc: Dictionary = parsed
	# Accept both the envelope {quest, source, version} and a bare quest document.
	var quest: Variant = doc.get("quest", doc)
	_mark_online()
	if not quest is Dictionary or (quest as Dictionary).is_empty():
		quest_request_failed.emit("no_quest")
		return
	quest_received.emit(quest, str(doc.get("source", "active")), int(doc.get("version", 0)))


## Upload a batch of anonymised telemetry events. Emits telemetry_posted / telemetry_post_failed.
func post_telemetry(events: Array) -> void:
	if events.is_empty():
		telemetry_posted.emit(0)
		return
	if access_token == "":
		telemetry_post_failed.emit("student_session_required")
		return
	var http := _make_request_node()
	http.request_completed.connect(_on_telemetry_completed.bind(http, events.size()))
	var headers := PackedStringArray(["Content-Type: application/json", "Accept: application/json"])
	if access_token != "":
		headers.append("Authorization: Bearer " + access_token)
	var err := http.request(base_url + TELEMETRY_PATH, headers, HTTPClient.METHOD_POST, JSON.stringify({"events": events}))
	if err != OK:
		http.queue_free()
		_mark_offline("request_error_%d" % err)
		telemetry_post_failed.emit(last_error)


func _on_telemetry_completed(result: int, code: int, _headers: PackedStringArray, body: PackedByteArray, http: HTTPRequest, sent: int) -> void:
	http.queue_free()
	if result != HTTPRequest.RESULT_SUCCESS or code < 200 or code >= 300:
		_mark_offline("telemetry_result_%d_code_%d" % [result, code])
		telemetry_post_failed.emit(last_error)
		return
	_mark_online()
	var accepted := sent
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary:
		accepted = int((parsed as Dictionary).get("stored", (parsed as Dictionary).get("accepted", sent)))
	telemetry_posted.emit(accepted)


func _make_request_node() -> HTTPRequest:
	var http := HTTPRequest.new()
	http.timeout = request_timeout_sec
	add_child(http)
	return http


func _mark_online() -> void:
	last_error = ""
	is_online = true
	EventBus.connection_state_changed.emit("online")


func _mark_offline(reason: String) -> void:
	last_error = reason
	is_online = false
	EventBus.connection_state_changed.emit("offline")


## Safe-transition request helper used by the class join and story hub overlays.
## Returns a stable result dictionary and never holds up gameplay evaluation.
func request_json(method: int, path: String, payload: Dictionary = {}) -> Dictionary:
	var http := _make_request_node()
	var headers := PackedStringArray(["Accept: application/json"])
	if access_token != "":
		headers.append("Authorization: Bearer " + access_token)
	var data := ""
	if method != HTTPClient.METHOD_GET:
		headers.append("Content-Type: application/json")
		data = JSON.stringify(payload)
	var err := http.request(base_url + path, headers, method, data)
	if err != OK:
		http.queue_free()
		_mark_offline("request_error_%d" % err)
		return {"ok": false, "status": 0, "body": {}, "error": last_error}
	var completed: Array = await http.request_completed
	http.queue_free()
	var result := int(completed[0])
	var code := int(completed[1])
	var raw_body: PackedByteArray = completed[3]
	var parsed: Variant = JSON.parse_string(raw_body.get_string_from_utf8())
	var body: Dictionary = parsed if parsed is Dictionary else {}
	if result != HTTPRequest.RESULT_SUCCESS:
		_mark_offline("http_result_%d_code_%d" % [result, code])
		return {"ok": false, "status": code, "body": body, "error": last_error}
	if code < 200 or code >= 300:
		return {"ok": false, "status": code, "body": body, "error": str(body.get("detail", "http_%d" % code))}
	_mark_online()
	return {"ok": true, "status": code, "body": body, "error": ""}
