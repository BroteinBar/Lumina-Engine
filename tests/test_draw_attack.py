# SPDX-License-Identifier: MPL-2.0
"""draw-attack: recipe mistakes are named, the placing follows the movement, and the written skill is one the engine takes."""
import copy
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from lumina_compiler import attack
from lumina_compiler.schemas import ManifestError, validate_choreography

SAMPLE = Path(__file__).parent.parent / "project/samples/skills/three_cuts.attack.yaml"
HITS = {"dash": {"frame": 25.0, "ahead": 0.88, "left": -0.6, "high": 0.5}, "back": {"frame": 25.0, "ahead": 1.1, "left": -0.3, "high": 0.9},
        "drop": {"frame": 21.75, "ahead": 0.5, "left": -0.1, "high": 1.1}}


def recipe(tmp_path, **change):
    m = yaml.safe_load(SAMPLE.read_text())
    Image.new("RGB", (40, 80), "white").save(tmp_path / "my_hero_standing.png")
    m["look"] = str(SAMPLE.parent / m["look"])
    m.update(change)
    p = tmp_path / "a.attack.yaml"
    p.write_text(yaml.safe_dump(m))
    return str(p)


def test_the_sample_becomes_a_skill_the_engine_takes(tmp_path):
    play = attack.stage(attack.load(recipe(tmp_path)), HITS)
    errors = validate_choreography(play)
    assert not (errors[0] if isinstance(errors, tuple) else errors)
    assert [e["id"] for e in play["tracks"]["events"]] == ["cut_1", "cut_2", "cut_3", "finish"]
    text = yaml.dump(play, Dumper=attack._Plain)
    assert "&id" not in text and "*id" not in text             # the runtime's reader knows no references


def test_a_dash_meets_the_target_with_the_blade_and_ends_beyond(tmp_path):
    m = attack.load(recipe(tmp_path))
    play = attack.stage(m, HITS)
    hit = play["tracks"]["events"][0]["t"]
    keys = [k for k in play["tracks"]["pose"] if "root" in k]
    before = [k for k in keys if k["t"] <= hit][-1]
    after = [k for k in keys if k["t"] > hit][0]
    u = (hit - before["t"]) / (after["t"] - before["t"])
    at = before["root"][0] + u * (after["root"][0] - before["root"][0])
    assert abs(at + HITS["dash"]["ahead"] - m["distance"]) < 0.25
    assert after["root"][0] > m["distance"] + 0.5
    assert before["root"][2] < 0                                # a blade out to the right: he goes by on the far side


def test_the_finish_is_filmed_from_the_hero_who_stands_still(tmp_path):
    play = attack.stage(attack.load(recipe(tmp_path)), HITS)
    snap = play["tracks"]["events"][-1]["t"]
    shot = [c for c in play["tracks"]["camera"] if "space" in c and c["t"] <= snap][-1]
    assert shot["eye_slot"] == shot["aim_slot"] == "caster"     # the target is thrown back: a camera on it would jolt the hero


def test_the_blade_is_found_where_it_passes_the_chest():
    names = ["Hips", "RightForeArm", "RightHand"]
    J = np.zeros((44, 3, 3))
    for f in range(44):
        a = np.radians(np.interp(f, [18, 25], [150, 10]))      # an arm coming down from overhead
        J[f, 1] = [-0.2, 1.4, 0]
        J[f, 2] = J[f, 1] + 0.5 * np.array([0, np.sin(a - 0.7), np.cos(a - 0.7)])
    h = attack.reach(J, names, {"hand": "right", "length": 0.34})
    assert abs(h["high"] - attack.CHEST) < 0.15 and h["ahead"] > 0.4 and h["left"] == pytest.approx(-0.2)


def test_the_fire_is_on_the_blade_that_cuts(tmp_path):
    play = attack.stage(attack.load(recipe(tmp_path)), HITS)
    clips = [c["clip"] for c in play["tracks"]["clips"]]
    assert "three_cuts_dash" in clips and "three_cuts_back_left" in clips
    fires = [v for v in play["tracks"]["vfx"] if "Blade_Fire" in str(v.get("effect"))]
    by_cut = {}
    for v in fires:
        by_cut.setdefault(v["t"], set()).add(v["at"].startswith("socket:other_"))
    assert [by_cut[t] for t in sorted(by_cut)] == [{False}, {True}, {False, True}]      # right, left, both
    held = [w.get("other_hand") for w in play["tracks"]["weapon"]]
    assert held == [None, False, True]                          # away for the snap, then back


def test_a_performance_throws_on_cue_and_the_hit_waits_for_it(tmp_path):
    m = yaml.safe_load((SAMPLE.parent / "tossed_spark.attack.yaml").read_text())
    Image.new("RGB", (40, 80), "white").save(tmp_path / "my_hero_standing.png")
    m["look"] = str(SAMPLE.parent / m["look"])
    (tmp_path / "s.yaml").write_text(yaml.safe_dump(m))
    m = attack.load(str(tmp_path / "s.yaml"))
    play = attack.stage(m, {})
    errors = validate_choreography(play)
    assert not (errors[0] if isinstance(errors, tuple) else errors)
    thrown = [v for v in play["tracks"]["vfx"] if "travel" in v][0]
    assert thrown["t"] + thrown["travel"]["ticks"] == round(1.02 * 60) <= play["tracks"]["events"][0]["t"]
    frames = [k["frame"] for k in attack.plan(m["moves"]["toss"])["keys"]]
    assert frames == sorted(frames) and frames[0] == 0
    assert {k["plant"] for k in attack.plan(m["moves"]["toss"])["keys"]} == {"right"}


def test_a_performance_can_go_at_the_enemy_from_any_place(tmp_path):
    m = yaml.safe_load((SAMPLE.parent / "tossed_spark.attack.yaml").read_text())
    Image.new("RGB", (40, 80), "white").save(tmp_path / "my_hero_standing.png")
    m["look"] = str(SAMPLE.parent / m["look"])

    def play(**beat):
        b = {**{k: v for k, v in m["beats"][0].items() if k not in ("heading", "watch")}, **beat}
        (tmp_path / "s.yaml").write_text(yaml.safe_dump({**m, "beats": [b]}))
        return attack.stage(attack.load(str(tmp_path / "s.yaml")), {})
    aimed = play(heading=50, watch=0.6)
    errors = validate_choreography(aimed)
    assert not (errors[0] if isinstance(errors, tuple) else errors)
    assert [(e["share"], e["heading"]) for e in aimed["tracks"]["aim"]] == [(0.0, 50.0), (1.0, 50.0), (1.0, 50.0), (0.0, 50.0)]
    assert aimed["tracks"]["aim"][1]["t"] < aimed["tracks"]["events"][0]["t"] < aimed["tracks"]["aim"][2]["t"]
    assert max(e.get("watch", 0) for e in aimed["tracks"]["face"]) == 0.6
    plain = play()
    assert "aim" not in plain["tracks"] and not any("watch" in e for e in plain["tracks"]["face"])
    for wrong in ({"watch": 2}, {"heading": 200}):
        with pytest.raises(attack.ManifestError):
            play(**wrong)


def test_poses_look_ahead_unless_told_otherwise(tmp_path):
    poses = attack.load(recipe(tmp_path))["poses"]
    assert poses["dash_cut"]["gaze"] == "ahead" and poses["snap"]["gaze"] == "as_drawn"


@pytest.mark.parametrize("where,value,says", [
    (("beats", 0, "move"), "nope", "no move called 'nope'"), (("beats", 0, "swing"), "sideways", "swing must be"),
    (("moves", "dash", "strike"), "nope", "no pose called 'nope'"), (("beats", 0, "do"), "jump", "cut or finish"),
    (("moves", "dash", "speed"), 3, "unknown field 'speed'"), (("poses", "snap", "gaze"), "camera", "gaze")])
def test_mistakes_are_named(tmp_path, where, value, says):
    m = copy.deepcopy(yaml.safe_load(SAMPLE.read_text()))
    at = m
    for k in where[:-1]:
        at = at[k]
    at[where[-1]] = value
    with pytest.raises(ManifestError, match=says):
        attack.load(recipe(tmp_path, **{where[0]: m[where[0]]}))


def test_poses_only_stops_before_the_movement_and_needs_no_movement_model(tmp_path, monkeypatch):
    drawn = {"dash_ready": tmp_path / "pose_dash_ready.png"}
    monkeypatch.setattr(attack, "draw", lambda *a: drawn)
    monkeypatch.setattr(attack, "move", lambda *a: pytest.fail("went on to the movement"))
    said = attack.draw_attack(recipe(tmp_path), str(tmp_path / "out"), {"comfy": "http://nowhere"}, poses_only=True)
    assert said["poses"] == {"dash_ready": str(drawn["dash_ready"])}


def test_an_attack_told_in_words_is_a_recipe_that_loads(tmp_path):
    m = yaml.safe_load((SAMPLE.parents[1] / "demo/ilka/crosswind.attack.yaml").read_text())
    Image.new("RGB", (40, 80), "white").save(tmp_path / "standing.png")
    m["hero"]["stance"] = "standing.png"
    (tmp_path / "b.attack.yaml").write_text(yaml.safe_dump(m, sort_keys=False))      # a move that follows another is written after it
    assert {"crosswind", "idle", "crosswind_ready", "over", "finish", "finale"} == set(attack.load(str(tmp_path / "b.attack.yaml"))["moves"])


def test_pose_offsets_release_without_changing_the_take():
    from scipy.spatial.transform import Rotation
    clip = {"bones": {"rightUpperArm": [[0, 0, 0, 1]] * 5}}
    attack.apply_pose_offsets(clip, {"rightUpperArm": {"degrees": [0, 0, 60], "release": [1, 3]}})
    angles = Rotation.from_quat(clip["bones"]["rightUpperArm"]).as_rotvec(degrees=True)
    np.testing.assert_allclose(angles[:, 2], [60, 60, 30, 0, 0], atol=.0001)
    with pytest.raises(ManifestError, match="outside"):
        attack.apply_pose_offsets(clip, {"rightUpperArm": {"degrees": [0, 0, 1], "release": [0, 5]}})


@pytest.mark.parametrize("key,entry", [
    ("hips", {"degrees": [0, 0, 0]}),
    ("rightHand", {"degrees": [0, True, 0]}),
    ("leftUpperArm", {"degrees": [0, 0, 0], "release": [4, 3]}),
    ("rightUpperArm", {"degrees": [0, float("nan"), 1]}),
])
def test_bad_pose_offsets(tmp_path, key, entry):
    m = yaml.safe_load(SAMPLE.read_text())
    next(iter(m["moves"].values()))["pose_offsets"] = {key: entry}
    with pytest.raises(ManifestError, match="pose_offsets"):
        attack.load(recipe(tmp_path, moves=m["moves"]))


def test_noonbell_is_one_movement_and_one_light():
    folder = SAMPLE.parents[1] / "demo/odalys"
    recipe_data = attack.load(str(folder / "noonbell.attack.yaml"))
    play = yaml.safe_load((folder / "noonbell.yaml").read_text())
    tracks = play["tracks"]
    assert not validate_choreography(play)
    assert not tracks.get("pose")
    move = attack.plan(recipe_data["moves"]["noonbell"])
    assert len(move["beats"]) == 7 and move["keys"] == []
    assert tracks["clips"][0]["clip"] == recipe_data["id"] + "_noonbell"
    discs = [e for e in tracks["vfx"] if e.get("style") == "disc"]
    assert len(discs) == 3                                     # in her hand, thrown, hanging over the target
    for was, now in zip(discs, discs[1:]):
        assert 0 <= was["t"] + was["duration"] - now["t"] <= 2  # never dark, never two of them for long
        assert now["scale_from"] == was["scale"]
    assert discs[1]["to"].split(".")[0] == discs[2]["at"].split(".")[0] == "target"
    sigil = tracks["aoe_sigils"][0]
    assert sigil["knockback"] == 0                             # who is hit stays in the light
    assert discs[2]["t"] < sigil["t"] + sigil["hit_tick"] < discs[2]["t"] + discs[2]["duration"]


def test_a_weapon_set_down_stays_where_it_stands_while_his_feet_step():
    n = 60
    step = np.clip((np.arange(n) - 30) / 10, 0, 1)
    left = np.c_[np.full(n, 0.3) - 0.2 * step, np.zeros((n, 1)), np.full(n, 0.2), np.zeros(n)]
    feet = {"left": left.tolist(), "right": np.tile([-0.3, 0, -0.2, 0], (n, 1)).tolist()}
    move = {"two_hands": [[0, 1]], "faces": [[0.5, [0, 0, 1]]], "hands_apart": [[0, 0.3], [1, 0.17]], "fists_turned": [[0, 0, 0], [1, 1, 0]],
            "grip_at": [[0.0, [0.1, 1.1, 0.5], 0], [1.0, [0.1, 1.15, 0.5]]]}
    got = attack.held(move, n, 30, feet)
    mid = (left[:, 0] - 0.3) / 2
    place = np.array(got["stay"])[:, 0] + mid
    assert np.ptp(place[30:]) < 1e-3 and np.ptp(mid[30:]) > 0.09      # the feet go, the place does not
    assert got["grip"][0][3] == 0 and got["grip"][-1] == [0.1, 1.15, 0.5, 1.0]
    assert got["face"][0][3] == 0 and got["face"][15][3] == 1
    assert got["apart"][0] == 0.3 and got["apart"][-1] == 0.17 and got["turned"][-1] == [1.0, 0.0]
    assert "stay" not in attack.held(move, n, 30)


def test_a_walk_back_can_be_told_how_far_he_leans():
    from scipy.spatial.transform import Rotation as R
    n = 90
    hips = R.from_euler("YX", np.c_[np.full(n, 30.0), np.full(n, -12.0)], degrees=True)
    leg = R.from_euler("x", np.full((n, 1), 20.0), degrees=True)
    clip = {"fps": 30, "frame_count": n, "bones": {"hips": hips.as_quat().tolist(), "leftUpperLeg": leg.as_quat().tolist()}}
    attack.lean_as_said(clip, [[1.0, 5], [2.0, 5]])
    got = R.from_quat(clip["bones"]["hips"])
    lean = got.as_euler("YXZ", degrees=True)
    assert np.allclose(lean[30:61, 1], 5, atol=0.05) and np.allclose(lean[[0, 15, 80], 1], -12, atol=0.05) and np.allclose(lean[:, 0], 30, atol=0.05)
    assert np.abs(np.diff(lean[:, 1])).max() < 2.2                          # it sets in gently
    assert ((hips * leg).inv() * (got * R.from_quat(clip["bones"]["leftUpperLeg"]))).magnitude().max() < 1e-4


@pytest.mark.parametrize("wrong, says", [({"faces": [[0, [0, 1]]]}, "faces"), ({"grip_at": [[1, [0, 1, 0], 2]]}, "grip_at"), ({"hands_apart": [[0, 3]]}, "hands_apart"),
                                         ({"fists_turned": [[0, 1]]}, "fists_turned"), ({"leans": [[1, 5], [0, 5]]}, "leans"), ({"hands_apart": [[0, 0.2]], "two_hands": None}, "two hands")])
def test_a_hold_told_wrongly_is_named(tmp_path, wrong, says):
    here = SAMPLE.parent.parent / "demo/dunstan"
    m = yaml.safe_load((here / "faultline.attack.yaml").read_text())
    Image.new("RGB", (40, 80), "white").save(tmp_path / "front.png")
    m["hero"]["stance"] = "front.png"
    m["moves"]["faultline"].update(wrong)
    p = tmp_path / "a.attack.yaml"
    p.write_text(yaml.safe_dump(m))
    with pytest.raises(ManifestError, match=says):
        attack.load(str(p))


def test_a_man_who_only_breathes_stands_still():
    from scipy.spatial.transform import Rotation as R
    n = 109
    way = R.from_euler("y", np.linspace(0, -45, n)[:, None], degrees=True).as_quat().tolist()
    clip = {"fps": 30, "frame_count": n, "root": [[0.02 * np.sin(i / 9), -0.1, 0.0] for i in range(n)], "feet": {"left": [[0.2 + i / 900, 0, 0, 0] for i in range(n)]},
            "bones": {k: [list(q) for q in way] for k in ("hips", "spine", "chest", "neck", "head", "leftShoulder")}}
    attack.breathe(clip, 4.0)
    b = {k: R.from_quat(v) for k, v in clip["bones"].items()}
    assert (b["hips"][0].inv() * b["hips"]).magnitude().max() < 1e-6 and np.ptp(np.array(clip["feet"]["left"]), axis=0).max() == 0
    trunk = b["spine"] * b["chest"]
    opened = np.degrees((trunk[0].inv() * trunk).magnitude())
    assert 3 < opened.max() < 4.5 and opened[-1] < 0.05        # it opens, and the loop closes
    head = trunk * b["neck"] * b["head"]
    assert np.degrees((head[0].inv() * head).magnitude()).max() < 2.5
    root = np.array(clip["root"])
    assert np.ptp(root[:, [0, 2]], axis=0).max() == 0 and 0 < np.ptp(root[:, 1]) < 0.02
