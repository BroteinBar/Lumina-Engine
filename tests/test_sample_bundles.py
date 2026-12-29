# SPDX-License-Identifier: MPL-2.0
"""Contract checks on the real compiled sample bundles (skipped until compile_samples.sh has run)."""
from __future__ import annotations

import json
import os

import numpy as np
import pytest
from PIL import Image

COMPILED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "project", "samples", "compiled")
SEED = os.path.join(COMPILED, "characters", "seed_san")

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(SEED, "lumina_rig.json")),
                                reason="run scripts/fetch_sample_assets.py and scripts/compile_samples.sh first")


def test_seed_san_bundle_contract():
    from test_pipeline_e2e import EXPRESSIONS, MAT_KEYS, RIG_KEYS, _check_glb_contract
    rig = json.load(open(os.path.join(SEED, "lumina_rig.json")))
    assert RIG_KEYS <= set(rig) and rig["character_id"] == "seed_san"
    assert rig["source"]["vrm_version"] == "1.0" and rig["source"]["license"] == "VRM-Public-License-1.0"
    assert set(EXPRESSIONS) <= set(rig["expressions"]) and rig["expressions"]["happy"]
    assert len(rig["spring_chains"]) == 9
    assert set(rig["skins"]) == {"default", "moonlight_crimson"}
    profiles = {m["profile"] for m in rig["materials"]}
    assert {"face", "eye", "hair", "hair_front", "skin", "cloth", "metal", "emissive"} <= profiles
    for m in rig["materials"]:
        assert MAT_KEYS <= set(m)
        assert os.path.exists(os.path.join(SEED, m["ilm_texture"]))
    face = [m for m in rig["materials"] if m["profile"] == "face"]
    assert len(face) == 1 and Image.open(os.path.join(SEED, face[0]["face_sdf_texture"])).size == (256, 256)
    _check_glb_contract(os.path.join(SEED, "model.glb"))


@pytest.mark.parametrize("wid", ["anime_sword_1h", "anime_greatsword_2h"])
def test_weapon_bundles(wid):
    b = json.load(open(os.path.join(COMPILED, "weapons", wid, "weapon_bundle.json")))
    assert b["weapon_id"] == wid and {"primary_grip", "blade_base", "blade_tip"} <= set(b["sockets"])
    tip = np.array(b["sockets"]["blade_tip"]["pos"])
    base = np.array(b["sockets"]["blade_base"]["pos"])
    assert tip[1] > base[1] > 0.0, "+Y runs along the blade"
