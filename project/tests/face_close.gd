# SPDX-License-Identifier: MPL-2.0
extends "res://tests/wardrobe.gd"
## A face at arm's length from seven sides: --bundle <dir> --out <dir> [--hair <dir>|none].

func _main() -> void:
	DirAccess.make_dir_recursive_absolute(str(_args["out"]))
	root.size = Vector2i(900, 900)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	stage.set_style_preset("clean_cel")
	await process_frame
	var act := stage.spawn_actor(&"left_0", str(_args["bundle"]))
	if str(_args.get("hair", "")) == "none":                 # the bare head: is the face at fault or the hair?
		act.remove_attachment(&"hair")
	elif _args.has("hair"):                                  # otherwise what the character's own recipe hangs on it
		act.equip_attachment(&"hair", str(_args["hair"]))
	stage.step_tick(40)
	for v in [["front", 0, 0.0], ["three", 40, 0.0], ["side", 90, 0.0], ["low", 0, -0.45], ["low40", 40, -0.4], ["other", -65, 0.0], ["back", 150, 0.1]]:
		var look: Vector3 = act.get_bone_world("head").origin + Vector3(0, 0.05, 0)
		stage.camera.global_position = look + Basis(Vector3.UP, deg_to_rad(v[1])) * act.global_transform.basis.orthonormalized() * Vector3(0, 0, 0.95) + Vector3(0, v[2], 0)
		stage.camera.look_at(look, Vector3.UP)
		stage.camera.fov = 26.0
		for _f in 4:
			await process_frame
		root.get_texture().get_image().save_png(str(_args["out"]).path_join("face_%s.png" % v[0]))
	quit(0)
