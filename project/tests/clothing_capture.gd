# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## CLI arguments are OUT BUNDLE... [--head DIR]. The head attachment applies to the last actor.

func _initialize() -> void:
	run.call_deferred()

func run() -> void:
	var args := OS.get_cmdline_user_args()
	var mask := ""
	if args.size() >= 2 and args[-2] == "--head":
		mask = args[-1]
		args = args.slice(0, args.size()-2)
	if args.size() < 2:
		quit(2)
		return
	root.size = Vector2i(640, 600)
	var failed := false
	for i in range(1,args.size()):
		var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
		stage.auto_step = false
		root.add_child(stage)
		await process_frame
		var act := stage.spawn_actor(&"left_0", args[i])
		if act == null:
			quit(1)
			return
		stage.step_tick(1)
		act.global_position = Vector3.ZERO
		var dest := args[0].path_join(str(i))
		DirAccess.make_dir_recursive_absolute(dest)
		var masked := i == args.size()-1 and mask != ""
		var poses := ["front", "quarter", "profile", "reach", "rear", "stride"]
		if masked:
			poses.append_array(["neutral","blink","shout","left","right","removed"])
			if not act.equip_attachment(&"head",mask):
				quit(1)
				return
		var sk := act.skeleton
		for pose in poses:
			if pose == "removed":
				act.remove_attachment(&"head")
				await process_frame
			var close: bool = pose not in ["front","quarter","profile","reach","rear","stride"]
			act.rotation.y = {"quarter": 0.55, "profile": PI * .5, "rear": PI, "stride": .55}.get(pose, 0.0)
			for side in ["left","right"]:
				var sign_x := 1.0 if side == "left" else -1.0
				for segment in ["UpperLeg", "LowerLeg"]:
					var leg := act.bone_index(side+segment)
					var angle := (32.0 if side == "left" else -24.0) if segment == "UpperLeg" else (-12.0 if side == "left" else -35.0)
					var bend := deg_to_rad(-angle) if pose == "stride" else 0.0
					sk.set_bone_pose_rotation(leg, Quaternion(Vector3.RIGHT,bend)*sk.get_bone_rest(leg).basis.get_rotation_quaternion())
				var upper := act.bone_index(side+"UpperArm")
				var lower := act.bone_index(side+"LowerArm")
				var lift: bool = pose in ["reach", "profile"] and side == "left"
				sk.set_bone_pose_rotation(upper, Quaternion(Vector3.BACK, sign_x*(0.38 if lift else -1.23))*sk.get_bone_rest(upper).basis.get_rotation_quaternion())
				sk.set_bone_pose_rotation(lower, Quaternion(Vector3.UP, -sign_x*(1.15 if lift else 0.16))*sk.get_bone_rest(lower).basis.get_rotation_quaternion())
			var head := act.bone_index("head")
			var yaw := 0.75 if pose == "left" else (-0.75 if pose == "right" else 0.0)
			sk.set_bone_pose_rotation(head, Quaternion(Vector3.UP,yaw)*sk.get_bone_rest(head).basis.get_rotation_quaternion())
			act.reset_secondary()
			act.face.blink_mode = "off"
			act.face.set_expression("blink" if pose == "blink" else ("aa" if pose == "shout" else "neutral"),1.0,1)
			act.update_rig(2,false,Vector3(NAN,NAN,NAN))
			var target := Vector3(0, act.get_bone_world("head").origin.y + .05 if close else .89, 0)
			stage.camera.global_position = target + Vector3(0,0,.98 if close else 4.28)
			stage.camera.look_at(target, Vector3.UP)
			stage.camera.fov = 26
			for frame in 2:
				await RenderingServer.frame_post_draw
			if root.get_texture().get_image().save_png(dest.path_join(pose+".png")) != OK:
				failed = true
		stage.queue_free()
		await process_frame
		LuminaBundleLoader.clear_cache()
	quit(1 if failed else 0)
