# SPDX-License-Identifier: MPL-2.0
"""The `effekseer` visual layer and host-registered visual types on the stage.

Effekseer for Godot is optional; Lumina's build of it (third_party/effekseer_godot4) steps effects
frame-exactly from the stage's tick. These run headless (the effect simulation runs without a GPU):
a move's effect lands on the move's contact tick, a seek reproduces the effect's frame, a missing
effect shows its fallback, a host-registered visual type is made, and an unregistered one is skipped.
"""
from __future__ import annotations

import json
import os
import subprocess

import pytest
from scripts.engine import REDOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

_SCRIPT = """extends SceneTree
func _initialize() -> void:
	_main.call_deferred()
func _effects(stage: LuminaStage) -> Array:
	var out := []
	for n in stage._vfx:
		if is_instance_valid(n) and n is LuminaEffekseerFx:
			out.append({"effect": str(n._entry.get("effect", "")).get_file(), "age": n.age, "frame": n._emitter.call("get_frame") if n._manual else -1.0})
	return out
func _main() -> void:
	var out := {"available": LuminaEffekseerFx.available()}
	var gs := GDScript.new()
	gs.source_code = "extends Node3D\\nvar age := 0\\nfunc setup(stage, entry, tick, seq) -> bool:\\n\\treturn true\\nfunc step_tick() -> void:\\n\\tage += 1\\nfunc is_finished() -> bool:\\n\\treturn age >= 5\\n"
	gs.reload()
	LuminaVfxTypes.register("probe_glow", gs)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	for s in ["left_0", "left_1", "left_2", "left_3", "right_0", "right_1", "right_2", "right_3"]:
		stage.spawn_actor(StringName(s), "res://samples/compiled/characters/vroid_male")
	var opts := {"styles": {"left_1": "heavy_deliberate"}, "weapons_root": "res://samples/compiled/weapons"}
	stage.play_choreography("res://samples/choreography/move_whip_4v4.yaml", opts)
	var hit_tick := -1
	for e in stage.spec.track("events"):
		if str(e.get("type")) == "hit_frame":
			hit_tick = int(e["t"])
	out["hit_tick"] = hit_tick
	var starts := {}
	for t in 70:
		stage.step_tick(1)
		for fx in _effects(stage):
			if not starts.has(fx["effect"]):
				starts[fx["effect"]] = {"tick": stage.get_tick(), "frame": fx["frame"]}
	out["starts"] = starts
	stage.seek_tick(58)
	out["after_seek"] = _effects(stage)
	stage.play_choreography("res://samples/choreography/move_whip_4v4.yaml", opts)
	for t in 58:
		stage.step_tick(1)
	out["straight"] = _effects(stage)
	# a missing effect falls back to its built-in entry; a registered type is made; an unknown one is skipped
	var d := {"version": 1, "id": "fx_probe", "duration_ticks": 20, "caster": "left_0", "target": "right_0", "tracks": {"vfx": [
		{"t": 2, "type": "effekseer", "effect": "res://nowhere/missing.efkefc", "at": "target.chest", "fallback": {"type": "hit_impact", "strength": 1.0, "duration": 10}},
		{"t": 2, "type": "probe_glow", "at": "target.chest"},
		{"t": 2, "type": "nobody_registered_this", "at": "target.chest"}]}}
	stage.play_choreography(d, {})
	stage.step_tick(1)
	stage.step_tick(1)
	var kinds := []
	for n in stage._vfx:
		if is_instance_valid(n):
			kinds.append(n.get_script().get_global_name() if n.get_script().get_global_name() != "" else "probe_glow")
	out["fallback_kinds"] = kinds
	print("EFX_JSON:" + JSON.stringify(out))
	quit(0)
"""


@pytest.mark.skipif(not os.path.isfile(REDOT), reason="Redot binary not available")
def test_the_effekseer_layer_on_a_move(tmp_path):
    script = os.path.join(ROOT, "project", "_effekseer_layer_tmp.gd")
    open(script, "w", newline="\n").write(_SCRIPT)
    try:
        proc = subprocess.run([REDOT, "--headless", "--path", "project", "--script", "res://_effekseer_layer_tmp.gd"],
                              cwd=ROOT, env=dict(os.environ, HOME=str(tmp_path)), capture_output=True, text=True, timeout=400)
    finally:
        os.remove(script)
    line = next((l for l in proc.stdout.splitlines() if l.startswith("EFX_JSON:")), None)
    assert line is not None, proc.stdout[-3000:] + proc.stderr[-3000:]
    r = json.loads(line[len("EFX_JSON:"):])
    kinds = r["fallback_kinds"]
    assert "LuminaHitImpact" in kinds and "probe_glow" in kinds          # fallback shown, registered type made
    assert "no visual layer type registered for 'nobody_registered_this'" in proc.stderr + proc.stdout
    if not r["available"]:
        pytest.skip("Effekseer plugin not loadable here: only the fallback path was checked")
    hit = r["starts"]["ToonHit.efkefc"]
    assert hit["tick"] == r["hit_tick"]                                   # the burst lands on the move's contact
    assert hit["frame"] == pytest.approx(13 + 1)                          # past its lead-in (start_frame), stepped once
    assert r["starts"]["Aura01.efkefc"]["tick"] < r["hit_tick"]           # the tip effect rides from the strike
    assert sorted(map(json.dumps, r["after_seek"])) == sorted(map(json.dumps, r["straight"]))   # seek reproduces frames
