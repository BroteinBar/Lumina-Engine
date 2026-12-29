# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A host at double speed runs two ticks in one picture, and who only stands there sits the first one out. What is seen
## has to be the same: the skill's own fighters exactly, their hits on the same ticks, the others within a finger.
##   redot --headless --path project --script res://tests/double_speed_check.gd

const CHARACTER := "res://samples/compiled/characters/seed_san"
const SKILL := "res://samples/choreography/combo_3hit_1h.yaml"

var _failed := 0


func _initialize() -> void:
	_run.call_deferred()


func _check(what: String, ok: bool, detail: Variant = "") -> void:
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", what, detail])
	_failed += 0 if ok else 1


func _stage(hits: Array) -> LuminaStage:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	stage.set_formation_preset("diamond_4v4")
	for slot in [&"left_0", &"left_1", &"right_0", &"right_1"]:
		stage.spawn_actor(slot, CHARACTER)
	stage.hit_frame.connect(func(_a = null, _b = null, _c = null, _d = null, _e = null): hits.append(stage.get_tick()))
	return stage


## The farthest any of the body's main joints is from the same joint on the other stage.
func _apart(a: LuminaActor, b: LuminaActor) -> float:
	var most := 0.0
	for bone in ["hips", "head", "leftHand", "rightHand", "leftFoot", "rightFoot"]:
		most = maxf(most, a.get_bone_world(bone).origin.distance_to(b.get_bone_world(bone).origin))
	return most


func _run() -> void:
	var hits := [[], []]
	var one := _stage(hits[0])
	var two := _stage(hits[1])
	await process_frame
	for stage in [one, two]:
		stage.play_choreography(SKILL, {"caster": "left_0", "target": "right_0"})
	var skill := 0.0
	var others := 0.0
	for i in 90:
		one.step_tick(2)
		two._unseen = true
		two.step_tick(1)
		two._unseen = false
		two.step_tick(1)
		skill = maxf(skill, _apart(one.actors["left_0"], two.actors["left_0"]))
		for slot in ["left_1", "right_1"]:
			others = maxf(others, _apart(one.actors[slot], two.actors[slot]))
	_check("the attacker moves the same", skill < 0.001, "%.5f m" % skill)
	_check("who stands by looks the same", others < 0.02, "%.5f m" % others)
	_check("the blows fall on the same ticks", hits[0] == hits[1] and not hits[0].is_empty(), str(hits))
	print("DOUBLE_SPEED_CHECK failed: %d" % _failed)
	quit(_failed)
