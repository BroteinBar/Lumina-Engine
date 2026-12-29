# SPDX-License-Identifier: MPL-2.0
"""Deterministic background removal for generated reference sheets.

Stage 1 asks the image model for a flat, plain background, so no segmentation model is needed: the
background is the region of near-background colour connected to the image border, plus enclosed
flat pockets of the same colour (the gaps between arms and torso, between the legs). The character
is then tight-cropped and centred on a square transparent canvas.
"""
from __future__ import annotations

from typing import Dict, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage


def background_color(rgb: np.ndarray, patch: int = 12) -> np.ndarray:
    h, w = rgb.shape[:2]
    corners = np.concatenate([rgb[:patch, :patch].reshape(-1, 3), rgb[:patch, w - patch:].reshape(-1, 3),
                              rgb[h - patch:, :patch].reshape(-1, 3), rgb[h - patch:, w - patch:].reshape(-1, 3)])
    return np.median(corners.astype(np.float64), axis=0)


def background_mask(rgb: np.ndarray, tol: float = 26.0, pocket_tol: float = 12.0, min_pocket_frac: float = 0.0015) -> np.ndarray:
    """True where the pixel is background. Enclosed pockets count only above `min_pocket_frac` of the
    image: an arm looped against the torso leaves a big hole, a pale highlight on armour a small one."""
    min_pocket = int(min_pocket_frac * rgb.shape[0] * rgb.shape[1])
    img = rgb.astype(np.float64)
    bg = background_color(rgb)
    dist = np.linalg.norm(img - bg, axis=2)
    lab, _n = ndimage.label(dist < tol)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    is_bg = np.isin(lab, border[border > 0])
    # flat background-coloured pockets enclosed by the figure (no texture, so not a white shirt)
    gray = img.mean(axis=2)
    grad = np.hypot(ndimage.sobel(gray, 0), ndimage.sobel(gray, 1)) / 8.0
    lab2, n2 = ndimage.label((dist < pocket_tol) & ~is_bg)
    if n2:
        idx = np.arange(1, n2 + 1)
        area = ndimage.sum(np.ones_like(dist), lab2, idx)
        med = ndimage.median(dist, lab2, idx)
        g70 = np.array([np.percentile(grad[lab2 == i], 70) for i in idx[area >= min_pocket]]) if (area >= min_pocket).any() else []
        keep = idx[area >= min_pocket]
        for i, g in zip(keep, g70):
            if med[i - 1] < pocket_tol * 0.8 and g < 2.5:
                is_bg |= lab2 == i
    # drop speckle: keep only the largest foreground component (and anything touching it)
    fg = ~is_bg
    lab3, n3 = ndimage.label(fg)
    if n3 > 1:
        sizes = ndimage.sum(fg, lab3, np.arange(1, n3 + 1))
        fg = lab3 == (int(np.argmax(sizes)) + 1)
    return ~fg


def cutout(img: Image.Image, canvas: int = 1024, margin: float = 0.06) -> Tuple[Image.Image, Dict[str, float]]:
    """RGBA character centred on a transparent `canvas` square; returns (image, stats)."""
    rgb = np.asarray(img.convert("RGB"))
    bgm = background_mask(rgb)
    alpha = np.where(bgm, 0, 255).astype(np.uint8)
    # soften the cut by one pixel so the 3D model does not pick up a hard background halo
    alpha = np.minimum(alpha, (ndimage.uniform_filter(alpha.astype(np.float64), 3) * 1.6).clip(0, 255).astype(np.uint8))
    ys, xs = np.nonzero(alpha > 128)
    if len(xs) == 0:
        raise ValueError("cutout: no foreground found")
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    rgba = np.dstack([rgb, alpha])[y0:y1, x0:x1]
    crop = Image.fromarray(np.ascontiguousarray(rgba))
    inner = int(round(canvas * (1.0 - 2.0 * margin)))
    s = min(inner / crop.width, inner / crop.height)
    rs = crop.resize((max(1, int(round(crop.width * s))), max(1, int(round(crop.height * s)))), Image.LANCZOS)
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    out.paste(rs, ((canvas - rs.width) // 2, (canvas - rs.height) // 2), rs)
    stats = {"foreground_fraction": float((alpha > 128).mean()), "crop_aspect": float((y1 - y0) / max(1, x1 - x0)),
             "touches_border": bool(y0 == 0 or x0 == 0 or y1 == rgb.shape[0] or x1 == rgb.shape[1])}
    return out, stats
