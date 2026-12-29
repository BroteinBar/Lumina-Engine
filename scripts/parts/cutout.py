#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Plain-background drawing -> RGBA cutout (background = near-white pixels connected to the border),
cropped to the subject with a margin and squared. Generic: cutout.py in.png out.png [--tol 0.06]."""
import sys

import numpy as np
from PIL import Image
from scipy import ndimage


def cutout(src: str, dst: str, tol: float = 0.06, margin: float = 0.08) -> None:
    rgb = np.asarray(Image.open(src).convert("RGB")).astype(np.float64) / 255.0
    corners = np.concatenate([rgb[:8, :8], rgb[:8, -8:], rgb[-8:, :8], rgb[-8:, -8:]]).reshape(-1, 3)
    white = np.abs(rgb - np.median(corners, axis=0)).max(axis=-1) < tol      # the sheet's own backdrop
    lab, _n = ndimage.label(white)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    bg = np.isin(lab, border[border > 0])
    fg = ndimage.binary_fill_holes(~bg)
    # an outlined mannequin head or limb encloses plain backdrop: enclosed regions that are the
    # backdrop's own colour (not off-white fur or cloth) stay transparent
    enclosed_bg = white & ~bg
    lab2, n2 = ndimage.label(enclosed_bg)
    if n2:
        sizes2 = ndimage.sum(enclosed_bg, lab2, range(1, n2 + 1))
        flat = [i + 1 for i in range(n2) if sizes2[i] >= 0.002 * fg.sum()]
        fg &= ~np.isin(lab2, flat)
    fg = ndimage.binary_opening(fg, iterations=3)       # thin sketch lines (a mannequin's outline) go
    keep, n = ndimage.label(fg)
    if n > 1:                                           # drop specks, keep parts >= 2% of the largest
        sizes = ndimage.sum(fg, keep, range(1, n + 1))
        fg = np.isin(keep, [i + 1 for i in range(n) if sizes[i] >= 0.02 * sizes.max()])
    alpha = ndimage.gaussian_filter(fg.astype(np.float64), 0.6)
    ys, xs = np.nonzero(fg)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    side = int(max(y1 - y0, x1 - x0) * (1 + 2 * margin))
    out = np.zeros((side, side, 4))
    oy, ox = (side - (y1 - y0)) // 2, (side - (x1 - x0)) // 2
    out[oy:oy + y1 - y0, ox:ox + x1 - x0, :3] = rgb[y0:y1, x0:x1]
    out[oy:oy + y1 - y0, ox:ox + x1 - x0, 3] = alpha[y0:y1, x0:x1]
    Image.fromarray((out * 255 + 0.5).astype(np.uint8)).save(dst)


if __name__ == "__main__":
    cutout(sys.argv[1], sys.argv[2], float(sys.argv[sys.argv.index("--tol") + 1]) if "--tol" in sys.argv else 0.06)
