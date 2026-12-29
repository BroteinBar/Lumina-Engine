# SPDX-License-Identifier: MPL-2.0
class_name LuminaProjectile
extends Node3D
## Cel-shaded ink-outlined anime energy projectile (bolt / arrow / crescent wave) that travels
## deterministically — tick by tick, never by delta time — from the caster's hand / weapon socket
## to the target's chest, with a trailing cel ribbon and an impact burst on the exact arrival
## tick. One instance per target slot, so a multi-target volley stays perfectly synchronized.
##
## The stage spawns it from a choreography `projectiles:` track entry, steps it every tick, and
## listens for `impacted` (fired on the exact impact tick) to emit `hit_frame`, trigger the
## authored reaction on the target(s) and spawn the impact spark.

const TRAIL_SAMPLES := 12

const BODY_SHADER := """
shader_type spatial;
render_mode unshaded, cull_disabled, depth_draw_opaque, shadows_disabled;
uniform vec4 body_color : source_color = vec4(0.6, 0.85, 1.0, 1.0);
uniform vec4 ink_color : source_color = vec4(0.08, 0.06, 0.16, 1.0);
uniform int kind = 0;          // 0 bolt, 1 arrow, 2 crescent
uniform float pulse = 0.0;
uniform int impact_mode = 0;
void fragment() {
	vec2 uv = UV * 2.0 - 1.0;
	float shape = 0.0;
	float core = 0.0;
	float ink = 0.0;
	if (kind == 0) {
		// stretched diamond energy bolt
		float d = abs(uv.x) / 0.32 + abs(uv.y) / 0.95;
		shape = 1.0 - step(1.0, d);
		core = 1.0 - step(0.55, d);
		ink = step(1.0, d) * step(d, 1.25);
	} else if (kind == 1) {
		// slim arrow dart pointing along +Y (travel direction is applied by the stage's aim)
		float d = abs(uv.x) / (0.16 + 0.5 * max(0.0, -uv.y)) + abs(uv.y) / 0.98;
		shape = 1.0 - step(1.0, d);
		core = 1.0 - step(0.5, d);
		ink = step(1.0, d) * step(d, 1.2);
	} else {
		// crescent wave: a band of a ring, thick in the middle, tapering at the horns
		float r = length(uv * vec2(1.0, 0.8) - vec2(0.0, 0.55));
		float band = 1.0 - step(0.16, abs(r - 0.72));
		shape = band * step(0.0, uv.y + 0.2);
		core = (1.0 - step(0.07, abs(r - 0.72))) * step(0.0, uv.y + 0.2);
		ink = band * 0.0;
	}
	if (shape <= 0.0 && ink <= 0.0) {
		discard;
	}
	vec3 rgb = mix(body_color.rgb, vec3(1.0), core * (0.75 + pulse * 0.25));
	rgb = mix(rgb, ink_color.rgb, ink);
	if (impact_mode == 1) {
		rgb = vec3(1.0);
	} else if (impact_mode == 2) {
		rgb = vec3(0.0);
	} else if (impact_mode == 3) {
		rgb = clamp(rgb * vec3(1.6, 0.55, 1.35) + vec3(0.15, 0.0, 0.1), 0.0, 1.0);
	}
	ALBEDO = rgb;
	ALPHA = 1.0;
}
"""

const TRAIL_SHADER := """
shader_type spatial;
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;
uniform vec4 trail_color : source_color = vec4(0.6, 0.85, 1.0, 0.8);
void fragment() {
	ALBEDO = trail_color.rgb;
	ALPHA = trail_color.a * COLOR.a;
}
"""

signal impacted(world_pos: Vector3, target_slot: StringName)

var caster: LuminaActor
var target: LuminaActor
var target_slot: StringName = &""
var kind := "bolt"
var travel_ticks := 16
## Age starts at -1 so the spawn tick is age 0 after the first step: the projectile arrives (and
## `impacted` fires) exactly on launch_tick + travel_ticks, matching expected_events.
var age := -1
var from_pos := Vector3.ZERO
var scale_amount := 1.0
var color := Color(0.6, 0.85, 1.0)

var _camera: Camera3D
var _body: MeshInstance3D
var _body_mat: ShaderMaterial
var _trail: MeshInstance3D
var _trail_mat: ShaderMaterial
var _trail_points: Array = []   # newest last
var _impacted := false          # fires `impacted` exactly once, on the arrival tick


func setup(c: LuminaActor, t: LuminaActor, cfg: Dictionary, cam: Camera3D) -> void:
	caster = c
	target = t
	target_slot = StringName(str(cfg.get("target", "")))
	kind = str(cfg.get("kind", "bolt"))
	travel_ticks = maxi(1, int(cfg.get("travel_ticks", 16)))
	scale_amount = float(cfg.get("scale", 1.0))
	color = LuminaTypes.srgb_color(cfg.get("color", [0.6, 0.85, 1.0, 1.0]))
	_camera = cam
	top_level = true
	from_pos = _socket_pos()
	global_position = from_pos
	# ---- cel body: a camera-facing quad with the kind's ink-outlined shape ----
	_body_mat = ShaderMaterial.new()
	_body_mat.shader = LuminaTypes.shader_from_code(BODY_SHADER)
	_body_mat.set_shader_parameter("body_color", color)
	_body_mat.set_shader_parameter("kind", {"bolt": 0, "arrow": 1, "crescent": 2}.get(kind, 0))
	_body = MeshInstance3D.new()
	_body.material_override = _body_mat
	var q := PlaneMesh.new()
	q.size = Vector2(0.5, 0.5) * scale_amount
	_body.mesh = q
	_body.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_body)
	# ---- trailing cel ribbon ----
	_trail_mat = ShaderMaterial.new()
	_trail_mat.shader = LuminaTypes.shader_from_code(TRAIL_SHADER)
	_trail_mat.set_shader_parameter("trail_color", Color(color.r, color.g, color.b, 0.75))
	_trail = MeshInstance3D.new()
	_trail.material_override = _trail_mat
	_trail.mesh = ArrayMesh.new()
	_trail.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_trail)


## Caster hand / weapon socket: the blade tip when armed, the right hand otherwise.
func _socket_pos() -> Vector3:
	if caster == null or not is_instance_valid(caster):
		return Vector3.ZERO
	if caster.weapon != null:
		return caster.get_socket_world("blade_tip").origin
	if caster.skeleton != null:
		var idx := caster._bones.get("rightHand", -1)
		if idx >= 0:
			return caster.get_bone_world("rightHand").origin
	return caster.get_anchor("chest")


func target_chest() -> Vector3:
	if target != null and is_instance_valid(target):
		return target.get_anchor("chest")
	return from_pos


func step_tick() -> void:
	age += 1
	var x := clampf(float(age) / float(travel_ticks), 0.0, 1.0)
	var to := target_chest()
	var pos := from_pos.lerp(to, x)
	# a slight deterministic arc: bolts float, arrows drop a touch, crescents skim flat
	var arc := 0.28 if kind == "bolt" else (0.12 if kind == "arrow" else 0.05)
	pos.y += arc * sin(PI * x) * (1.0 if kind != "crescent" else 0.4)
	global_position = pos
	# manual billboard: face the camera quad-on every tick (custom shaders get no engine billboarding)
	if _camera != null and is_instance_valid(_camera):
		_body.global_basis = _camera.global_basis
	_body_mat.set_shader_parameter("pulse", 1.0 - x)
	# trail: remember the last N positions, rebuild the ribbon strip every tick
	_trail_points.append(pos)
	if _trail_points.size() > TRAIL_SAMPLES:
		_trail_points.pop_front()
	_rebuild_trail()
	if age >= travel_ticks and not _impacted:
		_impacted = true
		impacted.emit(to, target_slot)


func is_finished() -> bool:
	return age > travel_ticks + 2


func set_impact_mode(mode: int) -> void:
	if _body_mat != null:
		_body_mat.set_shader_parameter("impact_mode", mode)


## Camera-facing ribbon through the stored positions, tapering to the tail.
func _rebuild_trail() -> void:
	if _trail_points.size() < 2:
		return
	var cam_dir := Vector3.ZERO
	if _camera != null and is_instance_valid(_camera):
		cam_dir = -_camera.global_transform.basis.z
	if cam_dir.length_squared() < 1e-6:
		cam_dir = Vector3.FORWARD
	var n := _trail_points.size()
	var verts := PackedVector3Array()
	var cols := PackedColorArray()
	var idx := PackedInt32Array()
	for i in n:
		var p: Vector3 = _trail_points[i]
		var nxt: Vector3 = _trail_points[mini(i + 1, n - 1)]
		var prv: Vector3 = _trail_points[ maxi(i - 1, 0)]
		var tangent := (nxt - prv)
		if tangent.length_squared() < 1e-8:
			tangent = Vector3.RIGHT
		var side := tangent.cross(cam_dir).normalized()
		var w := 0.09 * scale_amount * float(i) / float(n - 1)
		verts.append(p + side * w)
		verts.append(p - side * w)
		var a := float(i) / float(n - 1)
		cols.append(Color(1, 1, 1, a))
		cols.append(Color(1, 1, 1, a))
	for i in range(n - 1):
		var v0 := i * 2
		idx.append(v0)
		idx.append(v0 + 1)
		idx.append(v0 + 2)
		idx.append(v0 + 1)
		idx.append(v0 + 3)
		idx.append(v0 + 2)
	var st := ArrayMesh.new()
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = verts
	arrays[Mesh.ARRAY_COLOR] = cols
	arrays[Mesh.ARRAY_INDEX] = idx
	st.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	_trail.mesh = st