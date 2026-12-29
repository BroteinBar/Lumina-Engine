# SPDX-License-Identifier: MPL-2.0
"""Unit and integration tests for scripts/parts/check_skirt_fit.py."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "compiler"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "parts"))

from check_skirt_fit import check_skirt_fit, filter_leg_skin_triangles  # noqa: E402
from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder, Gltf  # noqa: E402

AMARIS_RECIPE = REPO_ROOT / ".work" / "clothing" / "flow" / "amaris" / "actor.yaml"
MORWEN_RECIPE = REPO_ROOT / ".work" / "clothing" / "flow" / "morwen" / "actor.yaml"


def test_filter_leg_skin_triangles_excludes_torso_and_hair() -> None:
    """Only non-hair skin triangles predominantly weighted to leg subtrees should be selected."""
    builder = GlbBuilder()
    # 9 vertices: 3 torso (joint 0), 3 left leg (joint 1), 3 right leg (joint 2)
    pos = np.array(
        [
            [0.0, 1.2, 0.0], [0.1, 1.2, 0.0], [0.0, 1.3, 0.0],
            [0.1, 0.5, 0.0], [0.2, 0.5, 0.0], [0.1, 0.6, 0.0],
            [-0.1, 0.5, 0.0], [-0.2, 0.5, 0.0], [-0.1, 0.6, 0.0],
        ],
        dtype=np.float32,
    )
    joints = np.array(
        [
            [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0],
            [1, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0],
            [2, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0],
        ],
        dtype=np.uint16,
    )
    weights = np.tile(np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32), (9, 1))
    idx = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8], dtype=np.uint16)

    p_acc = builder.add_accessor(pos, target=ARRAY_BUFFER)
    j_acc = builder.add_accessor(joints, target=ARRAY_BUFFER)
    w_acc = builder.add_accessor(weights, target=ARRAY_BUFFER)
    i_acc = builder.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)

    # Primitive 0: Body skin (has torso + left leg + right leg); Primitive 1: Hair (must be excluded)
    doc = {
        "asset": {"version": "2.0"},
        "materials": [{"name": "Body_00_SKIN"}, {"name": "HairBack_00_HAIR"}],
        "meshes": [
            {
                "name": "Body.baked",
                "primitives": [
                    {
                        "attributes": {"POSITION": p_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc},
                        "indices": i_acc,
                        "material": 0,
                        "mode": 4,
                    },
                    {
                        "attributes": {"POSITION": p_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc},
                        "indices": i_acc,
                        "material": 1,
                        "mode": 4,
                    },
                ],
            }
        ],
        "skins": [{"joints": [0, 1, 2]}],
        "nodes": [
            {"name": "spine"},
            {"name": "leftUpperLeg"},
            {"name": "rightUpperLeg"},
            {"name": "Body", "mesh": 0, "skin": 0},
        ],
        "scenes": [{"nodes": [3]}],
        "scene": 0,
    }
    g = Gltf.from_bytes(builder.finish(doc))
    sel, masks = filter_leg_skin_triangles(g, body_node_idx=3, left_leg_nodes={1}, right_leg_nodes={2})
    assert sel == [0]  # Hair primitive 1 excluded
    l_mask, r_mask = masks[0]
    assert l_mask.tolist() == [False, True, False]  # torso excluded, left leg included
    assert r_mask.tolist() == [False, False, True]  # torso excluded, right leg included


@pytest.mark.skipif(not AMARIS_RECIPE.is_file(), reason="amaris flow recipe not present")
def test_check_skirt_fit_amaris() -> None:
    rep = check_skirt_fit(AMARIS_RECIPE, ("rest", "stride", "crouch"))
    assert rep["character"] == "amaris"
    assert "garment_skirt" in rep["skirt_garments"]
    assert rep["left_leg_skin_triangles"] > 0
    assert rep["right_leg_skin_triangles"] > 0
    assert any("spring" in lim.lower() for lim in rep["limitations"])
    assert set(rep["poses"].keys()) == {"rest", "stride", "crouch"}


@pytest.mark.skipif(not MORWEN_RECIPE.is_file(), reason="morwen flow recipe not present")
def test_check_skirt_fit_morwen() -> None:
    rep = check_skirt_fit(MORWEN_RECIPE, ("rest", "stride", "crouch"))
    assert rep["character"] == "morwen"
    assert "garment_skirt" in rep["skirt_garments"]
    assert rep["left_leg_skin_triangles"] > 0
    assert rep["right_leg_skin_triangles"] > 0
    assert any("spring" in lim.lower() for lim in rep["limitations"])
    assert set(rep["poses"].keys()) == {"rest", "stride", "crouch"}
