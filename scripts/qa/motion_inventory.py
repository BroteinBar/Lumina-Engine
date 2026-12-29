#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Deterministic JSON inventory and validator for compiled `.lumina_motion.json` clips.

Read-only toward all inputs. Summarizes duration, tracked bones, and key counts, and
detects invalid timing (`fps`, `frame_count`, `frames_used`, optional `times`),
malformed transforms (wrong arity, non-numeric values, non-unit quaternions), and
nonfinite values (`NaN`, `Inf`).

Exit codes:
  0 — all motion files are valid
  1 — one or more motion files have schema/timing/transform validation issues
  2 — missing input path, unreadable file, or non-JSON file
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "compiler"))
from lumina_compiler.motion_gen.provenance import ADVICE, origin  # noqa: E402

SCHEMA_VERSION = 1
QUAT_NORM_TOL = 0.05


class MotionInventoryError(ValueError):
    """Raised on missing input paths or unreadable/non-JSON inputs."""


def _is_real_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _expand_inputs(paths: Sequence[Path]) -> List[Path]:
    files: List[Path] = []
    for p in paths:
        if not p.exists():
            raise MotionInventoryError(f"input path does not exist: {p}")
        if p.is_dir():
            found = sorted(p.glob("*.lumina_motion.json"))
            if not found:
                raise MotionInventoryError(f"directory contains no *.lumina_motion.json files: {p}")
            files.extend(found)
        elif p.is_file():
            files.append(p)
        else:
            raise MotionInventoryError(f"unsupported input path: {p}")
    return files


def _check_vector(
    vec: Any,
    expected_len: int,
    label: str,
    issues: List[str],
    check_unit_quat: bool = False,
) -> bool:
    if not isinstance(vec, list) or len(vec) != expected_len:
        issues.append(f"{label}: expected {expected_len}-element list, got {type(vec).__name__}"
                      + (f" len={len(vec)}" if isinstance(vec, list) else ""))
        return False
    nums: List[float] = []
    for ci, comp in enumerate(vec):
        if not _is_real_number(comp):
            issues.append(f"{label}[{ci}]: non-numeric value {comp!r}")
            return False
        fval = float(comp)
        if not math.isfinite(fval):
            issues.append(f"{label}[{ci}]: nonfinite value {comp!r}")
            return False
        nums.append(fval)
    if check_unit_quat:
        norm = math.sqrt(sum(c * c for c in nums))
        if not math.isfinite(norm) or abs(norm - 1.0) > QUAT_NORM_TOL:
            issues.append(f"{label}: non-unit quaternion (norm={norm:.4f})")
            return False
    return True


def inspect_motion_file(path: Path, rel_root: Optional[Path] = None) -> Dict[str, Any]:
    """Read and validate one compiled `.lumina_motion.json` file."""
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MotionInventoryError(f"{path.name}: failed to parse JSON: {exc}") from exc

    if rel_root is not None:
        try:
            rel_path = path.resolve().relative_to(rel_root.resolve()).as_posix()
        except ValueError as exc:
            raise MotionInventoryError(f"{path} is not under --root {rel_root}") from exc
    else:
        rel_path = path.name

    issues: List[str] = []
    if not isinstance(data, dict):
        return {
            "duration_sec": None,
            "fps": None,
            "frame_count": None,
            "has_contacts": False,
            "id": path.stem,
            "issues": ["root JSON value must be an object"],
            "rel_path": rel_path,
            "root_keys": 0,
            "schema_version": None,
            "total_bone_keys": 0,
            "tracked_bone_count": 0,
            "tracked_bones": [],
            "valid": False,
        }

    clip_id = str(data.get("id", path.stem))
    schema_ver = data.get("schema_version")
    if schema_ver != SCHEMA_VERSION:
        issues.append(f"unsupported schema_version={schema_ver!r} (expected {SCHEMA_VERSION})")

    # Timing validation: fps, frame_count, frames_used, optional times
    fps_raw = data.get("fps")
    fps: Optional[float] = None
    if not _is_real_number(fps_raw) or not math.isfinite(float(fps_raw)) or float(fps_raw) <= 0.0:
        issues.append(f"invalid fps: {fps_raw!r} (must be finite > 0)")
    else:
        fps = float(fps_raw)

    fc_raw = data.get("frame_count")
    frame_count: Optional[int] = None
    if isinstance(fc_raw, bool) or not isinstance(fc_raw, int) or fc_raw <= 0:
        issues.append(f"invalid frame_count: {fc_raw!r} (must be integer > 0)")
    else:
        frame_count = fc_raw

    frames_used = data.get("frames_used")
    if frames_used is not None:
        if (
            not isinstance(frames_used, list)
            or len(frames_used) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in frames_used)
            or frames_used[0] < 0
            or frames_used[1] < frames_used[0]
        ):
            issues.append(f"invalid frames_used: {frames_used!r}")

    # Optional explicit times array
    times = data.get("times")
    duration_sec: Optional[float] = None
    if times is not None:
        if not isinstance(times, list) or len(times) == 0:
            issues.append("invalid times: must be a non-empty list")
        else:
            prev_t: Optional[float] = None
            times_ok = True
            for ti, tv in enumerate(times):
                if not _is_real_number(tv) or not math.isfinite(float(tv)):
                    issues.append(f"times[{ti}]: nonfinite or non-numeric time {tv!r}")
                    times_ok = False
                    break
                ft = float(tv)
                if ft < 0.0:
                    issues.append(f"times[{ti}]: negative time {ft}")
                    times_ok = False
                    break
                if prev_t is not None and ft <= prev_t:
                    issues.append(f"times[{ti}]: non-increasing time {ft} <= {prev_t}")
                    times_ok = False
                    break
                prev_t = ft
            if frame_count is not None and len(times) != frame_count:
                issues.append(f"times length {len(times)} != frame_count {frame_count}")
            if times_ok:
                duration_sec = round(float(times[-1]) - float(times[0]), 6)
    elif fps is not None and frame_count is not None:
        duration_sec = round((frame_count - 1) / fps, 6) if frame_count > 1 else 0.0

    # Optional hip_height
    if "hip_height" in data and data["hip_height"] is not None:
        hh = data["hip_height"]
        if not _is_real_number(hh) or not math.isfinite(float(hh)) or float(hh) < 0.0:
            issues.append(f"invalid hip_height: {hh!r}")

    # Bones tracks (quaternions [x, y, z, w])
    bones = data.get("bones")
    tracked_bones: List[str] = []
    total_bone_keys = 0
    if not isinstance(bones, dict) or len(bones) == 0:
        issues.append("missing or empty 'bones' track dictionary")
    else:
        for bname in sorted(bones.keys()):
            track = bones[bname]
            tracked_bones.append(str(bname))
            if not isinstance(track, list):
                issues.append(f"bones[{bname!r}]: track must be a list")
                continue
            total_bone_keys += len(track)
            if frame_count is not None and len(track) != frame_count:
                issues.append(f"bones[{bname!r}]: key count {len(track)} != frame_count {frame_count}")
            bad_in_track = 0
            for ki, key in enumerate(track):
                if not _check_vector(key, 4, f"bones[{bname!r}][{ki}]", issues, check_unit_quat=True):
                    bad_in_track += 1
                    if bad_in_track >= 3:
                        issues.append(f"bones[{bname!r}]: further malformed keys omitted")
                        break

    # Root translation track ([x, y, z])
    root_keys = 0
    if "root" in data and data["root"] is not None:
        root_track = data["root"]
        if not isinstance(root_track, list):
            issues.append("root: track must be a list")
        else:
            root_keys = len(root_track)
            if frame_count is not None and len(root_track) != frame_count:
                issues.append(f"root: key count {len(root_track)} != frame_count {frame_count}")
            bad_root = 0
            for ki, key in enumerate(root_track):
                if not _check_vector(key, 3, f"root[{ki}]", issues, check_unit_quat=False):
                    bad_root += 1
                    if bad_root >= 3:
                        issues.append("root: further malformed keys omitted")
                        break

    # Contacts check (optional)
    has_contacts = False
    if "contacts" in data and data["contacts"] is not None:
        contacts = data["contacts"]
        if not isinstance(contacts, dict):
            issues.append("contacts: must be an object")
        else:
            has_contacts = True
            for side in sorted(contacts.keys()):
                arr = contacts[side]
                if not isinstance(arr, list):
                    issues.append(f"contacts[{side!r}]: must be a list")
                elif frame_count is not None and len(arr) != frame_count:
                    issues.append(f"contacts[{side!r}]: length {len(arr)} != frame_count {frame_count}")

    return {
        "duration_sec": duration_sec,
        "fps": fps,
        "frame_count": frame_count,
        "has_contacts": has_contacts,
        "id": clip_id,
        "issues": issues,
        "origin": origin(data),
        "rel_path": rel_path,
        "root_keys": root_keys,
        "schema_version": schema_ver,
        "total_bone_keys": total_bone_keys,
        "tracked_bone_count": len(tracked_bones),
        "tracked_bones": tracked_bones,
        "valid": len(issues) == 0,
    }


def build_motion_inventory(paths: Sequence[Path], rel_root: Optional[Path] = None) -> Dict[str, Any]:
    """Inventory and validate one or more compiled motion files or directories."""
    files = _expand_inputs(paths)
    entries = [inspect_motion_file(f, rel_root=rel_root) for f in files]
    entries.sort(key=lambda e: (e["rel_path"], e["id"]))
    valid_count = sum(1 for e in entries if e["valid"])
    invalid_count = len(entries) - valid_count
    return {
        "invalid_count": invalid_count,
        "motion_count": len(entries),
        "motions": entries,
        "ok": invalid_count == 0,
        "schema_version": SCHEMA_VERSION,
        "valid_count": valid_count,
    }


def origin_failures(payload: Dict[str, Any]) -> List[str]:
    """One line per clip that did not come from the move generator or a licensed recording."""
    return [f"{m['rel_path']}: {ADVICE[m['origin']]}" for m in payload["motions"] if m.get("origin") in ADVICE]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "inputs",
        type=Path,
        nargs="+",
        help="One or more .lumina_motion.json files or directories containing them",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Optional root directory for relative motion paths",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output path for deterministic JSON inventory",
    )
    parser.add_argument(
        "--require-generated",
        action="store_true",
        help="Also fail on clips written or edited by hand (no matching generate-moves stamp and no hand_authored reason)",
    )
    args = parser.parse_args(argv)

    try:
        payload = build_motion_inventory(args.inputs, rel_root=args.root)
    except MotionInventoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    by_hand = origin_failures(payload) if args.require_generated else []
    for line in by_hand:
        print(line, file=sys.stderr)
    return 0 if payload["ok"] and not by_hand else 1


if __name__ == "__main__":
    raise SystemExit(main())
