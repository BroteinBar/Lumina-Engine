# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/clip_dependencies.py using synthetic fixtures and sample audit."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from clip_dependencies import audit_clip_dependencies, main  # noqa: E402

SAMPLE_CHOREO_DIR = REPO_ROOT / "project" / "samples" / "choreography"
SAMPLE_MOTIONS_DIR = REPO_ROOT / "project" / "samples" / "compiled" / "motions"


def _write_choreo(path: Path, clips: list[dict], clip_id: str = "test_combo") -> Path:
    doc = {
        "version": 1,
        "id": clip_id,
        "duration_ticks": 60,
        "default_pose_fps": 15,
        "caster": "left_0",
        "target": "right_0",
        "tracks": {
            "clips": clips,
        },
    }
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def test_resolves_valid_clips_and_reports_missing_with_actor_and_tick(tmp_path: Path) -> None:
    motions = tmp_path / "motions"
    motions.mkdir()
    (motions / "slash_a.lumina_motion.json").write_text("{}", encoding="utf-8")

    choreo_ok = _write_choreo(
        tmp_path / "ok.yaml",
        [{"t": 0, "actor": "caster", "clip": "slash_a", "duration": 20}],
        "ok_combo",
    )
    rep_ok = audit_clip_dependencies([choreo_ok], motions)
    assert rep_ok["ok"] is True
    assert rep_ok["choreographies"][0]["resolved_clips"] == ["slash_a"]

    choreo_miss = _write_choreo(
        tmp_path / "miss.yaml",
        [
            {"t": 0, "actor": "caster", "clip": "slash_a", "duration": 20},
            {"t": 24, "actor": "target", "clip": "missing_recoil", "duration": 15},
        ],
        "miss_combo",
    )
    out = tmp_path / "out.json"
    rc = main([str(choreo_miss), "--motions-root", str(motions), "--out", str(out)])
    assert rc == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["ok"] is False
    miss = rep["choreographies"][0]["missing_clips"]
    assert len(miss) == 1
    assert miss[0]["clip"] == "missing_recoil"
    assert miss[0]["actor"] == "target"
    assert miss[0]["tick"] == 24


def test_rejects_path_escape_clip_names(tmp_path: Path) -> None:
    motions = tmp_path / "motions"
    motions.mkdir()
    (tmp_path / "outside.lumina_motion.json").write_text("{}", encoding="utf-8")

    choreo_esc = _write_choreo(
        tmp_path / "esc.yaml",
        [{"t": 10, "actor": "caster", "clip": "../outside", "duration": 12}],
        "esc_combo",
    )
    rep = audit_clip_dependencies([choreo_esc], motions)
    assert rep["ok"] is False
    unsafe = rep["choreographies"][0]["unsafe_clips"]
    assert len(unsafe) == 1
    assert unsafe[0]["clip"] == "../outside"
    assert unsafe[0]["actor"] == "caster"
    assert unsafe[0]["tick"] == 10


def test_cli_exit_2_on_missing_motions_root(tmp_path: Path) -> None:
    choreo = _write_choreo(tmp_path / "c.yaml", [])
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "qa" / "clip_dependencies.py"),
            str(choreo),
            "--motions-root",
            str(tmp_path / "no_such_dir"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "error:" in proc.stderr


@pytest.mark.skipif(
    not (SAMPLE_CHOREO_DIR.is_dir() and SAMPLE_MOTIONS_DIR.is_dir()),
    reason="sample choreographies or compiled motions not present",
)
def test_audit_real_sample_choreographies() -> None:
    rep = audit_clip_dependencies([SAMPLE_CHOREO_DIR], SAMPLE_MOTIONS_DIR, rel_root=SAMPLE_CHOREO_DIR)
    assert rep["choreography_count"] > 0
    assert rep["ok"] is True, f"Sample choreography clip failures: {[c for c in rep['choreographies'] if not c['ok']]}"
