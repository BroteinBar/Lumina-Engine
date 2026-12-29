# SPDX-License-Identifier: MPL-2.0
"""Closely cropped hair, grown from the skull instead of sculpted.

A sculptor needs something with a shape of its own. Hair a centimetre deep has none: it comes back lumpy, torn at the temples and with a step at the nape. Here
the skull is the shape: a smooth cap as deep as the drawings show, that ends at the drawn hairline, with pointed locks lying on it, combed off the forehead, over the
crown and down to the nape. A drawn tip is never copied from an outline: an outline has no depth, and its tips came back as ridges running round the head."""
from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np

from . import drawn_hair as dh
from . import face_portrait as fp

BINS = 720


def of_head(p: Dict[str, Any]) -> bool:
    """Skin of the head: a base often keeps only the face apart, and the back of the skull is part of its body."""
    return fp.is_skin(p["mat"]) or ("Body" in p["mat"] and "SKIN" in p["mat"])


def reach(mask: np.ndarray, at: np.ndarray) -> np.ndarray:
    """How many pixels an outline runs from a point in each of BINS directions, counted anticlockwise from the picture's right."""
    from scipy import ndimage
    a = np.arange(BINS) * 2 * np.pi / BINS
    r = np.arange(0, mask.shape[0] * 0.75, 0.5)
    hit = ndimage.map_coordinates(mask.astype(float), [at[1] - np.sin(a)[:, None] * r, at[0] + np.cos(a)[:, None] * r], order=1) > 0.5
    return np.where(hit.any(1), r[hit.shape[1] - 1 - hit[:, ::-1].argmax(1)], 0.0)


def skull_along(D: np.ndarray, centre: np.ndarray, T: np.ndarray) -> np.ndarray:
    """How far the head reaches from its centre along each direction: the farthest triangle the ray meets, 0 for none."""
    from scipy.spatial import cKDTree
    A, e1, e2 = T[:, 0] - centre, T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    mid = A + (e1 + e2) / 3
    # only triangles whose bounding cone holds the ray can be met
    far = np.linalg.norm(mid, axis=1)
    wide = np.max([np.linalg.norm(T[:, k] - centre - mid, axis=1) for k in range(3)], 0) / np.maximum(far, 1e-6)
    out, tree = np.zeros(len(D)), cKDTree(D)
    for k, rays in enumerate(tree.query_ball_point(mid / np.maximum(far, 1e-6)[:, None], np.minimum(1.6 * wide + 0.01, 2.0))):
        d = D[rays]
        h = np.cross(d, e2[k])
        det = h @ e1[k]
        ok = np.abs(det) > 1e-14
        inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        q = np.cross(-A[k], e1[k])
        u, v, t = (h @ -A[k]) * inv, (d @ q) * inv, (e2[k] @ q) * inv
        hit = ok & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (t > 0)
        out[rays] = np.maximum(out[rays], np.where(hit, t, 0))
    return out


def locks(V: np.ndarray, N: np.ndarray, line: np.ndarray, count: int, seed: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    """Pointed locks lying on the cap, evenly spread: each follows the surface along the comb, and its tip lifts off."""
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(seed)
    able = np.nonzero(line > 0.004)[0]
    area = cKDTree(V[able])
    chosen, gap = [], np.sqrt(0.09 / count) * 0.8            # a cap is about 0.09 square metres
    free = np.ones(len(able), bool)
    for i in rng.permutation(len(able)):
        if free[i]:
            chosen.append(able[i])
            free[area.query_ball_point(V[able[i]], gap)] = False
    tree, P, F = cKDTree(V), [], []
    for i in chosen:
        high = float(np.clip((N[i, 1] + 0.1) / 0.8, 0, 1)) + 0.5 * float(np.clip(N[i, 2], 0, 1))      # long on top, cropped at the sides
        long, wide = (0.020 + 0.024 * high) * rng.uniform(0.8, 1.25), (0.0075 + 0.0045 * high) * rng.uniform(0.8, 1.2)
        lift, sway = (0.0015 + 0.010 * high) * rng.uniform(0.5, 1.3), rng.normal(0, 0.28)
        at, base = V[i], len(P)
        for k in range(5):
            _, j = tree.query(at)
            n = N[j]
            way = np.array([0.0, n[2], -1.0]) + sway * np.array([1.0, 0, 0])      # up off the forehead, back over the crown, down the nape
            way -= n * (way @ n)
            way /= np.linalg.norm(way) + 1e-9
            side = np.cross(n, way)
            s = k / 4
            half = wide * (0.55, 1.0, 0.85, 0.5, 0.0)[k]
            c = V[j] + n * (lift * s ** 2 + 0.0004)
            if k < 4:
                P += [c - side * half - n * 0.002, c + n * wide * (0.12, 0.30, 0.28, 0.16)[k], c + side * half - n * 0.002]
            else:
                P.append(c)
            at = V[j] + way * long / 4
        for k in range(3):
            a, b_ = base + 3 * k, base + 3 * k + 3
            for m in (0, 1):
                F += [[a + m, a + m + 1, b_ + m + 1], [a + m, b_ + m + 1, b_ + m]]
        F += [[base + 9, base + 10, base + 12], [base + 10, base + 11, base + 12]]
    return np.array(P).reshape(-1, 3), np.array(F, int).reshape(-1, 3)


def grow(picked: Dict[str, Dict[str, Any]], cam: Dict[str, float], b: "fp.Bundle", turns: int = 200, rings: int = 100, least: float = 0.003,
         most: float = 0.07, count: int = 420, shaved: bool = False) -> Dict[str, np.ndarray]:
    """The hair as `drawn_hair.carve` returns it: {V, F, hair_faces, scalp_faces}. `shaved`: stubble, a thin even cap without locks; only its hairline is the drawings'."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from .around import _largest, clip
    skin = [p for p in b.prims if of_head(p)]
    S = np.concatenate([p["pos"][p["tri"]].reshape(-1, 3) for p in skin] + [p["pos"][p["tri"]].mean(1) for p in skin])
    head = S[(S[:, 1] > cam["chin"] + 0.02) & (np.abs(S[:, 0]) < 0.14)]
    centre = np.array([0.0, cam["chin"] + 0.55 * (head[:, 1].max() - cam["chin"]), (head[:, 2].min() + head[:, 2].max()) / 2])
    t = np.linspace(0, np.radians(150), rings)[1:]            # from the crown down past the nape
    u = np.arange(turns) * 2 * np.pi / turns
    D = np.concatenate([[[0.0, 1.0, 0.0]], np.stack([np.sin(t)[:, None] * np.sin(u), np.repeat(np.cos(t)[:, None], turns, 1), np.sin(t)[:, None] * np.cos(u)], -1).reshape(-1, 3)])
    T = np.concatenate([p["pos"][p["tri"]] for p in skin])
    skull = skull_along(D, centre, T[(T[..., 1] > cam["chin"] - 0.08).all(1) & (np.abs(T[..., 0]) < 0.14).all(1)])
    hit = skull > 0
    skull = np.where(hit, skull, skull[hit][cKDTree(D[hit]).query(D)[1]])
    sheet = skull[1:].reshape(rings - 1, turns)               # an ear is not the skull
    skull[1:] = np.minimum(sheet, ndimage.gaussian_filter(sheet, 9, mode=("nearest", "wrap")) + 0.005).ravel()

    thick, weight, line, seen = (np.zeros(len(D)) for _ in range(4))
    half, body = cam["size"] / 2, [p for p in dh.bust(b) if of_head(p)]
    for view, yaw in dh.VIEWS.items():
        if view not in picked:
            continue
        c = picked[view]
        _, pid, _ = fp.raster([dict(p, pos=dh.toward(p["pos"], cam, yaw)) for p in body], (-half, cam["cy"] - half, cam["size"]), dh.RES)
        at = dh.pixels(centre[None], cam, yaw)[0]
        whole = ndimage.binary_closing(c["hair"] | c["skin"], iterations=3)
        off = (reach(whole, at) - reach(pid >= 0, at)) * cam["size"] / dh.RES
        there = reach(c["hair"], at) >= reach(whole, at) - 6  # where the outline is hair, not a cheek or an ear
        d = dh.turn(D, yaw)
        k = np.arctan2(d[:, 1], d[:, 0]) / (2 * np.pi) * BINS
        j = np.round(k).astype(int) % BINS
        edge = np.clip(1 - d[:, 2] ** 2, 0, 1) ** 4 * there[j]          # a drawing knows the depth only of what it sees edge on
        thick += edge * np.interp(k, np.arange(-BINS, 2 * BINS), np.tile(np.clip(off, 0, most), 3))
        weight += edge
        depth = (ndimage.distance_transform_edt(c["hair"]) - ndimage.distance_transform_edt(~c["hair"])) * cam["size"] / dh.RES
        px = dh.pixels(centre + D * (skull + least)[:, None], cam, yaw)
        face = np.clip(d[:, 2], 0, 1) ** 2
        line += face * np.clip(ndimage.map_coordinates(depth, [px[:, 1], px[:, 0]], order=1, mode="nearest"), -0.03, 0.03)
        seen += face
    known = weight > 0.02
    if known.sum() < 100:
        raise ValueError("no drawing shows the hair against the page")
    even = thick[known] / weight[known]
    fill = even[cKDTree(D[known]).query(D)[1]]
    blend = np.clip(weight / 0.25, 0, 1)
    thick = np.where(known, thick / np.maximum(weight, 1e-6), 0) * blend + fill * (1 - blend)
    line = line / np.maximum(seen, 1e-6)
    top = np.clip((D[:, 1] - 0.70) / 0.12, 0, 1)              # every side view only grazes the crown and takes it for an edge: it is hair
    line = np.maximum(line, 0.03 * top - 0.03 * (1 - top))
    line = np.where((D[:, 2] > 0.1) & (D[:, 1] < -0.35), -0.03, line)                 # below the middle of the ear, in front of it, grows a beard: that is the face's
    # a drawn head often fills the bald one's outline exactly, hair and all: some depth there is always, most on top and in front
    floor = 0.003 + 0.012 * np.clip((D[:, 1] + 0.15) / 0.8, 0, 1)
    thick = np.maximum(thick, floor)
    sheet = ndimage.gaussian_filter(thick[1:].reshape(rings - 1, turns), 5, mode=("nearest", "wrap"))
    pole = np.clip((np.arange(rings - 1) - 2) / 14, 0, 1)[:, None]                 # all the spokes meet at the crown: there they agree
    thick[1:] = (sheet * pole + sheet[:12].mean() * (1 - pole)).ravel()
    thick[0] = sheet[:12].mean()
    if shaved:
        least, thick = 0.0008, np.full(len(D), 0.0025)
        skin = ndimage.maximum_filter(skull[1:].reshape(rings - 1, turns), size=(3, 7), mode=("nearest", "wrap"))      # a head's own seams stand out by more than stubble is long
        skull = np.r_[skull[0], np.maximum(skull[1:], ndimage.gaussian_filter(skin, (0.7, 1.5), mode=("nearest", "wrap")).ravel())]
        line = np.r_[line[0], ndimage.gaussian_filter(line[1:].reshape(rings - 1, turns), 1.5, mode=("nearest", "wrap")).ravel()]
    ease = np.clip(line / 0.016, 0, 1)                        # it lies down to the skin at the hairline
    V = centre + D * (skull + least + np.maximum(thick - least, 0) * ease * (2 - ease))[:, None]
    a = np.arange(turns)
    F = [np.stack([np.zeros(turns, int), 1 + a, 1 + (a + 1) % turns], -1)]
    for n in range(rings - 2):
        p, m = 1 + n * turns, 1 + (n + 1) * turns
        F += [np.stack([p + a, m + a, m + (a + 1) % turns], -1), np.stack([p + a, m + (a + 1) % turns, p + (a + 1) % turns], -1)]
    F = np.concatenate(F)
    N = dh.vertex_normals(V, F)
    if (N * D).sum(1).mean() < 0:
        F, N = F[:, ::-1], -N
    LV, LF = locks(V, N, line, count) if not shaved else (np.zeros((0, 3)), np.zeros((0, 3), int))
    V, F, N = clip(V, F, line, N)
    V, F, _ = _largest(V, F, 0.02)
    lit = np.cross(LV[LF[:, 1]] - LV[LF[:, 0]], LV[LF[:, 2]] - LV[LF[:, 0]])
    if (lit * (LV[LF].mean(1) - centre)).sum() < 0:
        LF = LF[:, ::-1]
    V, F = np.r_[V, LV], np.r_[F, LF + len(V)]
    return {"V": V, "F": F, "hair_faces": len(F), "scalp_faces": 0}
