// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Cel contact shadow: a crisp two-tone oval pinned under a fighter (anti-aliased edges, darker
// core), shrinking and fading as the fighter leaves the ground.
render_mode unshaded, blend_mix, depth_draw_never, cull_disabled, shadows_disabled;

uniform vec4 shadow_color : source_color = vec4(0.10, 0.06, 0.20, 0.62);
uniform float strength : hint_range(0.0, 1.0) = 1.0;
uniform float impact_white : hint_range(0.0, 1.0) = 0.0;

void fragment() {
	vec2 p = UV * 2.0 - 1.0;
	float r = length(p);
	float fw = max(fwidth(r), 1e-4);
	float body = 1.0 - smoothstep(0.92 - fw, 0.92 + fw, r);
	float core = 1.0 - smoothstep(0.55 - fw, 0.55 + fw, r);
	if (body < 0.01) {
		discard;
	}
	ALBEDO = mix(shadow_color.rgb * mix(1.0, 0.7, core), vec3(0.0), impact_white);
	ALPHA = body * shadow_color.a * strength * mix(0.75, 1.0, core) * (1.0 - impact_white * 0.0);
}
