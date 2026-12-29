#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Offline mobile frame trace analyzer for Android review trace.json files.

Reports slow-frame clusters, step_ms, remaining_wall_ms (frame_ms - step_ms), draw counts,
and contiguous draw-count stage phases. Handles missing `trace` arrays and unequal run
lengths gracefully. Explicitly avoids GPU timing attribution.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCHEMA_VERSION = 1
CAVEAT = (
    "step_ms is wall-clock CPU step time and remaining_wall_ms = frame_ms - step_ms includes "
    "vsync, swapchain, compositor, and driver wait time. Do NOT attribute remaining_wall_ms to GPU execution."
)


class TraceReportError(ValueError):
    """Raised on missing/unreadable trace files or invalid numeric fields."""


def _pct(sorted_vals: Sequence[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(math.floor(p * (len(sorted_vals) - 1)))))
    return round(float(sorted_vals[idx]), 4)


def analyze_trace_file(path: Path, *, slow_threshold_ms: float = 40.0, cluster_gap_ticks: int = 2) -> Dict[str, Any]:
    if not path.is_file():
        raise TraceReportError(f"trace file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise TraceReportError(f"{path.name}: invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise TraceReportError(f"{path.name}: root must be an object")

    warnings: List[str] = []
    trace = raw.get("trace")
    if not isinstance(trace, list) or len(trace) == 0:
        warnings.append(f"{path.name}: missing or empty 'trace' array; only summary counters available")
        return {
            "actors": raw.get("actors"),
            "frames": raw.get("frames", 0),
            "has_trace": False,
            "label": path.parent.name or path.stem,
            "peak_draws": raw.get("peak_draws"),
            "phases": [],
            "slow_clusters": [],
            "summary": {
                "frame_ms": {"median": raw.get("median_ms"), "p95": raw.get("p95_ms"), "max": raw.get("max_ms")},
                "step_ms": None,
                "remaining_wall_ms": None,
            },
            "warnings": warnings,
        }

    frame_vals: List[float] = []
    step_vals: List[float] = []
    rem_vals: List[float] = []
    draw_vals: List[int] = []
    rows: List[Dict[str, Any]] = []

    for i, item in enumerate(trace):
        if not isinstance(item, dict):
            raise TraceReportError(f"{path.name}: trace[{i}] must be an object")
        f_ms = float(item["frame_ms"])
        s_ms = float(item["step_ms"])
        dr = int(round(float(item["draws"])))
        tick = int(item.get("tick", i))
        if not (math.isfinite(f_ms) and math.isfinite(s_ms) and f_ms >= 0.0 and s_ms >= 0.0):
            raise TraceReportError(f"{path.name}: trace[{i}] has nonfinite or negative timing")
        r_ms = f_ms - s_ms
        frame_vals.append(f_ms)
        step_vals.append(s_ms)
        rem_vals.append(r_ms)
        draw_vals.append(dr)
        rows.append({"tick": tick, "frame_ms": f_ms, "step_ms": s_ms, "rem_ms": r_ms, "draws": dr})

    # Slow-frame clusters (frames >= slow_threshold_ms merged across <= cluster_gap_ticks)
    slow_rows = [r for r in rows if r["frame_ms"] >= slow_threshold_ms]
    clusters: List[Dict[str, Any]] = []
    for r in slow_rows:
        if clusters and (r["tick"] - clusters[-1]["end_tick"]) <= (cluster_gap_ticks + 1):
            c = clusters[-1]
            c["end_tick"] = r["tick"]
            c["_rows"].append(r)
        else:
            clusters.append({"start_tick": r["tick"], "end_tick": r["tick"], "_rows": [r]})

    slow_clusters_out: List[Dict[str, Any]] = []
    for c in clusters:
        crows = c["_rows"]
        slow_clusters_out.append({
            "count": len(crows),
            "end_tick": c["end_tick"],
            "mean_remaining_wall_ms": round(statistics.mean(x["rem_ms"] for x in crows), 3),
            "mean_step_ms": round(statistics.mean(x["step_ms"] for x in crows), 3),
            "peak_draws": max(x["draws"] for x in crows),
            "peak_frame_ms": round(max(x["frame_ms"] for x in crows), 3),
            "start_tick": c["start_tick"],
        })

    # Stage phases grouped by contiguous draw-call regimes (within +/-2 draws)
    phases: List[Dict[str, Any]] = []
    for r in rows:
        if phases and abs(r["draws"] - phases[-1]["_base_draws"]) <= 2:
            phases[-1]["end_tick"] = r["tick"]
            phases[-1]["_rows"].append(r)
        else:
            phases.append({"start_tick": r["tick"], "end_tick": r["tick"], "_base_draws": r["draws"], "_rows": [r]})

    phases_out: List[Dict[str, Any]] = []
    for ph in phases:
        prows = ph["_rows"]
        phases_out.append({
            "draws_max": max(x["draws"] for x in prows),
            "draws_min": min(x["draws"] for x in prows),
            "end_tick": ph["end_tick"],
            "frames": len(prows),
            "median_frame_ms": round(statistics.median(x["frame_ms"] for x in prows), 3),
            "median_remaining_wall_ms": round(statistics.median(x["rem_ms"] for x in prows), 3),
            "median_step_ms": round(statistics.median(x["step_ms"] for x in prows), 3),
            "start_tick": ph["start_tick"],
        })

    sf, ss, sr = sorted(frame_vals), sorted(step_vals), sorted(rem_vals)
    return {
        "actors": raw.get("actors"),
        "frames": len(rows),
        "has_trace": True,
        "label": path.parent.name or path.stem,
        "peak_draws": max(draw_vals),
        "phases": phases_out,
        "slow_clusters": slow_clusters_out,
        "slow_frame_count": len(slow_rows),
        "slow_threshold_ms": slow_threshold_ms,
        "summary": {
            "frame_ms": {"median": round(statistics.median(sf), 3), "p95": _pct(sf, 0.95), "max": round(sf[-1], 3)},
            "step_ms": {"median": round(statistics.median(ss), 3), "p95": _pct(ss, 0.95), "max": round(ss[-1], 3)},
            "remaining_wall_ms": {"median": round(statistics.median(sr), 3), "p95": _pct(sr, 0.95), "max": round(sr[-1], 3)},
        },
        "warnings": warnings,
    }


def analyze_traces(paths: Sequence[Path], *, slow_threshold_ms: float = 40.0) -> Dict[str, Any]:
    if not paths:
        raise TraceReportError("at least one trace.json path is required")
    reports = [analyze_trace_file(p, slow_threshold_ms=slow_threshold_ms) for p in paths]
    warnings: List[str] = []
    for r in reports:
        warnings.extend(r["warnings"])
    lengths = {r["frames"] for r in reports}
    actors = {r["actors"] for r in reports if r["actors"] is not None}
    if len(lengths) > 1:
        warnings.append(f"unequal run lengths across traces: {sorted(lengths)}")
    if len(actors) > 1:
        warnings.append(f"actor counts differ across traces: {sorted(actors)}")
    return {
        "caveat": CAVEAT,
        "report_count": len(reports),
        "reports": reports,
        "schema_version": SCHEMA_VERSION,
        "warnings": warnings,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", type=Path, nargs="+")
    parser.add_argument("--slow-threshold-ms", type=float, default=40.0)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        rep = analyze_traces(args.traces, slow_threshold_ms=args.slow_threshold_ms)
    except TraceReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(rep, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
