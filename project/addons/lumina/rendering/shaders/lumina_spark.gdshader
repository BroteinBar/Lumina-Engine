// SPDX-License-Identifier: MPL-2.0
shader_type spatial;
// Flat cel hit-spark / burst shapes (stars, crosses, rings, shockwaves, dust, debris): a hard
// coloured body with a white core band by vertex colour, alpha stepped rather than faded.
render_mode unshaded, cull_disabled, blend_mix, depth_draw_never, shadows_disabled;

uniform vec4 spark_color : source_color = vec4(1.0, 0.95, 0.8, 1.0);
uniform vec4 core_color : source_color = vec4(1.0);
uniform float life : hint_range(0.0, 1.0) = 0.0;
uniform float opacity = 1.0;
uniform int impact_mode = 0;
uniform int glyph = 0;
// vertex-colour mode: the mesh carries its own cel tones (dust puffs: ink rim / shadow / highlight)
uniform bool vertex_color_mode = false;
// HDR boost of core geometry (COLOR.r = 1): sparks' white cores bloom, bodies do not
uniform float core_intensity = 1.3;

// Staggered tapered shards. Each angular sector has a fixed length and launch phase.
float shards(vec2 p, float t, float count) {
	float sector = (atan(p.y, p.x) / 6.283185 + 0.5) * count;
	float seed = fract(floor(sector) * 0.618034);
	float r = length(p);
	float u = clamp(t * 1.18 - seed * 0.18, 0.0, 1.0);
	float front = (0.54 + 0.44 * seed) * (1.0 - pow(1.0 - u, 4.0));
	float back = front * smoothstep(0.0, 0.96, u);
	float along = clamp((r - back) / max(0.001, front - back), 0.0, 1.0);
	float width = (0.025 + 0.15 * seed) * (1.0 - abs(2.0 * along - 1.0));
	return (1.0 - smoothstep(width, width + 0.025, abs(fract(sector) - 0.5)))
		* step(back, r) * step(r, front) * (1.0 - smoothstep(0.65, 1.0, u));
}

void fragment() {
	// COLOR.r = 1 on core geometry, 0 on the body
	// vertex-colour mode: alpha carries an HDR gain (0.5 = x1, 1.0 = x2) since mesh colours are 8-bit
	vec3 rgb = vertex_color_mode ? COLOR.rgb * (COLOR.a * 2.0) : mix(spark_color.rgb, core_color.rgb * core_intensity, COLOR.r);
	float a = spark_color.a * opacity * (1.0 - step(0.85, life) * 0.5);
	if (glyph == 1) {
		vec2 p = UV * 2.0 - 1.0;
		float r = length(p);
		float theta = atan(p.y, p.x);
		float phase = theta + life * 0.785398;
		float petals = abs(cos(4.0 * phase));
		float leaf = abs(r - 0.49 - 0.19 * petals) + 0.27 * (1.0 - petals);
		float filigree = 1.0 - smoothstep(0.008, 0.027, abs(leaf - 0.15));
		float orbit = abs(r - 0.76) + 0.52 * abs(sin(4.0 * (theta - life * 0.785398)));
		float jewels = 1.0 - smoothstep(0.14, 0.17, orbit);
		float rim = 1.0 - smoothstep(0.008, 0.024, abs(r - 0.48));
		float sphere = 1.0 - smoothstep(0.37, 0.405, r);
		float fire = 0.38 + 0.018 * cos(6.0 * phase + r * 5.0);
		float gleam = 1.0 - smoothstep(0.05, 0.125, length(p + vec2(0.13, 0.14)));
		float haze = 0.62 * (1.0 - smoothstep(0.32, 0.96, r));
		a = max(max(max(filigree, jewels), max(rim, sphere)), haze) * spark_color.a;
		vec3 amber = mix(spark_color.rgb * vec3(0.92, 0.46, 0.31), spark_color.rgb, smoothstep(0.27, 0.52, r));
		rgb = mix(amber, vec3(1.65, 1.27, 0.69), max(gleam, max(rim, 1.0 - smoothstep(fire - 0.18, fire, r))));
	} else if (glyph == 2) {
		vec2 p = UV * 2.0 - 1.0;
		float taper = max(0.0, 1.0 - p.y * p.y);
		float d = p.x - 0.26 + 0.87 * p.y * p.y;
		float edge = 1.0 - smoothstep(0.026 * taper, 0.026 * taper + 0.012, abs(d));
		float wake = -d / max(taper, 0.001);
		float stream = sin(5.0 * p.y + 9.0 * life + wake * 8.0);
		float body = smoothstep(-0.02, 0.0, wake) * (1.0 - smoothstep(0.17, 0.22, wake));
		float filament = abs(fract(4.3 * wake + 0.12 * stream) - 0.5);
		float wisps = (1.0 - smoothstep(0.013, 0.055, filament)) * smoothstep(0.17, 0.3, wake)
			* (1.0 - smoothstep(0.46, 1.04, wake)) * (0.53 + 0.47 * stream);
		float glow = 0.49 * exp(-4.2 * abs(d) / max(0.02, taper));
		a = max(max(edge, body * 0.85), max(glow, wisps)) * smoothstep(0.0, 0.1, taper) * spark_color.a;
		rgb = mix(spark_color.rgb, vec3(1.7), max(edge, 0.6 * wisps));
	} else if (glyph == 3 || glyph == 4) {
		vec2 p = UV * 2.0 - 1.0;
		float r = length(p);
		float burst = glyph == 3 ? shards(p * vec2(1.0, 2.45), life, 19.0) : shards(p, life, 24.0);
		float fade = 1.0 - smoothstep(0.24, 0.94, life);
		float core = exp(-14.0 * r) * 1.7 * fade;
		float lines;
		float halo;
		if (glyph == 3) {
			// A single long cut that opens from the centre and separates into trailing hairlines.
			float span = max(0.0, 1.0 - abs(p.x));
			float cut = abs(p.y) / max(span, 0.001);
			lines = (1.0 - smoothstep(0.029 * fade, 0.029 * fade + 0.009, cut)) * fade;
			lines += (1.0 - smoothstep(0.002, 0.008, abs(abs(p.y) - 0.095 * span * life))) * span * fade;
			halo = exp(-13.0 * abs(p.y)) * span * fade;
		} else {
			// Bell of light. Vertical shaft and lens flare collapse before the outer corona.
			float x = abs(p.x);
			float y = abs(p.y);
			float beam = exp(-x * 13.0) * (1.0 - y);
			float flare = exp(-y * 58.0) * (1.0 - x);
			lines = (beam + flare) * fade;
			float ray = pow(abs(cos(8.0 * atan(p.y, p.x) + 0.7 * life)), 24.0);
			float radius = 0.15 + 0.52 * (1.0 - pow(1.0 - life, 3.0));
			halo = fade * (beam + 0.63 * ray * (1.0 - smoothstep(0.1, 0.91, r))
				+ 0.9 * exp(-abs(r - radius) * 85.0));
		}
		a = clamp(core + max(lines, halo) + burst, 0.0, 1.0) * spark_color.a;
		rgb = mix(spark_color.rgb, vec3(1.9, 1.8, 1.6), clamp(core + lines + 0.07 * burst, 0.0, 1.0));
	}
	if (a <= 0.01) {
		discard;
	}
	if (impact_mode == 1) {
		rgb = vec3(1.0);
	} else if (impact_mode == 2) {
		rgb = vec3(0.0);
	}
	ALBEDO = rgb;
	ALPHA = a;
}
