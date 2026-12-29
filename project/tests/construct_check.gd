# SPDX-License-Identifier: MPL-2.0
## Render a foundry rig at 2.55 m with the sample hammer move and shield.
## Arguments after -- are the compiled creature directory and a writable output directory.
extends SceneTree

const SHIELD := "res://samples/attachments/kaykit_shield_round"
const HERO := "res://samples/compiled/characters/vroid_male"


func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2:
		quit(1)
		return
	root.size = Vector2i(1152, 648)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset("boss_4v1")
	for i in 4:
		if stage.spawn_actor(StringName("left_%s" % i), HERO) == null:
			quit(1)
			return
	# The source already has its final boss height.
	var actor := stage.spawn_actor(&"right_0", args[0], &"default", 1.0 / 1.7)
	var mount := {"bone": "hand_r", "offset_pos": [0, 0, .21], "scale": .72, "reach_extension_m": .31}
	if actor == null or not actor.equip_attachment(&"left_hand_shield", SHIELD, mount):
		quit(2)
		return
	var anchor: BoneAttachment3D = actor.get_attachment(&"left_hand_shield").node
	# Turn into the battle axis for contact. The gap includes the shield thickness.
	var spec := {
		"version": 1, "id": "boss_check", "duration_ticks": 110,
		"caster": "right_0", "target": "left_0",
		"approach": {"ticks": 10, "gap": "move", "clearance_slot": "left_hand_shield", "afterimage": false, "dust": false},
		"tracks": {
			"camera": [{"t": 0, "space": "world", "pos": [0, 2.8, 8], "look_at": [0, 1.1, 0],
				"fov": 13, "frame_actor": "caster"}],
			"pose": [
				{"t": 0, "actor": "right_0", "open": 1.0},
				{"t": 30, "actor": "right_0", "open": 0.0},
				{"t": 52, "actor": "right_0", "open": 0.0},
				{"t": 75, "actor": "right_0", "open": 1.0}
			],
			"moves": [{"t": 10, "actor": "right_0", "move": "creature_hammer", "style": "heavy_deliberate"}]
		}
	}
	if not stage.play_choreography(spec):
		quit(3)
		return
	var hand := actor.skeleton.find_bone("hand_r")
	var start := Vector3.ZERO
	var contact := Vector3.ZERO
	var failed := false
	var safe_area := root.get_visible_rect().grow(-10)
	# Heavy style contact is frame 38 of the move. Seek back to check replay.
	for tick in [1, 37, 48, 82, 48]:
		stage.seek_tick(tick)
		await RenderingServer.frame_post_draw
		var pt := actor.skeleton.global_transform * actor.skeleton.get_bone_global_pose(hand).origin
		var error := pt.distance_to(anchor.global_position)
		var crown := actor.global_position + Vector3.UP * 2.55
		if not safe_area.has_point(stage.camera.unproject_position(crown)):
			push_error("Boss height clipped at tick %d" % tick)
			failed = true
		for i in actor.skeleton.get_bone_count():
			var joint := actor.skeleton.global_transform * actor.skeleton.get_bone_global_pose(i).origin
			if stage.camera.is_position_behind(joint) or not safe_area.has_point(stage.camera.unproject_position(joint)):
				push_error("Off-screen joint %d at tick %d" % [i, tick])
				failed = true
		if tick == 1:
			start = pt
		if tick == 48:
			if contact != Vector3.ZERO and contact.distance_to(pt) > .001:
				failed = true
			contact = pt
			var target: Vector3 = stage.actors.left_0.global_position + Vector3.UP * 1.1
			if pt.distance_to(target) > .55:
				failed = true
		print("fov ", stage.camera.fov, " tick ", tick, " hand ", pt, " anchor error ", error)
		if error > .001:
			failed = true
		if root.get_texture().get_image().save_png(args[1].path_join("boss%d.png" % tick)) != OK:
			failed = true
	# An empty slot must return to the move's unextended reach on replay.
	actor.remove_attachment(&"left_hand_shield")
	stage.seek_tick(48)
	await RenderingServer.frame_post_draw
	var bare := actor.skeleton.global_transform * actor.skeleton.get_bone_global_pose(hand).origin
	var allowance := contact.distance_to(bare)
	print("clearance ", allowance, " displacement ", contact.distance_to(start))
	if absf(allowance - .31) > .001:
		failed = true
	# A projectile follows the moving chest rather than the generic scene origin.
	var bolt := LuminaProjectile.new()
	stage.add_child(bolt)
	bolt.setup(stage.actors.left_0, actor, {"target": "right_0", "travel_ticks": 4}, stage.camera)
	var impacts := []
	bolt.impacted.connect(func(at, _slot): impacts.append(at))
	bolt.step_tick()  # Launch tick is age zero.
	for i in 4:
		stage.step_tick()
		bolt.step_tick()
	var chest := actor.skeleton.find_bone("chest")
	var expected := actor.skeleton.global_transform * actor.skeleton.get_bone_global_pose(chest).origin
	print("projectile impacts ", impacts, " expected ", expected)
	if impacts.size() != 1 or expected.distance_to(impacts[0]) > .001:
		failed = true
	stage.queue_free()
	await process_frame
	quit(4 if failed or contact.distance_to(start) < .4 else 0)
