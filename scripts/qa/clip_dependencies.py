#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Check choreography clip dependencies against a compiled motions root.

Reuses ``lumina_compiler.schemas.validate_choreography`` for schema validation, resolves
every named entry in ``tracks.clips`` against ``<motions_root>/<clip>.lumina_motion.json``,
rejects path escapes, and reports all missing clips with actor and tick.

Exit codes:
  0 — choreography valid and all clip references resolve safely
  1 — choreography validation errors, path-escape clip names, or missing clips
  2 — missing input path, unreadable YAML, or invalid CLI arguments
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILER_DIR = REPO_ROOT / "compiler"
if str(COMPILER_DIR) not in sys.path:
    sys.path.insert(0, str(COMPILER_DIR))

from lumina_compiler.schemas import load_yaml, validate_choreography  # noqa: E402

SCHEMA_VERSION = 1


class ClipDependencyError(ValueError):
    """Raised when input files or directories are missing or unreadable."""


def _is_safe_clip_name(name: str) -> bool:
    if not name or not name.strip():
        return False
    if "/" in name or "\\" in name or ".." in name:
        return False
    if Path(name).is_absolute():
        return False
    return True


def _resolve_clip_path(motions_root: Path, clip_name: str) -> Optional[Path]:
    if not _is_safe_clip_name(clip_name):
        return None
    root_res = motions_root.resolve()
    cand = (root_res / f"{clip_name}.lumina_motion.json").resolve()
    try:
        cand.relative_to(root_res)
    except ValueError:
        return None
    return cand


def _expand_choreographies(paths: Sequence[Path]) -> List[Path]:
    files: List[Path] = []
    for p in paths:
        if not p.exists():
            raise ClipDependencyError(f"choreography path does not exist: {p}")
        if p.is_dir():
            found = sorted(list(p.glob("*.yaml")) + list(p.glob("*.yml")))
            if not found:
                raise ClipDependencyError(f"directory contains no choreography YAML files: {p}")
            files.extend(found)
        elif p.is_file():
            files.append(p)
        else:
            raise ClipDependencyError(f"unsupported choreography path: {p}")
    return files


def check_choreography_clips(
    choreo_path: Path,
    motions_root: Path,
    rel_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate one choreography YAML and resolve its named clip dependencies."""
    if not choreo_path.is_file():
        raise ClipDependencyError(f"choreography file not found: {choreo_path}")
    if not motions_root.is_dir():
        raise ClipDependencyError(f"motions root directory not found: {motions_root}")

    try:
        raw = load_yaml(str(choreo_path))
    except (OSError, yaml.YAMLError, UnicodeDecodeError, ValueError) as exc:
        raise ClipDependencyError(f"{choreo_path.name}: failed to parse YAML: {exc}") from exc

    if rel_root is not None:
        try:
            rel_path = choreo_path.resolve().relative_to(rel_root.resolve()).as_posix()
        except ValueError as exc:
            raise ClipDependencyError(f"{choreo_path} is not under --root {rel_root}") from exc
    else:
        rel_path = choreo_path.name

    schema_errors = validate_choreography(raw, name=choreo_path.name, path=str(choreo_path))

    clip_id = str(raw.get("id", choreo_path.stem)) if isinstance(raw, dict) else choreo_path.stem
    tracks = raw.get("tracks", {}) if isinstance(raw, dict) else {}
    clips_track = tracks.get("clips", []) if isinstance(tracks, dict) else []
    moves_track = tracks.get("moves", []) if isinstance(tracks, dict) else []

    resolved_clips: List[str] = []
    missing_clips: List[Dict[str, Any]] = []
    unsafe_clips: List[Dict[str, Any]] = []
    total_clip_refs = 0

    if isinstance(clips_track, list):
        for idx, entry in enumerate(clips_track):
            if not isinstance(entry, dict):
                continue
            clip_name = entry.get("clip")
            actor = str(entry.get("actor", ""))
            tick = entry.get("t")
            total_clip_refs += 1

            if not isinstance(clip_name, str) or not _is_safe_clip_name(clip_name):
                unsafe_clips.append({
                    "actor": actor,
                    "clip": clip_name,
                    "index": idx,
                    "reason": "unsafe or path-escaping clip name",
                    "tick": tick,
                })
                continue

            target = _resolve_clip_path(motions_root, clip_name)
            if target is None:
                unsafe_clips.append({
                    "actor": actor,
                    "clip": clip_name,
                    "index": idx,
                    "reason": "resolved path escapes motions_root",
                    "tick": tick,
                })
                continue

            if target.is_file():
                resolved_clips.append(clip_name)
            else:
                missing_clips.append({
                    "actor": actor,
                    "clip": clip_name,
                    "expected_file": f"{clip_name}.lumina_motion.json",
                    "index": idx,
                    "tick": tick,
                })

    move_refs = (
        sorted({str(e.get("move")) for e in moves_track if isinstance(e, dict) and e.get("move")})
        if isinstance(moves_track, list)
        else []
    )

    ok = (len(schema_errors) == 0) and (len(missing_clips) == 0) and (len(unsafe_clips) == 0)
    return {
        "clip_reference_count": total_clip_refs,
        "id": clip_id,
        "missing_clips": missing_clips,
        "move_references": move_refs,
        "ok": ok,
        "rel_path": rel_path,
        "resolved_clips": sorted(set(resolved_clips)),
        "schema_errors": schema_errors,
        "unsafe_clips": unsafe_clips,
    }


def audit_clip_dependencies(
    choreo_paths: Sequence[Path],
    motions_root: Path,
    rel_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Audit one or more choreography YAMLs (or directories) against a compiled motions root."""
    if not motions_root.is_dir():
        raise ClipDependencyError(f"motions root directory not found: {motions_root}")
    files = _expand_choreographies(choreo_paths)
    results = [check_choreography_clips(f, motions_root, rel_root=rel_root) for f in files]
    results.sort(key=lambda r: (r["rel_path"], r["id"]))
    passed = sum(1 for r in results if r["ok"])
    failed = len(results) - passed
    return {
        "choreographies": results,
        "choreography_count": len(results),
        "failed_count": failed,
        "ok": failed == 0,
        "passed_count": passed,
        "schema_version": SCHEMA_VERSION,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "choreographies",
        type=Path,
        nargs="+",
        help="One or more choreography YAML files or directories containing them",
    )
    parser.add_argument(
        "--motions-root",
        type=Path,
        required=True,
        help="Directory containing compiled *.lumina_motion.json files",
    )
    parser.add_argument("--root", type=Path, default=None, help="Optional root for relative choreography paths")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    try:
        report = audit_clip_dependencies(args.choreographies, args.motions_root, rel_root=args.root)
    except ClipDependencyError as exc:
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
