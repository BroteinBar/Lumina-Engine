# SPDX-License-Identifier: MPL-2.0
"""A drawn neck laid onto the head's own: tendons, hollows and the shadow under the jaw, from a front and a side drawing of the bare neck.

A smooth column in one skin tone reads as a blob next to a drawn face. Only light and dark are taken from the drawings, as a share of their own skin tone, so the neck keeps the
face's colour. Both drawings are measured by their outline: a point a third of the way across the neck gets what is drawn a third of the way across.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict

import numpy as np
from PIL import Image
from scipy import ndimage

HIDDEN = np.array([0.70, 0.60, 0.54])                         # what a jaw or hair covers in the drawing lies in its shadow


STYLE = ("Redraw picture 1 with the same drawing style and the same strong contrast as picture 2. Same person, same outline, same size and position, bare neck and shoulders. "
         "The %sneck is strongly defined as in picture 2: %s, all with crisp dark ink lines and hard edged two-tone cel shadows clearly darker than the skin, and one wide dark cast shadow directly under the jaw. "
         "A beard ends in a clean dark edge at the jaw; the neck has no hair.")
VIEWS = {"front": "the two long neck tendons run from behind the ears down to the pit of the throat in a V, a dark hollow lies on both sides of the throat between them, the trapezius muscles rise behind",
         "side": "the long neck tendon runs from behind the ear diagonally down and forward to the pit of the throat, with a dark hollow in front of it and another behind it, before the trapezius muscle"}
TURN = ("Show the same person in exact side view, a profile looking to the left, the head level, one eye visible, bare neck and shoulders, on the same plain light ground. Same face, same hair, same drawing style, same size.")
NEVER = "armour, collar, clothes, soft shading, smooth neck, beard on the neck"


def draw(bust: str, style: str, out_dir: str, cfg: Dict[str, Any], side: str = "", words: str = "", seed: int = 2, log: Callable[[str], None] = print) -> Dict[str, str]:
    """A bust with a bare neck, and a picture that shows how his art is drawn -> front.png and side.png for `face_portrait: {neck: ...}`."""
    from .forge.comfy import Comfy
    from .sculpted_suit import edit, png
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    comfy = Comfy(cfg["comfy"], 900)
    read = lambda p: png(np.asarray(Image.open(p).convert("RGB")))
    if not side:
        turned = out / "turned.png"
        if not turned.is_file():
            turned.write_bytes(edit(comfy, read(bust), None, TURN, "three-quarter view, two eyes, " + NEVER, seed, "neck_turn"))
        side = str(turned)
    made = {}
    for view, src in (("front", bust), ("side", side)):
        to = out / (view + ".png")
        if not to.is_file():
            to.write_bytes(edit(comfy, read(src), read(style), STYLE % (words.strip() + " " if words.strip() else "", VIEWS[view]), NEVER, seed, "neck_" + view))
        made[view] = str(to)
    log("[lumina] neck: look at %(front)s and %(side)s (clean lines, no grain, a profile that looks to the left); delete one and give another --seed to have it again" % made)
    return made


def outline(img: np.ndarray) -> np.ndarray:
    """The figure on its plain ground."""
    a = img.astype(float)
    ground = np.median(np.r_[a[:12].reshape(-1, 3), a[: len(a) // 3, :12].reshape(-1, 3), a[: len(a) // 3, -12:].reshape(-1, 3)], 0)
    on = ndimage.binary_fill_holes(ndimage.binary_closing(np.abs(a - ground).sum(-1) > 60, iterations=2))
    lab, n = ndimage.label(on)
    return lab == 1 + np.argmax(np.bincount(lab.ravel())[1:]) if n else on


def profile_chin(on: np.ndarray) -> int:
    """The row of the chin's underside in a profile that looks to the left: where the front edge jumps back to the throat."""
    rows = np.nonzero(on.any(1))[0]
    top, low = rows[0], rows[-1]
    edge = np.array([np.nonzero(on[r])[0][0] for r in rows], float)
    step = max(len(rows) // 40, 4)
    jump = edge[step:] - edge[:-step]
    a, b = int(0.35 * len(jump)), int(0.85 * len(jump))
    return int(top + a + np.argmax(jump[a:b]) + step // 2) if low > top + 3 * step else int(low)


def share(img: np.ndarray, tone: np.ndarray) -> np.ndarray:
    return np.clip(img.astype(float) / np.maximum(tone, 1), 0.18, 1.06)


def look_up(img: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.stack([ndimage.map_coordinates(img[..., c], [y, x], order=1, mode="nearest") for c in range(3)], -1)


def bare(pic: np.ndarray, red: np.ndarray, chin: int, on: np.ndarray) -> np.ndarray:
    """A profile with its hair, beard and ear gone: what they cover lies in their shadow. The beard is told by its strokes, for its colour is that of a shadow on skin."""
    a = pic.mean(-1)
    n = max(len(a) // 60, 5)
    busy = np.sqrt(np.clip(ndimage.uniform_filter(a ** 2, n) - ndimage.uniform_filter(a, n) ** 2, 0, None))
    hair = ndimage.binary_opening((red > 0.10) & (a < 0.85), iterations=3)
    rows = np.arange(len(a))[:, None]
    inside = ndimage.binary_erosion(on, iterations=n)                         # the ink of the outline is as busy as a beard
    lab, k = ndimage.label(ndimage.binary_opening((busy > 0.075) & inside & ~hair & (rows < chin + n // 2) & (rows > chin - len(a) // 5), iterations=max(n // 2, 2)))
    beard = np.zeros_like(on)
    if k:                                                                     # the patch that reaches furthest forward sits on the jaw
        big = [i for i in range(1, k + 1) if (lab == i).sum() > 0.004 * a.size]
        beard = lab == min(big, key=lambda i: np.nonzero(lab == i)[1].min()) if big else beard
    beard = ndimage.binary_dilation(beard, iterations=n // 2)
    gone = ndimage.binary_dilation(hair, iterations=n // 3) | ~on
    back = 0
    for r in range(chin + n // 2, -1, -1):                                    # everything ahead of the back of the jaw is face
        at = np.nonzero(beard[r])[0]
        back = max(back, at.max()) if len(at) else back
        gone[r, :back] = True
    soft = ndimage.gaussian_filter(ndimage.binary_dilation(gone, iterations=2).astype(float), 2.0)[..., None]
    return pic * (1 - soft) + HIDDEN * soft


def lay(tex: np.ndarray, body: Dict[str, Any], F: np.ndarray, tone: np.ndarray, front: np.ndarray, side: np.ndarray, LF: np.ndarray, deep: float = 0.15) -> np.ndarray:
    """`tex` with the neck painted. `F`: the face's landmarks on the head, metres; `LF`: those of the front drawing, pixels."""
    from .face_portrait import poly_mask, raster
    from .head_fit import normals_of, smooth
    from .portrait import skin_tone
    P, w = body["pos"], tex.shape[1]
    chin, mid = F[8, 1], F[27:31, 0].mean()
    near = (np.abs(P[:, 1] - chin) < deep + 0.05) & (np.abs(P[:, 0] - mid) < 0.17)
    tri = body["tri"][near[body["tri"]].all(1)]
    if not len(tri):
        return tex
    N = normals_of(P, body["tri"])
    flat = lambda q: dict(pos=np.c_[body["uv"][:, 0], 1 - body["uv"][:, 1], np.zeros(len(P))], tri=tri, uv=q)
    _, pid, xy = raster([flat(P[:, :2])], (0, 0, 1), w)
    zn = raster([flat(np.c_[P[:, 2], N[:, 2]])], (0, 0, 1), w)[2]
    on = pid >= 0
    x, y, z, nz = xy[..., 0][on] - mid, xy[..., 1][on], zn[..., 0][on], zn[..., 1][on]
    drop = chin - y
    # the neck's own outline by height, from the front and from the side
    levels = np.arange(-0.14, deep + 0.02, 0.004)
    half, ahead, behind = [], [], []
    Q = P[near]
    for d in levels:
        r = Q[np.abs(chin - Q[:, 1] - d) < 0.006]
        core = r[np.abs(r[:, 0] - mid) < 0.05]
        half.append(np.abs(r[:, 0] - mid).max() if len(r) else np.nan)
        ahead.append(core[:, 2].max() if len(core) else np.nan)
        behind.append(core[:, 2].min() if len(core) else np.nan)
    good = lambda v: np.interp(levels, levels[~np.isnan(v)], np.array(v)[~np.isnan(v)])
    half, ahead, behind = (ndimage.gaussian_filter1d(good(np.array(v, float)), 3.5, mode="nearest") for v in (half, ahead, behind))

    # front
    size = np.linalg.norm(F[2] - F[14]) / np.linalg.norm(LF[2] - LF[14])
    shape = outline(front)
    c, r0 = LF[27:31, 0].mean(), LF[8, 1]
    row = lambda d, k, h: np.clip(np.round(r0 + d / k).astype(int), 0, h - 1)
    width = np.array([np.ptp(np.nonzero(shape[j])[0]) / 2 if shape[j].any() else 1 for j in row(levels, size, len(shape))])
    width = ndimage.gaussian_filter1d(width, 2.5, mode="nearest")
    centre = np.array([np.nonzero(shape[j])[0].mean() if shape[j].any() else c for j in row(levels, size, len(shape))])
    pic = share(front, skin_tone(LF, front))
    jaw = poly_mask(front.shape, np.r_[LF[0:17], LF[[24, 19]]], 3)
    pic[jaw] = HIDDEN
    u = x / np.interp(drop, levels, half)
    from_front = look_up(pic, np.interp(drop, levels, centre) + u * np.interp(drop, levels, width), r0 + drop / size)

    # side, for both sides
    shape_s = outline(side)
    r1, top_s = profile_chin(shape_s), np.nonzero(shape_s.any(1))[0][0]
    size_s = (r0 - np.nonzero(shape.any(1))[0][0]) * size / max(r1 - top_s, 1)      # both drawings show the same head from the hair's top to the chin
    rows = np.clip(np.round(r1 + np.maximum(levels, 0.012) / size_s).astype(int), 0, len(shape_s) - 1)
    first = np.array([np.nonzero(shape_s[j])[0][0] if shape_s[j].any() else 0 for j in rows], float)
    last = np.array([np.nonzero(shape_s[j])[0][-1] if shape_s[j].any() else 1 for j in rows], float)
    first, last = (ndimage.gaussian_filter1d(v, 2.5, mode="nearest") for v in (first, last))
    skin_s = np.median(side[shape_s & (np.abs(share(side, skin_tone(LF, front)) - 1).max(-1) < 0.12)], 0)
    pic_s = share(side, skin_s)
    pic_s.mean(-1)
    red = side[..., 0].astype(float) / (side.astype(float).sum(-1) + 1) - skin_s[0] / skin_s.sum()
    pic_s = bare(pic_s, red, r1, shape_s)
    under = np.maximum(drop, 0.012)                                           # above the chin the front edge is the face's: the throat just below it goes on measuring
    t = (np.interp(under, levels, ahead) - z) / np.maximum(np.interp(under, levels, ahead) - np.interp(under, levels, behind), 1e-3)
    fx, lx = np.interp(under, levels, first), np.interp(under, levels, last)
    from_side = look_up(pic_s, fx + np.clip(t, 0, 1) * (lx - fx), r1 + drop / size_s)

    k = smooth((nz - 0.74) / 0.08)[:, None]
    light = from_side * (1 - k) + from_front * k
    keep = (smooth((deep - drop) / 0.02) * smooth((drop + 0.13) / 0.01) * smooth((nz + 0.75) / 0.2))[:, None]
    out = tex.astype(float)
    old = out[on][:, :3]
    out[on, :3] = old * (1 - keep) + np.clip(tone * light, 0, 255) * keep
    grown = ndimage.distance_transform_edt(~on, return_indices=True)
    rim = ~on & (grown[0] < 4)
    out[rim, :3] = out[grown[1][0][rim], grown[1][1][rim], :3]
    return np.clip(out, 0, 255).astype(np.uint8)


def collar_rim(clothes: np.ndarray, middle: np.ndarray, low: float, bins: int = 48) -> np.ndarray:
    """How high the clothes stand round the neck, for each direction; the lowest neighbour counts, for a gap is seen through."""
    d = clothes[:, [0, 2]] - middle
    r = np.linalg.norm(d, axis=1)
    k = ((np.arctan2(d[:, 0], d[:, 1]) / (2 * np.pi) % 1) * bins).astype(int) % bins
    top = np.full(bins, low)
    ok = r < 0.24
    np.maximum.at(top, k[ok], clothes[ok, 1])
    return ndimage.gaussian_filter1d(ndimage.minimum_filter1d(top, 3, mode="wrap"), 1.0, mode="wrap")


def tucked(tex: np.ndarray, body: Dict[str, Any], clothes: np.ndarray, colour, chin: float, deep: float = 0.03) -> np.ndarray:
    """The neck below a stiff collar's rim as the cloth he wears under it. Nobody sees it while he stands; when he bends, the collar gapes and bare skin would show."""
    from .face_portrait import raster
    P, w = body["pos"], tex.shape[1]
    near = (P[:, 1] > chin - 0.30) & (P[:, 1] < chin + 0.06) & (np.abs(P[:, 0]) < 0.24)
    tri = body["tri"][near[body["tri"]].all(1)]
    if not len(tri) or not len(clothes):
        return tex
    ring = P[(np.abs(P[:, 1] - chin + 0.04) < 0.02) & (np.abs(P[:, 0]) < 0.15)]
    middle = (ring[:, [0, 2]].min(0) + ring[:, [0, 2]].max(0)) / 2
    flat = lambda q: dict(pos=np.c_[body["uv"][:, 0], 1 - body["uv"][:, 1], np.zeros(len(P))], tri=tri, uv=q)
    _, pid, xy = raster([flat(P[:, :2])], (0, 0, 1), w)
    z = raster([flat(np.c_[P[:, 2], P[:, 2]])], (0, 0, 1), w)[2][..., 0]
    on = pid >= 0
    x, y = xy[..., 0][on], xy[..., 1][on]
    rim = collar_rim(clothes, middle, chin - 0.30)
    a = (np.arctan2(x - middle[0], z[on] - middle[1]) / (2 * np.pi) % 1) * len(rim) - 0.5
    height = np.interp(a, np.arange(-1, len(rim) + 1), np.r_[rim[-1], rim, rim[0]])
    k = np.clip((height - deep - y) / 0.002, 0, 1)[:, None]
    fold = 0.86 + 0.14 * np.sin(2 * np.pi * (y / 0.011 + 0.25 * np.sin(x * 70)))      # it is quilted
    out = tex.astype(float)
    out[on, :3] = out[on][:, :3] * (1 - k) + np.asarray(colour, float) * fold[:, None] * k
    grown = ndimage.distance_transform_edt(~on, return_indices=True)
    rimmed = ~on & (grown[0] < 4)
    out[rimmed, :3] = out[grown[1][0][rimmed], grown[1][1][rimmed], :3]
    return np.clip(out, 0, 255).astype(np.uint8)
