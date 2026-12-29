# SPDX-License-Identifier: MPL-2.0
"""What a person would circle in red: something worn underneath that shows through, and parts that float. No pictures to judge, only counts."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
from scipy.spatial import cKDTree

from . import drawn_hair as dh
from . import face_portrait as fp
from .schemas import ManifestError

ORDER = {"skin": 0, "fitted": 1, "shoes": 2, "coat": 3, "cuffs": 4, "hat": 4, "piece": 4, "band": 5}


def pokes(layers: Sequence[Tuple[str, int, np.ndarray, np.ndarray]], tall: float, res: int = 1100, near: float = 0.03) -> List[Dict[str, Any]]:
    """From eight sides: places where a layer lies just in front of one worn over it. `layers`: name, order, points, triangles."""
    cam = {"size": tall * 1.05, "cy": tall / 2, "cz": 0.0, "chin": tall}
    half, found = cam["size"] / 2, {}
    cm2 = (cam["size"] / res * 100) ** 2
    for yaw in range(0, 360, 45):
        depth = {}
        for name, order, V, F in layers:
            n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
            T = F[dh.turn(n, yaw)[:, 2] > 0]                  # outsides only: a lining seen through an open front is no fault
            z, pid, _ = fp.raster([{"pos": dh.toward(V, cam, yaw), "tri": T, "uv": np.zeros((len(V), 2))}], (-half, cam["cy"] - half, 2 * half), res)
            depth[name] = np.where(pid >= 0, z, np.nan)
        for a, oa, *_ in layers:
            for b, ob, *_ in layers:
                if oa < ob:
                    d = depth[a] - depth[b]
                    m = (d > 0.0005) & (d < near)
                    if m.any():
                        k = found.setdefault((a, b), {"cm2": 0.0, "from": 0, "at": 0.0})
                        area = float(m.sum() * cm2)
                        if area > k["cm2"]:
                            k.update(cm2=round(area, 2), **{"from": yaw}, at=round(float(cam["cy"] + half - np.nonzero(m)[0].mean() / res * 2 * half), 2))
    return [{"under": a, "over": b, **k} for (a, b), k in sorted(found.items(), key=lambda x: -x[1]["cm2"]) if k["cm2"] > 0.5]


def floats(layers: Sequence[Tuple[str, int, np.ndarray, np.ndarray]], names: Sequence[str], far: float = 0.012) -> List[Dict[str, Any]]:
    """Small parts and how far they stand off whatever is nearest: a toggle lies on its coat."""
    from scipy.spatial import cKDTree
    out = []
    for n in names:
        V = next(v for m, _, v, _ in layers if m == n)
        # corners alone would call a toggle in the middle of a large triangle loose
        rest = np.concatenate([q for m, _, v, f in layers if m != n and not m.startswith(n.rsplit("_", 1)[0] + "_")
                               for q in (v, v[f].mean(1), *((v[f[:, k]] + v[f[:, k - 1]]) / 2 for k in range(3)))])
        d = cKDTree(rest).query(V)[0]
        if np.percentile(d, 95) > far:
            out.append({"part": n, "off_mm": round(1e3 * float(np.percentile(d, 95)), 1)})
    return out


def worn(folder: str) -> Tuple[List[int], Dict[str, Any]]:
    """What `res://tests/clothes_check.gd` wrote: the ticks, and per garment its triangles and a function from tick to posed points."""
    d = Path(folder)
    index = json.loads((d / "index.json").read_text())
    out = {}
    for name, about in index["meshes"].items():
        n, k = int(about["points"]), int(about["per_point"])
        V = np.fromfile(d / (name + ".points"), np.float32).reshape(n, 3)
        B, W = np.fromfile(d / (name + ".bones"), np.int32).reshape(n, k), np.fromfile(d / (name + ".weights"), np.float32).reshape(n, k)
        F = np.fromfile(d / (name + ".triangles"), np.int32).reshape(-1, 3)[:, ::-1]        # the engine winds the other way round

        def at(tick, name=name, V=V, B=B, W=W):
            M = np.fromfile(d / ("%s_%04d.pose" % (name, tick)), np.float32).reshape(-1, 3, 4)
            return np.einsum("nk,nkij,nj->ni", W, M[B], np.c_[V, np.ones(len(V), np.float32)])
        out[name] = {"F": F, "at": at, "points": V}
    return [int(t) for t in index["ticks"]], out


def rim(V: np.ndarray, F: np.ndarray, least: float = 0.0) -> np.ndarray:
    """Points on the open edge of a garment (points at one spot count as one: a painted garment is cut up into patches).
    `least`: an edge that goes round less than this many metres is a flaw in the mesh, not an opening."""
    _, one = np.unique(np.round(V, 5), axis=0, return_inverse=True)
    G = one.ravel()[F]
    E = np.sort(np.concatenate([G[:, [0, 1]], G[:, [1, 2]], G[:, [2, 0]]]), 1)
    pairs, times = np.unique(E, axis=0, return_counts=True)
    open_ = pairs[times == 1]
    if least and len(open_):
        import scipy.sparse as sp
        n = one.max() + 1
        _, group = sp.csgraph.connected_components(sp.coo_matrix((np.ones(len(open_)), open_.T), shape=(n, n)), directed=False)
        at = np.zeros((n, 3))
        at[one.ravel()] = V
        wide = {k: np.linalg.norm(np.ptp(at[open_[group[open_[:, 0]] == k].ravel()], axis=0)) for k in np.unique(group[open_[:, 0]])}
        open_ = open_[[wide[k] >= least for k in group[open_[:, 0]]]]
    return np.isin(one.ravel(), open_)


class Pair:
    """An inner garment and the one worn over it, at rest: which inner points lie well under the outer one. Beside an open front
    the shirt is meant to be seen, so what lies under the outer one's edge does not count."""

    def __init__(self, U, G, V, F, edge: float = 0.03):
        N = dh.vertex_normals(V, F)
        i = cKDTree(U).query(V)[1]
        outer = ((V - U[i]) * N).sum(1) > 0                   # of a coat's two walls the one that looks away from what is worn under it
        self.G, self.T = G, F[outer[F].all(1)]
        used = np.unique(self.T)
        border = V[used][rim(V, self.T, 0.08)[used]]
        near_edge = cKDTree(border).query(V[used])[0] < edge if len(border) else np.zeros(len(used), bool)
        d, i = cKDTree(V[used]).query(U)
        self.under = (d < 0.10) & (((U - V[used][i]) * N[used][i]).sum(1) < 0.002) & ~near_edge[i]

    def through(self, U, V, res: int = 420, deep: float = 0.12) -> Tuple[float, float, np.ndarray]:
        """Looked at from eight sides: where such a point is seen with the outer garment's outside just behind it.
        The worst side's cm2, the depth in metres, and where (points in space)."""
        half, tall = 0.95, float(U[:, 1].mean())
        mid = np.array([U[:, 0].mean(), 0, U[:, 2].mean()])
        cam, worst, far, spots = {"cy": tall, "cz": 0.0}, 0.0, 0.0, []
        for yaw in range(0, 360, 45):
            depth = []
            for X, F, mark in ((U - mid, self.G, self.under), (V - mid, self.T, np.ones(len(V), bool))):
                P = dh.toward(X, cam, yaw)
                n = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])
                z, pid, uv = fp.raster([{"pos": P, "tri": F[n[:, 2] > 0], "uv": np.c_[mark, mark].astype(float)}], (-half, tall - half, 2 * half), res)
                depth.append(np.where((pid >= 0) & (uv[..., 0] > 0.99), z, np.nan))
            d = depth[0] - depth[1]
            m = (d > 0.001) & (d < deep)
            if m.any():
                worst, far = max(worst, float(m.sum()) * (200 * half / res) ** 2), max(far, float(d[m].max()))
                y, x = np.nonzero(m)
                spots.append(np.c_[x, y, np.full(len(x), yaw)])
        return worst, far, np.concatenate(spots) if spots else np.zeros((0, 3), int)


def moving(folder: str, outer: str = "coat", inner: str = "suit", change=None, every: int = 1) -> List[Dict[str, Any]]:
    """In every pose: how much of `inner` is seen coming out through `outer`, and how far out."""
    ticks, all_ = worn(folder)
    for w, flag in ((outer, "--outer"), (inner, "--inner")):
        if not any(w in k for k in all_):
            raise ManifestError("no garment here is called %r; say which one with %s. There are: %s" % (w, flag, ", ".join(sorted(all_))))
    a, b = (next(v for k, v in all_.items() if w in k) for w in (inner, outer))
    pair, said = Pair(a["points"], a["F"], b["points"], b["F"]), []
    for t in ticks[::every]:
        V = b["at"](t)
        area, far, _ = pair.through(a["at"](t), V if change is None else change(t, V))
        said.append({"tick": t, "cm2": round(area, 1), "deepest_mm": round(1e3 * far, 1)})
    return said
