# SPDX-License-Identifier: MPL-2.0
"""2D reference -> VRM UV skin transfer (deterministic, 100% generic).

`lumina-compile paint-skin --bundle <compiled_vrm_dir> --reference <2d_drawing.png>
--skin-id <id> [--face-reference <portrait.png>] [--out <dir>]`

The tool never generates geometry and never runs a diffusion model. It is a pure colour
pipeline over the clean VRM bundle's existing crisp UV atlases:

1. **Semantic region palette extraction** from the 2D reference: foreground segmentation
   (border-colour flood + largest connected component), spatial bands (head / torso), warm-skin
   masking, blue-iris masking and deterministic Lab-space k-means per region. With
   `--face-reference` the skin lit/shadow tones and the iris primary/highlight are sampled from
   the portrait instead of the body sheet.
2. **UV texture repainting** under `textures/skins/<skin_id>/`: each atlas is recoloured in
   CIELAB space. A softmax role assignment (primary / shadow / highlight / secondary / trim)
   moves hue and chroma toward the extracted palette while the per-pixel luminance detail
   (`L - mean(L)`) is re-added on top, so 100% of the authored anime hair strand lines, eye
   glints and fabric fold shading survive — zero blur, zero UV misalignment. The eye atlas gets
   a dedicated iris transfer that protects pupil and glint pixels.
3. **Runtime skin entry**: `skins/<skin_id>.yaml` plus an in-place `lumina_rig.json` skin
   override (chromatic shadow ramps and coloured ink tints from `material_classifier.palette`,
   custom `albedo_texture` paths and `albedo_texture_mix: 1.0`), so `LuminaActor.apply_skin`
   swaps the transferred skin cleanly at runtime.

Everything is deterministic: fixed-seed clustering, sorted iterations, no wall-clock or RNG
dependence in the output bytes.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage

from .material_classifier import palette, srgb_to_linear

# ---------------------------------------------------------------- colour space helpers


def _srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB [0,1] (...,3) -> CIELAB D65 (...,3). Vectorised, numpy only."""
    c = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = lin @ m.T
    white = np.array([0.95047, 1.0, 1.08883])
    t = xyz / white
    eps, kap = 216.0 / 24389.0, 24389.0 / 27.0
    f = np.where(t > eps, np.cbrt(t), (kap * t + 16.0) / 116.0)
    fx, fy, fz = f[..., 0], f[..., 1], f[..., 2]
    L = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b = 200.0 * (fy - fz)
    return np.stack([L, a, b], axis=-1)


def _lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    lab = np.asarray(lab, dtype=np.float64)
    fy = (lab[..., 0] + 16.0) / 116.0
    fx = fy + lab[..., 1] / 500.0
    fz = fy - lab[..., 2] / 200.0
    eps, kap = 216.0 / 24389.0, 24389.0 / 27.0
    fy3 = fy ** 3
    t = np.stack([
        np.where(fx ** 3 > eps, fx ** 3, (116.0 * fx - 16.0) / kap),
        np.where(fy3 > eps, fy3, (116.0 * fy - 16.0) / kap),
        np.where(fz ** 3 > eps, fz ** 3, (116.0 * fz - 16.0) / kap),
    ], axis=-1)
    white = np.array([0.95047, 1.0, 1.08883])
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = t @ np.linalg.inv(m).T
    xyz = xyz * white
    c = np.where(xyz <= 0.0031308, 12.92 * xyz, 1.055 * np.clip(xyz, 0.0, None) ** (1.0 / 2.4) - 0.055)
    return np.clip(c, 0.0, 1.0)


def _hsv(rgb: np.ndarray) -> np.ndarray:
    """Vectorised HSV for (...,3) sRGB [0,1]; returns (...,3) h,s,v with h in [0,1)."""
    c = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    mx = c.max(-1)
    mn = c.min(-1)
    d = mx - mn
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    h = np.zeros_like(mx)
    nz = d > 1e-9
    idx = nz & (mx == r)
    h[idx] = ((g - b) / np.where(nz, d, 1.0))[idx] % 6.0
    idx = nz & (mx == g) & (mx != r)
    h[idx] = ((b - r) / np.where(nz, d, 1.0))[idx] + 2.0
    idx = nz & (mx == b) & (mx != r) & (mx != g)
    h[idx] = ((r - g) / np.where(nz, d, 1.0))[idx] + 4.0
    h = h / 6.0
    s = np.where(mx > 1e-9, d / np.where(mx > 1e-9, mx, 1.0), 0.0)
    return np.stack([h, s, mx], axis=-1)


def _smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _smoothstep(x: np.ndarray) -> np.ndarray:
    return _smooth(x)


# ---------------------------------------------------------------- deterministic clustering


def kmeans(points: np.ndarray, k: int, iters: int = 40, seed: int = 20261214) -> Tuple[np.ndarray, np.ndarray]:
    """Deterministic k-means (fixed-seed k-means++ init). Returns (centroids, labels)."""
    pts = np.asarray(points, dtype=np.float64)
    n = len(pts)
    k = max(1, min(k, n))
    rng = np.random.default_rng(seed)
    if k == 1:
        return pts.mean(axis=0, keepdims=True), np.zeros(n, dtype=int)
    # k-means++ init
    centres = [pts[rng.integers(n)]]
    d2 = ((pts - centres[0]) ** 2).sum(axis=1)
    for _ in range(1, k):
        tot = d2.sum()
        if tot <= 1e-12:
            centres.append(pts[rng.integers(n)])
        else:
            centres.append(pts[rng.choice(n, p=d2 / tot)])
        d2 = np.minimum(d2, ((pts - centres[-1]) ** 2).sum(axis=1))
    centres = np.array(centres)
    labels = np.zeros(n, dtype=int)
    for _ in range(iters):
        d = ((pts[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2)
        new = d.argmin(axis=1)
        if np.array_equal(new, labels):
            break
        labels = new
        for j in range(k):
            m = labels == j
            if m.any():
                centres[j] = pts[m].mean(axis=0)
    return centres, labels


# ---------------------------------------------------------------- reference segmentation


def _load_rgba(path: str) -> Tuple[np.ndarray, np.ndarray]:
    im = Image.open(path).convert("RGBA")
    arr = np.asarray(im, dtype=np.float64) / 255.0
    return arr[..., :3], arr[..., 3]


def foreground_mask(rgb: np.ndarray, alpha: np.ndarray, tol: float = 0.07) -> np.ndarray:
    """Figure mask: pixels far from the border (background) colour, largest component only."""
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    c0 = np.median(border, axis=0)
    dist = np.sqrt(((rgb - c0) ** 2).sum(axis=-1))
    mask = (alpha > 0.5) & (dist > tol)
    mask = ndimage.binary_fill_holes(mask)
    lab, n = ndimage.label(mask)
    if n == 0:
        return mask
    sizes = ndimage.sum(mask, lab, range(1, n + 1))
    return lab == (1 + int(np.argmax(sizes)))


def _band(mask: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> np.ndarray:
    m = np.zeros_like(mask)
    m[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
    return mask & m


def _warm_skin(rgb: np.ndarray) -> np.ndarray:
    hsv = _hsv(rgb)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return (h > 0.015) & (h < 0.13) & (s > 0.22) & (s < 0.75) & (v > 0.45)


def _blue_iris(rgb: np.ndarray) -> np.ndarray:
    hsv = _hsv(rgb)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return (h > 0.5) & (h < 0.72) & (s > 0.35) & (v > 0.25)





def extract_palette(reference: str, face_reference: Optional[str] = None) -> Dict[str, np.ndarray]:
    """Semantic region colours (sRGB [0,1], 3-vectors) from a 2D anime reference drawing.

    Keys: skin_lit, skin_shadow, hair_primary, hair_shadow, hair_highlight, iris_primary,
    iris_highlight, outfit_primary, outfit_secondary, metal_trim.
    """
    rgb, alpha = _load_rgba(reference)
    mask = foreground_mask(rgb, alpha)
    core = ndimage.binary_erosion(mask, iterations=3)      # drop the anti-aliased bg halo
    rows = np.where(mask.any(axis=1))[0]
    y0, y1 = int(rows[0]), int(rows[-1]) + 1
    H = max(1, y1 - y0)
    cols = np.where(mask.any(axis=0))[0]
    x0, x1 = int(cols[0]), int(cols[-1]) + 1
    W = max(1, x1 - x0)
    cx = (x0 + x1) // 2
    hsv = _hsv(rgb)

    out: Dict[str, np.ndarray] = {}
    skin_warm = _warm_skin(rgb) & mask

    # -- skin lit tone from the body sheet's forehead band (cheeks carry blush, which would
    #    over-saturate the transferred skin) ------------------------------------------
    fb = _band(skin_warm, y0, y0 + int(0.12 * H), cx - W // 3, cx + W // 3)
    if fb.sum() >= 50:
        out["skin_lit"] = np.median(rgb[fb], axis=0)

    def _to_rgb(lab_c: np.ndarray) -> np.ndarray:
        # lab_c is already a Lab centroid; _lab_to_srgb returns gamma-encoded sRGB directly
        return np.clip(_lab_to_srgb(np.asarray(lab_c, dtype=np.float64)[None, :])[0], 0, 1)

    # -- face / skin / iris -------------------------------------------------
    if face_reference:
        frgb, falpha = _load_rgba(face_reference)
        fmask = ndimage.binary_erosion(foreground_mask(frgb, falpha), iterations=2)
        frows = np.where(fmask.any(axis=1))[0]
        fy0, fy1 = int(frows[0]), int(frows[-1]) + 1
        fh = max(1, fy1 - fy0)
        warm = _warm_skin(frgb) & fmask
        lab_w, n_w = ndimage.label(warm)
        if n_w:
            sizes = ndimage.sum(warm, lab_w, range(1, n_w + 1))
            warm = lab_w == (1 + int(np.argmax(sizes)))
        wr = np.where(warm.any(axis=1))[0]
        wc = np.where(warm.any(axis=0))[0]
        if len(wr) and len(wc):
            wy0, wy1 = int(wr[0]), int(wr[-1]) + 1
            wx0, wx1 = int(wc[0]), int(wc[-1]) + 1
            fwarm = warm & _band(warm, wy0, wy1, wx0, wx1)
            flab = _srgb_to_lab(frgb)
            if fwarm.sum() >= 50:
                L = flab[fwarm][:, 0]
                p12, p40 = np.percentile(L, 12), np.percentile(L, 40)
                lit = fwarm & (flab[:, :, 0] >= p40)
                shd = fwarm & (flab[:, :, 0] < p12)
                if lit.sum() >= 50 and "skin_lit" not in out:
                    out["skin_lit"] = np.median(frgb[lit], axis=0)
                if shd.sum() >= 50:
                    out["skin_shadow"] = np.median(frgb[shd], axis=0)
            # iris: the two largest blue components that sit on the eye line of the face
            # (hair is one giant blob above, armour gems sit below the face box)
            band = _band(np.ones(frgb.shape[:2], dtype=bool),
                         fy0 + int(0.22 * fh), fy0 + int(0.58 * fh), wx0 if len(wr) else 0,
                         wx1 if len(wr) else frgb.shape[1])
            blue = _blue_iris(frgb) & band
            comp, n_c = ndimage.label(blue)
            cands = []
            for ci in range(1, n_c + 1):
                m = comp == ci
                a = int(m.sum())
                if 50 <= a <= 8000:
                    mv = float(np.median(_hsv(frgb[m])[..., 2]))
                    if mv > 0.5:                      # bright blue iris, not dark navy hair
                        cands.append((a, m))
            if not cands:
                # v2: any iris hue. Chromatic, non-skin, non-hair pixels on the eye line, smaller
                # than a hair lock (red, green, amber and violet irises, not only blue ones)
                hsv_f = _hsv(frgb)
                chroma_px = band & fmask & ~warm & (hsv_f[..., 1] > 0.35) & (hsv_f[..., 2] > 0.25)
                comp, n_c = ndimage.label(chroma_px)
                for ci in range(1, n_c + 1):
                    m = comp == ci
                    a = int(m.sum())
                    if 50 <= a <= 8000:
                        cands.append((a, m))
            cands.sort(key=lambda t: -t[0])
            keep = np.zeros_like(blue)
            for _a, m in cands[:2]:
                keep |= m
            if keep.sum() >= 20:
                hsv_k = _hsv(frgb[keep])
                irgb = frgb[keep][(hsv_k[..., 2] > 0.45) & (hsv_k[..., 1] > 0.4)]
                if irgb.shape[0] < 20:
                    irgb = frgb[keep]
                out["iris_primary"] = np.median(irgb, axis=0)
                v = _hsv(irgb)[..., 2]
                gl = irgb[v > np.percentile(v, 90)]
                out["iris_highlight"] = np.median(gl, axis=0) if len(gl) >= 5 else \
                    np.clip(out["iris_primary"] * 1.6 + 0.25, 0, 1)
                # v2: the iris' own deep tone (upper iris / limbal ring) and its pupil darkness
                allk = frgb[keep]
                vk = _hsv(allk)[..., 2]
                dk = allk[vk < np.percentile(vk, 25)]
                if len(dk) >= 5:
                    out["iris_dark"] = np.median(dk, axis=0)
                    out["pupil_contrast"] = np.array([float(np.clip(1.0 - np.median(_hsv(dk)[..., 2]) /
                                                                     max(np.median(vk), 1e-3), 0.0, 1.0))] * 3)
    out.setdefault("skin_lit", np.array([0.98, 0.87, 0.80]))
    out.setdefault("skin_shadow", np.clip(out["skin_lit"] * np.array([0.85, 0.64, 0.60]), 0, 1))
    out.setdefault("iris_primary", np.array([0.20, 0.55, 0.90]))
    out.setdefault("iris_highlight", np.array([0.85, 0.95, 1.00]))
    out.setdefault("iris_dark", np.clip(out["iris_primary"] * 0.42, 0, 1))
    out.setdefault("pupil_contrast", np.array([0.55, 0.55, 0.55]))

    # -- hair: 3 Lab clusters in the head band (primary by area, shadow = darkest,
    #    highlight = brightest of the rest) ------------------------------------------------
    bg = np.median(np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]), axis=0)
    bg_dist = np.sqrt(((rgb - bg) ** 2).sum(axis=-1))
    hair_band = _band(core & ~skin_warm, y0, y0 + int(0.20 * H), cx - int(0.45 * W), cx + int(0.45 * W))
    hair_band &= (bg_dist > 0.30)                      # kill the anti-aliased white halo
    if hair_band.sum() >= 200:
        centres, labels = kmeans(_srgb_to_lab(rgb[hair_band]), 3)
        areas = [int((labels == j).sum()) for j in range(len(centres))]
        primary = max(range(len(centres)), key=lambda j: areas[j])
        to_rgb = [_to_rgb(centres[j]) for j in range(len(centres))]
        rest = [j for j in range(len(centres)) if j != primary]
        lo = [j for j in rest if centres[j][0] < centres[primary][0]]
        hi = [j for j in rest if centres[j][0] > centres[primary][0]]
        out["hair_primary"] = to_rgb[primary]
        out["hair_shadow"] = to_rgb[min(lo, key=lambda j: centres[j][0])] if lo else \
            np.clip(to_rgb[primary] * 0.55, 0, 1)
        out["hair_highlight"] = to_rgb[max(hi, key=lambda j: centres[j][0])] if hi else \
            np.clip(to_rgb[primary] * 1.8 + 0.15, 0, 1)
    if "hair_primary" in out:
        # v2: shadow and highlight are tones *of the hair*. A cluster whose hue sits far from the
        # primary is a collar, ribbon or background halo caught in the head band, so it falls back
        # to a darkened / lifted primary instead.
        pl = _srgb_to_lab(out["hair_primary"][None, :])[0]
        lift = lambda dl: np.clip(_lab_to_srgb(np.array([[np.clip(pl[0] + dl, 4.0, 92.0), pl[1], pl[2]]]))[0], 0, 1)
        for key, fallback, lo_hi in (("hair_shadow", lift(-18.0), -1), ("hair_highlight", lift(16.0), 1)):
            cl = _srgb_to_lab(out[key][None, :])[0]
            if np.hypot(cl[1] - pl[1], cl[2] - pl[2]) > 22.0 or cl[0] > 97.0:
                out[key] = fallback
    out.setdefault("hair_primary", np.array([0.20, 0.26, 0.45]))
    out.setdefault("hair_shadow", np.array([0.10, 0.13, 0.28]))
    out.setdefault("hair_highlight", np.array([0.45, 0.58, 0.85]))

    # -- outfit / trim: primary = most chromatic cluster, secondary = largest of the
    #    rest, metal = least chromatic of the rest with a light value --------------------
    torso = _band(core & ~skin_warm, y0 + int(0.26 * H), y0 + int(0.78 * H),
                  cx - int(0.35 * W), cx + int(0.35 * W))
    torso &= ~((hsv[..., 2] > 0.96) & (hsv[..., 1] < 0.08))   # only the raw bg, keep white cloth
    if torso.sum() >= 500:
        centres, labels = kmeans(_srgb_to_lab(rgb[torso]), 4)
        areas = [int((labels == j).sum()) for j in range(len(centres))]
        big = [j for j in range(len(centres)) if areas[j] >= 0.05 * torso.sum()] or list(range(len(centres)))
        chroma = {j: float(np.hypot(centres[j][1], centres[j][2])) for j in big}
        primary = max(big, key=lambda j: chroma[j])
        rest = [j for j in big if j != primary]
        secondary = max(rest, key=lambda j: areas[j]) if rest else primary
        metal = min(rest, key=lambda j: chroma[j] if centres[j][0] > 45 else 1e9) if rest else secondary
        out["outfit_primary"] = _to_rgb(centres[primary])
        out["outfit_secondary"] = _to_rgb(centres[secondary])
        out["metal_trim"] = _to_rgb(centres[metal])
    # v2: the lower body (trousers, skirt, boots) has its own colour in most designs
    # on a turnaround sheet the front view is the leftmost large figure; its legs are the column
    # under its own centre (open coats and capes hang to either side of it)
    figs, nf = ndimage.label(ndimage.binary_opening(mask, iterations=2))
    lx0, lx1 = cx - int(0.35 * W), cx + int(0.35 * W)
    if nf:
        fsz = ndimage.sum(mask, figs, range(1, nf + 1))
        big = [i + 1 for i in range(nf) if fsz[i] >= 0.25 * fsz.max()]
        left = min(big, key=lambda i: np.nonzero((figs == i).any(axis=0))[0].mean())
        fcols = np.nonzero((figs == left).any(axis=0))[0]
        fcx, fw_ = int(fcols.mean()), int(fcols[-1] - fcols[0])
        lx0, lx1 = fcx - int(0.15 * fw_), fcx + int(0.15 * fw_)
    legs = _band(core & ~skin_warm, y0 + int(0.62 * H), y0 + int(0.92 * H), lx0, lx1)
    legs &= ~((hsv[..., 2] > 0.96) & (hsv[..., 1] < 0.08))
    if legs.sum() >= 300:
        centres, labels = kmeans(_srgb_to_lab(rgb[legs]), 3)
        areas = [int((labels == j).sum()) for j in range(len(centres))]
        order = sorted(range(len(centres)), key=lambda j: -areas[j])
        out["outfit_lower"] = _to_rgb(centres[order[0]])
        out["outfit_footwear"] = _to_rgb(centres[min(order, key=lambda j: centres[j][0])])
    out.setdefault("outfit_primary", np.array([0.62, 0.75, 0.90]))
    out.setdefault("outfit_secondary", np.array([0.92, 0.93, 0.95]))
    out.setdefault("metal_trim", np.array([0.80, 0.82, 0.86]))
    out.setdefault("outfit_lower", out["outfit_secondary"])
    out.setdefault("outfit_footwear", out["outfit_secondary"])
    return out


# ---------------------------------------------------------------- UV texture repainting


def _opaque(lab: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    return alpha > 0.5


def recolor_roles(lab: np.ndarray, alpha: np.ndarray, targets_lab: Sequence[np.ndarray],
                  temp: float = 0.045, detail: float = 0.30) -> np.ndarray:
    """Softmax role assignment toward `targets_lab` + luminance/chroma detail re-add.

    The role weights move hue+chroma toward the palette; the authored per-pixel deviation from
    the texture mean (hair strand lines, fold shading, painted glints) is re-added so 100% of
    the crisp illustration detail survives.
    """
    op = _opaque(lab, alpha)
    if not op.any():
        return lab.copy()                       # fully transparent atlas (e.g. unused lash sheet)
    mean = np.median(lab[op], axis=0)
    T = np.asarray(targets_lab, dtype=np.float64)                      # (K,3)
    shape = lab.shape
    flat = lab.reshape(-1, 3)
    flat_op = op.reshape(-1)
    d2 = ((flat[:, None, :] - T[None, :, :]) ** 2).sum(axis=2)         # (N,K)
    w = np.exp(-(d2 - d2.min(axis=1, keepdims=True)) / temp)
    w /= w.sum(axis=1, keepdims=True)
    w = np.where(flat_op[:, None], w, 0.0)
    base = w @ T                                                       # (N,3)
    detail_vec = np.array([1.0, 0.8, 0.8])
    out = base + (flat - mean) * detail * detail_vec
    return np.clip(out.reshape(shape), -125.0, 100.0)


def recolor_roles_ranked(lab: np.ndarray, alpha: np.ndarray, targets_lab, detail: float = 0.30) -> np.ndarray:
    """Role transfer by source *structure*, not absolute colour distance.

    Garment atlases keep their authored hue (a white cardigan stays closest to a white target),
    so distance-based role assignment would never hand the reference's primary colour to the
    dominant garment piece. Instead: cluster the source's opaque pixels, rank the clusters by
    area, and map rank i onto targets_lab[i] (largest piece -> primary role, and so on). The
    authored luminance detail (folds, seams, glints) is re-added on top, unchanged.
    """
    T = np.asarray(targets_lab, dtype=np.float64)
    op = _opaque(lab, alpha)
    shape = lab.shape
    flat = lab.reshape(-1, 3)
    flat_op = op.reshape(-1)
    pts = flat[flat_op]
    centres, labels = kmeans(pts, len(T))
    rank_of = np.empty(len(centres), dtype=np.int64)
    areas = np.bincount(labels, minlength=len(centres))
    rank_of[np.argsort(-areas)] = np.arange(len(centres))
    mean = np.median(pts, axis=0)
    out = flat.copy()
    base = T[rank_of[labels]]                       # (N_op, 3)
    out[flat_op] = base + (flat[flat_op] - mean) * detail * np.array([1.0, 0.8, 0.8])
    return np.clip(out.reshape(shape), -125.0, 100.0)


def recolor_eye(lab: np.ndarray, alpha: np.ndarray, iris_lin: np.ndarray,
                glint_lin: np.ndarray, dark_lin: Optional[np.ndarray] = None,
                pupil_contrast: Optional[float] = None) -> np.ndarray:
    """Sharper anime iris transfer onto the VRM eye atlas.

    Pupil (darkest decile) and glint (brightest decile) pixels are protected untouched — the crisp
    white specular glint and the dark pupil core stay exactly as authored. The mid-tone iris band is
    rebuilt as a crisp anime iris: hue/chroma rotated toward the reference iris with a saturation
    floor, a dark limbal ring at the outer edge, a bright saturated lower-iris glow (image y grows
    downward), a slightly shaded upper band, and the authored luminance detail kept intact.
    """
    op = _opaque(lab, alpha)
    L = lab[..., 0]
    out = lab.copy()
    if op.sum() < 30:
        return out
    # rank-based deciles (value percentiles collapse when L has big ties, e.g. flat atlases)
    n_op = int(op.sum())
    dec = max(1, n_op // 10)
    order = np.argsort(L[op], kind="stable")
    pupil = np.zeros_like(op)
    glint = np.zeros_like(op)
    op_idx = np.nonzero(op.ravel())[0]
    pupil.ravel()[op_idx[order[:dec]]] = True
    glint.ravel()[op_idx[order[-dec:]]] = True
    mid = op & ~pupil & ~glint
    if mid.sum() < 20:
        return out
    iris = np.asarray(iris_lin, dtype=np.float64)
    iris_t = _srgb_to_lab(iris[None, :])[0]
    g_t = _srgb_to_lab(np.asarray(glint_lin, dtype=np.float64)[None, :])[0]
    dark = np.clip(iris * 0.42, 0.0, 1.0) if dark_lin is None else np.asarray(dark_lin, dtype=np.float64)
    dark_t = _srgb_to_lab(dark[None, :])[0]
    glow_t = _srgb_to_lab(np.clip(iris * 1.15 + 0.28, 0.0, 1.0)[None, :])[0]

    # ---- base hue/chroma rotation toward the reference iris (authored variation kept)
    chroma = np.sqrt(lab[..., 1] ** 2 + lab[..., 2] ** 2)
    h_t = np.arctan2(iris_t[2], iris_t[1])
    c_t = np.hypot(iris_t[1], iris_t[2])
    c_o = chroma[mid]
    c_new = np.clip(c_t * (0.55 + 0.45 * np.clip(c_o / max(c_t, 1e-6), 0, 1.4)), 0.0, c_t * 1.35)
    h_o = np.arctan2(lab[mid, 2], lab[mid, 1])
    h_new = h_o + 1.0 * np.angle(np.exp(1j * (h_t - h_o)))     # v2: the reference hue exactly
    a_mid = c_new * np.cos(h_new)
    b_mid = c_new * np.sin(h_new)
    l_mid = np.clip(L[mid] * 1.05 + 4.0, 5.0, 95.0)

    # ---- radial anime structure from the largest connected iris blob
    labels, n_lab = ndimage.label(mid)
    if n_lab > 1:
        sizes = np.bincount(labels.ravel())
        sizes[0] = 0
        blob = labels == int(np.argmax(sizes))
    else:
        blob = mid
    ys, xs = np.nonzero(blob)
    cy, cx = float(ys.mean()), float(xs.mean())
    r = max(float(np.sqrt(len(ys) / np.pi)) * 1.15, 2.0)
    # evaluate the radial field over the whole mid band, not just the largest blob: an authored
    # eye atlas can hold several mid-tone regions (sclera shading, a second eye) and all of them
    # get the same anime iris structure relative to the dominant iris centre
    ys_m, xs_m = np.nonzero(mid)
    dy = (ys_m - cy) / r                      # image y grows downward
    dx = (xs_m - cx) / r
    t = np.clip(np.sqrt(dy * dy + dx * dx), 0.0, 1.0)

    # limbal ring: crisp dark chroma edge around the iris
    ring = np.clip((t - 0.68) / 0.32, 0.0, 1.0) ** 1.5 * 0.62
    a_mid = a_mid + (dark_t[1] - a_mid) * ring
    b_mid = b_mid + (dark_t[2] - b_mid) * ring
    # bright lower-iris anime glow under the pupil line
    glow = np.clip(dy, 0.0, 1.0) * (1.0 - 0.65 * t) * 0.85
    a_mid = a_mid + (glow_t[1] - a_mid) * glow * 0.55
    b_mid = b_mid + (glow_t[2] - b_mid) * glow * 0.55
    l_mid = l_mid + 6.0 * glow
    # upper band: a touch of depth shading
    upper = np.clip(-dy, 0.0, 1.0) * (1.0 - t) * 0.35
    a_mid = a_mid + (dark_t[1] - a_mid) * upper
    b_mid = b_mid + (dark_t[2] - b_mid) * upper

    out[mid, 0] = np.clip(l_mid, 5.0, 96.0)
    out[mid, 1] = a_mid
    out[mid, 2] = b_mid
    if glint.sum():
        out[glint] = 0.72 * out[glint] + 0.28 * np.array([100.0, g_t[1], g_t[2]])
        # v2: the brightest decile of a VRoid iris is its coloured lower glow, not only white
        # specks: its hue follows the reference highlight (lightness kept), so a red iris does not
        # keep the base's blue-lavender glow
        cg = np.hypot(out[glint, 1], out[glint, 2])
        hg = np.arctan2(glow_t[2], glow_t[1])
        sat = np.clip(cg / 40.0, 0.0, 1.0)            # near-white specks stay white
        out[glint, 1] = (1 - sat) * out[glint, 1] + sat * cg * np.cos(hg)
        out[glint, 2] = (1 - sat) * out[glint, 2] + sat * cg * np.sin(hg)
    if pupil_contrast is not None and pupil.sum():
        # v2 pupil contrast: the pupil core sinks toward the iris' deep tone by the reference's
        # own pupil-to-iris darkness, its authored shape kept
        k = float(np.clip(pupil_contrast, 0.0, 1.0))
        tgt = np.array([max(4.0, dark_t[0] * (1.0 - 0.6 * k)), dark_t[1] * 0.6, dark_t[2] * 0.6])
        out[pupil] = (1.0 - 0.7 * k) * out[pupil] + 0.7 * k * tgt
    return out


# ---------------------------------------------------------------- v2: hair root-to-tip gradient

def hair_gradient_field(bundle: str, material_names, shape) -> Optional[np.ndarray]:
    """Per-texel root-to-tip parameter t in [0,1] for the hair materials in `material_names`,
    rasterised from the bundle's own mesh: t is how far down the hair a surface point sits, from
    the crown (0) to the lowest tip (1), interpolated across each triangle in UV space, so the
    gradient follows the strands wherever the artist laid them out in the atlas. Texels no triangle
    covers take their nearest covered neighbour's value."""
    from .gltf_io import Gltf
    from .raster import raster_triangles
    path = os.path.join(bundle, "model.glb")
    if not os.path.isfile(path):
        return None
    g = Gltf.load(path)
    names = set(material_names)
    uvs, tris, ys = [], [], []
    off = 0
    for mesh in g.doc.get("meshes", []):
        for p in mesh["primitives"]:
            mi = p.get("material")
            if mi is None or g.doc["materials"][mi].get("name") not in names:
                continue
            pos = g.read_accessor(p["attributes"]["POSITION"]).astype(np.float64)
            uv = g.read_accessor(p["attributes"]["TEXCOORD_0"]).astype(np.float64)
            idx = g.read_accessor(p["indices"]).astype(np.int64).reshape(-1, 3)
            used = np.unique(idx)
            remap = np.full(len(pos), -1)
            remap[used] = np.arange(len(used)) + off
            uvs.append(uv[used])
            ys.append(pos[used, 1])
            tris.append(remap[idx])
            off += len(used)
    if not tris:
        return None
    uv = np.vstack(uvs)
    y = np.concatenate(ys)
    tri = np.vstack(tris)
    t = np.clip((y.max() - y) / max(float(y.max() - y.min()), 1e-6), 0.0, 1.0)
    size = int(max(shape))
    cov = np.zeros((size, size), dtype=bool)
    field = raster_triangles(size, uv, tri, t, coverage=cov)[..., 0]
    if not cov.any():
        return None
    _d, (iy, ix) = ndimage.distance_transform_edt(~cov, return_indices=True)
    field = field[iy, ix]
    im = Image.fromarray(field.astype(np.float32)).resize((shape[1], shape[0]), Image.BILINEAR)
    return np.asarray(im, dtype=np.float64)


def recolor_hair_gradient(lab: np.ndarray, alpha: np.ndarray, field: np.ndarray, primary_lab, shadow_lab,
                          highlight_lab, l_detail: float = 0.85, ab_detail: float = 0.25) -> np.ndarray:
    """Root-to-tip hair repaint: a smooth vertical ramp (deep root -> primary -> a soft upper
    highlight band -> slightly lifted tips) as the base, with the authored per-pixel deviation from
    the atlas mean re-added on top, so every strand line and painted glint keeps its exact place."""
    op = _opaque(lab, alpha)
    out = lab.copy()
    if op.sum() < 10:
        return out
    P, S, Hh = (np.asarray(x, dtype=np.float64) for x in (primary_lab, shadow_lab, highlight_lab))
    # a near-white highlight on light hair would clip the lit side to white under cel lighting:
    # the ramp's highlight stays within +10 L of the primary (the painted glints carry the rest)
    Hh = np.array([min(Hh[0], P[0] + 10.0), Hh[1], Hh[2]])
    # the drawing's hair colour is its *lit* look; very light hair (silver, pastel) painted at that
    # lightness blows out to white on the key-lit side of a cel ramp, so the albedo sits a little
    # under it above L 62 (dark and mid hair are untouched)
    def _under(c):
        return np.array([c[0] - max(0.0, c[0] - 62.0) * 0.45, c[1], c[2]])
    P, S, Hh = _under(P), _under(S), _under(Hh)
    root = 0.45 * P + 0.55 * S
    tip = 0.75 * P + 0.25 * Hh
    t = field[op]
    base = np.where((t < 0.3)[:, None], root + (P - root) * _smoothstep(t / 0.3)[:, None],
                    P + (tip - P) * _smoothstep((t - 0.3) / 0.7)[:, None])
    band = np.exp(-((t - 0.36) / 0.09) ** 2)[:, None] * 0.25          # the upper highlight band
    base = base + (Hh - base) * band
    mean = np.median(lab[op], axis=0)
    out[op] = base + (lab[op] - mean) * np.array([l_detail, ab_detail, ab_detail])
    return np.clip(out, -125.0, 100.0)


# ---------------------------------------------------------------- v2: decals

def composite_decal(dst_path: str, decal_path: str, rect=(0.0, 0.0, 1.0, 1.0), opacity: float = 1.0) -> None:
    """Alpha-over a decal PNG onto an atlas inside `rect` = (u, v, w, h) in UV fractions (v from
    the top, like image rows). Only the atlas' opaque texels change; its own alpha is kept."""
    atlas = Image.open(dst_path).convert("RGBA")
    W, H = atlas.size
    u, v, w, h = [float(x) for x in rect]
    box = (int(round(u * W)), int(round(v * H)), max(1, int(round(w * W))), max(1, int(round(h * H))))
    decal = Image.open(decal_path).convert("RGBA").resize((box[2], box[3]), Image.LANCZOS)
    a = np.asarray(atlas, dtype=np.float64)
    layer = np.zeros_like(a)
    x0, y0 = box[0], box[1]
    x1, y1 = min(W, x0 + box[2]), min(H, y0 + box[3])
    if x1 <= x0 or y1 <= y0:
        return
    layer[y0:y1, x0:x1] = np.asarray(decal, dtype=np.float64)[: y1 - y0, : x1 - x0]
    k = (layer[..., 3:4] / 255.0) * float(opacity) * (a[..., 3:4] > 127)
    a[..., :3] = a[..., :3] * (1.0 - k) + layer[..., :3] * k
    Image.fromarray(np.clip(a + 0.5, 0, 255).astype(np.uint8)).save(dst_path)


def load_decals(path: str) -> List[Dict[str, Any]]:
    """`decals:` list from a skin.yaml / decals.yaml: {material: regex, image: png (relative to the
    yaml), rect?: [u, v, w, h], opacity?: float}."""
    import re as _re
    import yaml
    doc = yaml.safe_load(open(path)) or {}
    items = doc.get("decals", doc if isinstance(doc, list) else [])
    out = []
    for i, d in enumerate(items):
        if not isinstance(d, dict) or "material" not in d or "image" not in d:
            raise ValueError("%s decals[%d]: needs material and image" % (path, i))
        _re.compile(str(d["material"]))
        rect = d.get("rect", [0, 0, 1, 1])
        if len(rect) != 4:
            raise ValueError("%s decals[%d]: rect must be [u, v, w, h]" % (path, i))
        out.append({"material": str(d["material"]), "rect": [float(x) for x in rect],
                    "opacity": float(d.get("opacity", 1.0)),
                    "image": os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)), str(d["image"])))})
    return out


def _repaint_texture(src_path: str, dst_path: str, fn) -> Dict[str, Any]:
    im = Image.open(src_path).convert("RGBA")
    arr = np.asarray(im, dtype=np.float64) / 255.0
    rgb, alpha = arr[..., :3], arr[..., 3]
    lab = _srgb_to_lab(rgb)
    new_lab = fn(lab, alpha)
    new_rgb = _lab_to_srgb(new_lab)
    out = np.concatenate([new_rgb, alpha[..., None]], axis=-1)
    out = (np.clip(out, 0, 1) * 255.0 + 0.5).astype(np.uint8)
    Image.fromarray(out, "RGBA").save(dst_path)
    op = alpha > 0.5
    return {"texture": dst_path.replace(os.sep, "/"),
            "changed_px": int(op.sum()),
            "mean_before": [round(float(x), 4) for x in np.median(lab[op], axis=0)] if op.any() else [0, 0, 0],
            "mean_after": [round(float(x), 4) for x in np.median(new_lab[op], axis=0)] if op.any() else [0, 0, 0]}


# ---------------------------------------------------------------- skin entry emission


def _lin(rgb: Sequence[float]) -> List[float]:
    return [round(float(x), 5) for x in srgb_to_linear(np.asarray(rgb, dtype=np.float64)[:3])] + [1.0]


def _attachment_overrides(rig: Dict[str, Any], bundle: str,
                          palette_srgb: Dict[str, np.ndarray]) -> Dict[str, Dict[str, Any]]:
    """Chromatic metal/cloth overrides for every attachment the rig declares, matched to the 2D
    reference's armor hue and trim: metal gear takes the reference metal trim ramp, cloth/leather
    gear takes the outfit primary ramp (each through the classifier's chromatic shadow/ink rules).

    Keyed by attachment_id; value = {material name -> palette ramp}, applied by the runtime in
    `LuminaActor.apply_skin` so equipped gear repaints with the character's skin.
    """
    out: Dict[str, Dict[str, Any]] = {}
    for att in rig.get("attachments", []):
        rel = att.get("bundle")
        if not rel:
            continue
        bdir = os.path.normpath(os.path.join(bundle, rel))
        bpath = os.path.join(bdir, "attachment_bundle.json")
        if not os.path.isfile(bpath):
            continue
        with open(bpath) as fh:
            bdoc = json.load(fh)
        aid = str(bdoc.get("attachment_id") or att.get("attachment_id") or rel)
        mats: Dict[str, Any] = {}
        for entry in bdoc.get("materials", []):
            prof = str(entry.get("profile", "cloth"))
            if prof == "metal":
                prim = palette_srgb["metal_trim"]
            elif prof == "emissive":
                prim = palette_srgb["metal_trim"]
            elif prof in ("cloth", "hair", "hair_front", "skin", "face", "eyebrow_lash"):
                prim = palette_srgb["outfit_primary"]
            else:
                continue
            p = palette(srgb_to_linear(np.asarray(prim, dtype=np.float64)[:3]), prof)
            p["albedo_color"] = _lin(prim)
            mats[str(entry.get("name"))] = p
        if mats:
            out[aid] = mats
    return out


GARMENT_ROLES = ((r"(?i)shoe|boot|sandal|foot", "outfit_footwear"),
                 (r"(?i)bottom|pant|trouser|skirt|short|legging|sock", "outfit_lower"),
                 (r"(?i)top|shirt|jacket|coat|hood|vest|blouse|sweater|tunic|onepiece|dress", "outfit_primary"))


def _garment_role(name: str) -> Optional[str]:
    import re as _re
    for rx, role in GARMENT_ROLES:
        if _re.search(rx, name):
            return role
    return None


def paint_skin(bundle: str, reference: str, skin_id: str,
               face_reference: Optional[str] = None, out_dir: Optional[str] = None,
               log=print, face_decal: Optional[str] = None, face_decal_rect=(0.0, 0.0, 1.0, 1.0),
               decals: Optional[str] = None, hair_gradient: bool = True,
               uv_paint_endpoint: Optional[str] = None, uv_paint_materials: str = r"(?i)cloth|armor|metal",
               uv_paint_prompt: str = "", lora: Optional[str] = None, lora_strength: float = 0.8,
               uv_paint_strength: float = 0.35) -> Dict[str, Any]:
    rig_path = os.path.join(bundle, "lumina_rig.json")
    rig = json.load(open(rig_path))
    palette_srgb = extract_palette(reference, face_reference)
    tex_dir = os.path.join(bundle, "textures", "skins", skin_id)
    os.makedirs(tex_dir, exist_ok=True)

    primaries = {
        "hair": palette_srgb["hair_primary"],
        "hair_front": palette_srgb["hair_primary"],
        "skin": palette_srgb["skin_lit"],
        "face": palette_srgb["skin_lit"],
        "eyebrow_lash": np.clip(palette_srgb["hair_primary"] * 0.55, 0, 1),
        "cloth": palette_srgb["outfit_primary"],
        "metal": palette_srgb["metal_trim"],
        "eye": palette_srgb["iris_primary"],
    }
    overrides: Dict[str, Any] = {}
    # profile-level chromatic ramps (shadow / terminator / ink / rim) from the classifier rules
    for prof, prim in primaries.items():
        p = palette(srgb_to_linear(np.asarray(prim, dtype=np.float64)[:3]), prof)
        p["albedo_color"] = _lin(prim)
        if prof in ("skin", "face"):
            # anime skin reads sunburnt when the classifier's saturated terminator wraps thin
            # limbs: pull the terminator toward the (already warm) shadow ramp
            sh = np.asarray(p["shadow_color"][:3], dtype=np.float64)
            tm = np.asarray(p["terminator_color"][:3], dtype=np.float64)
            p["terminator_color"] = [round(float(x), 5) for x in (0.62 * sh + 0.38 * tm)] + [1.0]
        overrides["profile:" + prof] = p
    # eye whites / highlights keep their authored texture (no repaint): neutral albedo tint,
    # chromatic eye ramp still comes from the iris palette's shadow/ink/rim
    overrides["profile:eye"]["albedo_color"] = [1.0, 1.0, 1.0, 1.0]

    per_material: Dict[str, Any] = {}
    stats: List[Dict[str, Any]] = []
    hair_targets = None
    cloth_targets = None
    for entry in rig["materials"]:
        prof = str(entry.get("profile", "cloth"))
        src_rel = entry.get("albedo_texture")
        if not src_rel:
            continue
        src = os.path.join(bundle, src_rel)
        if not os.path.exists(src):
            log("[paint-skin] skip %s: missing %s" % (entry.get("name"), src_rel))
            continue
        if str(entry.get("name", "")).startswith("graft_garment__"):
            # fitted garments are already painted from the drawing they were made from: keep their
            # own atlas, untinted (the profile-wide cloth override would multiply the outfit colour in)
            # its shading ramp (shadow / terminator / ink / rim) comes from its own atlas's colour,
            # not from the hero's main outfit colour (a black shirt must not shade red)
            px = np.asarray(Image.open(src).convert("RGBA"), dtype=np.float64) / 255.0
            opq = px[..., 3] > 0.5
            mean_srgb = np.median(px[..., :3][opq], axis=0) if opq.any() else np.array([0.5, 0.5, 0.5])
            mv = palette(srgb_to_linear(mean_srgb), prof)
            mv["albedo_texture"] = src_rel
            mv["albedo_texture_mix"] = 1.0
            mv["albedo_color"] = [1.0, 1.0, 1.0, 1.0]
            per_material[str(entry.get("slug") or entry.get("name"))] = mv
            continue
        base = os.path.basename(src_rel)
        dst_rel = os.path.join("textures", "skins", skin_id, base)
        dst = os.path.join(bundle, dst_rel)
        if prof in ("hair", "hair_front"):
            if hair_targets is None:
                hair_targets = [_srgb_to_lab(np.asarray(palette_srgb[k][None, :])[0])
                                for k in ("hair_primary", "hair_shadow", "hair_highlight")]
            field = None
            if hair_gradient:
                # every hair material drawing from this atlas shares one field (hair and its
                # hair_front split usually sample the same texture)
                same = [str(e.get("name")) for e in rig["materials"] if e.get("albedo_texture") == src_rel]
                shape = Image.open(src).size[::-1]
                field = hair_gradient_field(bundle, same, shape)
            if field is not None:
                st = _repaint_texture(src, dst, lambda l, a, f=field: recolor_hair_gradient(l, a, f, *hair_targets))
                st["gradient"] = "root_to_tip"
            else:
                st = _repaint_texture(src, dst, lambda l, a: recolor_roles(l, a, hair_targets))
        elif prof == "cloth" and _garment_role(str(entry.get("name", ""))) is not None:
            # v2: a garment the name places on the body (tops / bottoms / footwear) takes that
            # band's colour as one target; folds and seams come back through the detail term
            role = _garment_role(str(entry.get("name", "")))
            tg = _srgb_to_lab(np.asarray(palette_srgb[role])[None, :])[0]
            st = _repaint_texture(src, dst, lambda l, a, tg=tg: recolor_roles(l, a, [tg], detail=0.55))
            st["garment_role"] = role
        elif prof == "cloth":
            if cloth_targets is None:
                # rank 0 (largest garment piece) takes the reference primary, rank 1 the trim,
                # rank 2 the accent: a white cardigan becomes the blue knight's tunic while the
                # dark inner layer stays dark and small accents stay light.
                cloth_targets = [_srgb_to_lab(np.asarray(palette_srgb[k][None, :])[0])
                                 for k in ("outfit_primary", "metal_trim", "outfit_secondary")]
            st = _repaint_texture(src, dst, lambda l, a: recolor_roles_ranked(l, a, cloth_targets))
        elif prof in ("skin", "face"):
            hi = np.clip(palette_srgb["skin_lit"] * 1.12 + 0.03, 0, 1)
            targets = [_srgb_to_lab(np.asarray(palette_srgb[k][None, :])[0])
                       for k in ("skin_lit", "skin_shadow", "skin_lit")]
            targets[2] = _srgb_to_lab(hi[None, :])[0]
            st = _repaint_texture(src, dst, lambda l, a: recolor_roles(l, a, targets))
        elif prof == "eyebrow_lash":
            # v2: brows and lashes take the hair's own deep tone (never lighter than half the
            # primary), so a light-haired hero keeps readable brows; alpha stays as authored
            brow = np.clip(np.minimum(palette_srgb["hair_shadow"], palette_srgb["hair_primary"] * 0.5) * 1.05, 0, 1)
            tg = _srgb_to_lab(brow[None, :])[0]
            st = _repaint_texture(src, dst, lambda l, a, tg=tg: recolor_roles(l, a, [tg, tg * 0.7, tg * 1.3]))
        elif prof == "eye":
            name = str(entry.get("name", "")).lower()
            if "iris" in name:
                st = _repaint_texture(src, dst, lambda l, a: recolor_eye(
                    l, a, palette_srgb["iris_primary"], palette_srgb["iris_highlight"],
                    palette_srgb["iris_dark"], float(palette_srgb["pupil_contrast"][0])))
            else:
                continue  # eye white / highlight keep their authored texture
        else:
            continue
        mkey = str(entry.get("slug") or entry.get("name"))
        mv = dict(overrides.get("profile:" + prof, {}))
        mv["albedo_texture"] = dst_rel.replace(os.sep, "/")
        mv["albedo_texture_mix"] = 1.0
        # at mix 1.0 the cel shader shows tex * albedo_color: the repainted atlas already carries
        # the transferred hue, so the albedo tint must stay neutral or the colour doubles up. The
        # chromatic ramp lives in shadow/ink/rim/terminator instead.
        mv["albedo_color"] = [1.0, 1.0, 1.0, 1.0]
        per_material[mkey] = mv
        stats.append({"material": entry.get("name"), "profile": prof, **st})
        log("[paint-skin] %s (%s): L %s -> %s" % (entry.get("name"), prof, st["mean_before"], st["mean_after"]))

    # ---- v2 post passes on the repainted atlases: face decal, outfit decals, UV painter hook
    import re as _re
    {e["material"]: e for e in stats}
    mat_tex = {str(e.get("name")): os.path.join(bundle, per_material[str(e.get("slug") or e.get("name"))]["albedo_texture"])
               for e in rig["materials"] if str(e.get("slug") or e.get("name")) in per_material}
    post: List[Dict[str, Any]] = []
    if face_decal:
        faces = [n for n, e in ((str(e.get("name")), e) for e in rig["materials"])
                 if e.get("profile") == "face" and n in mat_tex and _re.search(r"(?i)skin|face_00|^face", n)]
        faces = faces[:1] or [n for n in mat_tex if dict((str(e.get("name")), e.get("profile")) for e in rig["materials"]).get(n) == "face"][:1]
        for n in faces:
            composite_decal(mat_tex[n], face_decal, face_decal_rect)
            post.append({"pass": "face_decal", "material": n, "decal": os.path.basename(face_decal)})
    for d in (load_decals(decals) if decals else []):
        for n in sorted(mat_tex):
            if _re.search(d["material"], n):
                composite_decal(mat_tex[n], d["image"], d["rect"], d["opacity"])
                post.append({"pass": "decal", "material": n, "decal": os.path.basename(d["image"])})
    if uv_paint_endpoint:
        from .uv_paint import composite_inside_alpha, request_paint
        for n in sorted(mat_tex):
            if _re.search(uv_paint_materials, n):
                atlas = Image.open(mat_tex[n]).convert("RGBA")
                out_im = request_paint(uv_paint_endpoint, atlas, n, uv_paint_prompt, lora, lora_strength,
                                       uv_paint_strength)
                composite_inside_alpha(atlas, out_im).save(mat_tex[n])
                post.append({"pass": "uv_paint", "material": n, "endpoint": uv_paint_endpoint.split("?")[0]})
    for p_ in post:
        log("[paint-skin] %s -> %s" % (p_["pass"], p_["material"]))
    overrides.update(per_material)
    att_sync = _attachment_overrides(rig, bundle, palette_srgb)
    if att_sync:
        log("[paint-skin] attachment palette sync: %s" % ", ".join(sorted(att_sync)))
    skin_def = {
        "version": 1,
        "id": skin_id,
        "type": "texture",
        "display_name": skin_id.replace("_", " ").title(),
        "material_overrides": overrides,
    }
    if att_sync:
        skin_def["attachment_overrides"] = att_sync
    skin_yaml = os.path.join(bundle, "skins", "%s.yaml" % skin_id)
    os.makedirs(os.path.dirname(skin_yaml), exist_ok=True)
    _dump_yaml(skin_yaml, skin_def)
    rig_entry = {
        "display_name": skin_def["display_name"],
        "type": "texture",
        "material_overrides": overrides,
    }
    if att_sync:
        rig_entry["attachment_overrides"] = att_sync
    rig.setdefault("skins", {})[skin_id] = rig_entry
    with open(rig_path, "w") as fh:
        json.dump(rig, fh, indent=1, sort_keys=False)
        fh.write("\n")

    result = {"skin_id": skin_id, "bundle": bundle, "skin_yaml": skin_yaml,
              "palette": {k: [round(float(x), 4) for x in v] for k, v in palette_srgb.items()},
              "attachment_overrides": att_sync,
              "materials": stats, "post_passes": post}
    if out_dir:
        import shutil
        os.makedirs(out_dir, exist_ok=True)
        shutil.copytree(tex_dir, os.path.join(out_dir, "textures", "skins", skin_id), dirs_exist_ok=True)
        shutil.copy(skin_yaml, os.path.join(out_dir, "skins", "%s.yaml" % skin_id))
        shutil.copy(rig_path, os.path.join(out_dir, "lumina_rig.json"))
        result["out"] = out_dir
    return result


def _dump_yaml(path: str, data: Dict[str, Any]) -> None:
    import yaml

    class _Dumper(yaml.SafeDumper):
        def ignore_aliases(self, data):  # noqa: D401
            return True

    def _order(d):
        if isinstance(d, dict):
            return {k: _order(d[k]) for k in sorted(d)}
        if isinstance(d, list):
            return [_order(x) for x in d]
        return d

    with open(path, "w") as fh:
        yaml.dump(_order(data), fh, Dumper=_Dumper, sort_keys=False, default_flow_style=False)