#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Read-only preflight audit for any skinned glTF/GLB monster or creature rig.

Inspects skeleton structure, inferred archetype/locomotion, scale class, materials
(metallic/emissive/alpha), mesh counts, and compatible starter moves without modifying inputs.

Exit codes:
  0 — valid skinned creature rig
  1 — blocking rig/mesh issues found (e.g. unskinned, 0 joints, invalid hints)
  2 — missing/unreadable input or bad CLI usage
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILER_ROOT = REPO_ROOT / "compiler"
if str(COMPILER_ROOT) not in sys.path:
    sys.path.insert(0, str(COMPILER_ROOT))

from lumina_compiler.gltf_io import Gltf, GltfError  # noqa: E402
from lumina_compiler.motion_gen.body_plan import BodyPlan, generic_plan  # noqa: E402
from lumina_compiler.motion_gen.moves import load_move  # noqa: E402
from lumina_compiler.motion_gen.skeleton import generic_from_gltf  # noqa: E402

SCHEMA_VERSION = 1


class CreaturePreflightError(ValueError):
    """Raised when input files cannot be read or parsed."""


def _scale_class(hip_height: float) -> str:
    if hip_height < 0.78:
        return "small"
    if hip_height <= 1.08:
        return "standard"
    if hip_height <= 1.55:
        return "heavy"
    return "colossal"


def _move_compatible(move: Dict[str, Any], plan: BodyPlan) -> bool:
    striker = str(move.get("striker", "weapon"))
    if striker in ("weapon", "hand", "hand_l", "hand_r", "foot", "foot_l", "foot_r"):
        return False
    if striker == "none":
        # Skip humanoid-only knockdown/death when a creature-specific or orbit check applies
        has_orbit = any("orbit" in (ph.get("keys") or {}) for ph in (move.get("phases") or []))
        if has_orbit and not plan.orbit_bones:
            return False
        return True
    if striker == "head":
        return True
    if striker == "wing":
        return any(l.role == "wing" for l in plan.limbs.values())
    if striker == "tail":
        return bool(plan.tails)
    if striker in plan.limbs:
        return True
    return False


def inspect_creature(
    glb_path: Path,
    *,
    hints_path: Optional[Path] = None,
    hip_height: float = 0.6,
    moves_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    if not glb_path.is_file():
        raise CreaturePreflightError(f"creature glTF/GLB not found: {glb_path}")
    hints: Optional[Dict[str, Any]] = None
    if hints_path is not None:
        if not hints_path.is_file():
            raise CreaturePreflightError(f"hints file not found: {hints_path}")
        try:
            hints = yaml.safe_load(hints_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise CreaturePreflightError(f"failed to parse hints YAML: {exc}") from exc
        if not isinstance(hints, dict):
            raise CreaturePreflightError("hints YAML root must be a mapping")

    errors: List[str] = []
    warnings: List[str] = []
    try:
        g = Gltf.load(str(glb_path))
    except (OSError, GltfError, ValueError) as exc:
        raise CreaturePreflightError(f"failed to load glTF/GLB: {exc}") from exc

    doc = g.doc
    skins = doc.get("skins") or []
    meshes = doc.get("meshes") or []
    primitive_count = sum(len(m.get("primitives") or []) for m in meshes)
    if not skins:
        errors.append("no glTF skins found (creature must be skinned)")
    if not meshes or primitive_count == 0:
        errors.append("no mesh primitives found")

    materials: List[Dict[str, Any]] = []
    for mi, m in enumerate(doc.get("materials") or []):
        pbr = m.get("pbrMetallicRoughness") or {}
        mname = str(m.get("name", f"material{mi}"))
        metallic = float(pbr.get("metallicFactor", 0.0))
        emissive = [float(v) for v in (m.get("emissiveFactor") or [0.0, 0.0, 0.0])]
        profile = "metal" if metallic >= 0.5 else ("eye" if "eye" in mname.lower() else "cloth")
        materials.append({
            "name": mname,
            "inferred_profile": profile,
            "metallic_factor": round(metallic, 4),
            "alpha_mode": str(m.get("alphaMode", "OPAQUE")),
            "has_base_color_texture": pbr.get("baseColorTexture") is not None,
            "has_emissive": any(v > 1e-4 for v in emissive),
        })

    body_summary: Optional[Dict[str, Any]] = None
    compatible_moves: List[str] = []
    if not errors:
        try:
            raw_sk = generic_from_gltf(str(glb_path))
            plan, sk = generic_plan(raw_sk, hints)
        except Exception as exc:
            errors.append(f"body plan inference failed: {exc}")
        else:
            N = sk.names
            body_summary = {
                "archetype": plan.archetype,
                "locomotion": plan.locomotion,
                "scale_class": _scale_class(hip_height),
                "hip_height_m": round(float(hip_height), 4),
                "joint_count": len(N),
                "pelvis": N[plan.pelvis],
                "head": N[plan.head],
                "jaw": N[plan.jaw] if plan.jaw is not None else None,
                "spine_count": len(plan.spine),
                "neck_count": len(plan.neck),
                "tails": list(plan.tails),
                "orbit_bones": [N[j] for j in plan.orbit_bones],
                "limbs": {n: {"role": l.role, "side": l.side, "bones": len(l.ik) + 1} for n, l in sorted(plan.limbs.items())},
                "units": {k: round(float(v), 5) for k, v in plan.units.items()},
            }
            if plan.archetype in ("winged", "serpentine", "floating") and not hints:
                warnings.append(f"inferred {plan.archetype}/{plan.locomotion} without hints.yaml; confirm roles/hover_height")
            if primitive_count > 16:
                warnings.append(f"high primitive count ({primitive_count}); consider merging same-material surfaces for mobile")

            mdir = moves_dir if moves_dir is not None else (REPO_ROOT / "project" / "samples" / "moves")
            if mdir.is_dir():
                for mp in sorted(glob.glob(str(mdir / "*.move.yaml"))):
                    try:
                        mv = load_move(mp)
                    except Exception:
                        continue
                    mid = str(mv.get("id", ""))
                    if mid.startswith(("creature_", "winged_", "serpent_", "floating_")) and _move_compatible(mv, plan):
                        compatible_moves.append(mid)

    return {
        "schema_version": SCHEMA_VERSION,
        "source": str(glb_path),
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "mesh_count": len(meshes),
        "primitive_count": primitive_count,
        "materials": materials,
        "body_plan": body_summary,
        "compatible_moves": compatible_moves,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Read-only preflight audit for a skinned creature/boss glTF/GLB.")
    ap.add_argument("glb", type=Path, help="Path to skinned creature .glb or .gltf")
    ap.add_argument("--hints", type=Path, default=None, help="Optional hints.yaml file")
    ap.add_argument("--hip-height", type=float, default=0.6, help="Target reference height in metres (default 0.6)")
    ap.add_argument("--moves-dir", type=Path, default=None, help="Directory of *.move.yaml definitions to check")
    ap.add_argument("--out", type=Path, default=None, help="Optional output JSON path")
    args = ap.parse_args(argv)

    try:
        report = inspect_creature(args.glb, hints_path=args.hints, hip_height=args.hip_height, moves_dir=args.moves_dir)
    except CreaturePreflightError as exc:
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
