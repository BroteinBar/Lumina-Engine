#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Offline QA checker for choreography `tracks.moves` dependencies, multi-stage `after`
chaining, `camera_cues`, overlaps, and duration overflows.

Read-only toward all inputs. Reuses ``lumina_compiler.schemas.load_yaml`` and
``validate_choreography``, resolves per-slot character bundles and styles
(entry style > --style slot=name > bundle lumina_rig.json style > --default-style),
supports marker-relative multi-stage `after` chaining, `from`/`to` trim, `hits`, and
`camera_cues` (including `space: viewpoint` validation), and checks for missing clips,
path escapes, missing markers, invalid stage ordering, negative starts, overlaps, and
duration overflows.

Exit codes:
  0 — all choreographies valid with zero missing moves, marker/camera errors, overlaps, or overflows
  1 — schema errors, missing/unsafe files, marker/ordering/camera errors, overlaps, or overflows
  2 — missing input paths, invalid CLI flags, or unreadable YAML
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILER_DIR = REPO_ROOT / "compiler"
if str(COMPILER_DIR) not in sys.path:
    sys.path.insert(0, str(COMPILER_DIR))

from lumina_compiler.schemas import ACTORS, CAMERA_SPACES, SLOT_RE, load_yaml, validate_choreography  # noqa: E402

SCHEMA_VERSION = 1


class MoveDependencyError(ValueError):
    """Raised on missing input paths, invalid CLI arguments, or unreadable YAML."""


def _is_safe_id(val: Any) -> bool:
    if not isinstance(val, str) or not val.strip():
        return False
    if "/" in val or "\\" in val or ".." in val or Path(val).is_absolute():
        return False
    return True


def _is_finite_vec3(v: Any) -> bool:
    if not isinstance(v, list) or len(v) != 3:
        return False
    return all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x)) for x in v)


def _is_camera_slot(v: Any) -> bool:
    return isinstance(v, str) and (v in ACTORS or bool(SLOT_RE.match(v)))


def _parse_kv_map(items: Sequence[str], flag_name: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for raw in items:
        if "=" not in raw:
            raise MoveDependencyError(f"{flag_name} expects SLOT=VALUE, got {raw!r}")
        k, v = raw.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k or not v:
            raise MoveDependencyError(f"{flag_name} expects non-empty SLOT=VALUE, got {raw!r}")
        out[k] = v
    return out


def _bundle_rig_style(bundle_dir: Path) -> Optional[str]:
    rig_path = bundle_dir / "lumina_rig.json"
    if not rig_path.is_file():
        return None
    try:
        rig = json.loads(rig_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if isinstance(rig, dict) and isinstance(rig.get("style"), str) and rig["style"].strip():
        return rig["style"].strip()
    return None


def _clip_timing(clip_path: Path) -> Tuple[int, Dict[str, float]]:
    """Return (raw_duration_ticks, markers) matching LuminaMotionClip."""
    data = json.loads(clip_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or int(data.get("schema_version", 0)) != 1:
        raise ValueError("not a schema_version 1 motion clip")
    fps = float(data.get("fps", 30.0))
    fc = int(data.get("frame_count", 0))
    if not math.isfinite(fps) or fps <= 0.0 or fc <= 0:
        raise ValueError(f"invalid fps={fps} or frame_count={fc}")
    dur = max(1, int(round(float(max(fc - 1, 1)) / fps * 60.0)))
    markers_raw = data.get("markers", {})
    markers: Dict[str, float] = {}
    if isinstance(markers_raw, dict):
        for k, v in markers_raw.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                markers[str(k)] = float(v)
    return dur, markers


def _marker_tick(
    start_tick: int,
    eff_dur: int,
    from_n: float,
    to_n: float,
    markers: Dict[str, float],
    at: Any,
) -> int:
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        return start_tick + int(at)
    key = str(at)
    if key == "start":
        return start_tick
    if key == "end":
        return start_tick + eff_dur
    norm = float(markers.get(key, markers.get("contact", 0.5)))
    span = max(to_n - from_n, 1e-6)
    clamped = min(max(norm, from_n), to_n)
    return start_tick + int(round(((clamped - from_n) / span) * float(eff_dur)))


def _resolve_slot(raw_actor: str, spec: Dict[str, Any]) -> str:
    if raw_actor == "caster":
        return str(spec.get("caster", "left_0"))
    if raw_actor == "target":
        return str(spec.get("target", "right_0"))
    return raw_actor


def _expand_choreographies(paths: Sequence[Path]) -> List[Path]:
    files: List[Path] = []
    for p in paths:
        if not p.exists():
            raise MoveDependencyError(f"choreography path does not exist: {p}")
        if p.is_dir():
            found = sorted(list(p.glob("*.yaml")) + list(p.glob("*.yml")))
            if not found:
                raise MoveDependencyError(f"directory contains no choreography YAML files: {p}")
            files.extend(found)
        elif p.is_file():
            files.append(p)
        else:
            raise MoveDependencyError(f"unsupported choreography path: {p}")
    return files


def check_choreography_moves(
    choreo_path: Path,
    *,
    slot_bundles: Optional[Dict[str, Path]] = None,
    default_bundle: Optional[Path] = None,
    slot_styles: Optional[Dict[str, str]] = None,
    default_style: Optional[str] = None,
    rel_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate one choreography's `tracks.moves` for missing files, `after`, `camera_cues`,
    overlaps, and overflows."""
    slot_bundles = slot_bundles or {}
    slot_styles = slot_styles or {}
    if not choreo_path.is_file():
        raise MoveDependencyError(f"choreography file not found: {choreo_path}")
    try:
        raw = load_yaml(str(choreo_path))
    except (OSError, yaml.YAMLError, UnicodeDecodeError, ValueError) as exc:
        raise MoveDependencyError(f"{choreo_path.name}: failed to parse YAML: {exc}") from exc

    rel_path = (
        choreo_path.resolve().relative_to(rel_root.resolve()).as_posix()
        if rel_root is not None
        else choreo_path.name
    )
    schema_errors = validate_choreography(raw, name=choreo_path.name, path=str(choreo_path))

    spec = raw if isinstance(raw, dict) else {}
    choreo_id = str(spec.get("id", choreo_path.stem))
    spec_dur = spec.get("duration_ticks")
    spec_dur_int = int(spec_dur) if isinstance(spec_dur, int) and not isinstance(spec_dur, bool) else None
    moves_track = (spec.get("tracks") or {}).get("moves") if isinstance(spec.get("tracks"), dict) else []

    resolved_moves: List[Dict[str, Any]] = []
    missing_moves: List[Dict[str, Any]] = []
    unsafe_refs: List[Dict[str, Any]] = []
    malformed_clips: List[Dict[str, Any]] = []
    ordering_errors: List[Dict[str, Any]] = []
    missing_markers: List[Dict[str, Any]] = []
    camera_cue_errors: List[Dict[str, Any]] = []
    negative_starts: List[Dict[str, Any]] = []
    duration_overflows: List[Dict[str, Any]] = []
    overlaps: List[Dict[str, Any]] = []

    last_stage_by_slot: Dict[str, Dict[str, Any]] = {}
    stage_by_id: Dict[str, Dict[str, Any]] = {}

    if isinstance(moves_track, list):
        for idx, e in enumerate(moves_track):
            if not isinstance(e, dict):
                continue
            raw_actor = str(e.get("actor", "caster"))
            slot = _resolve_slot(raw_actor, spec)
            tick = int(e.get("t", 0)) if isinstance(e.get("t"), int) and not isinstance(e.get("t"), bool) else 0
            move_id = e.get("move")
            align = str(e.get("align", "start"))

            bdir = slot_bundles.get(slot) or slot_bundles.get(raw_actor) or default_bundle
            if bdir is None:
                missing_moves.append({
                    "actor": raw_actor,
                    "expected_file": None,
                    "index": idx,
                    "move": move_id,
                    "reason": f"no bundle configured for slot {slot!r}",
                    "slot": slot,
                    "style": e.get("style"),
                    "tick": tick,
                })
                continue

            style = (
                e.get("style")
                or slot_styles.get(slot)
                or slot_styles.get(raw_actor)
                or _bundle_rig_style(bdir)
                or default_style
            )

            if not _is_safe_id(move_id) or not _is_safe_id(style):
                unsafe_refs.append({
                    "actor": raw_actor,
                    "index": idx,
                    "move": move_id,
                    "reason": "missing or unsafe move/style identifier",
                    "slot": slot,
                    "style": style,
                    "tick": tick,
                })
                continue

            moves_dir = (bdir / "moves").resolve()
            fname = f"{move_id}__{style}.lumina_motion.json"
            cand = (moves_dir / fname).resolve()
            try:
                cand.relative_to(moves_dir)
            except ValueError:
                unsafe_refs.append({
                    "actor": raw_actor,
                    "index": idx,
                    "move": move_id,
                    "reason": "resolved move path escapes bundle moves directory",
                    "slot": slot,
                    "style": style,
                    "tick": tick,
                })
                continue

            if not cand.is_file():
                missing_moves.append({
                    "actor": raw_actor,
                    "expected_file": f"moves/{fname}",
                    "index": idx,
                    "move": move_id,
                    "reason": "compiled move clip not found",
                    "slot": slot,
                    "style": style,
                    "tick": tick,
                })
                continue

            try:
                raw_dur, markers = _clip_timing(cand)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                malformed_clips.append({
                    "actor": raw_actor,
                    "file": f"moves/{fname}",
                    "index": idx,
                    "move": move_id,
                    "reason": str(exc),
                    "slot": slot,
                    "style": style,
                })
                continue

            from_n = float(e.get("from", 0.0))
            to_n = float(e.get("to", 1.0))
            if not (0.0 <= from_n < to_n <= 1.0):
                ordering_errors.append({
                    "index": idx,
                    "move": move_id,
                    "reason": f"invalid trim range from={from_n} >= to={to_n}",
                    "slot": slot,
                })
                continue
            dur = max(1, int(round(float(raw_dur) * (to_n - from_n))))
            contact_off = _marker_tick(0, dur, from_n, to_n, markers, "contact")

            # Resolve start tick: `after` chaining or absolute `t`
            if "after" in e:
                ref = e.get("after")
                if not isinstance(ref, str) or not ref.strip():
                    ordering_errors.append({
                        "index": idx,
                        "move": move_id,
                        "reason": f"invalid 'after' reference: {ref!r}",
                        "slot": slot,
                    })
                    continue
                prior = last_stage_by_slot.get(slot) if ref == "previous" else stage_by_id.get(ref)
                if prior is None:
                    ordering_errors.append({
                        "after": ref,
                        "index": idx,
                        "move": move_id,
                        "reason": f"unknown or out-of-order prior stage {ref!r}",
                        "slot": slot,
                    })
                    continue
                anchor = str(e.get("anchor_marker", "end"))
                if anchor not in ("start", "end") and anchor not in prior["markers"]:
                    missing_markers.append({
                        "context": "anchor_marker",
                        "index": idx,
                        "marker": anchor,
                        "move": move_id,
                        "prior_move": prior["move"],
                        "slot": slot,
                    })
                    continue
                gap = e.get("gap_ticks", 0)
                if isinstance(gap, bool) or not isinstance(gap, int):
                    ordering_errors.append({
                        "index": idx,
                        "move": move_id,
                        "reason": f"gap_ticks must be an integer, got {gap!r}",
                        "slot": slot,
                    })
                    continue
                start = (
                    _marker_tick(
                        prior["start_tick"],
                        prior["duration_ticks"],
                        prior["from"],
                        prior["to"],
                        prior["markers"],
                        anchor,
                    )
                    + gap
                )
            else:
                start = tick - (contact_off if align == "contact" else 0)

            end = start + dur

            # Validate `hits` marker references
            hit_ticks: List[int] = []
            hit_specs: List[Dict[str, Any]] = []
            if isinstance(e.get("hit"), dict):
                hit_specs.append(e["hit"])
            if isinstance(e.get("hits"), list):
                hit_specs.extend(h for h in e["hits"] if isinstance(h, dict))
            for hi, h in enumerate(hit_specs):
                hat = h.get("at", "contact")
                if isinstance(hat, str) and hat not in ("start", "end") and hat not in markers:
                    missing_markers.append({
                        "context": f"hits[{hi}].at",
                        "index": idx,
                        "marker": hat,
                        "move": move_id,
                        "slot": slot,
                    })
                else:
                    hit_ticks.append(_marker_tick(start, dur, from_n, to_n, markers, hat))

            # Validate & resolve `camera_cues`
            resolved_cams: List[Dict[str, Any]] = []
            cam_cues = e.get("camera_cues")
            if cam_cues is not None:
                if not isinstance(cam_cues, list):
                    camera_cue_errors.append({
                        "index": idx,
                        "move": move_id,
                        "reason": "camera_cues must be a list",
                        "slot": slot,
                    })
                else:
                    for ci, cc in enumerate(cam_cues):
                        if not isinstance(cc, dict):
                            camera_cue_errors.append({
                                "cue_index": ci,
                                "index": idx,
                                "move": move_id,
                                "reason": "camera_cues entry must be a mapping",
                                "slot": slot,
                            })
                            continue
                        cat = cc.get("at", "contact")
                        if isinstance(cat, str) and cat not in ("start", "end") and cat not in markers:
                            missing_markers.append({
                                "context": f"camera_cues[{ci}].at",
                                "index": idx,
                                "marker": cat,
                                "move": move_id,
                                "slot": slot,
                            })
                            continue
                        coff = cc.get("offset_ticks", 0)
                        if isinstance(coff, bool) or not isinstance(coff, int):
                            camera_cue_errors.append({
                                "cue_index": ci,
                                "index": idx,
                                "move": move_id,
                                "reason": f"offset_ticks must be an integer, got {coff!r}",
                                "slot": slot,
                            })
                            continue
                        ctick = max(0, _marker_tick(start, dur, from_n, to_n, markers, cat) + coff)
                        space = cc.get("space")
                        if space is not None and space not in CAMERA_SPACES:
                            camera_cue_errors.append({
                                "cue_index": ci,
                                "index": idx,
                                "move": move_id,
                                "reason": f"unknown camera space {space!r}",
                                "slot": slot,
                            })
                        if space == "viewpoint":
                            if not _is_finite_vec3(cc.get("eye")) or not _is_finite_vec3(cc.get("aim")):
                                camera_cue_errors.append({
                                    "cue_index": ci,
                                    "index": idx,
                                    "move": move_id,
                                    "reason": "viewpoint camera_cue requires finite [x,y,z] eye and aim",
                                    "slot": slot,
                                })
                            elif cc.get("eye_slot") == cc.get("aim_slot"):
                                ex, ey, ez = [float(x) for x in cc["eye"]]
                                ax, ay, az = [float(x) for x in cc["aim"]]
                                if (ex - ax) ** 2 + (ey - ay) ** 2 + (ez - az) ** 2 < 1e-8:
                                    camera_cue_errors.append({
                                        "cue_index": ci,
                                        "index": idx,
                                        "move": move_id,
                                        "reason": "degenerate viewpoint camera_cue (eye and aim coincide)",
                                        "slot": slot,
                                    })
                        for sk in ("eye_slot", "aim_slot"):
                            if cc.get(sk) is not None and not _is_camera_slot(cc[sk]):
                                camera_cue_errors.append({
                                    "cue_index": ci,
                                    "index": idx,
                                    "move": move_id,
                                    "reason": f"invalid {sk} {cc[sk]!r}",
                                    "slot": slot,
                                })
                        if spec_dur_int is not None and ctick > spec_dur_int:
                            camera_cue_errors.append({
                                "cue_index": ci,
                                "index": idx,
                                "move": move_id,
                                "reason": f"camera_cue tick {ctick} exceeds duration_ticks ({spec_dur_int})",
                                "slot": slot,
                            })
                        resolved_cams.append({"at": cat, "offset_ticks": coff, "space": space, "tick": ctick})

            rec = {
                "actor": raw_actor,
                "align": align,
                "contact_tick": start + contact_off,
                "duration_ticks": dur,
                "end_tick": end,
                "file": f"moves/{fname}",
                "from": from_n,
                "hit_ticks": hit_ticks,
                "index": idx,
                "markers": markers,
                "move": move_id,
                "resolved_camera_cues": resolved_cams,
                "slot": slot,
                "stage_id": e.get("stage_id"),
                "start_tick": start,
                "style": style,
                "tick": tick,
                "to": to_n,
            }
            resolved_moves.append(rec)
            last_stage_by_slot[slot] = rec
            if e.get("stage_id"):
                stage_by_id[str(e["stage_id"])] = rec

            if start < 0:
                negative_starts.append({
                    "actor": raw_actor,
                    "contact_offset_ticks": contact_off,
                    "index": idx,
                    "move": move_id,
                    "slot": slot,
                    "start_tick": start,
                    "style": style,
                    "tick": tick,
                })

            if spec_dur_int is not None and end > spec_dur_int:
                duration_overflows.append({
                    "actor": raw_actor,
                    "choreography_duration_ticks": spec_dur_int,
                    "end_tick": end,
                    "index": idx,
                    "move": move_id,
                    "overflow_ticks": end - spec_dur_int,
                    "slot": slot,
                    "start_tick": start,
                    "style": style,
                })

    # Detect per-slot overlaps across resolved moves
    by_slot: Dict[str, List[Dict[str, Any]]] = {}
    for m in resolved_moves:
        by_slot.setdefault(m["slot"], []).append(m)
    for slot, items in sorted(by_slot.items()):
        items.sort(key=lambda x: (x["start_tick"], x["end_tick"], x["index"]))
        for i in range(len(items) - 1):
            a, b = items[i], items[i + 1]
            if b["start_tick"] < a["end_tick"]:
                overlaps.append({
                    "first_end_tick": a["end_tick"],
                    "first_move": a["move"],
                    "first_start_tick": a["start_tick"],
                    "overlap_ticks": a["end_tick"] - b["start_tick"],
                    "second_end_tick": b["end_tick"],
                    "second_move": b["move"],
                    "second_start_tick": b["start_tick"],
                    "slot": slot,
                })

    ok = not (
        schema_errors
        or missing_moves
        or unsafe_refs
        or malformed_clips
        or ordering_errors
        or missing_markers
        or camera_cue_errors
        or negative_starts
        or duration_overflows
        or overlaps
    )
    return {
        "camera_cue_errors": camera_cue_errors,
        "choreography_duration_ticks": spec_dur_int,
        "duration_overflows": duration_overflows,
        "id": choreo_id,
        "malformed_clips": malformed_clips,
        "missing_markers": missing_markers,
        "missing_moves": missing_moves,
        "move_count": len(moves_track) if isinstance(moves_track, list) else 0,
        "negative_starts": negative_starts,
        "ok": ok,
        "ordering_errors": ordering_errors,
        "overlaps": overlaps,
        "rel_path": rel_path,
        "resolved_moves": resolved_moves,
        "schema_errors": schema_errors,
        "unsafe_refs": unsafe_refs,
    }


def audit_move_dependencies(
    choreo_paths: Sequence[Path],
    *,
    slot_bundles: Optional[Dict[str, Path]] = None,
    default_bundle: Optional[Path] = None,
    slot_styles: Optional[Dict[str, str]] = None,
    default_style: Optional[str] = None,
    rel_root: Optional[Path] = None,
) -> Dict[str, Any]:
    slot_bundles = slot_bundles or {}
    slot_styles = slot_styles or {}
    for s, p in slot_bundles.items():
        if not p.is_dir():
            raise MoveDependencyError(f"bundle directory for slot {s!r} not found: {p}")
    if default_bundle is not None and not default_bundle.is_dir():
        raise MoveDependencyError(f"default bundle directory not found: {default_bundle}")

    files = _expand_choreographies(choreo_paths)
    results = [
        check_choreography_moves(
            f,
            slot_bundles=slot_bundles,
            default_bundle=default_bundle,
            slot_styles=slot_styles,
            default_style=default_style,
            rel_root=rel_root,
        )
        for f in files
    ]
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
    parser.add_argument("choreographies", type=Path, nargs="+", help="Choreography YAML file(s) or directories")
    parser.add_argument(
        "--bundle",
        action="append",
        default=[],
        help="Per-slot character bundle mapping SLOT=PATH (repeatable, e.g. --bundle left_1=/path/to/char)",
    )
    parser.add_argument(
        "--default-bundle",
        type=Path,
        default=None,
        help="Fallback compiled character bundle directory for slots without --bundle",
    )
    parser.add_argument(
        "--style",
        action="append",
        default=[],
        help="Per-slot style override SLOT=STYLE (repeatable, e.g. --style left_1=heavy_deliberate)",
    )
    parser.add_argument(
        "--default-style",
        default=None,
        help="Fallback style ID when neither entry, --style, nor lumina_rig.json specifies one",
    )
    parser.add_argument("--root", type=Path, default=None, help="Optional root for relative choreography paths")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    try:
        sb_str = _parse_kv_map(args.bundle, "--bundle")
        slot_bundles = {k: Path(v) for k, v in sb_str.items()}
        slot_styles = _parse_kv_map(args.style, "--style")
        report = audit_move_dependencies(
            args.choreographies,
            slot_bundles=slot_bundles,
            default_bundle=args.default_bundle,
            slot_styles=slot_styles,
            default_style=args.default_style,
            rel_root=args.root,
        )
    except MoveDependencyError as exc:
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
