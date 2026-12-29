// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Full-surround sky cylinder for the character focus camera: the stage theme's sky painting wrapped
// 360 deg around the stage so an orbit never sees a card edge or a gap. The texture is sampled with
// the same world-to-texture mapping as the battle sky layer, so the battle view and the character
// camera show the same sky at the same world heights. The gradient uniforms are a fallback for
// themes without a sky texture.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform bool use_texture = false;
uniform sampler2D sky_texture : source_color, filter_linear_mipmap, repeat_disable;
uniform vec4 sky_tint : source_color = vec4(1.0);
uniform float sky_center_y = 0.0;
uniform float sky_height = 76.5625;
uniform float surround_center_y = 88.0;
uniform float surround_height = 300.0;
uniform vec4 zenith_color : source_color = vec4(0.09, 0.10, 0.27, 1.0);
uniform vec4 upper_color : source_color = vec4(0.27, 0.22, 0.50, 1.0);
uniform vec4 horizon_color : source_color = vec4(0.96, 0.60, 0.54, 1.0);
uniform vec4 ground_color : source_color = vec4(0.16, 0.13, 0.25, 1.0);
uniform vec4 bottom_color : source_color = vec4(0.08, 0.10, 0.22, 1.0);
// UV.y stops for the gradient fallback, mapped from the painted sky's actual gradient stops so the
// warm horizon band sits on the horizon line (UV.y = horizon) and the sky spans the cylinder.
uniform float zenith_y = 0.0;
uniform float upper_y = 0.33;
uniform float warm_y = 0.8;
uniform float ground_y = 0.9;
uniform float bottom_y = 1.0;
uniform float dim : hint_range(0.0, 1.0) = 0.0;
uniform vec4 dim_tint : source_color = vec4(0.0, 0.0, 0.0, 1.0);
uniform float impact_white : hint_range(0.0, 1.0) = 0.0;

void fragment() {
	vec3 c;
	if (use_texture) {
		float world_y = surround_center_y + (0.5 - UV.y) * surround_height;
		float v = 0.5 - (world_y - sky_center_y) / max(sky_height, 0.001);
		vec2 uv = vec2(UV.x, v);
		uv.x = 1.0 - abs(mod(uv.x, 2.0) - 1.0);
		vec4 t = texture(sky_texture, uv);
		if (t.a < 0.02) {
			discard;
		}
		c = t.rgb * sky_tint.rgb;
	} else {
		float y = UV.y;
		c = mix(zenith_color.rgb, upper_color.rgb, smoothstep(zenith_y, upper_y, y));
		c = mix(c, horizon_color.rgb, smoothstep(upper_y, warm_y, y));
		c = mix(c, ground_color.rgb, smoothstep(warm_y, ground_y, y));
		c = mix(c, bottom_color.rgb, smoothstep(ground_y, bottom_y, y));
	}
	c = mix(c, dim_tint.rgb, dim);
	c = mix(c, vec3(1.0), impact_white);
	ALBEDO = c;
	ALPHA = 1.0;
}
