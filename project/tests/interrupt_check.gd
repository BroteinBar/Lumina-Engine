# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A game that decides while the fight runs: it stops a strike before it lands, too late to stop it, and answers with a strike of its own.
## Drawn nothing, scheduled nothing: every interrupt here comes from the host, as in docs/INTERRUPTS.md.
const HERO := "res://samples/compiled/characters/vroid_male"
const WEAPON := "res://samples/compiled/weapons/anime_sword_1h"
var stage: LuminaStage
var failed := 0
var hits := []


func _initialize() -> void:
	run.call_deferred()


func check(ok: bool, what: String) -> void:
	if not ok:
		failed += 1
		print("FAILED: ", what)


func strike(actor: String, other: String, flag := true) -> Dictionary:
	return {"version": 1, "id": "strike", "duration_ticks": 120, "caster": actor, "target": other, "tracks": {"moves": [
		{"stage_id": "cut", "actor": actor, "move": "blade_horizontal_slash", "style": "light_quick", "t": 6, "root_motion": false,
			"interruptible": flag, "hit": {"at": "contact", "id": "cut", "hit_index": 1, "target_reaction": "hit_light"}}]}}


## Plays a strike and has the game hit the striker on `at` (-1: never). Returns the ticks on which hits were reported.
func fight(at: int, reaction := &"hit_light", flag := true) -> Array:
	hits.clear()
	check(stage.play_choreography(strike("left_0", "right_0", flag)), "plays")
	for t in 110:
		if t == at:
			check(stage.trigger_target_reaction(&"left_0", reaction), "takes the reaction")
		stage.step_tick()
	return hits.map(func(h): return h[0])


func run() -> void:
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	for slot in [&"left_0", &"right_0"]:
		var hero := stage.spawn_actor(slot, HERO)
		if hero == null:
			quit(2)
			return
		hero.style = "light_quick"
		stage.equip_weapon(slot, WEAPON)
	stage.hit_frame.connect(func(_id, from, to, _index, _pos): hits.append([stage.get_tick(), str(from), str(to)]))
	var landed := fight(-1)
	check(landed.size() == 1, "left alone it lands once")
	var contact: int = landed[0] if landed else 0
	check(contact > 8, "there is time to stop it")
	check(fight(contact - 4).is_empty(), "stopped before it lands")
	check(fight(contact - 4, &"hit_light", false) == [contact], "a strike without the flag cannot be stopped")
	check(fight(contact - 4, &"guard") == [contact], "a guard stops nobody")
	check(fight(contact + 3) == [contact], "too late: what has landed stays")
	# the answer: stop him, wait for the recoil, strike back with a play of its own
	hits.clear()
	stage.play_choreography(strike("left_0", "right_0"))
	stage.step_tick(contact - 4)
	stage.trigger_target_reaction(&"left_0", &"hit_heavy")
	stage.step_tick(12)
	var stood: Vector3 = stage.get_actor(&"left_0").global_position
	var state: StringName = stage.fsms.left_0.state
	check(stage.play_choreography(strike("right_0", "left_0")), "the answer plays")
	print("INTERRUPT_ANSWER contact=%d before=%s after=%s moved=%.3f" % [contact, state, stage.fsms.left_0.state, stood.distance_to(stage.get_actor(&"left_0").global_position)])
	stage.step_tick(110)
	check(hits.size() == 1 and hits[0][1] == "right_0" and hits[0][2] == "left_0", "only the answer lands")
	stage.queue_free()
	await process_frame
	LuminaBundleLoader.clear_cache()
	print("INTERRUPT_CHECK failed: %d" % failed)
	quit(0 if failed == 0 else 1)
