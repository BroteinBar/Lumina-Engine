# SPDX-License-Identifier: MPL-2.0
"""Forge input audit: measure every input image against the fidelity contract (docs/FORGE_INPUT_SPEC.md).

Runs at the start of `lumina-compile forge`. Each input gets plain measurements — size, the pixel
budget its face will get, sharpness (variance of the Laplacian), tonal range, how cleanly the
figure separates from its background — and a list of warnings for every contract floor it misses.
The audit goes into forge_report.json; with `--strict-inputs` a miss stops the run instead.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image
from scipy import ndimage

from .cutout import background_color

# Contract floors and recommendations (keep in step with docs/FORGE_INPUT_SPEC.md).
SHEET_MIN_HEIGHT = 1024
SHEET_RECOMMENDED = (1536, 2048)
SHEET_MIN_FACE = 256          # face crop edge, px, when no portrait is supplied or synthesized
PORTRAIT_MIN = 512
PORTRAIT_RECOMMENDED = 1024
SHARPNESS_MIN = 40.0          # variance of the Laplacian on 0-255 luminance, over the figure
CONTRAST_MIN = 0.45           # luminance p98 - p2, 0..1, over the figure
BACKGROUND_STD_MAX = 6.0      # corner-patch colour spread (0-255) for a "flat" background
FIGURE_FILL = (0.04, 0.85)    # figure area as a fraction of the image


class InputContractError(ValueError):
    pass


def _luma(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., :3].astype(np.float64) @ np.array([0.2126, 0.7152, 0.0722])


def figure_mask(img: Image.Image) -> np.ndarray:
    """Alpha if the image has a real one, else everything that differs from the corner colour."""
    a = np.asarray(img.convert("RGBA"))
    if (a[..., 3] < 10).mean() > 0.02:
        return a[..., 3] > 128
    rgb = a[..., :3].astype(np.float64)
    d = np.linalg.norm(rgb - background_color(a[..., :3]), axis=2)
    m = ndimage.binary_opening(d > 26.0, iterations=2)
    lab, n = ndimage.label(m)
    if n > 1:
        sizes = ndimage.sum(m, lab, np.arange(1, n + 1))
        m = lab == (int(np.argmax(sizes)) + 1)
    return m


def sharpness(lum: np.ndarray, mask: Optional[np.ndarray] = None) -> float:
    lap = ndimage.laplace(lum)
    sel = ndimage.binary_erosion(mask, iterations=3) if mask is not None and mask.any() else np.ones(lum.shape, bool)
    return float(lap[sel].var()) if sel.any() else 0.0


def face_box(img: Image.Image, mask: np.ndarray) -> Dict[str, Any]:
    """Where the face is and how many pixels it gets. Skin-coloured blob in the top fifth of the
    figure when there is one; otherwise anime proportions (chin-to-brow ~ 7.5% of the figure)."""
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return {"method": "none", "width": 0, "height": 0}
    top, bot = ys.min(), ys.max()
    h = bot - top + 1
    rgb = np.asarray(img.convert("RGB")).astype(np.float64)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    skin = (r > 95) & (g > 40) & (b > 20) & (r > g) & (r > b) & ((r - np.minimum(g, b)) > 15) & mask
    skin[: top] = False
    skin[int(top + 0.2 * h):] = False
    lab, n = ndimage.label(skin)
    if n:
        sizes = ndimage.sum(skin, lab, np.arange(1, n + 1))
        k = int(np.argmax(sizes)) + 1
        if sizes[k - 1] > 0.0004 * h * h:
            fy, fx = np.nonzero(lab == k)
            return {"method": "skin", "x0": int(fx.min()), "y0": int(fy.min()), "width": int(np.ptp(fx) + 1),
                    "height": int(np.ptp(fy) + 1)}
    fh = int(round(0.075 * h))
    return {"method": "proportion", "width": int(round(fh * 0.85)), "height": fh}


def audit_image(path: str, role: str, has_portrait: bool = False) -> Dict[str, Any]:
    """Measurements + warnings for one input. role: sheet | portrait | view."""
    img = Image.open(path)
    w, h = img.size
    mask = figure_mask(img) if role != "portrait" else np.ones((h, w), bool)
    lum = _luma(np.asarray(img.convert("RGB")))
    sel = mask if mask.any() else np.ones_like(mask)
    p2, p98 = np.percentile(lum[sel], [2, 98])
    rep: Dict[str, Any] = {"path": path, "role": role, "width": w, "height": h, "mode": img.mode,
                           "sharpness_laplacian_var": round(sharpness(lum, mask), 2),
                           "contrast_p2_p98": round(float(p98 - p2) / 255.0, 4)}
    warn: List[str] = []
    if role in ("sheet", "view"):
        fill = float(mask.mean())
        a = np.asarray(img.convert("RGBA"))
        corners = np.concatenate([a[:12, :12, :3].reshape(-1, 3), a[:12, -12:, :3].reshape(-1, 3),
                                  a[-12:, :12, :3].reshape(-1, 3), a[-12:, -12:, :3].reshape(-1, 3)]).astype(float)
        ys, xs = np.nonzero(mask)
        touches = bool(len(ys) and (ys.min() <= 1 or ys.max() >= h - 2))
        rep.update({"figure_fill": round(fill, 4), "background_std": round(float(corners.std(axis=0).mean()), 2),
                    "has_alpha": bool((a[..., 3] < 10).mean() > 0.02), "figure_cropped": touches,
                    "figure_height_px": int(np.ptp(ys) + 1) if len(ys) else 0})
        if h < SHEET_MIN_HEIGHT:
            warn.append("image is %d px tall; the contract minimum is %d (recommended %dx%d)" % ((h, SHEET_MIN_HEIGHT) + SHEET_RECOMMENDED))
        if touches:
            warn.append("the figure touches the top or bottom edge: head-to-feet framing is required")
        if not rep["has_alpha"] and rep["background_std"] > BACKGROUND_STD_MAX:
            warn.append("background is not flat (corner spread %.1f > %.1f): the cutout may be unreliable" % (rep["background_std"], BACKGROUND_STD_MAX))
        if not FIGURE_FILL[0] <= fill <= FIGURE_FILL[1]:
            warn.append("figure covers %.0f%% of the image (expected %d-%d%%)" % (fill * 100, FIGURE_FILL[0] * 100, FIGURE_FILL[1] * 100))
        if role == "sheet":
            fb = face_box(img, mask)
            rep["face_box"] = fb
            edge = min(fb.get("width", 0), fb.get("height", 0))
            rep["face_pixel_budget"] = int(fb.get("width", 0) * fb.get("height", 0))
            if edge < SHEET_MIN_FACE and not has_portrait:
                warn.append("the face gets only %dx%d px (minimum %d px edge) and no portrait is supplied or synthesized"
                            % (fb.get("width", 0), fb.get("height", 0), SHEET_MIN_FACE))
    if role == "portrait":
        if min(w, h) < PORTRAIT_MIN:
            warn.append("portrait is %dx%d; the minimum is %d (recommended %d)" % (w, h, PORTRAIT_MIN, PORTRAIT_RECOMMENDED))
    if rep["sharpness_laplacian_var"] < SHARPNESS_MIN:
        warn.append("soft image: Laplacian variance %.1f < %.1f" % (rep["sharpness_laplacian_var"], SHARPNESS_MIN))
    if rep["contrast_p2_p98"] < CONTRAST_MIN:
        warn.append("flat tonal range %.2f < %.2f" % (rep["contrast_p2_p98"], CONTRAST_MIN))
    rep["warnings"] = warn
    rep["ok"] = not warn
    return rep


def audit(inputs: Dict[str, str], has_portrait: bool, strict: bool = False) -> Dict[str, Any]:
    """inputs: {role_name: path} with role names like "sheet", "face_input", "view_side"."""
    out: Dict[str, Any] = {}
    for name, path in inputs.items():
        role = "sheet" if name == "sheet" else ("portrait" if "face" in name or "portrait" in name else "view")
        out[name] = audit_image(path, role, has_portrait)
    out["ok"] = all(v["ok"] for k, v in out.items() if isinstance(v, dict))
    if strict and not out["ok"]:
        problems = ["%s: %s" % (k, w) for k, v in out.items() if isinstance(v, dict) for w in v["warnings"]]
        raise InputContractError("inputs miss the forge contract (--strict-inputs):\n  " + "\n  ".join(problems))
    return out
