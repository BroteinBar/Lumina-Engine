#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Generate the built-in FX flipbook sheets (project/addons/lumina/fx/textures/*.png + .sheet.json).

Each sheet is a 4x4 atlas of 256 px frames of grey cel art on transparency: dark = ink outline,
mid grey = the shaded tone, near white = the lit tone / hot core. The flipbook shader tints the body
and keeps the ink as ink, so one sheet serves every colour. Everything is drawn procedurally with a
fixed seed, so re-running this script reproduces the files byte for byte.

    .venv/bin/python scripts/make_fx_sheets.py
"""
from __future__ import annotations

import json
import math
import os

import numpy as np
from PIL import Image
from scipy import ndimage

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "project", "addons", "lumina", "fx", "textures")
FRAME = 256
GRID = 4
INK, SHADE, LIT, HOT = 0.05, 0.55, 0.9, 1.0
SS = 2                                  # supersampling for clean anti-aliased edges


def _coords(n=FRAME * SS):
    y, x = np.mgrid[0:n, 0:n].astype(np.float64)
    return (x + 0.5) / n * 2 - 1, 1 - (y + 0.5) / n * 2        # x right, y up, -1..1


def _cel(shape: np.ndarray, tone: np.ndarray, ink_px: float = 5.0) -> np.ndarray:
    """RGBA (supersampled) from a bool shape and a tone map: ink rim outside the shape's edge."""
    inside = ndimage.distance_transform_edt(shape)
    outside = ndimage.distance_transform_edt(~shape)
    ink = (outside > 0) & (outside <= ink_px * SS)
    lum = np.where(shape, tone, INK)
    a = (shape | ink).astype(np.float64)
    # thin inner ink line just inside the edge too (anime outlines sit on the edge)
    lum = np.where(shape & (inside <= 1.2 * SS), INK, lum)
    return np.dstack([lum, lum, lum, a])


def _down(rgba: np.ndarray) -> np.ndarray:
    n = rgba.shape[0] // SS
    return rgba.reshape(n, SS, n, SS, 4).mean(axis=(1, 3))


def ink_burst(i: int, rng) -> np.ndarray:
    x, y = _coords()
    r, a = np.hypot(x, y), np.arctan2(y, x)
    t = i / 15.0
    grow = min(1.0, (t + 1.0 / 15.0) / 0.2) ** 0.6           # frame 0 already shows the burst
    thin = max(0.0, (t - 0.2) / 0.8)
    spikes = 11
    jit = np.array([rng.uniform(0.75, 1.15) for _ in range(spikes)])
    k = (a / (2 * math.pi) * spikes) % spikes
    j0 = jit[np.floor(k).astype(int) % spikes]
    tri = 1 - np.abs((k % 1) - 0.5) * 2                     # 0 at gaps, 1 on spike axes
    rad = (0.28 + 0.62 * tri ** (1.6 + 4 * thin) * j0) * grow
    shape = r < rad * (1 - 0.15 * thin)
    if thin > 0:                                           # the burst breaks apart from the centre
        shape &= r > 0.85 * thin * rad
    tone = np.where(r < rad * 0.45 * (1 - thin), HOT, np.where(r < rad * 0.75, LIT, SHADE))
    return _cel(shape, tone, ink_px=4.0 + 3.0 * (1 - thin))


def smoke_puff(i: int, rng) -> np.ndarray:
    x, y = _coords()
    t = i / 15.0
    shape = np.zeros_like(x, dtype=bool)
    tone = np.full_like(x, LIT)
    blobs = [(-0.25, -0.35, 0.34), (0.2, -0.38, 0.32), (0.0, -0.1, 0.38), (-0.32, 0.05, 0.26), (0.3, 0.02, 0.27), (0.02, 0.28, 0.25)]
    for k, (bx, by, br) in enumerate(blobs):
        rise = 0.35 * t * (0.6 + 0.2 * k)
        rr = br * (0.55 + 0.55 * min(1.0, t * 2.2)) * (1 - 0.55 * max(0.0, t - 0.55) / 0.45)
        cx, cy = bx * (1 + 0.5 * t), by + rise
        d = np.hypot(x - cx, y - cy)
        m = d < rr
        shape |= m
        # cel shade: the lower-right of each puff is the shaded tone
        tone = np.where(m & ((x - cx) * 0.4 - (y - cy) > rr * 0.15), SHADE, tone)
    if t > 0.5:                                            # dissipate: holes eat the puff
        holes = np.zeros_like(shape)
        for _ in range(int(14 * (t - 0.5) / 0.5) + 1):
            hx, hy, hr = rng.uniform(-0.6, 0.6), rng.uniform(-0.5, 0.7), rng.uniform(0.05, 0.16) * (t * 1.6)
            holes |= np.hypot(x - hx, y - hy) < hr
        shape &= ~holes
    return _cel(shape, tone, ink_px=4.5)


def energy_pillar(i: int, rng) -> np.ndarray:
    x, y = _coords()
    t = i / 16.0                                           # loops
    yy = (y + 1) * 0.5                                     # 0 bottom .. 1 top
    width = 0.42 * (1 - 0.35 * yy) * (1 + 0.06 * np.sin(2 * math.pi * (yy * 3 - t * 2)))
    shape = (np.abs(x) < width) & (yy < 0.97)
    bands = np.sin(2 * math.pi * (yy * 6 - t * 3)) > 0.35
    core = np.abs(x) < width * 0.38
    tone = np.where(core, HOT, np.where(bands, LIT, SHADE))
    rgba = _cel(shape, tone, ink_px=4.0)
    rgba[..., 3] *= np.clip((0.97 - yy) / 0.25, 0, 1)      # soft top
    return rgba


def barrier_hex(i: int, rng) -> np.ndarray:
    x, y = _coords()
    t = i / 16.0
    s = 7.0
    # hex grid lines (axial coordinates)
    q = (x * math.sqrt(3) / 3 - y / 3) * s
    rr = (y * 2 / 3) * s
    cube = np.stack([q, rr, -q - rr])
    rounded = np.round(cube)
    diff = np.abs(rounded - cube)
    edge = np.sort(diff, axis=0)[-1]                      # distance-ish to a hex edge
    panel = (x ** 2 / 0.95 + y ** 2 / 0.95) < 0.93
    lines = (edge > 0.36) & panel
    sweep = np.exp(-((x * 0.7 + y * 0.7 - (t * 3.4 - 1.7)) ** 2) / 0.05)
    shape = panel & (lines | (sweep > 0.25))
    tone = np.where(sweep > 0.45, HOT, np.where(lines, LIT, SHADE))
    rgba = _cel(shape, tone, ink_px=1.5)
    fill = panel & ~shape
    rgba[fill] = [LIT, LIT, LIT, 0.22]                     # faint shield membrane between the lines
    return rgba


def aura_flames(i: int, rng) -> np.ndarray:
    x, y = _coords()
    t = i / 16.0
    yy = (y + 1) * 0.5
    shape = np.zeros_like(x, dtype=bool)
    tone = np.full_like(x, LIT)
    for k in range(5):
        cx = -0.56 + 0.28 * k
        # each tongue flickers on its own phase (heights and sway loop over the 16 frames)
        ph = 2 * math.pi * (t + k * 0.23)
        h = 0.5 + 0.38 * (0.5 + 0.5 * math.sin(ph * 2 + k * 1.7))
        frac = np.clip(1 - yy / max(h, 1e-3), 0.0, 1.0)
        # teardrop profile: widest a third of the way up, licking to a curled point at the top
        w = 0.2 * np.sin(np.pi * np.clip(1 - frac, 0, 1) ** 0.55) * frac ** 0.35
        sway = 0.13 * np.sin(2 * math.pi * (yy * 1.3 - t * 2) + k * 2.1) * (1 - frac)
        m = (np.abs(x - cx - sway) < w) & (yy < h)
        shape |= m
        tone = np.where(m & (np.abs(x - cx - sway) < w * 0.45) & (yy < h * 0.7), HOT, tone)
    return _cel(shape, tone, ink_px=3.5)


SHEETS = {"ink_burst": (ink_burst, False), "smoke_puff": (smoke_puff, False), "energy_pillar": (energy_pillar, True),
          "barrier_hex": (barrier_hex, True), "aura_flames": (aura_flames, True)}


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    for name, (fn, loops) in SHEETS.items():
        rng = np.random.default_rng(20261216 + sum(map(ord, name)))
        atlas = np.zeros((FRAME * GRID, FRAME * GRID, 4))
        for i in range(GRID * GRID):
            f = _down(fn(i, rng))
            r, c = divmod(i, GRID)
            atlas[r * FRAME:(r + 1) * FRAME, c * FRAME:(c + 1) * FRAME] = f
        img = Image.fromarray(np.clip(atlas * 255 + 0.5, 0, 255).astype(np.uint8))
        img.save(os.path.join(OUT, name + ".png"), optimize=False)
        with open(os.path.join(OUT, name + ".sheet.json"), "w") as fh:
            json.dump({"cols": GRID, "rows": GRID, "frames": GRID * GRID, "loops": loops,
                       "generator": "scripts/make_fx_sheets.py"}, fh, indent=1, sort_keys=True)
        print("wrote", name)


if __name__ == "__main__":
    main()
