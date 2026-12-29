# SPDX-License-Identifier: MPL-2.0
"""Full-body pose from goals: pelvis, spine, head aim and limb IK, on any body plan.

Goals are in the body frame (see skeleton.py). The solve order is the body's own: pelvis first,
the spine's twist / bend / side-bend spread down the chain, the neck and head aimed, then every limb
reaches its target from wherever its root ended up.

Limbs are solved as a hinge: both IK bones share one hinge axis, chosen so the middle joint points
along the limb's pole (elbow back and down, knee forward). Building each bone's frame from its
direction plus that hinge (rather than the smallest turn from its parent) keeps the bend in the
plane the skin expects, so elbows and knees crease instead of twisting.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from .body_plan import BodyPlan, Limb
from .skeleton import I3, Skeleton, arc, axis_angle, frame, mat_to_quat, norm, rot_x, rot_y, rot_z


@dataclass
class LimbGoal:
    target: Optional[np.ndarray] = None        # effector position; None = keep the limb's FK pose
    pole: Optional[np.ndarray] = None          # where the middle joint should point
    end_rot: Optional[np.ndarray] = None       # world rotation of the end joints (hand, foot)
    pre: float = 0.25                          # how much the pre joints (clavicle) turn toward the target
    local: Optional[Dict[int, np.ndarray]] = None   # FK pose: local rotations (unsolved limbs, tails)


@dataclass
class Goals:
    pelvis_pos: np.ndarray
    pelvis_rot: np.ndarray = field(default_factory=lambda: I3.copy())
    twist: float = 0.0          # degrees, spine yaw relative to the pelvis (+ = toward the body's left)
    bend: float = 0.0           # degrees, spine pitch (+ = forward)
    side: float = 0.0           # degrees, spine roll (+ = toward the body's left)
    look: Optional[np.ndarray] = None   # world point the head looks at
    look_weight: float = 1.0
    reach: Optional[np.ndarray] = None  # a point the neck carries the head toward (a bite)
    reach_weight: float = 0.0
    jaw: float = 0.0                    # degrees the jaw opens
    limbs: Dict[str, LimbGoal] = field(default_factory=dict)


SPINE_WEIGHTS = {1: [1.0], 2: [0.45, 0.55], 3: [0.3, 0.4, 0.3], 4: [0.2, 0.3, 0.3, 0.2]}


def solve(sk: Skeleton, plan: BodyPlan, g: Goals) -> np.ndarray:
    """World rotations (J, 3, 3) for the goals; positions via sk.fk(W, plan.pelvis, g.pelvis_pos)."""
    J = len(sk.names)
    W = np.tile(I3, (J, 1, 1))
    W[plan.pelvis] = g.pelvis_rot
    # spine: twist about the parent's up, bend about its left, side about its forward, spread
    weights = SPINE_WEIGHTS.get(len(plan.spine)) or [1.0 / len(plan.spine)] * len(plan.spine)
    prev = plan.pelvis
    for j, w in zip(plan.spine, weights):
        W[j] = W[prev] @ rot_y(g.twist * w) @ rot_x(g.bend * w) @ rot_z(-g.side * w)
        prev = j
    chest = prev
    for j in plan.neck:
        W[j] = W[sk.parent[j]] if sk.parent[j] >= 0 else W[chest]
    _inherit(sk, plan, W)
    if g.reach is not None and g.reach_weight > 0 and len(plan.neck) > 1:
        _reach_neck(sk, plan, W, g)
        _inherit(sk, plan, W)
    if g.look is not None and plan.neck:
        pos = sk.fk(W, plan.pelvis, g.pelvis_pos)
        _aim_neck(sk, plan, W, pos, g.look, g.look_weight)
    _inherit(sk, plan, W)
    for name, lg in g.limbs.items():
        limb = plan.limbs.get(name)
        if limb is None:
            continue
        if lg.local is not None:
            for j in _limb_joints(limb):
                p = sk.parent[j]
                W[j] = W[p] @ lg.local.get(j, I3)
            continue
        if lg.target is None:
            continue
        pos = sk.fk(W, plan.pelvis, g.pelvis_pos)
        _solve_limb(sk, limb, lg, W, pos)
    _inherit(sk, plan, W, solved={j for n in g.limbs for j in (_limb_joints(plan.limbs[n]) if n in plan.limbs else [])})
    if plan.jaw is not None and abs(g.jaw) > 1e-6:
        # the jaw opens about the head's left axis (+ = down), carrying anything below it
        W[plan.jaw] = W[plan.head] @ rot_x(g.jaw)
        stack = list(sk.children(plan.jaw))
        while stack:
            c = stack.pop()
            W[c] = W[sk.parent[c]].copy()
            stack.extend(sk.children(c))
    return W


def _reach_neck(sk: Skeleton, plan: BodyPlan, W: np.ndarray, g: Goals) -> None:
    """Turn each neck joint (not the head) a share of the way that brings the head toward g.reach."""
    joints = plan.neck[:-1]
    for k, j in enumerate(reversed(joints)):
        pos = sk.fk(W, plan.pelvis, g.pelvis_pos)
        cur = pos[plan.head] - pos[j]
        want = g.reach - pos[j]
        rot = _partial(arc(cur, want), g.reach_weight / (k + 1))
        below = [j]
        stack = list(sk.children(j))
        while stack:
            c = stack.pop()
            below.append(c)
            stack.extend(sk.children(c))
        for b in below:
            W[b] = rot @ W[b]


def _limb_joints(l: Limb) -> List[int]:
    out = []
    for j in l.pre + l.ik + [l.effector] + l.end:
        if j not in out:
            out.append(j)
    return out


def _inherit(sk: Skeleton, plan: BodyPlan, W: np.ndarray, solved=frozenset()) -> None:
    """Joints nobody posed carry their parent's rotation (their rest relation to it)."""
    posed = {plan.pelvis, *plan.spine, *plan.neck} | set(solved)
    for i in sk.order:
        p = sk.parent[i]
        if p >= 0 and i not in posed:
            W[i] = W[p].copy()


def _aim_neck(sk: Skeleton, plan: BodyPlan, W: np.ndarray, pos: np.ndarray, look: np.ndarray, weight: float) -> None:
    """Turn the neck chain so the head faces `look`, spread over the chain (more at the head)."""
    head = plan.head
    face = W[head] @ np.array([0.0, 0.0, 1.0])
    want = norm(look - pos[head])
    total = arc(face, want)
    n = len(plan.neck)
    for k, j in enumerate(plan.neck):
        share = weight * (k + 1) / (n * (n + 1) / 2.0)
        ang = np.arccos(np.clip((np.trace(total) - 1) / 2, -1, 1)) * share
        ax = np.array([total[2, 1] - total[1, 2], total[0, 2] - total[2, 0], total[1, 0] - total[0, 1]])
        if np.linalg.norm(ax) > 1e-9:
            rot = axis_angle(ax, ang)
            for jj in plan.neck[k:]:
                W[jj] = rot @ W[jj]


def _solve_limb(sk: Skeleton, limb: Limb, lg: LimbGoal, W: np.ndarray, pos: np.ndarray) -> None:
    t = np.asarray(lg.target, dtype=np.float64)
    for j in limb.pre:                     # clavicle: a share of the turn toward the target
        p = sk.parent[j]
        child = limb.ik[0]
        cur = W[p] @ (sk.rest[child] - sk.rest[j])
        want = t - pos[j]
        W[j] = _partial(arc(cur, want), lg.pre) @ W[p]
        pos = _fk_from(sk, W, pos, j)
    if len(limb.ik) == 1:
        a = limb.ik[0]
        p = sk.parent[a]
        cur = W[p] @ (sk.rest[limb.effector] - sk.rest[a])
        W[a] = arc(cur, t - pos[a]) @ W[p]
    else:
        a, m = limb.ik[0], limb.ik[1]
        e = limb.effector
        l1 = np.linalg.norm(sk.rest[m] - sk.rest[a])
        l2 = np.linalg.norm(sk.rest[e] - sk.rest[m])
        base = pos[a]
        d = t - base
        dist = float(np.clip(np.linalg.norm(d), abs(l1 - l2) + 1e-4, (l1 + l2) * 0.9995))
        dn = norm(d)
        cos_a = np.clip((l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist), -1.0, 1.0)
        sin_a = np.sqrt(1.0 - cos_a * cos_a)
        pole = lg.pole if lg.pole is not None else -(W[sk.parent[a]] @ limb.flex)
        pp = pole - dn * np.dot(pole, dn)
        if np.linalg.norm(pp) < 1e-6:
            pp = np.cross(dn, (0.0, 1.0, 0.0)) if abs(dn[1]) < 0.9 else np.cross(dn, (1.0, 0.0, 0.0))
        pp = norm(pp)
        mid = base + dn * (l1 * cos_a) + pp * (l1 * sin_a)
        end = base + dn * dist
        u0 = norm(sk.rest[m] - sk.rest[a])
        v0 = norm(sk.rest[e] - sk.rest[m])
        # the hinge is read off the rest pose only where the limb is bent the way it bends: wide hips over close feet are a slope, not a
        # knee, and taken for one they turned the thighs of a heavy body 65 degrees outward
        h0, bent = np.cross(u0, limb.flex), np.cross(u0, v0)
        if abs(np.dot(u0, v0)) <= 0.999 and np.dot(norm(bent), norm(h0)) > 0.8:
            h0 = bent
        u, v = norm(mid - base), norm(end - mid)
        h = np.cross(u, v)
        if np.linalg.norm(h) < 1e-6:
            h = np.cross(u, -pp)           # straight: the hinge the pole implies
        F0u, Fu = frame(u0, norm(h0)), frame(u, norm(h))
        W[a] = Fu @ F0u.T
        F0v, Fv = frame(v0, norm(h0)), frame(v, norm(h))
        W[m] = Fv @ F0v.T
        for k in limb.ik[2:]:
            W[k] = W[m].copy()
    # end joints: the given world rotation, with half of its twist about the forearm taken by it
    if lg.end_rot is not None and limb.end:
        for j in limb.end:
            W[j] = lg.end_rot.copy()
        if limb.role == "arm" and len(limb.ik) >= 2:
            m = limb.ik[1]
            axis = W[m] @ norm(sk.rest[limb.effector] - sk.rest[m])
            tw = _twist_angle(lg.end_rot @ W[m].T, axis)     # the hand's turn from the forearm, in world
            W[m] = axis_angle(axis, 0.5 * tw) @ W[m]
    elif limb.end:
        for j in limb.end:
            W[j] = W[sk.parent[j]].copy()


def _twist_angle(r: np.ndarray, axis: np.ndarray) -> float:
    """Signed angle (radians) of the twist part of rotation r about a unit axis."""
    x, y, z, w = mat_to_quat(r)
    return float(2.0 * np.arctan2(np.dot((x, y, z), axis), w))


def _partial(r: np.ndarray, t: float) -> np.ndarray:
    ang = np.arccos(np.clip((np.trace(r) - 1) / 2, -1, 1))
    ax = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
    if ang < 1e-9 or np.linalg.norm(ax) < 1e-9:
        return I3.copy()
    return axis_angle(ax, ang * t)


def _fk_from(sk: Skeleton, W: np.ndarray, pos: np.ndarray, j: int) -> np.ndarray:
    """Recompute positions below joint j after its rotation changed."""
    out = pos.copy()
    stack = list(sk.children(j))
    while stack:
        c = stack.pop()
        p = sk.parent[c]
        out[c] = out[p] + W[p] @ (sk.rest[c] - sk.rest[p])
        stack.extend(sk.children(c))
    return out
