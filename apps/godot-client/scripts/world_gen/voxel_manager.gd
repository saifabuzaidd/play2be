@tool
class_name VoxelManager
extends Node3D
## Grid voxel placement/mining + prop placement.
##
## Signals are the single notification path (no direct QuestManager calls):
## - voxel_mined(voxel_id, item_drop_id, grid_pos): emitted exactly once per mined voxel/prop.
## - voxel_placed(voxel_id, grid_pos): any voxel placement (including quest staging / editor).
## - block_placed(node, item_id, surface_id, grid_pos): player placements only (voxel or prop).

signal voxel_mined(voxel_id: String, item_drop_id: String, grid_pos: Vector3i)
signal voxel_placed(voxel_id: String, grid_pos: Vector3i)
signal block_placed(node: Node3D, item_id: String, surface_id: String, grid_pos: Vector3i)

@export var grid_size: float = 1.0
@export var infinite_building: bool = false

var active_voxels: Dictionary = {}

var default_box_mesh: BoxMesh
var default_box_shape: BoxShape3D
var _hud: Node = null


func _ready() -> void:
	add_to_group("voxel_manager")
	_init_defaults()
	if not Engine.is_editor_hint():
		# Gameplay relay: AudioManager / analytics listen to EventBus, never to this node directly.
		voxel_mined.connect(_relay_mined)
		block_placed.connect(_relay_placed)


## mined = a voxel was dug out (dig cue); harvested = a prop / resource was collected (harvest cue).
func _relay_mined(voxel_id: String, item_drop_id: String, grid_pos: Vector3i) -> void:
	var id := ItemRegistry.resolve_id(item_drop_id if item_drop_id != "" else voxel_id)
	var action := "mined" if ItemRegistry.is_voxel(id) else "harvested"
	EventBus.item_interacted.emit(action, id if id != "" else voxel_id, grid_to_world(grid_pos))


func _relay_placed(node: Node3D, item_id: String, _surface_id: String, grid_pos: Vector3i) -> void:
	var pos := node.global_position if is_instance_valid(node) and node.is_inside_tree() else grid_to_world(grid_pos)
	EventBus.item_interacted.emit("placed", ItemRegistry.resolve_id(item_id), pos)


func _init_defaults() -> void:
	if not default_box_mesh:
		default_box_mesh = BoxMesh.new()
		default_box_mesh.size = Vector3(grid_size, grid_size, grid_size)
	if not default_box_shape:
		# Shared by every placed voxel (no per-voxel shape allocation).
		default_box_shape = BoxShape3D.new()
		default_box_shape.size = Vector3(grid_size, grid_size, grid_size)


func world_to_grid(world_pos: Vector3) -> Vector3i:
	return Vector3i(roundi(world_pos.x / grid_size), roundi(world_pos.y / grid_size), roundi(world_pos.z / grid_size))


func grid_to_world(grid_pos: Vector3i) -> Vector3:
	return Vector3(grid_pos) * grid_size


func get_voxel_at(grid_pos: Vector3i) -> Node3D:
	var node: Variant = active_voxels.get(grid_pos)
	if node != null and is_instance_valid(node):
		return node
	return null


func _get_hud() -> Node:
	if not is_instance_valid(_hud):
		_hud = get_tree().get_first_node_in_group("hud")
	return _hud


func _surface_below(grid_pos: Vector3i) -> String:
	var under := get_voxel_at(grid_pos - Vector3i(0, 1, 0))
	if under and under.has_meta("voxel_id"):
		return str(under.get_meta("voxel_id"))
	return ""


## Places a voxel. `free_placement` skips the inventory cost and the player notification
## (quest staging, world generation). Returns true when a voxel was created.
func place_voxel(grid_pos: Vector3i, voxel_type: VoxelType, free_placement: bool = false) -> bool:
	if not voxel_type or get_voxel_at(grid_pos) != null:
		return false
	_init_defaults()
	var editor := Engine.is_editor_hint()
	var drop_id := voxel_type.item_drop_id if voxel_type.item_drop_id != "" else voxel_type.id

	if not free_placement and not infinite_building and not editor:
		var hud := _get_hud()
		if hud and drop_id != "" and not hud.use_item(drop_id, 1):
			EventBus.toast_requested.emit("🎒 مفيش معاك %s كفاية" % ItemRegistry.display_name(ItemRegistry.resolve_id(drop_id)), "warning")
			return false

	var voxel_instance := StaticBody3D.new()
	voxel_instance.name = "%s_%d_%d_%d" % [voxel_type.id, grid_pos.x, grid_pos.y, grid_pos.z]
	voxel_instance.position = grid_to_world(grid_pos)
	voxel_instance.set_meta("voxel_pos", grid_pos)
	voxel_instance.set_meta("voxel_id", voxel_type.id)
	voxel_instance.set_meta("item_drop_id", drop_id)
	voxel_instance.set_meta("hardness", voxel_type.hardness)
	voxel_instance.set_meta("voxel_type", voxel_type)

	var mesh_node := MeshInstance3D.new()
	mesh_node.name = "MeshInstance3D"
	mesh_node.mesh = voxel_type.mesh if voxel_type.mesh else default_box_mesh
	if voxel_type.material:
		mesh_node.material_override = voxel_type.material
	voxel_instance.add_child(mesh_node)

	var collision_node := CollisionShape3D.new()
	collision_node.name = "CollisionShape3D"
	collision_node.shape = default_box_shape
	voxel_instance.add_child(collision_node)

	add_child(voxel_instance)
	if editor and get_tree() and get_tree().edited_scene_root:
		voxel_instance.owner = get_tree().edited_scene_root
		mesh_node.owner = get_tree().edited_scene_root
		collision_node.owner = get_tree().edited_scene_root

	active_voxels[grid_pos] = voxel_instance
	voxel_placed.emit(voxel_type.id, grid_pos)
	if not editor and not free_placement:
		block_placed.emit(voxel_instance, voxel_type.id, _surface_below(grid_pos), grid_pos)
	return true


## Removes a voxel without dropping an item (quest teardown).
func remove_voxel(grid_pos: Vector3i) -> void:
	var node := get_voxel_at(grid_pos)
	active_voxels.erase(grid_pos)
	if node:
		node.queue_free()


## Player prop placement (costs one item unless `is_world_gen`).
func spawn_prop(prop_scene: PackedScene, spawn_world_pos: Vector3, required_item_id: String = "palm_wood", is_world_gen: bool = false) -> bool:
	if not prop_scene:
		push_warning("[VoxelManager] spawn_prop called without a scene")
		return false
	var editor := Engine.is_editor_hint()
	if not infinite_building and not editor and not is_world_gen:
		var hud := _get_hud()
		if hud and not hud.use_item(required_item_id, 1):
			EventBus.toast_requested.emit("🎒 مفيش معاك %s كفاية" % ItemRegistry.display_name(ItemRegistry.resolve_id(required_item_id)), "warning")
			return false

	var prop_instance := prop_scene.instantiate() as Node3D
	prop_instance.position = spawn_world_pos
	prop_instance.set_meta("is_prop", true)
	prop_instance.set_meta("item_drop_id", required_item_id)
	prop_instance.set_meta("entity_id", required_item_id)
	prop_instance.set_meta("hardness", 2)
	register_prop(prop_instance)

	var parent_node: Node = get_tree().current_scene if get_tree().current_scene else get_tree().edited_scene_root
	if parent_node:
		if editor:
			parent_node.add_child(prop_instance)
			prop_instance.owner = get_tree().edited_scene_root
		else:
			parent_node.add_child(prop_instance)

	if not editor and not is_world_gen:
		var grid_pos := world_to_grid(spawn_world_pos)
		block_placed.emit(prop_instance, required_item_id, _surface_below(grid_pos), grid_pos)
	return true


## Tags every collision body of a prop so ray hits resolve to the prop root.
func register_prop(root_prop: Node) -> void:
	_setup_prop_collisions(root_prop, root_prop)


func _setup_prop_collisions(node: Node, root_prop: Node) -> void:
	for child in node.get_children():
		if child is CollisionObject3D:
			child.set_meta("root_prop", root_prop)
			if root_prop.has_meta("entity_id"):
				child.set_meta("entity_id", root_prop.get_meta("entity_id"))
			elif root_prop.has_meta("item_drop_id"):
				child.set_meta("entity_id", root_prop.get_meta("item_drop_id"))
		_setup_prop_collisions(child, root_prop)


func damage_prop(prop_node: Node, damage: int = 1) -> void:
	if not prop_node or not is_instance_valid(prop_node):
		return
	if prop_node.has_meta("indestructible"):
		EventBus.toast_requested.emit("🛡️ ده جزء من المهمة، مينفعش يتكسر", "info")
		return
	var hardness := int(prop_node.get_meta("hardness", 2)) - damage
	if hardness > 0:
		prop_node.set_meta("hardness", hardness)
		return
	var item_drop_id := ""
	if prop_node.has_method("_determine_drop_id"):
		item_drop_id = prop_node._determine_drop_id()
	elif str(prop_node.get_meta("entity_id", "")) != "":
		item_drop_id = str(prop_node.get_meta("entity_id"))
	elif str(prop_node.get_meta("item_drop_id", "")) != "":
		item_drop_id = str(prop_node.get_meta("item_drop_id"))
	elif prop_node.scene_file_path != "":
		item_drop_id = prop_node.scene_file_path.get_file().get_basename().to_lower()
	else:
		item_drop_id = prop_node.name.to_lower()
	var prop_id := prop_node.name.to_lower()
	var grid := world_to_grid((prop_node as Node3D).global_position) if prop_node is Node3D else Vector3i.ZERO
	prop_node.queue_free()
	voxel_mined.emit(prop_id, item_drop_id, grid)


func damage_voxel(grid_pos: Vector3i, damage: int = 1) -> void:
	var voxel_node := get_voxel_at(grid_pos)
	if voxel_node == null:
		active_voxels.erase(grid_pos)
		return
	if voxel_node.has_meta("indestructible"):
		return
	var hardness := float(voxel_node.get_meta("hardness", 1)) - damage
	if hardness > 0:
		voxel_node.set_meta("hardness", hardness)
		return
	var voxel_id := str(voxel_node.get_meta("voxel_id", ""))
	var item_drop_id := str(voxel_node.get_meta("item_drop_id", voxel_id))
	if item_drop_id == "":
		item_drop_id = voxel_id
	active_voxels.erase(grid_pos)
	voxel_node.queue_free()
	voxel_mined.emit(voxel_id, item_drop_id, grid_pos)
