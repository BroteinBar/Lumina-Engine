# SPDX-License-Identifier: MPL-2.0
"""Stage 3b: skinning weights and the T-pose rebind for a fitted humanoid skeleton.

Weights: every vertex starts with inverse-distance weights to the bone segments it may belong to
(limb bones only on their own side of the body), then the weights are diffused over the surface —
the mesh's edge graph, welded by position so UV seams cannot tear — which blends joints smoothly
and keeps an arm's influence from jumping across a gap to the torso. At most `max_influences` bones
per vertex survive, renormalised.

Rest pose: Lumina's motion clips are authored against a T-pose rest (arms along +-X), so the A-pose
mesh is re-posed by linear blend skinning — upper/lower arm and hand turned to horizontal — and
that becomes the bind pose. Below the armpits, skin on the body's own silhouette (waist, belt,
hips) gets no arm weight, so lifting the arms does not drag it up. All bones then have
identity rest rotations, which is the normalised VRM 1.0 humanoid.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np
from scipy import ndimage, sparse

# (bone, parent, tail joint) — tail is the joint the bone points at (its segment end)
SKELETON: List[Tuple[str, str, str]] = [
    ("hips", "", "spine"), ("spine", "hips", "chest"), ("chest", "spine", "neck"), ("neck", "chest", "head"),
    ("head", "neck", "headTop"),
]
for _s in ("left", "right"):
    SKELETON += [
        (_s + "UpperArm", "chest", _s + "LowerArm"), (_s + "LowerArm", _s + "UpperArm", _s + "Hand"),
        (_s + "Hand", _s + "LowerArm", _s + "HandTip"),
        (_s + "UpperLeg", "hips", _s + "LowerLeg"), (_s + "LowerLeg", _s + "UpperLeg", _s + "Foot"),
        (_s + "Foot", _s + "LowerLeg", _s + "Toes"),
    ]
BONES = [b for b, _p, _t in SKELETON]
PARENT = {b: p for b, p, _t in SKELETON}
TAIL = {b: t for b, _p, t in SKELETON}


def weld(pos: np.ndarray, decimals: int = 6) -> Tuple[np.ndarray, np.ndarray]:
    """(unique positions, index of each vertex into them)."""
    uniq, inv = np.unique(np.round(pos, decimals), axis=0, return_inverse=True)
    return uniq, inv.reshape(-1)


def adjacency(tris: np.ndarray, n: int) -> sparse.csr_matrix:
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = np.concatenate([e, e[:, ::-1]])
    a = sparse.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)).tocsr()
    a.data[:] = 1.0
    deg = np.asarray(a.sum(axis=1)).reshape(-1)
    return sparse.diags(1.0 / np.maximum(deg, 1.0)) @ a


def seg_dist(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    t = np.clip(((p - a) @ ab) / max(float(ab @ ab), 1e-12), 0.0, 1.0)
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1)


def allowed(bone: str, x: np.ndarray, cx: float) -> np.ndarray:
    if bone.startswith("left"):
        return x > cx
    if bone.startswith("right"):
        return x < cx
    return np.ones(len(x), dtype=bool)


def body_below_armpits(wpos: np.ndarray, wtris: np.ndarray, joints: Dict[str, np.ndarray]) -> np.ndarray:
    """True for vertices that, below the armpits, project onto the body's silhouette blob rather
    than an arm's: such skin (waist, belt, hips) must not follow the arms."""
    from .landmarks import silhouette
    H = float(wpos[:, 1].max())
    m, sc, xm = silhouette(wpos, wtris)
    armpit_y = float(joints["_armpit_y"][0])
    armpit_r = int(round((H - armpit_y) * sc - 0.5))
    below = m.copy()
    below[:max(armpit_r, 0)] = False
    lab, _n = ndimage.label(below)
    r_body = int(round((H - (float(joints["_crotch_y"][0]) + 0.1 * H)) * sc - 0.5))
    c_body = int(round((float(joints["hips"][0]) - xm) * sc - 0.5))
    body = lab[np.clip(r_body, 0, m.shape[0] - 1), np.clip(c_body, 0, m.shape[1] - 1)]
    r = np.clip(np.round((H - wpos[:, 1]) * sc - 0.5).astype(int), 0, m.shape[0] - 1)
    c = np.clip(np.round((wpos[:, 0] - xm) * sc - 0.5).astype(int), 0, m.shape[1] - 1)
    return (lab[r, c] == body) & (body > 0) & (wpos[:, 1] < armpit_y)


def solve_weights(pos: np.ndarray, tris: np.ndarray, joints: Dict[str, np.ndarray], max_influences: int = 4,
                  iterations: int = 30, power: float = 4.0) -> Tuple[np.ndarray, np.ndarray]:
    """(JOINTS (V,k) indices into BONES, WEIGHTS (V,k) float) for the A-pose mesh."""
    wpos, inv = weld(pos)
    wtris = inv[tris]
    cx = float(joints["hips"][0])
    H = float(pos[:, 1].max())
    W = np.zeros((len(wpos), len(BONES)))
    for k, b in enumerate(BONES):
        d = seg_dist(wpos, joints[b], joints[TAIL[b]]) + 0.01 * H
        W[:, k] = np.where(allowed(b, wpos[:, 0], cx), d ** -power, 0.0)
    # limbs must not claim the far side of the torso: an arm bone only reaches vertices beyond the
    # armpit line or above the shoulder, a leg bone only below the crotch
    armpit_y = float(joints["_armpit_y"][0])
    crotch_y = float(joints["_crotch_y"][0])
    for k, b in enumerate(BONES):
        if "UpperLeg" in b:
            W[:, k] *= np.clip((crotch_y + 0.06 * H - wpos[:, 1]) / (0.06 * H), 0.0, 1.0)
        if "LowerLeg" in b or "Foot" in b:
            W[:, k] *= wpos[:, 1] < crotch_y
        if "UpperArm" in b:
            inner = np.abs(joints[b][0] - cx) * 0.55
            W[:, k] *= np.clip((np.abs(wpos[:, 0] - cx) - inner) / (0.04 * H), 0.0, 1.0)
        if "LowerArm" in b or "Hand" in b:
            W[:, k] *= wpos[:, 1] < armpit_y + 0.02 * H
    body = body_below_armpits(wpos, wtris, joints)
    for k, b in enumerate(BONES):
        if "Arm" in b or "Hand" in b:
            W[:, k] *= ~body
    W /= np.maximum(W.sum(axis=1, keepdims=True), 1e-30)
    A = adjacency(wtris, len(wpos))
    side_ok = np.stack([allowed(b, wpos[:, 0], cx) for b in BONES], axis=1)
    side_ok[body] &= np.array([not ("Arm" in b or "Hand" in b) for b in BONES])
    for _ in range(iterations):
        W = 0.5 * W + 0.5 * (A @ W)
    # diffusion across the torso would let a left limb bone pull right-side skin: re-impose the sides
    W = np.where(side_ok, W, 0.0)
    W /= np.maximum(W.sum(axis=1, keepdims=True), 1e-30)
    # keep the strongest influences, renormalise
    k = max_influences
    idx = np.argsort(-W, axis=1, kind="stable")[:, :k]
    w = np.take_along_axis(W, idx, axis=1)
    w = np.where(w < 1e-3, 0.0, w)
    w /= np.maximum(w.sum(axis=1, keepdims=True), 1e-12)
    return idx[inv].astype(np.int64), w[inv]


def pin_head(sel: np.ndarray, pos: np.ndarray, joints: Dict[str, np.ndarray],
             jidx: np.ndarray, wts: np.ndarray, blend: float = 0.035) -> Dict[str, Any]:
    """Ride the grafted canonical head on the head bone (Forge v2).

    The canonical head's vertices are appended after the solver has run; left to inverse-distance
    weights they pick up chest / neck influence, so head motion shears the face against the hair
    and the expression morphs move a half-skinned skull. `sel` vertices get full head weight above
    the neck line and a short linear blend into the neck below it: expressions and head motion
    move the face as one piece, and the T-pose rebind (which only turns limb bones) never
    touches it, so the morph deltas stay valid in rest space."""
    sel = np.asarray(sel, dtype=np.int64)
    if not len(sel):
        return {"pinned_vertices": 0, "head_neck_blend_m": blend}
    neck_y = float(joints["neck"][1])
    head_i, neck_i = BONES.index("head"), BONES.index("neck")
    t = np.clip((pos[sel, 1] - neck_y) / max(blend, 1e-6), 0.0, 1.0)   # 0 at the neck line, 1 above
    wts[sel] = 0.0
    wts[sel, 0] = t
    wts[sel, 1] = 1.0 - t
    jidx[sel, 0] = head_i
    jidx[sel, 1] = neck_i
    jidx[sel, 2:] = head_i
    return {"pinned_vertices": int(len(sel)), "head_neck_blend_m": blend}


def _rot_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(a @ b)
    if c < -0.999999:
        axis = np.cross(a, [1.0, 0.0, 0.0])
        axis = axis if np.linalg.norm(axis) > 1e-6 else np.cross(a, [0.0, 1.0, 0.0])
        axis /= np.linalg.norm(axis)
        return 2.0 * np.outer(axis, axis) - np.eye(3)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1.0 + c)


def tpose_targets() -> Dict[str, np.ndarray]:
    """Arms to horizontal. Legs stay as fitted: an A-pose stance is only a few degrees wide, and
    straightening each leg about its own hip tears the skin along the crotch and any cloth panel
    spanning both legs; the runtime's leg IK grounds the feet anyway."""
    t = {}
    for s, sx in (("left", 1.0), ("right", -1.0)):
        for b in ("UpperArm", "LowerArm", "Hand"):
            t[s + b] = np.array([sx, 0.0, 0.0])
    return t


def repose(pos: np.ndarray, joints: Dict[str, np.ndarray], jidx: np.ndarray, wts: np.ndarray,
           targets: Dict[str, np.ndarray]) -> Tuple[np.ndarray, Dict[str, np.ndarray], Dict[str, np.ndarray]]:
    """Linear-blend re-pose: bones named in `targets` turn (about their head joint) so they point
    along the target direction. Returns (new positions, new joints, world rotation per bone)."""
    rot: Dict[str, np.ndarray] = {}
    new: Dict[str, np.ndarray] = {}
    for b in BONES:                                   # BONES is parent-before-child
        p = PARENT[b]
        Rp = rot[p] if p else np.eye(3)
        new[b] = joints[b].copy() if not p else new[p] + rot[p] @ (joints[b] - joints[p])
        R = Rp
        if b in targets:
            d = Rp @ (joints[TAIL[b]] - joints[b])
            R = _rot_between(d, targets[b]) @ Rp
        rot[b] = R
        tail = TAIL[b]
        if tail not in PARENT:                        # leaf joints (headTop, HandTip, Toes) follow their bone
            new[tail] = new[b] + R @ (joints[tail] - joints[b])
    out = np.zeros_like(pos)
    for k in range(jidx.shape[1]):
        bidx = jidx[:, k]
        for bi in np.unique(bidx):
            sel = bidx == bi
            b = BONES[bi]
            out[sel] += wts[sel, k, None] * ((pos[sel] - joints[b]) @ rot[b].T + new[b])
    for extra in joints:
        if extra not in new:
            new[extra] = joints[extra].copy()
    return out, new, rot


def deform_quality(pos_a: np.ndarray, pos_b: np.ndarray, tris: np.ndarray) -> Dict[str, float]:
    """Edge-length change between two poses of the same mesh: torn or collapsed skin shows up as
    edges that stretch or shrink a lot."""
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    la = np.linalg.norm(pos_a[e[:, 0]] - pos_a[e[:, 1]], axis=1)
    lb = np.linalg.norm(pos_b[e[:, 0]] - pos_b[e[:, 1]], axis=1)
    ratio = lb / np.maximum(la, 1e-9)
    return {"edge_stretch_p99": float(np.percentile(ratio, 99)), "edge_stretch_max": float(ratio.max()),
            "edge_shrink_p1": float(np.percentile(ratio, 1)), "edges_over_3x": int((ratio > 3.0).sum())}
