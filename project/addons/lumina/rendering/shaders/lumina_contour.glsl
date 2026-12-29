#[compute]
#version 450
// Lumina Forward+ contact-contour pass (run by LuminaContourCompositor after the opaque pass).
//
// Inverted-hull outlines draw silhouettes; baked ILM ink draws fixed inner lines. What neither can
// know is where two separate parts *touch* at runtime -- a hand around a hilt, bangs over a forehead,
// an arm across the torso. This pass finds those seams from the depth buffer: a pixel is inked when
// a neighbour sits clearly in front of it (a view-space depth step that is large relative to the
// local depth slope) and the reconstructed normals disagree. It also adds the depth-tested half of
// the rim light: a foreground pixel whose neighbour a few pixels toward the screen-space light
// direction is far behind it is a lit silhouette edge and gets `rim_color`.

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;

layout(rgba16f, set = 0, binding = 0) uniform image2D color_image;
layout(set = 0, binding = 1) uniform sampler2D depth_texture;

layout(push_constant, std430) uniform Params {
	vec2 raster_size;
	float contour_strength;
	float depth_threshold;
	vec4 ink_color;
	vec4 rim_color;          // rgb, a = rim strength
	vec2 light_dir_screen;   // normalised screen-space direction toward the hero light
	float rim_px;
	float far_cutoff;        // view distance beyond which pixels are background
	vec4 inv_proj_row2;      // third row of the inverse projection (view z)
	vec4 inv_proj_row3;      // fourth row of the inverse projection (view w)
	vec4 height_row;         // second row of clip -> world, before the divide: how high a pixel is
} params;

float view_z(vec2 uv) {
	float d = texture(depth_texture, uv).r;
	vec4 ndc = vec4(uv * 2.0 - 1.0, d, 1.0);
	float z = dot(params.inv_proj_row2, ndc);
	float w = dot(params.inv_proj_row3, ndc);
	return -z / w;  // positive distance in front of the camera
}

void main() {
	ivec2 p = ivec2(gl_GlobalInvocationID.xy);
	ivec2 size = ivec2(params.raster_size);
	if (p.x >= size.x || p.y >= size.y) {
		return;
	}
	vec2 px = 1.0 / params.raster_size;
	vec2 uv = (vec2(p) + 0.5) * px;
	float z = view_z(uv);
	if (z > params.far_cutoff) {
		return;
	}
	float zl = view_z(uv - vec2(px.x, 0.0));
	float zr = view_z(uv + vec2(px.x, 0.0));
	float zu = view_z(uv - vec2(0.0, px.y));
	float zd = view_z(uv + vec2(0.0, px.y));
	float slope = max(min(abs(zr - z), abs(z - zl)), min(abs(zd - z), abs(z - zu))) + 1e-4;
	float front_step = max(max(z - zl, z - zr), max(z - zu, z - zd));
	float relative = front_step / (slope * 4.0 + params.depth_threshold * z);
	float contour = clamp(relative - 1.0, 0.0, 1.0) * step(params.depth_threshold * z, front_step);

	vec4 c = imageLoad(color_image, p);
	c.rgb = mix(c.rgb, params.ink_color.rgb, contour * params.contour_strength);

	// The rim band sits just *inside* the ink: the pixel `inset` px toward the light must still be
	// the same surface (otherwise this pixel is part of the hull outline, which must stay ink), and
	// the pixel `inset + rim_px` toward the light must be far behind (the silhouette is right there).
	float inset = params.rim_px * 1.5;
	vec2 dir_px = params.light_dir_screen * px;
	float zi = view_z(clamp(uv + dir_px * inset, vec2(0.0), vec2(1.0)));
	float zp = view_z(clamp(uv + dir_px * (inset + params.rim_px), vec2(0.0), vec2(1.0)));
	float gap = params.depth_threshold * 6.0 * z + 0.05;
	float rim = step(gap, zp - z) * (1.0 - step(gap, abs(zi - z)));
	// Rim light is for fighters and props at battle range. Near the horizon a grazing floor's depth
	// jumps by metres between neighbouring rows, which reads as a "silhouette" on every row there and
	// drew a pale bar along the horizon -- straight through painted stage cards, which write no depth.
	rim *= 1.0 - smoothstep(params.far_cutoff * 0.25, params.far_cutoff * 0.3, z);
	// A low camera brings that nearer than any distance rule can tell, and in a darkened scene the bar is white on black: the ground has no rim.
	vec4 ndc = vec4(uv * 2.0 - 1.0, texture(depth_texture, uv).r, 1.0);
	rim *= step(0.02, dot(params.height_row, ndc) / dot(params.inv_proj_row3, ndc));
	c.rgb = mix(c.rgb, params.rim_color.rgb, rim * params.rim_color.a);
	imageStore(color_image, p, c);
}
