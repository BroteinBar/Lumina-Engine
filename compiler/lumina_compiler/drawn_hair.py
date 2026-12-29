# SPDX-License-Identifier: MPL-2.0
"""Hair from a character's drawing, fitted to that character's own head.

    lumina-compile draw-hair --character BUNDLE --portrait ART --hair "short black hair swept back"
        --length short|long --config generators.yaml --out DIR [--lora NAME --trigger WORDS]

BUNDLE is the compiled character with its hair hidden. The steps, each kept in DIR so a run can resume:

1. guides   bald front, three-quarter, side and back views of the character's own head, from a known camera
2. drawings a local image model draws the hair onto the guides, so it comes back lined up with the head
3. masks    the figure and its hair are cut out of the drawings
4. meshes   an MIT-licensed image-to-3D model (TripoSG) sculpts the bust from the front drawing
5. fit      each mesh is placed by matching the drawn outlines; the best score wins
6. hair     the hair is cut out along the creases where it meets skin, kept clear of head and clothes, given a
            scalp under it, painted by the image model over pictures of itself, and, when long, hung on spring chains
7. bundle   an attachment for the `hair` slot, plus review.png and report.json

The scores measure fit, not taste: report.json says `needs_review: true` until somebody has looked at review.png.
"""
from __future__ import annotations

import io
import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import yaml
from PIL import Image

from . import face_portrait as fp
from .gltf_io import encode_glb
from .schemas import ManifestError

RES = 1024
VIEWS = {"front": 0, "left34": 45, "left": 90, "right": -90, "back": 180}
FACING = {"front": "seen straight from the front", "left34": "in three-quarter view facing left",
          "left": "in exact side profile, facing left", "right": "in exact side profile, facing right", "back": "seen straight from behind, no face visible"}
FRAME = {"short": (1.9, 0.0), "long": (2.7, 0.10)}          # picture height in head heights, metres lower
CHARTS = ("front", "left", "back", "right")
PAINT = {**{v: VIEWS[v] for v in CHARTS}, "top": "top"}       # the finished hair is painted from these sides
GENERATORS = """comfy: http://127.0.0.1:8188        # ComfyUI with Qwen-Image 2.1
mesh:
  host: gpu-box                      # leave out to run on this machine
  python: /path/to/venv/bin/python   # has TripoSG's requirements
  model_root: /path/to/TripoSG
  weights: /path/to/triposg-weights
  workdir: /tmp/lumina_hair
face:                                # reads the features of a drawn face
  python: /path/to/venv/bin/python   # has rtmlib
  models: /path/to/checkpoints       # yolox_m*.onnx and rtmw*384x288*.onnx
"""


# ------------------------------------------------------------------------------------------- views

def turn(P: np.ndarray, yaw) -> np.ndarray:
    if yaw == "top":                                          # from above, the face towards the bottom of the picture
        return np.c_[P[:, 0], -P[:, 2], P[:, 1]]
    a = np.radians(yaw)
    c, s = np.cos(a), np.sin(a)
    return np.c_[P[:, 0] * c - P[:, 2] * s, P[:, 1], P[:, 0] * s + P[:, 2] * c]


def toward(P: np.ndarray, cam: Dict[str, float], yaw) -> np.ndarray:
    """Points as this view's camera sees them: right, up, nearer."""
    return turn(P - [0, 0, cam["cz"]], yaw) + ([0, cam["cy"], 0] if yaw == "top" else [0, 0, 0])


def camera(b: "fp.Bundle", length: str) -> Dict[str, float]:
    skin = next(p for p in b.prims if fp.is_skin(p["mat"]))
    lo, hi = skin["pos"].min(0), skin["pos"].max(0)
    zoom, drop = FRAME[length]
    return {"size": float((hi[1] - lo[1]) * zoom), "cy": float((lo[1] + hi[1]) / 2 + 0.01 - drop),
            "cz": float((lo[2] + hi[2]) / 2 - 0.012), "chin": float(lo[1])}


def pixels(P: np.ndarray, cam: Dict[str, float], yaw: float, res: int = RES) -> np.ndarray:
    q = toward(P, cam, yaw)
    s = cam["size"]
    return np.c_[(q[:, 0] + s / 2) / s * res, (cam["cy"] + s / 2 - q[:, 1]) / s * res]


def rounded(pos: np.ndarray, tri: np.ndarray, crease: float = 50.0) -> np.ndarray:
    """A direction for each corner of each triangle, (n, 3, 3), turned toward the viewer (+z): the mean of the triangles round that point, as a game lights them.
    Triangles that meet at more than `crease` degrees keep their edge."""
    from scipy import sparse
    flat = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    size = np.linalg.norm(flat, axis=1)
    unit = flat / np.maximum(size, 1e-15)[:, None]
    _, spot = np.unique(np.round(pos, 5), axis=0, return_inverse=True)       # a seam in the painting is no edge in the shape
    n = len(tri)
    touch = sparse.csr_matrix((np.ones(3 * n), (np.arange(3 * n), spot.reshape(-1)[tri].reshape(-1))))
    pair = (touch @ touch.T).tocoo()
    corner, face = pair.row, pair.col // 3
    near = (unit[corner // 3] * unit[face]).sum(1) > np.cos(np.radians(crease))
    out = np.stack([np.bincount(corner[near], (flat[face, k])[near], 3 * n) for k in range(3)], 1)
    long = np.linalg.norm(out, axis=1, keepdims=True)
    out = np.where(long > 1e-15, out / np.maximum(long, 1e-15), np.repeat(unit, 3, 0))
    return out.reshape(n, 3, 3) * np.where(flat[:, 2] < 0, -1.0, 1.0)[:, None, None]


def shaded(prims: List[Dict[str, Any]], cam: Dict[str, float], yaw: float, res: int, smooth: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """A lit picture of textured triangles: (rgb, covered). `smooth` lights them as a game does, for pictures a person judges a shape by; without it every triangle
    shows, and the pictures drawn from such guides stay what they were."""
    from scipy import ndimage
    s = cam["size"]
    drawn = [dict(p, pos=toward(p["pos"], cam, yaw)) for p in prims]
    if smooth:
        for p in drawn:
            t = np.asarray(p["tri"]).reshape(-1, 3)
            if len(t):
                p.update(pos=p["pos"][t].reshape(-1, 3), uv=np.concatenate([np.asarray(p["uv"], float)[t].reshape(-1, np.shape(p["uv"])[1])[:, :2], rounded(p["pos"], t).reshape(-1, 3)], 1),
                         tri=np.arange(3 * len(t)).reshape(-1, 3))
    z, pid, uv = fp.raster(drawn, (-s / 2, cam["cy"] - s / 2, s), res)
    on = pid >= 0
    out = np.full((res, res, 3), 238.0)
    if not on.any():
        return out.astype(np.uint8), on
    gy, gx = np.gradient(ndimage.gaussian_filter(np.where(on, z, z[on].min()), 1.5))
    n = np.dstack([-gx, gy, np.full_like(gx, s / res)])
    if smooth:
        n = np.where(on[..., None], uv[..., 2:5], n)
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)
    lit = np.clip(0.62 + 0.5 * (n @ np.array([0.3, 0.5, 0.8])), 0.55, 1.08)
    for k, p in enumerate(drawn):
        m = pid == k
        if m.any():
            if p.get("img") is None:
                out[m] = np.asarray(p.get("rgb", (150, 150, 150))) * lit[m][:, None]
                continue
            h, w = p["img"].shape[:2]
            q = uv[m]
            out[m] = p["img"][np.clip((q[:, 1] * h).astype(int), 0, h - 1), np.clip((q[:, 0] * w).astype(int), 0, w - 1), :3] * lit[m][:, None]
    out[on ^ ndimage.binary_erosion(on, iterations=max(1, res // 340))] = 40
    return np.clip(out, 0, 255).astype(np.uint8), on


def unlit(prims: List[Dict[str, Any]], cam: Dict[str, float], yaw, res: int) -> Tuple[np.ndarray, np.ndarray]:
    """Which part each pixel shows (-1: none), and the paint there without any light."""
    s = cam["size"]
    drawn = [dict(p, pos=toward(p["pos"], cam, yaw)) for p in prims]
    _, pid, uv = fp.raster(drawn, (-s / 2, cam["cy"] - s / 2, s), res)
    out = np.full((res, res, 3), 238, np.uint8)
    for k, p in enumerate(drawn):
        m = pid == k
        if m.any() and p.get("img") is not None:
            h, w = p["img"].shape[:2]
            q = uv[m]
            out[m] = p["img"][np.clip((q[:, 1] * h).astype(int), 0, h - 1), np.clip((q[:, 0] * w).astype(int), 0, w - 1), :3]
        elif m.any():
            out[m] = np.clip(np.asarray(p.get("rgb", (150, 150, 150)), float), 0, 255)
    return pid, out


def bust(b: "fp.Bundle", clothes: bool = False) -> List[Dict[str, Any]]:
    out = []
    for p in b.prims:
        if not (clothes or fp.is_face(p["mat"]) or "Body" in p["mat"]):
            continue
        img = b.tex(p["mat"])
        entry = b.mats[p["mat"]]
        rgb = np.array(entry["albedo_mean"][:3])
        rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.maximum(rgb, 1e-9) ** (1 / 2.4) - 0.055) * 255
        out.append(dict(p, img=img, rgb=rgb, alpha=img[..., 3] if img is not None and entry.get("alpha_mode") != "OPAQUE" else None))
    return out


# ---------------------------------------------------------------------------------- drawings, masks

def draw_views(out: Path, portrait: str, words: str, comfy_url: str, lora: Optional[Dict[str, Any]], seeds: int, log) -> None:
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    todo = [(v, s) for v in VIEWS for s in range(1, seeds + 1) if not (out / ("draw_%s_s%d.png" % (v, s))).is_file()]
    if not todo:
        return
    comfy = Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
    ref = comfy.upload_image(Path(portrait).read_bytes(), "lumina_hair_reference.png")
    for view, seed in todo:
        guide = comfy.upload_image((out / ("guide_%s.png" % view)).read_bytes(), "lumina_hair_guide_%s.png" % view)
        prompt = ("Edit picture 1: put the hair of the character in picture 2 on the bald head in picture 1, %s. Keep picture 1 "
                  "exactly as it is: the same head size, position, angle, ear, face, bare neck and bare shoulders. Add only the hair: "
                  "%s. The hair is the same cut, colour and shine as in picture 2. No clothing, no collar, no hat. Clean anime "
                  "illustration, bold dark outlines, cel shading, flat even light, plain light grey background." % (FACING[view], words))
        wf = workflow({"comfy": DEFAULTS["comfy"]}, guide, seed, prompt, "bald, clothing, collar, coat, hat, text, cropped", lora)
        wf["9"] = {"class_type": "LoadImage", "inputs": {"image": ref}}
        wf["4"]["inputs"]["images.image_2"] = ["9", 0]
        (out / ("draw_%s_s%d.png" % (view, seed))).write_bytes(comfy.run(wf)[0])
        log("[lumina] hair: drew %s, attempt %d" % (view, seed))
    comfy.free()                                              # the sculpting model needs the memory next


def release(comfy_url: Optional[str] = None) -> None:
    """Ask the image service for its memory back before another model needs it; it may still hold an earlier job's. Without an address, the one in the generators file."""
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    try:
        comfy_url = comfy_url or load_config(None).get("comfy")
        if not comfy_url:
            return
        Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"]).free()
    except Exception:                                         # not running: then it holds nothing
        pass


def _largest(mask: np.ndarray, prefer: Optional[np.ndarray] = None) -> np.ndarray:
    from scipy import ndimage
    lab, n = ndimage.label(mask)
    if not n:
        return mask
    return lab == 1 + int(np.argmax(ndimage.sum(mask if prefer is None else prefer, lab, range(1, n + 1))))


def cut(img: np.ndarray, guide: np.ndarray) -> Dict[str, Any]:
    """The figure, its hair, and how far the head drifted from the guide (0 = not at all)."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    im = img.astype(float)
    H = im.shape[0]
    bg = np.median(im[:40].reshape(-1, 3), 0)
    lab, _ = ndimage.label(np.abs(im - bg).max(-1) <= 22)
    rim = np.unique(np.r_[lab[0], lab[:, 0], lab[:, -1]])
    figure = _largest(~np.isin(lab, rim[rim > 0]))
    g = guide.astype(float)
    bald = np.abs(g - 238).max(-1) > 12
    ys, xs = np.nonzero(bald)
    top = ys.min()
    head = bald.copy()
    head[top + int(0.20 * H):] = False
    crown = figure.copy()
    crown[top + int(0.10 * H):] = False
    crown[:, : xs[ys < top + 40].min()] = False
    if crown.sum() < 500:
        return {"figure": figure, "hair": np.zeros_like(figure), "skin": figure, "drift": 1.0}
    # each pixel belongs to whichever it is nearer to: the crown's colours or the neck and shoulders' colours
    feel = np.dstack([im / (im.sum(-1, keepdims=True) + 24) * 420, im.mean(-1) * 0.35])
    # the guide shows what this skin looks like; hair lying over the shoulders must not teach it otherwise
    known = np.dstack([g / (g.sum(-1, keepdims=True) + 24) * 420, g.mean(-1) * 0.35])
    lit = bald & (g.sum(-1) > 330)
    if lit.sum() < 0.05 * bald.sum():                         # dark skin never gets that bright: its own lighter half is what is lit
        lit = bald & (g.sum(-1) >= max(np.percentile(g[bald].sum(-1), 45), 90))
    to_skin = np.linalg.norm(feel[..., :3] - np.median(known[lit], 0)[:3], axis=-1)
    to_hair = np.linalg.norm(feel[..., :3] - np.median(feel[crown], 0)[:3], axis=-1)
    body = figure & bald & (to_skin < 0.5 * to_hair)
    rng = np.random.default_rng(0)

    def palette(mask):
        v = feel[mask]
        return v[rng.choice(len(v), min(len(v), 1500), replace=False)]

    skin = known[lit][:: max(1, int(lit.sum() / 800))]
    if body.sum() > 300:
        skin = np.r_[skin, palette(body)]
    q = feel[figure]
    near_hair, near_skin = (np.sort(cKDTree(c).query(q, 5)[0], 1)[:, -1] for c in (palette(crown), skin))
    hair = np.zeros_like(figure)
    hair[figure] = near_hair < near_skin
    raw = hair
    hair = _largest(ndimage.binary_opening(raw, iterations=2), crown & raw)
    hair = ndimage.binary_dilation(hair, iterations=14, mask=ndimage.binary_opening(raw))     # the thin ends of its locks, which the opening took
    # skin framed by locks, a brow or an ear is a hole in the hair too. It is no light on it where the drawing still shows the bald head it was drawn over, or where its
    # colour leaves no doubt
    clear = np.zeros_like(figure)
    clear[figure] = near_skin < 0.4 * near_hair
    bare = figure & bald & ~raw & (clear | (np.abs(im - g).max(-1) < 60))
    lab, n = ndimage.label(ndimage.binary_opening(bare, iterations=2))
    size = np.bincount(lab.ravel())
    size[0] = 0
    bare &= ndimage.binary_dilation(size[lab] > 60, iterations=3)
    hair = ndimage.binary_fill_holes(ndimage.binary_closing(hair, iterations=3)) & figure & ~bare
    # background seen through a gap between locks is not hair, however well the locks enclose it
    gap = ndimage.binary_opening((np.abs(im - bg).max(-1) < 9) & figure, iterations=2)
    # and none shows where the head itself is: that is a light on white hair, and cut out it is a bald patch
    gap &= ~ndimage.binary_erosion(ndimage.binary_fill_holes(bald), iterations=4)
    lab, n = ndimage.label(gap)
    if n:
        size = np.bincount(lab.ravel())
        size[0] = 0
        hair &= ~ndimage.binary_dilation(size[lab] > 80, iterations=2)
    skin_px = figure & ~hair & (np.abs(im - bg).max(-1) > 22)
    return {"figure": figure, "hair": hair, "skin": skin_px, "drift": 1.0 - float((head & figure).sum() / max(head.sum(), 1))}


def head_fit(c: Dict[str, Any], guide: np.ndarray, chin: float, res: int = 256) -> Tuple[float, float, float]:
    """How much larger the drawn head must become, and how far it must move (shares of the picture), to be the head it was drawn over:
    the bare face, ears and jaw against the guide's. Hair says nothing here: spikes hide a head drawn too small."""
    from scipy import ndimage
    from scipy.optimize import minimize
    small = lambda m: np.asarray(Image.fromarray(m).resize((res, res))).astype(float)
    bald = np.abs(guide.astype(float) - 238).max(-1) > 12
    ys, xs = np.nonzero(bald)
    top, low = ys.min(), int(chin * len(guide))               # from the brow to just under the chin
    a, b = int((top + 0.45 * (low - top)) / len(guide) * res), int(np.ceil((low + 0.02 * len(guide)) / len(guide) * res))
    want, skin, hair = small(bald), small(c["skin"]), small(c["hair"])
    yy, xx = np.mgrid[a:b, 0:res].astype(float)
    mid = ((a + b) / 2, xs[ys < low].mean() / guide.shape[1] * res)
    side = np.abs(xx - mid[1]) < 0.45 * res

    def cost(p):
        k = 1 + p[0] / 100
        at = [mid[0] + (yy - mid[0] - p[2]) / k, mid[1] + (xx - mid[1] - p[1]) / k]
        s_, h = (ndimage.map_coordinates(m, at, order=1) for m in (skin, hair))
        free = (1 - np.clip(h, 0, 1)) * side
        return float((np.abs(s_ - want[a:b]) * free).sum() / max((np.maximum(s_, want[a:b]) * free).sum(), 1) + 1e-5 * p[0] ** 2)
    starts = [minimize(cost, [k, 0, 0], method="Nelder-Mead", options={"maxiter": 160, "initial_simplex": [[k, 0, 0], [k + 5, 0, 0], [k, 3, 0], [k, 0, 3]]}) for k in (0, 9, -7)]
    best = min(starts, key=lambda r: r.fun)
    if best.fun > 0.75 * cost([0, 0, 0]) or not 0.8 < 1 + best.x[0] / 100 < 1.3:       # no clearly better place for it
        return 1.0, 0.0, 0.0
    k = 1 + best.x[0] / 100                                   # as a map of the whole picture round its middle
    c0 = res / 2
    return k, float((mid[1] + best.x[1] - c0 - k * (mid[1] - c0)) / res), float((mid[0] + best.x[2] - c0 - k * (mid[0] - c0)) / res)


def moved(m: np.ndarray, fit: Tuple[float, float, float]) -> np.ndarray:
    from scipy import ndimage
    k, dx, dy = fit
    n = len(m)
    yy, xx = np.mgrid[0:n, 0:m.shape[1]].astype(float)
    at = [n / 2 + (yy - n / 2 - dy * n) / k, n / 2 + (xx - n / 2 - dx * n) / k]
    if m.dtype == bool:
        return ndimage.map_coordinates(m.astype(float), at, order=1) > 0.5
    return np.clip(np.stack([ndimage.map_coordinates(m[..., j].astype(float), at, order=1, mode="nearest") for j in range(3)], -1), 0, 255).astype(np.uint8)


def choose_drawings(out: Path, seeds: int, chin: Optional[float] = None, log: Callable[[str], None] = lambda *_: None) -> Dict[str, Dict[str, Any]]:
    """The attempt per view that kept the head in place and agrees with the other views on the hair's height."""
    cuts: Dict[str, Dict[int, Dict[str, Any]]] = {}
    for view in VIEWS:
        guide = np.asarray(Image.open(out / ("guide_%s.png" % view)).convert("RGB"))
        for s in range(1, seeds + 1):
            img = np.asarray(Image.open(out / ("draw_%s_s%d.png" % (view, s))).convert("RGB").resize((RES, RES), Image.LANCZOS))
            c = cut(img, guide)
            c["fit"] = 1.0
            if chin is not None and c["hair"].any():
                fit = head_fit(c, guide, chin)
                if abs(fit[0] - 1) > 0.05:                    # the whole head came back smaller or larger than it was given
                    img, c["hair"], c["skin"], c["figure"] = (moved(m, fit) for m in (img, c["hair"], c["skin"], c["figure"]))
                    c["fit"] = round(fit[0], 3)
                    log("[lumina] hair: the %s drawing %d has its head at %.0f%% of the size it was given; scaled back" % (view, s, 100 / fit[0]))
            ys = np.nonzero(c["hair"].any(1))[0]
            c.update(img=img, seed=s, top=int(ys[0]) if len(ys) else 0, low=int(ys[-1]) if len(ys) else 0, area=float(c["hair"].mean()))
            cuts.setdefault(view, {})[s] = c
    tops = np.median([c["top"] for v in cuts.values() for c in v.values()])
    picked = {}
    for view, options in cuts.items():
        best = min(options.values(), key=lambda c: c["drift"] + abs(c["fit"] - 1) + abs(c["top"] - tops) / RES * 3 + (1.0 if c["area"] < 0.01 else 0.0))
        if best["area"] < 0.01:
            raise ManifestError("draw-hair: no hair found in the %s drawings; look at %s" % (view, out))
        picked[view] = best
        Image.fromarray(np.dstack([best["img"], best["figure"] * np.uint8(255)])).save(out / ("figure_%s.png" % view))
        Image.fromarray(best["hair"] * np.uint8(255)).save(out / ("hair_%s.png" % view))
    return picked


def without_eyes(c: Dict[str, Any], guide: np.ndarray, zone: np.ndarray) -> int:
    """Eyes and brows are not hair, though a dark iris is no skin either and hangs from the fringe by its lashes. The bald head was drawn over, so where the drawing
    still looks like it, in the `zone` of its eyes and brows, they are seen; what is drawn across them stays hair. Returns how many pixels changed sides."""
    from scipy import ndimage
    same = np.abs(c["img"].astype(float) - guide.astype(float)).max(-1) < 60
    own = ndimage.binary_closing(zone, iterations=6)
    zone = ndimage.binary_dilation(own, iterations=5)
    much = np.maximum(ndimage.gaussian_filter(zone.astype(float), 5), 1e-3)
    seen = zone & (ndimage.gaussian_filter((same & zone).astype(float), 5) / much > 0.45) & c["hair"]
    lab, n = ndimage.label(ndimage.binary_opening(seen, iterations=2))
    size = np.bincount(lab.ravel(), minlength=n + 1)
    size[0] = 0
    most = np.bincount(lab.ravel(), own.ravel(), minlength=n + 1) >= 0.4 * size
    seen = ((size >= 0.12 * max(size.max(), 1)) & most & (size > 0))[lab]          # an eye, a brow; not fair hair on the skin beside them
    # black hair over a black brow looks like the brow: a lock that goes on below it was not cut there
    tall = np.ones(((int(0.034 * len(zone)) + 10) | 1, 1), bool)            # a brow, and the margin taken round it
    seen &= ~ndimage.binary_opening(ndimage.binary_closing(c["hair"] & ~seen, tall), np.ones((1, 3), bool))
    c["hair"], c["skin"] = c["hair"] & ~seen, c["skin"] | seen
    return int(seen.sum())


# ------------------------------------------------------------------------------------ mesh and fit

# the sculptor turns every head to face forward, so only the front drawing gives a bust that matches its picture
def sculpt(out: Path, mesh_cfg: Dict[str, Any], seeds: int, faces: int, log) -> List[Dict[str, Any]]:
    for k in ("python", "model_root", "weights"):
        if not mesh_cfg.get(k):
            raise ManifestError("draw-hair: mesh.%s is not set in the generators config" % k)
    items = [{"view": v, "seed": s, "file": "head_%s_s%d.npz" % (v, s)} for v in ("front",) for s in range(1, seeds + 1)]
    todo = [i for i in items if not (out / i["file"]).is_file()]
    if not todo:
        return items
    host = mesh_cfg.get("host")
    work = (mesh_cfg.get("workdir") or "/tmp/lumina_hair").rstrip("/") + "/" + out.resolve().name if host else str(out.resolve())
    job = {"model_root": mesh_cfg["model_root"], "weights": mesh_cfg["weights"], "faces": faces,
           "items": [{"image": "%s/figure_%s.png" % (work, i["view"]), "seed": i["seed"], "out": "%s/%s" % (work, i["file"])} for i in todo]}
    (out / "mesh_job.json").write_text(json.dumps(job, indent=1))
    worker = Path(__file__).parent / "forge/workers/triposg_worker.py"
    ssh = ["-F", "/dev/null", "-o", "BatchMode=yes"]

    def run(cmd):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise ManifestError("draw-hair: %s failed: %s" % (cmd[0], (r.stderr.strip().splitlines() or r.stdout.strip().splitlines() or ["no output"])[-1]))

    log("[lumina] hair: sculpting %d heads" % len(todo))
    if host:
        run(["ssh", *ssh, host, "mkdir -p " + shlex.quote(work)])
        run(["scp", "-q", *ssh, str(worker), str(out / "mesh_job.json"), str(out / "figure_front.png"), "%s:%s/" % (host, work)])
        run(["ssh", *ssh, host, "cd %s && %s triposg_worker.py mesh_job.json" % (shlex.quote(work), shlex.quote(mesh_cfg["python"]))])
        run(["scp", "-q", *ssh, *("%s:%s/%s" % (host, work, i["file"]) for i in todo), str(out) + "/"])
    else:
        run([mesh_cfg["python"], str(worker), str(out / "mesh_job.json")])
    return items


def place(V: np.ndarray, picked: Dict[str, Dict[str, Any]], cam: Dict[str, float], own: str) -> Tuple[float, np.ndarray]:
    """Scale and move a generated bust so its outline matches the drawings. Returns (miss, vertices).

    The drawing it was sculpted from settles size, stretch and position in that picture; the others, which draw
    loose locks differently, only settle how deep it is and where along that line of sight it stands."""
    from scipy.ndimage import binary_closing
    from scipy.optimize import minimize
    R = 256
    top = int(R * 0.86)                                       # where the picture cuts the shoulders is not shape
    want = {v: np.asarray(Image.fromarray(c["figure"]).resize((R, R)))[:top] for v, c in picked.items()}
    s = cam["size"]
    ys, xs = np.nonzero(picked[own]["figure"])
    k0 = np.ptp(ys) / RES * s / np.ptp(V[:, 1])
    mid = (V.min(0) + V.max(0)) / 2
    cx, cy = (xs.min() + xs.max()) / 2 / RES * s - s / 2, cam["cy"] + s / 2 - (ys.min() + ys.max()) / 2 / RES * s

    def at(p):                                                # built facing the camera of its own drawing
        Q = (V - mid) * k0 * [p[0], p[1], p[0] * p[4]] + [cx + p[2] * 0.01, cy + p[3] * 0.01, p[5] * 0.01]
        return turn(Q, -VIEWS[own]) + [0, 0, cam["cz"]]

    def off(W, v):
        q = pixels(W, cam, VIEWS[v], R).astype(int)
        q = q[((q >= 0) & (q < R)).all(1)]
        m = np.zeros((R, R), bool)
        m[q[:, 1], q[:, 0]] = True
        m = binary_closing(m, iterations=3)[:top]
        return 1 - (m & want[v]).sum() / max((m | want[v]).sum(), 1)

    def settle(cost, x, steps):
        x = np.array(x, float)
        return minimize(cost, x, method="Nelder-Mead", options={
            "maxiter": 200, "initial_simplex": np.array([x] + [x + np.eye(len(x))[i] * steps[i] for i in range(len(x))])})

    flat = min((settle(lambda p: off(at([*p, 1, 0]), own), [k, k, 0, 0], [0.08, 0.08, 1, 1]) for k in (1.0, 0.9)), key=lambda r: r.fun).x
    rest = [v for v in want if v != own]
    deep = min((settle(lambda p: sum(off(at([*flat, *p]), v) for v in rest) + 4 * max(0, abs(p[0] - 1) - 0.2), [1, dz], [0.1, 2])
                for dz in (-2.5, 1.5)), key=lambda r: r.fun).x
    W = at([*flat, *deep])
    return float(0.5 * off(W, own) + 0.5 * np.mean([off(W, v) for v in rest])), W


def vertex_normals(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    n = np.zeros_like(V)
    f = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    for c in range(3):
        np.add.at(n, F[:, c], f)
    return n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)


def neighbours(F: np.ndarray, n: int):
    import scipy.sparse as sp
    e = np.r_[F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]
    A = sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)).tocsr()
    A = A + A.T
    return A, np.maximum(np.asarray(A.sum(1)).ravel(), 1)


def hair_share(V, F, N, picked, cam, solid=()) -> Tuple[np.ndarray, np.ndarray]:
    """Per vertex: the share of the views that can see it and show hair there, and each chart's weight. A view
    says nothing about what it cannot see: hair drawn over a cheek is not the cheek's."""
    from scipy import ndimage
    res = 400
    s = cam["size"]
    score, total, weights = np.zeros(len(V)), np.zeros(len(V)), []
    for view in CHARTS:
        yaw = VIEWS[view]
        facing = np.maximum(turn(N, yaw)[:, 2], 0) ** 3
        body = [{"pos": toward(P, cam, yaw), "tri": T, "uv": np.zeros((len(P), 2))} for P, T in [(V, F), *solid]]
        depth, _, _ = fp.raster(body, (-s / 2, cam["cy"] - s / 2, s), res)
        q = pixels(V, cam, yaw, res).astype(int)
        inside = ((q >= 0) & (q < res)).all(1)
        q = np.clip(q, 0, res - 1)
        seen = body[0]["pos"][:, 2] > ndimage.minimum_filter(depth, 3)[q[:, 1], q[:, 0]] - 0.006
        w = facing * inside * np.where(seen, 1.0, 1e-4)
        q = np.clip(pixels(V, cam, yaw).astype(int), 0, RES - 1)
        score += w * ndimage.binary_dilation(picked[view]["hair"], iterations=3)[q[:, 1], q[:, 0]]
        total += w
        weights.append(w)
    return score / np.maximum(total, 1e-9), np.stack(weights, 1)


def over_skin(V: np.ndarray, F: np.ndarray, solid, picked, cam) -> np.ndarray:
    """Faces that would cover, in some drawing's own view, a place where that drawing shows the face."""
    from scipy import ndimage
    res, s = 512, cam["size"]
    bad = np.zeros(len(F), bool)
    for view in picked:
        yaw = VIEWS[view]
        bare = ndimage.binary_erosion(picked[view]["skin"], iterations=7)
        # the face only: the drawings' bare neck and shoulders are dressed in the game
        bare[int((0.5 - (cam["chin"] + 0.005 - cam["cy"]) / s) * RES):] = False
        if not bare.any():
            continue
        body = [{"pos": toward(P, cam, yaw), "tri": T, "uv": np.zeros((len(P), 2))} for P, T in [(V, F), *solid]]
        depth, _, _ = fp.raster(body, (-s / 2, cam["cy"] - s / 2, s), res)
        q = np.clip(pixels(V, cam, yaw, res).astype(int), 0, res - 1)
        front = body[0]["pos"][:, 2] > ndimage.minimum_filter(depth, 3)[q[:, 1], q[:, 0]] - 0.003
        q = np.clip(pixels(V, cam, yaw).astype(int), 0, RES - 1)
        bad |= (front & bare[q[:, 1], q[:, 0]])[F].sum(1) >= 2
    return bad


def pieces_of(K: np.ndarray, n: int) -> np.ndarray:
    """Per face, how many faces its connected piece has."""
    import scipy.sparse as sp
    link = sp.coo_matrix((np.ones(K.size), (K.ravel(), K[:, [1, 2, 0]].ravel())), shape=(n, n))
    _, lab = sp.csgraph.connected_components(link, directed=False)
    return np.bincount(lab[K[:, 0]], minlength=1)[lab[K[:, 0]]]


def pieces(K: np.ndarray, n: int, least: float) -> np.ndarray:
    """The faces of connected pieces larger than `least` faces."""
    return K[pieces_of(K, n) > least]


def even_edge(V: np.ndarray, K: np.ndarray) -> np.ndarray:
    """Take the saw teeth off the open edge of a cut-out surface."""
    import scipy.sparse as sp
    e, count = np.unique(np.sort(np.r_[K[:, [0, 1]], K[:, [1, 2]], K[:, [2, 0]]], 1), axis=0, return_counts=True)
    e = e[count == 1]
    A = sp.coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(len(V), len(V))).tocsr()
    deg = np.asarray(A.sum(1)).ravel()
    on = deg == 2
    for step in (0.5, -0.52) * 8:
        V = np.where(on[:, None], V + step * ((A @ V) / np.maximum(deg, 1)[:, None] - V), V)
    return V


def seen_faces(V: np.ndarray, F: np.ndarray, solid) -> np.ndarray:
    """Faces some camera could show. A sculpt is full of inner surfaces: they cost triangles and catch stray light."""
    from scipy import ndimage
    res = 420
    P = np.concatenate([V, *(p for p, _ in solid)])
    T = [F]
    at = len(V)
    for p, t in solid:
        T.append(t + at)
        at += len(p)
    T = np.concatenate(T)
    mid = (V.min(0) + V.max(0)) / 2
    reach = float(np.linalg.norm(V - mid, axis=1).max()) * 1.05
    N = vertex_normals(V, F)
    shown = np.zeros(len(V), bool)
    for pitch, yaws in ((-20, range(0, 360, 45)), (20, range(22, 382, 45)), (75, (0, 180))):
        a = np.radians(pitch)
        tip = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
        for yaw in yaws:
            Q = turn(P - mid, yaw) @ tip.T
            face_us = (turn(N, yaw) @ tip.T)[:, 2] > -0.05
            depth, _, _ = fp.raster([{"pos": Q, "tri": T, "uv": np.zeros((len(Q), 2))}], (-reach, -reach, 2 * reach), res)
            x = np.clip(((Q[:len(V), 0] + reach) / (2 * reach) * res).astype(int), 0, res - 1)
            y = np.clip(((reach - Q[:len(V), 1]) / (2 * reach) * res).astype(int), 0, res - 1)
            shown |= face_us & (Q[:len(V), 2] > ndimage.minimum_filter(depth, 3)[y, x] - 0.0025)
    return shown[F].any(1)


def roughness(V: np.ndarray, F: np.ndarray, N: np.ndarray, hair: np.ndarray) -> float:
    """How crumpled the hair surface is: smooth locks score low, shredded ones high."""
    f = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    area = np.linalg.norm(f, axis=1)
    f = f / (area[:, None] + 1e-12)
    m = (hair[F] > 0.5).all(1)
    return float(np.average(1 - (f[m] * N[F[m]].mean(1)).sum(1), weights=area[m])) if m.any() else 1.0


# --------------------------------------------------------------------------------- the hair itself

def split_hair(V, F, picked, cam, own: str, b: "fp.Bundle") -> np.ndarray:
    """Which faces of a placed bust are hair. The drawing the bust was sculpted from is the witness that
    lines up with it lock for lock; the other drawings put loose locks elsewhere, so they only advise. Where
    no drawing decides, height above the character's own bald head does. The border between the two is the
    cheapest cut through the surface, and creases are cheap: it runs where a lock meets the skin."""
    import scipy.sparse as sp
    from scipy import ndimage
    from scipy.spatial import cKDTree
    s, res = cam["size"], 800
    vertex_normals(V, F)
    mid = V[F].mean(1)
    f = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    area = np.linalg.norm(f, axis=1)
    fn = f / (area[:, None] + 1e-12)
    vote = np.zeros(len(F))
    told = np.zeros(len(F), bool)
    advice = np.zeros(len(F))
    for view, yaw in VIEWS.items():
        Q = toward(V, cam, yaw)
        depth, _, _ = fp.raster([{"pos": Q, "tri": F, "uv": np.zeros((len(V), 2))}], (-s / 2, cam["cy"] - s / 2, s), res)
        q = np.clip(pixels(mid, cam, yaw, res).astype(int), 0, res - 1)
        seen = Q[F].mean(1)[:, 2] > ndimage.minimum_filter(depth, 3)[q[:, 1], q[:, 0]] - 0.004
        facing = turn(fn, yaw)[:, 2]
        hair = picked[view]["hair"]
        inward = np.clip(ndimage.distance_transform_edt(hair) - ndimage.distance_transform_edt(~hair), -8, 8) / 8
        q = np.clip(pixels(mid, cam, yaw).astype(int), 0, RES - 1)
        says = inward[q[:, 1], q[:, 0]] * seen * np.clip(facing * 2, 0, 1)
        if view == own:
            vote += says * 6.0
            told = seen & (facing > 0.2)
        else:
            advice += says
    skin = [p for p in b.prims if fp.is_skin(p["mat"]) or ("Body" in p["mat"] and "SKIN" in p["mat"])]
    S = np.concatenate([p["pos"] for p in skin])
    SN = np.concatenate([vertex_normals(p["pos"], p["tri"]) for p in skin])
    dist, i = cKDTree(S).query(mid)
    up = ((mid - S[i]) * SN[i]).sum(1)
    top = next(p["pos"][:, 1].max() for p in skin if fp.is_skin(p["mat"]))
    brow = cam["chin"] + 0.55 * (top - cam["chin"])
    rise = np.clip((up - 0.010) / 0.008, -1, 1) * (dist < 0.06)
    rise[(rise < 0) & (mid[:, 1] > brow)] = 0.3              # on the crown hair rightly lies on the head
    rise[(rise < 0) & (fn[:, 2] < -0.2) & (advice > 0.3)] = 0.3      # so it does down to the nape, where the drawing from behind shows it: else it ends in a step at the height of the brow
    vote += np.where(told, 0.4, 1.4) * rise + np.where(told, 0.2, 1.2) * np.clip(advice, -1, 1)      # together they weigh less than the shape
    # cut: faces linked across shared edges, cheap to part at a concave crease
    e = np.sort(np.r_[F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]], 1)
    owner = np.tile(np.arange(len(F)), 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, owner = e[order], owner[order]
    same = np.nonzero((e[1:] == e[:-1]).all(1))[0]
    x, y = owner[same], owner[same + 1]
    long = np.linalg.norm(V[e[same, 0]] - V[e[same, 1]], axis=1)
    hollow = np.clip(((mid[y] - mid[x]) * fn[x]).sum(1) / (np.linalg.norm(mid[y] - mid[x], axis=1) + 1e-9), 0, 1)
    link = long / long.mean() * np.exp(-hollow / 0.15) * 2.5 + 0.05
    pull = vote * area / area.mean()
    n, unit = len(F), 1000
    src, dst = n, n + 1
    ids = np.arange(n)
    pos, neg = np.maximum(pull, 0), np.maximum(-pull, 0)
    zero = np.zeros(n)
    rows = np.r_[x, y, np.full(n, src), ids, ids, np.full(n, dst)]
    cols = np.r_[y, x, ids, np.full(n, src), np.full(n, dst), ids]
    cap = np.r_[link, link, pos, zero, neg, zero]
    graph = sp.coo_matrix(((cap * unit).astype(np.int32), (rows, cols)), shape=(n + 2, n + 2)).tocsr()
    left = graph - sp.csgraph.maximum_flow(graph, src, dst).flow
    left.data = np.maximum(left.data, 0)
    left.eliminate_zeros()
    reach = sp.csgraph.breadth_first_order(left, src, return_predecessors=False)
    out = np.zeros(n + 2, bool)
    out[reach] = True
    out = out[:n]
    # a small bare island in the middle of the hair is hair, unless an ear shows there
    bare = np.nonzero(~out)[0]
    if len(bare):
        big = pieces_of(F[bare], len(V)) > 0.02 * n
        ear = np.abs(S[i][:, 0]) > 0.93 * np.abs(next(p["pos"] for p in skin if fp.is_skin(p["mat"]))[:, 0]).max()
        out[bare[~big & ~ear[bare]]] = True
    return out


def drape(V: np.ndarray, used: np.ndarray, clothes, cam) -> np.ndarray:
    """Hair that hangs into the clothes goes over them instead: each lock moves whole, forward or back,
    whichever way out is shorter."""
    from scipy.spatial import cKDTree
    out = V.copy()
    ids = used[V[used, 1] < cam["chin"] + 0.02]
    if not len(ids) or not clothes:
        return out
    half, res = cam["size"] / 2, 512
    faces = []
    for yaw in (0, 180):
        body = [{"pos": toward(P, cam, yaw), "tri": T, "uv": np.zeros((len(P), 2))} for P, T in clothes]
        depth, _, _ = fp.raster(body, (-half, cam["cy"] - half, 2 * half), res)
        q = np.clip(pixels(V[ids], cam, yaw, res).astype(int), 0, res - 1)
        faces.append(depth[q[:, 1], q[:, 0]])
    z = V[ids, 2] - cam["cz"]
    ahead, behind = faces[0] + 0.004 - z, faces[1] + 0.004 + z   # how far out it is each way
    inside = (faces[0] > -1e8) & (ahead > 0) & (behind > 0)
    lean = np.where(inside, np.clip((behind - ahead) / 0.03, -1, 1), 0)
    tree = cKDTree(V[ids])
    near = tree.query_ball_point(V[ids], 0.018)
    for _ in range(4):                                        # a lock decides together
        lean = np.array([lean[n].mean() for n in near])
    front = lean > 0
    move = np.where(inside, np.where(front, ahead, behind), 0)
    move[move > 0.13] = 0                                     # deeper than a hood or a coat is thick: leave it hidden there
    whole = np.array([max((move[j] for j in n if front[j] == front[i]), default=0) for i, n in enumerate(near)])
    for _ in range(6):
        whole = np.array([np.mean([whole[j] for j in n if front[j] == front[i]]) for i, n in enumerate(near)])
    whole = np.where(move > 0, np.maximum(whole, move + 0.006), whole)   # evened out, but nowhere left inside
    out[ids, 2] += np.where(front, whole, -whole)
    return out


def fall(V: np.ndarray, K: np.ndarray, picked, cam, clothes, step: float = 0.003) -> Tuple[np.ndarray, np.ndarray]:
    """The hair down the back, made from the back drawing itself: its outline, its loose tips, its strands as relief,
    laid over the clothes. The sculptor sees only the front and leaves a stump there, which this replaces."""
    from scipy import ndimage
    half, unit = cam["size"] / 2, cam["size"] / RES
    mask = ndimage.binary_opening(picked["back"]["hair"], iterations=1)
    lab, n = ndimage.label(mask)
    if n > 1:
        mask = lab == 1 + np.argmax(ndimage.sum(mask, lab, range(1, n + 1)))
    tall = np.nonzero(mask.any(1))[0]
    top, seam = cam["chin"] + 0.035, cam["chin"] + 0.015
    if not len(tall) or cam["cy"] + half - tall[-1] * unit > cam["chin"] - 0.03:
        return V, K                                           # nothing hangs below the jaw
    sdf = ndimage.gaussian_filter((ndimage.distance_transform_edt(mask) - ndimage.distance_transform_edt(~mask)) * unit, 1.5)

    def seen(parts):
        d, _, _ = fp.raster([{"pos": toward(P, cam, 180), "tri": T, "uv": np.zeros((len(P), 2))} for P, T in parts], (-half, cam["cy"] - half, 2 * half), RES)
        return d
    hair, cloth = seen([(V, K)]), seen(clothes) if clothes else np.full((RES, RES), -1e9)
    r0, r1 = [int((cam["cy"] + half - y) / unit) for y in (top + 0.015, seam)]
    band = np.where(hair[r0:r1] > -0.02, hair[r0:r1], np.nan)   # where the sculpted hair stands when the fall takes over
    known = np.nonzero(~np.isnan(band).all(0))[0]
    if len(known) < 20:
        return V, K
    start = np.interp(np.arange(RES), known, np.nanmedian(band[:, known], axis=0))
    start = ndimage.gaussian_filter1d(start, 0.006 / unit)
    y = cam["cy"] + half - (np.arange(RES) + 0.5) * unit
    lie = start[None] - 0.25 * np.clip(seam - y, 0, None)[:, None]            # it settles towards the back as it falls
    over = np.where(cloth > -1e8, cloth + 0.012, -1e9)
    lie = np.maximum(lie, over)
    for _ in range(3):                                        # one soft slope over hood and shoulders, never inside them
        lie = np.maximum(ndimage.gaussian_filter(lie, 0.008 / unit), over)
    grey = picked["back"]["img"].astype(float).mean(-1)
    grey = np.where(mask, grey, np.median(grey[mask]))
    relief = np.clip((ndimage.gaussian_filter(grey, 2) - ndimage.gaussian_filter(grey, 14)) / 45, -1, 1) * 0.0035
    # a net over the drawing, its border drawn in to the outline
    gx = np.arange(-half + unit, half - unit, step)
    gy = np.arange(top, y[tall[-1]] - 2 * step, -step)
    X, Y = np.meshgrid(gx, gy)
    at = lambda im, X, Y: ndimage.map_coordinates(im, [(cam["cy"] + half - Y) / unit - 0.5, (X + half) / unit - 0.5], order=1, mode="nearest")
    d = at(sdf, X, Y)
    dy, dx = np.gradient(sdf, unit)
    out_of = d < 0.4 * step
    g = np.stack([at(dx, X, Y), -at(dy, X, Y)], -1)
    g /= np.linalg.norm(g, axis=-1, keepdims=True) + 1e-9
    pull = np.where(out_of, np.clip(d, -1.5 * step, 0.4 * step), 0)
    keep_row = np.arange(len(gy)) > 0                         # the first row stays straight, under the sculpted hair
    X, Y = X - g[..., 0] * pull, np.where(keep_row[:, None], Y - g[..., 1] * pull, Y)
    ok = d > -step
    cell = ok[:-1, :-1] & ok[1:, :-1] & ok[:-1, 1:] & ok[1:, 1:]
    if not cell.any():
        return V, K
    round_ = np.sqrt(np.clip(at(sdf, X, Y) / 0.012, 0, 1))
    under = np.clip((Y - seam) / (top - seam), 0, 1)
    Z = at(lie, X, Y)
    front = Z + 0.007 * round_ + at(relief, X, Y) * round_ - under * 0.014
    back = Z - 0.004 * round_ - under * 0.014
    m = X.size
    i = np.arange(m).reshape(X.shape)
    a, b, c, e = (q[cell] for q in (i[:-1, :-1], i[1:, :-1], i[:-1, 1:], i[1:, 1:]))
    face = np.r_[np.c_[a, b, c], np.c_[c, b, e]]              # counter-clockwise as the back camera sees it
    edge = np.r_[face[:, [0, 1]], face[:, [1, 2]], face[:, [2, 0]]]
    twin = set(map(tuple, edge.tolist()))
    rim_ = np.array([q for q in edge.tolist() if (q[1], q[0]) not in twin])
    side = np.r_[np.c_[rim_[:, 1], rim_[:, 0], rim_[:, 0] + m], np.c_[rim_[:, 1], rim_[:, 0] + m, rim_[:, 1] + m]]
    net = np.r_[np.c_[X.ravel(), Y.ravel(), front.ravel()], np.c_[X.ravel(), Y.ravel(), back.ravel()]]
    tri = np.r_[face, face[:, ::-1] + m, side]
    world = np.c_[-net[:, 0], net[:, 1], cam["cz"] - net[:, 2]]
    # the stump goes: what lies behind, below the seam, where the drawing has hair
    mid = V[K].mean(1)
    q = np.clip(pixels(mid, cam, 180).astype(int), 0, RES - 1)
    behind = toward(mid, cam, 180)
    # no straight cut: strand by strand it ends a little higher or lower. And only where the fall lies over it: the locks beside the neck stay, or one sees through there
    ends = seam + 0.009 * np.sin(mid[:, 0] * 210 + 1.3) * np.sin(mid[:, 2] * 170 + 0.4)
    # Compare with the sculpt at the join. A hood pushes the new fall out,
    # but must not leave the original tips buried in the cloth.
    gone = (mid[:, 1] < ends) & (behind[:, 2] > np.maximum(start[q[:, 0]] - 0.050, -0.005)) & (sdf[q[:, 1], q[:, 0]] > -0.03)
    return np.r_[V, world], np.r_[K[~gone], tri + len(V)]


def near_push(need: np.ndarray, A, deg) -> np.ndarray:
    """The push spread a little over its neighbours."""
    push = need
    for _ in range(4):
        push = np.maximum(np.abs(need), np.abs(0.5 * push + 0.5 * (A @ push) / deg[:, None])) * np.sign(np.where(need != 0, need, push))
    return push


def rim_points(V: np.ndarray, K: np.ndarray, cam, view: str, res: int = 420) -> float:
    """How pointed the outline of the hair above the ears is, from one side."""
    from .likeness import spikes
    s = cam["size"]
    _, pid, _ = fp.raster([{"pos": toward(V, cam, VIEWS[view]), "tri": K, "uv": np.zeros((len(V), 2))}], (-s / 2, cam["cy"] - s / 2, s), res)
    pid[int(res * 0.52):] = -1
    return spikes(pid >= 0)["points"]


def lifted(V: np.ndarray, used: np.ndarray, need: np.ndarray, centre: np.ndarray, longer: float = 0.0, cone: float = 24.0, soft: float = 13.0) -> np.ndarray:
    """The same push for all the hair, as if the sculpt's own head were larger there: in every direction from the head's middle the hollows
    rise as far as those within `cone` degrees need, and the tips stay on the outline the drawings gave them. What lies between moves
    in proportion, so locks get a little flatter and stay locks. `longer`: tips drawn out by this share of the relief. `need` is the push of the buried points alone."""
    P = V[used] - centre
    far = np.linalg.norm(need[used], axis=1)
    out = np.zeros_like(need)
    if not (far > 1e-4).any():
        return out
    k = np.arange(1200) + 0.5                                 # directions, evenly over the sphere
    up, th = 1 - 2 * k / 1200, np.pi * (1 + 5 ** 0.5) * k
    D = np.c_[np.cos(th) * np.sqrt(1 - up ** 2), up, np.sin(th) * np.sqrt(1 - up ** 2)]
    U = P / (np.linalg.norm(P, axis=1, keepdims=True) + 1e-9)
    bin_ = np.concatenate([(u @ D.T).argmax(1) for u in np.array_split(U, max(1, len(U) // 4000))])
    most = np.zeros(len(D))
    order = np.argsort(far)
    for d in np.unique(bin_):                                 # not the deepest crease: what most of the buried ones need
        own = far[order][bin_[order] == d]
        own = own[own > 1e-4]
        most[d] = np.percentile(own, 75) if len(own) else 0.0
    near = D @ D.T
    close = near > np.cos(np.radians(cone))
    wide = np.where(close, most[None], 0).max(1)
    r = np.linalg.norm(P, axis=1)
    top, low = np.zeros(len(D)), np.full(len(D), np.inf)
    np.maximum.at(top, bin_, r)
    np.minimum.at(low, bin_[far > 1e-4], r[far > 1e-4])
    top = np.where(close, top[None], 0).max(1)
    low = np.where(close, low[None], np.inf).min(1)
    low = np.where(np.isfinite(low), low, top - 0.03)
    w = np.exp(-(np.arccos(np.clip(near, -1, 1)) / np.radians(soft)) ** 2)
    wide, top, low = ((w * x[None]).sum(1) / w.sum(1) for x in (wide, top, low))
    q = np.concatenate([np.argpartition(-(u @ D.T), 6, axis=1)[:, :6] for u in np.array_split(U, max(1, len(U) // 4000))])
    v = np.exp(-(np.arccos(np.clip((U[:, None] * D[q]).sum(-1), -1, 1)) / np.radians(4)) ** 2) + 1e-9
    wide, top, low = ((v * x[q]).sum(1) / v.sum(1) for x in (wide, top, low))
    deep = np.maximum(top - low, 0.008)
    past = np.maximum(wide - 0.25 * deep, 0)                  # flatter than this they would be no locks: the rest moves everything
    high = np.clip((top - r) / deep, 0, 1)
    out[used] = U * (past + (wide - past) * high + longer * deep * (1 - high) ** 2)[:, None]
    return out


def carve(V, F, picked, cam, b: "fp.Bundle", own: str = "front", long: bool = False, spikes: Optional[float] = None,
          log: Callable[[str], None] = lambda *_: None) -> Dict[str, np.ndarray]:
    """Hair faces of the placed bust, clear of the character, plus a scalp under them. `spikes`: 1 keeps every lock's
    length over the hollows beside it, more draws the tips out, 0 pushes out only what is buried, None decides by the outline."""
    from scipy.spatial import cKDTree
    A, deg = neighbours(F, len(V))
    for step in (0.5, -0.52) * max(6, int(6 * len(F) / 25000)):   # iron out crumples without shrinking: the paint has the strands
        V = V + step * ((A @ V) / deg[:, None] - V)
    is_hair = split_hair(V, F, picked, cam, own, b)
    lowest = max(int(np.nonzero(c["hair"].any(1))[0][-1]) for c in picked.values())
    is_hair &= V[F].mean(1)[:, 1] > cam["cy"] + cam["size"] * (0.5 - (lowest + 8) / RES)      # nothing below the drawn tips
    hats = [p["pos"] for p in b.prims if "drawn_hat" in p["mat"] or p["mat"].lower().endswith("hat_cloth")]
    if hats:                                                  # hair that would fill the crown of a hat worn for good
        from .drawn_garment import rim
        edge = rim(np.concatenate(hats))
        plane = np.linalg.lstsq(np.c_[edge[:, [0, 2]], np.ones(len(edge))], edge[:, 1], rcond=None)[0]
        mid_ = V[F].mean(1)
        is_hair &= mid_[:, 1] < np.c_[mid_[:, [0, 2]], np.ones(len(mid_))] @ plane + 0.015
    K = pieces(F[is_hair], len(V), max(60, 0.01 * is_hair.sum()))
    V = even_edge(V, K)
    hair = np.zeros(len(V))
    np.add.at(hair, F.ravel(), np.repeat(is_hair, 3))
    hair /= np.maximum(np.bincount(F.ravel(), minlength=len(V)), 1)
    heads = [(p["pos"], p["tri"]) for p in b.prims if fp.is_skin(p["mat"]) or ("Body" in p["mat"] and "SKIN" in p["mat"])]
    # stay outside the head, the body and the clothes
    solid = [p for p in b.prims if not ("Eye" in p["mat"] or "Mouth" in p["mat"] or "Brow" in p["mat"] or "HAIR" in p["mat"].upper())]
    S = np.concatenate([p["pos"] for p in solid])
    SN = np.concatenate([vertex_normals(p["pos"], p["tri"]) for p in solid])
    used = np.unique(K)
    hung = V
    V = drape(V, used, [(p["pos"], p["tri"]) for p in solid if "SKIN" not in p["mat"].upper()], cam)
    dist, i = cKDTree(S).query(V[used])
    depth = ((V[used] - S[i]) * SN[i]).sum(1)
    gap = np.where(hair[used] > 0.8, 0.004, 0.0008)
    push = np.zeros((len(V), 3))
    cloth = np.concatenate([np.full(len(p["pos"]), "SKIN" not in p["mat"].upper()) for p in solid])[i]
    push[used] = SN[i] * np.clip(np.where(dist < 0.08, gap - depth, 0), 0, np.where(cloth, 0.02, 0.06))[:, None]
    need = push.copy()
    skull = np.concatenate([p[0] for p in heads])
    skull = skull[(skull[:, 1] > cam["chin"] + 0.06) & (np.abs(skull[:, 0]) < 0.12)]
    shown = np.zeros(len(V), bool)                            # a sculpt is hollow: its inside asks for no room
    shown[np.unique(K[seen_faces(V, K, [])])] = True
    middle = (skull.min(0) + skull.max(0)) / 2
    way = V - middle
    shown &= (vertex_normals(V, K) * way).sum(1) > 0.35 * np.linalg.norm(way, axis=1)
    whole = lifted(V, used, need * shown[:, None], middle, max(0.0, (spikes or 1.0) - 1.0))
    tips = [np.mean([rim_points(P, K, cam, v) for v in CHARTS]) for P in (V, V + near_push(need, A, deg))]
    if tips[1] < (0.80 if spikes is None else 9.0 if spikes else -1.0) * tips[0]:    # moving only what is buried would fill the hollows between the locks
        need = whole
        push = whole.copy()
        log("[lumina] hair: the head is larger than the sculpt's; lifted whole, so its separate locks stay separate")
    for _ in range(0 if need is whole else 4):                # spread the push so a lock moves as one
        push = np.maximum(np.abs(need), np.abs(0.5 * push + 0.5 * (A @ push) / deg[:, None])) * np.sign(np.where(need != 0, need, push))
    V = V + push
    if need is whole:                                         # the few points that are still inside go the last bit by themselves
        dist, i = cKDTree(S).query(V[used])
        depth = ((V[used] - S[i]) * SN[i]).sum(1)
        rest = np.zeros_like(push)
        rest[used] = SN[i] * np.clip(np.where(dist < 0.08, gap - depth, 0), 0, 0.03)[:, None]
        V = V + near_push(rest, A, deg)
    # where one lock went forward and its neighbour back, part them rather than stretch a sheet between
    def edges(P):
        return np.linalg.norm(P[K] - P[K[:, [1, 2, 0]]], axis=2)
    K = K[~((edges(V) > 2.5 * edges(hung)) & (edges(V) > 0.009) & (V[K][..., 1] < cam["chin"] + 0.02)).any(1)]
    for _ in range(2):                                        # taking one layer off can uncover another
        K = K[~over_skin(V, K, heads, {own: picked[own]}, cam)]
    K = K[seen_faces(V, K, heads + [(p["pos"], p["tri"]) for p in solid if "SKIN" not in p["mat"].upper()])]                            # after the push: a crown that began inside the head counts
    K = pieces(K, len(V), max(40, 0.01 * len(K)))
    if long:
        V, K = fall(V, K, picked, cam, [(p["pos"], p["tri"]) for p in solid if "hat" not in p["mat"].lower()])
    # the drawn hairline continues on the head itself, so no bare skin shows between locks
    PV, PF, base = [], [], 0
    for p in solid:
        if not (fp.is_skin(p["mat"]) or ("Body" in p["mat"] and "SKIN" in p["mat"])):
            continue
        n = vertex_normals(p["pos"], p["tri"])
        share, _ = hair_share(p["pos"], p["tri"], n, picked, cam)
        t = p["tri"][(share[p["tri"]] > 0.9).all(1) & (p["pos"][p["tri"]][..., 1] > cam["chin"] + 0.02).all(1)]
        ears = np.abs(p["pos"][:, 0]) > 0.93 * np.abs(solid[0]["pos"][:, 0]).max() if len(solid) else np.zeros(len(n), bool)
        t = t[~ears[t].any(1)]
        # a head is often modelled in two halves: points that touch must move together or the scalp splits down the middle
        _, same = np.unique(np.round(p["pos"], 5), axis=0, return_inverse=True)
        joint = np.zeros((same.max() + 1, 3))
        np.add.at(joint, same.ravel(), n)
        joint = joint[same.ravel()]
        PV.append(p["pos"] + joint / (np.linalg.norm(joint, axis=1, keepdims=True) + 1e-9) * 0.0012)
        PF.append(t + base)
        base += len(n)
    used, inv = np.unique(K, return_inverse=True)
    scalp_v, scalp_f = (np.concatenate(PV), np.concatenate(PF)) if PV else (np.zeros((0, 3)), np.zeros((0, 3), int))
    su, si = np.unique(scalp_f, return_inverse=True) if len(scalp_f) else (np.zeros(0, int), np.zeros(0, int))
    return {"V": np.r_[V[used], scalp_v[su]], "F": np.r_[inv.reshape(-1, 3), si.reshape(-1, 3) + len(used)],
            "hair_faces": len(K), "scalp_faces": len(scalp_f)}


def chains_for(P: np.ndarray, cam: Dict[str, float], origin: np.ndarray) -> Optional[Dict[str, Any]]:
    """Spring chains for lengths that hang below the jaw: a ring of chains, each vertex between two of them."""
    start = cam["chin"] + 0.02
    if (P[:, 1] < start - 0.06).mean() < 0.05:
        return None
    centre = np.array([0.0, float(np.median(P[:, 2]))])
    ang = np.arctan2(P[:, 0] - centre[0], P[:, 2] - centre[1])
    K, LINKS = 10, 4
    step = 2 * np.pi / K
    low = P[:, 1] < start
    nodes: List[Tuple[int, np.ndarray]] = []
    ring: List[Optional[List[int]]] = []
    spans = []
    for k in range(K):
        c = -np.pi + (k + 0.5) * step
        m = low & (np.abs((ang - c + np.pi) % (2 * np.pi) - np.pi) < step * 0.75)
        if m.sum() < 30:
            ring.append(None)
            spans.append(None)
            continue
        bottom = float(np.percentile(P[m, 1], 3))
        ids, parent = [], 0
        for j in range(LINKS + 1):
            y = start + (bottom - start) * j / LINKS
            near = m & (np.abs(P[:, 1] - y) < max((start - bottom) / LINKS, 0.01))
            at = P[near].mean(0) if near.any() else nodes[-1][1] if ids else P[m].mean(0)
            at = np.array([at[0], y, at[2]])
            nodes.append((parent, at))
            parent = len(nodes)
            ids.append(parent)
        ring.append(ids)
        spans.append(bottom)
    if not any(ring):
        return None
    J = np.zeros((len(P), 4), np.uint16)
    W = np.zeros((len(P), 4))
    W[:, 0] = 1
    centres = -np.pi + (np.arange(K) + 0.5) * step
    live = [k for k in range(K) if ring[k]]
    d = np.abs((ang[:, None] - centres[None, live] + np.pi) % (2 * np.pi) - np.pi)
    two = np.argsort(d, 1)[:, :2]
    for v in np.nonzero(P[:, 1] < start + 0.02)[0]:
        a = d[v, two[v]] if len(live) > 1 else np.array([0.0])
        share = np.array([a[1], a[0]]) / max(a.sum(), 1e-9) if len(live) > 1 else np.array([1.0])
        hang = np.clip((start + 0.02 - P[v, 1]) / 0.04, 0, 1)
        slots: Dict[int, float] = {0: 1 - hang}
        for q, part in zip(two[v], share):
            ids = ring[live[q]]
            t = np.clip((start - P[v, 1]) / max(start - spans[live[q]], 1e-6), 0, 1) * LINKS
            j = min(int(t), LINKS - 1)
            slots[ids[j]] = slots.get(ids[j], 0) + hang * part * (1 - (t - j))
            slots[ids[j + 1]] = slots.get(ids[j + 1], 0) + hang * part * (t - j)
        best = sorted(slots.items(), key=lambda kv: -kv[1])[:4]
        total = sum(w for _, w in best)
        for i in range(4):
            J[v, i], W[v, i] = (best[i][0], best[i][1] / total) if i < len(best) else (0, 0)
    names = ["hair_root"] + ["hair_%d" % (i + 1) for i in range(len(nodes))]
    chains = [{"name": "lock_%d" % k, "joints": [names[i] for i in ring[k]], "stiffness": 1.6, "drag": 0.5,
               "gravity_power": 0.05, "gravity_dir": [0, -1, 0], "hit_radius": 0.01} for k in live]
    return {"names": names, "parents": [None] + [p for p, _ in nodes], "at": [np.zeros(3)] + [q - origin for _, q in nodes],
            "J": J, "W": W, "chains": chains}


def without_face(mesh: Dict[str, np.ndarray], picked, cam) -> Tuple[Dict[str, np.ndarray], int]:
    """What the drawings show as skin is not hair. A sculpt is one lump, and a cheek or an ear kept as hair hangs beside the head as a second one. Every face asks the
    drawings it looks toward, the straighter the louder; where most of them see skin it goes, with what little is left alone by that."""
    import scipy.sparse as sp
    from scipy import ndimage
    V, n = mesh["V"], int(mesh["hair_faces"])
    K = mesh["F"][:n]
    N = np.cross(V[K[:, 1]] - V[K[:, 0]], V[K[:, 2]] - V[K[:, 0]])
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
    C, skin, hair = V[K].mean(1), np.zeros(n), np.zeros(n)
    for view, yaw in VIEWS.items():
        if view not in picked or "skin" not in picked[view]:
            continue
        w = np.clip(turn(N, yaw)[:, 2] - 0.25, 0, 1) ** 2
        q = np.clip(pixels(C, cam, yaw).astype(int), 0, RES - 1)
        skin += w * ndimage.binary_erosion(picked[view]["skin"], iterations=3)[q[:, 1], q[:, 0]]
        hair += w * picked[view]["hair"][q[:, 1], q[:, 0]]
    link = sp.coo_matrix((np.ones(K.size), (np.repeat(np.arange(n), 3), K.ravel())), shape=(n, len(V))).tocsr()
    link = link @ link.T                                      # faces that share a point decide together
    much = np.asarray(link.sum(1)).ravel()
    for _ in range(4):
        skin, hair = link @ skin / much, link @ hair / much
    face = skin > 1.25 * hair + 1e-6
    keep = K[~face]
    if not face.any() or len(keep) < 0.5 * n:
        return mesh, 0
    small = pieces_of(keep, len(V)) < 0.004 * n
    keep = keep[~small]
    for _ in range(3):                                        # this cut follows single faces: teeth again
        horn = np.isin(keep, np.flatnonzero(np.bincount(keep.ravel(), minlength=len(V)) == 1)).any(1)
        keep = keep[~horn]
        V = even_edge(V, keep)
    return {**mesh, "V": V, "F": np.r_[keep, mesh["F"][n:]], "hair_faces": len(keep)}, n - len(keep)


def hair_coloured(img: np.ndarray, sample: Dict[str, Any]) -> np.ndarray:
    """Pixels nearer to the sample drawing's hair colours than to its skin or its background."""
    from scipy import ndimage
    from scipy.spatial import cKDTree

    def feel(im):
        im = im.astype(float)
        return np.dstack([im / (im.sum(-1, keepdims=True) + 24) * 420, im.mean(-1) * 0.35])

    known = feel(sample["img"])
    rng = np.random.default_rng(0)

    def palette(mask):
        v = known[ndimage.binary_erosion(mask, iterations=3)]
        return v[rng.choice(len(v), min(len(v), 1500), replace=False)] if len(v) else np.zeros((0, 4))

    other = np.r_[palette(sample["skin"]), palette(~sample["figure"]), feel(img[:8]).reshape(-1, 4)[::16]]
    q = feel(img).reshape(-1, 4)
    near = [cKDTree(c).query(q)[0] for c in (palette(sample["hair"]), other)]
    return ndimage.binary_opening((near[0] < near[1]).reshape(img.shape[:2]), iterations=1)


def onto(img: np.ndarray, hair: np.ndarray, shape: np.ndarray, most: float = 1.35) -> Tuple[np.ndarray, np.ndarray]:
    """A drawing and its hair mask, stretched so that the crown covers the crown of the built hair: (picture, mask)."""
    from scipy import ndimage
    if not hair.any() or not shape.any():
        return img, hair
    box = lambda m: (*np.nonzero(m.any(0))[0][[0, -1]], np.nonzero(m.any(1))[0][0], np.percentile(np.nonzero(m)[0], 80))
    (a, b, c, d), (e, f, g, h) = box(hair), box(shape)
    sx, sy = (np.clip(v, 1 / most, most) for v in ((f - e) / max(b - a, 1), (h - g) / max(d - c, 1)))
    yy, xx = np.mgrid[0:len(shape), 0:shape.shape[1]].astype(float)
    at = [c + (yy - g) / sy, (a + b) / 2 + (xx - (e + f) / 2) / sx]
    out = np.stack([ndimage.map_coordinates(img[..., k].astype(float), at, order=1, mode="nearest") for k in range(3)], -1)
    return np.clip(out, 0, 255).astype(np.uint8), ndimage.map_coordinates(hair.astype(float), at, order=1) > 0.5


def paint_hair(out: Path, mesh: Dict[str, np.ndarray], picked, cam, b: "fp.Bundle", own: str,
               comfy_url: str, seeds: int, log, shaved: bool = False) -> Dict[str, Dict[str, Any]]:
    """Each side of the finished hair, painted by the image model over a picture of the hair itself, so every
    strand lies on the lock it belongs to. Returns {view: {img, ok, miss}}; `ok` is where the picture is hair."""
    from scipy import ndimage
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    tone = np.median(picked[own]["img"][ndimage.binary_erosion(picked[own]["hair"], iterations=6)], 0)
    body = [p for p in bust(b)]
    clay = {"mat": "hair", "pos": mesh["V"], "tri": mesh["F"], "uv": np.zeros((len(mesh["V"]), 2)), "rgb": tone}
    seen = {"front": "seen straight from the front", "left": "in side profile facing left", "right": "in side profile facing right",
            "back": "seen from behind", "top": "seen from directly above, looking down on the crown of the head"}
    comfy, ref, made = None, None, {}
    for view, yaw in PAINT.items():
        guide = shaded(body + [clay], cam, yaw, RES)[0]
        at = out / ("shape_%s.png" % view)
        fresh = not at.is_file() or not np.array_equal(np.asarray(Image.open(at).convert("RGB")), guide)
        Image.fromarray(guide).save(at)
        half = cam["size"] / 2
        parts = [dict(p, pos=toward(p["pos"], cam, yaw)) for p in body + [clay]]
        _, pid, _ = fp.raster(parts, (-half, cam["cy"] - half, cam["size"]), RES)
        ok = pid == len(body)
        if view in picked:                                    # a drawing that lines up with the hair is its paint
            hair = picked[view]["hair"]
            low = ok | hair
            low[int((0.5 - (cam["chin"] - cam["cy"]) / cam["size"]) * RES):] = False   # clothes hide the ends
            miss = 1 - (hair & ok & low).sum() / max(low.sum(), 1)
            if miss < 0.30:
                made[view] = {"img": picked[view]["img"], "ok": ok & hair, "miss": float(miss), "seed": 0, "drawn": True}
                continue
            img, hair = onto(picked[view]["img"], hair, ok)   # hair lifted off a larger head: the drawing, stretched as much
            low = ok | hair
            low[int((0.5 - (cam["chin"] - cam["cy"]) / cam["size"]) * RES):] = False
            miss = 1 - (hair & ok & low).sum() / max(low.sum(), 1)
            log("[lumina] hair: the %s drawing stretched onto the hair, %.0f%% off" % (view, 100 * miss))
            if miss < 0.30:
                made[view] = {"img": img, "ok": ok & hair, "miss": float(miss), "seed": 0, "drawn": True}
                continue
        if shaved:                                            # asked to paint stubble, the image model draws a head of hair
            made[view] = {"img": np.full((RES, RES, 3), tone, np.uint8), "ok": ok, "miss": 0.0, "seed": 0, "drawn": True}
            continue
        for seed in range(1, seeds + 1):
            f = out / ("paint_%s_s%d.png" % (view, seed))
            if fresh or not f.is_file():
                if comfy is None:
                    comfy = Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
                    buf = io.BytesIO()
                    Image.fromarray(picked[own]["img"]).save(buf, "PNG")
                    ref = comfy.upload_image(buf.getvalue(), "lumina_hair_colours.png")
                g = comfy.upload_image(at.read_bytes(), "lumina_hair_shape_%s.png" % view)
                # no words about the cut and no character LoRA here: either one makes the model draw its own hair instead
                prompt = ("Edit picture 1: it is an unfinished model of a head with hair, %s. Paint its hair as finished anime hair, with the "
                          "colours, strands and soft shine of the hair in picture 2. Keep the outline, size and position of every lock "
                          "exactly as in picture 1 and let the strands follow the locks. Do not add or remove hair. Cel shading, "
                          "fine dark strand lines, flat even light, plain light grey background." % seen[view])
                wf = workflow({"comfy": DEFAULTS["comfy"]}, g, seed, prompt, "changed hairstyle, longer hair, extra hair, hat, text, cropped")
                wf["9"] = {"class_type": "LoadImage", "inputs": {"image": ref}}
                wf["4"]["inputs"]["images.image_2"] = ["9", 0]
                f.write_bytes(comfy.run(wf)[0])
                log("[lumina] hair: painted %s, attempt %d" % (view, seed))
            img = np.asarray(Image.open(f).convert("RGB").resize((RES, RES), Image.LANCZOS))
            drawn = hair_coloured(img, picked[own])
            miss = 1 - (drawn & ok).sum() / max((drawn | ok).sum(), 1)
            if view not in made or miss < made[view]["miss"]:
                # highlights and dark strands inside the shape are hair; only a real patch of face or background is not
                stray = ndimage.binary_opening(ok & ~ndimage.binary_closing(drawn, iterations=4), iterations=4)
                made[view] = {"img": img, "ok": ok & ~ndimage.binary_dilation(stray, iterations=5), "miss": float(miss), "seed": seed}
    if comfy is not None:
        comfy.free()
    for p in made.values() if shaved else ():                 # stubble is one tone: the ink round an ear or the skull would lie across it as a seam
        p["img"] = np.clip(tone + np.clip(p["img"].astype(float) - tone, -9, 9), 0, 255).astype(np.uint8)
    for p in made.values():                                   # a drawing lies a little beside the lock it paints, and there a cheek would be painted on the hair
        if p.get("drawn"):
            real = ndimage.binary_closing(hair_coloured(p["img"], picked[own]), iterations=2)
            left = p["ok"] & ndimage.binary_erosion(real, iterations=2, border_value=1)
            if left.sum() > 0.4 * p["ok"].sum():
                p["ok"] = left
    truth = [p["img"][p["ok"]] for p in made.values() if p.get("drawn") and p["ok"].any()]
    if truth:                                                 # painted sides take their tone from the drawings
        want = np.median(np.concatenate(truth), 0)
        for p in made.values():
            if not p.get("drawn") and p["ok"].any():
                gain = np.clip((want + 6) / (np.median(p["img"][p["ok"]], 0) + 6), 0.5, 2.0)
                p["img"] = np.clip(p["img"] * gain, 0, 255).astype(np.uint8)
    return made


def write_hair(path: Path, mesh: Dict[str, np.ndarray], paint, cam, origin: np.ndarray, hangs: bool = True) -> Dict[str, Any]:
    """The painted, optionally skinned hair in the head bone's space."""
    V, F = mesh["V"], mesh["F"]
    N = vertex_normals(V, F)
    # shade from a rounded volume with some of the locks' relief: cel bands stay large and drawn
    centre = np.array([0, np.percentile(V[:, 1], 60), float(np.median(V[:, 2]))])
    round_n = V - centre
    round_n[:, 1] *= 0.6
    round_n /= np.linalg.norm(round_n, axis=1, keepdims=True) + 1e-9
    # a surface that faces inward keeps its own normal: a rounded one would point away from whoever sees it
    soft = N + 1.5 * np.clip((N * round_n).sum(1, keepdims=True) * 2, 0, 1) * round_n
    soft /= np.linalg.norm(soft, axis=1, keepdims=True) + 1e-9
    from .drawn_garment import bake
    skin = bake(V, F, paint, cam, PAINT)
    src, U, I, atlas = skin["src"], skin["uv"], skin["tri"], skin["atlas"]
    P, NN = V[src], soft[src]
    rig = chains_for(V, cam, origin) if hangs else None
    P = P - origin
    png = io.BytesIO()
    Image.fromarray(atlas).save(png, "PNG")
    views, accessors, blob = [], [], b""

    def add(data: bytes) -> int:
        nonlocal blob
        blob += b"\0" * (-len(blob) % 4)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob += data
        return len(views) - 1

    def acc(a: np.ndarray, kind: str, ctype: int, dtype: str, **extra) -> int:
        accessors.append({"bufferView": add(a.astype(dtype).tobytes()), "componentType": ctype, "count": len(a), "type": kind, **extra})
        return len(accessors) - 1

    attrs = {"POSITION": acc(P, "VEC3", 5126, "<f4", min=P.astype("f4").min(0).tolist(), max=P.astype("f4").max(0).tolist()),
             "NORMAL": acc(NN, "VEC3", 5126, "<f4"), "TEXCOORD_0": acc(U, "VEC2", 5126, "<f4")}
    indices = acc(I.reshape(-1), "SCALAR", 5125, "<u4")
    doc: Dict[str, Any] = {"asset": {"version": "2.0"}, "scene": 0, "nodes": [{"mesh": 0, "name": "hair"}], "scenes": [{"nodes": [0]}],
                           "meshes": [{"name": "hair", "primitives": [{"attributes": attrs, "indices": indices, "material": 0}]}]}
    if rig:
        attrs["JOINTS_0"] = acc(rig["J"][src], "VEC4", 5123, "<u2")
        attrs["WEIGHTS_0"] = acc(rig["W"][src], "VEC4", 5126, "<f4")
        inverse = np.tile(np.eye(4), (len(rig["at"]), 1, 1))
        inverse[:, 3, :3] = -np.array(rig["at"])
        for i, name in enumerate(rig["names"]):
            parent = rig["parents"][i]
            at = rig["at"][i] - (rig["at"][parent] if parent is not None else 0)
            node = {"name": name, "translation": [float(x) for x in at]}
            kids = [j + 1 for j, p in enumerate(rig["parents"]) if p == i]
            if kids:
                node["children"] = kids
            doc["nodes"].append(node)
        doc["scenes"][0]["nodes"].append(1)
        doc["nodes"][0]["skin"] = 0
        accessors.append({"bufferView": add(inverse.reshape(-1, 16).astype("<f4").tobytes()), "componentType": 5126, "count": len(inverse), "type": "MAT4"})
        doc["skins"] = [{"joints": list(range(1, len(rig["names"]) + 1)), "skeleton": 1, "inverseBindMatrices": len(accessors) - 1}]
    doc.update(materials=[{"name": "hair", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0}}],
               textures=[{"source": 0, "sampler": 0}], samplers=[{}], images=[{"name": "hair", "bufferView": add(png.getvalue()), "mimeType": "image/png"}])
    doc.update(accessors=accessors, bufferViews=views, buffers=[{"byteLength": len(blob)}])
    path.write_bytes(encode_glb(doc, blob))
    return {"triangles": len(I), "vertices": len(P), "chains": rig["chains"] if rig else [], "atlas": atlas, "P": P + origin, "U": U, "I": I}


# ------------------------------------------------------------------------------------------ driver

def draw_hair(character: str, portrait: str, words: str, length: str, out_dir: str, config: Dict[str, Any],
              lora: Optional[Dict[str, Any]] = None, seeds: int = 2, triangles: int = 14000, spikes: Optional[float] = None, cropped: bool = False, shaved: bool = False,
              log: Callable[[str], None] = print) -> Dict[str, Any]:
    if fp.ndimage is None:
        raise ManifestError("draw-hair needs scipy (install the `forge` extra)")
    from .attachment_compiler import compile_attachment
    cropped = cropped or shaved
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    b = fp.Bundle(character)
    if any("HAIR" in p["mat"].upper() for p in b.prims):
        raise ManifestError("draw-hair: this character still has hair; compile it with hide_materials matching the hair first")
    cam = camera(b, length)
    if (out / "camera.json").is_file():
        old = json.loads((out / "camera.json").read_text())
        if any(abs(old.get(k, 1e9) - cam[k]) > 0.002 for k in cam):
            raise ManifestError("draw-hair: %s was drawn for a different head; use a new --out folder" % out)
        cam = old
    else:
        (out / "camera.json").write_text(json.dumps(cam))
    parts = bust(b)
    for view, yaw in VIEWS.items():
        if not (out / ("guide_%s.png" % view)).is_file():
            Image.fromarray(shaded(parts, cam, yaw, RES)[0]).save(out / ("guide_%s.png" % view))
    draw_views(out, portrait, words, config.get("comfy", ""), lora, seeds, log)
    settled = any(out.glob("head_front_s*.npz"))              # sculpted already, from the drawing chosen then: a finished head keeps it
    picked = choose_drawings(out, seeds, None if settled else 0.5 - (cam["chin"] - cam["cy"]) / cam["size"], log)
    for view in ("front", "left34", "left", "right"):
        pid, _ = unlit(parts, cam, VIEWS[view], RES)
        eyes = np.isin(pid, [i for i, p in enumerate(parts) if fp.is_face(p["mat"]) and any(w in p["mat"] for w in ("Eye", "Brow"))])
        if eyes.any() and without_eyes(picked[view], np.asarray(Image.open(out / ("guide_%s.png" % view)).convert("RGB")), eyes):
            Image.fromarray(picked[view]["hair"] * np.uint8(255)).save(out / ("hair_%s.png" % view))
    if not cropped and config.get("comfy") and not all((out / ("head_front_s%d.npz" % s)).is_file() for s in range(1, seeds + 3)):
        release(config["comfy"])
    trials = []
    for item in [] if cropped else sculpt(out, config.get("mesh") or {}, seeds + 2, 160000, log):   # sculpts are quick, and they vary
        z = np.load(out / item["file"])
        V, F = z["v"].astype(float), z["f"].astype(int)
        flat = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        if (flat * V[F].mean(1)).sum() < 0:                   # faces must look outward
            F = F[:, ::-1]
        miss, V = place(V, picked, cam, item["view"])
        N = vertex_normals(V, F)
        rough = roughness(V, F, N, hair_share(V, F, N, picked, cam)[0])
        trials.append({"file": item["file"], "view": item["view"], "outline_miss": round(miss, 4), "roughness": round(rough, 4),
                       "score": round(miss + 0.4 * rough, 4), "V": V, "F": F})
        log("[lumina] hair: %s outline miss %.3f, roughness %.3f" % (item["file"], miss, rough))
    best = {"file": "grown", "view": "front", "outline_miss": 0.0, "roughness": 0.0} if cropped else min(trials, key=lambda t: t["score"])
    names = [n.get("name") for n in b.g.doc["nodes"]]
    origin = np.asarray(b.g.node_world_matrices()[names.index(b.rig["face"]["head_bone"])])[:3, 3]
    if cropped:
        from .cropped_hair import grow
        mesh, cut_off = grow(picked, cam, b, shaved=shaved), 0
    else:
        from .drawn_garment import tidy                       # cracks between strands closed, noise gone, locks kept
        solid = tidy(best["V"], best["F"], config.get("mesh") or {}, int(triangles / 0.5), voxel=0.0014, close=0.003, smooth=0.0016)
        mesh = carve(*solid, picked, cam, b, best["view"], length == "long", spikes, log)
        mesh, cut_off = without_face(mesh, picked, cam)
    if cut_off:
        log("[lumina] hair: %d triangles were a cheek or an ear in the drawings, and are gone" % cut_off)
    paint = paint_hair(out, mesh, picked, cam, b, best["view"], config.get("comfy", ""), seeds, log, shaved)
    made = write_hair(out / "hair.glb", mesh, paint, cam, origin, length == "long")
    compile_attachment(str(out / "hair.glb"), attachment_id="drawn_hair", slot="hair", bone="head", profile_overrides={"hair": "hair"},
                       spring_chains=made["chains"], out_dir=str(out / "hair_bundle"), painted=True, log=lambda *_: None)
    # review: each drawing above the same view of the result
    shown = bust(b, clothes=True) + [{"mat": "hair", "pos": made["P"], "tri": made["I"], "uv": made["U"], "img": made["atlas"]}]
    sheet = Image.new("RGB", (len(VIEWS) * 512, 1024))
    for i, (view, yaw) in enumerate(VIEWS.items()):
        sheet.paste(Image.fromarray(picked[view]["img"]).resize((512, 512)), (i * 512, 0))
        sheet.paste(Image.fromarray(shaded(shown, cam, yaw, 512)[0]), (i * 512, 512))
    sheet.save(out / "review.png")
    problems = []
    if best["outline_miss"] > 0.14:
        problems.append("the outline differs from the drawings; try more --seeds or simpler hair words")
    if best["roughness"] > 0.24:
        problems.append("the surface is crumpled; try more --seeds")
    if max(p["miss"] for p in paint.values()) > 0.2:
        problems.append("the paint strays from the shape; try more --seeds")
    if made["triangles"] > triangles * 1.4:
        problems.append("%d triangles, over the %d asked for" % (made["triangles"], triangles))
    from . import likeness
    upper = int(RES * 0.52)                                   # the crown: lower down shoulders and collars are in the way
    built = {}
    for v in CHARTS:
        half = cam["size"] / 2
        _, pid, _ = fp.raster([{"pos": toward(mesh["V"], cam, VIEWS[v]), "tri": mesh["F"][: mesh["hair_faces"]], "uv": np.zeros((len(mesh["V"]), 2))}], (-half, cam["cy"] - half, cam["size"]), RES)
        built[v] = (pid >= 0)[:upper]
    rows = likeness.hair({v: picked[v]["hair"][:upper] for v in CHARTS}, built)
    likeness.warn(rows, log)
    report = {"likeness": rows, "spikes": spikes, "picked": best["file"], "trials": [{k: t[k] for k in ("file", "outline_miss", "roughness", "score")} for t in trials],
              "drawings": {v: c["seed"] for v, c in picked.items()}, "paint_miss": {v: round(p["miss"], 4) for v, p in paint.items()}, "hair_words": words, "length": length,
              "triangles": made["triangles"], "scalp_triangles": mesh["scalp_faces"], "spring_chains": len(made["chains"]),
              "sculptor": "none: grown from the skull" if cropped else "TripoSG (MIT)", "lora": lora, "problems": problems, "needs_review": True,
              "use": "attachments: [{slot: hair, bundle: <path to hair_bundle>}]"}
    (out / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    for p in problems:
        log("[lumina] warning: hair: " + p)
    return report


class Generators(dict):
    path = ""

    def __missing__(self, part: str) -> Any:
        raise ManifestError("the generators file %s has no `%s:`, which this command needs" % (self.path, part))


def load_config(path: Optional[str]) -> Dict[str, Any]:
    path = path or os.environ.get("LUMINA_GENERATORS")
    if path and not os.path.isfile(path):
        raise ManifestError("there is no generators file at %s" % path)
    if not path:
        raise ManifestError("this command needs --config (or LUMINA_GENERATORS) naming a generators file like:\n" + GENERATORS)
    with open(path, encoding="utf-8") as fh:
        cfg = Generators(yaml.safe_load(fh) or {})
    cfg.path = path
    fp.READER = dict(cfg.get("face") or {})
    return cfg
