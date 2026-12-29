#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Scale a joined mesh's head about the top of the neck so its eye-to-chin distance matches the
body's measured head size (the cast's head unit is 2 x eye-to-chin); the change fades out across the
neck, so the join to the body stays where it is.

    python head_scale.py in.obj <eye_y> <chin_y> <target_eye_chin_m> out.obj"""
import shutil
import sys

import numpy as np

from reproportion import read_obj, write_obj

src, eye_y, chin_y, target, out = sys.argv[1:6]
eye_y, chin_y, target = float(eye_y), float(chin_y), float(target)
lines, vi, V, faces = read_obj(src)
f = target / (eye_y - chin_y)
piv_y = chin_y - 0.012
neck = V[(np.abs(V[:, 1] - piv_y) < 0.006)]
piv = np.array([0.0, piv_y, np.median(neck[:, 2]) if len(neck) else 0.0])
w = np.clip((V[:, 1] - (piv_y - 0.035)) / 0.035, 0, 1)
w = w * w * (3 - 2 * w)
k = 1 + (f - 1) * w
V2 = piv + (V - piv) * k[:, None]
write_obj(out, lines, vi, V2)
try:
    shutil.copy(src[:-4] + ".mtl", out[:-4] + ".mtl")
except FileNotFoundError:
    pass
print("head x%.3f about y %.3f: eye-to-chin %.3f -> %.3f m, top %.3f -> %.3f" % (f, piv_y, eye_y - chin_y, target, V[:, 1].max(), V2[:, 1].max()))
