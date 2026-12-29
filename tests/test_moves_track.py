# SPDX-License-Identifier: MPL-2.0
"""The choreography `moves` track: a fighter's generated move in its style, hits on its contact."""
from __future__ import annotations

import json
import os
import subprocess

import pytest
import yaml

from lumina_compiler.schemas import validate_choreography
from scripts.engine import REDOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SAMPLES = os.path.join(ROOT, "project", "samples")
CHOREO = os.path.join(SAMPLES, "choreography", "move_cleave_4v4.yaml")
MOVES = os.path.join(SAMPLES, "compiled", "characters", "vroid_male", "moves")


def _doc(**move):
    entry = {"t": 10, "actor": "caster", "move": "blade_overhead_cleave"}
    entry.update(move)
    return {"version": 1, "id": "t", "duration_ticks": 100, "caster": "left_0", "target": "right_0",
            "tracks": {"moves": [entry]}}


def test_the_sample_move_choreography_validates():
    assert validate_choreography(yaml.safe_load(open(CHOREO))) == []


@pytest.mark.parametrize("bad, message", [
    ({"move": ""}, "needs a move id"),
    ({"align": "middle"}, "align must be start or contact"),
    ({"hit": "yes"}, "hit must be a mapping"),
    ({"blend_ticks": -1}, "blend_ticks"),
])
def test_bad_move_entries_are_reported(bad, message):
    errs = validate_choreography(_doc(**bad))
    assert any(message in e for e in errs), errs


def test_an_approach_may_stop_at_the_move_reach():
    d = _doc()
    d["approach"] = {"actor": "caster", "gap": "move"}
    assert validate_choreography(d) == []
    d["approach"]["gap"] = "far"
    assert validate_choreography(d)


def _capture(style: str, tmp_path) -> dict:
    out = tmp_path / style
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    proc = subprocess.run(
        [REDOT, "--headless", "--path", "project", "--script", "res://director/headless_capture.gd", "--",
         "--choreography", "res://samples/choreography/move_cleave_4v4.yaml", "--roster", "4v4",
         "--caster-bundle", "res://samples/compiled/characters/vroid_male", "--styles", "left_1=" + style,
         "--no-strict", "--out", str(out)],
        cwd=ROOT, env=dict(os.environ, HOME=str(home)), capture_output=True, text=True, timeout=600)
    path = out / "events.json"
    assert path.exists(), proc.stdout[-3000:] + proc.stderr[-3000:]
    return json.load(open(path))


@pytest.mark.skipif(not os.path.isfile(REDOT), reason="Redot binary not available")
def test_each_style_hits_on_its_own_contact_tick(tmp_path):
    ticks = {}
    for style in ("heavy_deliberate", "light_quick"):
        res = _capture(style, tmp_path)
        assert res["failed"] == [], res["failed"]                      # incl. determinism and seek checks
        hits = [e["tick"] for e in res["trace"] if e["signal"] == "hit_frame"]
        clip = json.load(open(os.path.join(MOVES, "blade_overhead_cleave__%s.lumina_motion.json" % style)))
        dur = round((clip["frame_count"] - 1) / clip["fps"] * 60)
        assert hits == [18 + round(clip["markers"]["contact"] * dur)]   # the move starts at t 18
        ticks[style] = hits[0]
    assert ticks["heavy_deliberate"] > ticks["light_quick"]             # the heavy wind-up lands later


_FSM_SCRIPT = """extends SceneTree
func _initialize() -> void:
	_main.call_deferred()
func _main() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var out := {}
	for style in ["heavy_deliberate", "light_quick", ""]:
		var a := stage.spawn_actor(&"left_0", "res://samples/compiled/characters/vroid_male")
		a.style = style
		var fsm: LuminaActorFSM = stage.fsms["left_0"]
		var idle := fsm.generated_clip("idle")
		var react := fsm.generated_clip("hit_heavy")
		fsm.set_state(&"hit_heavy")
		var mid := fsm.start_tick + fsm.duration / 3
		fsm.step(mid)
		var lean := (fsm.overlay.get("spine", Quaternion.IDENTITY) as Quaternion).get_angle()
		out[style] = {"idle": idle.id if idle != null else "", "react": react.id if react != null else "",
			"duration": fsm.duration, "react_ticks": roundi(react.duration_ticks()) if react != null else -1,
			"spine_deg": rad_to_deg(lean), "uses_generated": fsm.uses_generated()}
		stage.remove_actor(&"left_0")
		await process_frame
	print("FSM_JSON:" + JSON.stringify(out))
	quit(0)
"""


@pytest.mark.skipif(not os.path.isfile(REDOT), reason="Redot binary not available")
def test_the_fsm_idles_and_reacts_with_the_fighters_generated_motion(tmp_path):
    script = os.path.join(ROOT, "project", "_fsm_generated_tmp.gd")
    open(script, "w", newline="\n").write(_FSM_SCRIPT)
    try:
        proc = subprocess.run([REDOT, "--headless", "--path", "project", "--script", "res://_fsm_generated_tmp.gd"],
                              cwd=ROOT, env=dict(os.environ, HOME=str(tmp_path)), capture_output=True, text=True, timeout=300)
    finally:
        os.remove(script)
    line = next((l for l in proc.stdout.splitlines() if l.startswith("FSM_JSON:")), None)
    assert line is not None, proc.stdout[-2000:] + proc.stderr[-2000:]
    res = json.loads(line[len("FSM_JSON:"):])
    for style in ("heavy_deliberate", "light_quick"):
        r = res[style]
        assert r["idle"] == "idle_unarmed__" + style            # no weapon in hand: the unarmed idle
        assert r["react"] == "react_hit_heavy__" + style and r["duration"] == r["react_ticks"]
    assert res["light_quick"]["spine_deg"] > res["heavy_deliberate"]["spine_deg"]   # the light body is rocked further
    assert res[""]["idle"] == "" and res[""]["react"] == ""                        # no style: the old tables
