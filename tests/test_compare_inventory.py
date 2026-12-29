# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/compare_inventory.py using synthetic snapshots."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from compare_inventory import CompareInventoryError, compare_snapshots, main  # noqa: E402


def _write_snap(path: Path, bundles: list[dict]) -> Path:
    payload = {"schema_version": 1, "bundle_count": len(bundles), "bundles": bundles}
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _bundle(
    bid: str,
    *,
    pixels: int = 1024,
    model_bytes: int = 10000,
    primitives: int = 4,
    files: dict[str, int] | None = None,
    textures: dict[str, dict] | None = None,
) -> dict:
    return {
        "id": bid,
        "total_texture_pixels": pixels,
        "model_bytes": model_bytes,
        "primitive_count": primitives,
        "mesh_count": 2,
        "total_bytes": model_bytes + 500,
        "triangle_count": 100,
        "files": files or {"lumina_rig.json": 100, "model.glb": model_bytes},
        "textures": textures or {"textures/a.png": {"pixels": pixels}},
    }


def test_compare_additions_removals_and_within_limits(tmp_path: Path) -> None:
    base = _write_snap(tmp_path / "base.json", [_bundle("a"), _bundle("removed_char")])
    curr = _write_snap(
        tmp_path / "curr.json",
        [
            _bundle("a", pixels=1100, model_bytes=10500, primitives=5),
            _bundle("added_char"),
        ],
    )
    rep = compare_snapshots(
        base,
        curr,
        max_texture_pixel_growth=100,
        max_model_bytes_growth=1000,
        max_primitive_growth=1,
    )
    assert rep["ok"] is True
    assert rep["added"] == ["added_char"]
    assert rep["removed"] == ["removed_char"]
    assert len(rep["compared"]) == 1
    assert rep["compared"][0]["metrics"]["primitive_count"]["delta"] == 1


def test_compare_exceeded_limits_returns_exit_1(tmp_path: Path) -> None:
    base = _write_snap(tmp_path / "base.json", [_bundle("a", pixels=1000, model_bytes=10000, primitives=4)])
    curr = _write_snap(tmp_path / "curr.json", [_bundle("a", pixels=2000, model_bytes=15000, primitives=8)])

    out = tmp_path / "diff.json"
    rc = main([
        str(base),
        str(curr),
        "--max-texture-pixel-growth",
        "500",
        "--max-model-bytes-growth-pct",
        "10",
        "--max-primitive-growth",
        "2",
        "--out",
        str(out),
    ])
    assert rc == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["ok"] is False
    assert len(rep["violations"]) == 3


def test_compare_fail_on_removed_and_added(tmp_path: Path) -> None:
    base = _write_snap(tmp_path / "base.json", [_bundle("a"), _bundle("old")])
    curr = _write_snap(tmp_path / "curr.json", [_bundle("a"), _bundle("new")])

    rc = main([str(base), str(curr), "--fail-on-removed", "--fail-on-added"])
    assert rc == 1


def test_compare_rejects_invalid_data_and_bad_limits(tmp_path: Path) -> None:
    good = _write_snap(tmp_path / "good.json", [_bundle("a")])
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{broken", encoding="utf-8")

    with pytest.raises(CompareInventoryError, match="not valid JSON"):
        compare_snapshots(good, bad_json)

    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_text(json.dumps({"schema_version": 99, "bundles": []}), encoding="utf-8")
    with pytest.raises(CompareInventoryError, match="unsupported schema_version"):
        compare_snapshots(good, bad_schema)

    bad_field = _write_snap(tmp_path / "bad_field.json", [{"id": "a", "total_texture_pixels": "nope", "model_bytes": 1, "primitive_count": 1}])
    with pytest.raises(CompareInventoryError, match="invalid 'total_texture_pixels'"):
        compare_snapshots(good, bad_field)

    # CLI subprocess returns exit code 2 on invalid input
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "qa" / "compare_inventory.py"), str(good), str(bad_json)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "error:" in proc.stderr
