# SPDX-License-Identifier: MPL-2.0
class_name LuminaActorFSM
extends RefCounted
## Per-actor deterministic 60 Hz combat state machine for the Lumina battle runtime.
##
## Pure animation / visual states ONLY — there is no HP, damage, stats, knockdown-because-of-rules
## or turn logic in here. A host game decides what a hit *means*; the FSM only shows it: dash
## approaches, guard braces, evade sidesteps, recoil flinches, knockback slides and KO collapses,
## all as a function of the integer tick, so replays, seek_tick() and headless captures are
## bit-exact. States:
##
##   idle            breathing / ready stance in the formation slot
##   dash_to_target  smooth curved dash from the home slot to strike distance (cel afterimages +
##                   ground dust), holds at the strike position until told otherwise
##   performing      executing a choreography timeline (set by the stage while a skill plays)
##   return_to_slot  crisp backstep / leap back to the home formation slot
##   guard           defensive brace pose + cel guard-barrier spark (holds until replaced)
##   evade           quick shadow-step sidestep with a cel afterimage
##   hit_light       synchronized recoil flinch + hurt expression + knockback slide + recovery
##   hit_heavy       the same, deeper and slower
##   knockdown       thrown off the feet, down on the ground, and up again: for one big blow
##   ko              dramatic knockback collapse + knocked-out hold pose; with a death clip the same fall, without getting up
##
## The stage owns one FSM per spawned actor. Each tick it calls step(tick), then reads:
##   offset          world-space delta from the actor's home formation slot (position output)
##   overlay         {bone: Quaternion} pose layer blended over the base pose
##   overlay_weight  0..1 blend amount for the overlay
##   smear           squash/stretch amount requested this tick
##   fx_requests     [{kind, pos}] the stage turns into afterimages / dust / sparks (drained)
##
## Pose overlays are Euler degrees (YXZ) in the VRM normalized-humanoid space, same convention as
## choreography `bones:` keys (T-pose rest, +Y up, character faces +Z).

const States := {
	"idle": 0, "dash_to_target": 1, "performing": 2, "return_to_slot": 3, "guard": 4,
	"evade": 5, "hit_light": 6, "hit_heavy": 7, "ko": 8, "knockdown": 9,
}

## Default state durations in 60 Hz ticks (0 = holds until replaced).
const DURATIONS := {
	"idle": 0, "dash_to_target": 14, "performing": 0, "return_to_slot": 12, "guard": 0,
	"evade": 10, "hit_light": 12, "hit_heavy": 18, "ko": 48, "knockdown": 110,
}

## Reactions a host (or a choreography `target_reaction` cue) may fire on an actor.
const REACTIONS := ["hit_light", "hit_heavy", "knockdown", "guard", "evade", "ko"]

## Ready stance for actors no choreography is driving: relaxed battle-idle in the formation slot
## (the 3/4 camera-open amount is applied by the stage, like every other pose).
const IDLE_STANCE := {
	"spine": [3, 0, 0], "chest": [2, 0, 0], "head": [0, 0, 0],
	"rightUpperArm": [0, 10, 72], "rightLowerArm": [0, 22, 0],
	"leftUpperArm": [0, -10, -72], "leftLowerArm": [0, -22, 0],
	"leftUpperLeg": [-3, 0, -2], "rightUpperLeg": [3, 0, 2],
	"leftLowerLeg": [5, 0, 0], "rightLowerLeg": [4, 0, 0],
}

const GUARD_POSE := {
	"spine": [10, 0, 0], "chest": [6, 0, 0], "head": [-6, 0, 0],
	"rightUpperArm": [-55, 25, 45], "rightLowerArm": [0, 115, 0],
	"leftUpperArm": [-55, -25, 45], "leftLowerArm": [0, -115, 0],
	"leftUpperLeg": [30, 0, -4], "rightUpperLeg": [28, 0, 4],
	"leftLowerLeg": [22, 0, 0], "rightLowerLeg": [20, 0, 0],
}

const HIT_LIGHT_POSE := {
	"spine": [-12, 10, 0], "chest": [-8, 8, 0], "head": [10, 16, 0],
	"rightUpperArm": [0, 12, 78], "rightLowerArm": [0, 30, 0],
	"leftUpperArm": [0, -12, 78], "leftLowerArm": [0, -30, 0],
}

const HIT_HEAVY_POSE := {
	"spine": [-26, -6, 0], "chest": [-18, -4, 0], "head": [20, -14, 0],
	"rightUpperArm": [-15, 45, 60], "rightLowerArm": [0, 60, 0],
	"leftUpperArm": [-15, -45, 60], "leftLowerArm": [0, -60, 0],
	"leftUpperLeg": [-15, 0, -3], "rightUpperLeg": [-10, 0, 3],
}

## First half of the KO collapse: a deep hurt recoil that blends into KO_DOWN over ~24 ticks.
const KO_HURT_POSE := {
	"spine": [-30, 8, 0], "chest": [-22, 6, 0], "head": [24, -18, 0],
	"rightUpperArm": [-30, 50, 65], "rightLowerArm": [0, 70, 0],
	"leftUpperArm": [-30, -50, 65], "leftLowerArm": [0, -70, 0],
	"leftUpperLeg": [-25, 0, -3], "rightUpperLeg": [-15, 0, 3],
}

## Knocked-out hold pose: folded legs, slumped chest, arms slack (reads from the 2.5D camera).
const KO_DOWN_POSE := {
	"spine": [28, 0, 0], "chest": [16, 0, 0], "head": [-16, 0, 0],
	"leftUpperLeg": [-65, 0, -3], "rightUpperLeg": [-65, 0, 3],
	"leftLowerLeg": [78, 0, 0], "rightLowerLeg": [78, 0, 0],
	"rightUpperArm": [0, 20, 70], "rightLowerArm": [0, 40, 0],
	"leftUpperArm": [0, -20, 70], "leftLowerArm": [0, -40, 0],
}

const DASH_LEAN_POSE := {
	"spine": [16, 0, 0], "chest": [8, 0, 0], "head": [-6, 0, 0],
	"rightUpperArm": [0, 25, 60], "rightLowerArm": [0, 35, 0],
	"leftUpperArm": [0, -30, -55], "leftLowerArm": [0, -25, 0],
	"leftUpperLeg": [-20, 0, -3], "rightUpperLeg": [15, 0, 3],
	"leftLowerLeg": [25, 0, 0], "rightLowerLeg": [18, 0, 0],
}

const RETURN_LEAN_POSE := {
	"spine": [-8, 0, 0], "chest": [-4, 0, 0], "head": [6, 0, 0],
	"rightUpperArm": [0, 15, 68], "leftUpperArm": [0, -15, -68],
}

const EVADE_LEAN_POSE := {
	"spine": [4, 0, 0], "head": [-4, 0, 0],
	"rightUpperArm": [0, 18, 66], "rightLowerArm": [0, 40, 0],
	"leftUpperArm": [0, -18, -66], "leftLowerArm": [0, -40, 0],
	"leftUpperLeg": [-10, 0, -2], "rightUpperLeg": [8, 0, 2],
}

var actor: LuminaActor
var state: StringName = &"idle"
var start_tick := 0
var duration := 0

## World-space delta from the home formation slot (the stage adds it to the slot origin).
var offset := Vector3.ZERO
var overlay := {}               # bone (String) -> Quaternion
var overlay_weight := 0.0
var smear := 0.0
var fx_requests: Array = []     # [{kind: afterimage|dust|guard_spark, pos: Vector3}]

var _offset_from := Vector3.ZERO
var _offset_to := Vector3.ZERO
var _arc := 0.18
var _throw := 1.0
var _lands := 0.0
var _leaves := 0.0
var _quats := {}                # cached Euler-degree pose tables -> quaternions
var _ko_progress := 0.0
var _lying := false                                     # already down when the scene opens
var _now := 0
var _afterimages := false


# Host settings persist across actions. A seek replays from the same idle phase.
var idle_phase_ticks := 0
var idle_move := ""
var gestures: Array = []
const GESTURES := ["look_left", "look_right", "shift_weight", "adjust_grip"]
var blend_in_ticks := 2
var recovery_ticks := 6
var idle_after_action := false
var idle_origin := 0
var _hit_home := Vector3.ZERO
var last_base := {}
var recovery_pose := {}
var recovery_start := -1
var _settle_arms := {}


func configure_idle(settings: Dictionary) -> bool:
	for key in settings:
		var value = settings[key]
		match key:
			"phase_ticks", "blend_in_ticks", "recovery_ticks":
				if not (value is int or value is float) or not is_finite(value) or value < 0 or value > 3600 or value != floor(value):
					return false
			"move":
				if not value is String or not value.is_valid_ascii_identifier():
					return false
			"gestures":
				if not value is Array or value.size() > 32:
					return false
				for action in value:
					if not action in GESTURES:
						return false
			"after_action":
				if not value is bool:
					return false
			_:
				return false
	idle_move = settings.get("move", "")
	gestures = settings.get("gestures", []).duplicate()
	idle_phase_ticks = int(settings.get("phase_ticks", 0))
	blend_in_ticks = int(settings.get("blend_in_ticks", 2))
	recovery_ticks = int(settings.get("recovery_ticks", 6))
	idle_after_action = settings.get("after_action", false)
	return true


func begin_recovery(tick: int, interrupted := false) -> void:
	if interrupted:
		_hit_home = Vector3.ZERO
	recovery_start = tick
	recovery_pose = last_base


func recovering_pose(tick: int) -> Dictionary:
	var idle := idle_pose(tick)
	if recovery_ticks == 0 or tick >= recovery_start + recovery_ticks:
		return idle
	# Fade bones absent from the destination to rest, including fingers and wrists.
	var remaining := 1.0 - smoothstep(recovery_start, recovery_start + recovery_ticks, tick)
	var source := recovery_pose.duplicate()
	for bone in idle:
		if not source.has(bone):
			source[bone] = Quaternion.IDENTITY
	return blend(idle, source, remaining)


## The end of an action easing into the idle. The body follows the action's own way back, so the feet stay
## where it puts them. The arms go straight from where they were to where the idle wants them: a hand
## already up by a hat must not drop to the hip and rise again.
func settling_pose(tick: int, live: Dictionary, from: int, until: int) -> Dictionary:
	if tick <= from or _settle_arms.is_empty():
		_settle_arms = {}
		for bone in live:
			var n := str(bone)
			if n.contains("Shoulder") or n.contains("Arm") or n.contains("Hand") or n.contains("Thumb") or n.contains("Index") \
					or n.contains("Middle") or n.contains("Ring") or n.contains("Little"):
				_settle_arms[bone] = live[bone]
	var source := live.duplicate()
	source.merge(_settle_arms, true)
	var idle := idle_pose(tick)
	for bone in idle:
		if not source.has(bone):
			source[bone] = Quaternion.IDENTITY
	return blend(idle, source, 1.0 - smoothstep(from, until, tick))


func setup(a: LuminaActor) -> void:
	actor = a


## Generated motion for the fighter's style, when its bundle has it (`<bundle>/moves/<move>__<style>`,
## made by `lumina-compile generate-moves`): its idle replaces the breathing stance table, and its
## hit reactions replace the flinch tables, so a heavy fighter idles low and barely gives to a hit
## while a light one is rocked. Without them the tables below stay in use.
const GENERATED := {
	"idle": ["idle_stance", "idle_unarmed", "creature_idle"],
	"hit_light": ["react_hit_light", "creature_react_hit"],
	"hit_heavy": ["react_hit_heavy", "creature_react_hit"],
	"knockdown": ["react_knockdown", "knockdown"],
	"ko": ["react_death", "death"],
}
## A hero's own fall goes in `<bundle>/moves/` as react_knockdown or react_death, with or without `__<style>`; else everyone shares these.
## Thrown for this many ticks; then lying and getting up run a little faster than they were made.
const FLIGHT := 26.0
const AFTER := 1.35
const SHARED := "res://addons/lumina/motions"
var _generated := {}     # Cached per style, state, grip and optional idle move.


func generated_clip(kind: String) -> LuminaMotionClip:
	if actor == null or actor.style == "" or actor.bundle_dir == "":
		return null
	var armed := actor.weapon != null
	var two := armed and actor.grip.grip_mode == LuminaTypes.GripMode.TWO_HANDED
	var key := "%s|%s|%s|%s|%s" % [actor.style, kind, armed, two, idle_move]
	if not _generated.has(key):
		var found: LuminaMotionClip = null
		var ids: Array = GENERATED.get(kind, []).duplicate()
		if actor.rig_kind == "generic":
			ids = ["creature_react_hit"] if kind in ["hit_light", "hit_heavy"] else []
			if kind == "idle":
				var form := str(actor.rig.get("body_plan", {}).get("archetype", ""))
				ids = ["creature_idle"]
				if form == "floating":
					ids.push_front("floating_orbit_idle")
				elif form == "winged":
					ids.push_front("winged_hover_idle")
		elif kind == "idle":
			ids = ["idle_unarmed"]
			if armed:
				ids.push_front("idle_stance")
				if two:
					ids.push_front("idle_two_handed")
		if kind == "idle" and idle_move != "":
			ids.push_front(idle_move)
		for id in ids:
			var path := actor.bundle_dir.path_join("moves/%s__%s.lumina_motion.json" % [id, actor.style])
			if FileAccess.file_exists(path):
				found = LuminaMotionClip.load_clip(path)
				if found != null:
					break
			if kind in ["knockdown", "ko"] and actor.rig_kind != "generic":
				for plain in [actor.bundle_dir.path_join("moves/%s.lumina_motion.json" % id), SHARED.path_join("%s.lumina_motion.json" % id)]:
					if found == null and FileAccess.file_exists(plain):
						found = LuminaMotionClip.load_clip(plain)
				if found != null:
					break
		if found == null and kind == "idle" and idle_move != "" and actor.rig_kind != "generic":
			push_warning("LuminaActorFSM: %s has no moves/%s__%s: it stands in a plain pose. Make it with `lumina-compile generate-moves`" % [actor.character_id, idle_move, actor.style])
		_generated[key] = found
	return _generated[key]


## True while the pose this machine supplies comes from generated motion (full rotations).
func uses_generated() -> bool:
	return generated_clip(String(state) if state in [&"hit_light", &"hit_heavy", &"knockdown", &"ko"] else "idle") != null


func reset() -> void:
	last_base = {}
	recovery_pose = {}
	recovery_start = -1
	_settle_arms = {}
	state = &"idle"
	start_tick = 0
	duration = 0
	offset = Vector3.ZERO
	overlay = {}
	overlay_weight = 0.0
	smear = 0.0
	fx_requests.clear()
	_offset_from = Vector3.ZERO
	_offset_to = Vector3.ZERO
	_ko_progress = 0.0
	_afterimages = false
	_now = 0


## Resume a fallen actor without replaying impact, dust or knockback.
## Down already when the scene began, rather than knocked out in it.
func lying() -> bool:
	return _lying


func hold_ko(at: Vector3) -> void:
	state = &"ko"
	start_tick = -24
	_offset_from = at
	_offset_to = at
	_lying = true
	step(0)


## Host command: force a state. opts: {duration: int ticks, to: Vector3 strike offset (dash/return),
## arc: float, impulse: Vector3 knockback direction/strength, afterimage/dust/spark: bool}.
## Returns false on an unknown state name.
func set_state(s: StringName, opts := {}) -> bool:
	if not States.has(str(s)):
		push_error("LuminaActorFSM: unknown state '%s'" % s)
		return false
	# A second hit starts at the current recoil but keeps the original home.
	if s in [&"hit_light", &"hit_heavy"] and state not in [&"hit_light", &"hit_heavy"]:
		_hit_home = offset
	# a new command always wins (deterministic: the stage replays commands in tick order)
	state = s
	start_tick = _now
	_afterimages = bool(opts.get("afterimage", true))
	_lying = false
	duration = int(opts.get("duration", DURATIONS.get(str(s), 0)))
	_arc = float(opts.get("arc", 0.18))
	_offset_from = offset
	_ko_progress = 0.0
	match str(s):
		"dash_to_target":
			_offset_to = opts.get("to", Vector3.ZERO) as Vector3
			if bool(opts.get("dust", true)):
				fx_requests.append({"kind": "dust", "pos": _world_of(Vector3.ZERO)})
		"return_to_slot":
			_offset_to = Vector3.ZERO
			_arc = float(opts.get("arc", 0.25))
		"evade":
			_offset_to = Vector3(0.0, 0.0, 0.55)   # shadow-step toward the camera
		"hit_light", "hit_heavy":
			var away := _away_impulse(opts) * float(opts.get("knockback", 1.0))
			_offset_from = offset
			_offset_to = offset + away
			var gen := generated_clip(str(s))
			if gen != null and not opts.has("duration"):
				duration = maxi(1, roundi(gen.duration_ticks()))
		"knockdown", "ko" when generated_clip(str(s)) != null:
			_offset_to = offset
			_throw = float(opts.get("knockback", 1.0))
			var fall := generated_clip(str(s))
			_lands = _landing(fall)
			_leaves = maxf(0.0, _lands - 44.0 / fall.duration_ticks())   # the clip's own slow start is left out: a blow does not wait
			duration = roundi(FLIGHT + (1.0 - _lands) * fall.duration_ticks() / AFTER)
		"ko", "knockdown":
			var away_ko := _away_impulse(opts)
			_offset_to = offset + away_ko + Vector3(0.0, -0.28, 0.0)
		"guard":
			if bool(opts.get("spark", true)):
				fx_requests.append({"kind": "guard_spark", "pos": _world_of(offset)})
	return true


## Host command (mirrors LuminaStage.trigger_target_reaction): fire a reaction state with sane
## defaults. impulse: world-space knockback direction (zero = pushed away from the enemy side).
func trigger(reaction: StringName, impulse := Vector3.ZERO, knockback := 1.0) -> bool:
	if not REACTIONS.has(str(reaction)):
		push_error("LuminaActorFSM: unknown reaction '%s'" % reaction)
		return false
	return set_state(StringName(reaction), {"impulse": impulse, "knockback": knockback})


## Update the destination without restarting the easing curve or overriding a reaction.
func retarget_dash(destination: Vector3) -> void:
	if state == &"dash_to_target":
		_offset_to = destination


## Advance the machine to absolute tick `tick` (the stage calls this once per 60 Hz tick).
func step(tick: int) -> void:
	_now = tick
	# one-shot states fall through to their resting state at the end of their duration
	match state:
		&"hit_light", &"hit_heavy", &"evade":
			if tick - start_tick >= duration:
				offset = _hit_home if state != &"evade" else Vector3.ZERO
				state = &"idle"
				overlay = {}
				overlay_weight = 0.0
		&"dash_to_target":
			if tick - start_tick >= duration:
				state = &"performing"   # hold at strike distance until the skill/return says otherwise
		&"return_to_slot":
			if tick - start_tick >= duration:
				state = &"idle"
				offset = Vector3.ZERO
	smear = 0.0
	overlay_weight = 0.0
	var rel := tick - start_tick
	var x := 1.0 if duration <= 0 else clampf(float(rel) / float(duration), 0.0, 1.0)
	match state:
		&"idle":
			pass   # offset holds whatever the previous state settled on (hits recover to home)
		&"performing":
			offset = _offset_to   # hold at the strike position
		&"dash_to_target":
			var e := LuminaTypes.ease("ease_in_out", x)
			offset = _offset_from.lerp(_offset_to, e)
			offset.y += _arc * sin(PI * x)
			overlay = _overlay_from_table(DASH_LEAN_POSE)
			overlay_weight = minf(1.0, float(rel) * 0.5) * (1.0 if x < 0.85 else (1.0 - x) / 0.15)
			smear = 0.7 if x > 0.15 and x < 0.85 else 0.0
			# scheduled afterimages (deterministic, keyed off the state's own start tick)
			if _afterimages and rel in [2, 5, 8]:
				fx_requests.append({"kind": "afterimage", "life": 6})
		&"return_to_slot":
			var er := LuminaTypes.ease("ease_out", x)
			offset = _offset_from.lerp(_offset_to, er)
			offset.y += _arc * sin(PI * x)
			overlay = _overlay_from_table(RETURN_LEAN_POSE)
			overlay_weight = minf(1.0, float(rel) * 0.5)
			smear = 0.45 if x < 0.6 else 0.0
			if _afterimages and rel == 2:
				fx_requests.append({"kind": "afterimage"})
		&"guard":
			offset = _offset_from
			overlay = _overlay_from_table(GUARD_POSE)
			overlay_weight = minf(1.0, float(rel) * 0.5)
		&"evade":
			var ev := sin(PI * x)
			offset = _offset_from.lerp(_offset_to, ev)
			overlay = _overlay_from_table(EVADE_LEAN_POSE)
			overlay_weight = minf(1.0, float(rel) * 0.6) * minf(1.0, (1.0 - x) * 3.0)
			if _afterimages and rel == 2:
				fx_requests.append({"kind": "afterimage"})
		&"hit_light", &"hit_heavy":
			# knockback slide: pushed out fast on impact, recovered by the end of the state
			var push := LuminaTypes.ease("ease_out", minf(1.0, float(rel) / 3.0))
			var recover := 1.0 - LuminaTypes.ease("ease_in_out", clampf((float(rel) - 3.0) / maxf(1.0, float(duration) - 3.0), 0.0, 1.0))
			offset = _offset_from.lerp(_offset_to, push).lerp(_hit_home, 1.0 - recover)
			var gen := generated_clip(str(state))
			if gen != null:
				# the generated reaction plays whole and ends where it began
				overlay = gen.sample(clampf(float(rel) / float(maxi(duration, 1)), 0.0, 1.0))["bones"]
			else:
				overlay = _overlay_from_table(HIT_LIGHT_POSE if state == &"hit_light" else HIT_HEAVY_POSE)
			var enter := mini(blend_in_ticks, duration / 2)
			var leave := mini(recovery_ticks, duration - enter)
			var incoming := smoothstep(0, enter, rel) if enter > 0 else 1.0
			var outgoing := smoothstep(0, leave, duration - rel) if leave > 0 else 1.0
			overlay_weight = incoming * outgoing
			smear = 0.35 if rel < 3 else 0.0
		&"knockdown", &"ko" when generated_clip(String(state)) != null:
			var fall := generated_clip(String(state))
			if _lying:
				overlay = fall.sample(1.0)["bones"]
				overlay_weight = 1.0
				offset = _offset_to
			else:
				var flying := clampf(float(rel) / FLIGHT, 0.0, 1.0)
				var u := lerpf(_leaves, _lands, flying) if rel < FLIGHT else minf(1.0, _lands + (float(rel) - FLIGHT) * AFTER / fall.duration_ticks())
				var now := fall.sample(u)
				overlay = now["bones"]
				overlay_weight = smoothstep(0.0, 4.0, float(rel) + 1.0)
				var way: Vector3 = ((now["root"] as Vector3) - (fall.sample(_leaves)["root"] as Vector3)) * actor.hip_height()
				var low: float = (now["root"] as Vector3).y * actor.hip_height()      # how far the hips are from standing height
				var side := LuminaTypes.slot_side(str(actor.slot))
				var home := 0.0
				if state == &"knockdown":                   # up again, and back to where the fighter stood
					home = smoothstep(_lands + 0.6 * (1.0 - _lands), 1.0, u)
					overlay_weight *= smoothstep(0.0, 12.0, float(duration - rel))
				var back := 0.75 * _throw * LuminaTypes.ease("ease_out", flying)
				offset = _offset_from + Vector3(side * (way.z - back) * (1.0 - home), low * overlay_weight + 4.0 * flying * (1.0 - flying) * 0.45 * _throw, -way.x * (1.0 - home))
				smear = 0.5 * _throw if rel < 6 else 0.0
				if state == &"knockdown" and rel >= duration:
					state = &"idle"
					offset = _offset_from
					overlay = {}
					overlay_weight = 0.0
		&"ko", &"knockdown":
			_ko_progress = clampf(float(rel) / 24.0, 0.0, 1.0)
			var kx := LuminaTypes.ease("ease_out", minf(1.0, float(rel) / 10.0))
			offset = _offset_from.lerp(_offset_to, kx)
			var hurt := _overlay_from_table(KO_HURT_POSE)
			var down := _overlay_from_table(KO_DOWN_POSE)
			overlay = {}
			for b in hurt:
				overlay[b] = (hurt[b] as Quaternion).slerp(down[b], _ko_progress)
			overlay_weight = 1.0
			smear = 0.5 if rel < 6 else 0.0
			if rel == 18:
				fx_requests.append({"kind": "dust", "pos": _world_of(offset)})




## The moment of a fall, 0..1 of its clip, at which the body is first on the ground.
func _landing(clip: LuminaMotionClip) -> float:
	var low := 9.0
	for i in 101:
		low = minf(low, (clip.sample(i / 100.0)["root"] as Vector3).y)
	for i in 101:
		if (clip.sample(i / 100.0)["root"] as Vector3).y < low + 0.05:
			return i / 100.0
	return 0.0


## Breathing / ready-stance pose for actors no choreography is driving: the IDLE_STANCE table plus
## a deterministic slow breath (spine / chest / head sway) so the 4v4 formation never freezes.
## An idle that was made as a movement, with feet that stand and hips that sway over them ("feet" in its clip); null for the others.
## `struck`: also while a blow still shakes them, for whoever blends the two.
func standing_idle(struck := false) -> LuminaMotionClip:
	if state in [&"knockdown", &"ko"] or (not struck and state in [&"hit_light", &"hit_heavy"]) or actor == null or actor.rig_kind != "humanoid":
		return null
	var gen := generated_clip("idle")
	return gen if gen != null and not gen.feet.is_empty() else null


## Such an idle at a tick: its bones, how far the hips are from their place and where the feet are from the hips, in hip heights.
func standing_sample(tick: int) -> Dictionary:
	var gen := standing_idle(true)
	var period := maxf(1.0, gen.duration_ticks())
	var smp := gen.sample(fposmod(float(tick + idle_phase_ticks + idle_origin), period) / period)
	var at: Vector3 = smp["root"]
	for side in smp["feet"]:
		var f: Vector4 = smp["feet"][side]
		smp["feet"][side] = Vector4(f.x - at.x, f.y, f.z - at.z, f.w) / gen.hip_height
	smp["root"] = at / gen.hip_height
	return smp


## From this tick on the idle begins with its first frame.
func restart_idle(tick: int) -> void:
	idle_origin = -tick - idle_phase_ticks


func idle_pose(tick: int) -> Dictionary:
	tick += idle_phase_ticks + idle_origin
	var gen := generated_clip("idle")
	var bones: Dictionary
	if gen != null:
		var period := maxf(1.0, gen.duration_ticks())
		bones = gen.sample(fmod(float(tick), period) / period)["bones"]
		if actor.rig_kind == "generic":
			return bones
		bones = bones.duplicate()
	else:
		bones = _overlay_from_table(IDLE_STANCE)
	# Some generated guards key only the arms and legs. Fill unkeyed torso
	# channels without overwriting a clip's own breath or head animation.
	var breath := sin(float(tick) * TAU / 96.0)
	var sway := sin(float(tick) * TAU / 144.0 + 1.3)
	for bone in ["spine", "chest", "head"]:
		if gen != null and bones.has(bone):
			continue
		var base: Quaternion = bones.get(bone, Quaternion.IDENTITY)
		match bone:
			"spine": bones[bone] = base * LuminaTypes.euler_deg_to_quat([0.9 * breath, 0.0, 0.0])
			"chest": bones[bone] = base * LuminaTypes.euler_deg_to_quat([0.6 * breath, 0.0, 0.0])
			"head": bones[bone] = base * LuminaTypes.euler_deg_to_quat([1.2 * sway, 0.0, 0.6 * breath])
	if actor != null and actor.rig_kind == "humanoid":
		if gen == null and actor.weapon != null:
			var two := actor.grip.grip_mode == LuminaTypes.GripMode.TWO_HANDED
			if two or actor.grip.primary_hand == "right":
				bones["rightLowerArm"] = LuminaTypes.euler_deg_to_quat([0, 46 if two else 32, 0])
			if two or actor.grip.primary_hand == "left":
				bones["leftLowerArm"] = LuminaTypes.euler_deg_to_quat([0, -46 if two else -32, 0])
		_apply_gesture(bones, tick)
	return bones


# A 72-tick gesture every four seconds. Sampling absolute time keeps seek and
# turn changes deterministic. Never compete with a two-handed grip constraint.
func _apply_gesture(bones: Dictionary, tick: int) -> void:
	if gestures.is_empty():
		return
	var age := tick % 240
	if age >= 72:
		return
	var strength := smoothstep(0, 22, age) * (1.0 - smoothstep(42, 72, age))
	var action: String = gestures[(tick / 240) % gestures.size()]
	var bone := "head"
	var axis := Vector3.UP
	var degrees := 14.0
	match action:
		"look_right":
			degrees = -degrees
		"shift_weight":
			bone = "spine"
			axis = Vector3.BACK
			degrees = 3.0
		"adjust_grip":
			if actor.weapon == null or actor.grip.grip_mode == LuminaTypes.GripMode.TWO_HANDED:
				return
			bone = actor.grip.primary_hand + "Hand"
			axis = Vector3.RIGHT
			degrees = 7.0
	var base: Quaternion = bones.get(bone, Quaternion.IDENTITY)
	bones[bone] = base * Quaternion(axis, deg_to_rad(degrees * strength))


## Blend an overlay (bone -> Quaternion, weight 0..1) over a base pose's bone quaternions.
## Bones missing from the base start from identity (the normalized rest), like choreography keys.
static func blend(base: Dictionary, over: Dictionary, weight: float) -> Dictionary:
	if weight <= 0.0 or over.is_empty():
		return base
	var out := base.duplicate()
	for b in over:
		var from: Quaternion = base.get(b, Quaternion.IDENTITY)
		out[b] = from.slerp(over[b], weight)
	return out


func _overlay_from_table(table: Dictionary) -> Dictionary:
	var key := str(table.hash())
	if not _quats.has(key):
		var q := {}
		for b in table:
			q[b] = LuminaTypes.euler_deg_to_quat(table[b])
		_quats[key] = q
	return (_quats[key] as Dictionary).duplicate()


## Knockback direction: an explicit impulse wins; otherwise the actor is pushed away from the
## enemy side of the arena (left-team slots get pushed toward -X and vice versa).
func _away_impulse(opts: Dictionary) -> Vector3:
	var imp: Vector3 = opts.get("impulse", Vector3.ZERO) as Vector3
	var side := LuminaTypes.slot_side(str(actor.slot)) if actor != null else 1.0
	var strength := 0.35 if state == &"hit_light" else 0.65
	if imp.length_squared() < 1e-8:
		return Vector3(-side * strength, 0.0, 0.0)
	var flat := Vector3(imp.x, 0.0, imp.z)
	return flat.normalized() * flat.length() if flat.length_squared() > 1e-8 else Vector3(-side * strength, 0.0, 0.0)


## World position of a home-slot-relative offset (for fx requests the stage places at).
func _world_of(off: Vector3) -> Vector3:
	if actor == null or not is_instance_valid(actor):
		return Vector3.ZERO
	return actor.global_position - offset + off


func is_busy() -> bool:
	return [ &"dash_to_target", &"return_to_slot", &"hit_light", &"hit_heavy", &"evade" ].has(state)