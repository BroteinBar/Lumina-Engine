# SPDX-License-Identifier: MPL-2.0
class_name LuminaSlashRibbon
extends MeshInstance3D
## Swept weapon-slash ribbon. While active it samples the weapon's `blade_base` -> `blade_tip`
## segment every tick, and rebuilds a ribbon through the samples with Catmull-Rom subdivision so a
## 12 fps stepped swing still leaves a smooth arc. The band covers `width` metres back from the tip.
## After `duration` ticks it stops recording and dissolves over `dissolve_ticks`.
##
## `style: fire` draws it as flame torn off a hot blade instead of as a brush stroke; `hand: left` follows a pair's second blade.
##
## `trail_mode` is the continuous blade trail (weapon track `blade_trail: true`): it keeps only the
## last `trail_samples` ticks and fades when switched off.

const SHADER := "res://addons/lumina/rendering/shaders/lumina_slash_ribbon.gdshader"
const FIRE_SHADER := "res://addons/lumina/rendering/shaders/lumina_fire_ribbon.gdshader"
const SUBDIV := 4

var actor: LuminaActor
var width := 0.35
var duration := 10
var dissolve_ticks := 6
var trail_mode := false
var hand := "right"                                     # "left": the pair's second blade
var _timed := true                                      # a trail told how long to last stops by itself
var trail_samples := 14
var recording := true
## When true the stage feeds samples (add_sample) from the continuous, un-stepped pose, so the arc is
## smooth even while the body animates on 12 fps holds.
var external_sampling := false
var age := 0

var _samples: Array = []    # Array of [base: Vector3, tip: Vector3]
var _mat: ShaderMaterial
var _fade := 0


func setup(a: LuminaActor, cfg: Dictionary) -> void:
	actor = a
	width = float(cfg.get("width", 0.35))
	duration = int(cfg.get("duration", 10))
	dissolve_ticks = maxi(1, int(cfg.get("dissolve_ticks", 6)))
	trail_mode = bool(cfg.get("trail_mode", false))
	trail_samples = int(cfg.get("trail_samples", trail_samples))
	hand = str(cfg.get("hand", "right"))
	_timed = not trail_mode or cfg.has("duration")
	_mat = ShaderMaterial.new()
	_mat.shader = LuminaTypes.shader(FIRE_SHADER if str(cfg.get("style", "")) == "fire" else SHADER)
	var usual := {"color": [0.75, 0.92, 1.0, 1.0], "edge_color": [0.35, 0.6, 1.0, 1.0], "core_color": [1.0, 1.0, 1.0, 1.0]}
	if str(cfg.get("style", "")) == "fire":
		usual = {"color": [1.0, 0.42, 0.06, 1.0], "edge_color": [0.80, 0.10, 0.02, 1.0], "core_color": [1.0, 0.88, 0.58, 1.0]}
	_mat.set_shader_parameter("ribbon_color", LuminaTypes.srgb_color(cfg.get("color", usual["color"])))
	_mat.set_shader_parameter("edge_color", LuminaTypes.srgb_color(cfg.get("edge_color", usual["edge_color"])))
	_mat.set_shader_parameter("core_color", LuminaTypes.srgb_color(cfg.get("core_color", usual["core_color"])))
	if str(cfg.get("style", "")) == "fire":
		LuminaRecolor.colour(_mat, cfg.get("recolor", {}), LuminaRecolor.RIBBON)
	_mat.set_shader_parameter("core_width", 0.22 if trail_mode else 0.3)
	material_override = _mat
	cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	top_level = true
	mesh = ArrayMesh.new()


func set_impact_mode(mode: int) -> void:
	if _mat != null:
		_mat.set_shader_parameter("impact_mode", mode)


func stop() -> void:
	recording = false


func is_finished() -> bool:
	return not recording and _fade >= dissolve_ticks


func add_sample(base: Vector3, tip: Vector3) -> void:
	if not recording:
		return
	var span := tip - base
	var len := span.length()
	if len > 1e-5:
		base = tip - span / len * minf(width, len)
	if not _samples.is_empty() and (_samples[_samples.size() - 1][1] as Vector3).distance_to(tip) < 0.01:
		_samples[_samples.size() - 1] = [base, tip]
		return
	_samples.append([base, tip])
	if trail_mode and _samples.size() > trail_samples:
		_samples.pop_front()


func step_tick() -> void:
	age += 1
	if recording and actor != null and is_instance_valid(actor) and actor.weapon != null:
		if not external_sampling:
			add_sample(actor.get_socket_world("blade_base").origin, actor.get_socket_world("blade_tip").origin)
		if _timed and age >= duration:
			recording = false
	elif not recording:
		_fade += 1
		if trail_mode and not _samples.is_empty():
			_samples.pop_front()
	_mat.set_shader_parameter("seconds", age / 60.0)
	_mat.set_shader_parameter("dissolve", clampf(float(_fade) / float(dissolve_ticks), 0.0, 1.0))
	_rebuild()


static func _catmull(p0: Vector3, p1: Vector3, p2: Vector3, p3: Vector3, t: float) -> Vector3:
	var t2 := t * t
	var t3 := t2 * t
	return 0.5 * ((2.0 * p1) + (-p0 + p2) * t + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2 + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3)


func _rebuild() -> void:
	var am := mesh as ArrayMesh
	am.clear_surfaces()
	var n := _samples.size()
	if n < 2:
		return
	var bases := PackedVector3Array()
	var tips := PackedVector3Array()
	for i in range(n - 1):
		var i0 := maxi(i - 1, 0)
		var i3 := mini(i + 2, n - 1)
		for s in SUBDIV:
			var t := float(s) / float(SUBDIV)
			bases.append(_catmull(_samples[i0][0], _samples[i][0], _samples[i + 1][0], _samples[i3][0], t))
			tips.append(_catmull(_samples[i0][1], _samples[i][1], _samples[i + 1][1], _samples[i3][1], t))
	bases.append(_samples[n - 1][0])
	tips.append(_samples[n - 1][1])
	var m := bases.size()
	var verts := PackedVector3Array()
	var uvs := PackedVector2Array()
	var idx := PackedInt32Array()
	for k in m:
		var a := 1.0 - float(k) / float(m - 1)   # 0 = newest (at the blade), 1 = oldest
		verts.append(bases[k])
		uvs.append(Vector2(a, 0.0))
		verts.append(tips[k])
		uvs.append(Vector2(a, 1.0))
	for k in m - 1:
		var b := k * 2
		idx.append_array([b, b + 1, b + 3, b, b + 3, b + 2])
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = verts
	arrays[Mesh.ARRAY_TEX_UV] = uvs
	arrays[Mesh.ARRAY_INDEX] = idx
	am.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
