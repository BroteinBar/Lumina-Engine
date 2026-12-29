# SPDX-License-Identifier: MPL-2.0
class_name LuminaEffekseerFx
extends Node3D
## An Effekseer effect (.efkefc) as a stage visual layer, stepped by the stage's 60 Hz tick.
##
## Entry fields: effect (res:// path), at (anchor: "target.chest", "caster.root", "socket:blade_tip"),
## follow (re-place on the anchor every tick: a socket on a whip's tip), offset [x, y, z] (metres, in
## the facing frame), rotation_deg [x, y, z] (YXZ, in the facing frame), facing ("actor" — the anchor
## actor's forward —, "along" — +X runs from the attacker to the enemy — or "none"), scale (number or [x, y, z]), color, recolor ({core, body, edge, deep}: LuminaRecolor), speed, seed, duration (ticks;
## default: the effect's own length), dynamic_inputs {index: value}, triggers [{at: ticks, index}],
## target_at (an anchor the effect aims at: a beam's end, homing parts), stop_at (ticks: stop emitting,
## let what is out finish), start_frame (frames of the effect to skip at once: an effect authored with
## a lead-in shows its burst on the tick it is placed on, a hit's contact), travel {to: anchor, ticks, hops, height} (it leaves
## its anchor and arrives at `to` after `ticks`: straight, or in `hops` jumps `height` metres high, each lower than the last).
##
## Effekseer for Godot is an optional plugin (addons/effekseer). With Lumina's build of it the effect
## is frame-exact: the emitter is in manual update, advanced one frame per tick, with a fixed seed, and
## the stage sets the shared shader clock from its tick — so a replay or seek renders the same frames.
## With an upstream build it plays on the engine's frame clock instead. Without the plugin setup()
## fails and the stage shows the entry's `fallback` (any built-in vfx entry) if it has one.

var age := 0
var duration := 60
var _stage: LuminaStage
var _entry: Dictionary
var _emitter: Node3D = null
var _manual := false
var _anchor := ""
var _follow := false
var _owner: LuminaActor = null
var _triggers: Array = []
var _stop_at := -1
var _travel := {}
var _left_from := Vector3.ZERO


## An effect opened from a hero pack lies at another path than the one it was made and approved at. Its flames are drawn by lot from its
## name, so it goes by the old one: packed path -> the path in the skill as it was staged.
static var _known_as := {}


static func known_as(path: String, name: String) -> void:
	_known_as[path] = name


static func available() -> bool:
	return ClassDB.class_exists("EffekseerEmitter3D")


func setup(stage: LuminaStage, entry: Dictionary, tick: int, seq: int) -> bool:
	if not available():
		return false
	var path := str(entry.get("effect", ""))
	if not (path.begins_with("res://") or path.begins_with("user://")) or not path.get_extension().to_lower() in ["efkefc", "efk"]:
		push_warning("LuminaEffekseerFx: '%s' is no effect of this game" % path)        # a skill out of a pack names it: a scene would bring its scripts along
		return false
	if not ResourceLoader.exists(path):
		push_warning("LuminaEffekseerFx: effect '%s' not found" % path)
		return false
	var res := load(path)
	if res == null:
		return false
	_stage = stage
	_entry = entry
	_anchor = str(entry.get("at", "target.chest"))
	_follow = bool(entry.get("follow", _anchor.begins_with("socket:")))
	_owner = stage._anchor_actor(_anchor) if not _anchor.begins_with("socket:") else stage._role_actor("caster")
	_triggers = (entry.get("triggers", []) as Array).duplicate()
	_stop_at = int(entry.get("stop_at", -1))
	_travel = entry.get("travel", {})
	_left_from = stage.resolve_anchor(_anchor)
	if not _travel.is_empty():
		_follow = false
	top_level = true
	_emitter = ClassDB.instantiate("EffekseerEmitter3D") as Node3D
	_emitter.set("autoplay", false)
	_manual = _emitter.has_method("advance")
	if _manual:
		_emitter.set("manual_update", true)
		_emitter.set("random_seed", int(entry.get("seed", LuminaTypes.stable_hash("%s|%s|%d|%d" % [stage.spec.id if stage.spec else "", _known_as.get(path, path), tick, seq]) & 0x7fffffff)))
	_emitter.set("effect", res)
	if entry.has("color"):
		_emitter.set("color", LuminaTypes.srgb_color(entry["color"]))
	LuminaRecolor.emitter(_emitter, entry.get("recolor", {}))
	if entry.has("speed"):
		_emitter.set("speed", float(entry["speed"]))
	add_child(_emitter)
	_place()
	_emitter.call("play")
	var inputs: Dictionary = entry.get("dynamic_inputs", {})
	for k in inputs:
		_emitter.call("set_dynamic_input", int(k), float(inputs[k]))
	if entry.has("target_at"):
		_emitter.set("target_position", stage.resolve_anchor(str(entry["target_at"])) - global_position)
	var skip := float(entry.get("start_frame", 0))
	if skip > 0.0 and _manual:
		_emitter.call("seek", skip)
	duration = int(entry.get("duration", 0))
	if duration <= 0:
		# seconds, known once the effect is loaded (play() loads it); an endless one gets ten
		var seconds := float(res.call("calculate_duration")) if res.has_method("calculate_duration") else 1.0
		duration = clampi(int(ceil(seconds * 60.0)), 1, 600)
	return true


func _place() -> void:
	var pos := _stage.resolve_anchor(_anchor) if _travel.is_empty() else _on_the_way()
	pos += _entry.get("moved", Vector3.ZERO) as Vector3    # `each: together`: from the one aimed at to the middle of all
	if str(_entry.get("facing", "actor")) == "along":      # X from the attacker to the enemy, whichever team strikes; the offset's Z stays toward the viewer
		var x := _stage.attack_way()
		var z := x.cross(Vector3.UP)
		var near := z if z.z >= 0.0 else -z
		var o := LuminaTypes.vec3(_entry.get("offset"))
		var turned := Basis.from_euler(LuminaTypes.vec3(_entry.get("rotation_deg")) * (PI / 180.0), EULER_ORDER_YXZ)
		global_transform = Transform3D((Basis(x, Vector3.UP, z) * turned).scaled_local(Vector3.ONE * float(_entry.get("scale", 1.0))), pos + x * o.x + Vector3.UP * o.y + near * o.z)
		return
	var fwd := Vector3(0, 0, 1)
	if str(_entry.get("facing", "actor")) == "actor" and _owner != null:
		fwd = _owner.get_forward()
		fwd.y = 0.0
		fwd = fwd.normalized() if fwd.length() > 1e-4 else Vector3(0, 0, 1)
	var face := Basis.looking_at(-fwd, Vector3.UP)        # +Z of the effect toward the facing
	var rot := Basis.from_euler(LuminaTypes.vec3(_entry.get("rotation_deg")) * (PI / 180.0), EULER_ORDER_YXZ)
	var sc: Variant = _entry.get("scale", 1.0)
	var s := LuminaTypes.vec3(sc) if sc is Array else Vector3.ONE * float(sc)
	global_transform = Transform3D((face * rot).scaled_local(s), pos + face * LuminaTypes.vec3(_entry.get("offset")))


## Where something thrown is by now.
func _on_the_way() -> Vector3:
	var x := clampf(float(age) / maxf(1.0, float(_travel.get("ticks", 30))), 0.0, 1.0)
	var at := _left_from.lerp(_stage.resolve_anchor(str(_travel.get("to", "target.chest"))), x)
	var hops := int(_travel.get("hops", 0))
	var high := float(_travel.get("height", 0.25))
	if hops > 0:
		at.y += absf(sin(PI * x * hops)) * high * (1.0 - 0.45 * x)
	else:
		at.y += sin(PI * x) * high * 0.4
	return at


func step_tick() -> void:
	age += 1
	if _emitter == null:
		return
	if _follow or not _travel.is_empty():
		_place()
	for trg in _triggers:
		if int(trg.get("at", -1)) == age:
			_emitter.call("send_trigger", int(trg.get("index", 0)))
	if _stop_at >= 0 and age == _stop_at:
		_emitter.call("stop_root")
	if _manual:
		_emitter.call("advance", 1.0)


func is_finished() -> bool:
	return age >= duration


func set_impact_mode(_mode: int) -> void:
	pass
