# SPDX-License-Identifier: MPL-2.0
"""Facial landmarks on a front-facing anime portrait, without a learned detector.

Anime faces are drawn in flat skin colour with dark, saturated features, which makes them easy to
read geometrically:

* skin: pixels near the skin colour sampled on the cheeks, and its connected region around the
  image centre (holes filled: eyes, brows, mouth sit inside it);
* eyes: the two largest non-skin blobs inside the face's upper half, one either side of the centre
  line (iris + lashes);
* brows: the dark blobs above each eye;
* mouth: the darkest horizontal feature on the centre line between the eyes and the chin;
* chin: the lowest skin row on the centre line; jaw width: the skin span at mouth height.

All coordinates are pixels in the portrait. `detect` raises LandmarkError when a feature is missing,
so a bad portrait fails loudly instead of warping a face onto the wrong place.
"""
from __future__ import annotations

from typing import Any, Dict

import numpy as np
from scipy import ndimage


class FaceLandmarkError(ValueError):
    pass


def skin_mask(rgb: np.ndarray, skin: np.ndarray, tol: float = 48.0) -> np.ndarray:
    return np.linalg.norm(rgb.astype(np.float64) - skin, axis=2) < tol


def detect(rgb: np.ndarray) -> Dict[str, Any]:
    h, w = rgb.shape[:2]
    img = rgb.astype(np.float64)
    lum = img @ np.array([0.2126, 0.7152, 0.0722])
    # find the face: the largest warm skin-hued region in the upper three quarters (portraits are
    # framed anywhere from tight close-ups to half-body), then sample the skin colour inside it,
    # keeping its brighter half (lines and nostrils are darker)
    r, g, bch = img[..., 0], img[..., 1], img[..., 2]
    warm = (r > 95) & (g > 40) & (bch > 20) & (r > g) & (r > bch) & ((r - np.minimum(g, bch)) > 15)
    warm[int(0.75 * h):] = False
    wl, wn = ndimage.label(ndimage.binary_opening(warm, iterations=2))
    if wn == 0:
        raise FaceLandmarkError("no skin-coloured region found")
    k = int(np.argmax(ndimage.sum(warm, wl, np.arange(1, wn + 1)))) + 1
    inner = ndimage.binary_erosion(wl == k, iterations=3)
    pix = img[inner] if inner.sum() > 50 else img[wl == k]
    pl = pix @ np.array([0.2126, 0.7152, 0.0722])
    skin = np.median(pix[pl >= np.median(pl)], axis=0)
    sm = skin_mask(img, skin)
    lab, n = ndimage.label(sm)
    cy, cxs = ndimage.center_of_mass(wl == k)
    seed = lab[int(cy), int(cxs)]
    if seed == 0:
        vals, cnt = np.unique(lab[wl == k], return_counts=True)
        cnt[vals == 0] = 0
        seed = int(vals[np.argmax(cnt)])
    if seed == 0:
        raise FaceLandmarkError("no skin at the face centre")
    face = ndimage.binary_fill_holes(ndimage.binary_closing(lab == seed, iterations=6))
    ys, xs = np.nonzero(face)
    top, _bot = ys.min(), ys.max()
    cx = float(np.median(xs))
    # chin: lowest face row near the centre column
    col = face[:, int(cx) - 3:int(cx) + 4].any(axis=1)
    chin_y = float(np.nonzero(col)[0].max())
    # features: non-skin pixels inside the (filled) face region
    feat = face & ~sm
    feat = ndimage.binary_opening(feat, iterations=1)
    flab, fn = ndimage.label(feat)
    if fn == 0:
        raise FaceLandmarkError("no facial features inside the skin region")
    idx = np.arange(1, fn + 1)
    area = ndimage.sum(feat, flab, idx)
    com = np.array(ndimage.center_of_mass(feat, flab, idx))      # (row, col)
    dark = ndimage.mean(lum, flab, idx)
    face_h = chin_y - top
    face_w = float(np.ptp(xs)) or 1.0
    (com[:, 0] > top + 0.15 * face_h) & (com[:, 0] < top + 0.62 * face_h)
    eyes = {}
    # eyes: irises are the most saturated, fairly bright colour on an anime face. Bangs often cover
    # the forehead, so the skin's top edge can sit right at the eyes: search a window around it.
    mx, mn = img.max(axis=2), img.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    win = np.zeros(sm.shape, bool)
    r0, r1 = int(max(top - 0.25 * face_h, 0)), int(top + 0.55 * face_h)
    win[r0:r1, int(xs.min()):int(xs.max()) + 1] = True
    iris = win & (sat > 0.45) & (mx > 110) & ~sm
    darkm = win & (lum < 0.35 * float(skin @ np.array([0.2126, 0.7152, 0.0722]))) & ~sm
    for side, sgn in (("left", -1), ("right", 1)):                 # image left = the character's right eye
        found = None
        for mask in (iris, darkm):
            ml, mn_ = ndimage.label(ndimage.binary_opening(mask, iterations=1))
            if not mn_:
                continue
            ii = np.arange(1, mn_ + 1)
            ar = ndimage.sum(mask, ml, ii)
            cm = np.array(ndimage.center_of_mass(mask, ml, ii))
            cand = (sgn * (cm[:, 1] - cx) > 0.06 * face_w) & (sgn * (cm[:, 1] - cx) < 0.48 * face_w) & (ar > 0.0015 * face_w * face_h)
            if cand.any():
                k2 = ii[cand][np.argmax(ar[cand])]
                rr, cc = np.nonzero(ml == k2)
                found = {"center": [float(cc.mean()), float(rr.mean())], "box": [int(cc.min()), int(rr.min()), int(cc.max()), int(rr.max())]}
                break
        if found is None:
            raise FaceLandmarkError("could not find the %s eye" % ("image-left" if sgn < 0 else "image-right"))
        eyes[side] = found
    eye_y = (eyes["left"]["center"][1] + eyes["right"]["center"][1]) * 0.5
    eye_dx = abs(eyes["right"]["center"][0] - eyes["left"]["center"][0])
    # brows: darkest blob centred above each eye
    brows = {}
    for side in ("left", "right"):
        ex, ey = eyes[side]["center"]
        eb = eyes[side]["box"]
        cand = (com[:, 0] < eb[1]) & (com[:, 0] > eb[1] - 0.35 * eye_dx) & (np.abs(com[:, 1] - ex) < 0.45 * eye_dx)
        if cand.any():
            k = idx[cand][np.argmin(dark[cand] - 0.002 * area[cand])]
            r, c = np.nonzero(flab == k)
            brows[side] = [float(c.mean()), float(r.mean())]
        else:
            brows[side] = [ex, eb[1] - 0.18 * eye_dx]
    # mouth: darkest centre-line feature between the eyes and the chin (lower 40% of that span)
    lo = eye_y + 0.55 * (chin_y - eye_y)
    hi = chin_y - 0.06 * (chin_y - eye_y)
    cand = (com[:, 0] > lo) & (com[:, 0] < hi) & (np.abs(com[:, 1] - cx) < 0.25 * eye_dx)
    if cand.any():
        k = idx[cand][np.argmin(dark[cand])]
        r, c = np.nonzero(flab == k)
        mouth = {"center": [float(c.mean()), float(r.mean())], "left": float(c.min()), "right": float(c.max())}
    else:
        # a closed anime mouth can be a hair-thin line: fall back to the darkest row there
        rows = np.arange(int(lo), int(hi))
        strip = lum[rows, int(cx) - 6:int(cx) + 7].mean(axis=1)
        my = float(rows[int(np.argmin(strip))])
        mouth = {"center": [cx, my], "left": cx - 0.15 * eye_dx, "right": cx + 0.15 * eye_dx}
    my = int(mouth["center"][1])
    row = np.nonzero(face[my])[0]
    jaw = [float(row.min()), float(row.max())] if len(row) else [cx - eye_dx, cx + eye_dx]
    nose_y = eye_y + 0.55 * (mouth["center"][1] - eye_y)
    # top of the hair: first row (over the head's width) that differs from the background colour
    bgc = np.median(np.concatenate([img[:8, :8].reshape(-1, 3), img[:8, -8:].reshape(-1, 3)]), axis=0)
    cols = slice(int(cx - 0.6 * face_w), int(cx + 0.6 * face_w))
    fg_rows = np.nonzero((np.linalg.norm(img[:, cols] - bgc, axis=2) > 30).any(axis=1))[0]
    hair_top = float(fg_rows.min()) if len(fg_rows) else float(top)
    erow = np.nonzero(face[int(eye_y)])[0]
    cheek = [float(erow.min()), float(erow.max())] if len(erow) else jaw
    return {"size": [w, h], "skin_rgb": [round(float(v), 1) for v in skin], "center_x": cx, "face_top": float(top),
            "chin": [cx, chin_y], "eyes": eyes, "brows": brows, "mouth": mouth, "nose": [cx, float(nose_y)],
            "jaw": jaw, "cheek": cheek, "hair_top": hair_top, "eye_distance": float(eye_dx),
            "symmetry": round(1.0 - abs((eyes["left"]["center"][0] + eyes["right"]["center"][0]) * 0.5 - cx) / max(eye_dx, 1.0), 4)}


def anchor_points(lm: Dict[str, Any]) -> np.ndarray:
    """The ordered control points used to warp a portrait: eyes, brows, nose, mouth corners and
    centre, chin, jaw ends at mouth height. (12, 2) pixels."""
    e, b, m = lm["eyes"], lm["brows"], lm["mouth"]
    my = m["center"][1]
    return np.array([e["left"]["center"], e["right"]["center"], b["left"], b["right"], lm["nose"],
                     [m["left"], my], [m["right"], my], m["center"], lm["chin"],
                     [lm["jaw"][0], my], [lm["jaw"][1], my],
                     [lm["center_x"], lm["face_top"]]], dtype=np.float64)
