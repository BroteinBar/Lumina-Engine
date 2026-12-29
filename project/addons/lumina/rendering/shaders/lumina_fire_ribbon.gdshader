// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Fire torn off a hot blade as it swings (LuminaSlashRibbon, `style: fire`). UV.x is age (0 at the blade now, 1 the oldest),
// UV.y runs across the blade (1 at the tip). Drawn as flame, not as a stroke: white where it has just left the steel, then
// orange, then a deep red that tears into tongues and is gone.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform vec4 ribbon_color : source_color = vec4(1.0, 0.36, 0.05, 1.0);
uniform vec4 edge_color : source_color = vec4(0.62, 0.05, 0.01, 1.0);
uniform vec4 core_color : source_color = vec4(1.0, 0.86, 0.55, 1.0);
uniform float dissolve : hint_range(0.0, 1.0) = 0.0;
uniform float seconds = 0.0;
uniform float core_width = 0.3;
uniform int impact_mode = 0;

float hash12(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * 0.1031);
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.x + p3.y) * p3.z);
}

float noise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(hash12(i), hash12(i + vec2(1, 0)), f.x), mix(hash12(i + vec2(0, 1)), hash12(i + vec2(1, 1)), f.x), f.y);
}

void fragment() {
	float age = UV.x;
	float span = UV.y;
	// long tongues that lie along the swing
	float n = 0.62 * noise(vec2(age * 5.0 - seconds * 5.0, span * 7.0)) + 0.38 * noise(vec2(age * 13.0 - seconds * 9.0, span * 17.0 + 4.0));
	// it burns from the hilt side and the tail inward; the tip's line lives longest
	float life = 1.0 - age * 0.95 - 0.55 * pow(1.0 - span, 1.6) * smoothstep(0.0, 0.25, age) - dissolve * 1.1;
	float left = life - (n - 0.18) * 0.72 * smoothstep(0.0, 0.18, age + dissolve);
	left *= smoothstep(0.0, 0.05, 1.02 - span);
	if (left <= 0.0) {
		discard;
	}
	// white only where it is still touching the steel, and along the line the tip draws
	float hot = smoothstep(0.45, 0.95, left) * (1.0 - smoothstep(0.02, mix(0.10, 0.45, span * span), age));
	vec3 rgb = mix(edge_color.rgb * 1.1, ribbon_color.rgb * 1.9, smoothstep(0.04, 0.30, left));
	rgb = mix(rgb, core_color.rgb * 2.6, hot);
	if (impact_mode == 1) {
		rgb = vec3(1.0);
	} else if (impact_mode == 2) {
		rgb = vec3(0.0);
	}
	ALBEDO = rgb;
	ALPHA = smoothstep(0.0, 0.05, left) * mix(0.82, 1.0, hot);
}
