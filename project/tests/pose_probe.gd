# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Pose probe: for a choreography, prints per listed tick the caster's blade base/tip, the distance
## from the blade segment to the target's chest, blade direction and hand height. Used to key
## combat poses so the blade actually sweeps through the target at contact.
##   redot --headless --path project --script res://tests/pose_probe.gd -- <choreo> t1,t2,...

func _initialize() -> void:
	_run.call_deferred()


static func seg_dist(p: Vector3, a: Vector3, b: Vector3) -> float:
	var ab := b - a
	var t := clampf((p - a).dot(ab) / maxf(ab.length_squared(), 1e-9), 0.0, 1.0)
	return p.distance_to(a + ab * t)


func _run() -> void:
	var args := OS.get_cmdline_user_args()
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.spawn_actor(&"left_0", args[2] if args.size() > 2 else "res://samples/compiled/characters/seed_san")
	stage.spawn_actor(&"right_0", "res://samples/compiled/characters/seed_san")
	stage.play_choreography("res://samples/choreography/%s.yaml" % args[0], {"weapons_root": "res://samples/compiled/weapons"})
	var ticks: Array = Array(args[1].split(",")).map(func(x): return int(x))
	var c := stage.get_actor(&"left_0")
	var tg := stage.get_actor(&"right_0")
	for t in ticks:
		stage.seek_tick(t)
		var base := c.get_socket_world("blade_base").origin
		var tip := c.get_socket_world("blade_tip").origin
		var chest := tg.get_anchor("chest")
		var dir := (tip - base).normalized()
		print("t=%3d tip=(%5.2f,%5.2f,%5.2f) chest_dist=%.2f blade_dir=(%5.2f,%5.2f,%5.2f) hand_y=%.2f off_err=%.4f caster_x=%.2f" % [t, tip.x, tip.y, tip.z,
			seg_dist(chest, base, tip), dir.x, dir.y, dir.z, c.get_bone_world("rightHand").origin.y, c.grip.last_offhand_error, c.global_position.x])
		# 3/4 stance: horizontal angle between each bone's facing and the direction to the camera
		# (0 = faces the camera, 90 = pure profile); both eyes read below roughly 60 degrees
		var cam := stage.camera_rig.camera.global_position
		var yaws := []
		for a in [c, tg]:
			for bn in ["hips", "chest" if not a.has_bone("upperChest") else "upperChest", "head"]:
				var f: Vector3 = a.normalized_world_basis(a.bone_index(bn)) * Vector3(0, 0, 1)
				var tc: Vector3 = cam - a.get_bone_world(bn).origin
				yaws.append(rad_to_deg(Vector2(f.x, f.z).angle_to(Vector2(tc.x, tc.z))))
		print("      yaw-to-camera caster hips/chest/head %5.1f %5.1f %5.1f   target %5.1f %5.1f %5.1f" % [absf(yaws[0]), absf(yaws[1]), absf(yaws[2]), absf(yaws[3]), absf(yaws[4]), absf(yaws[5])])
	stage.free()
	quit()
