# SPDX-License-Identifier: MPL-2.0
class_name LuminaCameraRig
extends Node3D
## Choreography camera: the narrow-FOV 2.5D side view ("neutral_25d") and full 3D orbit / close-up
## shots, blended per entry with eases, hard cuts, Dutch roll, FOV and z-flatten changes, plus
## deterministic decaying shake.
##
## Spaces (camera entries; unspecified fields are inherited from earlier entries):
## * neutral_25d — side view on the caster/target midpoint: `distance`, `height`.
## * midpoint / caster_relative — `orbit: {yaw_deg, pitch_deg, distance, height}` around the
##   midpoint or the caster (yaw 0 = the neutral side view, +yaw swings toward the caster's front),
##   or `pos` + `look_at` offsets in that frame ([x toward the caster's front, y up, z toward the
##   neutral camera]).
## * world — absolute `pos` + `look_at`.
## * viewpoint — explicit world-space `eye` and `aim` vec3s, with optional `eye_slot` and `aim_slot`
##   actor/formation slot names to offset `eye` and `aim` independently from live actor positions.
## A blend is evaluated against the previous entry's live result, so shots stay continuous even when
## a new move starts before the last one settled, and follow actors as they move.

var camera: Camera3D
var current := {}            # last evaluated state: pos, look, fov, roll, z_flatten
var _entries: Array = []
var _merged: Array = []
var _extra_shakes: Array = []   # [start_tick, amp, decay_ticks, freq]
## Neutral camera defaults supplied by the active formation preset (the seed every
## camera entry inherits from, and the fallback while no choreography camera entry has started).
var _defaults := {"space": "neutral_25d", "distance": 8.0, "height": 1.15, "fov": 22.0, "roll_deg": 0.0, "z_flatten": 0.5}
## Active-turn focus — smoothly pan & zoom toward the given formation slots (the active
## caster + target during a skill) and glide back to neutral once the hold expires. Pure function
## of (tick, ctx), so seek_tick() reproduces focused runs exactly.
var _focus_slots: Array = []
var _focus_zoom := 0.14
var _focus_start := -1         # stamped on the first evaluate() after focus_slots()
var _focus_hold := 0           # ticks to hold the focus before the glide-back ramp
var _focus_release := -1       # tick the glide-back started (-1 = not releasing)
const FOCUS_IN_TICKS := 18
const FOCUS_OUT_TICKS := 26
const FOCUS_PAN_WEIGHT := 0.55   # fraction of the way from the neutral framing to the focus centre
## Character focus camera mode: a slow, deterministic orbit around one formation slot. The yaw
## advances at `orbit_speed_deg_per_sec` and the pitch sweeps smoothly between `pitch_min_deg` and
## `pitch_max_deg` over `pitch_period_ticks`, so the camera visits front/side/back and low/high
## angles without any per-frame randomness. The actor's live position is followed every tick.
const CHARACTER_CAMERA_DEFAULTS := {
	"orbit_speed_deg_per_sec": 10.0,
	"direction": 1.0,
	"yaw_start_deg": 0.0,
	"pitch_min_deg": -6.0,
	"pitch_max_deg": 18.0,
	"pitch_period_ticks": 360,
	"pitch_phase_deg": 0.0,
	"distance": 4.8,
	"height": 1.0,
	"fov": 30.0,
	"roll_deg": 0.0,
	"z_flatten": 0.0,
	"blend_ticks": 24,
}
var _character_slot := ""
var _character_opts := {}
var _character_start := -1      # tick the mode was enabled (-1 = stamp on first evaluate)


func _init() -> void:
	camera = Camera3D.new()
	camera.name = "Camera3D"
	camera.near = 0.05
	camera.far = 200.0
	add_child(camera)


## Formation-preset neutral framing (pitch_deg / distance / height / fov / z_flatten).
func set_defaults(d: Dictionary) -> void:
	var nd := _defaults.duplicate()
	for k in d:
		nd[k] = d[k]
	_defaults = nd


## Focus the camera on `slots` (formation slot names resolved through the
## camera ctx's `slots` map) with a `zoom_boost` fraction closer (0.14 = ~14 % zoom), holding for
## `hold_ticks` before gliding back to the neutral framing over FOCUS_OUT_TICKS. Deterministic:
## the ramp is a pure function of the tick.
func focus_slots(slots: Array, zoom_boost := 0.14, hold_ticks := 96) -> void:
	_focus_slots = []
	for s in slots:
		_focus_slots.append(str(s))
	_focus_zoom = clampf(zoom_boost, 0.0, 0.6)
	_focus_hold = maxi(int(hold_ticks), 0)
	_focus_start = -1
	_focus_release = -1


## Stop focusing immediately (the next evaluate() returns to the neutral framing).
func clear_focus() -> void:
	_focus_slots.clear()
	_focus_start = -1
	_focus_release = -1


## Reset the focus ramp timestamps while keeping the focused slots. seek_tick() calls this so a
## replay re-arms the same ramp-in/ramp-out as the original play instead of inheriting the
## previous run's release tick.
func reset_focus_ramp() -> void:
	_focus_start = -1
	_focus_release = -1


## Character focus camera mode: orbit slowly around `slot` (a formation slot name resolved through
## the camera ctx's `slots` map). `opts` overrides CHARACTER_CAMERA_DEFAULTS; see the constant for
## the full parameter list. `start_tick` is the tick the mode was enabled (the stage passes its
## current tick so seek_tick() reproduces the same blend-in); -1 stamps on the first evaluate().
func set_character_camera(slot: String, opts := {}, start_tick := -1) -> void:
	_character_slot = slot
	_character_opts = CHARACTER_CAMERA_DEFAULTS.duplicate()
	for k in opts:
		_character_opts[k] = opts[k]
	_character_start = int(start_tick)


## Leave character focus mode immediately (the next evaluate() returns to the choreography camera).
func clear_character_camera() -> void:
	_character_slot = ""
	_character_opts.clear()
	_character_start = -1


func is_character_camera_active() -> bool:
	return _character_slot != ""


func set_entries(entries: Array) -> void:
	_entries = entries
	_merged.clear()
	var acc := _defaults.duplicate(true)
	for e in entries:
		var only_shake := true
		for k in e:
			if not ["t", "shake"].has(k):
				only_shake = false
		if not only_shake:
			acc = acc.duplicate(true)
			for k in e:
				if k in ["t", "shake", "cut", "blend_ticks", "ease"]:
					continue
				if k == "orbit" and acc.has("orbit"):
					var o: Dictionary = (acc["orbit"] as Dictionary).duplicate()
					o.merge(e["orbit"], true)
					acc["orbit"] = o
				else:
					acc[k] = e[k]
			if e.has("space"):
				var sp := str(e["space"])
				if sp == "neutral_25d":
					acc.erase("orbit")
				if sp == "viewpoint":
					acc.erase("orbit")
					if not e.has("eye_slot"):
						acc.erase("eye_slot")
					if not e.has("aim_slot"):
						acc.erase("aim_slot")
				else:
					acc.erase("eye")
					acc.erase("aim")
					acc.erase("eye_slot")
					acc.erase("aim_slot")
		_merged.append({"spec": acc, "t": int(e["t"]), "blend": int(e.get("blend_ticks", 0)), "cut": bool(e.get("cut", false)),
			"ease": str(e.get("ease", "linear")), "only_shake": only_shake, "shake": e.get("shake")})
	_extra_shakes.clear()


func add_shake(start_tick: int, amp: float, decay_ticks: int, freq: float) -> void:
	_extra_shakes.append([start_tick, amp, decay_ticks, freq])


func clear_shakes() -> void:
	_extra_shakes.clear()


## ctx: {caster: Vector3, target: Vector3, facing: float (+1 caster faces +X),
##        slots: {slot_name: Vector3} (every actor, for focus_slots)}
func evaluate(tick: int, ctx: Dictionary) -> Dictionary:
	var idx := -1
	for i in _merged.size():
		if int(_merged[i]["t"]) <= tick and not _merged[i]["only_shake"]:
			idx = i
	var state := _eval(idx, tick, ctx)
	state = _apply_focus(state, tick, ctx)
	state = _apply_character_focus(state, tick, ctx)
	var shake := Vector3.ZERO
	for m in _merged:
		if m["shake"] is Dictionary and int(m["t"]) <= tick:
			var sh: Dictionary = m["shake"]
			shake += _shake_offset(tick - int(m["t"]), float(sh.get("amp", 0.0)), int(sh.get("decay_ticks", 1)), float(sh.get("freq", 30.0)), int(m["t"]))
	for s in _extra_shakes:
		if int(s[0]) <= tick:
			shake += _shake_offset(tick - int(s[0]), s[1], s[2], s[3], int(s[0]) + 17)
	state["clear_foreground"] = idx >= 0 and bool(_merged[idx].spec.get("clear_foreground",false))
	state["isolate_duel"] = idx >= 0 and bool(_merged[idx].spec.get("isolate_duel",false))
	state["frame_actor"] = str(_merged[idx].spec.get("frame_actor", "")) if idx >= 0 else ""
	state["frame_blade"] = idx >= 0 and bool(_merged[idx].spec.get("frame_blade",false))
	state["shake"] = shake
	current = state
	return state


## Pan the framing toward the centroid of the focused slots and zoom in by `zoom_boost`,
## ramping in over FOCUS_IN_TICKS, holding, then gliding back over FOCUS_OUT_TICKS. Returns the
## state unchanged when no focus is active (the legacy path is byte-identical).
func _apply_focus(state: Dictionary, tick: int, ctx: Dictionary) -> Dictionary:
	if _focus_slots.is_empty():
		return state
	if _focus_start < 0:
		_focus_start = tick
	var ramp := clampf(float(tick - _focus_start) / float(FOCUS_IN_TICKS), 0.0, 1.0)
	if tick - _focus_start > _focus_hold:
		if _focus_release < 0:
			_focus_release = tick
		ramp = minf(ramp, 1.0 - clampf(float(tick - _focus_release) / float(FOCUS_OUT_TICKS), 0.0, 1.0))
		if ramp <= 0.0:
			clear_focus()
			return state
	var slots_map: Dictionary = ctx.get("slots", {})
	var centre := Vector3.ZERO
	var n := 0
	for s in _focus_slots:
		var p: Vector3 = slots_map.get(s, Vector3(NAN, NAN, NAN))
		if not is_nan(p.x):
			centre += p
			n += 1
	if n == 0:
		return state
	centre /= float(n)
	centre.y = 0.0
	var smooth := ramp * ramp * (3.0 - 2.0 * ramp) * float(state.get("focus", 1.0))   # smoothstep in/out; a framed shot is left as it is
	var look: Vector3 = state["look"]
	var new_look := look.lerp(Vector3(centre.x, look.y, centre.z), FOCUS_PAN_WEIGHT * smooth)
	var off: Vector3 = (state["pos"] - look) * (1.0 - _focus_zoom * smooth)
	return {"pos": new_look + off, "look": new_look, "fov": state["fov"], "roll": state["roll"],
		"z_flatten": state["z_flatten"]}


## Character focus camera mode: override the choreography camera with a slow orbit around the
## selected actor. The orbit is a pure function of (tick, actor position, opts), so seek_tick()
## reproduces it exactly. The first `blend_ticks` ease from the current camera into the orbit.
func _apply_character_focus(state: Dictionary, tick: int, ctx: Dictionary) -> Dictionary:
	if _character_slot == "":
		return state
	if _character_start < 0:
		_character_start = tick
	var age := tick - _character_start
	if age < 0:
		return state
	var slots_map: Dictionary = ctx.get("slots", {})
	var actor_pos: Vector3 = slots_map.get(_character_slot, Vector3(NAN, NAN, NAN))
	if is_nan(actor_pos.x):
		return state
	var orbit := _character_orbit_state(actor_pos, tick)
	var blend := maxi(int(_character_opts.get("blend_ticks", 24)), 0)
	if blend > 0 and age < blend:
		var x := clampf(float(age) / float(blend), 0.0, 1.0)
		x = x * x * (3.0 - 2.0 * x)
		return _lerp_state(state, orbit, x)
	return orbit


## The orbit pose for one tick: yaw advances continuously, pitch sweeps between the configured
## low/high angles on a sine wave, and the look target stays on the actor's live position.
func _character_orbit_state(actor_pos: Vector3, tick: int) -> Dictionary:
	var o := _character_opts
	var speed := float(o.get("orbit_speed_deg_per_sec", 10.0))
	var direction := float(o.get("direction", 1.0))
	if direction != 0.0:
		direction = 1.0 if direction > 0.0 else -1.0
	var yaw_deg := float(o.get("yaw_start_deg", 0.0)) + speed * direction * float(tick) / 60.0
	var pitch_min := clampf(float(o.get("pitch_min_deg", -6.0)), -80.0, 80.0)
	var pitch_max := clampf(float(o.get("pitch_max_deg", 18.0)), -80.0, 80.0)
	var period := maxf(float(o.get("pitch_period_ticks", 360)), 1.0)
	var phase := deg_to_rad(float(o.get("pitch_phase_deg", 0.0)))
	var wave := 0.5 + 0.5 * sin(TAU * float(tick) / period + phase)
	var pitch_deg := lerpf(pitch_min, pitch_max, wave)
	var yaw := deg_to_rad(yaw_deg)
	var pitch := deg_to_rad(pitch_deg)
	var d := clampf(float(o.get("distance", 4.8)), 0.5, 30.0)
	var h := clampf(float(o.get("height", 1.0)), -2.0, 5.0)
	var center := Vector3(actor_pos.x, 0.0, actor_pos.z)
	var look := center + Vector3(0.0, h, 0.0)
	var pos := look + Vector3(sin(yaw) * cos(pitch) * d, sin(pitch) * d, cos(yaw) * cos(pitch) * d)
	return {"pos": pos, "look": look, "fov": clampf(float(o.get("fov", 30.0)), 1.0, 179.0),
		"roll": float(o.get("roll_deg", 0.0)), "z_flatten": float(o.get("z_flatten", 0.0))}


func _lerp_state(a: Dictionary, b: Dictionary, x: float) -> Dictionary:
	return {
		"pos": (a["pos"] as Vector3).lerp(b["pos"], x),
		"look": (a["look"] as Vector3).lerp(b["look"], x),
		"fov": lerpf(float(a["fov"]), float(b["fov"]), x),
		"roll": lerpf(float(a["roll"]), float(b["roll"]), x),
		"z_flatten": lerpf(float(a["z_flatten"]), float(b["z_flatten"]), x),
	}


func _eval(i: int, tick: int, ctx: Dictionary) -> Dictionary:
	if i < 0:
		return _resolve(_defaults, ctx)
	var m: Dictionary = _merged[i]
	var target := _resolve(m["spec"], ctx)
	var blend := int(m["blend"])
	if m["cut"] or blend <= 0 or tick >= int(m["t"]) + blend:
		return target
	var prev_i := i - 1
	while prev_i >= 0 and _merged[prev_i]["only_shake"]:
		prev_i -= 1
	var from := _eval(prev_i, tick, ctx)
	var x := LuminaTypes.ease(str(m["ease"]), float(tick - int(m["t"])) / float(blend))
	return {
		"pos": (from["pos"] as Vector3).lerp(target["pos"], x),
		"look": (from["look"] as Vector3).lerp(target["look"], x),
		"fov": lerpf(from["fov"], target["fov"], x),
		"roll": lerpf(from["roll"], target["roll"], x),
		"z_flatten": lerpf(from["z_flatten"], target["z_flatten"], x),
		"focus": lerpf(from["focus"], target["focus"], x),
	}


func _resolve(s: Dictionary, ctx: Dictionary) -> Dictionary:
	var caster: Vector3 = ctx.get("caster", Vector3(-1.1, 0, 0))
	var target_pos: Vector3 = ctx.get("target", Vector3(1.1, 0, 0))
	var facing := float(ctx.get("facing", 1.0))
	var space := str(s.get("space", "neutral_25d"))
	var mid := (caster + target_pos) * 0.5
	mid.y = 0.0
	var pos := Vector3.ZERO
	var look := Vector3.ZERO
	var roll := float(s.get("roll_deg", 0.0))
	if space == "neutral_25d":
		var h := float(s.get("height", 1.15))
		var dist := float(s.get("distance", 8.0))
		# telephoto battle framing, optionally elevated (pitch_deg < 0 looks down onto the lane)
		var p := deg_to_rad(float(s.get("pitch_deg", 0.0)))
		look = mid + Vector3(0, h, 0)
		if ctx.has("line"):                        # far enough back for both to be in the picture
			var half := tan(deg_to_rad(float(s.get("fov", 22.0)) * 0.5)) * float(ctx.line.aspect)
			var apart := caster - target_pos
			if ctx.line.gap > 0.0:                 # the nearer one needs the most room; what the focus takes off again is added
				dist = maxf(dist, ((absf(apart.x) * 0.5 + 0.7) / half + absf(apart.z) * 0.5) / (1.0 - (_focus_zoom if not _focus_slots.is_empty() else 0.0)))
		pos = look + Vector3(0, -sin(p) * dist, cos(p) * dist)
	elif space == "world":
		pos = LuminaTypes.vec3(s.get("pos"), Vector3(0, 1.2, 8))
		look = LuminaTypes.vec3(s.get("look_at"), Vector3(0, 1.0, 0))
	elif space == "viewpoint":
		var eye := LuminaTypes.vec3(s.get("eye"), Vector3(0, 1.2, 8))
		var aim := LuminaTypes.vec3(s.get("aim"), Vector3(0, 1.0, 0))
		if not eye.is_finite():
			eye = Vector3(0, 1.2, 8)
		if not aim.is_finite():
			aim = Vector3(0, 1.0, 0)
		var eye_slot := "" if s.get("eye_slot") == null else str(s.get("eye_slot"))
		var aim_slot := "" if s.get("aim_slot") == null else str(s.get("aim_slot"))
		if ctx.has("line"):                        # the shot was framed for the front pair, seen from the left team
			var l: Dictionary = ctx.line
			var turned := Basis(Vector3.UP, l.turn) * Basis.from_scale(Vector3(l.side, 1, 1))
			pos = (l.middle if eye_slot == "" else _resolve_slot_origin(eye_slot, ctx)) + turned * eye
			look = (l.middle if aim_slot == "" else _resolve_slot_origin(aim_slot, ctx)) + turned * aim
			# they still stand further apart than it was framed for: a shot that had both in it goes back until it has them again
			var half := tan(deg_to_rad(float(s.get("fov", 22.0)) * 0.5)) * float(l.aspect)
			if l.gap > 0.0 and eye_slot == aim_slot:
				var both := eye_slot == ""
				if eye_slot in ["caster", "target"]:
					var ahead := 1.0 if eye_slot == "caster" else -1.0
					var other: float = ahead * (caster.distance_to(target_pos) - l.gap)
					var sees := 0.8 * half * eye.distance_to(aim)          # well inside, not an arm at the edge
					both = absf(other - aim.x) < sees and absf(aim.x) < sees
					if both:
						var over: Vector3 = l.along * ahead * l.gap * 0.5
						pos += over
						look += over
				if both:
					pos += ((pos - look) * Vector3(1, 0, 1)).normalized() * l.gap * 0.5 / half      # level: a low camera must not go under the floor
			roll *= l.side
		else:
			pos = _resolve_slot_origin(eye_slot, ctx) + eye
			look = _resolve_slot_origin(aim_slot, ctx) + aim
		if pos.distance_squared_to(look) < 1e-8:
			look = pos + Vector3(0, 0, -1)
	else:
		var center := mid
		if space == "caster_relative":
			center = Vector3(caster.x, 0.0, caster.z)
		if s.has("orbit"):
			var o: Dictionary = s["orbit"]
			var yaw := deg_to_rad(float(o.get("yaw_deg", 0.0))) * facing
			var pitch := deg_to_rad(float(o.get("pitch_deg", 0.0)))
			var d := float(o.get("distance", 6.0))
			var h := float(o.get("height", 1.1))
			pos = center + Vector3(sin(yaw) * cos(pitch) * d, h + sin(pitch) * d, cos(yaw) * cos(pitch) * d)
			look = center + Vector3(0, h, 0)
		else:
			var p := LuminaTypes.vec3(s.get("pos"), Vector3(0, 1.2, 6))
			var l := LuminaTypes.vec3(s.get("look_at"), Vector3(0, 1.0, 0))
			pos = center + Vector3(p.x * facing, p.y, p.z)
			look = center + Vector3(l.x * facing, l.y, l.z)
	return {"pos": pos, "look": look, "fov": float(s.get("fov", 22.0)), "roll": roll,
		"z_flatten": float(s.get("z_flatten", 0.0)), "focus": 0.0 if space == "viewpoint" else 1.0}


func _resolve_slot_origin(slot_name: String, ctx: Dictionary) -> Vector3:
	if slot_name == "":
		return Vector3.ZERO
	if slot_name == "caster":
		var c: Vector3 = ctx.get("caster", Vector3.ZERO)
		return c if c.is_finite() else Vector3.ZERO
	if slot_name == "target":
		var t: Vector3 = ctx.get("target", Vector3.ZERO)
		return t if t.is_finite() else Vector3.ZERO
	var slots_map: Dictionary = ctx.get("slots", {})
	var p: Vector3 = slots_map.get(slot_name, Vector3.ZERO)
	return p if p.is_finite() else Vector3.ZERO


## Deterministic decaying shake: two incommensurate sines per axis, envelope (1 - age/decay)^2.
func _shake_offset(age: int, amp: float, decay_ticks: int, freq: float, seed_tick: int) -> Vector3:
	if age < 0 or age > decay_ticks or decay_ticks <= 0:
		return Vector3.ZERO
	var env := pow(1.0 - float(age) / float(decay_ticks), 2.0)
	var tau := float(age) / 60.0
	var ph := float(seed_tick % 13) * 0.7
	return Vector3(sin(TAU * freq * tau + ph), sin(TAU * freq * 1.31 * tau + ph * 1.7 + 1.1), sin(TAU * freq * 0.73 * tau + 2.3)) * amp * env


## Place the Camera3D for a state (shake: x/y in camera space, z = roll jitter in radians*10).
func apply(state: Dictionary) -> void:
	var pos: Vector3 = state["pos"]
	var look: Vector3 = state["look"]
	if pos.distance_squared_to(look) < 1e-8:
		look = pos + Vector3(0, 0, -1)
	var up := Vector3.UP
	var fwd := (look - pos).normalized()
	if absf(fwd.dot(up)) > 0.999:
		up = Vector3.FORWARD
	var basis := Basis.looking_at(fwd, up)
	var shake: Vector3 = state.get("shake", Vector3.ZERO)
	basis = basis * Basis(Vector3(0, 0, 1), deg_to_rad(float(state["roll"])) + shake.z * 0.1)
	pos += basis.x * shake.x + basis.y * shake.y
	camera.global_transform = Transform3D(basis, pos)
	camera.fov = clampf(float(state["fov"]), 1.0, 170.0)
