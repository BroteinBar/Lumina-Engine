#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Fit a head's face to measured target proportions in a closed loop: render it front-on, detect the
68 facial landmarks on the render (the same detector that measured the art), build target landmark
positions from the target ratios, and warp the face toward them; repeat until the render measures
like the art.

The frame is kept: the cheekbone width and the brow line stay where they are, and every other
feature is placed by ratio from them (face height, jaw / chin width, eye size, openness, spacing
and height, nose length and width, mouth width and height). The warp is a 2D thin-plate field in
the front plane with zero-displacement anchors round the head, applied fully to the face's front
and faded out toward the back of the skull, the ears and the neck.

    python face_fit.py mesh.obj targets.json <focus_y> <frame_m> out.obj [iterations]

mesh.obj is a joined head + body (with its .mtl); renders go through render_turnaround.py on the
render host (RENDER_HOST, a machine you reach with ssh)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image

from reproportion import read_obj, write_obj

HOST = os.environ.get("RENDER_HOST", "localhost")
RES = 1100
RATIOS = ["face_w_over_h", "jaw_w_over_face_w", "chin_w_over_face_w", "eye_w_over_face_w", "eye_h_over_w",
          "eye_gap_over_eye_w", "eye_line_up_from_chin", "nose_len_over_h", "nose_w_over_face_w",
          "mouth_w_over_face_w", "mouth_up_from_chin"]
_model = None


def detector():
    global _model
    if _model is None:
        from rtmlib import Wholebody
        _model = Wholebody(mode="performance", backend="onnxruntime", device="cpu")
    return _model


def detect(png: str, fy: float, frame: float) -> np.ndarray:
    """68 face points in metres (x right = body +X, y up)."""
    img = np.asarray(Image.open(png).convert("RGB"))
    kps, sc = detector()(img[:, :, ::-1].copy())
    F = kps[int(np.argmax(sc.mean(axis=1)))][23:91]
    n = img.shape[0]
    return np.c_[(F[:, 0] - n / 2) / n * frame, fy - (F[:, 1] - n / 2) / n * frame]


def measure(P: np.ndarray) -> dict:
    """The art's ratios, computed on points with y up (so heights flip sign versus image rows)."""
    d = lambda a, b: float(np.linalg.norm(P[a] - P[b]))
    brow = (P[19, 1] + P[24, 1]) / 2
    fh = brow - P[8, 1]
    W = d(0, 16)
    ew = (d(36, 39) + d(42, 45)) / 2
    eh = (abs((P[37, 1] + P[38, 1]) / 2 - (P[41, 1] + P[40, 1]) / 2) + abs((P[43, 1] + P[44, 1]) / 2 - (P[47, 1] + P[46, 1]) / 2)) / 2
    eye_y = (P[36:48, 1]).mean()
    return {"face_w_over_h": W / fh, "jaw_w_over_face_w": d(4, 12) / W, "chin_w_over_face_w": d(6, 10) / W,
            "eye_w_over_face_w": ew / W, "eye_h_over_w": eh / ew, "eye_gap_over_eye_w": d(39, 42) / ew,
            "eye_line_up_from_chin": (eye_y - P[8, 1]) / fh, "nose_len_over_h": (P[27, 1] - P[33, 1]) / fh,
            "nose_w_over_face_w": d(31, 35) / W, "mouth_w_over_face_w": d(48, 54) / W,
            "mouth_up_from_chin": ((P[51, 1] + P[57, 1]) / 2 - P[8, 1]) / fh}


def targets(P: np.ndarray, T: dict, step: float = 1.0) -> np.ndarray:
    """Target positions for the 68 points; `step` < 1 moves only part of the way (stable loops)."""
    Q = P.copy()
    cx = (P[0, 0] + P[16, 0]) / 2
    W = np.linalg.norm(P[16] - P[0])
    yb = (P[19, 1] + P[24, 1]) / 2
    fh_now = yb - P[8, 1]
    fh = W / T["face_w_over_h"]
    yc = yb - fh
    m = measure(P)
    # jaw contour: keep each point's height fraction, rescale its half-width by a factor that runs
    # cheekbone (1) -> jaw angle -> chin
    fj = T["jaw_w_over_face_w"] / m["jaw_w_over_face_w"]
    fc = T["chin_w_over_face_w"] / m["chin_w_over_face_w"]
    for i in range(17):
        dist = abs(i - 8)
        f = np.interp(dist, [0, 2, 4, 8], [fc, fc, fj, 1.0])
        frac = (yb - P[i, 1]) / fh_now
        Q[i, 0] = cx + (P[i, 0] - cx) * f
        Q[i, 1] = yb - frac * fh
    # eyes
    ew_t = T["eye_w_over_face_w"] * W
    gap_t = T["eye_gap_over_eye_w"] * ew_t
    eye_y = yc + T["eye_line_up_from_chin"] * fh
    for k, (lo, hi, sg) in enumerate(((36, 42, -1), (42, 48, 1))):
        G = P[lo:hi]
        c = G.mean(axis=0)
        w = np.linalg.norm(P[lo + 3] - P[lo])
        h = max(abs((G[1, 1] + G[2, 1]) / 2 - (G[5, 1] + G[4, 1]) / 2), 1e-5)
        h_t = T["eye_h_over_w"] * ew_t
        # which side: the eye with the smaller x is the image-left one
        side = np.sign(c[0] - cx)
        c_t = np.array([cx + side * (gap_t / 2 + ew_t / 2), eye_y])
        Q[lo:hi] = c_t + (G - c) * np.array([ew_t / w, h_t / h])
    # nose: nasion stays, length and width to target
    L_t = T["nose_len_over_h"] * fh
    L = P[27, 1] - P[33, 1]
    nw = np.linalg.norm(P[35] - P[31])
    nw_t = T["nose_w_over_face_w"] * W
    for i in range(27, 36):
        Q[i, 1] = P[27, 1] - (P[27, 1] - P[i, 1]) * (L_t / max(L, 1e-5))
        Q[i, 0] = cx + (P[i, 0] - cx) * (nw_t / max(nw, 1e-5) if i >= 31 else 1.0)
    # mouth
    G = P[48:68]
    c = G.mean(axis=0)
    mw = np.linalg.norm(P[54] - P[48])
    s = T["mouth_w_over_face_w"] * W / max(mw, 1e-5)
    my = yc + T["mouth_up_from_chin"] * fh
    Q[48:68] = np.array([cx, my]) + (G - np.array([cx, c[1]])) * np.array([s, 0.5 + 0.5 * s])
    return P + (Q - P) * step


def tps2(src, dst, X):
    n = len(src)
    def U(r):
        return np.where(r > 1e-12, r * r * np.log(np.maximum(r, 1e-12)), 0.0)
    K = U(np.linalg.norm(src[:, None] - src[None], axis=2))
    Pm = np.c_[np.ones(n), src]
    A = np.zeros((n + 3, n + 3))
    A[:n, :n] = K + np.eye(n) * 1e-9
    A[:n, n:] = Pm
    A[n:, :n] = Pm.T
    b = np.zeros((n + 3, 2))
    b[:n] = dst - src
    w = np.linalg.solve(A, b)
    Kx = U(np.linalg.norm(X[:, None] - src[None], axis=2))
    return Kx @ w[:n] + np.c_[np.ones(len(X)), X] @ w[n:]


def warp(V: np.ndarray, P: np.ndarray, Q: np.ndarray, neck_y: float) -> np.ndarray:
    """Move the face's vertices by the 2D field taking P to Q."""
    cx = (P[0, 0] + P[16, 0]) / 2
    W = np.linalg.norm(P[16] - P[0])
    cy = (P[19, 1] + P[8, 1]) / 2
    # anchors: a ring round the face (well outside the jaw and brows) that must not move
    ang = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    ring = np.c_[cx + np.cos(ang) * W * 0.95, cy + np.sin(ang) * W * 1.15]
    src = np.vstack([P, ring])
    dst = np.vstack([Q, ring])
    head = V[:, 1] > neck_y
    D = tps2(src, dst, V[head][:, :2])
    # strength: the face's front gets the full move, fading back across the cheeks to the ears
    zf = np.percentile(V[head][:, 2], 99)
    front = np.clip((V[head][:, 2] - (zf - 0.08)) / 0.05, 0, 1)
    front = front * front * (3 - 2 * front)
    out = V.copy()
    out[head, :2] += D * front[:, None]
    return out


def render_front(obj: str, tag: str, fy: float, frame: float, scratch: str, view: str = "front") -> str:
    base = os.path.splitext(obj)[0]
    rd = "basemesh/fit"
    subprocess.run(["ssh", "-F", "/dev/null", "-o", "BatchMode=yes", HOST, "mkdir -p ~/" + rd], check=True)
    files = [obj, base + ".mtl"] + [os.path.join(os.path.dirname(obj), f) for f in os.listdir(os.path.dirname(obj)) if f.endswith(".png")]
    subprocess.run(["rsync", "-a"] + [f for f in files if os.path.exists(f)] + [HOST + ":" + rd + "/"], check=True)
    name = os.path.basename(obj)
    r = "fit"                                   # rd, relative to ~/basemesh where the command runs
    cmd = ("cd ~/basemesh && rm -rf %s/%s && timeout 600 blender -b -P in/render_turnaround.py -- %s/%s %s/%s --keep-materials "
           "--samples 48 --subdiv 1 --focus %.4f %.4f --views %s > %s/%s.log 2>&1; ls %s/%s/%s.png"
           % (r, tag, r, name, r, tag, fy, frame, view, r, tag, r, tag, view))
    subprocess.run(["ssh", "-F", "/dev/null", "-o", "BatchMode=yes", HOST, cmd], check=True, capture_output=True)
    local = os.path.join(scratch, "%s_%s.png" % (tag, view))
    subprocess.run(["rsync", "-a", "%s:%s/%s/%s.png" % (HOST, rd, tag, view), local], check=True)
    return local


def main() -> None:
    src, tgt_json, fy, frame, out = sys.argv[1:6]
    iters = int(sys.argv[6]) if len(sys.argv) > 6 else 3
    fy, frame = float(fy), float(frame)
    T = json.load(open(tgt_json))
    work = os.path.join(os.path.dirname(os.path.abspath(out)), "fit_work")
    os.makedirs(work, exist_ok=True)
    lines, vi, V, faces = read_obj(src)
    neck_y = fy - frame * 0.6           # below the jaw: the whole face moves, the body never does
    cur = os.path.join(work, "cur.obj")
    for f in os.listdir(os.path.dirname(os.path.abspath(src))):
        if f.endswith((".png", ".mtl")):
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(src)), f), work)
    mtl = os.path.splitext(src)[0] + ".mtl"
    if os.path.exists(mtl):
        shutil.copy(mtl, os.path.join(work, "cur.mtl"))
        lines = [("mtllib cur.mtl" if l.startswith("mtllib") else l) for l in lines]
    tag0 = os.path.basename(out).replace(".obj", "")
    history = []
    for it in range(iters + 1):
        write_obj(cur, lines, vi, V)
        png = render_front(cur, "%s_it%d" % (tag0, it), fy, frame, work)
        P = detect(png, fy, frame)
        m = measure(P)
        err = {k: round(m[k] - T[k], 3) for k in RATIOS}
        history.append({"iter": it, "ratios": {k: round(v, 3) for k, v in m.items()}, "error": err})
        print("iter %d  max |error| %.3f  %s" % (it, max(abs(v) for v in err.values()), err), flush=True)
        if it == iters:
            break
        Q = targets(P, T, step=0.7)
        V = warp(V, P, Q, neck_y)
    name = os.path.splitext(os.path.basename(out))[0]
    write_obj(out, [("mtllib %s.mtl" % name if l.startswith("mtllib") else l) for l in lines], vi, V)
    if os.path.exists(mtl):
        shutil.copy(os.path.join(work, "cur.mtl"), os.path.splitext(out)[0] + ".mtl")
    json.dump(history, open(os.path.splitext(out)[0] + ".fit.json", "w"), indent=1)


if __name__ == "__main__":
    main()
