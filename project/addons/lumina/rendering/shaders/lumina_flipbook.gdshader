// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// FX system flipbook: one frame of a cel sprite sheet (cols x rows atlas) on a quad. The sheets are
// drawn as light shapes with dark ink edges, so `tint` colours the body while the ink stays ink;
// `glow` > 0 pushes the light parts above 1.0 so only they bloom (the stage's glow threshold > 1).
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform sampler2D sheet : source_color, filter_linear_mipmap, repeat_disable;
uniform vec2 grid = vec2(4.0, 4.0);
uniform float frame = 0.0;
uniform vec4 tint : source_color = vec4(1.0);
uniform vec4 ink_color : source_color = vec4(0.06, 0.04, 0.10, 1.0);
uniform float glow = 0.0;
uniform float opacity = 1.0;
uniform int impact_mode = 0;

void fragment() {
	float f = floor(frame);
	vec2 cell = vec2(mod(f, grid.x), floor(f / grid.x));
	vec4 s = texture(sheet, (cell + UV) / grid);
	// the sheet is grey cel art: dark = ink, mid grey = the shaded tone, near white = the lit tone and
	// hot core. Luminance picks ink vs body, then the two cel tones, and only the hot core glows.
	float body = dot(s.rgb, vec3(0.299, 0.587, 0.114));
	vec3 lit = tint.rgb * mix(0.62, 1.0, clamp((body - 0.4) / 0.5, 0.0, 1.0));
	lit *= 1.0 + glow * smoothstep(0.86, 1.0, body);
	vec3 rgb = mix(ink_color.rgb, lit, smoothstep(0.18, 0.36, body));
	if (impact_mode == 1) {
		rgb = vec3(0.0);
	} else if (impact_mode == 3) {
		rgb = clamp(rgb * vec3(1.6, 0.55, 1.35) + vec3(0.15, 0.0, 0.1), 0.0, 1.0);
	}
	if (s.a * opacity < 0.02) {
		discard;
	}
	ALBEDO = rgb;
	ALPHA = s.a * opacity * tint.a;
}
