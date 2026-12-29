# SPDX-License-Identifier: MPL-2.0
"""import-model: other people's skeletons, drawn here in a few boxes, in the ways their programs write them."""
import json
import re

import numpy as np
import pytest

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, Gltf, GlbBuilder
from lumina_compiler.model_import import import_model, tell
from lumina_compiler.schemas import ManifestError
from lumina_compiler.vrm_parser import REQUIRED_BONES, parse_vrm

ARM = 0.7071                                                   # arms hang at 45 degrees, as in an A-pose
PLACE = {"hips": (0, 1, 0), "spine": (0, 1.15, 0), "chest": (0, 1.3, 0), "neck": (0, 1.5, 0), "head": (0, 1.6, 0)}
UP = {"spine": "hips", "chest": "spine", "neck": "chest", "head": "neck"}
for side, x in (("left", 1), ("right", -1)):
    for b, up, at in (("Shoulder", "chest", (0.05, 1.45, 0)), ("UpperArm", "Shoulder", (0.18, 1.45, 0)), ("LowerArm", "UpperArm", (0.18 + 0.28 * ARM, 1.45 - 0.28 * ARM, 0)),
                      ("Hand", "LowerArm", (0.18 + 0.53 * ARM, 1.45 - 0.53 * ARM, 0)), ("UpperLeg", "hips", (0.1, 0.95, 0)), ("LowerLeg", "UpperLeg", (0.12, 0.5, 0)),
                      ("Foot", "LowerLeg", (0.14, 0.09, 0)), ("Toes", "Foot", (0.15, 0.02, 0.12))):
        PLACE[side + b], UP[side + b] = (x * at[0], at[1], at[2]), side + up if up[0].isupper() else up
MIXAMO = {"hips": "Hips", "spine": "Spine", "chest": "Spine1", "neck": "Neck", "head": "Head"}
UNREAL = {"hips": "pelvis", "spine": "spine_01", "chest": "spine_02", "neck": "neck_01", "head": "Head"}
for side in ("left", "right"):
    S, s = side.capitalize(), side[0]
    MIXAMO.update({side + a: S + b for a, b in (("Shoulder", "Shoulder"), ("UpperArm", "Arm"), ("LowerArm", "ForeArm"), ("Hand", "Hand"), ("UpperLeg", "UpLeg"), ("LowerLeg", "Leg"), ("Foot", "Foot"), ("Toes", "ToeBase"))})
    UNREAL.update({side + a: "%s_%s" % (b, s) for a, b in (("Shoulder", "clavicle"), ("UpperArm", "upperarm"), ("LowerArm", "lowerarm"), ("Hand", "hand"), ("UpperLeg", "thigh"), ("LowerLeg", "calf"), ("Foot", "foot"), ("Toes", "ball"))})
MIXAMO = {k: "mixamorig:" + v for k, v in MIXAMO.items()}
BLIND = {b: "joint%d" % i for i, b in enumerate(PLACE)}


def person(path, names, scale=1.0, turn=None, extra=None, loose_feet=False, clip=False):
    """A box around every joint, bound to it alone. `turn` lays the whole thing in another space, as the bind matrices of some programs do."""
    R = np.eye(3) if turn is None else np.asarray(turn, float)
    b, order = GlbBuilder(), list(PLACE)
    at = {j: np.asarray(PLACE[j], float) for j in order}
    pos, tri, ids = [], [], []
    cube = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * 0.03
    faces = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    for i, j in enumerate(order):
        tri.append(faces + len(cube) * i)
        pos.append(at[j] + cube)
        ids.append(np.tile([i, 0, 0, 0], (8, 1)))
    pos = np.concatenate(pos) @ R.T * scale
    nodes = []
    for j in order:
        up = UP.get(j) if not (loose_feet and j.endswith("Foot")) else None
        nodes.append({"name": names[j], "translation": [float(v) for v in R @ (at[j] - (at[up] if up else 0)) * scale], "children": [i for i, k in enumerate(order) if UP.get(k) == j and not (loose_feet and k.endswith("Foot"))]})
    for n in nodes:
        if not n["children"]:
            del n["children"]
    inv = np.tile(np.eye(4), (len(order), 1, 1))
    inv[:, :3, 3] = -np.array([R @ at[j] * scale for j in order])
    prim = {"attributes": {"POSITION": b.add_accessor(pos.astype(np.float32), ARRAY_BUFFER, with_bounds=True), "JOINTS_0": b.add_accessor(np.concatenate(ids).astype(np.uint16), ARRAY_BUFFER),
                           "WEIGHTS_0": b.add_accessor(np.tile([1, 0, 0, 0], (len(pos), 1)).astype(np.float32), ARRAY_BUFFER)}, "indices": b.add_accessor(np.concatenate(tri).reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER), "material": 0}
    doc = {"asset": {"version": "2.0"}, "scene": 0, "meshes": [{"name": "body", "primitives": [prim]}], "materials": [{"name": "Brown coat", "pbrMetallicRoughness": {"baseColorFactor": [0.3, 0.2, 0.1, 1]}}],
           "skins": [{"joints": list(range(len(order))), "inverseBindMatrices": b.add_accessor(inv.transpose(0, 2, 1).reshape(-1, 16).astype(np.float32), type_override="MAT4")}]}
    if clip:
        spin = np.array([[0, 0, 0, 1], [0, 0, 0.38268343, 0.92387953]], np.float32)
        doc["animations"] = [{"samplers": [{"input": b.add_accessor(np.array([0, 0.5], np.float32)), "output": b.add_accessor(spin)}], "channels": [{"sampler": 0, "target": {"node": order.index("leftUpperArm"), "path": "rotation"}}]}]
    doc["nodes"] = nodes + [{"name": "body", "mesh": 0, "skin": 0}] + (extra or [])
    doc["scenes"] = [{"nodes": [i for i in range(len(doc["nodes"])) if not any(i in n.get("children", []) for n in doc["nodes"])]}]
    path.write_bytes(b.finish(doc))
    return str(path)


def bring(tmp_path, model, **more):
    said = []
    rep = import_model(model, str(tmp_path / "out"), compile_=False, log=said.append, **more)
    g = Gltf.load(str(tmp_path / "out/body.vrm"))
    who = parse_vrm(g)["humanoid"]
    W = g.node_world_matrices()
    return rep, {b: W[j] for b, j in who.items()}, said, g


def test_what_a_name_says():
    for name, want in {"mixamorig:LeftUpLeg": ("left", "upleg"), "thigh_l": ("left", "thigh"), "DEF-upper_arm.R": ("right", "upperarm"), "Bip01 L Calf": ("left", "calf"), "upperarm.l": ("left", "upperarm"),
                       "J_Bip_C_Neck": ("", "neck"), "lShldrBend": ("left", "shldrbend"), "CC_Base_R_Thigh": ("right", "thigh"), "LowerLeg.L": ("left", "lowerleg"), "spine_01": ("", "spine")}.items():
        assert tell(name)[:2] == want, name


@pytest.mark.parametrize("names", [MIXAMO, UNREAL, BLIND], ids=["mixamo", "unreal", "no names"])
def test_every_way_of_naming_ends_in_the_same_t(tmp_path, names):
    rep, at, _, _ = bring(tmp_path, person(tmp_path / "m.glb", names))
    assert set(REQUIRED_BONES) <= set(at)
    for side, x in (("left", 1), ("right", -1)):
        arm = at[side + "Hand"][:3, 3] - at[side + "UpperArm"][:3, 3]
        assert np.allclose(arm / np.linalg.norm(arm), [x, 0, 0], atol=1e-4)
        leg = at[side + "Foot"][:3, 3] - at[side + "UpperLeg"][:3, 3]
        assert np.allclose(leg / np.linalg.norm(leg), [0, -1, 0], atol=1e-4)
    assert all(np.allclose(m[:3, :3], np.eye(3)) for m in at.values())                 # every bone rests unturned
    assert 40 < rep["turned_to_a_t"]["leftUpperArm"] < 50


def test_lying_down_in_centimetres_looking_backwards(tmp_path):
    lying = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]]) @ np.diag([-1, 1, -1])          # z up, looking the other way, 1 unit = 1 cm
    rep, at, _, g = bring(tmp_path, person(tmp_path / "m.glb", UNREAL, scale=100.0, turn=lying))
    assert "centimetres" in rep["scale"] and 1.4 < rep["height_m"] < 1.8
    assert at["head"][1, 3] > at["hips"][1, 3] and at["leftHand"][0, 3] > 0.5 and at["leftToes"][2, 3] > at["leftFoot"][2, 3]
    assert abs(g.read_accessor(g.doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"])[:, 1].min()) < 1e-4       # on the floor


def test_the_skin_goes_with_its_bones(tmp_path):
    _, at, _, g = bring(tmp_path, person(tmp_path / "m.glb", MIXAMO))
    p = g.doc["meshes"][0]["primitives"][0]["attributes"]
    pos, ids = g.read_accessor(p["POSITION"]), g.read_accessor(p["JOINTS_0"])[:, 0]
    W = g.node_world_matrices()
    for j in range(len(PLACE)):
        assert np.allclose(pos[ids == j].mean(0), W[j][:3, 3], atol=1e-4)


def test_feet_on_a_control_bone_go_back_on_their_legs(tmp_path):
    _, at, said, g = bring(tmp_path, person(tmp_path / "m.glb", UNREAL, loose_feet=True))
    assert any("did not hang on" in s for s in said)
    who = parse_vrm(g)["humanoid"]
    assert g.node_parents()[who["leftFoot"]] == who["leftLowerLeg"]


def test_a_wrong_name_is_put_right_in_bones_yaml(tmp_path):
    odd = dict(UNREAL, leftHand="grabber_l")
    model = person(tmp_path / "m.glb", {**odd, "rightHand": "claw"})
    f = tmp_path / "out/bones.yaml"
    rep, at, _, _ = bring(tmp_path, model)                                             # names and shape together find them
    assert "leftHand" in at and 'leftHand: "grabber_l"' in f.read_text()
    f.write_text(re.sub(r"  leftHand: .*", '  leftHand: "nobody"', f.read_text()))
    with pytest.raises(ManifestError, match="nobody"):
        bring(tmp_path, model)


def test_left_and_right_swapped_are_noticed(tmp_path):
    swapped = {b: UNREAL[b.replace("left", "@").replace("right", "left").replace("@", "right")] for b in UNREAL}
    with pytest.raises(ManifestError, match="swapped"):
        bring(tmp_path, person(tmp_path / "m.glb", swapped))


def test_its_own_clip_comes_along(tmp_path):
    rep, _, _, _ = bring(tmp_path, person(tmp_path / "m.glb", UNREAL, clip=True))
    assert rep["clips"] == ["m_clip_0"]
    clip = json.loads((tmp_path / "out/motions/m_clip_0.lumina_motion.json").read_text())
    assert clip["frame_count"] == 31 and clip["bones"]["leftUpperArm"][0] != clip["bones"]["leftUpperArm"][-1]


def test_brown_is_not_a_brow(tmp_path):
    rep, _, _, _ = bring(tmp_path, person(tmp_path / "m.glb", UNREAL))
    assert rep["materials"] == {"Brown coat": "cloth"}


def test_what_it_cannot_read_it_says(tmp_path):
    (tmp_path / "m.fbx").write_bytes(b"x")
    with pytest.raises(ManifestError, match="Blender"):
        import_model(str(tmp_path / "m.fbx"), str(tmp_path / "out"))
    model = person(tmp_path / "m.glb", {b: "bone" + str(i) for i, b in enumerate(PLACE)})
    import_model(model, str(tmp_path / "out"), compile_=False, log=lambda s: None)
    with pytest.raises(ManifestError, match="VRM already"):
        (tmp_path / "again.glb").write_bytes((tmp_path / "out/body.vrm").read_bytes())
        import_model(str(tmp_path / "again.glb"), str(tmp_path / "out2"))


def test_it_compiles_and_gets_its_moves(tmp_path):
    rep = import_model(person(tmp_path / "m.glb", MIXAMO), str(tmp_path / "out"), log=lambda s: None)
    assert (tmp_path / "out/bundle/lumina_rig.json").is_file() and len(rep["moves"]) == 5
    assert (tmp_path / "out/bundle/moves/idle_commanding__light_quick.lumina_motion.json").is_file()
