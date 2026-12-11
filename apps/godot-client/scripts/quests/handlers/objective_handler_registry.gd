class_name ObjectiveHandlerRegistry
extends RefCounted
## Single source of truth for objective `type` -> handler plugin.
##
## Add a quest type: write `handlers/handler_<type>.gd` extending BaseObjectiveHandler, then add a
## mode entry to packages/contracts/capabilities_manifest.json (and run tools/sync_contracts.py).
## Handlers are loaded with load() from the manifest's explicit handler_script paths; the
## filesystem is never scanned. QuestParser, QuestManager, HUD and the e2e runners read from here.
static var _handlers: Dictionary = {}
static var _order: PackedStringArray = PackedStringArray()
static var _fallback: BaseObjectiveHandler = null


static func _ensure_loaded() -> void:
	if not _order.is_empty():
		return
	for mode in ContractLoader.load_contract("capabilities_manifest.json").get("modes", []):
		var script := load(str(mode.get("handler_script", ""))) as GDScript
		if script == null:
			push_error("[HandlerRegistry] cannot load handler for %s" % str(mode.get("type", "?")))
			continue
		register(script.new())


## Registers (or replaces) the handler for handler.get_type().
static func register(handler: BaseObjectiveHandler) -> void:
	var t := handler.get_type()
	if t == "":
		push_warning("[HandlerRegistry] handler without get_type() ignored")
		return
	if not _handlers.has(t):
		_order.append(t)
	_handlers[t] = handler


static func has_type(type_name: String) -> bool:
	_ensure_loaded()
	return _handlers.has(type_name)


## Always returns a handler; unknown types get the neutral base handler (never completes).
static func get_handler(type_name: String) -> BaseObjectiveHandler:
	_ensure_loaded()
	if _handlers.has(type_name):
		return _handlers[type_name]
	if _fallback == null:
		_fallback = BaseObjectiveHandler.new()
	return _fallback


static func for_objective(objective: Dictionary) -> BaseObjectiveHandler:
	return get_handler(str(objective.get("type", "")))


## Registered types in registration order.
static func types() -> PackedStringArray:
	_ensure_loaded()
	return _order.duplicate()


static func icon_for(type_name: String) -> String:
	return get_handler(type_name).get_icon()
