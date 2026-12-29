// SPDX-License-Identifier: MPL-2.0
shader_type canvas_item;
// Full-rect anime screen overlay: 1-3 frame impact frames (B&W ink / inverted / chromatic flash),
// radial or linear speed lines, cinematic letterbox, white/colour flash, vignette and dim.
// Everything is stepped from `time` (the stage tick / 60), so captures are deterministic.

uniform sampler2D screen_tex : hint_screen_texture, filter_linear_mipmap;
uniform float impact_frame : hint_range(0.0, 1.0) = 0.0;
uniform int impact_mode = 0;
uniform float speed_lines : hint_range(0.0, 1.0) = 0.0;
uniform int speed_line_mode = 0;
uniform vec2 speed_line_dir = vec2(1.0, 0.0);
uniform vec2 speed_line_center = vec2(0.5, 0.5);
uniform vec4 speed_line_color : source_color = vec4(1.0);
uniform float letterbox : hint_range(0.0, 0.5) = 0.0;
uniform float flash : hint_range(0.0, 1.0) = 0.0;
uniform vec4 flash_color : source_color = vec4(1.0);
uniform float vignette : hint_range(0.0, 1.0) = 0.0;
uniform vec4 vignette_color : source_color = vec4(0.0, 0.0, 0.0, 1.0);
uniform float dim : hint_range(0.0, 1.0) = 0.0;
uniform float time = 0.0;
// The picture itself cut in two (`screen_cut`): a line through `cut_through` that is drawn, then the halves slide along it.
uniform float cut_drawn : hint_range(0.0, 1.0) = 0.0;   // how far the line has run
uniform float cut_slide = 0.0;                          // each half, in picture heights, along the line
uniform float cut_gap = 0.0;                            // half the width of the dark between them
uniform float cut_width = 0.004;
uniform vec2 cut_dir = vec2(1.0, 0.0);
uniform vec2 cut_through = vec2(0.5, 0.5);
uniform vec4 cut_color : source_color = vec4(1.0);
uniform vec4 cut_glow : source_color = vec4(0.6, 0.3, 1.0, 1.0);

float hash11(float p) {
	p = fract(p * 0.1031);
	p *= p + 33.33;
	p *= p + p;
	return fract(p);
}

void fragment() {
	vec2 aspect = vec2(1.0 / SCREEN_PIXEL_SIZE.x * SCREEN_PIXEL_SIZE.y, 1.0);
	vec2 suv = SCREEN_UV;
	float cut_off = 0.0;
	float cut_along = 0.0;
	if (cut_drawn > 0.0) {
		vec2 p = (UV - cut_through) * aspect;
		cut_along = dot(p, cut_dir);
		cut_off = dot(p, vec2(-cut_dir.y, cut_dir.x));
		float side = cut_off < 0.0 ? -1.0 : 1.0;
		suv -= side * (cut_dir * cut_slide + vec2(-cut_dir.y, cut_dir.x) * cut_gap) / aspect;
		suv = 1.0 - abs(1.0 - abs(suv));                    // a half that slid shows a strip from beyond the picture: mirrored, not smeared
		suv = clamp(suv, vec2(0.0), vec2(1.0));
	}
	vec3 col = texture(screen_tex, suv).rgb;
	if (impact_frame > 0.5) {
		float l = dot(col, vec3(0.299, 0.587, 0.114));
		if (impact_mode == 1) {
			col = vec3(step(0.5, l));
		} else if (impact_mode == 2) {
			col = vec3(1.0) - col;
		} else if (impact_mode == 3) {
			vec2 o = vec2(0.006, 0.0);
			col = vec3(texture(screen_tex, suv + o).r, texture(screen_tex, suv).g, texture(screen_tex, suv - o).b);
			col = clamp(col * 1.35 + vec3(0.12, 0.0, 0.1), 0.0, 1.0);
		}
	}
	col *= 1.0 - dim;
	if (speed_lines > 0.0) {
		float stepped_t = floor(time * 30.0) / 30.0;
		float line = 0.0;
		if (speed_line_mode == 0) {
			// thin radial strokes converging on the centre: each angular slot holds at most one
			// hairline wedge, so lines stay crisp instead of merging into slabs
			vec2 p = (UV - speed_line_center) * aspect;
			float ang = (atan(p.y, p.x) + PI) / (2.0 * PI) * 240.0;
			float slot = floor(ang);
			float h = hash11(slot + floor(stepped_t * 24.0) * 7.0);
			float h2 = hash11(slot * 3.7 + 11.0 + floor(stepped_t * 24.0));
			float r = length(p);
			float inner = mix(0.58, 0.34, speed_lines) + h2 * 0.2;
			float w = 0.08 + 0.22 * h2 * smoothstep(inner, inner + 0.5, r);
			line = step(1.0 - 0.33 * speed_lines, h) * step(inner, r) * step(abs(fract(ang) - 0.5), w * 0.5);
		} else {
			vec2 d = normalize(speed_line_dir);
			vec2 n = vec2(-d.y, d.x);
			float across = dot(UV * aspect, n) * 140.0;
			float slot = floor(across);
			float h = hash11(slot + floor(stepped_t * 24.0) * 13.0);
			float along = fract(dot(UV * aspect, d) * 0.6 + h + stepped_t * 3.0);
			line = step(1.0 - 0.3 * speed_lines, h) * step(along, 0.45) * step(abs(fract(across) - 0.5), 0.12);
		}
		col = mix(col, speed_line_color.rgb, line * speed_line_color.a);
	}
	if (vignette > 0.0) {
		float v = smoothstep(0.45, 0.95, length((UV - 0.5) * aspect * 1.1));
		col = mix(col, vignette_color.rgb, v * vignette);
	}
	if (cut_drawn > 0.0) {
		float d = max(abs(cut_off) - cut_gap, 0.0);
		float run = 1.0 - smoothstep(-0.02, 0.0, cut_along - (cut_drawn * 2.6 - 1.3));     // it crosses the picture from one side
		float taper = cut_drawn < 1.0 ? smoothstep(0.0, 0.5, cut_drawn * 2.6 - 1.3 - cut_along) : 1.0;
		col = mix(col, vec3(0.0), step(abs(cut_off), cut_gap) * run);
		col += cut_glow.rgb * exp(-d / (cut_width * 5.0 + 1e-5)) * 0.8 * run * step(1e-6, cut_width);
		col = mix(col, cut_color.rgb, (1.0 - smoothstep(cut_width * 0.5 * taper, cut_width * taper + 1e-5, d)) * run * step(1e-6, cut_width));
	}
	col = mix(col, flash_color.rgb, flash * flash_color.a);
	if (UV.y < letterbox || UV.y > 1.0 - letterbox) {
		col = vec3(0.0);
	}
	COLOR = vec4(col, 1.0);
}
