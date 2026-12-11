extends Node
## EventTracker (autoload): stealth-assessment telemetry with an offline-first buffer.
##
## Events are recorded locally (RAM + user://telemetry_buffer.json) and uploaded as a batch
## only at safe transitions (quest end, "continue", startup). Payloads never contain PII:
## the only identifier is GameManager.student_uuid (an anonymous random token).

signal event_recorded(event_name: String, properties: Dictionary)

const BUFFER_PATH := "user://telemetry_buffer.json"
const MAX_BUFFERED_EVENTS := 500
const MAX_BATCH := 200

var _buffer: Array = []
var _in_flight_count: int = 0
var _save_timer: Timer
var _flush_timer: Timer


func _ready() -> void:
	_load_buffer()
	_save_timer = Timer.new()
	_save_timer.one_shot = true
	_save_timer.wait_time = 2.0
	_save_timer.timeout.connect(_save_buffer)
	add_child(_save_timer)
	# Periodic upload interval comes from data/network_config.json; it only fires between quests
	# (never while a quest is running) so gameplay never waits on the network.
	_flush_timer = Timer.new()
	_flush_timer.wait_time = maxf(5.0, NetworkBridge.telemetry_flush_interval_sec)
	_flush_timer.autostart = true
	_flush_timer.timeout.connect(_on_flush_timer)
	add_child(_flush_timer)
	NetworkBridge.telemetry_posted.connect(_on_posted)
	NetworkBridge.telemetry_post_failed.connect(_on_post_failed)


func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_CLOSE_REQUEST or what == NOTIFICATION_PREDELETE:
		_save_buffer()


## Record a gameplay event. quest_id may be empty for session-level events.
func record_event(event_name: String, properties: Dictionary = {}, quest_id: String = "") -> void:
	if event_name.strip_edges().is_empty():
		return
	var payload := properties.duplicate(true)
	payload["client_ts"] = Time.get_unix_time_from_system()
	var event := {
		"student_uuid": GameManager.student_uuid,
		"event_type": event_name.substr(0, 64),
		"quest_id": quest_id if quest_id != "" else null,
		"payload": payload,
	}
	_buffer.append(event)
	if _buffer.size() > MAX_BUFFERED_EVENTS:
		# Drop the oldest events first; never block gameplay on a full buffer.
		_buffer = _buffer.slice(_buffer.size() - MAX_BUFFERED_EVENTS)
	event_recorded.emit(event_name, payload)
	if is_instance_valid(_save_timer) and _save_timer.is_inside_tree() and _save_timer.is_stopped():
		_save_timer.start()


func _on_flush_timer() -> void:
	if GameManager.is_quest_active() or NetworkBridge.access_token == "":
		return
	flush()


func pending_count() -> int:
	return _buffer.size()


func is_flushing() -> bool:
	return _in_flight_count > 0


## Upload buffered events (safe transitions only). No-op while an upload is in flight.
func flush() -> void:
	if _in_flight_count > 0 or _buffer.is_empty():
		if _buffer.is_empty():
			EventBus.telemetry_flushed.emit(0)
		return
	var batch: Array = _buffer.slice(0, mini(MAX_BATCH, _buffer.size()))
	_in_flight_count = batch.size()
	NetworkBridge.post_telemetry(batch)


func _on_posted(accepted: int) -> void:
	if _in_flight_count <= 0:
		return
	_buffer = _buffer.slice(_in_flight_count)
	_in_flight_count = 0
	_save_buffer()
	EventBus.telemetry_flushed.emit(accepted)
	if not _buffer.is_empty():
		flush.call_deferred()


func _on_post_failed(_reason: String) -> void:
	_in_flight_count = 0
	_save_buffer()


func _load_buffer() -> void:
	if not FileAccess.file_exists(BUFFER_PATH):
		return
	var text := FileAccess.get_file_as_string(BUFFER_PATH)
	var parsed: Variant = JSON.parse_string(text)
	if parsed is Array:
		_buffer = (parsed as Array).slice(maxi(0, (parsed as Array).size() - MAX_BUFFERED_EVENTS))


func _save_buffer() -> void:
	var file := FileAccess.open(BUFFER_PATH, FileAccess.WRITE)
	if file:
		file.store_string(JSON.stringify(_buffer))
