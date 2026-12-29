# SPDX-License-Identifier: MPL-2.0
class_name LuminaEclipse
extends MeshInstance3D
## `type: eclipse`: a dark disc slides over the sun far behind the fight, and a burning ring is left round it.
## place [x, y, z] (metres from the middle of the stage; z is negative, away from the viewer), size (of the disc), cover_ticks (until
## the sun is hidden; 1: hidden already, for a shot that cuts to it), open_ticks (0: stays; else the disc leaves again in the last ticks), color (the ring), sun_color, duration.
## goes_out (the ring gutters and dies in the last ticks), flares (it bursts alight in the first ones). `recolor` colours the ring. A pure function of its age.

const CODE := """
shader_type spatial;
render_mode unshaded, blend_mix, depth_draw_never, cull_disabled, shadows_disabled, fog_disabled;
uniform vec3 ring_color = vec3(1.2, 0.35, 2.6);
uniform vec3 ring_core = vec3(3.0, 2.2, 3.6);
uniform vec3 sun_color = vec3(2.6, 1.9, 1.2);
uniform float cover = 0.0;      // 0 the bare sun, 1 hidden
uniform float leaving = 0.0;
uniform float shown = 1.0;
uniform float lit = 1.0;        // the ring: 0 out, 1 burning, above 1 flaring
uniform float seconds = 0.0;
uniform float impact_white = 0.0;
float h(float n) { return fract(sin(n * 127.1) * 43758.5); }
float n1(float x) { float i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f); return mix(h(i), h(i + 1.0), f); }
void vertex() {
	// always turned to the viewer
	MODELVIEW_MATRIX = VIEW_MATRIX * mat4(INV_VIEW_MATRIX[0], INV_VIEW_MATRIX[1], INV_VIEW_MATRIX[2], MODEL_MATRIX[3]);
}
void fragment() {
	vec2 p = (UV - 0.5) * 6.0;                  // the sun has radius 1
	float r = length(p), a = atan(p.y, p.x);
	float sun = 1.0 - smoothstep(0.97, 1.0, r);
	vec2 m = p - vec2(-(1.0 - cover) * 2.25 + leaving * 2.25, (1.0 - cover) * 0.5 - leaving * 0.5);
	float moon = 1.0 - smoothstep(1.02, 1.045, length(m));
	float full = smoothstep(0.75, 1.0, cover) * (1.0 - smoothstep(0.0, 0.25, leaving));
	// the ring: tongues of light that crawl round
	float t = 0.55 * n1(a * 6.0 + 20.0 + seconds * 0.5) + 0.45 * n1(a * 17.0 + 60.0 - seconds * 0.9);
	float seam = abs(abs(a) - PI) < 0.35 ? smoothstep(0.0, 0.35, abs(abs(a) - PI)) : 1.0;
	t = mix(0.5, t, seam);
	float ring = exp(-max(r - 1.03, 0.0) * mix(5.2, 1.7, t)) * step(1.0, r) * full;
	float reach = clamp(lit, 0.0, 1.0);
	ring = pow(ring, mix(2.6, 1.0, reach)) * lit;
	float thin = exp(-abs(r - 1.04) * 26.0) * full * lit * lit;
	float glow = exp(-max(r - 1.0, 0.0) * 1.6) * (1.0 - full) * (1.0 - 0.7 * cover) * 0.55;
	vec3 c = sun_color * max(sun, glow);
	float alpha = max(sun, glow);
	c = mix(c, vec3(0.0), moon * max(sun, full));
	// the disc is only seen against the sun, or inside its own ring
	alpha = max(alpha * (1.0 - moon * (1.0 - sun)), moon * max(sun, full));
	c = mix(c, ring_color * (0.4 + ring), clamp(ring * 1.2, 0.0, 1.0) * (1.0 - moon));
	c += ring_core * thin;
	alpha = max(alpha, clamp(ring * 1.1 + thin, 0.0, 1.0));
	ALBEDO = mix(c, vec3(1.0), impact_white);
	ALPHA = clamp(alpha, 0.0, 1.0) * shown * (1.0 - impact_white) * (1.0 - smoothstep(2.6, 3.0, r));
}
"""

var age := -1
var duration := 120
var cover_ticks := 40
var open_ticks := 0
var goes_out := 0
var flares := 0
var _mat: ShaderMaterial


func setup(cfg: Dictionary) -> void:
	duration = maxi(2, int(cfg.get("duration", 120)))
	cover_ticks = maxi(1, int(cfg.get("cover_ticks", 40)))
	open_ticks = int(cfg.get("open_ticks", 0))
	goes_out = int(cfg.get("goes_out", 0))
	flares = int(cfg.get("flares", 0))
	var size := float(cfg.get("size", 9.0))
	var q := QuadMesh.new()
	q.size = Vector2.ONE * size * 3.0
	mesh = q
	_mat = ShaderMaterial.new()
	_mat.shader = LuminaTypes.shader_from_code(CODE)
	_mat.render_priority = -1                                   # over the painted sky, behind everything that fights
	var c := LuminaTypes.linear_color(cfg.get("color", [1.2, 0.35, 2.6]))
	_mat.set_shader_parameter("ring_color", Vector3(c.r, c.g, c.b))
	var s := LuminaTypes.linear_color(cfg.get("sun_color", [2.6, 1.9, 1.2]))
	_mat.set_shader_parameter("sun_color", Vector3(s.r, s.g, s.b))
	LuminaRecolor.colour(_mat, cfg.get("recolor", {}), {"ring_color": ["edge", 1.6], "ring_core": ["core", 1.3]})
	material_override = _mat
	cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	extra_cull_margin = 50.0
	top_level = true
	global_position = LuminaTypes.vec3(cfg.get("place", [3.0, 5.0, -34.0]))
	step_tick()


func step_tick() -> void:
	age += 1
	var left := float(duration - age)
	_mat.set_shader_parameter("cover", LuminaTypes.ease("ease_in_out", clampf(float(age) / cover_ticks, 0.0, 1.0)))
	_mat.set_shader_parameter("leaving", LuminaTypes.ease("ease_in", clampf(1.0 - left / open_ticks, 0.0, 1.0)) if open_ticks > 0 else 0.0)
	_mat.set_shader_parameter("shown", (clampf(float(age) / 8.0, 0.0, 1.0) if cover_ticks > 1 else 1.0) * (clampf(left / 10.0, 0.0, 1.0) if open_ticks > 0 else 1.0))
	_mat.set_shader_parameter("seconds", age / 60.0)
	var lit := 1.0
	if flares > 0:                                              # past full, then settling
		var u := float(age) / flares
		lit = smoothstep(0.0, 1.0, u) + 1.1 * exp(-3.2 * maxf(u - 1.0, 0.0)) * smoothstep(0.5, 1.0, u)
	if goes_out > 0 and left < goes_out:                        # one last flicker, then nothing
		var v := 1.0 - left / goes_out
		lit = maxf(0.0, (1.0 - smoothstep(0.0, 0.8, v)) * (0.72 + 0.28 * sin(v * 26.0)))
	_mat.set_shader_parameter("lit", lit)


func is_finished() -> bool:
	return age >= duration


func set_impact_mode(mode: int) -> void:
	_mat.set_shader_parameter("impact_white", 1.0 if mode == LuminaTypes.ImpactMode.BW_INK else 0.0)
