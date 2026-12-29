# SPDX-License-Identifier: MPL-2.0
"""A plan says what pushes the body, and is checked before anything is drawn."""
import copy
from pathlib import Path

from lumina_compiler import choreography_plan as cp

GOOD = cp.load(str(Path(__file__).parents[1] / "project/samples/skills/leap_and_slam.plan.yaml"))


def said(change):
    m = copy.deepcopy(GOOD)
    change(m["beats"])
    return " | ".join(cp.check(m))


def test_the_sample_plan_holds():
    assert cp.check(GOOD) == []
    assert "seconds" in cp.told(GOOD)


def test_a_sword_on_one_side_and_a_chest_turned_to_the_other_is_caught():
    assert "behind his own back" in said(lambda b: b[2].update(blade=["low left", "back right"]))


def test_a_body_that_jumps_between_beats_is_caught():
    assert "does not jump there" in said(lambda b: b[3].update(chest=[60, 20]))


def test_a_leap_needs_a_foot_a_load_and_a_landing():
    assert "which foot" in said(lambda b: b[3].update(push="momentum"))
    assert "full speed" in said(lambda b: b.__delitem__(slice(0, 3)))
    assert "comes down" in said(lambda b: b.__delitem__(4))


def test_one_camera_and_no_stop_look_cheap():
    assert "at least three" in said(lambda b: [q.update(camera="side") for q in b])
    assert "nothing ever stops" in said(lambda b: b.__delitem__(5))


def test_a_new_version_may_not_be_poorer():
    play = lambda c, v: {"tracks": {"camera": [{"eye": 1}] * c, "vfx": [{}] * v}}
    assert len(cp.poorer(play(1, 1), play(10, 10))) == 2 and cp.poorer(play(9, 10), play(10, 10)) == []


def test_prompts_are_held_to_what_the_movement_model_understands():
    from lumina_compiler import attack
    said_ = []
    attack.said_well([[1.0, "jumps back"], [0.1, "A person jumps."], [1.0, "A person " + "very " * 30 + "jumps."]], "moves.x.said", said_.append)
    assert len(said_) == 3
    p = attack.plan({"said": [[1.5, "A person jumps."], [1.0, "A person stands still."]]})
    assert p["frames"] == [45, 30] and p["keys"] == [] and len(p["words"]) == 2


def test_a_body_that_starts_at_full_speed_is_told_from_one_that_sets_off():
    import numpy as np
    from lumina_compiler import attack
    names = ["Hips", "LeftToeBase", "RightToeBase", "LeftArm", "RightArm", "RightHand"]
    J = np.zeros((40, 6, 3)); J[:, 0, 1] = 0.9; J[:, 3, 0] = 0.2; J[:, 4, 0] = -0.2
    thrown = J.copy(); thrown[:, :, 2] += (np.arange(40) / 30 * 3.7)[:, None]
    eased = J.copy(); eased[:, :, 2] += ((np.arange(40) / 30) ** 2)[:, None]
    assert attack.natural(thrown, names)["start"] > 3 and attack.natural(eased, names)["start"] < 0.3


def test_full_turn_returns_to_guard():
    plan = cp.load(str(Path(__file__).parents[1] / "project/samples/demo/dunstan/faultline.plan.yaml"))
    assert cp.check(plan) == []
    assert sum(b.get("hits", 0) for b in plan["beats"]) == 2
