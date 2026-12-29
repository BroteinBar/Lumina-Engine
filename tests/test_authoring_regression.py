# SPDX-License-Identifier: MPL-2.0
"""Portable regression suite for scripts/qa/authoring.py across all config types.

Covers positive, negative, compatibility, malformed input, CLI contract, and silent-failure cases
using tmp_path only (zero project-specific paths). Run from repo root with:

    PYTHONPATH=compiler:. .venv/bin/python -m pytest -q \
        tests/test_authoring_regression.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
from scripts.qa import authoring

ALL_KINDS = (
    "ambient",
    "route",
    "presentation",
    "character",
    "skin",
    "attachments",
    "weapon",
    "creature",
    "style",
    "move",
    "fx",
    "choreography",
)


def _write_minimal_glb(path: Path) -> Path:
    """Create a minimal valid 2-bone skinned GLB in tmp_path (no repo asset dependencies)."""
    b = GlbBuilder()
    verts = np.array([[0.0, 0.0, 0.0], [0.25, 0.0, 0.0], [0.0, 0.6, 0.0]], dtype=np.float32)
    idx = np.array([0, 1, 2], dtype=np.uint16)
    joints = np.array([[0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0]], dtype=np.uint8)
    weights = np.array([[1, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]], dtype=np.float32)
    ibm = np.zeros((2, 16), dtype=np.float32)
    ibm[0] = np.eye(4, dtype=np.float32).reshape(16)
    m1 = np.eye(4, dtype=np.float64)
    m1[1, 3] = 0.6
    ibm[1] = np.linalg.inv(m1).T.reshape(16).astype(np.float32)

    pos_acc = b.add_accessor(verts, target=ARRAY_BUFFER, with_bounds=True)
    idx_acc = b.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)
    j_acc = b.add_accessor(joints, target=ARRAY_BUFFER)
    w_acc = b.add_accessor(weights, target=ARRAY_BUFFER)
    ibm_acc = b.add_accessor(ibm)
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [
            {"name": "mesh", "mesh": 0, "skin": 0},
            {"name": "root", "translation": [0.0, 0.0, 0.0], "children": [2]},
            {"name": "core", "translation": [0.0, 0.6, 0.0]},
        ],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": ibm_acc}],
        "meshes": [{"primitives": [{
            "attributes": {"POSITION": pos_acc, "JOINTS_0": j_acc, "WEIGHTS_0": w_acc},
            "indices": idx_acc,
            "material": 0,
        }]}],
        "materials": [{
            "name": "body_mat",
            "pbrMetallicRoughness": {"baseColorFactor": [0.5, 0.5, 0.6, 1.0], "metallicFactor": 0.1},
        }],
    }
    path.write_bytes(b.finish(doc))
    return path


def _make_valid_fixtures(tmp_path: Path) -> dict[str, Path]:
    """Build valid minimal synthetic YAML configs for all authoring kinds in tmp_path."""
    (tmp_path / "hero.vrm").write_bytes(b"glTF")
    _write_minimal_glb(tmp_path / "blade.glb")
    _write_minimal_glb(tmp_path / "wisp.glb")
    (tmp_path / "cape_bundle").mkdir()

    files: dict[str, Path] = {}

    files["character"] = tmp_path / "character.yaml"
    files["character"].write_text(
        "version: 1\nid: synth_hero\nsource: hero.vrm\nproportions:\n  height_m: 1.72\n",
        encoding="utf-8",
    )

    files["skin"] = tmp_path / "skin.yaml"
    files["skin"].write_text(
        "version: 1\nid: synth_skin\nmaterial_overrides:\n  'profile:cloth':\n    outline_width: 0.35\n",
        encoding="utf-8",
    )

    files["attachments"] = tmp_path / "attachments.yaml"
    files["attachments"].write_text(
        "- slot: back\n  bundle: cape_bundle\n  offset_pos: [0.0, 0.0, -0.05]\n  reach_extension_m: 0.1\n",
        encoding="utf-8",
    )

    files["weapon"] = tmp_path / "weapon.yaml"
    files["weapon"].write_text(
        "version: 1\nid: synth_blade\nsource: blade.glb\narchetype: sword_1h\n"
        "sockets:\n  primary_grip: {pos: [0, 0, 0]}\n  blade_base: {pos: [0, 0.1, 0]}\n  blade_tip: {pos: [0, 1.0, 0]}\n",
        encoding="utf-8",
    )

    files["style"] = tmp_path / "synth_style.style.yaml"
    files["style"].write_text(
        "version: 1\nid: synth_style\nlead_side: right\nlead_s: 0.04\nstance: 0.5\n"
        "traits:\n  tempo: 0.7\n  weight: 0.4\n",
        encoding="utf-8",
    )

    files["move"] = tmp_path / "move.yaml"
    files["move"].write_text(
        "version: 1\nid: synth_move\nstriker: none\n"
        "contact: {phase: strike, at: 0.5}\n"
        "phases:\n  - name: strike\n    duration: 0.2\n    ease: in_out\n    keys: {rise: 0.2}\n",
        encoding="utf-8",
    )

    files["creature"] = tmp_path / "creature.yaml"
    files["creature"].write_text(
        "version: 1\nid: synth_wisp\nbase_rig: wisp.glb\nrest_height: 0.8\nscale_class: small\n"
        "body_plan:\n  archetype: floating\n  locomotion: hover\n  hover_height: 0.6\n"
        "materials:\n  body_mat:\n    profile: cloth\n    outline_width: 0.25\n"
        "style: synth_style.style.yaml\nmoves:\n  - move.yaml\n",
        encoding="utf-8",
    )

    files["fx"] = tmp_path / "fx.yaml"
    files["fx"].write_text(
        "version: 1\nid: synth_fx\n"
        "layers:\n  - type: hit_impact\n    at: 0\n    anchor: target.chest\n    duration: 8\n",
        encoding="utf-8",
    )

    files["choreography"] = tmp_path / "choreography.yaml"
    files["choreography"].write_text(
        "version: 1\nid: synth_choreo\nduration_ticks: 60\ncaster: left_0\ntarget: right_0\n"
        "tracks:\n  camera:\n    - {t: 0, space: neutral_25d, distance: 10, fov: 25}\n",
        encoding="utf-8",
    )
    files["presentation"] = tmp_path / "presentation.json"
    files["presentation"].write_text('{"actor":"a","beats":[{"mode":"inspect","ticks":20}]}')
    files["route"] = tmp_path / "route.json"
    files["route"].write_text('[{"pose":"walk","ticks":60,"anchor":"door"}]')
    files["ambient"] = tmp_path / "scene.json"
    files["ambient"].write_text('{"actors":{"guest":["nod"]}}')
    return files


# --------------------------------------------------------------------------- 1. Terms & CLI

def test_terms_covers_all_types_and_cli_contract(tmp_path: Path, monkeypatch, capsys) -> None:
    t = authoring.terms()
    assert set(t.keys()) == set(ALL_KINDS)
    encoded = json.dumps(t, sort_keys=True)
    assert len(encoded) > 500

    monkeypatch.setattr(sys, "argv", ["authoring.py", "terms"])
    assert authoring.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out.keys()) == set(ALL_KINDS)

    # CLI rejects extra files with `terms` and rejects missing files for check kinds
    monkeypatch.setattr(sys, "argv", ["authoring.py", "terms", str(tmp_path / "x.yaml")])
    with pytest.raises(SystemExit):
        authoring.main()
    monkeypatch.setattr(sys, "argv", ["authoring.py", "style"])
    with pytest.raises(SystemExit):
        authoring.main()


# --------------------------------------------------------------------------- 2. Positive (all 9)

@pytest.mark.parametrize("kind", ALL_KINDS)
def test_positive_all_kinds(kind: str, tmp_path: Path, monkeypatch, capsys) -> None:
    files = _make_valid_fixtures(tmp_path)
    res = authoring.check(kind, files[kind])
    assert res["ok"] is True

    monkeypatch.setattr(sys, "argv", ["authoring.py", kind, str(files[kind])])
    assert authoring.main() == 0
    cli_res = json.loads(capsys.readouterr().out)
    assert cli_res["ok"] is True


# --------------------------------------------------------------------------- 3. Compatibility

def test_compatibility_across_versions_and_extensions(tmp_path: Path) -> None:
    _make_valid_fixtures(tmp_path)

    # Weapon v2 open archetype & custom sockets accepted; v99 rejected
    w2 = tmp_path / "weapon_v2.yaml"
    w2.write_text(
        "version: 2\nid: custom_scythe\nsource: blade.glb\narchetype: pole_scythe\n"
        "sockets:\n  primary_grip: {pos: [0, 0, 0]}\n  blade_base: {pos: [0, 0.2, 0]}\n"
        "  blade_tip: {pos: [0, 1.4, 0]}\n  chain_tip: {pos: [0, 1.6, 0]}\n",
        encoding="utf-8",
    )
    assert authoring.check("weapon", w2)["ok"] is True

    # Style base inheritance works (base name resolves <base>.style.yaml); missing base fails
    child_style = tmp_path / "child_style.style.yaml"
    child_style.write_text("version: 1\nid: child\nbase: synth_style\ntraits:\n  tempo: 0.9\n", encoding="utf-8")
    assert authoring.check("style", child_style)["ok"] is True
    bad_base = tmp_path / "bad_base_style.style.yaml"
    bad_base.write_text("version: 1\nid: child\nbase: missing_parent\n", encoding="utf-8")
    with pytest.raises((OSError, ValueError)):
        authoring.check("style", bad_base)

    # Creature hip_height mode accepted (alternative to rest_height)
    c_hip = tmp_path / "creature_hip.yaml"
    c_hip.write_text("version: 1\nid: hip_wisp\nbase_rig: wisp.glb\nhip_height: 0.6\n", encoding="utf-8")
    assert authoring.check("creature", c_hip)["ok"] is True

    # FX open custom layer type accepted (extensible layer registry)
    fx_open = tmp_path / "fx_open.yaml"
    fx_open.write_text("version: 1\nid: open_fx\nlayers:\n  - type: custom_host_layer\n    at: 0\n", encoding="utf-8")
    assert authoring.check("fx", fx_open)["ok"] is True

    # Choreography modern viewpoint + after + pursue accepted
    ch_mod = tmp_path / "choreo_modern.yaml"
    ch_mod.write_text(
        "version: 1\nid: mod_choreo\nduration_ticks: 90\ncaster: left_0\ntarget: right_0\n"
        "tracks:\n  camera:\n"
        "    - {t: 0, space: viewpoint, eye: [0, 1.5, 4], aim: [0, 1.0, 0], fov: 32}\n"
        "  moves:\n"
        "    - {stage_id: s1, t: 10, actor: caster, move: slash, pursue: target, pursuit_gap_m: 1.2}\n"
        "    - {stage_id: s2, after: s1, actor: caster, move: thrust}\n",
        encoding="utf-8",
    )
    assert authoring.check("choreography", ch_mod)["ok"] is True

    # Unsupported future version 99 rejected across versioned types
    for kind, body in (
        ("character", "version: 99\nid: c\nsource: hero.vrm\n"),
        ("weapon", "version: 99\nid: w\nsource: blade.glb\narchetype: sword_1h\nsockets: {}\n"),
        ("creature", "version: 99\nid: cr\nbase_rig: wisp.glb\n"),
        ("style", "version: 99\nid: st\n"),
        ("move", "version: 99\nid: mv\nphases: [{name: a, duration: 0.2, keys: {}}]\n"),
        ("fx", "version: 99\nid: f\nlayers: [{type: hit_impact}]\n"),
        ("choreography", "version: 99\nid: ch\nduration_ticks: 30\ncaster: left_0\ntarget: right_0\ntracks: {}\n"),
    ):
        p = tmp_path / f"{kind}_v99.yaml"
        p.write_text(body, encoding="utf-8")
        with pytest.raises((ValueError, Exception)):
            authoring.check(kind, p)


# --------------------------------------------------------------------------- 4. Negative (all 9)

@pytest.mark.parametrize(
    ("kind", "yaml_text"),
    [
        ("character", "version: 1\nid: c\nsource: hero.vrm\nproportions: {height_m: 9.0}\n"),
        ("character", "version: 1\nid: c\n"),
        ("skin", "version: 1\nid: s\nmaterial_overrides:\n  'profile:nonexistent':\n    outline_width: 0.3\n"),
        ("skin", "version: 1\nid: s\nmaterial_overrides:\n  'profile:cloth':\n    unknown_override_field: 123\n"),
        ("skin", "version: 1\nid: s\nmaterial_overrides:\n  'profile:cloth':\n    base_color: [1.0, 2.0]\n"),
        ("attachments", "- slot: invalid_slot\n  bundle: cape_bundle\n"),
        ("attachments", "- slot: back\n  bundle: cape_bundle\n  reach_extension_m: -0.2\n"),
        ("weapon", "version: 1\nid: w\nsource: blade.glb\narchetype: sword_1h\nsockets:\n  primary_grip: {pos: [0,0,0]}\n"),
        ("weapon", "version: 1\nid: w\nsource: blade.glb\narchetype: sword_1h\nsockets:\n  primary_grip: {pos: [0,0]}\n  blade_base: {pos: [0,0,0]}\n  blade_tip: {pos: [0,1,0]}\n"),
        ("creature", "version: 1\nid: cr\nbase_rig: wisp.glb\nrest_height: 1.0\nhip_height: 0.6\n"),
        ("creature", "version: 1\nid: cr\nbase_rig: wisp.glb\nrest_height: -1.0\n"),
        ("creature", "version: 1\nid: cr\nbase_rig: wisp.glb\nbody_plan: {bogus_key: 1}\n"),
        ("style", "version: 1\nid: st\nlead_side: middle\n"),
        ("style", "version: 1\nid: st\nstance: 1.5\n"),
        ("style", "version: 1\nid: st\nlead_s: -0.1\n"),
        ("style", "version: 1\nid: st\ntraits: {not_a_trait: 0.5}\n"),
        ("move", "version: 1\nid: mv\nphases: []\n"),
        ("move", "version: 1\nid: mv\nphases:\n  - {name: a, duration: 0.2, ease: teleport, keys: {}}\n"),
        ("move", "version: 1\nid: mv\nphases:\n  - {name: a, duration: .nan, keys: {}}\n"),
        ("fx", "version: 1\nid: f\nlayers: []\n"),
        ("choreography", "version: 1\nid: ch\nduration_ticks: 60\ncaster: bad_slot\ntarget: right_0\ntracks: {}\n"),
        ("choreography", "version: 1\nid: ch\nduration_ticks: 60\ncaster: left_0\ntarget: right_0\ntracks:\n  moves:\n    - {t: 5, actor: caster, move: slash, pursuit_gap_m: 1.0}\n"),
        ("choreography", "version: 1\nid: ch\nduration_ticks: 60\ncaster: left_0\ntarget: right_0\ntracks:\n  camera:\n    - {t: 0, space: viewpoint, eye: [0, 1, 0], aim: [0, 1, 0]}\n"),
    ],
)
def test_negative_validation_rejects_invalid_configs(kind: str, yaml_text: str, tmp_path: Path) -> None:
    _make_valid_fixtures(tmp_path)
    p = tmp_path / f"bad_{kind}.yaml"
    p.write_text(yaml_text, encoding="utf-8")
    with pytest.raises(Exception):
        authoring.check(kind, p)


# --------------------------------------------------------------------------- 5. Malformed (all 9)

@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize(
    ("case_name", "content"),
    [
        ("missing_file", None),
        ("empty_file", ""),
        ("broken_yaml", "version: [unclosed\n"),
        ("scalar_root", "just_a_scalar_string\n"),
        ("wrong_container", "{}\n" if False else "placeholder"),
    ],
)
def test_malformed_inputs_handled_cleanly_by_check_and_cli(
    kind: str, case_name: str, content: str | None, tmp_path: Path, monkeypatch, capsys
) -> None:
    p = tmp_path / f"{kind}_{case_name}.yaml"
    if content is not None:
        if case_name == "wrong_container":
            text = "{}\n" if kind == "attachments" else "- item1\n- item2\n"
        else:
            text = content
        p.write_text(text, encoding="utf-8")

    with pytest.raises(Exception):
        authoring.check(kind, p)

    # CLI must return exit code 1 with structured JSON error, never an unhandled crash
    monkeypatch.setattr(sys, "argv", ["authoring.py", kind, str(p)])
    rc = authoring.main()
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and isinstance(out["error"], str) and out["error"]


# --------------------------------------------------------------------------- 6. Silent-Failure Defects

def test_silent_failure_style_unknown_top_level_key(tmp_path: Path) -> None:
    p = tmp_path / "typo_style.yaml"
    p.write_text("version: 1\nid: s\ntempos: 0.9\nleed_side: right\n", encoding="utf-8")
    with pytest.raises(ValueError):
        authoring.check("style", p)


def test_silent_failure_style_bool_as_number(tmp_path: Path) -> None:
    p = tmp_path / "bool_style.yaml"
    p.write_text("version: 1\nid: s\nstance: true\n", encoding="utf-8")
    with pytest.raises(ValueError):
        authoring.check("style", p)


def test_silent_failure_move_nonpositive_duration(tmp_path: Path) -> None:
    p = tmp_path / "neg_dur_move.yaml"
    p.write_text("version: 1\nid: m\nphases:\n  - {name: strike, duration: -0.5, keys: {}}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        authoring.check("move", p)


def test_silent_failure_move_missing_contact_phase(tmp_path: Path) -> None:
    p = tmp_path / "bad_contact_move.yaml"
    p.write_text(
        "version: 1\nid: m\ncontact: {phase: nonexistent_phase, at: 0.5}\n"
        "phases:\n  - {name: strike, duration: 0.2, keys: {}}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        authoring.check("move", p)


def test_silent_failure_move_unknown_channel_key(tmp_path: Path) -> None:
    p = tmp_path / "typo_channel_move.yaml"
    p.write_text("version: 1\nid: m\nphases:\n  - {name: strike, duration: 0.2, keys: {luneg: 0.5}}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        authoring.check("move", p)


def test_silent_failure_skin_materials_top_level_typo(tmp_path: Path) -> None:
    p = tmp_path / "typo_skin.yaml"
    p.write_text("version: 1\nid: sk\nmaterials:\n  body:\n    unknown_field: 123\n", encoding="utf-8")
    with pytest.raises(ValueError):
        authoring.check("skin", p)


def test_silent_failure_attachments_unknown_entry_key(tmp_path: Path) -> None:
    (tmp_path / "cape_bundle").mkdir()
    p = tmp_path / "typo_att.yaml"
    p.write_text("- slot: back\n  bundle: cape_bundle\n  offest_pos: [1, 2, 3]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        authoring.check("attachments", p)
