# SPDX-License-Identifier: MPL-2.0
"""A skill in other colours: one `recolor`, carried by the look file into the play."""
import copy
from pathlib import Path

import pytest

from lumina_compiler.attack import read_look
from lumina_compiler.schemas import ManifestError, validate_choreography

LOOKS = Path(__file__).parents[1] / "project/samples/skills/looks"
COLOURS = {"core": [2, 2, 3], "body": [0, 0, 0], "edge": [0.8, 0.2, 2.6], "deep": [0.1, 0, 0.4]}


def play(**more):
    return {"version": 1, "id": "x", "duration_ticks": 60, "caster": "left_0", "target": "right_0", "tracks": {"vfx": [
        {"t": 0, "type": "effekseer", "effect": "res://a.efkefc", "at": "target.chest", "duration": 10}]}, **more}


def faults(p):
    out = validate_choreography(p)
    return [str(x) for x in (out[0] if isinstance(out, tuple) else out)]


def test_dusk_is_fire_with_other_colours():
    fire, dusk = read_look(LOOKS / "fire.look.yaml"), read_look(LOOKS / "dusk.look.yaml")
    assert "recolor" not in fire and set(dusk["recolor"]) - {"glow"} == set(COLOURS)
    assert dusk["cut"] == fire["cut"] and dusk["finish"] == fire["finish"]
    assert dusk["backdrop_dim"] != fire["backdrop_dim"]


def test_a_look_cannot_be_like_itself(tmp_path):
    (tmp_path / "a.yaml").write_text("like: b.yaml\n")
    (tmp_path / "b.yaml").write_text("like: a.yaml\n")
    with pytest.raises(ManifestError):
        read_look(tmp_path / "a.yaml")


def test_recolor_is_checked():
    assert not faults(play()) and not faults(play(recolor=COLOURS)) and not faults(play(recolor={**COLOURS, "glow": 0.4}))
    for bad in ({"core": [1, 1, 1]}, {**COLOURS, "edge": [1, 2]}, {**COLOURS, "deep": [-1, 0, 0]}, "violet", {**COLOURS, "glow": 9}):
        assert any("recolor" in f for f in faults(play(recolor=bad)))


def test_one_effect_can_keep_its_own_colours():
    p = play(recolor=COLOURS)
    p["tracks"]["vfx"][0]["recolor"] = False
    assert not faults(p)
    q = copy.deepcopy(p)
    q["tracks"]["vfx"][0]["recolor"] = True
    assert any("recolor" in f for f in faults(q))


def test_an_attack_can_use_a_look_with_ribbon_fire():
    """The arc of Ilka's blades is a ribbon: draw-attack has to say whose hand it follows."""
    from lumina_compiler import attack
    src = open(attack.__file__, encoding="utf-8").read()
    assert 'e.get("type") == "slash_ribbon"' in src
    entry = next(e for e in read_look(LOOKS.parents[1] / "demo/ilka/ilka.look.yaml")["blade"] if e["type"] == "slash_ribbon")
    p = play()
    p["tracks"]["vfx"].append({**entry, "actor": "caster", "hand": "right", "t": 2, "duration": 12})
    assert not faults(p)
