# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Portable headless GDScript JSON round-trip & validation regression for planned
## LuminaAmbientDirector.configure(config: Dictionary) -> bool (extends RefCounted).
##
## Run against a Redot host project containing LuminaAmbientDirector:
##   redot --headless --audio-driver Dummy --path <host_project> --script res://test_ambient_director.gd

const VALID_ACTIONS := [
	"look_left",
	"look_right",
	"shift_weight",
	"adjust_grip",
	"stretch",
	"nod",
]

var _checks := 0
var _failures: Array[String] = []


func _initialize() -> void:
	call_deferred("_run")


func _check(cond: bool, msg: String) -> void:
	_checks += 1
	if not cond:
		_failures.append(msg)


func _json_roundtrip(d: Dictionary) -> Dictionary:
	var parsed: Variant = JSON.parse_string(JSON.stringify(d))
	_check(parsed is Dictionary, "JSON round-trip must yield Dictionary")
	return parsed as Dictionary if parsed is Dictionary else {}


func _run() -> void:
	var dir := LuminaAmbientDirector.new()
	_check(dir is RefCounted, "LuminaAmbientDirector must extend RefCounted")

	# 1. Minimal valid config (direct & via JSON round-trip)
	var min_cfg := {"actors": {"left_0": ["nod"]}}
	_check(dir.configure(min_cfg), "minimal direct config must return true")
	_check(dir.configure(_json_roundtrip(min_cfg)), "minimal JSON round-trip config must return true")

	# 2. Full valid config with all 6 allowed actions & arbitrary nonempty actor names via JSON
	var full_cfg := {
		"seed": 42,
		"first_ticks": [60, 180],
		"gap_ticks": [120, 300],
		"rest_ticks": [30, 90],
		"max_active": 4,
		"actors": {
			"left_0": VALID_ACTIONS.duplicate(),
			"boss-alpha_99": ["look_left", "nod"],
			"unit.center": ["stretch", "shift_weight", "adjust_grip"],
		},
	}
	_check(dir.configure(_json_roundtrip(full_cfg)), "full JSON round-trip config must return true")

	# 3. Exact boundary values via JSON round-trip (JSON parses all numbers as float in GDScript!)
	var low_bounds := {
		"seed": 0,
		"first_ticks": [1, 1],
		"gap_ticks": [1, 1],
		"rest_ticks": [1, 1],
		"max_active": 1,
		"actors": {"a": ["look_left"]},
	}
	_check(dir.configure(_json_roundtrip(low_bounds)), "lower-bound JSON round-trip must return true")

	var actions_32: Array[String] = []
	for i in 32:
		actions_32.append(VALID_ACTIONS[i % VALID_ACTIONS.size()])
	var high_bounds := {
		"seed": 2147483647,
		"first_ticks": [1, 36000],
		"gap_ticks": [36000, 36000],
		"rest_ticks": [100, 36000],
		"max_active": 32,
		"actors": {"actor_max": actions_32},
	}
	_check(dir.configure(_json_roundtrip(high_bounds)), "upper-bound JSON round-trip must return true")

	# 4. Invalid configs rejected (both JSON round-tripped and direct GDScript edge values)
	var actions_33 := actions_32.duplicate()
	actions_33.append("nod")

	var invalid_json_cases: Array[Dictionary] = [
		# Missing / invalid actors
		{"seed": 1},
		{"actors": ["nod"]},
		{"actors": null},
		{"actors": {"": ["nod"]}},
		{"actors": {"left_0": []}},
		{"actors": {"left_0": "nod"}},
		{"actors": {"left_0": actions_33}},
		{"actors": {"left_0": ["jump"]}},
		{"actors": {"left_0": [1]}},
		{"actors": {"left_0": [true]}},
		{"actors": {"left_0": [null]}},
		# Seed invalid & booleans
		{"seed": -1, "actors": {"a": ["nod"]}},
		{"seed": 2147483648, "actors": {"a": ["nod"]}},
		{"seed": true, "actors": {"a": ["nod"]}},
		{"seed": false, "actors": {"a": ["nod"]}},
		{"seed": 1.5, "actors": {"a": ["nod"]}},
		{"seed": "42", "actors": {"a": ["nod"]}},
		{"seed": null, "actors": {"a": ["nod"]}},
		# Range fields invalid, inverted, wrong length, booleans
		{"first_ticks": [0, 10], "actors": {"a": ["nod"]}},
		{"gap_ticks": [-5, 10], "actors": {"a": ["nod"]}},
		{"rest_ticks": [1, 36001], "actors": {"a": ["nod"]}},
		{"first_ticks": [20, 10], "actors": {"a": ["nod"]}},
		{"gap_ticks": [10], "actors": {"a": ["nod"]}},
		{"rest_ticks": [1, 2, 3], "actors": {"a": ["nod"]}},
		{"first_ticks": 10, "actors": {"a": ["nod"]}},
		{"first_ticks": [true, 10], "actors": {"a": ["nod"]}},
		{"gap_ticks": [1, false], "actors": {"a": ["nod"]}},
		{"rest_ticks": [1.5, 10], "actors": {"a": ["nod"]}},
		{"gap_ticks": ["1", 10], "actors": {"a": ["nod"]}},
		# max_active invalid & booleans
		{"max_active": 0, "actors": {"a": ["nod"]}},
		{"max_active": -1, "actors": {"a": ["nod"]}},
		{"max_active": 33, "actors": {"a": ["nod"]}},
		{"max_active": true, "actors": {"a": ["nod"]}},
		{"max_active": false, "actors": {"a": ["nod"]}},
		{"max_active": 2.5, "actors": {"a": ["nod"]}},
		{"max_active": "2", "actors": {"a": ["nod"]}},
		# Unknown top-level fields
		{"unknown_key": 1, "actors": {"a": ["nod"]}},
		{"seeds": 1, "actors": {"a": ["nod"]}},
		{"max_actors": 2, "actors": {"a": ["nod"]}},
	]

	for i in invalid_json_cases.size():
		var rt := _json_roundtrip(invalid_json_cases[i])
		_check(not dir.configure(rt), "invalid JSON case %d must return false: %s" % [i, str(invalid_json_cases[i])])

	# Direct GDScript non-finite floats (not representable in JSON)
	var nonfinite_cases: Array[Dictionary] = [
		{"seed": NAN, "actors": {"a": ["nod"]}},
		{"seed": INF, "actors": {"a": ["nod"]}},
		{"first_ticks": [NAN, 10], "actors": {"a": ["nod"]}},
		{"gap_ticks": [1, INF], "actors": {"a": ["nod"]}},
		{"rest_ticks": [-INF, 10], "actors": {"a": ["nod"]}},
		{"max_active": NAN, "actors": {"a": ["nod"]}},
		{"max_active": INF, "actors": {"a": ["nod"]}},
	]
	for i in nonfinite_cases.size():
		_check(not dir.configure(nonfinite_cases[i]), "non-finite case %d must return false" % i)

	# 5. Re-configure succeeds cleanly after rejected calls (no poisoned state)
	_check(dir.configure(_json_roundtrip(full_cfg)), "valid configure after invalid calls must return true")

	var timeline := _schedule(93)
	_check(timeline.size() >= 10, "expected repeating room specials")
	_check(timeline == _schedule(93), "same seed produces the same schedule")
	_check(timeline != _schedule(94), "seed changes timing")
	var active_until := []
	var ready := {}
	var prior := ""
	var last_start := 0
	for event in timeline:
		var at: int = event[2]
		while not active_until.is_empty() and active_until.front() <= at:
			active_until.pop_front()
		_check(active_until.size() < 2, "overlap cap")
		_check(at - last_start >= 20, "staggered starts")
		_check(at >= ready.get(event[0],0), "rest after finish")
		_check(prior != event[0], "another actor is available")
		active_until.append(at + LuminaAmbientDirector.LENGTH)
		ready[event[0]] = at + LuminaAmbientDirector.LENGTH + 50
		prior = event[0]
		last_start = at
	_check_weights_and_places()
	var result := {
		"ok": _failures.is_empty(),
		"checks": _checks,
		"failures": _failures,
	}
	print("AMBIENT_DIRECTOR_TEST=" + JSON.stringify(result))
	quit(0 if _failures.is_empty() else 1)

func _schedule(seed_value: int) -> Array:
	var director := LuminaAmbientDirector.new()
	var config := {"seed":seed_value,"first_ticks":[20,40],"gap_ticks":[20,90],
		"rest_ticks":[50,60],"max_active":2,
		"actors":{"one":["nod"],"two":["stretch"],"three":["raise_hand"],"four":["present_palm"]}}
	var events := []
	var fsms := {}
	director.configure(config)
	for id in config.actors:
		director.set_activity(id,"sit",Transform3D.IDENTITY)
		fsms[id] = LuminaActorFSM.new()
	director.special_started.connect(func(id, action, at): events.append([id,action,at]))
	for tick in 3600:
		director.advance(config.actors,fsms)
	return events


func _check_weights_and_places() -> void:
	var d := LuminaAmbientDirector.new()
	var pool := [{"action":"nod","weight":1000,"cooldown_ticks":600},"stretch"]
	var config := {"seed":8,"first_ticks":[1,1],"gap_ticks":[1,1],"rest_ticks":[1,1],
		"actors":{"a":pool,"b":["nod"]}}
	_check(d.configure(_json_roundtrip(config)), "weighted entries")
	for bad in [{"action":"nod","weight":0},{"action":"nod","cooldown_ticks":-1},
			{"action":"nod","chance":1},{"action":"nod","weight":true}]:
		_check(not d.configure({"actors":{"a":[bad]}}), "invalid weighted entry")
	var anchors := {"seat":Transform3D.IDENTITY,"counter":Transform3D(Basis.IDENTITY,Vector3.RIGHT)}
	var fsms := {"a":LuminaActorFSM.new(),"b":LuminaActorFSM.new()}
	var events := []
	d.special_started.connect(func(_id,action,at): events.append([action,at]))
	_check(d.place_at("a","seat","stand",anchors),"seat available")
	for i in 900:
		d.advance(config.actors,fsms)
	_check(events.size() >= 3 and events[0][0] == "nod" and events[1][0] == "stretch"
		and events[2][0] == "stretch","per-action cooldown")
	var blocked := []
	d.route_blocked.connect(func(id,place,at): blocked.append([id,place,at]))
	var route := [{"pose":"stand","anchor":"seat","ticks":5},{"pose":"walk","anchor":"counter","ticks":20}]
	_check(d.play_route("a",route,anchors), "route admission")
	_check(d.place_at("b","counter","stand",anchors),"claim during approach")
	for i in 5:
		d.advance(config.actors,fsms)
	_check(blocked == [["a","counter",905]] and d.occupant("seat") == "a", "late conflict")
	d.remove("b")
	_check(d.place_at("a","counter","walk",anchors,30), "reclaim after removal")
	_check(d.interrupt("a") and d.occupant("counter") == "", "interrupted walk releases place")
