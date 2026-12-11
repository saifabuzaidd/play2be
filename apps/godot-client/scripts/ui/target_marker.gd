# TargetMarker.gd
extends Node3D

@export var pulse_speed: float = 3.0
@export var float_height: float = 0.2

var base_y: float = 0.0
var time_passed: float = 0.0

func _ready() -> void:
	base_y = position.y

func _process(delta: float) -> void:
	time_passed += delta * pulse_speed
	position.y = base_y + (sin(time_passed) * float_height)
	rotate_y(delta * 1.5)
