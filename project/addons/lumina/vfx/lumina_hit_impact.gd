# SPDX-License-Identifier: MPL-2.0
class_name LuminaHitImpact
extends Node3D
## Multi-layer cel anime impact. Every layer is drawn with its own dark ink border:
## * a directional cross-flash star — white core, dark ink — that lives only 2 frames;
## * a jagged radial burst polygon that pops out and collapses;
## * a 3D shockwave ring tilted perpendicular to the slash, expanding and thinning;
## * smear needles flying outward along the slash direction (in the screen plane).
## Colours ride in vertex colours with an HDR gain in alpha (see lumina_spark.gdshader), so only the
## white-hot cores cross the glow threshold. The stage adds the screen punch (chromatic flash,
## micro-shake, and for heavy hits a 1-2 frame impact frame).

const SHADER := "res://addons/lumina/rendering/shaders/lumina_spark.gdshader"

var duration := 14
var strength := 1.0
var impact_scale := 1.0
var age := 0
var camera: Camera3D
var slash_dir := Vector3.RIGHT

var _mat: ShaderMaterial
var _flash: MeshInstance3D
var _burst: MeshInstance3D
var _ring: MeshInstance3D
var _streaks: MultiMeshInstance3D
var _needles: Array[Vector3] = []  # length, angle offset, speed
var _origin := Vector3.ZERO
var _color := Color(1.0, 0.85, 0.5)
var _ink := Color(0.08, 0.04, 0.12)


func setup(cfg: Dictionary, world_pos: Vector3, cam: Camera3D, dir: Vector3, seed_value: int, density := 1.0) -> void:
	duration = maxi(4, int(cfg.get("duration", 14)))
	strength = float(cfg.get("strength", 1.0))
	impact_scale = clampf(float(cfg.get("impact_scale",1.0)),0.05,4.0)
	camera = cam
	top_level = true
	_origin = world_pos
	global_position = world_pos
	slash_dir = dir.normalized() if dir.length_squared() > 1e-8 else Vector3.RIGHT
	_color = LuminaTypes.linear_color(cfg.get("color", [1.0, 0.85, 0.5, 1.0])).linear_to_srgb()
	_ink = LuminaTypes.linear_color(cfg.get("ink_color", [0.08, 0.04, 0.12, 1.0])).linear_to_srgb()
	_mat = ShaderMaterial.new()
	_mat.shader = LuminaTypes.shader(SHADER)
	_mat.set_shader_parameter("vertex_color_mode", true)
	var k := (0.55 + 0.35 * strength) * impact_scale
	_flash = _add(_star_mesh(4, 1.0 * k, 0.07 * k, Color(1, 1, 1, 0.9), 0.0))
	_burst = _add(_star_mesh(11, 0.62 * k, 0.32 * k, Color(_color.r, _color.g, _color.b, 0.55), 0.004, seed_value))
	_ring = _add(_ring_mesh(0.84 * impact_scale, impact_scale, 48))
	var rng := RandomNumberGenerator.new()
	rng.seed = seed_value
	# One two-surface mesh per burst. Keep the original seeded draw order.
	var batch := MultiMesh.new()
	batch.transform_format = MultiMesh.TRANSFORM_3D
	batch.mesh = _needle_mesh(1.0, 0.025 * k)
	batch.instance_count = roundi(maxi(0, int(6 + 3 * strength)) * density)
	_streaks = MultiMeshInstance3D.new()
	_streaks.multimesh = batch
	_streaks.material_override = _mat
	_streaks.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_streaks)
	for i in batch.instance_count:
		var length := rng.randf_range(0.3, 0.6) * k
		var angle := rng.randf_range(-0.45, 0.45) + (PI if i % 3 == 0 else 0.0)
		_needles.append(Vector3(length, angle, rng.randf_range(0.6, 1.2)))


func set_impact_mode(mode: int) -> void:
	_mat.set_shader_parameter("impact_mode", mode)


func is_finished() -> bool:
	return age >= duration


func _add(mesh: Mesh) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.material_override = _mat
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(mi)
	return mi


## A star polygon drawn twice: a dark ink copy 18% larger behind, the coloured shape in front.
func _star_mesh(points: int, radius: float, inner: float, col: Color, z: float, jitter_seed := -1) -> ArrayMesh:
	var am := ArrayMesh.new()
	var rng := RandomNumberGenerator.new()
	rng.seed = maxi(jitter_seed, 0)
	var radii := []
	for i in points * 2:
		var r := radius if i % 2 == 0 else inner
		if jitter_seed >= 0 and i % 2 == 0:
			r *= rng.randf_range(0.7, 1.25)
		radii.append(r)
	for layer in [[1.18, Color(_ink.r, _ink.g, _ink.b, 0.5), z], [1.0, col, z - 0.003]]:
		var verts := PackedVector3Array([Vector3(0, 0, layer[2])])
		var cols := PackedColorArray([Color(1, 1, 1, 0.9) if layer[0] == 1.0 else layer[1]])
		var idx := PackedInt32Array()
		for i in points * 2:
			var a := PI * float(i) / float(points) + PI * 0.25
			verts.append(Vector3(cos(a), sin(a), 0) * float(radii[i]) * layer[0] + Vector3(0, 0, layer[2]))
			cols.append(layer[1])
			idx.append_array([0, 1 + i, 1 + (i + 1) % (points * 2)])
		var arrays := []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = verts
		arrays[Mesh.ARRAY_COLOR] = cols
		arrays[Mesh.ARRAY_INDEX] = idx
		am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


func _ring_mesh(inner: float, outer: float, segs: int) -> ArrayMesh:
	var am := ArrayMesh.new()
	for layer in [[inner - 0.06, outer + 0.06, Color(_ink.r, _ink.g, _ink.b, 0.5), 0.0], [inner, outer, Color(_color.r, _color.g, _color.b, 0.7), -0.003]]:
		var verts := PackedVector3Array()
		var cols := PackedColorArray()
		var idx := PackedInt32Array()
		for i in segs:
			var a := TAU * float(i) / float(segs)
			verts.append(Vector3(cos(a) * layer[0], sin(a) * layer[0], layer[3]))
			verts.append(Vector3(cos(a) * layer[1], sin(a) * layer[1], layer[3]))
			cols.append(layer[2])
			cols.append(layer[2])
		for i in segs:
			var a0 := i * 2
			var b0 := ((i + 1) % segs) * 2
			idx.append_array([a0, a0 + 1, b0 + 1, a0, b0 + 1, b0])
		var arrays := []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = verts
		arrays[Mesh.ARRAY_COLOR] = cols
		arrays[Mesh.ARRAY_INDEX] = idx
		am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


## A long thin needle along +X (ink sliver under a hot core).
func _needle_mesh(length: float, width: float) -> ArrayMesh:
	var am := ArrayMesh.new()
	for layer in [[1.0, 2.0, Color(_ink.r, _ink.g, _ink.b, 0.5), 0.0], [0.92, 1.0, Color(1, 1, 1, 0.8), -0.002]]:
		var l: float = length * layer[0]
		var w: float = width * layer[1]
		var verts := PackedVector3Array([Vector3(0, -w, layer[3]), Vector3(l, 0, layer[3]), Vector3(0, w, layer[3]), Vector3(-l * 0.1, 0, layer[3])])
		var arrays := []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = verts
		arrays[Mesh.ARRAY_COLOR] = PackedColorArray([layer[2], layer[2], layer[2], layer[2]])
		arrays[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 1, 2, 0, 2, 3])
		am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


func step_tick() -> void:
	age += 1
	var life := clampf(float(age) / float(duration), 0.0, 1.0)
	var bill := Basis.IDENTITY
	var screen_dir := Vector2(1, 0)
	if camera != null and camera.is_inside_tree():
		bill = Basis.looking_at(camera.global_position - _origin, Vector3.UP)
		var v := camera.global_transform.basis.inverse() * slash_dir
		screen_dir = Vector2(v.x, v.y).normalized() if Vector2(v.x, v.y).length_squared() > 1e-6 else Vector2(1, 0)
	var slash_angle := atan2(screen_dir.y, screen_dir.x)
	# 1. cross flash: only the first two frames, rotated along the slash
	_flash.visible = age <= 2
	_flash.global_transform = Transform3D(bill * Basis(Vector3(0, 0, 1), slash_angle), _origin)
	# 2. burst: pops to full size in 3 frames, holds, collapses
	var pop := minf(float(age) / 3.0, 1.0) * (1.0 - smoothstep(0.55, 0.9, life))
	_burst.visible = pop > 0.01
	_burst.global_transform = Transform3D(bill * Basis(Vector3(0, 0, 1), slash_angle * 0.5 + 0.2 * life) * Basis.from_scale(Vector3.ONE * maxf(pop, 0.001)), _origin)
	# 3. shockwave ring, tilted to face along the slash direction, expanding and thinning
	var ring_scale := (0.35 + 1.25 * (1.0 - pow(1.0 - life, 2.5))) * (0.6 + 0.3 * strength)
	var up := Vector3.UP if absf(slash_dir.dot(Vector3.UP)) < 0.95 else Vector3.FORWARD
	var ring_basis := Basis.looking_at(slash_dir, up)
	_ring.visible = life < 0.85
	_ring.global_transform = Transform3D(ring_basis * Basis.from_scale(Vector3(ring_scale, ring_scale, 1.0)), _origin)
	# 4. smear needles shooting along the slash
	_streaks.visible = life < 0.7
	if not _streaks.visible:
		return
	_streaks.global_transform = Transform3D(bill, _origin)
	for i in _needles.size():
		var nd := _needles[i]
		var travel := (0.15 + nd.z * 0.9 * life) * (0.6 + 0.3 * strength)
		var rotation := Basis(Vector3.BACK, slash_angle + nd.y)
		var basis_scaled := rotation * Basis.from_scale(Vector3(nd.x * (1.0 - life), 1.0, 1.0))
		_streaks.multimesh.set_instance_transform(i, Transform3D(basis_scaled, rotation.x * travel * impact_scale))
