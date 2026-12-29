# SPDX-License-Identifier: MPL-2.0
"""Drawings of an animal or monster -> a painted body with bones, for `lumina-compile creature`.

    lumina-compile draw-creature creature.yaml --out work/skarn --config generators.yaml

    version: 1
    id: skarn
    art: {quarter: art/quarter.png, left: art/front.png, front: art/head_on.png, back: art/behind.png, top: art/above.png}
    words: "a four-legged beast with ..."   # what it is, for the painter
    faces: 40000
    sculpt: 2                               # which try to use; left out: the one whose outline is nearest to the drawing
    mouth: {line: [[62, 496], [196, 472]]}  # look at paint_left_*.png, then write where the lips run, snout to corner: see mouth.py
    length: 2.6                             # metres from nose to tail; or `height`
    glow: [10, 55]                          # colours that shine by themselves, as a range of hue in degrees (0 red, 60 yellow, 280 violet); say how
                                            # bright with `materials: {<id>_hide: {glow_strength: 1.5}}` in the creature recipe
    paintings: {back: 3}                    # which attempt to use, by the number in paint_back_s3.png; left out: the one that covers the shape best
    upright: true                           # two arms, two legs: gets the heroes' joints and rests in a T, so every movement made for a person fits it

`quarter` is what the sculptor sees, and he sees nothing else: it must show length, width and every foot. `left` is the profile looking left (`right` is
its mirror image when nobody drew it), `front` the face, `top` from above with the head at the top of the picture.

1 sculpt (TripoSG)  2 clean: the outer skin only, thinned out  3 bones and weights (SkinTokens)  4 paint, over pictures of the shape itself
Every file stays in the folder; delete one to have it and what follows made again."""
from __future__ import annotations

import io
import json
import shlex
import struct
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import yaml
from PIL import Image

from . import drawn_garment as dg
from . import drawn_hair as dh
from .schemas import ManifestError, plain_name

SIDES = {"left": 90, "right": -90, "front": 0, "back": 180, "top": "top"}
SEEN = {"left": "seen exactly from its side, facing left", "right": "seen exactly from its side, facing right", "front": "seen exactly from the front",
        "back": "seen exactly from behind", "top": "seen exactly from straight above"}
KEYS = {"version", "id", "art", "words", "faces", "sculpt", "length", "height", "seeds", "mouth", "upright", "glow", "paintings", "evened"}


def load(path: str) -> Dict[str, Any]:
    p = Path(path)
    m = yaml.safe_load(p.read_text()) or {}
    if set(m) - KEYS:
        raise ManifestError("draw-creature: unknown %s; known are %s" % (", ".join(sorted(set(m) - KEYS)), ", ".join(sorted(KEYS))))
    art = m.get("art") or {}
    if not m.get("id") or not m.get("words") or not {"quarter", "left"} <= set(art):
        raise ManifestError("draw-creature: `id`, `words`, `art.quarter` and `art.left` are needed")
    plain_name(m["id"], p.name)
    for k, f in art.items():
        if k not in ("quarter", *SIDES):
            raise ManifestError("draw-creature: art.%s is no view; known are quarter, %s" % (k, ", ".join(SIDES)))
        art[k] = str((p.parent / f).resolve())
        if not Path(art[k]).is_file():
            raise ManifestError("draw-creature: there is no %s (art.%s)" % (art[k], k))
    for side, n in (m.get("paintings") or {}).items():
        if side not in SIDES or type(n) is not int or n < 1:
            raise ManifestError("draw-creature: paintings.%s: %r is no attempt; write a side (%s) and the number in its file's name" % (side, n, ", ".join(SIDES)))
    if type(m.setdefault("evened", 0.04)) not in (int, float) or not 0 <= m["evened"] <= 0.1:
        raise ManifestError("draw-creature: evened is how far the light is smoothed over the body, 0 to 0.1 of its size (0.04; 0.01 lets lean muscles and ribs show)")
    if ("length" in m) == ("height" in m):
        raise ManifestError("draw-creature: give its `length` or its `height` in metres")
    return m


def cut_out(img: Image.Image, res: int = 1024) -> Image.Image:
    """The figure alone on nothing, in the middle of a square: the largest thing on the page that is not the page."""
    from scipy import ndimage as nd
    a = np.asarray(img.convert("RGB")).astype(float)
    page = np.median(np.r_[a[:12].reshape(-1, 3), a[-12:].reshape(-1, 3)], 0)
    m = nd.binary_fill_holes(nd.binary_closing(nd.binary_opening(np.linalg.norm(a - page, axis=-1) > 22), iterations=2))
    lab, n = nd.label(m)
    if not n:
        raise ManifestError("draw-creature: nothing is drawn on this page")
    m = lab == np.bincount(lab.ravel())[1:].argmax() + 1
    y, x = np.nonzero(m)
    box = slice(max(y.min() - 4, 0), y.max() + 5), slice(max(x.min() - 4, 0), x.max() + 5)
    im = np.dstack([a.astype(np.uint8), (nd.gaussian_filter(m.astype(float), 0.7) * 255).astype(np.uint8)])[box]
    s = int(max(im.shape[:2]) * 1.15)
    out = np.zeros((s, s, 4), np.uint8)
    out[..., :3] = 255
    i, j = (s - im.shape[0]) // 2, (s - im.shape[1]) // 2
    out[i:i + im.shape[0], j:j + im.shape[1]] = im
    return Image.fromarray(out).resize((res, res), Image.LANCZOS)


def far_run(cfg: Dict[str, Any], send: Sequence[Path], cmd: str, fetch: Sequence[Path], what: str) -> None:
    """A command where the models are, in a folder of its own there or here."""
    host, here = cfg.get("host"), fetch[0].parent.resolve()
    ssh = ["-F", "/dev/null", "-o", "BatchMode=yes"]
    dh.release()

    def run(c, cwd=None):
        r = subprocess.run(c, capture_output=True, text=True, cwd=cwd)
        if r.returncode:
            raise ManifestError("draw-creature: %s failed:\n%s" % (what, "\n".join((r.stderr or r.stdout).strip().splitlines()[-12:])))
    if not host:
        for f in send:                                        # the command looks for them beside itself
            if f.parent.resolve() != here:
                (here / f.name).write_bytes(f.read_bytes())
        return run(["bash", "-c", cmd], cwd=here)
    work = "%s/%s" % (str(cfg.get("workdir") or "/tmp/lumina_creature").rstrip("/"), here.name)
    run(["ssh", *ssh, host, "mkdir -p " + shlex.quote(work)])
    run(["scp", "-q", *ssh, *map(str, send), "%s:%s/" % (host, work)])
    run(["ssh", *ssh, "-n", host, "cd %s && %s" % (shlex.quote(work), cmd)])
    run(["scp", "-q", *ssh, *("%s:%s/%s" % (host, work, f.name) for f in fetch), str(here) + "/"])


def silhouette(V: np.ndarray, F: np.ndarray, yaw, res: int = 256) -> np.ndarray:
    from . import face_portrait as fp
    cam = dg.frame(V)
    s = cam["size"]
    _, pid, _ = fp.raster([{"pos": dh.toward(V, cam, yaw), "tri": F, "uv": np.zeros((len(V), 2))}], (-s / 2, cam["cy"] - s / 2, s), res)
    return pid >= 0


def likeness(V: np.ndarray, F: np.ndarray, art: Dict[str, str]) -> float:
    """How well its outlines cover the drawn ones, box to box, over the views that were drawn."""
    def boxed(m):
        y, x = np.nonzero(m)
        return np.asarray(Image.fromarray(m[y.min():y.max() + 1, x.min():x.max() + 1]).resize((160, 100))).astype(bool)
    got = []
    for side in ("left", "front", "top"):
        if side in art:
            want = np.asarray(cut_out(Image.open(art[side]), 256))[..., 3] > 127
            a, b = boxed(silhouette(V, F, SIDES[side])), boxed(want[::-1, ::-1] if side == "top" else want)
            got.append((a & b).sum() / max((a | b).sum(), 1))
    return float(np.mean(got))


def facing(V: np.ndarray, F: np.ndarray, art: Dict[str, str]) -> Tuple[np.ndarray, float]:
    """The body turned to look along +z, and how well it then fits. A long body is sculpted in profile, an upright one looking at us: only the drawings
    tell which way it came out."""
    turned = [V, V[:, [2, 1, 0]] * [1, 1, -1], V * [-1, 1, -1], V[:, [2, 1, 0]] * [-1, 1, 1]]
    fits = [likeness(v, F, art) for v in turned]
    best = max(range(4), key=lambda i: fits[i])
    return turned[best], fits[best]


def outer_skin(V: np.ndarray, F: np.ndarray, faces: int) -> Tuple[np.ndarray, np.ndarray]:
    """What the sculptor hands over is the body, crumbs, and often a second skin round it: a crust of little steps where the space he had worked out
    ends. Of the pieces that are as large as the whole, the body is the smooth one."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    _, first, same = np.unique(np.round(V, 6), axis=0, return_index=True, return_inverse=True)
    V, F = V[first], same.reshape(-1)[F]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
    e = np.r_[F[:, :2], F[:, 1:]]
    n, lab = connected_components(sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (len(V), len(V))), directed=False)
    of = lab[F[:, 0]]
    n_ = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    area = np.linalg.norm(n_, axis=1)
    n_ /= area[:, None] + 1e-12
    room, rough = {}, {}
    for k in np.unique(of):
        f = np.nonzero(of == k)[0]
        room[k] = float(np.prod(np.ptp(V[lab == k], axis=0) + 1e-6))
        if len(f) > 1000:                                     # how far neighbours lean from each other, over the edges they share
            e = np.sort(np.r_[F[f][:, :2], F[f][:, 1:], F[f][:, [2, 0]]], 1)
            order = np.lexsort((e[:, 1], e[:, 0]))
            who = np.tile(f, 3)[order]
            same_ = np.nonzero((np.diff(e[order], axis=0) == 0).all(1))[0]
            rough[k] = float(1 - (n_[who[same_]] * n_[who[same_ + 1]]).sum(1).mean())
    whole = max(room.values())
    best = min((k for k in rough if room[k] > 0.6 * whole), key=rough.get)
    keep = F[of == best]
    used, tri = np.unique(keep, return_inverse=True)
    V, F = V[used], tri.reshape(-1, 3)
    if np.einsum("ij,ij->i", V[F[:, 0]], np.cross(V[F[:, 1]], V[F[:, 2]])).sum() < 0:
        F = F[:, ::-1]
    return V, F


def read_rig(path: Path) -> Dict[str, Any]:
    """Bones, their places and the weights of a rigged .glb."""
    b = path.read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    j, B = json.loads(b[20:20 + n]), b[28 + n:]

    def acc(i):
        a = j["accessors"][i]
        v = j["bufferViews"][a["bufferView"]]
        t = {5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "u1"}[a["componentType"]]
        c = {"SCALAR": 1, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
        return np.frombuffer(B, t, a["count"] * c, v.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, c)
    skin, prim = j["skins"][0], next(p for m in j["meshes"] for p in m["primitives"])
    joints = skin["joints"]
    inv = acc(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1).astype(float)
    at = {n_: i for i, n_ in enumerate(joints)}
    parent = [-1] * len(joints)
    for i, node in enumerate(j["nodes"]):
        for c in node.get("children", []):
            if i in at and c in at:
                parent[at[c]] = at[i]
    ids, w = acc(prim["attributes"]["JOINTS_0"]).astype(int), acc(prim["attributes"]["WEIGHTS_0"]).astype(float)
    P = acc(prim["attributes"]["POSITION"]).astype(float)
    W = np.zeros((len(P), len(joints)))
    np.add.at(W, (np.repeat(np.arange(len(P)), ids.shape[1]), ids.ravel()), w.ravel())
    return {"names": [j["nodes"][n_].get("name", "bone_%d" % i) for i, n_ in enumerate(joints)], "parent": parent, "rest": np.linalg.inv(inv)[:, :3, 3], "V": P, "W": W}


def tail_on_the_hips(rest: np.ndarray, parent: Sequence[int]) -> List[int]:
    """Parents with a tail hung on the joint the legs meet at.

    The rig model hangs the tail there or one joint above it, from one sculpt to the next. Above it, nobody looks for a tail."""
    parent = list(parent)
    kids = lambda j: [k for k, p in enumerate(parent) if p == j]
    up = lambda j: [j] + (up(parent[j]) if parent[j] >= 0 else [])
    deep = lambda j: 1 + max([deep(k) for k in kids(j)] or [0])
    y = np.asarray(rest)[:, 1]
    feet = [j for j in range(len(parent)) if not kids(j) and y[j] < y.min() + 0.12 * np.ptp(y)]
    if len(feet) < 2:
        return parent
    shared = set(up(feet[0])).intersection(*(up(f) for f in feet[1:]))
    way = next(up(j) for j in up(feet[0]) if j in shared)
    hips = way[0]
    for below, above in zip(way, way[1:]):
        for k in kids(above):
            if k != below and deep(k) >= 3:
                parent[k] = hips
    return parent


def near_only(W: np.ndarray, V: np.ndarray, rest: np.ndarray, parent: Sequence[int]) -> Tuple[np.ndarray, float]:
    """A bone moves only skin that lies near it. The rigger sometimes gives a tail tip a tenth of a hind leg: nobody sees it until the tail swings.
    Returns the weights and the share of them that was taken away."""
    size = float(np.ptp(V, axis=0).max())
    far = np.full(W.shape, np.inf)
    for j in range(len(rest)):
        ends = [rest[k] for k, p in enumerate(parent) if p == j] or [rest[j] + 0.6 * (rest[j] - rest[parent[j]] if parent[j] >= 0 else 0)]      # the last bone goes on a little
        for e in ends:
            d = e - rest[j]
            t = np.clip((V - rest[j]) @ d / max(d @ d, 1e-12), 0, 1)
            far[:, j] = np.minimum(far[:, j], np.linalg.norm(V - rest[j] - t[:, None] * d, axis=1))
    least = far.min(1, keepdims=True)
    keep = 1 - np.clip((far - (2.0 * least + 0.03 * size)) / (0.04 * size), 0, 1)      # fades out, so no edge appears where a bone's reach ends
    out = W * keep
    lost = float((W.sum() - out.sum()) / max(W.sum(), 1e-9))
    none = out.sum(1) < 1e-4
    out[none] = np.eye(W.shape[1])[far[none].argmin(1)]
    return out / out.sum(1, keepdims=True), lost


def fit_rig(rig: Dict[str, Any], V: np.ndarray, F: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The rig moved onto `V` (it comes back in a box of its own size): bone places, and weights evened out over the skin."""
    from scipy.spatial import cKDTree
    a, b = rig["V"], V
    k = float(np.ptp(b, axis=0).max() / np.ptp(a, axis=0).max())
    move = (b.max(0) + b.min(0)) / 2 - (a.max(0) + a.min(0)) / 2 * k
    d, i = cKDTree(a * k + move).query(b, k=3)
    g = 1 / (d + 1e-6)
    W = (rig["W"][i] * g[..., None]).sum(1) / g.sum(1, keepdims=True)
    A, deg = dh.neighbours(F, len(V))
    rest = rig["rest"] * k + move
    W, lost = near_only(W / np.maximum(W.sum(1, keepdims=True), 1e-9), V, rest, rig["parent"])
    rig["strays"] = lost
    W = dg.spread(A, deg, W, 2)
    return rest, W / np.maximum(W.sum(1, keepdims=True), 1e-9)


def as_light_as(picture: np.ndarray, painted: Dict[str, Dict[str, Any]], art: Dict[str, str]) -> np.ndarray:
    """The skin's picture with the drawings' own tones: over a grey model the painter comes out up to twice as dark."""
    grey, steps = np.array([0.2126, 0.7152, 0.0722]), np.linspace(2, 98, 25)

    def tones(images):
        return np.percentile(np.concatenate([(a[on] @ grey) for a, on in images]), steps)
    drawn = []
    for f in {str(v) for v in art.values()}:
        a = np.asarray(Image.open(f).convert("RGB").resize((512, 512))).astype(float)
        drawn.append((a, np.abs(a - np.median(a[:15].reshape(-1, 3), 0)).max(-1) > 26))
    have, want = tones([(p["img"][..., :3].astype(float), p["ok"]) for p in painted.values()]), tones(drawn)
    gain = np.clip(want / np.maximum(have, 1), 0.8, 2.2)
    a = picture[..., :3].astype(float)
    out = picture.copy()
    out[..., :3] = np.clip(a * np.interp(a @ grey, np.maximum.accumulate(have), gain)[..., None], 0, 255).astype(np.uint8)
    return out


GLOW_ALPHA = 0.75                                             # how far a shining spot's alpha goes down; never to nothing, or shrinking the picture loses its colour


def shining(picture: np.ndarray, hue: Sequence[float]) -> np.ndarray:
    """RGBA: what lies in this range of hue, strong and bright, is written into the alpha channel (the cel shader's `glow_strength`)."""
    from scipy import ndimage
    a = picture[..., :3].astype(float) / 255
    top, low = a.max(-1), a.min(-1)
    d = np.maximum(top - low, 1e-6)
    h = np.where(top == a[..., 0], (a[..., 1] - a[..., 2]) / d % 6, np.where(top == a[..., 1], (a[..., 2] - a[..., 0]) / d + 2, (a[..., 0] - a[..., 1]) / d + 4)) * 60
    inside = (h >= hue[0]) & (h <= hue[1])
    m = inside * np.clip((d / np.maximum(top, 1e-6) - 0.45) / 0.25, 0, 1) * np.clip((top - 0.45) / 0.25, 0, 1)
    m = ndimage.gaussian_filter(m, 0.7)
    return np.dstack([picture[..., :3], np.round(255 * (1 - GLOW_ALPHA * m)).astype(np.uint8)])


def person_joints(rest: np.ndarray, parent: Sequence[int]) -> Dict[str, int]:
    """Which joint of a found skeleton is which joint of a person. +x is its left. A tail or wings stay what they are."""
    kids = [[k for k, p in enumerate(parent) if p == j] for j in range(len(parent))]

    def below(j):
        return [j] + [x for k in kids[j] for x in below(k)]

    def chain(j):                                             # on until it branches: fingers are nobody's elbow
        out = [j]
        while len(kids[out[-1]]) == 1:
            out.append(kids[out[-1]][0])
        return out

    def fail(what):
        raise ManifestError("draw-creature: `upright` needs two arms, two legs and a head, but %s" % what)
    root = next(j for j, p in enumerate(parent) if p < 0)
    height = float(np.ptp(rest[:, 1]))
    up = max(kids[root], key=lambda k: rest[below(k), 1].max(), default=None)
    legs = sorted((k for k in kids[root] if k != up and rest[below(k), 1].min() < rest[root, 1] - 0.25 * height), key=lambda k: -abs(rest[k, 0]))[:2]
    if up is None or len(legs) != 2 or rest[legs[0], 0] * rest[legs[1], 0] >= 0:
        fail("its hips have no leg on each side")
    spine = [up]
    while len(kids[spine[-1]]) == 1:
        spine.append(kids[spine[-1]][0])
    arms = sorted(kids[spine[-1]], key=lambda k: -max(abs(rest[below(k), 0])))[:2]
    necks = [k for k in kids[spine[-1]] if k not in arms]
    if len(arms) != 2 or not necks or rest[arms[0], 0] * rest[arms[1], 0] >= 0:
        fail("its chest does not carry an arm on each side and a neck")
    out = {"hips": root}
    names = {1: ["chest"], 2: ["spine", "chest"]}.get(len(spine), ["spine", "chest", "upperChest"])
    out.update(zip(names, spine if len(spine) < 4 else [spine[0], spine[len(spine) // 2], spine[-1]]))
    neck = chain(max(necks, key=lambda k: rest[below(k), 1].max()))
    out.update({"neck": neck[0], "head": neck[min(len(neck) - 1, 1)]} if len(neck) > 1 else {"head": neck[0]})
    for first in arms:
        c, side = chain(first), "left" if rest[below(first), 0].mean() > 0 else "right"
        if len(c) < 3:
            fail("its %s arm has no elbow" % side)
        out.update({side + n: j for n, j in zip(["Shoulder", "UpperArm", "LowerArm", "Hand"][-4 if len(c) > 3 else -3:], c)})
    for first in legs:
        c, side = chain(first), "left" if rest[first, 0] > 0 else "right"
        if len(c) < 3:
            fail("its %s leg has no knee" % side)
        out.update({side + n: j for n, j in zip(["UpperLeg", "LowerLeg", "Foot", "Toes"], c)})
    return out


def in_a_t(V: np.ndarray, W: np.ndarray, rest: np.ndarray, parent: Sequence[int], who: Dict[str, int]) -> Tuple[np.ndarray, np.ndarray]:
    """Skin and joints with the arms straight out to the sides and the legs straight down, standing on the floor with the hips over the origin: how movements for people count angles."""
    turn, new = [np.eye(3)] * len(rest), rest.copy()

    def onto(a, b):
        a, b = a / np.linalg.norm(a), np.asarray(b, float)
        c, v = float(a @ b), np.cross(a, b)
        K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        return np.eye(3) + K + K @ K / (1 + c)
    for side, x in (("left", 1), ("right", -1)):
        for a, b, way in (("UpperArm", "LowerArm", (x, 0, 0)), ("LowerArm", "Hand", (x, 0, 0)), ("UpperLeg", "LowerLeg", (0, -1, 0)), ("LowerLeg", "Foot", (0, -1, 0))):
            turn[who[side + a]] = onto(rest[who[side + b]] - rest[who[side + a]], way)
        turn[who[side + "Hand"]] = turn[who[side + "LowerArm"]]
    named = set(who.values())
    order = []
    while len(order) < len(rest):
        order += [j for j, p in enumerate(parent) if j not in order and (p < 0 or p in order)]
    for j in order:
        p = parent[j]
        if p >= 0:
            new[j] = new[p] + turn[p] @ (rest[j] - rest[p])
            if j not in named:
                turn[j] = turn[p]
    out = sum(W[:, j, None] * ((V - rest[j]) @ turn[j].T + new[j]) for j in range(len(rest)))
    hips = new[who["hips"]]                                   # over the point it turns about: 25 cm beside it, a monster that turns round steps aside
    at = np.array([hips[0], out[:, 1].min(), hips[2]])
    return out - at, new - at


def paint(out: Path, m: Dict[str, Any], V: np.ndarray, F: np.ndarray, cam, comfy_url: str, seeds: int, log: Callable[[str], None]) -> Dict[str, Dict[str, Any]]:
    from scipy import ndimage
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    comfy, made, art = None, {}, m["art"]
    # shown a drawing from the very same side, the painter traces that drawing and forgets the shape. From another side there is nothing to trace
    quarter = Image.open(art["quarter"]).convert("RGB")
    face = Image.open(art["front"]).convert("RGB") if "front" in art else quarter
    like = {"left": face, "right": face, "front": quarter, "back": quarter, "top": quarter}
    clay = {"mat": "clay", "pos": V, "tri": F, "uv": np.zeros((len(V), 2)), "rgb": (150, 150, 150)}
    for side, yaw in SIDES.items():
        P = dh.toward(V, cam, yaw)                            # as large in the picture as it goes: a face of eighty pixels gets no eyes
        view = dict(cam, size=float(np.ptp(P[:, :2], axis=0).max() * 1.12))
        if side != "top":
            view["cy"] = float((P[:, 1].max() + P[:, 1].min()) / 2)
        guide, on = dh.shaded([clay], view, yaw, dh.RES)
        at = out / ("shape_%s.png" % side)
        fresh = not at.is_file() or not np.array_equal(np.asarray(Image.open(at).convert("RGB")), guide)
        Image.fromarray(guide).save(at)
        chosen = (m.get("paintings") or {}).get(side)
        for seed in [chosen] if chosen else [s for s in range(1, seeds + 6) if s != 2]:     # seed 2 is grainy again and again
            if side in made and seed > seeds and made[side]["fits"] >= (0.9 if seed < seeds + 3 else 0.85):     # two more tries for a good one, then good enough
                break
            f = out / ("paint_%s_s%d.png" % (side, seed))
            if fresh or not f.is_file():
                comfy = comfy or Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
                buf = io.BytesIO()
                like.get(side, like["left"]).save(buf, "PNG")
                ref, g = comfy.upload_image(buf.getvalue(), "lumina_%s_like_%s.png" % (m["id"], side)), comfy.upload_image(at.read_bytes(), "lumina_%s_shape_%s.png" % (m["id"], side))
                words = ("Edit picture 1: it is an unpainted grey 3D model of %s, %s. Paint it with the colours, markings and materials of the same creature in picture 2, which shows it from another side. Keep the outline, size, position and every "
                         "plate, claw and fold exactly as in picture 1. Anime game monster texture, flat even light, soft shadows only in the creases, crisp detail, plain light grey background." % (str(m["words"]).rstrip(". "), SEEN[side]))
                wf = workflow({"comfy": DEFAULTS["comfy"]}, g, seed, words, "changed shape, changed pose, person, clothes, text, cropped, cast shadow")
                wf["9"] = {"class_type": "LoadImage", "inputs": {"image": ref}}
                wf["4"]["inputs"]["images.image_2"] = ["9", 0]
                f.write_bytes(comfy.run(wf)[0])
                log("[lumina] creature: painted %s, attempt %d" % (side, seed))
            raw = np.asarray(Image.open(f).convert("RGB").resize((dh.RES, dh.RES), Image.LANCZOS))
            fits = dg.covers(raw, on)
            img, drawn, miss = dg.line_up(raw, on)
            if side not in made or fits > made[side]["fits"]:
                stray = ndimage.binary_opening(on & ~drawn, iterations=3)
                made[side] = {"img": img, "ok": ndimage.binary_erosion(on, iterations=3) & ~ndimage.binary_dilation(stray, iterations=4), "miss": float(miss), "fits": fits, "seed": seed, "on": on, "cam": view}
        if made[side]["fits"] < 0.85:
            log("[lumina] warning: creature: the best painting from %s covers only %.0f%% of its shape; look at paint_%s_*.png" % (side, 100 * made[side]["fits"], side))
    if comfy is not None:
        comfy.free()
    return made


def write(path: Path, name: str, V: np.ndarray, F: np.ndarray, W: np.ndarray, rig: Dict[str, Any], rest: np.ndarray, baked: Dict[str, Any], lips: Optional[np.ndarray] = None, teeth: int = 7, evened: float = 0.04) -> None:
    from .gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
    from .mouth import open_mouth
    b, src = GlbBuilder(), baked["src"]
    N = dg.light_normals(V, F, evened * float(np.ptp(V, axis=0).max()))[src]
    names, parent, rest = list(rig["names"]), list(rig["parent"]), np.asarray(rest)
    parts = [{"name": name + "_hide", "V": V[src], "N": N, "uv": baked["uv"], "W": W[src], "F": baked["tri"], "img": baked["atlas"]}]
    if lips is not None:
        near = (V[:, 2] > lips[0, 0]) & (V[:, 1] > np.interp(V[:, 2], lips[:, 0], lips[:, 1]))
        head = int(W[near].sum(0).argmax())
        m = open_mouth(np.c_[V[src]], np.c_[baked["uv"], N], W[src], baked["tri"], lips, head, teeth)
        parts[0].update(V=m["V"], uv=m["uv"][:, :2], N=m["uv"][:, 2:], W=m["W"], F=m["F"])
        q = m["inside"]
        parts.append({"name": name + "_mouth", "V": q["V"], "N": dh.vertex_normals(q["V"], q["F"]), "uv": q["uv"], "W": np.eye(m["W"].shape[1])[q["bone"]], "F": q["F"], "img": q["picture"]})
        names, parent, rest = names + ["jaw"], parent + [head], np.r_[rest, m["hinge"][None]]
    meshes, images, textures, materials = [], [], [], []
    for p in parts:
        top = np.argsort(-p["W"], 1)[:, :4]
        w = np.take_along_axis(p["W"], top, 1)
        w /= np.maximum(w.sum(1, keepdims=True), 1e-9)
        nn = p["N"] / (np.linalg.norm(p["N"], axis=1, keepdims=True) + 1e-9)
        attrs = {"POSITION": b.add_accessor(p["V"].astype(np.float32), ARRAY_BUFFER, with_bounds=True), "NORMAL": b.add_accessor(nn.astype(np.float32), ARRAY_BUFFER),
                 "TEXCOORD_0": b.add_accessor(p["uv"].astype(np.float32), ARRAY_BUFFER), "JOINTS_0": b.add_accessor(top.astype(np.uint16), ARRAY_BUFFER), "WEIGHTS_0": b.add_accessor(w.astype(np.float32), ARRAY_BUFFER)}
        buf = io.BytesIO()
        Image.fromarray(p["img"]).save(buf, "PNG")
        images.append({"name": p["name"], "bufferView": b.add_bytes(buf.getvalue()), "mimeType": "image/png"})
        textures.append({"source": len(images) - 1, "sampler": 0})
        materials.append({"name": p["name"], "pbrMetallicRoughness": {"baseColorTexture": {"index": len(textures) - 1}, "metallicFactor": 0, "roughnessFactor": 1}})
        meshes.append({"name": p["name"], "primitives": [{"attributes": attrs, "material": len(materials) - 1, "indices": b.add_accessor(p["F"].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER)}]})
    nodes = []
    for i, n in enumerate(names):
        p = parent[i]
        nodes.append({"name": n, "translation": [float(x) for x in rest[i] - (rest[p] if p >= 0 else 0)]})
    for i in range(len(nodes)):
        kids = [k for k, p in enumerate(parent) if p == i]
        if kids:
            nodes[i]["children"] = kids
    ibm = np.tile(np.eye(4), (len(nodes), 1, 1))
    ibm[:, 3, :3] = -rest
    skin = b.add_accessor(ibm.reshape(-1, 16).astype(np.float32), type_override="MAT4")
    joints = list(range(len(nodes)))
    top_nodes = [i for i, p in enumerate(parent) if p < 0]
    for k, mesh in enumerate(meshes):
        top_nodes.append(len(nodes))
        nodes.append({"name": mesh["name"], "mesh": k, "skin": 0})
    path.write_bytes(b.finish({"asset": {"version": "2.0", "generator": "lumina draw-creature"}, "scene": 0, "scenes": [{"nodes": top_nodes}], "nodes": nodes, "meshes": meshes,
                               "skins": [{"joints": joints, "inverseBindMatrices": skin}], "images": images, "samplers": [{}], "textures": textures, "materials": materials}))


def draw_creature(recipe: str, out_dir: str, config: Dict[str, Any], log: Callable[[str], None] = print) -> Dict[str, Any]:
    m, out = load(recipe), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    mesh_cfg, rig_cfg = config.get("mesh") or {}, config.get("rig") or {}
    seeds, faces = int(m.get("seeds", 4)), int(m.get("faces", 40000))
    # 1 sculpt
    figure = out / "figure.png"
    if not figure.is_file():
        cut_out(Image.open(m["art"]["quarter"])).save(figure)
    tries = [out / ("sculpt_%d.npz" % s) for s in range(1, seeds + 1)]
    todo = [t for t in tries if not t.is_file()]
    if todo:
        if not all(mesh_cfg.get(k) for k in ("python", "model_root", "weights")):
            raise ManifestError("draw-creature: the generators file needs `mesh:` with python, model_root and weights")
        (out / "sculpt_job.json").write_text(json.dumps({"model_root": mesh_cfg["model_root"], "weights": mesh_cfg["weights"], "faces": 300000,
                                                         "items": [{"image": "figure.png", "seed": int(t.stem.split("_")[1]), "out": t.name} for t in todo]}))
        worker = Path(__file__).parent / "forge/workers/triposg_worker.py"
        log("[lumina] creature: sculpting %d tries" % len(todo))
        far_run(mesh_cfg, [figure, out / "sculpt_job.json", worker], "%s triposg_worker.py sculpt_job.json" % shlex.quote(mesh_cfg["python"]), todo, "the sculptor")
    # 2 clean, and which try
    bodies, scores = {}, {}
    for t in tries:
        s = int(t.stem.split("_")[1])
        if m.get("sculpt") in (None, s):
            z = np.load(t)
            V, F = outer_skin(z["v"].astype(float), z["f"].astype(int), faces)
            V = V[:, [2, 1, 0]] * [1, 1, -1]                  # the sculptor's left-looking profile, turned to look along +z
            V, scores[s] = facing(V, F, m["art"])
            bodies[s] = (V, F)
            log("[lumina] creature: try %d covers %.0f%% of the drawn outlines" % (s, 100 * scores[s]))
    pick = max(scores, key=scores.get)
    V, F = bodies[pick]
    k = float(m["length"] / np.ptp(V[:, 2])) if "length" in m else float(m["height"] / np.ptp(V[:, 1]))
    lo, hi = V.min(0), V.max(0)
    V = (V - [(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]) * k
    body = out / "body.npz"
    stamp = "%d %d %.5f" % (pick, faces, k)
    if not (body.is_file() and str(np.load(body)["stamp"]) == stamp):
        np.savez(out / "thin_job.npz", v=V, f=F, faces=faces)
        (out / "thin.py").write_text("import numpy as np, fast_simplification as fs\nz = np.load('thin_job.npz')\nv, f = fs.simplify(z['v'].astype('f4'), z['f'].astype('i4'), target_count=min(int(z['faces']), len(z['f']) - 1))\nnp.savez('thin_out.npz', v=v, f=f)\n")
        far_run(mesh_cfg, [out / "thin_job.npz", out / "thin.py"], "%s thin.py" % shlex.quote(mesh_cfg["python"]), [out / "thin_out.npz"], "thinning the mesh")
        z = np.load(out / "thin_out.npz")
        np.savez(body, v=z["v"], f=z["f"], stamp=stamp)
        for f in out.glob("rig.glb"):
            f.unlink()
    z = np.load(body)
    V, F = z["v"].astype(float), z["f"].astype(int)
    # 3 bones
    rig_file = out / "rig.glb"
    if not rig_file.is_file():
        if not all(rig_cfg.get(k_) for k_ in ("python", "code")):
            raise ManifestError("draw-creature: the generators file needs `rig:` with python and code (SkinTokens)")
        bare(out / "bare.glb", V, F)
        log("[lumina] creature: finding its bones")
        q = shlex.quote
        far_run(rig_cfg, [out / "bare.glb"], 'W="$PWD" && cd %s && %s demo.py --input "$W/bare.glb" --output "$W/rig.glb"' % (q(rig_cfg["code"]), q(rig_cfg["python"])), [rig_file], "the rigger")
    rig = read_rig(rig_file)
    rest, W = fit_rig(rig, V, F)
    if not m.get("upright"):
        rig["parent"] = tail_on_the_hips(rest, rig["parent"])
    if rig["strays"] > 0.002:
        log("[lumina] creature: %.1f%% of the weights belonged to bones far away and were taken off" % (100 * rig["strays"]))
    # 4 paint
    cam = dg.frame(V)
    painted = paint(out, m, V, F, cam, config.get("comfy", ""), 1, log)
    baked = dg.bake(V, F, painted, cam, SIDES)
    baked["atlas"] = as_light_as(baked["atlas"], painted, m["art"])
    Image.fromarray(baked["atlas"]).save(out / "atlas.png")
    mouth = m.get("mouth") or {}
    lines = None
    if mouth:
        from .mouth import lips
        if len(mouth.get("line") or []) < 2:
            raise ManifestError("draw-creature: `mouth` needs a `line` of two points or more, read off paint_left_*.png")
        lines = lips(mouth["line"], painted["left"]["cam"])
    else:
        log("[lumina] creature: its mouth stays shut: `mouth: {line: ...}` in the recipe opens it")
    seen = baked["atlas"]
    if m.get("glow"):
        baked["atlas"] = shining(seen, m["glow"])
    stands, joints = V, rest
    if m.get("upright"):
        who = person_joints(rest, rig["parent"])
        stands, joints = in_a_t(V, W, rest, rig["parent"], who)
        rig["names"] = [next((n for n, k in who.items() if k == j), name) for j, name in enumerate(rig["names"])]
    write(out / ("%s.glb" % m["id"]), m["id"], stands, F, W, rig, joints, baked, lines, int(mouth.get("teeth", 7)), float(m["evened"]))
    # look
    prim = {"mat": "skin", "pos": V[baked["src"]], "tri": baked["tri"], "uv": baked["uv"], "img": seen}
    shots = [np.asarray(Image.open(m["art"]["quarter"]).convert("RGB").resize((600, 600)))] + [dh.shaded([prim], cam, y, 600)[0] for y in (45, 90, -90, 0, 180, "top", -135)]
    page = np.concatenate([np.concatenate(shots[:4], 1), np.concatenate(shots[4:], 1)], 0)
    Image.fromarray(page).save(out / "review.png")
    rep = {"id": m["id"], "sculpt": pick, "outline": {str(s): round(v, 3) for s, v in scores.items()}, "triangles": len(F), "bones": len(rig["names"]),
           "paint": {s: {"seed": p["seed"], "fits": round(p["fits"], 3)} for s, p in painted.items()}, "size_m": [round(float(x), 3) for x in np.ptp(V, axis=0)],
           "use": "base_rig: %s in a creature recipe" % (out / ("%s.glb" % m["id"])), "look_at": str(out / "review.png")}
    (out / "report.json").write_text(json.dumps(rep, indent=1, sort_keys=True))
    return rep


def bare(path: Path, V: np.ndarray, F: np.ndarray) -> None:
    from .gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
    b = GlbBuilder()
    prim = {"attributes": {"POSITION": b.add_accessor(V.astype(np.float32), ARRAY_BUFFER, with_bounds=True), "NORMAL": b.add_accessor(dh.vertex_normals(V, F).astype(np.float32), ARRAY_BUFFER)},
            "indices": b.add_accessor(F.reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER)}
    path.write_bytes(b.finish({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "body", "mesh": 0}], "meshes": [{"primitives": [prim]}]}))
