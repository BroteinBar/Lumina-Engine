# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/bundle_inventory.py using synthetic temporary fixtures."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "compiler"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from bundle_inventory import BundleInventoryError, build_inventory, main  # noqa: E402
from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder  # noqa: E402


def _write_synthetic_glb(path: Path, meshes_spec: list[tuple[str, int]]) -> None:
    """Create a valid minimal GLB with the given list of (mesh_name, num_primitives)."""
    builder = GlbBuilder()
    meshes_doc = []
    for name, n_prims in meshes_spec:
        prims = []
        for _ in range(n_prims):
            pos = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
            idx = np.array([0, 1, 2], dtype=np.uint16)
            p_acc = builder.add_accessor(pos, target=ARRAY_BUFFER)
            i_acc = builder.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)
            prims.append({"attributes": {"POSITION": p_acc}, "indices": i_acc, "mode": 4})
        meshes_doc.append({"name": name, "primitives": prims})

    doc = {
        "asset": {"version": "2.0"},
        "meshes": meshes_doc,
        "nodes": [{"mesh": i} for i in range(len(meshes_doc))],
        "scenes": [{"nodes": list(range(len(meshes_doc)))}],
        "scene": 0,
    }
    path.write_bytes(builder.finish(doc))


def _make_bundle(
    base: Path,
    name: str,
    meshes_spec: list[tuple[str, int]] = [("body", 2), ("hair", 1)],
    tex_sizes: dict[str, tuple[int, int]] = {"textures/albedo.png": (32, 16)},
) -> Path:
    bdir = base / name
    bdir.mkdir(parents=True, exist_ok=True)
    rig = {
        "schema_version": 1,
        "character_id": name,
        "model_file": "model.glb",
    }
    (bdir / "lumina_rig.json").write_text(json.dumps(rig, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _write_synthetic_glb(bdir / "model.glb", meshes_spec)
    for rel, (w, h) in tex_sizes.items():
        tpath = bdir / rel
        tpath.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (w, h), (120, 140, 160, 255)).save(tpath)
    return bdir


def test_deterministic_inventory_multiple_bundles(tmp_path: Path) -> None:
    b_alpha = _make_bundle(tmp_path, "char_a", [("body", 2)], {"textures/a.png": (16, 8)})
    b_beta = _make_bundle(tmp_path, "char_b", [("body", 1), ("cape", 1)], {"textures/b.png": (8, 8)})

    inv_ab = build_inventory([b_alpha, b_beta])
    inv_ba = build_inventory([b_beta, b_alpha])
    assert json.dumps(inv_ab, sort_keys=True) == json.dumps(inv_ba, sort_keys=True)

    assert inv_ab["schema_version"] == 1
    assert inv_ab["bundle_count"] == 2
    assert [b["id"] for b in inv_ab["bundles"]] == ["char_a", "char_b"]

    a = inv_ab["bundles"][0]
    assert a["mesh_count"] == 1
    assert a["primitive_count"] == 2
    assert a["vertex_count"] == 6
    assert a["triangle_count"] == 2
    assert a["texture_count"] == 1
    assert a["total_texture_pixels"] == 128
    assert a["textures"]["textures/a.png"]["width"] == 16
    assert a["textures"]["textures/a.png"]["height"] == 8
    assert "lumina_rig.json" in a["files"]
    assert "model.glb" in a["files"]
    assert a["total_bytes"] == sum(a["files"].values())


def test_rejects_missing_rig_or_model(tmp_path: Path) -> None:
    no_rig = tmp_path / "no_rig"
    no_rig.mkdir()
    with pytest.raises(BundleInventoryError, match="missing required rig file"):
        build_inventory([no_rig])

    no_model = _make_bundle(tmp_path, "no_model")
    (no_model / "model.glb").unlink()
    with pytest.raises(BundleInventoryError, match="missing model file"):
        build_inventory([no_model])


def test_rejects_malformed_rig_glb_texture_and_escape(tmp_path: Path) -> None:
    bad_json = _make_bundle(tmp_path, "bad_json")
    (bad_json / "lumina_rig.json").write_text("{not valid json", encoding="utf-8")
    with pytest.raises(BundleInventoryError, match="malformed lumina_rig.json"):
        build_inventory([bad_json])

    bad_glb = _make_bundle(tmp_path, "bad_glb")
    (bad_glb / "model.glb").write_bytes(b"NOT_A_GLB_FILE_1234567890")
    with pytest.raises(BundleInventoryError, match="malformed model"):
        build_inventory([bad_glb])

    bad_tex = _make_bundle(tmp_path, "bad_tex")
    (bad_tex / "textures" / "albedo.png").write_bytes(b"corrupt png bytes")
    with pytest.raises(BundleInventoryError, match="malformed image"):
        build_inventory([bad_tex])

    escape = _make_bundle(tmp_path, "escape_bundle")
    (escape / "lumina_rig.json").write_text(
        json.dumps({"schema_version": 1, "character_id": "esc", "model_file": "../outside.glb"}),
        encoding="utf-8",
    )
    with pytest.raises(BundleInventoryError, match="escapes bundle directory"):
        build_inventory([escape])


def test_cli_out_file_and_error_exit_code(tmp_path: Path) -> None:
    b1 = _make_bundle(tmp_path, "hero_test")
    out_path = tmp_path / "inv.json"
    rc = main([str(b1), "--out", str(out_path)])
    assert rc == 0
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert data["bundle_count"] == 1
    assert data["bundles"][0]["id"] == "hero_test"

    # Subprocess CLI check on missing folder -> exit code 2 and stderr diagnostic
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "qa" / "bundle_inventory.py"), str(tmp_path / "missing")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "does not exist" in proc.stderr
