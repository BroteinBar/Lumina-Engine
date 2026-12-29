# SPDX-License-Identifier: MPL-2.0
class_name LuminaMotionClip
extends RefCounted
## A compiled humanoid motion clip (`.lumina_motion.json`, written by `lumina-compile motion`).
##
## Rotations are normalised-humanoid local quaternions per bone per frame (the same space
## LuminaActor.apply_pose takes); root motion is the hip translation in the actor's initial frame
## (+X the character's left, +Y up, +Z forward), stored in metres of the *source* performer together
## with that performer's hip height, so it can be rescaled to any character; contacts flag frames in
## which each foot is planted.

var id := ""
var fps := 30.0
var frame_count := 0
var hip_height := 0.9
var license := ""
## Generated clips carry every bone's full rotation, twist included (a forearm roll, a wrist turn
## through a swing). Clips without it are applied with the upper arms' twist dropped, the
## safeguard for hand-authored Euler keys (see LuminaActor.apply_pose).
var full_rotation := false
## Named moments of a generated move, in normalised clip time: phase starts and `contact`.
var markers := {}
## Generated moves: how far ahead of its start the striker lands at contact, in leg lengths of the
## body it was generated for (an approach with `gap: move` stands the attacker this far away).
var reach_at_contact := 0.0
## Effects the move carries, keyed to its moments: [{at: "contact" | phase name | ticks, fx: <preset>
## or type: <vfx type>, ...}] (see LuminaStage._expand_moves).
var fx: Array = []
## How a long weapon is carried through the move, frame by frame: `blade` = [to the left, up, ahead, how sure], `two` = the second hand's part.
var held := {}
## Where the ankles are, frame by frame, from where the hips began (+X left, +Z forward, Y higher than a standing ankle), in the source's metres: the
## legs are solved onto them, so that a foot that stands stays on its spot on a hero of any proportions.
var feet := {}
## An idle made as a movement: how far it was turned toward the camera when it was made, in degrees. Formations open their heroes by different
## angles; this one is stood as it was made, so that a skill can end exactly in it. Below 0: not said.
var opened := -1.0
var mirrored := false      # made as the mirror image: for somebody who fights from the right, and opens to the viewer there
## One stride of a steady walk or run, closed into a ring: how far it goes, in the source's metres. 0 for every other clip.
var stride := 0.0
var toes := {}          # and how high the toes are: 0 for a foot that stands, on its sole or on its toes
var bones := {}          # bone -> Array[Quaternion]
var root := PackedVector3Array()
var contacts := {"left": PackedByteArray(), "right": PackedByteArray()}

static var _cache := {}


static func load_clip(path: String) -> LuminaMotionClip:
	if not _cache.has(path):
		var made := read(path)
		if made == null:
			return null
		_cache[path] = made
	return _cache[path]


## Hands over a clip that `read` made beside the picture.
static func keep(path: String, clip: LuminaMotionClip) -> void:
	if clip != null and not _cache.has(path):
		_cache[path] = clip


static func is_read(path: String) -> bool:
	return _cache.has(path)


## The file as a clip, and nothing else touched: may run on any thread.
static func read(path: String) -> LuminaMotionClip:
	if not FileAccess.file_exists(path):
		push_error("LuminaMotionClip: missing " + path)
		return null
	var d: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
	if not d is Dictionary or int((d as Dictionary).get("schema_version", 0)) != 1:
		push_error("LuminaMotionClip: %s is not a schema_version 1 motion" % path)
		return null
	var c := LuminaMotionClip.new()
	c.id = str(d.get("id", path.get_file()))
	c.fps = float(d.get("fps", 30.0))
	c.frame_count = int(d.get("frame_count", 0))
	c.hip_height = maxf(float(d.get("hip_height", 0.9)), 0.1)
	c.license = str(d.get("license", ""))
	c.full_rotation = bool(d.get("full_rotation", false))
	c.markers = d.get("markers", {})
	c.reach_at_contact = float(d.get("reach_at_contact", 0.0))
	c.fx = d.get("fx", [])
	c.held = d.get("held", {})
	c.opened = float(d.get("opened", -1.0))
	c.mirrored = bool(d.get("mirrored", false))
	c.stride = float(d.get("stride", 0.0))
	for side in (d.get("feet", {}) as Dictionary):
		var line := PackedVector3Array()
		for v in d["feet"][side]:
			line.append(Vector3(v[0], v[1], v[2]))
		c.feet[side] = line
		var high := PackedFloat32Array()
		for v in d["feet"][side]:
			high.append(float(v[3]) if v.size() > 3 else -1.0)
		c.toes[side] = high
	var b: Dictionary = d.get("bones", {})
	for name in b:
		var arr: Array[Quaternion] = []
		for q in b[name]:
			arr.append(Quaternion(q[0], q[1], q[2], q[3]))
		c.bones[name] = arr
	for r in d.get("root", []):
		c.root.append(Vector3(r[0], r[1], r[2]))
	for side in ["left", "right"]:
		var pb := PackedByteArray()
		for v in (d.get("contacts", {}) as Dictionary).get(side, []):
			pb.append(int(v))
		c.contacts[side] = pb
	return c


static func clear_cache() -> void:
	_cache.clear()


func duration_ticks() -> float:
	return float(maxi(frame_count - 1, 1)) / fps * 60.0


## Only the ankles at normalised clip time c, from the hips, in the source's metres.
func stride_at(c: float) -> Dictionary:
	var f := clampf(c, 0.0, 1.0) * float(maxi(frame_count - 1, 0))
	var i := int(floor(f))
	var j := mini(i + 1, frame_count - 1)
	var at := root[i].lerp(root[j], f - i)
	var out := {}
	for side in feet:
		out[side] = (feet[side][i] as Vector3).lerp(feet[side][j], f - i) - Vector3(at.x, 0.0, at.z)
	return out


## Sample at normalised clip time c (0 = first frame, 1 = last), interpolated between frames.
## Returns {bones: {name: Quaternion}, root: Vector3 (source metres, actor frame), contacts}.
func sample(c: float) -> Dictionary:
	var f := clampf(c, 0.0, 1.0) * float(maxi(frame_count - 1, 0))
	var i0 := int(floor(f))
	var i1 := mini(i0 + 1, frame_count - 1)
	var a := f - float(i0)
	var out_b := {}
	for name in bones:
		var arr: Array = bones[name]
		out_b[name] = (arr[i0] as Quaternion).slerp(arr[i1], a)
	var nearest := i0 if a < 0.5 else i1
	var hold := {}
	if held.has("blade"):
		var p: Array = held["blade"][i0]
		var q: Array = held["blade"][i1]
		hold["blade"] = Vector3(p[0], p[1], p[2]).normalized().slerp(Vector3(q[0], q[1], q[2]).normalized(), a)
		hold["sure"] = lerpf(p[3], q[3], a)
	for what in ["two", "apart"]:
		if held.has(what):
			hold[what] = lerpf(held[what][i0], held[what][i1], a)
	if held.has("stay"):                                       # hip heights to his left and ahead: how far his feet have gone from what stands on the floor
		hold["stay"] = Vector2(held["stay"][i0][0], held["stay"][i0][1]).lerp(Vector2(held["stay"][i1][0], held["stay"][i1][1]), a)
	if held.has("turned"):
		hold["turned"] = Vector2(held["turned"][i0][0], held["turned"][i0][1]).lerp(Vector2(held["turned"][i1][0], held["turned"][i1][1]), a)
	for what in ["face", "grip"]:                              # [x, y, z, how far it is followed]
		if held.has(what):
			var p: Array = held[what][i0]
			var q: Array = held[what][i1]
			hold[what] = Vector4(p[0], p[1], p[2], p[3]).lerp(Vector4(q[0], q[1], q[2], q[3]), a)
	var stand := {}
	for side in feet:
		var p: Vector3 = (feet[side][i0] as Vector3).lerp(feet[side][i1], a)
		stand[side] = Vector4(p.x, p.y, p.z, lerpf(toes[side][i0], toes[side][i1], a))
	return {"held": hold, "feet": stand, "bones": out_b, "root": root[i0].lerp(root[i1], a),
		"contacts": {"left": contacts["left"].size() > nearest and contacts["left"][nearest] == 1,
			"right": contacts["right"].size() > nearest and contacts["right"][nearest] == 1}}
