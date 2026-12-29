#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Measure reference motion dumps (fbx_dump.gd output) into per-kind distributions ("priors").

    measure.py --dumps <dir> --out priors.json [--clips-out clips.json]

Reference clips are measured, never shipped: the output holds only numbers (durations, angles,
distances in body units). Each clip is classified by keywords in its file name into a kind
(`heavy_slash`, `slash`, `thrust`, `kick`, `cast`, `area_cast`, ...); per kind the output gives the
10th / 50th / 90th percentile of every metric.

Metrics (all distances in leg lengths, the hip height at frame 0):
- strike timing from the striker's speed (the hand or foot that moves fastest, relative to the hips):
  `anticipation_s` (motion onset to strike start), `strike_s` (above 35% of peak speed),
  `recovery_s` (strike end to clip end), `peak_speed` (leg lengths per second);
- `hip_yaw_deg`, `coil_deg` (chest twist against the hips: its range) and `coil_lead_s` (how long
  before the striker's peak the chest's twist speed peaks — the kinetic chain's delay);
- `lunge` (hip travel over the clip), `crouch` (deepest hip drop), `stance` (foot spread at frame 0);
- `arc_deg` (angle the striker sweeps around the shoulder during the strike), `reach` (striker
  distance from the shoulder at peak speed, in arm lengths) and `plane_tilt_deg` (the strike plane's
  normal against vertical: 0 = a horizontal sweep, 90 = a vertical chop).
"""
import argparse
import glob
import json
import os
import re

import numpy as np

KINDS = [  # first match wins
    ("jump_attack", r"jump attack"), ("spin_attack", r"spin attack"), ("slide_attack", r"slide attack"),
    ("kick", r"\bkick\b"), ("heavy_slash", r"great sword slash"), ("heavy_attack", r"great sword (casting|attack)"),
    ("slash", r"slash|attack|combo"), ("thrust", r"stab"), ("area_cast", r"area attack"),
    ("cast", r"cast|magic attack"), ("bow_release", r"recoil|overdraw|draw arrow"), ("shoot", r"firing"),
    ("block", r"block"), ("hit_react", r"impact"), ("death", r"death|dying"), ("power_up", r"power up"),
    ("idle", r"idle"),
]


def kind_of(name):
    n = name.lower()
    for k, rx in KINDS:
        if re.search(rx, n):
            return k
    return None


def load(path):
    d = json.load(open(path))
    names = d["names"]
    f = np.array(d["frames"], dtype=np.float64)          # (F, J, 12): pos + basis columns
    return d, names, f[:, :, :3], float(d["fps"])


def yaw(v):
    return np.degrees(np.arctan2(v[..., 2], v[..., 0]))


def unwrap_deg(a):
    return np.degrees(np.unwrap(np.radians(a)))


def measure(path):
    d, names, P, fps = load(path)
    ix = {n: i for i, n in enumerate(names)}
    need = ["Hips", "LeftUpLeg", "RightUpLeg", "LeftArm", "RightArm", "LeftHand", "RightHand", "LeftFoot", "RightFoot"]
    if any(n not in ix for n in need) or len(P) < 8:
        return None
    J = lambda n: P[:, ix[n]]
    hips = J("Hips")
    leg = float(hips[0, 1] - min(J("LeftFoot")[0, 1], J("RightFoot")[0, 1]))
    arm = float(np.linalg.norm(J("RightArm")[0] - J("RightForeArm")[0]) + np.linalg.norm(J("RightForeArm")[0] - J("RightHand")[0])) if "RightForeArm" in ix else 0.6 * leg
    if leg <= 1e-6:
        return None
    dt = 1.0 / fps
    # striker: the end (hand or foot) that moves fastest relative to the hips
    best = None
    for s in ("RightHand", "LeftHand", "RightFoot", "LeftFoot"):
        rel = (J(s) - hips) / leg
        sp = np.r_[0.0, np.linalg.norm(np.diff(rel, axis=0), axis=1) / dt]
        sp = np.convolve(sp, np.ones(3) / 3, mode="same")
        if best is None or sp.max() > best[1].max():
            best = (s, sp, rel)
    striker, sp, rel = best
    p = int(np.argmax(sp))
    thr = 0.35 * sp[p]
    s0 = p
    while s0 > 0 and sp[s0 - 1] > thr:
        s0 -= 1
    s1 = p
    while s1 < len(sp) - 1 and sp[s1 + 1] > thr:
        s1 += 1
    onset = 0
    while onset < s0 and sp[onset] < 0.12 * sp[p]:
        onset += 1
    hip_axis = J("LeftUpLeg") - J("RightUpLeg")
    sh_axis = J("LeftArm") - J("RightArm")
    hy = unwrap_deg(yaw(hip_axis))
    cy = unwrap_deg(yaw(sh_axis))
    coil = cy - hy
    coil_v = np.abs(np.r_[0.0, np.diff(coil)]) / dt
    cp = int(np.argmax(coil_v[: max(p, 1) + 1]))
    lunge = float(np.linalg.norm((hips[-1] - hips[0])[[0, 2]]) / leg)
    lunge_max = float(np.max(np.linalg.norm((hips - hips[0])[:, [0, 2]], axis=1)) / leg)
    crouch = float((hips[0, 1] - hips[:, 1].min()) / leg)
    stance = float(np.linalg.norm((J("LeftFoot")[0] - J("RightFoot")[0])[[0, 2]]) / leg)
    out = {"clip": os.path.basename(path)[:-5], "kind": kind_of(os.path.basename(path)), "striker": striker,
           "frames": int(len(P)), "anticipation_s": (s0 - onset) * dt, "strike_s": (s1 - s0 + 1) * dt,
           "recovery_s": (len(P) - 1 - s1) * dt, "peak_speed": float(sp[p]),
           "hip_yaw_deg": float(hy.max() - hy.min()), "coil_deg": float(coil.max() - coil.min()),
           "coil_lead_s": (p - cp) * dt, "lunge": lunge, "lunge_max": lunge_max, "crouch": crouch, "stance": stance}
    if striker.endswith("Hand"):
        sh = J(striker.replace("Hand", "Arm"))
        seg = (J(striker) - sh)[s0:s1 + 1]
        if len(seg) >= 3:
            u = seg / np.maximum(np.linalg.norm(seg, axis=1, keepdims=True), 1e-9)
            out["arc_deg"] = float(np.degrees(np.sum(np.arccos(np.clip(np.einsum("ij,ij->i", u[:-1], u[1:]), -1, 1)))))
            c = seg - seg.mean(axis=0)
            n = np.linalg.svd(c)[2][-1]
            out["plane_tilt_deg"] = float(np.degrees(np.arccos(min(1.0, abs(n[1])))))
        out["reach"] = float(np.linalg.norm(J(striker)[p] - sh[p]) / max(arm, 1e-6))
    return out


def pct(vals):
    v = np.array(vals, dtype=np.float64)
    return {"p10": round(float(np.percentile(v, 10)), 3), "p50": round(float(np.percentile(v, 50)), 3),
            "p90": round(float(np.percentile(v, 90)), 3), "n": int(len(v))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dumps", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--clips-out")
    a = ap.parse_args()
    seen = set()
    clips = []
    for path in sorted(glob.glob(os.path.join(a.dumps, "*.json"))):
        name = os.path.basename(path)
        if name in seen:
            continue
        seen.add(name)
        m = measure(path)
        if m is not None and m["kind"]:
            clips.append(m)
    kinds = {}
    for m in clips:
        kinds.setdefault(m["kind"], []).append(m)
    priors = {}
    for k, ms in sorted(kinds.items()):
        keys = [key for key in ms[0] if isinstance(ms[0][key], float)]
        keys += [key for key in ("arc_deg", "plane_tilt_deg", "reach") if key not in keys and any(key in m for m in ms)]
        priors[k] = {key: pct([m[key] for m in ms if key in m]) for key in keys if any(key in m for m in ms)}
        priors[k]["strikers"] = sorted({m["striker"] for m in ms})
    json.dump({"note": "Distributions measured from reference motion; no motion data is included.",
               "units": "seconds, degrees, leg lengths (hip height); reach in arm lengths", "kinds": priors},
              open(a.out, "w"), indent=1)
    if a.clips_out:
        json.dump(clips, open(a.clips_out, "w"), indent=1)
    print("%d clips measured over %d kinds -> %s" % (len(clips), len(priors), a.out))


if __name__ == "__main__":
    main()
