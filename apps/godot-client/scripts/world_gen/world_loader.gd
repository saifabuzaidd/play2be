class_name WorldLoader
extends RefCounted
## Loads the active 3D world named by res://worlds/dlc_packs/dlc_manifest.json.
## Worlds are pure scenery (terrain, props, lighting); they never touch quest logic.

const MANIFEST_PATH := "res://worlds/dlc_packs/dlc_manifest.json"
const FUTURE_MODULATE := Color(0.45, 0.45, 0.5, 0.72)
const DEFAULT_NOTICE_AR := "هذا العالم مخصص للتوسعات المستقبلية وسيُفعّل تلقائياً من المنصة السحابية"
const DEFAULT_BADGE_AR := "توسعة مستقبلية"


static func manifest() -> Dictionary:
	if not FileAccess.file_exists(MANIFEST_PATH):
		return {}
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(MANIFEST_PATH))
	return parsed if parsed is Dictionary else {}


## Returns the scene path of a world that is both active and has a scene, else "".
static func scene_path_for(world_id: String) -> String:
	for w in manifest().get("worlds", []):
		if str(w.get("world_id", "")) == world_id and str(w.get("status", "")) == "active":
			return str(w.get("scene", ""))
	return ""


## Instantiates the default world as the first child of `host`.
static func load_default_world(host: Node) -> Node:
	var world_id := str(manifest().get("default_world_id", ""))
	var path := scene_path_for(world_id)
	if path == "" or not ResourceLoader.exists(path):
		push_error("[WorldLoader] no active world scene for '%s'" % world_id)
		return null
	var packed := load(path) as PackedScene
	if packed == null:
		return null
	var world := packed.instantiate()
	host.add_child(world)
	host.move_child(world, 0)
	EventBus.world_loaded.emit(world_id)
	return world


## World catalog entries: the bundled manifest, overlaid with live status from GET /api/v1/worlds when provided.
static func catalog(remote: Array = []) -> Array:
	var worlds: Array = []
	var remote_by_id: Dictionary = {}
	for r in remote:
		if r is Dictionary:
			remote_by_id[str(r.get("world_id", ""))] = r
	for w in manifest().get("worlds", []):
		if not w is Dictionary:
			continue
		var entry: Dictionary = (w as Dictionary).duplicate(true)
		var live: Dictionary = remote_by_id.get(str(entry.get("world_id", "")), {})
		if not live.is_empty():
			entry["status"] = str(live.get("status", entry.get("status", "coming_soon")))
			if str(live.get("name_ar", "")) != "":
				entry["name_ar"] = str(live.get("name_ar"))
		worlds.append(entry)
	return worlds


static func is_launchable(entry: Dictionary) -> bool:
	return str(entry.get("status", "")) == "active" and str(entry.get("scene", "")) != ""


static func future_notice() -> String:
	return str(manifest().get("future_notice_ar", DEFAULT_NOTICE_AR))


static func future_badge() -> String:
	return str(manifest().get("future_badge_ar", DEFAULT_BADGE_AR))
