# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## OUT.json CHOREO CASTER TARGET WEAPON STYLE [JUMP_POSE_LIMIT]. Timeline and skin-space measurements.
func _initialize() -> void:
	run.call_deferred()

func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() not in [6,7] or (args.size() == 7 and not args[6].is_valid_float()):
		quit(2)
		return
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset("diamond_4v4")
	var caster := stage.spawn_actor(&"left_1",args[2])
	var target := stage.spawn_actor(&"right_0",args[3])
	if not caster or not target or not stage.play_choreography(args[1], {
		"jump_pose_limits":{"left_1":float(args[6]) if args.size() == 7 else 1.0},
		"styles":{"left_1":args[5]},"weapon_bundle_dir":args[4],"strict_clip_bounds":true}):
		quit(1)
		return
	var two := caster.grip.grip_mode == LuminaTypes.GripMode.TWO_HANDED
	var home := caster.global_position
	var hits := []
	var frames := {}
	var tips := {}
	var distances := []
	var offhand := []
	var ghosts := []
	var ticks := {}
	for clip in stage.spec.track("clips"):
		var contact := int(clip.contact_tick)
		ticks[contact] = true
		ticks[(contact + int(clip.t)) / 2] = true
	stage.hit_frame.connect(func(_a,_c,_t,_i,_p): hits.append(stage.get_tick()))
	var sk := caster.skeleton
	var lift := 0.0
	for step in stage.get_duration_ticks():
		stage.step_tick(1)
		var t := stage.get_tick()
		lift = maxf(lift,caster.position.y)
		if t <= 15:
			var count := 0
			for child in caster.get_children():
				if child.has_meta("mat") and child.visible:
					count += 1
			ghosts.append(count)
		if hits.has(t):
			tips[t] = caster.get_socket_world("blade_tip").origin
			var point := target.get_anchor("chest")
			var closest := Geometry3D.get_closest_point_to_segment(point,
				caster.get_socket_world("blade_base").origin,caster.get_socket_world("blade_tip").origin)
			distances.append(closest.distance_to(point))
			offhand.append(caster.grip.last_offhand_error)
		if ticks.has(t):
			var bones := {}
			for i in sk.get_bone_count():
				var xf := sk.get_bone_global_pose(i)
				var a := xf.basis.x
				var b := xf.basis.y
				var c := xf.basis.z
				var d := xf.origin
				bones[sk.get_bone_name(i)] = [[a.x,b.x,c.x,d.x],[a.y,b.y,c.y,d.y],[a.z,b.z,c.z,d.z],[0,0,0,1]]
			frames[t] = bones
	stage.step_tick(25)
	var drift := caster.global_position.distance_to(home)
	var seek_error := 0.0
	var order := hits.duplicate()
	order.reverse()
	for t in order:
		stage.seek_tick(t)
		seek_error = maxf(seek_error,caster.get_socket_world("blade_tip").origin.distance_to(tips[t]))
	var result := {"offhand_m":offhand,"seek_error_m":seek_error,"return_drift_m":drift,"hits":hits,"distance_m":distances,"max_height":lift,"ghosts":ghosts,"frames":frames}
	var file := FileAccess.open(args[0],FileAccess.WRITE)
	if file == null:
		quit(1)
		return
	file.store_string(JSON.stringify(result))
	file.close()
	print("offhand ",offhand," seek ",seek_error," drift ",drift," contacts ",hits," distances ",distances," lift ",lift," ghosts ",ghosts)
	stage.queue_free()
	await process_frame
	var passed: bool = hits.size() == 3 and distances.max() < 0.05 and lift > 0.3 and drift < 0.001
	if two:
		passed = passed and offhand.min() >= 0 and offhand.max() < 0.005
	passed = passed and seek_error < 0.001 and ghosts.max() == 2 and ghosts[0] == 0 and ghosts[1] == 1
	quit(0 if passed else 1)
