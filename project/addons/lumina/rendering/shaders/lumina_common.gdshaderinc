// SPDX-License-Identifier: MPL-2.0
// Lumina shared shader helpers (included by the cel, outline and hair-over-eyes passes, which must
// place every vertex identically or the outline hull and the see-through brows drift off the body).

// Octahedral decode of a [-1,1]^2 value back to a unit vector (inverse of the compiler's oct_encode).
vec3 lumina_oct_decode(vec2 e) {
	vec3 n = vec3(e.x, e.y, 1.0 - abs(e.x) - abs(e.y));
	float t = max(-n.z, 0.0);
	n.x += n.x >= 0.0 ? -t : t;
	n.y += n.y >= 0.0 ? -t : t;
	return normalize(n);
}

// View-space depth of the actor's pivot (the character's feet raised by `pivot_height` metres). `feet.w` = 1 when the
// character gave them: hair and weapons are meshes of their own, and flattened around their own middle they slide off the
// body as soon as the camera looks up or down.
float lumina_pivot_view_z(mat4 view_matrix, mat4 model_matrix, float pivot_height, vec4 feet) {
	vec3 pivot_world = (feet.w > 0.5 ? feet.xyz : model_matrix[3].xyz) + vec3(0.0, pivot_height, 0.0);
	return (view_matrix * vec4(pivot_world, 1.0)).z;
}

// 2.5D perspective flattening. Each vertex is projected as if it sat at a depth pulled `f` of the
// way toward the pivot's depth, so near parts stop ballooning and far parts stop shrinking, while
// the real depth is kept for the depth test. f = 0 is plain perspective (orbit / close-up cameras),
// 0.35..0.6 gives the flatter look of a drawing from the side.
vec3 lumina_flatten(vec3 v, float pivot_z, float f) {
	if (f <= 0.0 || v.z > -0.01 || pivot_z > -0.01) {
		return v;
	}
	float z_eff = mix(v.z, pivot_z, clamp(f, 0.0, 1.0));
	v.xy *= v.z / min(z_eff, -0.01);
	return v;
}

#ifdef LUMINA_ACTOR_BURN
// Burning away: 0 = whole, 1 = gone. The front climbs from the feet with ragged tongues; just before it eats a
// spot that spot glows, white-hot at the very edge.
uniform float burn : hint_range(0.0, 1.0) = 0.0;
uniform vec3 burn_origin = vec3(0.0);   // the feet: hair and weapon burn as part of the body, not from their own middle
varying vec3 v_burn_pos;

float lumina_burn_hash(vec3 p) {
	p = fract(p * 0.1031);
	p += dot(p, p.zyx + 31.32);
	return fract((p.x + p.y) * p.z);
}

float lumina_burn_noise(vec3 p) {
	vec3 i = floor(p);
	vec3 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(mix(lumina_burn_hash(i), lumina_burn_hash(i + vec3(1, 0, 0)), f.x),
		mix(lumina_burn_hash(i + vec3(0, 1, 0)), lumina_burn_hash(i + vec3(1, 1, 0)), f.x), f.y),
		mix(mix(lumina_burn_hash(i + vec3(0, 0, 1)), lumina_burn_hash(i + vec3(1, 0, 1)), f.x),
		mix(lumina_burn_hash(i + vec3(0, 1, 1)), lumina_burn_hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}

// How far this spot is from the fire (negative = burnt).
float lumina_burn_left(vec3 p) {
	float n = 0.65 * lumina_burn_noise(p * vec3(9.0, 5.0, 9.0)) + 0.35 * lumina_burn_noise(p * vec3(24.0, 14.0, 24.0));
	return 0.55 * n + 0.45 * clamp(p.y / 1.9, 0.0, 1.0) - burn * 1.12;
}

// Ember colour near the front, above 1 so that it blooms; w is how much of it covers the surface.
uniform vec3 burn_cool = vec3(0.75, 0.07, 0.01);
uniform vec3 burn_hot = vec3(3.2, 1.5, 0.42);
vec4 lumina_burn_glow(float left) {
	float hot = 1.0 - smoothstep(0.0, 0.035, left);
	float warm = 1.0 - smoothstep(0.0, 0.13, left);
	return vec4(mix(burn_cool, burn_hot, hot), warm);
}
#endif

#ifdef LUMINA_BLADE_HEAT
// Searing metal: the steel itself glows, by how hot it is. 0 = cold, about 0.3 dull red, 0.6 orange, 1 white. The grip end
// stays cooler than the tip, and `heat_reach` is how far up from the grip the heat has crept (1 = the whole blade).
uniform float heat : hint_range(0.0, 1.0) = 0.0;
uniform float heat_reach : hint_range(0.0, 1.0) = 1.0;
uniform float heat_time = 0.0;               // seconds of the fight, not of the clock: a film of it always looks the same
uniform vec3 heat_from = vec3(0.0);          // where the blade begins, in the weapon's own space
uniform vec3 heat_along = vec3(0.0, 1.0, 0.0); // toward the tip, divided by the blade's length
varying vec3 v_heat_pos;
// what it looks like from barely warm to as hot as it gets (LuminaRecolor; these are fire)
uniform vec3 heat_1 = vec3(0.16, 0.006, 0.002);
uniform vec3 heat_2 = vec3(0.95, 0.05, 0.008);
uniform vec3 heat_3 = vec3(2.3, 0.42, 0.04);
uniform vec3 heat_4 = vec3(3.0, 1.35, 0.30);
uniform vec3 heat_5 = vec3(3.6, 2.9, 1.7);

float lumina_heat_noise(float x) {
	float i = floor(x);
	float f = fract(x);
	f = f * f * (3.0 - 2.0 * f);
	return mix(fract(sin(i * 91.17) * 437.5), fract(sin((i + 1.0) * 91.17) * 437.5), f);
}

// How hot this spot is.
float lumina_heat_at(vec3 p) {
	float u = dot(p - heat_from, heat_along);
	float waver = lumina_heat_noise(u * 9.0 - heat_time * 2.6) - 0.5;
	float t = heat * mix(0.66, 1.06, smoothstep(0.0, 0.7, u)) + heat * waver * 0.14;
	float gap = heat_reach * 1.12 - u;       // behind the creeping front it is hot; the front itself burns brightest
	float creeping = step(0.001, heat_reach) * (1.0 - step(0.999, heat_reach));
	t = t * smoothstep(0.0, 0.10, gap) + creeping * 0.45 * smoothstep(-0.02, 0.03, gap) * (1.0 - smoothstep(0.03, 0.20, gap));
	return clamp(t * smoothstep(-0.03, 0.01, u), 0.0, 1.1);
}

// Its colour (above 1 where it should bloom), and in w how much of the steel's own look is gone.
vec4 lumina_heat_glow(float t) {
	vec3 c = mix(heat_1, heat_2, smoothstep(0.08, 0.36, t));
	c = mix(c, heat_3, smoothstep(0.34, 0.62, t));
	c = mix(c, heat_4, smoothstep(0.60, 0.82, t));
	c = mix(c, heat_5, smoothstep(0.80, 1.0, t));
	return vec4(c, smoothstep(0.02, 0.34, t));
}
#endif

// Cloth over legs (coats, skirts). The spring bones carry the big movement; between them, and at the hip where the cloth is
// still held, a bent leg would come through. Whatever lies inside a leg is moved out of it: beside a raised thigh to its
// outside, as an open coat falls, otherwise straight out. Four parts: thigh and shin, left and right.
uniform bool over_legs = false;
uniform vec4 leg_from[4];                 // where the part begins, and how thick it is there
uniform vec4 leg_to[4];
uniform vec4 leg_out[4];                  // away from the other leg; w: how far this leg is raised, 0..1
uniform vec4 leg_inside = vec4(0.0);      // a skirt closed all round: the point between the hips, w: 1. Its legs are inside it, always

// Its sleeves hang outside it, whatever the arms do. `CUSTOM0` says how much of a point an arm carries, and which arm.
uniform int skirt_rows = 0;
uniform vec4 skirt_row[8];                // where its middle is, to the left and ahead of the hips, and half its size both ways
uniform vec2 skirt_down = vec2(0.0, 0.1); // how far below the hips the first row is, and from one to the next
uniform vec3 skirt_hips = vec3(0.0);
uniform vec3 skirt_left = vec3(1.0, 0.0, 0.0);
uniform vec4 skirt_hands = vec4(0.0);     // which way each hand lies from the middle of the skirt: left x and z, right x and z

// Two sleeves do not hang through each other. Between the forearms stands a plane, and each sleeve keeps to its own arm's side of it. A
// sleeve that is in the way swings aside, the more the lower it hangs, and only what is still too near is pressed together. This is for arms
// side by side: where one passes over the other the plane would tip over with them and throw the sleeves about.
uniform vec4 sleeves_mid = vec4(0.0);     // w: how much of this rule holds
uniform vec4 sleeves_way = vec4(0.0);     // from the right forearm to the left one, 0: no such rule; w: how far a point swings aside per metre it hangs
uniform vec3 sleeves_arm[4];              // left elbow and fingers, right elbow and fingers

vec3 lumina_sleeves_aside(vec3 p, float side) {
	int k = side > 0.0 ? 0 : 2;
	vec3 along = sleeves_arm[k + 1] - sleeves_arm[k];
	vec3 on = sleeves_arm[k] + along * clamp(dot(p - sleeves_arm[k], along) / max(dot(along, along), 1e-4), 0.0, 1.0);
	return p + sleeves_way.xyz * side * sleeves_way.w * max(on.y - p.y - 0.03, 0.0);
}

vec3 lumina_sleeves_apart(vec3 p, float side) {
	const float ROOM = 0.05;
	vec3 way = sleeves_way.xyz * side;
	float s = dot(p - sleeves_mid.xyz, way);
	if (s >= ROOM || dot(way, way) < 0.5) {
		return p;
	}
	float to = 0.004 + (ROOM - 0.004) * exp((s - ROOM) / (ROOM - 0.004));
	return p + way * (to - s) * (1.0 - smoothstep(0.32, 0.46, distance(p, sleeves_mid.xyz))) * sleeves_mid.w;
}

// A point of a sleeve that lies inside the skirt comes out to its cloth on the side where the hand is, so that a sleeve hangs from the
// arm before the skirt and is not wrapped round the hips. What lay deeper lies closer to the skirt: the two walls keep their order.
vec3 lumina_sleeve_out(vec3 p, vec2 arm) {
	vec3 d = p - skirt_hips;
	float at = (-d.y - skirt_down.x) / skirt_down.y;
	if (at <= 0.0) {
		return p;
	}
	int i = int(min(at, float(skirt_rows - 2)));
	vec4 row = mix(skirt_row[i], skirt_row[i + 1], at - float(i));      // below the last row it goes on widening as it did
	vec3 ahead = cross(skirt_left, vec3(0.0, 1.0, 0.0));
	vec2 way = arm.y > 0.0 ? skirt_hands.xy : skirt_hands.zw;
	vec2 size = max(row.zw, vec2(0.02));
	vec2 a = (vec2(dot(d, skirt_left), dot(d, ahead)) - row.xy) / size;
	vec2 e = way / size;
	float room = 1.0 + 0.018 / min(size.x, size.y) * (0.35 + 0.65 * min(length(a), 1.0));      // the measured skirt is a round one, the real one has folds
	float ee = dot(e, e);
	float ae = dot(a, e);
	float h = ae * ae - ee * (dot(a, a) - room * room);
	if (dot(a, a) >= room * room || ee < 1e-6 || h <= 0.0) {
		return p;
	}
	float far = (-ae + sqrt(h)) / ee;
	return p + (skirt_left * way.x + ahead * way.y) * far * smoothstep(0.0, 0.75, at) * smoothstep(0.35, 0.65, arm.x);
}

// How far from `d` along `e` (level, unit) a leg part ends: a round bar of `way` * `span` with round ends. 0 where it is not in the way.
float lumina_leg_ends(vec3 d, vec3 e, vec3 way, float span, float r_from, float r_to) {
	float far = 0.0;
	vec3 d2 = d - way * span;
	float b = dot(d, e);
	float h = b * b - dot(d, d) + r_from * r_from;
	if (h > 0.0) {
		far = max(far, -b + sqrt(h));
	}
	b = dot(d2, e);
	h = b * b - dot(d2, d2) + r_to * r_to;
	if (h > 0.0) {
		far = max(far, -b + sqrt(h));
	}
	vec3 dp = d - way * dot(d, way);
	vec3 ep = e - way * dot(e, way);
	float a = dot(ep, ep);
	if (a > 1e-3) {
		float s0 = -dot(dp, ep) / a;
		float r = mix(r_from, r_to, clamp(dot(d + e * s0, way) / span, 0.0, 1.0));
		vec3 near = dp + ep * s0;
		h = (r * r - dot(near, near)) / a;
		if (h > 0.0) {
			float s = s0 + sqrt(h);
			float u = dot(d + e * s, way);
			if (u > 0.0 && u < span) {
				far = max(far, s);
			}
		}
	}
	return far;
}

// `n` tells the two walls of a lined coat apart: the lining stays the inner one.
vec3 lumina_off_legs(vec3 p, vec3 n, vec2 arm) {
	if (!over_legs) {
		return p;
	}
	if (skirt_rows > 1 && arm.x > 0.35) {
		vec3 q = lumina_sleeve_out(lumina_sleeves_apart(lumina_sleeves_aside(p, arm.y), arm.y), arm);
		if (dot(q - sleeves_mid.xyz, sleeves_way.xyz * arm.y) >= 0.004) {
			return q;
		}
		vec3 off = lumina_sleeves_apart(q, arm.y);         // the skirt has brought it across again: back, unless that is into the skirt
		return dot(off - q, q - skirt_hips) > 0.0 ? off : q;
	}
	if (leg_inside.w > 0.5) {
		// Moving cloth to the nearest side of a leg would leave a knee that is half through in front of it. Here it goes outwards.
		vec3 e = vec3(p.x - leg_inside.x, 0.0, p.z - leg_inside.z);
		if (p.y > leg_inside.y || dot(e, e) < 1e-6) {
			return p;
		}
		e = normalize(e);
		float far = 0.0;
		for (int i = 0; i < 4; i++) {
			vec3 way = leg_to[i].xyz - leg_from[i].xyz;
			float span = max(length(way), 1e-4);
			far = max(far, lumina_leg_ends(p - leg_from[i].xyz, e, way / span, span, leg_from[i].w, leg_to[i].w));
		}
		if (far > 0.0 && far < 0.8) {
			p += e * smoothstep(0.0, 0.16, leg_inside.y - p.y) * (far + 0.004 * clamp(4.0 * dot(n, e), -1.0, 1.0));
		}
		return p;
	}
	for (int i = 0; i < 4; i++) {
		vec3 way = leg_to[i].xyz - leg_from[i].xyz;
		float span = max(length(way), 1e-4);
		way /= span;
		vec3 side = leg_out[i].xyz - way * dot(leg_out[i].xyz, way);
		side = normalize(side + vec3(1e-6));
		vec3 top = cross(way, side);
		vec3 d = p - leg_from[i].xyz;
		float u = dot(d, way);
		float high = dot(d, top);
		float wide = dot(d, side);
		float r = mix(leg_from[i].w, leg_to[i].w, clamp(u / span, 0.0, 1.0));
		r += 0.004 * clamp(4.0 * dot(n, normalize(top * high + side * wide + vec3(1e-6))), -1.0, 1.0);
		float past = max(max(-u, u - span), 0.0);            // a leg is round at its ends
		float r2 = r * r - past * past;
		if (r2 <= 0.0 || high * high + wide * wide >= r2) {
			continue;
		}
		float grow = sqrt(r2) / max(sqrt(high * high + wide * wide), 1e-4);
		vec2 beside = vec2(high, sqrt(max(r2 - high * high, 0.0)));
		vec2 to = mix(vec2(high, wide) * grow, beside, leg_out[i].w);
		p += top * (to.x - high) + side * (to.y - wide);
	}
	return p;
}

// Anime smear: stretch the posed surface along the actor's motion. Done here in world space rather
// than by scaling nodes, so the skeleton (and the weapon-grip IK solved on it) stays rigid and the
// body, its outline and the held weapon all smear by exactly the same amount.
uniform vec3 smear_origin = vec3(0.0);
uniform vec3 smear_dir = vec3(1.0, 0.0, 0.0);
uniform float smear_amount = 0.0;

vec3 lumina_smear(vec3 world) {
	if (smear_amount <= 0.0) {
		return world;
	}
	vec3 d = normalize(smear_dir);
	float along = dot(world - smear_origin, d);
	vec3 perp = (world - smear_origin) - d * along;
	return smear_origin + d * along * (1.0 + smear_amount) + perp * (1.0 - 0.3 * smear_amount);
}
