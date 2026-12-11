extends Node3D

@export_group("🗺️ حدود الخريطة والتوزيع (180x180)")
@export var map_min: Vector2 = Vector2(-90, -90)
@export var map_max: Vector2 = Vector2(90, 90)
@export var main_chains_count: int = 20              # عدد السلاسل والتجمعات الجبلية
@export var points_per_chain: int = 5
@export var grid_size: float = 1.0

@export_group("🏰 مناطق الأمان (إبعاد أكثر من 60 متر)")
@export var center_clear_radius: float = 60.0       # حظر الجبال على مسافة 60 متر من المركز
@export var edge_margin: float = 10.0               # مسافة الأمان عن أطراف الخريطة

@export_group("📁 مسار تعريفات المعادن (VoxelType Resources)")
@export_dir var definitions_dir_path: String = "res://prefabs/voxels/"

@export_group("⚡ إعدادات أداء التصادم الفيزيائي")
@export var physics_activation_radius: float = 16.0 # نطاق التصادم القريب من اللاعب
@export var player_node: Node3D                    # اسحب عقدة اللاعب هنا أو سيتم اكتشافه تلقائياً

# 1. شبكة بيانات العالم الكامل في الذاكرة (CPU Grid Data)
var voxel_grid: Dictionary = {}

# 2. المكعبات الخارجية المكشوفة فقط
var exposed_voxels: Dictionary = {}

# 3. الأجسام الفيزيائية (StaticBody3D) النشطة حالياً القريبة من اللاعب
var active_physics_bodies: Dictionary = {}

# 4. قائمة VoxelType المحملة من مجلد Definitions (مرتبة حسب الصلابة)
var loaded_voxel_types: Array[VoxelType] = []
var surface_sand_types: Array[VoxelType] = []
var surface_silt_types: Array[VoxelType] = []

# عقدة حاوية لمجسمات العرض البصري MultiMesh
var multimesh_container: Node3D = null

const NEIGHBORS: Array[Vector3i] = [
	Vector3i(1, 0, 0), Vector3i(-1, 0, 0),
	Vector3i(0, 1, 0), Vector3i(0, -1, 0),
	Vector3i(0, 0, 1), Vector3i(0, 0, -1)
]

var default_box_mesh: BoxMesh
var default_box_shape: BoxShape3D

var ridge_noise = FastNoiseLite.new()
var mineral_noise = FastNoiseLite.new()
var surface_noise = FastNoiseLite.new()

var last_player_grid_pos: Vector3i = Vector3i(9999, 9999, 9999)

## Performance: exposed voxels indexed by chunk (proximity physics scans only nearby chunks)
## and by type (mining rebuilds only the affected MultiMeshes instead of all of them).
const CHUNK_SIZE := 8
var chunk_index: Dictionary = {}       # Vector3i chunk -> {gpos: true}
var exposed_by_type: Dictionary = {}   # VoxelType -> {gpos: true}
var type_mm_nodes: Dictionary = {}     # VoxelType -> MultiMeshInstance3D
var _vm: Node = null

func _ready() -> void:
	set_process(false)
	await get_tree().process_frame
	_init_defaults()
	_load_voxel_definitions()
	_setup_noise()

	_generate_mountain_grid_data()
	_extract_exposed_shell()
	_render_visual_multimeshes()
	_connect_to_voxel_manager()
	_connect_to_player()

## Event-driven: the player emits position_changed (throttled), no per-frame polling here.
func _connect_to_player() -> void:
	if not is_instance_valid(player_node):
		player_node = get_tree().get_first_node_in_group("player") as Node3D
	if not is_instance_valid(player_node):
		return
	if player_node.has_signal("position_changed") and not player_node.is_connected("position_changed", _on_player_moved):
		player_node.connect("position_changed", _on_player_moved)
	_on_player_moved(player_node.global_position)

func _on_player_moved(pos: Vector3) -> void:
	var p_grid := Vector3i(roundi(pos.x / grid_size), roundi(pos.y / grid_size), roundi(pos.z / grid_size))
	if p_grid != last_player_grid_pos:
		last_player_grid_pos = p_grid
		_update_proximity_physics(p_grid)

func _chunk_of(gpos: Vector3i) -> Vector3i:
	return Vector3i(floori(float(gpos.x) / CHUNK_SIZE), floori(float(gpos.y) / CHUNK_SIZE), floori(float(gpos.z) / CHUNK_SIZE))

func _index_exposed(gpos: Vector3i, v_type: VoxelType) -> void:
	exposed_voxels[gpos] = v_type
	var c := _chunk_of(gpos)
	if not chunk_index.has(c):
		chunk_index[c] = {}
	chunk_index[c][gpos] = true
	if not exposed_by_type.has(v_type):
		exposed_by_type[v_type] = {}
	exposed_by_type[v_type][gpos] = true

func _unindex_exposed(gpos: Vector3i) -> void:
	var v_type: Variant = exposed_voxels.get(gpos)
	exposed_voxels.erase(gpos)
	var c := _chunk_of(gpos)
	if chunk_index.has(c):
		chunk_index[c].erase(gpos)
	if v_type != null and exposed_by_type.has(v_type):
		exposed_by_type[v_type].erase(gpos)

func _init_defaults() -> void:
	default_box_mesh = BoxMesh.new()
	default_box_mesh.size = Vector3(grid_size, grid_size, grid_size)

	default_box_shape = BoxShape3D.new()
	default_box_shape.size = Vector3(grid_size, grid_size, grid_size)

# ==============================================================================
# 📂 1. تحميل وترتيب VoxelType وفصل أنواع السطح (الرمل والطمي)
# ==============================================================================
func _load_voxel_definitions() -> void:
	loaded_voxel_types.clear()
	surface_sand_types.clear()
	surface_silt_types.clear()

	for voxel_id in ItemRegistry.voxel_ids():
		var res = ResourceLoader.load(ItemRegistry.resource_path(voxel_id))
		if res is VoxelType:
			loaded_voxel_types.append(res)
	loaded_voxel_types.sort_custom(func(a: VoxelType, b: VoxelType): 
		var h_a = a.hardness if "hardness" in a else 0.0
		var h_b = b.hardness if "hardness" in b else 0.0
		return h_a < h_b
	)

	# تصنيف أنواع السطح (الرمل والطمي) بناءً على معرف المورد أو اسمه
	for v in loaded_voxel_types:
		var check_str = (str(v.id) + "_" + v.resource_path).to_lower()
		if "sand" in check_str or "رمل" in check_str:
			surface_sand_types.append(v)
		elif "silt" in check_str or "clay" in check_str or "dirt" in check_str or "طمي" in check_str or "تربة" in check_str:
			surface_silt_types.append(v)

	# احتياطي في حال عدم وجود مسميات مطابقة
	if surface_sand_types.is_empty() and not loaded_voxel_types.is_empty():
		surface_sand_types.append(loaded_voxel_types[0])
	if surface_silt_types.is_empty() and loaded_voxel_types.size() > 1:
		surface_silt_types.append(loaded_voxel_types[1])
	elif surface_silt_types.is_empty() and not loaded_voxel_types.is_empty():
		surface_silt_types.append(loaded_voxel_types[0])

	print("✅ [Definitions]: تم تحميل %d نوع VoxelType بنجاح! (أنواع السطح: %d رمل، %d طمي)" % [loaded_voxel_types.size(), surface_sand_types.size(), surface_silt_types.size()])

func _setup_noise() -> void:
	var master_seed = randi()
	ridge_noise.seed = master_seed
	ridge_noise.noise_type = FastNoiseLite.TYPE_SIMPLEX_SMOOTH
	ridge_noise.fractal_type = FastNoiseLite.FRACTAL_RIDGED
	ridge_noise.frequency = 0.045

	mineral_noise.seed = master_seed + 100
	mineral_noise.frequency = 0.08

	# ضوضاء خاصة لتوزيع الرمال والطمي في بقع طبيعية على السطح
	surface_noise.seed = master_seed + 200
	surface_noise.noise_type = FastNoiseLite.TYPE_SIMPLEX
	surface_noise.frequency = 0.1

# ==============================================================================
# 🧠 2. توليد السلاسل والجبال بعيدة عن المركز (>60m)
# ==============================================================================
func _generate_mountain_grid_data() -> void:
	var terrain_node = _find_terrain3d_node(get_tree().current_scene)
	var space_state = get_world_3d().direct_space_state if get_world_3d() else null

	var map_center = (map_min + map_max) * 0.5
	var map_half_size = (map_max.x - map_min.x) * 0.5

	# ضمان البداية من مسافة أكبر من 60 متراً عن المنتصف
	var min_dist = center_clear_radius + 5.0
	var max_dist = max(min_dist + 4.0, map_half_size - edge_margin - 8.0)

	for c in range(main_chains_count):
		var angle = randf_range(0, TAU)
		var start_dist = randf_range(min_dist, max_dist)
		var start_p = map_center + Vector2(cos(angle), sin(angle)) * start_dist

		var outward_dir = (start_p - map_center).normalized()
		var current_heading = outward_dir.rotated(randf_range(-PI * 0.4, PI * 0.4))
		var curve_speed = randf_range(-0.15, 0.15)

		var style_type = c % 3

		var chain_points: Array[Vector2] = []
		var current_p = start_p
		chain_points.append(current_p)

		var step_length = randf_range(7.0, 11.0)
		for p in range(points_per_chain):
			current_heading = current_heading.rotated(curve_speed + randf_range(-0.06, 0.06))
			current_p += current_heading * step_length
			chain_points.append(current_p)

		var total_segments = chain_points.size() - 1
		for i in range(total_segments):
			var p1 = chain_points[i]
			var p2 = chain_points[i + 1]
			var steps = max(1, int(p1.distance_to(p2) / 2.0))

			for s in range(steps + 1):
				var center = p1.lerp(p2, float(s) / float(steps))
				
				var global_progress = float(i * steps + s) / float(total_segments * steps)
				var height_taper = sin(global_progress * PI)

				var radius: int = 35
				var max_h: int = 77

				match style_type:
					0: # قمم حادة
						radius = randi_range(6, 8)
						max_h = int(lerp(7.0, 15.0, height_taper) + randf_range(-1, 2))
					1: # كتل عريضة
						radius = randi_range(12, 18)
						max_h = int(lerp(6.0, 12.0, height_taper) + randf_range(-1, 1))
					2: # تلال صخرية
						radius = randi_range(8, 12)
						max_h = int(lerp(5.0, 10.0, height_taper) + randf_range(-2, 2))

				_fill_grid_sphere(center, radius, max_h, terrain_node, space_state, map_center, style_type)

func _fill_grid_sphere(center: Vector2, radius: int, max_h: int, terrain_node: Node, space_state: PhysicsDirectSpaceState3D, map_center: Vector2, style_type: int) -> void:
	var cx = int(center.x)
	var cz = int(center.y)

	for rx in range(-radius, radius + 1):
		for rz in range(-radius, radius + 1):
			var dist = Vector2(rx, rz).length()
			if dist <= radius:
				var pos_2d = Vector2(cx + rx, cz + rz)

				# حماية مؤكدة: إبعاد كامل عن منتصف الخريطة (> 60م) والأطراف
				if (pos_2d - map_center).length() < center_clear_radius:
					continue
				if pos_2d.x < (map_min.x + edge_margin) or pos_2d.x > (map_max.x - edge_margin):
					continue
				if pos_2d.y < (map_min.y + edge_margin) or pos_2d.y > (map_max.y - edge_margin):
					continue

				var falloff = 1.0 - smoothstep(0.0, 1.0, dist / float(radius))
				var noise_multiplier = 4.0 if style_type == 0 else 2.5
				var calc_h = int((falloff * max_h) + ridge_noise.get_noise_2d(cx + rx, cz + rz) * noise_multiplier)

				if calc_h > 0:
					var world_x = (cx + rx) * grid_size
					var world_z = (cz + rz) * grid_size
					var base_y = _get_ground_height(terrain_node, space_state, world_x, world_z)
					
					# التثبيت الدقيق فوق سطح الأرض مباشرة دون انغراس
					var base_gy = int(ceil(base_y / grid_size))

					for ry in range(0, calc_h):
						var gpos = Vector3i(cx + rx, base_gy + ry, cz + rz)
						var v_type = _select_voxel_type(ry, calc_h, world_x, (base_gy + ry) * grid_size, world_z)
						if v_type:
							voxel_grid[gpos] = v_type

# ==============================================================================
# 💎 اختيار نوع المكعب (دمج الرمل والطمي للسطح + معادن الجوف)
# ==============================================================================
func _select_voxel_type(height_index: int, total_height: int, x: float, y: float, z: float) -> VoxelType:
	if loaded_voxel_types.is_empty(): return null

	var depth_from_top = (total_height - 1) - height_index

	# 1. الطبقة الخارجية/السطحية (أعلى 1 إلى 2 مكعب): دمج بين الرمل (أغلبية ~75%) والطمي (~25%)
	if depth_from_top <= 1:
		var s_noise = surface_noise.get_noise_2d(x, z)
		# النويز يعطي بقع رملية واسعة وبقع طمي متفرقة بشكل طبيعي
		if s_noise > -0.28:
			return surface_sand_types.pick_random() if not surface_sand_types.is_empty() else loaded_voxel_types[0]
		else:
			return surface_silt_types.pick_random() if not surface_silt_types.is_empty() else loaded_voxel_types[0]

	# 2. طبقات جوف الجبل: تتدرج الصلابة والمعادن حسب العمق وعروق Noise
	var total_types = loaded_voxel_types.size()
	if total_types == 1: return loaded_voxel_types[0]

	var inner_depth_ratio = float(depth_from_top) / float(max(1, total_height - 1))
	var n = mineral_noise.get_noise_3d(x, y, z)
	var noise_factor = clamp((n + 1.0) * 0.5, 0.0, 1.0)

	var target_ratio = clamp((inner_depth_ratio * 0.75) + (noise_factor * 0.25), 0.0, 0.99)
	var index = int(target_ratio * total_types)

	return loaded_voxel_types[clamp(index, 0, total_types - 1)]

func _extract_exposed_shell() -> void:
	exposed_voxels.clear()
	chunk_index.clear()
	exposed_by_type.clear()
	for gpos in voxel_grid.keys():
		if _is_voxel_exposed(gpos):
			_index_exposed(gpos, voxel_grid[gpos])

func _is_voxel_exposed(gpos: Vector3i) -> bool:
	for offset in NEIGHBORS:
		if not voxel_grid.has(gpos + offset):
			return true
	return false

# ==============================================================================
# 🎨 3. الرسم البصري التفاعلي (MultiMesh)
# ==============================================================================
func _render_visual_multimeshes() -> void:
	if is_instance_valid(multimesh_container):
		remove_child(multimesh_container)
		multimesh_container.queue_free()

	multimesh_container = Node3D.new()
	multimesh_container.name = "MultiMeshContainer"
	add_child(multimesh_container)
	type_mm_nodes.clear()
	for v_type in exposed_by_type.keys():
		_rebuild_type_multimesh(v_type)

## Rebuilds the MultiMesh of a single voxel type (called once per type at startup and only for
## the affected types when a voxel is mined).
func _rebuild_type_multimesh(v_type: VoxelType) -> void:
	var cells: Dictionary = exposed_by_type.get(v_type, {})
	var mm_inst: MultiMeshInstance3D = type_mm_nodes.get(v_type)
	if mm_inst == null:
		mm_inst = MultiMeshInstance3D.new()
		mm_inst.name = "MultiMesh_" + str(v_type.id)
		if v_type.material:
			mm_inst.material_override = v_type.material
		multimesh_container.add_child(mm_inst)
		type_mm_nodes[v_type] = mm_inst
	var mm := MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.mesh = v_type.mesh if v_type.mesh else default_box_mesh
	mm.instance_count = cells.size()
	var i := 0
	for gpos in cells:
		mm.set_instance_transform(i, Transform3D(Basis(), Vector3(gpos) * grid_size))
		i += 1
	mm_inst.multimesh = mm
	mm_inst.visible = cells.size() > 0

# ==============================================================================
# ⚙️ 4. التصادم الفيزيائي الفائق السرعة
# ==============================================================================
func _update_proximity_physics(player_grid_pos: Vector3i) -> void:
	var rad_in_grid = int(physics_activation_radius / grid_size)
	var rad_sq = rad_in_grid * rad_in_grid
	var current_needed_keys: Dictionary = {}

	var c_min := _chunk_of(player_grid_pos - Vector3i(rad_in_grid, rad_in_grid, rad_in_grid))
	var c_max := _chunk_of(player_grid_pos + Vector3i(rad_in_grid, rad_in_grid, rad_in_grid))
	for cx in range(c_min.x, c_max.x + 1):
		for cy in range(c_min.y, c_max.y + 1):
			for cz in range(c_min.z, c_max.z + 1):
				var cells: Variant = chunk_index.get(Vector3i(cx, cy, cz))
				if cells == null:
					continue
				for gpos in cells:
					var diff: Vector3i = gpos - player_grid_pos
					if (diff.x * diff.x + diff.y * diff.y + diff.z * diff.z) <= rad_sq:
						current_needed_keys[gpos] = true

	var to_remove = []
	for gpos in active_physics_bodies.keys():
		if not current_needed_keys.has(gpos):
			to_remove.append(gpos)

	for gpos in to_remove:
		_destroy_physics_body(gpos)

	for gpos in current_needed_keys.keys():
		if not active_physics_bodies.has(gpos):
			_spawn_physics_body(gpos, exposed_voxels[gpos])

func _spawn_physics_body(grid_pos: Vector3i, v_type: VoxelType) -> void:
	var body = StaticBody3D.new()
	body.name = "voxel_" + str(grid_pos.x) + "_" + str(grid_pos.y) + "_" + str(grid_pos.z)
	body.position = Vector3(grid_pos) * grid_size

	var drop_id = v_type.item_drop_id if ("item_drop_id" in v_type and v_type.item_drop_id != "") else v_type.id
	body.set_meta("voxel_pos", grid_pos)
	body.set_meta("voxel_id", v_type.id)
	body.set_meta("item_drop_id", drop_id)
	body.set_meta("hardness", v_type.hardness if "hardness" in v_type else 1.0)
	body.set_meta("voxel_type", v_type)

	var col_node = CollisionShape3D.new()
	col_node.name = "CollisionShape3D"
	col_node.shape = default_box_shape
	body.add_child(col_node)

	add_child(body)
	active_physics_bodies[grid_pos] = body

	var vm = _get_vm()
	if vm and "active_voxels" in vm:
		vm.active_voxels[grid_pos] = body

func _get_vm() -> Node:
	if not is_instance_valid(_vm):
		_vm = get_tree().get_first_node_in_group("voxel_manager")
	return _vm

func _destroy_physics_body(grid_pos: Vector3i) -> void:
	if active_physics_bodies.has(grid_pos):
		var body = active_physics_bodies[grid_pos]
		active_physics_bodies.erase(grid_pos)

		var vm = _get_vm()
		if vm and "active_voxels" in vm and vm.active_voxels.get(grid_pos) == body:
			vm.active_voxels.erase(grid_pos)

		if is_instance_valid(body):
			body.queue_free()

# ==============================================================================
# ⛏️ 5. الحفر والتدمير الديناميكي
# ==============================================================================
func _connect_to_voxel_manager() -> void:
	var vm = get_tree().get_first_node_in_group("voxel_manager")
	if vm and vm.has_signal("voxel_mined"):
		if not vm.voxel_mined.is_connected(_on_voxel_mined):
			vm.voxel_mined.connect(_on_voxel_mined)

func _on_voxel_mined(_voxel_id: String, _drop_id: String, grid_pos: Vector3i) -> void:
	mine_voxel(grid_pos)

func mine_voxel(grid_pos: Vector3i) -> void:
	if not voxel_grid.has(grid_pos): return

	var affected := {voxel_grid[grid_pos]: true}
	voxel_grid.erase(grid_pos)
	_unindex_exposed(grid_pos)
	_destroy_physics_body(grid_pos)

	for offset in NEIGHBORS:
		var n_pos = grid_pos + offset
		if voxel_grid.has(n_pos) and not exposed_voxels.has(n_pos) and _is_voxel_exposed(n_pos):
			_index_exposed(n_pos, voxel_grid[n_pos])
			affected[voxel_grid[n_pos]] = true

	for v_type in affected:
		_rebuild_type_multimesh(v_type)

	if is_instance_valid(player_node):
		_update_proximity_physics(last_player_grid_pos)

# ==============================================================================
# 🎯 حساب ارتفاع الأرض الدقيق
# ==============================================================================
func _get_ground_height(terrain_node: Node, space_state: PhysicsDirectSpaceState3D, x: float, z: float) -> float:
	# 1. الاستعلام المباشر من عقدة Terrain3D إذا كانت موجودة
	if is_instance_valid(terrain_node) and terrain_node.has_method("get_height"):
		var h: float = terrain_node.get_height(Vector3(x, 0.0, z))
		if not is_nan(h): return h

	# 2. الاستعلام عبر الشعاع الضوئي (Raycast) الموجه للأسفل حصراً نحو طبقة البيئة/الأرض
	if space_state:
		var query = PhysicsRayQueryParameters3D.create(Vector3(x, 2000.0, z), Vector3(x, -500.0, z))
		query.collision_mask = 1 # استهداف طبقة التضاريس الأساسية حصراً
		var res = space_state.intersect_ray(query)
		if res.has("position"):
			return res["position"].y

	return 0.0

func _find_terrain3d_node(root: Node) -> Node:
	if not is_instance_valid(root): return null
	var stack = [root]
	while not stack.is_empty():
		var node = stack.pop_back()
		if is_instance_valid(node):
			if node.get_class() == "Terrain3D" or "Terrain3D" in node.name or "terrain" in node.name.to_lower():
				return node
			for child in node.get_children():
				if is_instance_valid(child):
					stack.append(child)
	return null
