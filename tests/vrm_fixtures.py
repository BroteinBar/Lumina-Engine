# SPDX-License-Identifier: MPL-2.0
"""Synthetic VRM 1.0 / 0.x humanoids for the compiler tests.

A small but complete avatar: a bone hierarchy with every required VRM bone plus fingers and a
two-joint hair spring; a face hemisphere with a nose and two morph targets on an atlased texture;
eye quads; a hair cap that reaches down over the forehead (so the hair_front split has bangs to
find); hard-edged (split-normal) body and clothing boxes. VRM 0.x fixtures are authored facing -Z
like real 0.x exports, so the compiler's facing normalisation is exercised.
"""
from __future__ import annotations

import io
import os
from typing import List, Tuple

import numpy as np
from PIL import Image

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder

# name -> (parent, world position) ; +Z facing, character's left is +X
BONES: List[Tuple[str, str, Tuple[float, float, float]]] = [
    ("hips", "", (0.0, 0.95, 0.0)),
    ("spine", "hips", (0.0, 1.05, 0.0)),
    ("chest", "spine", (0.0, 1.20, 0.0)),
    ("neck", "chest", (0.0, 1.40, 0.0)),
    ("head", "neck", (0.0, 1.50, 0.0)),
    ("hair_1", "head", (0.0, 1.70, -0.06)),
    ("hair_2", "hair_1", (0.0, 1.58, -0.14)),
]
for side, sx in (("left", 1.0), ("right", -1.0)):
    BONES += [
        (side + "Shoulder", "chest", (0.05 * sx, 1.35, 0.0)),
        (side + "UpperArm", side + "Shoulder", (0.15 * sx, 1.35, 0.0)),
        (side + "LowerArm", side + "UpperArm", (0.42 * sx, 1.35, 0.0)),
        (side + "Hand", side + "LowerArm", (0.66 * sx, 1.35, 0.0)),
        (side + "IndexProximal", side + "Hand", (0.74 * sx, 1.35, 0.02)),
        (side + "IndexIntermediate", side + "IndexProximal", (0.77 * sx, 1.35, 0.02)),
        (side + "IndexDistal", side + "IndexIntermediate", (0.79 * sx, 1.35, 0.02)),
        (side + "ThumbMetacarpal", side + "Hand", (0.68 * sx, 1.34, 0.04)),
        (side + "UpperLeg", "hips", (0.09 * sx, 0.90, 0.0)),
        (side + "LowerLeg", side + "UpperLeg", (0.09 * sx, 0.50, 0.0)),
        (side + "Foot", side + "LowerLeg", (0.09 * sx, 0.08, 0.0)),
    ]
NON_HUMANOID = {"hair_1", "hair_2"}
HEAD_CENTER = np.array([0.0, 1.57, 0.0])


def _box(center, half, bone: int):
    """Hard-edged box: 24 split vertices, normals per face."""
    c = np.asarray(center, dtype=np.float64)
    h = np.asarray(half, dtype=np.float64)
    pos, nrm, uv, tris = [], [], [], []
    faces = [((0, 1, 2), 1), ((0, 1, 2), -1), ((1, 2, 0), 1), ((1, 2, 0), -1), ((2, 0, 1), 1), ((2, 0, 1), -1)]
    for (a, b, n_axis), sgn in faces:
        base = len(pos)
        for i, (du, dv) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
            p = np.zeros(3)
            p[n_axis] = sgn
            p[a] = du
            p[b] = dv
            pos.append(c + p * h)
            n = np.zeros(3)
            n[n_axis] = sgn
            nrm.append(n)
            uv.append([0.25 + 0.2 * (du + 1) + 0.05 * n_axis, 0.25 + 0.2 * (dv + 1)])
        q = [base, base + 1, base + 2, base + 3]
        # outward winding: (a x b) == n_axis direction for sgn > 0
        if sgn > 0:
            tris += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
        else:
            tris += [[q[0], q[2], q[1]], [q[0], q[3], q[2]]]
    n_v = len(pos)
    return np.array(pos), np.array(nrm), np.array(uv), np.array(tris), np.full(n_v, bone)


def _sphere(center, radius, lat0, lat1, rings, segs, bone_fn, uv_rect=(0.0, 0.0, 1.0, 1.0), z_min=None):
    """Smooth lat/long patch; lat measured from +Y (0) to -Y (pi)."""
    c = np.asarray(center, dtype=np.float64)
    pos, nrm, uv = [], [], []
    for i in range(rings + 1):
        lat = lat0 + (lat1 - lat0) * i / rings
        for j in range(segs + 1):
            lon = -np.pi / 2 + np.pi * j / segs if z_min is not None else 2 * np.pi * j / segs
            d = np.array([np.sin(lat) * np.sin(lon), np.cos(lat), np.sin(lat) * np.cos(lon)])
            pos.append(c + d * radius)
            nrm.append(d)
            u0, v0, w, h = uv_rect
            uv.append([u0 + w * j / segs, v0 + h * i / rings])
    tris = []
    for i in range(rings):
        for j in range(segs):
            a = i * (segs + 1) + j
            b = a + 1
            cc = a + segs + 1
            d = cc + 1
            tris += [[a, cc, b], [b, cc, d]]
    pos = np.array(pos)
    return pos, np.array(nrm), np.array(uv), np.array(tris), np.array([bone_fn(p) for p in pos])


def _merge(parts):
    pos, nrm, uv, tris, bones = [], [], [], [], []
    off = 0
    for p, n, u, t, b in parts:
        pos.append(p)
        nrm.append(n)
        uv.append(u)
        tris.append(t + off)
        bones.append(b)
        off += len(p)
    return np.concatenate(pos), np.concatenate(nrm), np.concatenate(uv), np.concatenate(tris), np.concatenate(bones)


def _png(color) -> bytes:
    img = Image.new("RGBA", (8, 8), tuple(int(c * 255) for c in color))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_vrm(version: int = 1) -> bytes:
    names = [b[0] for b in BONES]
    index = {n: i + 1 for i, n in enumerate(names)}           # node 0 = Armature root
    world = {n: np.array(p) for n, _parent, p in BONES}
    flip = version == 0
    fv = (lambda a: a * np.array([-1.0, 1.0, -1.0])) if flip else (lambda a: a)

    nodes = [{"name": "Armature", "children": [index["hips"]]}]
    for name, parent, p in BONES:
        local = np.array(p) - (world[parent] if parent else np.zeros(3))
        node = {"name": "J_" + name if name not in NON_HUMANOID else "J_Sec_" + name, "translation": [float(v) for v in fv(local)]}
        kids = [index[c] for c, par, _ in BONES if par == name]
        if kids:
            node["children"] = kids
        nodes.append(node)
    joint_nodes = [index[n] for n in names]
    joint_of = {n: k for k, n in enumerate(names)}

    head_j = joint_of["head"]
    hair_j = joint_of["hair_1"]

    body = _merge([
        _box((0, 1.12, 0), (0.12, 0.18, 0.08), joint_of["chest"]),
        _box((0.28, 1.35, 0), (0.12, 0.035, 0.035), joint_of["leftUpperArm"]),
        _box((-0.28, 1.35, 0), (0.12, 0.035, 0.035), joint_of["rightUpperArm"]),
        _box((0.54, 1.35, 0), (0.11, 0.03, 0.03), joint_of["leftLowerArm"]),
        _box((-0.54, 1.35, 0), (0.11, 0.03, 0.03), joint_of["rightLowerArm"]),
        _box((0.70, 1.35, 0), (0.04, 0.012, 0.03), joint_of["leftHand"]),
        _box((-0.70, 1.35, 0), (0.04, 0.012, 0.03), joint_of["rightHand"]),
        _box((0.76, 1.35, 0.02), (0.02, 0.008, 0.008), joint_of["leftIndexProximal"]),
        _box((-0.76, 1.35, 0.02), (0.02, 0.008, 0.008), joint_of["rightIndexProximal"]),
        _box((0.09, 0.7, 0), (0.05, 0.2, 0.05), joint_of["leftUpperLeg"]),
        _box((-0.09, 0.7, 0), (0.05, 0.2, 0.05), joint_of["rightUpperLeg"]),
        _box((0.09, 0.3, 0), (0.04, 0.2, 0.04), joint_of["leftLowerLeg"]),
        _box((-0.09, 0.3, 0), (0.04, 0.2, 0.04), joint_of["rightLowerLeg"]),
    ])
    cloth = _box((0, 1.2, 0), (0.13, 0.12, 0.09), joint_of["chest"])
    face = _sphere(HEAD_CENTER, 0.1, 0.25, 2.2, 10, 12, lambda p: head_j, uv_rect=(0.25, 0.25, 0.5, 0.5), z_min=0.0)
    fpos = face[0].copy()
    # nose: push the vertices nearest the front centre forward
    nose = np.linalg.norm(fpos - (HEAD_CENTER + np.array([0, -0.02, 0.1])), axis=1) < 0.035
    fpos[nose] += np.array([0, 0, 0.015])
    face = (fpos,) + face[1:]
    eyes = _merge([_box((0.035, 1.58, 0.095), (0.015, 0.01, 0.003), head_j), _box((-0.035, 1.58, 0.095), (0.015, 0.01, 0.003), head_j)])
    hair = _sphere(HEAD_CENTER, 0.115, 0.0, 1.75, 8, 16, lambda p: hair_j if p[2] < -0.05 and p[1] < 1.6 else head_j)

    def skin_attrs(part):
        n = len(part[0])
        j = np.zeros((n, 4), dtype=np.uint16)
        j[:, 0] = part[4]
        w = np.zeros((n, 4), dtype=np.float32)
        w[:, 0] = 1.0
        return j, w

    b = GlbBuilder()

    def prim(part, material, targets=None):
        pos, nrm, uv, tris, _bones = part
        j, w = skin_attrs(part)
        attrs = {
            "POSITION": b.add_accessor(fv(pos).astype(np.float32), ARRAY_BUFFER, with_bounds=True),
            "NORMAL": b.add_accessor(fv(nrm).astype(np.float32), ARRAY_BUFFER),
            "TEXCOORD_0": b.add_accessor(uv.astype(np.float32), ARRAY_BUFFER),
            "JOINTS_0": b.add_accessor(j, ARRAY_BUFFER),
            "WEIGHTS_0": b.add_accessor(w, ARRAY_BUFFER),
        }
        p = {"attributes": attrs, "indices": b.add_accessor(tris.reshape(-1).astype(np.uint16), ELEMENT_ARRAY_BUFFER),
             "material": material, "mode": 4}
        if targets:
            p["targets"] = [{"POSITION": b.add_accessor(fv(t).astype(np.float32), ARRAY_BUFFER, with_bounds=True)} for t in targets]
        return p

    n_face = len(face[0])
    blink = np.zeros((n_face, 3))
    upper = face[0][:, 1] > 1.57
    blink[upper, 1] = -0.01
    smile = np.zeros((n_face, 3))
    smile[face[0][:, 1] < 1.55, 1] = 0.005

    meshes = [
        {"name": "Body", "primitives": [prim(body, 0), prim(cloth, 1)]},
        {"name": "Face", "primitives": [prim(face, 2, [blink, smile]), prim(eyes, 3, [np.zeros((len(eyes[0]), 3))] * 2)],
         "extras": {"targetNames": ["Fcl_EYE_Close", "Fcl_ALL_Joy"]}},
        {"name": "Hair", "primitives": [prim(hair, 4)]},
    ]
    root_children = [0]
    for mi, m in enumerate(meshes):
        nodes.append({"name": m["name"], "mesh": mi, "skin": 0})
        root_children.append(len(nodes) - 1)
    face_node = len(nodes) - 2

    ibm = []
    for n in names:
        m = np.eye(4)
        m[:3, 3] = -fv(world[n])
        ibm.append(m.T.reshape(16))
    skins = [{"joints": joint_nodes, "inverseBindMatrices": b.add_accessor(np.array(ibm, dtype=np.float32), None, type_override="MAT4"),
              "skeleton": index["hips"]}]
    tex_view = b.add_bytes(_png((1.0, 0.85, 0.78, 1.0)))
    materials = [
        {"name": "Body_00_SKIN", "pbrMetallicRoughness": {"baseColorFactor": [1.0, 0.86, 0.8, 1.0]}},
        {"name": "Tops_01_CLOTH", "pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.25, 0.6, 1.0]}, "doubleSided": True},
        {"name": "Face_00_SKIN", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}},
        {"name": "EyeIris_00_EYE", "pbrMetallicRoughness": {"baseColorFactor": [0.3, 0.5, 0.9, 1.0]}, "alphaMode": "MASK", "alphaCutoff": 0.4},
        {"name": "Hair_00_HAIR", "pbrMetallicRoughness": {"baseColorFactor": [0.35, 0.22, 0.18, 1.0]}},
    ]
    doc = {
        "asset": {"version": "2.0", "generator": "lumina test fixture"},
        "scene": 0, "scenes": [{"nodes": root_children}],
        "nodes": nodes, "meshes": meshes, "skins": skins, "materials": materials,
        "textures": [{"source": 0, "sampler": 0}], "samplers": [{}],
        "images": [{"name": "face_tex", "mimeType": "image/png", "bufferView": tex_view}],
    }
    human = {n: index[n] for n in names if n not in NON_HUMANOID}
    if version == 1:
        doc["extensionsUsed"] = ["VRMC_vrm", "VRMC_springBone"]
        doc["extensions"] = {
            "VRMC_vrm": {
                "specVersion": "1.0",
                "meta": {"name": "Fixture", "authors": ["Lumina tests"], "licenseUrl": "https://creativecommons.org/publicdomain/zero/1.0/"},
                "humanoid": {"humanBones": {n: {"node": i} for n, i in human.items()}},
                "expressions": {"preset": {
                    "happy": {"morphTargetBinds": [{"node": face_node, "index": 1, "weight": 1.0}]},
                    "blink": {"morphTargetBinds": [{"node": face_node, "index": 0, "weight": 1.0}], "isBinary": False},
                    "aa": {"morphTargetBinds": []},
                }, "custom": {"Surprised": {"morphTargetBinds": [{"node": face_node, "index": 0, "weight": 0.5}]}}},
                "lookAt": {"type": "bone", "offsetFromHeadBone": [0.0, 0.08, 0.09]},
            },
            "VRMC_springBone": {
                "specVersion": "1.0",
                "colliders": [{"node": index["head"], "shape": {"sphere": {"offset": [0, 0.07, 0], "radius": 0.1}}}],
                "colliderGroups": [{"colliders": [0]}],
                "springs": [{"name": "hair", "colliderGroups": [0], "joints": [
                    {"node": index["hair_1"], "stiffness": 1.0, "dragForce": 0.4, "gravityPower": 0.2, "gravityDir": [0, -1, 0], "hitRadius": 0.02},
                    {"node": index["hair_2"], "stiffness": 1.0, "dragForce": 0.4, "gravityPower": 0.2, "gravityDir": [0, -1, 0], "hitRadius": 0.02}]}],
            },
        }
    else:
        rename = {"leftThumbMetacarpal": "leftThumbProximal", "rightThumbMetacarpal": "rightThumbProximal"}
        doc["extensionsUsed"] = ["VRM"]
        doc["extensions"] = {"VRM": {
            "exporterVersion": "fixture",
            "meta": {"title": "Fixture0", "author": "Lumina tests", "licenseName": "CC0"},
            "humanoid": {"humanBones": [{"bone": rename.get(n, n), "node": i} for n, i in human.items()]},
            "blendShapeMaster": {"blendShapeGroups": [
                {"name": "Joy", "presetName": "joy", "binds": [{"mesh": 1, "index": 1, "weight": 100}]},
                {"name": "Blink", "presetName": "blink", "binds": [{"mesh": 1, "index": 0, "weight": 100}]},
                {"name": "A", "presetName": "a", "binds": []},
            ]},
            "firstPerson": {"firstPersonBoneOffset": {"x": 0, "y": 0.08, "z": -0.09}, "lookAtTypeName": "BlendShape"},
            "secondaryAnimation": {
                "boneGroups": [{"comment": "hair", "stiffiness": 1.0, "gravityPower": 0.2, "gravityDir": {"x": 0, "y": -1, "z": 0},
                                "dragForce": 0.4, "center": -1, "hitRadius": 0.02, "bones": [index["hair_1"]], "colliderGroups": [0]}],
                "colliderGroups": [{"node": index["head"], "colliders": [{"offset": {"x": 0, "y": 0.07, "z": 0}, "radius": 0.1}]}],
            },
        }}
    return b.finish(doc)


CHARACTER_YAML = """version: 1
id: fixture
display_name: Fixture
source: ../../raw/fixture.vrm
license: CC0-1.0
output: ../compiled/characters/fixture
scale: 1.0
default_skin: default
skins:
  default: skins/default.yaml
  alt: skins/alt.yaml
material_profiles:
  - match: "(?i)face"
    profile: face
  - match: "(?i)eye(?!brow|lash)|iris"
    profile: eye
  - match: "(?i)hair"
    profile: hair
  - match: "(?i)body|skin"
    profile: skin
  - match: "(?i)cloth|tops"
    profile: cloth
bake:
  face_sdf: true
  inner_ink: true
  smooth_normals: true
  outline_width: 1.0
"""

SKIN_DEFAULT = "version: 1\nid: default\ntype: palette\ndisplay_name: Default\nmaterial_overrides: {}\n"
SKIN_ALT = """version: 1
id: alt
type: palette
display_name: Alt
material_overrides:
  "profile:hair":
    albedo_color: [0.8, 0.8, 0.9, 1.0]
    shadow_color: [0.4, 0.4, 0.6, 1.0]
  Tops_01_CLOTH:
    albedo_color: [0.6, 0.05, 0.1, 1.0]
"""


def write_character_tree(root: str, version: int = 1) -> str:
    """samples-like tree under `root`; returns the character.yaml path."""
    char_dir = os.path.join(root, "characters", "fixture")
    os.makedirs(os.path.join(char_dir, "skins"), exist_ok=True)
    os.makedirs(os.path.join(root, "raw"), exist_ok=True)
    with open(os.path.join(root, "raw", "fixture.vrm"), "wb") as fh:
        fh.write(build_vrm(version))
    with open(os.path.join(char_dir, "character.yaml"), "w") as fh:
        fh.write(CHARACTER_YAML)
    with open(os.path.join(char_dir, "skins", "default.yaml"), "w") as fh:
        fh.write(SKIN_DEFAULT)
    with open(os.path.join(char_dir, "skins", "alt.yaml"), "w") as fh:
        fh.write(SKIN_ALT)
    return os.path.join(char_dir, "character.yaml")


WEAPON_YAML = """version: 1
id: test_blade
display_name: Test Blade
archetype: 2h_greatsword
source: ../../raw/test_blade.glb
output: ../compiled/weapons/test_blade
finger_preset: greatsword_grip
default_grip_mode: two_handed
sockets:
  primary_grip: {pos: [0.0, 0.0, 0.0], rot_deg: [0.0, 0.0, 0.0]}
  secondary_grip: {pos: [0.0, -0.22, 0.0]}
  blade_base: {pos: [0.0, 0.2, 0.0]}
  blade_tip: {pos: [0.0, 1.55, 0.0]}
trail: {color: [1.0, 0.5, 0.5, 1.0], width: 0.5}
"""


def write_weapon_tree(root: str) -> str:
    from lumina_compiler.sample_props import build_weapon_glb
    wdir = os.path.join(root, "weapons", "test_blade")
    os.makedirs(wdir, exist_ok=True)
    os.makedirs(os.path.join(root, "raw"), exist_ok=True)
    with open(os.path.join(root, "raw", "test_blade.glb"), "wb") as fh:
        fh.write(build_weapon_glb("anime_greatsword_2h"))
    with open(os.path.join(wdir, "weapon.yaml"), "w") as fh:
        fh.write(WEAPON_YAML)
    return os.path.join(wdir, "weapon.yaml")
