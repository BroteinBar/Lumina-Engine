# SPDX-License-Identifier: MPL-2.0
class_name LuminaGroundDecal
extends Node3D
## FX system ground decal (`type: decal` vfx entries): an ink crack web, a cel scorch blot a rune
## ring or a burning line lying on the floor under an anchor (default the target's root).
##
## cfg: style (crack | scorch | rune_ring | line | shadow), at (anchor), radius (m), ink_color, glow_color, glow
## (0..2), grow_ticks (reveal outward), duration (ticks alive), fade_ticks (stepped dissolve at the
## end), spin (radians per tick, rune ring), follow (default false: true keeps it under a moving
## actor, as a buff's rune ring should; cracks and scorches stay where they struck). Every frame is
## a function of the integer age; `seed` (from the stage's stable hash of spec id + tick) varies the
## crack layout per use, deterministically.
##
## A `line` is drawn from the anchor + `offset` over `reach` ([forward, depth] metres), `width` metres wide, along its length in
## `grow_ticks`; it cools as it lies there, and `flare_at` is the tick of its life at which it blazes up again.

## A `shadow` is a pool of dark with a restless edge. `path: [[tick, forward, depth], ...]` moves any decal over the floor, in
## metres from the anchor; it stretches the way it runs.

const SHADER := "res://addons/lumina/rendering/shaders/lumina_ground_decal.gdshader"
const STYLES := {"crack": 0, "scorch": 1, "rune_ring": 2, "line": 3, "shadow": 4}

var duration := 60
var grow_ticks := 5
var fade_ticks := 14
var spin := 0.0
var flare_at := -1
var age := -1
var _follow: LuminaActor
var _path: Array = []
var _from := Vector3.ZERO
var _mat: ShaderMaterial
var _quad: MeshInstance3D


func setup(cfg: Dictionary, world_pos: Vector3, seed_value: int, actor: LuminaActor = null) -> void:
	duration = maxi(1, int(cfg.get("duration", 60)))
	grow_ticks = maxi(1, int(cfg.get("grow_ticks", 5)))
	fade_ticks = clampi(int(cfg.get("fade_ticks", 14)), 1, duration)
	spin = float(cfg.get("spin", 0.0))
	if bool(cfg.get("follow", false)) and actor != null:
		_follow = actor
	var off: Array = cfg.get("offset", [0, 0, 0])
	world_pos += Vector3(float(off[0]), 0.0, float(off[2]))
	var radius := float(cfg.get("radius", 1.2))
	top_level = true
	_mat = ShaderMaterial.new()
	_mat.shader = LuminaTypes.shader(SHADER)
	_mat.set_shader_parameter("style", int(STYLES.get(str(cfg.get("style", "crack")), 0)))
	_mat.set_shader_parameter("ink_color", LuminaTypes.srgb_color(cfg.get("ink_color", [0.07, 0.05, 0.1, 1.0])))
	_mat.set_shader_parameter("glow_color", LuminaTypes.srgb_color(cfg.get("glow_color", cfg.get("color", [1.0, 0.55, 0.25, 1.0]))))
	_mat.set_shader_parameter("glow", float(cfg.get("glow", 0.0)))
	LuminaRecolor.colour(_mat, cfg.get("recolor", {}), LuminaRecolor.LINE)
	_mat.set_shader_parameter("seed", float(seed_value % 997) * 0.37)
	# decals draw before other VFX (dust, bursts) so those always read on top of the ground
	_mat.render_priority = -1
	_quad = MeshInstance3D.new()
	var pm := PlaneMesh.new()
	pm.size = Vector2.ONE * radius * 2.0
	if cfg.has("reach"):
		var way := Vector3(float(cfg["reach"][0]), 0.0, float(cfg["reach"][1]))
		world_pos += way * 0.5
		pm.size = Vector2(way.length() + 0.3, float(cfg.get("width", 0.5)))     # the ends taper past the two points
		_quad.rotation.y = -atan2(way.z, way.x)
		_mat.set_shader_parameter("aspect", pm.size.x / pm.size.y)
	flare_at = int(cfg.get("flare_at", -1))
	_path = cfg.get("path", [])
	_from = world_pos
	_quad.mesh = pm
	_quad.material_override = _mat
	_quad.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_quad)
	global_position = Vector3(world_pos.x, 0.02, world_pos.z)
	step_tick()


func step_tick() -> void:
	age += 1
	var t := float(age)
	# reveal: a fast ease-out (cracks shoot out), then hold; fade in 3 hard cel steps at the end
	var g := 1.0 - pow(1.0 - clampf(t / float(grow_ticks), 0.0, 1.0), 3.0)
	var left := float(duration - age)
	var fade := clampf(left / float(fade_ticks), 0.0, 1.0)
	fade = ceilf(fade * 3.0) / 3.0
	_mat.set_shader_parameter("grow", g)
	_mat.set_shader_parameter("seconds", t / 60.0)
	_mat.set_shader_parameter("flare", 0.0 if flare_at < 0 else smoothstep(float(flare_at) - 6.0, float(flare_at), t))
	_mat.set_shader_parameter("opacity", fade)
	_mat.set_shader_parameter("rotation", spin * t)
	if not _path.is_empty():
		var here := _on_path(t)
		var way := here - _on_path(t - 1.0)
		global_position = Vector3(_from.x + here.x, 0.02, _from.z + here.z)
		var fast := clampf(way.length() / 0.12, 0.0, 1.0)
		if way.length() > 1e-4:
			_quad.rotation.y = -atan2(way.z, way.x)
		_quad.scale = Vector3(1.0 + 0.9 * fast, 1.0, 1.0 - 0.35 * fast)
	elif _follow != null and is_instance_valid(_follow):
		var p := _follow.global_position
		global_position = Vector3(p.x, 0.02, p.z)


## Where it is on its way at an age, as a smooth curve through the points.
func _on_path(at: float) -> Vector3:
	var last := _path.size() - 1
	var k := 0
	while k < last - 1 and at > float(_path[k + 1][0]):
		k += 1
	if last < 1:
		return Vector3(float(_path[0][1]), 0, float(_path[0][2]))
	var p := func(i: int) -> Vector3:
		var q: Array = _path[clampi(i, 0, last)]
		return Vector3(float(q[1]), 0, float(q[2]))
	var u := clampf((at - float(_path[k][0])) / maxf(1.0, float(_path[k + 1][0]) - float(_path[k][0])), 0.0, 1.0)
	return (p.call(k) as Vector3).cubic_interpolate(p.call(k + 1), p.call(k - 1), p.call(k + 2), u)


func is_finished() -> bool:
	return age >= duration


func set_impact_mode(mode: int) -> void:
	if _mat != null:
		_mat.set_shader_parameter("impact_mode", mode)
