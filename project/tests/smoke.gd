# SPDX-License-Identifier: MPL-2.0
extends SceneTree

func _initialize() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var base := "res://samples/compiled/"
	var a := stage.spawn_actor(&"left_0", base + "characters/seed_san")
	var b := stage.spawn_actor(&"right_0", base + "characters/seed_san", &"moonlight_crimson")
	print("actors: ", a != null, " ", b != null, " materials=", a.get_lumina_materials().size(), " springs=", a.springs.joint_count())
	var ok := stage.play_choreography("res://samples/choreography/combo_3hit_1h.yaml", {"weapons_root": base + "weapons"})
	print("play ok=", ok, " duration=", stage.get_duration_ticks())
	stage.step_tick(110)
	for r in stage.trace:
		print(r)
	print(JSON.stringify(stage.snapshot()))
	stage.free()
	quit()
