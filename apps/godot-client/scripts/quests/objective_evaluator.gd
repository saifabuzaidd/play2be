class_name ObjectiveEvaluator
extends RefCounted
## Pure, deterministic objective evaluation facade (no scene-tree access, no polling).
##
## Since the plugin refactor every objective type is evaluated by its own handler in
## `scripts/quests/handlers/` (see ObjectiveHandlerRegistry). This class keeps the original static
## API so existing callers, tests and tools keep working:
##   ObjectiveEvaluator.evaluate(objective, ctx) -> {current, required, done, ...extra}
##
## `ctx` is the snapshot documented in BaseObjectiveHandler.

const NEIGHBORS_26: Array[Vector3i] = BaseObjectiveHandler.NEIGHBORS_26
const NEIGHBORS_XZ: Array[Vector2i] = BaseObjectiveHandler.NEIGHBORS_XZ


## Contract normalisation (kept here for callers that used the old evaluator API).
static func normalize_id(raw_id: String) -> String:
	return ItemRegistry.normalize_id(raw_id)


static func evaluate(objective: Dictionary, ctx: Dictionary) -> Dictionary:
	return ObjectiveHandlerRegistry.for_objective(objective).evaluate(objective, ctx)


static func handler_for(objective: Dictionary) -> BaseObjectiveHandler:
	return ObjectiveHandlerRegistry.for_objective(objective)


static func supported_types() -> PackedStringArray:
	return ObjectiveHandlerRegistry.types()
