# SPDX-License-Identifier: MPL-2.0
"""multi-unit 4v4 battle staging + the per-actor FSM.

These tests pin the Python compiler side of the N-vs-M runtime: formation-slot actor references,
the optional top-level `approach` / `return` blocks, the `projectiles` and `aoe_sigils` tracks,
`target_reaction` / `target_slots` on hit_frame events, slot anchors in vfx `at`, and — crucially —
the `expected_events` trace. The trace assertions below are cross-validated against the trace the
Redot headless capture proved the runtime actually emits, so the compiler
and the engine cannot drift apart silently.
"""

from __future__ import annotations

import copy
import glob
import os

import pytest

from lumina_compiler.schemas import (SLOT_RE, expected_events, load_choreography, load_yaml,
                                     validate_choreography)

VOLLEY = "ranged_volley_4v4"
AOE = "aoe_ultimate_4v4"


def _sample(samples_root, name):
    return load_yaml(os.path.join(samples_root, "choreography", name + ".yaml"))


# --------------------------------------------------------------------------- samples are valid

@pytest.mark.parametrize("name", [VOLLEY, AOE])
def test_4v4_samples_are_valid(samples_root, name):
    data = load_choreography(os.path.join(samples_root, "choreography", name + ".yaml"))
    assert data["id"] == name
    assert validate_choreography(data, name) == []


def test_every_sample_choreography_validates(samples_root):
    files = sorted(glob.glob(os.path.join(samples_root, "choreography", "*.yaml")))
    assert len(files) >= 4, "expected the two 1v1 samples plus the two 4v4 samples"
    for f in files:
        assert validate_choreography(load_yaml(f), f) == []


def test_4v4_samples_use_formation_slots(samples_root):
    for name in (VOLLEY, AOE):
        data = _sample(samples_root, name)
        assert SLOT_RE.match(data["caster"]) and SLOT_RE.match(data["target"])
        # every driven actor reference (pose track) is a role or a formation slot
        for e in data["tracks"]["pose"]:
            assert e["actor"] == "caster" or e["actor"] == "target" or SLOT_RE.match(e["actor"]), e


# ------------------------------------------------------------------- expected-events cross-check
# These are the exact traces the Redot headless capture confirmed the runtime emits (and that the
# GDScript LuminaChoreographySpec.expected_events() agrees with). If the compiler's trace ever
# diverges from what the engine emits, these fail.

VOLLEY_TRACE = [
    {"tick": 40, "signal": "projectile_spawned", "key": "bolt_1"},
    {"tick": 40, "signal": "sfx_cue", "key": "volley_shot_1"},
    {"tick": 54, "signal": "hit_frame", "key": "bolt_1"},
    {"tick": 56, "signal": "projectile_spawned", "key": "bolt_2"},
    {"tick": 56, "signal": "sfx_cue", "key": "volley_shot_2"},
    {"tick": 70, "signal": "hit_frame", "key": "bolt_2"},
    {"tick": 74, "signal": "projectile_spawned", "key": "crescent_1"},
    {"tick": 74, "signal": "sfx_cue", "key": "volley_shot_3"},
    {"tick": 92, "signal": "hit_frame", "key": "crescent_1"},
    {"tick": 170, "signal": "action_completed", "key": VOLLEY},
]

AOE_TRACE = [
    {"tick": 78, "signal": "sfx_cue", "key": "aoe_charge"},
    {"tick": 78, "signal": "vfx_event", "key": "sigil_ultimate"},
    {"tick": 94, "signal": "hit_frame", "key": "sigil_ultimate_right_0"},
    {"tick": 94, "signal": "hit_frame", "key": "sigil_ultimate_right_1"},
    {"tick": 94, "signal": "hit_frame", "key": "sigil_ultimate_right_2"},
    {"tick": 94, "signal": "hit_frame", "key": "sigil_ultimate_right_3"},
    {"tick": 94, "signal": "sfx_cue", "key": "aoe_impact"},
    {"tick": 210, "signal": "action_completed", "key": AOE},
]


def test_volley_expected_events_trace(samples_root):
    assert expected_events(_sample(samples_root, VOLLEY)) == VOLLEY_TRACE


def test_aoe_expected_events_trace(samples_root):
    assert expected_events(_sample(samples_root, AOE)) == AOE_TRACE


def test_projectile_arrival_tick_is_launch_plus_travel(samples_root):
    # bolt_1 launches at 40 with travel_ticks 14 -> hit_frame lands exactly at 54
    ev = expected_events(_sample(samples_root, VOLLEY))
    spawn = next(e for e in ev if e["signal"] == "projectile_spawned" and e["key"] == "bolt_1")
    hit = next(e for e in ev if e["signal"] == "hit_frame" and e["key"] == "bolt_1")
    assert hit["tick"] - spawn["tick"] == 14


def test_sigil_hit_frame_is_per_target_slot_on_shared_tick(samples_root):
    ev = expected_events(_sample(samples_root, AOE))
    sigil_hits = [e for e in ev if e["signal"] == "hit_frame" and str(e["key"]).startswith("sigil_ultimate_")]
    assert len(sigil_hits) == 4
    assert {e["tick"] for e in sigil_hits} == {94}, "all four targets react on the shared hit tick"
    assert {e["key"] for e in sigil_hits} == {"sigil_ultimate_right_%d" % i for i in range(4)}


def test_1v1_traces_unchanged_by_track_e(samples_root):
    # Backwards compatibility: the legacy 1v1 samples emit no projectile / sigil signals at all.
    for name in ("combo_3hit_1h", "ultimate_s3_2h"):
        ev = expected_events(_sample(samples_root, name))
        assert not any(e["signal"] == "projectile_spawned" for e in ev), name
        assert not any(str(e["key"]).startswith("sigil_") for e in ev), name
    combo = expected_events(_sample(samples_root, "combo_3hit_1h"))
    assert [(h["tick"], h["key"]) for h in combo if h["signal"] == "hit_frame"] == [
        (36, "hit_1"), (54, "hit_2"), (70, "hit_3")]


# ------------------------------------------------------------------------ formation slot regex

@pytest.mark.parametrize("slot", ["left_0", "left_1", "left_2", "left_3", "right_0", "right_3"])
def test_formation_slots_are_valid_refs(slot):
    assert SLOT_RE.match(slot)


@pytest.mark.parametrize("bad", ["middle", "left_x", "l_0", "left0", "caster_left", "", "left_-1"])
def test_non_slots_are_rejected(bad):
    assert not SLOT_RE.match(bad)


# --------------------------------------------------------------------- approach / return blocks

def test_4v4_samples_declare_approach_and_return(samples_root):
    for name in (VOLLEY, AOE):
        data = _sample(samples_root, name)
        assert isinstance(data.get("approach"), dict), name
        assert isinstance(data.get("return"), dict), name
        assert SLOT_RE.match(data["approach"]["actor"]), name


def test_approach_and_return_are_optional(samples_root):
    data = copy.deepcopy(_sample(samples_root, VOLLEY))
    del data["approach"]
    del data["return"]
    assert validate_choreography(data, "no_approach") == []


BAD_CASES = [
    # actor references
    (lambda d: d["tracks"]["pose"].append({"t": 5, "actor": "villain"}), "actor must be caster, target or a formation slot"),
    # approach block
    (lambda d: d.update(approach={"actor": "middle"}), "actor must be caster, target or a formation slot"),
    (lambda d: d.update(approach={"toward": "nowhere"}), "toward must be caster, target or a formation slot"),
    (lambda d: d.update(approach={"ticks": 0}), "ticks must be an integer in 1..120"),
    (lambda d: d.update(approach={"ticks": 500}), "ticks must be an integer in 1..120"),
    (lambda d: d.update(approach={"arc": 1.5}), "arc must be in 0..1"),
    (lambda d: d.update(approach={"gap": 0}), "gap must be a positive number"),
    (lambda d: d.update(approach={"afterimage": "yes"}), "afterimage must be true/false"),
    (lambda d: d.update(approach={"bogus": 1}), "unknown field 'bogus'"),
    (lambda d: d.update(approach=[1, 2]), "approach must be a mapping"),
    # projectiles
    (lambda d: d["tracks"].setdefault("projectiles", []).append({"t": 5, "actor": "left_0", "target": "right_0", "kind": "laser"}),
     "unknown projectile kind"),
    (lambda d: d["tracks"].setdefault("projectiles", []).append({"t": 5, "actor": "left_0", "target": "right_0", "travel_ticks": 0}),
     "travel_ticks must be an integer in 1..240"),
    (lambda d: d["tracks"].setdefault("projectiles", []).append({"t": 5, "actor": "left_0", "target": "right_0", "travel_ticks": 300}),
     "travel_ticks must be an integer in 1..240"),
    (lambda d: d["tracks"].setdefault("projectiles", []).append({"t": 5, "actor": "left_0"}),
     "needs a target or target_slots"),
    (lambda d: d["tracks"].setdefault("projectiles", []).append({"t": 5, "actor": "left_0", "target": "right_0", "hit_reaction": "splat"}),
     "unknown hit_reaction"),
    (lambda d: d["tracks"].setdefault("projectiles", []).append({"t": 5, "actor": "left_0", "target": "right_0", "scale": -1}),
     "scale must be a positive number"),
    (lambda d: d["tracks"].setdefault("projectiles", []).append({"t": 5, "actor": "left_0", "target_slots": []}),
     "target_slots must be a non-empty list"),
    # aoe sigils
    (lambda d: d["tracks"].setdefault("aoe_sigils", []).append({"t": 5}),
     "aoe_sigils entry needs target_slots"),
    (lambda d: d["tracks"].setdefault("aoe_sigils", []).append({"t": 5, "target_slots": ["right_0"], "reaction": "splat"}),
     "unknown reaction"),
    (lambda d: d["tracks"].setdefault("aoe_sigils", []).append({"t": 5, "target_slots": ["right_0"], "ko_slots": ["left_0"]}),
     "ko_slots must be a subset of target_slots"),
    (lambda d: d["tracks"].setdefault("aoe_sigils", []).append({"t": 5, "target_slots": ["right_0"], "hit_tick": -3}),
     "hit_tick must be a non-negative integer"),
    (lambda d: d["tracks"].setdefault("aoe_sigils", []).append({"t": 5, "target_slots": ["right_0"], "radius": 0}),
     "radius must be a positive number"),
    # hit_frame target_reaction / target_slots
    (lambda d: d["tracks"].setdefault("events", []).append(
        {"t": 5, "type": "hit_frame", "id": "x", "source": "caster", "target": "target", "hit_index": 1,
         "target_reaction": "splat"}), "unknown target_reaction"),
    (lambda d: d["tracks"].setdefault("events", []).append(
        {"t": 5, "type": "hit_frame", "id": "x", "source": "caster", "target": "target", "hit_index": 1,
         "target_slots": []}), "target_slots must be a non-empty list"),
]


@pytest.mark.parametrize("mutate,message", BAD_CASES)
def test_invalid_track_e_mutations_are_rejected(samples_root, mutate, message):
    data = copy.deepcopy(_sample(samples_root, VOLLEY))
    mutate(data)
    errs = validate_choreography(data, "case")
    assert errs, "mutation should have been rejected: " + message
    assert any(message in e for e in errs), errs


def test_valid_slot_mutations_are_accepted(samples_root):
    # a formation slot is a legal actor everywhere a role is; ko_slots subset of target_slots passes
    data = copy.deepcopy(_sample(samples_root, VOLLEY))
    data["tracks"]["pose"].append({"t": 5, "actor": "left_2", "bones": {"head": [0, 10, 0]}})
    data["tracks"]["aoe_sigils"] = [{"t": 100, "target_slots": ["right_0", "right_1"], "ko_slots": ["right_1"]}]
    data["tracks"]["events"].append({"t": 120, "type": "hit_frame", "id": "h", "source": "caster",
                                     "target": "target", "hit_index": 1, "target_reaction": "guard",
                                     "target_slots": ["right_0", "right_1"]})
    assert validate_choreography(data, "ok") == []


# ----------------------------------------------------------------------- slot anchors in vfx at

def test_slot_anchor_in_vfx_at_is_valid(samples_root):
    data = copy.deepcopy(_sample(samples_root, VOLLEY))
    data["tracks"]["vfx"].append({"t": 100, "type": "hit_spark", "at": "left_3.chest", "style": "star",
                                  "duration": 6})
    assert validate_choreography(data, "slot_anchor") == []


def test_bad_anchor_in_vfx_at_is_rejected(samples_root):
    data = copy.deepcopy(_sample(samples_root, VOLLEY))
    data["tracks"]["vfx"].append({"t": 100, "type": "hit_spark", "at": "left_3.knee", "style": "star",
                                  "duration": 6})
    errs = validate_choreography(data, "bad_anchor")
    assert any("bad 'at' anchor" in e for e in errs), errs

def test_framing_and_clearance(samples_root):
    data = _sample(samples_root, VOLLEY)
    data["approach"] = {"gap": "move", "clearance_slot": "left_hand_shield"}
    data["tracks"]["camera"][0]["frame_actor"] = "right_0"
    assert not validate_choreography(data, "valid")
    for section, key, bad in [
        ("approach", "gap", 1.5), ("approach", "clearance_slot", "wand"),
        ("return", "clearance_slot", "back"), ("camera", "frame_actor", "missing"),
    ]:
        case = copy.deepcopy(data)
        block = case["tracks"]["camera"][0] if section == "camera" else case.setdefault(section, {})
        block[key] = bad
        assert validate_choreography(case, "invalid")


def test_attachment_clearance_values():
    from lumina_compiler.schemas import validate_attachments, ManifestError
    item = dict(bundle="shield", slot="left_hand_shield", reach_extension_m=.31)
    assert validate_attachments([item], "test", ".")[0]["reach_extension_m"] == .31
    for bad in (-1, float("nan"), True, "0.5"):
        with pytest.raises(ManifestError, match="reach_extension_m"):
            validate_attachments([dict(item, reach_extension_m=bad)], "test", ".")


def test_direct_group_hit_and_return():
    hit = dict(t=15, type="hit_frame", source="left_1", target_slots=["right_1", "right_0"],
               id="cross", hit_index=2, target_reaction="hit_light")
    home = dict(actors=["left_0", "left_1"], reset_root=True)
    data = dict(version=1, id="group", duration_ticks=90, caster="left_0", target="right_0",
                tracks={"events": [hit]}, **{"return": home})
    assert validate_choreography(data, "group") == []
    assert [e["key"] for e in expected_events(data) if e["signal"] == "hit_frame"] == [
        "cross_right_0", "cross_right_1"]
    hit["target"] = "target"
    assert [e["key"] for e in expected_events(data) if e["signal"] == "hit_frame"] == ["cross"]
    del hit["target"]
    for block, key in [(hit, "target_slots"), (home, "actors")]:
        original = block[key]
        for bad in ([], "left_1", ["right_0", "right_0"], ["caster"]):
            block[key] = bad
            assert validate_choreography(data, "group")
        block[key] = original
    home["actor"] = "caster"
    assert validate_choreography(data, "group")


def test_audio_loop_state(samples_root):
    data = _sample(samples_root, AOE)
    trace = expected_events(data)
    loop = dict(type="sfx_loop", t=5, actor="right_0", cue="hum", duration_ticks=12)
    data["tracks"].setdefault("events", []).append(loop)
    assert validate_choreography(data, "loop") == []
    assert expected_events(data) == trace
    for key, bad in [("actor", "unknown"), ("duration_ticks", True), ("duration_ticks", 0), ("cue", " ")]:
        data["tracks"]["events"][-1] = dict(loop, **{key: bad})
        assert validate_choreography(data, "loop")


def test_conditional_move_contract(samples_root):
    data = _sample(samples_root, "boss_relay")
    moves = data["tracks"]["moves"]
    moves[1]["cancel_with_parent"] = True
    assert validate_choreography(data, "relay") == []
    moves[0]["cancel_with_parent"] = True
    assert any("requires after" in error for error in validate_choreography(data, "relay"))
    moves[0]["cancel_with_parent"] = "yes"
    assert any("must be boolean" in error for error in validate_choreography(data, "relay"))
