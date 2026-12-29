// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Cel anime brush arc for weapon slashes. The ribbon mesh (LuminaSlashRibbon) carries
// UV.x = age along the swing (0 at the blade now, 1 at the oldest sample) and
// UV.y = across the blade (0 toward the hilt, 1 at the tip). The brush is drawn in hard bands —
// body colour, a bright core hugging the tip edge, an edge colour on the outer rim — with a
// crescent taper toward the tail and a stepped, streaky dissolve, never a soft glow.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform vec4 ribbon_color : source_color = vec4(0.75, 0.92, 1.0, 1.0);
uniform vec4 edge_color : source_color = vec4(0.35, 0.6, 1.0, 1.0);
uniform vec4 core_color : source_color = vec4(1.0, 1.0, 1.0, 1.0);
uniform float progress : hint_range(0.0, 1.0) = 1.0;
uniform float dissolve : hint_range(0.0, 1.0) = 0.0;
uniform float core_width : hint_range(0.0, 1.0) = 0.28;
uniform float intensity = 1.0;
// HDR boost of the bright core: > 1.05 crosses the stage's glow threshold, so the core blooms
uniform float core_intensity = 1.45;
uniform int impact_mode = 0;

float hash12(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * 0.1031);
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.x + p3.y) * p3.z);
}

void fragment() {
	float age = UV.x;
	float span = UV.y;
	float taper = 0.85 * pow(age, 1.4);
	float body = step(taper, span) * step(age, progress);
	float streak = hash12(vec2(floor(span * 9.0), 3.0));
	float gone = step(1.0 - dissolve, mix(streak, age, 0.6));
	body *= 1.0 - gone;
	if (body < 0.5) {
		discard;
	}
	float core = step(1.0 - core_width * (1.0 - age), span);
	float edge = step(0.94, span) + step(span, taper + 0.06) * step(0.02, age);
	vec4 c = ribbon_color;
	c = mix(c, edge_color, clamp(edge, 0.0, 1.0));
	c = mix(c, core_color, core);
	float fade = 1.0 - step(0.78, age) * 0.35;
	vec3 rgb = c.rgb * intensity * mix(1.0, core_intensity, core);
	if (impact_mode == 1) {
		rgb = vec3(1.0);
	} else if (impact_mode == 2) {
		rgb = vec3(0.0);
	}
	ALBEDO = rgb;
	ALPHA = c.a * fade;
}
