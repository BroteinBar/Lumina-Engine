# SPDX-License-Identifier: MPL-2.0
extends "res://tests/attack.gd"
## How far each wrist is bent while a choreography plays, and which way an open hand faces. No pictures: runs headless.
##   redot --headless --path project --script res://tests/wrist_check.gd -- <the options of attack.gd>
## Prints, per tick: bend of the hand against the forearm (degrees) and the part of it that is sideways, for both hands.


func _main() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var hero := _dress(stage, &"left_0", "", str(_args["bundle"]))
	var foe := _dress(stage, &"right_0", "target_", str(_args["target"]))
	if hero == null or foe == null:
		quit(1)
		return
	stage.step_tick(40)
	_say(0, "hero", hero)
	_say(0, "foe", foe)
	if not stage.play_choreography(str(_args["play"]), {"motions_root": str(_args["motions"])}):
		quit(1)
		return
	for t in range(0, stage.get_duration_ticks() + 24, int(_args.get("every", "6"))):
		stage.step_tick(int(_args.get("every", "6")))
		_say(stage.get_tick(), "hero", hero)
	quit(0)


func _say(t: int, who: String, a: LuminaActor) -> void:
	var line := "%s %4d" % [who, t]
	for side in ["left", "right"]:
		var elbow := a.get_bone_world(side + "LowerArm").origin
		var wrist := a.get_bone_world(side + "Hand").origin
		var middle := a.get_bone_world(side + "MiddleProximal").origin
		var index := a.get_bone_world(side + "IndexProximal").origin
		var little := a.get_bone_world(side + "LittleProximal").origin
		var arm := (wrist - elbow).normalized()
		var hand := (middle - wrist).normalized()
		var across := (index - little).normalized()
		var palm := (hand.cross(across) * (1.0 if side == "left" else -1.0)).normalized()
		line += " | %s bend %3.0f sideways %4.0f palm %s hand %s wrist %s" % [side, rad_to_deg(arm.angle_to(hand)), rad_to_deg(asin(clampf(arm.dot(across), -1, 1))), palm.snappedf(0.1), hand.snappedf(0.1), wrist.snappedf(0.01)]
	print(line)
