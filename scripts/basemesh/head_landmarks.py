#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Facial landmarks of a head mesh (any topology, Lumina space: metres, +Y up, facing +Z):
crown, chin, nose tip, eye centres, ear tips, neck base.

Eyes are found as the face's two deepest dips: a smooth quadratic surface is fitted to the front of
the face around the eye band, and each eye is the most recessed point under it on its side (works
for painted-eye sculpts with shallow dips and for heads with modelled eye discs alike).

    python head_landmarks.py head.obj [more.obj ...]
"""
from __future__ import annotations

import json
import sys

import numpy as np


def load_verts(path: str) -> np.ndarray:
    return np.array([[float(x) for x in l.split()[1:4]] for l in open(path) if l.startswith("v ")])


def load_faces(path: str):
    return [[int(t.split("/")[0]) - 1 for t in l.split()[1:]] for l in open(path) if l.startswith("f ")]


def valence(n: int, faces) -> np.ndarray:
    nb = [set() for _ in range(n)]
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1]):
            nb[a].add(b)
            nb[b].add(a)
    return np.array([len(x) for x in nb])


def landmarks(V: np.ndarray, faces=None) -> dict:
    top = V[np.argmax(V[:, 1])]
    V[:, 2].max()
    # nose: the front-most point in the face's middle band (not the chin or the forehead)
    y0, y1 = V[:, 1].min(), V[:, 1].max()
    H = y1 - y0
    mid = (V[:, 1] > y0 + 0.25 * H) & (V[:, 1] < y0 + 0.7 * H) & (np.abs(V[:, 0]) < 0.02)
    nose = V[mid][np.argmax(V[mid][:, 2])]
    # chin: below the nose, the lowest point that is still on the face's front
    # chin: below the nose, the lowest point still on the face's front (a reference whose neck
    # juts forward pins its chin with an override instead)
    below = (V[:, 1] < nose[1] - 0.01) & (np.abs(V[:, 0]) < 0.015) & (V[:, 2] > nose[2] - 0.04)
    C = V[below]
    chin = C[np.argmin(C[:, 1] - 0.8 * (C[:, 2] - nose[2]))]
    # eyes: the deepest dips under a quadratic fitted to the face front, in the band above the nose
    band = (V[:, 1] > nose[1] + 0.005) & (V[:, 1] < nose[1] + 0.07) & (np.abs(V[:, 0]) < 0.058) & (V[:, 2] > nose[2] - 0.07)
    B = V[band]
    # the face's outer shell only: per (x, y) cell keep the front-most vertex
    cell = np.round(B[:, :2] / 0.003).astype(int)
    order = np.lexsort((-B[:, 2], cell[:, 1], cell[:, 0]))
    _, first = np.unique(cell[order], axis=0, return_index=True)
    S = B[order][first]
    X = np.c_[np.ones(len(S)), S[:, 0], S[:, 1], S[:, 0] ** 2, S[:, 0] * S[:, 1], S[:, 1] ** 2]
    coef, *_ = np.linalg.lstsq(X, S[:, 2], rcond=None)
    res = S[:, 2] - X @ coef
    eyes = {}
    for side, sg in (("L", 1), ("R", -1)):
        m = (np.sign(S[:, 0]) == sg) & (np.abs(S[:, 0]) > 0.015)
        P, r = S[m], res[m]
        deep = P[r <= np.percentile(r, 3)]
        eyes[side] = deep.mean(axis=0)
    if faces is not None:
        # a modelled eye disc is radial: its centre is one vertex where many edges meet
        val = valence(len(V), faces)
        for side, sg in (("L", 1), ("R", -1)):
            m = band & (np.sign(V[:, 0]) == sg) & (val >= 8)
            if m.any():
                cand = np.nonzero(m)[0]
                eyes[side] = V[cand[np.argmax(val[cand])]]
    ear_band = (V[:, 1] > nose[1] - 0.05) & (V[:, 1] < nose[1] + 0.07)
    ears = {}
    for side, sg in (("L", 1), ("R", -1)):
        E = V[ear_band & (np.sign(V[:, 0]) == sg)]
        ears[side] = E[np.argmax(np.abs(E[:, 0]))]
    return {"crown": top, "nose": nose, "chin": chin, "eye_L": eyes["L"], "eye_R": eyes["R"],
            "ear_L": ears["L"], "ear_R": ears["R"]}


def apply_overrides(V: np.ndarray, L: dict, over: dict) -> dict:
    """over: {name: y} pins a centre-line landmark's height (x = 0), {name: [x, y]} pins any landmark;
    z is the face front there (for an eye hole: the lids around it)."""
    for k, val in over.items():
        x, y = (0.0, val) if not isinstance(val, (list, tuple)) else val
        r = 0.006 if not isinstance(val, (list, tuple)) else 0.012
        m = (np.abs(V[:, 0] - x) < r) & (np.abs(V[:, 1] - y) < max(r / 3, 0.002))
        p = V[m][np.argmax(V[m][:, 2])].copy()
        p[0], p[1] = x, y
        L[k] = p
    return L


def main() -> None:
    out = {}
    for p in sys.argv[1:]:
        L = landmarks(load_verts(p), load_faces(p))
        out[p] = {k: [round(float(x), 4) for x in v] for k, v in L.items()}
        h = L["crown"][1] - L["chin"][1]
        eye_y = (L["eye_L"][1] + L["eye_R"][1]) / 2
        print("%s\n  %s\n  head %.3f m; eye line %.0f%% up from chin; eye spacing %.3f; nose %.0f%% up" % (
            p, out[p], h, (eye_y - L["chin"][1]) / h * 100, L["eye_L"][0] - L["eye_R"][0], (L["nose"][1] - L["chin"][1]) / h * 100))
    json.dump(out, open("/dev/stdout", "w"), indent=0) if False else None


if __name__ == "__main__":
    main()
