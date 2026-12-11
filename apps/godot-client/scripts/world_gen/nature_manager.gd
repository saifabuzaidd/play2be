extends Node3D

@export var max_render_distance: float = 100.0 # مدى الرؤية لجميع العناصر

func _ready() -> void:
	await get_tree().process_frame
	_setup_and_optimize_nature()

func _setup_and_optimize_nature() -> void:
	var resource_script = load("res://scripts/core/voxel_resource.gd")
	var static_bodies = find_children("*", "StaticBody3D", true, false)
	
	var count = 0

	for body in static_bodies:
		if body is StaticBody3D:
			if _is_under_folder(body, "River"):
				continue

			# 1. إسناد سكربت VoxelResource
			if not body.get_script():
				body.set_script(resource_script)

			# 2. تعيين المورد والصلابة
			var drop_id = _determine_exact_drop_id(body)
			var health = _determine_health(drop_id)

			body.set("custom_item_drop_id", drop_id)
			body.set("max_health", health)
			body.set("current_health", health)

			body.set_meta("is_prop", true)
			body.set_meta("item_drop_id", drop_id)

			# 3. ضبط الفيزيا والتصادم (Layer 1 + Layer 3)
			body.collision_layer = 1 | 4 
			body.collision_mask = 1

			# 4. تحسين الأداء وإدارة الظلال الدقيقة
			var should_shadow = _should_enable_shadow(body)
			_optimize_graphics(body, should_shadow)

			count += 1

	print("⚡ [Nature Manager] تم تجهيز %d عنصر وتفعيل الظلال للمباني والأشجار والنخيل فقط!" % count)

# دالة لتحديد ما إذا كان العنصر يستحق إظهار ظلاله
func _should_enable_shadow(node: Node) -> bool:
	var n = node.name.to_lower()
	var parent_n = node.get_parent().name.to_lower() if node.get_parent() else ""

	# 1. الأشجار والنخيل
	if parent_n == "palms" or parent_n == "trees" or n.contains("palm") or n.contains("tree"):
		return true

	# 2. المباني والمسلات المحددة في Ruins
	if n.contains("tent") or n.contains("bed") or n.contains("obelisk") or n.contains("statue"):
		return true

	return false

# تحسين كفاءة الرسوميات والظلال لكل مجسم
func _optimize_graphics(node: Node, enable_shadow: bool) -> void:
	for child in node.get_children():
		if child is MeshInstance3D:
			# تقليل مدى الرؤية لـ 60 متر لرفع الأداء
			child.visibility_range_end = max_render_distance
			child.visibility_range_end_margin = 5.0
			child.visibility_range_fade_mode = GeometryInstance3D.VISIBILITY_RANGE_FADE_SELF

			# إظهار أو إخفاء الظلال بحسب نوع العنصر
			if enable_shadow:
				child.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_ON
			else:
				child.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF

		_optimize_graphics(child, enable_shadow)

func _is_under_folder(node: Node, folder_name: String) -> bool:
	var current: Node = node
	while current and current != self:
		if current.name.to_lower() == folder_name.to_lower():
			return true
		current = current.get_parent()
	return false

func _determine_exact_drop_id(node: Node) -> String:
	var n = node.name.to_lower()
	var parent_name = node.get_parent().name.to_lower() if node.get_parent() else ""

	if parent_name == "palms" or n.contains("palm"):
		return "palm_wood"

	if parent_name == "trees" or n.contains("tree"):
		if n.contains("oak"): return "oak_wood"
		if n.contains("fall"): return "fall_wood"
		return "palm_wood"

	if parent_name == "ruins":
		if n.contains("stone") or n.contains("rock") or n.contains("obelisk") or n.contains("pot") or n.contains("bricks"):
			return "sandstone_block"
		if n.contains("fence") or n.contains("canoe") or n.contains("logs") or n.contains("sign") or n.contains("tent") or n.contains("bed"):
			return "palm_wood"
		return "sandstone_block"

	if n.contains("oak"): return "oak_wood"
	if n.contains("fall"): return "fall_wood"
	if n.contains("rock") or n.contains("stone"): return "sandstone_block"
	return "palm_wood"

func _determine_health(drop_id: String) -> int:
	return 4 if drop_id == "oak_wood" else 3
