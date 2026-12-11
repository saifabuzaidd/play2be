extends StaticBody3D
class_name VoxelResource

@export var voxel_type: VoxelType
@export var custom_item_drop_id: String = ""
@export var max_health: int = 3

@onready var mesh_instance: Node3D = $MeshInstance3D if has_node("MeshInstance3D") else self
@onready var hit_particles: GPUParticles3D = $HitParticles if has_node("HitParticles") else null

var current_health: int
var is_broken: bool = false

func _ready() -> void:
	if voxel_type:
		max_health = voxel_type.hardness
	current_health = max_health

func take_hit(damage: int = 1) -> void:
	if is_broken:
		return
	if has_meta("indestructible"):
		var shake := create_tween()
		shake.tween_property(mesh_instance, "rotation_degrees:z", 2.0, 0.05)
		shake.tween_property(mesh_instance, "rotation_degrees:z", 0.0, 0.05)
		EventBus.toast_requested.emit("🛡️ ده جزء من المهمة، مينفعش يتكسر — جرّب [F]", "info")
		return

	current_health -= damage
	
	var tween = create_tween()
	tween.tween_property(mesh_instance, "rotation_degrees:z", 5.0, 0.04)
	tween.tween_property(mesh_instance, "rotation_degrees:z", -5.0, 0.04)
	tween.tween_property(mesh_instance, "rotation_degrees:z", 0.0, 0.04)
	
	if hit_particles:
		hit_particles.restart()
	
	if current_health <= 0:
		break_resource()

func _determine_drop_id() -> String:
	# 1. التحديد المباشر من Properties
	if custom_item_drop_id.strip_edges() != "":
		var res = ItemRegistry.resolve_id(custom_item_drop_id)
		if res != "": return res

	if voxel_type and voxel_type.item_drop_id.strip_edges() != "":
		var res = ItemRegistry.resolve_id(voxel_type.item_drop_id)
		if res != "": return res

	# 2. البحث التراتبي في الشجرة
	var current: Node = self
	while current and not (current is Window):
		var resolved_id = ItemRegistry.resolve_id(current)
		if resolved_id != "":
			return resolved_id
		current = current.get_parent()

	# 3. خيار افتراضي في حال عدم التعرف كلياً
	return "sandstone"

func break_resource() -> void:
	if is_broken:
		return
		
	is_broken = true
	var drop_id = _determine_drop_id()
	var v_id = voxel_type.id if voxel_type else "prop_resource"
	
	var manager = get_tree().get_first_node_in_group("voxel_manager") as VoxelManager
	var grid_pos = Vector3i.ZERO
	
	if manager:
		grid_pos = manager.world_to_grid(global_position)
		manager.voxel_mined.emit(v_id, drop_id, grid_pos)

	if has_node("CollisionShape3D"):
		$CollisionShape3D.set_deferred("disabled", true)
	
	var tween = create_tween()
	tween.tween_property(self, "scale", Vector3.ZERO, 0.15)
	tween.tween_callback(queue_free)
