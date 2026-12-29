# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Portable headless regression for multi-stage `tracks.moves`, `space: viewpoint` camera_cues,
## seek determinism, malformed input rejection, stale-hit prevention, and `strict_clip_bounds`.
##
## No absolute paths are hardcoded. Defaults resolve via res://samples/... when copied into
## project/tests/multistage_check.gd, and every input path can be overridden via CLI args:
##   --bundle <char_dir> --weapon <weapon_dir> --motions-root <motions_dir>
##   --single-move <choreo.yaml> --report <out.json>

const STAGE_SCENE := "res://addons/lumina/stage/lumina_stage.tscn"


func _initialize() -> void:
	call_deferred("_run")


func _parse_args() -> Dictionary:
	var out := {
		"bundle": "res://samples/compiled/characters/vroid_male",
		"weapon": "res://samples/compiled/weapons/anime_sword_1h",
		"motions_root": "res://samples/compiled/motions",
		"single_move": "res://samples/choreography/move_cleave_4v4.yaml",
		"report": "",
		"frames": "",
	}
	var argv := OS.get_cmdline_user_args()
	var i := 0
	while i < argv.size() - 1:
		match argv[i]:
			"--bundle": out["bundle"] = argv[i + 1]; i += 2; continue
			"--weapon": out["weapon"] = argv[i + 1]; i += 2; continue
			"--motions-root": out["motions_root"] = argv[i + 1]; i += 2; continue
			"--single-move": out["single_move"] = argv[i + 1]; i += 2; continue
			"--frames": out["frames"] = argv[i + 1]; i += 2; continue
			"--report": out["report"] = argv[i + 1]; i += 2; continue
		i += 1
	return out


func _combo_spec(dur := 200, include_cam := true, stage2_style := "", bad_marker := "", bad_after := "", bad_trim := false) -> Dictionary:
	var cam1: Array = [
		{"at": "contact", "offset_ticks": -8, "space": "viewpoint", "eye_slot": "caster", "eye": [-1.2, 1.5, 2.4], "aim_slot": "target", "aim": [0.0, 1.2, 0.0], "fov": 28.0, "blend_ticks": 16, "ease": "linear"},
		{"at": "contact", "offset_ticks": 0, "space": "viewpoint", "eye_slot": "target", "eye": [1.3, 1.6, 2.2], "aim_slot": "caster", "aim": [0.0, 1.2, 0.0], "fov": 25.0, "cut": true},
	] if include_cam else []
	var cam2: Array = [
		{"at": "contact", "offset_ticks": -4, "space": "viewpoint", "eye_slot": "right_3", "eye": [0.5, 2.0, 4.5], "aim_slot": "target", "aim": [0.0, 1.1, 0.0], "fov": 30.0, "blend_ticks": 4},
	] if include_cam else []
	var cam3: Array = [
		{"at": "contact", "offset_ticks": 0, "space": "viewpoint", "eye": [0.0, 2.2, 5.0], "aim_slot": "target", "aim": [0.0, 1.1, 0.0], "fov": 32.0, "cut": true},
	] if include_cam else []

	var s2 := {
		"stage_id": "thrust_2",
		"after": bad_after if bad_after != "" else "previous",
		"anchor_marker": bad_marker if bad_marker != "" else "end",
		"gap_ticks": 0,
		"actor": "caster",
		"move": "blade_thrust",
		"from": 0.85 if bad_trim else 0.12,
		"to": 0.20 if bad_trim else 0.80,
		"hits": [{"at": "contact", "id": "hit_2", "target": "target", "strength": 1.2, "hitstop_ticks": 5}],
		"weapon_cues": [{"at": "strike", "blade_trail": true}, {"at": "recover", "blade_trail": false}],
		"camera_cues": cam2,
	}
	if stage2_style != "":
		s2["style"] = stage2_style

	return {
		"version": 1,
		"id": "multistage_check_combo",
		"duration_ticks": dur,
		"default_pose_fps": 24,
		"caster": "left_1",
		"target": "right_0",
		"tracks": {
			"camera": [{"t": 0, "space": "neutral_25d", "distance": 8.0, "height": 1.15, "fov": 24.0}],
			"moves": [
				{
					"stage_id": "slash_1",
					"t": 12,
					"actor": "caster",
					"move": "blade_horizontal_slash",
					"to": 0.78,
					"root_scale": 0.85,
					"hits": [{"at": "contact", "id": "hit_1", "target": "target", "strength": 1.0, "hitstop_ticks": 4}],
					"timing_cues": [{"at": "contact", "pose_fps": 24, "hitstop_ticks": 4}],
					"weapon_cues": [{"at": "strike", "blade_trail": true}, {"at": "recover", "blade_trail": false}],
					"camera_cues": cam1,
				},
				s2,
				{
					"stage_id": "cleave_3",
					"after": "previous",
					"anchor_marker": "end",
					"gap_ticks": 2,
					"actor": "caster",
					"move": "blade_overhead_cleave",
					"from": 0.10,
					"to": 1.0,
					"hits": [{"at": "contact", "id": "hit_3", "target": "target", "strength": 2.0, "hitstop_ticks": 8}],
					"face_cues": [{"at": "strike", "expression": "angry", "weight": 0.9}],
					"camera_cues": cam3,
				},
			],
		},
	}


func _run() -> void:
	var args := _parse_args()
	var checks: Array[Dictionary] = []
	var failures: Array[String] = []
	var rec := func(name: String, ok: bool, detail: String = "") -> void:
		checks.append({"name": name, "ok": ok, "detail": detail})
		if not ok:
			failures.append("%s: %s" % [name, detail])

	var packed := load(STAGE_SCENE) as PackedScene
	if packed == null:
		rec.call("load_stage", false, "Could not load " + STAGE_SCENE)
		_finish(args, checks, failures)
		return

	var stage := packed.instantiate() as LuminaStage
	stage.auto_step = false
	root.add_child(stage)
	await process_frame

	stage.set_formation_preset("diamond_4v4")
	var a_l := stage.spawn_actor(&"left_1", str(args["bundle"]), &"default")
	var a_r := stage.spawn_actor(&"right_0", str(args["bundle"]), &"default")
	var eq_ok := stage.equip_weapon(&"left_1", str(args["weapon"]))
	rec.call("setup_actors_and_weapon", a_l != null and a_r != null and eq_ok, "l=%s r=%s eq=%s" % [a_l != null, a_r != null, eq_ok])
	if a_l == null or a_r == null:
		_finish(args, checks, failures)
		return

	var hits: Array[int] = []
	var done: Array[int] = []
	stage.hit_frame.connect(func(_a, _c, _t, _i, _p): hits.append(stage.get_tick()))
	stage.action_completed.connect(func(_a, _c): done.append(stage.get_tick()))

	var base_opts := {"weapon_bundle_dir": str(args["weapon"]), "motions_root": str(args["motions_root"])}

	# 1. Both styles: camera invariance + finite transforms + exact hit ticks + seek parity
	for pair in [["light_quick", [32, 57, 91]], ["heavy_deliberate", [44, 90, 143]]]:
		var style: String = pair[0]
		var expected_hits: Array = pair[1]
		var opts := base_opts.duplicate()
		opts["styles"] = {"left_1": style}

		hits.clear(); done.clear()
		var ok_nocam := stage.play_choreography(_combo_spec(200, false), opts)
		stage.step_tick(204)
		var hits_nocam := hits.duplicate()

		hits.clear(); done.clear()
		var ok_cam := stage.play_choreography(_combo_spec(200, true), opts)
		var snaps := {}
		var fovs := []
		var cam_finite := true
		for _i in 204:
			stage.step_tick(1)
			if not stage.camera_rig.camera.global_transform.is_finite():
				cam_finite = false
			var t := stage.get_tick()
			if expected_hits.has(t):
				snaps[t] = JSON.stringify(stage.snapshot())
				fovs.append(snappedf(float(stage.camera_rig.current["fov"]), 0.01))
		var hits_cam := hits.duplicate()
		var done_cam := done.duplicate()

		rec.call(style + "_hits_and_cam_invariance", ok_nocam and ok_cam and hits_nocam == expected_hits and hits_cam == expected_hits and done_cam == [200], "nocam=%s cam=%s done=%s" % [str(hits_nocam), str(hits_cam), str(done_cam)])
		rec.call(style + "_camera_fovs_and_finite", cam_finite and fovs == [25.0, 30.0, 32.0], "finite=%s fovs=%s" % [str(cam_finite), str(fovs)])

		# Backward seek to each contact (silent) + resume from contact_1 - 1
		hits.clear(); done.clear()
		var seek_ok := true
		var rev := expected_hits.duplicate()
		rev.reverse()
		for t in rev:
			stage.seek_tick(int(t))
			if JSON.stringify(stage.snapshot()) != snaps[t]:
				seek_ok = false
		var seek_silent := hits.is_empty() and done.is_empty()
		var resume_t := int(expected_hits[0]) - 1
		stage.seek_tick(resume_t)
		stage.step_tick(204 - resume_t)
		rec.call(style + "_seek_parity_and_resume", seek_ok and seek_silent and hits == expected_hits and done == [200], "seek_ok=%s silent=%s resumed=%s" % [str(seek_ok), str(seek_silent), str(hits)])

	# 2. Mixed timing (per-entry style override: stage 2 heavy inside light combo)
	var mix_opts := base_opts.duplicate()
	mix_opts["styles"] = {"left_1": "light_quick"}
	hits.clear(); done.clear()
	var ok_mix := stage.play_choreography(_combo_spec(200, true, "heavy_deliberate"), mix_opts)
	stage.step_tick(204)
	rec.call("mixed_style_override", ok_mix and hits == [32, 69, 108], "played=%s hits=%s" % [str(ok_mix), str(hits)])

	var jump := _combo_spec(200, false)
	var finish: Dictionary = jump.tracks.moves.back()
	finish.jump_height = 0.46
	finish.jump_pose = 0.92
	var limited := mix_opts.duplicate()
	limited.jump_pose_limits = {"left_1":0.1}
	var capped := stage.play_choreography(jump.duplicate(true), limited)
	capped = capped and is_equal_approx(stage.spec.track("clips").back().jump_pose, 0.1)
	limited.jump_pose_limits = {"left_1":true}
	var invalid_limit := stage.play_choreography(jump.duplicate(true), limited)
	finish.jump_pose = 1.1
	var invalid_pose := stage.play_choreography(jump, mix_opts)
	rec.call("jump_pose_limits", capped and not invalid_limit and not invalid_pose,
		"capped=%s invalid_limit=%s invalid_pose=%s" % [capped, invalid_limit, invalid_pose])

	# 3. Malformed inputs rejected (missing marker, invalid order, inverted trim)
	var ok_bad_marker := stage.play_choreography(_combo_spec(200, false, "", "no_such_marker"), mix_opts)
	var ok_bad_after := stage.play_choreography(_combo_spec(200, false, "", "", "future_stage"), mix_opts)
	var ok_bad_trim := stage.play_choreography(_combo_spec(200, false, "", "", "", true), mix_opts)
	rec.call("malformed_inputs_rejected", (not ok_bad_marker) and (not ok_bad_after) and (not ok_bad_trim), "marker=%s after=%s trim=%s" % [str(ok_bad_marker), str(ok_bad_after), str(ok_bad_trim)])

	# 4. Stale hits check: valid mid-action -> invalid playback -> step -> 0 stale events -> clean replay
	hits.clear(); done.clear()
	stage.play_choreography(_combo_spec(200, false), mix_opts)
	stage.step_tick(40)  # past hit_1 (32), before hit_2 (57) & hit_3 (91)
	hits.clear(); done.clear()
	var ok_fail := stage.play_choreography(_combo_spec(200, false, "", "missing_m"), mix_opts)
	stage.step_tick(120)
	var no_stale := (not ok_fail) and hits.is_empty() and done.is_empty() and stage.spec == null
	hits.clear(); done.clear()
	var ok_replay := stage.play_choreography(_combo_spec(200, false), mix_opts)
	stage.step_tick(204)
	rec.call("stale_hits_prevented_and_replay", no_stale and ok_replay and hits == [32, 57, 91], "no_stale=%s replay_hits=%s" % [str(no_stale), str(hits)])

	# 5. Strict clip bounds: clip overflow (t=80 + dur=30 = 110 > 100) warns by default, fails under strict_clip_bounds=true
	var overflow_spec := {
		"version": 1, "id": "strict_bounds_test", "duration_ticks": 100, "default_pose_fps": 24,
		"caster": "left_1", "target": "right_0",
		"tracks": {"clips": [{"t": 80, "actor": "caster", "clip": "sword_ready", "duration": 30}]},
	}
	var ok_default_over := stage.play_choreography(overflow_spec, base_opts)
	var strict_opts := base_opts.duplicate()
	strict_opts["strict_clip_bounds"] = true
	var ok_strict_over := stage.play_choreography(overflow_spec, strict_opts)
	rec.call("strict_clip_bounds_opt_in", ok_default_over and (not ok_strict_over), "default=%s strict=%s" % [str(ok_default_over), str(ok_strict_over)])

	# Missing clip IDs must not leave a partially playing timeline.
	var missing := overflow_spec.duplicate(true)
	missing.tracks.clips[0].clip = "missing_regression_clip"
	var rejected := not stage.play_choreography(missing, base_opts) and stage.spec == null
	var empty_root := base_opts.duplicate()
	empty_root.motions_root = ""
	var no_root := not stage.play_choreography(overflow_spec, empty_root) and stage.spec == null
	var recovered := stage.play_choreography(overflow_spec, base_opts)
	rec.call("missing_clip_replay", rejected and no_root and recovered,
		"missing=%s empty_root=%s replay=%s" % [rejected, no_root, recovered])

	# 6. Existing single move preserved
	hits.clear(); done.clear()
	var ok_single := stage.play_choreography(str(args["single_move"]), mix_opts)
	stage.step_tick(stage.get_duration_ticks() + 4)
	rec.call("single_move_preserved", ok_single and hits.size() == 1 and done.size() == 1, "played=%s hits=%s done=%s" % [str(ok_single), str(hits), str(done)])

	# A sticky isolated shot must restore both meshes and contact shadows.
	var extra := stage.spawn_actor(&"left_0", str(args["bundle"]), &"default")
	var shot := _combo_spec(200, false)
	shot.tracks.camera = [{"t":0, "space":"neutral_25d", "isolate_duel":true},
		{"t":10, "space":"neutral_25d", "isolate_duel":false}]
	var started := stage.play_choreography(shot, mix_opts)
	stage.step_tick(6)
	var hidden := extra != null and extra._actor_opacity < 0.001 and a_l._actor_opacity == 1.0 and a_r._actor_opacity == 1.0
	var shadow: MeshInstance3D = stage._contact.get("left_0")
	var faded := shadow == null or float(shadow.material_override.get_shader_parameter("strength")) < 0.001
	stage.step_tick(10)
	var restored := extra != null and extra._actor_opacity == 1.0 and (shadow == null or float(shadow.material_override.get_shader_parameter("strength")) > 0.0)
	rec.call("isolate_duel_restore", started and hidden and faded and restored,
		"hidden=%s faded=%s restored=%s" % [hidden, faded, restored])

	# Force the blade tip beyond a narrow vertical frame, then restore the authored lens.
	var lens := stage.camera
	var tip := a_l.get_socket_world("blade_tip").origin
	rec.call("slot_weapon_anchor", stage.resolve_anchor("left_1.socket:blade_tip").is_equal_approx(tip), str(tip))
	stage._spawn_vfx_entry({"type":"hit_spark","style":"star","at":"left_1.socket:blade_tip","follow":true}, stage.get_tick(), 99)
	var spark := stage._vfx.back() as LuminaHitSpark
	var saved := a_l.position
	a_l.position += Vector3.UP
	spark.step_tick()
	rec.call("follow_socket", spark.global_position.is_equal_approx(tip + Vector3.UP), str(spark.global_position))
	a_l.position = saved
	rec.call("empty_attachment", stage.resolve_anchor("left_1.attachment:back").is_equal_approx(a_l.get_anchor("chest")), "chest fallback")
	var focus := tip - Vector3.UP * 1.0
	var view := {"pos":focus + Vector3.BACK * 4.0, "look":focus, "fov":18.0,
		"frame_blade":true, "roll":0.0, "shake":Vector3.ZERO}
	stage._apply_camera(view)
	var widened := lens.fov
	var tip_y := lens.unproject_position(tip).y / lens.get_viewport().get_visible_rect().size.y
	view.frame_blade = false
	stage._apply_camera(view)
	rec.call("blade_framing", widened > 18.0 and widened <= 34.0 and tip_y >= 0.049 and is_equal_approx(lens.fov,18.0),
		"widened=%s tip_y=%s restored=%s" % [widened, tip_y, lens.fov])

	# Switch the second strike to a moving formation slot, then return.
	var rival := stage.spawn_actor(&"right_1", str(args["bundle"]), &"default")
	var chain := _combo_spec(200, false)
	chain.tracks.pose = [{"t":0,"actor":"right_1","root":[0,0,0]},
		{"t":62,"actor":"right_1","root":[0.55,0,0.24]},
		{"t":100,"actor":"right_1","root":[0,0,0]}]
	chain.tracks.moves[1].hits[0].target = "right_1"
	chain.tracks.moves[1].aim_blade = "right_1"
	var destinations := []
	# Measure inside the signal. The target can move again before step_tick returns.
	var anchor_errors := []
	var positions := []
	stage.hit_frame.connect(func(_id, _src, dst, _idx, point):
		destinations.append(str(dst))
		if str(dst) == "right_1":
			anchor_errors.append(rival.get_anchor("chest").distance_to(point))
		positions.append(point))
	var switched := stage.play_choreography(chain, mix_opts)
	stage.step_tick(1)
	var origin := rival.global_position
	stage.step_tick(57)
	var travel := rival.global_position.distance_to(origin)
	var accuracy: float = anchor_errors[0] if anchor_errors.size() == 1 else INF
	stage.step_tick(60)
	var ordered := destinations == ["right_0", "right_1", "right_0"]
	stage.seek_tick(57)
	var replay := rival.get_anchor("chest").distance_to(positions[1]) if positions.size() == 3 else INF
	rec.call("moving_target_switch", switched and ordered and travel > 0.1 and accuracy < 0.001 and replay < 0.001,
		"slots=%s travel=%s anchor=%s replay=%s" % [destinations, travel, accuracy, replay])

	# Follow a moving second target through contact, then return to the first.
	var chase := chain.duplicate(true)
	for i in 3:
		var move: Dictionary = chase.tracks.moves[i]
		move.pursue = "right_1" if i == 1 else "target"
		move.pursuit_gap_m = 1.2
		move.root_motion = false
		move.hits[0].erase("target")
	destinations.clear()
	var began := stage.play_choreography(chase, mix_opts)
	stage.step_tick(56)
	var expected := rival.global_position + Vector3.LEFT * 1.2
	stage.step_tick()
	var at_contact := a_l.global_position
	var miss := Vector2(expected.x - at_contact.x, expected.z - at_contact.z).length()
	stage.step_tick(34)
	var back := absf(a_l.global_position.z - a_r.global_position.z)
	stage.seek_tick(57)
	var drift := at_contact.distance_to(a_l.global_position)
	rec.call("chained_pursuit", began and destinations == ["right_0", "right_1", "right_0"] and miss < .001 and back < .001 and drift < .001,
		"slots=%s miss=%s back=%s replay=%s" % [destinations, miss, back, drift])
	chase.tracks.moves[1].pursue = "right_9"
	rec.call("reject_absent_pursuit", not stage.play_choreography(chase, mix_opts) and stage.spec == null)

	# Two simultaneous attacks, one following a raised target. A timed counter
	# must cancel only its victim's later strike, with the same result on seek.
	var assault := _combo_spec(120, false)
	assault.tracks.camera[0].merge({"distance":11.5,"height":1.5,"pitch_deg":-15.0}, true)
	var strike: Dictionary = assault.tracks.moves[0].duplicate(true)
	strike.erase("stage_id")
	strike.hits = [{"at": "contact", "id": "a", "hit_index": 1}]
	strike.merge({"pursue":"right_1", "intercept_height":true, "interruptible":true,
		"pursuit_gap_m":1.2, "root_motion":false, "style":"light_quick"}, true)
	var ally := strike.duplicate(true)
	ally.actor = "left_0"
	ally.pursue = "right_0"
	ally.hits[0].id = "b"
	assault.tracks.moves = [strike, ally]
	assault.tracks.pose = [{"actor":"right_1","t":0,"root":[0,0,0],
		"bones":{"rightUpperArm":[0,20,66],"leftUpperArm":[0,-20,-66],
			"rightLowerArm":[0,40,0],"leftLowerArm":[0,-40,0]}},
		{"actor":"right_1","t":28,"root":[0,1.1,0]}]
	stage.equip_weapon(&"left_0", str(args["weapon"]))
	var baseline := assault.duplicate(true)
	baseline.tracks.moves[0].intercept_height = false
	stage.play_choreography(baseline, mix_opts)
	stage.step_tick(32)
	var base_y := a_l.global_position.y
	stage.step_tick(40)
	var end_y := a_l.global_position.y
	destinations.clear()
	var both := stage.play_choreography(assault, mix_opts)
	stage.step_tick(32)
	if args.frames != "":
		await RenderingServer.frame_post_draw
		rec.call("capture_strike", root.get_texture().get_image().save_png(str(args.frames).path_join("strike.png")) == OK)
	var apex := a_l.global_position.y
	var at_once := destinations.duplicate()
	stage.step_tick(40)
	var landed := absf(a_l.global_position.y-end_y) < .001
	stage.seek_tick(32)
	rec.call("simultaneous_air_intercept", both and at_once.size() == 2 and at_once.has("right_0") and at_once.has("right_1") and absf(apex-base_y-1.1) < .001 and landed and absf(a_l.global_position.y-apex) < .001,
		"hits=%s height=%s landed=%s" % [at_once,apex,landed])
	assault.tracks.events = [{"t":24,"source":"target","target":"caster","type":"hit_frame",
		"id":"counter","hit_index":3,"target_reaction":"hit_light"}]
	destinations.clear()
	var counter := stage.play_choreography(assault, mix_opts)
	stage.step_tick(32)
	if args.frames != "":
		await RenderingServer.frame_post_draw
		rec.call("capture_counter", root.get_texture().get_image().save_png(str(args.frames).path_join("counter.png")) == OK)
	var down := a_l.global_position.y
	stage.seek_tick(32)
	rec.call("counter_interrupt", counter and destinations == ["left_1","right_0"] and down < apex and absf(a_l.global_position.y-down) < .001,
		"hits=%s height=%s" % [destinations,down])

	var fighter: LuminaActorFSM = stage.fsms["left_1"]
	rec.call("cancelled_arm_and_trail", fighter.recovery_start == 24 and not stage._trails.has("left_1")
		and fighter.last_base == fighter.idle_pose(32), "attack base replaced by live idle")
	stage.stop_choreography()
	var configured := stage.configure_idle(&"left_1", {"phase_ticks":17, "blend_in_ticks":3,
		"recovery_ticks":6, "after_action":true})
	var bad := stage.configure_idle(&"left_1", {"phase_ticks":-1})
	rec.call("idle_settings", configured and not bad and fighter.idle_phase_ticks == 17
		and not stage.configure_idle(&"left_1", {"recovery_tiks":5}), "invalid settings rejected")
	stage.step_tick(8)
	var chest_idx := a_l.bone_index("chest")
	var waiting := a_l.skeleton.get_bone_pose_rotation(chest_idx)
	var home := a_l.global_position
	stage.step_tick(15)
	var ready := a_l.skeleton.get_bone_pose_rotation(chest_idx)
	rec.call("between_turn_motion", not ready.is_equal_approx(waiting) and home.is_equal_approx(a_l.global_position),
		"chest rotation changed without root drift")
	if args.frames != "":
		await RenderingServer.frame_post_draw
		rec.call("capture_wait", root.get_texture().get_image().save_png(str(args.frames).path_join("waiting.png")) == OK)
	var reacted := stage.trigger_target_reaction(&"left_1", &"hit_heavy")
	var span := fighter.duration
	stage.step_tick(1)
	var enter := fighter.overlay_weight
	stage.step_tick(3)
	var peak := fighter.overlay_weight
	var pushed := home.distance_to(a_l.global_position)
	if args.frames != "":
		await RenderingServer.frame_post_draw
		rec.call("capture_recoil", root.get_texture().get_image().save_png(str(args.frames).path_join("recoil.png")) == OK)
	stage.step_tick(span - 5)
	var leave := fighter.overlay_weight
	stage.step_tick(1)
	rec.call("idle_hit_idle", reacted and enter > 0 and enter < peak and peak == 1.0 and leave < peak and leave > 0
		and pushed > .01 and home.is_equal_approx(a_l.global_position) and fighter.state == &"idle"
		and fighter.overlay_weight == 0 and fighter.last_base == fighter.idle_pose(23 + span),
		"weight=%s/%s/%s push=%s span=%s" % [enter,peak,leave,pushed,span])
	if args.frames != "":
		await RenderingServer.frame_post_draw
		rec.call("capture_recovered", root.get_texture().get_image().save_png(str(args.frames).path_join("recovered.png")) == OK)
	stage.trigger_target_reaction(&"left_1", &"hit_light")
	stage.step_tick(3)
	stage.trigger_target_reaction(&"left_1", &"hit_heavy")
	stage.step_tick(fighter.duration)
	rec.call("repeat_hit_home", a_l.global_position.is_equal_approx(home), "no accumulated recoil")
	var next_phase := fighter.idle_pose(stage.get_tick())
	var next_play := stage.play_choreography(assault, mix_opts)
	rec.call("phase_across_actions", next_play and next_phase == fighter.idle_pose(0), "no idle clock reset")
	stage.step_tick(32)
	var arm_idx := a_l.bone_index("rightUpperArm")
	var arm := a_l.skeleton.get_bone_pose_rotation(arm_idx)
	stage.seek_tick(32)
	rec.call("recovery_seek", arm.is_equal_approx(a_l.skeleton.get_bone_pose_rotation(arm_idx)), "same arm after seek")
	# A bystander is struck while the active fighter keeps playing a three-hit combo.
	var turn := _combo_spec(200, false)
	turn.tracks.events = [{"t":18, "type":"hit_frame", "source":"caster", "target":"right_1",
		"hit_index":4, "target_reaction":"hit_light"}]
	var waiting_fsm: LuminaActorFSM = stage.fsms["right_1"]
	stage.configure_idle(&"right_1", {"phase_ticks":39})
	hits.clear()
	var started_turn := stage.play_choreography(turn, mix_opts)
	stage.step_tick(17)
	var standby_home := rival.global_position
	stage.step_tick(4)
	var flinched := waiting_fsm.state == &"hit_light" and rival.global_position.distance_to(standby_home) > .01
	stage.step_tick(45)
	var resumed := waiting_fsm.state == &"idle" and rival.global_position.is_equal_approx(standby_home) and waiting_fsm.last_base == waiting_fsm.idle_pose(66)
	stage.step_tick(141)
	rec.call("off_turn_reaction", started_turn and flinched and resumed and hits == [18,32,57,91],
		"flinched=%s resumed=%s hits=%s" % [flinched,resumed,hits])
	rec.call("completed_action_idle", fighter.last_base == fighter.idle_pose(207), "returned after combo")
	stage.stop_choreography()
	stage.trigger_target_reaction(&"left_1", &"ko")
	stage.step_tick(72)
	rec.call("ko_holds", fighter.state == &"ko" and fighter.overlay_weight == 1.0, "no auto revival")

	stage.queue_free()
	await process_frame
	await process_frame
	var teardown_clean := not is_instance_valid(stage)
	rec.call("teardown_clean", teardown_clean, str(teardown_clean))
	LuminaBundleLoader.clear_cache()

	_finish(args, checks, failures)


func _finish(args: Dictionary, checks: Array[Dictionary], failures: Array[String]) -> void:
	var payload := {
		"ok": failures.is_empty(),
		"checks_total": checks.size(),
		"checks_passed": checks.size() - failures.size(),
		"checks": checks,
		"failures": failures,
	}
	var rpath := str(args["report"])
	if rpath != "":
		var fh := FileAccess.open(rpath, FileAccess.WRITE)
		if fh != null:
			fh.store_string(JSON.stringify(payload, "  ") + "\n")
			fh.close()
	print("MULTISTAGE_CHECK=" + JSON.stringify(payload))
	quit(0 if failures.is_empty() else 1)
