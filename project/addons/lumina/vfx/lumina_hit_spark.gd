# SPDX-License-Identifier: MPL-2.0
class_name LuminaHitSpark
extends Node3D
## Crisp cel hit effects built from flat polygons: 4-point stars, slash crosses, rings, ground
## shockwaves; `vfx_burst` styles (dust puffs, a rising aura, debris chunks); and simple cel
## projectiles. All motion is a function of the tick and a seeded RNG, so captures repeat exactly.

const GLYPHS := {"disc": 1, "crescent": 2, "slice_burst": 3, "radiance": 4}
const SHADER := "res://addons/lumina/rendering/shaders/lumina_spark.gdshader"

var style := "star"
var duration := 10
var scale_amount := 1.0
var scale_from := 0.72         # of a light: the size it is born with and the one it leaves with, so that one light can take over from another
var scale_to := 1.0
var age := 0
var gesture_actor: LuminaActor
var gesture_side := "right"
var gesture_radius := 0.0
var camera: Camera3D
var velocity := Vector3.ZERO
var travel_from := Vector3.ZERO
var travel_to := Vector3.ZERO
var travel_ticks := 0
var _turns := 0.0
var _ribbon: ImmediateMesh
var _arc := Vector3.ZERO
var _angle := 0.0

var _mat: ShaderMaterial
var _body: MeshInstance3D
var _core: MeshInstance3D
var _particles: Array = []    # [MeshInstance3D, pos, vel, spin]
var follow_actor: LuminaActor
var follow_anchor := "root"
var _origin := Vector3.ZERO
var _offset := Vector3.ZERO


func setup(cfg: Dictionary, world_pos: Vector3, cam: Camera3D, seed_value: int) -> void:
	style = str(cfg.get("style", "star"))
	cfg_dir = cfg.get("dir")
	duration = maxi(1, int(cfg.get("duration", 10)))
	scale_amount = float(cfg.get("scale", 1.0))
	scale_from = float(cfg.get("scale_from", 0.72 * scale_amount))
	scale_to = float(cfg.get("scale_to", scale_amount))
	if cfg.get("dust_palette") is Array and (cfg["dust_palette"] as Array).size() == 3:
		dust_palette = cfg["dust_palette"]
	camera = cam
	top_level = true
	_offset = LuminaTypes.vec3(cfg.get("offset", [0, 0, 0]))
	_origin = world_pos + _offset
	global_position = _origin
	_mat = ShaderMaterial.new()
	_mat.shader = LuminaTypes.shader(SHADER)
	var default_col := [0.95, 0.9, 0.82, 0.85] if style == "dust" else ([0.75, 0.66, 0.55, 1.0] if style == "debris" else [1.0, 0.95, 0.8, 1.0])
	_mat.set_shader_parameter("spark_color", LuminaTypes.srgb_color(cfg.get("color", default_col)))
	_mat.set_shader_parameter("core_color", Color(1, 1, 1, 1))
	match style:
		_ when GLYPHS.has(style):
			_turns = float(cfg.get("spiral_turns", 0.0))
			if _turns != 0.0:
				_ribbon = ImmediateMesh.new()
				var silk := StandardMaterial3D.new()
				silk.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
				silk.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
				silk.vertex_color_use_as_albedo = true
				silk.cull_mode = BaseMaterial3D.CULL_DISABLED
				var trail := _add(_ribbon, silk)
				trail.top_level = true
				trail.global_transform = Transform3D.IDENTITY
			_arc = LuminaTypes.vec3(cfg.get("arc"))
			_angle = deg_to_rad(float(cfg.get("angle_deg", 0.0)))
			var quad := QuadMesh.new()
			quad.size = Vector2.ONE * 2.0
			_body = _add(quad, _mat)
			_mat.set_shader_parameter("glyph", GLYPHS[style])
		"star":
			_body = _add(_star(4, 1.0, 0.18), _mat)
			_core = _add(_star(4, 0.45, 0.08, 1.0), _mat)
		"cross":
			_body = _add(_cross(1.0, 0.12), _mat)
			_core = _add(_cross(0.75, 0.04, 1.0), _mat)
		"ring", "shockwave":
			_body = _add(_ring(0.82, 1.0, 40), _mat)
		"projectile":
			_body = _add(_star(6, 0.35, 0.18), _mat)
			_core = _add(_star(6, 0.18, 0.09, 1.0), _mat)
		_:
			_spawn_particles(seed_value)


func set_travel(from: Vector3, to: Vector3, ticks: int) -> void:
	travel_from = from
	travel_to = to
	travel_ticks = maxi(1, ticks)
	duration = travel_ticks


# World XY spiral, one golden-ratio contraction per quarter turn. Ease the
# last coil into the exact destination. Re-sample by age to keep seeks stable.
func _phase(u: float) -> float:
	return _turns * u * (0.55 + 0.45 * u)


# The wrist traces the same angular phase as the travelling light. Keep
# a wider final loop so it remains readable as the light contracts.
func _conduct(u: float) -> void:
	var a := gesture_actor
	if not is_instance_valid(a) or a.weapon != null or a.grip == null:
		return
	for joint in ["UpperArm", "LowerArm", "Hand"]:
		if not a.has_bone(gesture_side + joint):
			return
	var shoulder := a.get_bone_world(gesture_side + "UpperArm").origin
	var wrist := a.bone_index(gesture_side + "Hand")
	var rotation := a.skeleton.get_bone_pose_rotation(wrist)
	var start := travel_from - travel_to
	var direction := Vector3(start.x, start.y, 0).normalized().rotated(Vector3.BACK, _phase(u) * TAU)
	var sign_x := signf(travel_to.x - travel_from.x)
	var center := Vector3(0.29 * sign_x, 0.10, 0.16 if gesture_side == "right" else -0.16)
	var target := shoulder + center + direction * gesture_radius * (1.0 - 0.47 * u)
	var weight := smoothstep(0.0, 0.17, u) * (1.0 - smoothstep(0.84, 1.0, u))
	a.grip.solve_arm(gesture_side, target, Basis.IDENTITY, weight)
	a.skeleton.set_bone_pose_rotation(wrist, rotation)


func travel_point(u: float) -> Vector3:
	if _turns == 0.0:
		return travel_from.lerp(travel_to, u) + _arc * (4.0 * u * (1.0 - u))
	var phase := _phase(u)
	var radius := pow(1.61803398875, -4.0 * absf(phase)) * (1.0 - smoothstep(0.78, 1.0, u))
	return travel_to + (travel_from - travel_to).rotated(Vector3.BACK, phase * TAU) * radius


func _draw_coil(u: float) -> void:
	_ribbon.clear_surfaces()
	if u <= 0.0:
		return
	var tint: Color = _mat.get_shader_parameter("spark_color")
	_ribbon.surface_begin(Mesh.PRIMITIVE_TRIANGLE_STRIP)
	for i in 33:
		var f := i / 32.0
		var t := lerpf(maxf(0.0, u - 0.72), u, f)
		var pos := travel_point(t)
		var tangent := travel_point(minf(1.0, t + 0.002)) - travel_point(maxf(0.0, t - 0.002))
		var side := Vector3.BACK.cross(tangent).normalized() * scale_amount * 0.078 * f
		tint.a = f * (1.0 - smoothstep(0.77, 1.0, u))
		_ribbon.surface_set_color(tint)
		_ribbon.surface_add_vertex(pos - side)
		_ribbon.surface_set_color(Color(1.0, 1.0, 1.0, tint.a))
		_ribbon.surface_add_vertex(pos + side)
	_ribbon.surface_end()


func set_impact_mode(mode: int) -> void:
	_mat.set_shader_parameter("impact_mode", mode)


func is_finished() -> bool:
	return age >= duration


func _add(mesh: Mesh, mat: Material) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.material_override = mat
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(mi)
	return mi


static func _polygon_mesh(outline: PackedVector2Array, core: float) -> ArrayMesh:
	var verts := PackedVector3Array()
	var cols := PackedColorArray()
	verts.append(Vector3.ZERO)
	cols.append(Color(core, 0, 0))
	for p in outline:
		verts.append(Vector3(p.x, p.y, 0))
		cols.append(Color(core, 0, 0))
	var idx := PackedInt32Array()
	for i in outline.size():
		idx.append_array([0, 1 + i, 1 + (i + 1) % outline.size()])
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = verts
	arrays[Mesh.ARRAY_COLOR] = cols
	arrays[Mesh.ARRAY_INDEX] = idx
	var am := ArrayMesh.new()
	am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


static func _star(points: int, radius: float, inner: float, core := 0.0) -> ArrayMesh:
	var out := PackedVector2Array()
	for i in points * 2:
		var r := radius if i % 2 == 0 else inner
		var a := PI * float(i) / float(points) + PI * 0.5
		out.append(Vector2(cos(a), sin(a)) * r)
	return _polygon_mesh(out, core)


## A flame tongue: a tall, slightly S-bent diamond with a hot core band.
static func _flame(half_width: float, height: float) -> ArrayMesh:
	var out := PackedVector2Array([Vector2(0, -height * 0.15), Vector2(half_width, height * 0.2),
		Vector2(half_width * 0.35, height * 0.6), Vector2(-half_width * 0.1, height), Vector2(-half_width * 0.7, height * 0.45),
		Vector2(-half_width, height * 0.15)])
	return _polygon_mesh(out, 0.0)


static func _cross(length: float, thickness: float, core := 0.0) -> ArrayMesh:
	var am := ArrayMesh.new()
	for ang in [PI * 0.25, -PI * 0.25]:
		var d := Vector2(cos(ang), sin(ang))
		var n := Vector2(-d.y, d.x)
		var pts := PackedVector2Array([d * length, n * thickness, -d * length, -n * thickness])
		var m := _polygon_mesh(pts, core)
		am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, m.surface_get_arrays(0))
	return am


static func _ring(inner: float, outer: float, segs: int) -> ArrayMesh:
	var verts := PackedVector3Array()
	var cols := PackedColorArray()
	var idx := PackedInt32Array()
	for i in segs:
		var a := TAU * float(i) / float(segs)
		var d := Vector3(cos(a), sin(a), 0)
		verts.append(d * inner)
		verts.append(d * outer)
		cols.append(Color(1, 0, 0))
		cols.append(Color(0, 0, 0))
	for i in segs:
		var a0 := i * 2
		var b0 := ((i + 1) % segs) * 2
		idx.append_array([a0, a0 + 1, b0 + 1, a0, b0 + 1, b0])
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = verts
	arrays[Mesh.ARRAY_COLOR] = cols
	arrays[Mesh.ARRAY_INDEX] = idx
	var am := ArrayMesh.new()
	am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


var cfg_dir: Variant = null
var _streak_dir := Vector3.RIGHT
var _streaks: Array = []


## A cel dust puff: an ink rim, a lavender shadow body and a warm-white highlight disc offset
## up-left, all opaque. Layers are nudged toward the camera (-Z once billboarded).
## Dust puff colours: ink rim, body, sunlit top. A stage theme can replace them (`dust:` in
## stage_theme.yaml) so dust matches the set's light — the default is a cool twilight lavender.
const DUST_PALETTE := [Color(0.24, 0.18, 0.32), Color(0.62, 0.56, 0.76), Color(1.0, 0.95, 0.86)]
var dust_palette: Array = DUST_PALETTE


static func _puff(r: float, palette: Array = DUST_PALETTE) -> ArrayMesh:
	var am := ArrayMesh.new()
	# alpha 0.5 carries no transparency here: the spark shader reads it as HDR gain (rgb * a * 2)
	var ink: Color = palette[0]
	var body: Color = palette[1]
	var light: Color = palette[2]
	var layers := [[r * 1.12, Vector2.ZERO, Color(ink.r, ink.g, ink.b, 0.5), 0.0],
		[r, Vector2.ZERO, Color(body.r, body.g, body.b, 0.5), -0.002],
		[r * 0.66, Vector2(-0.22, 0.24) * r, Color(light.r, light.g, light.b, 0.5), -0.004]]
	for l in layers:
		var verts := PackedVector3Array([Vector3((l[1] as Vector2).x, (l[1] as Vector2).y, l[3])])
		var cols := PackedColorArray([l[2]])
		var idx := PackedInt32Array()
		var n := 16
		for i in n:
			var a := TAU * float(i) / float(n)
			verts.append(Vector3((l[1] as Vector2).x + cos(a) * l[0], (l[1] as Vector2).y + sin(a) * l[0], l[3]))
			cols.append(l[2])
			idx.append_array([0, 1 + i, 1 + (i + 1) % n])
		var arrays := []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = verts
		arrays[Mesh.ARRAY_COLOR] = cols
		arrays[Mesh.ARRAY_INDEX] = idx
		am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


## A cel debris shard: an ink-bordered stone triangle.
static func _shard(r: float) -> ArrayMesh:
	var am := ArrayMesh.new()
	for l in [[r * 1.25, Color(0.12, 0.08, 0.16, 0.5), 0.0], [r, Color(0.66, 0.58, 0.62, 0.5), -0.002]]:
		var k: float = l[0]
		var verts := PackedVector3Array([Vector3(0, k, l[2]), Vector3(-k * 0.8, -k * 0.6, l[2]), Vector3(k * 0.9, -k * 0.4, l[2])])
		var arrays := []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = verts
		arrays[Mesh.ARRAY_COLOR] = PackedColorArray([l[1], l[1], l[1]])
		arrays[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 1, 2])
		am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


## A tapered ground speed-streak (flat on the floor), pointing along `dir`.
static func _streak(length: float, width: float) -> ArrayMesh:
	var verts := PackedVector3Array([Vector3(0, 0, -width), Vector3(length, 0, 0), Vector3(0, 0, width), Vector3(-length * 0.15, 0, 0)])
	var cols := PackedColorArray([Color(1.0, 0.95, 0.86, 0.5), Color(1.0, 0.95, 0.86, 0.5), Color(1.0, 0.95, 0.86, 0.5), Color(1.0, 0.95, 0.86, 0.5)])
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = verts
	arrays[Mesh.ARRAY_COLOR] = cols
	arrays[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 1, 2, 0, 2, 3])
	var am := ArrayMesh.new()
	am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return am


func _spawn_particles(seed_value: int) -> void:
	var rng := RandomNumberGenerator.new()
	rng.seed = seed_value
	var count := 0 if style == "dust_wave" else (14 if style == "dust" else (14 if style == "debris" else 12))
	if style == "dust_wave":
		_mat.set_shader_parameter("vertex_color_mode", true)
		for i in 18:
			var ang := TAU * float(i) / 18.0 + rng.randf_range(-0.1, 0.1)
			var mi := _add(_puff(0.16 * rng.randf_range(0.8, 1.3), dust_palette), _mat)
			var dirv := Vector3(cos(ang), 0.0, sin(ang))
			_particles.append([mi, dirv * 0.2 * scale_amount + Vector3(0, 0.08, 0), dirv * 0.06 * scale_amount + Vector3(0, 0.004, 0), 0.0])
		for i in 6:
			var ang2 := rng.randf_range(0.0, TAU)
			var mi2 := _add(_shard(0.05 * rng.randf_range(0.7, 1.3)), _mat)
			_particles.append([mi2, Vector3(0, 0.05, 0), Vector3(cos(ang2) * 0.045, rng.randf_range(0.06, 0.11), sin(ang2) * 0.045) * scale_amount, rng.randf_range(-0.4, 0.4)])
		return
	if style == "dust":
		_mat.set_shader_parameter("vertex_color_mode", true)
		_streak_dir = LuminaTypes.vec3(cfg_dir, Vector3.RIGHT)
	for i in count:
		var shape: ArrayMesh
		match style:
			"dust":
				shape = _puff(0.17 * rng.randf_range(0.8, 1.25), dust_palette)
			"aura":
				shape = _flame(0.06, 0.34)            # tall flame tongue
			_:
				shape = _star(3, 0.06, 0.05)          # debris chip
		var mi := _add(shape, _mat)
		var ang := rng.randf_range(0.0, TAU)
		var pos := Vector3(cos(ang) * 0.15, 0.05, sin(ang) * 0.15) * scale_amount
		var vel := Vector3(cos(ang) * rng.randf_range(0.01, 0.03), rng.randf_range(0.0, 0.015), sin(ang) * rng.randf_range(0.01, 0.03))
		if style == "aura":
			pos = Vector3(cos(ang) * 0.45, rng.randf_range(0.0, 1.4), sin(ang) * 0.45) * scale_amount
			vel = Vector3(0, rng.randf_range(0.01, 0.03), 0)
		elif style == "debris":
			vel = Vector3(cos(ang) * rng.randf_range(0.02, 0.05), rng.randf_range(0.04, 0.09), sin(ang) * rng.randf_range(0.02, 0.05))
		_particles.append([mi, pos, vel * scale_amount, rng.randf_range(-0.3, 0.3)])
	if style == "dust":
		for k in 4:
			var st := _add(_streak(rng.randf_range(0.45, 0.8) * scale_amount, 0.025 * scale_amount), _mat)
			_streaks.append([st, Vector3(rng.randf_range(-0.2, 0.2), 0.02 + 0.004 * k, rng.randf_range(-0.25, 0.25)) * scale_amount])


func step_tick() -> void:
	if is_instance_valid(follow_actor):
		_origin = follow_actor.get_anchor(follow_anchor) + _offset
		global_position = _origin
	age += 1
	var life := clampf(float(age) / float(duration), 0.0, 1.0)
	for st in _streaks:
		# streaks shoot out behind the dash and thin away
		var k := 1.0 - smoothstep(0.35, 0.8, life)
		var yaw := atan2(-_streak_dir.z, _streak_dir.x)
		(st[0] as MeshInstance3D).transform = Transform3D(Basis(Vector3.UP, yaw + PI) * Basis.from_scale(Vector3(0.4 + 1.2 * minf(life * 3.0, 1.0), 1.0, maxf(k, 0.001))), st[1])
	_mat.set_shader_parameter("life", life)
	# cel timing: full strength, then one stepped half-tone beat before vanishing (no grey fade);
	# dust stays opaque and shrinks away instead
	_mat.set_shader_parameter("opacity", 1.0 if (life < 0.7 or style in ["dust", "dust_wave"]) else 0.5)
	var face_cam := camera != null and camera.is_inside_tree()
	if GLYPHS.has(style):
		var u := clampf(float(age - 1) / maxf(1.0, duration - 1), 0.0, 1.0)
		if travel_ticks > 0:
			global_position = travel_point(u)
			if _ribbon != null:
				_draw_coil(u)
				if gesture_radius > 0.0:
					_conduct(u)
		var frame := camera.global_basis.orthonormalized() if face_cam else Basis.IDENTITY
		var size := lerpf(lerpf(scale_from, scale_amount, smoothstep(0.0, 0.3, u)), scale_to, smoothstep(0.6, 1.0, u))
		global_basis = frame * Basis(Vector3.BACK, _angle) * Basis.from_scale(Vector3.ONE * maxf(size, 0.001))
		_mat.set_shader_parameter("opacity", 1.0)
		return
	if travel_ticks > 0:
		global_position = travel_from.lerp(travel_to, life)
	if _body != null:
		var grow := scale_amount * (0.35 + 0.65 * (1.0 - pow(1.0 - life, 3.0)))
		if style == "shockwave":
			global_transform = Transform3D(Basis(Vector3.RIGHT, -PI * 0.5).scaled(Vector3.ONE * grow * 0.8), _origin + Vector3(0, 0.03, 0))
		else:
			var b := Basis.IDENTITY
			if face_cam:
				b = Basis.looking_at(camera.global_position - global_position, Vector3.UP)
			var spin := 0.25 * life if style == "star" else 0.0
			global_transform = Transform3D(b * Basis(Vector3(0, 0, 1), spin) * Basis.from_scale(Vector3.ONE * grow), global_position)
		if style == "ring":
			global_transform = global_transform.scaled_local(Vector3.ONE * 0.55)
	for p in _particles:
		var mi: MeshInstance3D = p[0]
		p[1] = (p[1] as Vector3) + (p[2] as Vector3)
		if style == "debris":
			p[2] = (p[2] as Vector3) + Vector3(0, -0.006, 0)
		if style == "dust_wave":
			p[2] = (p[2] as Vector3) * 0.94 + Vector3(0, -0.004, 0)
			if (p[1] as Vector3).y < 0.03:
				p[1] = Vector3((p[1] as Vector3).x, 0.03, (p[1] as Vector3).z)
		var b2 := Basis.IDENTITY
		if face_cam:
			var to_cam: Vector3 = camera.global_position - (global_position + (p[1] as Vector3))
			if style == "aura":
				to_cam.y = 0.0
			if to_cam.length_squared() > 1e-8:
				b2 = Basis.looking_at(to_cam, Vector3.UP)
		if style == "aura":
			mi.transform = Transform3D(b2 * Basis.from_scale(Vector3.ONE * scale_amount * (1.0 - 0.6 * life)), p[1])
			continue
		var s := scale_amount * (0.6 + life * 0.2)
		if style == "dust" or style == "dust_wave":
			# pop in over the first 20%, swell, then shrink to nothing
			# a bigger wave spreads wider (velocity scales linearly) but each puff only grows with
			# sqrt(scale), so a finisher's ring stays a ring of puffs instead of one dark blanket
			var ps := scale_amount if style == "dust" else sqrt(scale_amount)
			s = ps * (minf(life / 0.2, 1.0) * (1.0 + 0.6 * life) * (1.0 - smoothstep(0.6, 1.0, life)))
		mi.transform = Transform3D(b2 * Basis(Vector3(0, 0, 1), float(p[3]) * age) * Basis.from_scale(Vector3.ONE * s), p[1])
