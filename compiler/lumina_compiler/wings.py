# SPDX-License-Identifier: MPL-2.0
"""Feathered wings, built feather by feather on an arm of their own: shoulder, bow, hand and tip.

A sculptor makes one lump of a hundred feathers, and a lump cannot fold. Here every feather is a thin blade of its own that knows where on the arm it grows,
so a wing can open, close and beat, and the feathers slide over each other as they do."""
from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from . import grown_coat as gc

JOINTS = ("shoulder", "bow", "hand", "tip")


def feather(root: np.ndarray, way: np.ndarray, flat: np.ndarray, long: float, wide: float, bend: float = 0.06, rows: int = 12, cols: int = 7) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One vane from `root` along `way`, its face toward `flat`: rounded at the quill, widest past the middle, drawn to a blunt point. Third, how far along each point is (0 quill, 1 tip)."""
    way = way / np.linalg.norm(way)
    flat = flat - (flat @ way) * way
    flat /= np.linalg.norm(flat) + 1e-9
    side = np.cross(way, flat)
    t = np.linspace(0, 1, rows)
    half = wide / 2 * np.clip(t / 0.10, 0.25, 1) ** 0.5 * (0.82 + 0.30 * np.sin(np.pi * np.clip(t, 0, 1) ** 1.3)) * np.clip((1 - t) / 0.22, 0, 1) ** 0.62
    half[-1] = 0.0006
    u = np.linspace(-1, 1, cols)
    V = np.concatenate([root + way * long * k + side * (half[i] * u)[:, None] + flat * (0.16 * half[i] * (1 - u ** 2) - bend * long * k ** 2)[:, None] for i, k in enumerate(t)])
    F = gc.grid([V[i * cols:(i + 1) * cols] for i in range(rows)])[1]
    V, F = gc.two_walls(V, F, thick=0.0016)
    return V, F, np.tile(np.repeat(t, cols), 2)


def shades(colours: Sequence[Sequence[float]], x: np.ndarray) -> np.ndarray:
    """From the first colour at the shoulder (0) to the last at the tips (1), in soft steps as a cel painter lays them."""
    c = np.asarray(colours, float)
    x = np.clip(x, 0, 1) * (len(c) - 1)
    k = np.clip(np.floor(x), 0, len(c) - 2).astype(int)
    f = np.clip((x - k - 0.32) / 0.36, 0, 1)[:, None]
    return c[k] * (1 - f) + c[k + 1] * f


def wing(joints: np.ndarray, long: float = 0.62, ruffle: float = 0.09, seed: int = 1) -> Dict[str, Any]:
    """The left wing on its arm (`joints`: shoulder, bow, hand, tip; metres). Points, triangles, for each point its place in the
    colours (0 shoulder, 1 tip) with its light (0 to 1), and its place on the arm (0 to 3)."""
    J, rng = np.asarray(joints, float), np.random.default_rng(seed)
    seg = np.linalg.norm(np.diff(J, axis=0), axis=1)
    at = np.r_[0, np.cumsum(seg)] / seg.sum()

    # the arm bows, it has no corners: a curve through its joints
    from scipy.interpolate import splev, splprep
    fine = np.array([np.interp(np.linspace(0, 1, 60), at, J[:, i]) for i in range(3)])
    tck, _ = splprep(fine, u=np.linspace(0, 1, 60), s=60 * 0.011 ** 2, k=3)

    def arm(s):
        return np.array(splev(float(s), tck))
    back = np.cross(J[1] - J[0], J[3] - J[1])                  # the face of the wing
    back /= np.linalg.norm(back)
    back = back if back[2] < 0 else -back
    V, F, C, S, n = [], [], [], [], 0

    def put(s, way, flat, size, wide, lift, bend, tipped=False):
        nonlocal n
        s = float(np.clip(s, 0, 1))
        way = way / np.linalg.norm(way) + np.array([rng.normal(0, ruffle), 0, rng.normal(0, ruffle * 0.6)])
        P, T, a = feather(arm(s) + flat * lift, way, flat, size, wide, bend)
        V.append(P)
        F.append(T + n)
        low = (J[:, 1].max() - P[:, 1]) / (J[:, 1].max() - (J[:, 1].min() - long))
        ridge = np.tile(np.tile(1 - np.abs(np.linspace(-1, 1, 7)), 12), 2)
        # the first half of the colours belongs to the arm and its coverts, the second to the ends of the long feathers alone: each changes over at a place of its own
        x = np.clip(0.10 + 0.62 * np.clip(low, 0, 1) + 0.10 * a + rng.normal(0, 0.03), 0, 0.5)
        if tipped:
            at_ = rng.normal(0.80 - 0.30 * s, 0.035) + 0.03 * np.sin(np.linspace(0, 9, len(a)))
            x = np.where(a > at_, 0.78 + 0.22 * a, x)
        C.append(np.c_[x, np.clip(0.45 + 0.3 * ridge + rng.uniform(-0.2, 0.2), 0, 1)])
        S.append(np.full(len(P), np.interp(s, at, np.arange(4.0))))
        n += len(P)

    def hang(s):
        """Which way a feather points: near the shoulder down and a little in, at the hand along the arm and outward."""
        x = np.clip((s - 0.25) / 0.75, 0, 1)
        down = np.array([0.02 + 0.16 * x, -1.0, 0.0])
        along = J[3] - J[2]
        return (1 - 0.6 * x ** 2) * down + 0.6 * x ** 2 * along / np.linalg.norm(along)
    # the long feathers, from the body out: each lies a little behind the one before it
    # and bends away from the back it hangs behind
    for i, s in enumerate(np.linspace(0.16, 1.0, 24)):
        size = long * (0.55 + 0.55 * np.clip(s, 0, 1) ** 0.8) * rng.uniform(0.95, 1.05)
        put(s, hang(s), back, size, 0.080, 0.002 + 0.0005 * i, -0.012, True)
    # three rows of coverts on either face, shorter and shorter toward the arm
    for face in (1, -1):
        for row, (size, wide, count) in enumerate(((0.38, 0.074, 22), (0.25, 0.064, 24), (0.15, 0.054, 26))):
            for i, s in enumerate(np.linspace(0.05, 0.99, count) + (row % 2) * 0.02):
                put(s, hang(s), back * face, size * min(1.0, 0.55 + 1.6 * s) * rng.uniform(0.82, 1.14), wide, 0.016 + 0.009 * row + rng.uniform(0, 0.004), -0.05)
    # the arm itself, under small feathers: a tapering roll
    P = np.array([arm(s) for s in np.linspace(0, 1, 40)])
    th = np.arange(12) * np.pi / 6
    rows = []
    for i, p in enumerate(P):
        ax = P[min(i + 1, 39)] - P[max(i - 1, 0)]
        ax /= np.linalg.norm(ax)
        w = np.cross(ax, back)
        r = 0.030 * (1 - 0.72 * i / 39)
        rows.append(p + r * (np.cos(th)[:, None] * back + np.sin(th)[:, None] * w))
    W, G = gc.grid(rows, closed=True)
    G = gc.facing(W, G, np.repeat(P, 12, 0))
    V.append(W)
    F.append(G + n)
    C.append(np.tile([0.0, 0.4], (len(W), 1)))
    S.append(np.repeat(np.interp(np.linspace(0, 1, 40), at, np.arange(4.0)), 12))
    return {"V": np.concatenate(V), "F": np.concatenate(F), "tone": np.concatenate(C), "on": np.concatenate(S), "joints": J}


def mirrored(w: Dict[str, Any]) -> Dict[str, Any]:
    flip = np.array([-1.0, 1, 1])
    return {**w, "V": w["V"] * flip, "F": w["F"][:, ::-1], "joints": w["joints"] * flip}


def plumage(w: Dict[str, Any], colours: Sequence[Sequence[float]]) -> Dict[str, Any]:
    """The wing as a painted piece: one small picture holds every colour it has, from shoulder to tip and from shade to light."""
    x, light = np.linspace(0, 1, 512), np.linspace(0.86, 1.10, 32)
    atlas = np.clip(shades(colours, x)[None] * light[:, None, None], 0, 255).astype(np.uint8)
    uv = np.c_[(w["tone"][:, 0] * 511 + 0.5) / 512, (w["tone"][:, 1] * 31 + 0.5) / 32]
    return {"atlas": atlas, "uv": uv, "tri": w["F"], "src": np.arange(len(w["V"]))}


def nodes(w: Dict[str, Any], name: str, root: str) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    """Four bones of its own for a wing, one after the other from `root`, and what each point owes them."""
    made = [{"name": "%s_%s" % (name, j), "at": np.asarray(p, float), "parent": root if i == 0 else i - 1} for i, (j, p) in enumerate(zip(JOINTS, w["joints"]))]
    on, i = w["on"], np.arange(len(w["on"]))
    k = np.clip(np.floor(on), 0, 2).astype(int)               # it goes with the bone before it, and bends into its neighbours just at the joints
    into = np.clip((on - k - 0.75) / 0.25, 0, 1) * 0.5
    late = np.where(k > 0, np.clip((0.25 - (on - k)) / 0.25, 0, 1) * 0.5, 0)
    W = np.zeros((len(on), 4))
    W[i, k] += 1 - into - late
    W[i, k + 1] += into
    W[i, np.maximum(k - 1, 0)] += late
    return made, W
