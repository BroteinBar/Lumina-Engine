# SPDX-License-Identifier: MPL-2.0
"""Humanoid motion clip compiler: BVH / glTF-GLB -> deterministic `.lumina_motion.json`.

Source rigs disagree about everything except where the joints are: rest poses (T, A or
"every joint's X runs along its bone"), joint orientations baked into the rotation channels, units,
facing. So retargeting here is position-based:

1. forward kinematics gives every joint's world position (and rotation) per frame — BVH rotation
   channels are composed directly, glTF/GLB skeletal animations (Mixamo / KayKit / VRM / generic
   humanoid rigs) are resampled to a uniform frame rate with slerped rotations;
2. the motion is turned about Y so the actor's initial facing is +Z (VRM / Lumina space) and scaled
   to metres;
3. each humanoid bone's *normalised* rotation (rest = identity, +Y up, facing +Z, +X the
   character's left) is rebuilt from what can be observed:
   * trunk (hips, spine, chest, neck): the bone's direction plus a left/right axis (thighs for the
     hips, shoulders for the chest), so twisting and leaning come through exactly;
   * limbs: the minimal-twist swing from the canonical T-pose direction to the observed bone
     direction, carried through the parent — the limb points exactly where the actor's did;
   * head and hands (no child joint to aim at): the source joint's rotation relative to its parent,
     as a change from the clip's first frame;
4. normalised local rotations, root motion (hip translation in the actor's initial frame) and
   foot-contact flags are written out.

Rigs without a neck / shoulder joint (e.g. KayKit's `upperarm.l` rigs) retarget cleanly: the
missing bones inherit their parent's frame.

The output is independent of any character: the runtime scales root motion by the target's hip
height and applies rotations through LuminaActor's normalised-pose mapping, so one clip drives any
VRM.

Licensing: every manifest carries a `license` string. `--commercial-only` rejects clips whose
license is non-commercial (CC-BY-NC & friends) or unknown, and accepts CC0 / CC-BY / MIT / BSD /
Apache / public-domain / CMU-style unrestricted licenses — see `license_is_commercial_safe`.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# canonical humanoid bone -> candidate source joint names (case-insensitive, first match wins).
# Covers BVH mocap (CMU and similar styles), Mixamo ("mixamorig:*"), VRM 1.0 biped
# ("J_Bip_*"), and KayKit's compact rig ("upperarm.l" / "hips" / "spine" / "chest" — no neck or
# shoulder joints; those inherit their parent's frame).
NAME_MAP: Dict[str, List[str]] = {
    "hips": ["Hips", "hip", "pelvis", "mixamorig:Hips", "j_bip_c_hips", "j_bip_c_root"],
    "spine": ["Spine", "abdomen", "LowerBack", "mixamorig:Spine", "j_bip_spine"],
    "chest": ["Chest", "Spine1", "chest", "mixamorig:Spine1", "j_bip_c_chest", "j_bip_t_posin"],
    "upperChest": ["UpperChest", "Spine2", "mixamorig:Spine2"],
    "neck": ["Neck", "mixamorig:Neck", "j_bip_neck"],
    "head": ["Head", "mixamorig:Head", "j_bip_head"],
    "leftShoulder": ["Shoulder_L", "LeftShoulder", "lCollar", "mixamorig:LeftShoulder", "j_bip_l_shoulder"],
    "leftUpperArm": ["UpperArm_L", "LeftArm", "lShldr", "LeftUpperArm", "mixamorig:LeftArm",
                     "upperarm.l", "j_bip_l_upperarm"],
    "leftLowerArm": ["LowerArm_L", "LeftForeArm", "lForeArm", "LeftLowerArm", "mixamorig:LeftForeArm",
                     "lowerarm.l", "j_bip_l_lowerarm"],
    "leftHand": ["Hand_L", "LeftHand", "lHand", "mixamorig:LeftHand", "hand.l", "j_bip_l_hand"],
    "rightShoulder": ["Shoulder_R", "RightShoulder", "rCollar", "mixamorig:RightShoulder", "j_bip_r_shoulder"],
    "rightUpperArm": ["UpperArm_R", "RightArm", "rShldr", "RightUpperArm", "mixamorig:RightArm",
                      "upperarm.r", "j_bip_r_upperarm"],
    "rightLowerArm": ["LowerArm_R", "RightForeArm", "rForeArm", "RightLowerArm", "mixamorig:RightForeArm",
                      "lowerarm.r", "j_bip_r_lowerarm"],
    "rightHand": ["Hand_R", "RightHand", "rHand", "mixamorig:RightHand", "hand.r", "j_bip_r_hand"],
    "leftUpperLeg": ["UpperLeg_L", "LeftUpLeg", "lThigh", "LeftUpperLeg", "mixamorig:LeftUpLeg",
                     "upperleg.l", "thigh.l", "j_bip_l_upperleg"],
    "leftLowerLeg": ["LowerLeg_L", "LeftLeg", "lShin", "LeftLowerLeg", "mixamorig:LeftLeg",
                     "lowerleg.l", "shin.l", "j_bip_l_lowerleg"],
    "leftFoot": ["Foot_L", "LeftFoot", "lFoot", "mixamorig:LeftFoot", "foot.l", "j_bip_l_foot"],
    "leftToes": ["Toes_L", "LeftToeBase", "LeftToe", "mixamorig:LeftToeBase", "toes.l", "j_bip_l_toes"],
    "rightUpperLeg": ["UpperLeg_R", "RightUpLeg", "rThigh", "RightUpperLeg", "mixamorig:RightUpLeg",
                      "upperleg.r", "thigh.r", "j_bip_r_upperleg"],
    "rightLowerLeg": ["LowerLeg_R", "RightLeg", "rShin", "RightLowerLeg", "mixamorig:RightLeg",
                      "lowerleg.r", "shin.r", "j_bip_r_lowerleg"],
    "rightFoot": ["Foot_R", "RightFoot", "rFoot", "mixamorig:RightFoot", "foot.r", "j_bip_r_foot"],
    "rightToes": ["Toes_R", "RightToeBase", "RightToe", "mixamorig:RightToeBase", "toes.r", "j_bip_r_toes"],
}

# normalised-humanoid parent of each bone (the chain the runtime composes)
PARENT = {
    "spine": "hips", "chest": "spine", "neck": "chest", "head": "neck",
    "leftShoulder": "chest", "leftUpperArm": "leftShoulder", "leftLowerArm": "leftUpperArm", "leftHand": "leftLowerArm",
    "rightShoulder": "chest", "rightUpperArm": "rightShoulder", "rightLowerArm": "rightUpperArm", "rightHand": "rightLowerArm",
    "leftUpperLeg": "hips", "leftLowerLeg": "leftUpperLeg", "leftFoot": "leftLowerLeg",
    "rightUpperLeg": "hips", "rightLowerLeg": "rightUpperLeg", "rightFoot": "rightLowerLeg",
}
# limb bones: (child whose position gives the bone direction, canonical T-pose direction)
LIMBS = {
    "leftShoulder": ("leftUpperArm", (1, 0, 0)), "leftUpperArm": ("leftLowerArm", (1, 0, 0)), "leftLowerArm": ("leftHand", (1, 0, 0)),
    "rightShoulder": ("rightUpperArm", (-1, 0, 0)), "rightUpperArm": ("rightLowerArm", (-1, 0, 0)), "rightLowerArm": ("rightHand", (-1, 0, 0)),
    "leftUpperLeg": ("leftLowerLeg", (0, -1, 0)), "leftLowerLeg": ("leftFoot", (0, -1, 0)), "leftFoot": ("leftToes", (0, -0.4, 0.92)),
    "rightUpperLeg": ("rightLowerLeg", (0, -1, 0)), "rightLowerLeg": ("rightFoot", (0, -1, 0)), "rightFoot": ("rightToes", (0, -0.4, 0.92)),
}
ORDER = ["hips", "spine", "chest", "neck", "head",
         "leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand",
         "rightShoulder", "rightUpperArm", "rightLowerArm", "rightHand",
         "leftUpperLeg", "leftLowerLeg", "leftFoot", "rightUpperLeg", "rightLowerLeg", "rightFoot"]


class MotionError(ValueError):
    pass


# --------------------------------------------------------------------------------------- BVH

def parse_bvh(path: str) -> Tuple[List[Dict[str, Any]], np.ndarray, float]:
    """(joints, frames (F, C), frame_time). Each joint: name, parent index, offset, channels, col."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    head, _, motion = text.partition("MOTION")
    tokens = head.split()
    joints: List[Dict[str, Any]] = []
    stack: List[int] = []
    col = 0
    i = 0
    pending_end = False
    while i < len(tokens):
        t = tokens[i]
        if t in ("ROOT", "JOINT"):
            joints.append({"name": tokens[i + 1], "parent": stack[-1] if stack else -1, "offset": None, "channels": [], "col": col})
            i += 2
        elif t == "End":
            pending_end = True
            i += 2
        elif t == "{":
            stack.append(-2 if pending_end else len(joints) - 1)
            pending_end = False
            i += 1
        elif t == "}":
            stack.pop()
            i += 1
        elif t == "OFFSET":
            if stack and stack[-1] >= 0 and joints[stack[-1]]["offset"] is None:
                joints[stack[-1]]["offset"] = np.array([float(x) for x in tokens[i + 1:i + 4]])
            i += 4
        elif t == "CHANNELS":
            n = int(tokens[i + 1])
            joints[stack[-1]]["channels"] = tokens[i + 2:i + 2 + n]
            joints[stack[-1]]["col"] = col
            col += n
            i += 2 + n
        else:
            i += 1
    # End Site braces push -2: fix parents that were recorded while inside an End Site (none should be)
    for j in joints:
        if j["parent"] == -2:
            raise MotionError("malformed BVH hierarchy")
    lines = [ln for ln in motion.strip().splitlines() if ln.strip()]
    n_frames = int(re.search(r"Frames:\s*(\d+)", lines[0]).group(1))
    frame_time = float(re.search(r"Frame Time:\s*([0-9.eE+-]+)", lines[1]).group(1))
    data = np.array([[float(x) for x in ln.split()] for ln in lines[2:2 + n_frames]], dtype=np.float64)
    if data.shape != (n_frames, col):
        raise MotionError("BVH motion block is %s, expected (%d, %d)" % (data.shape, n_frames, col))
    return joints, data, frame_time


def _axis_rot(axis: str, deg: np.ndarray) -> np.ndarray:
    r = np.radians(deg)
    c, s = np.cos(r), np.sin(r)
    m = np.zeros((len(deg), 3, 3))
    if axis == "X":
        m[:, 0, 0] = 1; m[:, 1, 1] = c; m[:, 1, 2] = -s; m[:, 2, 1] = s; m[:, 2, 2] = c
    elif axis == "Y":
        m[:, 1, 1] = 1; m[:, 0, 0] = c; m[:, 0, 2] = s; m[:, 2, 0] = -s; m[:, 2, 2] = c
    else:
        m[:, 2, 2] = 1; m[:, 0, 0] = c; m[:, 0, 1] = -s; m[:, 1, 0] = s; m[:, 1, 1] = c
    return m


def forward_kinematics(joints: List[Dict[str, Any]], data: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """World positions (F, J, 3) and rotations (F, J, 3, 3). Rotation channels compose in the
    order listed; position channels (when present) replace the joint's offset."""
    nf = len(data)
    pos = np.zeros((nf, len(joints), 3))
    rot = np.zeros((nf, len(joints), 3, 3))
    for ji, j in enumerate(joints):
        local_r = np.tile(np.eye(3), (nf, 1, 1))
        local_t = np.tile(j["offset"] if j["offset"] is not None else np.zeros(3), (nf, 1))
        for k, ch in enumerate(j["channels"]):
            v = data[:, j["col"] + k]
            if ch.endswith("rotation"):
                local_r = local_r @ _axis_rot(ch[0].upper(), v)
            elif ch.endswith("position"):
                local_t = local_t.copy()
                local_t[:, "XYZ".index(ch[0].upper())] = v
        p = j["parent"]
        if p < 0:
            rot[:, ji] = local_r
            pos[:, ji] = local_t
        else:
            rot[:, ji] = rot[:, p] @ local_r
            pos[:, ji] = pos[:, p] + np.einsum("fij,fj->fi", rot[:, p], local_t)
    return pos, rot


# ------------------------------------------------------------------------------- quaternions

def mat_to_quat(m: np.ndarray) -> np.ndarray:
    """(N,3,3) -> (N,4) xyzw, w >= 0."""
    out = np.zeros((len(m), 4))
    for i, r in enumerate(m):
        t = np.trace(r)
        if t > 0:
            s = np.sqrt(t + 1.0) * 2
            q = [(r[2, 1] - r[1, 2]) / s, (r[0, 2] - r[2, 0]) / s, (r[1, 0] - r[0, 1]) / s, 0.25 * s]
        elif r[0, 0] > r[1, 1] and r[0, 0] > r[2, 2]:
            s = np.sqrt(1.0 + r[0, 0] - r[1, 1] - r[2, 2]) * 2
            q = [0.25 * s, (r[0, 1] + r[1, 0]) / s, (r[0, 2] + r[2, 0]) / s, (r[2, 1] - r[1, 2]) / s]
        elif r[1, 1] > r[2, 2]:
            s = np.sqrt(1.0 + r[1, 1] - r[0, 0] - r[2, 2]) * 2
            q = [(r[0, 1] + r[1, 0]) / s, 0.25 * s, (r[1, 2] + r[2, 1]) / s, (r[0, 2] - r[2, 0]) / s]
        else:
            s = np.sqrt(1.0 + r[2, 2] - r[0, 0] - r[1, 1]) * 2
            q = [(r[0, 2] + r[2, 0]) / s, (r[1, 2] + r[2, 1]) / s, 0.25 * s, (r[1, 0] - r[0, 1]) / s]
        q = np.array(q)
        q /= np.linalg.norm(q)
        out[i] = q if q[3] >= 0 else -q
    # keep successive frames in the same hemisphere (smooth interpolation)
    for i in range(1, len(out)):
        if out[i] @ out[i - 1] < 0:
            out[i] = -out[i]
    return out


def _arc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Per-frame rotation matrices taking unit vectors a -> b by the shortest arc."""
    a = a / np.linalg.norm(a, axis=1, keepdims=True)
    b = b / np.linalg.norm(b, axis=1, keepdims=True)
    v = np.cross(a, b)
    c = np.einsum("ij,ij->i", a, b)
    out = np.zeros((len(a), 3, 3))
    for i in range(len(a)):
        if c[i] < -0.999999:
            axis = np.cross(a[i], [1, 0, 0])
            if np.linalg.norm(axis) < 1e-6:
                axis = np.cross(a[i], [0, 1, 0])
            axis /= np.linalg.norm(axis)
            out[i] = 2 * np.outer(axis, axis) - np.eye(3)
            continue
        vx = np.array([[0, -v[i, 2], v[i, 1]], [v[i, 2], 0, -v[i, 0]], [-v[i, 1], v[i, 0], 0]])
        out[i] = np.eye(3) + vx + vx @ vx / (1 + c[i])
    return out


def _frame(y: np.ndarray, x_hint: np.ndarray) -> np.ndarray:
    """Basis (columns X, Y, Z) with Y = y exactly and X as close to x_hint as possible."""
    y = y / np.linalg.norm(y, axis=1, keepdims=True)
    x = x_hint - y * np.einsum("ij,ij->i", x_hint, y)[:, None]
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
    z = np.cross(x, y)
    return np.stack([x, y, z], axis=2)


# --------------------------------------------------------------------------------- retarget

def resolve_names(joints: List[Dict[str, Any]], overrides: Optional[Dict[str, str]] = None) -> Dict[str, int]:
    lower = {j["name"].lower(): i for i, j in enumerate(joints)}
    out: Dict[str, int] = {}
    for bone, cands in NAME_MAP.items():
        for c in ([overrides[bone]] if overrides and bone in overrides else []) + cands:
            if c.lower() in lower:
                out[bone] = lower[c.lower()]
                break
    # neck / head are optional: rigs without a neck joint (KayKit's `upperarm.l` rigs) inherit the
    # chest frame, and a rig without a head simply keeps the neck's orientation.
    missing = [b for b in ("hips", "spine", "chest", "leftUpperArm", "leftLowerArm", "leftHand",
                           "rightUpperArm", "rightLowerArm", "rightHand", "leftUpperLeg", "leftLowerLeg", "leftFoot",
                           "rightUpperLeg", "rightLowerLeg", "rightFoot") if b not in out]
    if missing:
        raise MotionError("source skeleton lacks joints for: %s" % ", ".join(missing))
    return out


def retarget(joints: List[Dict[str, Any]], data: np.ndarray, frame_time: float, unit_scale: float = 0.01,
             frame_range: Optional[Tuple[int, int]] = None, name_overrides: Optional[Dict[str, str]] = None,
             mirror: bool = False, exact: bool = False, as_is: bool = False) -> Dict[str, Any]:
    if frame_range is not None:
        data = data[frame_range[0]:frame_range[1]]
    idx = resolve_names(joints, name_overrides)
    pos, rot = forward_kinematics(joints, data)
    return retarget_pos_rot(pos, rot, frame_time, unit_scale, mirror, idx, exact, as_is)


def _flat_soles(foot: np.ndarray, ankle: np.ndarray, toes: np.ndarray, sole: float = 0.07) -> np.ndarray:
    """A foot whose ankle is as low as standing puts it stands on its whole sole, whatever tilt the source gave it; as the
    heel lifts (a lunge's back foot, a step, a jump) the source's own tilt comes back. Only the heading is always kept."""
    floor = min(toes[:, 1].min(), ankle[:, 1].min() - sole + 0.02) - 0.02
    lift = np.clip((ankle[:, 1] - floor - sole - 0.015) / 0.055, 0.0, 1.0)
    lift = lift * lift * (3 - 2 * lift)
    out = foot.copy()
    for f in range(len(foot)):
        ahead = foot[f] @ np.array([0.0, 0.0, 1.0])
        flat = np.array([ahead[0], 0.0, ahead[2]])
        n = np.linalg.norm(flat)
        if lift[f] >= 1.0 or n < 0.5:                          # in the air, or pointing at the floor like a dancer's
            continue
        z = flat / n
        level = np.stack([np.cross([0.0, 1.0, 0.0], z), [0.0, 1.0, 0.0], z], 1)
        q = mat_to_quat(np.stack([level, foot[f]]))
        out[f] = _quat_to_mat(_slerp(q[0], q[1], float(lift[f]))[None])[0]
    return out


def retarget_pos_rot(pos: np.ndarray, rot: np.ndarray, frame_time: float, unit_scale: float,
                     mirror: bool, idx: Dict[str, int], exact: bool = False, as_is: bool = False) -> Dict[str, Any]:
    """Normalised-clip retargeting from world-space joint positions (F,J,3) and rotations
    (F,J,3,3) — the shared core of the BVH and glTF ingestion paths. `exact`: the source rests in a
    plain T-pose with unrotated joints, so its rotations already are the normalised ones, twist of
    the forearms, wrists and head included, and nothing has to be guessed from positions."""
    pos = pos * unit_scale
    P = lambda b: pos[:, idx[b]]
    # face +Z: initial left axis (thighs) -> +X
    left0 = P("leftUpperLeg")[0] - P("rightUpperLeg")[0]
    left0[1] = 0.0
    left0 /= np.linalg.norm(left0)
    # rotate so left0 lands on +X; `facing: as_is` for a movement that knows its way to the enemy and may begin side-on to it
    yaw = 0.0 if as_is else np.arctan2(left0[2], left0[0])
    c, s = np.cos(yaw), np.sin(yaw)
    align = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    pos = np.einsum("ij,fkj->fki", align, pos)
    rot = np.einsum("ij,fkjl->fkil", align, rot)
    if mirror:
        # mirror across the body's YZ plane and swap sides: a right-handed swing becomes left-handed
        flip = np.diag([-1.0, 1.0, 1.0])
        pos = pos * np.array([-1.0, 1.0, 1.0])
        rot = np.einsum("ij,fkjl,lm->fkim", flip, rot, flip)
        swapped = {}
        for b, j in idx.items():
            other = b.replace("left", "@").replace("right", "left").replace("@", "right")
            swapped[other] = j
        idx = swapped
    nf = len(pos)
    N: Dict[str, np.ndarray] = {}
    hips_left = P("leftUpperLeg") - P("rightUpperLeg")
    chest_left = (P("leftUpperArm") - P("rightUpperArm")) if "leftUpperArm" in idx else hips_left
    N["hips"] = _frame(P("spine") - P("hips"), hips_left)
    N["spine"] = _frame(P("chest") - P("spine"), hips_left / np.linalg.norm(hips_left, axis=1, keepdims=True)
                        + chest_left / np.linalg.norm(chest_left, axis=1, keepdims=True))
    # Rigs without a neck joint (e.g. KayKit): the chest aims at the head when there is one, the
    # neck frame then inherits the chest's.
    if "neck" in idx:
        N["chest"] = _frame(P("neck") - P("chest"), chest_left)
    elif "head" in idx:
        N["chest"] = _frame(P("head") - P("chest"), chest_left)
    else:
        N["chest"] = _frame(np.tile(np.array([0.0, 1.0, 0.0]), (nf, 1)), chest_left)

    def relative(bone: str, parent_src: str, parent_norm: str) -> np.ndarray:
        """World change of a joint relative to its parent since frame 0, applied on the parent."""
        rp = rot[:, idx[parent_src]]
        rb = rot[:, idx[bone]]
        rel = np.einsum("fji,fjk->fik", rp, rb)                      # parent^T * bone
        delta = np.einsum("fij,jk->fik", rel, rel[0].T)                # rel(f) * rel(0)^T (parent space)
        w = np.einsum("fij,fjk,flk->fil", rp, delta, rp)               # in world
        return np.einsum("fij,fjk->fik", w, N[parent_norm])

    if "neck" in idx and "head" in idx:
        N["neck"] = _frame(P("head") - P("neck"), chest_left)
        N["head"] = relative("head", "neck", "neck")
    elif "neck" in idx:
        N["neck"] = N["chest"]
        N["head"] = N["neck"]
    elif "head" in idx:
        N["neck"] = N["chest"]
        N["head"] = relative("head", "chest", "chest")
    else:
        N["neck"] = N["chest"]
        N["head"] = N["chest"]
    for bone in ORDER:
        if bone in N or bone not in LIMBS:
            continue
        child, tdir = LIMBS[bone]
        parent = PARENT[bone]
        if bone not in idx or child not in idx or parent not in N:
            if parent in N:
                N[bone] = N[parent]
            continue
        carried = np.einsum("fij,j->fi", N[parent], np.array(tdir, dtype=np.float64))
        observed = P(child) - P(bone)
        N[bone] = np.einsum("fij,fjk->fik", _arc(carried, observed), N[parent])
        if bone in ("leftLowerArm", "rightLowerArm"):
            hand = bone.replace("LowerArm", "Hand")
            N[hand] = relative(hand, bone, bone)
    if exact:
        N = {b: rot[:, idx[b]] for b in ORDER if b in idx}
        for side in ("left", "right"):
            if side + "Toes" in idx:
                N[side + "Foot"] = _flat_soles(N[side + "Foot"], P(side + "Foot"), P(side + "Toes"))
    bones: Dict[str, List[List[float]]] = {}
    for bone in ORDER:
        if bone not in N:
            continue
        local = N[bone] if bone == "hips" else np.einsum("fji,fjk->fik", N[PARENT[bone]], N[bone])
        q = mat_to_quat(local)
        bones[bone] = [[round(float(v), 5) for v in row] for row in q]
    hip0 = P("hips")[0]
    hip_h = float(hip0[1] - min(P("leftFoot")[:, 1].min(), P("rightFoot")[:, 1].min()))
    root = P("hips") - hip0
    contacts: Dict[str, List[int]] = {}
    fps = 1.0 / frame_time
    for side in ("left", "right"):
        foot = P(side + "Foot")
        h = foot[:, 1] - foot[:, 1].min()
        v = np.r_[0.0, np.linalg.norm(np.diff(foot, axis=0), axis=1) * fps]
        contacts[side] = [int(x) for x in ((h < 0.035) & (v < 0.7))]
    return {"fps": round(fps, 4), "frame_count": int(nf), "hip_height": round(hip_h, 5),
            "bones": bones, "root": [[round(float(v), 5) for v in r] for r in root], "contacts": contacts}


# ------------------------------------------------------------------------------- glTF ingestion

def _slerp(q0: np.ndarray, q1: np.ndarray, t: float) -> np.ndarray:
    """Spherical linear interpolation between two xyzw quaternions (hemisphere-corrected)."""
    d = float(np.dot(q0, q1))
    if d < 0.0:
        q1 = -q1
        d = -d
    if d > 0.9995:
        q = q0 + t * (q1 - q0)
        n = np.linalg.norm(q)
        return q / n if n > 1e-12 else q0.copy()
    theta0 = np.arccos(min(1.0, max(-1.0, d)))
    theta = theta0 * t
    s0 = np.cos(theta) - d * np.sin(theta) / np.sin(theta0)
    s1 = np.sin(theta) / np.sin(theta0)
    return s0 * q0 + s1 * q1


def _quat_to_mat(q: np.ndarray) -> np.ndarray:
    """(N,4) xyzw -> (N,3,3)."""
    x, y, z, w = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    m = np.zeros((len(q), 3, 3))
    m[:, 0, 0] = 1 - 2 * (y * y + z * z)
    m[:, 0, 1] = 2 * (x * y - z * w)
    m[:, 0, 2] = 2 * (x * z + y * w)
    m[:, 1, 0] = 2 * (x * y + z * w)
    m[:, 1, 1] = 1 - 2 * (x * x + z * z)
    m[:, 1, 2] = 2 * (y * z - x * w)
    m[:, 2, 0] = 2 * (x * z - y * w)
    m[:, 2, 1] = 2 * (y * z + x * w)
    m[:, 2, 2] = 1 - 2 * (x * x + y * y)
    return m


def sample_gltf_animation(path: str, anim_name: str,
                          fps: float = 60.0) -> Tuple[np.ndarray, np.ndarray, float, List[Dict[str, Any]]]:
    """Sample a glTF/GLB skeletal animation into world-space joint tracks.

    Returns (pos (F,J,3), rot (F,J,3,3), frame_time, joints) — the same shapes `retarget_pos_rot`
    consumes, so any humanoid rig (Mixamo / KayKit / VRM / generic) retargets through the identical
    normalised-clip core. Channels are resampled at a uniform `fps` (translation linear, rotation
    slerp); nodes without an animated channel keep their rest transform; scale channels are
    ignored (rigid skeleton). glTF is metric, so callers use unit_scale 1.0.
    """
    from .gltf_io import Gltf, GltfError
    try:
        g = Gltf.load(path)
    except (GltfError, OSError) as exc:
        raise MotionError("cannot read glTF '%s': %s" % (path, exc))
    doc = g.doc
    nodes: List[Dict[str, Any]] = doc.get("nodes", [])
    if not nodes:
        raise MotionError("glTF '%s' has no nodes" % path)
    parents = g.node_parents()
    anim = next((a for i, a in enumerate(doc.get("animations", [])) if (a.get("name") or "clip_%d" % i) == anim_name), None)
    if anim is None:
        names = [str(a.get("name", "?")) for a in doc.get("animations", [])]
        raise MotionError("glTF '%s' has no animation '%s' (contains: %s)"
                          % (os.path.basename(path), anim_name, ", ".join(names) or "none"))
    t_max = 0.0
    for s in anim.get("samplers", []):
        inp = np.asarray(g.read_accessor(s["input"])).reshape(-1)
        if len(inp):
            t_max = max(t_max, float(np.max(inp)))
    frame_time = 1.0 / float(fps)
    nf = int(np.floor(t_max / frame_time)) + 1
    times = np.minimum(np.arange(nf) * frame_time, t_max)

    # per-node local transforms: rest rotation and translation, then sampled channels
    local_rot = np.tile(np.array([0.0, 0.0, 0.0, 1.0]), (len(nodes), nf, 1))
    local_trs = np.zeros((len(nodes), nf, 3))
    for ni, node in enumerate(nodes):
        local_trs[ni, :, 0] = float(node.get("translation", [0, 0, 0])[0])
        local_trs[ni, :, 1] = float(node.get("translation", [0, 0, 0])[1])
        local_trs[ni, :, 2] = float(node.get("translation", [0, 0, 0])[2])
        if "matrix" in node:
            m4 = np.asarray(node["matrix"], dtype=np.float64).reshape(4, 4).T
            local_trs[ni] = m4[:3, 3]
            local_rot[ni] = mat_to_quat((m4[:3, :3] / np.maximum(np.linalg.norm(m4[:3, :3], axis=0), 1e-12))[None])[0]
        elif "rotation" in node:                              # a joint no channel turns stays as it rests: an armature laid down is stood up by exactly this
            local_rot[ni] = np.asarray(node["rotation"], dtype=np.float64)
    for ch in anim.get("channels", []):
        ni = int(ch["target"]["node"])
        path_ch = ch["target"]["path"]
        if path_ch not in ("rotation", "translation"):
            continue  # scale/weights ignored
        sampler = anim["samplers"][int(ch["sampler"])]
        inp = np.asarray(g.read_accessor(sampler["input"])).reshape(-1).astype(np.float64)
        out = np.asarray(g.read_accessor(sampler["output"])).astype(np.float64)
        if len(inp) < 2:
            if len(inp) == 1:
                if path_ch == "rotation":
                    local_rot[ni, :, :] = out[0]
                else:
                    local_trs[ni, :, :] = out[0]
            continue
        seg = np.clip(np.searchsorted(inp, times, side="right") - 1, 0, len(inp) - 2)
        span = inp[seg + 1] - inp[seg]
        alpha = np.where(span > 1e-12, (times - inp[seg]) / np.where(span > 1e-12, span, 1.0), 0.0)
        if path_ch == "translation":
            for f in range(nf):
                local_trs[ni, f] = out[seg[f]] + alpha[f] * (out[seg[f] + 1] - out[seg[f]])
        else:
            q0 = out[seg]
            q1 = out[seg + 1]
            # keep each pair in the same hemisphere before slerping
            q1 = np.where(np.sum(q0 * q1, axis=1, keepdims=True) < 0.0, -q1, q1)
            for f in range(nf):
                local_rot[ni, f] = _slerp(q0[f], q1[f], float(alpha[f]))

    # forward kinematics over the node tree (parents before children)
    order: List[int] = []
    seen: set = set()

    def visit(ni: int) -> None:
        if ni in seen:
            return
        seen.add(ni)
        p = parents.get(ni)
        if p is not None:
            visit(p)
        order.append(ni)

    for ni in range(len(nodes)):
        visit(ni)
    rot_m = np.zeros((nf, len(nodes), 3, 3))
    pos_m = np.zeros((nf, len(nodes), 3))
    for ni in order:
        lr = _quat_to_mat(local_rot[ni])
        p = parents.get(ni)
        if p is None:
            rot_m[:, ni] = lr
            pos_m[:, ni] = local_trs[ni]
        else:
            rot_m[:, ni] = np.einsum("fij,fjk->fik", rot_m[:, p], lr)
            pos_m[:, ni] = pos_m[:, p] + np.einsum("fij,fj->fi", rot_m[:, p], local_trs[ni])
    joints = [{"name": str(n.get("name", "node_%d" % i))} for i, n in enumerate(nodes)]
    return pos_m, rot_m, frame_time, joints


# ------------------------------------------------------------------------------- licensing

# Markers that mark a licence commercial-safe (substring match, lower-cased).
COMMERCIAL_SAFE_MARKERS = (
    "cc0", "cc-by", "creative commons zero", "public domain", "mit", "bsd", "apache",
    "cmu", "unrestricted", "royalty-free", "royalty free", "no rights reserved",
    "free for any use", "any purpose",
)
# Non-commercial markers (checked first): CC-BY-NC & friends, and any explicit "NC" token.
_NONCOMMERCIAL_RE = re.compile(r"(cc[-\s]?by[-\s]?nc|\bnc\b|non[-\s]?commercial)", re.IGNORECASE)


def license_is_commercial_safe(license_text: str) -> bool:
    """True when a licence string is verified commercial-safe: CC0 / CC-BY (not NC) / MIT / BSD /
    Apache / public domain / CMU-style unrestricted. Non-commercial (CC-BY-NC, "non-commercial")
    and unknown licences are rejected — `--commercial-only` refuses both."""
    t = str(license_text or "").strip().lower()
    if not t:
        return False
    if _NONCOMMERCIAL_RE.search(t):
        return False
    return any(marker in t for marker in COMMERCIAL_SAFE_MARKERS)


def choreography_commercial_errors(data: Any, motions_dir: str, name: str = "choreography") -> List[str]:
    """Under --commercial-only, every clip referenced by a choreography must resolve to a motion
    manifest whose licence is commercial-safe. Looks for `<motions_dir>/{motions,motions_cc0}/<id>/
    motion.yaml` (and `<motions_dir>/<id>/motion.yaml`)."""
    errs: List[str] = []
    tracks = data.get("tracks") if isinstance(data, dict) else None
    clips = tracks.get("clips") if isinstance(tracks, dict) else None
    ids: List[str] = []
    if isinstance(clips, list):
        for e in clips:
            if isinstance(e, dict) and e.get("clip"):
                ids.append(str(e["clip"]))
    from .schemas import ManifestError, load_yaml
    for cid in sorted(set(ids)):
        manifest = None
        for cand in (os.path.join(motions_dir, "motions", cid, "motion.yaml"),
                     os.path.join(motions_dir, "motions_cc0", cid, "motion.yaml"),
                     os.path.join(motions_dir, cid, "motion.yaml")):
            if os.path.isfile(cand):
                manifest = cand
                break
        if manifest is None:
            errs.append("%s: clip '%s' has no motion manifest under %s" % (name, cid, motions_dir))
            continue
        try:
            m = load_yaml(manifest)
        except ManifestError as exc:
            errs.append("%s: clip '%s': %s" % (name, cid, exc))
            continue
        lic = str((m or {}).get("license", ""))
        if not license_is_commercial_safe(lic):
            errs.append("%s: clip '%s' licence '%s' is not commercial-safe" % (name, cid, lic or "<missing>"))
    return errs


# ------------------------------------------------------------------------------- manifests

def compile_motion(manifest_path: str, out_path: Optional[str] = None,
                   commercial_only: bool = False) -> Dict[str, Any]:
    """motion.yaml -> <out>.lumina_motion.json. Manifest fields: version, id, source (BVH or
    glTF/GLB path), license, attribution, frames [start, end) (BVH frame indices, optional),
    mirror (optional), unit_scale (BVH default 0.01 centimetres, glTF default 1.0 metres),
    fps (glTF resample rate, default 60), animation (glTF animation name, required for .glb/.gltf
    sources), joint_names (optional overrides {bone: source_joint}), rest (BVH: `t_pose` when the
    file rests in a T-pose with unrotated joints, so its rotations are taken as they are)."""
    from .schemas import ManifestError, load_yaml, plain_name
    m = load_yaml(manifest_path)
    where = os.path.basename(manifest_path)
    if not isinstance(m, dict) or m.get("version") != 1 or not m.get("id") or not m.get("source"):
        raise ManifestError("%s: needs version 1, id and source" % where)
    plain_name(m["id"], where)
    if not m.get("license"):
        raise ManifestError("%s: every motion clip must record its licence" % where)
    if commercial_only and not license_is_commercial_safe(str(m.get("license", ""))):
        raise ManifestError("%s: licence '%s' is not commercial-safe (CC-BY-NC and unknown "
                            "licences are rejected under --commercial-only)" % (where, m.get("license")))
    base = os.path.dirname(os.path.abspath(manifest_path))
    src = os.path.normpath(os.path.join(base, m["source"]))
    ext = os.path.splitext(src)[1].lower()
    if ext == ".bvh":
        joints, data, ft = parse_bvh(src)
        rng = tuple(m["frames"]) if m.get("frames") else None
        clip = retarget(joints, data, ft, float(m.get("unit_scale", 0.01)), rng,
                        m.get("joint_names"), bool(m.get("mirror", False)), str(m.get("rest", "")) == "t_pose", m.get("facing") == "as_is")
        frames_used = list(rng) if rng else [0, int(len(data))]
        anim_name = None
    elif ext in (".glb", ".gltf"):
        anim_name = str(m.get("animation", ""))
        if not anim_name:
            raise ManifestError("%s: glTF sources need 'animation: <name>' (see the file's "
                                "animation list)" % where)
        fps = float(m.get("fps", 60.0))
        pos, rot, ft, joints = sample_gltf_animation(src, anim_name, fps)
        idx = resolve_names(joints, m.get("joint_names"))
        clip = retarget_pos_rot(pos, rot, ft, float(m.get("unit_scale", 1.0)),
                                bool(m.get("mirror", False)), idx, False, m.get("facing") == "as_is")
        frames_used = [0, int(len(pos))]
    else:
        raise ManifestError("%s: unsupported motion source '%s' (BVH or glTF/GLB)" % (where, ext or "?"))
    out = {"schema_version": 1, "id": m["id"], "display_name": m.get("display_name", m["id"]),
           "source": os.path.basename(src), "license": m["license"], "attribution": m.get("attribution", ""),
           "frames_used": frames_used, "mirrored": bool(m.get("mirror", False)),
           "animation": anim_name}
    out.update(clip)
    out_path = out_path or os.path.join(base, "..", "..", "compiled", "motions", m["id"] + ".lumina_motion.json")
    out_path = os.path.normpath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, sort_keys=True, separators=(",", ":"))
        fh.write("\n")
    return {"id": m["id"], "frames": out["frame_count"], "out": out_path}
