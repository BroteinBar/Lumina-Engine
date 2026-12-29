# SPDX-License-Identifier: MPL-2.0
extends Node
## — minimal host example: a mock turn-based battle that treats LuminaStage strictly as
## an engine. Every game rule (HP, turn order, win condition) lives HERE, in the host game; the
## engine only ever sees public Commands (set_formation_preset, spawn_actor, equip_weapon,
## play_choreography, trigger_target_reaction, step_tick) and public Signals (hit_frame,
## action_completed). There is no RPG math, stat or naming inside addons/lumina — that is the
## contract this example demonstrates.
##
## Run it: open this folder's scene in the editor, or drive it headless with
##   redot --headless --path project --script res://examples/minimal_turn_host/smoke_test.gd

signal battle_finished(winner: StringName)

@export var stage_scene := "res://addons/lumina/stage/lumina_stage.tscn"
@export var character_bundle := "res://samples/compiled/characters/seed_san"
@export var weapon_bundle := "res://samples/compiled/weapons/anime_sword_1h"
@export var left_turn_choreography := "res://examples/minimal_turn_host/left_turn.yaml"
@export var right_turn_choreography := "res://examples/minimal_turn_host/right_turn.yaml"
@export var starting_hp := 3
## When true the host does not auto-step; the driver (smoke test) calls stage.step_tick itself
## so a headless run is fully deterministic instead of real-time.
@export var manual_stepping := false

var stage: LuminaStage
var hp := {}
var turn_queue: Array[StringName] = []
var turn_index := 0
var playing := false
var finished := false
var winner := ""
var hits_landed := 0


func _ready() -> void:
	stage = load(stage_scene).instantiate()
	stage.auto_step = not manual_stepping
	add_child(stage)
	await get_tree().process_frame   # the stage builds its rig on its first frame
	stage.set_formation_preset("duel_1v1")
	stage.spawn_actor(&"left_0", character_bundle, &"default")
	stage.spawn_actor(&"right_0", character_bundle, &"moonlight_crimson")
	stage.equip_weapon(&"left_0", weapon_bundle)
	stage.equip_weapon(&"right_0", weapon_bundle)
	stage.hit_frame.connect(_on_hit_frame)
	stage.action_completed.connect(_on_action_completed)
	hp = {"left_0": starting_hp, "right_0": starting_hp}
	turn_queue = [&"left_0", &"right_0", &"left_0"]   # a three-turn battle
	_start_turn()


func _start_turn() -> void:
	if finished:
		return
	var attacker: StringName = turn_queue[turn_index]
	var path := left_turn_choreography if attacker == &"left_0" else right_turn_choreography
	playing = true
	stage.play_choreography(path, {})


## Host rule: every hit frame the engine reports deals one point of damage to the target slot;
## at zero HP the host commands the KO reaction and ends the battle.
func _on_hit_frame(_action_id: StringName, caster_slot: StringName, target_slot: StringName,
		_hit_index: int, _world_pos: Vector3) -> void:
	if not playing or finished or not hp.has(target_slot):
		return
	hits_landed += 1
	hp[target_slot] -= 1
	if hp[target_slot] <= 0:
		stage.trigger_target_reaction(target_slot, &"ko")
		winner = str(caster_slot)
		finished = true
		playing = false
		battle_finished.emit(StringName(winner))


## The engine only reports that a choreography finished; what that means for the battle is the
## host's decision: advance the turn queue, or end the battle when it runs out.
func _on_action_completed(_action_id: StringName, _caster_slot: StringName) -> void:
	if finished:
		return
	playing = false
	turn_index += 1
	if turn_index >= turn_queue.size():
		finished = true
		winner = "left_0" if hp["left_0"] >= hp["right_0"] else "right_0"
		battle_finished.emit(StringName(winner))
	else:
		_start_turn()