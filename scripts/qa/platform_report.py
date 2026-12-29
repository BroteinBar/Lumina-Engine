#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Cross-platform replay & benchmark comparison report (Linux, Android, Windows).

Reads one or more labelled metrics JSON reports (`--entry label=path.json`), normalizes
frame pacing (`median_ms`, `p95_ms`, `max_ms`), simulation step median (when `trace` is
present), `peak_draws`, `video_mib`, and `hits` tick parity, and compares each run against
the first (baseline) entry plus optional budgets.

Read-only toward all inputs. Never infers GPU-only timing or unique physical memory from
wall-clock frame intervals or engine-reported RENDER_VIDEO_MEM_USED counters.

Exit codes:
  0 — all entries valid, within optional budgets (and hit-parity ok if --strict-hits)
  1 — one or more budgets exceeded or strict hit-parity mismatch
  2 — missing/malformed input or invalid CLI arguments
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCHEMA_VERSION = 1
MIB = 1024.0 * 1024.0
CAVEAT = (
    "Frame times are wall-clock intervals (ms) and video_mib is derived from engine-reported "
    "RENDER_VIDEO_MEM_USED (bytes); do not attribute either to GPU-only time or unique physical VRAM."
)


class PlatformReportError(ValueError):
    """Raised on missing/malformed metrics JSON files or invalid entry arguments."""


def _finite_float(raw: Dict[str, Any], key: str, label: str, *, required: bool = False) -> Optional[float]:
    if key not in raw or raw[key] is None:
        if required:
            raise PlatformReportError(f"{label}: missing required field {key!r}")
        return None
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise PlatformReportError(f"{label}: field {key!r} must be a finite number, got {val!r}")
    return float(val)


def load_platform_entry(label: str, path: Path) -> Dict[str, Any]:
    if not path.is_file():
        raise PlatformReportError(f"{label}: file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PlatformReportError(f"{label}: failed to parse JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise PlatformReportError(f"{label}: root JSON must be an object")

    median_ms = _finite_float(raw, "median_ms", label, required=True)
    p95_ms = _finite_float(raw, "p95_ms", label, required=True)
    assert median_ms is not None and p95_ms is not None
    if median_ms <= 0 or p95_ms < median_ms:
        raise PlatformReportError(f"{label}: invalid pacing values median_ms={median_ms}, p95_ms={p95_ms}")

    max_ms = _finite_float(raw, "max_ms", label)
    peak_draws = _finite_float(raw, "peak_draws", label)
    video_bytes = _finite_float(raw, "video_bytes", label)
    video_mib = round(video_bytes / MIB, 2) if video_bytes is not None else _finite_float(raw, "video_mib", label)

    sim_median_ms: Optional[float] = None
    trace = raw.get("trace")
    if isinstance(trace, list) and trace:
        steps = [
            float(row["step_ms"])
            for row in trace
            if isinstance(row, dict)
            and isinstance(row.get("step_ms"), (int, float))
            and not isinstance(row.get("step_ms"), bool)
            and math.isfinite(float(row["step_ms"]))
        ]
        if steps:
            sim_median_ms = round(float(statistics.median(steps)), 3)

    hits = raw.get("hits")
    norm_hits: Optional[List[int]] = None
    if isinstance(hits, list) and all(isinstance(x, int) and not isinstance(x, bool) for x in hits):
        norm_hits = list(hits)

    return {
        "label": label,
        "source": str(path),
        "actors": raw.get("actors") if isinstance(raw.get("actors"), int) else None,
        "frames": raw.get("frames") if isinstance(raw.get("frames"), int) else None,
        "hits": norm_hits,
        "median_ms": round(median_ms, 3),
        "p95_ms": round(p95_ms, 3),
        "max_ms": round(max_ms, 3) if max_ms is not None else None,
        "sim_median_ms": sim_median_ms,
        "peak_draws": round(peak_draws, 1) if peak_draws is not None else None,
        "video_mib": round(video_mib, 2) if video_mib is not None else None,
    }


def build_platform_report(
    entries: Sequence[Tuple[str, Path]],
    *,
    max_median_ms: Optional[float] = None,
    max_p95_ms: Optional[float] = None,
    max_draws: Optional[float] = None,
    max_video_mib: Optional[float] = None,
    strict_hits: bool = False,
) -> Dict[str, Any]:
    if not entries:
        raise PlatformReportError("at least one --entry label=path.json is required")
    rows = [load_platform_entry(lbl, p) for lbl, p in entries]
    base = rows[0]
    warnings: List[str] = []
    budget_failures: List[str] = []
    hit_parity_ok = True

    for row in rows:
        row["delta_median_ms"] = round(row["median_ms"] - base["median_ms"], 3)
        row["delta_p95_ms"] = round(row["p95_ms"] - base["p95_ms"], 3)
        if row["actors"] is not None and base["actors"] is not None and row["actors"] != base["actors"]:
            warnings.append(f"{row['label']}: actor count ({row['actors']}) differs from baseline ({base['actors']})")
        if row["frames"] is not None and base["frames"] is not None and row["frames"] != base["frames"]:
            warnings.append(f"{row['label']}: frame count ({row['frames']}) differs from baseline ({base['frames']})")
        if row["hits"] is not None and base["hits"] is not None and row["hits"] != base["hits"]:
            hit_parity_ok = False
            msg = f"{row['label']}: hit ticks {row['hits']} differ from baseline {base['hits']}"
            warnings.append(msg)
            if strict_hits:
                budget_failures.append(msg)

        if max_median_ms is not None and row["median_ms"] > max_median_ms:
            budget_failures.append(f"{row['label']}: median_ms {row['median_ms']} > budget {max_median_ms}")
        if max_p95_ms is not None and row["p95_ms"] > max_p95_ms:
            budget_failures.append(f"{row['label']}: p95_ms {row['p95_ms']} > budget {max_p95_ms}")
        if max_draws is not None and row["peak_draws"] is not None and row["peak_draws"] > max_draws:
            budget_failures.append(f"{row['label']}: peak_draws {row['peak_draws']} > budget {max_draws}")
        if max_video_mib is not None and row["video_mib"] is not None and row["video_mib"] > max_video_mib:
            budget_failures.append(f"{row['label']}: video_mib {row['video_mib']} > budget {max_video_mib}")

    return {
        "schema_version": SCHEMA_VERSION,
        "baseline": base["label"],
        "hit_parity_ok": hit_parity_ok,
        "ok": len(budget_failures) == 0,
        "warnings": warnings,
        "budget_failures": budget_failures,
        "caveat": CAVEAT,
        "entries": rows,
    }


def format_markdown(report: Dict[str, Any]) -> str:
    lines = [
        "| Run | Actors | Frames | Median ms | p95 ms | Max ms | Sim ms | Peak Draws | Video MiB | Hits |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for e in report["entries"]:
        fmt = lambda v: "—" if v is None else str(v)
        lines.append(
            f"| {e['label']} | {fmt(e['actors'])} | {fmt(e['frames'])} | {e['median_ms']} | "
            f"{e['p95_ms']} | {fmt(e['max_ms'])} | {fmt(e['sim_median_ms'])} | "
            f"{fmt(e['peak_draws'])} | {fmt(e['video_mib'])} | {fmt(e['hits'])} |"
        )
    return "\n".join(lines) + "\n"


def _parse_entry(spec: str) -> Tuple[str, Path]:
    if "=" not in spec:
        raise PlatformReportError(f"invalid --entry {spec!r}; expected label=path.json")
    label, path_str = spec.split("=", 1)
    label = label.strip()
    if not label or not path_str.strip():
        raise PlatformReportError(f"invalid --entry {spec!r}; expected non-empty label and path")
    return label, Path(path_str.strip())


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Compare cross-platform Lumina replay/benchmark metrics JSON files.")
    ap.add_argument("--entry", action="append", default=[], help="Labelled metrics file: label=path.json (repeatable)")
    ap.add_argument("--max-median-ms", type=float, default=None)
    ap.add_argument("--max-p95-ms", type=float, default=None)
    ap.add_argument("--max-draws", type=float, default=None)
    ap.add_argument("--max-video-mib", type=float, default=None)
    ap.add_argument("--strict-hits", action="store_true", help="Fail (exit 1) if hit tick lists differ across runs")
    ap.add_argument("--markdown", action="store_true", help="Print Markdown summary table instead of JSON")
    ap.add_argument("--out", type=Path, default=None, help="Optional output file path")
    args = ap.parse_args(argv)

    try:
        parsed = [_parse_entry(s) for s in args.entry]
        report = build_platform_report(
            parsed,
            max_median_ms=args.max_median_ms,
            max_p95_ms=args.max_p95_ms,
            max_draws=args.max_draws,
            max_video_mib=args.max_video_mib,
            strict_hits=args.strict_hits,
        )
    except PlatformReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = format_markdown(report) if args.markdown else (json.dumps(report, indent=2, sort_keys=True) + "\n")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
