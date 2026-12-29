# SPDX-License-Identifier: MPL-2.0
"""Shared offline attachment and brush-stroke generation for hair."""

import numpy as np


class Surface:
    """Find closest point on triangles, including edges and corners."""

    def __init__(self, vertices, triangles):
        self.ids = triangles
        self.a, self.b, self.c = vertices[triangles].transpose(1, 0, 2)
        self.u = self.b - self.a
        self.v = self.c - self.a
        self.n = np.cross(self.u, self.v)
        self.norm = np.sum(self.n**2, axis=1)

    def bind(self, point):
        delta = point - self.a
        den = np.maximum(self.norm, 1e-18)
        b = np.sum(np.cross(delta, self.v) * self.n, axis=1) / den
        c = np.sum(np.cross(self.u, delta) * self.n, axis=1) / den
        weights = np.column_stack((1 - b - c, b, c))
        distance = np.sum(
            (delta - b[:, None] * self.u - c[:, None] * self.v) ** 2, axis=1
        )
        distance[(weights.min(axis=1) < 0) | (self.norm < 1e-18)] = np.inf
        i = distance.argmin()
        best = distance[i], i, weights[i]
        for j, (start, end) in enumerate(
            ((self.a, self.b), (self.b, self.c), (self.c, self.a))
        ):
            edge = end - start
            t = np.clip(
                np.sum((point - start) * edge, axis=1)
                / np.maximum(np.sum(edge**2, axis=1), 1e-18),
                0,
                1,
            )
            d = np.sum((point - start - t[:, None] * edge) ** 2, axis=1)
            k = d.argmin()
            if d[k] < best[0]:
                best = d[k], k, np.roll([1 - t[k], t[k], 0], j)
        return self.ids[best[1]], best[2]


def brush_atlas(rgb, seed):
    """Eight by eight unique tiles with dark roots and tapered ink accents."""
    rng = np.random.default_rng(seed)
    atlas = np.zeros((512, 512, 3), np.uint8)
    t, s = np.mgrid[0:64, 0:64] / 63
    for tile in range(64):
        row, col = divmod(tile, 8)
        base = rng.uniform(0.78, 1.02)
        tone = base * (0.7 + 0.36 * np.sin(np.pi * t))
        for _ in range(20):
            centre = rng.random() + rng.uniform(-0.12, 0.12) * np.sin(t * np.pi)
            falloff = np.maximum(
                0, 1 - ((t - rng.random()) / rng.uniform(0.2, 0.7)) ** 2
            )
            stroke = np.maximum(
                0, falloff - abs(s - centre) / rng.uniform(0.012, 0.065)
            )
            tone += rng.uniform(-0.46, 0.32) * stroke
        atlas[row * 64 : row * 64 + 64, col * 64 : col * 64 + 64] = (
            tone[:, :, None] * rgb
        ).clip(0, 255)
    # Continuous directional strokes for the undercoat without tile seams.
    t, s = np.mgrid[0:128, 0:512] / np.array([127, 511])[:, None, None]
    tone = 0.57 + 0.34 * np.sin(np.pi * t)
    for _ in range(190):
        axis = rng.random() + rng.uniform(-0.035, 0.035) * t
        strength = 1 - ((t - rng.random()) / 0.55) ** 2
        tone += rng.uniform(-0.46, 0.32) * np.maximum(
            0, strength - abs(s - axis) / rng.uniform(0.002, 0.012)
        )
    atlas[384:] = (tone[:, :, None] * rgb).clip(0, 255)
    return atlas
