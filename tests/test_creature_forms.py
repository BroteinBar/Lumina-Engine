# SPDX-License-Identifier: MPL-2.0
"""Tests for diverse creature & boss forms: winged, serpentine, floating/orb, multi-limbed,
material classification, legless compilation, and wing/wave motion primitives."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import numpy as np
import pytest

from lumina_compiler.creature_compiler import compile_creature
from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
from lumina_compiler.motion_gen.body_plan import generic_plan
from lumina_compiler.motion_gen.moves import generate, load_move, load_profile
from lumina_compiler.motion_gen.review import positions
from lumina_compiler.motion_gen.skeleton import Skeleton

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "project", "samples")
MOVES = os.path.join(SAMPLES, "moves")
STYLES = os.path.join(SAMPLES, "styles")


def _wyvern() -> Skeleton:
    """Winged boss rig: 2 hind legs, 2 wide lateral wings, neck/head/jaw, spiked tail."""
    joints = [
        ("root", -1, (0, 0, 0)),
        ("pelvis", 0, (0, 0.9, 0)),
        ("spine", 1, (0, 1.0, 0.45)),
        ("chest", 2, (0, 1.15, 0.9)),
        ("neck", 3, (0, 1.4, 1.15)),
        ("head", 4, (0, 1.55, 1.4)),
        ("jaw", 5, (0, 1.48, 1.6)),
        # Wide lateral wings off chest
        ("wing_l1", 3, (0.35, 1.2, 0.85)),
        ("wing_l2", 7, (1.1, 1.3, 0.75)),
        ("wing_l3", 8, (1.95, 1.25, 0.6)),
        ("wing_r1", 3, (-0.35, 1.2, 0.85)),
        ("wing_r2", 10, (-1.1, 1.3, 0.75)),
        ("wing_r3", 11, (-1.95, 1.25, 0.6)),
        # Two hind legs
        ("thigh_l", 1, (0.2, 0.85, 0)),
        ("shin_l", 13, (0.2, 0.42, 0.08)),
        ("foot_l", 14, (0.2, 0.0, 0.05)),
        ("thigh_r", 1, (-0.2, 0.85, 0)),
        ("shin_r", 16, (-0.2, 0.42, 0.08)),
        ("foot_r", 17, (-0.2, 0.0, 0.05)),
        # Tail
        ("tail1", 1, (0, 0.88, -0.35)),
        ("tail2", 19, (0, 0.85, -0.85)),
        ("tail3", 20, (0, 0.82, -1.35)),
    ]
    return Skeleton([j[0] for j in joints], [j[1] for j in joints], np.array([j[2] for j in joints], dtype=float))


def _serpent() -> Skeleton:
    """Legless upright rearing sea serpent / eel with undulating spine, head, jaw, and tail."""
    joints = [
        ("root", -1, (0, 0.0, 0)),
        ("pelvis", 0, (0, 0.5, 0)),
        ("spine1", 1, (0, 0.9, 0.25)),
        ("spine2", 2, (0, 1.3, 0.45)),
        ("neck", 3, (0, 1.65, 0.65)),
        ("head", 4, (0, 1.85, 0.95)),
        ("jaw", 5, (0, 1.78, 1.15)),
        ("tail1", 1, (0, 0.3, -0.45)),
        ("tail2", 7, (0, 0.12, -0.95)),
        ("tail3", 8, (0, 0.05, -1.45)),
    ]
    return Skeleton([j[0] for j in joints], [j[1] for j in joints], np.array([j[2] for j in joints], dtype=float))


def _floating_wisp() -> Skeleton:
    """Minimal 2-bone floating spirit / orb rig (zero legs, zero limbs)."""
    joints = [
        ("root", -1, (0, 0.8, 0)),
        ("core", 0, (0, 1.1, 0.05)),
    ]
    return Skeleton([j[0] for j in joints], [j[1] for j in joints], np.array([j[2] for j in joints], dtype=float))


def _arachnid() -> Skeleton:
    """6-legged multi-limbed rig (3 pairs of ground-contact legs)."""
    joints = [
        ("root", -1, (0, 0, 0)),
        ("abdomen", 0, (0, 0.45, 0)),
        ("thorax", 1, (0, 0.48, 0.35)),
        ("head", 2, (0, 0.5, 0.65)),
        # Rear legs on abdomen
        ("bl1", 1, (0.15, 0.42, -0.05)), ("bl2", 4, (0.45, 0.25, -0.15)), ("bl3", 5, (0.6, 0.0, -0.2)),
        ("br1", 1, (-0.15, 0.42, -0.05)), ("br2", 7, (-0.45, 0.25, -0.15)), ("br3", 8, (-0.6, 0.0, -0.2)),
        # Mid legs on thorax
        ("ml1", 2, (0.15, 0.45, 0.25)), ("ml2", 10, (0.48, 0.25, 0.25)), ("ml3", 11, (0.62, 0.0, 0.25)),
        ("mr1", 2, (-0.15, 0.45, 0.25)), ("mr2", 13, (-0.48, 0.25, 0.25)), ("mr3", 14, (-0.62, 0.0, 0.25)),
        # Front legs on thorax
        ("fl1", 2, (0.15, 0.45, 0.45)), ("fl2", 16, (0.45, 0.25, 0.55)), ("fl3", 17, (0.58, 0.0, 0.65)),
        ("fr1", 2, (-0.15, 0.45, 0.45)), ("fr2", 19, (-0.45, 0.25, 0.55)), ("fr3", 20, (-0.58, 0.0, 0.65)),
    ]
    return Skeleton([j[0] for j in joints], [j[1] for j in joints], np.array([j[2] for j in joints], dtype=float))


def _assert_finite_clip(clip: dict) -> None:
    assert clip["schema_version"] == 1
    assert clip["frame_count"] >= 10
    assert np.all(np.isfinite(np.asarray(clip["root"], dtype=float)))
    for name, qs in clip["bones"].items():
        arr = np.asarray(qs, dtype=float)
        assert np.all(np.isfinite(arr)), name
        assert np.allclose(np.linalg.norm(arr, axis=1), 1.0, atol=1e-3), name


def test_wyvern_infers_winged_archetype_and_generates_hover_and_swoop():
    plan, sk = generic_plan(_wyvern())
    assert plan.archetype == "winged"
    wings = sorted(n for n, l in plan.limbs.items() if l.role == "wing")
    legs = sorted(n for n, l in plan.limbs.items() if l.role == "leg")
    assert wings == ["wing_l", "wing_r"]
    assert len(legs) == 2
    assert plan.jaw is not None and sk.names[plan.jaw] == "jaw"

    prof = load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml"))
    hover = generate(sk, plan, load_move(os.path.join(MOVES, "winged_hover_idle.move.yaml")), prof)
    _assert_finite_clip(hover)
    assert hover.get("loop") is True
    assert "wing_l1" in hover["bones"] and "wing_r1" in hover["bones"]
    # Wings visibly flap up and down in Y
    P = positions(sk, plan, hover)
    tip_y = P[:, sk["wing_l3"], 1]
    assert tip_y.max() - tip_y.min() > 0.6

    swoop = generate(sk, plan, load_move(os.path.join(MOVES, "winged_swoop_strike.move.yaml")), prof)
    _assert_finite_clip(swoop)
    Ps = positions(sk, plan, swoop)
    cf = int(round(swoop["markers"]["contact"] * (swoop["frame_count"] - 1)))
    assert Ps[cf, plan.head, 2] - Ps[0, plan.head, 2] > 0.4 * plan.units["leg"]


def test_serpent_infers_serpentine_archetype_and_generates_coil_strike():
    plan, sk = generic_plan(_serpent())
    assert plan.archetype == "serpentine"
    assert plan.locomotion == "slither"
    assert plan.supports() == []
    assert plan.jaw is not None and sk.names[plan.jaw] == "jaw"

    prof = load_profile(os.path.join(STYLES, "light_quick.style.yaml"))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "serpent_coil_strike.move.yaml")), prof)
    _assert_finite_clip(clip)
    P = positions(sk, plan, clip)
    cf = int(round(clip["markers"]["contact"] * (clip["frame_count"] - 1)))
    assert P[cf, plan.head, 2] - P[0, plan.head, 2] > 0.35 * plan.units["leg"]
    # Tail undulates via wave channel
    assert "tail1" in clip["bones"]


def test_floating_wisp_infers_hover_and_generates_pulse_cast():
    plan, sk = generic_plan(_floating_wisp())
    assert plan.archetype == "floating"
    assert plan.locomotion == "hover"
    assert plan.supports() == []
    assert plan.units["leg"] > 0.0

    prof = load_profile(os.path.join(STYLES, "light_quick.style.yaml"))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "floating_pulse_cast.move.yaml")), prof)
    _assert_finite_clip(clip)
    root = np.asarray(clip["root"], dtype=float)
    assert root[:, 1].max() - root[:, 1].min() > 0.08     # hover rise/bob
    assert root[:, 2].max() > 0.1                         # forward pulse surge


def test_arachnid_keeps_all_six_legs_without_name_collisions():
    plan, _ = generic_plan(_arachnid())
    assert plan.archetype == "multi_limbed"
    assert plan.locomotion == "grounded"
    assert len(plan.supports()) == 6


def _build_floating_glb(path) -> None:
    """Minimal skinned 2-bone floating spirit GLB with metallic + emissive materials."""
    b = GlbBuilder()
    verts = np.array([[0, 0.8, 0], [0.2, 0.8, 0], [0, 1.2, 0]], dtype=np.float32)
    idx = np.array([0, 1, 2], dtype=np.uint16)
    joints_attr = np.array([[0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0]], dtype=np.uint8)
    weights_attr = np.array([[1, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]], dtype=np.float32)
    ibm = np.tile(np.eye(4, dtype=np.float32), (2, 1, 1))

    pos_acc = b.add_accessor(verts, target=ARRAY_BUFFER, with_bounds=True)
    idx_acc = b.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)
    j_acc = b.add_accessor(joints_attr, target=ARRAY_BUFFER)
    w_acc = b.add_accessor(weights_attr, target=ARRAY_BUFFER)
    ibm_acc = b.add_accessor(ibm.reshape(-1, 16))

    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [
            {"name": "mesh", "mesh": 0, "skin": 0},
            {"name": "root", "translation": [0.0, 0.8, 0.0], "children": [2]},
            {"name": "core", "translation": [0.0, 0.4, 0.05]},
        ],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": ibm_acc}],
        "meshes": [{"primitives": [{
            "attributes": {"POSITION": pos_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc},
            "indices": idx_acc, "material": 0,
        }]}],
        "materials": [
            {
                "name": "furnace_plate",
                "pbrMetallicRoughness": {"baseColorFactor": [0.4, 0.4, 0.45, 1.0], "metallicFactor": 0.9},
                "emissiveFactor": [1.0, 0.45, 0.1],
            },
        ],
    }
    path.write_bytes(b.finish(doc))


def test_compile_creature_supports_legless_floating_rig_and_emissive_metal(tmp_path):
    glb = tmp_path / "wisp.glb"
    out = tmp_path / "out"
    _build_floating_glb(glb)
    rig = compile_creature(str(glb), str(out), creature_id="test_wisp", hip_height=0.8)
    assert rig["rig_kind"] == "generic"
    assert rig["body_plan"]["archetype"] == "floating"
    assert rig["body_plan"]["locomotion"] == "hover"
    assert rig["body_plan"]["hover_height"] == pytest.approx(0.6)
    mat = rig["materials"][0]
    assert mat["profile"] == "metal"
    assert mat["emissive_color"] == [1.0, 0.45, 0.1]
    assert (out / "model.glb").is_file()
    assert (out / "lumina_rig.json").is_file()


def test_compile_creature_recipe_builds_bundle_tints_materials_and_generates_moves(tmp_path):
    glb = tmp_path / "wisp.glb"
    _build_floating_glb(glb)
    recipe = tmp_path / "ember_wisp.creature.yaml"
    recipe.write_text(
        "\n".join([
            "version: 1",
            "id: ember_wisp",
            "base_rig: wisp.glb",
            "hip_height: 0.75",
            "scale_class: small",
            "body_plan:",
            "  archetype: floating",
            "  locomotion: hover",
            "  hover_height: 0.7",
            "materials:",
            "  furnace_plate:",
            "    profile: metal",
            "    tint: [0.5, 0.5, 1.0, 1.0]",
            "    emissive_color: [0.2, 0.8, 1.0]",
            "    outline_width: 0.25",
            f"style: {os.path.join(STYLES, 'light_quick.style.yaml')}",
            "moves:",
            f"  - {os.path.join(MOVES, 'floating_pulse_cast.move.yaml')}",
        ]) + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "out_recipe"
    rig = compile_creature(str(recipe), str(out))
    assert rig["character_id"] == "ember_wisp"
    assert rig["source"]["recipe"] == "ember_wisp.creature.yaml"
    assert rig["body_plan"]["scale_class"] == "small"
    assert rig["body_plan"]["hover_height"] == pytest.approx(0.7)
    mat = rig["materials"][0]
    assert mat["albedo_color"] == [0.2, 0.2, 0.45, 1.0]
    assert mat["emissive_color"] == [0.2, 0.8, 1.0]
    assert mat["outline_width"] == pytest.approx(0.25)
    assert rig["generated_moves"] == ["floating_pulse_cast__light_quick"]
    assert (out / "moves" / "floating_pulse_cast__light_quick.lumina_motion.json").is_file()


def test_floating_wisp_with_orbit_bones_loops_seamlessly():
    joints = [
        ("root", -1, (0, 0.8, 0)),
        ("core", 0, (0, 1.1, 0.05)),
        ("orbit_ring", 0, (0, 1.0, 0)),
        ("star_a", 2, (0.45, 1.0, 0.0)),
        ("star_b", 2, (-0.45, 1.0, 0.0)),
    ]
    sk_raw = Skeleton([j[0] for j in joints], [j[1] for j in joints], np.array([j[2] for j in joints], dtype=float))
    plan, sk = generic_plan(sk_raw, hints={"pelvis": "root", "head": "core", "orbit_bones": ["orbit_ring"]})
    assert plan.archetype == "floating"
    assert [sk.names[j] for j in plan.orbit_bones] == ["orbit_ring"]

    prof = load_profile(os.path.join(STYLES, "light_quick.style.yaml"))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "floating_orbit_idle.move.yaml")), prof)
    _assert_finite_clip(clip)
    assert clip.get("loop") is True
    assert "orbit_ring" in clip["bones"]
    # Orbiting child sweeps a full 360-degree circle around the body and meets frame 0 at the end.
    P = positions(sk, plan, clip)
    star_x = P[:, sk["star_a"], 0]
    star_z = P[:, sk["star_a"], 2]
    assert star_x.max() > 0.35 and star_x.min() < -0.35
    assert star_z.max() > 0.35 and star_z.min() < -0.35
    assert np.allclose(P[0, sk["star_a"]], P[-1, sk["star_a"]], atol=1e-3)


def test_new_creature_form_clips_pass_motion_inventory(tmp_path):
    prof = load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml"))
    cases = [
        ("winged_hover_idle", _wyvern()),
        ("winged_swoop_strike", _wyvern()),
        ("serpent_coil_strike", _serpent()),
        ("floating_pulse_cast", _floating_wisp()),
    ]
    for move_id, raw_sk in cases:
        plan, sk = generic_plan(raw_sk)
        clip = generate(sk, plan, load_move(os.path.join(MOVES, move_id + ".move.yaml")), prof)
        (tmp_path / f"{move_id}.lumina_motion.json").write_text(json.dumps(clip), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "qa", "motion_inventory.py"), str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(proc.stdout)
    assert report["ok"] is True
    assert len(report["motions"]) == 4


def test_rest_height_uses_skinned_triangles_and_hover_clearance(tmp_path):
    _build_floating_glb(tmp_path / "wisp.glb")
    recipe = tmp_path / "wisp.yaml"
    recipe.write_text("base_rig: wisp.glb\nrest_height: 1.2\nbody_plan: {hover_height: 0.35}\n")
    rig = compile_creature(str(recipe), str(tmp_path / "out"))
    # Identity inverse binds make the three rest vertices span 1.6 to 2.4 metres.
    assert rig["scale"] == pytest.approx(1.5)
    assert rig["body_plan"]["model_offset_y"] == pytest.approx(-2.05)
    assert rig["body_plan"]["rest_height"] == 1.2
    override = compile_creature(str(recipe), str(tmp_path / "override"), hip_height=0.7)
    assert "model_offset_y" not in override["body_plan"]
    assert override["scale"] == pytest.approx(1.4)


@pytest.mark.parametrize("size", ["0", "-1", ".nan", ".inf", "true", "null", "1.2\nhip_height: 1.0"])
def test_invalid_creature_rest_height(tmp_path, size):
    recipe = tmp_path / "invalid.yaml"
    recipe.write_text(f"base_rig: missing.glb\nrest_height: {size}\n")
    with pytest.raises(ValueError, match="height"):
        compile_creature(str(recipe), str(tmp_path / "out"))


def test_generic_biped_idle_drops_horizontal_arms():
    raw = _wyvern()
    for side, sign in (("l", 1), ("r", -1)):
        for k in range(1, 4):
            raw.rest[raw[f"wing_{side}{k}"]] = (sign * k * 0.4, 1.2, 0.9)
    plan, sk = generic_plan(raw, {"archetype": "biped", "roles": {"wing_l": "arm", "wing_r": "arm"}})
    profile = load_profile(os.path.join(STYLES, "light_quick.style.yaml"))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "creature_idle.move.yaml")), profile)
    _assert_finite_clip(clip)
    posed = positions(sk, plan, clip)
    for arm in ("wing_l", "wing_r"):
        assert plan.limbs[arm].role == "arm"
        assert np.all(posed[:, sk[arm + "3"], 1] < posed[:, sk[arm + "1"], 1] - 0.25)


@pytest.mark.parametrize("clearance", ["-1", ".inf", "false"])
def test_invalid_hover_clearance(tmp_path, clearance):
    recipe = tmp_path / "invalid.yaml"
    recipe.write_text(f"base_rig: missing.glb\nrest_height: 1\nbody_plan: {{hover_height: {clearance}}}\n")
    with pytest.raises(ValueError, match="hover_height"):
        compile_creature(str(recipe), str(tmp_path / "out"))


def _sculpted_beast(lift: float = 0.0, long: float = 1.0) -> Skeleton:
    """As an automatic rigger delivers a sculpted animal: nothing quite symmetric, hind legs joined to the root of the tail, a bone for the snout."""
    joints = [("b0", -1, (0, 0.55, 0)), ("b1", 0, (0, 0.57, 0.3)), ("b2", 1, (0, 0.58, 0.6)), ("b3", 2, (0, 0.62, 0.8)), ("b4", 3, (0, 0.66, 1.0)),
              ("snout", 4, (0, 0.55, 1.3)), ("ear_l", 4, (0.08, 0.75, 1.0)), ("ear_r", 4, (-0.08, 0.75, 1.0)),
              ("fl1", 2, (0.17, 0.5, 0.62)), ("fl2", 8, (0.2, 0.25, 0.55)), ("fl3", 9, (0.2, 0.03, 0.62)), ("fl4", 10, (0.2, 0.0, 0.7)),
              ("fr1", 2, (-0.17, 0.5, 0.62)), ("fr2", 12, (-0.2, 0.27, 0.6)), ("fr3", 13, (-0.2, 0.03 + lift, 0.7)), ("fr4", 14, (-0.2, lift, 0.8)),
              ("back", 0, (0, 0.55, -0.05)),
              ("t1", 16, (0, 0.5, -0.23)), ("t2", 17, (0, 0.42, -0.5)), ("t3", 18, (0.03, 0.35, -0.8)), ("t4", 19, (0.06, 0.3, -1.0)),
              ("hl1", 16, (0.17, 0.52, -0.05)), ("hl2", 21, (0.2, 0.27, 0.05)), ("hl3", 22, (0.2, 0.1, -0.1)), ("hl4", 23, (0.2, 0.0, 0.0)),
              ("hr1", 16, (-0.196, 0.53, -0.05)), ("hr2", 25, (-0.2, 0.27, 0.03)), ("hr3", 26, (-0.2, 0.1, -0.12)), ("hr4", 27, (-0.2, 0.0, -0.02))]
    return Skeleton([j[0] for j in joints], [j[1] for j in joints], np.array([j[2] for j in joints], dtype=float) * [1, 1, long])


@pytest.mark.parametrize("lift", [0.0, 0.12])
def test_a_sculpted_beast_has_four_legs_one_tail_and_a_head_before_its_snout(lift):
    plan, sk = generic_plan(_sculpted_beast(lift))
    assert plan.archetype == "quadruped" and sorted(plan.supports()) == ["leg_bl", "leg_br", "leg_fl", "leg_fr"]
    assert sk.names[plan.head] == "b4" and plan.tails == ["tail"]
    tail = plan.limbs["tail"]
    assert [sk.names[i] for i in tail.ik] == ["t1", "t2"]     # the joint that carries the hind legs is not the tail's to swing



def test_a_long_body_does_not_lie_down_to_keep_its_feet_where_they_are():
    plan, sk = generic_plan(_sculpted_beast(long=2.2))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "creature_tail_whip.move.yaml")), load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml")))
    assert positions(sk, plan, clip)[:, plan.pelvis, 1].min() - sk.rest[:, 1].min() > 0.4 * plan.units["leg"]


def test_what_a_long_body_looks_at_is_ahead_of_its_head():
    plan, sk = generic_plan(_sculpted_beast(long=2.2))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "creature_idle.move.yaml")), load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml")))
    P = positions(sk, plan, clip)
    snout, head = sk.names.index("snout"), plan.head
    assert all(f[snout][2] > f[head][2] + 0.1 for f in P)
