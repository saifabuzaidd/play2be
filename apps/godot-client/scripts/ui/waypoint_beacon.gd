class_name WaypointBeacon
extends Node3D
## 3D waypoint: translucent light pillar + ground ring + bobbing chevron.
## Built procedurally from primitive meshes (no new assets). Moves with a tween to each new
## objective target; animation runs only while visible.

const PILLAR_HEIGHT := 14.0

var _pillar: MeshInstance3D
var _ring: MeshInstance3D
var _chevron: MeshInstance3D
var _light: OmniLight3D
var _pillar_mat: StandardMaterial3D
var _accent_mat: StandardMaterial3D
var _move_tween: Tween
var _time: float = 0.0


func _ready() -> void:
	_pillar_mat = StandardMaterial3D.new()
	_pillar_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_pillar_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_pillar_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	_pillar_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	_accent_mat = StandardMaterial3D.new()
	_accent_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_accent_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_accent_mat.cull_mode = BaseMaterial3D.CULL_DISABLED

	var cyl := CylinderMesh.new()
	cyl.top_radius = 0.28
	cyl.bottom_radius = 0.45
	cyl.height = PILLAR_HEIGHT
	cyl.radial_segments = 16
	cyl.rings = 1
	cyl.cap_top = false
	cyl.cap_bottom = false
	_pillar = _make_mesh("Pillar", cyl, _pillar_mat)
	_pillar.position.y = PILLAR_HEIGHT * 0.5

	var torus := TorusMesh.new()
	torus.inner_radius = 0.9
	torus.outer_radius = 1.15
	torus.rings = 24
	torus.ring_segments = 8
	_ring = _make_mesh("Ring", torus, _accent_mat)
	_ring.position.y = 0.08

	var prism := PrismMesh.new()
	prism.size = Vector3(0.9, 0.7, 0.25)
	_chevron = _make_mesh("Chevron", prism, _accent_mat)
	_chevron.rotation_degrees.z = 180.0  # point down at the target

	_light = OmniLight3D.new()
	_light.omni_range = 5.0
	_light.light_energy = 1.2
	_light.shadow_enabled = false
	_light.position.y = 1.5
	add_child(_light)

	set_color(Color(0.4, 0.75, 1.0))
	visible = false
	set_process(false)


func _make_mesh(node_name: String, mesh: Mesh, mat: Material) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.name = node_name
	mi.mesh = mesh
	mi.material_override = mat
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(mi)
	return mi


func set_color(color: Color) -> void:
	_pillar_mat.albedo_color = Color(color.r, color.g, color.b, 0.22)
	_accent_mat.albedo_color = Color(color.r, color.g, color.b, 0.9)
	_light.light_color = color


func move_to(target: Vector3, color: Color = Color(0.4, 0.75, 1.0)) -> void:
	set_color(color)
	if _move_tween and _move_tween.is_valid():
		_move_tween.kill()
	if not visible:
		global_position = target
		visible = true
		scale = Vector3(0.2, 0.2, 0.2)
		_move_tween = create_tween().set_trans(Tween.TRANS_BACK).set_ease(Tween.EASE_OUT)
		_move_tween.tween_property(self, "scale", Vector3.ONE, 0.35)
	else:
		_move_tween = create_tween().set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_IN_OUT)
		_move_tween.tween_property(self, "global_position", target, 0.6)
	set_process(true)


func hide_beacon() -> void:
	if _move_tween and _move_tween.is_valid():
		_move_tween.kill()
	visible = false
	set_process(false)


func _process(delta: float) -> void:
	_time += delta
	_chevron.position.y = 2.6 + sin(_time * 3.0) * 0.25
	_chevron.rotation.y = _time * 1.5
	var pulse := 1.0 + sin(_time * 4.0) * 0.08
	_ring.scale = Vector3(pulse, 1.0, pulse)
