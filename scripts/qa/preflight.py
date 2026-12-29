#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Aggregate read-only QA preflight checks for a compiled character bundle and optional
motion/choreography inputs in one pass.

Directly calls existing queue modules (no duplicated check logic, no shell subprocesses):
- bundle_inventory.inventory_bundle
- rig_links.check_rig_links
- texture_links.check_texture_links
- motion_inventory.build_motion_inventory (when --motions-root is supplied)
- clip_dependencies.audit_clip_dependencies (when --choreography is supplied)

Exit codes:
  0 — all executed checks passed
  1 — one or more checks failed (all failures reported in one pass)
  2 — invalid CLI arguments or missing top-level input paths
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

QA_DIR = Path(__file__).resolve().parent
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

from bundle_inventory import BundleInventoryError, inventory_bundle  # noqa: E402
from clip_dependencies import ClipDependencyError, audit_clip_dependencies  # noqa: E402
from motion_inventory import MotionInventoryError, build_motion_inventory, origin_failures  # noqa: E402
from rig_links import RigLinksError, check_rig_links  # noqa: E402
from texture_links import TextureLinksError, check_texture_links  # noqa: E402

SCHEMA_VERSION = 1


class PreflightUsageError(ValueError):
    """Raised on invalid CLI argument combinations or missing top-level paths."""


def run_preflight(
    bundle_dir: Path,
    *,
    motions_root: Optional[Path] = None,
    choreographies: Sequence[Path] = (),
    rel_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run all applicable QA checks in one pass and return a stable JSON dictionary."""
    if not bundle_dir.exists() or not bundle_dir.is_dir():
        raise PreflightUsageError(f"bundle directory not found: {bundle_dir}")
    if choreographies and motions_root is None:
        raise PreflightUsageError("--motions-root is required when --choreography is provided")
    if motions_root is not None and not motions_root.is_dir():
        raise PreflightUsageError(f"motions root directory not found: {motions_root}")
    for cp in choreographies:
        if not cp.exists():
            raise PreflightUsageError(f"choreography path not found: {cp}")

    bundle_id = (
        bundle_dir.resolve().relative_to(rel_root.resolve()).as_posix()
        if rel_root is not None
        else bundle_dir.name
    )

    checks: Dict[str, Any] = {}
    failures: List[str] = []

    # 1. Bundle inventory
    try:
        inv = inventory_bundle(bundle_dir, rel_root=rel_root)
        checks["bundle_inventory"] = {"error": None, "ok": True, "result": inv, "status": "pass"}
    except BundleInventoryError as exc:
        msg = str(exc)
        checks["bundle_inventory"] = {"error": msg, "ok": False, "result": None, "status": "error"}
        failures.append(f"bundle_inventory: {msg}")

    # 2. Rig links
    try:
        rig_res = check_rig_links(bundle_dir, rel_root=rel_root)
        rig_ok = bool(rig_res["ok"])
        checks["rig_links"] = {
            "error": None,
            "ok": rig_ok,
            "result": rig_res,
            "status": "pass" if rig_ok else "fail",
        }
        for err in rig_res.get("errors", []):
            failures.append(f"rig_links: {err}")
    except RigLinksError as exc:
        msg = str(exc)
        checks["rig_links"] = {"error": msg, "ok": False, "result": None, "status": "error"}
        failures.append(f"rig_links: {msg}")

    # 3. Texture links
    try:
        tex_res = check_texture_links(bundle_dir, rel_root=rel_root)
        tex_ok = bool(tex_res["ok"])
        checks["texture_links"] = {
            "error": None,
            "ok": tex_ok,
            "result": tex_res,
            "status": "pass" if tex_ok else "fail",
        }
        for err in tex_res.get("errors", []):
            failures.append(f"texture_links: {err}")
    except TextureLinksError as exc:
        msg = str(exc)
        checks["texture_links"] = {"error": msg, "ok": False, "result": None, "status": "error"}
        failures.append(f"texture_links: {msg}")

    # 4. Optional motion inventory
    if motions_root is not None:
        try:
            mot_res = build_motion_inventory([motions_root], rel_root=motions_root)
            mot_ok = bool(mot_res["ok"])
            checks["motion_inventory"] = {
                "error": None,
                "ok": mot_ok,
                "result": mot_res,
                "status": "pass" if mot_ok else "fail",
            }
            for m in mot_res.get("motions", []):
                if not m.get("valid", False):
                    for issue in m.get("issues", []):
                        failures.append(f"motion_inventory[{m['rel_path']}]: {issue}")
        except MotionInventoryError as exc:
            msg = str(exc)
            checks["motion_inventory"] = {"error": msg, "ok": False, "result": None, "status": "error"}
            failures.append(f"motion_inventory: {msg}")

    # 4b. The bundle's own clips: valid, and made by the move generator rather than by a script of their own
    own = bundle_dir / "moves"
    if own.is_dir() and any(own.glob("*.lumina_motion.json")):
        try:
            own_res = build_motion_inventory([own], rel_root=own)
            lines = [f"{m['rel_path']}: {issue}" for m in own_res["motions"] for issue in m["issues"]] + origin_failures(own_res)
            checks["bundle_moves"] = {"error": None, "ok": not lines, "result": own_res, "status": "fail" if lines else "pass"}
            failures.extend(f"bundle_moves: {line}" for line in lines)
        except MotionInventoryError as exc:
            checks["bundle_moves"] = {"error": str(exc), "ok": False, "result": None, "status": "error"}
            failures.append(f"bundle_moves: {exc}")

    # 5. Optional choreography clip dependencies
    if choreographies and motions_root is not None:
        try:
            clip_res = audit_clip_dependencies(choreographies, motions_root)
            clip_ok = bool(clip_res["ok"])
            checks["clip_dependencies"] = {
                "error": None,
                "ok": clip_ok,
                "result": clip_res,
                "status": "pass" if clip_ok else "fail",
            }
            for c in clip_res.get("choreographies", []):
                if not c.get("ok", False):
                    for err in c.get("schema_errors", []):
                        failures.append(f"clip_dependencies[{c['rel_path']}]: {err}")
                    for miss in c.get("missing_clips", []):
                        failures.append(
                            f"clip_dependencies[{c['rel_path']}]: missing clip {miss['clip']!r} "
                            f"(actor={miss['actor']}, tick={miss['tick']})"
                        )
                    for uns in c.get("unsafe_clips", []):
                        failures.append(
                            f"clip_dependencies[{c['rel_path']}]: unsafe clip {uns['clip']!r} "
                            f"(actor={uns['actor']}, tick={uns['tick']})"
                        )
        except ClipDependencyError as exc:
            msg = str(exc)
            checks["clip_dependencies"] = {"error": msg, "ok": False, "result": None, "status": "error"}
            failures.append(f"clip_dependencies: {msg}")

    checks_run = sorted(checks.keys())
    checks_passed = sum(1 for c in checks.values() if c["ok"])
    checks_failed = len(checks_run) - checks_passed

    return {
        "bundle_id": bundle_id,
        "checks": checks,
        "checks_failed": checks_failed,
        "checks_passed": checks_passed,
        "checks_run": checks_run,
        "failure_count": len(failures),
        "failures": failures,
        "ok": len(failures) == 0,
        "schema_version": SCHEMA_VERSION,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="Compiled character bundle directory")
    parser.add_argument(
        "--motions-root",
        type=Path,
        default=None,
        help="Optional directory containing compiled *.lumina_motion.json files",
    )
    parser.add_argument(
        "--choreography",
        type=Path,
        action="append",
        default=[],
        help="Optional choreography YAML file or directory (may be repeated; requires --motions-root)",
    )
    parser.add_argument("--root", type=Path, default=None, help="Optional root for relative bundle ID")
    parser.add_argument("--out", type=Path, default=None, help="Optional output path for stable JSON report")
    args = parser.parse_args(argv)

    try:
        report = run_preflight(
            args.bundle,
            motions_root=args.motions_root,
            choreographies=args.choreography,
            rel_root=args.root,
        )
    except PreflightUsageError as exc:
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
