# SPDX-License-Identifier: MPL-2.0
class_name LuminaSpringBones
extends RefCounted
## Fixed-timestep (1/60 s) Verlet spring bones following the VRM 1.0 spring formula:
##   next = cur + (cur - prev) * (1 - drag) + parentRot * restDir * stiffness * dt
##          + gravityDir * gravityPower * dt + wind * dt
## then constrained to the bone length and pushed out of sphere / capsule colliders.
##
## Tails are simulated in the actor's own space, not world space: a character dashing 1.3 m in
## twelve ticks would otherwise whip every strand of hair to its limit on every move. Hitstop
## freezes the simulation (strands hold their shape), which is what sells an impact freeze.
##
## How much of it is worked out is a setting (`set_detail`), because on a phone this is close to half of what a step costs.

const DT := 1.0 / 60.0
## "high": every joint on every tick. "medium": every second tick, each result two ticks' worth of the same formula, and the shown
## pose goes from one result to the next, one tick behind; what moves no part of any mesh is left out. "low": as medium, and only
## large pieces swing; cloth is kept off the leg it hangs round by one test instead of a dozen balls per leg.
const DETAILS := ["high", "medium", "low"]
const LARGE := 0.15                                     # share of the standing hip height, for the longest strand of a piece
const STRAND := 0.2                                     # and a strand of it swings if it has this share of the longest one's length
## A body that turns or jumps further than this within one tick (radians, metres) has been cut to another pose or whips round: then
## nothing waits for its turn and nothing is blended across the cut, for so many ticks.
const CUT_TURN := 0.12
const CUT_WAY := 0.05
const CUT_LASTS := 6
const REST_IN := 12                                     # ticks in which a piece that stops swinging eases to its rest
const LEG_ROOM := 0.105                                 # half a thigh and its trousers, metres

var actor: LuminaActor
# Joint and collider data as packed arrays, one per field: the step loop reads typed values by
# index instead of a Dictionary lookup per field per joint (most of this solver's GDScript cost).
var _bone := PackedInt32Array()
var _child := PackedInt32Array()
var _parent := PackedInt32Array()
var _rest_q: Array[Quaternion] = []
var _axis := PackedVector3Array()
var _gravity := PackedVector3Array()
var _length := PackedFloat64Array()
var _stiffness := PackedFloat64Array()
var _drag := PackedFloat64Array()
var _radius := PackedFloat64Array()
var _swing := PackedFloat64Array()                      # sine of the most it bends at this joint, 0: as far as it likes. A skirt's hem would come up to the thighs in a turn
var _cur := PackedVector3Array()
var _prev := PackedVector3Array()
var _jcols: Array[PackedInt32Array] = []
var _col_bone := PackedInt32Array()
var _col_offset := PackedVector3Array()
var _col_tail := PackedVector3Array()
var _col_radius := PackedFloat64Array()
var _col_capsule := PackedByteArray()
## Cloth that hangs round a leg, by joint: +1 the character's left leg, -1 the right, 0 neither. It keeps to its own side of
## that leg (`_bearing`: how far to the outside, how far to the front, at rest) however the leg swings. In front of a thigh
## that comes up it slides off to the outside, as an open coat does.
var _bearing := PackedVector2Array()
var _by_leg := PackedInt32Array()
var _ahead := PackedByteArray()                         # this cloth hangs before the leg, not behind it
var _front := false
var _legs := {}                                         # side -> [thigh bone, shin bone]
var leg_cloth := {}                                     # bones of cloth that hangs before a leg
var skirt_lines: Array[PackedInt32Array] = []           # of a skirt closed all round: the bones of each strand, from the belt down
var leg_radius := {}                                    # leg bone -> (thickest, thinnest)
var _initialized := false
var _channels := {}  # declared spring joints only, including the final feather or tassel
var _keyed := {}
var _tips := {}
var _last_tips := {}
## Optional overrides so one class drives both the character's skeleton and an attachment's own
## skeleton (spring-bone capes / tabards / dangling straps on gear): `skel_override` is the
## Skeleton3D to drive, `anchor_override` the node whose global transform defines the sim space
## (the attachment node, which rides its BoneAttachment3D), `scale_override` the model scale
## multiplier (0 = the actor's).
var skel_override: Skeleton3D = null
var anchor_override: Node3D = null
var scale_override := 0.0
## 0 or 1: on which of two ticks a half-rate solver works. The stage deals them out so that not every fighter falls on the same tick.
var phase := 0
var detail := "high"
var _swinging := PackedInt32Array()                     # the joints that are worked out,
var _resting := PackedInt32Array()                      # and those that are not
var _balls: Array[PackedInt32Array] = []                # by joint: the colliders it asks about,
var _balls_from := PackedInt32Array()                   # and from where on in `_ball_r2` the squares of how near it may come lie
var _ball_r2 := PackedFloat64Array()
var _rest_pose: Array[Transform3D] = []                 # each joint's own place on its parent, at rest
var _near := PackedInt32Array()                         # colliders that a swinging joint asks about
var _chain_of := PackedInt32Array()                     # joint -> its chain
var _chains := 0
var _shown: Array[Quaternion] = []                      # half rate: the last result, and the one before it
var _before: Array[Quaternion] = []
var _woken := PackedInt32Array()                        # joints that start to swing again from where they are
var _clock := 0
var _owed := 0                                          # ticks that passed since the last result, a freeze not counted
var _gust := Vector3.ZERO                               # their wind
var _holders := {}                                      # the bones that pieces hang from -> where they were a tick ago
var _hurry := 0
var _easing := 0
var _was_keyed := false


func _skel() -> Skeleton3D:
	return skel_override if skel_override != null else actor.skeleton


func _anchor_xf() -> Transform3D:
	return anchor_override.global_transform if anchor_override != null else actor.global_transform


func _model_scale() -> float:
	return scale_override if scale_override > 0.0 else actor.model.scale.x


func setup(a: LuminaActor, chains: Array, skel: Skeleton3D = null, anchor: Node3D = null, scale := 0.0) -> void:
	actor = a
	skel_override = skel
	anchor_override = anchor
	scale_override = scale
	var sk := _skel()
	var col_index := {}
	for chain in chains:
		var names: Array = chain.get("joints", [])
		var settings: Array = chain.get("joint_settings", [])
		for name_ in names:
			var index := sk.find_bone(str(name_))
			if index >= 0:
				_channels["spring:" + str(name_)] = index
				if name_ == names.back():
					_tips[index] = true
		var chain_cols := PackedInt32Array()
		for c in chain.get("colliders", []):
			var key := "%s|%s|%s" % [c.get("bone"), c.get("offset"), c.get("radius")]
			if not col_index.has(key):
				var cb := sk.find_bone(str(c.get("bone")))
				if cb < 0:
					continue
				col_index[key] = _col_bone.size()
				_col_bone.append(cb)
				_col_offset.append(LuminaTypes.vec3(c.get("offset")))
				_col_tail.append(LuminaTypes.vec3(c.get("tail")))
				_col_radius.append(float(c.get("radius", 0.0)))
				_col_capsule.append(1 if str(c.get("shape")) == "capsule" else 0)
			chain_cols.append(int(col_index[key]))
		var side := _side_of(chain, names, sk)
		if float(chain.get("swing", 0.0)) > 0.0 and skel_override == null:
			var line := PackedInt32Array()
			for name_ in names:
				if sk.find_bone(str(name_)) >= 0:
					line.append(sk.find_bone(str(name_)))
			if line.size() > 1:
				skirt_lines.append(line)
		_chains += 1
		var chain_front := side != 0 and _front
		for i in range(names.size() - 1):
			var bi := sk.find_bone(str(names[i]))
			var ci := sk.find_bone(str(names[i + 1]))
			if bi < 0 or ci < 0:
				continue
			var st: Dictionary = settings[i] if i < settings.size() else {}
			var child_rest := sk.get_bone_rest(ci).origin
			if child_rest.length_squared() < 1e-10:      # two bones at one place (some skirts begin so): there is nothing to swing
				continue
			_bone.append(bi)
			_child.append(ci)
			_parent.append(sk.get_bone_parent(bi))
			_rest_q.append(sk.get_bone_rest(bi).basis.get_rotation_quaternion())
			_length.append(child_rest.length() * _model_scale())
			_axis.append(child_rest.normalized())
			_stiffness.append(float(st.get("stiffness", chain.get("stiffness", 1.0))))
			_drag.append(float(st.get("drag", chain.get("drag", 0.4))))
			_gravity.append(LuminaTypes.vec3(st.get("gravity_dir", chain.get("gravity_dir", [0, -1, 0])), Vector3.DOWN) * float(st.get("gravity_power", chain.get("gravity_power", 0.0))))
			_radius.append(float(st.get("hit_radius", chain.get("hit_radius", 0.02))))
			_swing.append(sin(deg_to_rad(float(chain.get("swing", 0.0)))))
			_jcols.append(chain_cols)
			_by_leg.append(side)
			_bearing.append(_bearing_of(side, sk, ci) if side != 0 else Vector2.ZERO)
			_ahead.append(1 if chain_front else 0)
			_cur.append(Vector3.ZERO)
			_prev.append(Vector3.ZERO)
			_chain_of.append(_chains)
	_sort_joints()


## See DETAILS. Can be changed at any moment: what swings goes on from where it is, what stops eases to its rest. `again` sorts the
## joints anew because something was hung on the skeleton or taken off it.
func set_detail(to: String, again := false) -> bool:
	if not DETAILS.has(to):
		return false
	if to == detail and (not again or to == "high"):
		return true
	var swung := {}
	for k in _swinging:
		swung[k] = true
	var was_high := detail == "high"
	detail = to
	_sort_joints()
	_easing = REST_IN if _initialized else 1
	_holders.clear()
	for k in _swinging:
		if _parent[k] >= 0 and (k == 0 or _chain_of[k] != _chain_of[k - 1]):
			_holders[_parent[k]] = null
	if _shown.size() != _bone.size():
		_shown.resize(_bone.size())
		_before.resize(_bone.size())
	var sk := _skel()
	for k in _bone.size():
		if was_high or not swung.has(k):
			_shown[k] = sk.get_bone_pose_rotation(_bone[k])
			_before[k] = _shown[k]
	_woken.clear()
	if _initialized:
		for k in _swinging:
			if not swung.has(k):
				_woken.append(k)
	return true


func _sort_joints() -> void:
	_swinging.clear()
	_resting.clear()
	var moves := _moving_chains() if detail != "high" else {}
	var large := _large_chains(moves) if detail == "low" else moves
	for k in _bone.size():
		if detail == "high" or large.has(_chain_of[k]):
			_swinging.append(k)
		else:
			_resting.append(k)
	_balls.clear()
	_balls_from.clear()
	_ball_r2.clear()
	var leg_bones := {}
	for side in _legs:
		for bone in _legs[side]:
			leg_bones[bone] = true
	var near := {}
	for k in _bone.size():
		var cols := _jcols[k]
		if detail == "low" and _by_leg[k] != 0:
			cols = PackedInt32Array()
			for c in _jcols[k]:
				if not leg_bones.has(_col_bone[c]):
					cols.append(c)
		_balls.append(cols)
		_balls_from.append(_ball_r2.size())
		for c in cols:
			var r := _col_radius[c] + _radius[k]
			_ball_r2.append(r * r)
	for k in _swinging:
		for c in _balls[k]:
			near[c] = true
	_near = PackedInt32Array(near.keys())


## The chains that something hangs on: vertices, an attachment, or a bone that another rule reads. A body often brings chains for hair
## or a skirt that was taken off it.
func _moving_chains() -> Dictionary:
	var sk := _skel()
	var used := {}
	for bone in _col_bone:
		used[bone] = true
	var hosts: Node = actor.model if skel_override == null else anchor_override
	for mi: MeshInstance3D in hosts.find_children("*", "MeshInstance3D", true, false):
		if mi.mesh == null or mi.skin == null or mi.get_node_or_null(mi.skeleton) != sk:
			continue
		for part in LuminaTypes.surface_facts(mi.mesh):
			for bind in mi.skin.get_bind_count():
				if part["bones"] == null or (part["bones"] as Dictionary).has(bind):
					var bone := mi.skin.get_bind_bone(bind)
					used[bone if bone >= 0 else sk.find_bone(mi.skin.get_bind_name(bind))] = true
	for n in sk.get_children():
		if n is BoneAttachment3D:
			used[sk.find_bone((n as BoneAttachment3D).bone_name)] = true
	if skel_override == null:
		for c in actor.rig.get("node_constraints", []):
			used[sk.find_bone(str(c.get("source")))] = true
	var carries := {}                                       # and everything above such a bone
	for bone: int in used:
		while bone >= 0 and not carries.has(bone):
			carries[bone] = true
			bone = sk.get_bone_parent(bone)
	var out := {}
	for k in _bone.size():
		if carries.has(_bone[k]):
			out[_chain_of[k]] = true
	return out


## Chains that hang from the same bone are one piece (the panels of a coat, the locks of a head of hair), as long as its longest. Tufts
## beside a long tail stay out of it.
func _large_chains(moves: Dictionary) -> Dictionary:
	var sk := _skel()
	var roots := {}
	var longs := {}
	for k in _bone.size():
		var c := _chain_of[k]
		if moves.has(c):
			if not roots.has(c):
				roots[c] = _parent[k]
			longs[c] = float(longs.get(c, 0.0)) + sk.get_bone_rest(_child[k]).origin.length()
	var pieces := {}
	for c in roots:
		pieces[roots[c]] = maxf(float(pieces.get(roots[c], 0.0)), longs[c])
	var least := LARGE * actor.hip_height() / actor.scale_factor() / (scale_override if scale_override > 0.0 else 1.0)
	var out := {}
	for c in roots:
		var longest: float = pieces[roots[c]]
		if longest >= least and longs[c] >= STRAND * longest:
			out[c] = true
	return out


## Which leg this chain hangs round (it must know that leg as something to keep off).
func _side_of(chain: Dictionary, names: Array, sk: Skeleton3D) -> int:
	if names.is_empty() or skel_override != null or sk.find_bone(str(names[0])) < 0:
		return 0
	var at := sk.get_bone_global_rest(sk.find_bone(str(names[0]))).origin
	for side in [1, -1]:
		var name := "leftUpperLeg" if side > 0 else "rightUpperLeg"
		var thigh := actor.bone_index(name)
		var shin := actor.bone_index(name.replace("Upper", "Lower"))
		if thigh < 0 or shin < 0:
			continue
		var hip := sk.get_bone_global_rest(thigh).origin
		var known := (chain.get("colliders", []) as Array).any(func(c: Dictionary) -> bool: return sk.find_bone(str(c.get("bone"))) == thigh)
		var ahead := (at - hip).dot(_rest_forward(sk))
		if known and signf(at.x) == signf(hip.x):
			_front = ahead > 0.0
			_legs[side] = [thigh, shin]
			for name_ in names:
				leg_cloth[sk.find_bone(str(name_))] = true
			for c in chain.get("colliders", []):
				var on := sk.find_bone(str(c.get("bone")))
				var was: Vector2 = leg_radius.get(on, Vector2(0.0, 9.0))
				var r := float(c.get("radius", 0.0))
				leg_radius[on] = Vector2(maxf(was.x, r), minf(was.y, r))
			return side
	return 0


## Ahead in the skeleton's rest pose: from heel to toes. (An unposed model may face either way.)
func _rest_forward(sk: Skeleton3D) -> Vector3:
	var foot := actor.bone_index("leftFoot")
	var toes := actor.bone_index("leftToes")
	if foot < 0 or toes < 0:
		return Vector3.BACK
	var d := sk.get_bone_global_rest(toes).origin - sk.get_bone_global_rest(foot).origin
	return Vector3(d.x, 0.0, d.z).normalized()


## The two directions across a leg: to its outside, and to its front.
static func _across(hip: Vector3, knee: Vector3, out: Vector3) -> Array:
	var along := (knee - hip).normalized()
	var o := (out - along * out.dot(along)).normalized()
	var front := along.cross(o)
	return [along, o, front if out.x > 0.0 else -front]


func _bearing_of(side: int, sk: Skeleton3D, bone: int) -> Vector2:
	var hip := sk.get_bone_global_rest(_legs[side][0]).origin
	var knee := sk.get_bone_global_rest(_legs[side][1]).origin
	var ahead := _rest_forward(sk)
	# +X is the character's left when it faces +Z; an unposed model may face the other way
	var turn := Basis(Vector3.UP, atan2(ahead.x, ahead.z)).inverse()
	var x := _across(turn * hip, turn * knee, Vector3(side, 0.0, 0.0))
	var d := turn * (sk.get_bone_global_rest(bone).origin - hip)
	return Vector2(d.dot(x[1]), d.dot(x[2])).normalized()


func joint_count() -> int:
	return _bone.size()


## Skeleton indices of the bones this solver rotates.
func driven_bones() -> PackedInt32Array:
	return _bone


func reset() -> void:
	_initialized = false
	_clock = 0
	_owed = 0
	_gust = Vector3.ZERO
	_easing = 1
	_hurry = 0
	for bone in _holders:
		_holders[bone] = null
	_woken.clear()


## Rotation keys are relative to the rest joint in parent space. Unkeyed chains
## keep simulating and inherit the driven parent's actual position.
func pose_channels(bones: Dictionary) -> void:
	_keyed.clear()
	if _channels.is_empty():
		return
	for key in bones:
		if _channels.has(key):
			_keyed[_channels[key]] = bones[key]


func step(frozen: bool, wind := Vector3.ZERO) -> void:
	var n := _bone.size()
	if n == 0:
		return
	var sk := _skel()
	for tip in _last_tips:
		if not _keyed.has(tip):
			sk.set_bone_pose_rotation(tip, sk.get_bone_rest(tip).basis.get_rotation_quaternion())
	_last_tips.clear()
	for idx in _keyed:
		if _tips.has(idx):
			sk.set_bone_pose_rotation(idx, _keyed[idx] * sk.get_bone_rest(idx).basis.get_rotation_quaternion())
			_last_tips[idx] = true
	if detail == "high":
		_owed = 0
		_gust = Vector3.ZERO
		_solve(frozen, wind, 1)
		return
	_rest(sk)
	_clock += 1
	if not frozen:
		_owed += 1
		_gust += wind
	if _was_cut(sk):
		_hurry = CUT_LASTS
	var share := 1.0
	if not _initialized or _clock % 2 == phase or _hurry > 0:
		var fresh := not _initialized or _hurry > 0
		_solve(_owed == 0, _gust / maxi(_owed, 1), maxi(_owed, 1))
		_owed = 0
		_gust = Vector3.ZERO
		for k in _swinging:
			var to := sk.get_bone_pose_rotation(_bone[k])
			_before[k] = to if fresh else _shown[k]
			_shown[k] = to
		if not fresh:
			share = 0.5
	_hurry = maxi(_hurry - 1, 0)
	for k in _swinging:
		var bi := _bone[k]
		if _keyed.has(bi):
			sk.set_bone_pose_rotation(bi, _keyed[bi] * _rest_q[k])
		else:
			sk.set_bone_pose_rotation(bi, _before[k].slerp(_shown[k], share) if share < 1.0 else _shown[k])


func _was_cut(sk: Skeleton3D) -> bool:
	var to_anchor := _anchor_xf().affine_inverse() * sk.global_transform
	var cut := false
	for bone in _holders:
		var now := to_anchor * sk.get_bone_global_pose(bone)
		var turn := now.basis.get_rotation_quaternion()
		var was: Variant = _holders[bone]
		if was != null:
			cut = cut or turn.angle_to(was[0]) > CUT_TURN or now.origin.distance_to(was[1]) > CUT_WAY
		_holders[bone] = [turn, now.origin]
	return cut


## What does not swing lies at rest on its parent bone, unless a pose holds it.
func _rest(sk: Skeleton3D) -> void:
	if _easing == 0 and _keyed.is_empty() and not _was_keyed:
		return
	_was_keyed = not _keyed.is_empty()
	for k in _resting:
		var bi := _bone[k]
		if _keyed.has(bi):
			_shown[k] = _keyed[bi] * _rest_q[k]
		else:
			_shown[k] = _shown[k].slerp(_rest_q[k], 1.0 / _easing) if _easing > 1 else _rest_q[k]
		sk.set_bone_pose_rotation(bi, _shown[k])
	_easing = maxi(_easing - 1, 0)


## One result, `ticks` (1 or 2) after the last one.
##
## This loop is most of what a step costs, so what every joint of a leg or a chain has in common is worked out once before it, and
## the balls are asked by one comparison each. All of it must stay the same arithmetic in the same order: a tick is replayed to the bit.
func _solve(frozen: bool, wind: Vector3, ticks: int) -> void:
	var n := _bone.size()
	var sk := _skel()
	var skel_xf := sk.global_transform
	var skel_basis := skel_xf.basis
	var anchor_xf := _anchor_xf()
	# per-step constants, hoisted out of the joint loop
	var anchor_basis_o := anchor_xf.basis.orthonormalized()
	var anchor_basis_inv := anchor_basis_o.inverse()
	var anchor_inv := anchor_xf.affine_inverse()
	var wind_term := (anchor_basis_inv * wind) * DT
	if not _initialized:
		for k in n:
			sk.set_bone_pose_rotation(_bone[k], _rest_q[k])
		_rest_pose.clear()
		for k in n:
			var tail := anchor_inv * (skel_xf * sk.get_bone_global_pose(_child[k])).origin
			_cur[k] = tail
			_prev[k] = tail
			_rest_pose.append(sk.get_bone_pose(_bone[k]))
		_initialized = true
	for k in _woken:
		_cur[k] = anchor_inv * (skel_xf * sk.get_bone_global_pose(_child[k])).origin
		_prev[k] = _cur[k]
	_woken.clear()
	var nc := _col_bone.size()
	var c0 := PackedVector3Array()
	var c1 := PackedVector3Array()
	c0.resize(nc)
	c1.resize(nc)
	for c in _near:
		var bt := skel_xf * sk.get_bone_global_pose(_col_bone[c])
		c0[c] = anchor_inv * (bt * _col_offset[c])
		c1[c] = anchor_inv * (bt * _col_tail[c])
	var passes := 1 if detail == "low" else 2
	var hips := [Vector3.ZERO, Vector3.ZERO, Vector3.ZERO]  # by side: 1 the left leg, -1 (the last) the right one
	var along := hips.duplicate()
	var aside := hips.duplicate()
	var before := hips.duplicate()
	var reach := [0.0, 0.0, 0.0]
	for side: int in _legs:
		var hip := (anchor_inv * (skel_xf * sk.get_bone_global_pose(_legs[side][0])).origin)
		var knee := (anchor_inv * (skel_xf * sk.get_bone_global_pose(_legs[side][1])).origin)
		var x := _across(hip, knee, Vector3(side, 0.0, 0.0))
		hips[side] = hip
		along[side] = x[0]
		aside[side] = x[1]
		before[side] = x[2]
		reach[side] = hip.distance_to(knee)
	var any_keyed := not _keyed.is_empty()
	for k in _swinging:
		var bi := _bone[k]
		if any_keyed and _keyed.has(bi):
			sk.set_bone_pose_rotation(bi, _keyed[bi] * _rest_q[k])
			_cur[k] = anchor_inv * (skel_xf * sk.get_bone_global_pose(_child[k])).origin
			_prev[k] = _cur[k]
			continue
		var parent := _parent[k]
		# the rest direction is measured from the posed parent: where this bone would be at rest on it
		var parent_t := sk.get_bone_global_pose(parent) if parent >= 0 else Transform3D.IDENTITY
		var head_t := skel_xf * (parent_t * _rest_pose[k])
		var head := anchor_inv * head_t.origin
		var head_basis := head_t.basis.orthonormalized()
		var axis_w := (head_basis * _axis[k]).normalized()
		var rest_dir := (anchor_basis_inv * axis_w).normalized()
		var cur := _cur[k]
		var prev := _prev[k]
		var next := cur
		var free := Vector3.ZERO
		var last := Vector3.ZERO
		var keep := 0.0
		if frozen:
			pass
		elif ticks == 2:
			# the two ticks in one go: where they would lead with nothing in the way, and how fast the second one is
			keep = 1.0 - _drag[k]
			var push := rest_dir * _stiffness[k] * DT + (anchor_basis_inv * _gravity[k]) * DT + wind_term
			free = (cur - prev) * (keep + keep * keep) + push * (2.0 + keep)
			last = (cur - prev) * keep * keep + push * (1.0 + keep)
			next = cur + free
		else:
			next = cur + (cur - prev) * (1.0 - _drag[k]) + rest_dir * _stiffness[k] * DT \
				+ (anchor_basis_inv * _gravity[k]) * DT + wind_term
		var length := _length[k]
		next = head + (next - head).normalized() * length if (next - head).length_squared() > 1e-12 else head + rest_dir * length
		var i := _balls_from[k]
		for ci in _balls[k]:
			var center := c0[ci]
			if _col_capsule[ci] == 1:
				var seg := c1[ci] - c0[ci]
				var t := clampf((next - c0[ci]).dot(seg) / maxf(seg.length_squared(), 1e-12), 0.0, 1.0)
				center = c0[ci] + seg * t
			if next.distance_squared_to(center) < _ball_r2[i]:
				var off := next - center
				if off.length_squared() > 1e-12:
					next = center + off.normalized() * (_col_radius[ci] + _radius[k])
					next = head + (next - head).normalized() * length
			i += 1
		var side := _by_leg[k]
		if side != 0:
			# A leg does not pass through the cloth that hangs round it: a point inside goes to its own side of the leg (`_bearing`: to the
			# outside, to the front). In front of a raised thigh that side becomes the outside, and what hangs below the thigh hangs beside it.
			var hip: Vector3 = hips[side]
			var u_dir: Vector3 = along[side]
			var out_dir: Vector3 = aside[side]
			var front_dir: Vector3 = before[side]
			var knee_at: float = reach[side]
			var radius := LEG_ROOM + _radius[k]
			var raised := smoothstep(0.3, 0.7, u_dir.z) if _ahead[k] == 1 else 0.0
			var way := _bearing[k].lerp(Vector2.RIGHT, raised).normalized()
			for again in passes:
				var d := next - hip
				var u := d.dot(u_dir)
				if u >= -0.10 and u <= knee_at:
					var at := Vector2(d.dot(out_dir), d.dot(front_dir))
					var past := absf(at.cross(way))
					var hangs := raised > 0.0 and at.y < 0.0
					if past < radius or hangs:
						var least := radius if hangs else sqrt(radius * radius - past * past)
						var now := at.dot(way)
						if now < least and now >= -3.0 * radius:
							var to := way * (least - now) * (raised if hangs and past >= radius else 1.0)
							next = next + out_dir * to.x + front_dir * to.y
				next = head + (next - head).normalized() * length
		if _swing[k] > 0.0:
			# after the legs have had their say: they would push a hem up to the hips. What of a leg then sticks out the shader covers (`leg_inside`)
			var out := (next - head) / length
			var on := out.dot(rest_dir)
			var off_by := out - rest_dir * on
			if on < 0.0 or off_by.length_squared() > _swing[k] * _swing[k]:
				next = head + (rest_dir * sqrt(1.0 - _swing[k] * _swing[k]) + off_by.normalized() * _swing[k]) * length
		if not frozen and ticks == 2:
			# what length and obstacles took from the way is taken from the speed as well, as much as one tick of the two had of it:
			# a strand that hangs still has none left
			_prev[k] = next - last - (next - cur - free) * (1.0 + keep) / (2.0 + keep)
		elif not frozen:
			_prev[k] = cur
		_cur[k] = next
		# rotate the bone from its rest direction to the simulated tail
		var to_w := (anchor_basis_o * (next - head).normalized()).normalized()
		if axis_w.dot(to_w) < 0.999999:
			var new_global := Basis(Quaternion(axis_w, to_w)) * head_basis
			var parent_global := (skel_basis * parent_t.basis).orthonormalized()
			sk.set_bone_pose_rotation(bi, (parent_global.inverse() * new_global).get_rotation_quaternion())
		else:
			sk.set_bone_pose_rotation(bi, _rest_q[k])
