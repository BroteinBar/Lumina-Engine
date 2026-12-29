# SPDX-License-Identifier: MPL-2.0
class_name LuminaLooseThings
extends Node3D
## What comes off a fighter who is knocked out: a hat lifts off and drifts down, a weapon slips from the hand, bounces and lies
## still, the eyes close. The stage starts one for every fighter that goes down for good, and it lasts until the next play.
##
## Which things: every weapon in the hand, and what sits on the head without holding on: a drawn outfit's `hat`, or an attachment in
## a slot named `hat` or `headwear`. A bundle's rig can say it itself: `loose: [{"mesh": "part of a mesh name", "falls": "float" or
## "drop"}]`, or `loose: []` for a fighter who loses nothing. Stepped by the stage's tick, so a replay shows the same.

const HAT_LEAVES := 5
const WEAPON_LEAVES := 8
const EYES_CLOSE := 30
const DT := 1.0 / 60.0

var age := -1
var _actor: LuminaActor
var _things: Array = []      # {node, hidden, falls, leaves, pos, vel, turn, spin, half, low, landed, seed, gone}


func setup(actor: LuminaActor, floor_y: float) -> void:
	_actor = actor
	top_level = true
	var said: Variant = actor.rig.get("loose")
	for mi in actor.meshes:
		var how := ""
		if said is Array:
			for l in said:
				if str(l.get("mesh", "?")) in str(mi.name):
					how = str(l.get("falls", "drop"))
		elif "drawn_hat" in str(mi.name):
			how = "float"
		if how != "" and mi.visible:
			_add(_unskinned(mi), mi, how, HAT_LEAVES, floor_y)
	if not said is Array:
		for slot in actor.get_attachment_ids():
			var mesh: Variant = actor.get_attachment(StringName(slot)).get("mesh")
			if str(slot) in ["hat", "headwear"] and mesh is Node3D and is_instance_valid(mesh):
				_add((mesh as Node3D).duplicate() as Node3D, mesh, "float", HAT_LEAVES, floor_y, (mesh as Node3D).global_transform)
	if not (said is Array and (said as Array).is_empty()):
		var n := 0
		for pair in actor.held_weapons():
			_add((pair[0] as Node3D).duplicate() as Node3D, pair[0], "drop", WEAPON_LEAVES + 3 * n, floor_y, (pair[0] as Node3D).global_transform)
			n += 1


## A garment that rides on one bone, as a thing of its own where it is now.
func _unskinned(mi: MeshInstance3D) -> MeshInstance3D:
	var out := MeshInstance3D.new()
	out.mesh = mi.mesh
	for i in mi.mesh.get_surface_count():
		out.set_surface_override_material(i, mi.get_surface_override_material(i))
	out.set_meta("of", mi)
	return out


func _worn_at(mi: MeshInstance3D) -> Transform3D:
	var sk := _actor.skeleton
	var head := _actor.bone_index("head")
	if mi.skin != null:
		for b in mi.skin.get_bind_count():
			var bone := mi.skin.get_bind_bone(b) if mi.skin.get_bind_bone(b) >= 0 else sk.find_bone(mi.skin.get_bind_name(b))
			if bone == head:
				return sk.global_transform * sk.get_bone_global_pose(head) * mi.skin.get_bind_pose(b)
	return mi.global_transform


func _add(node: Node3D, hidden: Node3D, falls: String, leaves: int, floor_y: float, _at := Transform3D.IDENTITY) -> void:
	node.top_level = true
	node.visible = false
	add_child(node)
	_things.append({"node": node, "hidden": hidden, "falls": falls, "leaves": leaves, "floor": floor_y, "landed": -1, "away": false,
		"seed": float(LuminaTypes.stable_hash("%s|%d" % [_actor.slot, _things.size()]) % 100) / 100.0})


func _leave(th: Dictionary) -> void:
	var node: Node3D = th["node"]
	var from: Node3D = th["hidden"]
	var at := _worn_at(from) if from is MeshInstance3D and node.has_meta("of") else from.global_transform
	th["away"] = true
	from.visible = false
	node.visible = true
	# it turns about its own middle, wherever its maker put the origin
	var box := AABB()
	var first := true
	for mi in ([node] if node is MeshInstance3D else []) + node.find_children("*", "MeshInstance3D", true, false):
		var local: AABB = (at.affine_inverse() * at if mi == node else node.global_transform.affine_inverse() * (mi as Node3D).global_transform) * (mi as MeshInstance3D).get_aabb()
		box = local if first else box.merge(local)
		first = false
	th["middle"] = box.get_center()
	th["size"] = box.size * at.basis.get_scale()
	th["scale"] = at.basis.get_scale()
	th["turn"] = at.basis.orthonormalized().get_rotation_quaternion()
	th["pos"] = at * box.get_center()
	var back := -_actor.get_forward()
	var side := Vector3.UP.cross(back).normalized()
	if th["falls"] == "float":
		th["vel"] = back * 0.55 + side * (0.25 - 0.5 * float(th["seed"])) + Vector3.UP * 1.15
		# slow, but down before the scene is over however high it began
		th["sink"] = maxf(1.05, (float(th["pos"].y) - float(th["floor"])) / 1.9)
	else:
		th["vel"] = -back * 0.35 + side * (0.8 * float(th["seed"]) - 0.2) + Vector3.UP * 0.9
		th["spin"] = Vector3(4.6, 1.7, 3.4) * (0.8 + 0.5 * float(th["seed"]))


func step_tick() -> void:
	age += 1
	if _actor == null or not is_instance_valid(_actor):
		return
	if age == EYES_CLOSE and _actor.face != null:
		_actor.face.set_expression("blink", 1.0, 16)
	for th in _things:
		if not th["away"]:
			if age < int(th["leaves"]):
				continue
			_leave(th)
		if th["falls"] == "float":
			_float(th, (age - int(th["leaves"])) * DT)
		else:
			_drop(th)
		var turn: Quaternion = th["turn"]
		var b := Basis(turn).scaled_local(th["scale"])
		(th["node"] as Node3D).global_transform = Transform3D(b, (th["pos"] as Vector3) - b * (th["middle"] as Vector3))


func _float(th: Dictionary, t: float) -> void:
	var rest: float = float(th["floor"]) + (th["size"] as Vector3).y * 0.5
	var yaw := Quaternion(Vector3.UP, 0.75 * t + 6.0 * float(th["seed"]))
	if int(th["landed"]) < 0:
		var v: Vector3 = th["vel"]
		v.y = maxf(v.y - 3.2 * DT, -float(th["sink"]))
		v.x *= 0.978
		v.z *= 0.978
		th["vel"] = v
		var sway := Vector3(sin(t * 4.3), 0, cos(t * 3.5) * 0.6) * 0.36
		th["pos"] = (th["pos"] as Vector3) + (v + sway) * DT
		var tilt := minf(1.0, t * 2.5)
		var free := yaw * Quaternion.from_euler(Vector3(sin(t * 4.3) * 0.34, 0, cos(t * 3.5) * 0.30) * tilt)
		th["turn"] = (th["turn"] as Quaternion).slerp(free, 0.12)
		if (th["pos"] as Vector3).y <= rest:
			th["pos"].y = rest
			th["landed"] = age
			th["lies"] = yaw
	else:                                                     # it rocks on its brim and is still
		var s := (age - int(th["landed"])) * DT
		var rock := sin(s * 11.0) * exp(-5.5 * s) * 0.16
		th["turn"] = (th["turn"] as Quaternion).slerp((th["lies"] as Quaternion) * Quaternion.from_euler(Vector3(rock, 0, rock * 0.7)), 0.25)


func _drop(th: Dictionary) -> void:
	if int(th["landed"]) >= 0:
		return
	var v: Vector3 = th["vel"]
	v.y -= 9.8 * DT
	th["pos"] = (th["pos"] as Vector3) + v * DT
	var size: Vector3 = th["size"]
	var thick := minf(size.x, minf(size.y, size.z)) * 0.5
	var spin: Vector3 = th["spin"]
	th["turn"] = Quaternion.from_euler(spin * DT) * (th["turn"] as Quaternion)
	var near := float(th["floor"]) + maxf(thick, 0.02)
	if (th["pos"] as Vector3).y <= near + 0.10 and v.y < 0.0:
		th["turn"] = (th["turn"] as Quaternion).slerp(_flat(th["turn"], size), 0.35)
	if (th["pos"] as Vector3).y <= near:
		th["pos"].y = near
		if absf(v.y) > 0.5:
			v = Vector3(v.x * 0.55, -v.y * 0.32, v.z * 0.55)
			th["spin"] = spin * 0.45
		else:
			th["landed"] = age
			th["turn"] = _flat(th["turn"], size)
	th["vel"] = v


## The nearest way of lying for a long thing: its long side level.
func _flat(turn: Quaternion, size: Vector3) -> Quaternion:
	var long := Vector3.RIGHT if size.x >= size.y and size.x >= size.z else (Vector3.UP if size.y >= size.z else Vector3.BACK)
	var now := turn * long
	var level := Vector3(now.x, 0.0, now.z)
	if level.length() < 0.05:
		level = Vector3.RIGHT
	return Quaternion(now, level.normalized()) * turn


func is_finished() -> bool:
	return false


func set_impact_mode(_mode: int) -> void:
	pass


func _exit_tree() -> void:
	for th in _things:
		if th["away"] and is_instance_valid(th["hidden"]):
			(th["hidden"] as Node3D).visible = true
