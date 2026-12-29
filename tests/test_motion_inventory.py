# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/motion_inventory.py using synthetic fixtures and optional real samples."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from motion_inventory import MotionInventoryError, build_motion_inventory, main  # noqa: E402

SAMPLE_MOTIONS_DIR = REPO_ROOT / "project" / "samples" / "compiled" / "motions"


def _write_motion(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _valid_motion(clip_id: str = "test_slash", frames: int = 4, fps: float = 60.0) -> dict:
    return {
        "schema_version": 1,
        "id": clip_id,
        "fps": fps,
        "frame_count": frames,
        "frames_used": [0, frames],
        "hip_height": 0.9,
        "bones": {
            "hips": [[0.0, 0.0, 0.0, 1.0] for _ in range(frames)],
            "spine": [[0.0, 0.0, 0.0, 1.0] for _ in range(frames)],
        },
        "root": [[0.0, 0.0, 0.0] for _ in range(frames)],
        "contacts": {"left": [1] * frames, "right": [1] * frames},
    }


def test_valid_motion_inventory_deterministic(tmp_path: Path) -> None:
    m1 = _write_motion(tmp_path / "b.lumina_motion.json", _valid_motion("b_clip", frames=61, fps=60.0))
    m2 = _write_motion(tmp_path / "a.lumina_motion.json", _valid_motion("a_clip", frames=31, fps=30.0))

    rep_12 = build_motion_inventory([m1, m2])
    rep_21 = build_motion_inventory([m2, m1])
    assert json.dumps(rep_12, sort_keys=True) == json.dumps(rep_21, sort_keys=True)

    assert rep_12["ok"] is True
    assert rep_12["motion_count"] == 2
    assert rep_12["valid_count"] == 2
    assert [m["id"] for m in rep_12["motions"]] == ["a_clip", "b_clip"]
    assert rep_12["motions"][0]["duration_sec"] == pytest.approx(1.0)
    assert rep_12["motions"][0]["tracked_bones"] == ["hips", "spine"]
    assert rep_12["motions"][0]["total_bone_keys"] == 62
    assert rep_12["motions"][0]["root_keys"] == 31


def test_detects_invalid_times_fps_and_frame_count(tmp_path: Path) -> None:
    bad_fps = _valid_motion("bad_fps")
    bad_fps["fps"] = 0.0
    p1 = _write_motion(tmp_path / "bad_fps.lumina_motion.json", bad_fps)

    bad_times = _valid_motion("bad_times", frames=3)
    bad_times["times"] = [0.0, 0.2, 0.1]
    p2 = _write_motion(tmp_path / "bad_times.lumina_motion.json", bad_times)

    rep = build_motion_inventory([p1, p2])
    assert rep["ok"] is False
    assert rep["invalid_count"] == 2
    assert any("invalid fps" in msg for msg in rep["motions"][0]["issues"])
    assert any("non-increasing time" in msg for msg in rep["motions"][1]["issues"])


def test_detects_malformed_transforms_and_nonfinite_values(tmp_path: Path) -> None:
    bad_quat = _valid_motion("bad_quat", frames=2)
    bad_quat["bones"]["hips"][1] = [0.0, 0.0, 0.0, 0.0]  # zero norm
    bad_quat["root"][0] = [0.0, 0.0]  # wrong arity
    p1 = _write_motion(tmp_path / "bad_quat.lumina_motion.json", bad_quat)

    # Write NaN literally into JSON (Python json.loads accepts NaN by default)
    nonfin_text = json.dumps(_valid_motion("nonfin", frames=2)).replace("0.9", "NaN")
    p2 = tmp_path / "nonfin.lumina_motion.json"
    p2.write_text(nonfin_text, encoding="utf-8")

    out = tmp_path / "motion_inv.json"
    rc = main([str(p1), str(p2), "--out", str(out)])
    assert rc == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["invalid_count"] == 2
    assert any("non-unit quaternion" in msg for msg in rep["motions"][0]["issues"])
    assert any("expected 3-element list" in msg for msg in rep["motions"][0]["issues"])
    assert any("invalid hip_height" in msg for msg in rep["motions"][1]["issues"])


def test_rejects_missing_or_corrupt_json_with_exit_2(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.lumina_motion.json"
    corrupt.write_text("{not json", encoding="utf-8")
    with pytest.raises(MotionInventoryError, match="failed to parse JSON"):
        build_motion_inventory([corrupt])

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "qa" / "motion_inventory.py"), str(tmp_path / "nope.json")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "error:" in proc.stderr


@pytest.mark.skipif(not SAMPLE_MOTIONS_DIR.is_dir(), reason="compiled sample motions not present")
def test_real_sample_motions_read_only() -> None:
    rep = build_motion_inventory([SAMPLE_MOTIONS_DIR], rel_root=SAMPLE_MOTIONS_DIR)
    assert rep["motion_count"] > 0
    assert rep["ok"] is True, f"Invalid sample motions: {[m for m in rep['motions'] if not m['valid']]}"
