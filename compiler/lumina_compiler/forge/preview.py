# SPDX-License-Identifier: MPL-2.0
"""Inspection renders for each forge stage: orthographic, painter's-algorithm, albedo x Lambert.

Not a replacement for the engine render — just enough to look at a mesh, a material split, a
skeleton or a deformation without leaving Python.
"""
from __future__ import annotations

from typing import Dict, Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw

VIEWS = {"front": 0.0, "side": 90.0, "back": 180.0, "three_quarter": 35.0}


def render(pos: np.ndarray, tris: np.ndarray, colors: np.ndarray, yaw_deg: float = 0.0, size: int = 512,
           joints: Optional[Dict[str, np.ndarray]] = None, bones: Optional[Sequence[tuple]] = None,
           bg=(48, 52, 60)) -> Image.Image:
    """colors: (F,3) per-triangle 0..255."""
    a = np.radians(yaw_deg)
    R = np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]])   # turn the model
    p = pos @ R.T
    H = max(float(pos[:, 1].max()), 1e-6)
    s = size * 0.92 / H
    ox, oy = size * 0.5, size * 0.96
    tp = p[tris]
    nrm = np.cross(tp[:, 1] - tp[:, 0], tp[:, 2] - tp[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    light = np.array([0.35, 0.55, 0.76])
    shade = 0.45 + 0.55 * np.clip(nrm @ (light / np.linalg.norm(light)), 0.0, 1.0)
    order = np.argsort(tp[:, :, 2].mean(axis=1), kind="stable")       # far (low z) first
    img = Image.new("RGB", (size, size), bg)
    d = ImageDraw.Draw(img)
    xy = np.stack([ox + tp[..., 0] * s, oy - tp[..., 1] * s], axis=-1)
    for f in order:
        if nrm[f, 2] < -0.05:
            continue
        c = tuple(int(v) for v in np.clip(colors[f] * shade[f], 0, 255))
        d.polygon([tuple(v) for v in xy[f]], fill=c)
    if joints:
        jp = {k: (np.asarray(v, dtype=np.float64) @ R.T) for k, v in joints.items() if not k.startswith("_")}
        to2 = lambda v: (ox + v[0] * s, oy - v[1] * s)
        for a_, b_ in bones or []:
            if a_ in jp and b_ in jp:
                d.line([to2(jp[a_]), to2(jp[b_])], fill=(255, 220, 40), width=3)
        for k, v in jp.items():
            x, y = to2(v)
            d.ellipse([x - 4, y - 4, x + 4, y + 4], fill=(255, 60, 60), outline=(0, 0, 0))
    return img


def sheet(images: Sequence[Image.Image], labels: Sequence[str]) -> Image.Image:
    w, h = images[0].size
    out = Image.new("RGB", (w * len(images), h + 18), (20, 20, 24))
    d = ImageDraw.Draw(out)
    for i, (im, lab) in enumerate(zip(images, labels)):
        out.paste(im, (i * w, 18))
        d.text((i * w + 4, 3), lab, fill=(255, 255, 0))
    return out
