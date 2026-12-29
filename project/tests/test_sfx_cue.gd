# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Portable headless regression for LuminaStage sfx_cue timing, world position,
## silent seek, backward seek + resume, replay, and mid-action stop/restart on a real
## sample choreography augmented with a synthetic sfx_cue events track.
##
## Usage:
##   redot --headless --audio-driver Dummy --path <host_project> --script res://test_sfx_cue.gd -- \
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


func _same_events(a: Array[Dictionary], b: Array[Dictionary], tol := 0.0005) -> bool:
	if a.size() != b.size():
		return false
	for i in a.size():
		if int(a[i]["tick"]) != int(b[i]["tick"]):
			return false
		if str(a[i]["cue"]) != str(b[i]["cue"]):
			return false
		if (a[i]["pos"] as Vector3).distance_to(b[i]["pos"] as Vector3) > tol:
			return false
	return true


func _max_event_pos_diff(a: Array[Dictionary], b: Array[Dictionary]) -> float:
	var n := mini(a.size(), b.size())
	var mx := 0.0
	for i in n:
		mx = maxf(mx, (a[i]["pos"] as Vector3).distance_to(b[i]["pos"] as Vector3))
	return mx


func _run() -> void:
	var args := _parse_args()
	var bundle := str(args.get("bundle", ""))
	var weapon := str(args.get("weapon", ""))
	var motions := str(args.get("motions", ""))
	var choreo_path := str(args.get("choreo", ""))
	if bundle == "" or choreo_path == "":
		push_error("Usage: -- --bundle <dir> --weapon <dir> --motions <dir> --choreo <yaml>")
		quit(2)
		return

	var base_data: Variant = LuminaYamlParser.parse_file(choreo_path)
	if not (base_data is Dictionary):
		push_error("Failed to parse choreography: %s" % choreo_path)
		quit(2)
		return

	# Inject synthetic sfx_cue events onto the real sample choreography (caster & target roles)
	var synth_data: Dictionary = (base_data as Dictionary).duplicate(true)
	var tracks: Dictionary = synth_data.get("tracks", {})
	var events: Array = (tracks.get("events", []) as Array).duplicate(true)
	var synthetic_cues: Array[Dictionary] = [
		{"t": 5, "type": "sfx_cue", "cue": "synth_ready", "actor": "caster"},
		{"t": 24, "type": "sfx_cue", "cue": "synth_dash", "actor": "caster"},
		{"t": 36, "type": "sfx_cue", "cue": "synth_hit_1", "actor": "target"},
		{"t": 54, "type": "sfx_cue", "cue": "synth_hit_2", "actor": "target"},
		{"t": 70, "type": "sfx_cue", "cue": "synth_finisher_swing", "actor": "caster"},
		{"t": 70, "type": "sfx_cue", "cue": "synth_finisher_impact", "actor": "target"},
		{"t": 90, "type": "sfx_cue", "cue": "synth_settle", "actor": "caster"},
	]
	for sc in synthetic_cues:
		events.append(sc)
	tracks["events"] = events
	synth_data["tracks"] = tracks

	var stage: LuminaStage = (load(STAGE_SCENE) as PackedScene).instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame

	var a_c := stage.spawn_actor(&"left_0", bundle, &"default")
	var a_t := stage.spawn_actor(&"right_0", bundle, &"default")
	_check(a_c != null and a_t != null, "spawn_actor failed for left_0/right_0")
	if weapon != "":
		_check(stage.equip_weapon(&"left_0", weapon), "equip_weapon failed on left_0")

	var sfx_log: Array[Dictionary] = []
	var expected_chest_err := 0.0
	var completed: Array[int] = []

	var cue_role := {
		"synth_ready": "caster",
		"synth_dash": "caster",
		"synth_hit_1": "target",
		"synth_hit_2": "target",
		"synth_finisher_swing": "caster",
		"synth_finisher_impact": "target",
		"synth_settle": "caster",
	}

	stage.sfx_cue.connect(func(cue_id: StringName, world_pos: Vector3):
		var c_str := str(cue_id)
		if not cue_role.has(c_str):
			return
		var role_a: LuminaActor = a_c if cue_role[c_str] == "caster" else a_t
		var expected_pos := role_a.get_anchor("chest")
		var err := world_pos.distance_to(expected_pos)
		expected_chest_err = maxf(expected_chest_err, err)
		sfx_log.append({
			"tick": stage.get_tick(),
			"cue": c_str,
			"pos": world_pos,
			"chest_err_m": snappedf(err, 0.0001),
		})
	)
	stage.action_completed.connect(func(_a, _c): completed.append(stage.get_tick()))

	var opts := {"motions_root": motions}
	if weapon != "":
		opts["weapon_bundle_dir"] = weapon

	# 1. Forward pass 1: verify exact timing, count, ordering, and chest world_pos
	sfx_log.clear()
	completed.clear()
	_check(stage.play_choreography(synth_data, opts), "pass 1 play_choreography failed")
	var dur := stage.get_duration_ticks()
	var steps := 0
	while steps < dur + 30:
		stage.step_tick(1)
		steps += 1
		if stage.get_tick() >= dur and not completed.is_empty():
			break

	var log_p1 := sfx_log.duplicate(true)
	var comp_p1 := completed.duplicate()

	var expected_seq := [
		[5, "synth_ready"], [24, "synth_dash"], [36, "synth_hit_1"],
		[54, "synth_hit_2"], [70, "synth_finisher_swing"],
		[70, "synth_finisher_impact"], [90, "synth_settle"],
	]
	_check(log_p1.size() == expected_seq.size(),
		"expected %d synthetic sfx_cue events, got %d" % [expected_seq.size(), log_p1.size()])
	for i in mini(log_p1.size(), expected_seq.size()):
		_check(int(log_p1[i]["tick"]) == int(expected_seq[i][0]) and str(log_p1[i]["cue"]) == str(expected_seq[i][1]),
			"sfx_cue[%d] mismatch: got (%s, %s), expected (%s, %s)" % [
				i, str(log_p1[i]["tick"]), str(log_p1[i]["cue"]), str(expected_seq[i][0]), str(expected_seq[i][1]),
			])
		var wp: Vector3 = log_p1[i]["pos"]
		_check(wp.is_finite() and wp.length() > 0.1, "sfx_cue[%d] world_pos invalid: %s" % [i, str(wp)])
	_check(expected_chest_err < 0.001, "sfx_cue world_pos diverged from actor.get_anchor('chest') by %f m" % expected_chest_err)
	_check(comp_p1 == [dur], "expected action_completed at %d, got %s" % [dur, str(comp_p1)])

	# Verify world_pos tracks real caster movement (ready@5 vs finisher_swing@70) and distinguishes caster vs target@70
	var caster_move_m := (log_p1[0]["pos"] as Vector3).distance_to(log_p1[4]["pos"] as Vector3) if log_p1.size() >= 6 else 0.0
	var caster_vs_target_m := (log_p1[4]["pos"] as Vector3).distance_to(log_p1[5]["pos"] as Vector3) if log_p1.size() >= 6 else 0.0
	_check(caster_move_m > 0.3, "caster sfx_cue world_pos did not track motion (delta=%f m)" % caster_move_m)
	_check(caster_vs_target_m > 0.3, "same-tick caster vs target sfx_cue positions too close (%f m)" % caster_vs_target_m)

	# 2. Silent seek_tick across all cue ticks must emit ZERO sfx_cue signals
	sfx_log.clear()
	completed.clear()
	for st in [90, 70, 36, 5, 54, 0, 24]:
		stage.seek_tick(st)
	_check(sfx_log.is_empty(), "silent seek_tick unexpectedly emitted sfx_cue: %s" % str(sfx_log))
	_check(completed.is_empty(), "silent seek_tick unexpectedly emitted action_completed")

	# 3. Backward seek to tick 30 + resume must re-emit ONLY ticks [36, 54, 70, 70, 90] with identical positions
	stage.seek_tick(30)
	sfx_log.clear()
	completed.clear()
	steps = 0
	while steps < dur + 30:
		stage.step_tick(1)
		steps += 1
		if stage.get_tick() >= dur and not completed.is_empty():
			break
	var expected_tail := log_p1.slice(2)
	var resume_diff := _max_event_pos_diff(sfx_log, expected_tail)
	_check(_same_events(sfx_log, expected_tail),
		"backward seek(30)+resume sfx_cue mismatch: got %d events (diff=%f m)" % [sfx_log.size(), resume_diff])
	_check(completed == comp_p1, "backward seek+resume action_completed mismatch")

	# 4. Back-to-back replay must match pass 1 identically
	sfx_log.clear()
	completed.clear()
	_check(stage.play_choreography(synth_data, opts), "replay play_choreography failed")
	steps = 0
	while steps < dur + 30:
		stage.step_tick(1)
		steps += 1
		if stage.get_tick() >= dur and not completed.is_empty():
			break
	var replay_diff := _max_event_pos_diff(sfx_log, log_p1)
	_check(_same_events(sfx_log, log_p1), "replay sfx_cue sequence diverged (max_diff=%f m)" % replay_diff)
	_check(completed == comp_p1, "replay action_completed diverged")

	# 5. Mid-action stop_choreography() + restart: zero stale cues after stop, exact full sequence on restart
	sfx_log.clear()
	completed.clear()
	stage.play_choreography(synth_data, opts)
	while stage.get_tick() < 40:
		stage.step_tick(1)
	stage.stop_choreography()
	sfx_log.clear()
	for _s in 20:
		stage.step_tick(1)
	_check(sfx_log.is_empty(), "stale sfx_cue emitted after stop_choreography: %s" % str(sfx_log))
	stage.play_choreography(synth_data, opts)
	steps = 0
	while steps < dur + 30:
		stage.step_tick(1)
		steps += 1
		if stage.get_tick() >= dur and not completed.is_empty():
			break
	_check(_same_events(sfx_log, log_p1), "post-stop restart sfx_cue sequence diverged")

	stage.queue_free()
	var out := {
		"ok": _failures.is_empty(),
		"checks": _checks,
		"failures": _failures,
		"event_count": log_p1.size(),
		"max_chest_anchor_err_m": snappedf(expected_chest_err, 0.0001),
		"caster_motion_span_m": snappedf(caster_move_m, 0.0001),
		"same_tick_caster_vs_target_m": snappedf(caster_vs_target_m, 0.0001),
		"replay_max_pos_diff_m": snappedf(replay_diff, 0.0001),
		"seek_resume_max_pos_diff_m": snappedf(resume_diff, 0.0001),
	}
	print("SFX_CUE_RESULT=" + JSON.stringify(out))
	quit(0 if _failures.is_empty() else 1)
