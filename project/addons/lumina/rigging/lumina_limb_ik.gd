# SPDX-License-Identifier: MPL-2.0
class_name LuminaLimbIK
extends RefCounted
## Analytical two-bone IK for any limb of a LuminaActor (upper -> lower -> end): law of cosines for
## the middle joint, an explicit pole for the bend direction, shortest-arc rotations so the limb's
## twist is disturbed as little as possible. Used for foot grounding (the weapon grip has its own
## solver with grip-specific hand handling).


static func solve(actor: LuminaActor, upper: String, lower: String, end: String, target: Vector3, pole: Vector3) -> void:
	var sk := actor.skeleton
	var iu := actor.bone_index(upper)
	var il := actor.bone_index(lower)
	var s := actor.get_bone_world(upper).origin
	var m0 := actor.get_bone_world(lower).origin
	var e0 := actor.get_bone_world(end).origin
	var a := s.distance_to(m0)
	var b := m0.distance_to(e0)
	var to_t := target - s
	var d := clampf(to_t.length(), absf(a - b) + 1e-4, a + b - 1e-4)
	var dir := to_t.normalized() if to_t.length_squared() > 1e-10 else Vector3.DOWN
	var perp := pole - dir * pole.dot(dir)
	if perp.length_squared() < 1e-8:
		perp = Vector3.FORWARD - dir * dir.z
	perp = perp.normalized()
	var cos_a := clampf((a * a + d * d - b * b) / (2.0 * a * d), -1.0, 1.0)
	var mid := s + dir * (a * cos_a) + perp * (a * sqrt(1.0 - cos_a * cos_a))
	aim_bone(actor, iu, s, m0, mid)
	aim_bone(actor, il, actor.get_bone_world(lower).origin, actor.get_bone_world(end).origin, s + dir * d)


## Rotate bone `idx` so its child moves from `child_now` toward `goal` (shortest arc, world space).
static func aim_bone(actor: LuminaActor, idx: int, origin: Vector3, child_now: Vector3, goal: Vector3) -> void:
	var sk := actor.skeleton
	var from := (child_now - origin).normalized()
	var to := (goal - origin).normalized()
	if from.length_squared() < 1e-10 or to.length_squared() < 1e-10 or from.dot(to) > 0.999999:
		return
	var global_now := (sk.global_transform.basis * sk.get_bone_global_pose(idx).basis).orthonormalized()
	var global_new := Basis(Quaternion(from, to)) * global_now
	var parent := sk.get_bone_parent(idx)
	var parent_global := (sk.global_transform.basis * (sk.get_bone_global_pose(parent).basis if parent >= 0 else Basis.IDENTITY)).orthonormalized()
	sk.set_bone_pose_rotation(idx, (parent_global.inverse() * global_new).get_rotation_quaternion())


## Pose a bone so its world orientation is `world_basis` (e.g. keep a foot's orientation after IK).
static func set_world_basis(actor: LuminaActor, bone: String, world_basis: Basis) -> void:
	var sk := actor.skeleton
	var idx := actor.bone_index(bone)
	var parent := sk.get_bone_parent(idx)
	var parent_global := (sk.global_transform.basis * (sk.get_bone_global_pose(parent).basis if parent >= 0 else Basis.IDENTITY)).orthonormalized()
	sk.set_bone_pose_rotation(idx, (parent_global.inverse() * world_basis).get_rotation_quaternion())
