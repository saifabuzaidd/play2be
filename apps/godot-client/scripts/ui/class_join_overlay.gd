extends Control
## Student home-device and supervised lab sign-in. Credentials and check-in tickets stay in memory.

signal closed

const PANEL_BG := Color(0.08, 0.12, 0.22, 0.98)
const ACCENT := Color(0.96, 0.74, 0.25)
const CODE_ALPHABET := "23456789ABCDEFGHJKMNPQRSTVWXYZ"
const LOGIN_PATH := "/api/v1/student/login"
const LAB_CHECKIN_PATH := "/api/v1/student/lab-check-in?ticket="

var _mode: OptionButton
var _code_input: LineEdit
var _pin_input: LineEdit
var _lab_pin_input: LineEdit
var _lab_pin_row: HBoxContainer
var _message: Label
var _submit_button: Button
var _busy := false
var _poll_generation := 0


func _ready() -> void:
	_build_ui()
	visible = false


func open() -> void:
	visible = true
	UIState.hold("join")
	_poll_generation += 1
	var quest_running := GameManager.is_quest_active()
	_submit_button.disabled = quest_running
	_code_input.editable = not quest_running
	_pin_input.editable = not quest_running
	_lab_pin_input.editable = not quest_running
	_message.text = "تسجيل الدخول متاح بين المهمات فقط." if quest_running else ""
	_code_input.grab_focus()
	EventBus.ui_sound_requested.emit("open")


func _build_ui() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_STOP
	var shade := ColorRect.new()
	shade.color = Color(0.01, 0.02, 0.06, 0.78)
	shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	shade.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(shade)
	var center := CenterContainer.new()
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(center)
	var panel := PanelContainer.new()
	panel.custom_minimum_size = Vector2(560, 0)
	var style := StyleBoxFlat.new()
	style.bg_color = PANEL_BG
	style.border_color = ACCENT
	style.set_border_width_all(2)
	style.set_corner_radius_all(18)
	style.set_content_margin_all(20)
	panel.add_theme_stylebox_override("panel", style)
	center.add_child(panel)
	var stack := VBoxContainer.new()
	stack.add_theme_constant_override("separation", 10)
	panel.add_child(stack)
	var title := Label.new()
	title.text = "دخول الطالب"
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_font_size_override("font_size", 28)
	stack.add_child(title)
	var privacy := Label.new()
	privacy.text = "استخدم رمز الطالب ورقم PIN. لا نطلب اسمًا كاملًا أو بريدًا إلكترونيًا."
	privacy.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	privacy.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	stack.add_child(privacy)
	_mode = OptionButton.new()
	_mode.add_item("جهاز المنزل — رمز الطالب + PIN")
	_mode.add_item("معمل المدرسة — رمز الطالب + PIN + PIN المعمل")
	_mode.item_selected.connect(_on_mode_changed)
	stack.add_child(_mode)
	_code_input = LineEdit.new()
	_code_input.placeholder_text = "رمز الطالب: P2B-XXXX-XXXX-X"
	_code_input.max_length = 18
	_code_input.alignment = HORIZONTAL_ALIGNMENT_CENTER
	_code_input.text_submitted.connect(func(_text: String) -> void: _submit_login())
	stack.add_child(_code_input)
	_pin_input = LineEdit.new()
	_pin_input.placeholder_text = "PIN الطالب — 4 أرقام"
	_pin_input.max_length = 4
	_pin_input.secret = true
	_pin_input.alignment = HORIZONTAL_ALIGNMENT_CENTER
	stack.add_child(_pin_input)
	_lab_pin_row = HBoxContainer.new()
	_lab_pin_row.visible = false
	stack.add_child(_lab_pin_row)
	_lab_pin_input = LineEdit.new()
	_lab_pin_input.placeholder_text = "PIN المعمل — 6 أرقام"
	_lab_pin_input.max_length = 6
	_lab_pin_input.secret = true
	_lab_pin_input.alignment = HORIZONTAL_ALIGNMENT_CENTER
	_lab_pin_input.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_lab_pin_row.add_child(_lab_pin_input)
	var lab_note := Label.new()
	lab_note.text = "45 دقيقة"
	lab_note.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_lab_pin_row.add_child(lab_note)
	_submit_button = Button.new()
	_submit_button.text = "دخول"
	_submit_button.pressed.connect(_submit_login)
	stack.add_child(_submit_button)
	_message = Label.new()
	_message.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_message.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	stack.add_child(_message)
	var close_button := Button.new()
	close_button.text = "رجوع إلى القائمة"
	close_button.pressed.connect(_close)
	stack.add_child(close_button)


func _on_mode_changed(index: int) -> void:
	_lab_pin_row.visible = index == 1
	if index == 0:
		_lab_pin_input.clear()


func _submit_login() -> void:
	if _busy or GameManager.is_quest_active():
		return
	var code := _code_input.text.strip_edges().to_upper()
	if not _valid_student_code(code):
		_message.text = "رمز الطالب غير صحيح أو به خطأ في خانة التحقق. راجع الرمز دون استبدال الأحرف الملتبسة."
		return
	var pin := _pin_input.text.strip_edges()
	if pin.length() != 4 or not pin.is_valid_int():
		_message.text = "أدخل PIN الطالب المكوّن من أربعة أرقام."
		return
	var lab_mode := _mode.selected == 1
	var lab_pin := _lab_pin_input.text.strip_edges()
	if lab_mode and (lab_pin.length() != 6 or not lab_pin.is_valid_int()):
		_message.text = "أدخل PIN المعمل النشط المكوّن من ستة أرقام."
		return
	_busy = true
	_submit_button.disabled = true
	_message.text = "جارٍ التحقق بأمان…"
	var payload := {
		"access_code": code,
		"pin": pin,
		"device_fingerprint": GameManager.get_device_fingerprint(),
	}
	if lab_mode:
		payload["lab_pin"] = lab_pin
	var response: Dictionary = await NetworkBridge.request_json(HTTPClient.METHOD_POST, LOGIN_PATH, payload)
	_busy = false
	_submit_button.disabled = false
	if not bool(response.get("ok", false)):
		_message.text = _error_text(response)
		return
	var body: Dictionary = response.get("body", {})
	var status := str(body.get("status", ""))
	if status == "PENDING_APPROVAL":
		var ticket := str(body.get("ticket", ""))
		if ticket.length() < 32:
			_message.text = "تعذر بدء طلب المعمل. اطلب من المعلم تجديد PIN المعمل."
			return
		_message.text = "طلبك وصل للمعلم. ستدخل تلقائيًا بعد الموافقة؛ ابقَ في هذه الشاشة."
		_poll_generation += 1
		_poll_lab_checkin(ticket, _poll_generation)
		return
	if not _accept_session(body):
		_message.text = "تعذر بدء الجلسة؛ استلمنا بيانات غير مكتملة من الخادم."
		return
	_complete_login(body)


func _poll_lab_checkin(ticket: String, generation: int) -> void:
	var elapsed := 0
	while visible and generation == _poll_generation and elapsed < 900:
		await get_tree().create_timer(2.0).timeout
		if not visible or generation != _poll_generation:
			return
		var response: Dictionary = await NetworkBridge.request_json(
			HTTPClient.METHOD_GET, LAB_CHECKIN_PATH + ticket.uri_encode()
		)
		elapsed += 2
		if not bool(response.get("ok", false)):
			_message.text = _error_text(response)
			return
		var body: Dictionary = response.get("body", {})
		match str(body.get("status", "")):
			"PENDING_APPROVAL":
				continue
			"REJECTED":
				_message.text = "لم يوافق المعلم على دخول المعمل. اطلب منه مراجعة الطلب."
				return
			"AUTHENTICATED":
				if _accept_session(body):
					_complete_login(body)
				else:
					_message.text = "تعذر بدء الجلسة بعد الموافقة. حاول طلب دخول جديد."
				return
			_:
				_message.text = "استجابة غير متوقعة من خدمة المعمل."
				return
	if visible and generation == _poll_generation:
		_message.text = "ما زال الطلب ينتظر المعلم. يمكنك إغلاق هذه الشاشة والمحاولة لاحقًا."


func _accept_session(body: Dictionary) -> bool:
	return GameManager.accept_student_session(body, "lab" if _mode.selected == 1 else "home")


func _complete_login(body: Dictionary) -> void:
	var student: Dictionary = body.get("student", {}) if body.get("student") is Dictionary else {}
	var uuid := str(body.get("student_uuid", ""))
	EventBus.student_changed.emit({"student_uuid": uuid, "classroom_id": str(student.get("classroom_id", ""))})
	_message.text = "أهلًا %s! تم تسجيل الدخول. بيانات الدخول محفوظة في الجلسة الحالية فقط." % str(student.get("display_name", "يا بطل"))
	_submit_button.disabled = true
	EventBus.toast_requested.emit("تم تسجيل دخول الطالب", "success")
	AudioManager.play_action("lab_checkin" if _mode.selected == 1 else "quest_start")
	await get_tree().create_timer(1.2).timeout
	_close()


func _valid_student_code(code: String) -> bool:
	var parts := code.split("-")
	if parts.size() != 4 or parts[0] != "P2B" or parts[1].length() != 4 or parts[2].length() != 4 or parts[3].length() != 1:
		return false
	var payload := parts[1] + parts[2]
	for i in range(payload.length()):
		if CODE_ALPHABET.find(payload.substr(i, 1)) < 0:
			return false
	if CODE_ALPHABET.find(parts[3]) < 0:
		return false
	return parts[3] == _compute_checksum("P2B", payload)


func _compute_checksum(prefix: String, payload: String) -> String:
	var material := prefix + payload
	var accumulator := 0
	for i in range(material.length()):
		var character := material.substr(i, 1)
		var value := CODE_ALPHABET.find(character)
		if value < 0:
			value = character.unicode_at(0) % CODE_ALPHABET.length()
		accumulator = (accumulator + (i + 1) * (value + 1)) % CODE_ALPHABET.length()
	return CODE_ALPHABET.substr(accumulator, 1)


func _error_text(response: Dictionary) -> String:
	var body: Dictionary = response.get("body", {})
	var detail := str(body.get("detail", response.get("error", "")))
	if detail.contains("device is locked") or detail.contains("مرتبط بجهاز المنزل"):
		return "هذا الحساب مرتبط بجهاز منزل آخر. اطلب من معلمك إعادة ضبط قفل الجهاز، أو استخدم وضع المعمل."
	if detail.contains("suspended") or detail.contains("expired"):
		return "اشتراك المدرسة غير نشط أو انتهت صلاحيته. يرجى التواصل مع إدارة المدرسة."
	if detail.contains("invalid code") or detail.contains("invalid or expired") or detail.contains("invalid code, PIN"):
		return "الرمز أو PIN غير صحيح أو انتهت صلاحيته. بعد خمس محاولات فاشلة، انتظر عشر دقائق قبل المحاولة مجددًا."
	if int(response.get("status", 0)) == 0:
		return "لا يوجد اتصال بالخادم الآن. يمكنك الرجوع إلى اللعب أو المحاولة لاحقًا؛ لن تُحذف بيانات التقدم المحلية."
	return detail if detail != "" else "تعذر تسجيل الدخول. تحقق من الاتصال والبيانات وحاول مرة أخرى."


func _input(event: InputEvent) -> void:
	if visible and event.is_action_pressed("ui_cancel"):
		_close()
		get_viewport().set_input_as_handled()


func _close() -> void:
	UIState.release("join")
	_poll_generation += 1
	visible = false
	EventBus.ui_sound_requested.emit("close")
	closed.emit()
