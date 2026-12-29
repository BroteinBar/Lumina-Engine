# SPDX-License-Identifier: MPL-2.0
"""Body plans: what a skeleton has, by role (pelvis, spine, neck/head, legs, arms, tails, wings).

A humanoid's plan comes from its VRM humanoid map. A generic rig's plan is inferred from its rest
pose and never from bone names (a quadruped's front legs are often called "arm"):

* supports are the chain ends that sit near the ground;
* the pelvis is where the support chains meet (their lowest common ancestor);
* limbs come in mirrored pairs (siblings with the same chain length and distance from their
  parent) of at least two bones; mirrored single bones (eyes, ears, eyelids) are features, and
  chains that are not paired are the body's centre line;
* the centre line ends at the head: the joint whose remaining children are all single bones
  (eyes, a jaw, sockets), or the last joint of the line;
* of the centre chains leaving the pelvis, the one carrying the most limbs (or reaching highest)
  is spine-then-neck-then-head, any other is a tail;
* the facing is the direction from the pelvis to the head, or the feet's toe direction for an
  upright body, or away from the tail.

Names are not trusted for limbs, but a bone named for a jaw (jaw, mandible, mouth) is taken as the
jaw: shape alone cannot tell a jaw from a muzzle socket. A hints dictionary (from a YAML next to
the rig) can name any role directly; hints win.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from .skeleton import Skeleton, aligned, arc, norm


@dataclass
class Limb:
    name: str                 # "leg_l", "arm_r", "leg_fl", "wing_l", "tail", ...
    role: str                 # "leg" | "arm" | "wing" | "tail" | "neck"
    side: int                 # +1 the body's left, -1 its right, 0 centre
    pre: List[int]            # joints rotated a little toward the goal but not solved (a clavicle)
    ik: List[int]             # joints the IK solves, root first
    effector: int             # the joint that reaches the target
    end: List[int]            # joints after the effector oriented as a unit (a hand, a foot)
    flex: np.ndarray          # rest direction the middle joint moves when the limb bends


@dataclass
class BodyPlan:
    kind: str
    pelvis: int
    spine: List[int]          # pelvis excluded, root to chest
    neck: List[int]           # chest excluded, root to head
    head: int
    jaw: Optional[int]
    limbs: Dict[str, Limb]
    tails: List[str]
    units: Dict[str, float]   # leg (pelvis height), reach (arm or neck length), body (pelvis to head)
    strikers: Dict[str, int] = field(default_factory=dict)
    archetype: str = "generic"      # biped | quadruped | winged | serpentine | floating | multi_limbed
    locomotion: str = "grounded"    # grounded | hover | flight | slither
    orbit_bones: List[int] = field(default_factory=list)  # secondary props orbiting the body (stars, pages, shards)

    def supports(self) -> List[str]:
        return [n for n, l in self.limbs.items() if l.role == "leg"]


HUMANOID_LIMBS = {
    "arm_l": ("arm", 1, ["leftShoulder"], ["leftUpperArm", "leftLowerArm"], "leftHand", ["leftHand"], (0, 0, 1)),
    "arm_r": ("arm", -1, ["rightShoulder"], ["rightUpperArm", "rightLowerArm"], "rightHand", ["rightHand"], (0, 0, 1)),
    "leg_l": ("leg", 1, [], ["leftUpperLeg", "leftLowerLeg"], "leftFoot", ["leftFoot"], (0, 0, -1)),
    "leg_r": ("leg", -1, [], ["rightUpperLeg", "rightLowerLeg"], "rightFoot", ["rightFoot"], (0, 0, -1)),
}


def humanoid_plan(sk: Skeleton) -> BodyPlan:
    ix = sk.index
    spine = [ix[b] for b in ("spine", "chest", "upperChest") if b in ix]
    neck = [ix[b] for b in ("neck", "head") if b in ix]
    limbs = {}
    for name, (role, side, pre, ik, eff, end, flex) in HUMANOID_LIMBS.items():
        if all(b in ix for b in ik + [eff]):
            limbs[name] = Limb(name, role, side, [ix[b] for b in pre if b in ix], [ix[b] for b in ik], ix[eff],
                               [ix[b] for b in end if b in ix], np.array(flex, dtype=np.float64))
    hips = ix["hips"]
    foot_y = min(sk.rest[ix["leftFoot"], 1], sk.rest[ix["rightFoot"], 1])
    leg = float(sk.rest[hips, 1] - foot_y)
    reach = float(np.linalg.norm(sk.rest[ix["rightLowerArm"]] - sk.rest[ix["rightUpperArm"]])
                  + np.linalg.norm(sk.rest[ix["rightHand"]] - sk.rest[ix["rightLowerArm"]]))
    plan = BodyPlan("humanoid", hips, spine, neck, ix["head"], ix.get("jaw"), limbs, [],
                    {"leg": leg, "reach": reach, "body": float(sk.rest[ix["head"], 1] - sk.rest[hips, 1])},
                    archetype="biped", locomotion="grounded")
    plan.strikers = {"hand_l": ix["leftHand"], "hand_r": ix["rightHand"], "foot_l": ix["leftFoot"],
                     "foot_r": ix["rightFoot"], "head": ix["head"]}
    return plan


# ----------------------------------------------------------------------------------- generic rigs

def _height(sk: Skeleton, i: int, memo: Dict[int, int]) -> int:
    if i not in memo:
        memo[i] = 1 + max([_height(sk, c, memo) for c in sk.children(i)] or [0])
    return memo[i]


def _leaves(sk: Skeleton, i: int) -> List[int]:
    cs = sk.children(i)
    return [i] if not cs else [l for c in cs for l in _leaves(sk, c)]


def _ancestors(sk: Skeleton, i: int) -> List[int]:
    out = []
    while i >= 0:
        out.append(i)
        i = sk.parent[i]
    return out


def _pairs(sk: Skeleton, i: int, memo: Dict[int, int]) -> Tuple[List[Tuple[int, int]], List[int]]:
    """Children of i split into mirrored pairs and unpaired (centre-line) children.
    Candidates are ordered by separation descending so a true left/right pair beats pairing a
    centre-line child (e.g. a neck) with one side of a mirrored pair."""
    cs = sk.children(i)
    cands = []
    for a in cs:
        for b in cs:
            if a < b and _height(sk, a, memo) == _height(sk, b, memo):
                da = np.linalg.norm(sk.rest[a] - sk.rest[i])
                db = np.linalg.norm(sk.rest[b] - sk.rest[i])
                sep = float(np.linalg.norm(sk.rest[a] - sk.rest[b]))
                if abs(da - db) <= 0.05 * max(da, db, 1e-9) and sep > 1e-6:
                    cands.append((sep, a, b))
    cands.sort(key=lambda t: (-t[0], t[1], t[2]))
    used, pairs = set(), []
    # a sculpted body is never quite the same left and right, and its tail may be as long as a leg: two plain limbs that both stand on the
    # ground on opposite sides of their parent are a pair, before anything is matched by length
    ys = sk.rest[:, 1]
    floor = float(ys.min() + 0.12 * (ys.max() - ys.min()))

    def stands(c):
        tip = _chain(sk, c)[-1]
        return _height(sk, c, memo) >= 3 and all(_height(sk, k, memo) == 1 for k in sk.children(tip)) and min(sk.rest[l, 1] for l in _leaves(sk, c)) < floor
    legs = [c for c in cs if stands(c)]
    opposite = []
    for a in legs:
        for b in legs:
            if a < b and abs(_height(sk, a, memo) - _height(sk, b, memo)) <= 1:
                da, db = (float(np.linalg.norm(sk.rest[c] - sk.rest[i])) for c in (a, b))
                sep = float(np.linalg.norm(sk.rest[a] - sk.rest[b]))
                if abs(da - db) <= 0.3 * max(da, db) and sep > 1.6 * max(da, db):
                    opposite.append((-sep, a, b))
    for _, a, b in sorted(opposite):
        if not {a, b} & used:
            pairs.append((a, b))
            used |= {a, b}
    for _, a, b in cands:
        if a not in used and b not in used:
            pairs.append((a, b))
            used |= {a, b}
    return pairs, [c for c in cs if c not in used]


def _chain(sk: Skeleton, i: int) -> List[int]:
    """Follow single children from i to a leaf or a branch (the branching joint is included)."""
    out = [i]
    while len(sk.children(out[-1])) == 1:
        out.append(sk.children(out[-1])[0])
    return out


def _centre_walk(sk: Skeleton, start: int, memo) -> Tuple[List[int], List[Tuple[int, int, int]]]:
    """Walk a centre chain: joints in order and the limb pairs attached along it (at, a, b)."""
    chain, attached = [start], []
    cur = start
    while True:
        pairs, rest = _pairs(sk, cur, memo)
        attached += [(cur, a, b) for a, b in pairs if _height(sk, a, memo) >= 3]   # limbs, not eyes or ears
        if not rest:
            return chain, attached
        if len(rest) == 1 and _height(sk, rest[0], memo) == 1 and any(k in sk.names[rest[0]].lower() for k in JAW_NAMES):
            return chain, attached          # a jaw leaf hangs off the head: stop at the head
        if len(rest) > 1 and all(_height(sk, c, memo) == 1 for c in rest):
            return chain, attached          # features hang off the head: the line ends here
        if len(rest) == 1 and _height(sk, rest[0], memo) == 1 and len(chain) > 2 and any(_height(sk, a, memo) == 1 for a, _ in pairs):
            return chain, attached          # ears or eyes sit here and one bone runs on: that is the snout, and this is the head
        nxt = max(rest, key=lambda c: _height(sk, c, memo))
        chain.append(nxt)
        cur = nxt


def generic_plan(sk_raw: Skeleton, hints: Optional[Dict] = None) -> Tuple[BodyPlan, Skeleton]:
    """Infer the plan of a generic rig and return it with the skeleton rotated into the body frame."""
    hints = hints or {}
    sk = sk_raw
    memo: Dict[int, int] = {}
    ys = sk.rest[:, 1]
    span = float(ys.max() - ys.min()) or 1.0
    leaves = [i for i in range(len(sk.names)) if not sk.children(i)]
    ground = [l for l in leaves if sk.rest[l, 1] < ys.min() + 0.12 * span]
    if "pelvis" in hints:
        pelvis = sk[hints["pelvis"]]
    elif ground:
        common = set(_ancestors(sk, ground[0]))
        for g in ground[1:]:
            common &= set(_ancestors(sk, g))
        pelvis = max(common, key=lambda i: len(_ancestors(sk, i)))
    else:
        roots = [i for i in range(len(sk.names)) if sk.parent[i] < 0]
        pelvis = roots[0] if roots else 0
    # A single-chain rig (serpentine / floating) whose lowest tip is in `ground` may pick the tip
    # itself as LCA; walk back to the root of the body in that case.
    if not sk.children(pelvis) and len(sk.names) > 1:
        roots = [i for i in range(len(sk.names)) if sk.parent[i] < 0]
        pelvis = roots[0] if roots else 0
        if len(sk.children(pelvis)) == 1 and len(sk.names) > 2:
            pelvis = sk.children(pelvis)[0]
    pairs, centre = _pairs(sk, pelvis, memo)
    pairs = [(a, b) for a, b in pairs if _height(sk, a, memo) >= 3]
    walks = [(_centre_walk(sk, c, memo), c) for c in centre]
    if "head" in hints and walks:
        front = next((w for w in walks if sk[hints["head"]] in w[0][0]), walks[0])
        (fchain, fattached), _ = front
    elif walks:
        front = max(walks, key=lambda w: (len(w[0][1]), sk.rest[w[0][0][-1], 1]))
        (fchain, fattached), _ = front
    else:
        front = None
        fchain, fattached = [pelvis], []
    head = sk[hints["head"]] if "head" in hints else fchain[-1]
    chest = fattached[-1][0] if fattached else fchain[0]
    spine = fchain[: fchain.index(chest) + 1] if chest in fchain else []
    neck = fchain[fchain.index(chest) + 1: fchain.index(head) + 1] if (head in fchain and chest in fchain) else ([head] if head != pelvis else [])
    orbit_spec = hints.get("orbit_bones") or []
    orbit_names = set(orbit_spec.keys()) if isinstance(orbit_spec, dict) else set(orbit_spec)
    orbit_set = {sk[n] for n in orbit_names if n in sk.index}
    tails = [w for w in walks if w is not front and w[1] not in orbit_set]
    # facing
    to_head = sk.rest[head] - sk.rest[pelvis]
    horiz = np.array([to_head[0], 0.0, to_head[2]])
    if np.linalg.norm(horiz) > 0.3 * abs(to_head[1]):
        fwd = norm(horiz)
    elif tails:
        t = sk.rest[tails[0][0][0][-1]] - sk.rest[pelvis]
        th = np.array([t[0], 0.0, t[2]])
        fwd = norm(-th) if np.linalg.norm(th) > 1e-6 else np.array([0.0, 0.0, 1.0])
    else:
        fwd = np.array([0.0, 0.0, 1.0])
    R = arc(fwd, np.array([0.0, 0.0, 1.0]))
    sk = aligned(sk_raw, R, sk_raw.rest[pelvis].copy())
    limbs: Dict[str, Limb] = {}
    # some rigs join the hind legs to the root of the tail and not to the pelvis
    all_pairs = [(pelvis, a, b) for a, b in pairs] + [q for (_, attached), _ in tails for q in attached] + fattached
    fronts = {at for at, _, _ in fattached}
    body_span = max(float(np.linalg.norm(sk.rest[head] - sk.rest[pelvis])), span, 1e-3)
    for at, a, b in all_pairs:
        for j in (a, b):
            ch = _chain(sk, j)
            is_leg = any(l in ground for k_ in (a, b) for l in _leaves(sk, k_))      # one paw may be drawn a little lifted: if one of a pair stands, both are legs
            if is_leg:
                role = "leg"
            else:
                tip = sk.rest[ch[-1]] - sk.rest[j]
                lat = abs(float(tip[0]))
                vert = abs(float(tip[1]))
                clen = float(np.linalg.norm(tip))
                role = "wing" if (at in fronts and lat > vert * 1.15 and clen >= 0.45 * body_span) else "arm"
            side = 1 if sk.rest[j, 0] > sk.rest[at, 0] else -1
            where = "" if (at == pelvis and not fronts) or role == "wing" else ("f" if at in fronts else "b")
            base_name = "%s_%s%s" % (role, where, "l" if side > 0 else "r")
            name = base_name
            idx = 2
            while name in limbs:
                name = "%s_%s%d%s" % (role, where, idx, "l" if side > 0 else "r")
                idx += 1
            # Some four-joint arms start at the clavicle and end at the wrist.
            pre = []
            effective_role = (hints.get("roles") or {}).get(name, role)
            if effective_role == "arm" and hints.get("arm_clavicles") is True:
                if len(ch) < 4:
                    raise ValueError("arm_clavicles requires shoulder, upper arm, forearm and wrist")
                pre, ch = ch[:1], ch[1:]
            ik, eff, end = _ik_split(ch)
            limbs[name] = Limb(name, role, side, pre, ik, eff, end, _flex(sk, ik, eff, role))
    tail_names = []
    for k, ((tchain, attached), _) in enumerate(tails):
        carries = max([tchain.index(at) for at, _, _ in attached if at in tchain] or [-1])
        ch = [j for j in tchain[carries + 1:] if j != pelvis]     # a joint that carries legs is not the tail's to swing
        if not ch:
            continue
        name = "tail" if k == 0 else "tail%d" % (k + 1)
        ik, eff, end = _ik_split(ch)
        limbs[name] = Limb(name, "tail", 0, [], ik, eff, end, _flex(sk, ik, eff, "tail"))
        tail_names.append(name)
    for name, role in (hints.get("roles") or {}).items():
        if name in limbs:
            limbs[name].role = role
    legs = [l for l in limbs.values() if l.role == "leg"]
    wings = [l for l in limbs.values() if l.role == "wing"]
    body_len = float(np.linalg.norm(sk.rest[head] - sk.rest[pelvis]))
    foot_y = min(sk.rest[l.effector, 1] for l in legs) if legs else float(ys.min())
    raw_leg = float(sk.rest[pelvis, 1] - foot_y)
    leg_len = raw_leg if (legs and raw_leg > 1e-4) else max(body_len * 0.5, span * 0.5, 0.5)
    neck_len = float(np.linalg.norm(sk.rest[head] - sk.rest[chest])) if head != chest else max(body_len * 0.3, 0.25)
    if "archetype" in hints:
        archetype = str(hints["archetype"])
    elif len(wings) >= 2:
        archetype = "winged"
    elif len(legs) >= 6:
        archetype = "multi_limbed"
    elif len(legs) == 4:
        archetype = "quadruped"
    elif len(legs) == 2:
        archetype = "biped"
    elif len(spine) + len(neck) + len(tail_names) >= 3 and body_len > 0.25 * span:
        archetype = "serpentine"
    else:
        archetype = "floating"
    if "locomotion" in hints:
        locomotion = str(hints["locomotion"])
    elif archetype == "winged":
        locomotion = "flight" if not legs else "grounded"
    elif archetype == "serpentine":
        locomotion = "slither"
    elif archetype == "floating":
        locomotion = "hover"
    else:
        locomotion = "grounded"
    orbit_bones = [sk[n] for n in (list(orbit_spec.keys()) if isinstance(orbit_spec, dict) else list(orbit_spec)) if n in sk.index]
    plan = BodyPlan("generic", pelvis, [j for j in spine if j != pelvis], neck, head,
                    sk[hints["jaw"]] if "jaw" in hints else _find_jaw(sk, head), limbs, tail_names,
                    {"leg": leg_len, "reach": max(neck_len, 1e-6), "body": max(body_len, span, 1e-6)},
                    archetype=archetype, locomotion=locomotion, orbit_bones=orbit_bones)
    plan.strikers = {"head": head}
    for n, l in limbs.items():
        plan.strikers[n] = l.effector
    return plan, sk


JAW_NAMES = ("jaw", "mandible", "mouth")


def _find_jaw(sk: Skeleton, head: int) -> Optional[int]:
    """A child of the head named for a jaw; failing that, one that runs well forward and not
    upward (ears and horns rise, eyes sit short)."""
    for c in sk.children(head):
        if any(k in sk.names[c].lower() for k in JAW_NAMES):
            return c
    best, score = None, 0.0
    hl = max((np.linalg.norm(sk.rest[c] - sk.rest[head]) for c in sk.children(head)), default=0.0)
    for c in sk.children(head):
        d = sk.rest[c] - sk.rest[head]
        if np.linalg.norm(d) < 0.3 * hl:
            continue
        tip = sk.rest[_chain(sk, c)[-1]] - sk.rest[head]
        if tip[2] > 0.3 * np.linalg.norm(tip) and tip[1] <= 0.15 * np.linalg.norm(tip) and tip[2] > score:
            best, score = c, tip[2]
    return best


def _ik_split(ch: List[int]) -> Tuple[List[int], int, List[int]]:
    """IK joints, effector and end joints of a limb chain: the effector is the last joint; with
    three or more bones the last bone is kept in its rest direction (a paw, a hoof) and the two
    before it are solved."""
    if len(ch) <= 2:
        return ch[:-1] or ch, ch[-1], []
    if len(ch) == 3:
        return ch[:2], ch[2], []
    return ch[:2], ch[2], ch[2:-1]


def _flex(sk: Skeleton, ik: List[int], eff: int, role: str) -> np.ndarray:
    """The direction the lower bone swings as the limb bends (a forearm swings forward, a shin
    back): from the rest bend if the rest pose has one, else the role's default. The middle joint
    itself moves the other way, which is where the solver's pole points."""
    if len(ik) >= 2:
        a, m, e = sk.rest[ik[0]], sk.rest[ik[1]], sk.rest[eff]
        line = e - a
        off = (m - a) - norm(line) * np.dot(m - a, norm(line))
        if np.linalg.norm(off) > 0.02 * np.linalg.norm(line):
            return norm(-off)
    return np.array([0.0, 0.0, -1.0]) if role == "leg" else np.array([0.0, 0.0, 1.0])
