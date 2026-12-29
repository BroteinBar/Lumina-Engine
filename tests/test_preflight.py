# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/preflight.py using synthetic fixtures and sample smoke check."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "compiler"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder  # noqa: E402
from preflight import PreflightUsageError, main, run_preflight  # noqa: E402
from rig_links import REQUIRED_HUMANOID_BONES  # noqa: E402

SAMPLE_CHAR = REPO_ROOT / "project" / "samples" / "compiled" / "characters" / "seed_san"
SAMPLE_MOTIONS = REPO_ROOT / "project" / "samples" / "compiled" / "motions"
SAMPLE_CHOREO = REPO_ROOT / "project" / "samples" / "choreography" / "combo_3hit_1h.yaml"


def _make_full_synthetic_bundle(base: Path, name: str, *, break_rig: bool = False, break_tex: bool = False) -> Path:
    bdir = base / name
    bdir.mkdir(parents=True, exist_ok=True)

    node_names = [b.lower() for b in REQUIRED_HUMANOID_BONES]
    builder = GlbBuilder()
    pos = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    idx = np.array([0, 1, 2], dtype=np.uint16)
    ibm = np.repeat(np.eye(4, dtype=np.float32)[None, :, :], len(node_names), axis=0)
    p_acc = builder.add_accessor(pos, target=ARRAY_BUFFER)
    i_acc = builder.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)
    ibm_acc = builder.add_accessor(ibm)

    nodes = [{"name": n} for n in node_names]
    nodes.append({"name": "mesh_node", "mesh": 0, "skin": 0})
    doc = {
        "asset": {"version": "2.0"},
        "materials": [{"name": "body_mat"}],
        "meshes": [
            {
                "name": "body",
                "primitives": [{"attributes": {"POSITION": p_acc}, "indices": i_acc, "mode": 4, "material": 0}],
            }
        ],
        "skins": [{"joints": list(range(len(node_names))), "inverseBindMatrices": ibm_acc}],
        "nodes": nodes,
        "scenes": [{"nodes": [len(nodes) - 1]}],
        "scene": 0,
    }
    (bdir / "model.glb").write_bytes(builder.finish(doc))

    tex_dir = bdir / "textures"
    tex_dir.mkdir(exist_ok=True)
    if not break_tex:
        Image.new("RGBA", (16, 16), (120, 180, 220, 255)).save(tex_dir / "body.png")

    humanoid = {b: b.lower() for b in REQUIRED_HUMANOID_BONES}
    if break_rig:
        humanoid["Head"] = "missing_head_node"

    rig = {
        "schema_version": 1,
        "character_id": name,
        "model_file": "model.glb",
        "humanoid_bones": humanoid,
        "materials": [{"name": "body_mat", "albedo_texture": "textures/body.png"}],
        "spring_chains": [],
        "node_constraints": [],
    }
    (bdir / "lumina_rig.json").write_text(json.dumps(rig, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return bdir


def _make_motion_and_choreo(base: Path, *, missing_clip: bool = False, bad_motion: bool = False) -> tuple[Path, Path]:
    motions = base / "motions"
    motions.mkdir(exist_ok=True)
    mot = {
        "schema_version": 1,
        "id": "slash_a",
        "fps": 0.0 if bad_motion else 60.0,
        "frame_count": 2,
        "bones": {"hips": [[0.0, 0.0, 0.0, 1.0], [0.0, 0.0, 0.0, 1.0]]},
        "root": [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
    }
    (motions / "slash_a.lumina_motion.json").write_text(json.dumps(mot, indent=2), encoding="utf-8")

    choreo = base / "test_choreo.yaml"
    clips = [{"t": 0, "actor": "caster", "clip": "slash_a", "duration": 10}]
    if missing_clip:
        clips.append({"t": 12, "actor": "target", "clip": "no_such_clip", "duration": 10})
    doc = {
        "version": 1,
        "id": "test_choreo",
        "duration_ticks": 30,
        "default_pose_fps": 15,
        "caster": "left_0",
        "target": "right_0",
        "tracks": {"clips": clips},
    }
    choreo.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return motions, choreo


def test_preflight_passes_clean_synthetic_bundle_and_choreo(tmp_path: Path) -> None:
    bdir = _make_full_synthetic_bundle(tmp_path, "hero")
    motions, choreo = _make_motion_and_choreo(tmp_path)

    out = tmp_path / "preflight.json"
    rc = main([str(bdir), "--motions-root", str(motions), "--choreography", str(choreo), "--out", str(out)])
    assert rc == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["ok"] is True
    assert rep["checks_passed"] == 5
    assert rep["checks_failed"] == 0
    assert rep["failures"] == []


def test_preflight_collects_all_failures_in_one_pass(tmp_path: Path) -> None:
    bdir = _make_full_synthetic_bundle(tmp_path, "broken", break_rig=True, break_tex=True)
    motions, choreo = _make_motion_and_choreo(tmp_path, missing_clip=True, bad_motion=True)

    out = tmp_path / "preflight_fail.json"
    rc = main([str(bdir), "--motions-root", str(motions), "--choreography", str(choreo), "--out", str(out)])
    assert rc == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["ok"] is False
    # All 4 failing checks (rig_links, texture_links, motion_inventory, clip_dependencies) reported in one pass
    assert rep["checks"]["bundle_inventory"]["ok"] is True
    assert rep["checks"]["rig_links"]["ok"] is False
    assert rep["checks"]["texture_links"]["ok"] is False
    assert rep["checks"]["motion_inventory"]["ok"] is False
    assert rep["checks"]["clip_dependencies"]["ok"] is False
    assert any("missing_head_node" in f for f in rep["failures"])
    assert any("textures/body.png" in f for f in rep["failures"])
    assert any("invalid fps" in f for f in rep["failures"])
    assert any("no_such_clip" in f for f in rep["failures"])


def test_preflight_usage_error_exit_2(tmp_path: Path) -> None:
    bdir = _make_full_synthetic_bundle(tmp_path, "hero")
    with pytest.raises(PreflightUsageError, match="--motions-root is required"):
        run_preflight(bdir, choreographies=[tmp_path / "x.yaml"])

    rc = main([str(tmp_path / "missing_bundle")])
    assert rc == 2


@pytest.mark.skipif(
    not (SAMPLE_CHAR.is_dir() and SAMPLE_MOTIONS.is_dir() and SAMPLE_CHOREO.is_file()),
    reason="sample character/motions/choreography not present",
)
def test_preflight_real_sample_smoke() -> None:
    rep = run_preflight(SAMPLE_CHAR, motions_root=SAMPLE_MOTIONS, choreographies=[SAMPLE_CHOREO])
    assert rep["ok"] is True, f"Sample preflight failures: {rep['failures']}"
    assert rep["checks_passed"] == 5
