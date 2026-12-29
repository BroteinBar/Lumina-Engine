# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Portable headless GDScript test of simultaneous AoE hit delivery, target reactions,
## replay determinism, and seek determinism on a real extracted core SDK host.
##
## Pass external sample paths via CLI args (defaults to relative lookup only if omitted):
##   --bundle <char_dir> --weapon <weapon_dir> --motions <motions_dir> --choreo <aoe_yaml>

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


func _snap(stage: LuminaStage, slots: Array[String]) -> Dictionary:
	var cam: Camera3D = stage.find_child("Camera3D", true, false)
	var pos := {}
	for s in slots:
		var a: LuminaActor = stage.actors.get(s)
		if a != null:
			pos[s] = a.global_position
	return {
		"tick": stage.get_tick(),
		"pos": pos,
		"cam_pos": cam.global_position if cam != null else Vector3.ZERO,
		"cam_fov": cam.fov if cam != null else 0.0,
	}


func _max_pos_diff(a: Dictionary, b: Dictionary) -> float:
	var mx := 0.0
	var pa: Dictionary = a["pos"]
	var pb: Dictionary = b["pos"]
	for s in pa:
		if pb.has(s):
			mx = maxf(mx, (pa[s] as Vector3).distance_to(pb[s] as Vector3))
	mx = maxf(mx, (a["cam_pos"] as Vector3).distance_to(b["cam_pos"] as Vector3))
	return mx


func _check_ground_contact() -> void:
	for locked in [false, true]:
		var actor := Node3D.new()
		var sigil := LuminaAoeSigil.new()
		root.add_child(actor)
		root.add_child(sigil)
		sigil.setup([{"slot": "right_0", "actor": actor}], {"hit_tick": 1, "lock_on_hit": locked, "sustain_ticks": 48, "sunbeam": true}, null)
		_check(sigil.duration >= 59, "Cut off the sustained sigil before the fade")
		sigil.step_tick()
		actor.position = Vector3(1, 0.2, 0)
		sigil.step_tick()
		_check(sigil.target_pos(0) == Vector3.RIGHT, "Sigil lost ground contact before the hit")
		actor.position = Vector3(2, 0.3, 0)
		sigil.step_tick()
		_check(sigil.target_pos(0).x == (1.0 if locked else 2.0), "Wrong sigil position after recoil")
		sigil.free()
		actor.free()


func _run() -> void:
	_check_ground_contact()
	var args := _parse_args()
	var bundle := str(args.get("bundle", "res://samples/compiled/characters/seed_san"))
	var weapon := str(args.get("weapon", "res://samples/compiled/weapons/anime_sword_1h"))
	var motions := str(args.get("motions", "res://samples/compiled/motions"))
	var choreo := str(args.get("choreo", "res://samples/choreography/aoe_ultimate_4v4.yaml"))
	if bundle == "" or choreo == "":
		push_error("Usage: -- --bundle <dir> --weapon <dir> --motions <dir> --choreo <yaml>")
		quit(2)
		return

	if args.has("bundle"):
		_check(not DirAccess.dir_exists_absolute("res://samples"), "clean core SDK host must not contain res://samples")

	var stage: LuminaStage = (load(STAGE_SCENE) as PackedScene).instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset("diamond_4v4")

	var all_slots: Array[String] = ["left_0", "left_1", "right_0", "right_1", "right_2", "right_3"]
	for s in all_slots:
		var act := stage.spawn_actor(StringName(s), bundle, &"default")
		_check(act != null, "spawn_actor failed for slot %s" % s)
	if weapon != "":
		_check(stage.equip_weapon(&"left_1", weapon), "equip_weapon failed on left_1")

	var hits: Array[Dictionary] = []
	var completed: Array[int] = []
	stage.hit_frame.connect(func(action_id, caster, target, hit_idx, _payload):
		hits.append({
			"tick": stage.get_tick(),
			"action_id": str(action_id),
			"caster": str(caster),
			"target": str(target),
			"hit_index": int(hit_idx),
		})
	)
	stage.action_completed.connect(func(_action_id, _caster):
		completed.append(stage.get_tick())
	)

	var opts := {"motions_root": motions}
	if weapon != "":
		opts["weapon_bundle_dir"] = weapon

	# 1. Forward pass 1: verify simultaneous AoE hit delivery at tick 94 across right_0..right_3
	hits.clear()
	completed.clear()
	_check(stage.play_choreography(choreo, opts), "pass 1 play_choreography failed")
	var dur := stage.get_duration_ticks()
	var probes := [0, 78, 94, 110, dur]
	var snaps_p1 := {}
	var reaction_states_at_95 := {}
	snaps_p1[0] = _snap(stage, all_slots)

	var steps := 0
	while steps < dur + 50:
		stage.step_tick(1)
		steps += 1
		var t := stage.get_tick()
		if probes.has(t) and not snaps_p1.has(t):
			snaps_p1[t] = _snap(stage, all_slots)
		if t == 95 and reaction_states_at_95.is_empty():
			for rs in ["right_0", "right_1", "right_2", "right_3"]:
				var fsm: LuminaActorFSM = stage.fsms.get(rs)
				if fsm != null:
					reaction_states_at_95[rs] = str(fsm.state)
		if t >= dur and not completed.is_empty():
			break

	var hits_p1 := hits.duplicate(true)
	var comp_p1 := completed.duplicate()

	var hit_targets_at_94: Array[String] = []
	for h in hits_p1:
		if int(h["tick"]) == 94:
			hit_targets_at_94.append(str(h["target"]))
	var sorted_targets := hit_targets_at_94.duplicate()
	sorted_targets.sort()

	_check(sorted_targets == ["right_0", "right_1", "right_2", "right_3"],
		"expected simultaneous AoE hits on right_0..right_3 at tick 94, got %s (all hits=%s)" % [str(sorted_targets), str(hits_p1)])
	_check(hit_targets_at_94.size() == 4, "expected exactly 4 simultaneous AoE hit_frame events at tick 94, got %d" % hit_targets_at_94.size())
	_check(comp_p1 == [dur], "expected action_completed at tick %d, got %s" % [dur, str(comp_p1)])
	_check(reaction_states_at_95.get("right_0", "") == "hit_heavy", "right_0 reaction expected hit_heavy, got %s" % str(reaction_states_at_95))
	_check(reaction_states_at_95.get("right_1", "") == "hit_heavy", "right_1 reaction expected hit_heavy, got %s" % str(reaction_states_at_95))
	_check(reaction_states_at_95.get("right_2", "") == "ko", "right_2 reaction expected ko, got %s" % str(reaction_states_at_95))
	_check(reaction_states_at_95.get("right_3", "") == "ko", "right_3 reaction expected ko, got %s" % str(reaction_states_at_95))

	# 2. Replay pass 2: back-to-back replay must match pass 1 identically
	hits.clear()
	completed.clear()
	_check(stage.play_choreography(choreo, opts), "pass 2 replay play_choreography failed")
	var snaps_p2 := {}
	snaps_p2[0] = _snap(stage, all_slots)
	steps = 0
	while steps < dur + 50:
		stage.step_tick(1)
		steps += 1
		var t := stage.get_tick()
		if probes.has(t) and not snaps_p2.has(t):
			snaps_p2[t] = _snap(stage, all_slots)
		if t >= dur and not completed.is_empty():
			break

	var max_replay_diff := 0.0
	for pt in probes:
		if snaps_p1.has(pt) and snaps_p2.has(pt):
			max_replay_diff = maxf(max_replay_diff, _max_pos_diff(snaps_p1[pt], snaps_p2[pt]))
	_check(hits == hits_p1, "replay hit_frame list diverged from pass 1")
	_check(completed == comp_p1, "replay action_completed diverged from pass 1")
	_check(max_replay_diff < 0.001, "replay transform delta too large: %f m" % max_replay_diff)

	# 3. Mid-action stop + restart must clear state and deliver clean simultaneous AoE hits
	hits.clear()
	completed.clear()
	stage.play_choreography(choreo, opts)
	while stage.get_tick() < 85:
		stage.step_tick(1)
	stage.stop_choreography()
	for _s in 15:
		stage.step_tick(1)
	_check(hits.is_empty(), "stale hits emitted after stop_choreography: %s" % str(hits))
	stage.play_choreography(choreo, opts)
	steps = 0
	while steps < dur + 50:
		stage.step_tick(1)
		steps += 1
		if stage.get_tick() >= dur and not completed.is_empty():
			break
	_check(hits == hits_p1, "post-stop restart hit_frame list diverged from pass 1")

	# 4. Silent seek_tick + backward seek & resume re-delivery
	hits.clear()
	completed.clear()
	var max_seek_diff := 0.0
	for st in [110, 94, 78, 0, 94]:
		stage.seek_tick(st)
		max_seek_diff = maxf(max_seek_diff, _max_pos_diff(snaps_p1[st], _snap(stage, all_slots)))
	_check(hits.is_empty(), "silent seek_tick unexpectedly emitted hits: %s" % str(hits))
	_check(max_seek_diff < 0.001, "seek_tick transform delta too large: %f m" % max_seek_diff)

	# Seek back before hit tick 94 and resume stepping -> must re-deliver all 4 simultaneous hits
	stage.seek_tick(90)
	hits.clear()
	completed.clear()
	steps = 0
	while steps < dur + 50:
		stage.step_tick(1)
		steps += 1
		if stage.get_tick() >= dur and not completed.is_empty():
			break
	_check(hits == hits_p1, "backward seek + resume hit_frame list diverged: got %s" % str(hits))
	_check(completed == comp_p1, "backward seek + resume action_completed diverged")

	stage.queue_free()
	var out := {
		"ok": _failures.is_empty(),
		"checks": _checks,
		"failures": _failures,
		"hits_p1": hits_p1,
		"completed_p1": comp_p1,
		"reaction_states_at_95": reaction_states_at_95,
		"max_replay_diff_m": snappedf(max_replay_diff, 0.0001),
		"max_seek_diff_m": snappedf(max_seek_diff, 0.0001),
	}
	print("AOE_SIMULTANEOUS_RESULT=" + JSON.stringify(out))
	quit(0 if _failures.is_empty() else 1)
