# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/platform_report.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.qa.platform_report import PlatformReportError, build_platform_report, format_markdown

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "qa" / "platform_report.py"


def _write_metrics(path: Path, **overrides) -> Path:
    data = {
        "actors": 8,
        "frames": 210,
        "hits": [32, 57, 91],
        "median_ms": 33.25,
        "p95_ms": 34.80,
        "max_ms": 39.10,
        "peak_draws": 122.0,
        "video_bytes": 596811904.0,
        "trace": [
            {"tick": 0, "frame_ms": 33.0, "step_ms": 12.0, "draws": 110},
            {"tick": 1, "frame_ms": 33.5, "step_ms": 14.0, "draws": 122},
        ],
    }
    data.update(overrides)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_platform_report_compares_runs_and_computes_deltas(tmp_path: Path):
    s20 = _write_metrics(tmp_path / "s20.json")
    win = _write_metrics(tmp_path / "win.json", median_ms=6.2, p95_ms=8.1, max_ms=11.4, peak_draws=120.0)
    rep = build_platform_report(
        [("s20_cap30", s20), ("win_desktop", win)],
        max_median_ms=33.34,
        max_p95_ms=41.67,
        max_draws=130,
        max_video_mib=576,
        strict_hits=True,
    )
    assert rep["ok"] is True
    assert rep["hit_parity_ok"] is True
    assert rep["warnings"] == []
    assert rep["entries"][0]["sim_median_ms"] == 13.0
    assert rep["entries"][1]["delta_median_ms"] == pytest.approx(6.2 - 33.25, abs=1e-3)
    md = format_markdown(rep)
    assert "| s20_cap30 |" in md and "| win_desktop |" in md


def test_platform_report_flags_budget_exceeded_and_hit_mismatch(tmp_path: Path):
    a = _write_metrics(tmp_path / "a.json", hits=[32, 57, 91])
    b = _write_metrics(tmp_path / "b.json", p95_ms=44.5, hits=[32, 58, 91])
    proc = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--entry", f"base={a}",
            "--entry", f"other={b}",
            "--max-p95-ms", "41.67",
            "--strict-hits",
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 1
    rep = json.loads(proc.stdout)
    assert rep["ok"] is False
    assert rep["hit_parity_ok"] is False
    assert len(rep["budget_failures"]) == 2


def test_platform_report_rejects_bad_entry_and_missing_file(tmp_path: Path):
    with pytest.raises(PlatformReportError):
        build_platform_report([])
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--entry", f"missing={tmp_path / 'nope.json'}"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 2
