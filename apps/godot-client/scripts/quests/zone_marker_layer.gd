class_name ZoneMarkerLayer
extends Node3D
## World-space presentation for zone mechanics (SORT_CLASSIFY / SEQUENCE_ORDER / FLOW_CONNECT /
## MEASURE_BALANCE): a flat unshaded ground ring + a billboard Label3D (Cairo font) per zone.
##
## Pooled by zone_id: markers are created once per quest step and only updated afterwards. Rings
## never cast shadows (keeps the shadow-budget optimisations intact). QuestManager calls sync() with
## the active handler's zone_markers() after every gameplay event; sync([]) hides everything.

const FONT_PATH := "res://assets/fonts/cairo_variable.ttf"
const RING_THICKNESS := 0.09
const LABEL_HEIGHT := 2.4

var _markers: Dictionary = {}  # zone_id -> {root, ring, mesh, material, label}
var _font: Font = null


func _ready() -> void:
	top_level = true
	if ResourceLoader.exists(FONT_PATH):
		_font = load(FONT_PATH) as Font


func sync(markers: Array) -> void:
	var seen := {}
	for m in markers:
		var id := str(m.get("zone_id", ""))
		if id == "":
			continue
		seen[id] = true
		var entry: Dictionary = _markers.get(id, {})
		if entry.is_empty():
			entry = _create(id)
			_markers[id] = entry
		_apply(entry, m)
	for id in _markers.keys():
		if not seen.has(id):
			(_markers[id]["root"] as Node3D).visible = false


func clear() -> void:
	for id in _markers:
		(_markers[id]["root"] as Node3D).queue_free()
	_markers.clear()


func visible_count() -> int:
	var n := 0
	for id in _markers:
		if (_markers[id]["root"] as Node3D).visible:
			n += 1
	return n


func get_debug_state() -> Dictionary:
	var labels: Array = []
	for id in _markers:
		var root: Node3D = _markers[id]["root"]
		if root.visible:
			labels.append({"zone_id": id, "label": (_markers[id]["label"] as Label3D).text, "position": root.global_position})
	return {"count": labels.size(), "markers": labels}


func _create(id: String) -> Dictionary:
	var root := Node3D.new()
	root.name = "Zone_%s" % id.validate_node_name()
	add_child(root)
	var mesh := TorusMesh.new()
	mesh.rings = 48
	mesh.ring_segments = 6
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	var ring := MeshInstance3D.new()
	ring.name = "Ring"
	ring.mesh = mesh
	ring.material_override = mat
	ring.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	ring.position = Vector3(0.0, 0.12, 0.0)
	root.add_child(ring)
	var label := Label3D.new()
	label.name = "Label"
	label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	label.no_depth_test = true
	label.fixed_size = false
	label.pixel_size = 0.008
	label.font_size = 56
	label.outline_size = 14
	label.outline_modulate = Color(0.05, 0.07, 0.12, 0.95)
	label.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	label.position = Vector3(0.0, LABEL_HEIGHT, 0.0)
	if _font:
		label.font = _font
	root.add_child(label)
	return {"root": root, "ring": ring, "mesh": mesh, "material": mat, "label": label}


func _apply(entry: Dictionary, m: Dictionary) -> void:
	var root: Node3D = entry["root"]
	var pos: Vector3 = m.get("position", Vector3.ZERO)
	var radius := maxf(0.6, float(m.get("radius", 2.0)))
	var color: Color = m.get("color", Color(0.4, 0.75, 1.0))
	root.visible = true
	root.global_position = pos
	var mesh: TorusMesh = entry["mesh"]
	if not is_equal_approx(mesh.outer_radius, radius + RING_THICKNESS):
		mesh.inner_radius = radius - RING_THICKNESS
		mesh.outer_radius = radius + RING_THICKNESS
	var mat: StandardMaterial3D = entry["material"]
	mat.albedo_color = Color(color.r, color.g, color.b, 0.85)
	var label: Label3D = entry["label"]
	label.text = str(m.get("label", ""))
	label.modulate = color.lerp(Color.WHITE, 0.35)
