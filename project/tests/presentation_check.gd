# SPDX-License-Identifier: MPL-2.0
extends SceneTree

func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var probe := preload("res://tests/presentation_probe.gd").new()
	root.add_child(probe)
	var folder := "res://samples/compiled/characters/"
	var recipe = JSON.parse_string(FileAccess.get_file_as_string("res://samples/ambient/presentation.json"))
	var args := OS.get_cmdline_user_args()
	var ok := await probe.run([folder+"vroid_male",folder+"vroid_female"],recipe,2,args[0] if not args.is_empty() else "")
	quit(0 if ok else 1)
