# SPDX-License-Identifier: MPL-2.0
extends SceneTree

func _initialize() -> void:
	run.call_deferred()

func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 2:
		push_error("Expected OUT BUNDLE ... [--quick] [--turn]")
		quit(2)
		return
	var output := args[0]
	root.size = Vector2i(800, 450)
	var tool = load("res://tests/face_review.gd").new()
	root.add_child(tool)
	var failed := false
	for folder in args.slice(1):
		if folder.begins_with("--"):
			continue
		var name := folder.get_base_dir().get_file() if folder.get_file() == "bundle" else folder.get_file()
		if not await tool.review(folder, output.path_join(name), not args.has("--quick"), false, args.has("--turn")):
			failed = true
		print("Face review ", name)
	quit(1 if failed else 0)
