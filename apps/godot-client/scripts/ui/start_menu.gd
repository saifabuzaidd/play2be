extends PanelContainer
## External start menu: offline play, student/lab sign-in, story hub, persistent settings and exit.

const PRESET_LABELS := {"low": "منخفضة", "medium": "متوسطة", "high": "عالية"}

@onready var play_button: Button = $MarginContainer/VBoxContainer/PlayButton
@onready var settings_button: Button = $MarginContainer/VBoxContainer/SettingsButton
@onready var exit_button: Button = $MarginContainer/VBoxContainer/ExitButton
@onready var menu_stack: VBoxContainer = $MarginContainer/VBoxContainer
var _account_status: Label
var _world_bar: HBoxContainer
var _world_notice: Label


func _ready() -> void:
	_show_cursor.call_deferred()
	play_button.pressed.connect(_on_play_pressed)
	settings_button.pressed.connect(_on_settings_pressed)
	exit_button.pressed.connect(_on_exit_pressed)
	_add_school_actions()
	_build_world_bar([])
	_refresh_worlds_online()
	EventBus.graphics_preset_changed.connect(_update_settings_label)
	EventBus.student_changed.connect(func(_student: Dictionary) -> void: _update_account_status())
	_update_settings_label(GameManager.graphics_preset)
	_update_account_status()


func _add_school_actions() -> void:
	var join_button := Button.new()
	join_button.text = "🔐 دخول الطالب / المعمل"
	join_button.pressed.connect(func() -> void:
		EventBus.ui_sound_requested.emit("click")
		EventBus.join_requested.emit()
	)
	menu_stack.add_child(join_button)
	_account_status = Label.new()
	_account_status.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_account_status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	menu_stack.add_child(_account_status)
	var hub_button := Button.new()
	hub_button.text = "📚 الرحلات والقصص"
	hub_button.pressed.connect(func() -> void:
		EventBus.ui_sound_requested.emit("click")
		EventBus.hub_requested.emit("story")
	)
	menu_stack.add_child(hub_button)
	_update_account_status()


func _update_account_status() -> void:
	if not is_instance_valid(_account_status):
		return
	if NetworkBridge.access_token.is_empty():
		_account_status.text = "اللعب الفردي متاح دون اتصال. سجّل دخولك لمزامنة مهام المدرسة."
		return
	var worlds: Array = GameManager.plan_entitlements.get("worlds", [])
	var plan := str(GameManager.plan_entitlements.get("plan", "FREE"))
	_account_status.text = "مرحبًا %s — خطة المدرسة %s، صلاحية %d عوالم (%s)" % [
		GameManager.student_display_name,
		plan,
		worlds.size(),
		"نشطة" if str(GameManager.plan_entitlements.get("status", "ACTIVE")) == "ACTIVE" else "موقوفة",
	]


func _show_cursor() -> void:
	UIState.hold("menu")


func _on_play_pressed() -> void:
	AudioManager.play_action("quest_start")
	GameManager.start_session()
	get_parent().get_parent().hide()
	UIState.release("menu")
	LoadingScreen.show_for(get_tree(), 3.0)


func _on_settings_pressed() -> void:
	EventBus.ui_sound_requested.emit("click")
	GameManager.cycle_graphics_preset()


func _update_settings_label(preset: String) -> void:
	if settings_button:
		settings_button.text = "🎨 الجودة: %s" % PRESET_LABELS.get(preset, preset)


func _on_exit_pressed() -> void:
	EventTracker.flush()
	get_tree().quit()


## World bar rendered from dlc_manifest.json; future worlds are dimmed with a badge and an Arabic notice.
func _build_world_bar(remote: Array) -> void:
	if is_instance_valid(_world_bar):
		_world_bar.queue_free()
	if is_instance_valid(_world_notice):
		_world_notice.queue_free()
	_world_bar = HBoxContainer.new()
	_world_bar.name = "WorldBar"
	_world_bar.alignment = BoxContainer.ALIGNMENT_CENTER
	_world_bar.add_theme_constant_override("separation", 8)
	menu_stack.add_child(_world_bar)
	_world_notice = Label.new()
	_world_notice.name = "WorldNotice"
	_world_notice.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_world_notice.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	menu_stack.add_child(_world_notice)
	for entry in WorldLoader.catalog(remote):
		var launchable := WorldLoader.is_launchable(entry)
		var button := Button.new()
		button.name = "World_%s" % str(entry.get("world_id", ""))
		button.toggle_mode = false
		button.custom_minimum_size = Vector2(120, 48)
		button.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		if launchable:
			button.text = str(entry.get("name_ar", ""))
			button.pressed.connect(_on_play_pressed)
		else:
			button.text = "%s\n[%s]" % [str(entry.get("name_ar", "")), WorldLoader.future_badge()]
			button.modulate = WorldLoader.FUTURE_MODULATE
			button.pressed.connect(func() -> void:
				AudioManager.play_action("error_gentle")
				_world_notice.text = WorldLoader.future_notice()
			)
		_world_bar.add_child(button)


func _refresh_worlds_online() -> void:
	if NetworkBridge.access_token.is_empty() and not NetworkBridge.is_online:
		return
	var response: Dictionary = await NetworkBridge.request_json(HTTPClient.METHOD_GET, "/api/v1/worlds")
	if bool(response.get("ok", false)) and response.get("body", {}) is Dictionary:
		var worlds: Variant = (response["body"] as Dictionary).get("worlds", [])
		if worlds is Array and is_inside_tree():
			_build_world_bar(worlds)
