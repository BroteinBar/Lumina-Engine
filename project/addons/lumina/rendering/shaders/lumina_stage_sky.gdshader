// SPDX-License-Identifier: MPL-2.0
shader_type sky;
// Illustrated anime battle sky: a multi-stop twilight gradient (indigo zenith -> violet -> warm
// coral horizon), a warm horizon glow toward the "sun" azimuth, and painterly cel cloud bands in
// three flat tones. `dim`/`tint` darken it for ultimates, `impact_white` turns it white for the
// black & white impact frame.

uniform vec4 zenith_color : source_color = vec4(0.09, 0.10, 0.27, 1.0);
uniform vec4 upper_color : source_color = vec4(0.27, 0.22, 0.50, 1.0);
uniform vec4 horizon_color : source_color = vec4(0.96, 0.60, 0.54, 1.0);
uniform vec4 glow_color : source_color = vec4(1.0, 0.84, 0.62, 1.0);
uniform vec4 cloud_light : source_color = vec4(0.98, 0.76, 0.72, 1.0);
uniform vec4 cloud_shadow : source_color = vec4(0.52, 0.40, 0.66, 1.0);
uniform vec4 ground_color : source_color = vec4(0.16, 0.13, 0.25, 1.0);
uniform float sun_azimuth = 0.6;
uniform float dim : hint_range(0.0, 1.0) = 0.0;
uniform vec4 tint : source_color = vec4(0.0, 0.0, 0.0, 1.0);
uniform float impact_white : hint_range(0.0, 1.0) = 0.0;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

float vnoise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(hash21(i), hash21(i + vec2(1, 0)), f.x), mix(hash21(i + vec2(0, 1)), hash21(i + vec2(1, 1)), f.x), f.y);
}

void sky() {
	vec3 d = normalize(EYEDIR);
	float y = d.y;
	float az = atan(d.x, d.z);
	vec3 c = mix(horizon_color.rgb, upper_color.rgb, smoothstep(0.02, 0.3, y));
	c = mix(c, zenith_color.rgb, smoothstep(0.3, 0.85, y));
	float sun = 0.5 + 0.5 * cos(az - sun_azimuth);
	c += glow_color.rgb * exp(-abs(y) * 14.0) * (0.25 + 0.55 * sun * sun);
	// cel cloud bands: long horizontal streaks between 0.04 and 0.4 elevation, two flat tones
	float band = smoothstep(0.03, 0.08, y) * (1.0 - smoothstep(0.28, 0.42, y));
	float n = vnoise(vec2(az * 3.0, y * 22.0)) * 0.65 + vnoise(vec2(az * 9.0, y * 60.0)) * 0.35;
	float cloud = step(0.62, n) * band;
	float lit_edge = step(0.7, n) * band;
	c = mix(c, cloud_shadow.rgb, cloud * 0.55);
	c = mix(c, cloud_light.rgb, lit_edge * 0.6 * (0.4 + 0.6 * sun));
	if (y < 0.0) {
		c = mix(horizon_color.rgb * 0.7, ground_color.rgb, smoothstep(0.0, 0.15, -y));
	}
	c = mix(c, tint.rgb, dim);
	c = mix(c, vec3(1.0), impact_white);
	COLOR = c;
}
