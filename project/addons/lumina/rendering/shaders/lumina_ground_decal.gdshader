// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// FX system ground decal: a flat quad lying on the floor, drawn procedurally (no textures) in polar
// coordinates so it stays crisp at any size and camera distance.
//  style 0 crack     — radial jagged ink cracks with forks, a dark crater and an optional hot glow
//                      inside the cracks (lava / energy), revealed outward from the centre.
//  style 1 scorch    — a two-tone cel scorch blot (dark core, lighter rim) with an ink edge.
//  style 2 rune_ring — a thin glowing double ring with rune ticks, slowly turning.
//  style 3 line      — a burning line: white-hot where it was just drawn, then a dull red seam that breathes,
//                      then (flare) blazing again.
// Everything is driven by uniforms the timeline sets per tick (growth, fade, rotation), so each
// frame is a deterministic function of the tick; `seed` varies the crack layout per use.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform int style = 0;
uniform vec4 ink_color : source_color = vec4(0.07, 0.05, 0.10, 1.0);
uniform vec3 line_halo = vec3(0.75, 0.06, 0.01);   // `style: line`: around it, when it has cooled, when it is fresh
uniform vec3 line_cool = vec3(1.6, 0.20, 0.02);
uniform vec3 line_fresh = vec3(3.4, 2.3, 1.1);
uniform vec4 glow_color : source_color = vec4(1.0, 0.55, 0.25, 1.0);
uniform float glow = 0.0;          // 0..2: hot light inside the cracks / on the rune ring (HDR above 1)
uniform float grow = 1.0;          // 0..1 reveal radius
uniform float opacity = 1.0;
uniform float seed = 0.0;
uniform float rotation = 0.0;
uniform float seconds = 0.0;
uniform float flare = 0.0;
uniform float aspect = 1.0;        // length over width, for the line
uniform int impact_mode = 0;

float hash(float n) { return fract(sin(n * 12.9898 + seed * 78.233) * 43758.5453); }

float aa_band(float d, float w) {
	float f = max(fwidth(d), 1e-5);
	return 1.0 - smoothstep(w - f, w + f, d);
}

// distance (in UV units) from p to the jagged crack line leaving the centre at angle a0
float crack_dist(vec2 p, float a0, float k1, float k2, float ph) {
	float r = length(p);
	float a = atan(p.y, p.x);
	float wob = 0.16 * sin(r * k1 + ph) + 0.07 * sin(r * k2 + ph * 2.3);
	float da = a - (a0 + wob);
	da = da - 6.2831853 * floor((da + 3.14159265) / 6.2831853);   // wrap to -pi..pi
	return abs(da) * max(r, 0.02);
}

void fragment() {
	vec2 uv = UV * 2.0 - 1.0;
	float ca = cos(rotation);
	float sa = sin(rotation);
	vec2 p = vec2(ca * uv.x + sa * uv.y, -sa * uv.x + ca * uv.y);
	float r = length(p);
	vec3 rgb = ink_color.rgb;
	float a = 0.0;
	if (style == 0) {
		float reveal = 1.0 - smoothstep(grow - 0.04, grow, r);
		float ink = 0.0;
		float hot = 0.0;
		for (int i = 0; i < 9; i++) {
			float fi = float(i);
			if (hash(fi * 3.1) < 0.18) {
				continue;   // a few gaps, so the web is irregular
			}
			float a0 = 6.2831853 * (fi + 0.35 * hash(fi)) / 9.0;
			float len = 0.55 + 0.45 * hash(fi + 7.0);
			float d = crack_dist(p, a0, 9.0 + 6.0 * hash(fi + 2.0), 23.0 + 9.0 * hash(fi + 4.0), 6.28 * hash(fi + 5.0));
			float w = 0.05 * pow(max(1.0 - r / len, 0.0), 0.75) + 0.006;
			float on = r < len ? aa_band(d, w) : 0.0;
			ink = max(ink, on);
			hot = max(hot, r < len ? aa_band(d, w * 0.3) : 0.0);
			// a fork halfway out
			float fr = len * (0.35 + 0.3 * hash(fi + 9.0));
			if (r > fr && r < fr + 0.32 * len) {
				float side = hash(fi + 11.0) < 0.5 ? -1.0 : 1.0;
				float df = crack_dist(p, a0 + side * (0.28 + 0.2 * hash(fi + 13.0)), 17.0, 31.0, 3.0 * hash(fi + 15.0));
				ink = max(ink, aa_band(df, w * 0.7));
			}
		}
		float crater = aa_band(r, 0.12 + 0.03 * sin(atan(p.y, p.x) * 7.0 + seed));
		ink = max(ink, crater);
		a = ink * reveal;
		rgb = mix(ink_color.rgb, glow_color.rgb * (1.0 + 0.5 * glow), clamp(hot * glow, 0.0, 1.0) * (1.0 - crater));
	} else if (style == 1) {
		float edge = 0.62 + 0.06 * sin(atan(p.y, p.x) * 5.0 + seed) + 0.03 * sin(atan(p.y, p.x) * 13.0 + seed * 2.0);
		float body = aa_band(r, edge * grow);
		float core = aa_band(r, edge * grow * 0.55);
		float rim = aa_band(abs(r - edge * grow), 0.012);
		rgb = mix(mix(ink_color.rgb * 1.9, ink_color.rgb, core), ink_color.rgb * 0.6, rim);
		a = max(body * (0.55 + 0.35 * core), rim);
	} else if (style == 4) {
		// a pool of dark: its edge licks outward in points that never rest
		float ang = atan(p.y, p.x);
		float lick = 0.5 + 0.5 * sin(ang * 5.0 + seconds * 5.0 + seed) * sin(ang * 3.0 - seconds * 3.1);
		lick = pow(lick, 2.0) * 0.26 + 0.02 * sin(ang * 8.0 + seconds * 6.0);
		float edge = (0.62 + lick) * grow;
		float body = aa_band(r, edge);
		float rim = aa_band(abs(r - edge), 0.012) * grow;
		rgb = mix(vec3(0.004, 0.002, 0.010), line_cool, rim);
		a = max(body * (0.86 + 0.14 * smoothstep(edge, edge * 0.6, r)), rim);
	} else if (style == 3) {
		float x = UV.x * aspect;         // in widths, so its grain does not stretch
		float grain = 0.6 * sin(x * 3.1 + seed) + 0.4 * sin(x * 7.7 + seed * 1.7 + seconds * 5.0);
		float ends = smoothstep(0.0, 0.10, UV.x) * smoothstep(0.0, 0.10, 1.0 - UV.x);
		float drawn = 1.0 - smoothstep(grow * 1.05 - 0.05, grow * 1.05, UV.x);
		float d = abs(uv.y + 0.014 * grain);
		float fresh = max(1.0 - smoothstep(0.0, 0.45, seconds - UV.x * 0.1), flare);
		float half_w = (0.045 + 0.05 * fresh + 0.012 * grain) * (0.25 + 0.75 * ends);
		float core = 1.0 - smoothstep(half_w * 0.6, half_w * 1.3, d);
		float halo = pow(max(1.0 - d, 0.0), mix(5.0, 2.4, fresh)) * ends;
		float breath = 0.85 + 0.15 * sin(seconds * 6.0 + x * 0.9);
		vec3 cool = line_cool * breath;
		rgb = mix(line_halo, mix(cool, line_fresh, fresh), core);
		a = clamp(core + halo * mix(0.38, 0.85, fresh), 0.0, 1.0) * drawn;
	} else {
		float rr = 0.82 * grow;
		float ring = max(aa_band(abs(r - rr), 0.012), aa_band(abs(r - rr * 0.86), 0.006));
		float ang = atan(p.y, p.x);
		float ticks = aa_band(abs(fract(ang * 24.0 / 6.2831853) - 0.5) * 0.25, 0.03) * aa_band(abs(r - rr * 0.93), 0.035);
		float m = max(ring, ticks);
		rgb = glow_color.rgb * (1.0 + 0.35 * glow);
		a = m;
	}
	// Sakuga frames (the stage passes 1 = black & white ink frame, 3 = chromatic flash): on the
	// white B&W floor a decal stays black ink, like the fighters' silhouettes
	if (impact_mode == 1) {
		rgb = vec3(0.0);
	} else if (impact_mode == 3) {
		rgb = clamp(rgb * vec3(1.6, 0.55, 1.35) + vec3(0.15, 0.0, 0.1), 0.0, 1.0);
	}
	ALBEDO = rgb;
	ALPHA = clamp(a * opacity, 0.0, 1.0);
}
