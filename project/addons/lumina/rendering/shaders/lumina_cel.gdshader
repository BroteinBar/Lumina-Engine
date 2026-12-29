// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Lumina master anime cel shader: every material profile (face, eye, eyebrow_lash, hair,
// hair_front, skin, cloth, metal, emissive) in one shader.
//
// Lighting is done unshaded against `hero_light_dir` (set by LuminaHeroLight), never by Godot's
// light loop, so a character looks the same on any stage and in any host game:
// * two-band chromatic cel: shadow = albedo * (shadow_color / base_color_ref), a hue-shifted tone
//   rather than a grey multiply; the terminator is anti-aliased with fwidth so it stays one pixel;
// * face profile: the baked Face Shadow SDF against the light's angle in head space (no polygon
//   nose shadows), U mirrored for the light side in the classic threshold-map mode;
// * ILM inner ink: the baked ink mask resolved with an fwidth-sharpened step (no shimmer);
// * hair angel ring (ILM G), metal 2-band spec + horizon band, eye glint;
// * pixel-width rim: the rim's width is measured in screen pixels from the silhouette using
//   derivatives, gated to the lit side and by the ILM rim mask (the depth-buffer half of the rim
//   lives in the contour compositor so characters stay in the opaque pass);
// * `z_flatten_factor` 2.5D flattening, `impact_mode` 0..3 and `debug_view` 0..3.
//
// The material factory compiles variants by inserting LUMINA_DOUBLE_SIDED, LUMINA_ALPHA_SCISSOR
// and/or LUMINA_ALPHA_BLEND defines after the first line.
#ifdef LUMINA_DOUBLE_SIDED
render_mode unshaded, cull_disabled, skip_vertex_transform, shadows_disabled;
#else
render_mode unshaded, cull_back, skip_vertex_transform, shadows_disabled;
#endif

#include "res://addons/lumina/rendering/shaders/lumina_common.gdshaderinc"

const int PROFILE_FACE = 0;
const int PROFILE_EYE = 1;
const int PROFILE_EYEBROW_LASH = 2;
const int PROFILE_HAIR = 3;
const int PROFILE_HAIR_FRONT = 4;
const int PROFILE_SKIN = 5;
const int PROFILE_CLOTH = 6;
const int PROFILE_METAL = 7;
const int PROFILE_EMISSIVE = 8;

uniform int profile = 6;
uniform vec4 albedo_color : source_color = vec4(1.0);
uniform sampler2D albedo_texture : source_color, filter_linear_mipmap, repeat_enable;
uniform bool use_albedo_texture = false;
uniform float albedo_texture_mix : hint_range(0.0, 1.0) = 1.0;
uniform float albedo_luma = 0.5;
uniform vec4 base_color_ref : source_color = vec4(1.0);
uniform vec2 uv_offset = vec2(0.0);
uniform vec2 uv_scale = vec2(1.0);
uniform vec4 shadow_color : source_color = vec4(0.62, 0.55, 0.72, 1.0);
uniform vec4 ink_color : source_color = vec4(0.16, 0.1, 0.16, 1.0);
uniform vec4 rim_color : source_color = vec4(1.0);
uniform vec4 terminator_color : source_color = vec4(1.0, 0.45, 0.35, 1.0);
uniform float terminator_width = 0.05;
uniform float terminator_strength : hint_range(0.0, 1.0) = 0.7;
uniform float shadow_value : hint_range(0.3, 1.2) = 1.0;
// illustrated vertical body gradient: cooler, darker toward the feet, a warm key lift
// toward the shoulders and face. Measured from the mesh origin (the feet) over body_height metres.
uniform float body_height = 1.6;
uniform float gradient_strength : hint_range(0.0, 1.0) = 0.0;
uniform vec3 gradient_low_tint = vec3(0.74, 0.78, 0.98);
uniform vec3 gradient_high_tint = vec3(1.0, 0.95, 0.86);
uniform sampler2D ilm_texture : filter_linear_mipmap, repeat_enable;
uniform bool use_ilm = false;
uniform sampler2D face_sdf_texture : filter_linear, repeat_disable;
uniform bool use_face_sdf = false;
uniform int face_sdf_mode = 0;
uniform vec4 face_uv_rect = vec4(0.0, 0.0, 1.0, 1.0);
uniform float shadow_threshold : hint_range(0.0, 1.0) = 0.5;
uniform float shadow_feather : hint_range(0.0, 0.5) = 0.02;
uniform float core_shadow_strength : hint_range(0.0, 1.0) = 0.0;
uniform float rim_width = 2.0;
uniform float rim_strength = 0.5;
// matte de-gloss: multiplier on every broad sheen term (lit-side rim, shadow-side rim,
// ambient body gradient lift). The factory sets it < 1 on face / skin / cloth for the matte
// clean_cel preset, so those surfaces read like crisp hand-painted anime cels with zero
// plastic specular; hard bright specular stays strictly on metal and the eye glint.
uniform float rim_matte_scale : hint_range(0.0, 1.0) = 1.0;
uniform float inner_ink_strength = 0.7;
uniform float inner_ink_width = 1.0;
uniform float ink_texture_mix : hint_range(0.0, 1.0) = 0.35;
uniform vec4 spec_color : source_color = vec4(1.0);
uniform float spec_strength = 0.6;
uniform float spec_threshold = 0.5;
uniform float emission_strength = 1.0;
uniform float glow_strength = 0.0;             // markings that shine by themselves: where the albedo's alpha goes down to 0.25. 0 = alpha is not looked at
uniform float wet : hint_range(0.0, 1.0) = 0.0;   // ink, slime, polished shell: round forms fall away darker and lights lie on them as hard shapes
uniform float alpha_cutoff = 0.5;
// Character focus camera: per-actor fade (1 = fully visible, 0 = hidden). The material factory
// switches to a LUMINA_ACTOR_FADE variant only while an actor is faded, so normal actors pay nothing
// for it.
uniform float actor_opacity : hint_range(0.0, 1.0) = 1.0;
uniform float ambient_lift = 0.0;
// The light of the scene on a fighter (LuminaStage, lighting track `fighters_dim`): how much of the day is gone, what light is left,
// and the colour of what still shines on them from behind.
uniform float face_shade : hint_range(0.0, 1.0) = 0.0;   // a shadow that lies over the upper face; the eyes shine out of it
uniform float glow_gain = 1.0;              // emissive parts: how strongly they burn (an eye in a mask, LuminaActor.set_eye_glow)
uniform float night : hint_range(0.0, 1.0) = 0.0;
uniform vec3 night_tint = vec3(0.30, 0.25, 0.52);
uniform vec3 night_rim = vec3(0.55, 0.20, 1.10);
// calibration: per-material gain on the lit side (face/skin dial back ~12-15% so the nose
// line, mouth line, blush and warm cel cheek crescents stay razor-sharp at 0 / +35 / -75 deg
// instead of washing out), plus a crisp rim highlight on the shadow side (the oblique key's
// counter-light) so the 60/40 cel split reads bold from every turntable angle.
uniform float lit_gain : hint_range(0.5, 1.2) = 1.0;
uniform float shadow_rim_strength : hint_range(0.0, 1.0) = 0.0;
uniform vec4 shadow_rim_color : source_color = vec4(0.75, 0.82, 1.0, 1.0);
uniform vec3 hero_light_dir = vec3(0.635, 0.438, 0.635);
uniform vec3 head_origin = vec3(0.0, 1.5, 0.0);
uniform vec3 head_right = vec3(1.0, 0.0, 0.0);
uniform vec3 head_forward = vec3(0.0, 0.0, 1.0);
uniform float z_flatten_factor : hint_range(0.0, 1.0) = 0.0;
uniform float z_flatten_pivot_height = 1.0;
uniform vec4 z_flatten_feet = vec4(0.0);
uniform int impact_mode = 0;
uniform int debug_view = 0;

varying vec3 v_world_pos;

void vertex() {
#ifdef LUMINA_BLADE_HEAT
	v_heat_pos = VERTEX;
#endif
	vec4 world = MODEL_MATRIX * vec4(VERTEX, 1.0);
	world.xyz = lumina_smear(lumina_off_legs(world.xyz, normalize(mat3(MODEL_MATRIX) * NORMAL), CUSTOM0.xy));
	v_world_pos = world.xyz;
#ifdef LUMINA_ACTOR_BURN
	v_burn_pos = world.xyz - burn_origin;
#endif
	vec3 view = (VIEW_MATRIX * world).xyz;
	VERTEX = lumina_flatten(view, lumina_pivot_view_z(VIEW_MATRIX, MODEL_MATRIX, z_flatten_pivot_height, z_flatten_feet), z_flatten_factor);
	NORMAL = normalize((MODELVIEW_MATRIX * vec4(NORMAL, 0.0)).xyz);
	TANGENT = normalize((MODELVIEW_MATRIX * vec4(TANGENT, 0.0)).xyz);
	BINORMAL = normalize((MODELVIEW_MATRIX * vec4(BINORMAL, 0.0)).xyz);
}

// Face lighting from the Face Shadow SDF. s = horizontal light angle in head space (0 = from the
// front, 0.5 = from the side, 1 = from behind). Mode 0 (Lumina bake): the map holds 1 on the
// centreline -> 0 at the cheek silhouette; the side a texel is on comes from its head-space
// position, so near-side texels stay lit until s > 1 - m/2 and far-side texels darken once
// s > m/2 (side light puts the terminator exactly on the nose line). Mode 1 (classic painted
// threshold map): the map holds the threshold directly for light from +U; U is mirrored when the
// light comes from the other side.
float face_sdf_lit(vec2 uv, vec3 light_w, vec3 world_pos, float feather, out float sdf_value) {
	float lx = dot(light_w, normalize(head_right));
	float lz = dot(light_w, normalize(head_forward));
	float s = abs(atan(lx, lz)) / PI;
	vec2 fuv = (uv - face_uv_rect.xy) / max(face_uv_rect.zw, vec2(1e-5));
	float threshold;
	if (face_sdf_mode == 1) {
		vec2 suv = lx < 0.0 ? vec2(1.0 - fuv.x, fuv.y) : fuv;
		sdf_value = texture(face_sdf_texture, suv).r;
		threshold = sdf_value;
	} else {
		sdf_value = texture(face_sdf_texture, fuv).r;
		float side = dot(world_pos - head_origin, normalize(head_right));
		bool near_side = side * lx >= 0.0;
		threshold = near_side ? 1.0 - 0.5 * sdf_value : 0.5 * sdf_value;
	}
	float aa = max(fwidth(threshold - s), 1e-4) + feather;
	return smoothstep(-aa, aa, threshold - s);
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
	float burn_left = lumina_burn_left(v_burn_pos);
	if (profile == PROFILE_EMISSIVE && glow_gain > 1.5) {
		burn_left = 1.0;                       // a burning eye outlasts its owner: only its own glow puts it out
	}
	if (burn_left < 0.0 || (profile == PROFILE_EMISSIVE && glow_gain < 0.05 && burn > 0.5)) {
		discard;
	}
#endif
	vec2 uv = UV * uv_scale + uv_offset;
	vec4 tex = use_albedo_texture ? texture(albedo_texture, uv) : vec4(1.0);
	float alpha = tex.a * albedo_color.a;
#ifdef LUMINA_ALPHA_SCISSOR
	if (alpha < alpha_cutoff) {
		discard;
	}
#endif
	float luma = dot(tex.rgb, vec3(0.2126, 0.7152, 0.0722)) / max(albedo_luma, 0.02);
	// recolour keeps the texture's light/dark detail but compresses it, so atlas regions far from the
	// average (a bright patch on a dark atlas) do not blow out to white
	vec3 base = mix(albedo_color.rgb * clamp(mix(1.0, luma, 0.6), 0.25, 1.3), tex.rgb * albedo_color.rgb, albedo_texture_mix);
	vec4 ilm = use_ilm ? texture(ilm_texture, UV) : vec4(0.0, 0.0, 0.0, 1.0);

	vec3 N = normalize(NORMAL);
	vec3 V = normalize(VIEW);
	vec3 light_w = normalize(hero_light_dir);
	vec3 L = normalize((VIEW_MATRIX * vec4(light_w, 0.0)).xyz);

	// two-band cel terminator, biased by baked cavity (ILM B) and the COLOR_0 shadow/AO channels
	float term = dot(N, L) * 0.5 + 0.5 - (COLOR.b * 0.35 + ilm.b * 0.3 + (1.0 - COLOR.a) * 0.15);
	float aa = max(fwidth(term), 1e-4);
	float lit = smoothstep(shadow_threshold - shadow_feather - aa, shadow_threshold + shadow_feather + aa, term);
	// distance past the cel edge on the lit side, in the same units as the edge test
	float edge_d = term - shadow_threshold;
	float edge_aa = aa;
	float sdf_value = 0.0;
	float face_depth = 0.0;
	if (profile == PROFILE_FACE && use_face_sdf) {
		// side light (-75 deg and beyond): a slightly wider feather than the body cel, so the
		// terminator reads as a painted edge, and a depth field for the shadow's inner gradient
		lit = face_sdf_lit(UV, light_w, v_world_pos, max(shadow_feather * 1.5, 0.02), sdf_value);
		edge_d = (lit - 0.5) * 0.12;
		edge_aa = max(fwidth(edge_d), 1e-4);
		float s_ang = abs(atan(dot(light_w, normalize(head_right)), dot(light_w, normalize(head_forward)))) / PI;
		// 0 at the terminator, 1 deep in the shadow towards the silhouette
		face_depth = 1.0 - clamp(sdf_value / max(2.0 * s_ang, 1e-3), 0.0, 1.0);
		// bangs shadow baked into ILM B (forced shadow > 0.75): a crisp drawn shape on the forehead
		float bw = max(fwidth(ilm.b), 1e-4);
		float bangs = smoothstep(0.75 - bw, 0.75 + bw, ilm.b);
		lit *= 1.0 - bangs;
		edge_d = mix(edge_d, -1.0, bangs);
	}
	if (profile == PROFILE_EYE || profile == PROFILE_EMISSIVE) {
		lit = 1.0;
	}
	vec3 shadow_rgb = base * (shadow_color.rgb / max(base_color_ref.rgb, vec3(0.02))) * shadow_value;
	// face: the shadow carries a soft depth gradient (a deeper rose towards the silhouette), so a
	// -75 deg side light reads as an illustrated cel plane instead of one flat orange block
	shadow_rgb *= mix(vec3(1.0), vec3(0.84, 0.76, 0.86), face_depth * 0.65);
	// lit_gain only ever scales the lit side: shadow, core shadow and ink keep their value, so
	// dialling the lit face down never flattens the cel contrast
	vec3 lit_rgb = base * lit_gain;
	vec3 col = mix(shadow_rgb, lit_rgb, lit);
	// Terminator accent: a narrow saturated band just on the lit side of the cel edge
	if (profile != PROFILE_EYE && profile != PROFILE_EMISSIVE) {
		float band = smoothstep(-edge_aa, edge_aa, edge_d) * (1.0 - smoothstep(terminator_width - edge_aa, terminator_width + edge_aa, edge_d));
		vec3 accent = lit_rgb * (terminator_color.rgb / max(base_color_ref.rgb, vec3(0.02)));
		accent = mix(terminator_color.rgb, accent, 0.35);
		col = mix(col, accent, band * terminator_strength);
	}
	float core = 1.0 - smoothstep(shadow_threshold - 0.3 - aa, shadow_threshold - 0.3 + aa, term);
	col = mix(col, shadow_rgb * shadow_color.rgb, core * core_shadow_strength * (1.0 - lit));

	vec3 H = normalize(L + V);
	float ndh = max(dot(N, H), 0.0);
	float ndv = clamp(dot(N, V), 0.0, 1.0);
	if (profile == PROFILE_HAIR || profile == PROFILE_HAIR_FRONT) {
		float ring_aa = max(fwidth(ilm.g), 1e-4);
		// A tight, crisp, thin anime angel-ring ribbon instead of a broad glossy sheen.
		// The band sits high in the ILM highlight gradient (only the top of the painted ring lights
		// up) with a sharp mask edge and a fine comb-tooth cut, so it reads as a drawn ribbon of
		// light — never a plastic-wet gradient across the whole hair volume.
		float tooth = abs(fract(UV.x * 34.0) - 0.5) * 2.0;
		float ring_thr = 0.66 + 0.16 * (tooth - 0.5);
		float ring = smoothstep(ring_thr - ring_aa * 0.6, ring_thr + ring_aa * 0.6, ilm.g) * smoothstep(0.2, 0.5, ndv);
		// controlled lower intensity: the ribbon carries the hair's own chroma, value-capped, so
		// dark / brown / navy hair stays rich (a restrained tone-on-tone glint) instead of blowing
		// out to a pale wet-looking band; only genuinely light hair gets the bright sheen
		vec3 lw = vec3(0.2126, 0.7152, 0.0722);
		vec3 hl = mix(base, spec_color.rgb, 0.5);
		float bright = smoothstep(0.3, 0.6, dot(base, lw));
		vec3 ring_col = mix(min(base * 2.2 + vec3(0.045), vec3(1.0)), hl, bright);
		col = mix(col, ring_col, ring * spec_strength * mix(0.45, 1.0, lit));
	} else if (profile == PROFILE_METAL) {
		float sp = pow(ndh, 24.0);
		float sp_aa = max(fwidth(sp), 1e-4);
		float spec = smoothstep(spec_threshold - sp_aa, spec_threshold + sp_aa, sp) * max(ilm.g, 0.5);
		vec3 R = reflect(-V, N);
		float band = smoothstep(-0.04, 0.0, R.y) * (1.0 - smoothstep(0.1, 0.14, R.y));
		col = mix(col, spec_color.rgb, spec * spec_strength);
		// horizon band: tinted by the metal's own value and guarded by the atlas mean, so dark
		// armour keeps its depth instead of lifting to a pale washed strip
		col += mix(rim_color.rgb, base * 2.0, 0.5) * band * 0.16 * clamp(albedo_luma / 0.4, 0.4, 1.0);
	} else if (profile == PROFILE_EYE) {
		col = mix(col, vec3(1.0), step(0.985, ndh) * ilm.g * spec_strength);
	} else if (profile == PROFILE_EMISSIVE) {
		col = base * emission_strength;
	}

	float iw = max(fwidth(ilm.r), 1e-4) * 0.75 * inner_ink_width;
	float ink = smoothstep(0.5 - iw, 0.5 + iw, ilm.r) * inner_ink_strength;
	vec3 tint = clamp(base / max(base_color_ref.rgb, vec3(0.05)), 0.0, 2.0);
	vec3 ink_rgb = ink_color.rgb * mix(vec3(1.0), tint, ink_texture_mix);
	col = mix(col, ink_rgb, ink);

	float px_from_edge = ndv / max(fwidth(ndv), 1e-5);
	float rim = 1.0 - smoothstep(rim_width - 0.5, rim_width + 0.5, px_from_edge);
	// Cloth carries evened-out normals (one clean cel edge), which can turn away from the camera on a sleeve that
	// still faces it. A rim belongs to the outline only, so there the surface itself must be seen edge-on.
	float edge_on = 1.0;
	if (profile == PROFILE_CLOTH) {
		vec3 flat_n = normalize(cross(dFdx(VERTEX), dFdy(VERTEX)) + vec3(0.0, 0.0, 1e-12));
		edge_on = (1.0 - smoothstep(0.35, 0.6, abs(dot(flat_n, V)))) * smoothstep(-0.2, -0.05, dot(N, V));
	}
	rim *= edge_on;
	vec2 nxy = normalize(N.xy + vec2(1e-5));
	vec2 lxy = normalize(L.xy + vec2(1e-5));
	float gate = smoothstep(0.0, 0.35, dot(nxy, lxy));
	// de-gloss: on matte profiles (face / skin / cloth under clean_cel) the
	// rim_matte_scale keeps the rim crisp, thin and low-glare instead of a broad plastic sheen;
	// metal and emissive keep their full hard-edged rim.
	col = mix(col, rim_color.rgb, clamp(rim * gate * ilm.a * rim_strength * rim_matte_scale, 0.0, 1.0));
	// shadow-side rim: the same pixel-width silhouette measure, gated to the side facing away
	// from the key, inside the shadow band — the crisp counter-light that makes the 60/40 split pop
	float sgate = 1.0 - smoothstep(-0.1, 0.25, dot(nxy, lxy));
	float srim = (1.0 - smoothstep(rim_width * 0.85 - 0.5, rim_width * 0.85 + 0.5, px_from_edge)) * edge_on;
	col = mix(col, shadow_rim_color.rgb, clamp(srim * sgate * ilm.a * shadow_rim_strength * (1.0 - lit) * rim_matte_scale, 0.0, 1.0));
	col += base * ambient_lift * lit_gain;
	if (wet > 0.0) {
		// what turns away from the eye goes darker, so a dark thin body still reads as round
		col *= mix(1.0, mix(0.34, 1.12, smoothstep(0.12, 0.8, ndv)), wet);
		// the key light, and a cold window high behind it: two hard shapes that wander over the body when it moves
		float key = pow(ndh, 44.0);
		vec3 behind = normalize((VIEW_MATRIX * vec4(-light_w.x, 0.75, light_w.z * 0.2, 0.0)).xyz);
		float window = pow(max(dot(N, normalize(behind + V)), 0.0), 16.0);
		float key_aa = max(fwidth(key), 1e-3);
		float window_aa = max(fwidth(window), 1e-3);
		vec3 shine = rim_color.rgb * 2.2 + vec3(0.05, 0.05, 0.08);
		col = mix(col, shine * 1.8, smoothstep(0.55 - key_aa, 0.55 + key_aa, key) * wet * 0.85);
		col = mix(col, shine, smoothstep(0.5 - window_aa, 0.5 + window_aa, window) * wet * 0.7);
	}
	if (gradient_strength > 0.0 && profile != PROFILE_EMISSIVE) {
		float gy = clamp((v_world_pos.y - MODEL_MATRIX[3].y) / max(body_height, 0.1), 0.0, 1.0);
		col *= mix(vec3(1.0), gradient_low_tint, gradient_strength * (1.0 - smoothstep(0.0, 0.62, gy)));
		// the key lift follows the surface's own value: a flat add turned black hair and dark cloth near
		// the head mid-grey (0.14 linear is ~#696969) and washed saturated reds to pink.
		// Eyes take none of it: an iris shows its drawn colour
		float key_value = profile == PROFILE_EYE ? 0.0 : smoothstep(0.0, 0.42, dot(base, vec3(0.2126, 0.7152, 0.0722)));
		col += gradient_high_tint * 0.14 * gradient_strength * lit_gain * smoothstep(0.6, 0.95, gy) * mix(0.6, 1.0, lit) * key_value;
	}

	if (debug_view == 1) {
		col = vec3(mix(0.32, 1.0, lit));
	} else if (debug_view == 2) {
		col = mix(vec3(1.0), ink_rgb, ink);
	} else if (debug_view == 3) {
		col = profile == PROFILE_FACE ? vec3(lit, sdf_value, 0.15) : vec3(0.5 * mix(0.35, 1.0, lit));
	}
	if (impact_mode == 1) {
		col = vec3(0.0);
	} else if (impact_mode == 2) {
		col = vec3(1.0) - col;
	} else if (impact_mode == 3) {
		col = clamp(col * vec3(1.6, 0.55, 1.35) + vec3(0.15, 0.0, 0.1), 0.0, 1.0);
	}
	if (face_shade > 0.0 && impact_mode == 0 && (profile == PROFILE_FACE || profile == PROFILE_EYEBROW_LASH)) {
		float up = dot(v_world_pos - head_origin, normalize(cross(head_forward, head_right)));
		float shade = smoothstep(-0.030, 0.022, up) * face_shade;
		col = mix(col, col * vec3(0.16, 0.12, 0.24), shade);
	}
	if (night > 0.0 && impact_mode == 0 && profile != PROFILE_EMISSIVE) {
		// darks are lifted a little before the light goes, so folds and faces can still be read
		float luma = dot(col, vec3(0.299, 0.587, 0.114));
		vec3 dusk = mix(col, vec3(luma), 0.35) * night_tint + night_tint * 0.035;
		float back = pow(1.0 - clamp(dot(normalize(NORMAL), normalize(VIEW)), 0.0, 1.0), 6.0);
		float some = clamp(dot(night_tint, vec3(0.299, 0.587, 0.114)) * 40.0, 0.0, 1.0);      // where no light is left at all, an eye is dark too unless it burns
		vec3 seen = profile == PROFILE_EYE ? col * mix(1.0, 1.25, max(night, face_shade)) * max(some, step(1.5, glow_gain)) : dusk + night_rim * back * 0.42;      // eyes keep their own light
		col = mix(col, seen, night);
	}
	// bodies never exceed 1.0, so the HDR glow threshold only ever catches VFX and emissives
	ALBEDO = profile == PROFILE_EMISSIVE ? col * glow_gain : min(col, vec3(1.0));
	if (glow_strength > 0.0 && impact_mode == 0) {
		float shines = clamp((1.0 - tex.a) / 0.75, 0.0, 1.0);
		ALBEDO = mix(ALBEDO, tex.rgb * glow_strength, shines);      // no shadow and no night falls on it
	}
	if (profile == PROFILE_EYE && glow_gain > 1.5) {      // an iris that burns with it
		ALBEDO *= 1.0 + (glow_gain - 1.0) * 0.30;
	}
#ifdef LUMINA_BLADE_HEAT
	if (impact_mode == 0) {
		// the facets stay readable: the side that takes the light is a little hotter
		vec4 glow = lumina_heat_glow(lumina_heat_at(v_heat_pos) * mix(0.86, 1.0, lit));
		if (profile == PROFILE_EMISSIVE) {       // embers set in the steel go out with it
			ALBEDO *= mix(0.10, 1.0, smoothstep(0.0, 0.25, heat));
		}
		ALBEDO = mix(ALBEDO, glow.rgb, glow.w);
	}
#endif
#ifdef LUMINA_ACTOR_BURN
	vec4 ember = lumina_burn_glow(burn_left);
	ALBEDO = mix(ALBEDO, ember.rgb, ember.w);
#endif
#ifdef LUMINA_ALPHA_BLEND
	ALPHA = alpha * actor_opacity;
#endif
}
