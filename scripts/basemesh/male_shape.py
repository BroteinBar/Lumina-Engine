#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""The male head's structure, on top of the shared head (eyes stay the female head's):

  skull     lower forehead (the crown sits `crown_ratio` x eye-to-chin above the eyes), the top
            flattened a little and the upper sides widened a little (a structured skull, not an egg),
            the back of the head pulled in by `back_s`
  chin      broader and squarer: its front comes forward, its corners widen and drop
  jaw       a defined corner below each ear: the jaw angle pushed out and down, so the jawline runs
            in a clear line from the chin to below the ear in front and side views

    python male_shape.py in.obj <eye_y> <chin_y> out.obj [crown_ratio back_s]
"""
from __future__ import annotations

import shutil
import sys

import numpy as np

from head_landmarks import landmarks
from reproportion import adjacency, read_obj, write_obj


def smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def main() -> None:
    src, eye_y, chin_y, out = sys.argv[1:5]
    crown_ratio = float(sys.argv[5]) if len(sys.argv) > 5 else 0.80
    back_s = float(sys.argv[6]) if len(sys.argv) > 6 else 0.86
    eye_y, chin_y = float(eye_y), float(chin_y)
    lines, vi, V0, faces = read_obj(src)
    neck_y = chin_y - 0.03
    head = smooth((V0[:, 1] - neck_y) / 0.02)
    H = V0[V0[:, 1] > neck_y]
    L = landmarks(H)
    V = V0.copy()
    ec = eye_y - chin_y
    brow_y = eye_y + 0.012
    ear_z = (L["ear_L"][2] + L["ear_R"][2]) / 2
    ear_y = (L["ear_L"][1] + L["ear_R"][1]) / 2
    half_w = np.abs(H[(np.abs(H[:, 1] - brow_y) < 0.01)][:, 0]).max()

    # --- skull: fitted to an explicit target shape --------------------------------------------
    # an ellipsoid with its own front / back / top / side radii (centre a little behind the ears,
    # just under the brow): the side radius keeps the temples' width, the top puts the crown
    # crown_ratio x eye-to-chin above the eyes, the back is the current back pulled in by back_s,
    # the front meets the forehead. The skull's vertices are drawn onto it (radially from the
    # centre), fully above the brow and away from the face and ears.
    c = np.array([0.0, brow_y - 0.01, ear_z + 0.008])
    rx = half_w
    ry = crown_ratio * ec + eye_y - c[1]
    fore = H[(np.abs(H[:, 0]) < 0.01) & (np.abs(H[:, 1] - (brow_y + 0.02)) < 0.006)]
    rf = max(fore[:, 2].max() - c[2], 0.03)
    back_now = H[(H[:, 1] > c[1])][:, 2].min()
    rb = (c[2] - back_now) * back_s
    d = V0 - c
    n = np.linalg.norm(d, axis=1)
    u = d / np.maximum(n[:, None], 1e-9)
    rz = np.where(u[:, 2] > 0, rf, rb)
    r_t = 1.0 / np.sqrt((u[:, 0] / rx) ** 2 + (u[:, 1] / ry) ** 2 + (u[:, 2] / rz) ** 2)
    target = c + u * r_t[:, None]
    # above the brow everywhere; at the back of the head, down to just below the ears too (the
    # occiput), fading into the neck
    above = smooth((V0[:, 1] - (brow_y - 0.005)) / 0.025)
    at_back = smooth((c[2] - 0.01 - V0[:, 2]) / 0.02) * smooth((V0[:, 1] - (ear_y - 0.04)) / 0.03)
    w = np.maximum(above, at_back) * head
    w *= 1 - smooth((V0[:, 2] - (c[2] + rf * 0.75)) / 0.015) * smooth((brow_y + 0.03 - V0[:, 1]) / 0.02)   # not the brow / face front
    for e in ("ear_L", "ear_R"):
        w *= 1 - smooth(1 - np.linalg.norm(V0 - L[e], axis=1) / 0.04)
    np.clip((V0[:, 1] - brow_y) / max(ry, 1e-4), 0, 1)
    V = V + (target - V) * w[:, None]
    # --- chin --------------------------------------------------------------------------------
    chin_front = smooth(1 - np.abs(V0[:, 1] - (chin_y + 0.008)) / 0.022) * smooth((V0[:, 2] - (ear_z + 0.04)) / 0.03)
    across = smooth(1 - np.abs(V0[:, 0]) / 0.035)
    V[:, 2] += 0.004 * chin_front * across * head                         # comes forward
    corner = chin_front * smooth((np.abs(V0[:, 0]) - 0.008) / 0.02) * across
    V[:, 0] += np.sign(V0[:, 0]) * 0.004 * corner * head                  # corners widen
    V[:, 1] -= 0.002 * corner * head                                      # and drop (a squarer chin)

    # --- jaw angle ---------------------------------------------------------------------------
    for sg in (1, -1):
        jaw = np.array([sg * half_w * 0.86, chin_y + 0.35 * ec * 0.5, ear_z + 0.012])
        w = smooth(1 - np.linalg.norm((V0 - jaw) * [1.0, 1.3, 1.0], axis=1) / 0.035) * head
        V[:, 0] += sg * 0.006 * w
        V[:, 1] -= 0.004 * w
    # smooth only where it moved, keeping the quads even
    moved = np.linalg.norm(V - V0, axis=1) > 1e-5
    A = adjacency(len(V), faces)
    deg = np.maximum(np.asarray(A.sum(axis=1)).ravel(), 1.0)
    for _ in range(2):
        avg = (A @ V) / deg[:, None]
        V[moved] += 0.25 * (avg[moved] - V[moved])
    write_obj(out, lines, vi, V)
    try:
        shutil.copy(src[:-4] + ".mtl", out[:-4] + ".mtl")
    except FileNotFoundError:
        pass
    print("skull fitted: radii side %.3f top %.3f front %.3f back %.3f m (crown %.3f -> %.3f); chin squared; jaw corners set" % (
        rx, ry, rf, rb, V0[:, 1].max(), V[:, 1].max()))


if __name__ == "__main__":
    main()
