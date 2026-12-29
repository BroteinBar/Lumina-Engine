# SPDX-License-Identifier: MPL-2.0
"""Rest skeletons in the body frame, rotation helpers and forward kinematics.

The body frame is Lumina's normalised space: +Y up, +Z the way the body faces, +X the body's left.
A skeleton's rest pose has identity rotations in that frame (a VRM's normalised humanoid; a generic
rig is rotated into it once its body plan says which way it faces), so a pose is just one world
rotation per joint, and a joint's clip rotation is its rotation relative to its parent's.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List

import numpy as np

from ..gltf_io import Gltf

I3 = np.eye(3)


def norm(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def axis_angle(axis, ang: float) -> np.ndarray:
    a = norm(np.asarray(axis, dtype=np.float64))
    c, s = np.cos(ang), np.sin(ang)
    x, y, z = a
    C = 1.0 - c
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                     [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                     [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])


def rot_y(deg: float) -> np.ndarray:
    return axis_angle((0, 1, 0), np.radians(deg))


def rot_x(deg: float) -> np.ndarray:
    return axis_angle((1, 0, 0), np.radians(deg))


def rot_z(deg: float) -> np.ndarray:
    return axis_angle((0, 0, 1), np.radians(deg))


def arc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Smallest rotation taking direction a to direction b."""
    a, b = norm(a), norm(b)
    c = float(np.dot(a, b))
    if c > 1.0 - 1e-12:
        return I3.copy()
    if c < -1.0 + 1e-12:
        perp = np.cross(a, (1.0, 0.0, 0.0))
        if np.linalg.norm(perp) < 1e-6:
            perp = np.cross(a, (0.0, 1.0, 0.0))
        return axis_angle(perp, np.pi)
    return axis_angle(np.cross(a, b), np.arccos(np.clip(c, -1.0, 1.0)))


def frame(u: np.ndarray, h: np.ndarray) -> np.ndarray:
    """Orthonormal frame (columns) with first axis u and second axis h made perpendicular to it."""
    u = norm(u)
    h = norm(h - u * np.dot(h, u))
    return np.stack([u, h, np.cross(u, h)], axis=1)


def mat_to_quat(m: np.ndarray) -> List[float]:
    """3x3 rotation -> [x, y, z, w] (w >= 0)."""
    t = np.trace(m)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2
        q = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
    elif m[1, 1] > m[2, 2]:
        s = np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
    else:
        s = np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]
    q = np.array(q)
    q = q / np.linalg.norm(q)
    if q[3] < 0:
        q = -q
    return [float(v) for v in q]


def slerp_mat(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    """Rotation part-way from a to b."""
    r = a.T @ b
    ang = np.arccos(np.clip((np.trace(r) - 1.0) / 2.0, -1.0, 1.0))
    if ang < 1e-9:
        return a.copy()
    axis = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
    if np.linalg.norm(axis) < 1e-9:      # 180 degrees: any perpendicular axis
        w, v = np.linalg.eigh(r)
        axis = v[:, np.argmax(w)]
    return a @ axis_angle(axis, ang * t)


@dataclass
class Skeleton:
    names: List[str]
    parent: List[int]
    rest: np.ndarray                  # (J, 3) rest positions in the body frame
    kind: str = "generic"             # "humanoid" (VRM normalised names) or "generic" (rig bone names)
    extra: Dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.index = {n: i for i, n in enumerate(self.names)}
        depth = []
        for i in range(len(self.names)):
            d, k = 0, i
            while self.parent[k] >= 0:
                k = self.parent[k]
                d += 1
            depth.append(d)
        self.order = sorted(range(len(self.names)), key=lambda i: depth[i])

    def children(self, i: int) -> List[int]:
        return [j for j, p in enumerate(self.parent) if p == i]

    def has(self, name: str) -> bool:
        return name in self.index

    def __getitem__(self, name: str) -> int:
        return self.index[name]

    def fk(self, W: np.ndarray, root: int, root_pos: np.ndarray) -> np.ndarray:
        """Joint positions for world rotations W (J,3,3) with joint `root` at `root_pos`."""
        pos = self.rest.copy()
        done = np.zeros(len(self.names), dtype=bool)
        for i in self.order:
            p = self.parent[i]
            if i == root:
                pos[i] = root_pos
            elif p >= 0 and done[p]:
                pos[i] = pos[p] + W[p] @ (self.rest[i] - self.rest[p])
            elif p >= 0:
                continue
            done[i] = True
        # anything above the root (a generic rig's armature joints) hangs off the root unrotated
        for i in self.order:
            if not done[i]:
                pos[i] = self.rest[i] + (root_pos - self.rest[root])
        return pos


def humanoid_from_bundle(bundle_dir: str) -> Skeleton:
    """The normalised humanoid skeleton of a compiled character bundle (VRM: already +Z facing)."""
    rig = json.load(open(os.path.join(bundle_dir, "lumina_rig.json")))
    g = Gltf.load(os.path.join(bundle_dir, rig.get("model_file", "model.glb")))
    world = g.node_world_matrices()
    node_of = {n.get("name"): i for i, n in enumerate(g.doc["nodes"])}
    parent_node = {}
    for i, n in enumerate(g.doc["nodes"]):
        for c in n.get("children", []):
            parent_node[c] = i
    hb = rig["humanoid_bones"]
    bones = {}
    for key, node_name in hb.items():
        if key == "fingers" or node_name not in node_of:
            continue
        bones[key[0].lower() + key[1:]] = node_of[node_name]
    by_node = {v: k for k, v in bones.items()}
    names = sorted(bones, key=lambda b: _depth(bones[b], parent_node))
    parent = []
    for b in names:
        k = parent_node.get(bones[b])
        while k is not None and k not in by_node:
            k = parent_node.get(k)
        parent.append(names.index(by_node[k]) if k is not None else -1)
    rest = np.array([world[bones[b]][:3, 3] for b in names], dtype=np.float64) * float(rig.get("scale", 1.0))
    extra: Dict[str, object] = {}
    fingers = hb.get("fingers", {})
    for side in ("left", "right"):
        prox = fingers.get(side, {}).get("MiddleProximal")
        hand = side + "Hand"
        if prox in node_of and hand in bones:
            extra["palm_" + side] = (world[node_of[prox]][:3, 3] * float(rig.get("scale", 1.0)) - rest[names.index(hand)]) * 0.75
    return Skeleton(names, parent, rest, "humanoid", extra)


def _depth(node: int, parent_node: Dict[int, int]) -> int:
    d = 0
    while node in parent_node:
        node = parent_node[node]
        d += 1
    return d


def generic_from_gltf(path: str, skin: int = 0) -> Skeleton:
    """Every joint of a glTF skin with its rest position in glTF world space (not yet body-aligned)."""
    g = Gltf.load(path)
    world = g.node_world_matrices()
    joints = g.doc["skins"][skin]["joints"]
    parent_node = {}
    for i, n in enumerate(g.doc["nodes"]):
        for c in n.get("children", []):
            parent_node[c] = i
    js = set(joints)
    names = [g.doc["nodes"][j].get("name", "joint%d" % j) for j in joints]
    parent = []
    for j in joints:
        k = parent_node.get(j)
        while k is not None and k not in js:
            k = parent_node.get(k)
        parent.append(joints.index(k) if k is not None else -1)
    rest = np.array([world[j][:3, 3] for j in joints], dtype=np.float64)
    return Skeleton(names, parent, rest, "generic", {"source": os.path.basename(path)})


def aligned(sk: Skeleton, R: np.ndarray, origin: np.ndarray) -> Skeleton:
    """The skeleton rotated by R about `origin` (into the body frame)."""
    rest = (sk.rest - origin) @ R.T + origin
    out = Skeleton(list(sk.names), list(sk.parent), rest, sk.kind, dict(sk.extra))
    out.extra["body_rotation"] = R.tolist()
    return out
