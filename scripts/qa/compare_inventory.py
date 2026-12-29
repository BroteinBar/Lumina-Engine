#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Compare two bundle_inventory.py JSON snapshots by relative bundle identity.

Read-only toward all inputs. Reports added and removed bundles separately, computes
per-bundle deltas for texture pixels, model bytes, and primitive counts, and enforces
explicit configurable growth limits.

Exit codes:
  0 — comparison succeeded and all configured limits passed
  1 — one or more configured limits were exceeded
  2 — invalid or malformed input snapshot or CLI argument
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCHEMA_VERSION = 1
REQUIRED_INT_FIELDS = ("total_texture_pixels", "model_bytes", "primitive_count")


class CompareInventoryError(ValueError):
    """Raised when an input snapshot or limit specification is invalid."""


def _load_snapshot(path: Path, label: str) -> Dict[str, Dict[str, Any]]:
    if not path.is_file():
        raise CompareInventoryError(f"{label} snapshot not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CompareInventoryError(f"{label} snapshot is not valid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise CompareInventoryError(f"{label} snapshot root must be a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise CompareInventoryError(
            f"{label} snapshot unsupported schema_version={data.get('schema_version')!r} (expected {SCHEMA_VERSION})"
        )
    bundles = data.get("bundles")
    if not isinstance(bundles, list):
        raise CompareInventoryError(f"{label} snapshot 'bundles' must be a list")

    by_id: Dict[str, Dict[str, Any]] = {}
    for idx, entry in enumerate(bundles):
        if not isinstance(entry, dict):
            raise CompareInventoryError(f"{label} snapshot bundles[{idx}] must be an object")
        bid = entry.get("id")
        if not isinstance(bid, str) or not bid.strip():
            raise CompareInventoryError(f"{label} snapshot bundles[{idx}] missing valid string 'id'")
        if bid in by_id:
            raise CompareInventoryError(f"{label} snapshot contains duplicate bundle id {bid!r}")
        for field in REQUIRED_INT_FIELDS:
            val = entry.get(field)
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise CompareInventoryError(
                    f"{label} snapshot bundle {bid!r} has invalid {field!r}: {val!r}"
                )
        by_id[bid] = entry
    return by_id


def _pct_change(base: int, curr: int) -> Optional[float]:
    if base == 0:
        return 0.0 if curr == 0 else None
    return round(((curr - base) / float(base)) * 100.0, 3)


def _check_metric_limit(
    bundle_id: str,
    metric_label: str,
    base: int,
    curr: int,
    max_abs: Optional[int],
    max_pct: Optional[float],
) -> List[str]:
    violations: List[str] = []
    delta = curr - base
    if max_abs is not None and delta > max_abs:
        violations.append(
            f"{bundle_id}: {metric_label} grew by {delta} ({base} -> {curr}), exceeds limit {max_abs}"
        )
    if max_pct is not None and delta > 0:
        if base == 0:
            violations.append(
                f"{bundle_id}: {metric_label} grew from 0 to {curr} (infinite %), exceeds limit {max_pct}%"
            )
        else:
            pct = (delta / float(base)) * 100.0
            if pct > max_pct:
                violations.append(
                    f"{bundle_id}: {metric_label} grew by {pct:.2f}% ({base} -> {curr}), exceeds limit {max_pct}%"
                )
    return violations


def compare_snapshots(
    baseline_path: Path,
    current_path: Path,
    *,
    max_texture_pixel_growth: Optional[int] = None,
    max_texture_pixel_growth_pct: Optional[float] = None,
    max_model_bytes_growth: Optional[int] = None,
    max_model_bytes_growth_pct: Optional[float] = None,
    max_primitive_growth: Optional[int] = None,
    max_primitive_growth_pct: Optional[float] = None,
    fail_on_added: bool = False,
    fail_on_removed: bool = False,
) -> Dict[str, Any]:
    """Compare baseline and current inventory snapshots and evaluate growth limits."""
    for name, val in (
        ("max_texture_pixel_growth", max_texture_pixel_growth),
        ("max_texture_pixel_growth_pct", max_texture_pixel_growth_pct),
        ("max_model_bytes_growth", max_model_bytes_growth),
        ("max_model_bytes_growth_pct", max_model_bytes_growth_pct),
        ("max_primitive_growth", max_primitive_growth),
        ("max_primitive_growth_pct", max_primitive_growth_pct),
    ):
        if val is not None and val < 0:
            raise CompareInventoryError(f"{name} must be non-negative, got {val}")

    base_map = _load_snapshot(baseline_path, "baseline")
    curr_map = _load_snapshot(current_path, "current")

    base_ids = set(base_map.keys())
    curr_ids = set(curr_map.keys())
    added = sorted(curr_ids - base_ids)
    removed = sorted(base_ids - curr_ids)
    shared = sorted(base_ids & curr_ids)

    all_violations: List[str] = []
    if fail_on_added and added:
        all_violations.append(f"unexpected added bundles: {', '.join(added)}")
    if fail_on_removed and removed:
        all_violations.append(f"unexpected removed bundles: {', '.join(removed)}")

    compared: List[Dict[str, Any]] = []
    for bid in shared:
        b = base_map[bid]
        c = curr_map[bid]
        b_files = set(b.get("files", {}).keys()) if isinstance(b.get("files"), dict) else set()
        c_files = set(c.get("files", {}).keys()) if isinstance(c.get("files"), dict) else set()
        b_tex = set(b.get("textures", {}).keys()) if isinstance(b.get("textures"), dict) else set()
        c_tex = set(c.get("textures", {}).keys()) if isinstance(c.get("textures"), dict) else set()

        b_violations: List[str] = []
        b_violations.extend(
            _check_metric_limit(
                bid,
                "total_texture_pixels",
                b["total_texture_pixels"],
                c["total_texture_pixels"],
                max_texture_pixel_growth,
                max_texture_pixel_growth_pct,
            )
        )
        b_violations.extend(
            _check_metric_limit(
                bid,
                "model_bytes",
                b["model_bytes"],
                c["model_bytes"],
                max_model_bytes_growth,
                max_model_bytes_growth_pct,
            )
        )
        b_violations.extend(
            _check_metric_limit(
                bid,
                "primitive_count",
                b["primitive_count"],
                c["primitive_count"],
                max_primitive_growth,
                max_primitive_growth_pct,
            )
        )
        all_violations.extend(b_violations)

        metrics: Dict[str, Any] = {}
        for field in (
            "total_texture_pixels",
            "model_bytes",
            "primitive_count",
            "mesh_count",
            "total_bytes",
            "triangle_count",
        ):
            if field in b and field in c and isinstance(b[field], int) and isinstance(c[field], int):
                metrics[field] = {
                    "baseline": b[field],
                    "current": c[field],
                    "delta": c[field] - b[field],
                    "pct_change": _pct_change(b[field], c[field]),
                }

        compared.append({
            "files_added": sorted(c_files - b_files),
            "files_removed": sorted(b_files - c_files),
            "id": bid,
            "metrics": metrics,
            "textures_added": sorted(c_tex - b_tex),
            "textures_removed": sorted(b_tex - c_tex),
            "violations": b_violations,
        })

    return {
        "added": added,
        "compared": compared,
        "limits": {
            "fail_on_added": fail_on_added,
            "fail_on_removed": fail_on_removed,
            "max_model_bytes_growth": max_model_bytes_growth,
            "max_model_bytes_growth_pct": max_model_bytes_growth_pct,
            "max_primitive_growth": max_primitive_growth,
            "max_primitive_growth_pct": max_primitive_growth_pct,
            "max_texture_pixel_growth": max_texture_pixel_growth,
            "max_texture_pixel_growth_pct": max_texture_pixel_growth_pct,
        },
        "ok": len(all_violations) == 0,
        "removed": removed,
        "schema_version": SCHEMA_VERSION,
        "violations": all_violations,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="Baseline bundle inventory JSON")
    parser.add_argument("current", type=Path, help="Current bundle inventory JSON")
    parser.add_argument("--max-texture-pixel-growth", type=int, default=None)
    parser.add_argument("--max-texture-pixel-growth-pct", type=float, default=None)
    parser.add_argument("--max-model-bytes-growth", type=int, default=None)
    parser.add_argument("--max-model-bytes-growth-pct", type=float, default=None)
    parser.add_argument("--max-primitive-growth", type=int, default=None)
    parser.add_argument("--max-primitive-growth-pct", type=float, default=None)
    parser.add_argument("--fail-on-added", action="store_true")
    parser.add_argument("--fail-on-removed", action="store_true")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    try:
        report = compare_snapshots(
            args.baseline,
            args.current,
            max_texture_pixel_growth=args.max_texture_pixel_growth,
            max_texture_pixel_growth_pct=args.max_texture_pixel_growth_pct,
            max_model_bytes_growth=args.max_model_bytes_growth,
            max_model_bytes_growth_pct=args.max_model_bytes_growth_pct,
            max_primitive_growth=args.max_primitive_growth,
            max_primitive_growth_pct=args.max_primitive_growth_pct,
            fail_on_added=args.fail_on_added,
            fail_on_removed=args.fail_on_removed,
        )
    except CompareInventoryError as exc:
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
