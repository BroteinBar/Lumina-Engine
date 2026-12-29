# SPDX-License-Identifier: MPL-2.0
"""Small deterministic UV-space rasterisers used by the Face SDF and Inner Line Map bakers.

Image convention: row 0 is the top of the texture, which is v = 0 in glTF UV space (glTF puts the
UV origin at the top-left, same as image rows), so pixel (row, col) centre = ((col+.5)/W, (row+.5)/H).
"""
from __future__ import annotations

from typing import Optional

import numpy as np


def _wrap_offset(uv_tri: np.ndarray) -> np.ndarray:
    """Shift a triangle by whole tiles so its min corner sits in [0,1) (REPEAT wrapping)."""
    return uv_tri - np.floor(uv_tri.min(axis=0))


def raster_triangles(size: int, uvs: np.ndarray, tris: np.ndarray, values: np.ndarray,
                     out: Optional[np.ndarray] = None, coverage: Optional[np.ndarray] = None,
                     mode: str = "replace") -> np.ndarray:
    """Rasterise triangles in UV space, interpolating per-vertex `values` (N,) or (N,C).

    mode "replace" writes the value, "max" keeps the maximum. `coverage` (H,W bool) is set where any
    triangle landed (used for dilation)."""
    vals = values if values.ndim == 2 else values[:, None]
    channels = vals.shape[1]
    if out is None:
        out = np.zeros((size, size, channels), dtype=np.float64)
    if coverage is None:
        coverage = np.zeros((size, size), dtype=bool)
    for tri in tris:
        uv = _wrap_offset(uvs[tri].astype(np.float64)) * size
        lo = np.floor(uv.min(axis=0) - 0.5).astype(int)
        hi = np.ceil(uv.max(axis=0) + 0.5).astype(int)
        x0, y0 = max(lo[0], 0), max(lo[1], 0)
        x1, y1 = min(hi[0], size), min(hi[1], size)
        if x0 >= x1 or y0 >= y1:
            continue
        xs = np.arange(x0, x1) + 0.5
        ys = np.arange(y0, y1) + 0.5
        px, py = np.meshgrid(xs, ys)
        (ax, ay), (bx, by), (cx, cy) = uv
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        w0 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / den
        w1 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / den
        w2 = 1.0 - w0 - w1
        tol = -1e-6
        inside = (w0 >= tol) & (w1 >= tol) & (w2 >= tol)
        if not inside.any():
            continue
        interp = (w0[..., None] * vals[tri[0]] + w1[..., None] * vals[tri[1]] + w2[..., None] * vals[tri[2]])
        region = out[y0:y1, x0:x1]
        if mode == "max":
            region[inside] = np.maximum(region[inside], interp[inside])
        else:
            region[inside] = interp[inside]
        coverage[y0:y1, x0:x1] |= inside
    return out


def raster_segments(size: int, segments: np.ndarray, width_px: float, out: Optional[np.ndarray] = None) -> np.ndarray:
    """Anti-aliased line coverage for UV segments (S,2,2) -> (H,W) in [0,1], max-combined.

    Coverage falls off linearly over one pixel outside half the stroke width, so strokes stay
    crisp but never alias when magnified by the shader's fwidth sharpening."""
    if out is None:
        out = np.zeros((size, size), dtype=np.float64)
    half = width_px * 0.5
    reach = half + 1.0
    for seg in segments:
        s = seg.astype(np.float64)
        s = s - np.floor(s.min(axis=0))
        a = s[0] * size
        b = s[1] * size
        lo = np.floor(np.minimum(a, b) - reach).astype(int)
        hi = np.ceil(np.maximum(a, b) + reach).astype(int)
        x0, y0 = max(lo[0], 0), max(lo[1], 0)
        x1, y1 = min(hi[0], size), min(hi[1], size)
        if x0 >= x1 or y0 >= y1:
            continue
        xs = np.arange(x0, x1) + 0.5
        ys = np.arange(y0, y1) + 0.5
        px, py = np.meshgrid(xs, ys)
        ab = b - a
        l2 = float(ab @ ab)
        if l2 < 1e-12:
            d = np.hypot(px - a[0], py - a[1])
        else:
            t = np.clip(((px - a[0]) * ab[0] + (py - a[1]) * ab[1]) / l2, 0.0, 1.0)
            d = np.hypot(px - (a[0] + t * ab[0]), py - (a[1] + t * ab[1]))
        cov = np.clip(reach - d, 0.0, 1.0)
        region = out[y0:y1, x0:x1]
        np.maximum(region, cov, out=region)
    return out


def dilate(img: np.ndarray, coverage: np.ndarray, iterations: int = 8) -> np.ndarray:
    """Grow covered texels outwards (4-neighbour average) so bilinear/mip sampling near UV
    island borders never pulls in the empty background."""
    img = img.copy()
    cov = coverage.copy()
    for _ in range(iterations):
        if cov.all():
            break
        acc = np.zeros_like(img)
        cnt = np.zeros(cov.shape, dtype=np.float64)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            shifted_cov = np.roll(cov, (dy, dx), axis=(0, 1))
            shifted_img = np.roll(img, (dy, dx), axis=(0, 1))
            acc[shifted_cov] += shifted_img[shifted_cov]
            cnt[shifted_cov] += 1.0
        grow = (~cov) & (cnt > 0)
        img[grow] = acc[grow] / cnt[grow][:, None] if img.ndim == 3 else acc[grow] / cnt[grow]
        cov = cov | grow
    return img


def box_blur(img: np.ndarray, radius: int = 1) -> np.ndarray:
    if radius <= 0:
        return img
    out = img.copy()
    for axis in (0, 1):
        acc = np.zeros_like(out)
        for k in range(-radius, radius + 1):
            acc += np.roll(out, k, axis=axis)
        out = acc / (2 * radius + 1)
    return out
