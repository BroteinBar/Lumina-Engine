# SPDX-License-Identifier: MPL-2.0
"""Vanishing and re-forming (`burn`, `turn`), clips that carry their own height, and hits that do not push."""
import copy

import pytest

from lumina_compiler import schemas

PLAY = {"version": 1, "id": "x", "duration_ticks": 60, "default_pose_fps": 30, "caster": "left_0", "target": "right_0", "tracks": {
    "pose": [{"t": 0, "actor": "caster", "burn": 0.0, "turn": 0}, {"t": 9, "actor": "caster", "burn": 1.0, "turn": 180, "ease": "step"}],
    "clips": [{"t": 0, "actor": "caster", "clip": "a", "duration": 20, "from": 0.3, "to": 1.0, "root_from": "clip"}],
    "events": [{"t": 9, "type": "hit_frame", "id": "h", "source": "caster", "target": "target", "hit_index": 1, "strength": 1.0,
                "target_reaction": "hit_light", "knockback": 0.1}]}}


def check(play):
    errors = schemas.validate_choreography(play)
    return errors[0] if isinstance(errors, tuple) else errors


def test_the_new_controls_are_accepted():
    assert not check(copy.deepcopy(PLAY))


@pytest.mark.parametrize("track,n,key,bad", [("pose", 0, "burn", 1.5), ("pose", 0, "turn", "back"), ("clips", 0, "root_from", "hips"),
                                             ("events", 0, "knockback", -1)])
def test_wrong_values_are_named(track, n, key, bad):
    play = copy.deepcopy(PLAY)
    play["tracks"][track][n][key] = bad
    assert any(key in str(e) for e in check(play))


def test_an_action_can_ease_into_the_idle():
    assert not check({**copy.deepcopy(PLAY), "settle_from": 40})
    for bad in (0, 60, 12.5, "end", True):
        assert any("settle_from" in str(e) for e in check({**copy.deepcopy(PLAY), "settle_from": bad}))
