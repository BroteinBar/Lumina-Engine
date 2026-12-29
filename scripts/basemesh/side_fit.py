#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Fit a head's side profile to measured targets in a closed loop, like face_fit.py does for the
front: render the side, detect nose / eye / ear with the same detector that measured the art, trace
the skull on the render's silhouette, and correct:

  nose     a ridge from between the eyes to the tip, pushed forward (more toward the tip) until the
           nose stands as far ahead of the eye as in the art (kp_nose_ahead_eye, in units of the eye
           -> nose-tip height U)
  ears     lifted until the ear sits as far below the eye as in the art (kp_ear_below_eye)
  cranium  scaled about the brow line so the skull top sits crown_up U above the eye and its back
           skull_back U behind the ear (the shaved heads' proportions)

    python side_fit.py mesh.obj targets.json <focus_y> <frame_m> out.obj [iterations]

targets.json: {"kp_nose_ahead_eye", "kp_ear_below_eye", "crown_up", "skull_back"}."""
from __future__ import annotations

import json
import os
import shutil
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

from face_fit import detector, render_front
from head_landmarks import landmarks
from reproportion import read_obj, write_obj


def smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def measure_side(png: str) -> dict:
    img = np.asarray(Image.open(png).convert("RGB"))
    k, s = detector()(img[:, :, ::-1].copy())
    i = int(np.argmax(s.mean(axis=1)))
    k, s = k[i], s[i]
    eye = k[1] if s[1] >= s[2] else k[2]
    ear = k[3] if s[3] >= s[4] else k[4]
    nose = k[0]
    d = 1 if nose[0] > ear[0] else -1
    U = nose[1] - eye[1]
    # silhouette on the render's flat background
    bg = np.median(np.concatenate([img[:6].reshape(-1, 3), img[:, :6].reshape(-1, 3)]), axis=0)
    m = np.abs(img.astype(float) - bg).max(axis=2) > 25
    lab, n = ndimage.label(m)
    m = lab == 1 + int(np.argmax(ndimage.sum(m, lab, range(1, n + 1))))
    rows = np.nonzero(m.any(axis=1))[0]
    top = rows[0]
    back = []
    for y in range(top + 2, int(ear[1])):
        xs = np.nonzero(m[y])[0]
        back.append(xs.min() if d > 0 else xs.max())
    back_x = min(back) if d > 0 else max(back)
    return {"kp_nose_ahead_eye": float((nose[0] - eye[0]) * d / U), "kp_ear_below_eye": float((ear[1] - eye[1]) / U),
            "crown_up": float((eye[1] - top) / U), "skull_back": float((ear[0] - back_x) * d / U), "U_px": float(U)}


def shape(V0, L, head, amp, ear_dy, crown_s, back_s):
    """The geometric edits, all relative to the starting mesh V0 (so a loop sets them, never stacks)."""
    V = V0.copy()
    eye = (L["eye_L"] + L["eye_R"]) / 2
    tip = L["nose"]
    # nose ridge: forward push growing from the nasion (eye level) to the tip, narrow at the bridge
    t = np.clip((eye[1] - V[:, 1]) / max(eye[1] - tip[1], 1e-4), 0, 1.15)
    width = 0.006 + 0.008 * np.clip(t, 0, 1)
    across = np.exp(-(V[:, 0] / width) ** 2)
    front = smooth((V[:, 2] - (tip[2] - 0.035)) / 0.02)
    below = smooth((tip[1] - 0.006 - V[:, 1]) / 0.006)                # fade out under the tip
    prof = np.where(t <= 1, t ** 1.3, 1.0) * (1 - below)
    V[:, 2] += amp * prof * across * front * head
    # ears: lift
    for e in ("ear_L", "ear_R"):
        w = smooth(1 - np.linalg.norm(V0 - L[e], axis=1) / 0.045)
        V[:, 1] += ear_dy * w * head
    # cranium: above the brow, scale height (about the brow) and depth behind the ears
    brow_y = eye[1] + 0.012
    up = smooth((V0[:, 1] - brow_y) / 0.03) * head
    V[:, 1] = V[:, 1] + (brow_y + (V[:, 1] - brow_y) * crown_s - V[:, 1]) * up
    ear_z = (L["ear_L"][2] + L["ear_R"][2]) / 2
    behind = smooth((ear_z - V0[:, 2]) / 0.02) * smooth((V0[:, 1] - (L["ear_L"][1] - 0.03)) / 0.03) * head
    V[:, 2] = V[:, 2] + (ear_z + (V[:, 2] - ear_z) * back_s - V[:, 2]) * behind
    return V


def main() -> None:
    src, tgt_json, fy, frame, out = sys.argv[1:6]
    iters = int(sys.argv[6]) if len(sys.argv) > 6 else 4
    fy, frame = float(fy), float(frame)
    T = json.load(open(tgt_json))
    work = os.path.join(os.path.dirname(os.path.abspath(out)), "side_work")
    os.makedirs(work, exist_ok=True)
    lines, vi, V0, faces = read_obj(src)
    srcdir = os.path.dirname(os.path.abspath(src))
    for f in os.listdir(srcdir):
        if f.endswith(".png"):
            shutil.copy(os.path.join(srcdir, f), work)
    mtl = os.path.splitext(src)[0] + ".mtl"
    cur = os.path.join(work, "cur.obj")
    if os.path.exists(mtl):
        shutil.copy(mtl, os.path.join(work, "cur.mtl"))
        lines = [("mtllib cur.mtl" if l.startswith("mtllib") else l) for l in lines]
    neck_y = fy - frame * 0.5
    head = smooth((V0[:, 1] - neck_y) / 0.02)
    Hv = V0[V0[:, 1] > neck_y]
    L = landmarks(Hv)
    p = {"amp": 0.0, "ear_dy": 0.0, "crown_s": 1.0, "back_s": 1.0}
    hist = []
    tag0 = os.path.basename(out).replace(".obj", "")
    for it in range(iters + 1):
        V = shape(V0, L, head, **p)
        write_obj(cur, lines, vi, V)
        png = render_front(cur, "%s_s%d" % (tag0, it), fy, frame, work, view="side")
        m = measure_side(png)
        err = {k: round(m[k] - T[k], 3) for k in T}
        hist.append({"iter": it, "params": dict(p), "measured": {k: round(v, 3) for k, v in m.items()}, "error": err})
        print("iter %d  %s  err %s" % (it, {k: round(v, 4) for k, v in p.items()}, err), flush=True)
        if it == iters:
            break
        U_m = (L["eye_L"][1] + L["eye_R"][1]) / 2 - L["nose"][1]          # U in metres (approximately)
        p["amp"] += -err["kp_nose_ahead_eye"] * U_m * 0.8
        p["ear_dy"] += err["kp_ear_below_eye"] * U_m * 0.8
        p["crown_s"] *= 1 - 0.8 * err["crown_up"] / max(m["crown_up"], 1e-3)
        p["back_s"] *= 1 - 0.8 * err["skull_back"] / max(m["skull_back"], 1e-3)
    name = os.path.splitext(os.path.basename(out))[0]
    write_obj(out, [("mtllib %s.mtl" % name if l.startswith("mtllib") else l) for l in lines], vi, V)
    if os.path.exists(mtl):
        shutil.copy(os.path.join(work, "cur.mtl"), os.path.splitext(out)[0] + ".mtl")
    json.dump(hist, open(os.path.splitext(out)[0] + ".side.json", "w"), indent=1)


if __name__ == "__main__":
    main()
