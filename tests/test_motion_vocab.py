# SPDX-License-Identifier: MPL-2.0
"""Tests for expanded motion generator vocabulary: bow draw/release, staff cast, knockdown, death,
and additional creature moves (charge, death)."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import numpy as np
import pytest

from lumina_compiler.motion_gen.body_plan import generic_plan, humanoid_plan
from lumina_compiler.motion_gen.moves import (
    PATHS,
    generate,
    load_move,
    load_profile,
    weapon_from_bundle,
)
from lumina_compiler.motion_gen.review import foot_slide, pose_distance, positions
from lumina_compiler.motion_gen.skeleton import Skeleton, generic_from_gltf, humanoid_from_bundle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "project", "samples")
HUMAN = os.path.join(SAMPLES, "compiled", "characters", "vroid_male")
MOVES = os.path.join(SAMPLES, "moves")
STYLES = os.path.join(SAMPLES, "styles")
BOW = os.path.join(SAMPLES, "compiled", "weapons", "lumina_recurve_bow")
STAFF = os.path.join(SAMPLES, "compiled", "weapons", "kaykit_staff")
WOLF = os.path.join(SAMPLES, "raw", "creatures", "mana_wolf.glb")


def _quadruped() -> Skeleton:
    joints = [
        ("root", -1, (0, 0, 0)), ("hip", 0, (0, 0.5, 0)), ("spine", 1, (0, 0.52, 0.3)), ("chest", 2, (0, 0.55, 0.6)),
        ("neck", 3, (0, 0.7, 0.75)), ("head", 4, (0, 0.8, 0.9)),
        ("upper_arm_l", 3, (0.1, 0.5, 0.6)), ("fore_arm_l", 6, (0.1, 0.25, 0.6)), ("hand_l", 7, (0.1, 0.0, 0.62)),
        ("upper_arm_r", 3, (-0.1, 0.5, 0.6)), ("fore_arm_r", 9, (-0.1, 0.25, 0.6)), ("hand_r", 10, (-0.1, 0.0, 0.62)),
        ("thigh_l", 1, (0.1, 0.45, 0)), ("shin_l", 12, (0.1, 0.22, 0.05)), ("foot_l", 13, (0.1, 0.0, 0.0)),
        ("thigh_r", 1, (-0.1, 0.45, 0)), ("shin_r", 15, (-0.1, 0.22, 0.05)), ("foot_r", 16, (-0.1, 0.0, 0.0)),
        ("tail1", 1, (0, 0.55, -0.1)), ("tail2", 18, (0, 0.6, -0.3)), ("tail3", 19, (0, 0.62, -0.5)),
    ]
    return Skeleton([j[0] for j in joints], [j[1] for j in joints], np.array([j[2] for j in joints], dtype=float))


def _frame(clip: dict, marker: str) -> int:
    return int(round(clip["markers"][marker] * (clip["frame_count"] - 1)))


def _assert_valid_clip(clip: dict) -> None:
    assert clip["schema_version"] == 1
    assert clip["frame_count"] >= 10
    assert len(clip["root"]) == clip["frame_count"]
    root = np.asarray(clip["root"], dtype=float)
    assert np.all(np.isfinite(root))
    assert clip["bones"], "clip must animate at least one bone"
    for name, qs in clip["bones"].items():
        assert len(qs) == clip["frame_count"], name
        arr = np.asarray(qs, dtype=float)
        assert np.all(np.isfinite(arr)), name
        norms = np.linalg.norm(arr, axis=1)
        assert np.allclose(norms, 1.0, atol=1e-3), (name, norms.min(), norms.max())


def test_draw_path_is_registered_and_weapon_bundle_reads_bow_metadata():
    assert "draw" in PATHS
    w = weapon_from_bundle(BOW)
    assert w.primary_hand == "left"
    assert w.draw_length == pytest.approx(0.55, abs=1e-4)


@pytest.mark.parametrize("style", ["light_quick", "heavy_deliberate"])
def test_bow_draw_release_extends_bow_hand_and_draws_string_hand(style: str):
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    w = weapon_from_bundle(BOW)
    move = load_move(os.path.join(MOVES, "bow_draw_release.move.yaml"))
    prof = load_profile(os.path.join(STYLES, style + ".style.yaml"))
    clip = generate(sk, plan, move, prof, w)
    _assert_valid_clip(clip)

    P = positions(sk, plan, clip)
    lh = sk.index["leftHand"]
    rh = sk.index["rightHand"]
    hold_f = _frame(clip, "hold")
    # Bow hand (left) extends forward toward +Z; draw hand (right) pulls behind it along -Z.
    assert P[hold_f, lh, 2] - P[0, lh, 2] > 0.18
    assert P[hold_f, lh, 2] - P[hold_f, rh, 2] > 0.35
    for limb, slide in foot_slide(sk, plan, clip).items():
        assert slide < 0.01, (limb, slide)
    m = clip["markers"]
    assert m["raise"] < m["draw"] < m["hold"] < m["release"] < m["recover"]
    assert m["release"] <= m["contact"] <= m["recover"]


def test_bow_draw_release_differs_across_styles_and_is_deterministic():
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    w = weapon_from_bundle(BOW)
    move = load_move(os.path.join(MOVES, "bow_draw_release.move.yaml"))
    quick_a = generate(sk, plan, move, load_profile(os.path.join(STYLES, "light_quick.style.yaml")), w)
    quick_b = generate(sk, plan, move, load_profile(os.path.join(STYLES, "light_quick.style.yaml")), w)
    heavy = generate(sk, plan, move, load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml")), w)
    assert json.dumps(quick_a, sort_keys=True) == json.dumps(quick_b, sort_keys=True)
    assert heavy["frame_count"] > quick_a["frame_count"] * 1.2
    assert pose_distance(heavy, quick_a) > 3.0


@pytest.mark.parametrize("style", ["light_quick", "heavy_deliberate"])
def test_staff_cast_channels_high_and_releases_forward(style: str):
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    w = weapon_from_bundle(STAFF)
    move = load_move(os.path.join(MOVES, "staff_cast.move.yaml"))
    prof = load_profile(os.path.join(STYLES, style + ".style.yaml"))
    clip = generate(sk, plan, move, prof, w)
    _assert_valid_clip(clip)

    P = positions(sk, plan, clip)
    rh = sk.index["rightHand"]
    hold_f = _frame(clip, "hold")
    contact_f = _frame(clip, "contact")
    assert P[hold_f, rh, 1] > P[0, rh, 1] + 0.15       # staff hand raised during channel
    assert P[contact_f, rh, 2] > P[hold_f, rh, 2] + 0.1  # drives forward on release
    for limb, slide in foot_slide(sk, plan, clip).items():
        assert slide < 0.01, (limb, slide)


@pytest.mark.parametrize("style", ["light_quick", "heavy_deliberate"])
def test_knockdown_drops_deeply_then_recovers(style: str):
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    move = load_move(os.path.join(MOVES, "knockdown.move.yaml"))
    prof = load_profile(os.path.join(STYLES, style + ".style.yaml"))
    clip = generate(sk, plan, move, prof)
    _assert_valid_clip(clip)

    P = positions(sk, plan, clip)
    leg = plan.units["leg"]
    hip_y = P[:, plan.pelvis, 1]
    rest_y = float(sk.rest[plan.pelvis, 1])
    down_f = _frame(clip, "down")
    assert (rest_y - hip_y[down_f]) / leg > 0.65        # dropped onto floor
    assert abs(hip_y[-1] - rest_y) / leg < 0.12         # recovered to standing height


@pytest.mark.parametrize("style", ["light_quick", "heavy_deliberate"])
def test_death_collapses_and_stays_down(style: str):
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    move = load_move(os.path.join(MOVES, "death.move.yaml"))
    prof = load_profile(os.path.join(STYLES, style + ".style.yaml"))
    clip = generate(sk, plan, move, prof)
    _assert_valid_clip(clip)

    P = positions(sk, plan, clip)
    leg = plan.units["leg"]
    hip_y = P[:, plan.pelvis, 1]
    assert (hip_y[0] - hip_y[-1]) / leg > 0.55          # remains collapsed on the floor
    settle_f = _frame(clip, "settle")
    assert abs(hip_y[-1] - hip_y[settle_f]) / leg < 0.05


@pytest.mark.parametrize("style", ["light_quick", "heavy_deliberate"])
def test_creature_charge_and_death_on_quadruped(style: str):
    plan, sk = generic_plan(_quadruped())
    prof = load_profile(os.path.join(STYLES, style + ".style.yaml"))

    charge = generate(sk, plan, load_move(os.path.join(MOVES, "creature_charge.move.yaml")), prof)
    _assert_valid_clip(charge)
    P = positions(sk, plan, charge)
    impact_f = _frame(charge, "contact")
    assert (P[impact_f, plan.head, 2] - P[0, plan.head, 2]) / plan.units["leg"] > 0.35

    cdeath = generate(sk, plan, load_move(os.path.join(MOVES, "creature_death.move.yaml")), prof)
    _assert_valid_clip(cdeath)
    Pd = positions(sk, plan, cdeath)
    hip_y = Pd[:, plan.pelvis, 1]
    rest_y = float(sk.rest[plan.pelvis, 1])
    assert (rest_y - hip_y[-1]) / plan.units["leg"] > 0.65


@pytest.mark.skipif(not os.path.exists(WOLF), reason="run scripts/fetch_sample_assets.py")
def test_creature_charge_and_death_on_wolf_with_jaw():
    plan, sk = generic_plan(generic_from_gltf(WOLF))
    prof = load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml"))

    charge = generate(sk, plan, load_move(os.path.join(MOVES, "creature_charge.move.yaml")), prof)
    _assert_valid_clip(charge)
    cdeath = generate(sk, plan, load_move(os.path.join(MOVES, "creature_death.move.yaml")), prof)
    _assert_valid_clip(cdeath)
    jaw = np.array(cdeath["bones"]["jaw"])
    opening = np.degrees(2 * np.arccos(np.clip(np.abs(jaw[:, 3]), 0, 1)))
    assert opening[-1] > 15.0                           # jaw slackens on collapse


def test_generated_vocab_clips_pass_motion_inventory(tmp_path):
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    prof = load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml"))
    specs = [
        ("bow_draw_release", weapon_from_bundle(BOW)),
        ("staff_cast", weapon_from_bundle(STAFF)),
        ("knockdown", None),
        ("death", None),
    ]
    for name, w in specs:
        clip = generate(sk, plan, load_move(os.path.join(MOVES, name + ".move.yaml")), prof, w)
        (tmp_path / f"{name}.lumina_motion.json").write_text(json.dumps(clip), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "qa", "motion_inventory.py"), str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(proc.stdout)
    assert report["ok"] is True
    assert len(report["motions"]) == 4
