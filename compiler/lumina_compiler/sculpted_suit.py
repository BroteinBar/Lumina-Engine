# SPDX-License-Identifier: MPL-2.0
"""A whole suit of armour out of a character's own drawings: `lumina-compile draw-suit suit.yaml --out DIR`.

Plates drawn one by one on a dummy lose what makes a suit: how wide the shoulders stand against the waist, how much air is between a shoulder guard and the
chest. Sculpted whole, from the drawing, all of that is there from the start. What is left to do is take it apart again: which plate is which, what bone
each one rides on, and where the character's skeleton stands inside it.

    version: 1
    character: broad                        # the compiled bundle of the body that wears it
    height: 1.97                            # metres, soles to the top of the hair
    art: {front: art/front.png, side: art/side.png, back: art/back.png}
    words: a massive knight in worn grey steel plate armour ...
    sculpt: 5                               # which try to use; left out: the one whose outlines are nearest to the drawings
    plates:                                 # in the order they lie: what comes first covers what comes later
    - {name: pauldrons, words: the big shoulder guards ..., flat: pure red, on: UpperArm}

1 sculpt (TripoSG), made one closed skin, one half and its mirror image  2 the drawings brought into the sculpt's frame  3 a map of the plates in flat
colours, drawn from the drawings themselves  4 the sculpt pulled onto the outlines and plate edges of all three drawings  5 the drawings laid on it as its
paint  6 joints read from the drawing, the body bent the way the moves bend it  7 the suit cut along the map, each plate on its bone, cloth between

The order matters. The drawing is right and the sculpt is only near it: paint stretched to fit the sculpt warps every seam, so the sculpt is what gives way.

Every picture stays in DIR; run again to resume, delete a file to have it made again."""
from __future__ import annotations

import io
import json
import shlex
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import drawn_creature as dc
from . import drawn_garment as dg
from . import drawn_hair as dh
from .schemas import ManifestError, load_yaml

SIDES = {"front": 0, "left": 90, "back": 180, "right": -90}
SEEN = {"front": "seen straight from the front", "back": "seen straight from behind", "left": "seen exactly from the side", "right": "seen exactly from the side"}


def outline_of(picture: Path) -> np.ndarray:
    return np.asarray(dc.cut_out(Image.open(picture), 768))[..., 3] > 127


def boxed(m: np.ndarray, wide: float = 0.8, tall: int = 400) -> np.ndarray:
    """An outline brought to one height, its middle in the middle: widths stay comparable."""
    y, x = np.nonzero(m)
    h, c = y.max() - y.min() + 1, int(round((x.min() + x.max()) / 2))
    w = int(h * wide / 2)
    m = np.pad(m, ((0, 0), (w, w)))[y.min():y.max() + 1, c:c + 2 * w]
    return np.asarray(Image.fromarray(m).resize((int(tall * wide), tall))).astype(bool)


def alike(V: np.ndarray, F: np.ndarray, art: Dict[str, Path]) -> float:
    got = []
    for side, yaws in (("front", (0,)), ("back", (180,)), ("side", (90, -90))):
        if side in art:
            want = boxed(outline_of(art[side]))
            got.append(max((a & want).sum() / max((a | want).sum(), 1) for a in (boxed(dc.silhouette(V, F, y, 512)) for y in yaws)))
    return float(np.mean(got))


def sculpt(m: Dict[str, Any], out: Path, cfg: Dict[str, Any], log) -> Tuple[np.ndarray, np.ndarray, int]:
    seeds = int(m.get("seeds", 8))
    figure = out / "figure.png"
    if not figure.is_file():
        dc.cut_out(Image.open(m["art"]["front"])).save(figure)
    tries = [out / ("sculpt_%d.npz" % s) for s in ([m["sculpt"]] if m.get("sculpt") else range(1, seeds + 1))]
    todo = [t for t in tries if not t.is_file()]
    if todo:
        if not all(cfg.get(k) for k in ("python", "model_root", "weights")):
            raise ManifestError("draw-suit: the generators file needs `mesh:` with python, model_root and weights")
        (out / "sculpt_job.json").write_text(json.dumps({"model_root": cfg["model_root"], "weights": cfg["weights"], "faces": 300000,
                                                         "items": [{"image": "figure.png", "seed": int(t.stem.split("_")[1]), "out": t.name} for t in todo]}))
        worker = Path(__file__).parent / "forge/workers/triposg_worker.py"
        log("[lumina] suit: sculpting %d tries" % len(todo))
        dc.far_run(cfg, [figure, out / "sculpt_job.json", worker], "%s triposg_worker.py sculpt_job.json" % shlex.quote(cfg["python"]), todo, "the sculptor")
    best = None
    for t in tries:
        z = np.load(t)
        V, F = dc.outer_skin(z["v"].astype(float), z["f"].astype(int), 0)
        s = alike(V, F, m["art"])
        log("[lumina] suit: try %s covers %.0f%% of the drawn outlines" % (t.stem.split("_")[1], 100 * s))
        if best is None or s > best[0]:
            best = (s, V, F, int(t.stem.split("_")[1]))
    return best[1], best[2], best[3]


def sealed(V: np.ndarray, F: np.ndarray, fine: int = 420) -> Tuple[np.ndarray, np.ndarray]:
    """One closed skin round the sculpt. What comes from a sculptor has slits with an inner shell behind them, and each would be a dark patch on a plate: the
    space round the figure is filled from outside, and the new skin goes where that stops (a grid of `fine` steps over its height)."""
    from scipy import ndimage
    h = np.ptp(V[:, 1]) / fine
    lo = V.min(0) - 5 * h
    shape = tuple(np.ceil((V.max(0) - lo) / h).astype(int) + 6)
    solid = np.zeros(shape, bool)
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.ceil(np.maximum(np.linalg.norm(B - A, axis=1), np.linalg.norm(C - A, axis=1)) / (0.5 * h)).astype(int) + 1
    for k in np.unique(n):
        t = n == k
        for i in range(k + 1):
            for j in range(k + 1 - i):
                q = np.round((A[t] + (B[t] - A[t]) * i / k + (C[t] - A[t]) * j / k - lo) / h).astype(int)
                solid[q[:, 0], q[:, 1], q[:, 2]] = True
    ball = ndimage.generate_binary_structure(3, 1)
    lab, _ = ndimage.label(~ndimage.binary_dilation(solid, ball))
    solid = ndimage.binary_erosion(lab != lab[0, 0, 0], ball)
    g = ndimage.gaussian_filter(solid.astype(np.float32), 1.6) - 0.5
    # a point in every cell the skin passes through, in the middle of its crossings, and a square across every step from in to out
    total, count = np.zeros(tuple(x - 1 for x in shape) + (3,), np.float32), np.zeros(tuple(x - 1 for x in shape), np.uint8)
    corner = lambda c: g[tuple(slice(c[a], shape[a] - 1 + c[a]) for a in range(3))]
    for ax in range(3):
        for u in (0, 1):
            for w in (0, 1):
                c = [0, 0, 0]
                c[(ax + 1) % 3], c[(ax + 2) % 3] = u, w
                a = corner(c)
                c[ax] = 1
                b = corner(c)
                x = (a > 0) != (b > 0)
                at = np.tile(np.array(c, np.float32), (int(x.sum()), 1))
                at[:, ax] = a[x] / (a[x] - b[x])
                total[x] += at
                count[x] += 1
    cells = np.nonzero(count)
    number = np.full(count.shape, -1, np.int64)
    number[cells] = np.arange(len(cells[0]))
    P = (np.stack(cells, 1) + total[cells] / count[cells][:, None]) * h + lo
    T = []
    for ax in range(3):
        one, two = (ax + 1) % 3, (ax + 2) % 3
        a = np.take(g, range(shape[ax] - 1), ax) > 0
        b = np.take(g, range(1, shape[ax]), ax) > 0
        i = np.stack(np.nonzero(a != b), 1)
        i = i[(i[:, one] > 0) & (i[:, two] > 0) & (i[:, one] < shape[one] - 1) & (i[:, two] < shape[two] - 1)]
        out = a[tuple(i.T)]
        q = []
        for u, w in ((1, 1), (0, 1), (0, 0), (1, 0)):
            c = i.copy()
            c[:, one] -= u
            c[:, two] -= w
            q.append(number[tuple(c.T)])
        q = np.stack(q, 1)
        q[~out] = q[~out][:, ::-1]
        T += [q[:, [0, 1, 2]], q[:, [0, 2, 3]]]
    P, T = without_crumbs(P, np.concatenate(T), 0.05)
    A, deg = dh.neighbours(T, len(P))
    for _ in range(25):                                       # the grid's own steps out again, in and out by turns so nothing shrinks
        for k in (0.5, -0.52):
            P = P + k * (np.asarray(A @ P) / deg.reshape(-1, 1) - P)
    return P, T


def halved(V: np.ndarray, F: np.ndarray, keep: int) -> Tuple[np.ndarray, np.ndarray]:
    """One half and its mirror image, sewn together down the middle. A suit is made in pairs; a sculptor's two arms never match."""
    middle = np.median([(V[s, 0].max() + V[s, 0].min()) / 2 for s in (np.abs(V[:, 1] - y) < 0.02 for y in np.linspace(np.percentile(V[:, 1], 5), np.percentile(V[:, 1], 95), 24)) if s.sum() > 20])
    V = (V - [middle, 0, 0]) * [keep, 1, 1]
    F = F if keep > 0 else F[:, ::-1]
    d = V[:, 0]
    inside, points, faces, cut = d >= 0, list(V), [], {}

    def between(a, b):
        k = (min(a, b), max(a, b))
        if k not in cut:
            t = d[a] / (d[a] - d[b])
            p = V[a] + (V[b] - V[a]) * t
            cut[k] = len(points)
            points.append(np.array([0.0, p[1], p[2]]))
        return cut[k]
    n = inside[F].sum(1)
    faces += [tuple(t) for t in F[n == 3]]
    for t in F[(n == 1) | (n == 2)]:
        ring = []
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            if inside[a]:
                ring.append(a)
            if inside[a] != inside[b]:
                ring.append(between(a, b))
        faces += [(ring[0], ring[k], ring[k + 1]) for k in range(1, len(ring) - 1)]
    P, T = np.array(points), np.array(faces)
    used, T = np.unique(T, return_inverse=True)
    P, T = P[used], T.reshape(-1, 3)
    seam = np.abs(P[:, 0]) < 1e-9
    other = np.where(seam, np.arange(len(P)), len(P) + np.cumsum(~seam) - 1)
    Q = np.r_[P, (P * [-1, 1, 1])[~seam]]
    T = np.r_[T, other[T][:, ::-1]]
    a = np.linalg.norm(np.cross(Q[T[:, 1]] - Q[T[:, 0]], Q[T[:, 2]] - Q[T[:, 0]]), axis=1)
    return Q, T[a > 1e-12]


def thinned(V: np.ndarray, F: np.ndarray, faces: int, out: Path, cfg: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    np.savez(out / "thin_job.npz", v=V, f=F, faces=faces)
    (out / "thin.py").write_text("import numpy as np, fast_simplification as fs\nz = np.load('thin_job.npz')\nv, f = fs.simplify(z['v'].astype('f4'), z['f'].astype('i4'), target_count=min(int(z['faces']), len(z['f']) - 1))\nnp.savez('thin_out.npz', v=v, f=f)\n")
    dc.far_run(cfg, [out / "thin_job.npz", out / "thin.py"], "%s thin.py" % shlex.quote(cfg["python"]), [out / "thin_out.npz"], "thinning the mesh")
    z = np.load(out / "thin_out.npz")
    return z["v"].astype(float), z["f"].astype(int)


def edit(comfy, first: bytes, second: Optional[bytes], words: str, never: str, seed: int, name: str) -> bytes:
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    wf = workflow({"comfy": DEFAULTS["comfy"]}, comfy.upload_image(first, "lumina_%s_1.png" % name), seed, words, never)
    if second:
        wf["9"] = {"class_type": "LoadImage", "inputs": {"image": comfy.upload_image(second, "lumina_%s_2.png" % name)}}
        wf["4"]["inputs"]["images.image_2"] = ["9", 0]
    return comfy.run(wf)[0]


def png(img: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, "PNG")
    return buf.getvalue()


# flat colours a model names and keeps apart, and an eye too
FLAT = {"pure red": (255, 0, 0), "pure blue": (0, 0, 255), "bright yellow": (255, 255, 0), "bright cyan": (0, 255, 255), "hot magenta": (255, 0, 255), "bright orange": (255, 128, 0),
        "dark teal": (0, 110, 110), "bright lime green": (110, 255, 0), "dark brown": (100, 50, 20), "violet": (128, 0, 255), "pale pink": (255, 180, 200), "black": (0, 0, 0), "dark navy blue": (0, 0, 110)}


def near_side(m: Dict[str, Any], out: Path, comfy_url: str, log) -> Path:
    """The side drawing with one leg. The far one looks out from behind it, and nothing measured on the pair fits either."""
    f = out / "side_near.png"
    if not f.is_file():
        from .forge.comfy import Comfy
        from .forge.config import DEFAULTS
        comfy = Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
        f.write_bytes(edit(comfy, png(np.asarray(Image.open(m["art"]["side"]).convert("RGB"))), None,
                           "The armoured man stands in exact profile with both legs exactly side by side, so the near leg completely covers the far leg: only one steel knee guard, one steel shin guard and one "
                           "steel boot are visible. The near leg keeps its %s, unchanged. Everything else stays exactly the same." % m.get("leg_words", "armour in its own colours and materials, straps and rivets"),
                           "bare leg, cloth leg, missing armour, changed pose", 1, "suit_near"))
        log("[lumina] suit: took the far leg out of the side drawing")
    return f


def plain_page(img: np.ndarray, near: int = 24) -> np.ndarray:
    """The page behind a figure in one tone: a redrawn one can be grainy, and grain counts as figure further on."""
    from scipy import ndimage
    page = np.median(np.concatenate([img[:12].reshape(-1, 3), img[:, :8].reshape(-1, 3), img[:, -8:].reshape(-1, 3)]), 0)
    lab, _ = ndimage.label(np.abs(img.astype(int) - page).max(-1) < near)
    edge = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    return np.where(np.isin(lab, edge[edge > 0])[..., None], page, img).astype(np.uint8)


def evened(m: Dict[str, Any], out: Path, comfy_url: str, log) -> Dict[str, Path]:
    """The drawings with the same on both sides (`even` of the recipe). Half a suit is built and mirrored: a mantle over one shoulder would be sewn into the plates of both.
    What is taken off here is worn over the suit, as a piece of `draw-outfit`."""
    art = dict(m["art"])
    comfy = None
    for side, words in (m.get("even") or {}).items():
        f = out / ("even_%s.png" % side)
        if not f.is_file():
            from .forge.comfy import Comfy
            from .forge.config import DEFAULTS
            comfy = comfy or Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
            f.write_bytes(edit(comfy, png(np.asarray(Image.open(art[side]).convert("RGB"))), None, words + " The pose, the size and the place of the figure and everything else stay exactly the same.",
                               "changed pose, moved figure, cropped", 1, "suit_even_" + side))
            Image.fromarray(plain_page(np.asarray(Image.open(f).convert("RGB")))).save(f)
            log("[lumina] suit: %s drawing evened out: look at %s" % (side, f))
        art[side] = f
    return art


def faces_right(on: np.ndarray) -> bool:
    """Which way a figure in profile looks, by its feet: there is more foot before the shin than behind it."""
    y, x = np.nonzero(on)
    up = (y.max() - y) / max(np.ptp(y), 1)
    foot, shin = x[up < 0.03], x[(up > 0.09) & (up < 0.17)]
    return bool(foot.mean() > shin.mean()) if len(foot) and len(shin) else False


def framed(m: Dict[str, Any], V: np.ndarray, cam) -> Dict[str, Dict[str, Any]]:
    """The three drawings brought to the size and place the sculpt has in each view: crown and soles level, the middle in the middle."""
    from scipy import ndimage
    P, got = dh.pixels(V, cam, 0), {}
    top, bot, R = P[:, 1].min(), P[:, 1].max(), dh.RES
    for side in ("front", "back", "left"):
        art = np.asarray(Image.open(m["art"]["side" if side == "left" else side]).convert("RGB"))
        a = ndimage.binary_fill_holes(np.abs(art.astype(int) - np.median(art[:12].reshape(-1, 3), 0)).sum(-1) > 45)
        lab, n = ndimage.label(a)
        a = lab == 1 + np.argmax(ndimage.sum(a, lab, range(1, n + 1)))
        if side == "left" and faces_right(a):
            art, a = art[:, ::-1], a[:, ::-1]
        y, x = np.nonzero(a)
        k = (y.max() - y.min()) / (bot - top)
        q = dh.pixels(V, cam, SIDES[side])[:, 0]
        c, goal = (middle_of(a), R / 2) if side != "left" else (np.median(x), np.median(q))
        yy, xx = np.mgrid[0:R, 0:R].astype(float)
        at = [(yy - top) * k + y.min(), (xx - goal) * k + c]
        img = np.stack([ndimage.map_coordinates(art[..., j].astype(float), at, order=1, mode="nearest") for j in range(3)], -1)
        got[side] = {"img": np.clip(img, 0, 255).astype(np.uint8), "on": ndimage.map_coordinates(a.astype(float), at, order=1) > 0.5}
    return got


def plate_map(m: Dict[str, Any], out: Path, art: Dict[str, Dict[str, Any]], comfy_url: str, seeds: int, log) -> Dict[str, List[np.ndarray]]:
    """Which plate is where: each drawing drawn over in flat colours, one per plate. The plate numbers per side, one picture a seed."""
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    comfy, got = None, {}
    for side in ("front", "back", "left"):
        told = "; ".join("%s: %s" % (p["words"], p["flat"]) for p in m["plates"])
        got[side] = []
        for seed in range(1, seeds + 1):
            f = out / ("map_%s_s%d.png" % (side, seed))
            if not f.is_file():
                comfy = comfy or Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
                f.write_bytes(edit(comfy, png(np.where(art[side]["on"][..., None], art[side]["img"], 238).astype(np.uint8)), None,
                                   "Turn this picture into a flat colour-coded parts map. Fill every part with one solid flat colour, no shading, no texture, no lines, no highlights: %s. The trim along the edge of a plate has the same colour as that plate. Both legs have the same colours, and so have both arms. "
                                   "Keep every outline exactly where it is. Plain light grey background." % told,
                                   "shading, gradients, texture, highlights, line art, changed pose", seed, "suit_map_" + side))
                log("[lumina] suit: mapped the plates of the %s drawing, attempt %d" % (side, seed))
            got[side].append(fields_of(np.asarray(Image.open(f).convert("RGB").resize((dh.RES, dh.RES), Image.NEAREST)), m["plates"]))
    if comfy is not None:
        comfy.free()
    return got


def fields_of(img: np.ndarray, plates: Sequence[Dict[str, Any]]) -> np.ndarray:
    """A flat map read back: the number of the plate at every pixel, len(plates) where there is none. Thin lines between fields go to the nearest field."""
    from scipy import ndimage
    ink = np.array([FLAT[p["flat"]] for p in plates] + [(238, 238, 238)], float)
    a, c = img.reshape(-1, 3).astype(float), ink.copy()
    for _ in range(4):                                        # a model's red is not quite red: each colour moves to what was meant by it
        k = np.argmin(((a[::7, None] - c) ** 2).sum(-1), 1)
        for j in range(len(c)):
            if (k == j).sum() > 40:
                c[j] = 0.7 * np.median(a[::7][k == j], 0) + 0.3 * ink[j]
    k = np.argmin(((a[:, None] - c) ** 2).sum(-1), 1).reshape(img.shape[:2])
    solid = np.zeros(k.shape, bool)
    for j in range(len(c)):
        solid |= ndimage.binary_opening(k == j, iterations=2)
    i = ndimage.distance_transform_edt(~solid, return_distances=False, return_indices=True)
    return k[i[0], i[1]]


def edge_points(field: np.ndarray, step: int = 2) -> Tuple[np.ndarray, np.ndarray]:
    """(x, y) on the edges of a picture's fields, and which way each edge faces, as an angle taken twice (either side is the same edge)."""
    from scipy import ndimage
    f = field.astype(float)
    e = (ndimage.maximum_filter(f, 3) != ndimage.minimum_filter(f, 3))
    g = ndimage.gaussian_filter(e.astype(float), 2.0)
    gxx, gyy, gxy = (ndimage.gaussian_filter(g, 2.0, order=o) for o in ((0, 2), (2, 0), (1, 1)))
    y, x = np.nonzero(e)
    keep = (x + y) % step == 0
    y, x = y[keep], x[keep]
    t = np.arctan2(-2 * gxy[y, x], -(gxx[y, x] - gyy[y, x]))
    return np.c_[x, y].astype(float), np.c_[np.cos(t), np.sin(t)]


def folds(V: np.ndarray, F: np.ndarray, cam, yaw: float) -> Tuple[np.ndarray, np.ndarray]:
    """Where the sculpt itself has an edge in one view: (its outline, its outline and every step and groove inside it), as fields for `edge_points`."""
    from scipy import ndimage
    from . import face_portrait as fp
    half = cam["size"] / 2
    z, pid, _ = fp.raster([{"pos": dh.toward(V, cam, yaw), "tri": F, "uv": np.zeros((len(V), 2))}], (-half, cam["cy"] - half, 2 * half), dh.RES)
    on = pid >= 0
    i = ndimage.distance_transform_edt(~on, return_distances=False, return_indices=True)
    z = z[i[0], i[1]] / cam["size"] * dh.RES                  # in pixels, like the picture
    low = ndimage.gaussian_filter(z, 1.2) - ndimage.gaussian_filter(z, 5.0)
    return on, on & (low > -0.55)                             # a groove, or the foot of a step


def settled(have: Tuple[np.ndarray, np.ndarray], want: Tuple[np.ndarray, np.ndarray], outline: Tuple[Any, Any], even: Optional[float], log=None, down_to: float = 14) -> Callable[[np.ndarray], np.ndarray]:
    """A smooth move that brings one picture's edges onto another's: far and stiff at first, near and supple at the end. `have`, `want`: edge points and
    directions; `outline`: the same two, outlines only. `even`: the x of a middle line both halves are the same about; it stays straight."""
    from scipy.spatial import cKDTree

    def both(q):
        P, T = q
        if even is None:
            return P, T
        P, T = P[P[:, 0] >= even], T[P[:, 0] >= even]          # the half that is painted; its mirror image is the other
        return np.r_[P, P * [-1, 1] + [2 * even, 0]], np.r_[T, T * [1, -1]]
    have, want, (oh, ow) = both(have), both(want), (both(outline[0]), both(outline[1]))
    steps = []

    def move(X, last=None):
        X = np.asarray(X, float).copy()
        for tree, r, w, sigma, hold in steps if last is None else steps[-1:]:
            out = np.zeros_like(X)
            for a in range(0, len(X), 4000):
                d, i = tree.query(X[a:a + 4000], k=min(160, len(r)), distance_upper_bound=3 * sigma)
                near = np.isfinite(d)
                i = np.where(near, i, 0)
                k = np.exp(-0.5 * (np.where(near, d, 9e9) / sigma) ** 2) * w[i]
                out[a:a + 4000] = (k[..., None] * r[i]).sum(1) / (k.sum(1) + hold)[:, None]
            X += out
        return X
    A, B = have[0].copy(), oh[0].copy()
    for sigma, far in ((70, 70), (50, 55), (36, 45), (26, 36), (19, 28), (14, 22), (14, 16), (14, 12)):
        if sigma < down_to:
            break
        P, r = [], []
        for (pts, way), (goal, facing), back in (((A, have[1]), want, False), ((B, oh[1]), ow, True)):
            for one, turn, two, turn2, sign in ((goal, facing, pts, way, -1),) + (((pts, way, goal, facing, 1),) if back else ()):
                d, i = cKDTree(np.c_[two, turn2 * far * 0.5]).query(np.c_[one, turn * far * 0.5])       # near, and facing alike
                gap = two[i] - one
                ok = np.linalg.norm(gap, axis=1) < far
                P.append((one if sign > 0 else two[i])[ok])
                r.append(sign * gap[ok])
        P, r = np.concatenate(P), np.concatenate(r)
        cell = np.round(P / 3).astype(int)                    # evenly spread: a crowd of points has one say
        _, first, count = np.unique(cell, axis=0, return_inverse=True, return_counts=True)
        w = 1.0 / count[first.ravel()]
        pick = np.linspace(0, len(P) - 1, min(len(P), 9000)).astype(int)
        steps.append((cKDTree(P[pick]), r[pick], w[pick], sigma, 0.15))
        A, B = move(A, 1), move(B, 1)
    if log:
        for name, got, goal in (("outline", B, ow[0]), ("plate edges", A, want[0])):
            log("[lumina] suit: %s now %.1f px from the drawing's (middle), %.1f px (worst tenth)" % ((name,) + tuple(np.percentile(cKDTree(got).query(goal)[0], (50, 90)))))
    return move


def fitted(V: np.ndarray, F: np.ndarray, maps: Dict[str, List[np.ndarray]], cam, log) -> np.ndarray:
    """The sculpt pulled onto its drawings. A sculptor gets the look and not the measure: calves a fifth too thick, a hip plate that ends too high. Each view
    says where the points it sees belong; in between and behind, the surface follows its neighbours. Both halves stay the same, and the soles stay flat."""
    k, blank = cam["size"] / dh.RES, None
    N, (A, deg) = dh.vertex_normals(V, F), dh.neighbours(F, len(V))
    own, sure = np.zeros((len(V), 3)), np.full((len(V), 3), 1e-6)
    for side, pictures in maps.items():
        blank = max(int(p.max()) for p in pictures)
        f, yaw = pictures[0], SIDES[side]
        shape, inner = folds(V, F, cam, yaw)
        log("[lumina] suit: fitting the %s" % side)
        move = settled(edge_points(shape.astype(int) + inner), edge_points(f), (edge_points(shape), edge_points(f != blank)), dh.RES / 2 if side != "left" else None, log)
        q = dh.pixels(V, cam, yaw)
        d = (move(q) - q) * [k, -k]
        half = cam["size"] / 2
        from scipy import ndimage
        from . import face_portrait as fp
        Q = dh.toward(V, cam, yaw)
        depth, _, _ = fp.raster([{"pos": Q, "tri": F, "uv": np.zeros((len(V), 2))}], (-half, cam["cy"] - half, 2 * half), dh.RES)
        i = np.clip(q.astype(int), 0, dh.RES - 1)
        w = np.clip((Q[:, 2] - ndimage.minimum_filter(depth, 5)[i[:, 1], i[:, 0]] + 0.012) / 0.008, 0, 1) * (0.05 + np.clip(dh.turn(N, yaw)[:, 2], 0, 1))
        across = dh.turn(np.eye(3), yaw)[:, 0]                # which way is right in this view, in the world
        for c in (0, 2):
            if abs(across[c]) > 0.5:
                own[:, c] += w * d[:, 0] * across[c]
                sure[:, c] += w
        up = w * (0.35 if side == "left" else 1.0)
        own[:, 1] += up * d[:, 1]
        sure[:, 1] += up
    own /= sure
    hold = np.clip(sure, 0, 1) * 0.6
    D = own * np.clip(sure, 0, 1)
    for _ in range(400):
        D = (hold * own + np.asarray(A @ D) / deg.reshape(-1, 1)) / (hold + 1)
    # and what lies close together goes together: a kneecap pressed back alone would go through the cloth behind it
    from scipy.spatial import cKDTree
    pick = np.linspace(0, len(V) - 1, min(len(V), 16000)).astype(int)
    tree, trust = cKDTree(V[pick]), np.clip(sure[pick], 0.02, 1)
    for a in range(0, len(V), 5000):
        d, i = tree.query(V[a:a + 5000], k=220, distance_upper_bound=0.09)
        g = np.where(np.isfinite(d), np.exp(-0.5 * (np.minimum(d, 9) / 0.028) ** 2), 0)[..., None] * trust[np.minimum(i, len(pick) - 1)]
        near = (g * D[pick][np.minimum(i, len(pick) - 1)]).sum(1) / np.maximum(g.sum(1), 1e-9)
        own[a:a + 5000] = np.where(g.sum(1) > 1e-6, near, D[a:a + 5000])
    D = own
    D[:, 1] *= np.clip((V[:, 1] - 0.02) / 0.16, 0, 1)
    U = V + D
    d, i = cKDTree(V).query(V * [-1, 1, 1])                   # what is left of the difference between the halves
    ok = d < 1e-4
    U[ok] = (U[ok] + U[i[ok]] * [-1, 1, 1]) / 2
    return U


def laid_on(art: Dict[str, Dict[str, Any]], maps: Dict[str, List[np.ndarray]], V: np.ndarray, F: np.ndarray, cam, log) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[np.ndarray]]]:
    """The drawings themselves as the paint, moved the last few pixels onto the shape, their maps with them. A repaint by a model keeps to its reference's
    layout and not to the shape's, and stretching that to fit bends every seam."""
    from scipy import ndimage
    made, moved = {}, {}
    yy, xx = np.mgrid[0:dh.RES:8, 0:dh.RES:8].astype(float)
    for side, p in art.items():
        f = maps[side][0]
        blank = int(f.max())
        shape, inner = folds(V, F, cam, SIDES[side])
        go = settled(edge_points(shape.astype(int) + inner), edge_points(f), (edge_points(shape), edge_points(f != blank)), None, None, 30)    # stiff: a plate drawn straight stays straight
        X = np.c_[xx.ravel(), yy.ravel()]
        d = (go(X) - X).reshape(yy.shape + (2,))
        full = [ndimage.map_coordinates(d[..., c], np.mgrid[0:dh.RES, 0:dh.RES] / 8.0, order=1, mode="nearest") for c in (0, 1)]
        g = np.mgrid[0:dh.RES, 0:dh.RES].astype(float)
        at = [g[0] + full[1], g[1] + full[0]]
        img = np.stack([ndimage.map_coordinates(p["img"][..., c].astype(float), at, order=1, mode="nearest") for c in range(3)], -1)
        moved[side] = [ndimage.map_coordinates(x, at, order=0, mode="nearest") for x in maps[side]]
        on = ndimage.map_coordinates((p["on"] & (f != blank)).astype(float), at, order=1) > 0.5
        made[side] = {"img": np.clip(img, 0, 255).astype(np.uint8), "ok": ndimage.binary_erosion(on & shape, iterations=2), "miss": 1 - (on & shape).sum() / max((on | shape).sum(), 1), "on": shape}
        log("[lumina] suit: the %s drawing covers %.1f%% of the shape and what stands beside it" % (side, 100 * (1 - made[side]["miss"])))
    made["right"] = {k: (v[:, ::-1].copy() if isinstance(v, np.ndarray) else v) for k, v in made["left"].items()}
    return made, moved


def middle_of(on: np.ndarray) -> float:
    """The x of the line an outline is most nearly the same on both sides of."""
    x = np.nonzero(on.any(0))[0]
    c, best = (x[0] + x[-1]) / 2, (-1.0, 0.0)
    for twice in range(int(2 * c) - 60, int(2 * c) + 61):     # in half pixels
        i = twice - np.arange(on.shape[1])
        ok = (i >= 0) & (i < on.shape[1])
        both = on[:, ok] & on[:, i[ok]]
        best = max(best, (float(both.sum()), twice / 2))
    return best[1]


def as_bent(rest: Sequence[np.ndarray], now: Sequence[np.ndarray], flex: np.ndarray) -> List[np.ndarray]:
    """The turns of a limb's two bones from their rest places to these, rolled the way the moves roll them: elbow and knee are hinges, and the hinge stands
    across the bend. Fitted without that roll, a shoulder guard would swing half round as soon as the character moves."""
    from .motion_gen.solver import axis_angle, frame, norm, _twist_angle
    u0, v0, u, v = norm(rest[1] - rest[0]), norm(rest[2] - rest[1]), norm(now[1] - now[0]), norm(now[2] - now[1])
    h0, h, bent = norm(np.cross(u0, flex)), np.cross(u, v), np.cross(u0, v0)
    if abs(u0 @ v0) <= 0.999 and norm(bent) @ h0 > 0.8:       # the same reading of the rest pose as the moves have
        h0 = norm(bent)
    straight = np.cross(u, flex)                              # hardly bent: the hinge is where it was
    h = norm(h) if flex[2] > 0 and np.linalg.norm(h) > 0.12 and h @ straight > 0 else norm(straight)
    upper, lower = frame(u, h) @ frame(u0, h0).T, frame(v, h) @ frame(v0, h0).T
    if flex[2] > 0:                                           # half of what the hand turns less is the forearm's
        ax = np.cross(v0, v)
        hand = axis_angle(norm(ax), float(np.arctan2(np.linalg.norm(ax), v0 @ v))) if np.linalg.norm(ax) > 1e-9 else np.eye(3)
        lower = axis_angle(v, 0.5 * _twist_angle(hand @ lower.T, v)) @ lower
    return [upper, lower]


def stance(body: dg.Body, joints: Dict[str, np.ndarray], V: np.ndarray, face: Optional[float] = None) -> np.ndarray:
    """The body's bones turned the way they stand in the drawing. `joints`: el, wr, kn, an as (out, up) in metres, read from the front view; how far
    forward each lies is the middle of the suit there. Bones keep their own lengths, so what is worn can be taken back to the rest pose without a gap."""
    from scipy.spatial.transform import Rotation as R
    J, D = body.joints, np.tile(np.eye(4), (len(body.joints), 1, 1))

    def deep(p):
        near = V[(np.abs(V[:, 0] - p[0]) < 0.05) & (np.abs(V[:, 1] - p[1]) < 0.03)]
        return float((near[:, 2].max() + near[:, 2].min()) / 2) if len(near) > 5 else 0.0

    def toward_(a, b):
        a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
        ax, c = np.cross(a, b), float(a @ b)
        n = np.linalg.norm(ax)
        return np.eye(3) if n < 1e-9 else R.from_rotvec(ax / n * np.arctan2(n, c)).as_matrix()
    for s, sign in (("left", 1), ("right", -1)):
        for chain, ends in ((("UpperArm", "LowerArm", "Hand"), ("el", "wr")), (("UpperLeg", "LowerLeg", "Foot"), ("kn", "an"))):
            at = body.rest[s + chain[0]].copy()
            turn = np.eye(3)
            places = [at]
            for end in ends:                                  # where the joints come, each bone as long as it is
                bone = s + chain[len(places) - 1]
                own = body.rest[s + chain[len(places)]] - body.rest[bone]
                x, y = joints[end]
                goal = np.array([sign * x, y, deep((x, y))]) - places[-1]
                places.append(places[-1] + goal / np.linalg.norm(goal) * np.linalg.norm(own))
            if chain[0] == "UpperLeg":                        # how deep a knee lies cannot be read off a leg in armour: a standing leg is all but straight
                hip, knee, foot = places
                t = np.linalg.norm(knee - hip) / (np.linalg.norm(knee - hip) + np.linalg.norm(foot - knee))
                foot[2] = deep(joints["an"])
                knee[2] = hip[2] + (foot[2] - hip[2]) * t + 0.012
                own = np.linalg.norm(body.rest[s + "LowerLeg"] - body.rest[s + "UpperLeg"]), np.linalg.norm(body.rest[s + "Foot"] - body.rest[s + "LowerLeg"])
                places[1] = hip + (knee - hip) / np.linalg.norm(knee - hip) * own[0]
                places[2] = places[1] + (foot - knee) / np.linalg.norm(foot - knee) * own[1]
            turns = as_bent([body.rest[s + b] for b in chain], places, np.array([0, 0, 1.0 if chain[0] == "UpperArm" else -1.0]))
            for k, (bone, end) in enumerate(zip(chain, ends)):
                own = body.rest[s + chain[k + 1]] - body.rest[s + bone]
                turn = turns[k]
                for i, j in enumerate(J):
                    if body.bones[s + bone] in body.under[j]:
                        D[i, :3, :3], D[i, :3, 3] = turn, at - turn @ body.rest[s + bone]
                at = at + turn @ own
            if chain[0] == "UpperArm":                        # a hanging hand turns no further than its forearm points
                flat = toward_(body.rest[s + "Hand"] - body.rest[s + "LowerArm"], places[2] - places[1])
                for i, j in enumerate(J):
                    if body.bones[s + "Hand"] in body.under[j]:
                        D[i, :3, :3], D[i, :3, 3] = flat, at - flat @ body.rest[s + "Hand"]
            if chain[0] == "UpperLeg":                        # the sole stays flat; the toes point where the boot points
                toe = V[(V[:, 0] > 0) & (V[:, 1] < 0.08)]
                q = toe[:, [0, 2]] - toe[:, [0, 2]].mean(0)
                ax = np.linalg.svd(q, full_matrices=False)[2][0]
                ax = ax * np.sign(ax[1] or 1)
                flat = body.rest[s + "Toes"] - body.rest[s + "Foot"] if s + "Toes" in body.rest else np.array([0, 0, 1.0])
                yaw = sign * np.arctan2(ax[0], ax[1]) - np.arctan2(flat[0], flat[2])
                turn = R.from_euler("y", yaw).as_matrix()
                for i, j in enumerate(J):
                    if body.bones[s + "Foot"] in body.under[j]:
                        D[i, :3, :3], D[i, :3, 3] = turn, at - turn @ body.rest[s + "Foot"]
    return D


# bone lines a plate may lie along, and how far from them it may reach, metres
LINES = {"trunk": (("hips", "spine"), ("spine", "chest"), ("chest", "neck")), "hips": (("hips", "spine"),), "UpperArm": (("Shoulder", "UpperArm"), ("UpperArm", "LowerArm")), "Elbow": (("LowerArm", "LowerArm"),),
         "LowerArm": (("LowerArm", "Hand"),), "Hand": (("Hand", "MiddleProximal"), ("MiddleProximal", "MiddleDistal")), "UpperLeg": (("UpperLeg", "LowerLeg"),), "Knee": (("LowerLeg", "LowerLeg"),),
         "LowerLeg": (("LowerLeg", "Foot"),), "Foot": (("Foot", "Toes"),), "head": (("neck", "head"), ("head", "head")), "cloth": ()}
REACH = {"trunk": 0.42, "hips": 0.40, "UpperArm": 0.36, "Elbow": 0.17, "LowerArm": 0.15, "Hand": 0.14, "UpperLeg": 0.36, "Knee": 0.20, "LowerLeg": 0.16, "Foot": 0.15, "head": 0.24, "cloth": 9.0}


def to_lines(V: np.ndarray, body: dg.Body, on: str) -> np.ndarray:
    """How far each point is from the bones a plate rides on, whichever side."""
    X, best = np.c_[np.abs(V[:, 0]), V[:, 1:]], np.full(len(V), 9.0)
    for a, b in LINES[on]:
        A, B = (body.at(n if n in body.rest else "left" + n) * [1, 1, 1] for n in (a, b))
        L = float((B - A) @ (B - A))
        t = np.clip(((X - A) @ (B - A)) / L, 0, 1) if L > 1e-9 else np.zeros(len(X))
        best = np.minimum(best, np.linalg.norm(X - A - t[:, None] * (B - A), axis=1))
    return best


def told_apart(V: np.ndarray, F: np.ndarray, maps: Dict[str, List[np.ndarray]], plates: Sequence[Dict[str, Any]], body: dg.Body, cam) -> np.ndarray:
    """How much each point belongs to each plate: what the flat pictures say, where they see it well, and no plate far from its bone. What no picture
    sees takes after its neighbours on the surface."""
    from scipy import ndimage
    from . import face_portrait as fp
    N, half = dh.vertex_normals(V, F), cam["size"] / 2
    total, seen = np.zeros((len(V), len(plates))), np.zeros(len(V))
    views = {**maps, "right": [im[:, ::-1] for im in maps["left"]]}
    for side, pictures in views.items():
        yaw = SIDES[side]
        Q = dh.toward(V, cam, yaw)
        depth, _, _ = fp.raster([{"pos": Q, "tri": F, "uv": np.zeros((len(V), 2))}], (-half, cam["cy"] - half, 2 * half), dh.RES)
        depth = ndimage.minimum_filter(depth, 3)
        q = dh.pixels(V, cam, yaw) - 0.5
        i = np.clip(np.round(q).astype(int), 0, dh.RES - 1)
        w = np.clip(dh.turn(N, yaw)[:, 2], 0, 1) ** 2 * np.clip((Q[:, 2] - depth[i[:, 1], i[:, 0]] + 0.010) / 0.005, 0, 1)
        for img in pictures:
            for j in range(len(plates)):                      # thin drawn lines between the fields are no field of their own
                layer = ndimage.gaussian_filter(ndimage.binary_opening(img == j, iterations=2).astype(float), 1.5)
                total[:, j] += w * layer[i[:, 1], i[:, 0]]
            seen += w
    for j, p in enumerate(plates):
        far = to_lines(V, body, p["on"]) - float(p.get("reach", REACH[p["on"]]))
        total[:, j] *= np.clip(1 - far / 0.03, 0, 1)
        if "below" in p:
            total[:, j] *= V[:, 1] < p["below"]
        if "above" in p:
            total[:, j] *= V[:, 1] > p["above"]
    sure = total.sum(1, keepdims=True)
    own = total / np.maximum(sure, 1e-6)
    hold = np.clip(sure / 0.35, 0, 1) * 3
    A, deg = dh.neighbours(F, len(V))
    S = own.copy()
    for _ in range(300):
        S = (hold * own + np.asarray(A @ S) / deg.reshape(-1, 1)) / (hold + 1)
    known = S.sum(1)
    S *= [float(p.get("gain", 3.0 if p["on"] == "head" else 1.0)) for p in plates]      # the edge of the neck belongs to the neck: skin on a collar is seen at once
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    e = np.r_[F[:, :2], F[:, 1:]]
    area = np.bincount(F.ravel(), np.repeat(np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) / 6, 3), minlength=len(V))
    for _ in range(3):                                        # a patch the size of a coin inside a plate is that plate
        lab = S.argmax(1)
        same = e[lab[e[:, 0]] == lab[e[:, 1]]]
        n, of = connected_components(sp.coo_matrix((np.ones(len(same)), (same[:, 0], same[:, 1])), (len(V), len(V))), directed=False)
        small = np.bincount(of, area, minlength=n)[of] < 0.006
        if not small.any():
            break
        S[small] = 0
        for _ in range(60):
            S[small] = (np.asarray(A @ S) / deg.reshape(-1, 1))[small]
    for _ in range(10):
        S = 0.5 * S + 0.5 * np.asarray(A @ S) / deg.reshape(-1, 1)
    return np.c_[S, known]


def kept(V: np.ndarray, F: np.ndarray, d: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The part of a surface where `d` is above zero, cut through the triangles and not along them."""
    inside, points, cut, faces = d >= 0, list(V), {}, []

    def between(a, b):
        k = (min(a, b), max(a, b))
        if k not in cut:
            t = d[k[0]] / (d[k[0]] - d[k[1]])
            cut[k] = len(points)
            points.append(V[k[0]] + (V[k[1]] - V[k[0]]) * t)
        return cut[k]
    n = inside[F].sum(1)
    faces += [tuple(t) for t in F[n == 3]]
    for t in F[(n == 1) | (n == 2)]:
        ring = []
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            if inside[a]:
                ring.append(a)
            if inside[a] != inside[b]:
                ring.append(between(a, b))
        faces += [(ring[0], ring[k], ring[k + 1]) for k in range(1, len(ring) - 1)]
    if not faces:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    P, T = np.array(points), np.array(faces)
    used, T = np.unique(T, return_inverse=True)
    return P[used], T.reshape(-1, 3)


def without_crumbs(V: np.ndarray, F: np.ndarray, least: float = 0.02) -> Tuple[np.ndarray, np.ndarray]:
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    e = np.r_[F[:, :2], F[:, 1:]]
    n, lab = connected_components(sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (len(V), len(V))), directed=False)
    area = np.bincount(lab[F[:, 0]], np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1), minlength=n)
    F = F[area[lab[F[:, 0]]] > least * area.sum()]
    used, T = np.unique(F, return_inverse=True)
    return V[used], T.reshape(-1, 3)


def turned_in(V: np.ndarray, F: np.ndarray, deep: float) -> Tuple[np.ndarray, np.ndarray, int]:
    """The cut edge of a plate bent inward, so one looks at an edge and not into an empty shell. Also where the bent part of the points begins."""
    N = dh.vertex_normals(V, F)
    e = np.r_[F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]
    k = np.sort(e, 1)
    _, i, c = np.unique(k, axis=0, return_index=True, return_counts=True)
    rim = e[i[c == 1]]
    if not len(rim):
        return V, F, len(V)
    u, inv = np.unique(rim, return_inverse=True)
    inv = inv.reshape(-1, 2)
    A = np.zeros((len(u), 3))
    for a, b in ((0, 1), (1, 0)):                             # the rim's own inward direction, evened out along it
        np.add.at(A, inv[:, a], N[rim[:, b]])
    A = A + N[u]
    A /= np.linalg.norm(A, axis=1, keepdims=True) + 1e-9
    import scipy.sparse as sp
    V = V.copy()
    L = sp.coo_matrix((np.ones(2 * len(inv)), (np.r_[inv[:, 0], inv[:, 1]], np.r_[inv[:, 1], inv[:, 0]])), (len(u), len(u))).tocsr()
    many = np.maximum(np.asarray(L.sum(1)), 1)
    for _ in range(14):                                       # a cut along a drawn map has teeth: draw the edge smooth, and what is bent in along it
        V[u] = 0.5 * V[u] + 0.5 * np.asarray(L @ V[u]) / many
        A = 0.5 * A + 0.5 * np.asarray(L @ A) / many
    A /= np.linalg.norm(A, axis=1, keepdims=True) + 1e-9
    n = len(V)
    a, b = rim[:, 0], rim[:, 1]
    ia, ib = n + inv[:, 0], n + inv[:, 1]
    return np.r_[V, V[u] - A * deep], np.r_[F, np.c_[b, a, ia], np.c_[b, ia, ib]], n


# seen with the rest out of the way: (parts left out, looked at from, words for the painter, the drawing it goes by)
APART = {"trunk": (("arm",), 90, "the body of a suit of armour with the arms taken off, seen exactly from the side: breastplate and back plate meeting at the flank, belt, hip plate and {cloth}cloth", "side"),
         "leg": (("arm", "trunk", "other"), -90, "ONE armoured leg alone, its inner side seen exactly from the side: {cloth}cloth on the thigh, a knee guard with a strap, a steel shin guard closed behind, a steel boot", "side"),
         "arm": (("leg", "trunk", "other"), -90, "ONE armoured arm alone, its inner side seen exactly from the side: {cloth}sleeve, a strap at the elbow, a steel forearm guard, a gauntlet", "side")}


def limb_of(on: str) -> str:
    return "arm" if on in ("UpperArm", "Elbow", "LowerArm", "Hand", "sleeves") else "leg" if on in ("Knee", "LowerLeg", "Foot", "breeches") else "trunk"


def paint_apart(m: Dict[str, Any], out: Path, pieces: Sequence[Dict[str, Any]], cam, comfy_url: str, log) -> Dict[str, Dict[str, Any]]:
    """What an arm hides of the flank, and the insides of the limbs: each part drawn over alone."""
    from scipy import ndimage
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    comfy, made = None, {}
    cloth = m["cloth_words"] + " " if m.get("cloth_words") else ""
    for name, (gone, yaw, words, like) in APART.items():
        words = words.replace("{cloth}", cloth)
        shown = [q for q in pieces if limb_of(q["on"]) not in gone]
        parts = []
        for q in shown:
            F = q["F"]
            if "other" in gone:
                F = F[(q["V"][:, 0] > 0)[F].all(1)]
            parts.append({"mat": q["name"], "pos": q["V"], "tri": F, "uv": np.zeros((len(q["V"]), 2)), "rgb": (150, 150, 150)})
        P = np.concatenate([q["pos"][np.unique(q["tri"])] for q in parts])
        X = dh.toward(P, cam, yaw)                            # as large on the page as it goes
        lo, hi = X[:, :2].min(0), X[:, :2].max(0)
        view = dict(cam, size=float(max(hi[1] - lo[1], 2 * np.abs(X[:, 0]).max()) * 1.12), cy=float((lo[1] + hi[1]) / 2))
        guide, on = dh.shaded(parts, view, yaw, dh.RES)
        at = out / ("shape_apart_%s.png" % name)
        f = out / ("paint_apart_%s.png" % name)
        fresh = not at.is_file() or np.abs(np.asarray(Image.open(at).convert("RGB")).astype(int) - guide).mean() > 1.0
        if fresh or not f.is_file():
            Image.fromarray(guide).save(at)
            comfy = comfy or Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
            f.write_bytes(edit(comfy, png(guide), png(np.asarray(Image.open(m["art"].get(like, m["art"]["front"])).convert("RGB"))),
                               "Edit picture 1: it is an unpainted grey 3D model of a part of the suit of armour in picture 2: %s. Paint it with exactly the colours, materials, rims, rivets, straps and stitching of the suit in "
                               "picture 2. Keep the outline, size, position and every plate, edge and fold exactly where they are in picture 1. Anime game character texture, crisp clean detail, flat even light, soft "
                               "shadows only in the creases, plain light grey background. Nothing is added." % words, "whole person, head, changed shape, changed pose, text, cropped, cast shadow", 1, "suit_apart_" + name))
            log("[lumina] suit: painted the %s by itself" % name)
        raw = np.asarray(Image.open(f).convert("RGB").resize((dh.RES, dh.RES), Image.LANCZOS))
        img, drawn, miss = dg.line_up(raw, on)
        stray = ndimage.binary_opening(on & ~ndimage.binary_fill_holes(drawn), iterations=3)
        made[name] = {"img": img, "ok": ndimage.binary_erosion(on, iterations=2) & ~ndimage.binary_dilation(stray, iterations=4), "miss": float(miss), "on": on, "cam": view, "yaw": yaw, "gone": gone}
    if comfy is not None:
        comfy.free()
    return made


def showing(pieces: Sequence[Dict[str, Any]], view, yaw, which: str, one_side: bool, known: Dict[Any, np.ndarray]) -> np.ndarray:
    """Where a piece is the one in front. `known` keeps each view: looking once does for all of them."""
    key = (yaw, one_side, tuple(q["name"] for q in pieces))
    if key in known:
        return known[key] == [q["name"] for q in pieces].index(which)
    from . import face_portrait as fp
    half = view["size"] / 2
    parts = []
    for q in pieces:
        F = q["F"][(q["V"][:, 0] > 0)[q["F"]].all(1)] if one_side else q["F"]
        parts.append({"pos": dh.toward(q["V"], view, yaw), "tri": F, "uv": np.zeros((len(q["V"]), 2))})
    _, pid, _ = fp.raster(parts, (-half, view["cy"] - half, 2 * half), dh.RES)
    known[key] = pid
    return pid == [q["name"] for q in pieces].index(which)


def bake_piece(q: Dict[str, Any], pieces: Sequence[Dict[str, Any]], whole: Dict[str, Dict[str, Any]], apart: Dict[str, Dict[str, Any]], cam, size: int, known: Dict[Any, np.ndarray]) -> Dict[str, Any]:
    """Its paint out of every picture it is in front in."""
    from scipy import ndimage
    painted, sides, limb = {}, {}, limb_of(q["on"])
    for s, p in whole.items():
        painted[s] = dict(p, ok=p["ok"] & ndimage.binary_dilation(showing(pieces, cam, SIDES[s], q["name"], False, known), iterations=1), gain=1.0 if s in ("left", "right") else 2.5)      # where two views meet, the front and the back are what is looked at
        sides[s] = SIDES[s]
    for name, p in apart.items():
        if name != limb:
            continue
        shown = [x for x in pieces if limb_of(x["on"]) not in p["gone"]]
        on = showing(shown, p["cam"], p["yaw"], q["name"], "other" in p["gone"], known)
        painted[name] = dict(p, ok=p["ok"] & on, gain=0.4)
        sides[name] = p["yaw"]
        if name == "trunk":
            painted["trunk_"] = dict(painted[name], img=p["img"][:, ::-1].copy(), ok=painted[name]["ok"][:, ::-1].copy())
            sides["trunk_"] = -p["yaw"]
    # what no picture sees is the inside of something: dark, or it shows as a grey rag as soon as a plate moves
    N, seen = dh.vertex_normals(q["V"], q["F"]), np.zeros(len(q["V"]))
    for s, p in painted.items():
        view = p.get("cam", cam)
        at = np.clip(dh.pixels(q["V"], view, sides[s]).astype(int), 0, dh.RES - 1)
        near = ndimage.binary_dilation(p["ok"], iterations=3)[at[:, 1], at[:, 0]]
        seen = np.maximum(seen, near * np.clip(dh.turn(N, sides[s])[:, 2] / 0.25, 0, 1))
    seen[q["rim"]:] = 0
    A, deg = dh.neighbours(q["F"], len(q["V"]))
    lit = 0.30 + 0.70 * np.clip(dg.spread(A, deg, seen[:, None], 2)[:, 0] * 1.6 - 0.2, 0, 1)
    baked = dg.bake(q["V"], q["F"], painted, cam, sides, dark=lit, tone=q.get("colour"))
    if max(baked["atlas"].shape[:2]) > size:
        k = size / max(baked["atlas"].shape[:2])
        baked["atlas"] = np.asarray(Image.fromarray(baked["atlas"]).resize((int(baked["atlas"].shape[1] * k), int(baked["atlas"].shape[0] * k)), Image.LANCZOS))
    return baked


# how a plate goes with the body: stiff on one bone, or on a bone of its own that goes a share of the way with the next one
MOVES = {"trunk": ("stiff", "upperChest"), "hips": ("stiff", "hips"), "UpperArm": ("rides", "UpperArm", "Shoulder", 0.65, True), "Elbow": ("rides", "LowerArm", "UpperArm", 0.5), "LowerArm": ("stiff", "LowerArm"),
         "Hand": ("stiff", "Hand"), "UpperLeg": ("rides", "UpperLeg", "hips", 0.6), "Knee": ("rides", "LowerLeg", "UpperLeg", 0.5), "LowerLeg": ("stiff", "LowerLeg"), "Foot": ("foot",)}


def under_the_guards(V: np.ndarray, body: dg.Body) -> np.ndarray:
    """Cloth drawn in toward the shoulder joint, where a guard lies over it."""
    for s in ("left", "right"):
        at = body.at(s + "UpperArm")
        t = np.clip((0.17 - np.linalg.norm(V - at, axis=1)) / 0.08, 0, 1)[:, None]
        V = V + (at - V) * 0.2 * t * t * (3 - 2 * t)
    return V


def bound(q: Dict[str, Any], body: dg.Body) -> Dict[str, Any]:
    J, on, n = body.joints, q["on"], len(q["V"])
    side = "left" if q["V"][:, 0].mean() > 0 else "right"
    name = lambda b: b if b in J else side + b
    out = {k: q[k] for k in ("name", "V", "F", "baked", "colour")}
    out["soft_light"] = 0.02
    if on == "UpperArm":                                      # a finger's breadth of air over the shoulder, or the sleeve comes through the dome when the arm swings
        out["V"] = body.at(name("UpperArm")) + (q["V"] - body.at(name("UpperArm"))) * 1.05
    if on in ("sleeves", "breeches"):
        out["V"] = under_the_guards(q["V"], body)
        out["W"] = dg.weigh(q["V"], q["F"], body)
    elif on == "skirt":                                       # hangs from the hips; below the seat it gives way to the thigh on its side
        t = np.clip((body.at("leftUpperLeg")[1] + 0.02 - q["V"][:, 1]) / 0.30, 0, 1)[:, None] * 0.7
        left = np.clip(q["V"][:, :1] / 0.16 + 0.5, 0, 1)
        W = np.zeros((n, len(J)))
        W[:, [J.index("hips")]] = 1 - t
        W[:, [J.index("leftUpperLeg")]], W[:, [J.index("rightUpperLeg")]] = t * left, t * (1 - left)
        out["W"] = W
    elif on == "Hand":                                        # the back of the hand is stiff; the fingers close together, and the thumb by itself
        chain = [side + b for b in ("Hand", "MiddleProximal", "MiddleIntermediate", "MiddleDistal") if side + b in J]
        thumb = [side + b for b in ("ThumbProximal", "ThumbIntermediate", "ThumbDistal") if side + b in J]
        W, X = np.zeros((n, len(J))), q["V"]

        def near(line):
            P = np.array([body.at(b) for b in line])
            P = np.r_[P, P[-1:] + (P[-1:] - P[-2:-1])]
            d, t = np.full(len(X), 9.0), np.zeros(len(X))
            for k in range(len(P) - 1):
                u = P[k + 1] - P[k]
                a = np.clip((X - P[k]) @ u / float(u @ u), 0, 1)
                r = np.linalg.norm(X - P[k] - a[:, None] * u, axis=1)
                better = r < d
                d[better], t[better] = r[better], (k + a)[better]
            return d, t
        (d, t), (d2, t2) = near(chain), near(thumb) if len(thumb) > 1 else (np.full(n, 9.0), np.zeros(n))
        own = (d2 < d - 0.004) & (d2 < 0.035)
        for line, at_, mine in ((chain, t, ~own), (thumb, t2, own)):
            for k, b in enumerate(line):
                W[mine, J.index(b)] = np.clip(1.5 - np.abs(at_[mine] - (k + 0.5)), 0, 1) if 0 < k < len(line) - 1 else np.clip((k + 1.5 - at_[mine]) if k == 0 else (at_[mine] - (k - 0.5)), 0, 1)
        W /= np.maximum(W.sum(1, keepdims=True), 1e-9)
        A, deg = dh.neighbours(q["F"], n)
        out["W"] = dg.spread(A, deg, W, 6)
    elif MOVES[on][0] == "stiff":
        out["W"] = dg.rigid(n, J, name(MOVES[on][1]))
    elif MOVES[on][0] == "foot":
        W = dg.rigid(n, J, side + "Foot")
        if side + "Toes" in J:                                # the boot bends where the toes do
            a, b = body.at(side + "Foot"), body.at(side + "Toes")
            ax = (b - a) * [1, 0, 1]
            t = np.clip(((q["V"] - b) @ (ax / np.linalg.norm(ax))) / 0.05 + 0.5, 0, 1)
            W[:, J.index(side + "Foot")], W[:, J.index(side + "Toes")] = 1 - t, t
        out["W"] = W
    else:
        _, bone, parent, share, *more = MOVES[on]             # a shoulder guard is strapped to the arm: it goes where the arm points, its outside away from the body
        share = float(q.get("share", share))
        out["nodes"] = [{"name": "guard_0", "at": body.at(name(bone)), "parent": J.index(name(parent))}]
        out["follows"] = {"bone": name(bone), "parent": name(parent), "share": share, **({"strapped": True} if more else {})}
        out["W"] = np.hstack([np.zeros((n, len(J))), np.ones((n, 1))])
    return out


def taken_apart(V: np.ndarray, F: np.ndarray, S: np.ndarray, plates: Sequence[Dict[str, Any]], body: dg.Body, edge: float = 0.018) -> List[Dict[str, Any]]:
    """One piece per plate, left and right apart, with its edge turned in. The cloth comes in sleeves and breeches."""
    out = []
    for j, p in enumerate(plates):
        if p["on"] == "head":                                 # the character has one of its own
            continue
        A, T = kept(V, F, S[:, j] - np.delete(S, j, 1).max(1))
        if not len(T):
            raise ManifestError("draw-suit: no %s on the map of the plates: look at map_*.png, and change its words or its flat colour" % p["name"])
        A, T = without_crumbs(A, T, 0.002 if p["on"] == "cloth" else 0.02)
        colour = p.get("colour", [70, 72, 74])
        parts = [(p["name"], p["on"], A, T)]
        if p["on"] == "cloth":
            arm = np.minimum(np.minimum(to_lines(A, body, "UpperArm"), to_lines(A, body, "LowerArm")) - to_lines(A, body, "UpperLeg"), 1.0)
            parts = [("sleeves", "sleeves", *kept(A, T, -arm)), ("breeches", "breeches", *kept(A, T, arm))]
        for name, on, X, Y in parts:
            if on in ("trunk", "hips", "skirt", "breeches") or p.get("whole"):
                X, Y, rim = turned_in(X, Y, edge)
                out.append({"name": name, "on": on, "V": X, "F": Y, "rim": rim, "colour": colour})
                continue
            for s, sign in (("l", 1), ("r", -1)):
                a, b = kept(X, Y, sign * X[:, 0] - 0.004)
                a, b, rim = turned_in(*without_crumbs(a, b), edge)
                out.append({"name": "%s_%s" % (name, s), "on": on, "V": a, "F": b, "rim": rim, "colour": colour, **({"share": p["share"]} if "share" in p else {})})
    return out


def underneath(body: dg.Body, colour: Sequence[int], over: Sequence[Dict[str, Any]] = (), deep: float = 0.05, cloth: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """The arming clothes: plain close cloth from the collar to wrists and ankles, for the gaps that open when plates move."""
    reach = float(np.linalg.norm(body.at("leftHand") - body.at("leftUpperArm"))) - 0.02
    V, F = dg.shell(body, body.at("leftFoot")[1] + 0.02, 0.004, sleeve=reach, fine=1)
    W = dg.weigh(V, F, body)
    if over:                                                  # nowhere outside the suit, nor so near its surface that it shows in a move
        from scipy.spatial import cKDTree
        P = np.concatenate([q["V"] for q in over])
        N = np.concatenate([dh.vertex_normals(q["V"], q["F"]) for q in over])
        tree, (A, deg) = cKDTree(P), dh.neighbours(F, len(V))
        for _ in range(24):
            d, i = tree.query(V, k=8)
            out_ = np.median(((V[:, None] - P[i]) * N[i]).sum(-1), 1) + deep
            push = np.where((out_ > 0) & (d[:, 0] < 0.12), out_, 0)[:, None] * -N[i[:, 0]]
            V = V + dg.spread(A, deg, push, 3)
    return {"name": "underneath", "V": V, "F": F, "W": W, "colour": list(colour), "baked": clothed(V, F, cloth), "soft_light": 0.03}


def off_the_trunk(q: Dict[str, Any], body: dg.Body) -> Dict[str, Any]:
    """The arming clothes without what the padded coat covers: two cloths under one breastplate, and the inner one shows at the collar's edge."""
    trunk = [i for i, b in enumerate(body.joints) if b in ("spine", "chest", "upperChest")]
    return less(q, q["W"][:, trunk].sum(1) > 0.6)


def off_the_shoulders(q: Dict[str, Any], body: dg.Body, round_: float = 0.23) -> Dict[str, Any]:
    """Without what lies about the shoulder joint: guard, sleeve and coat overlap there, and a breath would lift one through another.
    Measured in the suit's own stance."""
    cap = np.min([np.linalg.norm(q["V"] - body.at(s + "UpperArm"), axis=1) for s in ("left", "right")], 0) < round_
    return less(q, cap)


def less(q: Dict[str, Any], gone: np.ndarray) -> Dict[str, Any]:
    keep = ~gone[q["F"]].all(1)
    return dict(q, F=q["F"][keep], baked=dict(q["baked"], tri=q["baked"]["tri"][keep]) if q["baked"] else None)


def clothed(V: np.ndarray, F: np.ndarray, cloth: Optional[np.ndarray]) -> Optional[Dict[str, Any]]:
    """The drawing's own cloth, laid on from the front and from the side."""
    baked = None
    if cloth is not None:
        N = np.abs(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]))
        side = N[:, 0] > N[:, 2]
        src, tri = np.unique(F + side[:, None] * len(V), return_inverse=True)
        X = V[src % len(V)]
        uv = np.c_[np.where(src >= len(V), X[:, 2], X[:, 0]) / 2 + 0.5, 1 - X[:, 1] / 2 - 0.005]
        baked = {"atlas": cloth, "uv": np.clip(uv, 0, 1), "src": src % len(V), "tri": tri.reshape(-1, 3)}
    return baked


def padding(worn: Sequence[Dict[str, Any]], body: dg.Body, colour: Sequence[int], cloth: Optional[np.ndarray] = None, room: float = 0.022,
            turns: int = 64, step: float = 0.015) -> Optional[Dict[str, Any]]:
    """The padded coat that fills a breastplate. A cuirass is drawn as a barrel and the body in it is slim: through every gap that opens in a move (armhole, waist, collar) one
    looked right through him. It lies `room` inside the plates from the belt to the collar, closes round the neck, and bends at the waist, where plates of the hips and the chest part."""
    from scipy import ndimage
    J = body.joints
    chest, hips = J.index("upperChest" if "upperChest" in J else "chest"), J.index("hips")
    top = [q for q in worn if q["W"].shape[1] == len(J) and q["W"][:, chest].mean() > 0.9]
    low = [q for q in worn if q["W"].shape[1] == len(J) and q["W"][:, hips].mean() > 0.9]
    if not top:
        return None
    P = np.concatenate([q["V"] for q in top + low])
    waist, neck = float(np.percentile(np.concatenate([q["V"] for q in top])[:, 1], 1)), body.at("neck")
    floor = float(np.percentile(np.concatenate([q["V"] for q in low])[:, 1], 5)) if low else waist
    shoulder = neck[1] - 0.02
    ys = np.arange(min(floor, waist) + 0.01, shoulder, step)
    middle, wide = np.zeros(len(ys)), np.zeros((len(ys), turns))
    for i, y in enumerate(ys):
        near = P[np.abs(P[:, 1] - y) < 0.025]
        middle[i] = (np.percentile(near[:, 2], 2) + np.percentile(near[:, 2], 98)) / 2 if len(near) > 20 else np.nan
    known = ~np.isnan(middle)
    middle = ndimage.gaussian_filter1d(np.interp(ys, ys[known], middle[known]), 3)
    a = np.arange(turns) * 2 * np.pi / turns
    for i, y in enumerate(ys):
        near = P[np.abs(P[:, 1] - y) < 0.025]
        d = near[:, [0, 2]] - [0, middle[i]]
        k = np.round((np.arctan2(d[:, 0], d[:, 1]) % (2 * np.pi)) / (2 * np.pi) * turns).astype(int) % turns
        r = np.full(turns, np.inf)
        np.minimum.at(r, k, np.linalg.norm(d, axis=1))
        ok = np.isfinite(r)
        wide[i] = np.interp(a, a[ok], r[ok], period=2 * np.pi) if ok.sum() > 6 else np.nan
    for j in range(turns):
        ok = ~np.isnan(wide[:, j])
        wide[:, j] = np.interp(ys, ys[ok], wide[ok, j])
    wide = ndimage.gaussian_filter(ndimage.minimum_filter(wide, size=(5, 3), mode=("nearest", "wrap")), (1.5, 1.0), mode=("nearest", "wrap")) - room
    wide = np.maximum(wide, 0.05)
    rings = [np.c_[wide[i] * np.sin(a), np.full(turns, y), middle[i] + wide[i] * np.cos(a)] for i, y in enumerate(ys)]
    last = rings[-1]
    behind = (1 - np.cos(a)) / 2                               # high behind the neck, where one looks through the armhole and out over the shoulder
    for t, r, up in ((0.2, 0.07, 0.055), (0.45, 0.07, 0.055), (0.7, 0.07, 0.055), (1.0, 0.07, 0.055), (1.0, 0.052, 0.07)):      # drawn in round the neck, like the collar of a coat
        rise = t ** (1 - 0.8 * behind)
        rings.append(np.c_[last[:, 0] * (1 - t) + r * np.sin(a) * t, last[:, 1] * (1 - rise) + (neck[1] + up + 0.045 * behind) * rise, last[:, 2] * (1 - t) + (neck[2] + r * np.cos(a)) * t])
    V = np.concatenate([rings[0] * [0, 1, 0] + [0, 0, middle[0]]] + rings)
    c, d = np.meshgrid(np.arange(len(rings)), np.arange(turns), indexing="ij")
    at = lambda i, j: turns * (i + 1) + j % turns
    i, j = c.ravel(), d.ravel()
    F = np.r_[np.c_[at(i - 1, j), at(i - 1, j + 1), at(i, j + 1)], np.c_[at(i - 1, j), at(i, j + 1), at(i, j)]]
    W = np.zeros((len(V), len(J)))
    up = np.clip((V[:, 1] - waist + 0.03) / 0.10, 0, 1)
    W[:, chest], W[:, hips] = up, 1 - up
    return {"name": "padding", "V": V, "F": F, "W": W, "colour": list(colour), "baked": clothed(V, F, cloth), "soft_light": 0.03}


def cloth_of(img: np.ndarray, field: np.ndarray, which: Sequence[int], cam, size: int = 2048) -> Optional[np.ndarray]:
    """Two metres square of the cloth in a drawing: its largest clear patch, mirrored on and on so no seam shows."""
    from scipy import ndimage
    d = ndimage.distance_transform_cdt(np.pad(ndimage.binary_erosion(np.isin(field, which), iterations=4), 1), "chessboard")[1:-1, 1:-1]
    y, x = np.unravel_index(int(d.argmax()), d.shape)
    k = int(d[y, x]) - 1
    if k < 12:
        return None
    patch = img[y - k:y + k, x - k:x + k]
    px = max(8, int(2 * k * cam["size"] / dh.RES / 2.0 * size))
    patch = np.asarray(Image.fromarray(patch).resize((px, px), Image.LANCZOS))
    tile = np.concatenate([patch, patch[:, ::-1]], 1)
    tile = np.concatenate([tile, tile[::-1]], 0)
    n = size // len(tile) + 1
    return np.tile(tile, (n, n, 1))[:size, :size]


def lengths(body: dg.Body, joints: Dict[str, np.ndarray]) -> Dict[str, List[float]]:
    """The drawing's bones beside the body's, metres: what the recipe's proportions still have to give."""
    L = lambda a, b: float(np.linalg.norm(np.asarray(a) - np.asarray(b)))
    r = body.rest
    return {"shoulder out": [float(joints["sh"][0]), float(r["leftUpperArm"][0])], "upper arm": [L(joints["sh"], joints["el"]), L(r["leftUpperArm"], r["leftLowerArm"])],
            "lower arm": [L(joints["el"], joints["wr"]), L(r["leftLowerArm"], r["leftHand"])], "knee up": [float(joints["kn"][1]), float(r["leftLowerLeg"][1])],
            "eyes up": [float(joints["eye"][1]), float(r["leftEye"][1]) if "leftEye" in r else 0.0]}


def load(path: str) -> Dict[str, Any]:
    m, base = load_yaml(path), Path(path).resolve().parent
    known = {"version", "character", "height", "art", "words", "sculpt", "half", "seeds", "paintings", "faces", "plates", "back", "texture", "under", "leg_words", "cloth_words", "even"}
    if not isinstance(m, dict) or set(m) - known:
        raise ManifestError("%s: unknown fields %s" % (path, ", ".join(sorted(set(m or {}) - known))))
    for k in ("character", "height", "art", "words", "plates"):
        if k not in m:
            raise ManifestError("%s: `%s` is missing" % (path, k))
    m["art"] = {k: base / v for k, v in m["art"].items()}
    for k in ("front", "side", "back"):
        if k not in m["art"] or not m["art"][k].is_file():
            raise ManifestError("%s: art needs a %s picture: a sculpt from one side alone cannot be checked or painted" % (path, k))
    m["character"] = str(base / m["character"])
    ons = {"head", "trunk", "hips", "skirt", "cloth"} | {k for k in MOVES if k not in ("trunk", "hips")}
    for p in m["plates"]:
        if p.get("on") not in ons or p.get("flat") not in FLAT or not p.get("words") or not p.get("name"):
            raise ManifestError("%s: a plate needs name, words, flat (%s) and on (%s): %s" % (path, ", ".join(FLAT), ", ".join(sorted(ons)), p))
    if len({p["flat"] for p in m["plates"]}) < len(m["plates"]) or not {"head", "cloth"} <= {p["on"] for p in m["plates"]}:
        raise ManifestError("%s: every plate its own flat colour, and one entry each for the head and for the cloth: whatever is not told is given to its neighbour" % path)
    for k in ("leg_words", "cloth_words"):
        if k in m and not isinstance(m[k], str):
            raise ManifestError("%s: %s is a few words" % (path, k))
    if "even" in m and not (isinstance(m["even"], dict) and m["even"] and set(m["even"]) <= {"front", "side", "back"} and all(isinstance(x, str) for x in m["even"].values())):
        raise ManifestError("%s: even is {front, side, back}: how each drawing looks once both sides of him wear the same" % path)
    if m.get("half", "left") not in ("left", "right"):
        raise ManifestError("%s: half is left or right" % path)
    return m


def draw_suit(recipe: str, out_dir: str, config: Dict[str, Any], log: Callable[[str], None] = print) -> Dict[str, Any]:
    from . import hero_body as hb
    m, out, mesh = load(recipe), Path(out_dir), config.get("mesh") or {}
    out.mkdir(parents=True, exist_ok=True)
    m["art"] = evened(m, out, config.get("comfy", ""), log)
    body_file, stamp = out / "body.npz", "sealed3 %s %s %s" % (m.get("sculpt"), m.get("half", "left"), m.get("faces", 70000))
    if not body_file.is_file() or str(np.load(body_file)["stamp"]) != stamp:
        V, F, pick = sculpt(m, out, mesh, log)
        V, F = halved(*sealed(V, F), 1 if m.get("half", "left") == "left" else -1)
        V, F = halved(*thinned(V, F, int(m.get("faces", 70000)), out, mesh), 1)
        np.savez(body_file, v=V, f=F, stamp=stamp, pick=pick)
    z = np.load(body_file)
    V, F, pick = z["v"], z["f"], int(z["pick"])
    V = (V - [0, V[:, 1].min(), 0]) * float(m["height"]) / np.ptp(V[:, 1])
    cam = dg.frame(V)
    m["art"]["side"] = near_side(m, out, config.get("comfy", ""), log)
    art = framed(m, V, cam)
    maps = plate_map(m, out, art, config.get("comfy", ""), 2, log)
    V = fitted(V, F, maps, cam, log)
    whole, maps = laid_on(art, maps, V, F, cam, log)
    # the joints, in metres
    read = out / "joints.npy"
    if not read.is_file():
        np.save(read, hb.read({"front": m["art"]["front"]}, config.get("motion") or {})["front"])
    P = np.load(read)
    a = np.asarray(Image.open(m["art"]["front"]).convert("RGB")).astype(int)
    on = np.abs(a - np.median(a[:12].reshape(-1, 3), 0)).sum(-1) > 45
    rows = np.nonzero(on.sum(1) > 0.004 * on.shape[1])[0]
    k = float(m["height"]) / (rows[-1] - rows[0] + 1)
    mid = np.mean([P[hb.JOINTS[s + n]][0] for s in "lr" for n in ("sh", "hip")])
    joints = {n: np.mean([[abs(P[hb.JOINTS[s + n]][0] - mid) * k, (rows[-1] - P[hb.JOINTS[s + n]][1]) * k] for s in "lr"], 0) for n in ("eye", "sh", "el", "wr", "hip", "kn", "an")}
    body = dg.Body(m["character"], arm=0)
    bones = lengths(body, joints)
    for name, (want, got) in bones.items():
        if abs(want - got) > 0.05:
            log("[lumina] warning: suit: %s is %.2f m in the drawing and %.2f m on this body: change its proportions" % (name, want, got))
    V = V + [0, 0, float(m.get("back", 0.0))]
    body.D = stance(body, joints, V)
    for q in body.layers:
        q["pos"] = body.move(q["pos"], q["W"])
    plates = [dict(p, on="UpperLeg") if p["on"] == "skirt" else p for p in m["plates"]]
    skin = next(j for j, p in enumerate(plates) if p["on"] == "head")
    for side, p in whole.items():                             # no throat on a collar
        from scipy import ndimage
        f = maps["left" if side == "right" else side][0]
        p["ok"] = p["ok"] & ~ndimage.binary_dilation((f[:, ::-1] if side == "right" else f) == skin, iterations=4)
    S = told_apart(V, F, maps, plates, body, cam)
    F = F[(S[:, -1] > 0.05)[F].any(1)]                        # walls nobody ever sees, such as the hollow of a skirt, are no part of any plate
    pieces = taken_apart(V, F, S[:, :-1], m["plates"], body)
    apart = paint_apart(m, out, pieces, cam, config.get("comfy", ""), log)
    size, done, known = int(m.get("texture", 1536)), {}, {}
    for i, q in enumerate(pieces):
        if q["name"].endswith("_r"):                          # the right is the left's mirror image, paint and all
            a = done[q["name"][:-2] + "_l"]
            pieces[i] = dict(a, name=q["name"], V=a["V"] * [-1, 1, 1], F=a["F"][:, ::-1], baked=dict(a["baked"], tri=a["baked"]["tri"][:, ::-1]))
        else:
            q["baked"] = bake_piece(q, pieces, whole, apart, cam, size, known)
            done[q["name"]] = q
            log("[lumina] suit: %s done" % q["name"])
    worn = [bound(q, body) for q in pieces]
    cloth = next(p for p in m["plates"] if p["on"] == "cloth")
    stuff, dye = cloth_of(whole["back"]["img"], maps["back"][0], [j for j, p in enumerate(m["plates"]) if p["on"] in ("skirt", "cloth")], cam), m.get("under", cloth.get("colour", [40, 44, 40]))
    coat = padding(worn, body, dye, stuff)
    under = underneath(body, dye, pieces, cloth=stuff)
    under["V"] = under_the_guards(under["V"], body)
    if coat:
        under = off_the_trunk(off_the_shoulders(under, body) if any(p["on"] == "UpperArm" for p in m["plates"]) else under, body)
    worn.append(under)
    worn += [coat] if coat else []
    keep = ("head", "neck", "leftEye", "rightEye", "jaw")
    made = dg.write(out / "suit.glb", worn, body, [j for j in body.joints if j not in keep])
    parts = [{"mat": q["name"], "pos": q["V"][q["baked"]["src"]], "tri": q["baked"]["tri"], "uv": q["baked"]["uv"], "img": q["baked"]["atlas"]} for q in pieces]
    sheet = [np.asarray(Image.open(m["art"][s]).convert("RGB").resize((800, 800))) for s in ("front", "side", "back")] + [dh.shaded(parts, cam, y, 800)[0] for y in (0, 90, 180)]
    Image.fromarray(np.concatenate([np.concatenate(sheet[:3], 1), np.concatenate(sheet[3:], 1)], 0)).save(out / "review.png")
    report = {**made, "sculpt": pick, "bones": {n: [round(x, 3) for x in v] for n, v in bones.items()}, "paint_miss": {n: round(p["miss"], 3) for n, p in {**whole, **apart}.items()},
              "needs_review": True, "sculptor": "TripoSG (MIT)", "use": "drawn_garments: [<path to suit.glb>]"}
    (out / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report
