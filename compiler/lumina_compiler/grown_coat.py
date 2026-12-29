# SPDX-License-Identifier: MPL-2.0
"""A coat cut to the character instead of sculpted: body and sleeves grown from the skin, a skirt lofted from the waist, a folded
collar and turned-back cuffs. The front stands open where the drawing shows it open.

A sculptor sees one picture and guesses the rest: it melts sleeves to ribs and gives every fold the same soft lumps. Here the armpit
is a seam by construction, the cloth bends as the body does, and the drawing supplies lapels, seams, toggles and folds."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

from . import drawn_garment as dg
from . import drawn_hair as dh

THICK = 0.003


def rims(F: np.ndarray) -> np.ndarray:
    """Directed edges that belong to one triangle only."""
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    _, i, c = np.unique(np.sort(e, 1), axis=0, return_inverse=True, return_counts=True)
    return e[c[np.asarray(i).ravel()] == 1]


def loops(F: np.ndarray) -> List[np.ndarray]:
    """The rims as chains of points."""
    after: Dict[int, int] = {int(a): int(b) for a, b in rims(F)}
    out = []
    while after:
        a = next(iter(after))
        line = [a]
        while a in after:
            a = after.pop(a)
            if a == line[0]:
                break
            line.append(a)
        out.append(np.array(line))
    return out


def even_rim(V: np.ndarray, F: np.ndarray, times: int = 25) -> np.ndarray:
    """A cut edge drawn as one clean line instead of along the triangles."""
    V = V.copy()
    for line in loops(F):
        if len(line) < 8:
            continue
        P = V[line]
        for _ in range(times):
            for k in (0.5, -0.52):
                P = P + k * ((np.roll(P, 1, 0) + np.roll(P, -1, 0)) / 2 - P)
        V[line] = P
    return V


def grid(rows: List[np.ndarray], closed: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """Rows of points into triangles."""
    n, m = len(rows), len(rows[0])
    i, j = np.meshgrid(np.arange(n - 1), np.arange(m if closed else m - 1), indexing="ij")
    a, b = (i * m + j).ravel(), (i * m + (j + 1) % m).ravel()
    c, d = a + m, b + m
    return np.concatenate(rows), np.concatenate([np.c_[a, c, b], np.c_[b, c, d]])


def facing(V: np.ndarray, F: np.ndarray, centre: np.ndarray) -> np.ndarray:
    """Triangles turned to look away from `centre` (one point per vertex)."""
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    return F if (n * (V[F].mean(1) - centre[F].mean(1))).sum() > 0 else F[:, ::-1]


def two_walls(V: np.ndarray, F: np.ndarray, thick: float = THICK, deep: float = 0.0, bare: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Cloth with a lining: a second wall inside, sewn to the first along every rim. With `deep` the lining reaches only that far
    in from the edges: nobody sees the rest, and an armpit would fold it out through the cloth when the arm comes down. `bare` names the points without one."""
    if deep or bare is not None:
        from scipy.spatial import cKDTree
        far = bare if bare is not None else cKDTree(V[np.unique(rims(F))]).query(V)[0] > deep
        N, e, n = dh.vertex_normals(V, F), rims(F), len(V)
        G = F[~far[F].any(1)]
        own = np.unique(np.r_[G.ravel(), e.ravel()])
        at = np.full(n, -1)
        at[own] = np.arange(len(own)) + n
        sewn = np.concatenate([np.c_[e[:, 1], e[:, 0], at[e[:, 0]]], np.c_[e[:, 1], at[e[:, 0]], at[e[:, 1]]]])
        return np.concatenate([V, V[own] - N[own] * thick]), np.concatenate([F, at[G][:, ::-1], sewn])
    N = dh.vertex_normals(V, F)
    e, n = rims(F), len(V)
    sewn = np.concatenate([np.c_[e[:, 1], e[:, 0], e[:, 0] + n], np.c_[e[:, 1], e[:, 0] + n, e[:, 1] + n]])
    return np.concatenate([V, V - N * thick]), np.concatenate([F, F[:, ::-1] + n, sewn])


def outline(P: np.ndarray, y: float, mid: np.ndarray, th: np.ndarray, step: float = 0.012) -> Optional[np.ndarray]:
    """How far a taut string round these points runs from `mid` in each direction."""
    from scipy.spatial import ConvexHull
    q = P[np.abs(P[:, 1] - y) < step][:, [0, 2]]
    if len(q) < 8:
        return None
    a = q[ConvexHull(q).vertices] - mid
    e = np.roll(a, -1, 0) - a
    n = np.c_[e[:, 1], -e[:, 0]]
    n *= np.sign((n * a).sum(1))[:, None]
    along = np.c_[np.sin(th), np.cos(th)] @ n.T
    return np.where(along > 1e-9, (n * a).sum(1)[None] / np.maximum(along, 1e-9), np.inf).min(1)


def panel(row: np.ndarray, gap: int = 6) -> np.ndarray:
    """Of the cloth along a row, only its longest stretch: what shows between the legs is the lining behind, not the front."""
    at = np.nonzero(row)[0]
    if not len(at):
        return at
    runs = np.split(at, np.nonzero(np.diff(at) > gap)[0] + 1)
    return max(runs, key=len)


def edges(own: np.ndarray, cam: Dict[str, float], ys: np.ndarray, degree: int = 2, wide_open: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """Where the drawn coat's two front edges are at each height, as smooth curves (character's right, left)."""
    c, out = dh.RES // 2, []
    for y in ys:
        r = int(np.clip((cam["cy"] + cam["size"] / 2 - y) / cam["size"] * dh.RES, 1, dh.RES - 2))
        row = own[r - 1:r + 2].any(0)
        if wide_open:                                         # a hanging sleeve beside it is not the front either
            row = row & (np.abs(np.arange(dh.RES) - c) < 0.185 / cam["size"] * dh.RES)
        a, b = (panel(row[:c]), panel(row[c:])) if wide_open else (np.nonzero(row[:c])[0], np.nonzero(row[c:])[0])
        out.append([(a[-1] - c) / dh.RES * cam["size"] if len(a) else np.nan, b[0] / dh.RES * cam["size"] if len(b) else np.nan])
    E = np.array(out)
    for k in (0, 1):
        ok = ~np.isnan(E[:, k])
        if ok.sum() < 4:
            E[:, k] = (-0.01, 0.01)[k]
        else:                                                 # a drawn edge is one easy curve; where a toggle or a strap lies over it, it goes on
            for _ in range(6):
                c_ = np.polyfit(ys[ok], E[ok, k], degree)
                off = np.abs(np.polyval(c_, ys) - np.nan_to_num(E[:, k], nan=9.0))
                better = off < max(0.006, 1.5 * float(np.median(off[ok])))
                if better.sum() < degree + 3 or (better == ok).all():
                    break
                ok = better
            E[:, k] = np.polyval(c_, ys)
    return np.minimum(E[:, 0], -0.003), np.maximum(E[:, 1], 0.003)


def drape(V: np.ndarray, F: np.ndarray, body: dg.Body, low: float, amount: float = 0.6, step: float = 0.012) -> np.ndarray:
    """Cloth hangs from what stands out: from the bust to the belt, and across between the breasts, it takes the straight way
    instead of following every hollow. Only outwards, and not on the sleeves."""
    from scipy.ndimage import gaussian_filter
    top, bins = body.at("leftUpperArm")[1] - 0.02, 96
    trunk = np.abs(V[:, 0]) < dg.half_width(body.cloud(body.skin())[0], body)(V[:, 1]) + 0.02
    ys, th = np.arange(low, top, step), np.arange(bins) * 2 * np.pi / bins
    mid = np.array([0.0, float(np.median(V[trunk][:, 2]))])
    R = [outline(V[trunk], y, mid, th) for y in ys]
    R = np.array([r if r is not None else np.full(bins, np.nan) for r in R])
    ok = ~np.isnan(R[:, 0])
    ys, R = ys[ok], R[ok]
    taut = envelope(ys, R)
    goal = gaussian_filter(R + amount * (taut - R), (1.5, 1.5), mode=("nearest", "wrap"))
    d = V[:, [0, 2]] - mid
    r = np.maximum(np.linalg.norm(d, axis=1), 1e-4)
    at = np.arctan2(d[:, 0], d[:, 1]) / (2 * np.pi) * bins % bins
    fy = np.clip((V[:, 1] - ys[0]) / step, 0, len(ys) - 1.001)
    i, j = fy.astype(int), at.astype(int) % bins
    u, v = fy - i, at - np.floor(at)
    want = (goal[i, j] * (1 - v) + goal[i, (j + 1) % bins] * v) * (1 - u) + (goal[i + 1, j] * (1 - v) + goal[i + 1, (j + 1) % bins] * v) * u
    w = trunk * np.clip((V[:, 1] - low) / 0.02, 0, 1) * np.clip((top + 0.02 - V[:, 1]) / 0.05, 0, 1)
    side = np.abs(np.sin(at / bins * 2 * np.pi))
    w = w * np.where(V[:, 1] > body.at("leftUpperArm")[1] - 0.22, np.clip((0.88 - side) / 0.2, 0, 1), 1)      # not the armpit
    A, deg = dh.neighbours(F, len(V))
    push = dg.spread(A, deg, (np.clip(want - r, 0, 0.05) * w)[:, None], 12)
    out = V.copy()
    out[:, [0, 2]] += d / r[:, None] * push
    return out


def envelope(ys: np.ndarray, R: np.ndarray) -> np.ndarray:
    """Per column, the straight way over the hollows between the heights."""
    out = R.copy()
    for j in range(R.shape[1]):
        hull = []
        for p in zip(ys, R[:, j]):
            while len(hull) > 1 and (hull[-1][0] - hull[-2][0]) * (p[1] - hull[-2][1]) - (hull[-1][1] - hull[-2][1]) * (p[0] - hull[-2][0]) >= 0:
                hull.pop()
            hull.append(p)
        h = np.array(hull)
        out[:, j] = np.maximum(out[:, j], np.interp(ys, h[:, 0], h[:, 1]))
    return out


def hang(V: np.ndarray, F: np.ndarray, own: np.ndarray, low: float, top: float, amount: float, room: float = 0.0, fade: float = 0.05, step: float = 0.012) -> np.ndarray:
    """One leg of cloth or leather between two heights: a calf does not show through a trouser leg or a boot shaft, both go straight
    from what stands out to what stands out. `own` picks the leg's points. Only outwards."""
    from scipy.ndimage import gaussian_filter, gaussian_filter1d
    if top - low < 4 * step:                                  # a shirt that ends at the hips has no legs
        return V
    bins = 64
    ys, th = np.arange(low, top + step, step), np.arange(bins) * 2 * np.pi / bins
    P = V[own]
    mids, ok = [], []
    for y in ys:
        q = P[np.abs(P[:, 1] - y) < step][:, [0, 2]]
        ok.append(len(q) >= 8)
        mids.append((q.min(0) + q.max(0)) / 2 if len(q) >= 8 else [np.nan, np.nan])
    ok, mids = np.array(ok), np.array(mids)
    mids = np.stack([gaussian_filter1d(np.interp(ys, ys[ok], mids[ok, k]), 4, mode="nearest") for k in (0, 1)], 1)
    R = [outline(P, y, m, th, step) for y, m in zip(ys, mids)]
    R = np.array([r if r is not None else np.full(bins, np.nan) for r in R])
    for j in range(bins):
        k = ~np.isnan(R[:, j])
        R[:, j] = np.interp(ys, ys[k], R[k, j])
    # straight in space, not only round the bent middle of the leg
    line = np.c_[np.interp(ys, ys[[0, -1]], mids[[0, -1], 0]), np.interp(ys, ys[[0, -1]], mids[[0, -1], 1])]
    lean = (mids - line) @ np.c_[np.sin(th), np.cos(th)].T
    taut = envelope(ys, R + lean) - lean
    goal = gaussian_filter(R + amount * (taut - R) + room, (1.5, 1.5), mode=("nearest", "wrap"))
    fy = np.clip((V[:, 1] - ys[0]) / step, 0, len(ys) - 1.001)
    i = fy.astype(int)
    u = fy - i
    mid = mids[i] * (1 - u)[:, None] + mids[i + 1] * u[:, None]
    d = V[:, [0, 2]] - mid
    r = np.maximum(np.linalg.norm(d, axis=1), 1e-4)
    at = np.arctan2(d[:, 0], d[:, 1]) / (2 * np.pi) * bins % bins
    j = at.astype(int) % bins
    v = at - np.floor(at)
    pick = lambda k: goal[k, j] * (1 - v) + goal[k, (j + 1) % bins] * v
    want = pick(i) * (1 - u) + pick(i + 1) * u
    w = own * np.clip((V[:, 1] - low) / fade, 0, 1) * np.clip((top + fade - V[:, 1]) / fade, 0, 1)
    A, deg = dh.neighbours(F, len(V))
    push = dg.spread(A, deg, (np.clip(want - r, 0, 0.06) * w)[:, None], 8)
    out = V.copy()
    out[:, [0, 2]] += d / r[:, None] * push
    return out


def boot(body: dg.Body, top: float, room: float = 0.011, cuff_wide: float = 0.055, columns: int = 72) -> Tuple[np.ndarray, np.ndarray]:
    """The left boot: an upper grown from the foot and calf, its shaft straight, a folded cuff and a sole. The other is its mirror."""
    from scipy.ndimage import gaussian_filter1d
    from scipy.spatial import ConvexHull
    V, F = dg.shell(body, -1.0, room, top=top, fine=2)
    V, F = dg.largest(V, F[(V[F][:, :, 0] > 0.0).all(1)])
    ankle = body.at("leftFoot")[1]
    V = hang(V, F, np.ones(len(V), bool), ankle + 0.045, top, 1.0, 0.004, fade=0.05)
    rim = np.unique(rims(F))
    rim = rim[V[rim, 1] > top - 0.03]
    V[rim, 1] = top
    parts = [(V, F)]
    # the cuff: over the edge and down outside
    P = V[rim]
    c = (P.min(0) + P.max(0)) / 2
    a = np.arctan2(P[:, 0] - c[0], P[:, 2] - c[2])
    o = np.argsort(a)
    th = np.linspace(-np.pi, np.pi, columns, endpoint=False)
    ring = np.interp(th, a[o], np.hypot(P[o, 0] - c[0], P[o, 2] - c[2]), period=2 * np.pi)
    ring = gaussian_filter1d(ring, 2, mode="wrap")
    rows = [np.c_[c[0] + np.sin(th) * (ring + x), np.full(columns, top + y), c[2] + np.cos(th) * (ring + x)]
            for x, y in ((-0.006, -0.02), (-0.004, 0.0), (0.0, 0.004), (0.006, 0.003), (0.009, -0.004), (0.0105, -0.6 * cuff_wide), (0.0115, -cuff_wide), (0.008, -cuff_wide - 0.002), (0.0, -cuff_wide + 0.004))]
    W, G = grid(rows, closed=True)
    parts.append((W, facing(W, G, np.repeat([[c[0], 0, c[2]]], len(W), 0) + np.c_[np.zeros(len(W)), W[:, 1], np.zeros(len(W))])))
    # the sole: the foot's own outline, a little proud of the leather, down to the floor
    q = V[V[:, 1] < 0.055][:, [0, 2]]
    h = q[ConvexHull(q).vertices]
    m = h.mean(0)
    far = np.arange(160) * 2 * np.pi / 160
    e = np.roll(h, -1, 0) - h
    n = np.c_[e[:, 1], -e[:, 0]]
    n *= np.sign((n * (h - m)).sum(1))[:, None]
    along = np.c_[np.sin(far), np.cos(far)] @ n.T
    r = np.where(along > 1e-9, (n * (h - m)).sum(1)[None] / np.maximum(along, 1e-9), np.inf).min(1)
    r = gaussian_filter1d(r, 2, mode="wrap")
    at = lambda x, y: np.c_[m[0] + np.sin(far) * (r + x), np.full(160, y), m[1] + np.cos(far) * (r + x)]
    rows = [at(-0.010, 0.032), at(0.001, 0.031), at(0.0045, 0.028), at(0.005, 0.004), at(0.003, 0.0), at(-0.02, 0.0), np.tile([m[0], 0.0, m[1]], (160, 1))]
    W, G = grid(rows, closed=True)
    parts.append((W, facing(W, G, np.tile([m[0], 0.015, m[1]], (len(W), 1)))))
    at_, VV, FF = 0, [], []
    for P, T in parts:
        VV.append(P)
        FF.append(T + at_)
        at_ += len(P)
    return np.concatenate(VV), np.concatenate(FF)


def baggy(V: np.ndarray, F: np.ndarray, body: dg.Body, loose: float, hem: float) -> np.ndarray:
    """Trouser legs with room in them: `loose` metres more each way at the knee and below, gathered again at the hem, where the cloth
    falls over itself in one soft roll as it does above a boot."""
    top = body.at("leftUpperLeg")[1] - 0.04
    out = V.copy()
    for side in ("left", "right"):
        hip, knee, foot = (body.at(side + k) for k in ("UpperLeg", "LowerLeg", "Foot"))
        own = (V[:, 0] * (1 if hip[0] > 0 else -1) > 0) & (V[:, 1] < top)
        y = V[own, 1]
        t = np.clip((top - y) / max(top - hem, 1e-3), 0, 1)
        x = np.interp(-y, [-hip[1], -knee[1], -foot[1]], [hip[0], knee[0], foot[0]])
        z = np.interp(-y, [-hip[1], -knee[1], -foot[1]], [hip[2], knee[2], foot[2]])
        way = np.c_[V[own, 0] - x, V[own, 2] - z]
        way /= np.linalg.norm(way, axis=1, keepdims=True) + 1e-9
        gather = np.clip((y - hem) / 0.035, 0, 1) ** 0.5
        roll = np.exp(-((y - hem - 0.07) / 0.05) ** 2)
        inward = np.clip(-way[:, 0] * np.sign(hip[0]), 0, 1)   # between the legs there is less room to give
        k = loose * (np.clip(t / 0.45, 0, 1) ** 1.3 * 0.75 + 0.45 * roll) * gather * (1 - 0.55 * inward)
        out[own, 0] += way[:, 0] * k
        out[own, 2] += way[:, 1] * k
    return out


def front_of(V: np.ndarray, x: np.ndarray, y: float) -> np.ndarray:
    """How far forward a piece reaches at these places."""
    near = np.abs(V[:, 1] - y) < 0.007                        # just here: a centimetre higher is the bust
    return np.array([V[near & (np.abs(V[:, 0] - k) < 0.007), 2].max(initial=-1.0) for k in x])


def toggle(V: np.ndarray, y: float, wide: float = 0.115, off: float = -0.007) -> Tuple[Tuple[np.ndarray, np.ndarray], Tuple[np.ndarray, np.ndarray]]:
    """A wooden peg in a rope loop across an open front: (rope, peg)."""
    x = np.linspace(-wide / 2, wide / 2, 25) + off
    z = front_of(V, x, y)
    ok = z > -0.9
    z = np.interp(x, x[ok], z[ok])
    z = np.maximum(z, np.interp(x, x[[0, -1]], z[[0, -1]])) + 0.003
    ring = np.concatenate([np.c_[x, np.full(25, y + 0.0055), z], np.c_[x[::-1], np.full(25, y - 0.0055), z[::-1]]])
    c = np.array([off + 0.004, y, float(np.interp(off, x, z)) + 0.0015])
    t = np.linspace(-1, 1, 11)
    peg = c + np.c_[t * 0.024, t * 0.002, -0.0015 * t ** 2]
    a = dg.rod(ring, 0.0032, 7, True)
    b = dg.rod(peg, 0.0062, 10, False)
    P, T = b
    P = np.r_[P, peg[:1] - [0.002, 0, 0], peg[-1:] + [0.002, 0, 0]]
    T = np.r_[T, [[110, (k + 1) % 10, k] for k in range(10)], [[111, 100 + k, 100 + (k + 1) % 10] for k in range(10)]]
    return a, (P, T)


def neckband(P: np.ndarray, body: dg.Body, front: float, off: float = 0.007, columns: int = 72) -> Tuple[np.ndarray, np.ndarray]:
    """A folded cloth round the neck, high behind and low in front, where it is tied."""
    neck = body.at("neck")
    th = np.arange(columns) * 2 * np.pi / columns
    y = (neck[1] + 0.012 + front) / 2 - np.cos(th) * (neck[1] + 0.012 - front) / 2
    mid = np.array([neck[0], neck[2] + 0.008])
    near = P[(np.hypot(P[:, 0] - mid[0], P[:, 2] - mid[1]) < 0.095)]
    r = np.empty(columns)
    for k in range(columns):
        o = outline(near, y[k], mid, th[k:k + 1], 0.010)
        r[k] = o[0] if o is not None else np.nan
    r = np.interp(np.arange(columns), np.nonzero(~np.isnan(r))[0], r[~np.isnan(r)], period=columns)
    for _ in range(6):
        r = (np.roll(r, 1) + 2 * r + np.roll(r, -1)) / 4
    rows = []
    for a in np.linspace(0, 2 * np.pi, 14, endpoint=False):   # a flattened roll with one crease
        out, up = 0.007 * np.cos(a) * (1 - 0.35 * np.cos(a) * np.sin(2 * a)), 0.017 * np.sin(a)
        rr = r + off + out - up * 0.35
        rows.append(np.c_[mid[0] + np.sin(th) * rr, y + up, mid[1] + np.cos(th) * rr])
    rows.append(rows[0])
    V, F = grid(rows, closed=True)
    ring = np.c_[mid[0] + np.sin(th) * (r + off), y, mid[1] + np.cos(th) * (r + off)]
    return V, facing(V, F, np.tile(ring, (len(rows), 1)))


def skirt(under: np.ndarray, own: np.ndarray, cam, top: float, hem: float, room: float, flare: float, dg_body: dg.Body, columns: int = 200,
          bodice: Optional[np.ndarray] = None, points: float = 0.0, wide_open: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    from scipy.ndimage import gaussian_filter1d
    ys, th = np.arange(top, hem - 1e-6, -0.010), np.arange(144) * 2 * np.pi / 144
    under = under[dg.off_arms(under, dg_body)]
    q = under[(under[:, 1] < top + 0.02) & (under[:, 1] > hem - 0.02)]
    mid = np.array([0.0, (np.percentile(q[:, 2], 1) + np.percentile(q[:, 2], 99)) / 2])
    R = [outline(under, y, mid, th) for y in ys]
    R = np.array([r if r is not None else R[0] for r in R])
    R = gaussian_filter1d(np.maximum.accumulate(R, axis=0), 2.0, axis=0, mode="nearest")        # it hangs: never back in below the hips
    R = gaussian_filter1d(R, 2.0, axis=1, mode="wrap")
    down = np.linspace(0, 1, len(ys))
    left, right = edges(own, cam, ys, 1 if wide_open else 2, wide_open)
    if bodice is not None:                                    # one cloth from the shoulders down: it leaves the waist as wide as it came
        at = outline(bodice[dg.off_arms(bodice, dg_body, 0.10 + room)], top + 0.012, mid, th, 0.014)      # nor is a long sleeve hanging level with the belt
        under_it = outline(under, top, mid, th, 0.02)
        waist = np.maximum(at, under_it + 0.004 if under_it is not None else 0) - room
        fall = np.clip((top - ys) / 0.16, 0, 1)[:, None]
        fall = fall * fall * (3 - 2 * fall)
        R = np.maximum(waist + (R - waist) * fall, np.minimum(R, waist))
    rows = []
    for i, y in enumerate(ys):
        r = R[i] + room + (flare - room) * down[i]
        r = r + 0.007 * down[i] ** 1.3 * (np.sin(7 * th + 0.6) + 0.6 * np.sin(11 * th + 2.1))    # folds, deeper toward the hem
        x = lambda t: np.interp(t % (2 * np.pi), np.r_[th, 2 * np.pi], np.r_[r, r[0]])
        a = np.arcsin(np.clip(right[i] / x(0.0), -0.9, 0.9))   # from the left front edge round the back to the right one
        b = 2 * np.pi + np.arcsin(np.clip(left[i] / x(0.0), -0.9, 0.9))
        t = np.linspace(a, b, columns)
        corner = np.exp(-np.minimum(t - a, b - t) / 0.45)         # the front corners hang lower
        rows.append(np.c_[mid[0] + np.sin(t) * x(t), y - points * corner * down[i] ** 2, mid[1] + np.cos(t) * x(t)])
    V, F = grid(rows)
    return V, facing(V, F, np.c_[np.zeros(len(V)), V[:, 1], np.full(len(V), mid[1])])


def collar(V: np.ndarray, F: np.ndarray, body: dg.Body, stand: float = 0.028, fall: float = 0.058, columns: int = 90) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Up from the neckline, over, and down outside, with points in front."""
    neck = body.at("neck")
    rim = np.unique(rims(F))
    near = rim[(np.hypot(V[rim, 0] - neck[0], V[rim, 2] - neck[2]) < 0.13) & (V[rim, 1] > neck[1] - 0.075)]
    if len(near) < 20:
        return None
    a = np.arctan2(V[near, 0] - neck[0], -(V[near, 2] - neck[2]))      # 0 at the back
    o = np.argsort(a)
    a, P = a[o], V[near][o]
    t = np.linspace(a[0], a[-1], columns)
    from scipy.ndimage import gaussian_filter1d
    base = np.stack([gaussian_filter1d(np.interp(t, a, P[:, k]), 2.5, mode="nearest") for k in range(3)], 1)
    out = np.c_[np.sin(t), np.zeros(columns), -np.cos(t)]
    front = np.clip(np.abs(t) / np.abs(t).max(), 0, 1)
    up = stand * (1 - 0.75 * front ** 2)
    lie = 1 + 0.9 * front ** 3                                # in front it lies down on the chest
    down = fall * (1 + 0.55 * front ** 4)
    rows = []
    for x, h, d in ((0.000, 0.0, 0.0), (0.001, 0.35, 0.0), (0.003, 0.72, 0.0), (0.006, 0.93, 0.0), (0.011, 1.0, 0.0), (0.017, 0.95, 0.03),
                    (0.022, 0.86, 0.18), (0.027, 0.82, 0.42), (0.031, 0.80, 0.70), (0.034, 0.80, 1.0)):
        rows.append(base + out * (x * lie if d else np.full(columns, x))[:, None] + np.c_[np.zeros(columns), up * h - down * d, np.zeros(columns)])
    W, G = grid(rows)
    core = np.repeat(base[None] - out * 0.05, len(rows), 0).reshape(-1, 3)
    return W, facing(W, G, core)


def standing_collar(V: np.ndarray, F: np.ndarray, body: dg.Body, tall: float = 0.10, flare: float = 0.05, columns: int = 110) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """A stiff collar that stands: from the neckline up to an even top edge `tall` above the nape, leaning out by `flare`; its
    two front points turn away from the chin and rise a little."""
    from scipy.ndimage import gaussian_filter1d
    neck = body.at("neck")
    rim = np.unique(rims(F))
    near = rim[(np.hypot(V[rim, 0] - neck[0], V[rim, 2] - neck[2]) < 0.13) & (V[rim, 1] > neck[1] - 0.075)]
    if len(near) < 20:
        return None
    a = np.arctan2(V[near, 0] - neck[0], -(V[near, 2] - neck[2]))      # 0 at the back
    o = np.argsort(a)
    a, P = a[o], V[near][o]
    end = min(-a[0], a[-1])
    t = np.linspace(-end, end, columns)
    base = np.stack([gaussian_filter1d(np.interp(t, a, P[:, k]), 3.0, mode="nearest") for k in range(3)], 1)
    base = (base + base[::-1] * [-1, 1, 1] + [2 * neck[0] * 0, 0, 0]) / 2       # a collar is cut the same left and right
    front = np.abs(t) / end
    back = base[columns // 2]
    wide = np.radians(112.0)                                  # how far round the top edge goes: its points stand beside the chin
    at = np.sign(t) * wide * front ** 0.9
    far = np.hypot(back[0] - neck[0], back[2] - neck[2]) + flare * (1 + 0.30 * front ** 2)
    top = np.c_[neck[0] + np.sin(at) * far, back[1] + tall * (1 + 0.28 * front ** 3), neck[2] - np.cos(at) * far]
    rows = [base - [0, 0.012, 0]]                             # begins under the cloth's edge, so no gap opens when he turns his head
    for h in np.linspace(0.0, 1.0, 26):
        k = 0.45 * h + 0.55 * h ** 2                          # straight up at first, out at the top
        rows.append(np.c_[base[:, 0] + (top[:, 0] - base[:, 0]) * k, base[:, 1] + (top[:, 1] - base[:, 1]) * h, base[:, 2] + (top[:, 2] - base[:, 2]) * k])
    W, G = grid(rows)
    core = np.repeat(np.array([[neck[0], 0, neck[2]]]), len(W), 0)
    core[:, 1] = W[:, 1]
    return W, facing(W, G, core)


def split_back(V: np.ndarray, F: np.ndarray, columns: int, top: float, wide: float) -> Tuple[np.ndarray, np.ndarray]:
    """The skirt's middle column behind made two below `top`, drifting apart by `wide` toward the hem."""
    rows, mid = len(V) // columns, columns // 2
    low = V[:, 1].min()
    line = np.arange(rows) * columns + mid
    open_ = V[line, 1] < top
    extra = V[line[open_]].copy()
    V = V.copy()
    apart = wide / 2 * ((top - extra[:, 1]) / (top - low)) ** 0.8
    side = np.sign(V[line[0] + 4, 0] - V[line[0] - 4, 0])     # which way the columns run
    extra[:, 0] += side * apart
    V[line[open_], 0] -= side * apart
    swap = np.arange(len(V))
    swap[line[open_]] = len(V) + np.arange(len(extra))
    after = ((F % columns) >= mid).all(1)
    F = F.copy()
    F[after] = swap[F[after]]
    return np.concatenate([V, extra]), F


def cuff(V: np.ndarray, F: np.ndarray, body: dg.Body, side: str, wide: float = 0.055, columns: int = 56) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """The end of a sleeve turned back over itself."""
    line, _ = dg.along(body, side)
    ax = (line[2] - line[0]) / np.linalg.norm(line[2] - line[0])
    rim = np.unique(rims(F))
    t = (V[rim] - line[0]) @ ax
    own = rim[(t > 0.12) & (np.linalg.norm(V[rim] - line[0] - t[:, None] * ax, axis=1) < 0.12)]
    if len(own) < 12:
        return None
    P = V[own]
    _end, c = float(((P - line[0]) @ ax).mean()), P.mean(0)
    u = np.cross(ax, [0, 0, 1.0])
    u /= np.linalg.norm(u)
    w = np.cross(ax, u)
    d = P - c
    a, r = np.arctan2(d @ w, d @ u), np.hypot(d @ u, d @ w)
    o = np.argsort(a)
    th = np.linspace(-np.pi, np.pi, columns, endpoint=False)
    ring = np.interp(th, a[o], r[o], period=2 * np.pi)
    ring = (np.roll(ring, 1) + 2 * ring + np.roll(ring, -1)) / 4
    rows = []
    for back, far in ((0.004, -0.004), (-0.003, 0.0), (-0.003, 0.006), (0.004, 0.0085), (0.020, 0.0100), (wide * 0.7, 0.0112), (wide, 0.0118), (wide + 0.002, 0.008), (wide - 0.004, 0.003)):
        rows.append(c - ax * back + (np.cos(th)[:, None] * u + np.sin(th)[:, None] * w) * (ring + far)[:, None])
    W, G = grid(rows, closed=True)
    core = np.repeat(rows[3].mean(0)[None], len(W), 0) + ((W - rows[3].mean(0)) @ ax)[:, None] * ax
    return W, facing(W, G, core)


def even_ends(V: np.ndarray, body: dg.Body, F: np.ndarray, short: float = 0.004) -> np.ndarray:
    """Sleeves cut off straight just inside their cuffs, so that none of the edge hangs out below."""
    V = V.copy()
    rim = np.unique(rims(F))
    for side in ("left", "right"):
        line, _ = dg.along(body, side)
        ax = (line[2] - line[0]) / np.linalg.norm(line[2] - line[0])
        far = lambda P: ((P - line[0]) @ ax, np.linalg.norm(P - line[0] - ((P - line[0]) @ ax)[:, None] * ax, axis=1))
        t, off = far(V)
        own = rim[(t[rim] > 0.12) & (off[rim] < 0.12)]
        if len(own) < 12:
            continue
        end = float(t[own].mean()) - short
        over = (t > end) & (off < 0.12)
        V[over] -= (t[over] - end)[:, None] * ax
    return V


def grow(body: dg.Body, under: np.ndarray, own: np.ndarray, cam, waist: float, hem: float, room: float, flare: float, sleeve: float,
         stand: Optional[Tuple[float, float]] = None, vent: Optional[Tuple[float, float]] = None, points: float = 0.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The whole coat, which of its points are lining (or a cuff, which shows it), and which are its collar. `own` marks the coat in its front drawing; `under` is everything it is worn over.
    `stand`: a collar that stands, (tall, flare); `vent`: a split behind, (where it begins, how wide at the hem)."""
    from scipy import ndimage
    short = hem > waist - 0.01                               # a jacket: it ends at or above the belt and has no skirt
    if short:
        waist = hem + 0.012
    V, F = dg.shell(body, waist - 0.012, room, top=body.at("neck")[1] + 0.03, sleeve=sleeve, fine=2, throat=0.072)
    V = drape(V, F, body, waist, 0.85) if not short else V
    A, deg = dh.neighbours(F, len(V))                         # the fold under the bust is the body's, not the coat's
    chest = np.clip((V[:, 2] - body.at("chest")[2]) / 0.03, 0, 1) * np.clip((body.at("leftUpperArm")[1] - 0.06 - V[:, 1]) / 0.04, 0, 1)
    chest *= np.clip((0.95 * dg.half_width(body.cloud(body.skin())[0], body)(V[:, 1]) - np.abs(V[:, 0])) / 0.03, 0, 1)
    for _ in range(60):
        V = V + (0.5 * chest)[:, None] * ((A @ V) / deg[:, None] - V)
    if stand:                                                 # worn open over a belt: it lies on the belt, not in it
        away = np.c_[V[:, 0], np.zeros(len(V)), V[:, 2] - np.median(V[:, 2])]
        away /= np.linalg.norm(away, axis=1, keepdims=True) + 1e-9
        V = V + away * (0.010 * np.exp(-((V[:, 1] - waist) / 0.045) ** 2) * (np.abs(V[:, 0]) < 0.25))[:, None]
    # the front: only where it is drawn, seen from the front
    tall = np.arange(waist - 0.01, body.at("neck")[1] - 0.03, 0.006)
    left, right = edges(ndimage.binary_closing(own, iterations=2), cam, tall, 3, bool(stand))
    lo, hi = np.interp(V[:, 1], tall, left), np.interp(V[:, 1], tall, right)
    gone = (dh.vertex_normals(V, F)[:, 2] > 0.0) & (V[:, 0] > lo) & (V[:, 0] < hi) & (V[:, 2] > body.at("neck")[2] + 0.02)
    keep = ~gone[F].any(1)
    V, F = dg.largest(V, F[keep])
    V = even_rim(V, F)
    turned = [c for c in (cuff(V, F, body, s) for s in ("left", "right")) if c is not None]
    V = even_ends(V, body, F)
    outside = [len(V)]
    parts, kinds = [two_walls(V, F, deep=0.07)], ["body"]
    if not short:
        tail = skirt(under, own, cam, waist + 0.008, hem, room, flare, body, 201, V if stand else None, points, bool(stand))
        if vent:
            tail = split_back(*tail, 201, *vent)
        parts.append(two_walls(*tail))
        kinds.append("skirt")
    ring = standing_collar(V, F, body, *stand) if stand else collar(V, F, body)
    if ring is not None:
        parts.append(two_walls(*ring, thick=0.002))
        kinds.append("collar")
    parts += turned
    kinds += ["cuff"] * len(turned)
    at, VV, FF, inner, neck = 0, [], [], [], []
    for k, (P, T) in enumerate(parts):
        VV.append(P)
        FF.append(T + at)
        inner.append(np.arange(len(P)) >= (outside[0] if k == 0 else len(P) // 2) if kinds[k] != "cuff" else np.full(len(P), not stand))   # cuffs of the coat's own cloth, unless they turn its lining out
        band = np.full(len(P), kinds[k] == "collar")
        if stand:                                             # its inside is seen, and is lined
            band[len(P) // 2:] = False
        neck.append(band)
        at += len(P)
    return np.concatenate(VV), np.concatenate(FF), np.concatenate(inner), np.concatenate(neck)


def full_skirt(under: np.ndarray, bodice: np.ndarray, body: dg.Body, top: float, hem: float, room: float, flare: float, columns: int = 220) -> Tuple[np.ndarray, np.ndarray]:
    """A skirt closed all the way round. It leaves the waist as wide as the bodice, hangs from the hips and never comes back in below them."""
    from scipy.ndimage import gaussian_filter1d
    ys, th = np.arange(top, hem - 1e-6, -0.010), np.arange(columns) * 2 * np.pi / columns
    under = under[dg.off_arms(under, body)]
    q = under[(under[:, 1] < top + 0.02) & (under[:, 1] > hem - 0.02)]
    mid = np.array([0.0, (np.percentile(q[:, 2], 1) + np.percentile(q[:, 2], 99)) / 2])
    R: List[np.ndarray] = []
    for y in ys:                                              # ankles stand behind the middle of the hips: seen from a point outside them there is no outline, and the cloth hangs on straight
        r = outline(under, y, mid, th)
        R.append(r if r is not None and r.min() > 0.01 and r.max() < (1.5 * R[-1].max() if R else 1.0) else R[-1] if R else np.full(columns, 0.12))
    R = gaussian_filter1d(np.maximum.accumulate(np.array(R), axis=0), 2.0, axis=0, mode="nearest") + room
    R = gaussian_filter1d(R, 2.0, axis=1, mode="wrap")
    at = outline(bodice[dg.off_arms(bodice, body, 0.10 + room)], top + 0.012, mid, th, 0.014)      # long sleeves hang level with the belt and are not the waist
    if at is not None:
        ease = np.clip((top - ys) / 0.10, 0, 1)[:, None]
        R = np.maximum(at + (np.maximum(R, at) - at) * ease * ease * (3 - 2 * ease), R - 0.3 * room)       # eased out, yet never into what is under it
    down = np.linspace(0, 1, len(ys))[:, None]
    R = R + flare * down ** 1.15 + 0.012 * down ** 1.2 * (np.sin(9 * th + 0.6) + 0.6 * np.sin(14 * th + 2.1))      # folds, deeper toward the hem
    rows = [np.c_[mid[0] + np.sin(th) * r, np.full(columns, y), mid[1] + np.cos(th) * r] for r, y in zip(R, ys)]
    V, F = grid(rows, closed=True)
    return V, facing(V, F, np.c_[np.zeros(len(V)), V[:, 1], np.full(len(V), mid[1])])


def keep_only(V: np.ndarray, F: np.ndarray, ok: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The triangles whose points are all wanted, without the points nobody uses."""
    F = F[ok[F].all(1)]
    used = np.unique(F)
    at = np.full(len(V), -1)
    at[used] = np.arange(len(used))
    return V[used], at[F]


def bell(V: np.ndarray, F: np.ndarray, body: dg.Body, side: str, end: float, drop: float, columns: int = 72) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """A wide sleeve: from the end of the short sleeve on `side` to `end` metres past the shoulder, its lower edge falling away from the arm until it hangs
    `drop` metres below the wrist. With it, for every point, how far along the arm it sits: a sleeve belongs to its arm however near the hip it hangs."""
    line, L = dg.along(body, side)
    ax = (line[2] - line[0]) / np.linalg.norm(line[2] - line[0])
    down = np.array([0, -1.0, 0]) - ax * -ax[1]
    down /= np.linalg.norm(down)
    out = np.cross(ax, down)
    rim = np.unique(rims(F))
    t = (V[rim] - line[0]) @ ax
    own = rim[(t > 0.04) & (np.linalg.norm(V[rim] - line[0] - t[:, None] * ax, axis=1) < 0.14)]
    if len(own) < 12:
        return None
    start, d = float(((V[own] - line[0]) @ ax).mean()), V[own] - line[0]
    c = d - (d @ ax)[:, None] * ax
    c0 = c.mean(0)
    a, r = np.arctan2((c - c0) @ down, (c - c0) @ out), np.linalg.norm(c - c0, axis=1)
    o, th = np.argsort(a), np.linspace(-np.pi, np.pi, columns, endpoint=False)
    ring = np.interp(th, a[o], r[o], period=2 * np.pi)
    low = np.clip(np.sin(th), 0, 1)                           # 1 straight below the arm
    rows, along_ = [], []
    for k in np.linspace(0, 1, max(int((end - start) / 0.010), 8)):
        at = start - 0.006 + (end - start + 0.006) * k
        bone = np.array([np.interp(at, L, line[:, i]) for i in range(3)])
        first = line[0] + ax * at + c0
        ease = min(k / 0.25, 1.0)
        middle = first + (bone - first) * ease * ease * (3 - 2 * ease)
        wide = k ** 1.5
        folds = 0.006 * wide * np.sin(5 * th + 0.9)
        rows.append(middle + (np.cos(th)[:, None] * out) * (ring * (1 + 0.25 * wide) + folds)[:, None]
                    + (np.sin(th)[:, None] * down) * (ring * (1 + 0.10 * wide))[:, None] + (drop * wide * low ** 0.8)[:, None] * (0.92 * down + 0.39 * ax))
        along_.append(np.full(columns, at))
    W, G = grid(rows, closed=True)
    core = np.repeat(np.array([q.mean(0) for q in rows]), columns, 0)
    return W, facing(W, G, core), np.concatenate(along_)


def gown(body: dg.Body, under: np.ndarray, waist: float, hem: float, room: float, flare: float, sleeve: float, drop: float,
         throat: float = 0.085, panels: float = 0.0, stand: Optional[Tuple[float, float]] = None) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, np.ndarray], np.ndarray]:
    """A closed robe: bodice grown from the skin, a skirt all the way round, wide sleeves. Returns points, triangles, which points are lining, and per side how
    far along the arm each point of a wide sleeve sits (-1: not one of that sleeve's). `panels`: a tabard instead, one panel that wide in front and one behind, joined
    over the shoulders and open at both sides. Last, how far every point is from an edge that may carry a border: the ends of wide sleeves, or a tabard's sides and hem."""
    from scipy.spatial import cKDTree
    if panels:
        sleeve, drop = -0.01, 0.0
    V, F = dg.shell(body, waist - 0.012, room, top=body.at("neck")[1] + 0.03, sleeve=0.10 if drop else sleeve, fine=2, throat=throat)
    V, F = dg.largest(drape(V, F, body, waist, 0.85), F)
    if panels:
        pit = body.at("leftUpperArm")[1] - 0.03               # the shoulders come from the body; from the chest down it is two straight sheets
        V, F = keep_only(V, F, V[:, 1] > pit)
        V, F = dg.largest(V, F)
        sheets = [sheet(np.r_[under, V], body, sign, pit + 0.015, waist, hem, panels, room, flare) for sign in (1, -1)]
        S = np.concatenate([q[0] for q in sheets])
        G = np.concatenate([sheets[0][1], sheets[1][1] + len(sheets[0][0])])
    else:
        S, G = full_skirt(under, V, body, waist + 0.008, hem, room, flare)
    V = even_rim(V, F)
    parts, on = [two_walls(V, F, deep=0.07)], []
    parts.append(two_walls(S, G))
    lined = [np.arange(len(parts[0][0])) >= len(V), np.arange(len(parts[1][0])) >= len(S)]
    on = [(None, None), (None, None)]
    border = [P[np.unique(rims(T))] for P, T in ((V, F), (S, G))] if panels else []
    if panels:                                                # the hidden seam under the shoulders is no edge, its ends at the sides are
        border = [border[0][border[0][:, 1] > pit + 0.03], border[1][(border[1][:, 1] < pit - 0.01) | (np.abs(border[1][:, 0]) > panels / 2 - 0.012)]]
    for side in ("left", "right") if drop else ():
        made = bell(V, F, body, side, sleeve, drop)
        if made is not None:
            t = made[2]                                       # lined where one looks in, not up in the armpit
            W, T = two_walls(made[0], made[1], bare=t < t.min() + 0.40 * (t.max() - t.min()))
            parts.append((W, T))
            border.append(made[0][made[2] > made[2].max() - 1e-6])
            lined.append(np.arange(len(W)) >= len(t))
            on.append((side, np.r_[t, t[cKDTree(made[0]).query(W[len(t):])[1]]]))
    ring = standing_collar(V, F, body, *stand) if stand and not panels else None
    if ring is not None:
        parts.append(two_walls(*ring, thick=0.002))
        lined.append(np.arange(len(parts[-1][0])) >= len(parts[-1][0]) // 2)
        on.append((None, None))
    at, FF = 0, []
    for P, T in parts:
        FF.append(T + at)
        at += len(P)
    reach = {s: np.concatenate([t if who == s else np.full(len(P), -1.0) for (who, t), (P, _) in zip(on, parts)]) for s in ("left", "right")}
    VV = np.concatenate([P for P, _ in parts])
    edge = cKDTree(np.concatenate(border)).query(VV)[0] if border else np.full(len(VV), 1.0)
    return VV, np.concatenate(FF), np.concatenate(lined), reach, edge


def sheet(P: np.ndarray, body: dg.Body, sign: int, top: float, waist: float, hem: float, wide: float, room: float, flare: float,
          step: float = 0.010) -> Tuple[np.ndarray, np.ndarray]:
    """One panel of a tabard, in front (`sign` 1) or behind (-1): a single straight piece of cloth. From the chest to the belt it takes the straight way over every hollow, so no belly
    and no fold of what is under it shows; from the belt it hangs, and never comes back in."""
    from scipy.ndimage import gaussian_filter
    P = P[dg.off_arms(P, body, 0.085)]
    low = P[(P[:, 1] < top + 0.02) & (P[:, 1] > hem - 0.02)]
    middle = float(np.median(low[:, 2]))
    xs, ys = np.linspace(-1, 1, 41), np.arange(top, hem - 1e-6, -step)
    gx = np.arange(-wide / 2 - 0.02, wide / 2 + 0.021, 0.010)
    Z = np.full((len(ys), len(gx)), np.nan)
    d = sign * (P[:, 2] - middle)
    ahead = (d > 0) & (np.abs(P[:, 0]) < wide / 2 + 0.02)
    a = np.clip(((top - P[:, 1]) / step).round().astype(int), -1, len(ys))
    ok = ahead & (a >= 0) & (a < len(ys))
    b = ((P[:, 0] - gx[0]) / 0.010).round().astype(int).clip(0, len(gx) - 1)
    np.fmax.at(Z, (a[ok], b[ok]), d[ok])
    for r in Z:
        k = np.isfinite(r)
        if k.any():
            r[:] = np.interp(gx, gx[k], r[k])
    k = np.isfinite(Z[:, 0])
    Z = np.stack([np.interp(-ys, -ys[k], Z[k, c]) for c in range(len(gx))], 1)
    Z = envelope(gx, Z.T).T                                   # straight across
    trunk = ys > waist
    if trunk.sum() > 3:
        Z[trunk] = envelope(-ys[trunk], Z[trunk])             # straight from the chest to the belt
        Z[trunk] = envelope(gx, Z[trunk].T).T
    first = int(trunk.sum())
    Z[first:] = np.maximum.accumulate(Z[max(first - 1, 0):], axis=0)[1 if first else 0:]
    Z = gaussian_filter(Z, (2.5, 2.0), mode="nearest")
    down = np.clip((waist - ys) / max(waist - hem, 1e-6), 0, 1)
    rows = []
    for i, y in enumerate(ys):
        x = xs * wide / 2 * (1 + 0.14 * down[i])
        z = np.interp(x, gx, Z[i]) + room + flare * down[i] ** 1.15 + 0.007 * down[i] ** 1.2 * (np.sin(xs * 7 + 0.6) + 0.5 * np.sin(xs * 12 + 2.0))
        rows.append(np.c_[x, np.full(len(x), y), middle + sign * z])
    V, F = grid(rows)
    return V, facing(V, F, V - [0, 0, sign * 0.1])


def taut(V: np.ndarray, F: np.ndarray, where: np.ndarray, times: int = 220) -> np.ndarray:
    """Hollows filled, nothing pushed in: loose cloth lies over a belly and shows no muscle under it."""
    A, deg = dh.neighbours(F, len(V))
    soft = dg.spread(A, deg, where[:, None].astype(float), 6)
    for i in range(times):
        if i % 20 == 0:
            N = dg.spread(A, deg, dh.vertex_normals(V, F), 8)
            N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
        V = V + N * (np.maximum((((A @ V) / deg[:, None] - V) * N).sum(1), 0)[:, None] * soft)
    return V


def sleeve_weights(W: np.ndarray, reach: Dict[str, np.ndarray], body: dg.Body) -> np.ndarray:
    """Wide sleeves go with their own arm and with nothing else: weighed by what is nearest, their tips would go with the hip."""
    W, J = W.copy(), body.joints
    for side, t in reach.items():
        on = t >= 0
        if not on.any():
            continue
        L = dg.along(body, side)[1]
        elbow = np.clip((t[on] - L[1] + 0.05) / 0.10, 0, 1)
        elbow = elbow * elbow * (3 - 2 * elbow)
        own = np.zeros((int(on.sum()), W.shape[1]))
        own[:, J.index(side + "UpperArm")], own[:, J.index(side + "LowerArm")] = 1 - elbow, elbow
        begins = float(t[on].min())
        near = np.clip((t[on] - begins) / 0.05, 0, 1)[:, None]                     # at the seam it moves as the cloth it is sewn to
        W[on] = near * own + (1 - near) * W[on]
    return W / np.maximum(W.sum(1, keepdims=True), 1e-9)


def neck_ring(P: np.ndarray, body: dg.Body, inner: float, wide: float, room: float = 0.004, thick: float = 0.005, columns: int = 72) -> Tuple[np.ndarray, np.ndarray]:
    """A flat ring lying round the base of the neck on whatever is worn there (`P`): it begins `inner` metres from the middle of the neck and is `wide` across."""
    from scipy.optimize import linprog
    c, high = body.at("neck"), body.at("leftUpperArm")[1]
    d = P[:, [0, 2]] - c[[0, 2]]
    r, a = np.hypot(d[:, 0], d[:, 1]), np.arctan2(d[:, 0], d[:, 1])
    near = (r > inner) & (r < inner + wide) & (P[:, 1] > high - 0.12) & (P[:, 1] < c[1] + 0.004)       # a chin is not something to lie on
    if near.sum() < 24:
        raise ValueError("nothing round the neck for a ring to lie on")
    # only the top of what is there, one point per spot
    spot = np.stack([(d[near] / 0.008).round().astype(int)[:, 0], (d[near] / 0.008).round().astype(int)[:, 1]], 1)
    _, of = np.unique(spot, axis=0, return_inverse=True)
    of = np.asarray(of).ravel()
    top = np.full(of.max() + 1, -np.inf)
    np.maximum.at(top, of, P[near, 1])
    best = np.array([np.nonzero(of == k)[0][P[near, 1][of == k].argmax()] for k in range(len(top))])
    R, A = r[near][best], a[near][best]
    q = np.c_[np.ones(len(R)), R * np.cos(A), R, R * np.cos(2 * A)]
    # metal is stiff: one tilted cone, bent over the shoulders like a saddle, as low as it can lie without cutting into anything. Every direction counts the same
    sector = ((A + np.pi) / (2 * np.pi) * 12).astype(int) % 12
    aim = np.mean([q[sector == k].mean(0) for k in np.unique(sector)], 0)
    lie = linprog(aim, A_ub=-q, b_ub=-top + 0.004, bounds=[(None, None), (-1.0, 1.0), (-1.2, -0.10), (-0.6, 0.6)])
    if not lie.success:
        raise ValueError("no ring lies round this neck")
    th, far = np.arange(columns) * 2 * np.pi / columns, np.linspace(inner, inner + wide, 7)
    flat = lie.x[0] + lie.x[1] * np.cos(th) * far[:, None] + lie.x[2] * far[:, None] + lie.x[3] * np.cos(2 * th) * far[:, None] + room + thick
    rows = [np.c_[c[0] + np.sin(th) * x, flat[i], c[2] + np.cos(th) * x] for i, x in enumerate(far)]
    V, F = grid(rows, closed=True)
    F = facing(V, F, V - [0, 1.0, 0])
    return two_walls(V, F, thick=thick)


def hold_bodice(V: np.ndarray, W: np.ndarray, reach: Dict[str, np.ndarray], body: dg.Body, amount: float) -> np.ndarray:
    """Ease stray upper-arm influence out of the torso before undoing the fitting pose."""
    shoulder = body.at("leftUpperArm")[1]
    scale = shoulder / 1.34
    arms = [body.joints.index(s + "UpperArm") for s in ("left", "right")]
    def ease(t):
        t = np.clip(t, 0, 1)
        return t * t * (3 - 2 * t)

    fade = ease(((shoulder - V[:, 1]) / scale - 0.045) / 0.085)
    fade *= ease((0.20 - np.abs(V[:, 0]) / scale) / 0.062)
    fade *= ease((0.90 - W[:, arms].sum(1)) / 0.16)
    for t in reach.values():
        fade[t >= 0] = 0
    out = W.copy()
    out[:, arms] *= 1 - amount * fade[:, None]
    return out / np.maximum(out.sum(1, keepdims=True), 1e-9)
