# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import json
import os

import numpy as np
import pytest
from conftest import quiet
from PIL import Image

from lumina_compiler.character_compiler import compile_character
from lumina_compiler.cli import hash_tree, main
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.material_classifier import PROFILES
from lumina_compiler.smooth_normals import decode_tangent_space, weld_groups
from lumina_compiler.weapon_compiler import compile_weapon

RIG_KEYS = {"schema_version", "character_id", "model_file", "scale", "humanoid_bones", "expressions",
            "spring_chains", "materials", "skins"}
MAT_KEYS = {"name", "slug", "profile", "albedo_color", "shadow_color", "ink_color", "rim_color",
            "face_sdf_texture", "ilm_texture", "outline_width"}
EXPRESSIONS = ["neutral", "angry", "happy", "sad", "surprised", "relaxed", "blink", "aa", "ih", "ou", "ee", "oh"]


def _check_glb_contract(path):
    g = Gltf.load(path)
    assert "extensionsUsed" not in g.doc, "compiled bundles are plain glTF 2.0"
    for mesh in g.doc["meshes"]:
        for prim in mesh["primitives"]:
            a = prim["attributes"]
            for key in ("POSITION", "NORMAL", "TANGENT", "TEXCOORD_0", "TEXCOORD_1", "COLOR_0"):
                assert key in a, (mesh["name"], key)
            tan = g.read_accessor(a["TANGENT"])
            assert tan.shape[1] == 4 and set(np.unique(tan[:, 3])) <= {-1.0, 1.0}
            uv2 = g.read_accessor(a["TEXCOORD_1"])
            assert uv2.min() >= 0.0 and uv2.max() <= 1.0
            col = g.read_accessor(a["COLOR_0"])
            assert col.shape[1] == 4 and col.min() >= 0.0 and col.max() <= 1.0
    return g


def _zero_crack(g):
    """Decode every primitive's UV2 back to a model-space normal; all vertices sharing a
    position within a mesh must agree (that is what keeps the inverted hull closed)."""
    worst = 0.0
    for mesh in g.doc["meshes"]:
        seen = {}
        pos_all, dec_all = [], []
        for prim in mesh["primitives"]:
            a = prim["attributes"]
            key = a["POSITION"]
            if key in seen:
                continue
            seen[key] = True
            pos = g.read_accessor(a["POSITION"]).astype(np.float64)
            dec = decode_tangent_space(g.read_accessor(a["TEXCOORD_1"]), g.read_accessor(a["NORMAL"]), g.read_accessor(a["TANGENT"]))
            pos_all.append(pos)
            dec_all.append(dec)
        pos = np.concatenate(pos_all)
        dec = np.concatenate(dec_all)
        groups, n = weld_groups(pos)
        for gid in range(n):
            d = dec[groups == gid]
            if len(d) > 1:
                worst = max(worst, float(np.arccos(np.clip(d @ d[0], -1, 1)).max()))
    return worst


def test_character_compile_contract(vrm1_tree, tmp_path):
    out = str(tmp_path / "out")
    stats = compile_character(vrm1_tree, out, log=quiet)
    rig = json.load(open(os.path.join(out, "lumina_rig.json")))
    assert RIG_KEYS <= set(rig)
    assert rig["schema_version"] == 1 and rig["character_id"] == "fixture" and rig["model_file"] == "model.glb"
    hb = rig["humanoid_bones"]
    assert hb["Head"] == "J_head" and hb["RightUpperArm"] == "J_rightUpperArm"
    assert hb["fingers"]["left"]["IndexProximal"] == "J_leftIndexProximal"
    assert hb["fingers"]["right"]["ThumbMetacarpal"] == "J_rightThumbMetacarpal"
    assert set(EXPRESSIONS) <= set(rig["expressions"])
    assert rig["expressions"]["happy"] == [{"mesh": "Face", "morph": "Fcl_ALL_Joy", "weight": 1.0}]
    assert rig["expressions"]["blink"][0]["morph"] == "Fcl_EYE_Close"
    (chain,) = rig["spring_chains"]
    assert chain["joints"] == ["J_Sec_hair_1", "J_Sec_hair_2"]
    assert {"name", "stiffness", "drag", "gravity_power", "hit_radius", "colliders"} <= set(chain)
    assert chain["colliders"][0]["bone"] == "J_head"
    assert set(rig["skins"]) == {"default", "alt"}
    assert rig["skins"]["alt"]["material_overrides"]["profile:hair"]["albedo_color"] == [0.8, 0.8, 0.9, 1.0]
    profiles = {m["name"]: m["profile"] for m in rig["materials"]}
    assert profiles["Face_00_SKIN"] == "face"
    assert profiles["EyeIris_00_EYE"] == "eye"
    assert profiles["Tops_01_CLOTH"] == "cloth"
    assert profiles["Hair_00_HAIR"] == "hair"
    assert profiles.get("Hair_00_HAIR_hair_front") == "hair_front", "bangs over the forehead were split out"
    for m in rig["materials"]:
        assert MAT_KEYS <= set(m)
        assert m["profile"] in PROFILES
        ilm = Image.open(os.path.join(out, m["ilm_texture"]))
        assert ilm.size == (512, 512) and ilm.mode == "RGBA"
        for c in ("albedo_color", "shadow_color", "ink_color", "rim_color"):
            assert len(m[c]) == 4 and all(0.0 <= v <= 1.0 for v in m[c])
    face = [m for m in rig["materials"] if m["profile"] == "face"][0]
    sdf = Image.open(os.path.join(out, face["face_sdf_texture"]))
    assert sdf.size == (256, 256) and sdf.mode == "L"
    assert face["face_uv_rect"][0] > 0.2, "atlased face UVs produce a face_uv_rect"
    assert face["albedo_texture"].startswith("textures/") and os.path.exists(os.path.join(out, face["albedo_texture"]))
    # chromatic shadow: not a grey multiple of the albedo (hue rotated toward warm on skin)
    sh, al = np.array(face["shadow_color"][:3]), np.array(face["albedo_mean"][:3])
    assert not np.allclose(sh / sh.max(), al / al.max(), atol=0.02)
    eye = [m for m in rig["materials"] if m["profile"] == "eye"][0]
    assert eye["alpha_mode"] == "MASK" and eye["alpha_cutoff"] == pytest.approx(0.4)
    assert stats["edges"]["crease"] > 0, "body creases still ink"
    # Forge v2 contract: the face profile carries zero inner-ink creases (no spiderweb cracks on
    # eyes / cheeks), and hair hems are never inked (the hull outline already draws the strands)
    face_ilm = np.asarray(Image.open(os.path.join(out, face["ilm_texture"])))
    assert face_ilm[..., 0].max() == 0, "face profile inks zero mesh edges"

    g = _check_glb_contract(os.path.join(out, "model.glb"))
    assert _zero_crack(g) < 2e-3
    # COLOR_0 tapering: eyes carry no outline, fingers thinner than arms, face pushes outlines back
    names = {n["name"]: i for i, n in enumerate(g.doc["nodes"])}
    face_mesh = g.doc["meshes"][g.doc["nodes"][names["Face"]]["mesh"]]
    face_cols = g.read_accessor(face_mesh["primitives"][0]["attributes"]["COLOR_0"])
    eye_cols = g.read_accessor(face_mesh["primitives"][-1]["attributes"]["COLOR_0"])
    assert eye_cols[:, 0].max() == 0.0
    assert face_cols[:, 1].max() > 0.5 and face_cols[:, 0].max() <= 0.75 + 1e-6
    assert face_mesh["extras"]["targetNames"] == ["Fcl_EYE_Close", "Fcl_ALL_Joy"]
    body = g.doc["meshes"][g.doc["nodes"][names["Body"]]["mesh"]]["primitives"][0]["attributes"]
    cols = g.read_accessor(body["COLOR_0"])
    joints = g.read_accessor(body["JOINTS_0"])
    skin_joints = g.doc["skins"][0]["joints"]
    jname = [g.doc["nodes"][skin_joints[j]]["name"] for j in joints[:, 0]]
    finger = np.array([n.endswith("IndexProximal") for n in jname])
    arm = np.array([n.endswith("UpperArm") or n.endswith("LowerArm") for n in jname])
    assert finger.any() and cols[finger, 0].max() < cols[arm, 0].min(), "fingers are inked thinner than arms"
    # the throat taper is limited to the neck's radius: T-posed arms at neck height keep full ink
    pos = g.read_accessor(body["POSITION"])
    high_arm = arm & (pos[:, 1] > 1.36)
    assert high_arm.any() and cols[high_arm, 0].min() == 1.0
    # bangs shadow baked into the face ILM's forced-shadow channel, only on part of the face
    face_ilm = np.asarray(Image.open(os.path.join(out, face["ilm_texture"])))[..., 2] / 255.0
    assert face.get("bangs_shadow") and 0.0 < (face_ilm > 0.75).mean() < 0.5
    # white-ish cloth gets a chromatic (lavender) shadow, never a grey one
    import colorsys
    cloth = [m for m in rig["materials"] if m["profile"] == "cloth"][0]
    assert "terminator_color" in cloth
    h, s_, _v = colorsys.rgb_to_hsv(*[c ** (1 / 2.2) for c in cloth["shadow_color"][:3]])
    assert s_ > 0.25


def test_hide_nodes_pass_through(vrm1_tree, tmp_path):
    with open(vrm1_tree, "a") as fh:
        fh.write("hide_nodes: [Hair, NotANode]\n")
    out = str(tmp_path / "hidden")
    compile_character(vrm1_tree, out, log=quiet)
    rig = json.load(open(os.path.join(out, "lumina_rig.json")))
    assert rig["hidden_nodes"] == ["Hair"], "only nodes that exist are kept; geometry stays in the glb"
    assert any(mesh["name"] == "Hair" for mesh in Gltf.load(os.path.join(out, "model.glb")).doc["meshes"])


def test_vrm0_compiles_to_the_same_facing(vrm0_tree, tmp_path):
    out0 = str(tmp_path / "out0")
    compile_character(vrm0_tree, out0, log=quiet)
    g0 = _check_glb_contract(os.path.join(out0, "model.glb"))
    rig = json.load(open(os.path.join(out0, "lumina_rig.json")))
    assert rig["source"]["vrm_version"] == "0.x"
    assert rig["humanoid_bones"]["fingers"]["left"]["ThumbMetacarpal"] == "J_leftThumbMetacarpal"
    assert rig["expressions"]["happy"][0]["weight"] == pytest.approx(1.0)
    nodes = {n["name"]: n for n in g0.doc["nodes"]}
    assert nodes["J_leftUpperArm"]["translation"][0] > 0, "character's left is +X after normalisation"
    face = g0.doc["meshes"][nodes["Face"]["mesh"]]["primitives"][0]["attributes"]
    assert g0.read_accessor(face["POSITION"])[:, 2].max() > 0.1, "the face now looks down +Z"
    assert rig["look_at"]["type"] == "expression"


def test_byte_deterministic_cli_compilation(vrm1_tree, weapon_tree, tmp_path):
    hashes = []
    for run in ("a", "b"):
        out = tmp_path / run
        assert main(["character", vrm1_tree, "--out", str(out / "char")]) == 0
        assert main(["weapon", weapon_tree, "--out", str(out / "weapon")]) == 0
        hashes.append(hash_tree(str(out)))
    assert hashes[0] == hashes[1]
    assert any(k.endswith("model.glb") for k in hashes[0]) and any(k.endswith("weapon.glb") for k in hashes[0])


def test_weapon_bundle(weapon_tree, tmp_path):
    out = str(tmp_path / "w")
    compile_weapon(weapon_tree, out, log=quiet)
    b = json.load(open(os.path.join(out, "weapon_bundle.json")))
    assert b["schema_version"] == 2 and b["weapon_id"] == "test_blade" and b["archetype"] == "2h_greatsword"
    assert b["model_file"] == "weapon.glb" and b["finger_preset"] == "greatsword_grip"
    assert set(b["sockets"]) == {"primary_grip", "secondary_grip", "blade_base", "blade_tip"}
    assert b["sockets"]["blade_tip"]["pos"] == [0.0, 1.55, 0.0]
    profiles = {m["name"]: m["profile"] for m in b["materials"]}
    assert profiles["blade_steel"] == "metal" and profiles["grip_wrap"] == "cloth"
    g = _check_glb_contract(os.path.join(out, "weapon.glb"))
    assert _zero_crack(g) < 2e-3, "flat-shaded hard edges still get one welded hull normal"
    blade = [m for m in b["materials"] if m["name"] == "blade_steel"][0]
    ilm = np.asarray(Image.open(os.path.join(out, blade["ilm_texture"])))
    assert (ilm[..., 0] > 128).mean() > 0.001, "blade bevels produce crease ink"


def test_cli_rejects_bad_choreography(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: 1\nid: x\nduration_ticks: 10\ncaster: left_0\ntarget: right_0\ntracks:\n  pose:\n    - {t: 99, actor: caster}\n")
    assert main(["validate-choreography", str(bad)]) == 1
    assert "outside 0..duration_ticks" in capsys.readouterr().err


def test_sample_manifests_load(samples_root):
    from lumina_compiler.schemas import load_character_manifest, load_weapon_manifest
    m = load_character_manifest(os.path.join(samples_root, "characters", "seed_san", "character.yaml"))
    assert set(m["_skins"]) == {"default", "moonlight_crimson"}
    assert m["_output_path"].endswith(os.path.join("samples", "compiled", "characters", "seed_san"))
    w = load_weapon_manifest(os.path.join(samples_root, "weapons", "anime_greatsword_2h", "weapon.yaml"))
    assert w["default_grip_mode"] == "two_handed" and "secondary_grip" in w["sockets"]
