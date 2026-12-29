# SPDX-License-Identifier: MPL-2.0
"""A new kind of weapon is content, not an engine release: the whip blade acceptance test.

The whip blade (a skinned segmented blade with a `chain` part), its lash move and a 4v4 skill are
all data. These tests check that no engine code knows what a whip is, that the pieces it relies
on are general (weapons with bones, parts by role, registered part behaviours, registered
generator primitives, versioned formats), and that the bow — once a special case in the grip
code — runs on the same part system.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess

import pytest
import yaml

from lumina_compiler.cli import main as cli
from scripts.engine import REDOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SAMPLES = os.path.join(ROOT, "project", "samples")
COMPILED = os.path.join(SAMPLES, "compiled")
ENGINE_DIRS = [os.path.join(ROOT, "project", "addons", "lumina"), os.path.join(ROOT, "compiler", "lumina_compiler")]
# the sample-asset builder generates the sample props (the bow, the spear, the whip blade's model):
# it is content generation that happens to live in the package, not engine behaviour
NOT_ENGINE = {"sample_props.py"}


def _python_code_words(path: str) -> str:
    """Identifiers and string literals of a Python file, docstrings and comments left out."""
    tree = ast.parse(open(path).read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant):
                docs.add(id(first.value))
    words = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            words.append(node.id)
        elif isinstance(node, ast.Attribute):
            words.append(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            words.append(node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            words.append(node.value)
    return " ".join(words)


def _gdscript_code(path: str) -> str:
    """A GDScript file with its comments removed (a '#' outside a string starts one)."""
    out = []
    for line in open(path):
        code, quote = [], None
        for ch in line:
            if quote:
                code.append(ch)
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
                code.append(ch)
            elif ch == "#":
                break
            else:
                code.append(ch)
        out.append("".join(code))
    return "".join(out)


def test_no_engine_code_knows_what_a_whip_is():
    offenders = []
    for d in ENGINE_DIRS:
        for dirpath, _, files in os.walk(d):
            for f in files:
                p = os.path.join(dirpath, f)
                if f in NOT_ENGINE:
                    continue
                if f.endswith(".py"):
                    text = _python_code_words(p)
                elif f.endswith(".gd") or f.endswith(".gdshader"):
                    text = _gdscript_code(p)
                else:
                    continue
                if re.search(r"whip", text, re.I):
                    offenders.append(os.path.relpath(p, ROOT))
    assert offenders == []


def test_the_whip_blade_compiles_as_a_skinned_weapon_with_a_chain(tmp_path):
    assert cli(["weapon", os.path.join(SAMPLES, "weapons", "lumina_whip_blade", "weapon.yaml"), "--out", str(tmp_path)]) == 0
    b = json.load(open(tmp_path / "weapon_bundle.json"))
    assert b["schema_version"] == 2 and b["archetype"] == "whip_blade"          # a label with no defaults
    chain = next(p for p in b["parts"] if p["role"] == "chain")
    assert len(chain["joints"]) == 11
    assert b["sockets"]["blade_tip"]["bone"] == "seg_tip" and b["sockets"]["blade_tip"]["rest_pos"][1] > 1.3
    from lumina_compiler.gltf_io import Gltf
    g = Gltf.load(str(tmp_path / "weapon.glb"))
    assert g.doc.get("skins") and len(g.doc["skins"][0]["joints"]) == 12


def test_unknown_part_roles_pass_through_the_compiler(tmp_path):
    m = yaml.safe_load(open(os.path.join(SAMPLES, "weapons", "anime_sword_1h", "weapon.yaml")))
    m.update({"version": 2, "source": os.path.join(SAMPLES, "raw", "weapons", "anime_sword_1h.glb"),
              "parts": [{"role": "glow_rune", "name": "rune", "colour": [1, 0.5, 0], "pulse_hz": 2}]})
    m.pop("output", None)
    (tmp_path / "weapon.yaml").write_text(yaml.safe_dump(m))
    assert cli(["weapon", str(tmp_path / "weapon.yaml"), "--out", str(tmp_path / "out")]) == 0
    b = json.load(open(tmp_path / "out" / "weapon_bundle.json"))
    assert b["parts"] == [{"role": "glow_rune", "name": "rune", "colour": [1, 0.5, 0], "pulse_hz": 2}]


def test_version_1_weapons_still_compile(tmp_path):
    assert yaml.safe_load(open(os.path.join(SAMPLES, "weapons", "anime_sword_1h", "weapon.yaml")))["version"] == 1
    assert cli(["weapon", os.path.join(SAMPLES, "weapons", "anime_sword_1h", "weapon.yaml"), "--out", str(tmp_path)]) == 0


def test_a_newer_move_format_is_refused_clearly(tmp_path):
    from lumina_compiler.motion_gen.moves import load_move
    (tmp_path / "m.move.yaml").write_text("version: 7\nid: future\nphases: []\n")
    with pytest.raises(ValueError, match="format version 7"):
        load_move(str(tmp_path / "m.move.yaml"))


PLUGIN = '''
import numpy as np

def _palm_up(ctx, g, W, P, ch):
    """A striker no engine has: the striking hand held out, raised by `lift_hand` (0..1)."""
    from lumina_compiler.motion_gen.solver import LimbGoal
    arm = "arm_r" if ctx.side < 0 else "arm_l"
    shoulder = P[ctx.plan.limbs[arm].ik[0]]
    target = shoulder + np.array([0.0, -0.3 + 0.5 * ch.get("lift_hand", 0.0), 0.3])
    g.limbs[arm] = LimbGoal(target=target)

def register(moves):
    moves.register_striker("palm_up", _palm_up)
'''


def test_a_plugin_adds_a_striker_and_a_move_uses_it(tmp_path):
    (tmp_path / "palm.py").write_text(PLUGIN)
    (tmp_path / "raise.move.yaml").write_text(yaml.safe_dump({
        "version": 1, "id": "raise_palm", "striker": "palm_up", "channel_groups": {"lift_hand": "striker"},
        "initial": {"lift_hand": 0}, "phases": [{"name": "raise", "duration": 0.3, "keys": {"lift_hand": 1}}]}))
    out = tmp_path / "out"
    assert cli(["generate-moves", "--character", os.path.join(COMPILED, "characters", "vroid_male"),
                "--profile", os.path.join(SAMPLES, "styles", "light_quick.style.yaml"),
                "--plugin", str(tmp_path / "palm.py"), "--moves", str(tmp_path / "raise.move.yaml"), "--out", str(out)]) == 0
    clip = json.load(open(out / "raise_palm__light_quick.lumina_motion.json"))
    from lumina_compiler.motion_gen.body_plan import humanoid_plan
    from lumina_compiler.motion_gen.review import positions
    from lumina_compiler.motion_gen.skeleton import humanoid_from_bundle
    sk = humanoid_from_bundle(os.path.join(COMPILED, "characters", "vroid_male"))
    plan = humanoid_plan(sk)
    P = positions(sk, plan, clip)
    hand = sk.index["rightHand"]
    assert P[-1, hand, 1] - P[0, hand, 1] > 0.3                   # the plugin's striker raised the hand


def test_an_unregistered_striker_is_named_in_the_error(tmp_path, capsys):
    (tmp_path / "x.move.yaml").write_text(yaml.safe_dump({"id": "x", "striker": "tentacle",
                                                           "phases": [{"name": "a", "duration": 0.1}]}))
    rc = cli(["generate-moves", "--character", os.path.join(COMPILED, "characters", "vroid_male"),
              "--profile", os.path.join(SAMPLES, "styles", "light_quick.style.yaml"),
              "--moves", str(tmp_path / "x.move.yaml"), "--out", str(tmp_path / "out")])
    assert rc == 2 and "no striker registered for 'tentacle'" in capsys.readouterr().err


_RUNTIME = """extends SceneTree
func _initialize() -> void:
	_main.call_deferred()
func _main() -> void:
	var out := {}
	# a host registers a part behaviour the engine has never heard of
	var gs := GDScript.new()
	gs.source_code = "extends LuminaWeaponPart\\nvar calls := 0\\nfunc apply() -> void:\\n\\tcalls += 1\\n"
	gs.reload()
	LuminaWeaponParts.register("probe", gs)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.spawn_actor(&"left_1", "res://samples/compiled/characters/vroid_male")
	stage.spawn_actor(&"right_0", "res://samples/compiled/characters/vroid_male")
	for s in ["left_0", "left_2", "left_3", "right_1", "right_2", "right_3"]:
		stage.spawn_actor(StringName(s), "res://samples/compiled/characters/vroid_male")
	var a: LuminaActor = stage.actors["left_1"]
	# the whip skill: the chain bends away from the rigid blade line while the lash plays
	stage.play_choreography("res://samples/choreography/move_whip_4v4.yaml",
		{"styles": {"left_1": "heavy_deliberate"}, "weapons_root": "res://samples/compiled/weapons"})
	var bend := 0.0
	for t in 80:
		stage.step_tick(1)
		var rigid: Vector3 = a.weapon.global_transform * Vector3(0, 1.498, 0)
		bend = maxf(bend, a.get_socket_world("blade_tip").origin.distance_to(rigid))
	out["whip_parts"] = a.weapon_parts.map(func(p): return p.get_script().get_global_name())
	out["whip_tip_bend"] = bend
	# a weapon declaring the registered role and an unregistered one
	var wb := LuminaBundleLoader.load_weapon("res://samples/compiled/weapons/anime_sword_1h")
	(wb["bundle"] as Dictionary)["parts"] = [{"role": "probe", "name": "p"}, {"role": "nobody_registered", "name": "n"}]
	var b: LuminaActor = stage.actors["right_1"]
	b.equip_weapon(wb)
	b.update_rig(0, false, Vector3(NAN, NAN, NAN))
	b.update_rig(1, false, Vector3(NAN, NAN, NAN))
	out["custom_parts"] = b.weapon_parts.size()
	out["custom_calls"] = b.weapon_parts[0].calls if b.weapon_parts.size() > 0 else -1
	# the bow on the part system: draw pulls the nock back and the drawing hand holds it
	var c: LuminaActor = stage.actors["right_2"]
	c.equip_weapon(LuminaBundleLoader.load_weapon("res://samples/compiled/weapons/lumina_recurve_bow"))
	c.set_weapon_state({"draw": 1.0, "aim": 1.0})    # the bow arm raised forward, as an archer holds it
	c.update_rig(0, false, Vector3(NAN, NAN, NAN))
	var sp: LuminaWeaponPart = c.weapon_parts[0]
	var rest: Vector3 = c.weapon.global_transform * Vector3(0.05, 0.0, 0.0)
	out["bow_part"] = sp.get_script().get_global_name()
	out["bow_pull"] = (sp.get("points")[1] as Vector3).distance_to(rest)
	out["bow_hand_error"] = c.grip.last_offhand_error
	print("EXT_JSON:" + JSON.stringify(out))
	quit(0)
"""


@pytest.mark.skipif(not os.path.isfile(REDOT), reason="Redot binary not available")
def test_the_runtime_runs_weapon_parts_by_role(tmp_path):
    script = os.path.join(ROOT, "project", "_extensibility_tmp.gd")
    open(script, "w", newline="\n").write(_RUNTIME)
    try:
        proc = subprocess.run([REDOT, "--headless", "--path", "project", "--script", "res://_extensibility_tmp.gd"],
                              cwd=ROOT, env=dict(os.environ, HOME=str(tmp_path)), capture_output=True, text=True, timeout=300)
    finally:
        os.remove(script)
    line = next((l for l in proc.stdout.splitlines() if l.startswith("EXT_JSON:")), None)
    assert line is not None, proc.stdout[-3000:] + proc.stderr[-3000:]
    r = json.loads(line[len("EXT_JSON:"):])
    assert r["whip_parts"] == ["LuminaWeaponChainPart"]
    assert r["whip_tip_bend"] > 0.15                    # the blade's tip leaves the rigid line as it lashes
    assert r["custom_parts"] == 1 and r["custom_calls"] == 2     # registered role made and run; unknown skipped
    assert "no behaviour registered for weapon part role 'nobody_registered'" in proc.stderr + proc.stdout
    assert r["bow_part"] == "LuminaWeaponStringPart"
    assert r["bow_pull"] == pytest.approx(0.55 * 1.0, abs=0.08) and r["bow_hand_error"] < 0.03
