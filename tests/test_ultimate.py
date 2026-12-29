# SPDX-License-Identifier: MPL-2.0
"""Ultimates staged from scenes: recipe faults in words, where people stand, and one play per ending."""
import json
from pathlib import Path

import pytest
import yaml

from lumina_compiler import ultimate
from lumina_compiler.schemas import ManifestError

LOOK = {"cut": [{"effect": "res://cut.efkefc", "at": "target.chest", "duration": 20, "delay": 2}], "vanish": [{"effect": "res://v.efkefc", "at": "caster.root", "duration": 20}],
        "appear": [{"effect": "res://a.efkefc", "at": "caster.root", "duration": 20}], "blade": [{"effect": "res://b.efkefc", "at": "socket:blade_tip"}]}
SCENES = [
    {"name": "go", "ticks": 20, "caster": {"clip": "strike", "frames": [10, 30], "at": -1.0, "to": 0.5, "over": [2, 10], "vanish": 6},
     "shot": {"follow": "target", "eye": [0, 1, 4]}, "show": [{"what": "cut", "t": 5}], "hit": {"t": 7, "hitstop": 3}},
    {"name": "back", "ticks": 10, "caster": {"clip": "strike", "at": "home", "appear": 3}, "blades": {"over": [0, 8], "hand": "left"}}]


def recipe(tmp_path, **more):
    (tmp_path / "look.yaml").write_text(yaml.safe_dump(LOOK))
    (tmp_path / "motions").mkdir(exist_ok=True)
    (tmp_path / "motions" / "strike.lumina_motion.json").write_text(json.dumps({"frame_count": 41}))
    f = tmp_path / "u.yaml"
    f.write_text(yaml.safe_dump({"version": 1, "id": "u", "look": "look.yaml", "distance": 2.0, "scenes": SCENES, **more}))
    return str(f)


def staged(tmp_path, ending="end", **more):
    ultimate.make(recipe(tmp_path, **more), str(tmp_path / "motions"), str(tmp_path / "out"), log=lambda *_: None)
    return yaml.safe_load((tmp_path / "out" / ("%s.yaml" % ending)).read_text())


def test_scenes_follow_each_other_and_places_are_measured_from_the_target(tmp_path):
    play = staged(tmp_path)
    assert play["duration_ticks"] == 30
    clip = [c for c in play["tracks"]["clips"] if c["actor"] == "caster"]
    assert [c["t"] for c in clip] == [0, 20] and clip[0]["from"] == 0.25 and clip[0]["to"] == 0.75
    roots = [(p["t"], p["root"][0]) for p in play["tracks"]["pose"] if p["actor"] == "caster" and "root" in p]
    assert (2, 1.0) in roots and (10, 2.5) in roots and (20, 0.0) in roots


def test_he_burns_away_and_is_whole_again_in_the_next_scene(tmp_path):
    burn = [(p["t"], p["burn"]) for p in staged(tmp_path)["tracks"]["pose"] if p["actor"] == "caster" and "burn" in p]
    assert (19, 1.0) in burn and (23, 0.0) in burn


def test_effects_come_from_the_look_and_keep_their_delay(tmp_path):
    vfx = staged(tmp_path)["tracks"]["vfx"]
    assert [v["t"] for v in vfx if v.get("effect") == "res://cut.efkefc"] == [7]
    assert [v["at"] for v in vfx if v.get("effect") == "res://b.efkefc"] == ["socket:other_blade_tip"]


def test_every_ending_is_a_play_of_its_own_with_the_same_body(tmp_path):
    ends = {"lives": [{"ticks": 5}], "falls": [{"ticks": 15, "hit": {"t": 0, "reaction": "ko"}}]}
    a, b = staged(tmp_path, "lives", endings=ends), staged(tmp_path, "falls", endings=ends)
    assert (a["duration_ticks"], b["duration_ticks"]) == (35, 45)
    assert a["tracks"]["clips"] == b["tracks"]["clips"]
    assert [e["target_reaction"] for e in b["tracks"]["events"]][-1] == "ko"


@pytest.mark.parametrize("scene, said", [({"ticks": 0}, "ticks"), ({"ticks": 5, "camera": 1}, "camera"), ({"ticks": 5, "shot": {"on": "x"}}, "unknown field"),
                                         ({"ticks": 5, "caster": {"where": 1}}, "where")])
def test_faults_are_said_in_words(tmp_path, scene, said):
    with pytest.raises(ManifestError, match=said):
        ultimate.load(recipe(tmp_path, scenes=[scene]))


def test_a_missing_clip_or_effect_is_named(tmp_path):
    with pytest.raises(ManifestError, match="no clip 'leap'"):
        staged(tmp_path, scenes=[{"ticks": 5, "caster": {"clip": "leap"}}])
    with pytest.raises(ManifestError, match="'boom'"):
        staged(tmp_path, scenes=[{"ticks": 5, "show": [{"what": "boom"}]}])


def test_the_sample_ultimate_is_a_valid_recipe():
    m = ultimate.load(str(Path(__file__).parent.parent / "project/samples/skills/two_endings.ultimate.yaml"))
    assert set(m["endings"]) == {"survives", "falls"}
    shown = {e["what"] for part in [m["scenes"], *m["endings"].values()] for s in part for e in s.get("show") or []}
    assert shown <= set(m["look"])


def test_the_caster_can_ease_into_his_idle_and_a_hit_can_leave_the_pose_alone(tmp_path):
    scenes = SCENES + [{"ticks": 20, "caster": {"idle": True, "at": "home"}, "hit": {"t": 1, "reaction": "none"}}]
    play = staged(tmp_path, scenes=scenes)
    assert play["settle_from"] == 30
    assert "target_reaction" not in play["tracks"]["events"][-1]


def test_a_smaller_puff_and_another_fire_for_the_blades(tmp_path):
    scenes = [{"ticks": 10, "caster": {"clip": "strike", "appear": 2, "puff": 0.5}, "blades": {"over": [0, 5], "as": "cut"}}]
    vfx = staged(tmp_path, scenes=scenes)["tracks"]["vfx"]
    assert [v["scale"] for v in vfx if v["effect"] == "res://a.efkefc"] == [0.5]
    with pytest.raises(ManifestError, match="'ember'"):
        staged(tmp_path, scenes=[{"ticks": 10, "blades": {"over": [0, 5], "as": "ember"}}])


def test_every_event_is_written_on_one_line(tmp_path):
    staged(tmp_path)
    lines = (tmp_path / "out" / "end.yaml").read_text().splitlines()
    body = lines[lines.index("tracks:") + 1:]
    assert all(x.startswith("    - {") or x.endswith(":") for x in body)


def star_scenes():
    go = {"ticks": 14, "caster": {"clip": "strike", "over": [2, 10], "turn": "along"}}
    return [{**go, "name": "s%d" % k, "caster": {**go["caster"], "at": "star.%d" % k, "to": "star.%d" % ((k + 1) % 5)}} for k in range(5)]


def test_the_star_is_one_closed_line_that_passes_the_target_at_the_same_distance_every_time(tmp_path):
    import math
    pose = [p for p in staged(tmp_path, scenes=star_scenes(), star=1.8)["tracks"]["pose"] if p["actor"] == "caster" and "root" in p]
    ways = [(pose[i]["root"], pose[i + 1]["root"]) for i in range(1, len(pose) - 1) if pose[i + 1]["root"] != pose[i]["root"]]
    assert len(ways) == 5 and ways[0][0] == [0.2, 0, 0] and ways[-1][1] == [0.2, 0, 0]       # in front of the target, and back there
    for a, b in ways:
        dx, dz = b[0] - a[0], b[2] - a[2]
        off = abs(dx * -a[2] - dz * (2.0 - a[0])) / math.hypot(dx, dz)
        assert off == pytest.approx(1.8 * math.cos(math.radians(72)), abs=0.01)


def test_along_faces_the_way_he_moves(tmp_path):
    scenes = [{"ticks": 9, "caster": {"clip": "strike", "at": [0, -1.0], "to": [0, 1.0], "turn": "along"}}]
    assert [p["turn"] for p in staged(tmp_path, scenes=scenes)["tracks"]["pose"] if p["actor"] == "caster" and "turn" in p][-1] == 90.0
    with pytest.raises(ManifestError, match="needs a `to`"):
        staged(tmp_path, scenes=[{"ticks": 9, "caster": {"clip": "strike", "at": 1, "turn": "along"}}])


def test_the_line_he_leaves_lies_on_his_path_and_blazes_when_told(tmp_path):
    LOOK["mark"] = [{"type": "decal", "style": "line"}]
    scenes = star_scenes()[:1] + [{"name": "boom", "ticks": 40}]
    scenes[0]["caster"]["line"] = {"what": "mark", "until": "boom"}
    mark = [v for v in staged(tmp_path, scenes=scenes, star=1.8)["tracks"]["vfx"] if v["type"] == "decal"][0]
    assert mark["t"] + mark["flare_at"] == 14 and mark["offset"][0] == -1.8 and mark["reach"] == [3.256, -1.058]


def test_the_blades_heat_is_theirs_alone_and_a_ribbon_follows_each_hand(tmp_path):
    LOOK["torn"] = [{"type": "slash_ribbon", "style": "fire", "trail_mode": True}]
    scenes = [{"ticks": 20, "caster": {"clip": "strike", "heat": [[0, 0.2], [10, [1, 0]]], "heat_reach": [[0, 0]]}, "blades": {"over": [2, 9], "as": "torn"}}]
    tracks = staged(tmp_path, scenes=scenes)["tracks"]
    assert [(w["t"], w["heat"]) for w in tracks["weapon"] if "heat" in w] == [(0, 0.2), (10, [1, 0])]
    assert sorted((v["hand"], v["t"], v["duration"]) for v in tracks["vfx"] if v["type"] == "slash_ribbon") == [("left", 2, 7), ("right", 2, 7)]


def test_a_heat_beyond_white_is_refused(tmp_path):
    with pytest.raises(ManifestError, match="heat"):
        staged(tmp_path, scenes=[{"ticks": 5, "caster": {"clip": "strike", "heat": [[0, 1.4]]}}])


def test_a_camera_can_keep_moving_through_the_scenes_that_follow(tmp_path):
    scenes = [{"ticks": 10, "shot": {"follow": "world", "eye": [0, 2, 6], "drift": [2, 0, 0], "lasts": 30}}, {"ticks": 20}]
    cams = staged(tmp_path, scenes=scenes)["tracks"]["camera"]
    assert cams[-1]["t"] + cams[-1]["blend_ticks"] == 29


def test_heat_holds_until_a_scene_says_otherwise(tmp_path):
    scenes = [{"ticks": 20, "caster": {"clip": "strike", "heat": [[0, 0.8], [10, 0.0]]}}, {"ticks": 30, "caster": {"clip": "strike"}}, {"ticks": 10, "caster": {"clip": "strike", "heat": [[0, 0.7]]}}]
    assert [(w["t"], w["heat"]) for w in staged(tmp_path, scenes=scenes)["tracks"]["weapon"] if "heat" in w] == [(0, 0.8), (10, 0.0), (49, 0.0), (50, 0.7)]


def test_blades_point_where_the_scene_says_and_only_there(tmp_path):
    way = [[-0.3, 0.8, -0.3], [0.3, 0.8, 0.5]]
    scenes = [{"ticks": 12, "caster": {"clip": "strike", "blades_point": way}}, {"ticks": 9, "caster": {"clip": "strike"}}]
    assert [(w["t"], w["blade_point"]) for w in staged(tmp_path, scenes=scenes)["tracks"]["weapon"] if "blade_point" in w] == [(0, way), (12, [])]
    with pytest.raises(ManifestError, match="blade_point"):
        staged(tmp_path, scenes=[{"ticks": 12, "caster": {"clip": "strike", "blades_point": [[0, 1, 0]]}}])


def test_the_target_can_be_knocked_down(tmp_path):
    play = staged(tmp_path, scenes=[{"ticks": 20, "hit": {"t": 2, "reaction": "knockdown", "knockback": 0.4}}])
    assert play["tracks"]["events"][0]["target_reaction"] == "knockdown"


def test_a_tilt_shares_the_keys_of_its_scene_and_ends_with_it(tmp_path):
    from lumina_compiler import ultimate
    m = {"id": "x", "distance": 2.0, "look": {}, "star": 1.0}
    scenes = [{"name": "dive", "ticks": 20, "caster": {"clip": "a", "at": 0, "lift": [[0, 3.0], [19, 1.0]], "tilt": [[0, 40], [19, 20]]}},
              {"name": "land", "ticks": 10, "caster": {"clip": "a", "at": 0}}]
    play = ultimate.stage(m, scenes, lambda clip: 60, "x")
    keys = [k for k in play["tracks"]["pose"] if k["actor"] == "caster"]
    ticks = [k["t"] for k in keys if k["t"] > 0]
    assert len(ticks) == len(set(ticks))
    by = {k["t"]: k.get("tilt") for k in keys}
    assert by[19] == 20 and by[20] == 0.0


def test_hands_at_holds_for_its_scene_only(tmp_path):
    from lumina_compiler import ultimate
    m = {"id": "x", "distance": 2.0, "look": {}, "star": 1.0}
    at = [[0.4, 0.1, 0.5], [-0.4, 0.0, 0.8]]
    scenes = [{"name": "dive", "ticks": 20, "caster": {"clip": "a", "at": 0, "hands_at": at}}, {"name": "land", "ticks": 10, "caster": {"clip": "a", "at": 0}}]
    play = ultimate.stage(m, scenes, lambda clip: 60, "x")
    assert [(w["t"], w["hands_at"]) for w in play["tracks"]["weapon"] if "hands_at" in w] == [(0, at), (20, [])]


def test_a_hand_can_travel_along_the_blade(tmp_path):
    right, near, far = [-0.4, -0.5, 0.6], [-0.2, -0.5, 0.7], [0.8, -0.4, 0.8]
    scene = {"name": "wipe", "ticks": 20, "caster": {"clip": "strike", "at": "home", "hands_at": [[4, right, near], [14, right, far]], "blades_point": [[4, [1, 0, 0], [1, 0, 0]], [14, [1, 0, 0], [1, 0, 0]]]}}
    keys = [e for e in staged(tmp_path, scenes=[scene])["tracks"]["weapon"] if "hands_at" in e]
    left = [e["hands_at"][1][0] for e in keys if e["hands_at"]]
    assert keys[0]["t"] == 4 and left[0] == -0.2 and left[-1] == 0.8 and left == sorted(left)      # the movement has the hands until then
    assert max(b - a for a, b in zip(left, left[1:])) < 0.2                                       # no jump on the way
    assert keys[-1] == {"t": 20, "actor": "caster", "hands_at": []}


def test_feet_at_and_turn_head_are_known_and_checked():
    from lumina_compiler import ultimate
    from lumina_compiler.schemas import validate_choreography
    m = {"id": "x", "distance": 2.0, "look": {}, "star": 1.0}
    scene = lambda head: [{"name": "dive", "ticks": 20, "caster": {"clip": "a", "at": 0, "feet_at": [[-0.1, -0.9, 0], [0.1, -0.9, 0]]}, "face": [{"t": 0, "turn_head": head}]}]
    faults = lambda play: (lambda f: f[0] if isinstance(f, tuple) else f)(validate_choreography(play))
    good = ultimate.stage(m, scene(1.0), lambda clip: 60, "x")
    assert [(w["t"], len(w["feet_at"])) for w in good["tracks"]["weapon"] if "feet_at" in w] == [(0, 2), (20, 0)]
    assert not faults(good)
    assert any("turn_head" in str(e) for e in faults(ultimate.stage(m, scene(3.0), lambda clip: 60, "x")))


def test_damage_is_shared_out_whole_for_every_attack():
    from lumina_compiler.ultimate import shares
    hit = lambda i, **k: {"type": "hit_frame", "id": "h%d" % i, **k}
    play = lambda *h: {"tracks": {"events": list(h)}}
    assert shares(play(hit(1), hit(2))) == []
    assert shares(play(hit(1, share=0.5, attack=1), hit(2, share=0.5, attack=1), hit(3, share=1.0, attack=2))) == []
    assert "0.80 instead of 1" in shares(play(hit(1, share=0.5, attack=1), hit(2, share=0.3, attack=1)))[0]
    assert "h2" in shares(play(hit(1, share=1.0, attack=1), hit(2)))[0]


@pytest.mark.parametrize("mode", ["planted", "exact", True])
def test_idle_handoff_modes(tmp_path, mode):
    from copy import deepcopy
    scenes = deepcopy(SCENES)
    scenes[-1]["caster"]["idle"] = mode
    play = staged(tmp_path, scenes=scenes)
    assert play["settle_from"] == 20
    assert play.get("settle") == (None if mode is True else mode)


def test_native_demo_timelines():
    from lumina_compiler.schemas import validate_choreography
    demo = Path(__file__).parents[1] / "project/samples/demo"
    for name in ["ivo/first_gale.yaml", "odalys/noonbell.yaml", "first_poses.yaml"]:
        data = yaml.safe_load((demo / name).read_text())
        assert not validate_choreography(data)
    # Only the wing demo keys spring joints. The casting demo plays a generated clip.
    data = yaml.safe_load((demo / "ivo/first_gale.yaml").read_text())
    data["tracks"]["pose"][0]["bones"]["spring:"] = [0, 0, 0]
    assert validate_choreography(data)
def hit(t, share, **more):
    return {"t": t, "share": share, "attack": 1, **more}


LONG = [{"name": "ready", "ticks": 40}, {"name": "first", "ticks": 20, "hit": hit(10, 0.4)}, {"name": "second", "ticks": 20, "hit": hit(15, 0.6)}]
HOME = [{"name": "after", "ticks": 30}, {"name": "walk", "ticks": 50}, {"name": "rest", "ticks": 60}]


def names(tmp_path, scenes=LONG, ends=None, short=True):
    return [s["name"] for s in ultimate.load(recipe(tmp_path, scenes=scenes, endings=ends or {"end": HOME}, short=short))["short_scenes"]]


def test_the_short_form_keeps_every_hit_and_the_way_home_and_drops_the_opening(tmp_path):
    assert names(tmp_path) == ["first", "second", "after", "walk", "rest"]
    play = staged(tmp_path, "short", scenes=LONG, endings={"end": HOME}, short={"skip": ["after"]})
    hits = [e for e in play["tracks"]["events"] if e["type"] == "hit_frame"]
    assert [e["share"] for e in hits] == [0.4, 0.6] and play["duration_ticks"] == 120
    assert staged(tmp_path, "end", scenes=LONG, endings={"end": HOME}, short=True)["duration_ticks"] == 220


def test_a_hit_that_comes_at_once_keeps_the_scene_before_it(tmp_path):
    assert names(tmp_path, [LONG[0], {**LONG[1], "hit": hit(2, 0.4)}, LONG[2]])[0] == "ready"


def test_the_short_form_is_cut_from_the_shortest_ending_unless_one_is_named(tmp_path):
    ends = {"double": [{"name": "again", "ticks": 90, "hit": hit(20, 1.0, attack=2)}] + HOME, "single": HOME}
    assert "again" not in names(tmp_path, ends=ends)
    assert "again" in names(tmp_path, ends=ends, short={"of": "double"})


def test_a_short_form_may_not_lose_a_hit(tmp_path):
    with pytest.raises(ManifestError, match="part of the damage"):
        names(tmp_path, short={"skip": ["second"]})
    with pytest.raises(ManifestError, match="no scene"):
        names(tmp_path, short={"skip": ["grin"]})
    with pytest.raises(ManifestError, match="no hit"):
        names(tmp_path, scenes=[{"name": "a", "ticks": 5}])


def test_what_a_skipped_scene_left_behind_is_handed_on(tmp_path):
    wide = {"follow": "world", "eye": [0, 1, 6], "drift": [1, 0, 0]}
    ends = {"end": [HOME[0], {"name": "walk", "ticks": 50, "shot": wide, "caster": {"clip": "strike", "at": "home", "heat": [[0, 1.0], [40, 0.0]]}}, HOME[2]]}
    got = {s["name"]: s for s in ultimate.load(recipe(tmp_path, scenes=LONG, endings=ends, short={"skip": ["walk"]}))["short_scenes"]}
    assert got["rest"]["shot"] == {"follow": "world", "eye": [0, 1, 6], "blend": 24} and got["rest"]["caster"]["heat"] == [[0, 1.0], [24, 0.0]]
    ends["end"][0] = {**HOME[0], "shot": {"follow": "caster", "eye": [0, 1, 1]}}
    got = ultimate.load(recipe(tmp_path, scenes=LONG, endings=ends, short={"skip": ["after"]}))["short_scenes"]
    assert "shot" not in got[-1]                              # the walk after it has moved the camera since


def test_a_scene_says_when_the_longer_way_is_covered(tmp_path):
    scenes = [SCENES[0], {**SCENES[1], "caster": {"clip": "strike", "at": "home", "way": [[0, 1.0], [4, 0.0]]}}]
    assert staged(tmp_path, scenes=scenes)["tracks"]["aim"] == [{"t": 20, "actor": "caster", "way": 1.0}, {"t": 24, "actor": "caster", "way": 0.0}]
    with pytest.raises(ManifestError, match="0..1"):
        staged(tmp_path, scenes=[{**SCENES[0], "caster": {**SCENES[0]["caster"], "way": [[0, 2.0]]}}])


def test_a_skill_can_show_on_everybody_it_reaches_and_say_when_it_takes_effect(tmp_path):
    play = staged(tmp_path, scenes=[{"ticks": 40, "show": [{"what": "cut", "t": 5, "each": True}], "takes_effect": 12}])
    assert [v["each"] for v in play["tracks"]["vfx"]] == [True]
    assert [(e["t"], e["type"], e["name"]) for e in play["tracks"]["events"]] == [(12, "vfx_event", "takes_effect")]


def test_a_way_home_leads_back_out_of_the_depth_as_well(tmp_path):
    """Without this the fighter stood 20 cm beside his place and jumped there when the next scene began."""
    play = staged(tmp_path, scenes=[{"ticks": 40, "caster": {"at": "home", "to": "home", "depth": [0.2, 0], "over": [5, 30]}}])
    deep = [(p["t"], p["root"][2]) for p in play["tracks"]["pose"] if p["actor"] == "caster" and "root" in p]
    assert (5, 0.2) in deep and deep[-1] == (30, 0.0)


def test_a_leap_covers_the_way_to_the_enemy_and_only_in_the_air(tmp_path):
    f = recipe(tmp_path, scenes=[{"name": "in", "ticks": 40, "caster": {"clip": "jump", "frames": [0, 20], "at": "home", "travel": "out"}, "hit": {"t": 30}},
                                 {"name": "off", "ticks": 40, "caster": {"clip": "jump", "frames": [0, 20], "at": "home", "travel": "home"}}])
    foot = lambda n: [[0.1, 0.4 if 5 <= i < 15 else 0.0, 0.0, 0.0] for i in range(n)]
    clip = {"frame_count": 41, "feet": {"left": foot(41), "right": foot(41)}}
    save = lambda: (tmp_path / "motions" / "jump.lumina_motion.json").write_text(json.dumps(clip))
    make = lambda: ultimate.make(f, str(tmp_path / "motions"), str(tmp_path / "out"), log=lambda *_: None)
    save()
    make()
    ways = [(e["t"], e["way"]) for e in yaml.safe_load((tmp_path / "out" / "end.yaml").read_text())["tracks"]["aim"] if "way" in e]
    assert ways[0] == (0, 0.0) and [w for _, w in ways] == [0.0, 0.0, 1.0, 1.0, 1.0, 0.0]
    assert all(abs(t - u) <= 1 for (t, _), u in zip(ways, (0, 10, 30, 40, 50, 70)))
    clip["feet"]["right"] = [[0.1, 0.0, 0.0, 0.0]] * 41                                           # one foot stays down: that is a step
    save()
    with pytest.raises(ManifestError, match="leap"):
        make()


def test_a_mirrored_movement_swaps_its_sides_and_back_again():
    from lumina_compiler.attack import mirrored
    clip = {"bones": {"leftFoot": [[0.1, 0.2, 0.3, 0.9]], "hips": [[0.0, 0.5, 0.0, 0.8]]}, "root": [[0.2, 1.0, 0.4]],
            "feet": {"left": [[0.1, 0.0, 0.3, 0.0]], "right": [[-0.2, 0.0, 0.1, 0.0]]}, "contacts": {"left": [1], "right": [0]}, "mirrored": False}
    image = mirrored(clip)
    assert image["bones"] == {"rightFoot": [[0.1, -0.2, -0.3, 0.9]], "hips": [[0.0, -0.5, -0.0, 0.8]]} and image["root"] == [[-0.2, 1.0, 0.4]]
    assert image["feet"]["right"] == [[-0.1, 0.0, 0.3, 0.0]] and image["contacts"] == {"right": [1], "left": [0]} and image["mirrored"]
    assert mirrored(image) == clip
