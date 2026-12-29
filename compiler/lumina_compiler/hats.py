# SPDX-License-Identifier: MPL-2.0
"""Hats built to the head that wears them. A sculptor sees a hat from the front and guesses where the head goes in: a soft wide one comes back as a crooked bowl."""
from __future__ import annotations

from typing import Tuple

import numpy as np

from . import grown_coat as gc


def beret(skull: np.ndarray, wide: float, height: float, hair: float = 0.022, tall: float = 0.19, tilt: float = 8.0, back: float = 8.0, aside: float = 0.012,
          columns: int = 96) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A soft round cushion on a band. The band lies round the head at `height`, `hair` metres off the skin; the cushion is `wide` across, hangs over to the wearer's right by
    `aside` and tilts that way by `tilt` degrees and backward by `back`. Third: the middle of the band, which it is all built round."""
    ring = skull[np.abs(skull[:, 1] - height) < 0.012]
    c = np.array([(ring[:, 0].min() + ring[:, 0].max()) / 2, height, (ring[:, 2].min() + ring[:, 2].max()) / 2])
    rx, rz = np.ptp(ring[:, 0]) / 2 + hair, np.ptp(ring[:, 2]) / 2 + hair
    th = np.arange(columns) * 2 * np.pi / columns
    R, rows = wide / 2, []
    # a full cushion, as wide as `wide` a third of the way up and round on top: measured on a drawn beret
    for high, out in ((0, 0), (0.05, 0), (0.09, 0.45), (0.12, 0.88), (0.17, 0.945), (0.25, 0.985), (0.36, 1.0), (0.48, 0.985), (0.58, 0.935), (0.67, 0.86), (0.75, 0.77), (0.82, 0.67),
                      (0.89, 0.54), (0.95, 0.38), (0.985, 0.20), (1.0, 0.02)):
        over = min(high / 0.12, 1.0)
        if high <= 0.09:                                      # the band, and the first bulge over it
            x, z = rx + (R * 0.88 - rx) * out, rz + (R * 0.88 - rz) * out
        else:
            x, z = R * out, R * out * 0.97
        fold = 1 + over * min(1.0, 4 * (1 - high)) * (0.010 * np.sin(7 * th + 0.5) + 0.007 * np.sin(12 * th + 1.9))
        rows.append(np.c_[c[0] - aside * over + np.sin(th) * x * fold, np.full(columns, c[1] + high * tall), c[2] - 0.010 * over + np.cos(th) * z * fold])
    V, F = gc.grid(rows, closed=True)
    V = _soft(V, columns, len(rows))
    a, b = np.radians(tilt), np.radians(-back)
    lean = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]) @ np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    V = (V - c) @ lean.T + c
    F = gc.facing(V, F, np.tile(c + lean @ [-aside, 0.06, 0], (len(V), 1)))
    return (*gc.two_walls(V, F, thick=0.003), c)


def _soft(V: np.ndarray, columns: int, rows: int) -> np.ndarray:
    """Finer rows on a smooth curve through the given ones, thinned back to an even count: a cushion has no corners."""
    from scipy.interpolate import PchipInterpolator
    P = V.reshape(rows, columns, 3)
    t = np.linspace(0, rows - 1, rows)
    return PchipInterpolator(t, P, axis=0)(t).reshape(-1, 3)


def boss(hat: np.ndarray, middle: np.ndarray, way: float, high: float, size: float) -> Tuple[np.ndarray, np.ndarray]:
    """A round metal ornament on the outside of a hat, `way` degrees from the front toward the wearer's left, `high` metres above the band, `size` across."""
    u = np.array([np.sin(np.radians(way)), 0, np.cos(np.radians(way))])
    d = hat - middle
    near = (np.abs(d[:, 1] - high) < 0.02) & (d @ u > 0) & (np.linalg.norm(np.cross(d * [1, 0, 1], u), axis=1) < 0.03)
    at = middle + u * float((d[near] @ u).max() if near.any() else 0.1) + [0, high, 0]
    side = np.cross([0, 1.0, 0], u)
    th, rows = np.arange(40) * 2 * np.pi / 40, []
    for r, out in ((1.0, -0.004), (1.0, 0.005), (0.93, 0.008), (0.84, 0.005), (0.78, 0.007), (0.50, 0.013), (0.20, 0.016), (0.02, 0.0165)):
        rows.append(at + u * out + (np.cos(th)[:, None] * side + np.sin(th)[:, None] * [0, 1.0, 0]) * r * size / 2)
    V, F = gc.grid(rows, closed=True)
    return V, gc.facing(V, F, np.tile(at - u * 0.05, (len(V), 1)))
