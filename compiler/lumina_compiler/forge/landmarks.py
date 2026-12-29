# SPDX-License-Identifier: MPL-2.0
"""Stage 3a: humanoid joint positions fitted from an A-pose mesh's own silhouettes.

The mesh stands on y = 0 facing +Z (mesh_cleanup). Its orthographic front silhouette is drawn into
a grid; then, in fractions of the height H:

* the crotch is the top of the gap between the legs, read from a thin slab through the legs' own
  centre depth (filled solid), so a tabard, apron or coat-tail hanging in front of or behind the
  legs — a sheet some centimetres off that depth — does not close the gap;
* the armpits are the top of the band of rows where arm | torso | arm are apart — the band that holds
  the mid-torso, so notches between pauldrons and shoulders above it do not count;
* below the armpits, the silhouette falls apart into two arm blobs and the body: each arm's axis is
  the principal direction of its blob, the hand tip its far end, the shoulder joint sits on that
  axis just above the armpit, the wrist one hand-length up from the tip, the elbow between;
* the neck is the narrowest row between the shoulders and the head, the head joint just above it;
* knees and ankles lie on each leg's centre line.

Depth (z) of every joint is the centre of the mesh's cross-section around it, so joints sit inside
the body rather than on its front. Pure numpy/PIL/SciPy: the same mesh always gives the same joints.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

GRID = 512                           # silhouette rows over the full height


class LandmarkError(ValueError):
    pass


def silhouette(pos: np.ndarray, tris: np.ndarray, grid: int = GRID, h: float = 0.0,
               x_min: float = None) -> Tuple[np.ndarray, float, float]:
    """Front (x, y) silhouette: bool[rows, cols] with row 0 at the TOP; returns (mask, scale, x_min)
    where pixel (r, c) covers x = x_min + (c + 0.5) / scale, y = H - (r + 0.5) / scale."""
    h = h or float(pos[:, 1].max())
    scale = grid / h
    x_min = float(pos[:, 0].min()) - 2.0 / scale if x_min is None else x_min
    cols = int(np.ceil((pos[:, 0].max() - x_min) * scale)) + 3
    img = Image.new("1", (cols, grid + 2), 0)
    d = ImageDraw.Draw(img)
    px = (pos[:, 0] - x_min) * scale
    py = (h - pos[:, 1]) * scale
    for t in tris:
        d.polygon([(px[t[0]], py[t[0]]), (px[t[1]], py[t[1]]), (px[t[2]], py[t[2]])], fill=1, outline=1)
    return np.asarray(img, dtype=bool)[:grid], scale, x_min


def runs(row: np.ndarray) -> List[Tuple[int, int]]:
    d = np.diff(np.r_[0, row.astype(np.int8), 0])
    return list(zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]))


def _depth(pos: np.ndarray, x: float, y: float, radius: float, side_x: Tuple[float, float] = (-1e9, 1e9)) -> float:
    sel = (np.abs(pos[:, 1] - y) < radius) & (np.abs(pos[:, 0] - x) < radius * 1.5) & (pos[:, 0] >= side_x[0]) & (pos[:, 0] <= side_x[1])
    if sel.sum() < 4:
        sel = np.abs(pos[:, 1] - y) < radius
    zs = pos[sel, 2]
    return float((zs.min() + zs.max()) * 0.5) if len(zs) else 0.0


def fit(pos: np.ndarray, tris: np.ndarray) -> Dict[str, np.ndarray]:
    """Joint positions {vrm_bone: (3,)} plus "headTop", "leftHandTip", "rightHandTip", "eye"."""
    m, scale, x_min = silhouette(pos, tris)
    H = float(pos[:, 1].max())
    # leg slab: triangles crossing a +-5 cm slab at the legs' centre depth, drawn and filled solid.
    # Front and back cloth panels hang off that depth and drop out; the gap between the thighs is
    # open to the floor, so filling enclosed holes leaves it empty. The depth is read just above the
    # ankles, where even a long coat or tabard rarely reaches (at the knees it can outnumber the legs).
    ty = pos[tris][:, :, 1]
    ank = np.unique(tris[(ty.min(axis=1) < 0.12 * H) & (ty.max(axis=1) > 0.06 * H)])
    zc = float(np.median(pos[ank, 2])) if len(ank) else 0.0
    tz = pos[tris][:, :, 2]
    slab_tris = tris[(tz.min(axis=1) < zc + 0.05 * H / 1.65) & (tz.max(axis=1) > zc - 0.05 * H / 1.65)]
    mr, _s, _x = silhouette(pos, slab_tris, h=H, x_min=x_min)
    mr = mr[:, :m.shape[1]] if mr.shape[1] >= m.shape[1] else np.pad(mr, ((0, 0), (0, m.shape[1] - mr.shape[1])))
    mr = ndimage.binary_fill_holes(mr)
    rows = m.shape[0]
    to_x = lambda c: x_min + (c + 0.5) / scale
    to_y = lambda r: H - (r + 0.5) / scale
    to_r = lambda y: int(np.clip(round((H - y) * scale - 0.5), 0, rows - 1))
    nruns = np.array([len(runs(m[r])) for r in range(rows)])

    # crotch: scanning up from the knees, the last row that still shows the gap between the legs
    # (in the rear-half silhouette; the hands hang beside the thighs, so count runs in the leg span)
    leg_span = np.zeros(m.shape[1], dtype=bool)
    knee_row = m[to_r(0.25 * H)]
    rk = sorted(runs(knee_row), key=lambda ab: ab[1] - ab[0])[-2:]
    for a, b in rk:
        leg_span[a:b] = True
    if len(rk) == 2:
        leg_span[min(rk[0][0], rk[1][0]):max(rk[0][1], rk[1][1])] = True
    r = to_r(0.25 * H)
    while r > to_r(0.65 * H) and len(runs(mr[r] & leg_span)) >= 2:
        r -= 1
    if r <= to_r(0.65 * H):
        raise LandmarkError("no gap between the legs: the mesh is not in an A-pose")
    crotch_r = r + 1
    crotch_y = to_y(crotch_r)

    # armpits: the band of arm | body | arm rows holding the waist; its top row is the armpit
    waist_r = to_r(crotch_y + 0.12 * H)
    start = next((r for r in range(waist_r, to_r(0.85 * H), -1) if nruns[r] >= 3), None)
    if start is None:
        raise LandmarkError("arms are not separated from the torso")
    armpit_r = start
    while armpit_r - 1 > to_r(0.9 * H) and nruns[armpit_r - 1] >= 3:
        armpit_r -= 1
    armpit_y = to_y(armpit_r)

    # split the silhouette below the armpits into arms and body
    below = m.copy()
    below[:armpit_r] = False
    lab, n = ndimage.label(below)
    if n < 3:
        raise LandmarkError("could not separate both arms from the body below the armpits")
    sizes = ndimage.sum(below, lab, np.arange(1, n + 1))
    comps = []
    for i in np.argsort(-sizes)[:3] + 1:
        rr, cc = np.nonzero(lab == i)
        comps.append((float(to_x(cc.mean())), i, rr, cc))
    comps.sort()
    # body = middle component in x; arms = the outer two
    (lx, li, lrr, lcc), body, (rx, ri, rrr, rcc) = comps
    cx = float(np.median(to_x(np.nonzero(m[to_r(0.55 * H)])[0])))
    j: Dict[str, np.ndarray] = {}
    hand_len = 0.105 * H
    for side, rr, cc in (("right", lrr, lcc), ("left", rrr, rcc)):
        # +X is the character's left (it faces +Z), so the arm with the larger x is the left arm
        pts = np.stack([to_x(cc), to_y(rr)], axis=1)
        top = pts[rr == rr.min()].mean(axis=0)
        cen = pts.mean(axis=0)
        u, s_, vt = np.linalg.svd(pts - cen, full_matrices=False)
        d = vt[0] if np.dot(vt[0], cen - top) > 0 else -vt[0]
        proj = (pts - cen) @ d
        tip = cen + d * proj.max()
        # the ball of the shoulder sits ~6% of the height above the armpit, on the arm's own axis
        # (followed up and inward): placing it lower puts the joint out on the upper arm, which
        # shortens the arm and leaves two-handed grips out of reach overhead
        shoulder = np.array([0.0, armpit_y + 0.06 * H])
        t_sh = (shoulder[1] - cen[1]) / d[1] if abs(d[1]) > 1e-6 else 0.0
        shoulder = cen + d * t_sh
        wrist = tip - d * hand_len
        elbow = shoulder + (wrist - shoulder) * 0.5
        sgn = 1.0 if side == "left" else -1.0
        side_x = (0.0, 1e9) if sgn > 0 else (-1e9, 0.0)
        for name, p2 in (("UpperArm", shoulder), ("LowerArm", elbow), ("Hand", wrist), ("HandTip", tip)):
            j[side + name] = np.array([p2[0], p2[1], _depth(pos, p2[0], p2[1], 0.03 * H, side_x)])

    # neck / head: narrowest row between the shoulder line and the top of the head
    shoulder_top_r = to_r(max(j["leftUpperArm"][1], j["rightUpperArm"][1]) + 0.03 * H)
    head_top_r = int(np.nonzero(m.any(axis=1))[0].min())
    widths = np.array([(np.ptp(np.nonzero(m[r])[0]) if m[r].any() else 1e9) for r in range(rows)], dtype=np.float64)
    lo_r = head_top_r + int(0.08 * H * scale)
    seg = range(lo_r, max(lo_r + 1, shoulder_top_r))
    neck_r = min(seg, key=lambda r: (widths[r], r))
    head_y = to_y(neck_r)
    head_top_y = to_y(head_top_r)
    shoulder_y = (j["leftUpperArm"][1] + j["rightUpperArm"][1]) * 0.5
    neck_y = shoulder_y + 0.35 * (head_y - shoulder_y)
    hips_y = crotch_y + 0.045 * H
    chest_y = hips_y + 0.62 * (neck_y - hips_y)
    spine_y = hips_y + 0.28 * (neck_y - hips_y)
    for name, y in (("hips", hips_y), ("spine", spine_y), ("chest", chest_y), ("neck", neck_y), ("head", head_y)):
        j[name] = np.array([cx, y, _depth(pos, cx, y, 0.03 * H)])
    j["headTop"] = np.array([cx, head_top_y, j["head"][2]])

    # legs: centre of each leg's run on a row
    def leg_x(y: float, side: str) -> float:
        rr_ = to_r(y)
        rs = runs(mr[rr_] & leg_span) or runs(m[rr_])
        if len(rs) < 2:
            return cx + (0.08 if side == "left" else -0.08) * H * 0.5
        rs = sorted(rs, key=lambda ab: ab[0])
        a, b = rs[-1] if side == "left" else rs[0]
        return float(to_x((a + b - 1) * 0.5))
    ankle_y = 0.05 * H
    for side in ("left", "right"):
        sgn = 1.0 if side == "left" else -1.0
        side_x = (0.0, 1e9) if sgn > 0 else (-1e9, 0.0)
        hx = leg_x(crotch_y - 0.03 * H, side)
        ax = leg_x(ankle_y + 0.02 * H, side)
        up = np.array([hx, crotch_y - 0.005 * H])
        an = np.array([ax, ankle_y])
        kn = up + (an - up) * 0.5
        kn[0] = leg_x(kn[1], side)
        for name, p2 in (("UpperLeg", up), ("LowerLeg", kn), ("Foot", an)):
            j[side + name] = np.array([p2[0], p2[1], _depth(pos, p2[0], p2[1], 0.03 * H, side_x)])
        # feet: the ankle sits over the back half of the sole
        sole = pos[(pos[:, 1] < 0.03 * H) & (np.sign(pos[:, 0]) == sgn)]
        if len(sole):
            j[side + "Foot"][2] = float(np.percentile(sole[:, 2], 30))
            j[side + "Toes"] = np.array([j[side + "Foot"][0], 0.015 * H, float(np.percentile(sole[:, 2], 85))])
    # the eye line: ~45% of the way from the head joint to the crown, at the face's front
    eye_y = head_y + 0.42 * (head_top_y - head_y)
    front = pos[(np.abs(pos[:, 1] - eye_y) < 0.02 * H) & (np.abs(pos[:, 0] - cx) < 0.04 * H)]
    j["eye"] = np.array([cx, eye_y, float(front[:, 2].max()) if len(front) else j["head"][2] + 0.08])
    j["_crotch_y"] = np.array([crotch_y])
    j["_armpit_y"] = np.array([armpit_y])
    return j


def validate(j: Dict[str, np.ndarray], H: float) -> List[str]:
    """Anatomical sanity: returns a list of problems (empty when the skeleton is plausible)."""
    errs = []
    y = lambda n: float(j[n][1])
    order = ["leftFoot", "leftLowerLeg", "leftUpperLeg", "hips", "spine", "chest", "neck", "head", "headTop"]
    for a, b in zip(order, order[1:]):
        if not y(a) < y(b):
            errs.append("%s must be below %s" % (a, b))
    for side, sgn in (("left", 1), ("right", -1)):
        for n in ("UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot"):
            if sgn * j[side + n][0] <= 0:
                errs.append("%s%s is on the wrong side" % (side, n))
        upper = np.linalg.norm(j[side + "LowerArm"] - j[side + "UpperArm"])
        lower = np.linalg.norm(j[side + "Hand"] - j[side + "LowerArm"])
        if not (0.6 < upper / max(lower, 1e-6) < 1.6):
            errs.append("%s arm segments are unbalanced" % side)
        thigh = np.linalg.norm(j[side + "LowerLeg"] - j[side + "UpperLeg"])
        shin = np.linalg.norm(j[side + "Foot"] - j[side + "LowerLeg"])
        if not (0.6 < thigh / max(shin, 1e-6) < 1.6):
            errs.append("%s leg segments are unbalanced" % side)
    for a, b in (("leftUpperArm", "rightUpperArm"), ("leftUpperLeg", "rightUpperLeg"), ("leftHand", "rightHand")):
        if abs(j[a][0] + j[b][0]) > 0.05 * H or abs(j[a][1] - j[b][1]) > 0.05 * H:
            errs.append("%s / %s are not mirror images" % (a, b))
    if not 0.35 * H < y("hips") < 0.65 * H:
        errs.append("hips at %.2f of the height" % (y("hips") / H))
    return errs
