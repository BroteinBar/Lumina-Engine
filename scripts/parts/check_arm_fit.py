#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Reusable shoulder and arm garment QA CLI.

Uses existing ``audit_garments`` and ``check_clearance`` helpers to:
- Compare left and right upper-arm raises and elbow bends.
- Detect opposite-side leakage on bilateral arm garments (separated by topology, never X).
- Measure armor rigidity (edge-length strain and triangle area distortion).
- Report exact 3D triangle crossings for sleeve-vs-guard and shirt-vs-sleeve pairs
  (recording raw counts and noting expected seam/contact zones without false pass claims).

Explicit limitations:
- Exact 3D segment-vs-triangle (Moller-Trumbore) tests do not count strictly coplanar
  face-only overlaps without edge crossings.
- Poses are rigid-bone LBS probes without cloth simulation or soft-tissue contact.
- Triangle crossings at garment boundaries (e.g., shirt armhole vs sleeve cap) may reflect
  expected seam overlap; raw counts are always reported without suppression.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

PARTS_DIR = Path(__file__).resolve().parent
if str(PARTS_DIR) not in sys.path:
    sys.path.insert(0, str(PARTS_DIR))

from audit_garments import (  # noqa: E402
    GRAFT_GARMENT_PREFIX,
    Gltf,
    compose_source,
    load_character_manifest,
    measure,
    parse_vrm,
    probe,
    read_prims_world,
)
from check_clearance import (  # noqa: E402
    merge_prims,
    separate_sides_by_topology,
    triangle_mesh_intersections,
)

# (bone_key, axis_idx, degrees, flip_with_facing)
ARM_POSES: Dict[str, Tuple[Tuple[str, int, float, bool], ...]] = {
    "rest": (),
    "left_arm_raise": (("leftUpperArm", 2, -60.0, True),),
    "right_arm_raise": (("rightUpperArm", 2, 60.0, True),),
    "left_elbow_bend": (("leftLowerArm", 1, -90.0, False),),
    "right_elbow_bend": (("rightLowerArm", 1, 90.0, False),),
}

DEFAULT_ARM_POSES = (
    "rest",
    "left_arm_raise",
    "right_arm_raise",
    "left_elbow_bend",
    "right_elbow_bend",
)

GUARD_RE = re.compile(r"pauldron|bracer|vambrace|gauntlet|guard", re.IGNORECASE)
ARMOR_RE = re.compile(r"pauldron|bracer|vambrace|gauntlet|guard|plate", re.IGNORECASE)


def _apply_arm_pose(
    g: Gltf,
    world: List[np.ndarray],
    bones: Dict[str, Any],
    facing: int,
    pose_name: str,
) -> List[np.ndarray]:
    if pose_name not in ARM_POSES:
        raise ValueError(f"Unknown arm pose {pose_name!r}; expected one of {sorted(ARM_POSES)}")
    posed = world
    for bone_key, axis, deg, flip in ARM_POSES[pose_name]:
        angle = deg * facing if flip else deg
        posed = probe(g, posed, int(bones[bone_key]), axis, angle)
    return posed


def measure_rigidity(
    rest_pos: np.ndarray,
    posed_pos: np.ndarray,
    tris: np.ndarray,
) -> Dict[str, Any]:
    """Measure edge-length strain and triangle area distortion for rigidity checks."""
    if len(tris) == 0:
        return {
            "edges_tested": 0,
            "max_edge_strain_pct": 0.0,
            "edges_over_1pct": 0,
            "edges_over_5pct": 0,
            "edges_over_20pct": 0,
            "max_area_change_pct": 0.0,
            "is_rigid_within_1pct": True,
        }

    c_rest = rest_pos[tris]
    c_posed = posed_pos[tris]
    l_rest = np.linalg.norm(c_rest - np.roll(c_rest, 1, axis=1), axis=2)
    l_posed = np.linalg.norm(c_posed - np.roll(c_posed, 1, axis=1), axis=2)
    valid_e = l_rest >= 0.001
    strain = np.abs(l_posed[valid_e] / l_rest[valid_e] - 1.0) * 100.0 if np.any(valid_e) else np.zeros(0)

    a_rest = 0.5 * np.linalg.norm(np.cross(c_rest[:, 1] - c_rest[:, 0], c_rest[:, 2] - c_rest[:, 0]), axis=1)
    a_posed = 0.5 * np.linalg.norm(np.cross(c_posed[:, 1] - c_posed[:, 0], c_posed[:, 2] - c_posed[:, 0]), axis=1)
    valid_a = a_rest >= 1e-8
    area_chg = np.abs(a_posed[valid_a] / a_rest[valid_a] - 1.0) * 100.0 if np.any(valid_a) else np.zeros(0)

    max_strain = float(strain.max()) if len(strain) else 0.0
    max_area = float(area_chg.max()) if len(area_chg) else 0.0
    return {
        "edges_tested": int(len(strain)),
        "max_edge_strain_pct": round(max_strain, 4),
        "edges_over_1pct": int((strain > 1.0).sum()) if len(strain) else 0,
        "edges_over_5pct": int((strain > 5.0).sum()) if len(strain) else 0,
        "edges_over_20pct": int((strain > 20.0).sum()) if len(strain) else 0,
        "max_area_change_pct": round(max_area, 4),
        "is_rigid_within_1pct": bool(max_strain <= 1.0),
    }


def _side_motion_mm(
    rest_pos: np.ndarray,
    posed_pos: np.ndarray,
    tris: np.ndarray,
    tri_indices: np.ndarray,
) -> Dict[str, Any]:
    used = np.unique(tris[tri_indices])
    if len(used) == 0:
        return {"max_motion_mm": 0.0, "verts_over_0_1mm": 0, "verts_over_1mm": 0}
    delta_mm = np.linalg.norm(posed_pos[used] - rest_pos[used], axis=1) * 1000.0
    return {
        "max_motion_mm": round(float(delta_mm.max()), 4),
        "verts_over_0_1mm": int((delta_mm > 0.1).sum()),
        "verts_over_1mm": int((delta_mm > 1.0).sum()),
    }


def check_arm_fit(
    recipe: Path,
    pose_names: Sequence[str] = DEFAULT_ARM_POSES,
) -> Dict[str, Any]:
    """Run shoulder/arm garment QA on a character actor.yaml recipe."""
    m = load_character_manifest(str(recipe))
    g, _ = compose_source(Gltf.load(m["_source_path"]), m, log=lambda _: None)
    parsed = parse_vrm(g)
    bones = parsed["humanoid"]
    facing = -1 if parsed["version"] == 0 else 1
    world = g.node_world_matrices()

    meshes: Dict[str, int] = {
        g.doc["meshes"][n["mesh"]]["name"][len(GRAFT_GARMENT_PREFIX):]: i
        for i, n in enumerate(g.doc["nodes"])
        if "mesh" in n and g.doc["meshes"][n["mesh"]]["name"].startswith(GRAFT_GARMENT_PREFIX)
    }
    if not meshes:
        raise ValueError("Recipe does not contain grafted garments")

    rest_prims = {name: read_prims_world(g, idx, world) for name, idx in meshes.items()}
    rest_merged = {name: merge_prims(prims) for name, prims in rest_prims.items()}

    # Identify bilateral arm garments and separate left/right by topology at rest
    left_upper = world[int(bones["leftUpperArm"])][:3, 3]
    right_upper = world[int(bones["rightUpperArm"])][:3, 3]
    left_lower = world[int(bones["leftLowerArm"])][:3, 3]
    right_lower = world[int(bones["rightLowerArm"])][:3, 3]

    bilateral_sides: Dict[str, Tuple[np.ndarray, np.ndarray, List[int]]] = {}
    guard_names: List[str] = []
    armor_names: List[str] = []

    for name in sorted(meshes):
        if GUARD_RE.search(name):
            guard_names.append(name)
        if ARMOR_RE.search(name):
            armor_names.append(name)
        if name == "garment_sleeves" or GUARD_RE.search(name):
            pos, tris = rest_merged[name]
            l_anc = left_lower if "bracer" in name.lower() else left_upper
            r_anc = right_lower if "bracer" in name.lower() else right_upper
            bilateral_sides[name] = separate_sides_by_topology(pos, tris, l_anc, r_anc)

    poses_report: Dict[str, Any] = {}
    leakage_summary: Dict[str, Dict[str, Any]] = {}
    rigidity_summary: Dict[str, Dict[str, Any]] = {}

    for label in pose_names:
        posed_world = _apply_arm_pose(g, world, bones, facing, label)
        posed_prims = {name: read_prims_world(g, idx, posed_world) for name, idx in meshes.items()}
        posed_merged = {name: merge_prims(prims) for name, prims in posed_prims.items()}

        pose_entry: Dict[str, Any] = {
            "bilateral_motion": {},
            "armor_rigidity": {},
            "crossings": {},
        }

        # 1. Bilateral motion & opposite-side leakage
        active_side = "left" if label.startswith("left_") else ("right" if label.startswith("right_") else None)
        for name, (l_tidx, r_tidx, _comp_sizes) in bilateral_sides.items():
            r_pos, r_tris = rest_merged[name]
            p_pos, _p_tris = posed_merged[name]
            l_stat = _side_motion_mm(r_pos, p_pos, r_tris, l_tidx)
            r_stat = _side_motion_mm(r_pos, p_pos, r_tris, r_tidx)
            audit_stat = measure(rest_prims[name], posed_prims[name])

            opp_mm = None
            opp_verts = None
            if active_side == "left":
                opp_mm = r_stat["max_motion_mm"]
                opp_verts = r_stat["verts_over_0_1mm"]
            elif active_side == "right":
                opp_mm = l_stat["max_motion_mm"]
                opp_verts = l_stat["verts_over_0_1mm"]

            pose_entry["bilateral_motion"][name] = {
                "left": l_stat,
                "right": r_stat,
                "opposite_side_max_motion_mm": opp_mm,
                "opposite_side_verts_over_0_1mm": opp_verts,
                "audit_measure": audit_stat,
            }

            if opp_mm is not None:
                rec = leakage_summary.setdefault(
                    name, {"max_opposite_motion_mm": 0.0, "max_opposite_verts_over_0_1mm": 0, "leaked": False}
                )
                if opp_mm > rec["max_opposite_motion_mm"]:
                    rec["max_opposite_motion_mm"] = opp_mm
                if opp_verts > rec["max_opposite_verts_over_0_1mm"]:
                    rec["max_opposite_verts_over_0_1mm"] = opp_verts
                if opp_mm > 0.1:
                    rec["leaked"] = True

        # 2. Armor rigidity
        for name in armor_names:
            r_pos, r_tris = rest_merged[name]
            p_pos, _ = posed_merged[name]
            rig = measure_rigidity(r_pos, p_pos, r_tris)
            pose_entry["armor_rigidity"][name] = rig
            if label != "rest":
                rec = rigidity_summary.setdefault(
                    name,
                    {
                        "worst_pose": label,
                        "max_edge_strain_pct": 0.0,
                        "max_area_change_pct": 0.0,
                        "is_rigid_within_1pct": True,
                    },
                )
                if rig["max_edge_strain_pct"] > rec["max_edge_strain_pct"]:
                    rec["max_edge_strain_pct"] = rig["max_edge_strain_pct"]
                    rec["worst_pose"] = label
                if rig["max_area_change_pct"] > rec["max_area_change_pct"]:
                    rec["max_area_change_pct"] = rig["max_area_change_pct"]
                if not rig["is_rigid_within_1pct"]:
                    rec["is_rigid_within_1pct"] = False

        # 3. Triangle crossings: shirt vs sleeves (expected seam zone, reported raw)
        if "garment_shirt" in posed_merged and "garment_sleeves" in posed_merged:
            sh_pos, sh_tris = posed_merged["garment_shirt"]
            sl_pos, sl_tris = posed_merged["garment_sleeves"]
            l_sl, r_sl, _ = bilateral_sides["garment_sleeves"]
            ix_l = triangle_mesh_intersections(sh_pos, sh_tris, sl_pos, sl_tris[l_sl])
            ix_r = triangle_mesh_intersections(sh_pos, sh_tris, sl_pos, sl_tris[r_sl])
            pose_entry["crossings"]["shirt_vs_sleeves"] = {
                "note": "Raw triangle crossings; armhole/shoulder overlap may include expected seam contact.",
                "left_sleeve": ix_l,
                "right_sleeve": ix_r,
                "total_intersecting_pairs": ix_l["intersecting_pairs"] + ix_r["intersecting_pairs"],
            }

        # 4. Triangle crossings: sleeves vs guards (reported raw per guard & side)
        if "garment_sleeves" in posed_merged and guard_names:
            sl_pos, sl_tris = posed_merged["garment_sleeves"]
            l_sl, r_sl, _ = bilateral_sides["garment_sleeves"]
            for gname in guard_names:
                g_pos, g_tris = posed_merged[gname]
                l_g, r_g, _ = bilateral_sides[gname]
                ix_l = triangle_mesh_intersections(sl_pos, sl_tris[l_sl], g_pos, g_tris[l_g])
                ix_r = triangle_mesh_intersections(sl_pos, sl_tris[r_sl], g_pos, g_tris[r_g])
                pose_entry["crossings"][f"sleeves_vs_{gname}"] = {
                    "note": "Raw triangle crossings between sleeve and layered guard (same-side topological shells).",
                    "left": ix_l,
                    "right": ix_r,
                    "total_intersecting_pairs": ix_l["intersecting_pairs"] + ix_r["intersecting_pairs"],
                }

        poses_report[label] = pose_entry

    # Left vs right symmetry comparison for raise and elbow bend
    symmetry: Dict[str, Any] = {}
    for pair_key, l_pose, r_pose in (
        ("upper_arm_raise", "left_arm_raise", "right_arm_raise"),
        ("elbow_bend", "left_elbow_bend", "right_elbow_bend"),
    ):
        if l_pose in poses_report and r_pose in poses_report:
            comp: Dict[str, Any] = {}
            for name in sorted(bilateral_sides):
                l_act = poses_report[l_pose]["bilateral_motion"][name]["left"]["max_motion_mm"]
                r_act = poses_report[r_pose]["bilateral_motion"][name]["right"]["max_motion_mm"]
                comp[name] = {
                    "left_active_max_mm": l_act,
                    "right_active_max_mm": r_act,
                    "asymmetry_mm": round(abs(l_act - r_act), 4),
                }
            symmetry[pair_key] = comp

    return {
        "version": 1,
        "character": m.get("id", recipe.parent.name),
        "recipe": str(recipe),
        "garments": sorted(meshes.keys()),
        "bilateral_topology_components": {
            name: sizes for name, (_l, _r, sizes) in sorted(bilateral_sides.items())
        },
        "opposite_side_leakage_summary": leakage_summary,
        "armor_rigidity_summary": rigidity_summary,
        "left_right_symmetry": symmetry,
        "limitations": [
            "Exact 3D segment-vs-triangle (Moller-Trumbore) tests do not count strictly coplanar face-only overlaps without edge crossings.",
            "Rigid-bone LBS probes without cloth simulation or soft-tissue contact resolution.",
            "Shirt-vs-sleeve and sleeve-vs-guard crossings are reported raw; armhole seam crossings may be expected by construction and are not auto-passed.",
        ],
        "poses": poses_report,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipes", type=Path, nargs="+", help="Character actor.yaml recipe(s)")
    parser.add_argument(
        "--poses",
        nargs="+",
        default=list(DEFAULT_ARM_POSES),
        help="Arm pose names (default: rest left_arm_raise right_arm_raise left_elbow_bend right_elbow_bend)",
    )
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    reports = [check_arm_fit(r, args.poses) for r in args.recipes]
    payload: Any = reports[0] if len(reports) == 1 else {"results": reports}
    text = json.dumps(payload, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
