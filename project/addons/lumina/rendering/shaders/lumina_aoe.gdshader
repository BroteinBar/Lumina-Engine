// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// anime AoE VFX shader: two modes on one material.
//  mode 0 — ground magic circle / sigil: crisp flat-shaded concentric rings, radial tick marks and
//    an inner polygon drawn in polar UV space with fwidth anti-aliasing (hand-painted cast-circle
//    look, zero texture), slowly rotating and stepped-fading.
//  mode 1 — vertical cel energy pillar: a bright column with hard-edged horizontal cel bands rising
//    through it and a soft ink-dark core edge, additive so pillars bloom against the backdrop.
// Both are unshaded (the stage's hero light never touches VFX) and driven purely by uniforms the
// timeline sets per tick, so every frame is a deterministic function of the tick.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_opaque, shadows_disabled;

uniform int mode = 0;
uniform bool sunbeam = false;
uniform vec4 sigil_color : source_color = vec4(0.55, 0.75, 1.0, 1.0);
uniform vec4 pillar_color : source_color = vec4(0.7, 0.85, 1.0, 1.0);
uniform float opacity = 1.0;       // global fade (sigil birth/death, pillar rise)
uniform float rotation = 0.0;      // sigil spin, radians (deterministic, tick-driven)
uniform float rise = 0.0;          // pillar: 0..1 growth from the ground
uniform float pulse = 0.0;         // 0..1 impact pulse: widens + brightens the bands
uniform float time_ticks = 0.0;    // absolute tick, for the flicker bands
uniform int impact_mode = 0;

float ring_band(float r, float center, float width) {
	// hard-edged cel ring with a one-pixel anti-aliased edge
	float w = max(fwidth(r), 1e-5);
	return 1.0 - smoothstep(width - w, width + w, abs(r - center));
}

void fragment() {
	vec2 uv = UV * 2.0 - 1.0;   // -1..1 across the quad
	float r = length(uv);
	vec3 rgb = vec3(0.0);
	float a = 0.0;
	if (mode == 0) {
		// magic circle: rotate the UVs, then draw rings + ticks + an inner triangle/hex web
		float ca = cos(rotation);
		float sa = sin(rotation);
		// manual 2D rotation (the dummy renderer's validator rejects the mat2(float,float,float,float)
		// constructor, so rotate the UVs component-wise — identical result, compiles everywhere)
		vec2 ruv = vec2(ca * uv.x + sa * uv.y, -sa * uv.x + ca * uv.y);
		float ang = atan(ruv.y, ruv.x);
		float web = 0.0;
		// three concentric rings (outer boundary, mid ring, inner ring)
		web += ring_band(r, 0.94, 0.035);
		web += ring_band(r, 0.78, 0.018);
		web += ring_band(r, 0.42, 0.022);
		// radial tick marks between the outer rings
		float ticks = abs(fract(ang * 24.0 / TAU) - 0.5) * 2.0;
		web += ring_band(r, 0.86, 0.05) * step(0.55, ticks);
		// inner hexagram web: two counter-rotating triangle bands
		float tri1 = abs(cos(ang * 3.0 + rotation * 0.5)) ;
		float tri2 = abs(cos(ang * 3.0 - rotation * 0.5 + 1.0472));
		web += (1.0 - smoothstep(0.06, 0.1, abs(r - 0.6 - 0.12 * tri1))) * 0.8;
		web += (1.0 - smoothstep(0.06, 0.1, abs(r - 0.6 - 0.12 * tri2))) * 0.8;
		// soft inner glow so the circle reads as charged, not just outlined
		float glow = (1.0 - smoothstep(0.0, 0.95, r)) * 0.22;
		float body = clamp(web, 0.0, 1.0);
		a = clamp(body + glow, 0.0, 1.0) * opacity * sigil_color.a;
		rgb = mix(sigil_color.rgb, vec3(1.0), body * 0.35 + pulse * 0.4);
		// hard ink edge on the outer boundary keeps the cel look
		float ink_edge = ring_band(r, 0.94, 0.055) - ring_band(r, 0.94, 0.03);
		rgb = mix(rgb, sigil_color.rgb * 0.25, clamp(ink_edge, 0.0, 1.0) * 0.8);
	} else {
		if (sunbeam) {
			float x = UV.x - 0.5;
			float y = 1.0 - UV.y;
			float t = time_ticks * 0.07;
			float d = abs(x + 0.034 * sin(6.0 * y + t));
			float shaft = exp(-10.0 * d);
			float veil = exp(-4.5 * d);
			float strands = pow(abs(sin(31.0 * x + 0.8 * sin(y * 4.0 - t))), 16.0);
			float phase = fract(y * 3.8 - t * 0.44 + step(0.0, x) * 0.5);
			float fleck = abs(phase - 0.5) + 1.45 * abs(d - 0.28 - 0.05 * sin(t));
			float glint = 1.0 - smoothstep(0.06, 0.10, fleck);
			float envelope = (1.0 - smoothstep(0.39, 0.5, d)) * (1.0 - smoothstep(rise - 0.22, rise, y)) * rise;
			a = opacity * envelope * (shaft + veil * (0.7 + pulse) + strands * 0.38 + glint);
			rgb = mix(sigil_color.rgb, vec3(1.7, 1.35, 0.77), clamp(shaft + glint + pulse * 0.5, 0.0, 1.0));
		} else {
		// vertical energy pillar: UV.y runs 1 (ground) .. 0 (top); the quad is billboards so UV.x
		// is across the column. Growth rises from the ground with a crisp leading edge.
		float y = 1.0 - UV.y;
		float growth = rise;
		if (y > growth) {
			discard;
		}
		float edge = 1.0 - smoothstep(0.30, 0.5, abs(UV.x - 0.5));      // column silhouette
		float core = 1.0 - smoothstep(0.0, 0.22, abs(UV.x - 0.5));       // hot core
		// hard cel bands climbing the column (deterministic flicker from the tick)
		float bands = step(0.5, fract(y * 6.0 - time_ticks * 0.11));
		float lead = ring_band(y, growth, 0.045);                        // bright leading edge
		float fade_top = 1.0 - smoothstep(growth - 0.35, growth, y);
		a = edge * (0.55 + 0.25 * bands + pulse * 0.3) * fade_top * opacity;
		a = max(a, lead * edge * opacity * (1.0 - smoothstep(0.85, 1.0, growth)));
		rgb = mix(pillar_color.rgb, vec3(1.0), clamp(core * 0.8 + lead + pulse * 0.5, 0.0, 1.0));
		// ink-dark outer rim of the column
		float rim = edge - core;
		rgb = mix(rgb, pillar_color.rgb * 0.2, clamp(rim, 0.0, 1.0) * 0.55);
		}
	}
	if (impact_mode == 1) {
		rgb = vec3(1.0);
	} else if (impact_mode == 2) {
		rgb = vec3(0.0);
	} else if (impact_mode == 3) {
		rgb = clamp(rgb * vec3(1.6, 0.55, 1.35) + vec3(0.15, 0.0, 0.1), 0.0, 1.0);
	}
	if (a <= 0.01) {
		discard;
	}
	ALBEDO = rgb;
	ALPHA = a;
}