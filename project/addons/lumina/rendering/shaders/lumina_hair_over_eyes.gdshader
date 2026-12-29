// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Hair-over-eyes pass (next_pass of eyebrow_lash materials, after the outline).
//
// In anime illustration the brows and upper lashes read *through* the front bangs. This pass
// redraws the brow/lash surface without a depth test, but only where the depth buffer shows an
// occluder a few centimetres in front of it — the bangs — and blends it at `see_through_alpha`.
// Anything further in front (the other side of the head, a raised arm, another character) is
// beyond `max_occluder_distance` and keeps hiding the brows as it should. Hair is opaque, so it is
// already in the depth texture when this transparent pass runs.
//
// OpenGL gets by without that picture. Reading it makes the engine copy the anti-aliased frame halfway through, which a phone's driver
// can refuse ("Could not create 3D back buffers"), and then heroes have holes and the floor is gone. There the surface is moved toward
// the eye by `max_occluder_distance`, along the line of sight so it stays where it is on the screen, and the ordinary depth test
// decides: it shows through whatever lies less than that in front of it, and behind anything further ahead it stays hidden.
#if CURRENT_RENDERER == RENDERER_COMPATIBILITY
render_mode unshaded, depth_draw_never, blend_mix, cull_back, shadows_disabled, skip_vertex_transform;
#else
render_mode unshaded, depth_test_disabled, depth_draw_never, blend_mix, cull_back, shadows_disabled, skip_vertex_transform;
#endif

#include "res://addons/lumina/rendering/shaders/lumina_common.gdshaderinc"

#if CURRENT_RENDERER != RENDERER_COMPATIBILITY
uniform sampler2D depth_tex : hint_depth_texture, filter_nearest, repeat_disable;
#endif
uniform sampler2D albedo_texture : source_color, filter_linear_mipmap, repeat_enable;
uniform bool use_albedo_texture = false;
uniform vec4 albedo_color : source_color = vec4(0.3, 0.2, 0.25, 1.0);
uniform vec2 uv_offset = vec2(0.0);
uniform vec2 uv_scale = vec2(1.0);
uniform float see_through_alpha : hint_range(0.0, 1.0) = 0.55;
uniform float min_occluder_distance = 0.0015;
uniform float max_occluder_distance = 0.08;
uniform float alpha_cutoff = 0.3;
uniform float actor_opacity : hint_range(0.0, 1.0) = 1.0;
uniform float z_flatten_factor : hint_range(0.0, 1.0) = 0.0;
uniform float z_flatten_pivot_height = 1.0;
uniform vec4 z_flatten_feet = vec4(0.0);
uniform float night : hint_range(0.0, 1.0) = 0.0;
uniform vec3 night_tint = vec3(1.0);
uniform int impact_mode = 0;
uniform int debug_view = 0;

void vertex() {
	vec4 world = MODEL_MATRIX * vec4(VERTEX, 1.0);
	world.xyz = lumina_smear(world.xyz);
#ifdef LUMINA_ACTOR_BURN
	v_burn_pos = world.xyz - burn_origin;
#endif
	vec3 view = (VIEW_MATRIX * world).xyz;
	VERTEX = lumina_flatten(view, lumina_pivot_view_z(VIEW_MATRIX, MODEL_MATRIX, z_flatten_pivot_height, z_flatten_feet), z_flatten_factor);
#if CURRENT_RENDERER == RENDERER_COMPATIBILITY
	VERTEX *= max(1.0 - max_occluder_distance / max(length(VERTEX), 0.001), 0.0);
#endif
	NORMAL = normalize((MODELVIEW_MATRIX * vec4(NORMAL, 0.0)).xyz);
}

void fragment() {
#ifdef LUMINA_ACTOR_BURN
	if (lumina_burn_left(v_burn_pos) < 0.02) {
		discard;
	}
#endif
	float gap = max_occluder_distance;                  // already decided by the depth test
#if CURRENT_RENDERER != RENDERER_COMPATIBILITY
	float d = texture(depth_tex, SCREEN_UV).r;
	vec4 p = INV_PROJECTION_MATRIX * vec4(SCREEN_UV * 2.0 - 1.0, d, 1.0);
	float scene_z = p.z / p.w;
	gap = scene_z - VERTEX.z;
#endif
	vec4 tex = use_albedo_texture ? texture(albedo_texture, UV * uv_scale + uv_offset) : vec4(1.0);
	float a = tex.a * albedo_color.a;
	if (gap < min_occluder_distance || gap > max_occluder_distance || a < alpha_cutoff || impact_mode != 0 || debug_view != 0) {
		discard;
	}
	ALBEDO = tex.rgb * albedo_color.rgb * mix(vec3(1.0), night_tint, night);      // as dark as the face it lies on
	ALPHA = a * see_through_alpha * actor_opacity;
}
