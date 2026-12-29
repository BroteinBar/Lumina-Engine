# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Somebody who rests a two-handed weapon on the floor does so from the moment he stands there, not only after his first skill.
##   redot --headless --path project --script res://tests/first_hold_check.gd

const CHARACTER := "res://samples/compiled/characters/vroid_male"
const WEAPON := "res://samples/compiled/weapons/anime_greatsword_2h"


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var a := stage.spawn_actor(&"left_0", CHARACTER)
	stage.spawn_actor(&"right_0", CHARACTER)
	stage.equip_weapon(&"left_0", WEAPON)
	a.style = "heavy_deliberate"
	stage.fsms.left_0.configure_idle({"move": "idle_stance", "after_action": true})
	var clip: LuminaMotionClip = stage.fsms.left_0.generated_clip("idle")
	var n := clip.frame_count
	var down := []
	var two := []
	var stand := {"left": [], "right": []}
	for i in n:
		down.append([0.0, -1.0, 0.02, 1.0])
		two.append(1.0)
		stand.left.append(Vector3(0.12, -0.9, 0.0))
		stand.right.append(Vector3(-0.12, -0.9, 0.0))
	clip.held = {"blade": down, "two": two}
	clip.feet = stand
	var flat := []
	flat.resize(n)
	flat.fill(0.0)
	clip.toes = {"left": flat, "right": flat}
	stage.step_tick(40)
	var before := (a.get_socket_world("blade_tip").origin - a.get_socket_world("primary_grip").origin).normalized()
	print("HOLD shaft %s" % before.snappedf(0.01))
	print("HOLD ok=%s" % (before.y < -0.85))
	quit()
