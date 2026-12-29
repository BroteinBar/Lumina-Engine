# SPDX-License-Identifier: MPL-2.0
"""Does a step's result look like the hero's art? Numbers and advice, never a change.

The recipe always wins: nothing here edits a shape, a colour or a recipe. Each difference is one row,

    {"part": "wraps", "what": "reach", "art": [0.20, 1.95], "made": [-0.26, 1.03], "say": "..."}

and `say` names the recipe field that would close the gap, so a person or a model can decide. draw-portrait, draw-hair and
draw-outfit call it by themselves and put the rows under `likeness` in report.json; `lumina-compile check-likeness` looks at a
finished character beside the art.

Along an arm everything is counted on one scale, the same as in the recipe: 0 is the elbow, 1 the wrist, 2 the knuckles,
below 0 the upper arm."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

SHOULDER, ELBOW, WRIST, HIP, KNEE, ANKLE = {"left": 5, "right": 6}, {"left": 7, "right": 8}, {"left": 9, "right": 10}, {"left": 11, "right": 12}, {"left": 13, "right": 14}, {"left": 15, "right": 16}
KNUCKLES = {"left": [96, 100, 104, 108], "right": [117, 121, 125, 129]}


def row(part: str, what: str, art: Any, made: Any, say: str) -> Dict[str, Any]:
    tidy = lambda v: [round(float(x), 3) for x in v] if isinstance(v, (list, tuple, np.ndarray)) else round(float(v), 3) if isinstance(v, (float, np.floating)) else v
    return {"part": part, "what": what, "art": tidy(art), "made": tidy(made), "say": say}


def warn(rows: Sequence[Dict[str, Any]], log: Callable[[str], None]) -> None:
    for r in rows:
        log("[lumina] likeness: %s, %s: %s" % (r["part"], r["what"], r["say"]))


def hexed(c: Sequence[float]) -> str:
    return "#%02x%02x%02x" % tuple(int(np.clip(round(float(v)), 0, 255)) for v in c)


# ------------------------------------------------------------------------------------------ colours

def off_shade(px: np.ndarray, colour: Sequence[float]) -> np.ndarray:
    """How far pixels are from a colour in any light: the shade is free between deep shadow and full light, the hue is not."""
    c = np.asarray(colour, float)
    k = np.clip((px @ c) / max(float(c @ c), 1.0), 0.45, 1.25)
    return np.linalg.norm(px - k[..., None] * c, axis=-1) + 22 * np.abs(np.log(np.maximum(k, 1e-3)))


def nearest(px: np.ndarray, colours: Dict[str, Sequence[float]]) -> np.ndarray:
    """The name of the colour each pixel belongs to."""
    names = list(colours)
    return np.array(names)[np.stack([off_shade(px.astype(float), colours[n]) for n in names]).argmin(0)]


def page_of(img: np.ndarray) -> np.ndarray:
    return np.median(np.concatenate([img[:12].reshape(-1, 3), img[:, :6].reshape(-1, 3)]).astype(float), 0)


def figure(img: np.ndarray, near: float = 14) -> np.ndarray:
    """What is drawn on a plain page, pale things too: the page is only what can be reached from the edge without crossing a line."""
    from scipy import ndimage
    far = np.abs(img.astype(float) - page_of(img)).max(-1)
    lab, _ = ndimage.label(far <= near)
    edge = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    return ndimage.binary_opening(~np.isin(lab, edge[edge > 0]), iterations=1)


def busy(img: np.ndarray, own: np.ndarray) -> float:
    """How much fine drawing a surface carries: the mean step between a pixel and its surroundings, outlines left out."""
    from scipy import ndimage
    inner = ndimage.binary_erosion(own, iterations=4)
    if inner.sum() < 150:
        return float("nan")
    y = img.astype(float).mean(-1)
    w = ndimage.gaussian_filter(own.astype(float), 3)
    calm = ndimage.gaussian_filter(np.where(own, y, 0), 3) / np.maximum(w, 1e-3)
    return float(np.abs(y - calm)[inner].mean())


# --------------------------------------------------------------------------------------------- limbs

def arm_points(P: np.ndarray, side: str) -> Optional[np.ndarray]:
    """Shoulder, elbow, wrist and knuckles of one drawn arm; None when it is out of the picture or not sure."""
    if min(P[ELBOW[side], 2], P[WRIST[side], 2]) < 2.0:
        return None
    return np.stack([P[SHOULDER[side], :2], P[ELBOW[side], :2], P[WRIST[side], :2], P[KNUCKLES[side], :2].mean(0)])


def on_arm(line: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Points at `t` along the arm: 0 elbow, 1 wrist, 2 knuckles, -1 as far up the upper arm as the forearm is long."""
    sh, el, wr, kn = line
    up = (sh - el) / max(np.linalg.norm(sh - el), 1e-6) * np.linalg.norm(wr - el)
    t = np.asarray(t, float)[:, None]
    return np.where(t < 0, el - t * up, np.where(t < 1, el + t * (wr - el), wr + (t - 1) * (kn - wr)))


def strip(img: np.ndarray, A: np.ndarray, B: np.ndarray, wide: float) -> np.ndarray:
    """Pixels across the line at each point: (points, samples, 3). `B` is the direction of the line there."""
    n = np.c_[-B[:, 1], B[:, 0]] / np.maximum(np.linalg.norm(B, axis=1, keepdims=True), 1e-6)
    s = np.linspace(-wide, wide, 7)
    q = (A[:, None] + n[:, None] * s[None, :, None]).round().astype(int)
    inside = (q[..., 0] >= 0) & (q[..., 0] < img.shape[1]) & (q[..., 1] >= 0) & (q[..., 1] < img.shape[0])
    q = np.clip(q, 0, [img.shape[1] - 1, img.shape[0] - 1])
    out = img[q[..., 1], q[..., 0]].astype(float)
    out[~inside] = np.nan
    return out


def run_of(is_it: np.ndarray, t: np.ndarray, gap: float = 0.10) -> Optional[Tuple[float, float]]:
    """Where a piece begins and ends: the longest stretch, small breaks (a fold, a shadow) bridged."""
    from scipy import ndimage
    step = t[1] - t[0]
    m = ndimage.binary_closing(np.pad(is_it, 20), iterations=max(1, int(gap / step / 2)))[20:-20]
    lab, n = ndimage.label(m)
    if not n:
        return None
    k = np.bincount(lab.ravel())[1:].argmax() + 1
    w = np.nonzero(lab == k)[0]
    return float(t[w[0]] - step / 2), float(t[w[-1]] + step / 2)


def along_arm(img: np.ndarray, P: np.ndarray, side: str, colours: Dict[str, Sequence[float]], want: str) -> Optional[Tuple[float, float]]:
    """From where to where a colour covers a drawn arm, on the recipe's scale."""
    line = arm_points(P, side)
    if line is None:
        return None
    t = np.arange(-0.9, 2.3, 0.02)
    A = on_arm(line, t)
    if ((A < 3) | (A > np.array(img.shape[1::-1]) - 4)).any(1)[(t > -0.2) & (t < 1.9)].any():
        return None                                           # this arm runs out of the picture
    px = strip(img, A, np.gradient(A, axis=0), 0.10 * float(np.linalg.norm(line[2] - line[1])))
    ok = ~np.isnan(px[..., 0])
    name = nearest(np.nan_to_num(px), colours)
    return run_of(((name == want) & ok).sum(1) >= 4, t)


def skin_tone(img: np.ndarray, P: np.ndarray) -> Optional[np.ndarray]:
    """The hero's lit skin, from the cheeks and the bridge of the nose."""
    f = P[23:91]
    if len(f) < 68 or np.median(f[:, 2]) < 1.0:
        return None
    size = np.linalg.norm(f[36, :2] - f[45, :2])
    if size < 6:
        return None
    r = max(1, int(size * 0.05))
    got = []
    for a, b in ((31, 3), (35, 13), (28, 28)):
        x, y = ((f[a, :2] + f[b, :2]) / 2).astype(int)
        got.append(img[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1].reshape(-1, 3))
    got = np.concatenate(got).astype(float)
    return np.median(got, 0) if len(got) else None


# ------------------------------------------------------------------------------------------- outfit

def outfit(art: Dict[str, np.ndarray], points: Dict[str, np.ndarray], pieces: Sequence[Dict[str, Any]], made: Dict[str, Dict[str, Any]],
           body: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The clothes beside the art. `made[name]`: {"reach": (from, to)} for arm pieces, {"top": m}, {"at": m, "tall": m}, {"img", "own"} for looks.
    `body`: heights in metres of shoulder, hip, knee and ankle."""
    out: List[Dict[str, Any]] = []
    front, P = art["front"], points["front"]
    skin = skin_tone(front, P)
    colours = {p["name"]: p["colour"] for p in pieces if p.get("colour") is not None and p["kind"] in ("shoes", "fitted", "coat", "cuffs", "band")}
    palette = {**colours, "page": page_of(front), "ink": (24.0, 20, 20)}
    if skin is not None:
        palette["skin"] = skin
        palette["skin in shade"] = skin * 0.62
    ink_is_cloth = [n for n, c in colours.items() if np.mean(c) < 70]
    if ink_is_cloth:
        palette.pop("ink")
    trunk = np.stack([(P[SHOULDER["left"], :2] + P[SHOULDER["right"], :2]) / 2, (P[HIP["left"], :2] + P[HIP["right"], :2]) / 2])
    metre = float((trunk[1] - trunk[0])[1] / max(body["shoulder"] - body["hip"], 1e-3))        # pixels
    for p in pieces:
        n, m = p["name"], made.get(p["name"])
        if n not in colours or m is None:
            continue
        if p["kind"] == "cuffs" and m.get("reach"):
            got = [r for view in ("front", "back") if view in art for side in ("left", "right")
                   for r in [along_arm(art[view], points[view], side, dict(palette, page=page_of(art[view])), n)] if r and r[1] - r[0] > 0.25]
            if got:
                a, b = np.median([g[0] for g in got]), np.median([g[1] for g in got])
                far = max(abs(a - m["reach"][0]), abs(b - m["reach"][1]))
                if far > 0.12:
                    out.append(row(n, "reach", [a, b], m["reach"], "the art has it from %.2f to %.2f along the arm (0 elbow, 1 wrist, 2 knuckles), here it runs from %.2f to %.2f. "
                                   "`reach: [%.2f, %.2f]` on this piece follows the art" % (a, b, *m["reach"], round(a, 2), round(b, 2))))
        if p["kind"] == "shoes" and m.get("top"):
            tops = []
            for side in ("left", "right"):
                k, a = P[KNEE[side]], P[ANKLE[side]]
                if min(k[2], a[2]) < 2.0:
                    continue
                t = np.arange(0.0, 1.0, 0.02)
                A = k[None, :2] + t[:, None] * (a - k)[None, :2]
                edge = _shaft_top(front, A, a[:2] - k[:2], metre)
                if edge is not None:
                    tops.append(body["knee"] + float(t[edge]) * (body["ankle"] - body["knee"]))
            if tops and abs(np.mean(tops) - m["top"]) > 0.05:
                out.append(row(n, "top", float(np.mean(tops)), m["top"], "in the art the shaft ends about %.2f m above the floor, here at %.2f. `top: %.2f` follows the art" % (np.mean(tops), m["top"], np.mean(tops))))
        if p["kind"] == "band" and m.get("at"):
            out += _band(front, trunk, metre, palette, p, m, body)
    for p in pieces:
        m = made.get(p["name"]) or {}
        if "img" in m and p["kind"] in ("shoes", "fitted", "coat", "cuffs"):
            out += looks(p, m, front, P, palette)
    return out


def _shaft_top(img: np.ndarray, A: np.ndarray, way: np.ndarray, metre: float) -> Optional[int]:
    """Where a boot begins on a drawn shin: the strongest long line across the leg, or change of colour."""
    from scipy import ndimage
    px = strip(img, A, np.tile(way, (len(A), 1)), 0.045 * metre)
    if np.isnan(px).any():
        return None
    y = px.mean(1)
    step = np.linalg.norm(ndimage.uniform_filter1d(y, 5, axis=0, origin=-2) - ndimage.uniform_filter1d(y, 5, axis=0, origin=2), axis=1)
    line = np.linalg.norm(y - ndimage.median_filter(y, (11, 1)), axis=1)     # a dark hem across the whole leg
    score = step + line
    score[:4] = score[-14:] = 0                               # the knee's folds and the instep are not hems
    k = int(score.argmax())
    return k if score[k] > 18 else None


def _band(img, trunk, metre, palette, p, m, body) -> List[Dict[str, Any]]:
    from scipy import ndimage
    out, n = [], p["name"]
    y0, y1 = int(trunk[0, 1]), int(min(trunk[1, 1] + 0.75 * (trunk[1, 1] - trunk[0, 1]), img.shape[0] - 1))
    half = int(0.30 * metre)
    x0 = int(max(trunk[:, 0].mean() - half, 0))
    part = img[y0:y1, x0:int(trunk[:, 0].mean() + half)]
    own = ndimage.binary_opening(nearest(part.reshape(-1, 3), palette).reshape(part.shape[:2]) == n, iterations=2)
    # column by column, so that a slanting sash is not read as a thin one; its hanging ends are the few long columns
    runs = []
    for c in range(own.shape[1]):
        lab, k = ndimage.label(own[:, c])
        if k:
            j = np.bincount(lab)[1:].argmax() + 1
            r = np.nonzero(lab == j)[0]
            runs.append((r[0], r[-1] + 1))
    if len(runs) < 0.12 * metre:
        return out
    runs = np.array(runs, float)
    long = np.percentile(runs[:, 1] - runs[:, 0], 70)         # shaded folds and buckles break some columns short
    mid = np.median(runs[np.abs(runs[:, 1] - runs[:, 0] - long) <= max(3, 0.25 * long)].mean(1))
    a, b = mid - long / 2, mid + long / 2
    rows = np.arange(int(a), max(int(b), int(a) + 1))
    height = lambda r: body["shoulder"] - (y0 + r - trunk[0, 1]) / metre
    at, tall = float(height(rows.mean())), float(len(rows) / metre)
    if abs(at - m["at"]) > 0.035:
        out.append(row(n, "height", at, m["at"], "in the art it sits %.2f m above the floor, here at %.2f. `height: %.2f` follows the art" % (at, m["at"], at)))
    if not 0.5 < m["tall"] / max(tall, 1e-3) < 2.0:
        out.append(row(n, "tall", tall, m["tall"], "in the art it is about %.0f mm tall, here %.0f. `tall: %.3f` follows the art" % (tall * 1000, m["tall"] * 1000, tall)))
    low = own.copy()
    low[:rows[-1] + int(0.03 * metre)] = False
    lab, k = ndimage.label(low)
    if k:
        size = np.bincount(lab.ravel())
        size[0] = 0
        big = np.isin(lab, np.nonzero(size > (0.05 * metre) ** 2)[0])
        if big.any():
            ys, xs = np.nonzero(big)
            long = float((ys.max() - rows[-1]) / metre)
            side = "left" if xs[ys < np.percentile(ys, 30)].mean() + x0 > trunk[:, 0].mean() else "right"
            have = float(m.get("tails", 0.0))
            if long > 0.08 and abs(long - have) > 0.08:
                out.append(row(n, "tails", long, have, "the art has ends of this cloth hanging %.2f m below it on the hero's %s, here %s. `sash: {side: %s, tails: %.2f}` ties it with a knot and hanging ends"
                               % (long, side, "%.2f m" % have if have else "none", side, long)))
    return out


def looks(p: Dict[str, Any], m: Dict[str, Any], art: np.ndarray, P: np.ndarray, palette: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Colour and fine detail of one piece, the art against the same view of the result at the same size."""
    out, n = [], p["name"]
    own = zone(art, P, p["kind"], palette, n)
    if own is None or own.sum() < 300 or m["own"].sum() < 300:
        return out
    mine = m["own"].copy()                                    # a shirt and trousers in one piece: the same cloth on both sides
    mine[m["own"]] = nearest(m["img"][m["own"]], palette) == n
    if mine.sum() < 0.1 * m["own"].sum():
        mine = m["own"]
    a, b = np.median(art[own], 0), np.median(m["img"][mine], 0)
    if np.linalg.norm(a - b) > 42:
        out.append(row(n, "colour", hexed(a), hexed(b), "in the art it is %s, here %s; check the piece's drawings, and `colour`" % (hexed(a), hexed(b))))
    x, y = busy(art, own), busy(m["img"], mine)
    if np.isfinite(x) and np.isfinite(y) and y > 1.6 * x and y - x > 2.5:
        out.append(row(n, "detail", x, y, "its surface is %.1f times as busy as in the art. `detail: %.2f` calms the paint" % (y / max(x, 0.1), np.clip(x / y, 0.2, 1.0))))
    return out


def zone(img: np.ndarray, P: np.ndarray, kind: str, palette: Dict[str, Any], name: str) -> Optional[np.ndarray]:
    """Where in the art to read a piece: along the bones it is worn on, in its own colour."""
    from PIL import ImageDraw
    page = Image.new("L", img.shape[1::-1])
    d = ImageDraw.Draw(page)
    size = float(np.linalg.norm((P[SHOULDER["left"], :2] + P[SHOULDER["right"], :2] - P[HIP["left"], :2] - P[HIP["right"], :2]) / 2))

    def limb(a, b, w):
        d.line([tuple(map(float, a)), tuple(map(float, b))], fill=255, width=max(2, int(w * size)))
    for s in ("left", "right"):
        if kind == "shoes":
            k, a = P[KNEE[s], :2], P[ANKLE[s], :2]
            limb(k + 0.45 * (a - k), a, 0.16)
        elif kind == "cuffs":
            limb(P[ELBOW[s], :2] + 0.25 * (P[WRIST[s], :2] - P[ELBOW[s], :2]), P[WRIST[s], :2], 0.12)
        else:
            limb(P[SHOULDER[s], :2] + 0.15 * (P[HIP[s], :2] - P[SHOULDER[s], :2]), P[HIP[s], :2], 0.35)
    m = np.asarray(page) > 0
    out = np.zeros(m.shape, bool)
    out[m] = nearest(img[m], palette) == name
    from scipy import ndimage
    out = ndimage.binary_closing(out, iterations=2) & m
    return out if out.any() else None


# --------------------------------------------------------------------------------------------- hair

def spikes(mask: np.ndarray) -> Dict[str, float]:
    """An outline in two numbers: how much of its hull it fills, and how much of its rim is points (share of the hull's radius
    between the tips and the hollows beside them)."""
    from scipy.spatial import ConvexHull
    from scipy.ndimage import gaussian_filter1d
    ys, xs = np.nonzero(mask)
    if len(ys) < 50:
        return {"fill": 1.0, "points": 0.0}
    q = np.c_[xs, ys].astype(float)
    hull = ConvexHull(q)
    c = q.mean(0)
    th = np.linspace(-np.pi, np.pi, 720, endpoint=False)
    a, r = np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0]), np.hypot(*(q - c).T)
    far = np.zeros(720)
    np.maximum.at(far, ((a + np.pi) / (2 * np.pi) * 720).astype(int) % 720, r)
    keep = far > 0
    far = np.interp(th, th[keep], far[keep], period=2 * np.pi)
    smooth = gaussian_filter1d(far, 24, mode="wrap")
    return {"fill": float(len(q) / hull.volume), "points": float(np.abs(far - smooth).mean() / smooth.mean())}


def hair(drawn: Dict[str, np.ndarray], built: Dict[str, np.ndarray]) -> List[Dict[str, Any]]:
    """Outlines of the hair, view by view."""
    out = []
    a = {v: spikes(drawn[v]) for v in drawn if v in built}
    b = {v: spikes(built[v]) for v in a}
    if a:
        p, q = (float(np.mean([k[v]["points"] for v in a])) for k in (a, b))
        f, g = (float(np.mean([k[v]["fill"] for v in a])) for k in (a, b))
        if p > 0.03 and q < 0.72 * p:
            out.append(row("hair", "spikes", p, q, "the drawn outline is made of separate points, the result's is smoother (%.0f%% of them left). `--spikes 1.0` builds a lock at every drawn point; more gives longer ones" % (100 * q / p)))
        if g - f > 0.06:
            out.append(row("hair", "outline fill", f, g, "gaps between the drawn locks are filled in; `--spikes` above 1 opens them"))
        wide = float(np.mean([np.ptp(np.nonzero(built[v].any(0))[0]) / max(np.ptp(np.nonzero(drawn[v].any(0))[0]), 1) for v in a if built[v].any() and drawn[v].any()]))
        if not 0.88 < wide < 1.15:
            out.append(row("hair", "width", 1.0, wide, "the hair is %.0f%% as wide as drawn; compare head size and hair in review.png" % (100 * wide)))
    return out


# ------------------------------------------------------------------------------------------- pictures

def side_by_side(cells: Sequence[Tuple[str, np.ndarray]], path: Path, tall: int = 720) -> None:
    from PIL import ImageDraw
    ims = []
    for name, im in cells:
        im = Image.fromarray(im)
        im = im.resize((max(1, int(im.width * tall / im.height)), tall), Image.LANCZOS)
        ImageDraw.Draw(im).text((8, 6), name, fill=(200, 40, 40))
        ims.append(im)
    sheet = Image.new("RGB", (sum(i.width for i in ims), tall), "white")
    x = 0
    for im in ims:
        sheet.paste(im, (x, 0))
        x += im.width
    sheet.save(path)


# ------------------------------------------------------------------------------- a finished character

def wearing(folder: str, arm: float = 50.0, legs: float = 0.0) -> Tuple[Any, List[Dict[str, Any]]]:
    """A compiled character with everything it carries on, arms lowered: (body, layers to draw). Needs no display."""
    from . import drawn_garment as dg
    from .gltf_io import Gltf
    body = dg.Body(folder, arm, legs=legs)
    layers = body.drawable()
    for a in body.b.rig.get("attachments") or []:
        at = (Path(folder) / a["bundle"]).resolve()
        note = at / "attachment_bundle.json"
        if a.get("bone") not in body.joints or not note.is_file():
            continue
        rig = json.loads(note.read_text())
        g = Gltf.load(str(at / rig.get("model_file", "attachment.glb")))
        mats = {m["name"]: m for m in rig["materials"]}
        i = body.joints.index(a["bone"])
        world = g.node_world_matrices()
        move = np.asarray(a.get("offset_pos") or [0, 0, 0], float)
        for k, node in enumerate(g.doc["nodes"]):
            if "mesh" not in node:
                continue
            for prim in g.doc["meshes"][node["mesh"]]["primitives"]:
                P = g.read_accessor(prim["attributes"]["POSITION"]).astype(float)
                if "skin" not in node:
                    P = P @ np.asarray(world[k])[:3, :3].T + np.asarray(world[k])[:3, 3]
                P = (P * float(a.get("scale") or 1.0) + move + body.rest[a["bone"]]) @ body.D[i, :3, :3].T + body.D[i, :3, 3]
                m = mats.get(g.doc["materials"][prim["material"]]["name"], {}) if "material" in prim else {}
                rgb = np.array((m.get("albedo_mean") or [0.4, 0.4, 0.4])[:3], float)
                rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.maximum(rgb, 1e-9) ** (1 / 2.4) - 0.055) * 255
                img = np.asarray(Image.open(at / m["albedo_texture"]).convert("RGBA")) if m.get("albedo_texture") else None
                uv = g.read_accessor(prim["attributes"]["TEXCOORD_0"]).astype(float) if "TEXCOORD_0" in prim["attributes"] else np.zeros((len(P), 2))
                layers.append({"mat": "%s:%s" % (a["slot"], m.get("name", "")), "slot": a["slot"], "pos": P, "uv": uv, "rgb": rgb, "img": img, "alpha": None,
                               "tri": g.read_accessor(prim["indices"]).reshape(-1, 3).astype(int)})
    return body, layers


def character(folder: str, art: Dict[str, str], out: str, log: Callable[[str], None] = print) -> Dict[str, Any]:
    """`lumina-compile check-likeness`: a compiled character beside its art, with a picture sheet (`likeness.png`) made without a display."""
    from . import drawn_hair as dh
    from . import face_portrait as fp
    from . import tied
    at = Path(out)
    at.mkdir(parents=True, exist_ok=True)
    pics = {k: np.asarray(Image.open(v).convert("RGB")) for k, v in art.items() if v}
    points = fp.detect({k: v for k, v in pics.items() if k in ("front", "back")}, whole=True)
    P, rows = points["front"], []
    hang = [np.degrees(np.arctan2(P[WRIST[s], 1] - P[SHOULDER[s], 1], abs(P[WRIST[s], 0] - P[SHOULDER[s], 0]))) for s in ("left", "right") if P[WRIST[s], 2] > 2]
    # legs as far apart as in the art: trousers and plates fitted to a wide stance bulge at the hip when they are drawn with the feet together. A skirt on springs hangs from the hips, and stays there
    note = json.loads((Path(folder) / "lumina_rig.json").read_text())
    apart = [np.degrees(np.arctan2(abs(P[ANKLE[s], 0] - P[HIP[s], 0]), P[ANKLE[s], 1] - P[HIP[s], 1])) for s in ("left", "right") if min(P[ANKLE[s], 2], P[HIP[s], 2]) > 2]
    skirt = any(x in str(c.get("name", "")).lower() for x in ("skirt", "_tail_") for c in note.get("spring_chains") or [])
    body, layers = wearing(folder, float(np.clip(np.mean(hang), 20, 75)) if hang else 50.0, 0.0 if skirt or not apart else float(np.clip(np.mean(apart), 0, 14)))
    tall = max(q["pos"][:, 1].max() for q in layers)
    cam = {"size": float(tall * 1.10), "cy": float(tall / 2), "cz": 0.0, "chin": 0.0}
    res = 1100
    view = {k: dh.shaded(layers, cam, yaw, res, smooth=True)[0] for k, yaw in (("front", 0), ("three-quarter", 40), ("left side", 90), ("back", 180))}
    used = np.nonzero(np.any([(np.abs(v.astype(int) - 238).max(-1) > 6).any(0) for v in view.values()], 0))[0]
    view = {k: v[:, max(used[0] - 12, 0):used[-1] + 12] for k, v in view.items()}
    pid, flat = dh.unlit(layers, cam, 0, res)
    head = float(body.at("head")[1])
    close = {"size": float((tall - head) * 1.75), "cy": float(head + 0.42 * (tall - head)), "cz": 0.0, "chin": 0.0}
    faces = {k: dh.shaded(layers, close, yaw, res, smooth=True)[0] for k, yaw in (("face", 0), ("face, three-quarter", 40), ("face, side", 90))}
    # the same stretch of the same limb, in the art and here
    metre_art = np.linalg.norm((P[SHOULDER["left"], :2] + P[SHOULDER["right"], :2] - P[HIP["left"], :2] - P[HIP["right"], :2]) / 2)
    mine = {b: dh.pixels(body.at(b)[None], cam, 0, res)[0] for b in body.joints}
    metre = float(np.linalg.norm((mine["leftUpperArm"] + mine["rightUpperArm"] - mine["leftUpperLeg"] - mine["rightUpperLeg"]) / 2))
    t = np.arange(0.04, 0.99, 0.04)
    for side in ("left", "right"):
        arm = arm_points(P, side)
        lines = [("%s forearm and hand" % side, arm[1:] if arm is not None else None, dh.pixels(tied.arm_line(body, side)[1:], cam, 0, res), ("elbow", "wrist", "knuckles")),
                 ("%s upper arm" % side, arm[:2] if arm is not None else None, dh.pixels(tied.arm_line(body, side)[:2], cam, 0, res), ("shoulder", "elbow"))]
        for name, a, b, legs in (("thigh", HIP, KNEE, ("UpperLeg", "LowerLeg")), ("shin", KNEE, ANKLE, ("LowerLeg", "Foot"))):
            ok = min(P[a[side], 2], P[b[side], 2]) > 2
            lines.append(("%s %s" % (side, name), np.stack([P[a[side], :2], P[b[side], :2]]) if ok else None, np.stack([mine[side + legs[0]], mine[side + legs[1]]]),
                          ("hip", "knee") if name == "thigh" else ("knee", "ankle")))
        for name, A, B, ends in lines:
            if A is None or ((A < 3) | (A > np.array(pics["front"].shape[1::-1]) - 4)).any():
                continue
            n = len(A) - 1
            s = (t[:, None] + np.arange(n)[None]).T.ravel()
            at_ = lambda L: np.stack([np.interp(s, np.arange(n + 1), L[:, k]) for k in range(2)], 1)
            px = [np.nanmedian(strip(im, at_(L), np.gradient(at_(L), axis=0), 0.03 * m), 1) for im, L, m in ((pics["front"], A, metre_art), (flat, B, metre))]
            k = np.clip((px[0] * px[1]).sum(1) / np.maximum((px[1] ** 2).sum(1), 1), 0.7, 1.4)
            gap = run_of(np.linalg.norm(px[0] - k[:, None] * px[1], axis=1) > 48, s, 0.08)
            if gap and gap[1] - gap[0] > 0.10:
                own = (s >= gap[0]) & (s <= gap[1])
                c = [hexed(np.median(q[own], 0)) for q in px]
                rows.append(row(name, "colour", c[0], c[1], "between %.2f and %.2f (0 %s, %s) the art is %s and the character %s" % (
                    gap[0], gap[1], ends[0], ", ".join("%d %s" % (i + 1, e) for i, e in enumerate(ends[1:])), c[0], c[1])))
    # the head: its size against the body, its hair's outline
    hair = [i for i, q in enumerate(layers) if q.get("slot") == "hair" or "HAIR" in q["mat"].upper()]
    if hair:
        tone = np.median(flat[np.isin(pid, hair)], 0) if np.isin(pid, hair).any() else None
        art_fig, eyes = figure(pics["front"]), P[[1, 2], 1].mean()
        chin = P[23 + 8, 1]
        reach = lambda fig, y0, y1: spikes(fig[max(int(y0), 0):int(y1)])
        top_a, top_b = np.nonzero(art_fig.any(1))[0][0], np.nonzero((pid >= 0).any(1))[0][0]
        face_a = (chin - eyes) / metre_art
        eye = [q for q in ("leftEye", "rightEye") if q in mine]
        if eye:
            skin = np.concatenate([q["pos"] for q in body.layers if "Face" in q["mat"]])
            low = dh.pixels(np.array([[0, skin[:, 1].min(), 0]]), cam, 0, res)[0, 1]
            face_b = (low - np.mean([mine[q][1] for q in eye])) / metre
            if not 0.90 < face_b / face_a < 1.11:
                rows.append(row("head", "size", 1.0, face_b / face_a, "from eyes to chin the face is %.0f%% of the art's size against the body; multiply `head_scale` by %.2f" % (100 * face_b / face_a, face_a / face_b)))
            a, b = reach(art_fig, top_a, eyes), reach(pid >= 0, top_b, np.mean([mine[q][1] for q in eye]))
            if a["points"] > 0.03 and b["points"] < 0.72 * a["points"]:
                rows.append(row("hair", "spikes", a["points"], b["points"], "the art's outline is more pointed; draw the hair again with `--spikes 1.0` or more"))
        if tone is not None:
            m = nearest(pics["front"][top_a:int(eyes)].reshape(-1, 3), {"hair": tone, "page": page_of(pics["front"])}).reshape(-1, pics["front"].shape[1]) == "hair"
            c = np.median(pics["front"][top_a:int(eyes)][m & art_fig[top_a:int(eyes)]], 0) if (m & art_fig[top_a:int(eyes)]).any() else tone
            if np.linalg.norm(c - tone) > 40:
                rows.append(row("hair", "colour", hexed(c), hexed(tone), "in the art it is %s, here %s" % (hexed(c), hexed(tone))))
    rows += [r for r in shapes(pics["front"], P, metre_art, pid >= 0, mine, metre)]
    warn(rows, log)
    cells = [("art, " + k, v) for k, v in pics.items() if k != "face"] + list(view.items())
    side_by_side(cells, at / "likeness.png")
    side_by_side(([("art", pics["face"])] if "face" in pics else []) + list(faces.items()), at / "likeness_face.png")
    report = {"character": str(folder), "art": art, "rows": rows, "pictures": ["likeness.png", "likeness_face.png"], "changed": "nothing: these are warnings"}
    (at / "likeness.json").write_text(json.dumps(report, indent=1) + "\n")
    return report


def shapes(art: np.ndarray, P: np.ndarray, metre_art: float, built: np.ndarray, mine: Dict[str, np.ndarray], metre: float) -> List[Dict[str, Any]]:
    """How wide the clothed legs and arms stand, limb by limb."""
    fig, out = figure(art), []

    def width(on, A, B, u, C=None, D=None):                   # C, D: the other leg; wide trousers touch, and each has its own half
        d = (B - A) / max(np.linalg.norm(B - A), 1e-6)
        n, c, w = np.array([-d[1], d[0]]), A + (B - A) * u, 0.0
        for s in (1, -1):
            r = np.arange(0, 0.6 * np.linalg.norm(B - A), 0.5)
            q = np.clip((c + n * r[:, None] * s).astype(int), 0, [on.shape[1] - 1, on.shape[0] - 1])
            stop = ~on[q[:, 1], q[:, 0]]
            if C is not None:
                other = C + (D - C) * u
                stop |= np.linalg.norm(c + n * r[:, None] * s - other, axis=1) < np.linalg.norm(c - other) / 2
            off = np.nonzero(stop)[0]
            w += r[off[0]] if len(off) else np.nan
        return w
    twin = {"left": "right", "right": "left"}
    for name, a, b, m, us, say in (("lower leg", KNEE, ANKLE, ("LowerLeg", "Foot"), (0.15, 0.25, 0.35), "`loose` on the trousers gives the legs room"),
                                   ("thigh", HIP, KNEE, ("UpperLeg", "LowerLeg"), (0.75, 0.85, 0.95), "`loose` on the trousers gives the legs room"),
                                   ("upper arm", SHOULDER, ELBOW, ("UpperArm", "LowerArm"), (0.6, 0.7, 0.8), "`upper_arm_thickness_scale` on the body")):
        x = [width(fig, P[a[s], :2], P[b[s], :2], u, *((P[a[twin[s]], :2], P[b[twin[s]], :2]) if a is not SHOULDER else ())) / metre_art for s in ("left", "right") if min(P[a[s], 2], P[b[s], 2]) > 2 for u in us]
        y = [width(built, mine[s + m[0]], mine[s + m[1]], u, *((mine[twin[s] + m[0]], mine[twin[s] + m[1]]) if a is not SHOULDER else ())) / metre for s in ("left", "right") for u in us]
        x, y = np.nanmedian(x) if np.isfinite(x).any() else np.nan, np.nanmedian(y) if np.isfinite(y).any() else np.nan
        if np.isfinite(x) and np.isfinite(y) and not 0.80 < y / x < 1.25:
            out.append(row(name, "width", x, y, "%.0f%% as wide as in the art, clothes included; %s" % (100 * y / x, say if y < x else say.replace("gives the legs room", "is more than the art has"))))
    return out
