#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Re-proportion a base-body OBJ to target body proportions, keeping its topology (vertex count and
order) and its anatomy.

A procedural skeleton is placed in the source body from detected joints (x, y from a front render;
depth from the mesh around each joint). Every vertex is bound to its nearest bone and that bone's
skeletal neighbours only (so a hand hanging by the thigh never follows the leg), with weights that
fall off smoothly with distance. Each bone then maps source -> target: positions along the bone
follow the bone's new length and direction, offsets across it are rotated with the bone and scaled
(the head uniformly to its target size, the trunk's width per height between the hip and shoulder
factors, everything else by the overall stature ratio).

    python reproportion.py src.obj joints.json <male|female> target.json out.obj

joints.json: {"<kind>": {joint: [x, y], ...}} (from pose_render.py); target.json: the cast medians
(fractions of stature, measured crown -> sole) plus "height_m". Positions are metres, +Y up, facing
+Z, the body's left is +X.
"""
from __future__ import annotations

import json
import sys
from typing import Dict, List, Tuple

import numpy as np

MAX_WIDTH_CHANGE = 0.10      # clamp trunk width factors (clothed sheets over-measure hips)

# Build settings: the first body sliders. girth scales a limb's cross-section about its bone
# (muscle mass), shoulder / hip override the measured trunk width factors (None = use the data).
BUILDS = {
    # a fighter: the cast's warriors carry real arm and leg muscle and a strong neck
    "male": {"girth": {"uarm": 1.16, "farm": 1.04, "wrist": 1.04, "thigh": 1.16, "shin": 1.12, "neck": 1.12, "clav": 1.08},
             "shoulder": 1.06, "hip": None},
    # slimmer hips than the stock body; the bust / hip sliders take it either way per hero
    "female": {"girth": {"farm": 0.94, "wrist": 1.06}, "shoulder": None, "hip": 0.95},
}
DIFFUSE_STEPS = 40          # surface smoothing passes of the bone weights (~ a few edge rings per joint)


def read_obj(path: str):
    lines = open(path).read().splitlines()
    vi = [i for i, l in enumerate(lines) if l.startswith("v ")]
    V = np.array([[float(x) for x in lines[i].split()[1:4]] for i in vi])
    faces = [[int(t.split("/")[0]) - 1 for t in l.split()[1:]] for l in lines if l.startswith("f ")]
    return lines, vi, V, faces


def adjacency(n: int, faces) -> "scipy.sparse.csr_matrix":
    from scipy.sparse import coo_matrix
    r, c = [], []
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1]):
            r += [a, b]
            c += [b, a]
    A = coo_matrix((np.ones(len(r)), (r, c)), shape=(n, n)).tocsr()
    A.data[:] = 1.0
    return A


def write_obj(path, lines, vi, V):
    out = list(lines)
    for k, i in enumerate(vi):
        out[i] = "v %.6f %.6f %.6f" % tuple(V[k])
    open(path, "w").write("\n".join(out) + "\n")


def seg_dist(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    t = np.clip(((p - a) @ ab) / (ab @ ab), 0.0, 1.0)
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1)


def rot_between(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    u, v = u / np.linalg.norm(u), v / np.linalg.norm(v)
    c = float(u @ v)
    ax = np.cross(u, v)
    s = np.linalg.norm(ax)
    if s < 1e-9:
        return np.eye(3)
    ax /= s
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    return np.eye(3) + s * K + (1 - c) * K @ K


def depth_at(V: np.ndarray, x: float, y: float, r: float = 0.03) -> float:
    m = np.hypot(V[:, 0] - x, V[:, 1] - y) < r
    return float(V[m, 2].mean()) if m.any() else float(V[:, 2].mean())


def source_joints(J: Dict, V: np.ndarray) -> Dict[str, np.ndarray]:
    """Symmetric 3D joints. Arms come from the body's right side (mirrored), which never crops."""
    xc = (J["l_sh"][0] + J["r_sh"][0]) * 0.5
    def sym(l, r, use_right=False):
        lx, ly = J[l][0] - xc, J[l][1]
        rx, ry = J[r][0] - xc, J[r][1]
        x = abs(rx) if use_right else (abs(lx) + abs(rx)) * 0.5
        y = ry if use_right else (ly + ry) * 0.5
        return x, y
    out = {}
    for name, l, r, right in [("sh", "l_sh", "r_sh", False), ("el", "l_el", "r_el", True), ("wr", "l_wr", "r_wr", True),
                              ("hip", "l_hip", "r_hip", False), ("kn", "l_kn", "r_kn", False), ("an", "l_an", "r_an", False),
                              ("toe", "l_toe", "r_toe", False)]:
        x, y = sym(l, r, right)
        out[name] = (x, y)
    top = J["chin"][1] + 2.0 * (J["eye_y"] - J["chin"][1])     # skull top: eyes mid-head
    j3 = {}
    for name, (x, y) in out.items():
        j3["L_" + name] = np.array([x, y, depth_at(V, x, y)])
        j3["R_" + name] = np.array([-x, y, depth_at(V, -x, y)])
    j3["sh_mid"] = np.array([0.0, out["sh"][1], depth_at(V, 0.0, out["sh"][1], 0.05)])
    j3["hip_mid"] = np.array([0.0, out["hip"][1], depth_at(V, 0.0, out["hip"][1], 0.05)])
    j3["chin"] = np.array([0.0, J["chin"][1], depth_at(V, 0.0, J["chin"][1], 0.04)])
    j3["top"] = np.array([0.0, top, j3["chin"][2]])
    for s in "LR":
        j3[s + "_hand"] = j3[s + "_wr"] + (j3[s + "_wr"] - j3[s + "_el"]) * 0.75
    return j3, xc


def target_joints(src: Dict[str, np.ndarray], T: Dict, H_s: float, build: Dict) -> Dict[str, np.ndarray]:
    H_t = T["height_m"]
    g = H_t / H_s
    an_y = src["L_an"][1] * g                       # the base body's own feet, scaled
    top = H_t
    span = top - an_y
    yf = lambda frac: top - frac / T["ankle_y"] * span    # cast fractions fitted between crown and ankle
    head = H_t / T["heads"]
    s_sh_w = abs(src["L_sh"][0]) * 2
    s_hip_w = abs(src["L_hip"][0]) * 2
    clamp = lambda f: float(np.clip(f, 1 - MAX_WIDTH_CHANGE, 1 + MAX_WIDTH_CHANGE))
    f_sh = clamp(T["shoulder_w"] * H_t / s_sh_w) if build.get("shoulder") is None else build["shoulder"]
    f_hip = clamp(T["hip_w"] * H_t / s_hip_w) if build.get("hip") is None else build["hip"]
    # a narrower hip slims the pelvis's flesh, never the legs' spacing (closer legs fold the inner
    # thighs into each other at the crotch)
    f_legs = max(f_hip, 1.0)
    t = {}
    t["top"] = np.array([0.0, top, src["top"][2] * g])
    t["chin"] = np.array([0.0, top - head, src["chin"][2] * g])
    t["sh_mid"] = np.array([0.0, yf(T["shoulder_y"]), src["sh_mid"][2] * g])
    t["hip_mid"] = np.array([0.0, yf(T["hip_y"]), src["hip_mid"][2] * g])
    for s, sg in (("L", 1), ("R", -1)):
        t[s + "_sh"] = np.array([sg * s_sh_w * 0.5 * f_sh, t["sh_mid"][1], src[s + "_sh"][2] * g])
        t[s + "_hip"] = np.array([sg * s_hip_w * 0.5 * f_legs, t["hip_mid"][1], src[s + "_hip"][2] * g])
        t[s + "_kn"] = np.array([src[s + "_kn"][0] * g * f_legs, yf(T["knee_y"]), src[s + "_kn"][2] * g])
        t[s + "_an"] = np.array([src[s + "_an"][0] * g * f_legs, an_y, src[s + "_an"][2] * g])
        t[s + "_toe"] = t[s + "_an"] + (src[s + "_toe"] - src[s + "_an"]) * g
        ua = src[s + "_el"] - src[s + "_sh"]
        fa = src[s + "_wr"] - src[s + "_el"]
        t[s + "_el"] = t[s + "_sh"] + ua / np.linalg.norm(ua) * T["upper_arm"] * H_t
        t[s + "_wr"] = t[s + "_el"] + fa / np.linalg.norm(fa) * T["forearm"] * H_t
        t[s + "_hand"] = t[s + "_wr"] + (src[s + "_hand"] - src[s + "_wr"]) * g
    return t, g, f_sh, f_hip


BONES: List[Tuple[str, str, str]] = [("spine", "hip_mid", "sh_mid"), ("neck", "sh_mid", "chin"), ("head", "chin", "top")]
for s in "LR":
    BONES += [(s + "clav", "sh_mid", s + "_sh"), (s + "uarm", s + "_sh", s + "_el"), (s + "farm", s + "_el", s + "_wr"),
              (s + "hand", s + "_wr", s + "_hand"), (s + "pelv", "hip_mid", s + "_hip"), (s + "thigh", s + "_hip", s + "_kn"),
              (s + "shin", s + "_kn", s + "_an"), (s + "foot", s + "_an", s + "_toe")]
NBR = {"spine": ["neck", "Lclav", "Rclav", "Lpelv", "Rpelv"], "neck": ["spine", "head", "Lclav", "Rclav"], "head": ["neck"]}
for s in "LR":
    NBR.update({s + "clav": ["spine", "neck", s + "uarm"], s + "uarm": [s + "clav", s + "farm"], s + "farm": [s + "uarm", s + "hand"],
                s + "hand": [s + "farm"], s + "pelv": ["spine", "Lpelv", "Rpelv", s + "thigh"], s + "thigh": [s + "pelv", s + "shin"],
                s + "shin": [s + "thigh", s + "foot"], s + "foot": [s + "shin"]})


def deform(V: np.ndarray, faces, src, tgt, g: float, f_sh: float, f_hip: float, girth: Dict[str, float]) -> np.ndarray:
    names = [b[0] for b in BONES]
    D = np.stack([seg_dist(V, src[a], src[b]) for _, a, b in BONES], axis=1)
    near = np.argmin(D, axis=1)
    out = np.zeros_like(V)
    head_s = np.linalg.norm(src["top"] - src["chin"])
    head_f = np.linalg.norm(tgt["top"] - tgt["chin"]) / head_s
    moved = {}
    for i, (name, a, b) in enumerate(BONES):
        sa, sb, ta, tb = src[a], src[b], tgt[a], tgt[b]
        ax = sb - sa
        t = ((V - sa) @ ax) / (ax @ ax)
        radial = (V - sa) - t[:, None] * ax
        R = rot_between(ax, tb - ta)
        if name == "head":
            rad = radial * head_f
        elif name == "neck":
            gn = g * girth.get("neck", 1.0)
            rad = radial * (gn + (head_f - gn) * np.clip(t, 0, 1)[:, None] * 0.5)
        elif name in ("spine", "Lpelv", "Rpelv", "Lclav", "Rclav"):
            along = t if name == "spine" else np.full_like(t, 1.0 if "clav" in name else 0.0)
            fx = f_hip + (f_sh - f_hip) * np.clip(along, 0, 1)        # per vertex
            rad = radial * g * (girth.get("clav", 1.0) if "clav" in name else 1.0)
            rad[:, 0] *= fx
        else:
            gr = girth.get(name[1:], 1.0)                        # "Luarm" -> "uarm"
            rad = radial * g * gr
            wg = girth.get("wrist", 1.0)
            if wg != 1.0 and name[1:] in ("farm", "hand"):
                # the wrist: blends in over the forearm's last 45% and out across the heel of the hand
                tc = np.clip(t, 0.0, 1.0)
                if name[1:] == "farm":
                    w = np.clip((tc - 0.55) / 0.45, 0, 1)
                    f = gr * (1 - w) + wg * w
                else:
                    w = np.clip(tc / 0.35, 0, 1)
                    f = wg * (1 - w) + gr * w
                rad = radial * g * f[:, None]
            if name[1:] == "thigh" and gr != 1.0:
                # thigh muscle grows out, forward and back, barely inward: the legs keep their gap
                inward = np.clip(-np.sign(sb[0]) * radial[:, 0] / np.maximum(np.linalg.norm(radial, axis=1), 1e-9), 0, 1)
                rad = radial * g * (gr - (gr - 1.0) * 0.8 * inward)[:, None]
        moved[name] = ta + t[:, None] * (tb - ta) + rad @ R.T
    # weights: one-hot nearest bone, diffused over the mesh surface (never through the air, so a
    # hand beside the thigh shares nothing with the leg) until the joints blend over a few cm
    W = np.zeros_like(D)
    W[np.arange(len(V)), near] = 1.0
    A = adjacency(len(V), faces)
    deg = np.maximum(np.asarray(A.sum(axis=1)).ravel(), 1.0)
    for _ in range(DIFFUSE_STEPS):
        W = 0.5 * W + 0.5 * (A @ W) / deg[:, None]
    W /= W.sum(axis=1, keepdims=True)         # isolated points (eyeballs) keep their one bone
    for k, name in enumerate(names):
        out += W[:, k:k + 1] * moved[name]
    return out


def girth_at(V, a, b, t, band=0.012):
    """Mean radius of the limb's cross-section at fraction t along a->b (vertices within a band)."""
    ax = b - a
    L = np.linalg.norm(ax)
    u = ax / L
    tt = (V - a) @ u / L
    m = np.abs(tt - t) * L < band
    rad = (V[m] - a) - np.outer((V[m] - a) @ u, u)
    r = np.linalg.norm(rad, axis=1)
    m2 = r < 0.09                                 # this limb only (not the torso or thigh beside it)
    return float(np.median(r[m2])) if m2.any() else float("nan")


def report_arm(kind, V, J, label):
    H = float(V[:, 1].max() - V[:, 1].min())
    sh, el, wr = J["R_sh"], J["R_el"], J["R_wr"]
    d = (wr - el) / np.linalg.norm(wr - el)
    near = np.linalg.norm(V - wr, axis=1) < 0.24     # the hand only (not the thigh or foot further along)
    tip = float(((V[near] - wr) @ d).max())        # wrist to fingertip along the forearm line
    ua, fa = np.linalg.norm(el - sh), np.linalg.norm(wr - el)
    g_ua = girth_at(V, sh, el, 0.5)
    g_fa = max(girth_at(V, el, wr, t) for t in (0.2, 0.3, 0.4))
    g_wr = girth_at(V, el, wr, 0.97)
    print("  %-6s %-5s upper %.3fH fore %.3fH hand %.3fH  shoulder->tip %.3fH | radius: mid-upper %.1f mm, forearm max %.1f mm, wrist %.1f mm (fore/upper %.2f, wrist/fore %.2f)" % (
        kind, label, ua / H, fa / H, tip / H, (ua + fa + tip) / H, g_ua * 1000, g_fa * 1000, g_wr * 1000, g_fa / g_ua, g_wr / g_fa))


def rigid_like(P: np.ndarray, Q: np.ndarray) -> np.ndarray:
    """Q's centre and overall size, P's shape: a separate rigid part (an eyeball) follows the
    deformation without being squashed by it."""
    cp, cq = P.mean(axis=0), Q.mean(axis=0)
    s = np.sqrt(((Q - cq) ** 2).sum() / max(((P - cp) ** 2).sum(), 1e-12))
    return cq + (P - cp) * s


def main() -> None:
    src_obj, joints_json, kind, target_json, out_obj = sys.argv[1:6]
    extras = [a.split(":") for a in sys.argv[6:]]          # rigid parts: in.obj:out.obj
    lines, vi, V, faces = read_obj(src_obj)
    J = json.load(open(joints_json))[kind]
    T = json.load(open(target_json))[kind]
    xc = (J["l_sh"][0] + J["r_sh"][0]) * 0.5
    V[:, 0] -= xc                                     # the bundle places bodies side by side
    J = {k: ([v[0] - xc, v[1]] if isinstance(v, list) else v) for k, v in J.items()}
    src, _ = source_joints(J, V)
    H_s = float(V[:, 1].max())
    build = BUILDS[kind]
    tgt, g, f_sh, f_hip = target_joints(src, T, H_s, build)
    ex = []
    for a, b in extras:
        el, evi, EV, _ = read_obj(a)
        EV[:, 0] -= xc
        ex.append((el, evi, EV, b))
    n = len(V)
    V_all = np.vstack([V] + [e[2] for e in ex]) if ex else V
    V2_all = deform(V_all, faces, src, tgt, g, f_sh, f_hip, build["girth"])
    lift = V2_all[:n, 1].min()
    V2_all[:, 1] -= lift
    V2 = V2_all[:n]
    write_obj(out_obj, lines, vi, V2)
    off = n
    for el, evi, EV, b in ex:
        Q = V2_all[off:off + len(EV)]
        off += len(EV)
        write_obj(b, el, evi, rigid_like(EV, Q))
    report_arm(kind, V, src, "stock")
    report_arm(kind, V2, tgt, "now")
    head = tgt["top"][1] - tgt["chin"][1]
    print("%s: %d verts  height %.3f -> %.3f m  heads %.2f -> %.2f  shoulder x%.3f hip x%.3f (clamped to +-%d%%)" % (
        kind, len(V), H_s, V2[:, 1].max(), H_s / np.linalg.norm(src["top"] - src["chin"]), V2[:, 1].max() / head,
        f_sh, f_hip, MAX_WIDTH_CHANGE * 100))


if __name__ == "__main__":
    main()
