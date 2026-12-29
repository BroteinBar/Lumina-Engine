# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/creature_preflight.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
from scripts.qa.creature_preflight import CreaturePreflightError, inspect_creature

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "qa" / "creature_preflight.py"
FOX = REPO_ROOT / "project" / "samples" / "raw" / "creatures" / "Fox.glb"
WOLF = REPO_ROOT / "project" / "samples" / "raw" / "creatures" / "mana_wolf.glb"


def _write_minimal_glb(path: Path, *, skinned: bool = True) -> None:
    b = GlbBuilder()
    verts = np.array([[0, 0.8, 0], [0.2, 0.8, 0], [0, 1.2, 0]], dtype=np.float32)
    idx = np.array([0, 1, 2], dtype=np.uint16)
    pos_acc = b.add_accessor(verts, target=ARRAY_BUFFER, with_bounds=True)
    idx_acc = b.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)
    attrs = {"POSITION": pos_acc}
    nodes = [{"name": "mesh", "mesh": 0}]
    skins = []
    if skinned:
        j_acc = b.add_accessor(np.array([[0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0]], dtype=np.uint8), target=ARRAY_BUFFER)
        w_acc = b.add_accessor(np.array([[1, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]], dtype=np.float32), target=ARRAY_BUFFER)
        ibm_acc = b.add_accessor(np.tile(np.eye(4, dtype=np.float32), (2, 1, 1)))
        attrs["JOINTS_0"] = j_acc
        attrs["WEIGHTS_0"] = w_acc
        nodes[0]["skin"] = 0
        nodes.append({"name": "root", "translation": [0.0, 0.8, 0.0], "children": [2]})
        nodes.append({"name": "core", "translation": [0.0, 0.4, 0.05]})
        skins = [{"joints": [1, 2], "inverseBindMatrices": ibm_acc}]
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1] if skinned else [0]}],
        "nodes": nodes,
        "meshes": [{"primitives": [{"attributes": attrs, "indices": idx_acc, "material": 0}]}],
        "materials": [{
            "name": "glow_core",
            "pbrMetallicRoughness": {"baseColorFactor": [1.0, 0.8, 0.3, 1.0], "metallicFactor": 0.1},
            "emissiveFactor": [1.0, 0.7, 0.2],
            "alphaMode": "BLEND",
        }],
    }
    if skins:
        doc["skins"] = skins
    path.write_bytes(b.finish(doc))


def test_creature_preflight_accepts_floating_rig_with_emissive_and_hints(tmp_path: Path):
    glb = tmp_path / "spirit.glb"
    hints = tmp_path / "hints.yaml"
    _write_minimal_glb(glb, skinned=True)
    hints.write_text("archetype: floating\nlocomotion: hover\n", encoding="utf-8")

    rep = inspect_creature(glb, hints_path=hints, hip_height=0.7)
    assert rep["ok"] is True
    assert rep["body_plan"]["archetype"] == "floating"
    assert rep["body_plan"]["locomotion"] == "hover"
    assert rep["body_plan"]["scale_class"] == "small"
    assert rep["materials"][0]["has_emissive"] is True
    assert rep["materials"][0]["alpha_mode"] == "BLEND"
    assert "floating_pulse_cast" in rep["compatible_moves"]


def test_creature_preflight_rejects_unskinned_glb_with_exit_1(tmp_path: Path):
    glb = tmp_path / "static_rock.glb"
    _write_minimal_glb(glb, skinned=False)
    proc = subprocess.run([sys.executable, str(SCRIPT), str(glb)], capture_output=True, text=True, check=False)
    assert proc.returncode == 1
    rep = json.loads(proc.stdout)
    assert rep["ok"] is False
    assert any("no glTF skins" in e for e in rep["errors"])


def test_creature_preflight_missing_file_raises_and_exits_2(tmp_path: Path):
    missing = tmp_path / "nope.glb"
    with pytest.raises(CreaturePreflightError):
        inspect_creature(missing)
    proc = subprocess.run([sys.executable, str(SCRIPT), str(missing)], capture_output=True, text=True, check=False)
    assert proc.returncode == 2


@pytest.mark.skipif(not (FOX.is_file() and WOLF.is_file()), reason="sample creatures not present")
def test_creature_preflight_smoke_on_sample_fox_and_wolf():
    fox_rep = inspect_creature(FOX, hip_height=0.55)
    assert fox_rep["ok"] is True
    assert fox_rep["body_plan"]["archetype"] == "quadruped"
    assert "creature_bite_lunge" in fox_rep["compatible_moves"]
    assert "creature_charge" in fox_rep["compatible_moves"]

    wolf_rep = inspect_creature(WOLF, hip_height=0.85)
    assert wolf_rep["ok"] is True
    assert wolf_rep["body_plan"]["archetype"] == "quadruped"
    assert wolf_rep["body_plan"]["jaw"] == "jaw"
    assert wolf_rep["body_plan"]["scale_class"] == "standard"
