# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Who dies of a hit: with `ko_slots` the target goes down for good on the hit marked `fatal`, or on the last one, and not before; without
## it the same skill only does what its hits say.
##   redot --headless --path project --script res://tests/fatal_hit_check.gd

const CHARACTER := "res://samples/compiled/characters/seed_san"

var _failed := 0


func _initialize() -> void:
	_run.call_deferred()


func _check(what: String, ok: bool, detail: Variant = "") -> void:
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", what, detail])
	_failed += 0 if ok else 1


func _hit(t: int, reaction: String, more := {}) -> Dictionary:
	var e := {"t": t, "type": "hit_frame", "id": "hit_%d" % t, "source": "caster", "target": "target", "hit_index": 1, "target_reaction": reaction, "knockback": 0.3}
	e.merge(more)
	return e


## The target's state after the first hit and after the second.
func _states(stage: LuminaStage, hits: Array, opts: Dictionary) -> Array:
	stage.fsms["right_0"].reset()
	var o := {"caster": "left_0", "target": "right_0"}
	o.merge(opts)
	stage.play_choreography({"version": 1, "id": "fatal_check", "duration_ticks": 90, "tracks": {"events": hits}}, o)
	stage.step_tick(15)
	var first := str(stage.fsms["right_0"].state)
	stage.step_tick(30)
	return [first, str(stage.fsms["right_0"].state)]


func _run() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.spawn_actor(&"left_0", CHARACTER)
	stage.spawn_actor(&"right_0", CHARACTER)
	var plain := [_hit(10, "hit_light"), _hit(40, "knockdown")]
	var lives := _states(stage, plain, {})
	_check("who lives is thrown down by the last hit", lives == ["hit_light", "knockdown"], lives)
	var dies := _states(stage, plain, {"ko_slots": ["right_0"]})
	_check("who dies does so on the last hit, not before", dies == ["hit_light", "ko"], dies)
	var other := _states(stage, plain, {"ko_slots": ["right_1"]})
	_check("somebody else's death changes nothing", other == ["hit_light", "knockdown"], other)
	var marked := _states(stage, [_hit(10, "hit_light", {"fatal": true}), _hit(40, "hit_light")], {"ko_slots": ["right_0"]})
	_check("a marked hit kills in place of the last", marked[0] == "ko", marked)
	var there: Array = []
	for down in [[], ["right_0"]]:
		stage.fsms["right_0"].reset()
		stage.play_choreography({"version": 1, "id": "fatal_check", "duration_ticks": 200, "tracks": {"events": [_hit(20, "hit_heavy", {"knockback": 0.0})], "pose": [
			{"t": 0, "actor": "target", "root": [0, 0, 0]}, {"t": 20, "actor": "target", "root": [0, 0, 0]}, {"t": 32, "actor": "target", "root": [-0.7, 0, 0]},
			{"t": 100, "actor": "target", "root": [-0.7, 0, 0]}, {"t": 150, "actor": "target", "root": [0, 0, 0]}]}}, {"caster": "left_0", "target": "right_0", "ko_slots": down, "preserve_ko": true})
		stage.step_tick(35)                                  # pushed all the way by tick 32; who lives sets off for home as soon as they have recovered
		var pushed: float = stage.actors["right_0"].global_position.x
		stage.step_tick(160)
		var later: float = stage.actors["right_0"].global_position.x
		stage.stop_choreography()
		stage.step_tick(5)
		there.append([pushed, later, stage.actors["right_0"].global_position.x])
	_check("who lives comes back to their place", there[0][0] - there[0][1] > 0.6, there[0])
	_check("who dies stays where the blow threw them, after the skill too", absf(there[1][0] - there[1][1]) < 0.02 and absf(there[1][0] - there[1][2]) < 0.02 and there[1][0] - there[0][1] > 0.6, there[1])
	stage.revive_actor(&"right_0")
	stage.step_tick(200)
	_check("and is home again when brought back", absf(stage.actors["right_0"].global_position.x - there[0][1]) < 0.02, stage.actors["right_0"].global_position.x)
	print("FATAL_HIT_CHECK failed: %d" % _failed)
	quit(_failed)
