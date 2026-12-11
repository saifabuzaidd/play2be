extends SceneTree
## Compiles every project GDScript (excluding addons) inside a running project so autoload
## singletons resolve, and reports compile failures. Usage:
##   godot --headless --path apps/godot-client -s res://tests/check_scripts.gd

func _initialize() -> void:
	var files: Array[String] = []
	_collect("res://", files)
	var failed := 0
	for path in files:
		var script := load(path) as GDScript
		if script == null:
			failed += 1
			print("FAIL load ", path)
			continue
		if not script.can_instantiate():
			failed += 1
			print("FAIL compile ", path)
		else:
			print("ok   ", path)
	print("CHECK_SCRIPTS total=%d failed=%d autoloads=%s" % [files.size(), failed, str(root.has_node("EventBus"))])
	quit(1 if failed > 0 else 0)


func _collect(dir_path: String, out: Array[String]) -> void:
	var dir := DirAccess.open(dir_path)
	if dir == null:
		return
	for sub in dir.get_directories():
		if sub.begins_with(".") or sub == "addons":
			continue
		_collect(dir_path.path_join(sub), out)
	for f in dir.get_files():
		if f.ends_with(".gd"):
			out.append(dir_path.path_join(f))
