// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Stylised arena floor: flat cel ground with anti-aliased perspective tile lines, a lighter
// fighting strip along the formation line, and fog into the sky's horizon colour, so dashes and
// knock-backs read against the ground.
// Opaque: a shader that writes ALPHA at all goes to the transparent pass and would draw over the
// painted backdrop cards. lumina_stage_floor_fade.gdshader is the same floor with the edge fade
// (swapped in only while the character focus camera orbits); keep the two bodies in sync.
render_mode unshaded, cull_back, shadows_disabled;

uniform vec4 floor_color : source_color = vec4(0.22, 0.19, 0.33, 1.0);
uniform vec4 strip_color : source_color = vec4(0.31, 0.27, 0.43, 1.0);
uniform vec4 line_color : source_color = vec4(0.46, 0.40, 0.62, 1.0);
uniform vec4 fog_color : source_color = vec4(0.96, 0.60, 0.54, 1.0);
uniform float tile = 1.0;
uniform float fog_start = 7.0;
uniform float fog_end = 34.0;
// painted-backdrop floor cut: discard world z below -far_z, fading to fog just before it
uniform float far_z = 100000.0;
uniform float far_fade = 1.5;
// character focus camera: fade the floor's outer edge to transparent with a radial alpha so the
// floor cut blends into whatever surround sky is behind it while orbiting. 0 = off (normal battle
// floor).
uniform float surround_fade : hint_range(0.0, 1.0) = 0.0;
uniform vec2 surround_center = vec2(0.0, 0.0);
uniform float surround_start = 5.0;
uniform float surround_end = 9.365;
uniform float dim : hint_range(0.0, 1.0) = 0.0;
uniform vec4 tint : source_color = vec4(0.0, 0.0, 0.0, 1.0);
uniform float impact_white : hint_range(0.0, 1.0) = 0.0;
// stage-theme floor: a painted, tileable texture replaces the procedural tiles when set
uniform bool use_texture = false;
uniform sampler2D floor_texture : source_color, filter_linear_mipmap, repeat_enable;
uniform float texture_tile = 3.2;
uniform vec4 texture_tint : source_color = vec4(1.0);
// pools of painted light: x, z, radius in metres and strength; a fire in the wall lights the floor before it
uniform vec4 light_place[4];
uniform vec4 light_color[4] : source_color;
// a polished floor shows the painted back wall again, upside down: strength, and the wall's width, height, distance and horizon row
uniform float mirror : hint_range(0.0, 1.0) = 0.0;
uniform sampler2D mirror_texture : source_color, filter_linear_mipmap, repeat_disable;
uniform vec4 mirror_wall = vec4(16.0, 6.0, 7.0, 0.94);

// metres the walkers have come: the floor passes under them, and its lights go with the wall they belong to
uniform float travel = 0.0;
uniform float room_width = 0.0;

varying vec3 wp;

void vertex() {
	wp = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 way = vec2(wp.x + travel, wp.z);
	vec2 g = way / tile;
	vec2 fw = max(fwidth(g), vec2(1e-4));
	vec2 f = abs(fract(g) - 0.5);
	vec2 l = 1.0 - smoothstep(0.5 - fw * 1.2, 0.5 - fw * 0.2, f);
	float line = max(l.x, l.y) * (1.0 - smoothstep(0.25, 0.6, max(fw.x, fw.y)));
	float strip = 1.0 - smoothstep(1.4 - fwidth(wp.z), 1.4 + fwidth(wp.z), abs(wp.z));
	vec3 col = mix(floor_color.rgb, strip_color.rgb, strip);
	col = mix(col, line_color.rgb, line * 0.55);
	if (use_texture) {
		col = texture(floor_texture, way / max(texture_tile, 0.01)).rgb * texture_tint.rgb;
	}
	vec2 under = way;
	if (room_width > 0.0) {
		under.x = (0.5 - abs(mod(way.x / room_width + 0.5, 2.0) - 1.0)) * room_width;	// mirrored with the painting
	}
	vec3 lit = vec3(1.0);
	for (int i = 0; i < 4; i++) {
		float reach = 1.0 - clamp(length(under - light_place[i].xy) / max(light_place[i].z, 0.01), 0.0, 1.0);
		lit += light_color[i].rgb * light_place[i].w * reach * reach;
	}
	col *= lit;
	if (mirror > 0.0) {
		vec3 v = normalize(wp - CAMERA_POSITION_WORLD);
		if (v.z < -0.01) {
			vec3 hit = wp + vec3(v.x, -v.y, v.z) * ((-mirror_wall.z - wp.z) / v.z);
			vec2 at = vec2((hit.x + travel) / mirror_wall.x + 0.5, mirror_wall.w - hit.y / mirror_wall.y);
			at.x = 1.0 - abs(1.0 - mod(at.x, 2.0));	// round the corner the painting goes on mirrored
			// what stands far above the floor is drawn out and soft, its foot is sharp
			float soft = clamp(hit.y * 0.9, 0.0, 3.5);
			vec3 seen = vec3(0.0);
			for (int i = -1; i <= 1; i++) {
				seen += textureLod(mirror_texture, clamp(at + vec2(0.0, float(i) * 0.012 * soft), vec2(0.0), vec2(1.0)), soft + 1.0).rgb;
			}
			seen /= 3.0;
			seen *= 0.3 + 1.6 * max(seen.r, max(seen.g, seen.b));	// lamps shine in it, dark wood hardly
			col += seen * mirror * step(-mirror_wall.z, wp.z) * smoothstep(0.0, 0.06, at.y) * (1.0 - 0.6 * -v.y);
		}
	}
	float dist = length(wp.xz - CAMERA_POSITION_WORLD.xz);
	col = mix(col, fog_color.rgb, smoothstep(fog_start, fog_end, dist) * 0.85);
	float surround_alpha = 1.0;
	if (surround_fade > 0.0) {
		float center_dist = length(wp.xz - surround_center);
		surround_alpha = 1.0 - smoothstep(surround_start, surround_end, center_dist) * surround_fade;
	}
	float far_edge = -wp.z;
	if (far_edge > far_z) {
		discard;
	}
	col = mix(col, fog_color.rgb, smoothstep(far_z - max(far_fade, 0.001), far_z, far_edge));
	col = mix(col, tint.rgb, dim);
	col = mix(col, vec3(1.0), impact_white);
	ALBEDO = col;
}
