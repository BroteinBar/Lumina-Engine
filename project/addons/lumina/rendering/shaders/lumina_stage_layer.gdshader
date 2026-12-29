// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// One painted parallax card of a stage theme (sky, distant ruins, ...): unshaded texture with
// alpha, tinted, dimmed / tinted by choreography lighting, white for B&W impact frames.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform sampler2D layer_texture : source_color, filter_linear_mipmap, repeat_disable;
uniform vec4 tint : source_color = vec4(1.0);
uniform float dim : hint_range(0.0, 1.0) = 0.0;
uniform vec4 dim_tint : source_color = vec4(0.0, 0.0, 0.0, 1.0);
uniform float impact_white : hint_range(0.0, 1.0) = 0.0;
// wrapped (cylinder band) layers repeat the painting mirrored, so the seam never shows
uniform bool mirror_repeat = false;
// how far the walkers have come along the wall, in widths of the painting
uniform float travel = 0.0;
// the walls of a room are drawn from the inside only: a camera outside looks through them
uniform bool inside_only = false;

void fragment() {
	if (inside_only && !FRONT_FACING) {
		discard;
	}
	vec2 uv = UV;
	if (mirror_repeat) {
		uv.x = 1.0 - abs(mod(uv.x + travel, 2.0) - 1.0);
	}
	vec4 t = texture(layer_texture, uv);
	if (t.a < 0.02) {
		discard;
	}
	vec3 c = t.rgb * tint.rgb;
	c = mix(c, dim_tint.rgb, dim);
	c = mix(c, vec3(1.0), impact_white);
	ALBEDO = c;
	ALPHA = t.a * tint.a;
}
