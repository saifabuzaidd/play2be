class_name QuestData
extends RefCounted

signal progress_updated(quest: QuestData)
signal completed(quest: QuestData)

var quest_id: String
var subject: String
var grade: String
var type: String # CLASSIFY_HARVEST, MINE_VOXEL, BIOME_SIMULATION, SETTLEMENT_PROXIMITY, GEOMETRY_BOUNDS, DISCOVER_SIGN
var title: String
var description: String
var target_id: String

var validation_data: Dictionary = {}
var rewards: Array = []

var current_amount: int = 0
var required_amount: int = 1
var is_completed: bool = false

# For DISCOVER_SIGN sequence tracking
var current_step_index: int = 0

func _init(dict: Dictionary) -> void:
	quest_id = dict.get("quest_id", dict.get("id", ""))
	subject = dict.get("subject", "")
	grade = dict.get("grade", "")
	type = dict.get("type", dict.get("quest_type", ""))
	title = dict.get("title", "")
	description = dict.get("description", "")
	target_id = dict.get("target_id", "")
	validation_data = dict.get("validation_data", {})
	rewards = dict.get("rewards", [])
	required_amount = dict.get("required_amount", 1)
	
	_setup_requirements()

func _setup_requirements() -> void:
	match type:
		"CLASSIFY_HARVEST", "MINE_VOXEL", "BIOME_SIMULATION", "SETTLEMENT_PROXIMITY":
			required_amount = validation_data.get("required_amount", validation_data.get("amount", required_amount))
		"GEOMETRY_BOUNDS":
			required_amount = validation_data.get("required_perimeter", required_amount)
		"DISCOVER_SIGN":
			var sequence = validation_data.get("sequence_list", [])
			required_amount = sequence.size() if sequence.size() > 0 else validation_data.get("required_amount", required_amount)

func add_progress(amount: int = 1) -> void:
	if is_completed:
		return
		
	current_amount = min(current_amount + amount, required_amount)
	progress_updated.emit(self)
	
	if current_amount >= required_amount:
		complete_quest()

func complete_quest() -> void:
	if is_completed:
		return
	is_completed = true
	completed.emit(self)
