# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Portable headless GDScript regression for LuminaActorFSM.configure_idle:
## defaults, JSON round-trip, invalid settings, atomicity, and zero-tick compatibility.

var _failures: Array[String] = []
var _checks := 0

func _initialize() -> void:
	call_deferred("_run")

func _check(cond: bool, msg: String) -> void:
	_checks += 1
	if not cond:
		_failures.append(msg)

func _state_tuple(fsm: LuminaActorFSM) -> Array:
	return [fsm.idle_phase_ticks, fsm.blend_in_ticks, fsm.recovery_ticks, fsm.idle_after_action]

func _run() -> void:
	# 1. Defaults & empty-dict reset
	var fsm := LuminaActorFSM.new()
	_check(_state_tuple(fsm) == [0, 2, 6, false], "initial defaults must be [0, 2, 6, false]")

	_check(fsm.configure_idle({"phase_ticks": 30, "blend_in_ticks": 4, "recovery_ticks": 12, "after_action": true}),
		"valid explicit configure_idle must return true")
	_check(_state_tuple(fsm) == [30, 4, 12, true], "configured values must match [30, 4, 12, true]")

	_check(fsm.configure_idle({}), "empty dict configure_idle must return true")
	_check(_state_tuple(fsm) == [0, 2, 6, false], "empty dict must reset all fields to defaults")

	# Partial dict resets omitted fields to defaults
	_check(fsm.configure_idle({"phase_ticks": 75}), "partial dict configure_idle must return true")
	_check(_state_tuple(fsm) == [75, 2, 6, false], "omitted keys in partial dict must reset to defaults")

	# 2. JSON round-trip (JSON.parse_string produces float numbers in GDScript)
	var src := {"phase_ticks": 45, "blend_in_ticks": 3, "recovery_ticks": 9, "after_action": true}
	var parsed: Variant = JSON.parse_string(JSON.stringify(src))
	_check(parsed is Dictionary, "JSON round-trip must produce Dictionary")
	_check(fsm.configure_idle(parsed), "JSON round-tripped dict with whole floats must succeed")
	_check(_state_tuple(fsm) == [45, 3, 9, true], "JSON round-trip must set exact integer/bool fields")

	# Boundary values 0 and 3600 via JSON round-trip
	var bounds: Variant = JSON.parse_string(JSON.stringify({
		"phase_ticks": 3600, "blend_in_ticks": 0, "recovery_ticks": 3600, "after_action": false,
	}))
	_check(fsm.configure_idle(bounds), "boundary values 0 and 3600 via JSON must succeed")
	_check(_state_tuple(fsm) == [3600, 0, 3600, false], "boundary values must apply cleanly")

	# 3. Invalid settings rejected & 4. Atomicity preserved
	_check(fsm.configure_idle({"phase_ticks": 120, "blend_in_ticks": 5, "recovery_ticks": 18, "after_action": true}),
		"baseline before invalid/atomicity checks must succeed")
	var expected_before := [120, 5, 18, true]

	var invalid_cases: Array[Dictionary] = [
		{"phase_ticks": -1},
		{"blend_in_ticks": -1},
		{"recovery_ticks": -1},
		{"phase_ticks": 3601},
		{"blend_in_ticks": 3601},
		{"recovery_ticks": 3601},
		{"phase_ticks": 1.5},
		{"blend_in_ticks": 0.25},
		{"recovery_ticks": 2.9},
		{"phase_ticks": NAN},
		{"blend_in_ticks": INF},
		{"recovery_ticks": -INF},
		{"phase_ticks": "10"},
		{"blend_in_ticks": true},
		{"recovery_ticks": null},
		{"phase_ticks": [1]},
		{"after_action": 1},
		{"after_action": 0},
		{"after_action": "true"},
		{"after_action": null},
		{"unknown_key": 1},
		{"phase": 10},
		# Atomicity: valid keys paired with one invalid key must NOT partially mutate state
		{"phase_ticks": 99, "recovery_ticks": -1},
		{"blend_in_ticks": 0, "after_action": "yes"},
		{"phase_ticks": 10, "blend_in_ticks": 1, "recovery_ticks": 2, "after_action": false, "typo": 0},
	]
	for i in invalid_cases.size():
		var ok := fsm.configure_idle(invalid_cases[i])
		_check(not ok, "invalid case %d must return false: %s" % [i, str(invalid_cases[i])])
		_check(_state_tuple(fsm) == expected_before,
			"atomicity violated on invalid case %d: got %s expected %s" % [i, str(_state_tuple(fsm)), str(expected_before)])

	# 5. Zero-tick compatibility
	_check(fsm.configure_idle({"phase_ticks": 0, "blend_in_ticks": 0, "recovery_ticks": 0, "after_action": false}),
		"zero-tick config must return true")
	_check(_state_tuple(fsm) == [0, 0, 0, false], "zero-tick fields must be [0, 0, 0, false]")

	# recovery_ticks == 0: recovering_pose at tick == recovery_start returns exact idle_pose (no NaN)
	fsm.last_base = {"chest": Quaternion(Vector3.UP, 0.4)}
	fsm.begin_recovery(10)
	var rec_pose := fsm.recovering_pose(10)
	var idl_pose := fsm.idle_pose(10)
	_check(rec_pose.size() == idl_pose.size() and not rec_pose.is_empty(),
		"zero-tick recovery pose must match non-empty idle_pose")
	for b in idl_pose:
		var q_rec: Quaternion = rec_pose.get(b, Quaternion.IDENTITY)
		var q_idl: Quaternion = idl_pose[b]
		_check(q_rec.is_finite() and q_rec.is_equal_approx(q_idl),
			"zero-tick recovery bone %s must equal idle_pose" % str(b))

	# blend_in_ticks == 0 and recovery_ticks == 0: hit reaction at rel == 0 has full overlay_weight 1.0
	_check(fsm.set_state(&"hit_light"), "set_state(hit_light) must return true")
	fsm.step(0)
	_check(is_equal_approx(fsm.overlay_weight, 1.0),
		"zero-tick blend_in/recovery must give overlay_weight 1.0 at rel=0, got %s" % str(fsm.overlay_weight))
	for b in fsm.overlay:
		var q: Quaternion = fsm.overlay[b]
		_check(q.is_finite(), "hit_light overlay bone %s must be finite at tick 0" % str(b))

	# Phase-offset invariance: idle_pose(0) with phase_ticks=30 == idle_pose(30) with phase_ticks=0
	var p30_at_0 := {}
	fsm.configure_idle({"phase_ticks": 30, "blend_in_ticks": 0, "recovery_ticks": 0, "after_action": false})
	p30_at_0 = fsm.idle_pose(0)
	fsm.configure_idle({"phase_ticks": 0, "blend_in_ticks": 0, "recovery_ticks": 0, "after_action": false})
	var p0_at_30 := fsm.idle_pose(30)
	for b in p0_at_30:
		_check((p30_at_0[b] as Quaternion).is_equal_approx(p0_at_30[b] as Quaternion),
			"phase_ticks=30 at tick 0 must match phase_ticks=0 at tick 30 for bone %s" % str(b))

	_check(fsm.configure_idle({"move":"quiet_stance","gestures":["look_left","shift_weight"]}), "gesture list")
	for bad in [{"move":"../clip"}, {"move":""}, {"gestures":"look_right"}, {"gestures":["unknown"]}, {"gestures":[1]}]:
		_check(not fsm.configure_idle(bad), "reject %s" % [bad])
		_check(fsm.idle_move == "quiet_stance" and fsm.gestures.size() == 2, "invalid config mutated state")
	var actor := LuminaActor.new()
	fsm.setup(actor)
	for gesture in ["look_left","look_right","shift_weight","adjust_grip"]:
		fsm.configure_idle({})
		var rest := fsm.idle_pose(30)
		var end := fsm.idle_pose(72)
		fsm.configure_idle({"gestures":[gesture]})
		_check((rest == fsm.idle_pose(30)) == (gesture == "adjust_grip"), gesture + " unarmed")
		_check(end == fsm.idle_pose(72), gesture + " release")
	actor.weapon = Node3D.new()
	actor.grip = LuminaWeaponGripIK.new()
	actor.grip.primary_hand = "left"
	fsm.configure_idle({"gestures":["adjust_grip"]})
	var bow := fsm.idle_pose(30)
	_check(bow.has("leftHand") and not bow.has("rightHand"), "left primary grip")
	actor.grip.grip_mode = LuminaTypes.GripMode.TWO_HANDED
	var greatsword := fsm.idle_pose(30)
	_check(not greatsword.has("leftHand") and not greatsword.has("rightHand"), "two-handed IK owns wrists")
	actor.weapon.free()
	actor.free()
	var result := {
		"ok": _failures.is_empty(),
		"checks": _checks,
		"failures": _failures,
	}
	print("IDLE_COMPAT_RESULT=" + JSON.stringify(result))
	quit(0 if _failures.is_empty() else 1)
