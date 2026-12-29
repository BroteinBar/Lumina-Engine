# SPDX-License-Identifier: MPL-2.0
"""FX system: `*.fx.yaml` presets, their expansion into track entries (Python and GDScript must agree),
the built-in library, the decal / flipbook vfx types and the procedural flipbook sheets."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

import numpy as np
import pytest
import yaml
from PIL import Image

from lumina_compiler import fx
from lumina_compiler.schemas import expected_events, load_choreography, validate_choreography
from scripts.engine import REDOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PRESETS = os.path.join(ROOT, "project", "addons", "lumina", "fx", "presets")
TEXTURES = os.path.join(ROOT, "project", "addons", "lumina", "fx", "textures")
CHOREO = os.path.join(ROOT, "project", "samples", "choreography")

TOY = {
    "version": 1, "id": "toy",
    "params": {"color": {"type": "color", "default": [1.0, 0.0, 0.0, 1.0]},
               "scale": {"type": "number", "default": 1.0},
               "reaction": {"type": "string", "default": "hit_light"}},
    "layers": [
        {"at": 0, "type": "slash_arc", "actor": "@caster", "color": "$color", "width": "$scale*0.5"},
        {"at": 2, "type": "hit_impact", "at_anchor": "@target.chest", "strength": "2*$scale"},
        {"at": 2, "type": "sfx", "cue": "boom", "actor": "@target"},
        {"at": 1, "type": "projectile", "actor": "@caster", "id": "@id_p", "target_slots": "@targets",
         "hit_reaction": "$reaction"},
        {"at": 3, "type": "vfx_burst", "name": "@id_dust", "at_anchor": "@target.root", "style": "dust"},
    ],
}


def _choreo(vfx, duration=60, events=None):
    return {"version": 1, "id": "c", "duration_ticks": duration, "caster": "left_0", "target": "right_0",
            "tracks": {"vfx": vfx, "events": events or []}}


# ----------------------------------------------------------------------------------- presets

def test_builtin_library_loads_and_validates():
    lib = fx.load_library([PRESETS])
    assert {"heavy_slash", "quick_slash", "pierce_thrust", "arcane_volley", "aoe_pillar_burst",
            "barrier_guard", "buff_aura", "ground_slam"} <= set(lib)
    for pid, p in lib.items():
        assert fx.validate_preset(p, pid) == [], pid
        # every declared parameter is used by some layer (an unused one would be a dead override)
        used = {r for layer in p["layers"] for r in fx._refs({k: v for k, v in layer.items() if k not in ("type", "at")})}
        assert set(p.get("params", {})) <= used, (pid, set(p.get("params", {})) - used)


@pytest.mark.parametrize("mutate, message", [
    (lambda p: p.update(version=2), "version"),
    (lambda p: p.update(id="Bad Id"), "lower_snake_case"),
    (lambda p: p["layers"].append({"at": 0, "type": "Laser-Beam"}), "unknown layer type"),      # any well-formed label is open
    (lambda p: p["layers"].append({"at": -1, "type": "flash"}), "at must be"),
    (lambda p: p["layers"].append({"t": 3, "type": "flash"}), "use `at`"),
    (lambda p: p["layers"].append({"at": 0, "type": "flash", "color": "$missing"}), "undeclared param"),
    (lambda p: p["params"].update(bad={"type": "number", "default": "x"}), "does not match"),
    (lambda p: p["layers"].append({"at": 0, "type": "sfx"}), "needs a cue"),
])
def test_preset_validation_errors(mutate, message):
    p = copy.deepcopy(TOY)
    mutate(p)
    assert any(message in e for e in fx.validate_preset(p, "toy"))


# ----------------------------------------------------------------------------------- expansion

def test_expansion_substitutes_params_tokens_and_routes_tracks():
    e = {"t": 10, "type": "fx", "fx": "toy", "caster": "left_2", "target": "right_1",
         "targets": ["right_1", "right_3"], "overrides": {"scale": 2.0}}
    out = fx.expand_invocation(e, TOY)
    tracks = [t for t, _ in out]
    assert tracks == ["vfx", "vfx", "events", "projectiles", "vfx"]          # layer order kept
    arc, imp, sfx, proj, dust = [x for _, x in out]
    assert arc == {"t": 10, "type": "slash_arc", "actor": "left_2", "color": [1.0, 0.0, 0.0, 1.0], "width": 1.0, "fx": "toy"}
    assert imp["t"] == 12 and imp["at"] == "right_1.chest" and imp["strength"] == 4.0 and "at_anchor" not in imp
    assert sfx == {"t": 12, "type": "sfx_cue", "cue": "boom", "actor": "right_1", "fx": "toy"}
    assert proj["t"] == 11 and proj["target_slots"] == ["right_1", "right_3"] and proj["id"] == "toy_10_p"
    assert "type" not in proj and proj["hit_reaction"] == "hit_light"
    assert dust["name"] == "toy_10_dust"


def test_expansion_keeps_other_entries_and_appends_to_other_tracks():
    data = _choreo([{"t": 5, "type": "flash", "color": [1, 1, 1, 1], "alpha": 0.5, "duration": 2},
                    {"t": 8, "type": "fx", "fx": "toy", "id": "custom"}],
                   events=[{"t": 1, "type": "sfx_cue", "cue": "first", "actor": "caster"}])
    out, errs = fx.expand_choreography(data, {"toy": TOY})
    assert errs == []
    assert [e["type"] for e in out["tracks"]["vfx"]] == ["flash", "slash_arc", "hit_impact", "vfx_burst"]
    assert [e["cue"] for e in out["tracks"]["events"]] == ["first", "boom"]
    assert out["tracks"]["projectiles"][0]["id"] == "custom_p"
    assert data["tracks"]["vfx"][1]["type"] == "fx"                           # input untouched


@pytest.mark.parametrize("inv, message", [
    ({"t": 5, "type": "fx", "fx": "nope"}, "unknown fx preset"),
    ({"t": 5, "type": "fx", "fx": "toy", "overrides": {"size": 2}}, "has no param"),
    ({"t": 5, "type": "fx", "fx": "toy", "overrides": {"scale": "big"}}, "must be a number"),
    ({"t": 58, "type": "fx", "fx": "toy"}, "runs past duration_ticks"),
    ({"t": 5, "type": "fx", "fx": "toy", "targets": "right_1"}, "targets must be a list"),
])
def test_invocation_errors(inv, message):
    _out, errs = fx.expand_choreography(_choreo([inv]), {"toy": TOY})
    assert any(message in e for e in errs), errs


def test_schema_validates_fx_invocations_through_the_library():
    good = _choreo([{"t": 4, "type": "fx", "fx": "quick_slash"}], duration=40)
    assert validate_choreography(good, "good") == []
    bad = _choreo([{"t": 4, "type": "fx", "fx": "quick_slash", "overrides": {"colour": [1, 1, 1]}}], duration=40)
    assert any("has no param 'colour'" in e for e in validate_choreography(bad, "bad"))


def test_new_vfx_types_are_checked():
    errs = validate_choreography(_choreo([{"t": 1, "type": "decal", "style": "glitter"},
                                          {"t": 1, "type": "flipbook", "orient": "sideways"}]), "x")
    assert any("unknown decal style" in e for e in errs)
    assert any("needs a sheet" in e for e in errs) and any("unknown flipbook orient" in e for e in errs)


def test_fx_paths_add_a_host_library(tmp_path):
    lib_dir = tmp_path / "my_fx"
    lib_dir.mkdir()
    (lib_dir / "toy.fx.yaml").write_text(yaml.safe_dump(TOY))
    data = _choreo([{"t": 4, "type": "fx", "fx": "toy"}])
    data["fx_paths"] = ["my_fx"]
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(data))
    # the host preset is found (the toy's layers are deliberately minimal, so full schema checks on
    # its expanded entries may complain — only the lookup is under test here)
    assert not any("unknown fx preset" in e for e in validate_choreography(data, "c", str(path)))
    assert "toy" in fx.library_for(str(path), data)
    assert any("unknown fx preset" in e for e in validate_choreography(data, "c", None))


def test_showcase_expands_and_lists_preset_events():
    d = load_choreography(os.path.join(CHOREO, "fx_showcase_1v1.yaml"))
    types = [e["type"] for e in d["tracks"]["vfx"]]
    assert "fx" not in types and {"decal", "flipbook", "slash_arc", "hit_impact"} <= set(types)
    ev = expected_events(d)
    keys = {(x["tick"], x["key"]) for x in ev}
    # heavy_slash at t=66 lands its impact cue on the authored finisher hit (t=70)
    assert (70, "impact_heavy") in keys and (70, "hit_3") in keys
    assert (72, "heavy_slash_66_dust") in keys


# ----------------------------------------------------------------------------------- sheets

def test_flipbook_sheets_match_their_generator():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import make_fx_sheets as gen
    for name, (fn, loops) in gen.SHEETS.items():
        meta = json.load(open(os.path.join(TEXTURES, name + ".sheet.json")))
        assert meta["cols"] * meta["rows"] == meta["frames"] == 16 and meta["loops"] == loops
        img = np.asarray(Image.open(os.path.join(TEXTURES, name + ".png")))
        assert img.shape == (1024, 1024, 4)
        # frame 0 regenerates exactly (the generator is deterministic) and is not empty
        rng = np.random.default_rng(20261216 + sum(map(ord, name)))
        f0 = np.clip(gen._down(fn(0, rng)) * 255 + 0.5, 0, 255).astype(np.uint8)
        assert np.array_equal(f0, img[:256, :256]), name
        assert (f0[..., 3] > 0).mean() > 0.01, name


# ----------------------------------------------------------------------------------- parity

_DUMP = """extends SceneTree
func _initialize() -> void:
	var spec := LuminaChoreographySpec.load_file("res://samples/choreography/fx_showcase_1v1.yaml")
	var out := {"errors": Array(spec.errors), "tracks": {}}
	for t in ["vfx", "events", "projectiles", "aoe_sigils"]:
		out["tracks"][t] = spec.track(t)
	print("FX_DUMP_JSON:" + JSON.stringify(out))
	quit(0)
"""


def _norm(v):
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 6)
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return {k: _norm(x) for k, x in sorted(v.items())}


def test_runtime_expansion_matches_the_compiler():
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available")
    script = os.path.join(ROOT, "project", "_fx_dump_tmp.gd")
    with open(script, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_DUMP)
    home = os.path.join(ROOT, ".work", "fx", "home")
    os.makedirs(home, exist_ok=True)
    try:
        proc = subprocess.run([REDOT, "--headless", "--path", "project", "--script", "res://_fx_dump_tmp.gd"],
                              cwd=ROOT, env=dict(os.environ, HOME=home), capture_output=True, text=True, timeout=240)
    finally:
        os.remove(script)
    line = next((l for l in proc.stdout.splitlines() if l.startswith("FX_DUMP_JSON:")), None)
    assert line is not None, proc.stdout + proc.stderr
    gd = json.loads(line[len("FX_DUMP_JSON:"):])
    assert gd["errors"] == []
    py = load_choreography(os.path.join(CHOREO, "fx_showcase_1v1.yaml"))
    for track in ("vfx", "events", "projectiles", "aoe_sigils"):
        # the runtime stable-sorts each track by tick; do the same to the compiler's in-place output
        want = sorted(py["tracks"].get(track) or [], key=lambda e: e["t"])
        assert _norm(gd["tracks"][track]) == _norm(want), track
