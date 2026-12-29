# SPDX-License-Identifier: MPL-2.0
"""Generated motion: body plans by structure, the pose solver, and moves x style profiles."""
from __future__ import annotations

import json
import os

import numpy as np
import pytest

from lumina_compiler.motion_gen.body_plan import generic_plan, humanoid_plan
from lumina_compiler.motion_gen.moves import generate, load_move, load_profile, weapon_from_bundle
from lumina_compiler.motion_gen.review import foot_slide, pose_distance, positions
from lumina_compiler.motion_gen.skeleton import Skeleton, generic_from_gltf, humanoid_from_bundle
from lumina_compiler.motion_gen.solver import Goals, LimbGoal, solve

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "project", "samples")
HUMAN = os.path.join(SAMPLES, "compiled", "characters", "vroid_male")
FOX = os.path.join(SAMPLES, "raw", "creatures", "Fox.glb")
MOVES = os.path.join(SAMPLES, "moves")
STYLES = os.path.join(SAMPLES, "styles")
GREATSWORD = os.path.join(SAMPLES, "compiled", "weapons", "anime_greatsword_2h")

needs_fox = pytest.mark.skipif(not os.path.exists(FOX), reason="run scripts/fetch_sample_assets.py")


def quadruped() -> Skeleton:
    """A small dog-like rig whose front legs are named like arms, as many real rigs are."""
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


def test_a_quadruped_is_read_by_structure_not_names():
    plan, sk = generic_plan(quadruped())
    N = sk.names
    legs = sorted(n for n, l in plan.limbs.items() if l.role == "leg")
    assert legs == ["leg_bl", "leg_br", "leg_fl", "leg_fr"]          # "arm"-named front limbs are legs
    assert N[plan.pelvis] == "hip" and N[plan.head] == "head"
    assert [N[j] for j in plan.spine] == ["spine", "chest"]
    assert plan.tails == ["tail"]
    assert plan.limbs["leg_fl"].side == 1 and plan.limbs["leg_fr"].side == -1


def test_a_body_facing_another_way_is_turned_into_the_body_frame():
    sk = quadruped()
    turned = Skeleton(list(sk.names), list(sk.parent), sk.rest[:, [2, 1, 0]] * np.array([-1, 1, 1]))   # faces -X
    plan, aligned = generic_plan(turned)
    to_head = aligned.rest[plan.head] - aligned.rest[plan.pelvis]
    assert to_head[2] > 0.5 and abs(to_head[0]) < 1e-6


@needs_fox
def test_the_fox_sample_has_four_legs_and_a_tail():
    plan, _ = generic_plan(generic_from_gltf(FOX))
    assert sorted(n for n, l in plan.limbs.items() if l.role == "leg") == ["leg_bl", "leg_br", "leg_fl", "leg_fr"]
    assert plan.tails == ["tail"]


def test_the_solver_reaches_its_targets_with_hinged_limbs():
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    ix = sk.index
    hand, foot = np.array([-0.05, 1.25, 0.5]), sk.rest[ix["leftFoot"]]
    g = Goals(pelvis_pos=sk.rest[ix["hips"]] + [0, -0.1, 0], twist=25, bend=10,
              limbs={"arm_r": LimbGoal(target=hand), "leg_l": LimbGoal(target=foot, end_rot=np.eye(3))})
    W = solve(sk, plan, g)
    P = sk.fk(W, plan.pelvis, g.pelvis_pos)
    assert np.linalg.norm(P[ix["rightHand"]] - hand) < 1e-6
    assert np.linalg.norm(P[ix["leftFoot"]] - foot) < 1e-6
    for R in W:
        assert np.allclose(R @ R.T, np.eye(3), atol=1e-9) and np.linalg.det(R) > 0.999
    # the knee bends forward, not sideways or backward
    knee = P[ix["leftLowerLeg"]] - 0.5 * (P[ix["leftUpperLeg"]] + P[ix["leftFoot"]])
    assert knee[2] > 0.05 and abs(knee[0]) < 0.05


def _gen(move: str, style: str, weapon=None):
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    clip = generate(sk, plan, load_move(os.path.join(MOVES, move + ".move.yaml")),
                    load_profile(os.path.join(STYLES, style + ".style.yaml")), weapon)
    return sk, plan, clip


def test_generation_is_deterministic():
    _, _, a = _gen("fist_straight", "light_quick")
    _, _, b = _gen("fist_straight", "light_quick")
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_two_styles_make_measurably_different_moves():
    w = weapon_from_bundle(GREATSWORD)
    _, _, heavy = _gen("blade_overhead_cleave", "heavy_deliberate", w)
    _, _, quick = _gen("blade_overhead_cleave", "light_quick", w)
    assert heavy["frame_count"] > quick["frame_count"] * 1.3       # the heavy style takes its time
    assert pose_distance(heavy, quick) > 6.0                         # and holds different poses


def test_planted_supports_stay_planted_and_contact_falls_in_the_strike():
    w = weapon_from_bundle(GREATSWORD)
    sk, plan, clip = _gen("blade_overhead_cleave", "heavy_deliberate", w)
    for limb, slide in foot_slide(sk, plan, clip).items():
        assert slide < 0.01, (limb, slide)                            # under 1% of a leg length
    m = clip["markers"]
    assert m["strike"] < m["contact"] < m["follow"]
    assert clip["full_rotation"] is True and clip["rig"] == "humanoid"


def test_a_kick_lifts_only_after_the_support_is_set():
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    move = {"id": "test_kick", "striker": "foot", "params": {"target_distance": 1.0, "plane_tilt": 20},
            "initial": {"lift": 0.0, "extend": 0.0, "swing": 60},
            "phases": [{"name": "windup", "duration": 0.2, "keys": {"lift": 1.0, "extend": 0.2}},
                       {"name": "strike", "duration": 0.08, "ease": "snap", "keys": {"extend": 1.0, "swing": 0}},
                       {"name": "recover", "duration": 0.2, "keys": {"lift": 0.0, "extend": 0.0, "swing": 60}}]}
    clip = generate(sk, plan, move, load_profile({"id": "t", "seed": 1}))
    P = positions(sk, plan, clip)
    kick = plan.limbs["leg_r"].effector
    assert clip["contacts"]["right"][0] == 1 and 0 in clip["contacts"]["right"]
    assert P[:, kick, 1].max() - P[0, kick, 1] > 0.3                # the foot really leaves the floor
    assert foot_slide(sk, plan, clip)["leg_l"] < 0.01               # the support stays put


def test_a_variant_profile_inherits_its_base(tmp_path):
    (tmp_path / "base.style.yaml").write_text("id: base\nseed: 3\nlead_side: left\ntraits: {tempo: 0.2, weight: 0.8}\n")
    (tmp_path / "twin.style.yaml").write_text("id: twin\nbase: base\ntraits: {tempo: 0.9}\n")
    p = load_profile(str(tmp_path / "twin.style.yaml"))
    assert p.id == "twin" and p.lead_side == "left" and p.trait("weight") == 0.8 and p.trait("tempo") == 0.9


@needs_fox
def test_creature_moves_generate_on_the_fox():
    plan, sk = generic_plan(generic_from_gltf(FOX))
    prof = load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml"))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "creature_bite_lunge.move.yaml")), prof)
    assert clip["rig"] == "generic" and "b_Head_05" in clip["bones"]
    P = positions(sk, plan, clip)
    c = int(round(clip["markers"]["contact"] * (clip["frame_count"] - 1)))
    assert P[c, plan.head, 2] - P[0, plan.head, 2] > 0.3 * plan.units["leg"]     # the head drives forward
    slide = foot_slide(sk, plan, clip)
    assert slide["leg_bl"] < 0.01 and slide["leg_br"] < 0.01                      # the hind legs hold


@needs_fox
def test_the_creature_compiler_writes_a_generic_rig(tmp_path):
    from lumina_compiler.cli import main
    assert main(["creature", FOX, "--out", str(tmp_path), "--id", "fox", "--hip-height", "0.55"]) == 0
    rig = json.load(open(tmp_path / "lumina_rig.json"))
    assert rig["rig_kind"] == "generic" and rig["body_plan"]["pelvis"] == "b_Hip_01"
    assert set(rig["body_plan"]["limbs"]) == {"leg_bl", "leg_br", "leg_fl", "leg_fr", "tail"}
    assert (tmp_path / "model.glb").exists() and rig["materials"][0]["albedo_texture"].startswith("textures/")


WOLF = os.path.join(SAMPLES, "raw", "creatures", "mana_wolf.glb")


@pytest.mark.skipif(not os.path.exists(WOLF), reason="run scripts/fetch_sample_assets.py")
def test_the_wolf_reads_with_its_jaw_and_without_its_eyelids_as_limbs():
    plan, sk = generic_plan(generic_from_gltf(WOLF))
    N = sk.names
    assert N[plan.head] == "head" and N[plan.jaw] == "jaw"
    assert [N[j] for j in plan.neck] == ["neck", "head"]
    assert sorted(plan.limbs) == ["leg_bl", "leg_br", "leg_fl", "leg_fr", "tail"]   # eyes, ears, lids are features


@pytest.mark.skipif(not os.path.exists(WOLF), reason="run scripts/fetch_sample_assets.py")
def test_a_bite_opens_the_jaw_and_snaps_it_shut_at_contact():
    plan, sk = generic_plan(generic_from_gltf(WOLF))
    prof = load_profile(os.path.join(STYLES, "light_quick.style.yaml"))
    clip = generate(sk, plan, load_move(os.path.join(MOVES, "creature_bite_lunge.move.yaml")), prof)
    jaw = np.array(clip["bones"]["jaw"])
    opening = np.degrees(2 * np.arccos(np.clip(np.abs(jaw[:, 3]), 0, 1)))
    hold = int(round(clip["markers"]["hold"] * (clip["frame_count"] - 1)))
    contact = int(round(clip["markers"]["contact"] * (clip["frame_count"] - 1)))
    assert opening[hold] > 20 and opening[contact] < 6                # open on the wind-up, shut on the bite


def _clip(move, style, weapon=None, rig=None):
    if rig:
        plan, sk = generic_plan(generic_from_gltf(rig))
    else:
        sk = humanoid_from_bundle(HUMAN)
        plan = humanoid_plan(sk)
    clip = generate(sk, plan, load_move(os.path.join(MOVES, move + ".move.yaml")),
                    load_profile(os.path.join(STYLES, style + ".style.yaml")), weapon)
    return sk, plan, clip


def _frame(clip, marker):
    return int(round(clip["markers"][marker] * (clip["frame_count"] - 1)))


def test_a_thrust_drives_the_hand_straight_at_the_target():
    sk, plan, clip = _clip("blade_thrust", "heavy_deliberate", weapon_from_bundle(GREATSWORD))
    P = positions(sk, plan, clip)
    hand = sk.index["rightHand"]
    s, c = _frame(clip, "strike"), _frame(clip, "contact")
    path = P[s:c + 1, hand] - P[s:c + 1, plan.pelvis]
    assert path[-1, 2] - path[0, 2] > 0.25                        # the hand drives forward
    assert abs(path[-1, 0] - path[0, 0]) < 0.3                    # and does not sweep sideways


def test_a_kick_lifts_the_rear_foot_and_the_support_holds():
    sk, plan, clip = _clip("kick_roundhouse", "heavy_deliberate")
    P = positions(sk, plan, clip)
    kick = plan.limbs["leg_r"].effector
    assert P[_frame(clip, "contact"), kick, 1] - P[0, kick, 1] > 0.5   # well off the floor at contact
    assert foot_slide(sk, plan, clip)["leg_l"] < 0.01


def test_reactions_give_less_on_a_heavy_body():
    def lean_back(style):
        sk, plan, clip = _clip("react_hit_heavy", style)
        P = positions(sk, plan, clip)
        head = P[:, plan.head] - P[:, plan.pelvis]
        return float(-(head[:, 2] - head[0, 2]).min())               # how far the head is thrown back
    assert lean_back("light_quick") > 1.6 * lean_back("heavy_deliberate")


def test_an_idle_loops_seamlessly():
    sk, plan, clip = _clip("idle_unarmed", "light_quick")
    assert clip.get("loop") is True
    for name, qs in clip["bones"].items():
        assert np.allclose(qs[0], qs[-1], atol=2e-3), name
    assert np.allclose(clip["root"][0], clip["root"][-1], atol=1e-3)


@pytest.mark.skipif(not os.path.exists(WOLF), reason="run scripts/fetch_sample_assets.py")
def test_a_creature_claws_with_a_front_leg_and_roars_with_its_head_up():
    sk, plan, clip = _clip("creature_claw_swipe", "heavy_deliberate", rig=WOLF)
    P = positions(sk, plan, clip)
    paw = plan.limbs["leg_fl"].effector
    hold = _frame(clip, "strike")
    assert P[hold, paw, 1] - P[0, paw, 1] > 0.2 * plan.units["leg"]           # the paw is raised
    assert foot_slide(sk, plan, clip)["leg_bl"] < 0.01
    sk, plan, clip = _clip("creature_roar", "heavy_deliberate", rig=WOLF)
    jaw = np.array(clip["bones"]["jaw"])
    assert np.degrees(2 * np.arccos(np.clip(np.abs(jaw[_frame(clip, "hold"), 3]), 0, 1))) > 30


PRIORS = os.path.join(MOVES, "reference_priors.json")


@pytest.mark.parametrize("move", ["blade_overhead_cleave", "blade_horizontal_slash", "blade_thrust", "kick_roundhouse"])
def test_sample_moves_stay_within_the_reference_at_full_commitment(move):
    from lumina_compiler.motion_gen.review import reference_check
    m = load_move(os.path.join(MOVES, move + ".move.yaml"))
    sk, plan, clip = _clip(move, "heavy_deliberate", weapon_from_bundle(GREATSWORD))
    assert reference_check(sk, plan, clip, json.load(open(PRIORS)), m["reference"]) == []


def test_a_move_far_beyond_the_reference_is_flagged():
    from lumina_compiler.motion_gen.review import reference_check
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    move = load_move(os.path.join(MOVES, "blade_thrust.move.yaml"))
    for ph in move["phases"]:
        if ph["name"] == "strike":
            ph["keys"]["lunge"] = 1.2                       # over a leg length of travel in a thrust
    clip = generate(sk, plan, move, load_profile(os.path.join(STYLES, "heavy_deliberate.style.yaml")),
                    weapon_from_bundle(GREATSWORD))
    warnings = reference_check(sk, plan, clip, json.load(open(PRIORS)), "thrust")
    assert any(w.startswith("lunge_max") for w in warnings), warnings



def test_a_raised_hand_can_face_the_hat_it_holds():
    """`palms` turns an open hand about its own line: the raised left palm looks at the head, and the hand does not move."""
    from lumina_compiler.motion_gen.review import I3, _quat_mat
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    move, style = load_move(os.path.join(MOVES, "idle_playful.move.yaml")), load_profile({"id": "t", "seed": 1})
    plain = {**move, "params": {k: v for k, v in move["params"].items() if k != "palms"}}

    def inward(clip):
        W = {}
        for j in sk.order:
            q = clip["bones"].get(sk.names[j])
            local, p = _quat_mat(q[0]) if q else I3, sk.parent[j]
            W[j] = local if (p < 0 or j == plan.pelvis) else W[p] @ local
        hand, P = sk.names.index("leftHand"), positions(sk, plan, clip)[0]
        to_head = P[sk.names.index("head")] - P[hand]
        return float((W[hand] @ np.array([0, -1.0, 0])) @ to_head / np.linalg.norm(to_head)), P[hand]
    (turned, at), (rest, was) = inward(generate(sk, plan, move, style)), inward(generate(sk, plan, plain, style))
    assert turned > 0.5 > rest
    np.testing.assert_allclose(at, was, atol=1e-3)


def test_a_heavy_body_keeps_its_knees_ahead():
    """Wide hips over close feet: the rest legs slope inward, and that slope is not the way a knee bends."""
    from lumina_compiler.motion_gen import solver
    sk = humanoid_from_bundle(HUMAN)
    plan = humanoid_plan(sk)
    limb = next(l for n, l in plan.limbs.items() if l.role == "leg" and l.side > 0)
    hip, knee, foot = limb.ik[0], limb.ik[1], limb.effector
    sk.rest = sk.rest.copy()
    sk.rest[knee][0] = sk.rest[hip][0] - 0.06
    sk.rest[foot][0] = sk.rest[knee][0] + 0.01
    sk.rest[knee][2] = (sk.rest[hip][2] + sk.rest[foot][2]) / 2
    W = np.tile(np.eye(3), (len(sk.rest), 1, 1))
    solver._solve_limb(sk, limb, solver.LimbGoal(target=sk.rest[foot] + np.array([0.08, 0.06, 0.0])), W, sk.rest.copy())
    ahead = W[hip] @ np.array([0.0, 0.0, 1.0])
    assert abs(np.degrees(np.arctan2(ahead[0], ahead[2]))) < 25
