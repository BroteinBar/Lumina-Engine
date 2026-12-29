# SPDX-License-Identifier: MPL-2.0
"""Frame trace diagnostics."""
from __future__ import annotations

import json
import sys
from pathlib import Path



WORK_PY = Path(__file__).resolve().parents[1] / "scripts" / "qa"

sys.path.insert(0, str(WORK_PY))

from trace_report import analyze_traces  # noqa: E402




def test_handles_missing_trace_and_unequal_run_lengths(tmp_path: Path) -> None:
    no_trace = tmp_path / "summary_only.json"
    no_trace.write_text(json.dumps({"actors": 8, "frames": 210, "median_ms": 30.0, "p95_ms": 40.0, "max_ms": 45.0}), encoding="utf-8")

    short_trace = tmp_path / "short.json"
    short_trace.write_text(
        json.dumps({
            "actors": 8,
            "frames": 5,
            "trace": [
                {"tick": 0, "frame_ms": 20.0, "step_ms": 8.0, "draws": 70},
                {"tick": 1, "frame_ms": 45.0, "step_ms": 10.0, "draws": 120},
                {"tick": 2, "frame_ms": 42.0, "step_ms": 11.0, "draws": 120},
                {"tick": 3, "frame_ms": 22.0, "step_ms": 9.0, "draws": 70},
                {"tick": 4, "frame_ms": 21.0, "step_ms": 8.5, "draws": 70},
            ],
        }),
        encoding="utf-8",
    )
    rep = analyze_traces([no_trace, short_trace], slow_threshold_ms=40.0)
    assert "Do NOT attribute remaining_wall_ms to GPU" in rep["caveat"]
    assert any("missing or empty 'trace'" in w for w in rep["warnings"])
    assert any("unequal run lengths" in w for w in rep["warnings"])
    r_short = rep["reports"][1]
    assert r_short["slow_frame_count"] == 2
    assert len(r_short["slow_clusters"]) == 1
    assert r_short["slow_clusters"][0]["start_tick"] == 1 and r_short["slow_clusters"][0]["end_tick"] == 2
    assert len(r_short["phases"]) == 3
