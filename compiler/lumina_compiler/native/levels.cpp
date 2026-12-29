// SPDX-License-Identifier: MPL-2.0
// The two things levels.py cannot do quickly in Python: lay a mesh out flat, and find where on the fine hero each dot of a new picture lies.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <thread>
#include <vector>

#include "xatlas/xatlas.h"

struct V { float x, y, z; };
static V sub(V a, V b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
static float dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }

// The closest point of a triangle, as shares of b and c (Ericson, Real-Time Collision Detection, 5.1.5). Returns the squared distance.
static float closest(V p, V a, V b, V c, float &v, float &w) {
	V ab = sub(b, a), ac = sub(c, a), ap = sub(p, a);
	float d1 = dot(ab, ap), d2 = dot(ac, ap);
	V bp = sub(p, b), cp = sub(p, c);
	float d3 = dot(ab, bp), d4 = dot(ac, bp), d5 = dot(ab, cp), d6 = dot(ac, cp);
	float vc = d1 * d4 - d3 * d2, vb = d5 * d2 - d1 * d6, va = d3 * d6 - d5 * d4;
	if (d1 <= 0 && d2 <= 0) { v = 0; w = 0; }
	else if (d3 >= 0 && d4 <= d3) { v = 1; w = 0; }
	else if (vc <= 0 && d1 >= 0 && d3 <= 0) { v = d1 / (d1 - d3); w = 0; }
	else if (d6 >= 0 && d5 <= d6) { v = 0; w = 1; }
	else if (vb <= 0 && d2 >= 0 && d6 <= 0) { v = 0; w = d2 / (d2 - d6); }
	else if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { w = (d4 - d3) / ((d4 - d3) + (d5 - d6)); v = 1 - w; }
	else {
		float s = va + vb + vc;
		if (!(s > 0)) { v = 0; w = 0; } else { v = vb / s; w = vc / s; }
	}
	V q = {a.x + ab.x * v + ac.x * w - p.x, a.y + ab.y * v + ac.y * w - p.y, a.z + ab.z * v + ac.z * w - p.z};
	return dot(q, q);
}

struct Grid {
	const V *pos, *nrm;
	const uint32_t *idx;
	V lo;
	float cell;
	int n[3];
	std::vector<uint32_t> start, items;

	int at(float x, int k) const { return std::min(n[k] - 1, std::max(0, int(x / cell))); }
	size_t key(int x, int y, int z) const { return (size_t(z) * n[1] + y) * n[0] + x; }

	Grid(const V *p, const V *nn, size_t points, const uint32_t *i, size_t tris) : pos(p), nrm(nn), idx(i) {
		V hi = p[0];
		lo = p[0];
		for (size_t k = 0; k < points; k++) {
			lo = {std::min(lo.x, p[k].x), std::min(lo.y, p[k].y), std::min(lo.z, p[k].z)};
			hi = {std::max(hi.x, p[k].x), std::max(hi.y, p[k].y), std::max(hi.z, p[k].z)};
		}
		V s = sub(hi, lo);
		cell = std::max(std::max(s.x, std::max(s.y, s.z)) / 96.0f, 1e-6f);
		n[0] = int(s.x / cell) + 1; n[1] = int(s.y / cell) + 1; n[2] = int(s.z / cell) + 1;
		start.assign(size_t(n[0]) * n[1] * n[2] + 1, 0);
		for (int pass = 0; pass < 2; pass++) {
			for (size_t t = 0; t < tris; t++) {
				V a = sub(p[i[t * 3]], lo), b = sub(p[i[t * 3 + 1]], lo), c = sub(p[i[t * 3 + 2]], lo);
				int x0 = at(std::min(a.x, std::min(b.x, c.x)), 0), x1 = at(std::max(a.x, std::max(b.x, c.x)), 0);
				int y0 = at(std::min(a.y, std::min(b.y, c.y)), 1), y1 = at(std::max(a.y, std::max(b.y, c.y)), 1);
				int z0 = at(std::min(a.z, std::min(b.z, c.z)), 2), z1 = at(std::max(a.z, std::max(b.z, c.z)), 2);
				for (int z = z0; z <= z1; z++) for (int y = y0; y <= y1; y++) for (int x = x0; x <= x1; x++) {
					if (pass == 0) start[key(x, y, z) + 1]++;
					else items[start[key(x, y, z)]++] = uint32_t(t);
				}
			}
			if (pass == 0) {
				for (size_t k = 1; k < start.size(); k++) start[k] += start[k - 1];
				items.resize(start.back());
			}
		}
		for (size_t k = start.size() - 1; k > 0; k--) start[k] = start[k - 1];
		start[0] = 0;
	}

	// The nearest triangle that faces the same way: a coat's lining lies a millimetre from its outside.
	bool find(V p, V facing, uint32_t &tri, float &v, float &w) const {
		V q = sub(p, lo);
		int c[3] = {at(q.x, 0), at(q.y, 1), at(q.z, 2)}, most = std::max(n[0], std::max(n[1], n[2]));
		float in[3] = {q.x - c[0] * cell, q.y - c[1] * cell, q.z - c[2] * cell}, wall = cell, best = 1e30f;
		for (float i : in) wall = std::max(0.0f, std::min(wall, std::min(i, cell - i)));
		auto look = [&](uint32_t k) {
			const uint32_t *t = idx + size_t(k) * 3;
			float tv, tw, d = closest(p, pos[t[0]], pos[t[1]], pos[t[2]], tv, tw);
			if (d >= best) return;
			V m = {nrm[t[0]].x + nrm[t[1]].x + nrm[t[2]].x, nrm[t[0]].y + nrm[t[1]].y + nrm[t[2]].y, nrm[t[0]].z + nrm[t[1]].z + nrm[t[2]].z};
			if (dot(m, facing) <= 0) return;
			best = d; tri = k; v = tv; w = tw;
		};
		if (tri != UINT32_MAX) look(tri);                  // the neighbouring dot's triangle is a good first guess
		// how far away a row of cells starts, along one axis
		auto gap = [&](int row, float x) { float a = row * cell - x, b = x - (row + 1) * cell; return std::max(0.0f, std::max(a, b)); };
		for (int r = 0; r <= most; r++) {
			if (r > 0 && best <= (wall + (r - 1) * cell) * (wall + (r - 1) * cell)) break;
			for (int z = std::max(0, c[2] - r); z <= std::min(n[2] - 1, c[2] + r); z++) {
				float gz = gap(z, q.z);
				for (int y = std::max(0, c[1] - r); y <= std::min(n[1] - 1, c[1] + r); y++) {
					float gy = gap(y, q.y);
					if (gz * gz + gy * gy >= best) continue;
					bool shell = std::abs(z - c[2]) == r || std::abs(y - c[1]) == r;
					for (int x = c[0] - r; x <= c[0] + r; x += shell || r == 0 ? 1 : 2 * r) {
						if (x < 0 || x >= n[0]) continue;
						float gx = gap(x, q.x);
						if (gz * gz + gy * gy + gx * gx >= best) continue;
						for (uint32_t k = start[key(x, y, z)]; k < start[key(x, y, z) + 1]; k++) look(items[k]);
					}
				}
			}
		}
		return best < 1e30f;
	}
};

extern "C" {

void *lumina_flat_new() { return xatlas::Create(); }
void lumina_flat_free(void *a) { xatlas::Destroy((xatlas::Atlas *)a); }

int lumina_flat_add(void *a, const float *pos, const float *nrm, uint32_t points, const uint32_t *idx, uint32_t count) {
	xatlas::MeshDecl d;
	d.vertexPositionData = pos; d.vertexNormalData = nrm; d.vertexCount = points;
	d.vertexPositionStride = d.vertexNormalStride = 12;
	d.indexData = idx; d.indexCount = count; d.indexFormat = xatlas::IndexFormat::UInt32;
	return int(xatlas::AddMesh((xatlas::Atlas *)a, d));
}

void lumina_flat_run(void *a, uint32_t resolution, uint32_t padding, float max_cost) {
	xatlas::ChartOptions c;
	c.maxCost = max_cost; c.maxIterations = 4;
	xatlas::PackOptions p;
	p.resolution = resolution; p.padding = padding;
	xatlas::Generate((xatlas::Atlas *)a, c, p);
}

// out: points, indices, patches, width, height, sheets
void lumina_flat_size(void *a, uint32_t mesh, uint32_t *out) {
	auto *at = (xatlas::Atlas *)a;
	const xatlas::Mesh &m = at->meshes[mesh];
	out[0] = m.vertexCount; out[1] = m.indexCount; out[2] = m.chartCount; out[3] = at->width; out[4] = at->height; out[5] = at->atlasCount;
}

void lumina_flat_get(void *a, uint32_t mesh, uint32_t *from, float *uv, uint32_t *idx) {
	const xatlas::Mesh &m = ((xatlas::Atlas *)a)->meshes[mesh];
	for (uint32_t i = 0; i < m.vertexCount; i++) {
		from[i] = m.vertexArray[i].xref; uv[i * 2] = m.vertexArray[i].uv[0]; uv[i * 2 + 1] = m.vertexArray[i].uv[1];
	}
	std::copy(m.indexArray, m.indexArray + m.indexCount, idx);
}

// For every dot of a size x size picture laid on the coarse mesh: where in the fine mesh's own picture it is painted. seen says which dots lie on it.
void lumina_find(const float *pos, const float *nrm, const float *uv, const uint32_t *idx, uint32_t count, const float *fine_pos, const float *fine_nrm, const float *fine_uv,
		uint32_t fine_points, const uint32_t *fine_idx, uint32_t fine_count, uint32_t size, float *out, uint8_t *seen, uint32_t threads) {
	const V *P = (const V *)pos, *N = (const V *)nrm;
	Grid g((const V *)fine_pos, (const V *)fine_nrm, fine_points, fine_idx, fine_count / 3);
	auto band = [&](uint32_t from, uint32_t to) {
		for (uint32_t t = 0; t < count; t += 3) {
			const uint32_t *i = idx + t;
			float x[3], y[3];
			for (int k = 0; k < 3; k++) { x[k] = uv[i[k] * 2] * size - 0.5f; y[k] = uv[i[k] * 2 + 1] * size - 0.5f; }
			float area = (x[1] - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (y[1] - y[0]);
			if (area == 0) continue;
			uint32_t tri = UINT32_MAX;
			int y0 = std::max(int(from), int(std::ceil(std::min(y[0], std::min(y[1], y[2]))))), y1 = std::min(int(to) - 1, int(std::floor(std::max(y[0], std::max(y[1], y[2])))));
			int x0 = std::max(0, int(std::ceil(std::min(x[0], std::min(x[1], x[2]))))), x1 = std::min(int(size) - 1, int(std::floor(std::max(x[0], std::max(x[1], x[2])))));
			for (int py = y0; py <= y1; py++) for (int px = x0; px <= x1; px++) {
				float b = ((px - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (py - y[0])) / area, c = ((x[1] - x[0]) * (py - y[0]) - (px - x[0]) * (y[1] - y[0])) / area, a = 1 - b - c;
				if (a < -1e-4f || b < -1e-4f || c < -1e-4f) continue;
				auto mix = [&](const V *q) { return V{q[i[0]].x * a + q[i[1]].x * b + q[i[2]].x * c, q[i[0]].y * a + q[i[1]].y * b + q[i[2]].y * c, q[i[0]].z * a + q[i[1]].z * b + q[i[2]].z * c}; };
				float v, w;
				if (!g.find(mix(P), mix(N), tri, v, w)) continue;
				const uint32_t *f = fine_idx + size_t(tri) * 3;
				size_t o = size_t(py) * size + px;
				for (int k = 0; k < 2; k++) out[o * 2 + k] = fine_uv[f[0] * 2 + k] * (1 - v - w) + fine_uv[f[1] * 2 + k] * v + fine_uv[f[2] * 2 + k] * w;
				seen[o] = 1;
			}
		}
	};
	std::vector<std::thread> all;
	uint32_t step = std::max(1u, size / (threads * 4));
	for (uint32_t k = 0; k < threads; k++) all.emplace_back([&, k] { for (uint32_t y = k * step; y < size; y += threads * step) band(y, std::min(size, y + step)); });
	for (auto &t : all) t.join();
}
}
