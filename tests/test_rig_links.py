# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/rig_links.py using synthetic bundles and sample smoke check."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "compiler"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder  # noqa: E402
from rig_links import REQUIRED_HUMANOID_BONES, audit_rig_links, main  # noqa: E402

SAMPLE_CHARS_DIR = REPO_ROOT / "project" / "samples" / "compiled" / "characters"


def _make_rigged_bundle(
    base: Path,
    name: str,
    *,
    extra_nodes: list[str] = (),
    corrupt_skin_joint: bool = False,
    rig_overrides: dict | None = None,
) -> Path:
    bdir = base / name
    bdir.mkdir(parents=True, exist_ok=True)

    node_names = [b.lower() for b in REQUIRED_HUMANOID_BONES] + list(extra_nodes)
    builder = GlbBuilder()
    pos = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    idx = np.array([0, 1, 2], dtype=np.uint16)
    ibm = np.repeat(np.eye(4, dtype=np.float32)[None, :, :], len(node_names), axis=0)
    p_acc = builder.add_accessor(pos, target=ARRAY_BUFFER)
    i_acc = builder.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)
    ibm_acc = builder.add_accessor(ibm)

    nodes = [{"name": n} for n in node_names]
    nodes.append({"name": "mesh_node", "mesh": 0, "skin": 0})
    joints = list(range(len(node_names)))
    if corrupt_skin_joint:
        joints[0] = 9999

    doc = {
        "asset": {"version": "2.0"},
        "meshes": [{"name": "body", "primitives": [{"attributes": {"POSITION": p_acc}, "indices": i_acc, "mode": 4}]}],
        "skins": [{"joints": joints, "inverseBindMatrices": ibm_acc}],
        "nodes": nodes,
        "scenes": [{"nodes": [len(nodes) - 1]}],
        "scene": 0,
    }
    (bdir / "model.glb").write_bytes(builder.finish(doc))

    rig = {
        "schema_version": 1,
        "character_id": name,
        "model_file": "model.glb",
        "humanoid_bones": {b: b.lower() for b in REQUIRED_HUMANOID_BONES},
        "spring_chains": [],
        "node_constraints": [],
    }
    if rig_overrides:
        rig.update(rig_overrides)
    (bdir / "lumina_rig.json").write_text(json.dumps(rig, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return bdir


def test_valid_rig_distinguishes_optional_missing_bones(tmp_path: Path) -> None:
    bdir = _make_rigged_bundle(
        tmp_path,
        "clean_char",
        extra_nodes=["hair_1", "hair_2"],
        rig_overrides={
            "spring_chains": [
                {"name": "hair", "joints": ["hair_1", "hair_2"], "colliders": [{"bone": "head"}]}
            ]
        },
    )
    rep = audit_rig_links([bdir])
    assert rep["ok"] is True
    b = rep["bundles"][0]
    assert b["errors"] == []
    # Optional bones like Chest, Neck, LeftToes are absent but reported cleanly, not as errors
    assert "Chest" in b["optional_bones_missing"]
    assert "LeftToes" in b["optional_bones_missing"]
    assert b["spring_joint_count"] == 2
    assert b["spring_collider_count"] == 1


def test_detects_corrupted_humanoid_spring_and_glb_skin_indices(tmp_path: Path) -> None:
    b_bad_refs = _make_rigged_bundle(
        tmp_path,
        "bad_refs",
        rig_overrides={
            "humanoid_bones": {
                **{b: b.lower() for b in REQUIRED_HUMANOID_BONES},
                "Chest": "nonexistent_chest",  # optional bone mapped to broken node -> ERROR
            },
            "spring_chains": [
                {"name": "cape", "joints": ["missing_cape_1"], "colliders": [{"bone": "missing_col"}]}
            ],
            "node_constraints": [{"bone": "hips", "source": "missing_src"}],
        },
    )
    b_bad_skin = _make_rigged_bundle(tmp_path, "bad_skin", corrupt_skin_joint=True)

    out = tmp_path / "rig_report.json"
    rc = main([str(b_bad_refs), str(b_bad_skin), "--out", str(out)])
    assert rc == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["failed_count"] == 2

    errs_refs = rep["bundles"][0]["errors"]
    assert any("Chest" in e and "nonexistent_chest" in e for e in errs_refs)
    assert any("missing_cape_1" in e for e in errs_refs)
    assert any("missing_col" in e for e in errs_refs)
    assert any("missing_src" in e for e in errs_refs)

    errs_skin = rep["bundles"][1]["errors"]
    assert any("out of range" in e for e in errs_skin)


def test_generic_creature_rig_validates_body_plan_and_catches_missing_node(tmp_path: Path) -> None:
    from lumina_compiler.creature_compiler import compile_creature
    from tests.test_creature_forms import _build_floating_glb

    glb = tmp_path / "wisp.glb"
    out = tmp_path / "bundle"
    _build_floating_glb(glb)
    compile_creature(str(glb), str(out), creature_id="wisp_ok", hip_height=0.8)

    res = audit_rig_links([out])
    assert res["ok"] is True
    assert res["bundles"][0]["errors"] == []

    # Corrupt body_plan.head to point at a non-existent GLB node
    rig_path = out / "lumina_rig.json"
    rig = json.loads(rig_path.read_text(encoding="utf-8"))
    rig["body_plan"]["head"] = "ghost_bone"
    rig_path.write_text(json.dumps(rig), encoding="utf-8")

    bad = audit_rig_links([out])
    assert bad["ok"] is False
    assert any("ghost_bone" in e for e in bad["bundles"][0]["errors"])


def test_cli_exit_2_on_missing_bundle(tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "qa" / "rig_links.py"), str(tmp_path / "nope")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "error:" in proc.stderr


@pytest.mark.skipif(not SAMPLE_CHARS_DIR.is_dir(), reason="compiled sample characters not present")
def test_real_sample_characters_rig_links() -> None:
    bundles = sorted(p for p in SAMPLE_CHARS_DIR.iterdir() if p.is_dir())
    assert bundles
    rep = audit_rig_links(bundles, rel_root=SAMPLE_CHARS_DIR)
    assert rep["ok"] is True, f"Sample rig link errors: {[b for b in rep['bundles'] if not b['ok']]}"
