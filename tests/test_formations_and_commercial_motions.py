# SPDX-License-Identifier: MPL-2.0
"""tests: data-driven formations, glTF motion retargeting and the commercial licence gate.

Formation geometry is verified against the real GDScript implementation by dumping
``LuminaFormationPreset`` through a headless Redot run (skipped when no engine binary is
available); everything else is pure Python against the compiler package.
"""
from __future__ import annotations

import json
import math
import os
import subprocess

import pytest

from lumina_compiler.motion_retargeter import (
    choreography_commercial_errors,
    compile_motion,
    license_is_commercial_safe,
)
from lumina_compiler.schemas import ManifestError, load_yaml
from scripts.engine import REDOT
from test_motion_and_stage import write_manifest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SAMPLES = os.path.join(ROOT, "project", "samples")
MOTIONS_CC0 = os.path.join(SAMPLES, "motions_cc0")
CHOREO = os.path.join(SAMPLES, "choreography")


SLOT_SPACING = 1.1  # LuminaStage.slot_spacing default
ALL_SLOTS = ["left_0", "left_1", "left_2", "left_3",
             "right_0", "right_1", "right_2", "right_3"]


def _world_xz(preset: dict, slot: str) -> tuple[float, float]:
    """Replicates the stage formula: origin = (-side * (slot_spacing + x), 0, z)."""
    side = -1.0 if slot.startswith("right") else 1.0
    st = preset.get("slots", {}).get(slot, {"x": 0.0, "z": 0.0})
    return (-side * (SLOT_SPACING + float(st.get("x", 0.0))), float(st.get("z", 0.0)))


# ---------------------------------------------------------------------------------------------
# Licence gate
# ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "CC0-1.0", "MIT", "BSD-3-Clause", "Apache-2.0", "Public Domain",
    "CC-BY 4.0", "CMU Graphics Lab Motion Capture Database",
    "Royalty-free for any purpose", "No rights reserved",
])
def test_commercial_safe_licences_accept(text):
    assert license_is_commercial_safe(text) is True


@pytest.mark.parametrize("text", [
    "CC-BY-NC-4.0 (non-commercial)", "CC-BY-NC-SA", "Non-commercial use only",
    "unknown", "", None, "GPLv3 (copyleft, not listed)",
])
def test_commercial_safe_licences_reject(text):
    assert license_is_commercial_safe(str(text or "")) is False


def test_commercial_only_rejects_a_non_commercial_bvh(tmp_path):
    manifest = write_manifest(tmp_path, license="CC-BY-NC-4.0", attribution="somebody")
    with pytest.raises(ManifestError):
        compile_motion(manifest, str(tmp_path / "x.lumina_motion.json"), commercial_only=True)


def test_commercial_only_accepts_cc0_glb(tmp_path):
    manifest = os.path.join(MOTIONS_CC0, "2h_greatsword_cleave", "motion.yaml")
    res = compile_motion(manifest, str(tmp_path / "cleave.lumina_motion.json"))
    assert res["frames"] > 50


def test_a_non_commercial_bvh_still_compiles_without_the_gate(tmp_path):
    manifest = write_manifest(tmp_path, license="CC-BY-NC-4.0", attribution="somebody")
    res = compile_motion(manifest, str(tmp_path / "ready.lumina_motion.json"))
    assert res["frames"] > 0


# ---------------------------------------------------------------------------------------------
# glTF retargeting output invariants
# ---------------------------------------------------------------------------------------------

def test_glb_retarget_output_invariants(tmp_path):
    manifest = os.path.join(MOTIONS_CC0, "1h_sword_slash", "motion.yaml")
    out = str(tmp_path / "slash.lumina_motion.json")
    compile_motion(manifest, out)
    clip = json.load(open(out, encoding="utf-8"))
    assert clip["schema_version"] == 1
    assert clip["animation"] == "Melee_1H_Attack_Slice_Diagonal"
    assert clip["fps"] == 60.0
    assert clip["license"] == "CC0-1.0"
    frames = clip["frame_count"]
    assert frames > 30
    assert len(clip["root"]) == frames
    assert clip["root"][0] == [0.0, 0.0, 0.0]  # root motion normalised to the first frame
    for bone in ("hips", "spine", "chest", "head", "rightUpperArm", "rightHand",
                 "leftUpperLeg", "leftFoot", "rightFoot"):
        assert bone in clip["bones"], "missing bone %s" % bone
        assert len(clip["bones"][bone]) == frames
    assert 0.15 < clip["hip_height"] < 0.95
    for side in ("left", "right"):
        contacts = clip["contacts"][side]
        assert isinstance(contacts, list) and contacts
        assert all(0 <= c < frames for c in contacts)


def test_glb_manifest_without_animation_name_is_rejected(tmp_path):
    manifest = tmp_path / "motion.yaml"
    src = os.path.join(MOTIONS_CC0, "idle_ready", "motion.yaml")
    text = open(src, encoding="utf-8").read().replace("animation: Idle_A\n", "")
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(ManifestError):
        compile_motion(str(manifest), str(tmp_path / "o.json"))


# ---------------------------------------------------------------------------------------------
# Choreography-level commercial gate
# ---------------------------------------------------------------------------------------------

def test_cc0_choreographies_pass_the_commercial_gate():
    for name in ("archetype_sampler.yaml", "ranged_volley_4v4.yaml", "aoe_ultimate_4v4.yaml"):
        data = load_yaml(os.path.join(CHOREO, name))
        assert choreography_commercial_errors(data, SAMPLES, name) == [], name


def test_a_play_with_a_non_commercial_clip_fails_the_gate(tmp_path):
    folder = tmp_path / "motions" / "walk"
    folder.mkdir(parents=True)
    write_manifest(folder, license="CC-BY-NC-4.0", attribution="somebody")
    data = {"tracks": {"clips": [{"t": 0, "actor": "caster", "clip": "walk"}]}}
    errs = choreography_commercial_errors(data, str(tmp_path), "fake.yaml")
    assert errs and any("not commercial-safe" in e for e in errs)


@pytest.mark.parametrize("name", ["combo_3hit_1h", "fx_showcase_1v1", "ultimate_s3_2h"])
def test_the_sample_fights_may_be_used_in_any_game(name):
    assert choreography_commercial_errors(load_yaml(os.path.join(CHOREO, name + ".yaml")), SAMPLES, name) == []


def test_clip_without_manifest_is_reported():
    data = {"tracks": {"clips": [{"t": 0, "actor": "caster", "clip": "no_such_clip"}]}}
    errs = choreography_commercial_errors(data, SAMPLES, "fake.yaml")
    assert errs and any("has no motion manifest" in e for e in errs)


# ---------------------------------------------------------------------------------------------
# Formation presets (dumped from the real GDScript through headless Redot)
# ---------------------------------------------------------------------------------------------

_DUMP_SCRIPT = r"""
extends SceneTree
func _init():
	var out := {"presets": {}}
	for name in LuminaFormationPreset.PRESETS:
		var p: Dictionary = LuminaFormationPreset.PRESETS[name]
		var entry := {"camera": p.get("camera", {}),
			"focus_on_play": bool(p.get("focus_on_play", false)),
			"slots": {}}
		for slot in p.get("slots", {}):
			var s: Dictionary = p["slots"][slot]
			entry["slots"][slot] = {"x": float(s.get("x", 0.0)), "z": float(s.get("z", 0.0)),
				"scale": float(s.get("scale", 1.0))}
		out["presets"][name] = entry
	print("PRESET_DUMP_JSON:" + JSON.stringify(out))
	quit(0)
"""


@pytest.fixture(scope="module")
def presets():
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available for the formation dump")
    home = os.path.join(HERE, "..", ".work", "track_f", "home")
    os.makedirs(home, exist_ok=True)
    script = os.path.join(ROOT, "project", "_preset_dump_tmp.gd")
    with open(script, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_DUMP_SCRIPT)
    env = dict(os.environ, HOME=home)
    try:
        proc = subprocess.run(
            [REDOT, "--headless", "--path", "project", "--script", "res://_preset_dump_tmp.gd"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    finally:
        os.remove(script)
    line = next((l for l in proc.stdout.splitlines() if l.startswith("PRESET_DUMP_JSON:")), None)
    assert line is not None, "formation dump failed:\n%s\n%s" % (proc.stdout, proc.stderr)
    return json.loads(line[len("PRESET_DUMP_JSON:"):])["presets"]


def test_duel_1v1_reproduces_legacy_geometry(presets):
    duel = presets["duel_1v1"]
    assert duel["camera"] == {"pitch_deg": 0.0, "distance": 8.0, "height": 1.15,
                              "fov": 22.0, "z_flatten": 0.5}
    assert duel["focus_on_play"] is False
    # front vanguard on the centre line, stagger behind it
    assert _world_xz(duel, "left_0") == pytest.approx((-SLOT_SPACING, 0.0))
    assert _world_xz(duel, "right_0") == pytest.approx((SLOT_SPACING, 0.0))
    assert _world_xz(duel, "left_1") == pytest.approx((-SLOT_SPACING - 0.7, -0.7))
    assert _world_xz(duel, "left_3") == pytest.approx((-SLOT_SPACING - 1.5, -1.3))


def test_diamond_slots_are_well_separated(presets):
    dia = presets["diamond_4v4"]
    pos = {s: _world_xz(dia, s) for s in ALL_SLOTS}
    # every slot distinct, no two fighters within one body width of each other
    for i, a in enumerate(ALL_SLOTS):
        for b in ALL_SLOTS[i + 1:]:
            d = math.dist(pos[a], pos[b])
            assert d >= 1.0, "slots %s/%s only %.2f m apart" % (a, b, d)
    # left team left of the centre line, right team right of it
    assert all(pos[s][0] < 0 for s in ALL_SLOTS if s.startswith("left"))
    assert all(pos[s][0] > 0 for s in ALL_SLOTS if s.startswith("right"))


def test_diamond_slot_roles(presets):
    dia = presets["diamond_4v4"]
    for side in ("left", "right"):
        p0, p1, p2, p3 = (_world_xz(dia, "%s_%d" % (side, i)) for i in range(4))
        # vanguard: closest to the centre line, mid depth
        assert abs(p0[0]) < min(abs(p1[0]), abs(p2[0]), abs(p3[0]))
        # top-mid sits deeper (-Z, higher on screen under the elevated camera) than bottom-mid
        assert p1[1] < 0.0 < p2[1]
        # back anchor: furthest out on X, framed in the Z gap between the two mid slots
        assert abs(p3[0]) > max(abs(p1[0]), abs(p2[0]))
        assert min(p1[1], p2[1]) < p3[1] < max(p1[1], p2[1])


def test_diamond_framing_covers_all_eight_fighters(presets):
    dia = presets["diamond_4v4"]
    cam = dia["camera"]
    assert cam["pitch_deg"] < 0.0  # elevated camera
    aspect = 1280.0 / 720.0
    half_w = math.tan(math.radians(cam["fov"]) / 2.0) * cam["distance"] * aspect
    max_x = max(abs(_world_xz(dia, s)[0]) for s in ALL_SLOTS)
    assert max_x + 0.45 <= half_w, "diamond wider than the frame (%.2f vs %.2f)" % (max_x, half_w)
    # fighter silhouette height as a fraction of the frame (character ~1.6 m tall)
    visible_h = 2.0 * math.tan(math.radians(cam["fov"]) / 2.0) * cam["distance"]
    frac = 1.6 / visible_h
    assert 0.30 <= frac <= 0.42, "framing %.1f%% outside the 32-38%% target band" % (frac * 100)


def test_boss_preset_scales_the_boss_slot(presets):
    boss = presets["boss_4v1"]
    assert boss["slots"]["right_0"]["scale"] >= 1.5
    # the four player slots keep the diamond spacing
    for slot in ("left_0", "left_1", "left_2", "left_3"):
        assert boss["slots"][slot]["x"] == presets["diamond_4v4"]["slots"][slot]["x"]
        assert boss["slots"][slot]["z"] == presets["diamond_4v4"]["slots"][slot]["z"]