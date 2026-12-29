# SPDX-License-Identifier: MPL-2.0
extends SceneTree
func _initialize() -> void:
	_run.call_deferred()
func _run() -> void:
	var args := OS.get_cmdline_user_args()
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.spawn_actor(&"left_0", args[2])
	stage.spawn_actor(&"right_0", "res://samples/compiled/characters/seed_san")
	stage.play_choreography("res://samples/choreography/%s.yaml" % args[0], {"weapons_root": "res://samples/compiled/weapons"})
	var c := stage.get_actor(&"left_0")
	for t in Array(args[1].split(",")).map(func(x): return int(x)):
		stage.seek_tick(t)
		var g := c.grip
		var len: Vector2 = g._arm_lengths("left")
		var sock: Vector3 = (g.weapon.global_transform * g.socket_local("secondary_grip")).origin
		var sh := c.get_bone_world("leftUpperArm").origin
		var el := c.get_bone_world("leftLowerArm").origin
		var wr := c.get_bone_world("leftHand").origin
		print("t=%d err=%.4f arm=%.3f+%.3f=%.3f sock_from_shoulder=%.3f wrist_from_shoulder=%.3f palm_l=%s elbow_angle=%.1f" % [t, g.last_offhand_error,
			len.x, len.y, len.x + len.y, sh.distance_to(sock), sh.distance_to(wr), g._palm_l, rad_to_deg((sh - el).angle_to(wr - el))])
	stage.free()
	quit()
