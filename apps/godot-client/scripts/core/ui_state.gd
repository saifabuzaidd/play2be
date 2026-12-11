extends Node
## UIState (autoload): the single owner of mouse capture and tree pause.
##
## States: MENU (main menu), LOADING, PLAYING (mouse captured), PAUSED (Esc tablet, tree paused),
## MODAL (dialog / victory / fail / hub / join: mouse visible, game still running).
## Every UI surface calls hold("name") when it opens and release("name") when it closes; nothing else
## may call Input.set_mouse_mode(). Esc: PLAYING -> PAUSED -> PLAYING (HUD closes dialogs first).
enum State { MENU, LOADING, PLAYING, PAUSED, MODAL }
const STATE_NAMES := ["MENU", "LOADING", "PLAYING", "PAUSED", "MODAL"]

signal state_changed(state: int)

var _holders: Dictionary = {"menu": true}
## Mouse mode this state machine last requested (the headless display driver does not echo it back).
var requested_mouse_mode: Input.MouseMode = Input.MOUSE_MODE_VISIBLE
var _last_state: int = -1


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	_apply()


func hold(holder: String) -> void:
	_holders[holder] = true
	_apply()


func release(holder: String) -> void:
	_holders.erase(holder)
	_apply()


func is_held(holder: String) -> bool:
	return _holders.has(holder)


func current() -> int:
	if _holders.has("loading"):
		return State.LOADING
	if _holders.has("menu"):
		return State.MENU
	if _holders.has("tablet"):
		return State.PAUSED
	if not _holders.is_empty():
		return State.MODAL
	return State.PLAYING


func is_playing() -> bool:
	return current() == State.PLAYING


## Re-applies mouse mode (e.g. after the window regained focus).
func refresh() -> void:
	_apply()


func _apply() -> void:
	var state := current()
	requested_mouse_mode = Input.MOUSE_MODE_CAPTURED if state == State.PLAYING else Input.MOUSE_MODE_VISIBLE
	Input.set_mouse_mode(requested_mouse_mode)
	if is_inside_tree():
		get_tree().paused = _holders.has("tablet")
	if state != _last_state:
		_last_state = state
		state_changed.emit(state)
		EventBus.ui_state_changed.emit(STATE_NAMES[state])
