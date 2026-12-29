# SPDX-License-Identifier: MPL-2.0
"""One way to make any piece that is not a shirt, a shoe or a coat: a surface wrapped round a part of the body, cut to the outline
the drawing shows.

Capes, skirts, robes, aprons, hoods, breastplates and shoulder plates differ in three things only: what they go round (the trunk, the
head, one limb), whether they lie close or fall from the widest thing above them, and their outline. The first two are said in the
recipe; the outline is read from the drawing of the piece on this very body. Nothing is sculpted, so nothing comes back lumpy, closed
where it should be open, or larger than the hero."""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np

from . import drawn_garment as dg
from . import drawn_hair as dh
from .tied import clip

TURNS = 168                                                  # columns round the axis
STEP = 0.006                                                 # metres between rows


def samples(parts: Sequence[Tuple[np.ndarray, np.ndarray]], gap: float = 0.004) -> np.ndarray:
    """Points all over some surfaces, close enough together that no column of the wrap misses them."""
    out = []
    for V, F in parts:
        a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        long = np.maximum(np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1))
        n = np.clip(np.ceil(long / gap), 1, 24).astype(int)
        out.append(V)
        for k in np.unique(n):
            t = n == k
            for i in range(k + 1):
                for j in range(k + 1 - i):
                    u, w = i / k, j / k
                    out.append(a[t] * (1 - u - w) + b[t] * u + c[t] * w)
    return np.concatenate(out)


class Axis:
    """What a piece goes round. `s` runs up the axis, `ahead` is where angle 0 looks, `aside` where +90 degrees does."""

    def __init__(self, body: dg.Body, on: str):
        self.limb = on not in ("trunk", "head")
        if on == "trunk":
            low, high = body.at("hips"), body.at("neck")
            self.base, self.up = np.array([(low[0] + high[0]) / 2, 0.0, (low[2] + high[2]) / 2]), np.array([0, 1.0, 0])
        elif on == "head":
            h = body.at("head")
            self.base, self.up = np.array([h[0], 0.0, h[2] + 0.02]), np.array([0, 1.0, 0])
        else:
            nxt = {"UpperArm": "LowerArm", "LowerArm": "Hand", "UpperLeg": "LowerLeg", "LowerLeg": "Foot"}
            end = next((on.replace(k, v) for k, v in nxt.items() if on.endswith(k)), None)
            if end is None:
                raise ValueError(on)
            a, b = body.at(on), body.at(end)
            self.up = (a - b) / np.linalg.norm(a - b)         # a limb hangs: up is toward the body
            self.base = b
        ahead = np.array([0, 0, 1.0])
        ahead = ahead - self.up * (ahead @ self.up)
        self.ahead = ahead / np.linalg.norm(ahead)
        self.aside = np.cross(self.up, self.ahead)

    def polar(self, P: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        q = P - self.base
        x, z = q @ self.aside, q @ self.ahead
        return q @ self.up, np.arctan2(x, z), np.hypot(x, z)

    def point(self, s, a, r) -> np.ndarray:
        s, a, r = np.broadcast_arrays(s, a, r)
        return self.base + s[..., None] * self.up + (r * np.sin(a))[..., None] * self.aside + (r * np.cos(a))[..., None] * self.ahead


def reach(P: np.ndarray, axis: Axis, rows: np.ndarray) -> np.ndarray:
    """How far out what is worn so far comes, row by row and all the way round."""
    s, a, r = axis.polar(P)
    i = np.round((s - rows[0]) / (rows[1] - rows[0])).astype(int)
    j = np.floor((a + np.pi) / (2 * np.pi) * TURNS).astype(int) % TURNS
    ok = (i >= 0) & (i < len(rows))
    R = np.full((len(rows), TURNS), np.nan)
    flat = np.full(R.size, -np.inf)
    np.maximum.at(flat, i[ok] * TURNS + j[ok], r[ok])
    flat[~np.isfinite(flat)] = np.nan
    R = flat.reshape(R.shape)
    k = np.arange(TURNS)
    for row in R:                                             # small gaps are bridged round the axis, whole empty rows from their neighbours
        have = np.isfinite(row)
        if have.sum() >= 4:
            row[~have] = np.interp(k[~have], np.concatenate([k[have] - TURNS, k[have], k[have] + TURNS]), np.tile(row[have], 3))
    full = np.nonzero(np.isfinite(R).all(1))[0]
    if not len(full):
        raise ValueError("nothing to go round")
    n = np.arange(len(rows))
    return np.stack([np.interp(n, full, R[full, c]) for c in range(TURNS)], 1)


def spanned(R: np.ndarray) -> np.ndarray:
    """Taut over the hollows: what a string pulled round each row would touch."""
    from scipy.spatial import ConvexHull
    ang = (np.arange(TURNS) + 0.5) / TURNS * 2 * np.pi - np.pi
    D = np.c_[np.sin(ang), np.cos(ang)]
    out = R.copy()
    for i, row in enumerate(R):
        q = D * row[:, None]
        e = ConvexHull(q).equations                           # n.x + d <= 0 inside: along a ray it is left at -d / (n.ray)
        c = D @ e[:, :2].T
        out[i] = np.where(c > 1e-9, -e[:, 2] / np.maximum(c, 1e-9), np.inf).min(1)
    return out


def soft(R: np.ndarray, up: float, turn: float) -> np.ndarray:
    from scipy import ndimage
    return ndimage.gaussian_filter1d(ndimage.gaussian_filter1d(R, up, axis=0, mode="nearest"), turn, axis=1, mode="wrap")


def falling(R: np.ndarray, rows: np.ndarray, give: float) -> np.ndarray:
    """Cloth comes down from the widest thing above it. `give` is how much it finds its way back in, per metre."""
    out = R.copy()
    for i in range(len(rows) - 2, -1, -1):                    # rows run upward
        out[i] = np.maximum(R[i], out[i + 1] - give * (rows[1] - rows[0]))
    return out


def inside(mask: np.ndarray, cam: Dict[str, float], yaw: float, V: np.ndarray, even: float = 2.0) -> np.ndarray:
    """How deep each point lies inside an outline, in metres; negative outside."""
    from scipy import ndimage
    d = (ndimage.distance_transform_edt(mask) - ndimage.distance_transform_edt(~mask)) * cam["size"] / dh.RES
    d = ndimage.gaussian_filter(d, even)
    px = dh.pixels(V, cam, yaw)
    return ndimage.map_coordinates(d, [np.clip(px[:, 1], 0, dh.RES - 1), np.clip(px[:, 0], 0, dh.RES - 1)], order=1)


def heights(mask: np.ndarray, cam: Dict[str, float]) -> Tuple[float, float]:
    ys = np.nonzero(mask.sum(1) > 2)[0]
    y = lambda row: cam["cy"] + cam["size"] / 2 - row / dh.RES * cam["size"]
    return y(ys[-1]), y(ys[0])


def widths(masks: Dict[str, np.ndarray], cam: Dict[str, float], axis: Axis, rows: np.ndarray, far: float) -> np.ndarray:
    """How far the outline reaches from the axis to either side, square to it, at each row: (rows, 2), 0 where it is not."""
    from scipy import ndimage
    out = np.zeros((len(rows), 2))
    r = np.arange(0.0, far, 0.003)
    for side, m in masks.items():
        if side not in ("front", "back"):                     # from the outside one looks along that very line
            continue
        for k, a in enumerate((np.pi / 2, -np.pi / 2)):
            px = dh.pixels(axis.point(rows[:, None], a, r[None]).reshape(-1, 3), cam, dg.SIDES[side])
            on = ndimage.map_coordinates(m.astype(float), [px[:, 1], px[:, 0]], order=1, mode="constant").reshape(len(rows), len(r)) > 0.5
            out[:, k] = np.maximum(out[:, k], np.where(on.any(1), r[len(r) - 1 - on[:, ::-1].argmax(1)], 0.0))
    return out


def agree(front: np.ndarray, back: np.ndarray, img: np.ndarray, cam: Dict[str, float]) -> Tuple[np.ndarray, np.ndarray]:
    """The back of a piece brought to the size its front was drawn: (outline, picture). Two drawings of one cape never agree on its
    length and width; the front is the one that was checked against the art."""
    from scipy import ndimage
    R = dh.RES
    def spans(m):
        rows = np.nonzero(m.sum(1) > 2)[0]
        n = np.arange(rows[0], rows[-1] + 1)
        lo = np.array([np.nonzero(m[r])[0][0] if m[r].any() else np.nan for r in n], float)
        hi = np.array([np.nonzero(m[r])[0][-1] if m[r].any() else np.nan for r in n], float)
        ok = np.isfinite(lo)
        lo, hi = np.interp(n, n[ok], lo[ok]), np.interp(n, n[ok], hi[ok])
        last = int(0.88 * len(n))                             # a torn hem ends in one long rag: it is not the width of the cape
        lo[last:], hi[last:] = lo[last - 8:last].mean(), hi[last - 8:last].mean()
        return n, ndimage.gaussian_filter1d(lo, 9, mode="nearest"), ndimage.gaussian_filter1d(hi, 9, mode="nearest")
    n, lo, hi = spans(front[:, ::-1])                         # seen from behind, his left is on the left
    k, blo, bhi = spans(back)
    y = np.arange(R)
    from_y = k[0] + (y - n[0]) / max(n[-1] - n[0], 1) * (k[-1] - k[0])
    L, H = np.interp(y, n, lo), np.interp(y, n, hi)
    bl, bh = np.interp(from_y, k, blo), np.interp(from_y, k, bhi)
    x = np.arange(R)[None]
    from_x = bl[:, None] + (x - L[:, None]) / np.maximum(H - L, 1)[:, None] * (bh - bl)[:, None]
    at = [np.broadcast_to(from_y[:, None], (R, R)), from_x]
    out = np.stack([ndimage.map_coordinates(img[..., c].astype(float), at, order=1, mode="nearest") for c in range(3)], -1)
    m = ndimage.map_coordinates(back.astype(float), at, order=1, mode="constant") > 0.5
    m[:n[0]] = m[n[-1] + 1:] = False
    return m, np.clip(out, 0, 255).astype(np.uint8)


def level(front: np.ndarray, other: np.ndarray, img: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Another view of a piece brought to the height it has from the front: (picture, outline)."""
    from scipy import ndimage
    a, b = np.nonzero(front.sum(1) > 2)[0], np.nonzero(other.sum(1) > 2)[0]
    k = (b[-1] - b[0]) / max(a[-1] - a[0], 1)
    if not 0.6 < k < 1.7:                                     # too different to be the same thing seen from there: better left as it is
        return img, other
    x0 = np.nonzero(other.any(0))[0].mean()
    yy, xx = np.mgrid[0:len(front), 0:front.shape[1]].astype(float)
    at = [b[0] + (yy - a[0]) * k, x0 + (xx - x0) * k]
    out = np.stack([ndimage.map_coordinates(img[..., c].astype(float), at, order=1, mode="nearest") for c in range(3)], -1)
    return np.clip(out, 0, 255).astype(np.uint8), ndimage.map_coordinates(other.astype(float), at, order=1, mode="constant") > 0.5


def wrap(body: dg.Body, under: np.ndarray, on: str, masks: Dict[str, np.ndarray], cam: Dict[str, float], falls: bool = False, room: float = 0.008,
         thick: float = 0.004, give: float = 0.03, taut: Optional[bool] = None, closed: bool = False,
         nude: Optional[np.ndarray] = None, outward: float = 0.0, hem: Optional[float] = None, top: Optional[float] = None) -> Dict[str, Any]:
    """The piece: {V, F, lining}. `masks` are its outlines from the front and from the back, on this body, seen by `cam`; on a limb also from
    its outer side, `left` or `right`, which is where a battle camera stands. `nude`: points of the bare body, for a piece that was drawn on it. Clothes
    under the piece push it outward, but its outline is still read where it was drawn; `was` says where that is for every point."""
    axis = Axis(body, on)
    lo = min(heights(m, cam)[0] for m in masks.values()) - 0.03
    hi = max(heights(m, cam)[1] for m in masks.values()) + 0.03
    B = None
    if axis.limb and nude is not None:
        rows = np.arange(-0.10, np.linalg.norm(axis.base - body.at(on)) + 0.16, STEP)
        n = nude[own_side(nude, on) & (axis.polar(nude)[2] < 0.20)]
        B = soft(reach(n, axis, rows), 2.0, 1.6) + 0.006
        ang = (np.arange(TURNS) + 0.5) / TURNS * 2 * np.pi - np.pi
        S, A = np.meshgrid(rows, ang, indexing="ij")
        skin = axis.point(S, A, B).reshape(-1, 3)
        there = np.max([inside(m_, cam, dg.SIDES[k], skin) for k, m_ in masks.items()], 0).reshape(B.shape) > -0.02
        s, a, r = axis.polar(under)
        i, j = np.round((s - rows[0]) / STEP).astype(int), np.floor((a + np.pi) / (2 * np.pi) * TURNS).astype(int) % TURNS
        ok = (i >= 0) & (i < len(rows)) & own_side(under, on)
        # what is worn on this limb, not the ribs or the sleeve beside it; a coat's skirt hangs well off the thigh
        ok[ok] = there[i[ok], j[ok]] & (r[ok] < B[i[ok], j[ok]] + (0.10 if on.endswith("UpperLeg") else 0.03 if on.endswith("Arm") else 0.045))
        under = np.concatenate([under[ok], n])
    elif axis.limb:
        s, _, r = axis.polar(under)
        covered = np.zeros(len(under), bool)                  # what it lies on, and not the neck or the ribs beside it
        for k, m_ in masks.items():
            covered |= inside(m_, cam, dg.SIDES[k], under) > -0.004
        near = under[(r < 0.20) & covered]
        s = axis.polar(near)[0]
        rows = np.arange(-0.02, np.linalg.norm(axis.base - body.at(on)) + 0.16, STEP)
        under = near
    else:
        rows = np.arange(lo, hi, STEP)
        if on == "trunk":
            covered = np.zeros(len(under), bool)              # an arm counts only where the piece is drawn over it
            for k, m_ in masks.items():
                covered |= inside(m_, cam, dg.SIDES[k], under) > 0.004
            under = under[dg.off_arms(under, body, 0.085) | (covered & (under[:, 1] > body.at("leftUpperArm")[1] - 0.16))]
            if nude is not None:
                B = soft(reach(nude[dg.off_arms(nude, body, 0.085)], axis, rows), 2.0, 1.6) + 0.006
                s, a, r = axis.polar(under)                   # and no sleeve that comes near the ribs: a wing would grow out toward the elbow
                i, j = np.round((s - rows[0]) / STEP).astype(int), np.floor((a + np.pi) / (2 * np.pi) * TURNS).astype(int) % TURNS
                ok = (i >= 0) & (i < len(rows))
                ok[ok] = r[ok] < B[i[ok], j[ok]] + 0.05
                under = under[ok]
    R = reach(under, axis, rows)
    R = soft(spanned(R) if (falls if taut is None else taut) else R, 2.0, 1.6) + room
    least = R
    if falls:
        R = soft(falling(R, rows, give), 4.0, 2.5)
    ang = (np.arange(TURNS) + 0.5) / TURNS * 2 * np.pi - np.pi
    from scipy import ndimage                                 # as wide as it is drawn
    w = widths(masks, cam, axis, rows, 0.24 if axis.limb else 0.70)
    if B is not None:                                         # it stands off the clothes as far as it was drawn off the skin
        for k, sign in enumerate((1, -1)):
            here = np.sin(ang) * sign > 0
            w[:, k] = np.where(w[:, k] > 0, w[:, k] + np.maximum(R[:, here].max(1) - B[:, here].max(1) - room, 0), 0)
    out = []
    for k, sign in enumerate((1, -1)):
        here = np.sin(ang) * sign > 0
        at = R[:, here].max(1)
        # never tighter than what is under it; cloth that would hang wider than it is drawn is brought in to the drawing
        wider = np.maximum(w[:, k], least[:, here].max(1) if falls else at) / np.maximum(at, 1e-3)
        have = w[:, k] > 0
        if have.any():
            n = np.arange(len(rows))
            wider = np.interp(n, n[have], wider[have])
        wider = ndimage.gaussian_filter1d(wider, 5, mode="nearest")
        if falls:                                             # a rounded corner is an outline, not a cape drawn in at the hem
            full = at * wider
            end = max(int(0.14 * len(full)), 2)
            full[:end] = np.maximum(full[:end], full[end] * 0.99)
            wider = full / np.maximum(at, 1e-3)
        out.append(wider)
    for k, sign in enumerate((1, -1)):
        here = np.sin(ang) * sign > 0
        # a plate that stands off to the side stands off ahead and behind too; cloth pulled wide does not
        more = (out[k][:, None] - 1) * np.sin(ang[here])[None] ** 2
        if not falls:
            more = np.maximum(more, 0.7 * (np.minimum(np.maximum(out[0], out[1]), 1.6) - 1)[:, None])
        R[:, here] *= 1 + more
    R = np.maximum(soft(R, 1.5, 1.5), least - 0.004)
    S, A = np.meshgrid(rows, ang, indexing="ij")
    V = axis.point(S, A, R).reshape(-1, 3)
    n, m = R.shape
    i, j = np.meshgrid(np.arange(n - 1), np.arange(m), indexing="ij")
    a, b, c, d = i * m + j, i * m + (j + 1) % m, (i + 1) * m + j, (i + 1) * m + (j + 1) % m
    F = np.concatenate([np.stack([a, b, d], -1).reshape(-1, 3), np.stack([a, d, c], -1).reshape(-1, 3)])
    N = dh.vertex_normals(V, F)
    facing = (N * (V - axis.point(S, A, R * 0.5).reshape(-1, 3))).sum(1).mean()
    if facing < 0:
        F, N = F[:, ::-1], -N
    # the outline: from the front for what looks forward, from behind for the rest, and past the turn of the side whichever sees it
    look = N[:, 2]
    share = np.clip((look + 0.18) / 0.36, 0, 1)
    X = V if B is None else axis.point(S, A, B).reshape(-1, 3)
    if B is not None and outward:                             # worn further round the limb than it was drawn
        step = int(round(outward / 360 * TURNS)) * (-1 if on.startswith("right") else 1)
        X, N = (np.roll(q.reshape(n, m, 3), step, axis=1).reshape(-1, 3) for q in (X, N))
        look = N[:, 2]
        share = np.clip((look + 0.18) / 0.36, 0, 1)
    if closed and not axis.limb:                              # a body wider than the drawing is no reason for a robe to open at its sides
        s, _, _ = axis.polar(V)
        rim = np.stack([np.interp(s, rows, ndimage.gaussian_filter1d(w[:, k], 3)) for k in (0, 1)], 1) - 0.022
        x = V[:, 0] - axis.base[0]
        x = np.where(x > 0, np.minimum(x, np.maximum(rim[:, 0], 0.02)), np.maximum(x, -np.maximum(rim[:, 1], 0.02)))
        X = np.c_[x + axis.base[0], V[:, 1:]]
    deep = {k: np.clip(inside(m_, cam, dg.SIDES[k], X, 2.0 if falls else 4.0), -0.06, 0.06) for k, m_ in masks.items()}
    front, back = deep.get("front", np.full(len(V), -0.06)), deep.get("back", np.full(len(V), -0.06))
    field = share * front + (1 - share) * back
    turn = np.clip(1 - np.abs(look) / 0.6, 0, 1)              # round the side both drawings end: it is there if either comes up to it
    field = field + turn * (np.maximum(front, back) + (0.014 if falls else 0.003) - field)
    for k in ("left", "right"):                               # what looks outward is cut to the drawing from there, gliding over into the other two
        if k in deep:
            out_ = np.clip((dh.turn(N, dg.SIDES[k])[:, 2] - 0.30) / 0.45, 0, 1)
            out_ = out_ * out_ * (3 - 2 * out_)
            field = field * (1 - out_) + deep[k] * out_
            if B is not None:                                 # at the corner two drawings of one plate never quite meet: it is there if either has it
                field = field + out_ * np.clip((look + 0.15) / 0.2, 0, 1) * (np.maximum(front + 0.004, field) - field)
    if outward:
        N = dh.vertex_normals(V, F)
    if hem is not None:
        field = np.minimum(field, V[:, 1] - hem)
    if top is not None:
        field = np.minimum(field, top - V[:, 1])
    if not falls:                                             # and its edge runs smooth
        A, deg = dh.neighbours(F, len(V))
        field = dg.spread(A, deg, field[:, None], 14)[:, 0]
    V, F, N = clip(V, F, field, N)
    if not len(F):
        raise ValueError("the outline missed the body")
    V, F, keep = _largest(V, F, 0.04)
    N = N[keep]
    made = solid(V, F, N, thick)
    if B is not None and axis.limb:                           # how far every point is from the real edge, for the rim painted along it
        from scipy.spatial import cKDTree
        E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
        E, times = np.unique(E, axis=0, return_counts=True)
        if (times == 1).any():
            made["edge"] = np.tile(cKDTree(V[np.unique(E[times == 1])]).query(V)[0], 2)
    if B is not None:
        from scipy import ndimage
        s, a, _ = axis.polar(made["V"])
        at = [(s - rows[0]) / STEP, ((a + np.pi) / (2 * np.pi) * TURNS - 0.5) % TURNS]
        if outward:
            a = (a - step / TURNS * 2 * np.pi + np.pi) % (2 * np.pi) - np.pi
            at[1] = ((a + np.pi) / (2 * np.pi) * TURNS - 0.5) % TURNS
        made["was"] = axis.point(s, a, ndimage.map_coordinates(np.c_[B, B[:, :1]], at, order=1, mode="nearest"))
    return made


def looks(on: str) -> np.ndarray:
    """Which way a cap over a joint looks."""
    way = next(v for k, v in JOINTS.items() if on.endswith(k))[1]
    return np.array([-way[0] if on.startswith("right") else way[0], way[1], way[2]]) / np.linalg.norm(way)


def own_side(P: np.ndarray, on: str) -> np.ndarray:
    """Points on the leg a piece is for. Two legs side by side are nearer to each other than a knee is wide."""
    if not on.endswith(("UpperLeg", "LowerLeg", "Knee")):
        return np.ones(len(P), bool)
    return P[:, 0] * (1 if on.startswith("left") else -1) > 0.002


JOINTS = {"Shoulder": ("UpperArm", (0.62, 0.78, 0.0)), "Elbow": ("LowerArm", (0.55, 0.0, -0.83)), "Knee": ("LowerLeg", (0.0, 0.1, 1.0))}      # the joint, and which way its cap looks


def is_cap(on: str) -> bool:
    return any(on.endswith(k) for k in JOINTS)


def cap(body: dg.Body, under: np.ndarray, on: str, masks: Dict[str, np.ndarray], cam: Dict[str, float], room: float = 0.02, thick: float = 0.008,
        nude: Optional[np.ndarray] = None, size: float = 1.0) -> Dict[str, Any]:
    """A dome over a joint: shoulder plates, elbow and knee guards. A wrap round the limb has no lid; this one is a bowl seen from the joint outward,
    as even as beaten metal, and cut to the drawings like every other piece."""
    from scipy.spatial import cKDTree
    kind = next(k for k in JOINTS if on.endswith(k))
    side = "left" if on.startswith("left") else "right"
    bone, _ = JOINTS[kind]
    pole = looks(on)
    centre = body.at(side + bone) - pole * 0.02
    a = np.cross(pole, [0.0, 0.0, 1.0] if abs(pole[2]) < 0.9 else [0.0, 1.0, 0.0])
    a /= np.linalg.norm(a)
    b = np.cross(pole, a)
    rings, turns = 90, 180
    t = np.linspace(0.0, np.radians(125), rings)[1:]
    u = np.arange(turns) * 2 * np.pi / turns
    D = np.concatenate([pole[None], (np.cos(t)[:, None, None] * pole + np.sin(t)[:, None, None] * (np.cos(u)[None, :, None] * a + np.sin(u)[None, :, None] * b)).reshape(-1, 3)])
    def outward(q, r):                                        # how far out points come in every direction
        hits = cKDTree(q / r[:, None]).query_ball_point(D, 2 * np.sin(np.radians(5) / 2))
        R = np.array([r[h].max() if h else np.nan for h in hits])
        some = np.isfinite(R)
        return np.where(some, R, R[some][cKDTree(D[some]).query(D)[1]])

    skin = None
    if nude is not None:                                      # drawn on the bare body: its outline is read there, whatever is worn under it now
        n = nude[own_side(nude, on)] - centre
        d = np.linalg.norm(n, axis=1)
        n, d = n[(d < 0.20) & (d > 0.01)], d[(d < 0.20) & (d > 0.01)]
        bare = outward(n, d) + 0.006
        skin = centre + D * bare[:, None]
        under = np.concatenate([under[own_side(under, on)], n + centre])
    q = under - centre
    r = np.linalg.norm(q, axis=1)
    covered = np.zeros(len(under), bool)
    which = None if skin is None else cKDTree(D).query(q / np.maximum(r, 1e-6)[:, None])[1]
    where = under if skin is None else skin[which]
    for k, m_ in masks.items():
        covered |= inside(m_, cam, dg.SIDES[k], where) > -0.006
    near = covered & (r < 0.20) & (r > 0.01)
    if skin is not None:                                      # not the collar or the ribs beside the joint
        near &= r < bare[which] + 0.045
    if near.sum() < 50:
        raise ValueError("the outline missed the body")
    q, r = q[near], r[near]
    # over the body a bowl without a dent: each direction as far as anything within 28 degrees of it
    R = outward(q, r)
    close = cKDTree(D).query_ball_point(D, 2 * np.sin(np.radians(28) / 2))
    high = np.array([(R[c] * np.clip((D[c] @ D[i] - np.cos(np.radians(28))) / (1 - np.cos(np.radians(28))), 0, 1) ** 0.25).max() for i, c in enumerate(close)])
    even = np.array([high[c].mean() for c in close])
    R = np.maximum(even, R) + room
    R = np.array([R[c].mean() for c in cKDTree(D).query_ball_point(D, 2 * np.sin(np.radians(9) / 2))])
    V = centre + D * R[:, None]
    j = np.arange(turns)
    F = [np.stack([np.zeros(turns, int), 1 + j, 1 + (j + 1) % turns], -1)]
    for i in range(rings - 2):
        p, n = 1 + i * turns, 1 + (i + 1) * turns
        F += [np.stack([p + j, n + j, n + (j + 1) % turns], -1), np.stack([p + j, n + (j + 1) % turns, p + (j + 1) % turns], -1)]
    F = np.concatenate(F)
    N = dh.vertex_normals(V, F)
    if (N * D).sum(1).mean() < 0:
        F, N = F[:, ::-1], -N
    # cut to the outlines, each believed for what faces it. The rim shows from everywhere, so what no view looks at squarely is there if any drawing has it
    deep = {k: np.clip(inside(m_, cam, dg.SIDES[k], V if skin is None else skin, 4.0), -0.06, 0.06) for k, m_ in masks.items()}
    w = {k: np.clip(dh.turn(N, dg.SIDES[k])[:, 2], 0, 1) ** 2 for k in masks}
    total = sum(w.values())
    seen = sum(w[k] * deep[k] for k in masks) / np.maximum(total, 1e-6)
    most = np.maximum.reduce(list(deep.values())) + 0.004
    sure = np.clip(total / 0.35, 0, 1)
    field = seen * sure + most * (1 - sure)
    # hard things have one even rim. How far the plate reaches in each direction is read off the drawings, and one smooth curve goes through it:
    # three drawings never agree to the centimetre, and cut to each in turn the edge would fray
    grid = field[1:].reshape(rings - 1, turns)
    gone = grid <= 0
    first = np.where(gone.any(0), gone.argmax(0), rings - 2)
    ends = t[np.clip(first, 0, rings - 2)]
    ends = np.where(ends < np.radians(25), np.nan, ends)      # nothing seen there at all
    known = np.isfinite(ends)
    if known.sum() < turns // 3:
        raise ValueError("the outline missed the body")
    basis = np.stack([np.ones(turns)] + [f(h * u) for h in (1, 2, 3, 4) for f in (np.cos, np.sin)], 1)
    weight = known.astype(float)
    curve = np.nan_to_num(ends, nan=float(np.nanmedian(ends)))
    for _ in range(12):                                       # the odd direction in which a drawing slipped does not pull the rim along
        bow = np.diag([0.0] + [0.02 * h ** 4 for h in (1, 2, 3, 4) for _ in (0, 1)])
        coef = np.linalg.solve(basis.T @ (basis * weight[:, None]) + bow, basis.T @ (curve * weight))
        off = np.abs(basis @ coef - curve)
        weight = known / np.maximum(off, 0.03)
    rim = np.clip(basis @ coef, np.radians(35), np.radians(120))
    grown = 1.0
    if skin is not None:                                      # as large as it was drawn: further out, the same plate spans a smaller angle
        front = D @ pole > np.cos(np.radians(60))
        grown = max(float(np.median(R[front]) / np.median(bare[front])), 1.0)
        grown /= size
        rim = np.clip(rim / grown, np.radians(25), np.radians(120))
    field = np.concatenate([[1.0], (rim[None] - t[:, None]).reshape(-1)])
    V, F, N = clip(V, F, field, N)
    V, F, keep = _largest(V, F, 0.10)
    made = solid(V, F, N[keep], thick)
    q = made["V"] - centre                                    # how far every point is from the rim, along the metal
    far_ = np.linalg.norm(q, axis=1)
    lean = np.arccos(np.clip((q @ pole) / np.maximum(far_, 1e-6), -1, 1))
    round_ = np.arctan2(q @ b, q @ a) % (2 * np.pi)
    made["edge"] = (np.interp(round_, np.r_[u, 2 * np.pi], np.r_[rim, rim[0]]) - lean) * far_
    if skin is not None:
        then = np.minimum(lean * grown, t[-1])
        way = np.cos(then)[:, None] * pole + np.sin(then)[:, None] * (np.cos(round_)[:, None] * a + np.sin(round_)[:, None] * b)
        made["was"] = skin[cKDTree(D).query(way)[1]]
    return made


def _largest(V: np.ndarray, F: np.ndarray, least: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Without crumbs: every part that has at least this share of the points."""
    import scipy.sparse as sp
    link = sp.coo_matrix((np.ones(F.size), (F.ravel(), F[:, [1, 2, 0]].ravel())), shape=(len(V), len(V)))
    _, lab = sp.csgraph.connected_components(link, directed=False)
    big = np.bincount(lab) >= least * len(V)
    keep = np.nonzero(big[lab])[0]
    back = np.full(len(V), -1)
    back[keep] = np.arange(len(keep))
    G = back[F]
    return V[keep], G[(G >= 0).all(1)], keep


def solid(V: np.ndarray, F: np.ndarray, N: np.ndarray, thick: float) -> Dict[str, Any]:
    """A sheet given its thickness inward, with a closed edge all round."""
    N = N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-9)
    n = len(V)
    E = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    key = np.sort(E, 1) @ np.array([n + 1, 1])
    _, first, count = np.unique(key, return_index=True, return_counts=True)
    rim = E[first[count == 1]]
    edge = np.concatenate([np.stack([rim[:, 1], rim[:, 0], rim[:, 0] + n], 1), np.stack([rim[:, 1], rim[:, 0] + n, rim[:, 1] + n], 1)])
    return {"V": np.concatenate([V, V - N * thick]), "F": np.concatenate([F, F[:, ::-1] + n, edge]), "lining": np.arange(2 * n) >= n}
