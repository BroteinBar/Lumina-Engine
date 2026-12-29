# SPDX-License-Identifier: MPL-2.0
"""Synthetic unit and CLI tests for scripts/qa/frame_report.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from frame_report import FrameReportError, main, summarize_frame_reports  # noqa: E402


def _write_metrics(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def test_single_and_multi_report_deltas_and_caveat(tmp_path: Path) -> None:
    m1 = _write_metrics(
        tmp_path / "run_a" / "metrics.json",
        {
            "actors": 8,
            "frames": 210,
            "median_ms": 14.2,
            "p95_ms": 18.6,
            "max_ms": 22.1,
            "peak_draws": 180,
            "video_bytes": 128 * 1024 * 1024,
        },
    )
    m2 = _write_metrics(
        tmp_path / "run_b" / "metrics.json",
        {
            "actors": 8,
            "frames": 210,
            "median_ms": 15.0,
            "p95_ms": 19.8,
            "max_ms": 24.0,
            "peak_draws": 195,
            "video_bytes": 140 * 1024 * 1024,
        },
    )

    rep = summarize_frame_reports([m1, m2], max_median_ms=16.0, max_p95_ms=20.0, max_peak_draws=200)
    assert rep["ok"] is True
    assert rep["warnings"] == []
    assert "Do not infer GPU-only timing" in rep["counter_caveat"]
    assert rep["reports"][0]["delta_vs_first"] is None
    assert rep["reports"][1]["delta_vs_first"]["median_ms"] == pytest.approx(0.8)
    assert rep["reports"][1]["delta_vs_first"]["p95_ms"] == pytest.approx(1.2)
    assert rep["reports"][1]["delta_vs_first"]["peak_draws"] == 15
    assert rep["reports"][1]["reported_video_mib"] == pytest.approx(140.0)


def test_warns_when_actor_or_frame_counts_differ(tmp_path: Path) -> None:
    m1 = _write_metrics(
        tmp_path / "a" / "metrics.json",
        {"actors": 8, "frames": 210, "median_ms": 12.0, "p95_ms": 16.0, "peak_draws": 150, "video_bytes": 100_000_000},
    )
    m2 = _write_metrics(
        tmp_path / "b" / "metrics.json",
        {"actors": 4, "frames": 120, "median_ms": 10.0, "p95_ms": 13.0, "peak_draws": 90, "video_bytes": 80_000_000},
    )
    rep = summarize_frame_reports([m1, m2])
    assert rep["ok"] is True
    assert any("actor counts differ" in w for w in rep["warnings"])
    assert any("frame counts differ" in w for w in rep["warnings"])


def test_budget_violations_return_exit_1(tmp_path: Path) -> None:
    m1 = _write_metrics(
        tmp_path / "base" / "metrics.json",
        {"actors": 8, "frames": 210, "median_ms": 14.0, "p95_ms": 18.0, "peak_draws": 180, "video_bytes": 100 * 1024 * 1024},
    )
    m2 = _write_metrics(
        tmp_path / "curr" / "metrics.json",
        {"actors": 8, "frames": 210, "median_ms": 19.0, "p95_ms": 25.0, "peak_draws": 260, "video_bytes": 250 * 1024 * 1024},
    )
    out = tmp_path / "summary.json"
    rc = main([
        str(m1),
        str(m2),
        "--max-median-ms",
        "16.6",
        "--max-p95-delta-ms",
        "3.0",
        "--max-peak-draws",
        "220",
        "--max-video-mib",
        "200",
        "--out",
        str(out),
    ])
    assert rc == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["ok"] is False
    assert len(rep["violations"]) == 4


def test_rejects_invalid_values_and_inverted_percentiles(tmp_path: Path) -> None:
    inverted = _write_metrics(
        tmp_path / "inv" / "metrics.json",
        {"median_ms": 20.0, "p95_ms": 15.0, "peak_draws": 100, "video_bytes": 1000},
    )
    with pytest.raises(FrameReportError, match="p95_ms .* < median_ms"):
        summarize_frame_reports([inverted])

    neg_vid = _write_metrics(
        tmp_path / "neg" / "metrics.json",
        {"median_ms": 10.0, "p95_ms": 12.0, "draw_calls": 50, "video_bytes": -1},
    )
    with pytest.raises(FrameReportError, match="must be >= 0"):
        summarize_frame_reports([neg_vid])

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "qa" / "frame_report.py"), str(tmp_path / "missing.json")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "error:" in proc.stderr
