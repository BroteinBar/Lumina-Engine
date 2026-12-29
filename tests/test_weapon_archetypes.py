# SPDX-License-Identifier: MPL-2.0
"""Weapon props per attack archetype: the procedural spear and recurve bow, the pinned KayKit staff,
the manifest fields they need (primary_hand, string, source_transform), the weapon track's
per-segment `weapon:` switch with `draw` / `aim`, and the archetype sampler carrying them."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os

import numpy as np
import pytest
import yaml

from lumina_compiler.gltf_io import Gltf
from lumina_compiler.sample_props import build_weapon_glb
from lumina_compiler.schemas import ManifestError, load_weapon_manifest, validate_choreography
from lumina_compiler.weapon_compiler import compile_weapon

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SAMPLES = os.path.join(ROOT, "project", "samples")
WEAPONS = os.path.join(SAMPLES, "weapons")


def _fetch_module():
    spec = importlib.util.spec_from_file_location("fetch_sample_assets", os.path.join(ROOT, "scripts", "fetch_sample_assets.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bounds(path):
    g = Gltf.load(path)
    world = g.node_world_matrices()
    pts = []
    for ni, n in enumerate(g.doc["nodes"]):
        if "mesh" in n:
            for pr in g.doc["meshes"][n["mesh"]]["primitives"]:
                p = g.read_accessor(pr["attributes"]["POSITION"])
                pts.append(p @ world[ni][:3, :3].T + world[ni][:3, 3])
    pts = np.vstack(pts)
    return pts.min(axis=0), pts.max(axis=0)


# ----------------------------------------------------------------------------------- props

@pytest.mark.parametrize("wid", ["lumina_spear", "lumina_recurve_bow"])
def test_procedural_props_are_deterministic_and_match_the_raw_files(wid):
    data = build_weapon_glb(wid)
    assert data == build_weapon_glb(wid)
    with open(os.path.join(SAMPLES, "raw", "weapons", wid + ".glb"), "rb") as fh:
        assert fh.read() == data


def test_bow_string_points_sit_on_the_limb_tips(tmp_path):
    out = tmp_path / "bow"
    compile_weapon(os.path.join(WEAPONS, "lumina_recurve_bow", "weapon.yaml"), str(out), log=lambda *_: None)
    b = json.load(open(out / "weapon_bundle.json"))
    assert b["archetype"] == "bow" and b["primary_hand"] == "left"
    lo, hi = _bounds(str(out / "weapon.glb"))
    st = next(p for p in b["parts"] if p["role"] == "string")      # the bowstring is a part (format 2)
    # the string runs the bow's full height, at the tips' x, behind the riser the hand holds
    assert st["top"][1] == pytest.approx(hi[1], abs=0.04) and st["bottom"][1] == pytest.approx(lo[1], abs=0.04)
    assert st["nock"][0] < b["sockets"]["primary_grip"]["pos"][0]
    assert 0.3 < st["draw_length"] < 0.8


def test_kaykit_staff_is_baked_to_fighter_scale(tmp_path):
    out = tmp_path / "staff"
    compile_weapon(os.path.join(WEAPONS, "kaykit_staff", "weapon.yaml"), str(out), log=lambda *_: None)
    lo, hi = _bounds(str(out / "weapon.glb"))
    src_lo, src_hi = _bounds(os.path.join(SAMPLES, "raw", "weapons", "kaykit_adventurers", "staff.gltf"))
    assert (hi[1] - lo[1]) == pytest.approx((src_hi[1] - src_lo[1]) * 0.62, rel=1e-3)
    b = json.load(open(out / "weapon_bundle.json"))
    # the head sockets lie on the scaled model
    assert lo[1] < b["sockets"]["blade_base"]["pos"][1] < b["sockets"]["blade_tip"]["pos"][1] <= hi[1] + 1e-3


def test_kaykit_weapon_files_match_their_pinned_hashes():
    mod = _fetch_module()
    for name, digest in mod.KAYKIT_WEAPON_FILES.items():
        path = os.path.join(SAMPLES, "raw", "weapons", "kaykit_adventurers", name)
        with open(path, "rb") as fh:
            assert hashlib.sha256(fh.read()).hexdigest() == digest, name


def test_existing_swords_default_to_the_right_hand_unchanged(tmp_path):
    out = tmp_path / "sword"
    compile_weapon(os.path.join(WEAPONS, "anime_sword_1h", "weapon.yaml"), str(out), log=lambda *_: None)
    b = json.load(open(out / "weapon_bundle.json"))
    assert b["primary_hand"] == "right" and "string" not in b and b["parts"] == []


# ----------------------------------------------------------------------------------- manifests

def _manifest(tmp_path, **over):
    m = yaml.safe_load(open(os.path.join(WEAPONS, "lumina_recurve_bow", "weapon.yaml")))
    m["source"] = os.path.join(SAMPLES, "raw", "weapons", "lumina_recurve_bow.glb")
    m.pop("output", None)
    for k, v in over.items():
        if v is None:
            m.pop(k, None)
        else:
            m[k] = v
    p = tmp_path / "weapon.yaml"
    p.write_text(yaml.safe_dump(m))
    return str(p)


@pytest.mark.parametrize("over, message", [
    ({"primary_hand": "both"}, "primary_hand"),
    ({"parts": None, "string": {"top": [0, 1, 0], "bottom": [0, -1, 0]}}, "string.nock"),     # a version-1 string block
    ({"parts": None, "string": {"top": [0, 1], "bottom": [0, -1, 0], "nock": [0, 0, 0]}}, "string.top"),
    ({"source_transform": {"scale": 0}}, "source_transform.scale"),
    ({"archetype": "Trebuchet!"}, "archetype must be a lower-case label"),   # any well-formed label is allowed
    ({"finger_preset": "jazz_hands"}, "unknown finger_preset"),
    ({"heavy_head": [0.98]}, "heavy_head is"),
    ({"heavy_head": [0.98, [0.1, 0.2]]}, "heavy_head is"),
])
def test_manifest_errors(tmp_path, over, message):
    with pytest.raises(ManifestError, match=message):
        load_weapon_manifest(_manifest(tmp_path, **over))


def test_a_heavy_head_reaches_the_runtime_and_other_weapons_have_none(tmp_path):
    for k, more in (("light", {}), ("heavy", {"heavy_head": [0.98, 0.17]}), ("block", {"heavy_head": [0.98, [0.15, 0.17, 0.3]]})):
        compile_weapon(_manifest(tmp_path, **more), str(tmp_path / k), log=lambda *_: None)
    read = lambda k: json.load(open(tmp_path / k / "weapon_bundle.json"))
    assert read("heavy")["heavy_head"] == [0.98, 0.17] and "heavy_head" not in read("light")
    assert read("block")["heavy_head"] == [0.98, [0.15, 0.17, 0.3]]


# ----------------------------------------------------------------------------------- weapon track

def _choreo(weapon_entries):
    return {"version": 1, "id": "w", "duration_ticks": 60, "caster": "left_0", "target": "right_0",
            "tracks": {"weapon": weapon_entries}}


def test_weapon_track_switch_fields_validate():
    good = _choreo([{"t": 0, "actor": "left_0", "weapon": "lumina_recurve_bow", "aim": 1.0, "draw": 0.5},
                    {"t": 30, "actor": "left_0", "weapon": "none", "finger_preset": "fist"}])
    assert validate_choreography(good, "good") == []
    bad = _choreo([{"t": 0, "actor": "left_0", "weapon": "Big Bow", "draw": 1.5, "aim": -1}])
    errs = validate_choreography(bad, "bad")
    assert any("weapon must be" in e for e in errs)
    assert any("draw must be" in e for e in errs) and any("aim must be" in e for e in errs)


def test_sampler_switches_to_compiled_props_per_archetype():
    d = yaml.safe_load(open(os.path.join(SAMPLES, "choreography", "archetype_sampler.yaml")))
    switches = [(e["t"], e["weapon"]) for e in d["tracks"]["weapon"] if "weapon" in e]
    assert [w for _, w in switches] == ["anime_greatsword_2h", "lumina_spear", "kaykit_staff",
                                        "lumina_recurve_bow", "none", "anime_sword_1h"]
    for _t, w in switches:
        if w != "none":
            assert os.path.isfile(os.path.join(WEAPONS, w, "weapon.yaml")), w
    # each prop arrives before the clip of its archetype begins
    clips = {c["clip"]: c["t"] for c in d["tracks"]["clips"] if c["actor"] == "left_0"}
    for (t, w), clip in zip(switches, ["2h_greatsword_cleave", "polearm_thrust", "staff_cast", "ranged_shoot", "unarmed_strike", "victory_pose"]):
        assert t <= clips[clip], (w, clip)
    errs = validate_choreography(copy.deepcopy(d), "archetype_sampler")
    assert errs == []
