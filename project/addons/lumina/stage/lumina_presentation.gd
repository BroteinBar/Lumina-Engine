# SPDX-License-Identifier: MPL-2.0
class_name LuminaPresentation
extends RefCounted
## Validated, sequential menu beats. The host calls step once per simulation tick.
var _beats := []
var _slot := ""
var _remaining := 0
var _props := {}
var _anchor := Transform3D.IDENTITY
var _director: LuminaAmbientDirector
var _actor: LuminaActor
var _stage: LuminaStage
var failed := false


static func _ticks(n: Variant) -> bool:
	return (n is int or n is float) and is_finite(n) and n == floor(n) and n >= 1 and n <= 36000


func start(stage: LuminaStage, recipe: Dictionary, anchor: Transform3D, props := {}) -> bool:
	if running() or not is_instance_valid(stage) or stage.auto_step or stage.spec != null or stage.ambient == null or not anchor.is_finite():
		return false
	if recipe.size() != 2 or not recipe.get("actor") is String or not recipe.get("beats") is Array or recipe.beats.is_empty():
		return false
	var actor := stage.get_actor(recipe.actor)
	if actor == null or actor.rig_kind != "humanoid":
		return false
	for beat in recipe.beats:
		if not beat is Dictionary or not _ticks(beat.get("ticks")):
			return false
		for key in beat:
			if key not in ["mode","ticks","speech","gaze","drink","handoff","receiver"]:
				return false
		if beat.get("mode") not in ["inspect","offer","reveal"]:
			return false
		if beat.has("gaze") and not beat.has("speech"):
			return false
		if beat.has("speech"):
			if not beat.speech is Array or not beat.get("gaze","camera") is String:
				return false
			if not stage.ambient.valid_line(actor,beat.speech,int(beat.ticks),beat.get("gaze","camera")):
				return false
		if beat.has("handoff") != beat.has("receiver") or (beat.has("drink") and beat.has("handoff")):
			return false
		if beat.has("handoff"):
			if not beat.receiver is String or beat.receiver == recipe.actor or stage.get_actor(beat.receiver) == null:
				return false
		for action in ["drink","handoff"]:
			if beat.has(action):
				if not beat[action] is String or beat.ticks < 4 or not props.get(beat[action]) is Node3D:
					return false
	_director = stage.ambient
	_actor = actor
	_stage = stage
	_slot = recipe.actor
	_anchor = anchor
	_props = props.duplicate()
	_beats = recipe.beats.duplicate(true)
	failed = false
	return true


func running() -> bool:
	return _remaining > 0 or not _beats.is_empty()


func _begin(beat: Dictionary) -> bool:
	var actor := _stage.get_actor(_slot)
	for action in ["drink","handoff"]:
		if beat.has(action) and _director.prop_holder(_props[beat[action]]) != _slot:
			return false
	if not _stage.present_actor(_slot,beat.mode,_anchor):
		return false
	var d := _stage.ambient
	_remaining = int(beat.ticks)
	if beat.has("speech") and not d.speak(actor,beat.speech,_remaining,beat.get("gaze","camera")):
		return false
	if beat.has("drink"):
		return d.drink(_props[beat.drink],_remaining)
	if beat.has("handoff"):
		return d.handoff(_props[beat.handoff],_stage.get_actor(beat.receiver),"left",_remaining)
	return true


func step() -> bool:
	if not running():
		return false
	var ready := is_instance_valid(_stage) and is_instance_valid(_actor) \
		and _stage.get_actor(_slot) == _actor and _stage.spec == null \
		and _stage.ambient == _director and not _stage.auto_step
	if not ready or (_remaining == 0 and not _begin(_beats.pop_front())):
		cancel()
		failed = true
		return false
	_stage.step_tick()
	_remaining -= 1
	return true


func cancel() -> void:
	if _remaining > 0 and is_instance_valid(_stage) and _stage.spec == null and _stage.ambient == _director and _stage.get_actor(_slot) == _actor:
		_stage.end_presentation()
	_beats.clear()
	_props.clear()
	_remaining = 0
