class_name WorldBuilder
extends RefCounted

## Resolves canonical quest asset IDs to reusable prop scenes.
## Quest data may use a canonical ID, an asset filename, or a direct res:// path.

static func normalize_id(raw_id: String) -> String:
	var clean := raw_id.get_file().get_basename().to_lower()
	return clean.replace("_voxel", "").replace("_prop", "")

static func resolve_prop_scene_path(entity_id: String) -> String:
	var clean_id := entity_id.strip_edges()
	if clean_id.begins_with("res://"):
		return clean_id if ResourceLoader.exists(clean_id) else ""

	var normalized_id := normalize_id(clean_id)
	for canonical_id in ItemRegistry.prop_ids():
		if normalized_id == canonical_id or normalized_id.replace("_", "") == canonical_id.replace("_", ""):
			var canonical_path: String = ItemRegistry.resource_path(canonical_id)
			return canonical_path if ResourceLoader.exists(canonical_path) else ""

	# Retain a simple fallback for future scenes placed directly under scenes/.
	var scene_file_id := clean_id
	if not scene_file_id.ends_with(".tscn"):
		scene_file_id += ".tscn"
	var possible_paths := ["res://scenes/" + scene_file_id]
	for path in possible_paths:
		if ResourceLoader.exists(path):
			return path
	return ""

static func instantiate_prop(entity_id: String) -> Node3D:
	var scene_path := resolve_prop_scene_path(entity_id)
	if scene_path.is_empty():
		return null

	var packed_scene := load(scene_path) as PackedScene
	if packed_scene == null:
		return null
	return packed_scene.instantiate() as Node3D
