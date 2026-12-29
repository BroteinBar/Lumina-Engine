// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Lumina cel anime crescent slash (LuminaSlashArc). The mesh is a crescent lying in the weapon's
// swing plane: UV.x runs from the tail (0) to the leading head (1), UV.y from the inner edge (0) to
// the outer edge (1). Painted like a hand-inked brush stroke:
// * a dark saturated ink contour along the outer rim (and a thinner one on the inner edge);
// * a chromatic body band grading from `color` to `edge_color` toward the inside;
// * a white-hot leading edge just inside the outer ink, HDR (> 1) so only it blooms;
// * streaky brush erosion (stepped, never soft) and trailing streak gaps;
// * a tail-first dissolve over the arc's last ticks.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform vec4 color : source_color = vec4(0.62, 0.86, 1.0, 1.0);
uniform vec4 edge_color : source_color = vec4(0.22, 0.42, 1.0, 1.0);
uniform vec4 ink_color : source_color = vec4(0.05, 0.08, 0.28, 1.0);
uniform vec4 hot_color : source_color = vec4(1.0, 1.0, 1.0, 1.0);
uniform float hot_intensity = 1.8;
uniform float dissolve : hint_range(0.0, 1.0) = 0.0;
uniform float seed = 0.0;
uniform int impact_mode = 0;

float hash12(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * 0.1031);
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.x + p3.y) * p3.z);
}

float vnoise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(hash12(i), hash12(i + vec2(1, 0)), f.x), mix(hash12(i + vec2(0, 1)), hash12(i + vec2(1, 1)), f.x), f.y);
}

void fragment() {
	float u = UV.x;
	float v = UV.y;
	// brush streaks: noise stretched along the stroke, sharper toward the tail
	float streak = vnoise(vec2(u * 3.0 + seed, v * 26.0)) * 0.7 + vnoise(vec2(u * 9.0, v * 60.0 + seed)) * 0.3;
	float erosion = (1.0 - u) * 0.75 + dissolve * 1.2;
	float keep = step(erosion * 0.85, streak + v * 0.35);
	// trailing streak gaps in the tail third
	keep *= 1.0 - step(0.62, streak) * step(u, 0.3) * step(v, 0.8);
	if (keep < 0.5) {
		discard;
	}
	float fw = max(fwidth(v), 1e-4);
	float outer_ink = smoothstep(0.9 - fw, 0.9 + fw, v);
	float inner_ink = 1.0 - smoothstep(0.05 - fw, 0.05 + fw, v);
	float hot = smoothstep(0.66 - fw, 0.66 + fw, v) * (1.0 - outer_ink) * smoothstep(0.35, 0.8, u);
	vec3 body = mix(edge_color.rgb, color.rgb, smoothstep(0.1, 0.7, v));
	vec3 rgb = body;
	rgb = mix(rgb, hot_color.rgb * hot_intensity, hot);
	rgb = mix(rgb, ink_color.rgb, max(outer_ink, inner_ink * 0.85));
	if (impact_mode == 1) {
		rgb = vec3(1.0) - step(0.5, max(outer_ink, inner_ink)) * vec3(1.0);
	} else if (impact_mode == 2) {
		rgb = vec3(0.0);
	}
	ALBEDO = rgb;
	ALPHA = 1.0;
}
