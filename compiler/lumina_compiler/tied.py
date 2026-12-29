# SPDX-License-Identifier: MPL-2.0
"""Cloth that is wound and tied: wraps on an arm that begin and end exactly where the recipe says, and a sash with a knot and tails.

A sculptor guesses how long a bandage is, because the one drawing it sees has no scale. Here the length is a number. Along an arm
it is counted 0 at the elbow, 1 at the wrist, 2 at the knuckles, and below 0 up the upper arm in lengths of the forearm, so the
same number fits every body and can be read off a drawing."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import drawn_garment as dg
from . import drawn_hair as dh
from .schemas import ManifestError

FINGERS = ("Index", "Middle", "Ring", "Little")


def clip(V: np.ndarray, F: np.ndarray, field: np.ndarray, *carried: np.ndarray) -> List[np.ndarray]:
    """The part of a mesh where `field` (one number per point) is not below 0, cut straight through the triangles, so the edge is
    a clean line whatever the triangles are. Returns [V, F, *carried], values on the cut blended."""
    keep = field >= 0
    n = keep[F].sum(1)
    whole = F[n == 3]
    new: Dict[Tuple[int, int], int] = {}
    pairs: List[Tuple[int, int]] = []

    def at(i, j):
        k = (min(i, j), max(i, j))
        if k not in new:
            new[k] = len(V) + len(pairs)
            pairs.append(k)
        return new[k]
    T = []
    for t in F[(n == 1) | (n == 2)]:
        k = keep[t]
        r = int(np.nonzero(k if k.sum() == 1 else ~k)[0][0])  # the odd one out first, the order kept
        a, b, c = (int(t[(r + j) % 3]) for j in range(3))
        p, q = at(a, b), at(a, c)
        T += [[a, p, q]] if k.sum() == 1 else [[p, b, c], [p, c, q]]
    out = [V, *carried]
    if pairs:
        e = np.array(pairs)
        u = field[e[:, 0]] / (field[e[:, 0]] - field[e[:, 1]])
        out = [np.concatenate([x, x[e[:, 0]] + (x[e[:, 1]] - x[e[:, 0]]) * u.reshape(-1, *[1] * (x.ndim - 1))]) for x in out]
    F = np.concatenate([whole, np.array(T, int).reshape(-1, 3)])
    used, i = np.unique(F, return_inverse=True)
    return [out[0][used], np.asarray(i).reshape(-1, 3), *(x[used] for x in out[1:])]


# ---------------------------------------------------------------------------------------- the arm

def arm_line(body: dg.Body, side: str) -> np.ndarray:
    """Shoulder, elbow, wrist and knuckles, arms lowered."""
    wrist = body.at(side + "Hand")
    first = [body.at(side + f + "Proximal") for f in FINGERS if side + f + "Proximal" in body.joints]
    fore = wrist - body.at(side + "LowerArm")
    knuckles = np.mean(first, 0) if first else wrist + fore * 0.35
    return np.stack([body.at(side + "UpperArm"), body.at(side + "LowerArm"), wrist, knuckles])


def along(V: np.ndarray, line: np.ndarray) -> np.ndarray:
    """Every point's place on the arm's scale."""
    sh, el, wr, kn = line
    fore = np.linalg.norm(wr - el)
    a, b, c = (el - sh) / np.linalg.norm(el - sh), (wr - el) / fore, (kn - wr) / np.linalg.norm(kn - wr)
    t, u, h = (V - el) @ b / fore, (V - el) @ a / fore, (V - wr) @ c / np.linalg.norm(kn - wr)
    return np.where(t < 0, np.minimum(u, 0), np.where(t > 1, 1 + np.maximum(h, 0), t))


def reach_of(p: Dict[str, Any], where: str) -> Optional[Tuple[float, float]]:
    r = p.get("reach")
    if r is None:
        return None
    if not (isinstance(r, (list, tuple)) and len(r) == 2 and all(isinstance(x, (int, float)) for x in r) and -1 <= r[0] < r[1] - 0.05 and r[1] <= 2.2):
        raise ManifestError("%s: reach is [from, to] along the arm: 0 the elbow, 1 the wrist, 2 the knuckles, not %r" % (where, r))
    return float(r[0]), float(r[1])


def to_reach(V: np.ndarray, F: np.ndarray, body: dg.Body, side: str, reach: Tuple[float, float]) -> Tuple[np.ndarray, np.ndarray]:
    """A sculpted cuff made exactly as long as asked: stretched along the arm where it is too short, cut where it is too long."""
    line, (a, b) = arm_line(body, side), reach
    if b > 1.1:
        raise ManifestError("draw-outfit: a sculpted cuff ends at the wrist; for `reach` up to %.2f, over the hand, add `grown: true`" % b)
    fore = line[2] - line[1]
    t = (V - line[1]) @ fore / (fore @ fore)
    lo, hi = np.percentile(t, [0.5, 99.5])
    lo, hi = min(lo, hi - 0.1), max(hi, lo + 0.1)
    new = t
    if lo > a or hi < b:
        x, y = max(lo, a) if lo <= a else lo, hi if hi < b else min(hi, b)
        new = a + (t - x) * (b - a) / (y - x)
    V = V + (new - t)[:, None] * fore
    V, F, t = clip(V, F, np.minimum(new - a, b - new), new)
    return V, F


def wrap(body: dg.Body, side: str, reach: Tuple[float, float], room: float = 0.0035, thick: float = 0.0022) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Cloth wound round an arm, grown from its skin: from `reach[0]` to `reach[1]`, over the palm if it goes that far. Fingers
    and the end of the thumb stay free. Returns (V, F, weights): it bends exactly as the skin under it does."""
    from .grown_coat import two_walls
    V, W, F = dg.fine_skin(body, 2)
    J, line = body.joints, arm_line(body, side)
    own = W[:, [k for k, j in enumerate(J) if j.startswith(side) and any(w in j for w in ("UpperArm", "LowerArm", "Hand", "Thumb", *FINGERS))]].sum(1)
    near = own > 0.5
    F = F[near[F].all(1)]
    t = along(V, line)
    a, b = reach
    end = [k for k, j in enumerate(J) if j.startswith(side) and ("ThumbIntermediate" in j or "ThumbDistal" in j)]
    free = 0.5 - W[:, end].sum(1) if end else np.ones(len(V))
    if b > 1:                                                 # the fork of the thumb: what sticks out past its first joint is not wound
        t = np.where(W[:, end].sum(1) > 0.5, np.maximum(t, 1.0), t) if end else t
    V, F, W = clip(V, F, np.minimum(np.minimum(t - a, b - t), free * 0.6), W)
    big = dh.pieces_of(F, len(V))
    used, F = np.unique(F[big == big.max()], return_inverse=True)
    V, W, F = V[used], W[used], np.asarray(F).reshape(-1, 3)
    A, deg = dh.neighbours(F, len(V))
    N = dg.spread(A, deg, dh.vertex_normals(V, F), 4)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
    return (*two_walls(V + N * (room + thick), F, thick), np.concatenate([W, W]) / np.maximum(np.concatenate([W, W]).sum(1, keepdims=True), 1e-9))


# ---------------------------------------------------------------------------------------- the sash

def sash(ring: np.ndarray, centre: np.ndarray, height: float, tall: float, colour: Sequence[float], side: str = "left", at: float = 38.0,
         tails: float = 0.40, wide: float = 0.085, ends: int = 2, thick: float = 0.007) -> Dict[str, Any]:
    """A long cloth wound round the waist and tied: folds round the body, a knot `at` degrees from the front on the hero's `side`,
    and `ends` tails hanging `tails` metres. `ring` is the outline `drawn_garment.band` measured, starting at the front.

    Returns V, F, paint, and the tails' spring joints: {"V", "F", "baked", "nodes", "hold": (tail of each point or -1, place along it 0..1)}."""
    parts: List[Dict[str, np.ndarray]] = []
    sign = 1.0 if side == "left" else -1.0
    turn = sign * np.radians(at)
    middle = centre * [1, 0, 1]

    def outline(th):
        n = len(ring)
        return np.interp(np.mod(th, 2 * np.pi), np.arange(n + 1) * 2 * np.pi / n, np.r_[ring, ring[0]])

    def add(P, T, shade, tail=-1, along=None):
        parts.append({"V": P, "F": T, "shade": np.clip(shade, 0, 1), "tail": np.full(len(P), tail), "along": np.zeros(len(P)) if along is None else along})
    # round the body: an open strip of cloth, gathered into folds that all run into the knot
    n, m = 160, 25
    th = turn + np.arange(n) * 2 * np.pi / n
    gap = np.abs((th - turn + np.pi) % (2 * np.pi) - np.pi)
    pull = np.exp(-(gap / 0.55) ** 2)                         # narrower where the knot pulls it together
    v = np.linspace(-1, 1, m)
    rows = []
    shade = []
    for j, x in enumerate(v):
        wave = 0.5 + 0.5 * np.cos(np.pi * (2.9 * x + 0.8 * x * x + 0.75 * np.sin(th - turn) + 0.40 * np.sin(2 * (th - turn) + 1.0)))
        lip = np.sqrt(np.clip(1 - x ** 6, 0, 1))
        r = outline(th) + thick * (0.35 + 0.75 * wave) * lip
        y = height + x * tall / 2 * (1 - 0.30 * pull) + 0.10 * tall * np.sin(th - turn) * np.sign(sign)
        rows.append(np.c_[np.sin(th) * r + middle[0], y, np.cos(th) * r + middle[2]])
        shade.append(0.30 + 0.70 * wave * (0.55 + 0.45 * lip))
    from .grown_coat import facing, grid
    P, T = grid(rows, closed=True)
    add(P, facing(P, T, np.c_[np.full(len(P), middle[0]), P[:, 1], np.full(len(P), middle[2])]), np.concatenate(shade))
    out = np.array([np.sin(turn), 0, np.cos(turn)])
    across = np.array([np.cos(turn), 0, -np.sin(turn)]) * sign   # away from the middle of the body
    knot = middle + [0, height, 0] + out * (outline(np.array([turn]))[0] + thick + 0.35 * tall * 0.5)
    # the knot: a flattened ball of cloth with creases running over it, and the turn of cloth that holds it
    a, b = np.meshgrid(np.linspace(0, np.pi, 22), np.arange(36) * 2 * np.pi / 36, indexing="ij")
    ball = np.stack([np.sin(a) * np.cos(b), np.cos(a), np.sin(a) * np.sin(b)], -1).reshape(-1, 3)
    crease = 0.5 + 0.5 * np.cos(9 * (ball[:, 0] * 0.75 + ball[:, 1] * 0.55) + 1.5 * ball[:, 1])
    big = np.array([0.62, 0.56, 0.36]) * tall
    B = ball * big * (0.90 + 0.13 * crease[:, None])
    P = knot + B[:, :1] * across + B[:, 1:2] * [0, 1, 0] + B[:, 2:] * out
    T = grid([np.arange(36)[:, None] * [1.0, 0, 0]] * 22, closed=True)[1]
    add(P, facing(P, T, np.tile(knot, (len(P), 1))), 0.35 + 0.65 * crease)
    # the tails: strips that leave the knot narrow, widen, fold along their length and end at a slant
    nodes: List[Dict[str, Any]] = []
    k, w = 30, 17
    for e in range(int(ends)):
        long = tails * (1.0 if e == 0 else 0.80 ** e)
        t, u = np.meshgrid(np.linspace(0, 1, k), np.linspace(-1, 1, w), indexing="ij")
        spread = wide * (0.40 + 0.60 * np.clip(t / 0.45, 0, 1) ** 0.8)
        lean = 0.030 + (0.055 if e % 2 else -0.028)           # one falls beside the other
        x = u * spread / 2 + lean * np.clip(t * 2.2, 0, 1) ** 0.7 + (0.018 * t if e % 2 else -0.012 * t)
        y = -t * long - 0.035 * (u * 0.5 + 0.5) * t * (1 if e % 2 else -1) - 0.20 * tall
        fold = np.cos(np.pi * (u * 1.9 + 0.5 * e + 0.25 * np.sin(3 * t)))
        z = 0.010 * fold * np.clip(t * 5, 0.3, 1) + 0.006 + 0.007 * e - 0.012 * np.clip(t * 4, 0, 1)
        C = knot + x.reshape(-1, 1) * across + y.reshape(-1, 1) * [0, 1, 0] + z.reshape(-1, 1) * out
        front = C.reshape(k, w, 3)
        P1, T1 = grid(list(front))
        away = P1 - out * 0.05
        T1 = facing(P1, T1, away)
        lit = (0.38 + 0.62 * (0.5 + 0.5 * fold)).reshape(-1)
        P2, T2 = P1 - out * 0.0022, T1[:, ::-1]               # both sides of the cloth, sewn at the rim
        rim = np.r_[np.arange(w), np.arange(1, k) * w + w - 1, (k - 1) * w + np.arange(w - 2, -1, -1), np.arange(k - 2, 0, -1) * w]
        nxt = np.roll(rim, -1)
        sew = np.concatenate([np.c_[rim, nxt, rim + len(P1)], np.c_[nxt, nxt + len(P1), rim + len(P1)]])
        P, T = np.concatenate([P1, P2]), np.concatenate([T1, T2 + len(P1), sew])
        mid = np.tile(P.mean(0), (len(P), 1))
        n_ = np.cross(P[sew[:, 1]] - P[sew[:, 0]], P[sew[:, 2]] - P[sew[:, 0]])
        if (n_ * (P[sew].mean(1) - mid[0])).sum() < 0:
            T = np.concatenate([T1, T2 + len(P1), sew[:, ::-1]])
        add(P, T, np.r_[lit, lit * 0.72], e, np.r_[t.ravel(), t.ravel()])
        for j in range(5):
            s = front[int(round(j / 4 * (k - 1)))].mean(0)
            nodes.append({"name": "end%d_%d" % (e, j), "at": s, "parent": len(nodes) - 1 if j else "hips"})
    base, V, F = 0, [], []
    for q in parts:
        V.append(q["V"])
        F.append(q["F"] + base)
        base += len(q["V"])
    V, F = np.concatenate(V), np.concatenate(F)
    shade, tail, along_ = (np.concatenate([q[c] for q in parts]) for c in ("shade", "tail", "along"))
    x = np.linspace(0, 1, 256)
    tone = 0.52 + 0.20 * _step(x, 0.42) + 0.28 * _step(x, 0.66)      # three flat tones, as a cel painter lays them
    c = np.asarray(colour, float)
    atlas = np.clip(np.tile((c[None] * tone[:, None])[None], (16, 1, 1)), 0, 255).astype(np.uint8)
    uv = np.c_[np.clip(shade, 0.01, 0.99), np.full(len(V), 0.5)]
    return {"V": V, "F": F, "baked": {"src": np.arange(len(V)), "tri": F, "uv": uv, "atlas": atlas}, "nodes": nodes, "tail": tail, "along": along_}


def _step(x: np.ndarray, at: float, soft: float = 0.03) -> np.ndarray:
    u = np.clip((x - at) / soft * 0.5 + 0.5, 0, 1)
    return u * u * (3 - 2 * u)


def hold(made: Dict[str, Any], joints: Sequence[str]) -> np.ndarray:
    """Weights: the sash goes with the hips, each tail with its own chain."""
    n, big = len(joints), np.zeros((len(made["V"]), len(joints) + len(made["nodes"])))
    big[:, list(joints).index("hips")] = 1
    for e in np.unique(made["tail"][made["tail"] >= 0]):
        own = np.nonzero(made["tail"] == e)[0]
        s = np.clip(made["along"][own], 0, 1) * 4
        j = np.minimum(s.astype(int), 3)
        big[own] = 0
        big[own, n + 5 * e + j] = 1 - (s - j)
        big[own, n + 5 * e + j + 1] = s - j
    return big


# ------------------------------------------------------------------------------- where a drawing stops

def cut_to(V: np.ndarray, F: np.ndarray, drawn: Sequence[Tuple[np.ndarray, Dict[str, float], float]], near: float = 0.09) -> List[np.ndarray]:
    """A piece grown from the body, cut back along the edge the drawings give it: armholes and a neckline where they show the bare
    mannequin or skin. `drawn`: (cloth mask, camera, yaw) per picture. Only within `near` metres of an edge the piece already has: a
    patch the model forgot in the middle of a leg is not an opening. Returns [V, F, field]."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from .grown_coat import rims
    A, deg = dh.neighbours(F, len(V))
    N = dg.spread(A, deg, dh.vertex_normals(V, F), 6)
    total, weight = np.zeros(len(V)), np.zeros(len(V))
    for cloth, cam, yaw in drawn:
        px = cam["size"] / cloth.shape[0]
        d = np.where(cloth, ndimage.distance_transform_edt(cloth), -ndimage.distance_transform_edt(~cloth)) * px
        q = np.clip(dh.pixels(V, cam, yaw, cloth.shape[0]).astype(int), 0, cloth.shape[0] - 1)
        w = np.clip(dh.turn(N, yaw)[:, 2], 0, 1) + 1e-3
        total += w * np.clip(d[q[:, 1], q[:, 0]], -0.03, 0.03)
        weight += w
    field = dg.spread(A, deg, (total / weight)[:, None], 10)[:, 0]
    edge = np.unique(rims(F))
    if len(edge):
        field = np.maximum(field, (cKDTree(V[edge]).query(V)[0] - near) * 0.5)
    if (field[F] < 0).all(1).mean() > 0.4:                    # that is not an armhole: the drawing is of something else
        return [V, F, np.ones(len(V))]
    V, F, field = clip(V, F, field, field)
    size = dh.pieces_of(F, len(V))
    used, F = np.unique(F[size > 0.05 * size.max()], return_inverse=True)
    return [V[used], np.asarray(F).reshape(-1, 3), field[used]]
