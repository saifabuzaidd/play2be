extends Control
## Story/campaign browser. It only loads teacher-approved server quests or validated local documents.

const PANEL_BG := Color(0.08, 0.12, 0.22, 0.98)
const ACCENT := Color(0.96, 0.74, 0.25)

var _message: Label
var _quest_list: VBoxContainer
var _refresh_button: Button
var _busy := false
var _tab := "teacher"
var _quest_documents: Dictionary = {}


func _ready() -> void:
	_build_ui()
	visible = false


func open(tab: String = "teacher") -> void:
	UIState.hold("hub")
	_tab = tab
	visible = true
	EventBus.ui_sound_requested.emit("open")
	_load_catalog()


func _build_ui() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_STOP
	var shade := ColorRect.new()
	shade.color = Color(0.01, 0.02, 0.06, 0.82)
	shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	shade.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(shade)
	var center := CenterContainer.new()
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(center)
	var panel := PanelContainer.new()
	panel.custom_minimum_size = Vector2(760, 520)
	var style := StyleBoxFlat.new()
	style.bg_color = PANEL_BG
	style.border_color = ACCENT
	style.set_border_width_all(2)
	style.set_corner_radius_all(18)
	style.set_content_margin_all(18)
	panel.add_theme_stylebox_override("panel", style)
	center.add_child(panel)
	var stack := VBoxContainer.new()
	stack.add_theme_constant_override("separation", 10)
	panel.add_child(stack)
	var title := Label.new()
	title.text = "رحلات Play2Be — اختر مغامرتك"
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_font_size_override("font_size", 27)
	stack.add_child(title)
	_message = Label.new()
	_message.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_message.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	stack.add_child(_message)
	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	stack.add_child(scroll)
	_quest_list = VBoxContainer.new()
	_quest_list.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_quest_list.add_theme_constant_override("separation", 8)
	scroll.add_child(_quest_list)
	var actions := HBoxContainer.new()
	actions.alignment = BoxContainer.ALIGNMENT_CENTER
	actions.add_theme_constant_override("separation", 12)
	stack.add_child(actions)
	_refresh_button = Button.new()
	_refresh_button.text = "تحديث قائمة المعلم"
	_refresh_button.pressed.connect(_load_catalog)
	actions.add_child(_refresh_button)
	var close_button := Button.new()
	close_button.text = "رجوع إلى اللعبة"
	close_button.pressed.connect(_close)
	actions.add_child(close_button)


func _load_catalog() -> void:
	if _busy:
		return
	if GameManager.is_quest_active():
		_message.text = "أكمل المهمة الحالية أو استخدم قائمة الإيقاف قبل اختيار مغامرة أخرى."
		return
	_busy = true
	_refresh_button.disabled = true
	_message.text = "جارٍ تحميل الرحلات المعتمدة…"
	_clear_quests()
	_quest_documents.clear()
	var response: Dictionary = {}
	if GameManager.is_class_joined:
		response = await NetworkBridge.request_json(HTTPClient.METHOD_GET, "/api/v1/student/quests")
	var records: Array = []
	var online := bool(response.get("ok", false))
	if online:
		var body: Dictionary = response.get("body", {})
		if GameManager.is_class_joined:
			for item_variant in body.get("quests", []):
				if not item_variant is Dictionary:
					continue
				var item: Dictionary = item_variant
				var quest: Variant = item.get("quest", {})
				if quest is Dictionary and not quest.is_empty():
					_quest_documents[str(item.get("quest_id", ""))] = quest
					records.append(item)
		else:
			for item_variant in body.get("quests", []):
				if item_variant is Dictionary and str(item_variant.get("status", "")) == "approved":
					records.append(item_variant)
	if not online:
		records = GameManager.get_local_quest_catalog()
	_busy = false
	_refresh_button.disabled = false
	_message.text = "مهام الفصل التي اعتمدها المعلم" if online and GameManager.is_class_joined else "رحلات وافق عليها المعلم" if online else "أوفلاين — مهام محفوظة ومتحقق منها على هذا الجهاز"
	if records.is_empty():
		if online and GameManager.is_class_joined:
			_message.text += "\nلم يعيّن المعلم مهمة لهذا الفصل بعد."
		else:
			_message.text += "\nلا توجد رحلات جاهزة بعد. اطلب من معلمك اعتماد مهمة."
		return
	for item in records:
		_add_quest_card(item, online)


func _add_quest_card(item: Dictionary, online: bool) -> void:
	var quest_id := str(item.get("quest_id", ""))
	if quest_id == "":
		return
	var card := PanelContainer.new()
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.12, 0.18, 0.30, 0.95)
	style.border_color = Color(1, 1, 1, 0.16)
	style.set_border_width_all(1)
	style.set_corner_radius_all(10)
	style.set_content_margin_all(8)
	card.add_theme_stylebox_override("panel", style)
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 12)
	card.add_child(row)
	var details := VBoxContainer.new()
	details.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	row.add_child(details)
	var title := Label.new()
	title.text = str(item.get("title", quest_id))
	title.add_theme_font_size_override("font_size", 20)
	details.add_child(title)
	var concept := str(item.get("core_concept", ""))
	var document: Dictionary = item.get("quest", {}) if item.get("quest") is Dictionary else {}
	var objective_count := int(item.get("objective_count", document.get("objectives", []).size()))
	var meta := Label.new()
	var status_text := str(item.get("status_ar", ""))
	meta.text = "%s  •  %d أهداف%s" % [concept, objective_count, "  •  " + status_text if status_text != "" else ""]
	meta.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	meta.add_theme_color_override("font_color", Color(0.83, 0.87, 0.95))
	details.add_child(meta)
	var select := Button.new()
	select.text = "ابدأ الرحلة"
	select.pressed.connect(_select_quest.bind(quest_id, online))
	row.add_child(select)
	_quest_list.add_child(card)


func _select_quest(quest_id: String, online: bool) -> void:
	if _busy or GameManager.is_quest_active():
		_message.text = "لا يمكن تبديل الرحلة أثناء اللعب."
		return
	_busy = true
	_message.text = "جارٍ تجهيز المغامرة…"
	var quest: Dictionary = {}
	if online:
		if _quest_documents.has(quest_id):
			quest = _quest_documents[quest_id]
		else:
			var response: Dictionary = await NetworkBridge.request_json(HTTPClient.METHOD_GET, "/api/v1/student/quests/" + quest_id.uri_encode())
			if not bool(response.get("ok", false)):
				_busy = false
				_message.text = "تعذر تحميل الرحلة. حدّث القائمة أو جرّب مرة أخرى."
				return
			var record: Dictionary = response.get("body", {})
			if str(record.get("status", "")) != "approved":
				_busy = false
				_message.text = "هذه الرحلة لم تعد معتمدة من المعلم."
				return
			quest = record.get("quest", {})
	else:
		quest = GameManager.find_local_quest(quest_id)
	_busy = false
	if quest.is_empty():
		_message.text = "الرحلة غير موجودة على هذا الجهاز. اتصل بالإنترنت لتحديثها."
		return
	var result_source := "assigned" if online and GameManager.is_class_joined else "hub" if online else "campaign"
	var result: Dictionary = GameManager.select_approved_quest(quest, result_source)
	if not bool(result.get("ok", false)):
		_message.text = str(result.get("message", "تعذر بدء الرحلة."))
		return
	EventBus.quest_selected.emit(quest_id, "teacher" if online else "campaign")
	EventBus.ui_sound_requested.emit("quest_start")
	_dismiss_start_menu()
	UIState.release("menu")
	_close()


func _clear_quests() -> void:
	for child in _quest_list.get_children():
		child.queue_free()


func _close() -> void:
	UIState.release("hub")
	visible = false
	EventBus.ui_sound_requested.emit("close")


func _dismiss_start_menu() -> void:
	var scene := get_tree().current_scene
	if scene == null:
		return
	var menu := scene.find_child("FullScreenControl", true, false) as CanvasItem
	if menu:
		menu.hide()
