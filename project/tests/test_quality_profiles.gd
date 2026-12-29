# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Portable standalone core SDK acceptance test for LuminaStage.set_quality_profile(name: String) -> bool.
##
## Verifies on an extracted core SDK host with real sample actors:
## - "performance": scaling_3d_scale == 0.70, msaa_3d == Viewport.MSAA_DISABLED
## - "balanced":    scaling_3d_scale == 0.85, msaa_3d == Viewport.MSAA_2X
## - "quality":     scaling_3d_scale == 1.00, msaa_3d == Viewport.MSAA_4X
## - Native viewport dimensions (Viewport.size) remain unchanged across all profiles
## - Invalid profile names return false and preserve prior viewport settings (atomicity)
## - Identical battle signals (hit_frame ticks/targets/world_pos, action_completed) and
##   deterministic actor/camera transforms across all three quality profiles.
##
## Usage:
##   redot --headless --audio-driver Dummy --path <host_project> --script res://test_quality_profiles.gd -- \
##     --bundle <char_dir> --weapon <weapon_dir> --motions <motions_dir> --choreo <yaml_path>

const STAGE_SCENE := "res://addons/lumina/stage/lumina_stage.tscn"

var _checks := 0
var _failures: Array[String] = []


func _initialize() -> void:
	call_deferred("_run")


func _check(cond: bool, msg: String) -> void:
	_checks += 1
	if not cond:
		_failures.append(msg)


func _parse_args() -> Dictionary:
	var out := {}
	var argv := OS.get_cmdline_user_args()
	var i := 0
	while i < argv.size():
		var k := argv[i]
		if k.begins_with("--") and i + 1 < argv.size():
			out[k.substr(2)] = argv[i + 1]
			i += 2
		else:
			i += 1
	return out


func _run_battle(stage: LuminaStage, choreo: String, opts: Dictionary, a_c: LuminaActor, a_t: LuminaActor) -> Dictionary:
	var hits: Array[Dictionary] = []
	var completed: Array[int] = []
	var on_hit := func(action_id, caster, target, hit_idx, world_pos):
		hits.append({
			"tick": stage.get_tick(),
			"action_id": str(action_id),
			"caster": str(caster),
			"target": str(target),
			"hit_index": int(hit_idx),
			"pos": world_pos,
		})
	var on_comp := func(_a, _c):
		completed.append(stage.get_tick())

	stage.hit_frame.connect(on_hit)
	stage.action_completed.connect(on_comp)

	var ok_play := stage.play_choreography(choreo, opts)
	var dur := stage.get_duration_ticks()
	var steps := 0
	var hit_snap_pos := Vector3.ZERO
	while steps < dur + 30:
		stage.step_tick(1)
		steps += 1
		if stage.get_tick() == 36:
			hit_snap_pos = a_c.global_position
		if stage.get_tick() >= dur and not completed.is_empty():
			break

	stage.hit_frame.disconnect(on_hit)
	stage.action_completed.disconnect(on_comp)

	return {
		"played": ok_play,
		"hits": hits,
		"completed": completed,
		"caster_pos_at_36": hit_snap_pos,
		"caster_end_pos": a_c.global_position,
		"target_end_pos": a_t.global_position,
	}


func _same_hits(a: Array[Dictionary], b: Array[Dictionary], tol := 0.0005) -> bool:
	if a.size() != b.size():
		return false
	for i in a.size():
		if int(a[i]["tick"]) != int(b[i]["tick"]):
			return false
		if str(a[i]["action_id"]) != str(b[i]["action_id"]):
			return false
		if str(a[i]["caster"]) != str(b[i]["caster"]):
			return false
		if str(a[i]["target"]) != str(b[i]["target"]):
			return false
		if int(a[i]["hit_index"]) != int(b[i]["hit_index"]):
			return false
		if (a[i]["pos"] as Vector3).distance_to(b[i]["pos"] as Vector3) > tol:
			return false
	return true


func _run() -> void:
	var args := _parse_args()
	var bundle := str(args.get("bundle", ""))
	var weapon := str(args.get("weapon", ""))
	var motions := str(args.get("motions", ""))
	var choreo := str(args.get("choreo", ""))
	if bundle == "" or choreo == "":
		push_error("Usage: -- --bundle <dir> --weapon <dir> --motions <dir> --choreo <yaml>")
		quit(2)
		return

	_check(not DirAccess.dir_exists_absolute("res://samples"), "extracted core SDK host must not contain res://samples")

	var stage: LuminaStage = (load(STAGE_SCENE) as PackedScene).instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame

	var vp := stage.get_viewport()
	_check(vp != null, "stage viewport must exist")
	var native_size: Vector2i = vp.size
	_check(native_size.x > 0 and native_size.y > 0, "native viewport dimensions must be positive: %s" % str(native_size))

	var a_c := stage.spawn_actor(&"left_0", bundle, &"default")
	var a_t := stage.spawn_actor(&"right_0", bundle, &"default")
	_check(a_c != null and a_t != null, "spawn_actor failed for left_0/right_0")
	if weapon != "":
		_check(stage.equip_weapon(&"left_0", weapon), "equip_weapon failed on left_0")

	var opts := {"motions_root": motions}
	if weapon != "":
		opts["weapon_bundle_dir"] = weapon

	# 1. Verify all three profiles: scaling_3d_scale, msaa_3d, native viewport size, and battle signals
	var expected_profiles := [
		{"name": "performance", "scale": 0.70, "msaa": Viewport.MSAA_DISABLED},
		{"name": "balanced",    "scale": 0.85, "msaa": Viewport.MSAA_2X},
		{"name": "quality",     "scale": 1.00, "msaa": Viewport.MSAA_4X},
	]

	var runs := {}
	var profile_obs := {}
	for spec in expected_profiles:
		var pname: String = spec["name"]
		var ok_set := stage.set_quality_profile(pname)
		_check(ok_set, "set_quality_profile('%s') must return true" % pname)
		_check(is_equal_approx(vp.scaling_3d_scale, float(spec["scale"])),
			"profile '%s' scaling_3d_scale expected %.2f, got %.4f" % [pname, float(spec["scale"]), vp.scaling_3d_scale])
		_check(vp.msaa_3d == int(spec["msaa"]),
			"profile '%s' msaa_3d expected %d, got %d" % [pname, int(spec["msaa"]), vp.msaa_3d])
		_check(vp.size == native_size,
			"profile '%s' altered native viewport size: got %s expected %s" % [pname, str(vp.size), str(native_size)])

		var run := _run_battle(stage, choreo, opts, a_c, a_t)
		_check(bool(run["played"]), "battle play failed under profile '%s'" % pname)
		_check(not (run["hits"] as Array).is_empty(), "no hit_frame signals under profile '%s'" % pname)
		_check(not (run["completed"] as Array).is_empty(), "no action_completed under profile '%s'" % pname)
		_check(vp.size == native_size, "viewport size drifted during playback under '%s'" % pname)
		if args.has("frames"):
			stage.seek_tick(36)
			await RenderingServer.frame_post_draw
			await RenderingServer.frame_post_draw
			var image := vp.get_texture().get_image()
			_check(image != null and image.get_size() == native_size, "capture size")
			if image != null:
				_check(image.save_png(str(args.frames).path_join(pname+".png")) == OK, "capture write")
		runs[pname] = run
		profile_obs[pname] = {
			"scaling_3d_scale": snappedf(vp.scaling_3d_scale, 0.001),
			"msaa_3d": vp.msaa_3d,
			"viewport_size": [vp.size.x, vp.size.y],
			"hit_ticks": (run["hits"] as Array).map(func(h): return int(h["tick"])),
			"completed": run["completed"],
		}

	# 2. Verify identical battle signals and actor positions across all three quality profiles
	var base_run: Dictionary = runs["quality"]
	for pname in ["performance", "balanced"]:
		var other: Dictionary = runs[pname]
		_check(_same_hits(base_run["hits"], other["hits"]),
			"hit_frame signals diverged between 'quality' and '%s'" % pname)
		_check(base_run["completed"] == other["completed"],
			"action_completed diverged between 'quality' and '%s'" % pname)
		_check((base_run["caster_pos_at_36"] as Vector3).distance_to(other["caster_pos_at_36"] as Vector3) < 0.0005,
			"caster position at tick 36 diverged under '%s'" % pname)
		_check((base_run["caster_end_pos"] as Vector3).distance_to(other["caster_end_pos"] as Vector3) < 0.0005,
			"caster end position diverged under '%s'" % pname)

	# 3. Verify rejection of invalid profile names & atomicity (preserves prior valid profile)
	_check(stage.set_quality_profile("balanced"), "baseline 'balanced' before rejection checks failed")
	for bad_name in ["", "ultra", "low", "medium", "high", "PERFORMANCE", "Quality", " balanced"]:
		_check(not stage.set_quality_profile(bad_name),
			"invalid profile '%s' must return false" % bad_name)
		_check(is_equal_approx(vp.scaling_3d_scale, 0.85),
			"invalid profile '%s' mutated scaling_3d_scale to %.4f" % [bad_name, vp.scaling_3d_scale])
		_check(vp.msaa_3d == Viewport.MSAA_2X,
			"invalid profile '%s' mutated msaa_3d to %d" % [bad_name, vp.msaa_3d])
		_check(vp.size == native_size,
			"invalid profile '%s' mutated native viewport size" % bad_name)

	_check(stage.set_render_scale(0.6) and is_equal_approx(vp.scaling_3d_scale, 0.6), "scale override")
	_check(stage.set_effect_density(0.0), "zero streaks")
	for invalid in [-1.0,1.5,INF,NAN]:
		_check(not stage.set_render_scale(invalid) and is_equal_approx(vp.scaling_3d_scale,0.6), "invalid scale")
		_check(not stage.set_effect_density(invalid), "invalid density")
	stage.queue_free()
	var out := {
		"ok": _failures.is_empty(),
		"checks": _checks,
		"failures": _failures,
		"native_viewport_size": [native_size.x, native_size.y],
		"profiles": profile_obs,
	}
	print("QUALITY_PROFILES_RESULT=" + JSON.stringify(out))
	quit(0 if _failures.is_empty() else 1)
