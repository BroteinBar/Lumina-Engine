# SPDX-License-Identifier: MPL-2.0
"""Numbers for reviewing generated moves without judging by eye.

- `positions(sk, plan, clip)`: joint positions per frame (forward kinematics of the clip).
- `foot_slide(...)`: how far each support travels while its contact flag says it is planted.
- `pose_distance(clip_a, clip_b)`: the mean rotation difference (degrees) between two clips of the
  same move at the same moments (end of the wind-up, contact, end of follow-through) — two
  fighters' versions of a move should stay above a floor, or "unique" means nothing.
- `reference_check(...)`: the body mechanics of a generated move against the reference
  measurements for its kind (scripts/motion_ref/measure.py). Reference motion is realistic and
  fully committed, so a light fighter sits below it by design; the check is a ceiling — a move
  that twists, drops or lunges well beyond anything measured is flagged as implausible.
"""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from .body_plan import BodyPlan
from .skeleton import I3, Skeleton


def _quat_mat(q) -> np.ndarray:
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def positions(sk: Skeleton, plan: BodyPlan, clip: Dict) -> np.ndarray:
    n = int(clip["frame_count"])
    out = np.zeros((n, len(sk.names), 3))
    for f in range(n):
        W = np.tile(I3, (len(sk.names), 1, 1))
        for j in sk.order:
            q = clip["bones"].get(sk.names[j])
            local = _quat_mat(q[f]) if q else I3
            p = sk.parent[j]
            W[j] = local if (p < 0 or j == plan.pelvis) else W[p] @ local
        out[f] = sk.fk(W, plan.pelvis, sk.rest[plan.pelvis] + np.asarray(clip["root"][f]))
    return out


def foot_slide(sk: Skeleton, plan: BodyPlan, clip: Dict) -> Dict[str, float]:
    """Largest drift (body units of leg length) of each support while flagged planted."""
    P = positions(sk, plan, clip)
    leg = plan.units["leg"]
    out = {}
    for name, l in plan.limbs.items():
        if l.role != "leg":
            continue
        flags = clip["contacts"]["left" if l.side > 0 else "right"]
        worst, anchor = 0.0, None
        for f, on in enumerate(flags):
            if on:
                if anchor is None:
                    anchor = P[f, l.effector]
                worst = max(worst, float(np.linalg.norm(P[f, l.effector] - anchor)))
            else:
                anchor = None
        out[name] = worst / leg
    return out


def _moments(clip: Dict) -> List[float]:
    m = clip.get("markers", {})
    keys = [m.get("hold", m.get("strike")), m.get("contact"), m.get("recover")]
    return [k for k in keys if k is not None]


def pose_distance(a: Dict, b: Dict) -> float:
    """Mean bone rotation difference in degrees at the clips' shared moments."""
    diffs = []
    bones = set(a["bones"]) | set(b["bones"])
    for ma, mb in zip(_moments(a), _moments(b)):
        fa = int(round(ma * (a["frame_count"] - 1)))
        fb = int(round(mb * (b["frame_count"] - 1)))
        for name in bones:
            qa = np.array(a["bones"][name][fa]) if name in a["bones"] else np.array([0, 0, 0, 1.0])
            qb = np.array(b["bones"][name][fb]) if name in b["bones"] else np.array([0, 0, 0, 1.0])
            diffs.append(np.degrees(2 * np.arccos(min(1.0, abs(float(np.dot(qa, qb)))))))
    return float(np.mean(diffs)) if diffs else 0.0


REFERENCE_METRICS = ("hip_yaw_deg", "coil_deg", "lunge_max", "crouch")


def body_metrics(sk: Skeleton, plan: BodyPlan, clip: Dict) -> Dict[str, float]:
    """The reference metrics of a humanoid clip, measured the way measure.py measures recordings."""
    P = positions(sk, plan, clip)
    ix = sk.index
    leg = plan.units["leg"]

    def yaw(v):
        return np.degrees(np.unwrap(np.arctan2(v[:, 2], v[:, 0])))
    hy = yaw(P[:, ix["leftUpperLeg"]] - P[:, ix["rightUpperLeg"]])
    cy = yaw(P[:, ix["leftUpperArm"]] - P[:, ix["rightUpperArm"]])
    hips = P[:, plan.pelvis]
    return {"hip_yaw_deg": float(hy.max() - hy.min()), "coil_deg": float((cy - hy).max() - (cy - hy).min()),
            "lunge_max": float(np.max(np.linalg.norm((hips - hips[0])[:, [0, 2]], axis=1)) / leg),
            "crouch": float((hips[0, 1] - hips[:, 1].min()) / leg)}


def reference_check(sk: Skeleton, plan: BodyPlan, clip: Dict, priors: Dict, kind: str, margin: float = 1.25) -> List[str]:
    """Warnings for metrics beyond `margin` x the reference's 90th percentile for `kind`."""
    ref = (priors.get("kinds") or {}).get(kind)
    if ref is None or plan.kind != "humanoid":
        return []
    got = body_metrics(sk, plan, clip)
    out = []
    for k in REFERENCE_METRICS:
        if k in ref and got[k] > margin * float(ref[k]["p90"]):
            out.append("%s %.2f is beyond the %s reference (p90 %.2f)" % (k, got[k], kind, ref[k]["p90"]))
    return out
