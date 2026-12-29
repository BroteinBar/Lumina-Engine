# SPDX-License-Identifier: MPL-2.0
"""Small, independent paint tiles for VRoid locks with root-to-tip V."""

from io import BytesIO

import numpy as np
from PIL import Image, ImageColor


def paint_tiles(base, sheen):
    rng = np.random.default_rng(181)
    rgb = np.array(ImageColor.getrgb(base))
    light = np.array(ImageColor.getrgb(sheen))
    atlas = np.empty((1024, 1024, 3), np.uint8)
    t, u = np.mgrid[:128, :128] / 127
    for k in range(64):
        row, col = divmod(k, 8)
        s = u + 0.035 * np.sin(4 * t + rng.uniform(-1, 1))
        tint = 0.68 + 0.32 * np.sin(t * 3.1) + rng.uniform(-0.055, 0.04)
        crest = 0.43 + rng.uniform(-0.03, 0.03)
        band = abs(t - crest - 0.04 * np.sin(5 * s))
        gloss = np.zeros_like(t)
        for _ in range(19):
            a = s - rng.uniform(0.03, 0.97)
            grain = np.maximum(0, 1 - abs(a) / rng.uniform(0.004, 0.032))
            tint += grain * rng.uniform(-0.25, 0.14) * np.sin(t * 3.14)
            gloss = np.maximum(
                gloss,
                np.clip(
                    (0.95 - band / rng.uniform(0.025, 0.085) - abs(a) / 0.048) * 4, 0, 1
                ),
            )
        dye = rgb * tint[:, :, None]
        tile = dye + (light - dye) * gloss[:, :, None] * 0.78
        atlas[row * 128 : row * 128 + 128, col * 128 : col * 128 + 128] = tile.clip(
            0, 255
        )
    return atlas


def install(app, style):
    png = BytesIO()
    Image.fromarray(paint_tiles(style["color"], style["highlight"])).save(png, "PNG")
    textures = app.doc["textures"]
    textures.append({"source": app.image(png.getvalue(), "PaintedLocks")})
    return len(textures) - 1
