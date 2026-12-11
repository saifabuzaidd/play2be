extends Node
## AudioManager (autoload): pooled, allocation-free UI/gameplay sound effects.
## Sounds are synthesised once at startup into AudioStreamWAV buffers (no extra assets),
## then played through a fixed pool of AudioStreamPlayer nodes (round-robin, no leaks).

const POOL_SIZE := 6
const MIX_RATE := 22050

var _pool: Array[AudioStreamPlayer] = []
var _next: int = 0
var _streams: Dictionary = {}
var enabled: bool = true
var _last_waypoint_ping_ms: int = -5000
var _step_variant: int = 0
var _ambience_player: AudioStreamPlayer
var _ambience_streams: Dictionary = {}


func _ready() -> void:
	for i in POOL_SIZE:
		var player := AudioStreamPlayer.new()
		player.name = "Sfx%d" % i
		player.volume_db = -8.0
		add_child(player)
		_pool.append(player)
	# name -> [[frequency_hz, duration_sec], ...] played back-to-back.
	_streams["click"] = _synth([[660.0, 0.04]], 0.35)
	_streams["pickup"] = _synth([[740.0, 0.05], [988.0, 0.07]], 0.4)
	_streams["place"] = _synth([[330.0, 0.06]], 0.45)
	_streams["step_done"] = _synth([[523.0, 0.08], [659.0, 0.08], [784.0, 0.12]], 0.4)
	_streams["hint"] = _synth([[880.0, 0.06], [660.0, 0.1]], 0.3)
	_streams["error"] = _synth([[220.0, 0.12], [196.0, 0.16]], 0.45)
	_streams["victory"] = _synth([[523.0, 0.1], [659.0, 0.1], [784.0, 0.1], [1047.0, 0.28]], 0.45)
	_streams["travel"] = _synth([[392.0, 0.06], [523.0, 0.06], [784.0, 0.1]], 0.3)
	_streams["dig"] = _synth([[150.0, 0.05], [220.0, 0.06]], 0.28)
	_streams["harvest"] = _synth([[587.0, 0.05], [784.0, 0.07]], 0.3)
	_streams["craft"] = _synth([[392.0, 0.05], [523.0, 0.05], [659.0, 0.09]], 0.3)
	_streams["open"] = _synth([[392.0, 0.08], [587.0, 0.12]], 0.25)
	_streams["waypoint"] = _synth([[1047.0, 0.04], [1318.0, 0.08]], 0.22)
	_streams["footstep"] = _synth([[95.0, 0.045], [125.0, 0.025]], 0.12)
	if not EventBus.item_interacted.is_connected(_on_item_interacted): EventBus.item_interacted.connect(_on_item_interacted)
	if not EventBus.player_stepped.is_connected(_on_player_stepped): EventBus.player_stepped.connect(_on_player_stepped)
	if not EventBus.waypoint_moved.is_connected(_on_waypoint_moved): EventBus.waypoint_moved.connect(_on_waypoint_moved)
	if not EventBus.objective_completed.is_connected(_on_objective_completed): EventBus.objective_completed.connect(_on_objective_completed)
	if not EventBus.wrong_action_triggered.is_connected(_on_wrong_action): EventBus.wrong_action_triggered.connect(_on_wrong_action)
	if not EventBus.hint_triggered.is_connected(_on_hint_triggered): EventBus.hint_triggered.connect(_on_hint_triggered)
	if not EventBus.quest_completed.is_connected(_on_quest_completed): EventBus.quest_completed.connect(_on_quest_completed)
	if not EventBus.ui_sound_requested.is_connected(_on_ui_sound_requested): EventBus.ui_sound_requested.connect(_on_ui_sound_requested)
	_load_actions()
	_setup_ambience()
	if not EventBus.quest_payload_ready.is_connected(_on_quest_payload): EventBus.quest_payload_ready.connect(_on_quest_payload)


const AUDIO_MANIFEST := "res://data/contracts/audio_manifest.json"
const CUSTOM_DIR_NAME := "custom_audio"
const AUDIO_EXTENSIONS: Array[String] = ["ogg", "wav", "mp3"]
var _actions: Dictionary = {}
var _action_streams: Dictionary = {}
var _action_sources: Dictionary = {}


## Loads the 10 canonical actions from audio_manifest.json and resolves each to a custom file or a procedural chime.
func _load_actions() -> void:
	var manifest := ContractLoader.load_contract("audio_manifest.json")
	for entry in manifest.get("actions", []):
		if entry is Dictionary:
			_actions[str(entry.get("action_id", ""))] = entry
	reload_custom_audio()


func custom_audio_dirs() -> Array[String]:
	var dirs: Array[String] = [ProjectSettings.globalize_path("user://").path_join(CUSTOM_DIR_NAME)]
	dirs.append(OS.get_executable_path().get_base_dir().path_join(CUSTOM_DIR_NAME))
	return dirs


## Rebuilds every action stream: user:// and <exe>/custom_audio files override the procedural chime.
func reload_custom_audio() -> void:
	_action_streams.clear()
	_action_sources.clear()
	for action_id in _actions.keys():
		var custom := _load_custom_stream(str(action_id))
		if custom != null:
			_action_streams[action_id] = custom
			_action_sources[action_id] = "custom"
		else:
			var entry: Dictionary = _actions[action_id]
			var freq := float(entry.get("default_freq_hz", 660.0))
			var dur := float(entry.get("duration_sec", 0.2))
			_action_streams[action_id] = _synth_chime(freq, dur)
			_action_sources[action_id] = "procedural"


func _load_custom_stream(action_id: String) -> AudioStream:
	for dir in custom_audio_dirs():
		for ext in AUDIO_EXTENSIONS:
			var path := dir.path_join("%s.%s" % [action_id, ext])
			if not FileAccess.file_exists(path):
				continue
			var stream: AudioStream = null
			match ext:
				"ogg": stream = AudioStreamOggVorbis.load_from_file(path)
				"wav": stream = AudioStreamWAV.load_from_file(path)
				"mp3": stream = AudioStreamMP3.load_from_file(path)
			if stream != null:
				return stream
			push_warning("[AudioManager] could not decode %s; using procedural chime" % path)
	return null


func action_source(action_id: String) -> String:
	return str(_action_sources.get(action_id, ""))


func action_ids() -> Array:
	return _actions.keys()


## Plays one of the canonical audio actions (custom file if present, else a clean procedural chime).
func play_action(action_id: String, pitch: float = 1.0) -> void:
	if not enabled or _pool.is_empty() or not _action_streams.has(action_id):
		return
	var player := _pool[_next]
	_next = (_next + 1) % _pool.size()
	player.stream = _action_streams[action_id]
	player.pitch_scale = pitch
	player.play()


## Creates user://custom_audio with an Arabic guide and opens it in the OS file manager.
func open_custom_audio_folder() -> bool:
	var dir := custom_audio_dirs()[0]
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path("user://custom_audio"))  # user:// only, never res://
	var guide_path := dir.path_join("README_AUDIO_AR.txt")
	if not FileAccess.file_exists(guide_path):
		var guide := FileAccess.open(guide_path, FileAccess.WRITE)
		if guide:
			var lines: PackedStringArray = ["تخصيص أصوات Play2Be", "ضع ملفات الصوت هنا بصيغة ogg أو wav أو mp3 وباسم الحدث تماما، ثم أعد فتح اللعبة.", ""]
			for action_id in _actions.keys():
				lines.append("%s.ogg  -  %s" % [action_id, str(_actions[action_id].get("label_ar", ""))])
			guide.store_string("\n".join(lines) + "\n")
			guide.close()
	return OS.shell_open(dir) == OK


func _synth_chime(freq: float, duration: float) -> AudioStreamWAV:
	var notes: Array = [[freq, duration * 0.45], [freq * 1.25, duration * 0.55]] if duration >= 0.2 else [[freq, duration]]
	return _synth(notes, 0.38)


func _setup_ambience() -> void:
	_ambience_player = AudioStreamPlayer.new()
	_ambience_player.name = "WorldAmbience"
	_ambience_player.volume_db = -29.0
	add_child(_ambience_player)
	for entry in [["air", "res://assets/audio/world_air.wav"], ["water", "res://assets/audio/river_ambience.wav"]]:
		var stream := load(str(entry[1])) as AudioStreamWAV
		if stream == null:
			push_warning("[AudioManager] Ambient asset unavailable: %s" % str(entry[1]))
			continue
		stream.loop_mode = AudioStreamWAV.LOOP_FORWARD
		stream.loop_begin = 0
		stream.loop_end = int(stream.data.size() / 2)
		_ambience_streams[str(entry[0])] = stream
	_set_ambience("air")


func _on_quest_payload(quest: Dictionary, _source: String) -> void:
	var uses_water_landmark := false
	var setup: Dictionary = quest.get("environment_setup", {})
	for spawn_variant in setup.get("spawns", []):
		if not spawn_variant is Dictionary:
			continue
		var id := str(spawn_variant.get("entity_id", "")).to_lower()
		if "canoe" in id or "waterfall" in id or "river" in id or "bridge_wood" in id:
			uses_water_landmark = true
			break
	_set_ambience("water" if uses_water_landmark else "air")


func _set_ambience(name: String) -> void:
	if not enabled or not is_instance_valid(_ambience_player) or not _ambience_streams.has(name):
		return
	var stream: AudioStream = _ambience_streams[name]
	if _ambience_player.stream == stream and _ambience_player.playing:
		return
	_ambience_player.stream = stream
	_ambience_player.play()


func set_enabled(value: bool) -> void:
	enabled = value
	if not enabled and is_instance_valid(_ambience_player):
		_ambience_player.stop()
	elif enabled and not _ambience_streams.is_empty():
		_set_ambience("air")


func _on_item_interacted(action: String, _item_id: String, _position: Vector3) -> void:
	match action:
		"mined": play("dig")
		"harvested": play_action("item_pickup")
		"placed": play("place")
		"crafted": play_action("craft_success")
		"sign_read": play("open")
		"activated": play_action("station_activate")


func _on_player_stepped(_position: Vector3) -> void:
	_step_variant = 1 - _step_variant
	play("footstep", 0.96 if _step_variant == 0 else 1.04)


func _on_waypoint_moved(_position: Vector3, visible: bool) -> void:
	if not visible:
		return
	var now := Time.get_ticks_msec()
	if now - _last_waypoint_ping_ms >= 1200:
		_last_waypoint_ping_ms = now
		play("waypoint")


func _on_objective_completed(_quest_id: String, _objective_id: String, _index: int) -> void:
	play_action("objective_complete")


func _on_wrong_action(_kind: String, _details: Dictionary) -> void:
	play_action("error_gentle")


func _on_hint_triggered(_text: String, _source: String) -> void:
	play_action("hint_open")


func _on_quest_completed(_quest_id: String, _summary: Dictionary) -> void:
	play_action("quest_complete")


func _on_ui_sound_requested(cue: String) -> void:
	match cue:
		"click": play_action("ui_click")
		"quest_start": play_action("quest_start")
		"lab_checkin": play_action("lab_checkin")
		"open": play("open")
		"close": play("click", 0.82)
		"travel": play("travel")


## Play a named effect: click, pickup, place, step_done, hint, error, victory, travel.
func play(sfx_name: String, pitch: float = 1.0) -> void:
	if not enabled or not _streams.has(sfx_name) or _pool.is_empty():
		return
	var player := _pool[_next]
	_next = (_next + 1) % _pool.size()
	player.stream = _streams[sfx_name]
	player.pitch_scale = pitch
	player.play()


func _synth(notes: Array, amplitude: float) -> AudioStreamWAV:
	var data := PackedByteArray()
	for note in notes:
		var freq: float = note[0]
		var frames := int(MIX_RATE * float(note[1]))
		for i in frames:
			var t := float(i) / MIX_RATE
			var envelope := minf(1.0, float(i) / 120.0) * (1.0 - float(i) / frames)
			# Soft square-ish tone: sine plus a little third harmonic (cheerful, child friendly).
			var sample := sin(TAU * freq * t) + 0.25 * sin(TAU * freq * 3.0 * t)
			var value := int(clampf(sample * envelope * amplitude, -1.0, 1.0) * 32767.0)
			data.append(value & 0xFF)
			data.append((value >> 8) & 0xFF)
	var wav := AudioStreamWAV.new()
	wav.format = AudioStreamWAV.FORMAT_16_BITS
	wav.mix_rate = MIX_RATE
	wav.stereo = false
	wav.data = data
	return wav
