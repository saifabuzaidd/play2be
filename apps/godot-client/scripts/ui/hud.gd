extends Control
class_name HUD
## Child-friendly, RTL "Pharaonic-STEM" HUD built entirely in code (no extra scene files).
##
## Layout
##   top     : status bar (connection, landmark badge, timer, 🔄 refresh)
##   right   : quest card (title, concept tag, animated checklist with counters, 💡 hint button)
##   center  : toasts, waypoint compass / edge indicator, [T] quick-travel prompt, crosshair
##   bottom  : context prompt + 7-slot hotbar window with counts
##   modal   : paginated typewriter dialog (signs / Socratic prompts / misconceptions),
##             victory overlay (skills animation + continue), fail overlay (retry), waiting card
##
## Public API kept for Player / VoxelManager / QuestManager:
##   group "hud", signal slot_changed, inventory, HOTBAR_SLOTS, SLOT_MAPPING, current_selected_index,
##   add_item, has_item, use_item, clear_inventory, get_item_count, show_sign_dialog,
##   display_story_popup, play_fade.
## The HUD only reacts to signals; per-frame work is limited to the waypoint indicator while visible.

signal slot_changed(index: int, item_id: String)

const FONT_PATH := "res://assets/fonts/cairo_variable.ttf"
const SAND := Color(0.98, 0.93, 0.80)
const GOLD := Color(0.96, 0.74, 0.25)
const NILE := Color(0.18, 0.55, 0.72)
const LAPIS := Color(0.10, 0.20, 0.42)
const PANEL_BG := Color(0.09, 0.12, 0.22, 0.86)
const SUCCESS := Color(0.45, 0.88, 0.45)
const WARNING := Color(1.0, 0.72, 0.30)
const DANGER := Color(1.0, 0.45, 0.40)
const HOTBAR_WINDOW := 7
const DIALOG_PAGE_CHARS := 210
const SKILL_LABELS := {"engineering": "هندسة", "logic": "منطق", "creativity": "إبداع", "mathematics": "رياضيات", "planning": "تخطيط"}
const SKILL_ICONS := {"engineering": "🛠️", "logic": "🧩", "creativity": "🎨", "mathematics": "📐", "planning": "🗺️"}
var inventory: Dictionary = {}

## Hotbar order and Arabic names come from the prefab_registry contract (voxels first, then props).
var SLOT_MAPPING: Array[String] = []
var HOTBAR_SLOTS: Array[String] = []
var current_selected_index: int = 0

var _font: Font
var _theme: Theme
var _layer: CanvasLayer
var _root: Control
var _quest_mgr: Node
var _camera_cache: Camera3D

# status bar
var _conn_label: Label
var _landmark_label: Label
var _timer_label: Label
# quest card
var _quest_card: PanelContainer
var _quest_title: Label
var _concept_tag: Label
var _checklist: VBoxContainer
var _checklist_rows: Array = []
var _hint_button: Button
var _quest_view: Dictionary = {}
# center
var _toast_box: VBoxContainer
var _indicator: Label
var _travel_prompt: Label
var _crosshair: Label
var _waypoint_pos: Vector3 = Vector3.ZERO
var _waypoint_visible: bool = false
var _last_indicator_text: String = ""
# bottom
var _context_label: Label
var _hotbar: HBoxContainer
var _hotbar_slots: Array = []
var _selected_name: Label
# dialog
var _dialog: PanelContainer
var _dialog_title: Label
var _dialog_text: Label
var _dialog_page_label: Label
var _dialog_next: Button
var _dialog_pages: PackedStringArray = []
var _dialog_page: int = 0
var _dialog_tween: Tween
# overlays
var _victory: Control
var _victory_title: Label
var _victory_message: Label
var _victory_stats: Label
var _victory_rewards: Label
var _skills_box: VBoxContainer
var _continue_button: Button
var _fail: Control
var _fail_reason: Label
var _waiting: PanelContainer
var _waiting_label: Label
var _fade: ColorRect
var _start_menu_canvas: CanvasItem = null
var _start_menu_panel: Control = null
var _class_join_overlay: Control
var _quest_story_hub: Control
var _tablet: PanelContainer
var _tablet_quality_button: Button


func _ready() -> void:
	add_to_group("hud")
	process_mode = Node.PROCESS_MODE_ALWAYS
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	# The scene's legacy InfoLabel / Crosshair labels are replaced by this HUD.
	for child in get_children():
		if child is CanvasItem:
			(child as CanvasItem).visible = false
	_load_slot_tables()
	_build_theme()
	_layer = CanvasLayer.new()
	_layer.layer = 10
	add_child(_layer)
	_root = Control.new()
	_root.name = "HUDRoot"
	_root.theme = _theme
	_root.layout_direction = Control.LAYOUT_DIRECTION_RTL
	_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_layer.add_child(_root)
	_root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)

	_build_status_bar()
	_build_quest_card()
	_build_center()
	_build_hotbar()
	_build_dialog()
	_build_victory()
	_build_fail()
	_build_waiting()
	_build_tablet()
	_build_school_overlays()
	_fade = ColorRect.new()
	_fade.color = Color(0, 0, 0, 0)
	_fade.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_fade)
	_fade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)

	EventBus.connection_state_changed.connect(_on_connection_state)
	EventBus.toast_requested.connect(show_toast)
	EventBus.quest_unavailable.connect(_on_quest_unavailable)
	EventBus.join_requested.connect(_open_class_join)
	EventBus.hub_requested.connect(_open_quest_hub)
	EventBus.quest_started.connect(func(_id: String) -> void: _waiting.visible = false)
	_on_connection_state(GameManager.connection_state)
	_connect_world.call_deferred()
	_refresh_hotbar()
	set_process(false)


func _connect_world() -> void:
	var vm := get_tree().get_first_node_in_group("voxel_manager")
	if vm and vm.has_signal("voxel_mined") and not vm.voxel_mined.is_connected(_on_voxel_mined):
		vm.voxel_mined.connect(_on_voxel_mined)
	_quest_mgr = get_tree().get_first_node_in_group("quest_manager")
	if _quest_mgr:
		_quest_mgr.quest_staged.connect(_on_quest_staged)
		_quest_mgr.objective_state_changed.connect(_on_objective_state)
		_quest_mgr.active_objective_changed.connect(_on_active_objective)
		_quest_mgr.timer_ticked.connect(_on_timer)
		_quest_mgr.context_prompt_changed.connect(_on_context_prompt)
		_quest_mgr.socratic_prompt.connect(func(t: String) -> void: _open_dialog("🤔 سؤال يخليك تفكّر", t))
		_quest_mgr.misconception_triggered.connect(func(t: String) -> void: _open_dialog("⚠️ لحظة تفكير", t))
		_quest_mgr.hint_unlocked.connect(func(t: String) -> void: show_toast("💡 " + t, "hint"))
		_quest_mgr.feedback_toast.connect(show_toast)
		_quest_mgr.sign_read.connect(show_sign_dialog)
		_quest_mgr.target_waypoint_updated.connect(_on_waypoint)
		_quest_mgr.quest_completed_detail.connect(_on_victory)
		_quest_mgr.quest_failed.connect(_on_failed)
		if _quest_mgr.has_method("get_quest_view") and not _quest_mgr.current_quest.is_empty():
			_on_quest_staged(_quest_mgr.get_quest_view())
	var scene := get_tree().current_scene
	if scene:
		_start_menu_canvas = scene.find_child("FullScreenControl", true, false) as CanvasItem
		_start_menu_panel = scene.find_child("StartMenu", true, false) as Control


# ==============================================================================================
# Theme / widget helpers
# ==============================================================================================

func _load_slot_tables() -> void:
	SLOT_MAPPING.clear()
	HOTBAR_SLOTS.clear()
	SLOT_MAPPING.append_array(ItemRegistry.voxel_ids())
	SLOT_MAPPING.append_array(ItemRegistry.prop_ids())
	for id in SLOT_MAPPING:
		HOTBAR_SLOTS.append(ItemRegistry.display_name(id))


## Objective icon supplied by the manifest-loaded handler for that type.
func _type_icon(type_name: String) -> String:
	var icon := ObjectiveHandlerRegistry.icon_for(type_name)
	return icon if icon != "" else "🎯"


func _build_theme() -> void:
	_theme = Theme.new()
	if ResourceLoader.exists(FONT_PATH):
		_font = load(FONT_PATH)
		_theme.default_font = _font
	_theme.default_font_size = 18
	_theme.set_color("font_color", "Label", SAND)
	_theme.set_color("font_outline_color", "Label", Color(0, 0, 0, 0.85))
	_theme.set_constant("outline_size", "Label", 4)
	_theme.set_stylebox("panel", "PanelContainer", _panel_style(PANEL_BG, GOLD))
	var btn_normal := _panel_style(Color(0.16, 0.36, 0.55, 0.95), GOLD, 2, 12)
	var btn_hover := _panel_style(Color(0.22, 0.47, 0.70, 0.98), Color(1, 0.86, 0.45), 2, 12)
	var btn_pressed := _panel_style(Color(0.12, 0.28, 0.44, 1.0), GOLD, 2, 12)
	_theme.set_stylebox("normal", "Button", btn_normal)
	_theme.set_stylebox("hover", "Button", btn_hover)
	_theme.set_stylebox("pressed", "Button", btn_pressed)
	_theme.set_stylebox("focus", "Button", StyleBoxEmpty.new())
	_theme.set_color("font_color", "Button", SAND)
	_theme.set_color("font_hover_color", "Button", Color.WHITE)
	_theme.set_font_size("font_size", "Button", 18)


func _panel_style(bg: Color, border: Color, border_width: int = 2, radius: int = 14) -> StyleBoxFlat:
	var s := StyleBoxFlat.new()
	s.bg_color = bg
	s.border_color = border
	s.set_border_width_all(border_width)
	s.set_corner_radius_all(radius)
	s.set_content_margin_all(10)
	s.shadow_color = Color(0, 0, 0, 0.35)
	s.shadow_size = 4
	return s


func _label(text: String, size: int = 18, color: Color = SAND, wrap: bool = false) -> Label:
	var l := Label.new()
	l.text = text
	l.add_theme_font_size_override("font_size", size)
	l.add_theme_color_override("font_color", color)
	l.mouse_filter = Control.MOUSE_FILTER_IGNORE
	if wrap:
		l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	return l


func _pill(bg: Color) -> PanelContainer:
	var p := PanelContainer.new()
	var s := _panel_style(bg, Color(1, 1, 1, 0.15), 1, 18)
	s.set_content_margin_all(6)
	s.content_margin_left = 14
	s.content_margin_right = 14
	p.add_theme_stylebox_override("panel", s)
	p.mouse_filter = Control.MOUSE_FILTER_IGNORE
	return p


# ==============================================================================================
# Build: status bar / quest card / center / hotbar
# ==============================================================================================

func _build_status_bar() -> void:
	var bar := HBoxContainer.new()
	bar.add_theme_constant_override("separation", 10)
	bar.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(bar)
	bar.set_anchors_and_offsets_preset(Control.PRESET_CENTER_TOP)
	bar.anchor_left = 0.0
	bar.anchor_right = 1.0
	bar.offset_left = 16
	bar.offset_right = -16
	bar.offset_top = 12
	bar.alignment = BoxContainer.ALIGNMENT_BEGIN

	var conn := _pill(Color(0.08, 0.10, 0.18, 0.85))
	_conn_label = _label("🟡 أوفلاين", 17)
	conn.add_child(_conn_label)
	bar.add_child(conn)

	var lm := _pill(Color(0.33, 0.22, 0.08, 0.88))
	_landmark_label = _label("📍 —", 17, Color(1, 0.9, 0.65))
	lm.add_child(_landmark_label)
	bar.add_child(lm)

	var tm := _pill(Color(0.08, 0.10, 0.18, 0.85))
	_timer_label = _label("⏱️ 00:00", 17)
	tm.add_child(_timer_label)
	bar.add_child(tm)

	var spacer := Control.new()
	spacer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	spacer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	bar.add_child(spacer)


func _build_school_overlays() -> void:
	var join_script: Script = load("res://scripts/ui/class_join_overlay.gd")
	_class_join_overlay = join_script.new() as Control
	_class_join_overlay.name = "ClassJoinOverlay"
	_root.add_child(_class_join_overlay)
	var hub_script: Script = load("res://scripts/ui/quest_story_hub.gd")
	_quest_story_hub = hub_script.new() as Control
	_quest_story_hub.name = "QuestStoryHub"
	_root.add_child(_quest_story_hub)


func _open_class_join() -> void:
	if is_instance_valid(_class_join_overlay):
		_class_join_overlay.open()


func _open_quest_hub(tab: String) -> void:
	if is_instance_valid(_quest_story_hub):
		_quest_story_hub.open(tab)


func _build_tablet() -> void:
	_tablet = PanelContainer.new()
	_tablet.name = "EscapeTablet"
	_tablet.process_mode = Node.PROCESS_MODE_ALWAYS
	_tablet.mouse_filter = Control.MOUSE_FILTER_STOP
	_tablet.visible = false
	_tablet.anchor_left = 0.5
	_tablet.anchor_right = 0.5
	_tablet.anchor_top = 0.5
	_tablet.anchor_bottom = 0.5
	_tablet.offset_left = -250
	_tablet.offset_right = 250
	_tablet.offset_top = -230
	_tablet.offset_bottom = 230
	var box := VBoxContainer.new()
	box.add_theme_constant_override("separation", 10)
	_tablet.add_child(box)
	box.add_child(_label("📟 جهاز اللاعب", 25, GOLD))
	var resume := Button.new()
	resume.text = "▶ متابعة اللعب"
	resume.pressed.connect(_close_tablet)
	box.add_child(resume)
	var story := Button.new()
	story.text = "📚 الرحلات والقصص"
	story.pressed.connect(func() -> void:
		_close_tablet()
		EventBus.hub_requested.emit("story")
	)
	box.add_child(story)
	_tablet_quality_button = Button.new()
	_tablet_quality_button.text = "🎨 الجودة: %s" % GameManager.graphics_preset.to_upper()
	_tablet_quality_button.pressed.connect(func() -> void:
		var selected := GameManager.cycle_graphics_preset()
		_tablet_quality_button.text = "🎨 الجودة: %s" % selected.to_upper()
	)
	box.add_child(_tablet_quality_button)
	var audio_button := Button.new()
	audio_button.text = "🎵 تخصيص الأصوات (فتح مجلد الأصوات)"
	audio_button.pressed.connect(func() -> void:
		AudioManager.play_action("ui_click")
		var opened := AudioManager.open_custom_audio_folder()
		EventBus.toast_requested.emit("تم فتح مجلد الأصوات. ضع ملفات ogg أو wav أو mp3 بأسماء الأحداث ثم أعد تشغيل اللعبة" if opened else "تعذر فتح مجلد الأصوات", "info" if opened else "warning")
	)
	box.add_child(audio_button)
	var logout := Button.new()
	logout.text = "🔓 إنهاء الجلسة المدرسية"
	logout.pressed.connect(func() -> void:
		GameManager.clear_student_session()
		EventBus.student_changed.emit({"student_uuid": GameManager.student_uuid, "classroom_id": GameManager.student_classroom_id})
		EventBus.toast_requested.emit("انتهت الجلسة المدرسية؛ يمكن متابعة اللعب أوفلاين", "info")
	)
	box.add_child(logout)
	var main_menu := Button.new()
	main_menu.text = "⌂ العودة إلى القائمة الرئيسية"
	main_menu.pressed.connect(_return_to_main_menu)
	box.add_child(main_menu)
	_root.add_child(_tablet)


func _open_tablet() -> void:
	if _tablet.visible or (_start_menu_panel and _start_menu_panel.is_visible_in_tree()):
		return
	_tablet.visible = true
	GameManager.set_menu_paused(true)
	UIState.hold("tablet")
	EventBus.ui_sound_requested.emit("open")


func _close_tablet() -> void:
	if not _tablet.visible:
		return
	_tablet.visible = false
	GameManager.set_menu_paused(false)
	UIState.release("tablet")
	EventBus.ui_sound_requested.emit("close")


func _return_to_main_menu() -> void:
	_tablet.visible = false
	GameManager.set_menu_paused(false)
	UIState.release("tablet")
	UIState.hold("menu")
	if is_instance_valid(_start_menu_canvas):
		var menu_layer := _start_menu_canvas.get_parent() as CanvasLayer
		if menu_layer:
			menu_layer.show()
	EventBus.ui_sound_requested.emit("open")


func _build_quest_card() -> void:
	_quest_card = PanelContainer.new()
	_quest_card.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_quest_card)
	# RTL: the card sits on the right (reading start).
	_quest_card.anchor_left = 1.0
	_quest_card.anchor_right = 1.0
	_quest_card.offset_left = -256
	_quest_card.offset_right = -12
	_quest_card.offset_top = 52
	_quest_card.custom_minimum_size = Vector2(260, 0)
	var v := VBoxContainer.new()
	v.add_theme_constant_override("separation", 3)
	v.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_quest_card.add_child(v)
	_quest_title = _label("📜 جاري تحميل المهمة...", 17, GOLD, true)
	v.add_child(_quest_title)
	var tag := _pill(Color(0.12, 0.42, 0.50, 0.9))
	_concept_tag = _label("", 12, Color(0.85, 1, 1), true)
	tag.add_child(_concept_tag)
	v.add_child(tag)
	_checklist = VBoxContainer.new()
	_checklist.add_theme_constant_override("separation", 2)
	_checklist.mouse_filter = Control.MOUSE_FILTER_IGNORE
	v.add_child(_checklist)
	_hint_button = Button.new()
	_hint_button.text = "💡 [H]"
	_hint_button.flat = true
	_hint_button.pressed.connect(_on_hint_pressed)
	v.add_child(_hint_button)
	_quest_card.visible = false


func _build_center() -> void:
	_toast_box = VBoxContainer.new()
	_toast_box.add_theme_constant_override("separation", 6)
	_toast_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_toast_box)
	_toast_box.anchor_left = 0.5
	_toast_box.anchor_right = 0.5
	_toast_box.offset_left = -300
	_toast_box.offset_right = 300
	_toast_box.offset_top = 70
	_toast_box.alignment = BoxContainer.ALIGNMENT_BEGIN

	_crosshair = _label("+", 26, Color(1, 1, 1, 0.9))
	_crosshair.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_crosshair.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_root.add_child(_crosshair)
	_crosshair.set_anchors_and_offsets_preset(Control.PRESET_CENTER)
	_crosshair.offset_left = -20
	_crosshair.offset_right = 20
	_crosshair.offset_top = -20
	_crosshair.offset_bottom = 20

	_indicator = _label("", 17, Color(1, 0.95, 0.7))
	_indicator.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_indicator.add_theme_stylebox_override("normal", _panel_style(Color(0.1, 0.1, 0.15, 0.75), GOLD, 1, 12))
	_indicator.visible = false
	_root.add_child(_indicator)

	_travel_prompt = _label("[T] الانتقال للمنطقة", 17, Color(0.8, 0.95, 1))
	_travel_prompt.add_theme_stylebox_override("normal", _panel_style(Color(0.08, 0.25, 0.38, 0.85), NILE, 1, 12))
	_travel_prompt.visible = false
	_root.add_child(_travel_prompt)
	_travel_prompt.anchor_left = 0.5
	_travel_prompt.anchor_right = 0.5
	_travel_prompt.anchor_top = 1.0
	_travel_prompt.anchor_bottom = 1.0
	_travel_prompt.offset_left = -120
	_travel_prompt.offset_right = 120
	_travel_prompt.offset_top = -190
	_travel_prompt.offset_bottom = -158
	_travel_prompt.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER


func _build_hotbar() -> void:
	var v := VBoxContainer.new()
	v.mouse_filter = Control.MOUSE_FILTER_IGNORE
	v.alignment = BoxContainer.ALIGNMENT_END
	v.add_theme_constant_override("separation", 6)
	_root.add_child(v)
	v.anchor_left = 0.5
	v.anchor_right = 0.5
	v.anchor_top = 1.0
	v.anchor_bottom = 1.0
	v.offset_left = -160
	v.offset_right = 160
	v.offset_top = -80
	v.offset_bottom = -10
	_context_label = _label("", 20, Color(1, 0.95, 0.6))
	_context_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_context_label.add_theme_stylebox_override("normal", _panel_style(Color(0.25, 0.16, 0.05, 0.85), GOLD, 2, 12))
	_context_label.visible = false
	_context_label.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
	v.add_child(_context_label)
	_selected_name = _label("", 16, SAND)
	_selected_name.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(_selected_name)
	_hotbar = HBoxContainer.new()
	_hotbar.alignment = BoxContainer.ALIGNMENT_CENTER
	_hotbar.add_theme_constant_override("separation", 4)
	_hotbar.mouse_filter = Control.MOUSE_FILTER_IGNORE
	v.add_child(_hotbar)
	for i in HOTBAR_WINDOW:
		var slot := PanelContainer.new()
		slot.custom_minimum_size = Vector2(40, 36)
		slot.mouse_filter = Control.MOUSE_FILTER_IGNORE
		var sv := VBoxContainer.new()
		sv.alignment = BoxContainer.ALIGNMENT_CENTER
		sv.mouse_filter = Control.MOUSE_FILTER_IGNORE
		var name_l := _label("", 13, SAND)
		name_l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		name_l.clip_text = true
		var count_l := _label("", 18, GOLD)
		count_l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		sv.add_child(name_l)
		sv.add_child(count_l)
		slot.add_child(sv)
		_hotbar.add_child(slot)
		_hotbar_slots.append({"panel": slot, "name": name_l, "count": count_l})


# ==============================================================================================
# Build: dialog / overlays
# ==============================================================================================

func _build_dialog() -> void:
	_dialog = PanelContainer.new()
	_dialog.add_theme_stylebox_override("panel", _panel_style(Color(0.20, 0.13, 0.06, 0.96), GOLD, 3, 18))
	_dialog.mouse_filter = Control.MOUSE_FILTER_STOP
	_root.add_child(_dialog)
	_dialog.anchor_left = 0.5
	_dialog.anchor_right = 0.5
	_dialog.anchor_top = 1.0
	_dialog.anchor_bottom = 1.0
	_dialog.offset_left = -360
	_dialog.offset_right = 360
	_dialog.offset_top = -400
	_dialog.offset_bottom = -170
	var v := VBoxContainer.new()
	v.add_theme_constant_override("separation", 8)
	_dialog.add_child(v)
	_dialog_title = _label("📜 اللافتة", 22, GOLD)
	v.add_child(_dialog_title)
	_dialog_text = _label("", 19, SAND, true)
	_dialog_text.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_dialog_text.custom_minimum_size = Vector2(0, 110)
	v.add_child(_dialog_text)
	var row := HBoxContainer.new()
	v.add_child(row)
	_dialog_page_label = _label("", 14, Color(0.9, 0.85, 0.7))
	_dialog_page_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	row.add_child(_dialog_page_label)
	_dialog_next = Button.new()
	_dialog_next.text = "التالي ◀"
	_dialog_next.pressed.connect(_dialog_advance)
	row.add_child(_dialog_next)
	_dialog.visible = false


func _make_overlay() -> Control:
	var overlay := ColorRect.new()
	overlay.color = Color(0.02, 0.03, 0.08, 0.72)
	overlay.mouse_filter = Control.MOUSE_FILTER_STOP
	_root.add_child(overlay)
	overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	overlay.visible = false
	return overlay


func _centered_panel(parent: Control, width: float) -> VBoxContainer:
	var center := CenterContainer.new()
	parent.add_child(center)
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	var panel := PanelContainer.new()
	panel.add_theme_stylebox_override("panel", _panel_style(Color(0.10, 0.14, 0.28, 0.97), GOLD, 3, 22))
	panel.custom_minimum_size = Vector2(width, 0)
	center.add_child(panel)
	var v := VBoxContainer.new()
	v.add_theme_constant_override("separation", 10)
	panel.add_child(v)
	return v


func _build_victory() -> void:
	_victory = _make_overlay()
	var v := _centered_panel(_victory, 560)
	_victory_title = _label("🏆 برافو عليك!", 34, GOLD)
	_victory_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(_victory_title)
	_victory_message = _label("", 19, SAND, true)
	_victory_message.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(_victory_message)
	_victory_stats = _label("", 15, Color(0.8, 0.88, 1.0))
	_victory_stats.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(_victory_stats)
	_skills_box = VBoxContainer.new()
	_skills_box.add_theme_constant_override("separation", 4)
	v.add_child(_skills_box)
	_victory_rewards = _label("", 16, Color(1, 0.92, 0.6), true)
	_victory_rewards.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(_victory_rewards)
	_continue_button = Button.new()
	_continue_button.text = "▶ المهمة الجاية"
	_continue_button.add_theme_font_size_override("font_size", 22)
	_continue_button.pressed.connect(_on_continue_pressed)
	v.add_child(_continue_button)


func _build_fail() -> void:
	_fail = _make_overlay()
	var v := _centered_panel(_fail, 480)
	var title := _label("💪 ولا يهمك، جرّب تاني!", 28, WARNING)
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(title)
	_fail_reason = _label("", 18, SAND, true)
	_fail_reason.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(_fail_reason)
	var retry := Button.new()
	retry.text = "🔁 حاول تاني"
	retry.pressed.connect(_on_retry_pressed)
	v.add_child(retry)


func _build_waiting() -> void:
	_waiting = PanelContainer.new()
	_root.add_child(_waiting)
	_waiting.anchor_left = 0.5
	_waiting.anchor_right = 0.5
	_waiting.offset_left = -260
	_waiting.offset_right = 260
	_waiting.offset_top = 140
	var v := VBoxContainer.new()
	_waiting.add_child(v)
	_waiting_label = _label("", 18, SAND, true)
	_waiting_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	v.add_child(_waiting_label)
	var btn := Button.new()
	btn.text = "🔄 تحديث المهمة"
	btn.pressed.connect(_on_refresh_pressed)
	v.add_child(btn)
	_waiting.visible = false


# ==============================================================================================
# Inventory API
# ==============================================================================================

func _normalize_item_id(raw_id: String) -> String:
	return ItemRegistry.resolve_id(raw_id)


func add_item(item_id: String, amount: int = 1) -> void:
	var clean_id := _normalize_item_id(item_id)
	if clean_id == "" or amount <= 0:
		return
	inventory[clean_id] = int(inventory.get(clean_id, 0)) + amount
	_refresh_hotbar()


func has_item(item_id: String, amount: int = 1) -> bool:
	return get_item_count(item_id) >= amount


func get_item_count(item_id: String) -> int:
	return int(inventory.get(_normalize_item_id(item_id), 0))


func use_item(item_id: String, amount: int = 1) -> bool:
	var clean_id := _normalize_item_id(item_id)
	if clean_id == "" or not has_item(clean_id, amount):
		return false
	inventory[clean_id] = int(inventory[clean_id]) - amount
	_refresh_hotbar()
	return true


func clear_inventory() -> void:
	inventory.clear()
	_refresh_hotbar()


func _on_voxel_mined(voxel_id: String, item_drop_id: String, _grid_pos: Vector3i) -> void:
	add_item(item_drop_id if item_drop_id != "" else voxel_id, 1)


# ==============================================================================================
# Hotbar
# ==============================================================================================

func _unhandled_input(event: InputEvent) -> void:
	if _dialog.visible:
		if event.is_action_pressed("ui_accept") or event.is_action_pressed("interact"):
			_dialog_advance()
			get_viewport().set_input_as_handled()
		elif event.is_action_pressed("ui_cancel"):
			_close_dialog()
			get_viewport().set_input_as_handled()
		return
	if event.is_action_pressed("ui_cancel"):
		if _tablet.visible:
			_close_tablet()
		elif UIState.is_playing():
			_open_tablet()
		get_viewport().set_input_as_handled()
		return
	if event is InputEventKey and event.pressed and not event.echo and event.keycode == KEY_F5:
		_on_refresh_pressed()
		return
	if not UIState.is_playing():
		return
	if event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_WHEEL_UP:
			_set_selected_slot((current_selected_index - 1 + SLOT_MAPPING.size()) % SLOT_MAPPING.size())
		elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			_set_selected_slot((current_selected_index + 1) % SLOT_MAPPING.size())
	elif event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_E:
			_set_selected_slot(_next_owned_slot(1))
		elif event.keycode == KEY_Q:
			_set_selected_slot(_next_owned_slot(-1))


## E/Q jump between owned items (falls back to the neighbour slot when the bag is empty).
func _next_owned_slot(direction: int) -> int:
	var n := SLOT_MAPPING.size()
	for step in range(1, n + 1):
		var idx := (current_selected_index + direction * step + n * 2) % n
		if int(inventory.get(SLOT_MAPPING[idx], 0)) > 0:
			return idx
	return (current_selected_index + direction + n) % n


func _set_selected_slot(index: int) -> void:
	if index == current_selected_index:
		return
	current_selected_index = index
	slot_changed.emit(current_selected_index, SLOT_MAPPING[current_selected_index])
	EventBus.ui_sound_requested.emit("click")
	_refresh_hotbar()


func _refresh_hotbar() -> void:
	if _hotbar_slots.is_empty():
		return
	var n := SLOT_MAPPING.size()
	var half := HOTBAR_WINDOW / 2
	for i in HOTBAR_WINDOW:
		var idx := (current_selected_index - half + i + n) % n
		var id: String = SLOT_MAPPING[idx]
		var count := int(inventory.get(id, 0))
		var slot: Dictionary = _hotbar_slots[i]
		slot["name"].text = HOTBAR_SLOTS[idx]
		slot["count"].text = "×%d" % count
		var selected := idx == current_selected_index
		var bg := Color(0.30, 0.22, 0.06, 0.95) if selected else Color(0.08, 0.10, 0.18, 0.8)
		var border := GOLD if selected else Color(1, 1, 1, 0.12)
		(slot["panel"] as PanelContainer).add_theme_stylebox_override("panel", _panel_style(bg, border, 3 if selected else 1, 10))
		(slot["panel"] as PanelContainer).modulate = Color(1, 1, 1, 1.0 if count > 0 or selected else 0.55)
	var cur_id: String = SLOT_MAPPING[current_selected_index]
	_selected_name.text = "🎒 %s  ×%d   [Q/E]" % [HOTBAR_SLOTS[current_selected_index], int(inventory.get(cur_id, 0))]


# ==============================================================================================
# Quest card
# ==============================================================================================

func _on_quest_staged(view: Dictionary) -> void:
	_quest_view = view
	_victory.visible = false
	_fail.visible = false
	_waiting.visible = false
	_quest_card.visible = true
	_quest_title.text = "📜 " + str(view.get("title", ""))
	var concept := str(view.get("core_concept", ""))
	_concept_tag.text = "🔬 " + (concept if concept.length() <= 90 else concept.substr(0, 88) + "…")
	_concept_tag.get_parent().visible = concept != ""
	_landmark_label.text = "📍 " + str(view.get("landmark_name", ""))
	_timer_label.text = "⏱️ 00:00"
	for row in _checklist_rows:
		row["root"].queue_free()
	_checklist_rows.clear()
	var objs: Array = view.get("objectives", [])
	for i in objs.size():
		var o: Dictionary = objs[i]
		var row := HBoxContainer.new()
		row.mouse_filter = Control.MOUSE_FILTER_IGNORE
		row.add_theme_constant_override("separation", 8)
		var icon := _label("⬜", 13)
		var title := _label("%s %s" % [_type_icon(str(o.get("type", ""))), str(o.get("title", ""))], 13, SAND, true)
		title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var counter := _label("0/%d" % int(o.get("required", 1)), 13, GOLD)
		row.add_child(icon)
		row.add_child(title)
		row.add_child(counter)
		_checklist.add_child(row)
		_checklist_rows.append({"root": row, "icon": icon, "title": title, "counter": counter, "done": false})
		_apply_row_state(i, int(o.get("current", 0)), int(o.get("required", 1)), bool(o.get("done", false)), false)
	_on_active_objective(int(view.get("active_index", 0)))
	_quest_card.modulate.a = 0.0
	create_tween().tween_property(_quest_card, "modulate:a", 1.0, 0.4)
	show_toast("🗺️ مهمة جديدة: " + str(view.get("title", "")), "info")


func _on_objective_state(index: int, current: int, required: int, done: bool) -> void:
	_apply_row_state(index, current, required, done, true)


func _apply_row_state(index: int, current: int, required: int, done: bool, animate: bool) -> void:
	if index < 0 or index >= _checklist_rows.size():
		return
	var row: Dictionary = _checklist_rows[index]
	row["counter"].text = "%d/%d" % [current, required]
	var was_done: bool = row["done"]
	row["done"] = done
	if done:
		row["icon"].text = "✅"
		row["title"].add_theme_color_override("font_color", SUCCESS)
		row["counter"].add_theme_color_override("font_color", SUCCESS)
	if animate:
		var target: Control = row["root"]
		target.pivot_offset = target.size * 0.5
		var tw := create_tween()
		tw.tween_property(target, "scale", Vector2(1.06, 1.06), 0.12)
		tw.tween_property(target, "scale", Vector2.ONE, 0.18)
		if done and not was_done:
			tw.parallel().tween_property(target, "modulate", Color(1.3, 1.3, 1.0), 0.15)
			tw.tween_property(target, "modulate", Color.WHITE, 0.3)


func _on_active_objective(index: int) -> void:
	for i in _checklist_rows.size():
		var row: Dictionary = _checklist_rows[i]
		if row["done"]:
			continue
		row["icon"].text = "🔸" if i == index else "⬜"
		row["title"].add_theme_color_override("font_color", Color.WHITE if i == index else Color(SAND, 0.6))


func _on_timer(elapsed: int, limit: int) -> void:
	var text := "⏱️ %02d:%02d" % [elapsed / 60, elapsed % 60]
	if limit > 0:
		var remaining := maxi(0, limit - elapsed)
		text += "  (باقي %02d:%02d)" % [remaining / 60, remaining % 60]
		_timer_label.add_theme_color_override("font_color", DANGER if remaining <= 60 else SAND)
	_timer_label.text = text


func _on_hint_pressed() -> void:
	EventBus.ui_sound_requested.emit("click")
	if _quest_mgr and _quest_mgr.has_method("request_hint"):
		_quest_mgr.request_hint()


func _on_refresh_pressed() -> void:
	EventBus.ui_sound_requested.emit("click")
	show_toast("🔄 بنسأل المعلم عن مهمة جديدة...", "info")
	GameManager.request_refresh()


func _on_connection_state(state: String) -> void:
	match state:
		"online":
			_conn_label.text = "🟢 متصل بالمعلم"
			_conn_label.add_theme_color_override("font_color", SUCCESS)
		"syncing":
			_conn_label.text = "🔄 بنزامن..."
			_conn_label.add_theme_color_override("font_color", Color(0.7, 0.9, 1))
		_:
			_conn_label.text = "🟡 أوفلاين"
			_conn_label.add_theme_color_override("font_color", WARNING)


func _on_quest_unavailable(reason: String) -> void:
	if _quest_mgr and _quest_mgr.get("is_running"):
		show_toast(reason, "info")
		return
	_waiting_label.text = reason
	_waiting.visible = true


func _on_context_prompt(text: String) -> void:
	_context_label.text = text
	_context_label.visible = text != ""


# ==============================================================================================
# Toasts
# ==============================================================================================

func show_toast(text: String, kind: String = "info") -> void:
	if text.strip_edges() == "":
		return
	var colors := {"info": NILE, "success": SUCCESS, "warning": WARNING, "hint": GOLD, "error": DANGER}
	var accent: Color = colors.get(kind, NILE)
	var panel := PanelContainer.new()
	panel.add_theme_stylebox_override("panel", _panel_style(Color(0.07, 0.09, 0.16, 0.92), accent, 2, 14))
	panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var l := _label(text, 17, SAND, true)
	l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	panel.add_child(l)
	_toast_box.add_child(panel)
	while _toast_box.get_child_count() > 3:
		var old := _toast_box.get_child(0)
		_toast_box.remove_child(old)
		old.queue_free()
	var duration := clampf(2.5 + text.length() * 0.045, 3.0, 9.0)
	panel.modulate.a = 0.0
	var tw := panel.create_tween()
	tw.tween_property(panel, "modulate:a", 1.0, 0.2)
	tw.tween_interval(duration)
	tw.tween_property(panel, "modulate:a", 0.0, 0.5)
	tw.tween_callback(panel.queue_free)


# ==============================================================================================
# Dialog (paginated typewriter)
# ==============================================================================================

func show_sign_dialog(story_text: String, hint_text: String = "") -> void:
	var text := story_text
	if hint_text.strip_edges() != "":
		text += "\n\n💡 " + hint_text
	_open_dialog("📜 اللافتة الأثرية", text)


func display_story_popup(story_text: String, hint_text: String = "") -> void:
	show_sign_dialog(story_text, hint_text)


func _open_dialog(title: String, text: String) -> void:
	_dialog_title.text = title
	_dialog_pages = _paginate(text)
	_dialog_page = 0
	_dialog.visible = true
	_dialog.modulate.a = 0.0
	create_tween().tween_property(_dialog, "modulate:a", 1.0, 0.2)
	UIState.hold("dialog")
	_show_dialog_page()


func _paginate(text: String) -> PackedStringArray:
	var pages := PackedStringArray()
	var current := ""
	for paragraph in text.split("\n", false):
		var sentences := paragraph.replace("؟", "؟|").replace(". ", ".|").replace("! ", "!|").split("|", false)
		for s in sentences:
			if current.length() + s.length() > DIALOG_PAGE_CHARS and current != "":
				pages.append(current.strip_edges())
				current = ""
			current += s + " "
		current += "\n"
	if current.strip_edges() != "":
		pages.append(current.strip_edges())
	if pages.is_empty():
		pages.append(text)
	return pages


func _show_dialog_page() -> void:
	_dialog_text.text = _dialog_pages[_dialog_page]
	_dialog_text.visible_ratio = 0.0
	if _dialog_tween and _dialog_tween.is_valid():
		_dialog_tween.kill()
	_dialog_tween = create_tween()
	_dialog_tween.tween_property(_dialog_text, "visible_ratio", 1.0, clampf(_dialog_text.text.length() * 0.018, 0.4, 3.0))
	var last := _dialog_page >= _dialog_pages.size() - 1
	_dialog_next.text = "تمام ✓" if last else "التالي ◀"
	_dialog_page_label.text = "صفحة %d من %d   [Enter]" % [_dialog_page + 1, _dialog_pages.size()]


func _dialog_advance() -> void:
	# First press completes the typewriter, second press turns the page.
	if _dialog_text.visible_ratio < 1.0:
		if _dialog_tween and _dialog_tween.is_valid():
			_dialog_tween.kill()
		_dialog_text.visible_ratio = 1.0
		return
	EventBus.ui_sound_requested.emit("click")
	if _dialog_page < _dialog_pages.size() - 1:
		_dialog_page += 1
		_show_dialog_page()
	else:
		_close_dialog()


func _close_dialog() -> void:
	_dialog.visible = false
	UIState.release("dialog")


func is_dialog_open() -> bool:
	return _dialog.visible


# ==============================================================================================
# Waypoint compass / edge indicator
# ==============================================================================================

func _on_waypoint(pos: Vector3, show: bool) -> void:
	_waypoint_pos = pos
	_waypoint_visible = show
	_indicator.visible = show
	if not show:
		_travel_prompt.visible = false
	set_process(show)


func _process(_delta: float) -> void:
	if not _waypoint_visible:
		return
	if not is_instance_valid(_camera_cache) or not _camera_cache.current:
		_camera_cache = get_viewport().get_camera_3d()
	if _camera_cache == null:
		return
	var cam_pos := _camera_cache.global_position
	var distance := Vector2(_waypoint_pos.x - cam_pos.x, _waypoint_pos.z - cam_pos.z).length()
	var vp := get_viewport().get_visible_rect().size
	var target := _waypoint_pos + Vector3(0, 3.2, 0)
	var behind := _camera_cache.is_position_behind(target)
	var screen := _camera_cache.unproject_position(target)
	var margin := 60.0
	var on_screen := not behind and screen.x > margin and screen.x < vp.x - margin and screen.y > margin and screen.y < vp.y - margin
	var arrow := ""
	if not on_screen:
		var center := vp * 0.5
		var dir := (screen - center)
		if behind:
			dir = -dir
		if dir.length() < 1.0:
			dir = Vector2(0, -1)
		dir = dir.normalized()
		var bound := (vp * 0.5) - Vector2(margin + 90, margin + 30)
		var k := minf(bound.x / maxf(absf(dir.x), 0.001), bound.y / maxf(absf(dir.y), 0.001))
		screen = center + dir * k
		var angle := rad_to_deg(dir.angle())
		if angle > -45.0 and angle <= 45.0: arrow = "▶ "
		elif angle > 45.0 and angle <= 135.0: arrow = "▼ "
		elif angle > -135.0 and angle <= -45.0: arrow = "▲ "
		else: arrow = "◀ "
	var text := "%s📍 المنطقة المستهدفة: %dم" % [arrow, roundi(distance)]
	if text != _last_indicator_text:
		_last_indicator_text = text
		_indicator.text = text
		_indicator.reset_size()
	_indicator.position = screen - _indicator.size * 0.5
	var far := distance > 25.0
	if _travel_prompt.visible != far:
		_travel_prompt.visible = far


# ==============================================================================================
# Victory / fail
# ==============================================================================================

func _on_victory(summary: Dictionary) -> void:
	_quest_card.visible = true
	_victory.visible = true
	_victory.modulate.a = 0.0
	create_tween().tween_property(_victory, "modulate:a", 1.0, 0.35)
	UIState.hold("victory")
	_victory_title.text = "🏆 " + str(summary.get("title", "برافو عليك!"))
	_victory_message.text = str(summary.get("success_message", ""))
	var secs := int(summary.get("time_sec", 0))
	_victory_stats.text = "⏱️ %02d:%02d   💡 تلميحات: %d   🎯 محاولات للتفكير: %d" % [secs / 60, secs % 60, int(summary.get("hints_used", 0)), int(summary.get("errors", 0))]
	var rewards: Array = summary.get("rewards", [])
	var parts: Array = []
	for r in rewards:
		parts.append("%s ×%d" % [r.get("name", ""), int(r.get("amount", 0))])
	_victory_rewards.text = ("🎁 الجوايز: " + "، ".join(parts)) if not parts.is_empty() else ""
	for child in _skills_box.get_children():
		child.queue_free()
	var skills: Dictionary = summary.get("skills", {})
	if skills.is_empty():
		_skills_box.add_child(_label("✨ المهارات اتسجلت قبل كده — برافو على المراجعة!", 16, Color(0.8, 0.9, 1)))
	var delay := 0.3
	for key in SKILL_LABELS:
		var gain := int(skills.get(key, 0))
		if gain <= 0:
			continue
		var row := HBoxContainer.new()
		row.add_theme_constant_override("separation", 10)
		var name_l := _label("%s +%s" % [SKILL_ICONS[key], SKILL_LABELS[key]], 18, SAND)
		name_l.custom_minimum_size = Vector2(150, 0)
		var bar := ProgressBar.new()
		bar.max_value = 15
		bar.value = 0
		bar.show_percentage = false
		bar.custom_minimum_size = Vector2(260, 18)
		bar.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		bar.add_theme_stylebox_override("background", _panel_style(Color(0, 0, 0, 0.4), Color(1, 1, 1, 0.1), 1, 8))
		bar.add_theme_stylebox_override("fill", _panel_style(GOLD, GOLD, 0, 8))
		var value_l := _label("+0", 18, GOLD)
		row.add_child(name_l)
		row.add_child(bar)
		row.add_child(value_l)
		_skills_box.add_child(row)
		var tw := create_tween()
		tw.tween_interval(delay)
		tw.tween_method(_set_skill_bar.bind(bar, value_l), 0.0, float(gain), 0.8).set_trans(Tween.TRANS_CUBIC).set_ease(Tween.EASE_OUT)
		delay += 0.25
	_continue_button.grab_focus.call_deferred()


func _set_skill_bar(v: float, bar: ProgressBar, value_l: Label) -> void:
	bar.value = v
	value_l.text = "+%d" % roundi(v)


func _on_continue_pressed() -> void:
	EventBus.ui_sound_requested.emit("click")
	_victory.visible = false
	UIState.release("victory")
	GameManager.continue_after_victory()


func _on_failed(reason: String) -> void:
	_fail_reason.text = reason
	_fail.visible = true
	UIState.hold("fail")


func _on_retry_pressed() -> void:
	EventBus.ui_sound_requested.emit("click")
	_fail.visible = false
	UIState.release("fail")
	GameManager.retry_quest()


## Quick-travel fade (called by Player before teleporting).
func play_fade() -> void:
	var tw := create_tween()
	_fade.color.a = 0.0
	tw.tween_property(_fade, "color:a", 1.0, 0.12)
	tw.tween_interval(0.08)
	tw.tween_property(_fade, "color:a", 0.0, 0.35)


## Fraction of the viewport covered by the always-visible HUD panels (status pills, quest card, hotbar).
## Transient surfaces (dialog, victory, fail, tablet, toasts) are modal overlays and not counted.
func get_hud_coverage(reference_size: Vector2 = Vector2.ZERO) -> float:
	var vp := reference_size if reference_size != Vector2.ZERO else get_viewport().get_visible_rect().size
	if vp.x <= 0.0 or vp.y <= 0.0:
		return 0.0
	var area := 0.0
	for r in get_hud_breakdown().values():
		area += float(r)
	return area / (vp.x * vp.y)


## Pixel area of each always-visible HUD panel (for the <15% budget test).
func get_hud_breakdown() -> Dictionary:
	var out := {}
	var panels := {"status_pills": [_conn_label, _landmark_label, _timer_label], "quest_card": [_quest_card], "hotbar": [_hotbar]}
	for key in panels:
		var area := 0.0
		for c in panels[key]:
			if c == null or not c.is_visible_in_tree():
				continue
			var ctl: Control = c
			if key != "quest_card":
				ctl = c.get_parent() as Control
			if key == "hotbar":
				ctl = c
			area += ctl.size.x * ctl.size.y
		out[key] = area
	return out


## Snapshot for automated tests.
func get_debug_state() -> Dictionary:
	var rows: Array = []
	for row in _checklist_rows:
		rows.append({"counter": row["counter"].text, "done": row["done"]})
	return {
		"title": _quest_title.text, "connection": _conn_label.text, "landmark": _landmark_label.text,
		"rows": rows, "dialog_open": _dialog.visible, "victory_visible": _victory.visible,
		"indicator": _indicator.text, "inventory": inventory.duplicate(), "hud_coverage": get_hud_coverage(),
	}
