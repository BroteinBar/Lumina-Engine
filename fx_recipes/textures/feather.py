# SPDX-License-Identifier: MPL-2.0
"""T_Feather01: one small wing feather, white on nothing, drawn from numbers so that anybody can make it again.
    python fx_recipes/textures/feather.py <effect project>/vfx/textures/processed/T_Feather01.png"""
import sys
import numpy as np
from PIL import Image, ImageFilter

N = 512
y, x = np.mgrid[0:N, 0:N] / (N - 1.0)
t = np.clip((0.95 - y) / 0.88, 0, 1)                           # 0 at the quill, 1 at the tip
spine = 0.5 + 0.075 * np.sin(np.pi * t * 0.9)
half = 0.150 * np.clip((t - 0.10) / 0.16, 0, 1) ** 0.6 * np.clip((1 - t) / 0.42, 0, 1) ** 0.55
d = x - spine
vane = np.abs(d) < half * np.where(d > 0, 1.0, 0.74)
barbs = 0.95 + 0.05 * np.sin(t * 120 - np.abs(d) * 230)   # the vanes run slantwise off the quill
for at, side, deep in ((0.42, 1, 0.075), (0.66, -1, 0.06), (0.74, 1, 0.05)):   # where it has split
    notch = np.abs((t - at) - np.abs(d) * 0.55) < 0.011 * np.clip((np.abs(d) - (half - deep)) / deep, 0, 1)
    vane &= ~(notch & (np.sign(d) == side))
quill = (np.abs(d) < 0.0075 * (1.25 - t)) & (y > 0.10) & (y < 0.95)
light = np.where(quill, 0.62, barbs * (0.86 + 0.14 * (d > 0)))
alpha = (vane | quill).astype(float)
img = np.dstack([np.repeat(light[..., None], 3, 2), alpha])
Image.fromarray((np.clip(img, 0, 1) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.8)).resize((256, 256), Image.LANCZOS).save(sys.argv[1])
