extends Node3D
## MainLevel root. Quest loading is owned exclusively by the GameManager autoload
## (API -> user:// cache -> bundled fallback); this script must not load quests itself,
## otherwise the quest would be staged twice.

## Deprecated: kept only so existing scene data stays valid. Quests are delivered by GameManager.
@export_multiline var quest_json_data: String


func _enter_tree() -> void:
	# The 3D world is a decoupled scene named by worlds/dlc_packs/dlc_manifest.json.
	WorldLoader.load_default_world(self)


func _ready() -> void:
	Engine.max_fps = 60
	# Apply the persisted graphics preset now that the level's light/environment exist.
	GameManager.apply_graphics_preset.call_deferred(GameManager.graphics_preset, false)
