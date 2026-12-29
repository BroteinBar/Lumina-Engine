# SPDX-License-Identifier: MPL-2.0
"""A character's own head shape, in depth: the base head laid onto a sculpt of his bust.

A portrait says how wide and how high a face is and nothing of how deep. Fitted by that alone every face keeps the base's soft profile: a sloping forehead, a mouth
that lies back, a small chin, a thin neck. `lumina-compile draw-head` draws the bust from the art and sculpts it; this takes the base head's skin onto that sculpt, only
ever along its own surface normal, so that the paint, the weights and the expressions stay where they are. Eyes, lids and lashes move together as one piece each side,
and the skull above the hairline stays, for the hair is fitted to it.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Tuple

import numpy as np


def normals_of(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for c in range(3):
        np.add.at(N, F[:, c], n)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)


def finer(b, prim: Dict[str, Any], near: Callable[[np.ndarray], np.ndarray]) -> None:
    """More points for a piece of skin where `near` says so, everything it carries halved between the old ones. An edge is cut by where it lies, so both sides of a seam cut it alike."""
    acc, g = prim["p"]["attributes"], b.g
    tri = prim["tri"]
    e = np.sort(np.r_[tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], 1)
    u, inv = np.unique(e, axis=0, return_inverse=True)
    inv = inv.reshape(3, -1).T
    cut = near(prim["pos"][u].mean(1))
    n = len(prim["pos"])
    new = np.full(len(u), -1)
    new[cut] = n + np.arange(cut.sum())
    pair = u[cut]
    out = []
    for (a, c, d), (i, j, k) in zip(tri, new[inv]):           # i between a and c, j between c and d, k between d and a
        hit = (i >= 0) * 1 + (j >= 0) * 2 + (k >= 0) * 4
        if hit == 0:
            out += [(a, c, d)]
        elif hit == 7:
            out += [(a, i, k), (i, c, j), (k, j, d), (i, j, k)]
        elif hit in (1, 2, 4):
            a, c, d, i = {1: (a, c, d, i), 2: (c, d, a, j), 4: (d, a, c, k)}[hit]
            out += [(a, i, d), (i, c, d)]
        else:                                                 # two edges cut: turned so that it is the first two
            a, c, d, i, j = {3: (a, c, d, i, j), 6: (c, d, a, j, k), 5: (d, a, c, k, i)}[hit]
            out += [(i, c, j), (a, i, j), (a, j, d)]
    half = lambda x: np.concatenate([x, (x[pair[:, 0]] + x[pair[:, 1]]) / 2])

    def unit(x, w=3):
        x[n:, :w] /= np.linalg.norm(x[n:, :w], axis=1, keepdims=True) + 1e-12
        return x

    J, W = g.read_accessor(acc["JOINTS_0"]).astype(int), g.read_accessor(acc["WEIGHTS_0"]).astype(float)
    jj, ww = np.c_[J[pair[:, 0]], J[pair[:, 1]]], np.c_[W[pair[:, 0]], W[pair[:, 1]]] / 2
    for a in range(8):                                        # a bone both ends hang on counts once
        for c in range(a):
            same = (jj[:, a] == jj[:, c]) & (ww[:, a] > 0)
            ww[same, c] += ww[same, a]
            ww[same, a] = 0
    o = np.argsort(-ww, 1)[:, :4]
    jj, ww = np.take_along_axis(jj, o, 1), np.take_along_axis(ww, o, 1)
    fresh = {}
    for key, a in acc.items():
        x = g.read_accessor(a)
        if key == "JOINTS_0":
            y = np.concatenate([x, jj.astype(x.dtype)])
        elif key == "WEIGHTS_0":
            y = np.concatenate([W, ww / ww.sum(1, keepdims=True)]).astype(np.float32)
        elif key == "POSITION":
            y = half(prim["pos"])
        elif key in ("NORMAL", "TANGENT"):
            y = unit(half(x.astype(float)))
            if key == "TANGENT":
                y[n:, 3] = x[pair[:, 0], 3]
        else:
            y = half(x.astype(float)).astype(x.dtype)
        fresh[key] = b.added(y, a)
    prim["p"]["attributes"] = fresh
    if prim["p"].get("targets"):
        prim["p"]["targets"] = [{k: b.added(half(g.read_accessor(a).astype(float)), a) for k, a in t.items()} for t in prim["p"]["targets"]]
    prim["tri"] = np.array(out)
    prim["p"]["indices"] = b.added(prim["tri"].astype(np.uint32).reshape(-1), prim["p"]["indices"], index=True)
    b.g.bin = bytes(b.bin)
    prim.update(pos=half(prim["pos"]), uv=half(prim["uv"]), normal=unit(half(prim["normal"])))


def column(S: np.ndarray, NS: np.ndarray, at: np.ndarray, mid: float, low: float, high: float) -> Callable[[np.ndarray], np.ndarray]:
    """The sculpt's neck as seen from its own middle: how far out it reaches, by height and by the way one looks (0 ahead, half a turn behind). Where the jaw hides it, it goes on as below."""
    from scipy import ndimage
    ys, ts = np.arange(low, high, 0.004), np.linspace(-np.pi, np.pi, 73)[:-1]
    R = np.full((len(ys), len(ts)), np.nan)
    d = S - [mid, 0, 0]
    d[:, 2] -= np.interp(S[:, 1], at[:, 0], at[:, 1])
    r, t = np.hypot(d[:, 0], d[:, 2]), np.arctan2(d[:, 0], d[:, 2])
    out = (NS[:, 0] * d[:, 0] + NS[:, 2] * d[:, 2]) > 0.2 * r
    i, j = np.floor((S[:, 1] - low) / 0.004).astype(int), np.round((t + np.pi) / (2 * np.pi) * 72).astype(int) % 72
    ok = out & (i >= 0) & (i < len(ys)) & (r < 0.16)
    for a, b, q in zip(i[ok], j[ok], r[ok]):
        R[a, b] = q if np.isnan(R[a, b]) else max(R[a, b], q)
    bad = np.isnan(R)
    k = ndimage.distance_transform_edt(np.c_[bad, bad, bad], return_distances=False, return_indices=True)
    R = np.c_[R, R, R][k[0], k[1]][:, 72:144]
    R = (R + R[:, (72 - np.arange(72)) % 72]) / 2             # the same on both sides
    R = ndimage.gaussian_filter(R, (1.5, 1.0), mode=("nearest", "wrap"))
    return lambda y, t: ndimage.map_coordinates(R, [(y - low) / 0.004, (t + np.pi) / (2 * np.pi) * 72], order=1, mode="nearest")


def lying(over: np.ndarray, under: Dict[str, np.ndarray]) -> np.ndarray:
    """How far forward the surface under each point is, a few millimetres around it evened out."""
    from scipy import ndimage
    from .face_portrait import raster
    lo, hi = over[:, :2].min(0), over[:, :2].max(0)
    size, n = float((hi - lo).max()) * 1.1 + 1e-6, 700
    x, y = ((lo + hi) - size) / 2
    z = raster([{"pos": under["pos"], "tri": under["tri"], "uv": np.zeros((len(under["pos"]), 2))}], (x, y, size), n)[0]
    bad = z < -1e8
    if bad.any():
        z = z[tuple(ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True))]
    z = ndimage.gaussian_filter(z, 0.003 / size * n)
    return ndimage.map_coordinates(z, [(y + size - over[:, 1]) / size * n - 0.5, (over[:, 0] - x) / size * n - 0.5], order=1, mode="nearest")


def above(over: np.ndarray, tri: np.ndarray, under: Dict[str, np.ndarray], least: float) -> np.ndarray:
    """How far each point of a thin sheet must come forward so that the sheet, between its points too, lies `least` in front of what is under it."""
    from .face_portrait import raster
    lo, hi = over[:, :2].min(0), over[:, :2].max(0)
    size, n = float((hi - lo).max()) * 1.1 + 1e-6, 700
    box = (*(((lo + hi) - size) / 2), size)
    z = raster([{"pos": under["pos"], "tri": under["tri"], "uv": np.zeros((len(under["pos"]), 2))}], box, n)[0]
    need = np.zeros(len(over))
    for a in range(5):
        for c in range(5 - a):
            w = np.array([a, c, 4 - a - c]) / 4
            q = np.einsum("k,nkc->nc", w, over[tri])
            i, j = ((q[:, 0] - box[0]) / size * n).astype(int).clip(0, n - 1), ((box[1] + size - q[:, 1]) / size * n).astype(int).clip(0, n - 1)
            miss = np.where(z[j, i] > -1e8, z[j, i] + least - q[:, 2], 0).clip(0)
            for k in range(3):
                if w[k] > 0:
                    np.maximum.at(need, tri[:, k], miss)
    return need


def over_the_iris(b, P, D, F, on, final, skins, same, sizes):
    """The lids brought in front of the iris: a drawn iris is larger than the base's and shows through above a lowered lid as a coloured arc."""
    from scipy.spatial import cKDTree
    balls = [p for p in b.prims if "EyeIris" in p["mat"]]
    if not balls:
        return P, D
    lift = np.zeros(len(P))
    for ring in (final[36:42], final[42:48]):
        o = np.argsort(ring[:4, 0])
        c, half = ring.mean(0), np.ptp(ring[:, 0]) / 2
        near = on & (np.abs(P[:, 0] - c[0]) < 1.3 * half) & (P[:, 1] < c[1] + 1.1 * half) & (P[:, 1] > np.interp(P[:, 0], ring[:4, 0][o], ring[:4, 1][o]) - 0.0003)
        near &= P[:, 2] > np.median(P[near, 2]) - 0.02 if near.any() else near
        tri = F[near[F].all(1)]
        if len(tri):
            lift = np.maximum(lift, above(P, tri, balls[0], 0.0004) * near)
    lift = np.minimum(lift, 0.004)
    P = P + lift[:, None] * [0, 0, 1]
    for p, o in zip(skins, sizes):
        b.moved(p, P[same[o:o + len(p["pos"])]])
    lids = lift > 0
    if lids.any():                                            # lashes and lid lines go along
        tree = cKDTree(P[lids])
        for p in b.prims:
            if "Eyeline" in p["mat"] or "Eyelash" in p["mat"]:
                d, i = tree.query(p["pos"])
                b.moved(p, p["pos"] + (lift[lids][i] * np.clip(1 - d / 0.006, 0, 1))[:, None] * [0, 0, 1])
    return P, D + lift[:, None] * [0, 0, 1]


def side_plane(N: np.ndarray, P: np.ndarray, mid: float, width: float, chin: float, top: float, ear: float, on: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The side of the face, from the temple to the jaw, lit as one even curve: light that grazes it breaks into islands on the smallest hollow, and they read as bruises."""
    x, y, z = np.abs(P[:, 0] - mid), P[:, 1], P[:, 2]
    tall = top - chin
    ball = np.c_[(P[:, 0] - mid) / (0.5 * width) ** 2, (y - (chin + 0.55 * tall)) / (0.9 * tall) ** 2, (z - ear) / (0.62 * width) ** 2]
    ball /= np.linalg.norm(ball, axis=1, keepdims=True) + 1e-12
    w = 0.9 * smooth((x / width - 0.30) / 0.12) * smooth((z - ear + 0.035) / 0.015) * smooth((0.545 - x / width) / 0.03) * smooth((y - chin) / (0.15 * tall)) * on
    out = N * (1 - w[:, None]) + ball * w[:, None]
    return out / (np.linalg.norm(out, axis=1, keepdims=True) + 1e-12), w


def as_wide(P: np.ndarray, tri: np.ndarray, final: np.ndarray, mid: float) -> np.ndarray:
    """How many times as wide the jaw must be at each point's height for its outline from the front to be the drawn one. A sculpt gives a chin its depth; its width was drawn."""
    from scipy import ndimage
    from .face_portrait import raster
    n, size = 1200, float(np.ptp(P[:, 0])) * 1.3
    low = P[:, 1].min()
    on = raster([{"pos": P, "tri": tri, "uv": np.zeros((len(P), 2))}], (mid - size / 2, low - 0.02, size), n)[1] >= 0
    rows = np.nonzero(on.any(1))[0]
    ys = low - 0.02 + size - (rows + 0.5) / n * size
    have = np.array([np.ptp(np.nonzero(on[j])[0]) for j in rows]) / n * size / 2
    jaw = np.array([((final[i, 1] + final[16 - i, 1]) / 2, np.abs(final[16 - i, 0] - final[i, 0]) / 2) for i in range(3, 8)])[::-1]
    at = np.interp(jaw[:, 0], ys[::-1], have[::-1])
    jaw[:, 1] *= np.interp((final[2, 1] + final[14, 1]) / 2, ys[::-1], have[::-1]) / (np.abs(final[14, 0] - final[2, 0]) / 2)      # in proportion to this head's own cheeks
    ratio = np.clip(jaw[:, 1] / np.maximum(at, 1e-3), 0.9, 1.25)
    y = np.r_[jaw[0, 0] - 0.004, jaw[:, 0], jaw[-1, 0] + 0.02]
    k = np.interp(np.linspace(y[0], y[-1], 200), y, np.r_[ratio[0], ratio, 1.0])
    return np.interp(P[:, 1], np.linspace(y[0], y[-1], 200), ndimage.gaussian_filter1d(k, 8, mode="nearest"))


def smooth(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def in_place(S: np.ndarray, LS: np.ndarray, L: np.ndarray) -> np.ndarray:
    """The sculpt `S` with its landmarks `LS` (68 x 3) brought to the head's own (68 x 2, metres): size and place first, then the features one by one, fading out below the chin."""
    from scipy.interpolate import RBFInterpolator
    use = np.r_[2:15, 17:60]
    a, b = LS[use, :2] - LS[use, :2].mean(0), L[use] - L[use].mean(0)
    k = float((a * b).sum() / (a * a).sum())
    move = L[use].mean(0) - k * LS[use, :2].mean(0)
    P, Q = S * k, LS * k
    P[:, :2] += move
    Q[:, :2] += move
    face = np.linalg.norm(L[2] - L[14])
    mid, t = L[use].mean(0), np.linspace(0, 2 * np.pi, 20, endpoint=False)
    ring = mid + np.c_[np.cos(t), np.sin(t)] * face * 1.3
    f = RBFInterpolator(np.r_[Q[use, :2], ring], np.r_[L[use] - Q[use, :2], np.zeros_like(ring)], kernel="thin_plate_spline", smoothing=1e-6)
    near = np.linalg.norm(P[:, :2] - mid, axis=1) < face * 1.3
    P[near, :2] += f(P[near, :2])
    return P


def fit(b, final: np.ndarray, sculpt: Dict[str, np.ndarray], log: Callable[[str], None], hairline: float = 0.0, neck: float = 0.03, times: int = 2) -> Dict[str, Any]:
    """Moves the bundle's head in place. `final`: the face's landmarks on the head, metres. `neck`: how far below the neck joint the new neck has run out into the base's."""
    import scipy.sparse as sp
    from scipy.sparse.linalg import splu
    from scipy.spatial import cKDTree
    from .face_portrait import is_face, is_skin
    skins = [p for p in b.prims if is_skin(p["mat"]) or ("Body" in p["mat"] and "SKIN" in p["mat"])]
    neck_y, crown = b.joint("neck")[1], final[17:27, 1].max() + 0.5 * np.linalg.norm(final[2] - final[14])
    for again in range(times):
        for p in skins:
            finer(b, p, lambda q: (q[:, 1] > neck_y - 0.06) & (q[:, 1] < crown) & (np.abs(q[:, 0] - final[27:31, 0].mean()) < 0.16))
    sizes = np.cumsum([0] + [len(p["pos"]) for p in skins])
    P0 = np.concatenate([p["pos"] for p in skins])
    F0 = np.concatenate([p["tri"] + o for p, o in zip(skins, sizes)])
    _, first, same = np.unique(np.round(P0, 5), axis=0, return_index=True, return_inverse=True)     # points doubled along the seams move together
    same = same.reshape(-1)
    P, F = P0[first].copy(), same[F0]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
    face_pt = np.zeros(len(P), bool)
    face_pt[same[:sizes[1]] if is_skin(skins[0]["mat"]) else same[sizes[1]:]] = True

    S = in_place(np.asarray(sculpt["v"], float), np.asarray(sculpt["landmarks"], float), final)
    G = np.asarray(sculpt["f"], int)
    NS = normals_of(S, G)
    width = np.linalg.norm(final[2] - final[14])
    _eye, nose, chin, brow = final[36:48, 1].mean(), final[33, 1], final[8, 1], final[17:27, 1].max()
    mid = final[27:31, 0].mean()
    # depth: where the cheeks, the nose and the chin of both lie at the same distance on the whole
    front = (P[:, 1] > chin) & (P[:, 1] < brow) & (np.abs(P[:, 0] - mid) < 0.42 * width) & (normals_of(P, F)[:, 2] > 0.35) & (P[:, 2] > np.median(P[face_pt, 2]))
    ahead = NS[:, 2] > 0.2
    tree = cKDTree(S[ahead][:, :2])
    near = tree.query(P[front][:, :2], k=6)[1]
    S[:, 2] += np.median(P[front, 2] - S[ahead][near, 2].max(1))

    # which points follow the sculpt, which stay, which only go along
    x, y, z = np.abs(P[:, 0] - mid), P[:, 1], P[:, 2]
    top = brow + (hairline or 0.62 * (brow - nose))
    eyes = np.minimum(*[np.linalg.norm((P[:, :2] - final[e].mean(0)) / [0.36 * width * 0.62, 0.36 * width * 0.42], axis=1) for e in (slice(36, 42), slice(42, 48))])
    ear_z = P[face_pt & (x > 0.52 * width) & (y < brow) & (y > nose)][:, 2]
    ear_front = ear_z.min() if len(ear_z) else z.min()
    follows = np.ones(len(P))
    follows = np.where(z > ear_front, smooth((eyes - 0.8) / 0.8), 1.0)                       # the lids stay, and the brow swells out of them without a step
    follows *= 1 - smooth((x / width - 0.42) / 0.08) * smooth((y - nose + 0.32 * width) / (0.2 * width)) * (y < top)                  # ears and what they stand on
    follows *= 1 - smooth((y - brow) / (top - brow) * 1.4 - 0.4)                             # the hair starts where the skull is still the base's
    lips = np.linalg.norm((P[:, :2] - final[48:60].mean(0)) / [0.21 * width, 0.05 * width], axis=1) < 1
    follows[lips & (z > ear_front)] = 0.15
    follows[np.linalg.norm((P[:, :2] - final[33]) / [0.13 * width, 0.05 * width], axis=1) < 1] = 0.1      # nostrils fold
    follows *= 1 - smooth((x / width - 0.30) / 0.16) * smooth((y - brow) / (0.25 * (brow - nose)))                                                        # hair over the temples
    floor = b.joint("neck")[1] - neck
    follows *= smooth((y - floor) / 0.03)
    still = (y > top + 0.10 * width) | (y < floor - 0.10)
    behind = (z < ear_front - 0.01) & (y > np.where(face_pt, nose, brow))                                              # the back of the skull, under the hair
    still |= behind
    follows[behind] = 0

    e = np.r_[F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]
    e = np.unique(np.sort(e, 1), axis=0)
    region = y > floor - 0.16
    w = 1.0 / np.maximum(np.linalg.norm(P[e[:, 0]] - P[e[:, 1]], axis=1), 1e-3)
    w = w / np.median(w)
    A = sp.coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (len(P), len(P))).tocsr()
    lap = sp.diags(np.asarray(A.sum(1)).ravel()) - A
    tree, start = cKDTree(S), P.copy()
    # each eye keeps its shape, and lids, lashes and ball go as one to the depth of the sculpt's own lids
    socket = ((eyes < 0.8) & (z > ear_front)).astype(float)
    rim = (eyes > 0.45) & (eyes < 0.8) & (z > ear_front) & (normals_of(P, F)[:, 2] > 0.3)
    under = rim & (y < np.where(P[:, 0] < mid, final[36:42, 1].mean(), final[42:48, 1].mean()))      # the lower lid: over the upper one hangs the brow
    near = cKDTree(S[ahead][:, :2]).query(P[under][:, :2], k=8)[1]
    shift = np.array([0, 0, float(np.median(np.median(S[ahead][near, 2], 1) - P[under, 2]))])
    # the neck: straight out from its middle, for the nearest place on a sculpt may be the jaw
    skull = np.array(b.joint("head"))
    levels = np.arange(floor - 0.03, brow, 0.01)
    # hair makes a sculpt's head deeper than the skull under it: behind the ears its depth is drawn in until the backs of both heads agree, or the neck stands out behind him
    tall = brow - nose
    ours = P[(y > brow) & (y < top + tall), 2].min()
    theirs = np.percentile(S[(S[:, 1] > brow) & (S[:, 1] < top + tall), 2], 0.5)
    axis = skull[2]
    deep = float(np.clip((axis - ours) / max(axis - theirs, 1e-3), 0.6, 1.1))
    S = S.copy()
    S[:, 2] = np.where(S[:, 2] < axis, axis + (S[:, 2] - axis) * deep, S[:, 2])
    NS, tree = normals_of(S, G), cKDTree(S)
    at = np.array([(q, np.interp(q, [b.joint("neck")[1], skull[1]], [b.joint("neck")[2], skull[2]])) for q in levels])
    reach = column(S, NS, at, mid, floor - 0.03, brow)
    way = np.arctan2(P[:, 0] - mid, P[:, 2] - np.interp(y, at[:, 0], at[:, 1]))
    neckish = ~face_pt & (y > floor - 0.03) & (y < np.where(np.abs(way) > 1.6, brow, nose)) & ~behind
    from_mid = np.hypot(P[:, 0] - mid, P[:, 2] - np.interp(y, at[:, 0], at[:, 1]))
    nape = smooth((np.abs(way) - 1.2) / 0.8)
    grip = smooth((y - floor) / 0.04) * smooth((0.135 - from_mid) / 0.04) * (1 - nape * smooth((y - nose) / (brow - nose)))      # it runs out over the shoulders, and into the skull behind
    level = chin - 0.010 + (brow - chin) * smooth((np.abs(way) - 1.75) / 0.45)                  # how high the neck is open to view
    for turn, soft in enumerate((8, 8, 4, 4, 2, 2, 1, 1, 0.5, 0.5, 0.35, 0.35)):
        N = normals_of(P, F)
        d, i = tree.query(P, k=24)
        fits = np.einsum("ijk,ik->ij", NS[i], N)
        cost = d + 0.03 * (1 - fits)                          # the nearest place that looks the same way
        j = i[np.arange(len(P)), cost.argmin(1)]
        gap = np.einsum("ij,ij->i", S[j] - P, N)
        sure = follows * (NS[j] * N).sum(1).clip(0, 1) * (np.abs(gap) < 0.09)
        c = np.c_[np.full(len(P), mid), np.interp(P[:, 1], at[:, 0], at[:, 1])]
        out = P[:, [0, 2]] - c
        rad = np.linalg.norm(out, axis=1) + 1e-9
        far = reach(np.minimum(P[:, 1], level), np.arctan2(out[:, 0], out[:, 1])) - rad - 0.012 * nape * smooth((P[:, 1] - chin) / (nose - chin))      # room for the hair on it
        N[neckish] = np.c_[out[:, 0] / rad, np.zeros(len(P)), out[:, 1] / rad][neckish]
        gap = np.where(neckish, far, gap)
        sure = np.where(neckish, grip, sure)
        want = sp.diags(sure + 50.0 * still + 5.0 * socket)
        aim = (sure * gap)[:, None] * N + 5.0 * socket[:, None] * (start + shift - P)
        u = splu((want + soft * 0.25 * lap @ lap + 0.02 * soft * lap + 1e-6 * sp.eye(len(P))).tocsc()).solve(
            np.where(still[:, None], 50.0 * (start - P), aim))
        u[~region] = 0
        P = P + u
    D = P - start
    many = np.maximum(np.asarray(A.sum(1)).ravel(), 1e-9)[:, None]
    loose = np.where(neckish | (~face_pt), 1.0, 0.04)[:, None]
    for _ in range(25):                                        # what is left of folds, out of the way the skin went and not out of its shape
        D = D + 0.5 * loose * ((A @ D) / many - D)
    held = smooth((1.0 - eyes) / 0.25) * (z > ear_front)
    D = D * (1 - held[:, None]) + shift * held[:, None]
    # one face, not two halves
    m = cKDTree(start).query(np.c_[2 * mid - start[:, 0], start[:, 1:]])
    pair = m[0] < 0.004
    D[pair] = (D[pair] + D[m[1][pair]] * [-1, 1, 1]) / 2
    P = start + D
    sheet = next(p for p in skins if is_skin(p["mat"]))
    shell = same[sizes[[p is sheet for p in skins].index(True)]:][:len(sheet["pos"])]
    lip, low = final[57, 1], P[shell, 1].min()
    hang = np.clip(chin - 0.0008 - low, -0.008, 0.012)        # the chin ends where it was drawn: a few millimetres more make a broad one long and narrow
    P[shell, 1] += hang * np.clip((lip - P[shell, 1]) / (lip - low), 0, 1) ** 1.5
    for _ in range(2):
        wide = as_wide(P[shell], sheet["tri"], final, mid)
        x_new = mid + (P[shell, 0] - mid) * wide
        P[shell, 0] = x_new
    D = P - start
    skin_tree = cKDTree(start[face_pt])
    DF = D[face_pt]
    for p, o in zip(skins, sizes):
        k = same[o:o + len(p["pos"])]
        b.moved(p, P[k])
    for p in b.prims:
        if any(p is q for q in skins) or not (is_face(p["mat"]) or "Eye" in p["mat"]):
            continue
        if "_EYE" in p["mat"]:
            b.moved(p, p["pos"] + shift)
            continue
        d, i = skin_tree.query(p["pos"], k=6)
        g = 1 / (d + 1e-4) ** 2
        go = (DF[i] * g[..., None]).sum(1) / g.sum(1, keepdims=True)
        if "Mouth" in p["mat"]:                               # teeth and tongue: one piece, a little behind the lips
            go = np.array([0, 0, np.median(DF[np.linalg.norm((start[face_pt][:, :2] - final[48:60].mean(0)) / [0.12 * width, 0.04 * width], axis=1) < 1, 2]) - 0.004])
        b.moved(p, p["pos"] + go)
        if "Mouth" in p["mat"]:                               # and nowhere through the hollow under the lower lip
            face = next(q for q in skins if is_skin(q["mat"]))
            b.moved(p, p["pos"] - [0, 0, max(float((p["pos"][:, 2] + 0.003 - lying(p["pos"], face)).max()), 0.0)])
    face_skin = next(p for p in skins if is_skin(p["mat"]))
    for p in b.prims:
        if "Brow" in p["mat"]:                                # drawn on a strip of its own, which a stronger brow would cut
            for again in range(2):
                finer(b, p, lambda q: np.ones(len(q), bool))
            b.moved(p, np.c_[p["pos"][:, :2], lying(p["pos"], face_skin)])
            b.moved(p, p["pos"] + above(p["pos"], p["tri"], face_skin, 0.0006)[:, None] * [0, 0, 1])
    P, D = over_the_iris(b, P, D, F, face_pt, final, skins, same, sizes)
    N = normals_of(P, F)
    jaw = face_pt & (y < nose + 0.04 * width)
    temple = face_pt & (y > nose) & (y < top) & (x < 0.50 * width) & (eyes > 1.3) & (z > ear_front)
    broad = smooth((x / width - 0.30) / 0.10) * (jaw | temple)                                        # from the cheekbone down to the corner of the jaw it is one plane
    for turn in range(40):                                    # light falls on planes, not on every little dent of a sculpt
        N = N + (1.0 if turn < 10 else broad[:, None]) * (A @ N) / many
        N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
    N, plane = side_plane(N, P, mid, width, chin, top, ear_front, face_pt)
    for p, o in zip(skins, sizes):
        k = same[o:o + len(p["pos"])]
        t = np.maximum(np.clip(np.linalg.norm(D[k], axis=1) / 0.002, 0, 1), np.maximum(jaw, plane > 0)[k])[:, None]                       # what did not move keeps the normals it was drawn with
        n = p["normal"] * (1 - t) + N[k] * t
        b.write(p["p"]["attributes"]["NORMAL"], n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12))
    b.g.bin = bytes(b.bin)
    left = np.abs(np.einsum("ij,ij->i", S[tree.query(P)[1]] - P, N))[(follows == 1) & face_pt]
    report = {"eyes_mm": round(1e3 * float(shift[2]), 1), "moved_mm": round(1e3 * float(np.linalg.norm(D[face_pt], axis=1).max()), 1), "off_mm": round(1e3 * float(np.median(left)), 2)}
    log("[lumina] head: laid onto the sculpt; moved up to %.0f mm, the skin lies %.1f mm off it" % (report["moved_mm"], report["off_mm"]))
    fit.last = S, G
    return report
