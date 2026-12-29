# SPDX-License-Identifier: MPL-2.0
"""What a redrawn portrait loses first: the hero's own irises, and the marks on their skin (a scar, war paint, a mole's colour).

An image model asked for a level face with the hair out of the way draws a face like the hero's, with eyes and skin of its own taste.
`carry` takes both back from the art: each iris onto the iris the model drew, each mark along the face's 68 landmarks. It adds
nothing: what the art does not show is not invented, and `portrait_drawn.png` keeps the model's own version."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np

EYES = {"left": range(36, 42), "right": range(42, 48)}


def _inside(shape, pts: np.ndarray, grow: float = 0.0) -> np.ndarray:
    from PIL import Image, ImageDraw
    c = pts.mean(0)
    page = Image.new("L", (shape[1], shape[0]))
    ImageDraw.Draw(page).polygon([tuple(map(float, c + (p - c) * (1 + grow))) for p in pts], fill=1)
    return np.asarray(page) > 0


def skin_of(img: np.ndarray, P: np.ndarray) -> np.ndarray:
    r = max(1, int(np.linalg.norm(P[36] - P[45]) * 0.03))
    spots = [(P[a] + P[b]) / 2 for a, b in ((31, 3), (35, 13), (28, 27), (57, 8))]
    return np.median(np.concatenate([img[int(y) - r:int(y) + r + 1, int(x) - r:int(x) + r + 1].reshape(-1, 3) for x, y in spots]).astype(float), 0)


def iris(img: np.ndarray, P: np.ndarray, side: str, skin: np.ndarray) -> Optional[Dict[str, Any]]:
    """The drawn iris of one eye: its mask, centre and radius."""
    from scipy import ndimage
    q = P[list(EYES[side])]
    wide = float(np.linalg.norm(q[0] - q[3]))
    zone = _inside(img.shape, q, 0.22)
    a = img.astype(float)
    light = a.mean(-1)
    white = np.percentile(light[zone], 92) if zone.any() else 255
    if wide < 10 or white < 90:
        return None
    k = np.clip((a @ skin) / (skin @ skin), 0.2, 1.4)
    unlike = np.linalg.norm(a - k[..., None] * skin, axis=-1) > 34    # neither skin in any light
    colour = zone & unlike & (np.ptp(a, axis=-1) > 0.30 * a.max(-1)) & (a.max(-1) > 50)      # nor white nor lash
    if colour.sum() < 0.05 * zone.sum():                      # a grey or black iris: what is dark in the white
        core = _inside(img.shape, q, -0.1)
        colour = core & (light < 0.55 * white)
    lab, n = ndimage.label(ndimage.binary_closing(colour, iterations=max(1, int(wide / 40))))
    if not n:
        return None
    size = np.bincount(lab.ravel())
    size[0] = 0
    m = ndimage.binary_fill_holes(lab == size.argmax())
    ys, xs = np.nonzero(m)
    r = float(np.percentile(xs, 98) - np.percentile(xs, 2)) / 2 + 0.5
    if not 0.10 * wide < r < 0.48 * wide:
        return None
    cx, low = float(np.percentile(xs, 98) + np.percentile(xs, 2)) / 2, float(np.percentile(ys, 99))
    # the lids cover some of it; its lower edge and its width are what is seen
    cy = min(low - r * 1.02 + 0.5, float(ys.mean()) + 0.25 * r)
    yy, xx = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    disc = np.hypot(xx - cx, yy - cy) < r * 1.06
    # pupil, glint and the shaded half under the lid belong to it: all of the disc that lies in the eye's opening
    near = ndimage.binary_dilation(m, iterations=max(1, int(r * 0.12)))
    return {"mask": disc & (_inside(img.shape, q, 0.10) | near), "x": cx, "y": cy, "r": r}


def marks(img: np.ndarray, P: np.ndarray, skin: np.ndarray) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    """Paler or coloured patches on the bare skin of a drawn face. Lines and shadows are darker skin, and are not marks."""
    from scipy import ndimage
    span = float(np.linalg.norm(P[36] - P[45]))
    face = _inside(img.shape, np.r_[P[0:17], P[26:16:-1]], 0.02)
    gone = np.zeros(face.shape, bool)
    for part, grow in ((range(36, 42), 0.55), (range(42, 48), 0.55), (range(48, 60), 0.30), (range(17, 22), 0.3), (range(22, 27), 0.3), ((27, 31, 33, 35), 0.25)):
        gone |= ndimage.binary_dilation(_inside(img.shape, P[list(part)], grow), iterations=max(1, int(span * 0.03)))
    a = img.astype(float)
    k = np.clip((a @ skin) / (skin @ skin), 0.2, 2.0)
    off = np.linalg.norm(a - np.minimum(k, 1.0)[..., None] * skin, axis=-1)
    pale = (a.mean(-1) > skin.mean() + 22) & (off > 30)
    tinted = (np.linalg.norm(a - k[..., None] * skin, axis=-1) > 42) & (a.mean(-1) > 0.5 * skin.mean())
    from .likeness import figure
    m = face & ~gone & (pale | tinted) & ndimage.binary_erosion(figure(img), iterations=max(1, int(span * 0.02)))      # nor the page beside a cheek
    m = ndimage.binary_opening(m, iterations=1)
    # hair comes in from outside the face; a mark lies in it
    round_ = ndimage.binary_dilation(face, iterations=max(2, int(span * 0.06))) & ~face
    lab, n = ndimage.label(m | round_ & (pale | tinted))
    out, found = np.zeros(face.shape, bool), []
    hair = np.median(a[_above(img.shape, P, span)], 0) if _above(img.shape, P, span).any() else None
    for j in range(1, n + 1):
        own = (lab == j) & m
        if own.sum() < 0.0016 * span * span * 4:
            continue
        tone = np.median(a[own], 0)
        if hair is not None:
            kh = np.clip((tone @ hair) / max(hair @ hair, 1), 0.3, 1.6)
            if np.linalg.norm(tone - kh * hair) < 40:         # a lock over the cheek
                continue
        ys, xs = np.nonzero(own)
        if P[17:27, 1].mean() > ys.mean():                    # above the brows it is a fringe's shine, not skin
            continue
        out |= own
        found.append({"at": [round(float(xs.mean()), 1), round(float(ys.mean()), 1)], "share_of_face": round(float(own.sum() / face.sum()), 4),
                      "colour": "#%02x%02x%02x" % tuple(int(v) for v in tone)})
    return out, found


def _above(shape, P, span):
    m = np.zeros(shape[:2], bool)
    y = int(P[17:27, 1].min() - 0.55 * span)
    x0, x1 = int(P[19, 0]), int(P[24, 0])
    if y > 2:
        m[max(0, y - int(0.15 * span)):y, max(x0, 0):x1] = True
    return m


def carry(art: np.ndarray, A: np.ndarray, new: np.ndarray, B: np.ndarray) -> Tuple[np.ndarray, Dict[str, Any], List[str]]:
    """(portrait with the art's own irises and marks, what was carried, what to look at)."""
    from scipy import ndimage
    from scipy.interpolate import RBFInterpolator
    out, did, said = new.astype(float).copy(), {"irises": [], "marks": []}, []
    sa, sb = skin_of(art, A), skin_of(new, B)
    span_a, _span_b = np.linalg.norm(A[36] - A[45]), np.linalg.norm(B[36] - B[45])

    def sample(x, y, sharpen=0.0):
        src = art.astype(float)
        if sharpen:                                           # small art drawn up large: its edges back
            src = np.clip(src + sharpen * (src - np.stack([ndimage.gaussian_filter(src[..., k], 1.0) for k in range(3)], -1)), 0, 255)
        return np.stack([ndimage.map_coordinates(src[..., k], [y, x], order=3, mode="nearest") for k in range(3)], -1)
    for side in EYES:
        a, b = iris(art, A, side, sa), iris(new, B, side, sb)
        if a is None or b is None:
            said.append("the %s iris could not be read in the %s; the drawn one stays" % (side, "art" if a is None else "portrait"))
            continue
        if a["r"] < 5:
            said.append("the art's %s iris is only %.0f pixels wide: give a larger picture with --details" % (side, 2 * a["r"]))
        ys, xs = np.nonzero(b["mask"])
        u, v = a["x"] + (xs - b["x"]) / b["r"] * a["r"], a["y"] + (ys - b["y"]) / b["r"] * a["r"]
        core = ndimage.binary_erosion(a["mask"], iterations=1) if a["r"] > 5 else a["mask"]
        i = ndimage.distance_transform_edt(~core, return_distances=False, return_indices=True)
        q = np.clip(np.c_[v, u].round().astype(int), 0, [art.shape[0] - 1, art.shape[1] - 1])
        inside = core[q[:, 0], q[:, 1]]                       # under the lid carry the nearest seen of it on
        v, u = np.where(inside, v, i[0][q[:, 0], q[:, 1]]), np.where(inside, u, i[1][q[:, 0], q[:, 1]])
        was = np.median(new[b["mask"]], 0)
        soft = np.clip(ndimage.distance_transform_edt(b["mask"])[ys, xs] / max(1.0, 0.06 * b["r"]), 0, 1)[:, None]
        got = np.clip(sample(u, v, 0.8), 0, 255)
        if np.median(got, 0).max() < 24 < np.median(new[b["mask"]], 0).max():      # narrowed eyes: the lid's line and the pupil cover the art's iris, and nothing of its colour is left
            said.append("the art's %s iris shows no colour under its lid; the one the portrait was drawn with stays" % side)
            continue
        out[ys, xs] = out[ys, xs] * (1 - soft) + got * soft
        did["irises"].append({"side": side, "from_px": round(2 * a["r"], 1), "colour_drawn": "#%02x%02x%02x" % tuple(int(c) for c in was),
                              "colour": "#%02x%02x%02x" % tuple(int(c) for c in np.median(got, 0))})
    m, found = marks(art, A, sa)
    here, _ = marks(new, B, sb)
    if found:
        jaw = np.r_[0:17, 27:36, 36:48, 48:60]
        to_art = RBFInterpolator(B[jaw], A[jaw], kernel="thin_plate_spline", smoothing=span_a * 0.02)
        ys, xs = np.nonzero(_inside(new.shape, np.r_[B[0:17], B[26:16:-1]], 0.03))
        q = np.concatenate([to_art(p) for p in np.array_split(np.c_[xs, ys].astype(float), max(1, len(xs) // 20000))])
        near = ndimage.gaussian_filter(m.astype(float), max(0.8, 0.007 * span_a))
        w = np.clip((ndimage.map_coordinates(near, [q[:, 1], q[:, 0]], order=3, mode="constant") - 0.40) / 0.16, 0, 1)[:, None]
        page = np.zeros(new.shape[:2], bool)
        page[ys, xs] = w[:, 0] > 0.5
        if (page & here).sum() > 0.6 * max(page.sum(), 1):
            did["marks"] = [dict(f, kept_by="the model") for f in found]
        else:
            i = ndimage.distance_transform_edt(~ndimage.binary_erosion(m, iterations=1) if span_a > 90 else ~m, return_distances=False, return_indices=True)
            k = np.clip(q[:, ::-1].round().astype(int), 0, [art.shape[0] - 1, art.shape[1] - 1])
            deep = m[k[:, 0], k[:, 1]]
            v, u = np.where(deep, q[:, 1], i[0][k[:, 0], k[:, 1]]), np.where(deep, q[:, 0], i[1][k[:, 0], k[:, 1]])
            got = np.clip(sample(u, v) * (sb / np.maximum(sa, 1)), 0, 255)
            out[ys, xs] = out[ys, xs] * (1 - w) + got * w
            did["marks"] = found
    return np.clip(out, 0, 255).astype(np.uint8), did, said
