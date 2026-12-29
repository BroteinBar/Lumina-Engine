#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Read, validate, and summarize one or more Android review metrics.json reports.

Read-only toward all inputs. Validates values and units, prints median and p95 frame times
and deltas vs the first report, peak draws, and reported video allocation. Warns when
actor or frame counts differ across reports. Never infers GPU-only timing or unique
physical memory from engine wall-clock / RENDER_VIDEO_MEM_USED counters.

Exit codes:
  0 — all reports valid and within optional user budgets
  1 — one or more optional user budgets exceeded
  2 — missing/unreadable file, malformed JSON, invalid values/units, or bad CLI flags
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCHEMA_VERSION = 1
MIB = 1024.0 * 1024.0
COUNTER_CAVEAT = (
    "Values reflect wall-clock frame intervals (ms) and engine-reported RENDER_VIDEO_MEM_USED "
    "(bytes). Do not infer GPU-only timing or unique physical memory from these counters."
)


class FrameReportError(ValueError):
    """Raised on missing/malformed metrics.json files or invalid numeric values/units."""


def _require_finite_num(data: Dict[str, Any], key: str, label: str, *, strictly_positive: bool = False) -> float:
    if key not in data:
        raise FrameReportError(f"{label}: missing required field {key!r}")
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise FrameReportError(f"{label}: field {key!r} must be a number, got {val!r}")
    fval = float(val)
    if not math.isfinite(fval):
        raise FrameReportError(f"{label}: field {key!r} is nonfinite ({val!r})")
    if strictly_positive and fval <= 0.0:
        raise FrameReportError(f"{label}: field {key!r} must be > 0, got {fval}")
    if not strictly_positive and fval < 0.0:
        raise FrameReportError(f"{label}: field {key!r} must be >= 0, got {fval}")
    return fval


def _optional_pos_int(data: Dict[str, Any], key: str, label: str) -> Optional[int]:
    if key not in data or data[key] is None:
        return None
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        raise FrameReportError(f"{label}: field {key!r} must be a positive integer, got {val!r}")
    return val


def load_metrics_report(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        raise FrameReportError(f"metrics file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise FrameReportError(f"{path.name}: failed to parse JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise FrameReportError(f"{path.name}: root JSON must be an object")

    label = path.name
    median_ms = _require_finite_num(raw, "median_ms", label, strictly_positive=True)
    p95_ms = _require_finite_num(raw, "p95_ms", label, strictly_positive=True)
    if p95_ms < median_ms:
        raise FrameReportError(f"{label}: p95_ms ({p95_ms}) < median_ms ({median_ms})")

    max_ms: Optional[float] = None
    if "max_ms" in raw and raw["max_ms"] is not None:
        max_ms = _require_finite_num(raw, "max_ms", label, strictly_positive=True)
        if max_ms < p95_ms:
            raise FrameReportError(f"{label}: max_ms ({max_ms}) < p95_ms ({p95_ms})")

    if "peak_draws" in raw:
        peak_draws = _require_finite_num(raw, "peak_draws", label, strictly_positive=False)
    elif "draw_calls" in raw:
        peak_draws = _require_finite_num(raw, "draw_calls", label, strictly_positive=False)
    else:
        raise FrameReportError(f"{label}: missing required field 'peak_draws' (or 'draw_calls')")

    video_bytes = _require_finite_num(raw, "video_bytes", label, strictly_positive=False)
    actors = _optional_pos_int(raw, "actors", label)
    frames = _optional_pos_int(raw, "frames", label)

    return {
        "actors": actors,
        "frames": frames,
        "label": str(raw.get("bundle") or path.parent.name or path.stem),
        "max_ms": round(max_ms, 4) if max_ms is not None else None,
        "median_ms": round(median_ms, 4),
        "p95_ms": round(p95_ms, 4),
        "peak_draws": int(round(peak_draws)),
        "reported_video_bytes": int(round(video_bytes)),
        "reported_video_mib": round(video_bytes / MIB, 2),
        "source_name": path.name,
    }


def summarize_frame_reports(
    paths: Sequence[Path],
    *,
    max_median_ms: Optional[float] = None,
    max_p95_ms: Optional[float] = None,
    max_peak_draws: Optional[int] = None,
    max_video_mib: Optional[float] = None,
    max_median_delta_ms: Optional[float] = None,
    max_p95_delta_ms: Optional[float] = None,
) -> Dict[str, Any]:
    if not paths:
        raise FrameReportError("at least one metrics.json path is required")
    for bname, bval in (
        ("max_median_ms", max_median_ms),
        ("max_p95_ms", max_p95_ms),
        ("max_peak_draws", max_peak_draws),
        ("max_video_mib", max_video_mib),
    ):
        if bval is not None and bval < 0:
            raise FrameReportError(f"{bname} must be non-negative, got {bval}")

    entries = [load_metrics_report(p) for p in paths]
    base = entries[0]
    warnings: List[str] = []
    violations: List[str] = []

    actor_values = {e["actors"] for e in entries if e["actors"] is not None}
    frame_values = {e["frames"] for e in entries if e["frames"] is not None}
    if len(actor_values) > 1:
        warnings.append(f"actor counts differ across reports: {sorted(actor_values)}")
    if len(frame_values) > 1:
        warnings.append(f"frame counts differ across reports: {sorted(frame_values)}")
    if any(e["actors"] is None for e in entries) and len(actor_values) >= 1:
        warnings.append("some reports omit 'actors' while others include it")
    if any(e["frames"] is None for e in entries) and len(frame_values) >= 1:
        warnings.append("some reports omit 'frames' while others include it")

    for idx, e in enumerate(entries):
        if idx == 0:
            e["delta_vs_first"] = None
        else:
            d_med = round(e["median_ms"] - base["median_ms"], 4)
            d_p95 = round(e["p95_ms"] - base["p95_ms"], 4)
            d_draws = e["peak_draws"] - base["peak_draws"]
            d_vid = e["reported_video_bytes"] - base["reported_video_bytes"]
            e["delta_vs_first"] = {
                "median_ms": d_med,
                "p95_ms": d_p95,
                "peak_draws": d_draws,
                "reported_video_bytes": d_vid,
                "reported_video_mib": round(d_vid / MIB, 2),
            }
            if max_median_delta_ms is not None and d_med > max_median_delta_ms:
                violations.append(
                    f"report[{idx}] ({e['label']}): median_ms delta +{d_med} ms exceeds budget {max_median_delta_ms} ms"
                )
            if max_p95_delta_ms is not None and d_p95 > max_p95_delta_ms:
                violations.append(
                    f"report[{idx}] ({e['label']}): p95_ms delta +{d_p95} ms exceeds budget {max_p95_delta_ms} ms"
                )

        if max_median_ms is not None and e["median_ms"] > max_median_ms:
            violations.append(
                f"report[{idx}] ({e['label']}): median_ms {e['median_ms']} ms exceeds budget {max_median_ms} ms"
            )
        if max_p95_ms is not None and e["p95_ms"] > max_p95_ms:
            violations.append(
                f"report[{idx}] ({e['label']}): p95_ms {e['p95_ms']} ms exceeds budget {max_p95_ms} ms"
            )
        if max_peak_draws is not None and e["peak_draws"] > max_peak_draws:
            violations.append(
                f"report[{idx}] ({e['label']}): peak_draws {e['peak_draws']} exceeds budget {max_peak_draws}"
            )
        if max_video_mib is not None and e["reported_video_mib"] > max_video_mib:
            violations.append(
                f"report[{idx}] ({e['label']}): reported_video_mib {e['reported_video_mib']} MiB exceeds budget {max_video_mib} MiB"
            )

    return {
        "budgets": {
            "max_median_delta_ms": max_median_delta_ms,
            "max_median_ms": max_median_ms,
            "max_p95_delta_ms": max_p95_delta_ms,
            "max_p95_ms": max_p95_ms,
            "max_peak_draws": max_peak_draws,
            "max_video_mib": max_video_mib,
        },
        "counter_caveat": COUNTER_CAVEAT,
        "ok": len(violations) == 0,
        "report_count": len(entries),
        "reports": entries,
        "schema_version": SCHEMA_VERSION,
        "units": {
            "frame_time": "ms",
            "peak_draws": "draw_calls_per_frame",
            "reported_video_bytes": "bytes",
            "reported_video_mib": "MiB",
        },
        "violations": violations,
        "warnings": warnings,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path, nargs="+", help="One or more Android review metrics.json files")
    parser.add_argument("--max-median-ms", type=float, default=None)
    parser.add_argument("--max-p95-ms", type=float, default=None)
    parser.add_argument("--max-peak-draws", type=int, default=None)
    parser.add_argument("--max-video-mib", type=float, default=None)
    parser.add_argument("--max-median-delta-ms", type=float, default=None)
    parser.add_argument("--max-p95-delta-ms", type=float, default=None)
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    try:
        report = summarize_frame_reports(
            args.metrics,
            max_median_ms=args.max_median_ms,
            max_p95_ms=args.max_p95_ms,
            max_peak_draws=args.max_peak_draws,
            max_video_mib=args.max_video_mib,
            max_median_delta_ms=args.max_median_delta_ms,
            max_p95_delta_ms=args.max_p95_delta_ms,
        )
    except FrameReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
