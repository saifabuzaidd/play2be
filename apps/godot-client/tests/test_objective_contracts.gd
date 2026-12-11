extends SceneTree
## Fast deterministic preflight contract test. Run with:
## Godot --headless --path apps/godot-client -s res://tests/test_objective_contracts.gd

var passed := 0
var failed := 0


func _initialize() -> void:
	call_deferred("_run")


func _check(condition: bool, label: String) -> void:
	if condition:
		passed += 1
		print("PASS ", label)
	else:
		failed += 1
		printerr("FAIL ", label)


func _run() -> void:
	var parser_types: Array = QuestParser.supported_types().duplicate()
	var registry_types: Array = Array(ObjectiveHandlerRegistry.types())
	parser_types.sort()
	registry_types.sort()
	_check(parser_types == registry_types, "QuestParser supported types match handler registry")

	var raw := {
		"quest_id": "objective_contract_test",
		"meta": {"title": "Contract Test", "category": "LOGICAL_DEDUCTION", "complexity_level": "EASY", "core_concept": "classification"},
		"environment_setup": {"landmark_id": "tent_spawn", "spawns": [], "initial_inventory": []},
		"objectives": [
			{"objective_id": "sort", "type": "SORT_CLASSIFY", "description": "Sort copper", "payload": {"zones": [{"zone_id": "metals", "label": "Metals", "anchor_entity": "pot_large.tscn", "accepts": ["copper_voxel.tres"], "required_count": 2}] }},
			{"objective_id": "sequence", "type": "SEQUENCE_ORDER", "description": "Visit stations in order", "payload": {"mode": "ACTIVATE", "sequence": [{"step_id": "first", "label": "First", "target_entity": "campfire_logs.tscn"}, {"step_id": "second", "label": "Second", "target_entity": "sign.tscn"}] }},
			{"objective_id": "flow", "type": "FLOW_CONNECT", "description": "Connect the channel", "payload": {"source_entity": "canoe.tscn", "target_entity": "bridge_wood.tscn", "unit_ids": ["sandstone_voxel.tres"], "max_units": 24}},
			{"objective_id": "balance", "type": "MEASURE_BALANCE", "description": "Balance two groups", "payload": {"mode": "RATIO", "ratio": [1, 2], "zones": [{"zone_id": "left", "label": "Left", "anchor_entity": "rock_smallA.tscn", "item_ids": ["copper"], "target_count": 1}, {"zone_id": "right", "label": "Right", "anchor_entity": "rock_smallFlatA.tscn", "item_ids": ["coal"], "target_count": 2}]}}
		]
	}
	var report: Dictionary = QuestParser.validate(raw)
	_check(bool(report.get("ok", false)), "four objective payloads validate: %s" % str(report.get("errors", [])))
	if bool(report.get("ok", false)):
		var quest: Dictionary = report["quest"]
		var objectives: Array = quest["objectives"]
		var by_type := {}
		for objective in objectives:
			by_type[str(objective["type"])] = objective["payload"]
		_check(by_type.get("SORT_CLASSIFY", {}).get("zones", []).size() == 1, "SORT_CLASSIFY zones canonicalized")
		_check(by_type.get("SEQUENCE_ORDER", {}).get("sequence", []).size() == 2, "SEQUENCE_ORDER stations receive anchor indices")
		_check(by_type.get("FLOW_CONNECT", {}).get("estimated_units", 0) >= 2 and by_type.get("FLOW_CONNECT", {}).get("max_units", 0) >= by_type.get("FLOW_CONNECT", {}).get("estimated_units", 0), "FLOW_CONNECT receives deterministic path budget")
		_check(by_type.get("MEASURE_BALANCE", {}).get("ratio", []) == [1, 2], "MEASURE_BALANCE retains normalized ratio")
		_check(quest["environment_setup"].get("spawns", []).size() >= 7, "missing anchors are injected into the spawn plan")
	var bad := raw.duplicate(true)
	bad["objectives"][0]["type"] = "UNREGISTERED_OBJECTIVE"
	var bad_report: Dictionary = QuestParser.validate(bad)
	_check(not bool(bad_report.get("ok", true)), "unknown objective types are rejected in preflight")
	print("QUEST_PARSER_CONTRACTS passed=%d failed=%d" % [passed, failed])
	quit(1 if failed > 0 else 0)
