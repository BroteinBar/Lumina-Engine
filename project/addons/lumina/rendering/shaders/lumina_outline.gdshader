// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Lumina inverted-hull ink outline (assigned as the cel material's next_pass).
//
// The extrusion direction is the compiler's position-welded smooth normal, stored in UV2 as an
// octahedral vector in each vertex's tangent space. It is rebuilt from TANGENT / BINORMAL / NORMAL,
// which Godot has already skinned, so the hull follows bent elbows and knees without cracking at
// UV seams or hard edges. Width is computed in screen pixels and clamped to
// [outline_px_min, outline_px_max] (times outline_width_scale for the style preset), then scaled by
// COLOR.r (thin on eyes, lips, fingers). COLOR.g pushes the hull away from the camera so face lines
// never bleed over the nose or eyelids. Ink is coloured: the material's ink tint modulated by the
// local albedo, never flat black.
//
// Cheaper lines (LuminaMaterialFactory.OUTLINE_DETAILS): LUMINA_LEAN_LINE has no `discard` unless LUMINA_CUT_LINE says the texture
// has holes, LUMINA_PLAIN_LINE reads no texture.
render_mode unshaded, cull_front, shadows_disabled;

#include "res://addons/lumina/rendering/shaders/lumina_common.gdshaderinc"

uniform float night : hint_range(0.0, 1.0) = 0.0;
uniform vec3 night_tint = vec3(1.0);
uniform vec4 ink_color : source_color = vec4(0.14, 0.09, 0.14, 1.0);
uniform sampler2D albedo_texture : source_color, filter_linear_mipmap, repeat_enable;
uniform bool use_albedo_texture = false;
uniform vec4 base_color_ref : source_color = vec4(1.0);
uniform float ink_texture_mix : hint_range(0.0, 1.0) = 0.5;
uniform vec2 uv_offset = vec2(0.0);
uniform vec2 uv_scale = vec2(1.0);
uniform bool alpha_test = false;
uniform float alpha_cutoff = 0.5;
uniform float actor_opacity : hint_range(0.0, 1.0) = 1.0;
uniform float outline_world_width = 0.0035;
uniform float outline_px_min = 1.0;
uniform float outline_px_max = 2.0;
uniform float outline_width_scale = 1.0;
uniform float material_outline_width = 1.0;
uniform float outline_z_push = 0.012;
uniform float z_flatten_factor : hint_range(0.0, 1.0) = 0.0;
uniform float z_flatten_pivot_height = 1.0;
uniform vec4 z_flatten_feet = vec4(0.0);
uniform int impact_mode = 0;
uniform int debug_view = 0;

void vertex() {
	vec3 n_ts = lumina_oct_decode(UV2 * 2.0 - 1.0);
	vec3 n_model = normalize(TANGENT * n_ts.x + BINORMAL * n_ts.y + NORMAL * n_ts.z);
#ifdef LUMINA_BLADE_HEAT
	v_heat_pos = VERTEX;
#endif
	vec4 world = MODEL_MATRIX * vec4(VERTEX, 1.0);
	world.xyz = lumina_smear(lumina_off_legs(world.xyz, normalize(mat3(MODEL_MATRIX) * NORMAL), CUSTOM0.xy));
#ifdef LUMINA_ACTOR_BURN
	v_burn_pos = world.xyz - burn_origin;
#endif
	vec3 view = (VIEW_MATRIX * world).xyz;
	view = lumina_flatten(view, lumina_pivot_view_z(VIEW_MATRIX, MODEL_MATRIX, z_flatten_pivot_height, z_flatten_feet), z_flatten_factor);
	view.z -= COLOR.g * outline_z_push;
	vec3 n_view = normalize((MODELVIEW_MATRIX * vec4(n_model, 0.0)).xyz);
	vec4 clip = PROJECTION_MATRIX * vec4(view, 1.0);
	vec2 n_px = (PROJECTION_MATRIX * vec4(n_view, 0.0)).xy * VIEWPORT_SIZE;
	float n_len = length(n_px);
	vec2 dir = n_len > 1e-6 ? n_px / n_len : vec2(0.0);
	float w = max(clip.w, 1e-4);
	float px_from_world = outline_world_width * VIEWPORT_SIZE.y * 0.5 * PROJECTION_MATRIX[1][1] / w;
	float px = clamp(px_from_world * outline_width_scale, outline_px_min, outline_px_max) * COLOR.r * material_outline_width;
	clip.xy += dir * px * 2.0 / VIEWPORT_SIZE * w;
#ifdef LUMINA_LEAN_LINE
	if (debug_view == 1 || debug_view == 3) {
		clip = vec4(2.0, 2.0, 2.0, 1.0);      // the debug views show no line: every corner on one spot outside the picture
	}
#endif
	POSITION = clip;
}

#ifdef LUMINA_ACTOR_FADE
// Half gone is half of the pixels, not half of the colour: see-through, every layer would show the one under it, the scalp
// under the hair and the body under the coat. Body and outline leave out the same pixels, so no ink appears in the gaps.
bool lumina_thinned_out(vec2 pixel, float left) {
	return fract(52.9829189 * fract(dot(floor(pixel), vec2(0.06711056, 0.00583715)))) >= left;
}
#endif

void fragment() {
#ifdef LUMINA_ACTOR_FADE
	if (lumina_thinned_out(FRAGCOORD.xy, actor_opacity)) {
		discard;
	}
#endif
#ifdef LUMINA_ACTOR_BURN
	if (lumina_burn_left(v_burn_pos) < 0.02) {
		discard;
	}
#endif
#if defined(LUMINA_CUT_LINE) || !defined(LUMINA_PLAIN_LINE)
	vec4 tex = use_albedo_texture ? texture(albedo_texture, UV * uv_scale + uv_offset) : vec4(1.0);
#endif
#ifndef LUMINA_LEAN_LINE
	if ((alpha_test && tex.a < alpha_cutoff) || debug_view == 1 || debug_view == 3) {
		discard;
	}
#elif defined(LUMINA_CUT_LINE)
	if (tex.a < alpha_cutoff) {
		discard;
	}
#endif
#ifdef LUMINA_PLAIN_LINE
	vec3 ink = ink_color.rgb;
#else
	vec3 tint = clamp(tex.rgb / max(base_color_ref.rgb, vec3(0.05)), 0.0, 2.0);
	vec3 ink = ink_color.rgb * mix(vec3(1.0), tint, ink_texture_mix);
#endif
#ifdef LUMINA_BLADE_HEAT
	// no black line round glowing steel: the line is the same heat, a step cooler
	vec4 glow = lumina_heat_glow(lumina_heat_at(v_heat_pos) * 0.62);
	ink = mix(ink, glow.rgb, glow.w);
#endif
	if (impact_mode == 1) {
		ink = vec3(0.0);
	} else if (impact_mode == 2) {
		ink = vec3(1.0);
	} else if (impact_mode == 3) {
		ink = clamp(ink * vec3(1.6, 0.4, 1.2), 0.0, 1.0);
	}
	ALBEDO = ink * mix(1.0, clamp(dot(night_tint, vec3(0.299, 0.587, 0.114)) * 40.0, 0.0, 1.0), night);      // no light, no line
}
