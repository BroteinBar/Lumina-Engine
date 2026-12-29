# SPDX-License-Identifier: MPL-2.0
class_name LuminaWeaponStringPart
extends LuminaWeaponPart
## A string between two points of the weapon, pulled at a third by a hand: a bowstring. The weapon
## track's `draw` (0..1) pulls the nock straight back from the weapon (its -X, away from the limbs)
## by up to `draw_length` metres, the drawing hand is solved onto it and hooks it, and two thin
## strands are drawn from each end to the nock, so the string bends exactly to the draw.
## Part fields: top, bottom, nock (weapon-space points), draw_length, drawn_by (right | left).

var draw := 0.0
var points: Array = []          # world [top, nock, bottom] after the last apply()
var _strands: Node3D = null


func set_state(state: Dictionary) -> void:
	if state.has("draw"):
		draw = clampf(float(state["draw"]), 0.0, 1.0)


func apply() -> void:
	var g := actor.grip
	var hand := str(part.get("drawn_by", "right"))
	var wt := weapon.global_transform
	var top: Vector3 = wt * LuminaTypes.vec3(part["top"])
	var bottom: Vector3 = wt * LuminaTypes.vec3(part["bottom"])
	var rest: Vector3 = wt * LuminaTypes.vec3(part["nock"])
	var back := -(wt.basis * Vector3(1, 0, 0)).normalized()
	var pull := float(part.get("draw_length", 0.55)) * actor.model.global_transform.basis.get_scale().x * draw
	var nock := rest + back * pull
	if draw > 0.0 and g.arm_ok(hand):
		g.apply_fingers(hand, "bow_draw")
		var hb := actor.normalized_world_basis(actor.bone_index(hand + "Hand"))
		g.solve_arm(hand, nock - hb * g.palm(hand), hb, 1.0)
		var held := actor.get_bone_world(hand + "Hand").origin + hb * g.palm(hand)
		g.last_offhand_error = held.distance_to(nock)
		nock = held
	points = [top, nock, bottom]
	_draw_strands()


func clear() -> void:
	if _strands != null and is_instance_valid(_strands):
		_strands.queue_free()
	_strands = null


func _draw_strands() -> void:
	if _strands == null or not is_instance_valid(_strands):
		_strands = Node3D.new()
		_strands.name = "String_%s" % part.get("name", "string")
		_strands.top_level = true
		var mat := StandardMaterial3D.new()
		mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		mat.albedo_color = Color(0.93, 0.9, 0.8)
		for i in 2:
			var mi := MeshInstance3D.new()
			var cyl := CylinderMesh.new()
			cyl.top_radius = 0.0035
			cyl.bottom_radius = 0.0035
			cyl.height = 1.0
			cyl.radial_segments = 4
			cyl.rings = 1
			mi.mesh = cyl
			mi.material_override = mat
			mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			_strands.add_child(mi)
		actor.add_child(_strands)
	_strands.global_transform = Transform3D.IDENTITY
	for i in 2:
		var a: Vector3 = points[i]
		var b: Vector3 = points[i + 1]
		var mi := _strands.get_child(i) as MeshInstance3D
		var d := b - a
		var up := d.normalized()
		var side := up.cross(Vector3.FORWARD if absf(up.dot(Vector3.FORWARD)) < 0.9 else Vector3.RIGHT).normalized()
		mi.global_transform = Transform3D(Basis(side, up * maxf(d.length(), 1e-4), side.cross(up)), (a + b) * 0.5)
