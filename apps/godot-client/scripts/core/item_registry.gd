class_name ItemRegistry
extends RefCounted
## Canonical registry of the 39 Play2Be assets (30 props + 9 voxels).
## Data comes from packages/contracts/prefab_registry.json at runtime (lower-case canonical IDs).

## Loaded once from res://data/contracts/prefab_registry.json (synced from packages/contracts).
static var VOXEL_IDS: Array[String] = []
static var PROP_IDS: Array[String] = []
static var WHITELIST_IDS: Array[String] = []
static var DISPLAY_NAMES: Dictionary = {}
static var RESOURCE_PATHS: Dictionary = {}
static var _loaded := false


static func _ensure_loaded() -> void:
	if _loaded:
		return
	_loaded = true
	var reg := ContractLoader.load_contract("prefab_registry.json")
	for e in reg.get("props", []):
		PROP_IDS.append(str(e["id"]))
		RESOURCE_PATHS[str(e["id"])] = str(e.get("resource_path", ""))
		DISPLAY_NAMES[str(e["id"])] = str(e.get("display_name_ar", e["id"]))
	for e in reg.get("voxels", []):
		VOXEL_IDS.append(str(e["id"]))
		RESOURCE_PATHS[str(e["id"])] = str(e.get("resource_path", ""))
		DISPLAY_NAMES[str(e["id"])] = str(e.get("display_name_ar", e["id"]))
	WHITELIST_IDS.append_array(PROP_IDS)
	WHITELIST_IDS.append_array(VOXEL_IDS)
	if WHITELIST_IDS.size() != 39:
		push_error("[ItemRegistry] prefab_registry.json must define 30 props + 9 voxels (got %d)" % WHITELIST_IDS.size())


## res:// path of a canonical prop scene or voxel definition ("" when unknown).
static func resource_path(item_id: String) -> String:
	_ensure_loaded()
	return str(RESOURCE_PATHS.get(item_id, ""))


static func voxel_ids() -> Array[String]:
	_ensure_loaded()
	return VOXEL_IDS


static func prop_ids() -> Array[String]:
	_ensure_loaded()
	return PROP_IDS


static func whitelist_ids() -> Array[String]:
	_ensure_loaded()
	return WHITELIST_IDS


static var _trailing_regex: RegEx = null
static var _resolve_cache: Dictionary = {}


## Contract normalisation: lower-case, no folder/extension, no _voxel/_prop suffix.
## Underscores inside the name are preserved (crops_dirtSingle.tscn -> crops_dirtsingle).
static func normalize_id(raw_id: String) -> String:
	var clean := raw_id.strip_edges().get_file().get_basename().to_lower()
	if clean.ends_with("_voxel"):
		clean = clean.substr(0, clean.length() - 6)
	elif clean.ends_with("_prop"):
		clean = clean.substr(0, clean.length() - 5)
	return clean


## Strict whitelist lookup. Returns the canonical ID or "" when the asset is not one of the 39.
static func canonical(raw_id: Variant) -> String:
	if raw_id == null:
		return ""
	_ensure_loaded()
	var key := normalize_id(str(raw_id))
	if key == "":
		return ""
	if VOXEL_IDS.has(key) or PROP_IDS.has(key):
		return key
	return ""


static func is_voxel(item_id: String) -> bool:
	_ensure_loaded()
	return VOXEL_IDS.has(item_id)


static func is_prop(item_id: String) -> bool:
	_ensure_loaded()
	return PROP_IDS.has(item_id)


static func display_name(item_id: String) -> String:
	_ensure_loaded()
	return str(DISPLAY_NAMES.get(item_id, item_id))


## Lenient resolver for runtime nodes (instanced scenes carry suffixes such as "_6", "@StaticBody3D@17").
## Results are memoised; the RegEx is compiled once.
static func resolve_id(target: Variant) -> String:
	if not target:
		return ""
	var raw_name: String = ""
	if target is Node:
		var node: Node = target
		if node.has_meta("item_drop_id") and str(node.get_meta("item_drop_id")).strip_edges() != "":
			raw_name = str(node.get_meta("item_drop_id"))
		elif node.has_meta("entity_id") and str(node.get_meta("entity_id")).strip_edges() != "":
			raw_name = str(node.get_meta("entity_id"))
		elif node.scene_file_path != "":
			raw_name = node.scene_file_path.get_file().get_basename()
		else:
			raw_name = node.name
	else:
		raw_name = str(target)

	if _resolve_cache.has(raw_name):
		return _resolve_cache[raw_name]
	var resolved := _resolve_uncached(raw_name)
	if _resolve_cache.size() > 512:
		_resolve_cache.clear()
	_resolve_cache[raw_name] = resolved
	return resolved


static func _resolve_uncached(raw_name: String) -> String:
	var direct := canonical(raw_name)
	if direct != "":
		return direct
	var clean_key := normalize_id(raw_name)
	clean_key = clean_key.replace("_item", "").replace("_block", "").replace("_ore", "").replace("raw_", "")
	if _trailing_regex == null:
		_trailing_regex = RegEx.new()
		_trailing_regex.compile("[_\\d]+$")
	clean_key = _trailing_regex.sub(clean_key, "")

	_ensure_loaded()
	var compact := clean_key.replace("_", "")
	for item_id in WHITELIST_IDS:
		if clean_key == item_id or compact == item_id.replace("_", ""):
			return item_id

	# Keyword fallback for imported models whose node names differ from the canonical IDs.
	if clean_key.contains("paddle"): return "canoe_paddle"
	if clean_key.contains("canoe") or clean_key.contains("boat"): return "canoe"
	if clean_key.contains("campfire_logs") or clean_key.contains("fire_logs"): return "campfire_logs"
	if clean_key.contains("campfire") or clean_key.contains("fire"): return "campfire_bricks"
	if clean_key.contains("dirtsingle") or clean_key.contains("crops_dirt") or clean_key.contains("dirt"): return "crops_dirtsingle"
	if clean_key.contains("carrot") or clean_key.contains("crop"): return "crop_carrot"
	if clean_key.contains("purple"): return "flower_purplea"
	if clean_key.contains("flower_red") or (clean_key.contains("red") and clean_key.contains("flower")): return "flower_reda"
	if clean_key.contains("yellow"): return "flower_yellowa"
	if clean_key.contains("mushroom"): return "mushroom_red"
	if clean_key.contains("plant"): return "plant_flattall"
	if clean_key.contains("desert"): return "palm_desert"
	if clean_key.contains("tree_fall") or clean_key.contains("fall"): return "tree_fall"
	if clean_key.contains("tree_oak") or clean_key.contains("oak"): return "tree_oak"
	if clean_key.contains("voxel_palm") or clean_key.contains("palm"): return "voxel_palm_1"
	if clean_key.contains("tent"): return "tent_detailedopen"
	if clean_key.contains("obelisk") or clean_key.contains("statue"): return "statue_obelisk"
	if clean_key.contains("sign"): return "sign"
	if clean_key.contains("bed"): return "bed"
	if clean_key.contains("bridge"): return "bridge_wood"
	if clean_key.contains("waterfall"): return "cliff_waterfall_rock"
	if clean_key.contains("pot") or clean_key.contains("jar"): return "pot_large"
	if clean_key.contains("fence_gate") or clean_key.contains("gate"): return "fence_gate"
	if clean_key.contains("fence_corner") or clean_key.contains("corner"): return "fence_corner"
	if clean_key.contains("fence") or clean_key.contains("plank"): return "fence_planks"
	if clean_key.contains("smallflatb") or clean_key.contains("small_flat_b"): return "rock_smallflatb"
	if clean_key.contains("smallflata") or clean_key.contains("small_flat_a") or clean_key.contains("smallflat") or clean_key.contains("small_flat"): return "rock_smallflata"
	if clean_key.contains("rock_small") or clean_key.contains("rocksmall"): return "rock_smalla"
	if clean_key.contains("rock_large") or clean_key.contains("rocklarge"): return "rock_largea"
	if clean_key.contains("stone_large") or clean_key.contains("stonelarge"): return "stone_largea"
	if clean_key.contains("lapis"): return "lapis_lazuli"
	if clean_key.contains("clay") or clean_key.contains("silt"): return "clay_silt"
	if clean_key.contains("limestone"): return "limestone"
	if clean_key.contains("basalt"): return "basalt"
	if clean_key.contains("copper"): return "copper"
	if clean_key.contains("iron"): return "iron"
	if clean_key.contains("gold"): return "gold"
	if clean_key.contains("coal"): return "coal"
	if clean_key.contains("sandstone") or clean_key.contains("sand"): return "sandstone"
	return ""
