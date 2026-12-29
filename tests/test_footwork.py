# SPDX-License-Identifier: MPL-2.0
"""Feet that stand, a trunk that turns, an arm that swings a blade, and paintings of the wrong thing."""
import numpy as np
import pytest

from lumina_compiler import attack, footwork
from lumina_compiler.drawn_garment import FITS, covers


def rows(left, right, hips, burn=0.0, yaw=(0.0, 0.0)):
    return {"ankle": 0.12, "hits": [], "rows": [[i, h, l, r, [0, 1, 0], burn, 0.0, 30.0, *yaw] for i, (l, r, h) in enumerate(zip(left, right, hips))]}


def test_a_body_that_glides_on_standing_feet_is_reported_and_a_still_one_is_not():
    n = 60
    x = np.linspace(0, 0.8, n)
    glide = rows([[v + 0.3, 0.12, 0] for v in x], [[v - 0.3, 0.12, 0] for v in x], [[v, 0.9, 0] for v in x])
    assert sum("slides" in w for w in footwork.check(glide)["warnings"]) == 2
    still = rows([[0.3, 0.12, 0]] * n, [[-0.3, 0.12, 0]] * n, [[0, 0.9, 0]] * n)
    assert footwork.check(still)["warnings"] == []


def test_a_snap_is_reported_unless_the_camera_cuts_there():
    x = [0.0] * 30 + [0.4] * 30
    d = rows([[v + 0.3, 0.12, 0] for v in x], [[v - 0.3, 0.12, 0] for v in x], [[v, 0.9, 0] for v in x])
    assert any("snaps" in w for w in footwork.check(d)["warnings"])
    assert not any("snaps" in w for w in footwork.check({**d, "cuts": [30]})["warnings"])


def body(n=60, travel=0.6):
    names = ["Hips", "LeftLeg", "RightLeg", "LeftShin", "RightShin", "LeftFoot", "RightFoot", "LeftToeBase", "RightToeBase"]
    J = np.zeros((n, len(names), 3))
    go = np.clip((np.arange(n) - 20) / 20, 0, 1) * travel
    J[:, 0] = np.c_[np.zeros(n), np.full(n, 0.85), go]
    for k, x in ((1, 0.1), (2, -0.1)):
        J[:, k] = J[:, 0] + [x, 0, 0]
        J[:, k + 2] = J[:, k] + [0, -0.4, 0.1]
        J[:, k + 4] = np.c_[np.full(n, x), np.full(n, 0.05), go]
        J[:, k + 6] = J[:, k + 4] + [0, -0.05, 0.12]
    return J, names


def test_natural_step_at_float32_endpoint_has_finite_lift():
    joints, names = body()
    with np.errstate(invalid="raise"):
        steps = footwork.stand(joints.astype(np.float32), names, 30, natural=True)
    for path in steps["feet"].values():
        assert np.isfinite(path).all()


def test_a_dragged_foot_is_lifted_and_a_standing_one_does_not_move():
    J, names = body()
    got = footwork.stand(J, names, 30)
    for side in ("left", "right"):
        f = np.array(got["feet"][side])
        assert np.ptp(f[:18, 2]) < 1e-3 and np.ptp(f[44:, 2]) < 1e-3
        assert f[24:36, 1].max() > 0.05


def test_weight_never_asks_more_of_a_leg_than_its_length():
    J, names = body(travel=0.0)
    got = footwork.stand(J, names, 30, [[30, 0.0]])
    assert np.array(got["shift"])[:, 1].min() > -0.2


def clip(n=40):
    turn = lambda axis, deg: [[*(np.sin(np.radians(a) / 2) * np.array(axis)), float(np.cos(np.radians(a) / 2))] for a in deg]
    same = turn((0, 1, 0), np.zeros(n))
    b = {k: same for k in ("hips", "spine", "chest", "neck", "head", "rightShoulder", "rightUpperArm", "rightHand", "leftUpperLeg", "rightUpperLeg")}
    # the forearm comes from straight up over the front to straight down
    up = np.r_[np.full(15, 90.0), np.linspace(90, -90, 10), np.full(n - 25, -90.0)]
    from scipy.spatial.transform import Rotation as R
    way = np.c_[np.zeros(n), np.sin(np.radians(up)), np.cos(np.radians(up))]
    b["rightLowerArm"] = [list(R.align_vectors([w], [[-1.0, 0, 0]])[0].as_quat()) for w in way]
    return {"fps": 30.0, "frame_count": n, "bones": dict(b)}, way


def test_the_blade_trails_the_arm_and_is_in_line_with_it_at_the_blow():
    c, arm = clip()
    got = np.array(footwork.swing_blade(c, [{"wind": 14 / 30, "hit": 20 / 30, "done": 26 / 30}]))
    apart = np.degrees(np.arccos(np.clip((got[:, :3] * arm).sum(1), -1, 1)))
    assert apart[14] > 20 and got[14, 2] < 0                  # held back, behind him
    assert apart[21] < 20                                     # let go at the blow
    assert apart.max() < 110


def test_a_swing_in_which_the_arm_does_nothing_is_refused():
    c, _ = clip()
    with pytest.raises(ValueError, match="hardly turns"):
        footwork.swing_blade(c, [{"wind": 1.0, "hit": 1.1, "done": 1.2}])


def test_hips_and_chest_turn_as_far_as_asked_and_the_head_stays():
    c, _ = clip()
    before = c["bones"]["head"]
    footwork.turn_body(c, [[10, 60, 90], [25, -10, -60]], lead=0)
    from scipy.spatial.transform import Rotation as R
    q = {k: R.from_quat(np.array(c["bones"][k])) for k in ("hips", "spine", "chest", "neck", "head")}
    yaw = lambda r: np.degrees(np.arctan2(*r.apply([1.0, 0, 0])[:, [2, 0]].T))
    chest = q["hips"] * q["spine"] * q["chest"]
    assert abs(yaw(q["hips"])[10] - 60) < 2 and abs(yaw(chest)[10] - 90) < 2 and abs(yaw(chest)[25] + 60) < 2
    assert np.abs(yaw(chest * q["neck"] * q["head"])).max() < 1 and before is not None


def test_a_blade_that_turns_right_round_needs_to_be_told_by_which_side():
    said = []
    attack.check_blade({"sequence": [], "blade": [[0, [0, 0, 1]], [1, [0, 0, -1]]]}, "moves.x", said.append)
    assert "by which side" in said[0]


def test_a_painting_of_something_else_does_not_pass_for_the_piece():
    on = np.zeros((200, 200), bool)
    on[30:190, 80:120] = True
    good, wrong = np.full((200, 200, 3), 238, np.uint8), np.full((200, 200, 3), 238, np.uint8)
    good[on] = 40
    wrong[30:190, 20:60] = 40
    assert covers(good, on) > 0.95 and covers(wrong, on) < FITS


def test_a_movement_that_begins_in_a_crouch_is_scaled_from_standing():
    J, names = body(travel=0.0)
    J[:10, :3, 1] -= 0.2                                      # he begins low, and stands for the rest of it
    c = {"hip_height": 0.6, "root": [[0.0, 0.0, 0.0]] * len(J)}
    footwork.from_standing(c, J, names)
    assert c["hip_height"] > 0.8 and c["root"][0][1] < -0.1


def test_steps_told_in_prompts_are_left_as_they_were_performed():
    J, names = body()
    got = footwork.stand(J, names, 30, natural=True)
    raw = J[:, names.index("LeftFoot"), 2] - J[0, 0, 2]
    assert np.abs(np.array(got["feet"]["left"])[:, 2] - raw).max() < 0.03


def test_beats_are_checked_and_carry_their_manner(tmp_path):
    from lumina_compiler.schemas import ManifestError
    p = tmp_path / "a.attack.yaml"
    (tmp_path / "s.png").write_bytes(b"x")
    text = "version: 1\nid: a\nhero: {stance: s.png}\nmoves:\n  m:\n    manner: %s\n    said: [{kind: blow, seconds: 1.0, say: \"%s\"}]\n"
    p.write_text(text % ("heavy", "An angry man swings a sword."))
    made = attack.plan(attack.load(str(p))["moves"]["m"])
    assert made["heavy"] == 1.0 and made["beats"][0]["say"] == ["An angry man swings a sword."]
    for bad in (("wild", "A man jumps."), ("heavy", "swings a sword")):
        p.write_text(text % bad)
        with pytest.raises(ManifestError):
            attack.load(str(p))


def test_a_branch_leaves_a_move_that_was_written_before_it(tmp_path):
    from lumina_compiler.schemas import ManifestError
    (tmp_path / "s.png").write_bytes(b"x")
    p, beat = tmp_path / "a.attack.yaml", "said: [{kind: exit, seconds: 1.0, say: \"A person jumps backward.\"}]"
    p.write_text("version: 1\nid: a\nhero: {stance: s.png}\nmoves:\n  long:\n    %s\n  short:\n    after: {move: long, second: 0.5}\n    %s\n" % (beat, beat))
    assert attack.plan(attack.load(str(p))["moves"]["short"])["after"] == {"move": "long", "second": 0.5}
    p.write_text("version: 1\nid: a\nhero: {stance: s.png}\nmoves:\n  short:\n    after: {move: long, second: 0.5}\n    %s\n" % beat)
    with pytest.raises(ManifestError):
        attack.load(str(p))


def test_a_wait_and_a_step_name_a_move_written_before_them(tmp_path):
    from lumina_compiler.schemas import ManifestError
    (tmp_path / "s.png").write_bytes(b"x")
    p = tmp_path / "a.attack.yaml"
    head = "version: 1\nid: a\nhero: {stance: s.png}\nmoves:\n"
    hit = "  hit:\n    said: [{kind: blow, seconds: 1.0, say: \"A man swings a sword.\"}]\n"
    wait = "  idle:\n    said: [{kind: hold, seconds: 3.0, %sbegins: {move: hit, turned: 42}, loop: true, say: \"A man sways.\"}]\n"
    p.write_text(head + hit + wait % "to: [0, 0], ")
    assert attack.plan(attack.load(str(p))["moves"]["idle"])["beats"][0]["loop"]
    for bad in (head + wait % "to: [0, 0], " + hit, head + hit + wait % ""):
        p.write_text(bad)
        with pytest.raises(ManifestError):
            attack.load(str(p))


def test_a_foot_that_skips_over_the_floor_stays_until_its_next_step():
    n = 40
    toe = np.zeros((n, 3))
    toe[20:, 2] = -0.16                                       # flat on the floor, from one frame to the next
    step = np.linspace(0, 1, 9)
    toe[28:37, 2], toe[28:37, 1] = -0.16 - 0.5 * step, 0.12 * np.sin(np.pi * step)
    toe[36:, 2] = -0.66
    spots = footwork.unskipped(footwork.pins(toe, 30), toe)
    assert len(spots) == 2 and spots[0][1] >= 27 and abs(spots[0][2][1]) < 0.02 and abs(spots[1][2][1] + 0.66) < 0.03
    toe[18:22, 1] = 0.12                                      # lifted, it is a step
    assert len(footwork.unskipped(footwork.pins(toe, 30), toe)) == 3


def test_what_waits_in_a_changed_attack_is_made_anew_with_it():
    from lumina_compiler.attack import leaning
    moves = {"hit": {}, "wait": {"said": [{"begins": {"move": "hit"}}]}, "home": {"after": {"move": "hit"}, "said": [{"into": {"move": "wait"}}]}, "other": {"said": [{}]}}
    assert leaning(moves, {"hit": 1}) == ["wait", "home"]
    assert leaning(moves, {"wait": 1}) == ["home"]
    assert leaning(moves, {}) == []
