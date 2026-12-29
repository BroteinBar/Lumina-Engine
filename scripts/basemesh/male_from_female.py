#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""The male head as a counterpart of the female head: both bases share one mesh layout, vertex for
vertex, so the male's head is the female's head (her eyes, eyelids, brows, skull family) scaled to
his measured head size and set on his neck, plus a few deliberate male differences:

  jaw       a moderately stronger jawline: the jaw corners out and down, the line from chin to ear
            straighter (soft anime, not blocky)
  chin      wider, squarer, a little more forward
  skull     forehead slightly lower; the back of the head flatter and less bulky
  nose      a little longer and more prominent
  iris      larger within the eye (the eye's texture coordinates are zoomed toward the iris centre),
            so the eye shape stays the female's

    python male_from_female.py female.obj male.obj <f_eye_y> <f_chin_y> <m_neck_y> <m_eye_chin> out.obj
"""
from __future__ import annotations

import shutil
import sys

import numpy as np

from head_landmarks import landmarks
from reproportion import adjacency, read_obj, write_obj

P = {"jaw_out": 0.009, "jaw_down": 0.005, "chin_fwd": 0.005, "chin_wide": 0.006, "chin_down": 0.003,
     "crown_ratio": 0.90, "back_s": 0.84, "nose": 1.15, "iris_zoom": 0.88}


def smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def main() -> None:
    fem_p, male_p, f_eye, f_chin, m_neck, m_ec, out = sys.argv[1:8]
    f_eye, f_chin, m_neck, m_ec = map(float, (f_eye, f_chin, m_neck, m_ec))
    fl, fvi, F, ffaces = read_obj(fem_p)
    ml, mvi, M, mfaces = read_obj(male_p)
    assert len(F) == len(M), "the two bases must share one layout"
    # 1. the female head, scaled to his head size, on his neck
    s = m_ec / (f_eye - f_chin)
    f_piv_y = f_chin - 0.012
    fn = F[np.abs(F[:, 1] - f_piv_y) < 0.006]
    mn = M[np.abs(M[:, 1] - m_neck) < 0.006]
    f_piv = np.array([0.0, f_piv_y, np.median(fn[:, 2])])
    m_piv = np.array([0.0, m_neck, np.median(mn[:, 2])])
    w = smooth((F[:, 1] - (f_piv_y - 0.025)) / 0.025)              # head above the neck top, his own neck below
    V = M + ((m_piv + (F - f_piv) * s) - M) * w[:, None]
    head = w
    # landmarks of the new head (male frame)
    Hm = V[head > 0.99]
    L = landmarks(Hm)
    eye_y = m_piv[1] + (f_eye - f_piv_y) * s
    chin_y = m_piv[1] + (f_chin - f_piv_y) * s
    ec = eye_y - chin_y
    brow_y = eye_y + 0.012 * s
    ear_z = (L["ear_L"][2] + L["ear_R"][2]) / 2
    ear_y = (L["ear_L"][1] + L["ear_R"][1]) / 2
    half_w = np.abs(Hm[np.abs(Hm[:, 1] - (chin_y + 0.5 * ec)) < 0.01][:, 0]).max()
    V0 = V.copy()
    # 2. jaw: the corners below the ears out and down
    for sg in (1, -1):
        jaw = np.array([sg * half_w * 0.88, chin_y + 0.22 * ec, ear_z + 0.015])
        jw = smooth(1 - np.linalg.norm((V0 - jaw) * [1.0, 1.2, 1.1], axis=1) / 0.045) * head
        V[:, 0] += sg * P["jaw_out"] * jw
        V[:, 1] -= P["jaw_down"] * jw
    # chin: wider, squarer, forward
    zf = np.percentile(Hm[:, 2], 99)
    chin_zone = smooth(1 - np.abs(V0[:, 1] - (chin_y + 0.008)) / 0.025) * smooth((V0[:, 2] - (zf - 0.07)) / 0.03) * head
    across = smooth(1 - np.abs(V0[:, 0]) / 0.04)
    V[:, 2] += P["chin_fwd"] * chin_zone * across
    corner = chin_zone * smooth((np.abs(V0[:, 0]) - 0.006) / 0.02) * across
    V[:, 0] += np.sign(V0[:, 0]) * P["chin_wide"] * corner
    V[:, 1] -= P["chin_down"] * corner
    # 3. skull: fitted to an explicit shape (as male_shape.py): temples kept, crown crown_ratio x
    # eye-to-chin above the eyes, the back pulled in by back_s, the occiput included, face and ears
    # left alone. Local squash / flatten tweaks give flat or gabled tops; a target shape does not.
    half_t = np.abs(Hm[np.abs(Hm[:, 1] - brow_y) < 0.01][:, 0]).max()
    c = np.array([0.0, brow_y - 0.01, ear_z + 0.008])
    ry = P["crown_ratio"] * ec + eye_y - c[1]
    fore = Hm[(np.abs(Hm[:, 0]) < 0.01) & (np.abs(Hm[:, 1] - (brow_y + 0.02)) < 0.008)]
    rf = max(fore[:, 2].max() - c[2], 0.03)
    rb = (c[2] - Hm[Hm[:, 1] > c[1]][:, 2].min()) * P["back_s"]
    d = V - c
    u = d / np.maximum(np.linalg.norm(d, axis=1)[:, None], 1e-9)
    rz = np.where(u[:, 2] > 0, rf, rb)
    r_t = 1.0 / np.sqrt((u[:, 0] / half_t) ** 2 + (u[:, 1] / ry) ** 2 + (u[:, 2] / rz) ** 2)
    target = c + u * r_t[:, None]
    above = smooth((V0[:, 1] - (brow_y - 0.005)) / 0.025)
    at_back = smooth((c[2] - 0.01 - V0[:, 2]) / 0.02) * smooth((V0[:, 1] - (ear_y - 0.04)) / 0.03)
    sw = np.maximum(above, at_back) * head
    sw *= 1 - smooth((V0[:, 2] - (c[2] + rf * 0.75)) / 0.015) * smooth((brow_y + 0.03 - V0[:, 1]) / 0.02)
    for e in ("ear_L", "ear_R"):
        sw *= 1 - smooth(1 - np.linalg.norm(V0 - L[e], axis=1) / 0.04)
    V = V + (target - V) * sw[:, None]
    # 4. nose: longer and more prominent, about its root between the eyes
    mid = Hm[(np.abs(Hm[:, 0]) < 0.006) & (Hm[:, 1] < eye_y - 0.01) & (Hm[:, 1] > chin_y + 0.02)]
    tip = mid[np.argmax(mid[:, 2])]
    root = np.array([0.0, eye_y - 0.004, tip[2] - 0.02])
    nw = smooth(1 - np.linalg.norm((V0 - tip) * [1.6, 1.0, 1.0], axis=1) / 0.035) * head
    V = V + ((root + (V0 - root) * P["nose"]) - V0) * nw[:, None]
    # gentle relax where things moved
    moved = np.linalg.norm(V - V0, axis=1) > 1e-5
    A = adjacency(len(V), mfaces)
    deg = np.maximum(np.asarray(A.sum(axis=1)).ravel(), 1.0)
    for _ in range(2):
        V[moved] += 0.25 * ((A @ V) / deg[:, None] - V)[moved]
    # 5. iris: zoom the eye discs' texture toward their centres (from the female file's UVs)
    lines = ml
    if P["iris_zoom"] != 1.0:
        lines = zoom_iris(ml, V, L, P["iris_zoom"])
    write_obj(out, lines, mvi, V)
    try:
        shutil.copy(male_p[:-4] + ".mtl", out[:-4] + ".mtl")
    except FileNotFoundError:
        pass
    print("female head x%.3f on the male neck; eye y %.3f chin y %.3f; jaw / chin / skull / nose deltas %s" % (s, eye_y, chin_y, P))


def zoom_iris(lines, V, L, zoom):
    """Scale the UVs used by the eye discs' faces toward each disc's centre UV."""
    vts = [i for i, l in enumerate(lines) if l.startswith("vt ")]
    UV = np.array([[float(x) for x in lines[i].split()[1:3]] for i in vts])
    eye_c = [(L["eye_L"]), (L["eye_R"])]
    disc_uv = {}
    for l in lines:
        if not l.startswith("f "):
            continue
        for tok in l.split()[1:]:
            parts = tok.split("/")
            if len(parts) > 1 and parts[1]:
                v, t = int(parts[0]) - 1, int(parts[1]) - 1
                for k, c in enumerate(eye_c):
                    if np.linalg.norm(V[v] - c) < 0.012:
                        disc_uv.setdefault(k, set()).add(t)
    out = list(lines)
    for k, ts in disc_uv.items():
        ts = sorted(ts)
        # the iris centre in the texture: the UV of the corner nearest the eye centre; only UVs on the
        # eye's own island (within 0.07 of it) are zoomed, never lid or skin coordinates
        best = min(ts, key=lambda t: 0)
        near_v = {}
        for l in lines:
            if l.startswith("f "):
                for tok in l.split()[1:]:
                    p2 = tok.split("/")
                    if len(p2) > 1 and p2[1] and int(p2[1]) - 1 in ts:
                        near_v[int(p2[1]) - 1] = int(p2[0]) - 1
        best = min(near_v, key=lambda t: np.linalg.norm(V[near_v[t]] - eye_c[k]))
        cuv = UV[best]
        ts = [t for t in ts if np.linalg.norm(UV[t] - cuv) < 0.07]
        for t in ts:
            u, v = cuv + (UV[t] - cuv) * zoom
            out[vts[t]] = "vt %.6f %.6f" % (u, v)
    return out


if __name__ == "__main__":
    main()
