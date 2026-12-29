# SPDX-License-Identifier: MPL-2.0
"""Small things a sculptor and a painter get wrong on a drawn coat, put right on the finished outfit.glb.

A strap in the artwork comes back as a smear of its colour on the cloth and a loose loop of cloth beside the collar; close up the
smear reads as the shirt breaking through. `repair` paints the smear over with the cloth round it, draws the loop in, and lays a
real strap end where the smear was: outfit recipe, on the coat, `straps: {colour: "#1b1b1f", wide: 0.02, long: 0.072}`."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image

from . import drawn_hair as dh
from . import face_portrait as fp
from .gltf_io import ARRAY_BUFFER, COMPONENT_DTYPES, ELEMENT_ARRAY_BUFFER, Gltf, encode_glb


def off_colour(atlas: np.ndarray, cloth: np.ndarray, shown: np.ndarray, high: np.ndarray) -> np.ndarray:
    """Painted spots that are not this cloth, whatever its light: black strap, a piece of skin. Seams and folds are thin lines or
    share the cloth's hue, and stay."""
    from scipy import ndimage
    C = atlas.astype(np.float32)
    top = C.max(-1)
    hue = C / np.maximum(top[..., None], 1)
    want = cloth / max(cloth.max(), 1)
    grey = (top - C.min(-1)) < 30
    skin = (np.abs(hue - want).max(-1) > 0.38) & (top > 110)
    m = shown & high & ((grey & (top < 80)) | skin)
    m = ndimage.binary_opening(m, iterations=2)
    return ndimage.binary_dilation(m, iterations=16) & shown


def paint_over(atlas: np.ndarray, spots: np.ndarray, shown: np.ndarray) -> np.ndarray:
    from scipy import ndimage
    good = shown & ~spots & (atlas.max(-1) > 105)             # filled from plain cloth, not from the ink of a seam next to it
    i = ndimage.distance_transform_edt(~good, return_distances=False, return_indices=True)
    out = atlas.astype(np.float32)[i[0], i[1]]
    soft = np.stack([ndimage.gaussian_filter(out[..., k], 7) for k in range(3)], -1)
    return np.where(spots[..., None], soft, atlas).astype(np.uint8)


def draw_in(P: np.ndarray, T: np.ndarray, at: np.ndarray, reach: float) -> np.ndarray:
    """Cloth within `reach` of `at` pulled taut between what lies round it: a loose loop disappears into the surface."""
    Q, one = np.unique(np.round(P, 5), axis=0, return_inverse=True)
    one = one.ravel()
    F = one[T]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]
    A, deg = dh.neighbours(F, len(Q))
    give = np.clip(1.4 * (1 - np.linalg.norm(Q - at, axis=1) / reach), 0, 1)[:, None]
    S = Q.copy()
    for _ in range(250):
        S += give * ((A @ S) / np.maximum(np.asarray(deg).reshape(-1, 1), 1) - S)
    return P + (S - Q)[one]


def strap_end(P: np.ndarray, N: np.ndarray, begin: np.ndarray, end: np.ndarray, wide: float, thick: float = 0.0028) -> Tuple[np.ndarray, np.ndarray]:
    """A flat strip on the cloth from `begin` to `end`, with a rounded tip and a keeper across it."""
    from scipy.spatial import cKDTree
    tree = cKDTree(P)
    t = np.linspace(0, 1, 15)
    d, near = tree.query(begin + (end - begin) * t[:, None], k=24)
    up = N[near].mean((0, 1))
    up /= np.linalg.norm(up)
    way = end - begin
    way -= up * (way @ up)
    long = np.linalg.norm(way)
    way /= long
    side = np.cross(up, way)
    # it lies flat: one gentle bend, high enough to clear the cloth anywhere under it
    u, w = np.meshgrid(t * long, np.linspace(-wide / 2, wide / 2, 7), indexing="ij")
    flat = begin + u[..., None] * way + w[..., None] * side
    near = tree.query_ball_point(flat.reshape(-1, 3), 0.012)
    h = np.array([max(((P[k] - q) @ up).max() if len(k) else -0.02, -0.02) for k, q in zip(near, flat.reshape(-1, 3))]).reshape(u.shape)
    lift = np.polyval(np.polyfit(t, h.max(1), 2), t)
    lift += max(0.0, float((h.max(1) - lift).max())) * 0.5 + 0.0008

    def strip(ts, half, bottom, top, tip):
        V, F = [], []
        for a, z in ts:
            b = half * (np.sqrt(max(0.0, 1 - max(0.0, (a - (1 - tip)) / tip) ** 2 * 0.8)) if tip else 1.0)
            c = begin + way * (a * long) + up * z
            V += [c - side * b + up * bottom, c - side * (b - 0.0008) + up * top, c + side * (b - 0.0008) + up * top, c + side * b + up * bottom]
        n = len(ts)
        for i in range(n - 1):
            for k in range(4):
                p, q = 4 * i + k, 4 * i + (k + 1) % 4
                F += [[p, q, p + 4], [q, q + 4, p + 4]]
        F += [[0, 2, 1], [0, 3, 2], [4 * n - 4, 4 * n - 3, 4 * n - 2], [4 * n - 4, 4 * n - 2, 4 * n - 1]]
        return np.array(V), np.array(F)
    fine = np.linspace(0, 1, 24)
    height = np.interp(fine, t, lift)
    a = strip(list(zip(fine, height)), wide / 2, -0.003, thick, 0.22)
    ks = np.linspace(0.60, 0.72, 4)
    b = strip([(k, np.interp(k, fine, height)) for k in ks], wide / 2 + 0.002, -0.003, thick + 0.0016, 0)
    V, F = np.r_[a[0], b[0]], np.r_[a[1], b[1] + len(a[0])]
    # outsides out
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    mid = np.where(np.arange(len(F))[:, None] < len(a[1]), 0, 0) + V[F].mean(1)
    core = begin + way * np.clip((mid - begin) @ way, 0.001, long - 0.001)[:, None] + up * (np.interp(np.clip((mid - begin) @ way / long, 0, 1), fine, height))[:, None]
    bad = (n * (mid - core)).sum(1) < 0
    F[bad] = F[bad][:, ::-1]
    return V, F


def repair(path: str, out: str, garment: str = "drawn_coat", cloth=(172, 34, 30), colour=(27, 27, 31), wide: float = 0.020, long: float = 0.072,
           reach: float = 0.17, log=print) -> Dict[str, Any]:
    from scipy import ndimage
    g = Gltf.load(path)
    doc, data = g.doc, bytearray(g.bin)
    mesh = next(m for m in doc["meshes"] if m["name"] == garment)
    pr = mesh["primitives"][0]
    P, N, UV = (g.read_accessor(pr["attributes"][k]).astype(np.float64) for k in ("POSITION", "NORMAL", "TEXCOORD_0"))
    J, W, T = g.read_accessor(pr["attributes"]["JOINTS_0"]), g.read_accessor(pr["attributes"]["WEIGHTS_0"]), g.read_accessor(pr["indices"]).reshape(-1, 3)
    tex = doc["materials"][pr["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    image = doc["images"][doc["textures"][tex]["source"]]
    atlas = np.asarray(Image.open(io.BytesIO(g.buffer_view_bytes(image["bufferView"]))).convert("RGB"))
    R = atlas.shape[0]
    _, pid, X = fp.raster([{"pos": np.c_[UV[:, 0], 1 - UV[:, 1], np.zeros(len(UV))], "tri": T, "uv": np.c_[P, N]}], (0, 0, 1), R)
    shown = pid >= 0
    spots = off_colour(atlas, np.array(cloth, float), shown, (np.abs(X[..., 0]) < reach) & (X[..., 1] > P[:, 1].max() - 0.20))      # round the collar, nowhere else
    lab, n = ndimage.label(spots)
    ends: List[Tuple[np.ndarray, np.ndarray]] = []
    front = {}
    for i in range(1, n + 1):
        q = X[lab == i]
        c = q[:, :3].mean(0)
        if q[:, 5].mean() > 0.35 and c[2] > 0 and len(q) > 800:     # a smear in front, one each side
            s = 1 if c[0] > 0 else -1
            front.setdefault(s, []).append(q)
    for s, qs in front.items():
        q = np.concatenate(qs)[:, :3]
        low, top = q[q[:, 1] < np.percentile(q[:, 1], 12)].mean(0), q[q[:, 1] > np.percentile(q[:, 1], 80)].mean(0)
        way = (low - top) / np.linalg.norm(low - top)
        ends.append((low - way * long, low))
    if len(ends) == 2:                                        # a pair is a pair, however unevenly it was smeared
        m = np.array([-1.0, 1, 1])
        a, b = (e if e[1][0] > 0 else (e[0] * m, e[1] * m) for e in ends)
        a = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        ends = [a, (a[0] * m, a[1] * m)]
    atlas = paint_over(atlas, spots, shown)
    P2 = P.copy()
    for s in (1, -1):                                         # the loops sit beside the collar, just behind the shoulder's top
        P2 = draw_in(P2, T, np.array([s * 0.100, P[:, 1].max() - 0.075, -0.040]), 0.058)
    moved = float(np.linalg.norm(P2 - P, axis=1).max())

    def put(arr: np.ndarray, kind: str, target=None) -> int:
        data.extend(b"\0" * (-len(data) % 4))
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": arr.nbytes, **({"target": target} if target else {})})
        data.extend(arr.tobytes())
        code = next(c for c, t in COMPONENT_DTYPES.items() if np.dtype(t) == arr.dtype)
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": code, "type": kind, "count": len(arr) if kind != "SCALAR" else arr.size,
                                 **({"min": arr.min(0).tolist(), "max": arr.max(0).tolist()} if kind == "VEC3" else {})})
        return len(doc["accessors"]) - 1
    pr["attributes"]["POSITION"] = put(P2.astype(np.float32), "VEC3", ARRAY_BUFFER)
    buf = io.BytesIO()
    Image.fromarray(atlas).save(buf, "PNG")
    data.extend(b"\0" * (-len(data) % 4))
    doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(buf.getvalue())})
    data.extend(buf.getvalue())
    image["bufferView"] = len(doc["bufferViews"]) - 1
    if ends:
        from scipy.spatial import cKDTree
        parts = [strap_end(P2, N, a, b, wide) for a, b in ends]
        V = np.concatenate([p[0] for p in parts])
        F = np.concatenate([p[1] + k for p, k in zip(parts, np.cumsum([0] + [len(p[0]) for p in parts]))])
        V, F = V[F].reshape(-1, 3), np.arange(3 * len(F)).reshape(-1, 3)       # hard edges
        nn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        nn /= np.linalg.norm(nn, axis=1, keepdims=True) + 1e-12
        mids = np.array([(a + b) / 2 for a, b in ends])        # each strap moves as one piece with the cloth under its middle
        whose = cKDTree(P2).query(mids[cKDTree(mids).query(V)[1]])[1]
        small = io.BytesIO()
        Image.fromarray(np.full((8, 8, 3), colour, np.uint8)).save(small, "PNG")
        data.extend(b"\0" * (-len(data) % 4))
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(small.getvalue())})
        data.extend(small.getvalue())
        name = garment + "_straps"
        doc["images"].append({"name": name, "bufferView": len(doc["bufferViews"]) - 1, "mimeType": "image/png"})
        doc["textures"].append({"source": len(doc["images"]) - 1, "sampler": 0})
        doc["materials"].append({"name": name + "_CLOTH", "pbrMetallicRoughness": {"baseColorTexture": {"index": len(doc["textures"]) - 1}, "metallicFactor": 0},
                                 "extras": {"lumina_profile": "cloth"}})
        doc["meshes"].append({"name": name, "primitives": [{"material": len(doc["materials"]) - 1, "indices": put(F.reshape(-1).astype(np.uint32), "SCALAR", ELEMENT_ARRAY_BUFFER), "attributes": {
            "POSITION": put(V.astype(np.float32), "VEC3", ARRAY_BUFFER), "NORMAL": put(np.repeat(nn, 3, 0).astype(np.float32), "VEC3", ARRAY_BUFFER),
            "TEXCOORD_0": put(np.full((len(V), 2), 0.5, np.float32), "VEC2", ARRAY_BUFFER), "JOINTS_0": put(J[whose], "VEC4", ARRAY_BUFFER), "WEIGHTS_0": put(W[whose].astype(np.float32), "VEC4", ARRAY_BUFFER)}}]})
        doc["nodes"].append({"name": name, "mesh": len(doc["meshes"]) - 1, "skin": 0})
        for scene in doc["scenes"]:
            scene["nodes"].append(len(doc["nodes"]) - 1)
    doc.setdefault("extras", {})["lumina_over"] = garment.replace("drawn_", "", 1)
    doc["buffers"][0]["byteLength"] = len(data)
    Path(out).write_bytes(encode_glb(doc, bytes(data)))
    said = {"painted_over_cm2_of_atlas": int(spots.sum()), "straps": len(ends), "loop_moved_mm": round(1e3 * moved, 1)}
    log("[lumina] coat repair: %s" % said)
    return said
