# SPDX-License-Identifier: MPL-2.0
class_name LuminaTimelinePlayer
extends RefCounted
## Deterministic evaluation of a choreography at integer 60 Hz ticks.
##
## Poses are sampled on stepped "animation frames": a timing segment's `pose_fps` quantises the
## sample time to floor(t * fps / 60) * 60 / fps (never earlier than the segment's own start, so a
## contact pose keyed on a segment boundary shows on that exact tick), and `hold_ticks` pins it to
## the segment start for that long. Camera, VFX and springs still run every tick, which is the
## anime look: limited character animation over smooth camera and effects.
##
## Pose keys are sticky per bone: each key's full state is the previous key's state with the
## listed bones (and root) replaced, so authors key only what changes. Between consecutive keys of
## an actor the state is interpolated with the later key's ease (slerp for rotations).

var spec: LuminaChoreographySpec
## Style preset cap on pose_fps (bold_ink steps at 12 fps); 0 = no cap.
var pose_fps_cap := 0

## Folder of compiled motion clips (<id>.lumina_motion.json); set by the stage before set_spec.
var motions_root := ""
## Clip paths/ids that failed to load during the most recent set_spec(); non-empty causes
## LuminaStage.play_choreography() to fail cleanly instead of playing silently without motion.
var missing_clips: PackedStringArray = PackedStringArray()

var _keys := {}       # actor -> Array of {t, ease, smear, root: Vector3, bones: {name: Quaternion}, open}
var _clips := {}      # actor -> Array of {t, duration, clip, from, to, curve, root_motion, blend, base: Vector3}
var _sticky := {}     # track -> actor -> Array of [t, merged Dictionary]


func set_spec(s: LuminaChoreographySpec) -> void:
	spec = s
	_keys.clear()
	_sticky.clear()
	_clips.clear()
	missing_clips = PackedStringArray()
	if s == null:
		return
	for actor in actor_ids():
		var keys := []
		var bones := {}
		var root := Vector3.ZERO
		var open := -1.0
		var turn := 0.0
		var burn := 0.0
		var tilt := 0.0
		for e in spec.track("pose"):
			if str(e.get("actor")) != actor:
				continue
			if e.has("root"):
				root = LuminaTypes.vec3(e["root"])
			if e.has("open"):
				open = float(e["open"])
			turn = float(e.get("turn", turn))
			burn = float(e.get("burn", burn))
			tilt = float(e.get("tilt", tilt))
			var listed: Dictionary = e.get("bones", {})
			bones = bones.duplicate()
			for b in listed:
				bones[b] = LuminaTypes.euler_deg_to_quat(listed[b])
			keys.append({"t": int(e["t"]), "ease": str(e.get("ease", "linear")), "smear": float(e.get("smear", 0.0)),
				"root": root, "bones": bones, "open": open, "turn": turn, "burn": burn, "tilt": tilt})
		_keys[actor] = keys
		_clips[actor] = _build_clips(actor)
	for track_name in ["weapon", "face"]:
		var per := {}
		for actor in actor_ids():
			var merged := {}
			var list := []
			for e in spec.track(track_name):
				if str(e.get("actor")) != actor:
					continue
				merged = merged.duplicate()
				merged.merge(e, true)
				list.append([int(e["t"]), merged])
			per[actor] = list
		_sticky[track_name] = per


## Every actor id referenced by the pose / clips / weapon / face tracks: the caster and target
## roles first (caster and target), then any formation slots a 4v4
## choreography drives directly ("left_3" firing a volley), sorted for determinism.
func actor_ids() -> Array:
	if spec == null:
		return ["caster", "target"]
	var found := []
	for track_name in ["pose", "clips", "weapon", "face"]:
		for e in spec.track(track_name):
			var a := str(e.get("actor", ""))
			if a != "" and not found.has(a):
				found.append(a)
	var out := []
	for role in ["caster", "target"]:
		if found.has(role):
			out.append(role)
	var slots := []
	for a in found:
		if a != "caster" and a != "target":
			slots.append(a)
	slots.sort()
	return out + slots


func duration() -> int:
	return spec.duration_ticks if spec != null else 0


## The (possibly fractional) tick at which poses are sampled for display tick `tick`.
func sample_tick(tick: int) -> float:
	var seg := {"t": 0, "pose_fps": spec.default_pose_fps}
	for e in spec.track("timing"):
		if int(e["t"]) <= tick:
			seg = e
		else:
			break
	var start := int(seg.get("t", 0))
	var fps := int(seg.get("pose_fps", spec.default_pose_fps))
	if pose_fps_cap > 0:
		fps = mini(fps, pose_fps_cap)
	var hold := int(seg.get("hold_ticks", 0))
	if tick < start + hold:
		return float(start)
	if fps >= 60:
		return float(tick)
	var step := 60.0 / float(fps)
	return maxf(float(start), floorf(float(tick) / step) * step)


## {bones: {name: Quaternion}, root: Vector3, smear: float} for an actor at sample time `st`.
func pose_at(actor: String, st: float) -> Dictionary:
	var keys: Array = _keys.get(actor, [])
	if keys.is_empty():
		return {"bones": {}, "root": Vector3.ZERO, "smear": 0.0, "open": -1.0, "turn": 0.0, "burn": 0.0, "tilt": 0.0}
	if st <= float(keys[0]["t"]):
		return {"bones": keys[0]["bones"], "root": keys[0]["root"], "smear": 0.0, "open": keys[0]["open"], "turn": keys[0]["turn"], "burn": keys[0]["burn"], "tilt": keys[0]["tilt"]}
	for i in range(1, keys.size()):
		var k: Dictionary = keys[i]
		if st <= float(k["t"]):
			var p: Dictionary = keys[i - 1]
			var span := maxf(float(k["t"]) - float(p["t"]), 1e-6)
			var flow: bool = k["ease"] == "flow"
			var x := (st - float(p["t"])) / span
			if not flow:
				x = LuminaTypes.ease(str(k["ease"]), x)
			var prev: Dictionary = keys[maxi(i - 2, 0)]
			var post: Dictionary = keys[mini(i + 1, keys.size() - 1)]
			var before := float(prev["t"] - p["t"]) if i > 1 else -span
			var after := float(post["t"] - p["t"]) if i + 1 < keys.size() else 2.0 * span
			var bones := {}
			var pb: Dictionary = p["bones"]
			var kb: Dictionary = k["bones"]
			for b in kb:
				var a: Quaternion = pb.get(b, Quaternion.IDENTITY)
				if flow:
					bones[b] = a.spherical_cubic_interpolate_in_time(kb[b], prev["bones"].get(b, Quaternion.IDENTITY), post["bones"].get(b, kb[b]), x, span, before, after)
				else:
					bones[b] = a.slerp(kb[b], x)
			for b in pb:
				if not bones.has(b):
					bones[b] = pb[b]
			var po := float(p["open"])
			var ko := float(k["open"])
			var open := ko if po < 0.0 else (po if ko < 0.0 else lerpf(po, ko, x))
			var root := (p["root"] as Vector3).lerp(k["root"], x)
			if flow:
				root = (p["root"] as Vector3).cubic_interpolate_in_time(k["root"], prev["root"], post["root"], x, span, before, after)
				if po >= 0.0 and ko >= 0.0:
					var pre_open := float(prev["open"]) if prev["open"] >= 0.0 else po
					open = clampf(cubic_interpolate_in_time(po, ko, pre_open, post["open"], x, span, before, after), 0.0, 1.0)
			return {"bones": bones, "root": root, "smear": float(k["smear"]), "open": open,
				"turn": lerpf(p["turn"], k["turn"], x), "burn": lerpf(p["burn"], k["burn"], x), "tilt": lerpf(p["tilt"], k["tilt"], x)}
	var last: Dictionary = keys[keys.size() - 1]
	return {"bones": last["bones"], "root": last["root"], "smear": 0.0, "open": last["open"], "turn": last["turn"], "burn": last["burn"], "tilt": last["tilt"]}


# --------------------------------------------------------------------------------- clips

## Clip entries of an actor with the root offset accumulated from earlier clips, so consecutive
## clips chain their root motion (a dash, then a lunge) instead of snapping back.
func _build_clips(actor: String) -> Array:
	var out := []
	var base := Vector3.ZERO
	for e in spec.track("clips"):
		if str(e.get("actor")) != actor:
			continue
		# a clip by id from the motions folder, or (generated moves, which live in each character's
		# bundle) by its own path
		var clip_id := str(e.get("clip", ""))
		if not e.has("clip_path") and motions_root == "":
			push_error("LuminaTimelinePlayer: clip '%s' requires motions_root in play_choreography() options" % clip_id)
			missing_clips.append(clip_id)
			continue
		var path := str(e["clip_path"]) if e.has("clip_path") else motions_root.path_join(clip_id + ".lumina_motion.json")
		var clip := LuminaMotionClip.load_clip(path)
		if clip == null:
			missing_clips.append(path)
			continue
		var c_from := clampf(float(e.get("from", 0.0)), 0.0, 1.0)
		var c_to := clampf(float(e.get("to", 1.0)), 0.0, 1.0)
		var curve: Array = e.get("speed_curve", [[0.0, 0.0], [1.0, 1.0]])
		var entry := {"t": int(e["t"]), "duration": maxi(1, int(e.get("duration", roundi(clip.duration_ticks() * absf(c_to - c_from))))),
			"clip": clip, "from": c_from, "to": c_to, "curve": curve, "root_motion": bool(e.get("root_motion", true)),
			"blend": int(e.get("blend_ticks", 4)), "base": base, "root_scale": float(e.get("root_scale", 1.0)), "own_root": str(e.get("root_from", "")) == "clip"}
		entry["left_steps"] = e.get("left_steps", [])
		entry["right_steps"] = e.get("right_steps", [])
		out.append(entry)
		if entry["own_root"]:
			entry["base"] = Vector3.ZERO
		elif entry["root_motion"]:
			var d: Vector3 = (clip.sample(c_to)["root"] as Vector3) - (clip.sample(c_from)["root"] as Vector3)
			base += Vector3(d.x, 0.0, d.z) * float(entry["root_scale"]) / clip.hip_height
	return out


## Piecewise-linear anime timing curve: [[u, c], ...] maps entry progress u to clip progress c.
## Flat segments are holds, steep ones are the 2-3 frame explosive strike.
static func remap_curve(curve: Array, u: float) -> float:
	if curve.size() < 2:
		return u
	for i in range(1, curve.size()):
		var a: Array = curve[i - 1]
		var b: Array = curve[i]
		if u <= float(b[0]):
			var span := maxf(float(b[0]) - float(a[0]), 1e-6)
			return lerpf(float(a[1]), float(b[1]), clampf((u - float(a[0])) / span, 0.0, 1.0))
	return float(curve[curve.size() - 1][1])


## Clip pose for an actor at sample time `st`, or {} when no clip has started yet. The last clip
## holds its final frame until the next one. Root is normalised (source hip heights).
func clip_state(actor: String, st: float) -> Dictionary:
	var list: Array = _clips.get(actor, [])
	var k := -1
	for i in list.size():
		if float(list[i]["t"]) <= st:
			k = i
	if k < 0:
		return {}
	var s := _sample_entry(list[k], st)
	s["start_tick"] = list[k]["t"]
	var blend := int(list[k]["blend"])
	var age := st - float(list[k]["t"])
	if k > 0 and blend > 0 and age < float(blend):
		var prev := _sample_entry(list[k - 1], st)
		var w := LuminaTypes.ease("ease_in_out", age / float(blend))
		var bones := {}
		for b in s["bones"]:
			bones[b] = (prev["bones"].get(b, s["bones"][b]) as Quaternion).slerp(s["bones"][b], w)
		s["bones"] = bones
	return s


## [local tick, forward, depth, lift to the next mark] in metres.
static func floor_mark(marks: Array, age: float) -> Vector3:
	var prev: Array = marks[0]
	for i in range(1, marks.size()):
		var next: Array = marks[i]
		if age <= next[0]:
			var u := clampf((age - prev[0]) / (next[0] - prev[0]), 0.0, 1.0)
			var w := smoothstep(0.0, 1.0, u)
			return Vector3(lerpf(prev[1], next[1], w), prev[3] * 16.0 * u * u * (1.0-u) * (1.0-u), lerpf(prev[2], next[2], w))
		prev = next
	return Vector3(prev[1], 0.0, prev[2])


func _sample_entry(e: Dictionary, st: float) -> Dictionary:
	var u := clampf((st - float(e["t"])) / float(e["duration"]), 0.0, 1.0)
	var c := lerpf(float(e["from"]), float(e["to"]), remap_curve(e["curve"], u))
	var clip: LuminaMotionClip = e["clip"]
	var smp := clip.sample(c)
	# `root_from: clip`: where the clip itself says the body is, so a clip entered in the middle of a crouch or a
	# leap starts that low or that high, and nothing of it is carried into the next one
	var start: Vector3 = Vector3.ZERO if e["own_root"] else clip.sample(float(e["from"]))["root"]
	var r: Vector3 = (smp["root"] as Vector3) - start
	if not e["root_motion"]:
		r = Vector3(0.0, r.y, 0.0)
	r = Vector3(r.x * float(e["root_scale"]), r.y, r.z * float(e["root_scale"]))
	smp["root"] = (e["base"] as Vector3) + r / clip.hip_height
	if not (smp["feet"] as Dictionary).is_empty():             # from the hips, in hip heights; Y stays the height over the floor
		var at: Vector3 = clip.sample(c)["root"]
		for side in smp["feet"]:
			var f: Vector4 = smp["feet"][side]
			smp["feet"][side] = Vector4(f.x - at.x, f.y, f.z - at.z, f.w) / clip.hip_height
	# Floor marks follow elapsed stage ticks, independently of the torso's speed curve.
	for leg in ["left", "right"]:
		var marks: Array = e[leg + "_steps"]
		if not marks.is_empty():
			if not smp.has("floor_marks"):
				smp["floor_marks"] = {}
			smp.floor_marks[leg] = floor_mark(marks, st - float(e.t))
	smp["clip_id"] = clip.id
	smp["progress"] = u
	smp["full_rotation"] = clip.full_rotation
	return smp


## How hot the actor's blades are at sample time `st`: {heat, reach}, x the right hand's and y the left hand's. From the
## weapon track's `heat` and `heat_reach` (one number, or [right, left]), which glide from one entry that gives them to the next.
## `cooling`: the last entry is passed and was cooler than the one before, so the blade goes on cooling by itself.
## Empty when the track never speaks of heat: such a weapon keeps its own look.
func blade_heat_at(actor: String, st: float) -> Dictionary:
	var out := {}
	if not spec.track("weapon").any(func(e: Dictionary) -> bool: return e.has("heat") and str(e.get("actor")) == actor):
		return out
	for field in ["heat", "heat_reach"]:
		var value := Vector2.ZERO if field == "heat" else Vector2.ONE
		var since := -1.0
		var falls := false
		for e in spec.track("weapon"):
			if str(e.get("actor")) != actor or not e.has(field):
				continue
			var v: Variant = e[field]
			var next := Vector2(float(v[0]), float(v[1])) if v is Array else Vector2(float(v), float(v))
			var at := float(e["t"])
			if at > st:
				if since >= 0.0:
					value = value.lerp(next, (st - since) / maxf(at - since, 1e-6))
				falls = false
				break
			if next != value:
				falls = since >= 0.0 and next.x <= value.x and next.y <= value.y
			value = next
			since = at
		out[field] = value
		if field == "heat":
			out["cooling"] = falls and st > since
	return out


## `eye_glow` (how strongly burning eyes burn) or `shade` (the shadow over the upper face) from the face track at a sample time,
## gliding from one entry that gives it to the next.
func face_value_at(actor: String, field: String, usual: float, st: float) -> float:
	return value_at("face", actor, field, usual, st)


## A number that glides between the entries of a track that name it; `usual` before the first.
func value_at(track_name: String, actor: String, field: String, usual: float, st: float) -> float:
	var value := usual
	var since := -1.0
	for e in spec.track(track_name):
		if str(e.get("actor")) != actor or not e.has(field):
			continue
		var at := float(e["t"])
		if at > st:
			return lerpf(value, float(e[field]), (st - since) / maxf(at - since, 1e-6)) if since >= 0.0 else value
		value = float(e[field])
		since = at
	return value


## Sticky merged weapon / face state of an actor at `tick` ({} before its first entry).
func sticky_state(track_name: String, actor: String, tick: int) -> Dictionary:
	var out := {}
	for pair in (_sticky.get(track_name, {}) as Dictionary).get(actor, []):
		if int(pair[0]) <= tick:
			out = pair[1]
		else:
			break
	return out


## Entries of a track that start exactly at `tick`.
func entries_at(track_name: String, tick: int) -> Array:
	var out := []
	for e in spec.track(track_name):
		var t := int(e["t"])
		if t == tick:
			out.append(e)
		elif t > tick:
			break
	return out


## Lighting at `tick`: {yaw, dim, tint: Color}, blended over each entry's blend_ticks.
func lighting_at(tick: int) -> Dictionary:
	var state := {"yaw": 35.0, "dim": 0.0, "tint": Color(0, 0, 0), "fighters": 0.0, "left": Color(0.30, 0.25, 0.52), "behind": Color(0.55, 0.20, 1.10)}
	for e in spec.track("lighting"):
		var t := int(e["t"])
		if t > tick:
			break
		var target := state.duplicate()
		if e.has("hero_light_yaw_deg"):
			target["yaw"] = float(e["hero_light_yaw_deg"])
		if e.has("backdrop_dim"):
			target["dim"] = float(e["backdrop_dim"])
		if e.has("backdrop_tint"):
			target["tint"] = LuminaTypes.linear_color(e["backdrop_tint"], Color(0, 0, 0))
		if e.has("fighters_dim"):
			target["fighters"] = float(e["fighters_dim"])
		if e.has("fighters_tint"):
			target["left"] = LuminaTypes.linear_color(e["fighters_tint"])
		if e.has("fighters_rim"):
			target["behind"] = LuminaTypes.linear_color(e["fighters_rim"])
		var blend := int(e.get("blend_ticks", 0))
		var x := 1.0 if blend <= 0 else LuminaTypes.ease(str(e.get("ease", "linear")), float(tick - t) / float(blend))
		state = {"yaw": lerpf(state["yaw"], target["yaw"], x), "dim": lerpf(state["dim"], target["dim"], x),
			"tint": (state["tint"] as Color).lerp(target["tint"], x), "fighters": lerpf(state["fighters"], target["fighters"], x),
			"left": (state["left"] as Color).lerp(target["left"], x), "behind": (state["behind"] as Color).lerp(target["behind"], x)}
	return state
