# SPDX-License-Identifier: MPL-2.0
class_name LuminaSlashArc
extends MeshInstance3D
## Curved 3D anime crescent slash. While active it receives blade samples (blade_base / blade_tip,
## from the stage's continuous-pose sampling) and rebuilds a crescent lying in the swing plane:
## the plane comes from the tip path around the hands' pivot, the arc spans the swept angle, and
## the crescent is thick at the leading head and tapers to a needle at the tail. After `duration`
## ticks it stops growing and erodes away tail-first over `dissolve_ticks`.

const SHADER := "res://addons/lumina/rendering/shaders/lumina_slash_arc.gdshader"
const SEGMENTS := 48

var actor: LuminaActor
var width_frac := 0.38          # crescent thickness at its head, as a fraction of the radius
var duration := 10
var dissolve_ticks := 8
var recording := true
var external_sampling := true
var age := 0

var _bases := PackedVector3Array()
var _tips := PackedVector3Array()
var _mat: ShaderMaterial
var _fade := 0


func setup(a: LuminaActor, cfg: Dictionary) -> void:
	actor = a
	width_frac = clampf(float(cfg.get("width", 0.38)), 0.05, 0.9)
	duration = maxi(1, int(cfg.get("duration", 10)))
	dissolve_ticks = maxi(1, int(cfg.get("dissolve_ticks", 8)))
	_mat = ShaderMaterial.new()
	_mat.shader = LuminaTypes.shader(SHADER)
	_mat.set_shader_parameter("color", LuminaTypes.srgb_color(cfg.get("color", [0.62, 0.86, 1.0, 1.0])))
	_mat.set_shader_parameter("edge_color", LuminaTypes.srgb_color(cfg.get("edge_color", [0.22, 0.42, 1.0, 1.0])))
	_mat.set_shader_parameter("ink_color", LuminaTypes.srgb_color(cfg.get("ink_color", [0.05, 0.08, 0.28, 1.0])))
	_mat.set_shader_parameter("hot_intensity", float(cfg.get("intensity", 1.8)))
	_mat.set_shader_parameter("seed", float(LuminaTypes.stable_hash(str(cfg.get("t", 0))) % 97))
	material_override = _mat
	cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	top_level = true
	mesh = ArrayMesh.new()


func set_impact_mode(mode: int) -> void:
	_mat.set_shader_parameter("impact_mode", mode)


func add_sample(base: Vector3, tip: Vector3) -> void:
	if not recording:
		return
	if _tips.size() > 0 and _tips[_tips.size() - 1].distance_to(tip) < 0.01:
		return
	_bases.append(base)
	_tips.append(tip)


func stop() -> void:
	recording = false


func is_finished() -> bool:
	return not recording and _fade >= dissolve_ticks


func step_tick() -> void:
	age += 1
	if recording and age >= duration:
		recording = false
	elif not recording:
		_fade += 1
	_mat.set_shader_parameter("dissolve", clampf(float(_fade) / float(dissolve_ticks), 0.0, 1.0))
	_rebuild()


func _rebuild() -> void:
	var am := mesh as ArrayMesh
	am.clear_surfaces()
	var n := _tips.size()
	if n < 3:
		return
	var center := Vector3.ZERO
	for b in _bases:
		center += b
	center /= float(n)
	# swing-plane normal: accumulated cross products of consecutive tip vectors (sign = swing sense)
	var normal := Vector3.ZERO
	for i in range(n - 1):
		normal += (_tips[i] - center).cross(_tips[i + 1] - center)
	if normal.length_squared() < 1e-10:
		return
	normal = normal.normalized()
	var e1 := (_tips[0] - center) - normal * (_tips[0] - center).dot(normal)
	if e1.length_squared() < 1e-10:
		return
	e1 = e1.normalized()
	var e2 := normal.cross(e1)
	var angles := PackedFloat32Array()
	var radius := 0.0
	var prev := 0.0
	for i in n:
		var d := _tips[i] - center
		var a := atan2(d.dot(e2), d.dot(e1))
		if i > 0:   # unwrap so the sweep is monotonic
			while a - prev > PI:
				a -= TAU
			while a - prev < -PI:
				a += TAU
		angles.append(a)
		prev = a
		radius += Vector2(d.dot(e1), d.dot(e2)).length()
	radius /= float(n)
	var a0 := angles[0]
	var a1 := angles[n - 1]
	if absf(a1 - a0) < 0.15:
		return
	var verts := PackedVector3Array()
	var uvs := PackedVector2Array()
	var idx := PackedInt32Array()
	var outer := radius * 1.06
	for s in SEGMENTS + 1:
		var u := float(s) / float(SEGMENTS)
		var a := lerpf(a0, a1, u)
		var dir := e1 * cos(a) + e2 * sin(a)
		# crescent profile: needle-thin tail, full thickness just behind the leading head
		var profile := pow(u, 1.6) * pow(1.0 - u * 0.92, 0.35)
		var w := outer * width_frac * profile / 0.62
		verts.append(center + dir * (outer - w))
		uvs.append(Vector2(u, 0.0))
		verts.append(center + dir * outer)
		uvs.append(Vector2(u, 1.0))
	for s in SEGMENTS:
		var b := s * 2
		idx.append_array([b, b + 1, b + 3, b, b + 3, b + 2])
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = verts
	arrays[Mesh.ARRAY_TEX_UV] = uvs
	arrays[Mesh.ARRAY_INDEX] = idx
	am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
