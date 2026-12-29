#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Standalone deterministic procedural generator for an original segmented biped golem rig.

Produces a glTF 2.0 binary (.glb) with:
- A canonical 22-joint biped skeleton (identical joint IDs across all proportion variants)
- Dedicated non-skinned attachment socket nodes (hand_r, hand_l, core, head, back)
- Rigidly-skinned segmented block plates (beveled armor slabs + inner metallic joint struts)
- A dedicated emissive core/visor material slot separated from opaque armor/chassis materials
- Exact column-major glTF inverseBindMatrices and valid per-vertex JOINTS_0 / WEIGHTS_0

Zero external assets, zero game identities, deterministic float32/uint16 byte output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

# Allow running directly with PYTHONPATH pointed at compiler (or auto-resolve relative).
_SCRIPT_DIR = Path(__file__).resolve().parent
_DEFAULT_COMPILER = _SCRIPT_DIR.parents[1] / "compiler"
if _DEFAULT_COMPILER.is_dir() and str(_DEFAULT_COMPILER) not in sys.path:
    sys.path.insert(0, str(_DEFAULT_COMPILER))

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder  # noqa: E402

# Canonical joint order (identical across every recipe / silhouette variant).
JOINT_NAMES: Tuple[str, ...] = (
    "root",         # 0
    "pelvis",       # 1
    "spine_lower",  # 2
    "chest",        # 3
    "neck",         # 4
    "head",         # 5
    "clavicle_l",   # 6
    "upper_arm_l",  # 7
    "forearm_l",    # 8
    "hand_l",       # 9
    "clavicle_r",   # 10
    "upper_arm_r",  # 11
    "forearm_r",    # 12
    "hand_r",       # 13
    "thigh_l",      # 14
    "shin_l",       # 15
    "foot_l",       # 16
    "toe_l",        # 17
    "thigh_r",      # 18
    "shin_r",       # 19
    "foot_r",       # 20
    "toe_r",        # 21
)

JOINT_PARENTS: Tuple[int, ...] = (
    -1,  # 0 root
    0,   # 1 pelvis
    1,   # 2 spine_lower
    2,   # 3 chest
    3,   # 4 neck
    4,   # 5 head
    3,   # 6 clavicle_l
    6,   # 7 upper_arm_l
    7,   # 8 forearm_l
    8,   # 9 hand_l
    3,   # 10 clavicle_r
    10,  # 11 upper_arm_r
    11,  # 12 forearm_r
    12,  # 13 hand_r
    1,   # 14 thigh_l
    14,  # 15 shin_l
    15,  # 16 foot_l
    16,  # 17 toe_l
    1,   # 18 thigh_r
    18,  # 19 shin_r
    19,  # 20 foot_r
    20,  # 21 toe_r
)

SOCKET_SPECS: Tuple[Tuple[str, str], ...] = (
    ("socket_hand_r", "hand_r"),
    ("socket_hand_l", "hand_l"),
    ("socket_core", "chest"),
    ("socket_head", "head"),
    ("socket_back", "chest"),
)


@dataclass(frozen=True)
class GolemParams:
    """Parametric proportions for the segmented biped golem (all dimensions in metres)."""
    shell: str = "stone"
    trim_color: Tuple[float, ...] = (.135, .225, .043, 1.)
    base_height: float = 1.80
    shoulder_width: float = 0.72
    hip_width: float = 0.34
    torso_ratio: float = 0.36
    torso_depth: float = 0.32
    leg_ratio: float = 0.46
    arm_ratio: float = 0.43
    head_scale: float = 1.00
    plate_bulk: float = 1.00
    core_scale: float = 1.00
    arm_splay_deg: float = 15.0
    armor_color: Tuple[float, float, float, float] = (.46, .24, .117, 1.0)
    armor_metallic: float = 0.15
    frame_color: Tuple[float, float, float, float] = (.082, .039, .033, 1.0)
    frame_metallic: float = 0.78
    core_color: Tuple[float, float, float, float] = (1., .395, .018, 1.0)
    core_emissive: Tuple[float, float, float] = (1., .36, .01)

    def validate(self) -> None:
        if self.shell not in ("stone", "foundry"):
            raise ValueError("unknown shell")
        for name in (
            "base_height", "shoulder_width", "hip_width", "torso_ratio",
            "torso_depth", "leg_ratio", "arm_ratio", "head_scale",
            "plate_bulk", "core_scale",
        ):
            v = float(getattr(self, name))
            if not math.isfinite(v) or v <= 0.0:
                raise ValueError(f"{name} must be positive and finite, got {v!r}")
        if not (0.25 <= self.torso_ratio <= 0.55):
            raise ValueError(f"torso_ratio out of safe range [0.25, 0.55]: {self.torso_ratio}")
        if not (0.30 <= self.leg_ratio <= 0.60):
            raise ValueError(f"leg_ratio out of safe range [0.30, 0.60]: {self.leg_ratio}")
        if self.torso_ratio + self.leg_ratio >= 0.96:
            raise ValueError("torso_ratio + leg_ratio must leave headroom (< 0.96)")
        if not (0.0 <= self.arm_splay_deg <= 40.0):
            raise ValueError(f"arm_splay_deg must be in [0, 40] to avoid wing ambiguity: {self.arm_splay_deg}")


PRESETS: Dict[str, GolemParams] = {
    "stone": GolemParams(shoulder_width=1.09, hip_width=.52, torso_ratio=.42, torso_depth=.53,
                         leg_ratio=.38, arm_ratio=.49, plate_bulk=1.63, arm_splay_deg=19),
    "foundry": GolemParams(shell="foundry", shoulder_width=.98, hip_width=.46, torso_ratio=.37,
                           torso_depth=.47, leg_ratio=.45, arm_ratio=.5, plate_bulk=1.34,
                           armor_color=(.43, .166, .104, 1.), armor_metallic=.76,
                           trim_color=(.72, .34, .14, 1.), core_scale=1.16),
}


class _MeshAccum:
    """Accumulates rigidly-skinned triangulated geometry for one material slot."""

    def __init__(self) -> None:
        self.pos: List[np.ndarray] = []
        self.nrm: List[np.ndarray] = []
        self.uv: List[np.ndarray] = []
        self.joints: List[np.ndarray] = []
        self.weights: List[np.ndarray] = []
        self.idx: List[np.ndarray] = []
        self.vert_count = 0

    def plate(self, center, size, joint, *, taper=1., tilt=0., rough=False, bevel=.18):
        """Four chamfered rings, with independently chipped corners for stone."""
        cut = .48 if rough else .68
        ring = np.array([(cut, 1), (1, cut), (1, -cut), (cut, -1),
                         (-cut, -1), (-1, -cut), (-1, cut), (-cut, 1)])
        rings = []
        for y, r in [(-1, .74*taper), (bevel-1, taper), (1-bevel, 1), (1, .76)]:
            x, z = ring.T * r
            rings.append(np.column_stack([x, np.full(8, y), z]))
        v = np.vstack(rings)
        if rough:
            rng = np.random.default_rng(self.vert_count + joint)
            v += rng.uniform(-.12, .12, v.shape)
        v *= np.asarray(size) / 2
        c, s = np.cos(tilt), np.sin(tilt)
        v = v @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) + center
        faces = []
        for i in range(24):
            j = i + 1 if i % 8 != 7 else i - 7
            faces.extend([(i, j, i+8), (j, j+8, i+8)])
        for i in range(1, 7):
            faces.extend([(0, i+1, i), (24, 24+i, 25+i)])
        tris = v[faces]
        n = np.cross(tris[:, 1]-tris[:, 0], tris[:, 2]-tris[:, 0])
        n /= np.linalg.norm(n, axis=1, keepdims=True)
        count = len(faces)*3
        self.pos.append(tris.reshape(-1, 3))
        self.nrm.append(n.repeat(3, axis=0))
        self.uv.append(np.tile([[0, 0], [1, 0], [0, 1]], (len(faces), 1)))
        self.joints.append(np.tile([joint, 0, 0, 0], (count, 1)))
        self.weights.append(np.tile([1, 0, 0, 0], (count, 1)))
        self.idx.append(np.arange(self.vert_count, self.vert_count + count))
        self.vert_count += count

    def finalize(self) -> Dict[str, np.ndarray]:
        return {
            "pos": np.vstack(self.pos).astype(np.float32),
            "nrm": np.vstack(self.nrm).astype(np.float32),
            "uv": np.vstack(self.uv).astype(np.float32),
            "joints": np.vstack(self.joints).astype(np.uint8),
            "weights": np.vstack(self.weights).astype(np.float32),
            "idx": np.concatenate(self.idx).astype(np.uint16),
        }


def compute_skeleton_world_positions(p: GolemParams) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
    """Compute world rest positions for all 22 joints and 5 attachment sockets."""
    p.validate()
    H = p.base_height
    hip_y = H * p.leg_ratio
    torso_h = H * p.torso_ratio
    head_room = H - hip_y - torso_h

    spine_y = hip_y + torso_h * 0.34
    chest_y = hip_y + torso_h * 0.76
    neck_y = hip_y + torso_h * 1.00
    head_y = neck_y + head_room * 0.38

    sh_y = hip_y + torso_h * 0.90
    sh_half = p.shoulder_width * 0.5
    clav_x = sh_half * 0.62

    arm_len = H * p.arm_ratio
    upper_arm_len = arm_len * 0.50
    forearm_len = arm_len * 0.44
    splay = math.radians(p.arm_splay_deg)
    dx_ua = upper_arm_len * math.sin(splay)
    dy_ua = upper_arm_len * math.cos(splay)
    dx_fa = forearm_len * math.sin(splay * 0.6)
    dy_fa = forearm_len * math.cos(splay * 0.6)

    hip_half = p.hip_width * 0.5
    foot_y = max(0.06, H * 0.055)
    knee_y = foot_y + (hip_y - foot_y) * 0.50
    toe_z = 0.14 * (0.85 + 0.25 * p.plate_bulk)

    pos = np.zeros((len(JOINT_NAMES), 3), dtype=np.float64)
    pos[0] = [0.0, 0.0, 0.0]                                         # root
    pos[1] = [0.0, hip_y, 0.0]                                       # pelvis
    pos[2] = [0.0, spine_y, 0.0]                                     # spine_lower
    pos[3] = [0.0, chest_y, 0.01]                                    # chest
    pos[4] = [0.0, neck_y, 0.02]                                     # neck
    pos[5] = [0.0, head_y, 0.03]                                     # head

    # Left arm (+X)
    pos[6] = [+clav_x, sh_y, 0.0]                                    # clavicle_l
    pos[7] = [+sh_half, sh_y - 0.02, 0.0]                            # upper_arm_l
    pos[8] = [pos[7, 0] + dx_ua, pos[7, 1] - dy_ua, 0.02]            # forearm_l
    pos[9] = [pos[8, 0] + dx_fa, pos[8, 1] - dy_fa, 0.06]            # hand_l

    # Right arm (-X)
    pos[10] = [-clav_x, sh_y, 0.0]                                   # clavicle_r
    pos[11] = [-sh_half, sh_y - 0.02, 0.0]                           # upper_arm_r
    pos[12] = [pos[11, 0] - dx_ua, pos[11, 1] - dy_ua, 0.02]         # forearm_r
    pos[13] = [pos[12, 0] - dx_fa, pos[12, 1] - dy_fa, 0.06]         # hand_r

    # Left leg (+X)
    pos[14] = [+hip_half, hip_y - 0.03, 0.0]                         # thigh_l
    pos[15] = [+hip_half, knee_y, 0.03]                              # shin_l
    pos[16] = [+hip_half, foot_y, 0.0]                               # foot_l
    pos[17] = [+hip_half, 0.0, toe_z]                                # toe_l

    # Right leg (-X)
    pos[18] = [-hip_half, hip_y - 0.03, 0.0]                         # thigh_r
    pos[19] = [-hip_half, knee_y, 0.03]                              # shin_r
    pos[20] = [-hip_half, foot_y, 0.0]                               # foot_r
    pos[21] = [-hip_half, 0.0, toe_z]                                # toe_r

    # Socket local offsets relative to their parent joint
    hand_drop = 0.07 * p.plate_bulk
    head_h = max(0.14, head_room * 1.09 * p.head_scale)
    sockets_local = {
        "socket_hand_r": np.array([0.0, -hand_drop, 0.04], dtype=np.float64),
        "socket_hand_l": np.array([0.0, -hand_drop, 0.04], dtype=np.float64),
        "socket_core": np.array([0.0, -.09*torso_h, p.torso_depth*.78 + (.17 if p.shell == "foundry" else 0.)], dtype=np.float64),
        "socket_head": np.array([0.0, head_h * .55, p.torso_depth * .62], dtype=np.float64),
        "socket_back": np.array([0.0, 0.02, -p.torso_depth * 0.56], dtype=np.float64),
    }
    return pos, sockets_local


def build_golem_glb(p: GolemParams) -> Tuple[bytes, Dict[str, object]]:
    """Build deterministic GLB bytes and a summary metrics dictionary."""
    pos, sockets_local = compute_skeleton_world_positions(p)
    bulk = p.plate_bulk
    H = p.base_height
    torso_h = H * p.torso_ratio
    head_room = H - H * p.leg_ratio - torso_h

    armor = _MeshAccum()
    frame = _MeshAccum()
    core = _MeshAccum()

    trim = _MeshAccum()
    stone = p.shell == "stone"
    w, h, d = p.shoulder_width, torso_h, p.torso_depth
    b = bulk * .2
    chest = pos[3]
    # Continuous dark chassis under two sloping breastplates.
    frame.plate(pos[2], (.66*w, h*.96, d*.88), 2, taper=.68)
    armor.plate(pos[1], (p.hip_width*1.5, h*.34, d*.88), 1, taper=.72, rough=stone)
    armor.plate(chest, (w, h*.71, d*1.28), 3, taper=.72, rough=stone)
    for i in range(3):
        frame.plate(pos[2]+[0, h*(i-1)*.108, d*.19], (w*(.48+i*.046), h*.12, d*.66), 2)
    # Forward-set head with recessed eyes and separate brow.
    a = head_room * p.head_scale * 1.09
    head = pos[5] + [0, a*.03, d*.62]
    frame.plate(pos[4], (.85*a, .77*a, d*.88), 4)
    frame.plate(head, (.84*a, .79*a, .8*a), 5, taper=.64)
    armor.plate(head+[0, .26*a, 0], (a, .52*a, a), 5, taper=1.12, rough=stone)
    armor.plate(head+[0, -.29*a, .26*a], (.69*a, .32*a, .48*a), 5, taper=.68, rough=stone)
    for side, shoulder, thigh in [(1, 7, 14), (-1, 11, 18)]:
        core.plate(head+[side*a*.19, -.04*a, a*.39], (.27*a, .14*a, .115*a), 5, tilt=side*.32)
        armor.plate(chest+[side*w*.247, .02*h, .47*d], (.43*w, h*.56, d*.62),
                    3, tilt=side*-.51, rough=stone, taper=.76)
        if not stone:
            for k in range(3):
                core.plate(chest+[side*w*(.18+.053*k), h*(.02+.078*k), d*.772],
                           (.091, .032, .031), 3, tilt=side*.72)
        # Arms, pauldrons, gauntlets and individually articulated-looking knuckles.
        elbow, wrist = shoulder+1, shoulder+2
        for j, width in [(shoulder, b*.84), (elbow, b*1.3), (thigh, b*1.09), (thigh+1, b*1.04)]:
            delta = pos[j+1]-pos[j]
            mid = pos[j]+delta*.5
            length = np.linalg.norm(delta)
            slope = np.arctan2(delta[0], -delta[1])
            frame.plate(mid, (width*.74, length*1.32, width*.78), j, tilt=slope)
            armor.plate(mid, (width, length*.94, width*1.14), j, tilt=slope,
                        taper=1.22 if j == elbow else .78, rough=stone)
            if not stone:
                for f in [.26, .74]:
                    trim.plate(pos[j]+delta*f, (width*1.15, .054, width*1.2), j, tilt=slope)
        cap = pos[shoulder]+[side*.04, .05, 0]
        armor.plate(cap, (b*1.66, b*1.55, b*1.85), shoulder-1, tilt=-side*.37, rough=stone)
        if stone:
            for k in range(5):
                trim.plate(cap+[side*b*(.42-k*.21), b*(.47+.07*k), b*(.42 if k%2 else -.15)],
                           (b*.74, b*.47, b*.88), shoulder-1, rough=True)
        else:
            armor.plate(cap+[0, .11, 0], (b*1.85, b*.94, b*1.95), shoulder-1, tilt=-side*.4, taper=1.12)
            for k in (-1, 0, 1):
                trim.plate(cap+[b*.43*k, .07-side*k*.05, b*.93], (.054, .054, .046), shoulder-1)
            vent = chest+[side*.32*w, h*.4, -d*.45]
            frame.plate(vent, (.15, .54, .15), 3, tilt=-side*.25)
            trim.plate(vent+[side*.05, .19, 0], (.19, .074, .19), 3, tilt=-side*.25)
        hand = pos[wrist]+[0, -.27*b, .055]
        armor.plate(hand, (1.46*b, 1.31*b, 1.43*b), wrist, rough=stone)
        for k in range(-1, 2):
            frame.plate(hand+[k*b*.4, -.24*b, .61*b], (.42*b, .84*b, .6*b), wrist, rough=stone)
            if not stone:
                core.plate(hand+[k*b*.4, -.66*b, .66*b], (.26*b, .48*b, .32*b), wrist, taper=.34)
        foot = thigh+2
        frame.plate(pos[thigh+1]+[0, 0, b*.43], (b*.82, b*.8, b*.44), thigh+1)
        armor.plate(pos[foot]+[0, 0, .05], (b*1.25, pos[foot,1]*2, b*1.62), foot, taper=1.18)
        for k in (-1, 0, 1):
            armor.plate(pos[foot+1]+[b*.39*k, .067, .072], (b*.41, .134, .21), foot+1, taper=1.17)
    if not stone:
        hot = chest+[0, -.09*h, .78*d]
        radius = .22*p.core_scale
        for i, mat in enumerate([frame, trim, core]):
            span = radius*(1.38-.28*i)
            mat.plate(hot+[0, 0, .051*i], (span, span, .14), 3, tilt=np.pi*.25)

    # Assemble glTF 2.0 document via GlbBuilder
    b = GlbBuilder()
    primitives = []
    total_verts = 0
    total_tris = 0
    mat_verts: Dict[str, int] = {}
    for mat_idx, (mat_name, acc) in enumerate((("armor_plate", armor), ("joint_frame", frame), ("energy_core", core), ("trim", trim))):
        data = acc.finalize()
        pos_acc = b.add_accessor(data["pos"], target=ARRAY_BUFFER, with_bounds=True)
        nrm_acc = b.add_accessor(data["nrm"], target=ARRAY_BUFFER)
        uv_acc = b.add_accessor(data["uv"], target=ARRAY_BUFFER)
        j_acc = b.add_accessor(data["joints"], target=ARRAY_BUFFER)
        w_acc = b.add_accessor(data["weights"], target=ARRAY_BUFFER)
        idx_acc = b.add_accessor(data["idx"], target=ELEMENT_ARRAY_BUFFER)
        primitives.append({
            "attributes": {
                "POSITION": pos_acc,
                "NORMAL": nrm_acc,
                "TEXCOORD_0": uv_acc,
                "JOINTS_0": j_acc,
                "WEIGHTS_0": w_acc,
            },
            "indices": idx_acc,
            "material": mat_idx,
        })
        total_verts += len(data["pos"])
        total_tris += len(data["idx"]) // 3
        mat_verts[mat_name] = len(data["pos"])

    # Exact column-major glTF inverseBindMatrices: inv(world_M).T
    ibms = np.zeros((len(JOINT_NAMES), 16), dtype=np.float32)
    for j in range(len(JOINT_NAMES)):
        m = np.eye(4, dtype=np.float64)
        m[:3, 3] = pos[j]
        inv_m = np.linalg.inv(m)
        ibms[j] = inv_m.T.reshape(16).astype(np.float32)
    ibm_acc = b.add_accessor(ibms)

    # Build node hierarchy:
    # node 0: mesh node (skinned by skin 0)
    # nodes 1..22: joints 0..21 (root..toe_r)
    # nodes 23..27: socket nodes parented under their host joint nodes
    nodes: List[Dict[str, object]] = [{"name": "GolemMesh", "mesh": 0, "skin": 0}]
    joint_node_indices = [1 + i for i in range(len(JOINT_NAMES))]
    children_map: Dict[int, List[int]] = {i: [] for i in range(len(JOINT_NAMES))}
    for j, par in enumerate(JOINT_PARENTS):
        if par >= 0:
            children_map[par].append(joint_node_indices[j])

    socket_node_start = 1 + len(JOINT_NAMES)
    name_to_jidx = {name: i for i, name in enumerate(JOINT_NAMES)}
    socket_nodes: List[Dict[str, object]] = []
    for si, (sname, parent_jname) in enumerate(SOCKET_SPECS):
        pj = name_to_jidx[parent_jname]
        s_node_idx = socket_node_start + si
        children_map[pj].append(s_node_idx)
        off = sockets_local[sname]
        socket_nodes.append({
            "name": sname,
            "translation": [round(float(off[0]), 6), round(float(off[1]), 6), round(float(off[2]), 6)],
        })

    for j, jname in enumerate(JOINT_NAMES):
        par = JOINT_PARENTS[j]
        rel = pos[j] if par < 0 else (pos[j] - pos[par])
        nd: Dict[str, object] = {
            "name": jname,
            "translation": [round(float(rel[0]), 6), round(float(rel[1]), 6), round(float(rel[2]), 6)],
        }
        if children_map[j]:
            nd["children"] = children_map[j]
        nodes.append(nd)
    nodes.extend(socket_nodes)

    doc = {
        "asset": {"version": "2.0", "generator": "lumina-biped-golem-generator/1.0"},
        "scene": 0,
        "scenes": [{"name": "GolemScene", "nodes": [0, joint_node_indices[0]]}],
        "nodes": nodes,
        "skins": [{
            "name": "GolemSkin",
            "skeleton": joint_node_indices[0],
            "joints": joint_node_indices,
            "inverseBindMatrices": ibm_acc,
        }],
        "meshes": [{"name": "SegmentedBipedGolem", "primitives": primitives}],
        "materials": [
            {
                "name": "armor_plate",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [float(v) for v in p.armor_color],
                    "metallicFactor": float(p.armor_metallic),
                    "roughnessFactor": 0.72,
                },
            },
            {
                "name": "joint_frame",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [float(v) for v in p.frame_color],
                    "metallicFactor": float(p.frame_metallic),
                    "roughnessFactor": 0.38,
                },
            },
            {
                "name": "energy_core",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [float(v) for v in p.core_color],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.25,
                },
                "emissiveFactor": [float(v) for v in p.core_emissive],
            },
            {"name": "trim", "pbrMetallicRoughness": {
                "baseColorFactor": list(p.trim_color), "metallicFactor": 0.0 if stone else .7}},
        ],
    }

    glb_bytes = b.finish(doc)
    all_pos = np.vstack([armor.finalize()["pos"], frame.finalize()["pos"], core.finalize()["pos"], trim.finalize()["pos"]])
    lo = all_pos.min(axis=0)
    hi = all_pos.max(axis=0)
    metrics = {
        "joint_count": len(JOINT_NAMES),
        "joint_names": list(JOINT_NAMES),
        "socket_names": [s[0] for s in SOCKET_SPECS],
        "vertex_count": total_verts,
        "triangle_count": total_tris,
        "material_vertices": mat_verts,
        "bbox_min": [round(float(v), 5) for v in lo],
        "bbox_max": [round(float(v), 5) for v in hi],
        "raw_height_m": round(float(hi[1] - lo[1]), 5),
        "raw_width_m": round(float(hi[0] - lo[0]), 5),
        "raw_depth_m": round(float(hi[2] - lo[2]), 5),
        "glb_bytes": len(glb_bytes),
        "glb_sha256": hashlib.sha256(glb_bytes).hexdigest(),
        "params": asdict(p),
    }
    return glb_bytes, metrics


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate a deterministic segmented biped golem GLB.")
    ap.add_argument("--preset", choices=sorted(PRESETS.keys()), default=None, help="Named proportion preset")
    ap.add_argument("--out", required=True, help="Output .glb path")
    ap.add_argument("--metrics-out", default=None, help="Optional JSON summary output path")
    ap.add_argument("--base-height", type=float, default=None)
    ap.add_argument("--shoulder-width", type=float, default=None)
    ap.add_argument("--hip-width", type=float, default=None)
    ap.add_argument("--torso-ratio", type=float, default=None)
    ap.add_argument("--torso-depth", type=float, default=None)
    ap.add_argument("--leg-ratio", type=float, default=None)
    ap.add_argument("--arm-ratio", type=float, default=None)
    ap.add_argument("--head-scale", type=float, default=None)
    ap.add_argument("--plate-bulk", type=float, default=None)
    ap.add_argument("--core-scale", type=float, default=None)
    ap.add_argument("--arm-splay-deg", type=float, default=None)
    args = ap.parse_args(argv)

    base = PRESETS[args.preset] if args.preset else GolemParams()
    overrides = {}
    for field_name in (
        "base_height", "shoulder_width", "hip_width", "torso_ratio", "torso_depth",
        "leg_ratio", "arm_ratio", "head_scale", "plate_bulk", "core_scale", "arm_splay_deg",
    ):
        val = getattr(args, field_name)
        if val is not None:
            overrides[field_name] = val
    params = GolemParams(**{**asdict(base), **overrides})
    glb_bytes, metrics = build_golem_glb(params)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(glb_bytes)
    if args.metrics_out:
        mp = Path(args.metrics_out)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "out": str(out_path),
        "glb_bytes": metrics["glb_bytes"],
        "glb_sha256": metrics["glb_sha256"],
        "joints": metrics["joint_count"],
        "sockets": len(metrics["socket_names"]),
        "verts": metrics["vertex_count"],
        "tris": metrics["triangle_count"],
        "raw_size_m": [metrics["raw_width_m"], metrics["raw_height_m"], metrics["raw_depth_m"]],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
