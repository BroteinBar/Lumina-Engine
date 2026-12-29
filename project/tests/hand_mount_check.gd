# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Supply a compiled humanoid and two attachment folders in left, right order.

func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3:
		quit(2)
		return
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	var actor := stage.spawn_actor("left_0",args[0])
	var ok := actor != null
	for i in 2:
		var side := "left" if i == 0 else "right"
		var slot := side+"_hand"
		ok = ok and LuminaTypes.attachment_slot_bone(slot) == side+"Hand"
		ok = ok and actor.equip_attachment(slot,args[i+1])
	var samples := 0
	if ok:
		for angle in [0.0,.6,-.4]:
			actor.apply_pose({"leftHand":Quaternion(Vector3.RIGHT,angle),"rightHand":Quaternion(Vector3.UP,-angle)})
			await process_frame
			await process_frame
			for side in ["left","right"]:
				var mount := actor.get_attachment(side+"_hand")
				var actual: Transform3D = mount.node.global_transform
				var expected := actor.get_bone_world(side+"Hand")
				ok = ok and mount.bone == side+"Hand" and actual.is_equal_approx(expected)
				samples += 1
	print("HAND_MOUNT samples=",samples," ok=",ok)
	stage.queue_free()
	await process_frame
	LuminaBundleLoader.clear_cache()
	quit(0 if ok else 1)
