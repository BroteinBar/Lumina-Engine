# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import copy

import numpy as np
import pytest
from vrm_fixtures import build_vrm

from lumina_compiler.gltf_io import Gltf
from lumina_compiler.vrm_parser import (REQUIRED_BONES, VrmError, canonical_name, detect_version, humanoid_to_rig,
                                        normalize_vrm0_nodes, parse_vrm)


def test_vrm1_humanoid_expressions_springs():
    g = Gltf.from_bytes(build_vrm(1))
    assert detect_version(g) == 1
    p = parse_vrm(g)
    assert set(REQUIRED_BONES) <= set(p["humanoid"])
    assert g.doc["nodes"][p["humanoid"]["head"]]["name"] == "J_head"
    assert set(["neutral", "angry", "happy", "sad", "surprised", "relaxed", "blink", "aa", "ih", "ou", "ee", "oh"]) <= set(p["expressions"])
    assert p["expressions"]["happy"] == [{"node": len(g.doc["nodes"]) - 2, "index": 1, "weight": 1.0}]
    # custom expressions are matched case-insensitively when no preset exists
    assert p["expressions"]["surprised"][0]["weight"] == 0.5
    assert p["expressions"]["sad"] == []
    assert p["look_at"]["type"] == "bone"
    (spring,) = p["springs"]
    assert [g.doc["nodes"][j]["name"] for j in spring["joints"]] == ["J_Sec_hair_1", "J_Sec_hair_2"]
    assert spring["joint_settings"][0]["gravity_power"] == pytest.approx(0.2)
    assert spring["colliders"] == [0]
    assert p["colliders"][0]["shape"] == "sphere" and p["colliders"][0]["radius"] == pytest.approx(0.1)


def test_vrm0_presets_thumbs_and_springs():
    g = Gltf.from_bytes(build_vrm(0))
    assert detect_version(g) == 0
    p = parse_vrm(g)
    # VRM 0.x thumbProximal is VRM 1.0 thumbMetacarpal
    assert "leftThumbMetacarpal" in p["humanoid"] and "leftThumbProximal" not in p["humanoid"]
    # joy -> happy, weights 0..100 -> 0..1, binds resolved to the mesh's node
    assert p["expressions"]["happy"][0]["weight"] == pytest.approx(1.0)
    assert g.doc["nodes"][p["expressions"]["happy"][0]["node"]]["name"] == "Face"
    assert p["look_at"]["type"] == "expression"
    (spring,) = p["springs"]
    assert len(spring["joints"]) == 2, "a VRM 0.x bone group root expands to its whole child chain"
    assert spring["joint_settings"][0]["stiffness"] == pytest.approx(1.0)  # from the spec's 'stiffiness' typo


def test_vrm0_facing_normalisation_matches_vrm1():
    g1 = Gltf.from_bytes(build_vrm(1))
    g0 = Gltf.from_bytes(build_vrm(0))
    p0 = parse_vrm(g0)
    doc = copy.deepcopy(g0.doc)
    normalize_vrm0_nodes(doc, p0)
    w1 = g1.node_world_matrices()
    w0 = Gltf(doc, g0.bin).node_world_matrices()
    for i in range(len(doc["nodes"])):
        np.testing.assert_allclose(w0[i][:3, 3], w1[i][:3, 3], atol=1e-6)
    assert p0["look_at"]["offset_from_head"][2] == pytest.approx(0.09)


def test_missing_required_bone_is_an_error():
    g = Gltf.from_bytes(build_vrm(1))
    del g.doc["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"]["leftFoot"]
    with pytest.raises(VrmError, match="leftFoot"):
        parse_vrm(g)


def test_not_a_vrm():
    g = Gltf.from_bytes(build_vrm(1))
    del g.doc["extensions"]
    with pytest.raises(VrmError):
        detect_version(g)


def test_humanoid_rig_names():
    assert canonical_name("upperChest") == "UpperChest"
    assert canonical_name("leftThumbMetacarpal") == "LeftThumbMetacarpal"
    rig = humanoid_to_rig({"hips": "J_hips", "leftHand": "J_lh", "leftIndexProximal": "J_li", "rightThumbDistal": "J_rt"})
    assert rig["Hips"] == "J_hips" and rig["LeftHand"] == "J_lh"
    assert rig["fingers"] == {"left": {"IndexProximal": "J_li"}, "right": {"ThumbDistal": "J_rt"}}
    assert "LeftIndexProximal" not in rig


def test_vrm1_node_constraints_are_carried():
    g = Gltf.from_bytes(build_vrm(1))
    nodes = g.doc["nodes"]
    hair2 = next(i for i, n in enumerate(nodes) if n["name"] == "J_Sec_hair_2")
    head = next(i for i, n in enumerate(nodes) if n["name"] == "J_head")
    nodes[hair2]["extensions"] = {"VRMC_node_constraint": {"specVersion": "1.0", "constraint": {
        "roll": {"source": head, "rollAxis": "Y", "weight": 0.5}}}}
    (c,) = parse_vrm(g)["constraints"]
    assert c == {"node": hair2, "source": head, "type": "roll", "weight": 0.5, "axis": "Y"}
