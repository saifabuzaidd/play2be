extends Node
## Runtime check of the Phase 1-2 client structure (run as a scene; see MANUAL_QA / verify notes):
## decoupled world, manifest handlers, menus, loading facts, HUD footprint (< 15%), Esc state machine.
## Run: Godot --headless --resolution 1280x720 --path apps/godot-client res://tests/test_phase12_flow.tscn

var _fail := 0


func _check(ok: bool, label: String) -> void:
	print(("PASS " if ok else "FAIL ") + label)
	if not ok:
		_fail += 1


func _ready() -> void:
	await get_tree().process_frame
	var uis: Node = get_node("/root/UIState")
	var level := (load("res://scenes/levels/MainLevel.tscn") as PackedScene).instantiate()
	get_tree().root.add_child(level)
	get_tree().current_scene = level
	for i in 4:
		await get_tree().process_frame
	_check(level.get_child(0).name == "World01PharaonicIsland", "world scene loaded first via dlc_manifest")
	_check(level.find_child("Terrain3D", true, false) != null, "Terrain3D lives inside the world scene")
	_check(level.get_node_or_null("UI/StartMenuCanvas/FullScreenControl/StartMenu") != null, "MainMenu instance keeps the StartMenu path")
	_check(ObjectiveHandlerRegistry.types().size() == 14, "14 handlers loaded from capabilities_manifest (%d)" % ObjectiveHandlerRegistry.types().size())
	_check(ItemRegistry.whitelist_ids().size() == 39, "39 registry ids loaded from the contract")
	_check(uis.current() == 0 and uis.requested_mouse_mode == Input.MOUSE_MODE_VISIBLE, "MENU state shows the cursor")
	var hud := level.get_node("UI/HUD")
	var vp := get_viewport().get_visible_rect().size
	# Worst case: the quest card is visible with a realistic 4-row checklist.
	var objectives: Array = []
	for n in 4:
		objectives.append({"type": "HARVEST", "title": "اجمع الأحجار الرملية رقم %d" % (n + 1), "required": 3})
	hud._on_quest_staged({"title": "رحلة المعادن في جزيرة الفراعنة", "core_concept": "الفرق بين الفلزات واللافلزات", "landmark_name": "منطقة الهرم", "objectives": objectives})
	await get_tree().process_frame
	await get_tree().process_frame
	# Reference = the project's 16:9 base viewport (canvas_items stretch scales the HUD proportionally).
	var cov: float = hud.get_hud_coverage(Vector2(1152, 648))
	print("HUD viewport=%s breakdown=%s coverage=%.2f%%" % [str(vp), str(hud.get_hud_breakdown()), cov * 100.0])
	_check(cov < 0.15, "HUD coverage below 15%")
	uis.release("menu")
	_check(uis.is_playing() and uis.requested_mouse_mode == Input.MOUSE_MODE_CAPTURED, "PLAYING captures the mouse")
	uis.hold("tablet")
	_check(uis.current() == 3 and get_tree().paused and uis.requested_mouse_mode == Input.MOUSE_MODE_VISIBLE, "Esc tablet pauses and shows the cursor")
	uis.release("tablet")
	_check(not get_tree().paused and uis.requested_mouse_mode == Input.MOUSE_MODE_CAPTURED, "closing the tablet resumes and recaptures")
	uis.hold("dialog")
	_check(uis.current() == 4 and not get_tree().paused, "dialog is modal without pausing")
	uis.release("dialog")
	var loading := (load("res://scenes/ui/LoadingScreen.tscn") as PackedScene).instantiate()
	get_tree().root.add_child(loading)
	var fact_label: Label = loading.get_node("Root/Center/VBox/FactLabel")
	_check(loading.FACTS.size() >= 12, "loading screen has 12+ facts (%d)" % loading.FACTS.size())
	var first := fact_label.text
	loading._next_fact()
	_check(first != fact_label.text, "loading facts rotate")
	loading.queue_free()
	var doc: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://worlds/dlc_packs/dlc_manifest.json"))
	var active := 0
	for w in doc.get("worlds", []):
		if str(w.get("status")) == "active":
			active += 1
	_check(active == 1 and doc.get("worlds", []).size() == 4, "dlc_manifest: 1 active + 3 future worlds")
	# --- World bar: 1 active + 3 dimmed coming_soon worlds ---
	var catalog: Array = WorldLoader.catalog()
	var launchable := 0
	var dimmed := 0
	for entry in catalog:
		if WorldLoader.is_launchable(entry):
			launchable += 1
		else:
			dimmed += 1
	_check(launchable == 1 and dimmed == 3, "WorldLoader catalog: 1 active + 3 dimmed coming_soon (%d/%d)" % [launchable, dimmed])
	var menu_scene := (load("res://scenes/ui/MainMenu.tscn") as PackedScene).instantiate()
	get_tree().root.add_child(menu_scene)
	await get_tree().process_frame
	var bar := menu_scene.find_child("WorldBar", true, false)
	_check(bar != null and bar.get_child_count() == 4, "MainMenu world bar renders 4 worlds")
	var dim_buttons := 0
	if bar != null:
		for b in bar.get_children():
			if (b as CanvasItem).modulate.is_equal_approx(WorldLoader.FUTURE_MODULATE):
				dim_buttons += 1
	_check(dim_buttons == 3, "MainMenu dims exactly 3 future worlds (%d)" % dim_buttons)
	menu_scene.queue_free()
	# --- AudioManager: procedural fallback, then custom .wav override ---
	_check(AudioManager.action_ids().size() == 10, "AudioManager exposes 10 actions")
	var all_procedural := true
	for aid in AudioManager.action_ids():
		if AudioManager.action_source(str(aid)) != "procedural":
			all_procedural = false
	_check(all_procedural, "AudioManager uses procedural fallback when no custom files exist")
	AudioManager.play_action("ui_click")
	var wav_dir := ProjectSettings.globalize_path("user://custom_audio")
	DirAccess.make_dir_recursive_absolute(wav_dir)
	var wav := AudioStreamWAV.new()
	wav.format = AudioStreamWAV.FORMAT_16_BITS
	wav.mix_rate = 22050
	var pcm := PackedByteArray()
	pcm.resize(4410 * 2)
	wav.data = pcm
	var wav_path := wav_dir.path_join("ui_click.wav")
	_check(wav.save_to_wav(wav_path) == OK, "temporary custom ui_click.wav written to user://custom_audio")
	AudioManager.reload_custom_audio()
	_check(AudioManager.action_source("ui_click") == "custom", "custom .wav overrides ui_click")
	_check(AudioManager.action_source("quest_start") == "procedural", "other actions keep the procedural chime")
	AudioManager.play_action("ui_click")
	DirAccess.remove_absolute(wav_path)
	AudioManager.reload_custom_audio()
	_check(AudioManager.action_source("ui_click") == "procedural", "removing the custom file restores the chime")
	print("PHASE12_FLOW failed=%d" % _fail)
	get_tree().quit(1 if _fail > 0 else 0)