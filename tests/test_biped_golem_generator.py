# SPDX-License-Identifier: MPL-2.0
"""Round trip the original procedural rigs through creature compilation and motion."""
import json
from pathlib import Path
import sys

import numpy as np
import pytest
import yaml

from lumina_compiler.creature_compiler import compile_creature
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.material_classifier import palette
from lumina_compiler.motion_gen.body_plan import generic_plan
from lumina_compiler.motion_gen.review import positions
from lumina_compiler.motion_gen.skeleton import generic_from_gltf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/parts"))
sys.path.insert(0, str(ROOT / "scripts/qa"))
from generate_biped_golem import PRESETS, build_golem_glb
from rig_links import check_rig_links


@pytest.mark.parametrize("preset", ["stone", "foundry"])
def test_construct(tmp_path, preset):
    data, stats = build_golem_glb(PRESETS[preset])
    assert build_golem_glb(PRESETS[preset])[0] == data
    assert stats["joint_count"] == 22
    assert stats["triangle_count"] < 6000
    src = tmp_path / "body.glb"
    src.write_bytes(data)
    g = Gltf.from_bytes(data)
    for prim in g.doc["meshes"][0]["primitives"]:
        attr = prim["attributes"]
        v = g.read_accessor(attr["POSITION"])
        normal = g.read_accessor(attr["NORMAL"])
        np.testing.assert_allclose(np.linalg.norm(normal, axis=1), 1, atol=1e-6)
        assert g.read_accessor(attr["JOINTS_0"]).max() < 22
        np.testing.assert_allclose(g.read_accessor(attr["WEIGHTS_0"]).sum(axis=1), 1)
        assert g.read_accessor(prim["indices"]).max() < len(v)
    samples = ROOT / "project/samples"
    hints = dict(archetype="biped", arm_clavicles=True)
    recipe = tmp_path / "test.yaml"
    recipe.write_text(yaml.safe_dump(dict(
        version=1, id="construct", base_rig=src.name, body_plan=hints, rest_height=1.8,
        materials=dict(armor_plate=dict(tint=[.5, 1, 1, 1]), energy_core=dict(profile="emissive")),
        style=str(samples / "styles/heavy_deliberate.style.yaml"),
        moves=[str(samples / "moves/creature_hammer.move.yaml")])))
    out = tmp_path / "compiled"
    rig = compile_creature(str(recipe), str(out))
    assert check_rig_links(out)["ok"]
    mat = rig["materials"][0]
    assert mat["albedo_color"][0] == pytest.approx(.5 * PRESETS[preset].armor_color[0])
    assert mat["shadow_color"] == palette(mat["albedo_color"], mat["profile"])["shadow_color"]
    assert rig["materials"][2]["emission_strength"] == 1
    assert rig["body_plan"]["limbs"]["arm_fr"]["effector"] == "hand_r"
    plan, sk = generic_plan(generic_from_gltf(str(src)), hints)
    clip = json.loads(next((out / "moves").glob("*.json")).read_text())
    hand = positions(sk, plan, clip)[:, sk["hand_r"]]
    contact = round(clip["markers"]["contact"] * (len(hand)-1))
    assert hand[contact, 2] - hand[0, 2] > .45
    np.testing.assert_allclose(hand[0], hand[-1], atol=.02)
    assert clip["reach_at_contact"] == pytest.approx(
        (hand[contact, 2] - sk.rest[plan.pelvis, 2]) / plan.units["leg"], abs=.0001)


def test_strict_recipe_check(tmp_path):
    from creature_recipe import check
    path = tmp_path / "body.yaml"
    (tmp_path / "body.glb").write_bytes(build_golem_glb(PRESETS["stone"])[0])
    recipe = dict(base_rig="body.glb", rest_height=1.8)
    path.write_text(yaml.safe_dump(recipe))
    assert check(path)["ok"]
    for extra, expected in [
        (dict(moves=["strike.yaml"]), "style"),
        (dict(body_plan={"arm_clavicles": "yes"}), "arm_clavicles"),
        (dict(body_plan={"orbit_bones": ["missing"]}), "orbit joint"),
        (dict(body_plan={"roles": {"leg_missing": "arm"}}), "unknown limb"),
        (dict(materials={"trim": {"tint": [1, False, 1]}}), "tint"),
        (dict(materials={"unknown": {}}), "unknown material"),
        (dict(body_plan={"locomotion": "swim"}), "locomotion"),
        (dict(rest_heigth=1.8), "rest_heigth"),
    ]:
        path.write_text(yaml.safe_dump(dict(recipe, **extra)))
        with pytest.raises(ValueError, match=expected):
            check(path)
    assert {p.name for p in tmp_path.iterdir()} == {"body.yaml", "body.glb"}
