# SPDX-License-Identifier: MPL-2.0
"""VRM 1.0 (VRMC_vrm / VRMC_springBone) and VRM 0.x (VRM) extension parsing.

Everything the runtime needs from the VRM extensions is lifted into a plain dictionary here and
later written to lumina_rig.json, so the runtime loads a standard glTF and never needs a VRM plugin.

VRM 0.x models face -Z; VRM 1.0 and the whole Lumina runtime assume +Z. `normalize_vrm0_facing`
rotates a 0.x document 180 degrees about Y in place (geometry, nodes, skins, morphs, collider
offsets) so both versions come out of the compiler in the same space.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from .gltf_io import Gltf, GltfError

# VRM humanoid bone names (VRM 1.0 spelling). Fingers are handled separately.
BODY_BONES = [
    "hips", "spine", "chest", "upperChest", "neck", "head", "leftEye", "rightEye", "jaw",
    "leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand",
    "rightShoulder", "rightUpperArm", "rightLowerArm", "rightHand",
    "leftUpperLeg", "leftLowerLeg", "leftFoot", "leftToes",
    "rightUpperLeg", "rightLowerLeg", "rightFoot", "rightToes",
]
FINGER_JOINTS = [
    "ThumbMetacarpal", "ThumbProximal", "ThumbDistal",
    "IndexProximal", "IndexIntermediate", "IndexDistal",
    "MiddleProximal", "MiddleIntermediate", "MiddleDistal",
    "RingProximal", "RingIntermediate", "RingDistal",
    "LittleProximal", "LittleIntermediate", "LittleDistal",
]
REQUIRED_BONES = [
    "hips", "spine", "head", "leftUpperArm", "leftLowerArm", "leftHand", "rightUpperArm",
    "rightLowerArm", "rightHand", "leftUpperLeg", "leftLowerLeg", "leftFoot", "rightUpperLeg",
    "rightLowerLeg", "rightFoot",
]
# VRM 0.x thumb naming shifted by one joint in 1.0.
VRM0_BONE_RENAMES = {
    "leftThumbProximal": "leftThumbMetacarpal", "leftThumbIntermediate": "leftThumbProximal",
    "rightThumbProximal": "rightThumbMetacarpal", "rightThumbIntermediate": "rightThumbProximal",
}
EXPRESSIONS = ["neutral", "angry", "happy", "sad", "surprised", "relaxed", "blink",
               "aa", "ih", "ou", "ee", "oh"]
EXTRA_EXPRESSIONS = ["blinkLeft", "blinkRight", "lookUp", "lookDown", "lookLeft", "lookRight"]
VRM0_PRESETS = {
    "neutral": "neutral", "a": "aa", "i": "ih", "u": "ou", "e": "ee", "o": "oh",
    "blink": "blink", "joy": "happy", "angry": "angry", "sorrow": "sad", "fun": "relaxed",
    "blink_l": "blinkLeft", "blink_r": "blinkRight", "lookup": "lookUp", "lookdown": "lookDown",
    "lookleft": "lookLeft", "lookright": "lookRight", "surprised": "surprised",
}


class VrmError(GltfError):
    pass


def canonical_name(vrm_name: str) -> str:
    """VRM camelCase bone name -> Godot SkeletonProfileHumanoid PascalCase name."""
    return vrm_name[:1].upper() + vrm_name[1:]


def detect_version(g: Gltf) -> int:
    ext = g.doc.get("extensions", {})
    if "VRMC_vrm" in ext:
        return 1
    if "VRM" in ext:
        return 0
    raise VrmError("no VRMC_vrm (1.0) or VRM (0.x) extension found")


def parse_vrm(g: Gltf) -> Dict[str, Any]:
    """Returns {version, meta, humanoid: {vrm_name: node}, expressions, look_at, springs, colliders}.

    Node references stay as glTF node indices; the compiler turns them into names after renaming."""
    version = detect_version(g)
    out = _parse_vrm1(g) if version == 1 else _parse_vrm0(g)
    out["version"] = version
    missing = [b for b in REQUIRED_BONES if b not in out["humanoid"]]
    if missing:
        raise VrmError("VRM humanoid is missing required bones: %s" % ", ".join(missing))
    return out


# ----------------------------------------------------------------------------------- VRM 1.0

def _parse_vrm1(g: Gltf) -> Dict[str, Any]:
    ext = g.doc["extensions"]["VRMC_vrm"]
    humanoid = {name: int(v["node"]) for name, v in ext.get("humanoid", {}).get("humanBones", {}).items()}
    meta = dict(ext.get("meta", {}))
    meta.pop("thumbnailImage", None)
    expressions: Dict[str, List[Dict[str, Any]]] = {}
    flags: Dict[str, Dict[str, Any]] = {}
    uv_binds: Dict[str, List[Dict[str, Any]]] = {}
    groups = dict(ext.get("expressions", {}).get("preset", {}))
    custom = ext.get("expressions", {}).get("custom", {})
    for name in EXPRESSIONS + EXTRA_EXPRESSIONS:
        src = groups.get(name)
        if src is None:
            src = _find_custom(custom, name)
        if src is None:
            if name in EXPRESSIONS:
                expressions[name] = []
            continue
        expressions[name] = [{"node": int(b["node"]), "index": int(b["index"]), "weight": float(b.get("weight", 1.0))}
                             for b in src.get("morphTargetBinds", [])]
        flags[name] = {"is_binary": bool(src.get("isBinary", False)),
                       "override_blink": src.get("overrideBlink", "none"),
                       "override_mouth": src.get("overrideMouth", "none")}
        tb = src.get("textureTransformBinds", [])
        if tb:
            uv_binds[name] = [{"material": int(b["material"]), "offset": list(b.get("offset", [0, 0])),
                               "scale": list(b.get("scale", [1, 1]))} for b in tb]
    la = ext.get("lookAt", {})
    look_at = {"type": la.get("type", "bone"), "offset_from_head": list(la.get("offsetFromHeadBone", [0, 0.06, 0.08]))}

    springs: List[Dict[str, Any]] = []
    colliders: List[Dict[str, Any]] = []
    sb = g.doc["extensions"].get("VRMC_springBone")
    if sb:
        for c in sb.get("colliders", []):
            shape = c.get("shape", {})
            if "sphere" in shape:
                s = shape["sphere"]
                colliders.append({"node": int(c["node"]), "shape": "sphere", "offset": list(s.get("offset", [0, 0, 0])),
                                  "radius": float(s.get("radius", 0.0)), "tail": None})
            elif "capsule" in shape:
                s = shape["capsule"]
                colliders.append({"node": int(c["node"]), "shape": "capsule", "offset": list(s.get("offset", [0, 0, 0])),
                                  "radius": float(s.get("radius", 0.0)), "tail": list(s.get("tail", [0, 0, 0]))})
        cgroups = [list(cg.get("colliders", [])) for cg in sb.get("colliderGroups", [])]
        for i, spring in enumerate(sb.get("springs", [])):
            joints = spring.get("joints", [])
            if not joints:
                continue
            col_idx: List[int] = []
            for gi in spring.get("colliderGroups", []):
                for ci in cgroups[gi] if gi < len(cgroups) else []:
                    if ci not in col_idx:
                        col_idx.append(ci)
            springs.append({
                "name": spring.get("name") or "spring_%d" % i,
                "joints": [int(j["node"]) for j in joints],
                "joint_settings": [{
                    "stiffness": float(j.get("stiffness", 1.0)),
                    "drag": float(j.get("dragForce", 0.5)),
                    "gravity_power": float(j.get("gravityPower", 0.0)),
                    "gravity_dir": list(j.get("gravityDir", [0, -1, 0])),
                    "hit_radius": float(j.get("hitRadius", 0.0)),
                } for j in joints],
                "colliders": col_idx,
            })
    constraints: List[Dict[str, Any]] = []
    for i, node in enumerate(g.doc.get("nodes", [])):
        c = node.get("extensions", {}).get("VRMC_node_constraint", {}).get("constraint", {})
        for kind in ("rotation", "roll", "aim"):
            if kind in c:
                spec = c[kind]
                constraints.append({"node": i, "source": int(spec["source"]), "type": kind,
                                    "weight": float(spec.get("weight", 1.0)),
                                    "axis": spec.get("rollAxis") or spec.get("aimAxis")})
    return {"meta": meta, "humanoid": humanoid, "expressions": expressions, "expression_flags": flags,
            "expression_uv_binds": uv_binds, "look_at": look_at, "springs": springs, "colliders": colliders,
            "constraints": constraints}


def _find_custom(custom: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    for key in sorted(custom):
        if key.lower() == name.lower():
            return custom[key]
    return None


# ----------------------------------------------------------------------------------- VRM 0.x

def _parse_vrm0(g: Gltf) -> Dict[str, Any]:
    ext = g.doc["extensions"]["VRM"]
    humanoid: Dict[str, int] = {}
    for hb in ext.get("humanoid", {}).get("humanBones", []):
        name = VRM0_BONE_RENAMES.get(hb["bone"], hb["bone"])
        if hb.get("node", -1) >= 0:
            humanoid[name] = int(hb["node"])
    meta = dict(ext.get("meta", {}))
    meta.pop("texture", None)
    mesh_nodes = _mesh_to_nodes(g)
    expressions: Dict[str, List[Dict[str, Any]]] = {n: [] for n in EXPRESSIONS}
    flags: Dict[str, Dict[str, Any]] = {}
    for grp in ext.get("blendShapeMaster", {}).get("blendShapeGroups", []):
        preset = (grp.get("presetName") or "unknown").lower()
        name = VRM0_PRESETS.get(preset)
        if name is None and preset == "unknown":
            name = VRM0_PRESETS.get((grp.get("name") or "").lower())
        if name is None:
            continue
        binds = []
        for b in grp.get("binds", []):
            for node in mesh_nodes.get(int(b["mesh"]), []):
                binds.append({"node": node, "index": int(b["index"]), "weight": float(b.get("weight", 100.0)) / 100.0})
        expressions[name] = binds
        flags[name] = {"is_binary": bool(grp.get("isBinary", False)), "override_blink": "none", "override_mouth": "none"}
    fp = ext.get("firstPerson", {})
    off = fp.get("firstPersonBoneOffset", {"x": 0, "y": 0.06, "z": 0})
    look_type = (fp.get("lookAtTypeName") or "Bone").lower()
    look_at = {"type": "expression" if look_type == "blendshape" else "bone",
               "offset_from_head": [float(off.get("x", 0)), float(off.get("y", 0)), float(off.get("z", 0))]}

    colliders: List[Dict[str, Any]] = []
    group_cols: List[List[int]] = []
    sa = ext.get("secondaryAnimation", {})
    for cg in sa.get("colliderGroups", []):
        ids = []
        for c in cg.get("colliders", []):
            o = c.get("offset", {"x": 0, "y": 0, "z": 0})
            colliders.append({"node": int(cg["node"]), "shape": "sphere",
                              "offset": [float(o.get("x", 0)), float(o.get("y", 0)), float(o.get("z", 0))],
                              "radius": float(c.get("radius", 0.0)), "tail": None})
            ids.append(len(colliders) - 1)
        group_cols.append(ids)
    springs: List[Dict[str, Any]] = []
    nodes = g.doc.get("nodes", [])
    for gi, grp in enumerate(sa.get("boneGroups", [])):
        col_idx: List[int] = []
        for cgi in grp.get("colliderGroups", []):
            for ci in group_cols[cgi] if cgi < len(group_cols) else []:
                if ci not in col_idx:
                    col_idx.append(ci)
        gdir = grp.get("gravityDir", {"x": 0, "y": -1, "z": 0})
        setting = {"stiffness": float(grp.get("stiffiness", grp.get("stiffness", 1.0))),
                   "drag": float(grp.get("dragForce", 0.4)),
                   "gravity_power": float(grp.get("gravityPower", 0.0)),
                   "gravity_dir": [float(gdir.get("x", 0)), float(gdir.get("y", -1)), float(gdir.get("z", 0))],
                   "hit_radius": float(grp.get("hitRadius", 0.02))}
        for ri, root in enumerate(grp.get("bones", [])):
            chain = [int(root)]
            cur = int(root)
            while nodes[cur].get("children"):
                cur = int(nodes[cur]["children"][0])
                chain.append(cur)
            springs.append({"name": (grp.get("comment") or "group_%d" % gi) + "_%d" % ri, "joints": chain,
                            "joint_settings": [dict(setting) for _ in chain], "colliders": col_idx})
    return {"meta": meta, "humanoid": humanoid, "expressions": expressions, "expression_flags": flags,
            "expression_uv_binds": {}, "look_at": look_at, "springs": springs, "colliders": colliders,
            "constraints": []}


def _mesh_to_nodes(g: Gltf) -> Dict[int, List[int]]:
    out: Dict[int, List[int]] = {}
    for i, node in enumerate(g.doc.get("nodes", [])):
        if "mesh" in node:
            out.setdefault(int(node["mesh"]), []).append(i)
    return out


# --------------------------------------------------------------------- VRM 0.x -> +Z facing



def flip_vectors(arr: np.ndarray) -> np.ndarray:
    out = np.array(arr, dtype=np.float64, copy=True)
    out[:, 0] *= -1.0
    out[:, 2] *= -1.0
    return out


def flip_matrix(m: np.ndarray) -> np.ndarray:
    r = np.diag([-1.0, 1.0, -1.0, 1.0])
    return r @ m @ r


def normalize_vrm0_nodes(doc: Dict[str, Any], parsed: Dict[str, Any]) -> None:
    """Rotate node transforms, spring gravity and collider/look-at offsets by 180 deg about Y.

    Each node's local transform L becomes R L R (R = diag(-1,1,-1)): translations and rotation
    axes flip in x/z, so world transforms become R W R and every mesh vertex must become R v —
    the compiler flips vertex arrays and inverse bind matrices with `flip_vectors`/`flip_matrix`."""
    for node in doc.get("nodes", []):
        if "matrix" in node:
            m = np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
            node["matrix"] = [float(v) for v in flip_matrix(m).T.reshape(-1)]
            continue
        if "translation" in node:
            t = node["translation"]
            node["translation"] = [-float(t[0]), float(t[1]), -float(t[2])]
        if "rotation" in node:
            q = node["rotation"]
            node["rotation"] = [-float(q[0]), float(q[1]), -float(q[2]), float(q[3])]
    for c in parsed["colliders"]:
        c["offset"] = [-c["offset"][0], c["offset"][1], -c["offset"][2]]
        if c.get("tail"):
            c["tail"] = [-c["tail"][0], c["tail"][1], -c["tail"][2]]
    for s in parsed["springs"]:
        for js in s["joint_settings"]:
            d = js["gravity_dir"]
            js["gravity_dir"] = [-d[0], d[1], -d[2]]
    off = parsed["look_at"]["offset_from_head"]
    parsed["look_at"]["offset_from_head"] = [-off[0], off[1], -off[2]]


def humanoid_to_rig(humanoid_names: Dict[str, str]) -> Dict[str, Any]:
    """{vrm_name: node_name} -> lumina_rig.json humanoid_bones (PascalCase + nested fingers)."""
    out: Dict[str, Any] = {}
    for vrm_name in BODY_BONES:
        if vrm_name in humanoid_names:
            out[canonical_name(vrm_name)] = humanoid_names[vrm_name]
    fingers: Dict[str, Dict[str, str]] = {"left": {}, "right": {}}
    for side in ("left", "right"):
        for joint in FINGER_JOINTS:
            key = side + joint
            if key in humanoid_names:
                fingers[side][joint] = humanoid_names[key]
    out["fingers"] = fingers
    return out
