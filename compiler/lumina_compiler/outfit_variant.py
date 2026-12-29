# SPDX-License-Identifier: MPL-2.0
"""A finished outfit in another version: the same cut in other colours, with a few things laid on. For a hero's second self,
where drawing and sculpting everything again would only make it different where it should be the same.

    version: 1
    outfit: ../my_hero/outfit.glb
    drop: [coat_straps]                       # pieces it does not have
    pieces:
      coat:
        was: "#ac221e"                        # what its outside and lining were in the first outfit
        was_lining: "#5a1214"
        colour: "#232328"                     # the outside; folds and stitching stay
        lining: "#7a1719"
        collar: "#8e1a1c"                     # the inside of a stand-up collar
        piping: {colour: "#8e1a1c", wide: 0.005}
        plates: {colour: "#34343b", out: 0.006, reach: [0.055, 0.215], drop: 0.12}     # leather laid over the shoulders
        stray: "#7a1719"                      # flecks of an edging's colour on the sides, under the arms: painted over
      suit: {colour: "#222226"}

    mask:                                     # a stiff mask on the face, cut and painted from one straight drawing of it
      character: work/bare                    # the bundle the outfit was made for
      art: art/face.png
      eyes: [[318, 361], [403, 358]]          # the two irises in the picture: they give scale and place
      outline: [[284, 254], [305, 283], ...]  # pixels, once round
      holes: [[[298, 353], ...]]
      burning: {colour: "#ff1c10", size: 0.0062}   # an eye of its own in every hole: seen from any side, and it glows
      clear: 0.005                            # metres it stands off the face, brows and lashes included

Heights and widths are metres. `reach`: from the neck to the shoulder's end, `drop`: how far down from the shoulder's top.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import numpy as np
import yaml
from PIL import Image

from . import face_portrait as fp
from .gltf_io import COMPONENT_DTYPES, Gltf, encode_glb
from .schemas import ManifestError

TOP = {"version", "outfit", "drop", "pieces", "mask"}
MASK = {"character", "art", "eyes", "outline", "holes", "clear", "thick", "ridge", "colour", "burning"}
PIECE = {"stray", "sleeve_from", "apart", "was", "was_lining", "colour", "lining", "collar", "collar_tall", "piping", "plates", "contrast"}


def _rgb(text: Any, where: str) -> np.ndarray:
    s = str(text).lstrip("#")
    if len(s) != 6 or any(c not in "0123456789abcdefABCDEF" for c in s):
        raise ManifestError("outfit variant: %s: '%s' is not a colour like \"#232328\"" % (where, text))
    return np.array([int(s[i:i + 2], 16) for i in (0, 2, 4)], float)


def load(path: str) -> Dict[str, Any]:
    m = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    odd = set(m) - TOP
    if odd or not m.get("outfit") or not isinstance(m.setdefault("pieces", {}), dict):
        raise ManifestError("outfit variant: needs `outfit` and `pieces`%s" % (", and does not know %s" % ", ".join(sorted(odd)) if odd else ""))
    for name, p in m["pieces"].items():
        odd = set(p) - PIECE
        if odd:
            raise ManifestError("outfit variant: %s: unknown %s (it can take %s)" % (name, ", ".join(sorted(odd)), ", ".join(sorted(PIECE))))
        if ({"lining", "collar", "piping", "plates"} & set(p)) and not {"was", "was_lining"} <= set(p):
            raise ManifestError("outfit variant: %s: say what its two sides were: `was` and `was_lining`" % name)
        for k in ("was", "was_lining", "colour", "lining", "collar", "stray"):
            if k in p:
                p[k] = _rgb(p[k], "%s.%s" % (name, k))
        for k in ("piping", "plates"):
            if k in p:
                p[k] = {**p[k], "colour": _rgb(p[k].get("colour"), "%s.%s" % (name, k))}
    if m.get("mask"):
        k = m["mask"]
        odd = set(k) - MASK
        if odd or not {"character", "art", "eyes", "outline"} <= set(k):
            raise ManifestError("outfit variant: mask: needs character, art, eyes and outline%s" % (", and does not know %s" % ", ".join(sorted(odd)) if odd else ""))
        for f in ("character", "art"):
            k[f] = str((Path(path).parent / k[f]).resolve())
            if not Path(k[f]).exists():
                raise ManifestError("outfit variant: mask.%s: nothing at %s" % (f, k[f]))
    m["outfit"] = str((Path(path).parent / m["outfit"]).resolve())
    if not Path(m["outfit"]).is_file():
        raise ManifestError("outfit variant: no outfit at %s" % m["outfit"])
    return m


def main_colour(rgb: np.ndarray, shown: np.ndarray) -> np.ndarray:
    return np.median(rgb[shown].astype(float), 0)


def retone(rgb: np.ndarray, was: np.ndarray, new: np.ndarray, contrast: float) -> np.ndarray:
    """Another colour with the same folds: how much lighter or darker than its cloth each spot was, it stays. A black cloth
    shows folds less than a red one, so `contrast` can bring them back."""
    grey = np.array([0.299, 0.587, 0.114])
    k = (rgb @ grey + 6.0) / (was @ grey + 6.0)
    return np.clip(new * np.clip(k, 0.25, 2.2)[..., None] ** contrast, 0, 255)


class _Outfit:
    def __init__(self, path: str):
        self.g = Gltf.load(path)
        self.doc, self.data = self.g.doc, bytearray(self.g.bin)

    def _view(self, raw: bytes) -> int:
        self.data.extend(b"\0" * (-len(self.data) % 4))
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": len(self.data), "byteLength": len(raw)})
        self.data.extend(raw)
        return len(self.doc["bufferViews"]) - 1

    def put(self, arr: np.ndarray, kind: str) -> int:
        code = next(c for c, t in COMPONENT_DTYPES.items() if np.dtype(t) == arr.dtype)
        self.doc["accessors"].append({"bufferView": self._view(arr.tobytes()), "componentType": code, "type": kind, "count": arr.size if kind == "SCALAR" else len(arr),
                                      **({"min": arr.min(0).tolist(), "max": arr.max(0).tolist()} if kind == "VEC3" else {})})
        return len(self.doc["accessors"]) - 1

    def png(self, rgb: np.ndarray) -> int:
        buf = io.BytesIO()
        Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(buf, "PNG")
        return self._view(buf.getvalue())

    def meshes(self, piece: str) -> List[Dict[str, Any]]:
        return [m for m in self.doc["meshes"] if m["name"] in ("drawn_" + piece, "drawn_%s_l" % piece, "drawn_%s_r" % piece)]

    def read(self, mesh) -> Tuple[Dict[str, np.ndarray], Dict[str, Any], np.ndarray]:
        pr = mesh["primitives"][0]
        a = {k: self.g.read_accessor(pr["attributes"][k]) for k in ("POSITION", "NORMAL", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0")}
        a["T"] = self.g.read_accessor(pr["indices"]).reshape(-1, 3)
        tex = self.doc["materials"][pr["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        image = self.doc["images"][self.doc["textures"][tex]["source"]]
        return a, image, np.asarray(Image.open(io.BytesIO(self.g.buffer_view_bytes(image["bufferView"]))).convert("RGB"))

    def add(self, name: str, V, N, F, J, W, colour, uv=None, profile: str = "cloth") -> None:
        small = colour if np.ndim(colour) == 3 else np.broadcast_to(np.asarray(colour, float), (8, 8, 3))
        self.doc["images"].append({"name": name, "bufferView": self.png(small), "mimeType": "image/png"})
        self.doc["textures"].append({"source": len(self.doc["images"]) - 1, "sampler": 0})
        self.doc["materials"].append({"name": name + ("_CLOTH" if profile == "cloth" else "_" + profile.upper()), "pbrMetallicRoughness": {"baseColorTexture": {"index": len(self.doc["textures"]) - 1}, "metallicFactor": 0},
                                      "extras": {"lumina_profile": profile}})
        self.doc["meshes"].append({"name": name, "primitives": [{"material": len(self.doc["materials"]) - 1, "indices": self.put(F.reshape(-1).astype(np.uint32), "SCALAR"), "attributes": {
            "POSITION": self.put(V.astype(np.float32), "VEC3"), "NORMAL": self.put(N.astype(np.float32), "VEC3"), "TEXCOORD_0": self.put(np.full((len(V), 2), 0.5, np.float32) if uv is None else uv.astype(np.float32), "VEC2"),
            "JOINTS_0": self.put(J, "VEC4"), "WEIGHTS_0": self.put(W.astype(np.float32), "VEC4")}}]})
        self.doc["nodes"].append({"name": name, "mesh": len(self.doc["meshes"]) - 1, "skin": 0})
        for scene in self.doc["scenes"]:
            scene["nodes"].append(len(self.doc["nodes"]) - 1)

    def drop(self, piece: str) -> bool:
        gone = {i for i, m in enumerate(self.doc["meshes"]) if m["name"] in ("drawn_" + piece, "drawn_%s_l" % piece, "drawn_%s_r" % piece)}
        nodes = {i for i, n in enumerate(self.doc["nodes"]) if n.get("mesh") in gone}
        for i in nodes:                                       # an empty node keeps every other number as it was
            self.doc["nodes"][i].pop("mesh"), self.doc["nodes"][i].pop("skin", None)
        for scene in self.doc["scenes"]:
            scene["nodes"] = [n for n in scene["nodes"] if n not in nodes]
        return bool(gone)


def weld(P: np.ndarray) -> np.ndarray:
    """Points at one place get one number: a texture seam is no edge of the cloth."""
    return np.unique(np.round(P * 1e5).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)


def _per_place(x: np.ndarray, W: np.ndarray) -> np.ndarray:
    return np.bincount(W, x.astype(float), W.max() + 1) > 0.5 * np.bincount(W)


def graph(w: np.ndarray, n: int):
    from scipy.sparse import coo_matrix
    e = np.concatenate([w[:, [0, 1]], w[:, [1, 2]], w[:, [2, 0]]])
    A = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    A.data[:] = 1
    return A, np.maximum(np.asarray(A.sum(1)).ravel(), 1)


def settled(share: np.ndarray, A, deg, area: np.ndarray, least: float = 0.012, times: int = 8) -> np.ndarray:
    """A yes-or-no of the paint made one of the cloth: neighbours agree, and an island smaller than `least` square metres
    belongs to what is round it. -> the evened-out share per place, 0.5 where the two sides meet."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    x = share.astype(float)
    for _ in range(times):
        x = 0.4 * x + 0.6 * (A @ x) / deg
    yes = x > 0.5
    C = A.tocoo()
    for side in (True, False):
        same = (yes[C.row] == side) & (yes[C.col] == side)
        lab = connected_components(coo_matrix((np.ones(same.sum()), (C.row[same], C.col[same])), shape=A.shape), directed=False)[1]
        size = np.bincount(lab, area)
        yes = np.where((yes == side) & (size[lab] < least), not side, yes)
    x = yes.astype(float)
    for _ in range(3):
        x = 0.4 * x + 0.6 * (A @ x) / deg
    return x


def behind(P, N, W, T, A, deg, share, apart: float):
    """The lining `apart` metres below the outside it lies under. Only the lining moves, and evenly."""
    from scipy.spatial import cKDTree
    n = len(share)
    Pw = np.zeros((n, 3))
    Pw[W] = P
    Nw = np.stack([np.bincount(W, N[:, k], n) for k in range(3)], 1)
    for _ in range(6):
        Nw = 0.4 * Nw + 0.6 * (A @ Nw) / deg[:, None]
    Nw /= np.linalg.norm(Nw, axis=1, keepdims=True) + 1e-9
    cover, inner = np.flatnonzero(share < 0.35), share > 0.5
    tree = cKDTree(Pw[cover])
    X = Pw.copy()
    for _ in range(4):
        d, i = tree.query(X, k=6)
        w = 1 / np.maximum(d, 1e-4) ** 2
        w /= w.sum(1, keepdims=True)
        up = (Nw[cover][i] * w[..., None]).sum(1)
        up /= np.linalg.norm(up, axis=1, keepdims=True) + 1e-9
        above = ((X - (Pw[cover][i] * w[..., None]).sum(1)) * up).sum(1)
        need = np.where(inner & (d[:, 0] < 0.02), np.clip(above + apart, 0, 0.02), 0.0)
        for _ in range(3):
            need = np.maximum(need, 0.9 * (A @ need) / deg) * inner
        X = X - need[:, None] * up * np.clip((share - 0.5) * 2, 0, 1)[:, None]
    return X[W], round(1e3 * float(np.linalg.norm(X - Pw, axis=1).max()), 1)


def cut_along(P, N, F, field, whose):
    """Triangles where `field` is above 0, those on the line cut exactly on it: an edge as smooth as the line."""
    up = field[F] > 0
    k = up.sum(1)
    tri = [F[k == 3]]
    P, N, whose = [P], [N], [whose]
    n = len(P[0])
    for count in (1, 2):
        T, u = F[k == count], up[k == count]
        if not len(T):
            continue
        odd = np.argmax(u if count == 1 else ~u, 1)           # the corner that stands alone
        a, b, c = (T[np.arange(len(T)), (odd + i) % 3] for i in range(3))
        new = []
        for q in (b, c):
            t = (field[a] / (field[a] - field[q]))[:, None]
            P.append(P[0][a] * (1 - t) + P[0][q] * t)
            N.append(N[0][a] * (1 - t) + N[0][q] * t)
            whose.append(np.where(t[:, 0] < 0.5, whose[0][a], whose[0][q]))
            new.append(np.arange(n, n + len(T)))
            n += len(T)
        ab, ac = new
        tri += [np.stack([a, ab, ac], 1)] if count == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    return np.concatenate(P), np.concatenate(N), np.concatenate(tri), np.concatenate(whose)


def shoulder_plates(P, N, T, inside: np.ndarray, spec: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """A stiff layer over the shoulders: the coat's own outside there, lifted, with an edge that goes down to the cloth.
    -> points, normals, triangles, and which of the coat's points each one follows."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    near, far = spec.get("reach", [0.055, 0.215])
    down, out = float(spec.get("drop", 0.12)), float(spec.get("out", 0.006))
    W = weld(P)
    n = W.max() + 1
    w = W[T]
    rep = np.zeros(n, int)
    rep[W] = np.arange(len(P))
    A, deg = graph(w, n)
    Pw = np.zeros((n, 3))
    Pw[W] = P
    Nw = np.stack([np.bincount(W, N[:, k], n) for k in range(3)], 1)
    for _ in range(12):                                       # evened out, so the leather lies smoother than the cloth
        Nw = 0.4 * Nw + 0.6 * (A @ Nw) / deg[:, None]
    Nw /= np.linalg.norm(Nw, axis=1, keepdims=True) + 1e-9
    L = Pw.copy()
    for _ in range(10):
        L = 0.5 * L + 0.5 * (A @ L) / deg[:, None]
    L = Pw + Nw * np.maximum(((L - Pw) * Nw).sum(1, keepdims=True), 0.0)             # never under the cloth
    parts = []
    base = 0
    for s in (1, -1):
        x = s * Pw[:, 0]
        outside = ~inside
        mid = outside & (np.abs(x - (near + far) / 2) < 0.02)
        if not mid.any():
            continue
        top = np.percentile(Pw[mid][:, 1], 99)
        u = np.clip((x - near) / (far - near), 0, 1)
        low = top + 0.02 - 0.05 * u - down * (0.80 + 0.35 * np.sin(np.pi * u))         # it falls toward the arm; a rounded lower edge
        field = np.minimum(np.minimum(x - near, far - x), Pw[:, 1] - low)
        F = w[outside[w].all(1) & (field[w] > 0).any(1)]
        if not len(F):
            continue
        lab = connected_components(coo_matrix((np.ones(3 * len(F)), (F.ravel(), np.roll(F, -1, 1).ravel())), shape=(n, n)), directed=False)[1]
        F = F[lab[F[:, 0]] == np.bincount(lab[F[:, 0]]).argmax()]                     # one patch, no crumbs
        V, NN, tri, who = cut_along(np.c_[L, Pw], Nw, F, field, rep)
        used, inv = np.unique(tri, return_inverse=True)
        V, NN, who, tri = V[used], NN[used], who[used], inv.reshape(-1, 3)
        NN /= np.linalg.norm(NN, axis=1, keepdims=True) + 1e-9
        _, same = np.unique(np.round(V[:, :3] * 1e6).astype(np.int64), axis=0, return_inverse=True)      # both triangles beside a cut edge made its points
        one = np.zeros(same.max() + 1, int)
        one[same.reshape(-1)] = np.arange(len(V))
        tri = one[same.reshape(-1)][tri]
        up, cloth = V[:, :3] + NN * out, V[:, 3:]
        e = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
        _, first, count = np.unique(np.sort(e, 1), axis=0, return_index=True, return_counts=True)
        a, b = e[first[count == 1]].T                         # the rim: an edge only one triangle has, taken down to the cloth
        quad = np.stack([up[a], up[b], cloth[b] - NN[b] * 0.002, cloth[a] - NN[a] * 0.002], 1)
        side = np.cross(quad[:, 3] - quad[:, 0], quad[:, 1] - quad[:, 0])
        side /= np.linalg.norm(side, axis=1, keepdims=True) + 1e-12
        k = len(up) + 4 * np.arange(len(a))
        parts.append((np.concatenate([up, quad.reshape(-1, 3)]), np.concatenate([NN, np.repeat(side, 4, 0)]),
                      np.concatenate([tri, np.stack([k, k + 3, k + 1], 1), np.stack([k + 1, k + 3, k + 2], 1)]) + base,
                      np.concatenate([who, who[np.stack([a, b, b, a], 1).reshape(-1)]])))
        base += len(parts[-1][0])
    if not parts:
        raise ManifestError("outfit variant: plates: nothing of the coat lies within `reach` and `drop`")
    return tuple(np.concatenate(q) for q in zip(*parts))


def add_mask(o: "_Outfit", k: Dict[str, Any]) -> int:
    """A mask that lies on this very face: the drawing gives its outline, its holes and its paint, the face its curve."""
    from scipy import ndimage
    from . import drawn_garment as dg
    body = dg.Body(k["character"])
    head = [q for q in body.layers if any(w in q["mat"] for w in ("Face", "Eye"))]
    iris = np.concatenate([q["pos"] for q in body.layers if "EyeIris" in q["mat"]])
    mid = lambda own: (own.min(0) + own.max(0)) / 2
    right, left = mid(iris[iris[:, 0] < 0]), mid(iris[iris[:, 0] > 0])      # his right eye is on the picture's left
    a, b = (np.array(e, float) for e in k["eyes"])
    scale = (left[0] - right[0]) / np.linalg.norm(b - a)                     # metres to a pixel
    tilt = np.arctan2(b[1] - a[1], b[0] - a[0])
    c, s_ = np.cos(-tilt), np.sin(-tilt)

    def to_face(p):
        d = np.atleast_2d(np.asarray(p, float)) - a
        return np.c_[right[0] + scale * (c * d[:, 0] - s_ * d[:, 1]), right[1] - scale * (s_ * d[:, 0] + c * d[:, 1])]

    # how far forward the face comes, brows and lashes with it, and straight across the hollows of the eyes
    res, wide = 900, 0.30
    box = (-wide / 2, float(right[1]) - wide / 2, wide)
    z, pid, _ = fp.raster([{"pos": q["pos"], "tri": q["tri"], "uv": np.zeros((len(q["pos"]), 2))} for q in head], box, res)
    seen = pid >= 0
    fill = ndimage.distance_transform_edt(~seen, return_distances=False, return_indices=True)
    z = z[fill[0], fill[1]]
    z = ndimage.gaussian_filter(ndimage.grey_closing(z, 61), 5)
    at = lambda xy: ((xy[:, 0] - box[0]) / wide * res - 0.5, (box[1] + wide - xy[:, 1]) / wide * res - 0.5)
    look = lambda img, xy: ndimage.map_coordinates(img, [at(xy)[1], at(xy)[0]], order=1, mode="nearest")

    # inside is above 0, in metres from the cut
    big = 3

    def region(points):
        im = Image.new("L", (res * big, res * big))
        from PIL import ImageDraw
        x, y = at(to_face(points))
        ImageDraw.Draw(im).polygon([((u + 0.5) * big, (v + 0.5) * big) for u, v in zip(x, y)], fill=255)
        return np.asarray(im)[big // 2::big, big // 2::big] > 127
    own = region(k["outline"])
    for h in k.get("holes") or []:
        own &= ~region(h)
    edge = (ndimage.distance_transform_edt(own) - ndimage.distance_transform_edt(~own)) * wide / res
    step = 0.0011
    P = to_face(k["outline"])
    xs, ys = np.arange(P[:, 0].min() - 3 * step, P[:, 0].max() + 3 * step, step), np.arange(P[:, 1].min() - 3 * step, P[:, 1].max() + 3 * step, step)
    gx, gy = np.meshgrid(xs, ys)
    xy = np.c_[gx.ravel(), gy.ravel()]
    i, j = np.meshgrid(np.arange(len(ys) - 1), np.arange(len(xs) - 1), indexing="ij")
    q = (i * len(xs) + j).ravel()
    F = np.concatenate([np.c_[q, q + 1, q + len(xs)], np.c_[q + 1, q + len(xs) + 1, q + len(xs)]])
    field = look(edge, xy)
    off, thick, ridge = float(k.get("clear", 0.005)), float(k.get("thick", 0.003)), float(k.get("ridge", 0.003))
    rise = ridge * np.clip(field / 0.012, 0, 1) ** 0.7                       # it swells a little from its edges, like moulded leather
    V = np.c_[xy, look(z, xy) + off + rise]
    V, _, T, _ = cut_along(V, np.tile([0.0, 0, 1], (len(V), 1)), F, field, np.zeros(len(V), int))
    used, inv = np.unique(T, return_inverse=True)
    V, T = V[used], inv.reshape(-1, 3)
    _, same = np.unique(np.round(V * 1e6).astype(np.int64), axis=0, return_inverse=True)
    one = np.zeros(same.max() + 1, int)
    one[same.reshape(-1)] = np.arange(len(V))
    T = one[same.reshape(-1)][T]
    n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    N = np.stack([np.bincount(T.ravel(), np.repeat(n[:, d], 3), len(V)) for d in range(3)], 1)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
    e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    _, first, count = np.unique(np.sort(e, 1), axis=0, return_index=True, return_counts=True)
    p, r = e[first[count == 1]].T
    back = V - [0, 0, thick + off]
    quad = np.stack([V[p], V[r], back[r], back[p]], 1)
    side = np.cross(quad[:, 3] - quad[:, 0], quad[:, 1] - quad[:, 0])
    side /= np.linalg.norm(side, axis=1, keepdims=True) + 1e-12
    m0 = len(V) + 4 * np.arange(len(p))
    # paint: the drawing itself, its outermost pixels carried on so that no skin gets on the rim
    pic = np.asarray(Image.open(k["art"]).convert("RGB"))
    im = Image.new("L", pic.shape[1::-1])
    from PIL import ImageDraw
    ImageDraw.Draw(im).polygon([tuple(x) for x in k["outline"]], fill=255)
    for h in k.get("holes") or []:
        ImageDraw.Draw(im).polygon([tuple(x) for x in h], fill=0)
    good = ndimage.binary_erosion(np.asarray(im) > 127, iterations=2)
    good &= pic.max(2) < 150                                  # mask, not a sliver of cheek
    near = ndimage.distance_transform_edt(~good, return_distances=False, return_indices=True)
    pic = pic[near[0], near[1]]
    low, high = np.floor(np.min(k["outline"], 0)).astype(int) - 4, np.ceil(np.max(k["outline"], 0)).astype(int) + 4
    crop = Image.fromarray(pic[low[1]:high[1], low[0]:high[0]]).resize((1024, 1024), Image.LANCZOS)
    d = np.c_[V[:, 0] - right[0], right[1] - V[:, 1]] / scale
    px = np.c_[c * d[:, 0] + s_ * d[:, 1], -s_ * d[:, 0] + c * d[:, 1]] + a
    uv = (px - low + 0.5) / (high - low)
    skin = o.doc["skins"][0]
    names = [o.doc["nodes"][n].get("name") for n in skin["joints"]]
    bone = names.index("head")
    whole = len(V) + 4 * len(p)
    like = o.g.read_accessor(next(m for m in o.doc["meshes"])["primitives"][0]["attributes"]["JOINTS_0"]).dtype
    J, W = np.zeros((whole, 4), like), np.zeros((whole, 4), np.float32)
    J[:, 0], W[:, 0] = bone, 1.0
    o.add("drawn_mask", np.concatenate([V, quad.reshape(-1, 3)]), np.concatenate([N, np.repeat(side, 4, 0)]),
          np.concatenate([T, np.stack([m0, m0 + 3, m0 + 1], 1), np.stack([m0 + 1, m0 + 3, m0 + 2], 1)]), J, W, np.asarray(crop).astype(float),
          uv=np.concatenate([uv, uv[np.stack([p, r, r, p], 1).reshape(-1)]]))
    if k.get("burning"):
        _burning_eyes(o, k, to_face, region, look, z, wide / res, off, J[:1], W[:1], (right, left))
    return len(T)


def _burning_eyes(o, k, to_face, region, look, z, pixel: float, off: float, J, W, irises) -> None:
    """Behind each hole a dark plate, and on it an eye that gives its own light. A real eye lies deeper than the mask, so from
    the side the mask's edge hides the iris and leaves only a corner of white: this one sits in the opening itself."""
    from scipy import ndimage
    size, colour = float(k["burning"].get("size", 0.0062)), _rgb(k["burning"].get("colour", "#ff1c10"), "mask.burning")
    step = 0.0006
    for n, hole in enumerate(k.get("holes") or []):
        own = region(hole)
        edge = (ndimage.distance_transform_edt(own) - ndimage.distance_transform_edt(~own)) * pixel
        P = to_face(hole)
        eye = min(irises, key=lambda e: np.linalg.norm(e[:2] - P.mean(0)))[:2]
        eye = np.array([eye[0], float(np.clip(eye[1], P[:, 1].min() + 0.35 * np.ptp(P[:, 1]), P[:, 1].max() - 0.35 * np.ptp(P[:, 1])))])
        gx, gy = np.meshgrid(np.arange(P[:, 0].min() - 0.004, P[:, 0].max() + 0.004, step), np.arange(P[:, 1].min() - 0.004, P[:, 1].max() + 0.004, step))
        xy = np.c_[gx.ravel(), gy.ravel()]
        i, j = np.meshgrid(np.arange(gx.shape[0] - 1), np.arange(gx.shape[1] - 1), indexing="ij")
        q = (i * gx.shape[1] + j).ravel()
        F = np.concatenate([np.c_[q, q + 1, q + gx.shape[1]], np.c_[q + 1, q + gx.shape[1] + 1, q + gx.shape[1]]])
        deep = look(z, xy) + off
        inside = look(edge, xy)
        far = np.hypot((xy[:, 0] - eye[0]) / 1.25, xy[:, 1] - eye[1])         # a little wider than high
        for name, field, up, paint, profile in (("mask_socket", inside + 0.0028, -0.0016, np.full(3, 9.0), "cloth"),
                                                ("mask_glow", np.minimum(inside + 0.0004, size - far), -0.0006, None, "emissive")):
            V, _, T, _ = cut_along(np.c_[xy, deep + up], np.tile([0.0, 0, 1], (len(xy), 1)), F, field, np.zeros(len(xy), int))
            used, inv = np.unique(T, return_inverse=True)
            V, T = V[used], inv.reshape(-1, 3)
            if paint is None:                                 # hottest in the middle
                g = np.hypot(*np.meshgrid(np.linspace(-1, 1, 128), np.linspace(-1, 1, 128)))[..., None]
                heart = np.array([255.0, 214, 170])
                paint = np.where(g < 0.30, heart + (colour - heart) * (g / 0.30) ** 1.5, colour * (1.0 - 0.62 * np.clip((g - 0.30) / 0.7, 0, 1) ** 1.6))
            uv = np.c_[(V[:, 0] - eye[0]) / (2.5 * size) + 0.5, (V[:, 1] - eye[1]) / (2 * size) + 0.5]
            o.add("drawn_%s%s" % (name, n or ""), V, np.tile([0.0, 0, 1], (len(V), 1)), T, np.repeat(J, len(V), 0), np.repeat(W, len(V), 0), paint, uv=uv, profile=profile)


def make(recipe: str, out: str, log: Callable[[str], None] = print) -> Dict[str, Any]:
    from scipy.spatial import cKDTree
    m = load(recipe)
    o = _Outfit(m["outfit"])
    said: Dict[str, Any] = {}
    for name in m.get("drop") or []:
        if not o.drop(name):
            raise ManifestError("outfit variant: drop: there is no '%s'" % name)
    for name, p in m["pieces"].items():
        found = o.meshes(name)
        if not found:
            raise ManifestError("outfit variant: there is no '%s' (there are: %s)" % (name, ", ".join(x["name"][6:] for x in o.doc["meshes"])))
        for mesh in found:
            a, image, atlas = o.read(mesh)
            P, N, UV, T = a["POSITION"].astype(float), a["NORMAL"].astype(float), a["TEXCOORD_0"].astype(float), a["T"]
            R = atlas.shape[0]
            _, pid, X = fp.raster([{"pos": np.c_[UV[:, 0], 1 - UV[:, 1], np.zeros(len(UV))], "tri": T, "uv": np.c_[P, N]}], (0, 0, 1), R)
            shown = pid >= 0
            old = atlas.astype(float)
            lined = np.zeros(shown.shape, bool)
            two = "lining" in p or "collar" in p or "piping" in p or "plates" in p
            if two:                                           # paint knows best: the lining was given a colour of its own
                spots = _lining(old, shown, p["was"], p["was_lining"])
                W = weld(P)
                n = W.max() + 1
                A, deg = graph(W[T], n)
                big = np.bincount(W[T].ravel(), np.repeat(np.linalg.norm(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]), axis=1) / 6, 3), n)
                votes, pts = np.zeros(n), np.zeros(n)         # every painted spot votes for the corners of its triangle
                flat = np.c_[UV[:, 0], 1 - UV[:, 1], np.zeros(len(UV))][T].reshape(-1, 3)
                which = fp.raster([{"pos": flat, "tri": np.arange(len(flat)).reshape(-1, 3), "uv": np.repeat(np.arange(len(T)), 3)[:, None].astype(float)}], (0, 0, 1), R)[2][..., 0]
                tri = T[np.round(which[shown]).astype(int)]
                for c in range(3):
                    votes += np.bincount(W[tri[:, c]], spots[shown], n)
                    pts += np.bincount(W[tri[:, c]], minlength=n)
                share = settled(votes / np.maximum(pts, 1), A, deg, big)
                field = fp.raster([{"pos": np.c_[UV[:, 0], 1 - UV[:, 1], np.zeros(len(UV))], "tri": T, "uv": share[W][:, None]}], (0, 0, 1), R)[2][..., 0]
                lined = shown & (field > 0.5)
            contrast = float(p.get("contrast", 1.0))
            new = old.copy()
            if "stray" in p:
                from scipy import ndimage
                tint = p["stray"] / p["stray"].sum()
                warm = (np.abs(old / (old.sum(-1, keepdims=True) + 1e-6) - tint).max(-1) < 0.16) & (old.max(-1) - old.min(-1) > 28)
                side = shown & (np.abs(X[..., 0]) > 0.10) & (X[..., 1] > 0.98) & (X[..., 0] * X[..., 3] > 0) & (X[..., 1] < P[:, 1].max() - 0.16)
                spots_ = ndimage.binary_dilation(warm & side, iterations=5) & side
                fine = ndimage.distance_transform_edt(spots_ | ~shown, return_distances=False, return_indices=True)
                new[spots_] = old[fine[0], fine[1]][spots_]
                old = new.copy()
            if "colour" in p:
                new = retone(old, main_colour(old, shown & ~lined), p["colour"], contrast)
                if two:
                    new[spots & ~lined] = p["colour"] * 0.72
            if "lining" in p:
                new[lined] = retone(old, main_colour(old, shown & lined), p["lining"], 1.0)[lined]
                new[lined & ~spots] = p["lining"]
            if two:
                point_in = share[W] > 0.5
                top = P[:, 1].max()
            if "collar" in p:                                 # above the shoulders, whatever looks at the neck
                q = X[..., :3]
                neck = np.array([0.0, 0.0, np.median(P[P[:, 1] > top - 0.05][:, 2])])
                to_neck = ((neck - q)[..., [0, 2]] * X[..., 3:][..., [0, 2]]).sum(-1)
                inner = shown & (q[..., 1] > top - float(p.get("collar_tall", 0.105))) & (to_neck > 0.0)
                new[inner] = retone(old, main_colour(old, shown & ~lined), p["collar"], 0.8)[inner]
                point_in = point_in | ((P[:, 1] > top - 0.105) & (((neck - P)[:, [0, 2]] * N[:, [0, 2]]).sum(1) > 0))
            if "piping" in p:                                 # where outside meets lining: the open edges and the hem
                e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
                e = e[(np.abs(P[e][..., 0]) < float(p.get("sleeve_from", 0.19))).all(1)]                         # a sleeve's end is tucked in or turned up: no edging there
                x, y = share[W][e[:, 0]], share[W][e[:, 1]]
                turn = (x > 0.5) != (y > 0.5)
                t = ((x - 0.5) / (x - y + 1e-12))[turn][:, None]
                line = P[e[turn, 0]] * (1 - t) + P[e[turn, 1]] * t
                d = np.full(shown.shape, 9.0)
                see = shown & ~lined
                d[see] = cKDTree(line).query(X[see][:, :3], distance_upper_bound=0.03)[0]
                new[d < float(p["piping"].get("wide", 0.005))] = p["piping"]["colour"]
            # the gaps between the islands take the nearest paint, or the other side's colour bleeds in where the picture is shrunk
            from scipy import ndimage
            near = ndimage.distance_transform_edt(~shown, return_distances=False, return_indices=True)
            new = new[near[0], near[1]]
            image["bufferView"] = o.png(new)
            if two:                                           # walls of one colour hide that they touch; in two colours the lining shows through
                P, moved = behind(P, N, W, T, A, deg, share, float(p.get("apart", 0.004)))
                J, wt = a["JOINTS_0"].copy(), a["WEIGHTS_0"].copy()
                out_pts = np.flatnonzero(share[W] < 0.35)
                d, near = cKDTree(P[out_pts]).query(P)
                follow = (share[W] > 0.65) & (d < 0.02)       # and what lies on the cloth moves with it
                J[follow], wt[follow] = J[out_pts[near[follow]]], wt[out_pts[near[follow]]]
                a["JOINTS_0"], a["WEIGHTS_0"] = J, wt
                at = mesh["primitives"][0]["attributes"]
                at["POSITION"], at["JOINTS_0"], at["WEIGHTS_0"] = o.put(P.astype(np.float32), "VEC3"), o.put(J, "VEC4"), o.put(wt.astype(np.float32), "VEC4")
                said["lining_moved_mm"] = moved
            if "plates" in p:
                V, NN, F, whose = shoulder_plates(P, N, T, _per_place(point_in, W), p["plates"])
                o.add("drawn_%s_plates" % name, V, NN, F, a["JOINTS_0"][whose], a["WEIGHTS_0"][whose], p["plates"]["colour"])
                said["plates"] = len(F)
            said[mesh["name"]] = {"lining_share": round(float(lined[shown].mean()), 3)} if two else {}
    if m.get("mask"):
        said["mask"] = add_mask(o, m["mask"])
    o.doc["buffers"][0]["byteLength"] = len(o.data)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(encode_glb(o.doc, bytes(o.data)))
    log("[lumina] outfit variant: %s" % said)
    return said


def _lining(rgb: np.ndarray, shown: np.ndarray, outside: np.ndarray, lining: np.ndarray) -> np.ndarray:
    """Which spots are lining, by the two colours the cloth had. The outside is shaded by many folds, the lining hardly at all,
    so a dark fold of the outside is told from the lining by its tint."""
    c = rgb[shown]

    def off(ref, low, high):
        k = np.clip((c @ ref) / (ref @ ref), low, high)
        return np.linalg.norm(c - k[:, None] * ref, axis=1)
    out = np.zeros(shown.shape, bool)
    out[shown] = off(lining, 0.80, 1.18) < off(outside, 0.25, 1.8)
    return out
