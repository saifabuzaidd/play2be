class_name Player
extends CharacterBody3D

signal position_changed(position: Vector3)

@export_group("Movement Settings")
@export var speed: float = 10.0
@export var jump_velocity: float = 5.5
@export var mouse_sensitivity: float = 0.003

@export_group("Voxel Settings")
@export var voxel_manager: VoxelManager
@export var current_selected_voxel: VoxelType
@export_dir var voxel_definitions_path: String = "res://prefabs/voxels/"
@export_group("Prop Settings")
@export var palm_scene: PackedScene
@export var fall_tree_scene: PackedScene
@export var oak_tree_scene: PackedScene
@export var palm_desert_scene: PackedScene
@export var papyrus_scene: PackedScene
@export var fence_scene: PackedScene
@export var campfire_scene: PackedScene

var available_voxels: Array[VoxelType] = []
var dynamic_props_cache: Dictionary = {}
var selected_voxel_index: int = 0

var current_selected_prop_scene: PackedScene = null
var current_selected_prop_item_id: String = ""

## position_changed is emitted only after moving this far (event-driven consumers, no per-frame spam).
const POSITION_EMIT_STEP := 0.25
const AUDIO_STRIDE_METERS := 1.6
var _last_emitted_position: Vector3 = Vector3(INF, INF, INF)
var _last_stride_position: Vector3 = Vector3.ZERO
var _stride_distance: float = 0.0
var _quest_mgr: Node = null

@onready var spring_arm: SpringArm3D = $SpringArm3D
@onready var ray_cast: RayCast3D = $SpringArm3D/Camera3D/InteractionRay

var selection_box: MeshInstance3D

func _ready() -> void:
	add_to_group("player")
	_last_stride_position = global_position
	
	if not voxel_manager:
		voxel_manager = get_tree().get_first_node_in_group("voxel_manager") as VoxelManager

	if ray_cast:
		ray_cast.add_exception(self)
		ray_cast.target_position = Vector3(0, 0, -10.0)
		ray_cast.enabled = true

	_load_hotbar_voxels()
	_load_all_dynamic_props()
	call_deferred("_setup_selection_box")
	call_deferred("_connect_to_hud")

func _connect_to_hud() -> void:
	var hud = get_tree().get_first_node_in_group("hud") as HUD
	if hud:
		if not hud.slot_changed.is_connected(_on_hud_slot_changed):
			hud.slot_changed.connect(_on_hud_slot_changed)

func _clear_selection() -> void:
	current_selected_voxel = null
	current_selected_prop_scene = null
	current_selected_prop_item_id = ""

func _select_voxel(index: int) -> void:
	if index >= 0 and index < available_voxels.size():
		selected_voxel_index = index
		current_selected_voxel = available_voxels[index]
		current_selected_prop_scene = null
		current_selected_prop_item_id = ""

func _select_prop(scene: PackedScene, item_id: String) -> void:
	if scene:
		current_selected_prop_scene = scene
		current_selected_prop_item_id = item_id
		current_selected_voxel = null

func _on_hud_slot_changed(index: int, item_id: String) -> void:
	_clear_selection()

	for i in range(available_voxels.size()):
		var vox = available_voxels[i]
		if vox and (vox.id == item_id or vox.item_drop_id == item_id):
			_select_voxel(i)
			return

	var matched_scene = _find_prop_in_cache(item_id)
	if matched_scene != null:
		_select_prop(matched_scene, item_id)
		return

	if index >= 0 and index < available_voxels.size():
		_select_voxel(index)
		return

	current_selected_prop_item_id = item_id

func _find_prop_in_cache(item_id: String) -> PackedScene:
	var clean_id := ItemRegistry.normalize_id(item_id)

	if dynamic_props_cache.has(clean_id):
		return dynamic_props_cache[clean_id]

	var compact_id := clean_id.replace("_", "")
	for key in dynamic_props_cache.keys():
		var normalized_key := ItemRegistry.normalize_id(str(key))
		if normalized_key == clean_id or normalized_key.replace("_", "") == compact_id:
			return dynamic_props_cache[key]
		if normalized_key.begins_with(clean_id) or clean_id.begins_with(normalized_key) or normalized_key.contains(clean_id) or clean_id.contains(normalized_key):
			return dynamic_props_cache[key]

	return null

func _load_hotbar_voxels() -> void:
	available_voxels.clear()
	for voxel_id in ItemRegistry.voxel_ids():
		var voxel_res := load(ItemRegistry.resource_path(voxel_id)) as VoxelType
		if voxel_res:
			available_voxels.append(voxel_res)
	if available_voxels.size() > 0:
		current_selected_voxel = available_voxels[0]


func _load_all_dynamic_props() -> void:
	dynamic_props_cache.clear()
	for item_id in ItemRegistry.whitelist_ids():
		var scene_path := WorldBuilder.resolve_prop_scene_path(item_id)
		if scene_path.is_empty():
			continue
		var prop_scene := load(scene_path) as PackedScene
		if prop_scene:
			dynamic_props_cache[item_id] = prop_scene

func _setup_selection_box() -> void:
	selection_box = MeshInstance3D.new()
	selection_box.name = "SelectionBox"
	
	var quad_mesh = QuadMesh.new()
	quad_mesh.size = Vector2(1.01, 1.01)
	
	var mat = StandardMaterial3D.new()
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.albedo_color = Color(1.0, 0.8, 0.0, 0.4)
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	mat.no_depth_test = true
	
	selection_box.mesh = quad_mesh
	selection_box.material_override = mat
	selection_box.visible = false
	
	if get_tree().current_scene:
		get_tree().current_scene.add_child(selection_box)

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and Input.get_mouse_mode() == Input.MOUSE_MODE_CAPTURED:
		rotate_y(-event.relative.x * mouse_sensitivity)
		spring_arm.rotate_x(-event.relative.y * mouse_sensitivity)
		spring_arm.rotation.x = clamp(spring_arm.rotation.x, deg_to_rad(-60), deg_to_rad(30))

	if Input.get_mouse_mode() == Input.MOUSE_MODE_CAPTURED:
		if _is_event_pressed(event, "interact", KEY_F):
			try_interact()
		elif _is_event_pressed(event, "craft", KEY_C):
			try_craft()
		elif _is_event_pressed(event, "quick_travel", KEY_T):
			quick_travel()
		elif _is_event_pressed(event, "request_hint", KEY_H):
			var qm := _get_quest_manager()
			if qm and qm.has_method("request_hint"):
				qm.request_hint()
		elif _is_event_pressed(event, "click_mine", MOUSE_BUTTON_LEFT):
			try_mine_voxel()
		elif _is_event_pressed(event, "click_place", MOUSE_BUTTON_RIGHT):
			try_place_voxel()

func _get_quest_manager() -> Node:
	if not is_instance_valid(_quest_mgr):
		_quest_mgr = get_tree().get_first_node_in_group("quest_manager")
	return _quest_mgr

## [T] الانتقال للمنطقة: teleport next to the active quest landmark.
func quick_travel() -> void:
	var qm := _get_quest_manager()
	if not qm or not qm.has_method("get_quick_travel_position") or not GameManager.is_quest_active():
		return
	var from := global_position
	var target: Vector3 = qm.get_quick_travel_position()
	var hud := get_tree().get_first_node_in_group("hud")
	if hud and hud.has_method("play_fade"):
		hud.play_fade()
	AudioManager.play("travel")
	velocity = Vector3.ZERO
	global_position = target
	look_at(Vector3(target.x, target.y, target.z - 6.0), Vector3.UP)
	_emit_position(true)
	if qm.has_method("notify_quick_travel"):
		qm.notify_quick_travel(from)

func _emit_position(force: bool = false) -> void:
	if force or global_position.distance_squared_to(_last_emitted_position) >= POSITION_EMIT_STEP * POSITION_EMIT_STEP:
		_last_emitted_position = global_position
		position_changed.emit(global_position)

# 🎯 إصلاح فحص الأزرار ليعمل بثبات مع Godot 4
func _is_event_pressed(event: InputEvent, action_name: String, fallback) -> bool:
	if InputMap.has_action(action_name):
		if event.is_action_pressed(action_name):
			return true
	
	if event.is_pressed() and not event.is_echo():
		if event is InputEventKey and typeof(fallback) == TYPE_INT:
			return event.keycode == fallback
		elif event is InputEventMouseButton and typeof(fallback) == TYPE_INT:
			return event.button_index == fallback
	return false

func _physics_process(delta: float) -> void:
	if not is_on_floor():
		velocity += get_gravity() * delta

	if Input.is_action_just_pressed("ui_accept") and is_on_floor():
		velocity.y = jump_velocity

	var input_dir := Input.get_vector("ui_left", "ui_right", "ui_up", "ui_down")
	var direction := (transform.basis * Vector3(input_dir.x, 0, input_dir.y)).normalized()

	if direction:
		velocity.x = direction.x * speed
		velocity.z = direction.z * speed
	else:
		velocity.x = move_toward(velocity.x, 0, speed)
		velocity.z = move_toward(velocity.z, 0, speed)

	move_and_slide()
	var stride_delta := global_position - _last_stride_position
	if is_on_floor() and stride_delta.length() < 2.5:
		_stride_distance += Vector2(stride_delta.x, stride_delta.z).length()
		if _stride_distance >= AUDIO_STRIDE_METERS:
			_stride_distance = fmod(_stride_distance, AUDIO_STRIDE_METERS)
			EventBus.player_stepped.emit(global_position)
	else:
		_stride_distance = 0.0
	_last_stride_position = global_position
	_emit_position()
	_update_selection_box()

func _find_resource_node(node: Node) -> VoxelResource:
	var current = node
	while current:
		if current is VoxelResource:
			return current as VoxelResource
		current = current.get_parent()
	return null

func _find_prop_node(node: Node) -> Node:
	var current = node
	while current:
		if current.has_meta("root_prop"):
			return current.get_meta("root_prop") as Node
		if current is VoxelResource or current.has_meta("is_prop"):
			return current
		current = current.get_parent()
	return null

func try_interact() -> void:
	var interacted: bool = false

	# 1. التفاعل المباشر عبر Raycast
	if ray_cast and ray_cast.is_colliding():
		var collider = ray_cast.get_collider()
		if collider:
			if collider.has_method("interact"):
				collider.interact()
				interacted = true
			elif collider.get_parent() and collider.get_parent().has_method("interact"):
				collider.get_parent().interact()
				interacted = true

	# 2. التفاعل بالمسافة عند الوقوف قرب اليافطة
	if not interacted:
		var quest_mgr = _get_quest_manager()
		if quest_mgr and quest_mgr.has_method("try_interact"):
			quest_mgr.try_interact(global_position)

func try_craft() -> void:
	var station_id: String = ""
	var craft_pos: Vector3 = global_position

	if ray_cast and ray_cast.is_colliding():
		var collider = ray_cast.get_collider()
		if collider:
			craft_pos = ray_cast.get_collision_point()
			
			var prop_node = _find_prop_node(collider)
			var target_node = prop_node if prop_node else collider
			
			if target_node.has_meta("entity_id") and str(target_node.get_meta("entity_id")) != "":
				station_id = str(target_node.get_meta("entity_id"))
			elif target_node.has_meta("item_drop_id") and str(target_node.get_meta("item_drop_id")) != "":
				station_id = str(target_node.get_meta("item_drop_id"))
			elif target_node.has_meta("voxel_id"):
				station_id = str(target_node.get_meta("voxel_id"))
			elif target_node.scene_file_path != "":
				station_id = target_node.scene_file_path.get_file().get_basename()
			else:
				station_id = target_node.name

	# تنظيف الاسم نهائياً من رموز وأرقام Godot العشوائية مثل @StaticBody3D@17
	if station_id.begins_with("@") or "@" in station_id:
		station_id = station_id.split("@")[1] if station_id.split("@").size() > 1 else station_id
	station_id = station_id.to_lower().strip_edges()

	var selected_item = get_current_selected_item_id()
	var quest_mgr = _get_quest_manager()
	if quest_mgr and quest_mgr.has_method("notify_crafted"):
		quest_mgr.notify_crafted(selected_item, station_id, craft_pos)
		
func _update_selection_box() -> void:
	if not selection_box:
		return

	if ray_cast and ray_cast.is_colliding() and voxel_manager:
		var collider = ray_cast.get_collider()
		
		if collider and (_find_resource_node(collider) != null or _find_prop_node(collider) != null):
			selection_box.visible = false
			return
		
		var normal = ray_cast.get_collision_normal().round()
		var hit_point = ray_cast.get_collision_point() - (normal * 0.1)
		var grid_pos = voxel_manager.world_to_grid(hit_point)
		var block_center = voxel_manager.grid_to_world(grid_pos)
		
		var half_size = voxel_manager.grid_size * 0.5
		var face_center = block_center + (normal * (half_size + 0.005))
		
		var up_vector = Vector3.FORWARD if abs(normal.y) > 0.9 else Vector3.UP

		selection_box.global_transform = Transform3D(Basis.looking_at(-normal, up_vector), face_center)
		selection_box.visible = true
	else:
		selection_box.visible = false

func try_mine_voxel() -> void:
	if ray_cast and ray_cast.is_colliding():
		var collider = ray_cast.get_collider()
		if not collider:
			return
		
		if collider.has_method("interact"):
			collider.interact()
			return
		
		var resource_node = _find_resource_node(collider)
		if resource_node:
			resource_node.take_hit(1)
			return
		
		var prop_node = _find_prop_node(collider)
		if prop_node and voxel_manager:
			voxel_manager.damage_prop(prop_node, 1)
			return
		
		if collider.has_meta("voxel_pos") and voxel_manager:
			var grid_pos = collider.get_meta("voxel_pos") as Vector3i
			voxel_manager.damage_voxel(grid_pos, 1)

func try_place_voxel() -> void:
	if not (ray_cast and ray_cast.is_colliding() and voxel_manager):
		return

	var normal = ray_cast.get_collision_normal().round()
	var raw_hit_point = ray_cast.get_collision_point()

	if current_selected_prop_scene:
		var spawn_pos = raw_hit_point
		spawn_pos.x = snapped(raw_hit_point.x, voxel_manager.grid_size)
		spawn_pos.z = snapped(raw_hit_point.z, voxel_manager.grid_size)
		# VoxelManager emits block_placed after a successful placement (single notification path).
		voxel_manager.spawn_prop(current_selected_prop_scene, spawn_pos, current_selected_prop_item_id)
	elif current_selected_voxel:
		var hit_point = raw_hit_point + (normal * 0.1)
		var grid_pos = voxel_manager.world_to_grid(hit_point)
		voxel_manager.place_voxel(grid_pos, current_selected_voxel)

func get_current_selected_item_id() -> String:
	if current_selected_voxel:
		return current_selected_voxel.id if current_selected_voxel.id != "" else current_selected_voxel.item_drop_id
	elif current_selected_prop_item_id != "":
		return current_selected_prop_item_id
	return ""

## Kept for backwards compatibility; placement notifications now come from VoxelManager.block_placed.
func use_current_item() -> void:
	pass
