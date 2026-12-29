# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import copy
import glob
import os

import pytest

from lumina_compiler.schemas import (expected_events, load_choreography, load_yaml, loads_yaml,
                                     validate_choreography)


def _sample(samples_root, name):
    return load_yaml(os.path.join(samples_root, "choreography", name + ".yaml"))


@pytest.mark.parametrize("name", ["combo_3hit_1h", "ultimate_s3_2h"])
def test_sample_choreographies_are_valid(samples_root, name):
    data = load_choreography(os.path.join(samples_root, "choreography", name + ".yaml"))
    assert data["id"] == name
    assert validate_choreography(data, name) == []


def test_every_sample_choreography_validates(samples_root):
    files = sorted(glob.glob(os.path.join(samples_root, "choreography", "*.yaml")))
    assert len(files) >= 2
    for f in files:
        assert validate_choreography(load_yaml(f), f) == []


def test_yaml_12_booleans_keep_off_as_a_string(samples_root):
    data = _sample(samples_root, "combo_3hit_1h")
    blinks = [e.get("blink") for e in data["tracks"]["face"] if "blink" in e]
    assert "off" in blinks and False not in blinks
    assert loads_yaml("a: off\nb: true\nc: yes") == {"a": "off", "b": True, "c": "yes"}


def test_expected_event_trace(samples_root):
    data = _sample(samples_root, "combo_3hit_1h")
    ev = expected_events(data)
    hits = [e for e in ev if e["signal"] == "hit_frame"]
    assert [(h["tick"], h["key"]) for h in hits] == [(36, "hit_1"), (54, "hit_2"), (70, "hit_3")]
    assert ev[-1] == {"tick": 100, "signal": "action_completed", "key": "combo_3hit_1h"}
    s3 = expected_events(_sample(samples_root, "ultimate_s3_2h"))
    assert {"tick": 74, "signal": "hit_frame", "key": "ultimate_hit"} in s3
    assert any(e["signal"] == "vfx_event" and e["key"] == "debris_burst" for e in s3), "vfx_burst entries emit vfx_event"


BAD_CASES = [
    (lambda d: d.update(version=2), "version must be 1"),
    (lambda d: d.update(duration_ticks=0), "duration_ticks"),
    (lambda d: d.update(caster="middle"), "formation slot"),
    (lambda d: d["tracks"].update(bogus=[]), "unknown track 'bogus'"),
    (lambda d: d["tracks"]["timing"].append({"t": 5, "pose_fps": 0}), "pose_fps"),
    (lambda d: d["tracks"]["pose"].append({"t": 500, "actor": "caster"}), "outside 0..duration_ticks"),
    (lambda d: d["tracks"]["pose"].append({"t": 5, "actor": "caster", "bones": {"tail": [0, 0, 0]}}), "unknown humanoid bone"),
    (lambda d: d["tracks"]["pose"].append({"t": 5, "actor": "caster", "bones": {"head": [0, 0]}}), "needs [x,y,z]"),
    (lambda d: d["tracks"]["pose"].append({"t": 5, "actor": "villain"}), "actor must be caster, target or a formation slot"),
    (lambda d: d["tracks"]["pose"].append({"t": 5, "actor": "caster", "ease": "bouncy"}), "unknown ease"),
    (lambda d: d["tracks"]["weapon"].append({"t": 5, "actor": "caster", "grip_mode": "three_handed"}), "grip_mode"),
    (lambda d: d["tracks"]["face"].append({"t": 5, "actor": "caster", "expression": "smug"}), "unknown expression"),
    (lambda d: d["tracks"]["face"].append({"t": 5, "actor": "caster", "expression": "sad", "blink": "sometimes"}), "blink must be"),
    (lambda d: d["tracks"]["camera"].append({"t": 5, "space": "orbitzz"}), "unknown camera space"),
    (lambda d: d["tracks"]["camera"].append({"t": 5, "shake": {"amp": 1}}), "shake needs"),
    (lambda d: d["tracks"]["vfx"].append({"t": 5, "type": "hit_spark", "at": "target.knee", "style": "star", "duration": 3}), "bad 'at' anchor"),
    (lambda d: d["tracks"]["vfx"].append({"t": 5, "type": "impact_frame", "mode": "sepia", "duration": 2}), "impact_frame mode"),
    (lambda d: d["tracks"]["vfx"].append({"t": 5, "type": "Fire Works!", "duration": 2}), "unknown vfx type"),   # any well-formed label is open
    (lambda d: d["tracks"]["events"].append({"t": 5, "type": "hit_frame", "id": "x", "source": "caster"}), "hit_frame needs 'target'"),
    (lambda d: d["tracks"]["events"].append({"t": 5.5, "type": "sfx_cue", "cue": "x"}), "t must be an integer tick"),
]


@pytest.mark.parametrize("mutate,message", BAD_CASES)
def test_invalid_choreographies_are_rejected(samples_root, mutate, message):
    data = copy.deepcopy(_sample(samples_root, "combo_3hit_1h"))
    mutate(data)
    errs = validate_choreography(data, "case")
    assert errs, "mutation should have been rejected: " + message
    assert any(message in e for e in errs), errs


def test_non_mapping_rejected():
    assert validate_choreography([1, 2, 3])


@pytest.mark.parametrize("style", ["disc", "crescent", "slice_burst", "radiance"])
def test_travelling_spark(samples_root, style):
    data = _sample(samples_root, "combo_3hit_1h")
    spark = dict(t=5, type="hit_spark", style=style, at="caster.rightHand",
                 to="target.chest", arc=[0, 1, 0], angle_deg=-20, duration=12)
    data["tracks"]["vfx"].append(spark)
    assert not validate_choreography(data)
    for key, bad in dict(to="target.bad", follow=True, duration=1, arc=[1],
                         to_offset="bad", angle_deg="bad").items():
        data["tracks"]["vfx"][-1] = {**spark, key: bad}
        assert validate_choreography(data), key


@pytest.mark.parametrize("key", ["sunbeam", "sustain_ticks", "lock_on_hit", "default_impact"])
def test_sigil_impact_options(samples_root, key):
    data = _sample(samples_root, "combo_3hit_1h")
    sigil = dict(t=5, target_slots=["right_0"], hit_tick=8, sunbeam=True, sustain_ticks=43, lock_on_hit=True, default_impact=False)
    data["tracks"]["aoe_sigils"] = [sigil]
    assert not validate_choreography(data)
    sigil[key] = "false"
    assert any(key in error for error in validate_choreography(data))


def test_pose_flow_and_spiral(samples_root):
    data = _sample(samples_root, "combo_3hit_1h")
    data["tracks"]["pose"][1]["ease"] = "flow"
    spark = dict(t=5, type="hit_spark", style="disc", at="caster.rightHand",
                 to="target.chest", spiral_turns=-1.35, duration=71)
    data["tracks"]["vfx"].append(spark)
    assert not validate_choreography(data)
    for bad in (True, 0, 3.1, "two"):
        data["tracks"]["vfx"][-1] = {**spark, "spiral_turns": bad}
        assert validate_choreography(data)
    spark["arc"] = [0, 1, 0]
    data["tracks"]["vfx"][-1] = spark
    assert validate_choreography(data)
    del spark["arc"], spark["to"]
    assert validate_choreography(data)


@pytest.mark.parametrize("bad", [[], "left", [[0, 0, 0]], [[1, 0, 0, 0]],
                                 [[0, 0, 0, -1]], [[0, 0, 0, .1], [0, .5, .1, 0]],
                                 [[0, 0, 0, .1], [246, 1, .1, 0]], [[0, float("nan"), 0, 0]]])
def test_floor_marks(samples_root, bad):
    data = load_yaml(os.path.join(samples_root, "demo", "dunstan", "faultline.yaml"))
    assert not validate_choreography(data)
    for key in ("left_steps", "right_steps"):
        clip = data["tracks"]["clips"][0]
        old = clip[key]
        clip[key] = bad
        assert any(key in e for e in validate_choreography(data))
        clip[key] = old


def test_a_light_grows_from_one_size_into_another(samples_root):
    spark = dict(t=5, type="hit_spark", style="disc", at="caster.rightHand", scale=0.4, scale_from=0.28, scale_to=0.0, duration=20)
    data = _sample(samples_root, "combo_3hit_1h")
    data["tracks"].setdefault("vfx", []).append(spark)
    assert not validate_choreography(data)
    data["tracks"]["vfx"][-1] = {**spark, "style": "star"}
    assert any("scale_from" in x for x in validate_choreography(data))


def test_a_sigil_can_hold_its_targets_in_place(samples_root):
    sigil = dict(t=5, target_slots=["right_0"], hit_tick=8, knockback=0)
    data = _sample(samples_root, "combo_3hit_1h")
    data["tracks"]["aoe_sigils"] = [sigil]
    assert not validate_choreography(data)
    data["tracks"]["aoe_sigils"] = [{**sigil, "knockback": -1}]
    assert any("knockback" in x for x in validate_choreography(data))
