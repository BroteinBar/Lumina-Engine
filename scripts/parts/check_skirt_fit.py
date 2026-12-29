#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Measure actual leg-skin vs skirt 3D triangle crossings across sagittal leg poses.

Uses existing ``check_clearance`` and ``probe_patterns`` helpers. Excludes non-leg body
regions (head, torso, arms, hair) by selecting only body-skin primitives whose triangles
are weighted to the left/right leg bone subtrees (``leftUpperLeg`` / ``rightUpperLeg`` and
their descendants).

Explicit limitations:
- **No spring or cloth motion:** Poses are static rigid-bone LBS probes
  (``probe_patterns.POSES``). Runtime spring-bone chains, collider push-out, inertia,
  gravity swing, and cloth simulation are NOT simulated; dynamic skirt motion can either
  relieve or introduce intersections compared to static LBS.
- Exact 3D segment-vs-triangle (Moller-Trumbore) tests do not count strictly coplanar
  face-only overlaps without edge crossings.
- Leg-skin selection uses a bone-weight threshold (default 0.50 on leg subtrees) on
  non-hair body skin primitives; hip/pelvis transition triangles below the threshold are
  intentionally excluded to avoid waistband false positives.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

PARTS_DIR = Path(__file__).resolve().parent
if str(PARTS_DIR) not in sys.path:
    sys.path.insert(0, str(PARTS_DIR))

from audit_garments import (  # noqa: E402
    GRAFT_GARMENT_PREFIX,
    Gltf,
    compose_source,
    load_character_manifest,
    parse_vrm,
    probe,
    read_prims_world,
    subtree,
)
from check_clearance import merge_prims, triangle_mesh_intersections  # noqa: E402
from probe_patterns import POSES  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_SKIRT_POSES = ("rest", "left lift", "right lift", "stride", "crouch", "knee")
SKIRT_RE = re.compile(r"skirt|dress|kilt|tunic", re.IGNORECASE)
SKIN_MAT_RE = re.compile(r"body|skin", re.IGNORECASE)
EXCLUDE_MAT_RE = re.compile(r"hair|eye|face|mouth|brow|lash", re.IGNORECASE)


def filter_leg_skin_triangles(
    g: Gltf,
    body_node_idx: int,
    left_leg_nodes: Set[int],
    right_leg_nodes: Set[int],
    leg_weight_threshold: float = 0.5,
) -> Tuple[List[int], Dict[int, Tuple[np.ndarray, np.ndarray]]]:
    """Identify body skin primitives and per-primitive (left_leg_tri_mask, right_leg_tri_mask).

    Uses ``JOINTS_0`` / ``WEIGHTS_0`` on the body skin to include only triangles whose
    mean leg-subtree weight meets ``leg_weight_threshold``, excluding torso, arms, head,
    and hair.
    """
    node = g.doc["nodes"][body_node_idx]
    mesh = g.doc["meshes"][node["mesh"]]
    skin_idx = node.get("skin")
    if skin_idx is None:
        raise ValueError(f"Body node {body_node_idx} has no skin")
    joints = g.doc["skins"][skin_idx]["joints"]
    materials = g.doc.get("materials", [])

    left_joint_slots = {ji for ji, nidx in enumerate(joints) if nidx in left_leg_nodes}
    right_joint_slots = {ji for ji, nidx in enumerate(joints) if nidx in right_leg_nodes}

    selected_prims: List[int] = []
    masks: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}

    for pi, prim in enumerate(mesh.get("primitives", [])):
        mat_idx = prim.get("material")
        mat_name = materials[mat_idx].get("name", "") if mat_idx is not None else ""
        if EXCLUDE_MAT_RE.search(mat_name) or (mat_name and not SKIN_MAT_RE.search(mat_name)):
            continue
        attrs = prim.get("attributes", {})
        if "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
            continue

        j0 = g.read_accessor(attrs["JOINTS_0"]).astype(np.int64)
        w0 = g.read_accessor(attrs["WEIGHTS_0"]).astype(np.float64)
        n_verts = len(j0)
        l_w = np.zeros(n_verts, dtype=np.float64)
        r_w = np.zeros(n_verts, dtype=np.float64)
        for slot in range(j0.shape[1]):
            if left_joint_slots:
                l_mask = np.isin(j0[:, slot], list(left_joint_slots))
                l_w[l_mask] += w0[l_mask, slot]
            if right_joint_slots:
                r_mask = np.isin(j0[:, slot], list(right_joint_slots))
                r_w[r_mask] += w0[r_mask, slot]

        if "indices" in prim:
            idx = g.read_accessor(prim["indices"]).astype(np.int64).reshape(-1)
        else:
            idx = np.arange(n_verts, dtype=np.int64)
        n_tris = len(idx) // 3
        if n_tris == 0:
            continue
        tris = idx[: n_tris * 3].reshape(n_tris, 3)

        tri_lw = l_w[tris].mean(axis=1)
        tri_rw = r_w[tris].mean(axis=1)
        tri_leg_w = tri_lw + tri_rw
        is_leg = tri_leg_w >= leg_weight_threshold
        is_left = is_leg & (tri_lw >= tri_rw)
        is_right = is_leg & (tri_rw > tri_lw)
        if np.any(is_left) or np.any(is_right):
            selected_prims.append(pi)
            masks[pi] = (is_left, is_right)

    return selected_prims, masks


def _extract_masked_leg_mesh(
    prims_world: Sequence[Dict[str, Any]],
    selected_prims: Sequence[int],
    masks: Dict[int, Tuple[np.ndarray, np.ndarray]],
    side: str,
) -> Tuple[np.ndarray, np.ndarray]:
    pos_parts: List[np.ndarray] = []
    tri_parts: List[np.ndarray] = []
    offset = 0
    for pi in selected_prims:
        p = prims_world[pi]
        pos = np.asarray(p["pos"], dtype=np.float64)
        tris = np.asarray(p["tris"], dtype=np.int64)
        mask = masks[pi][0] if side == "left" else masks[pi][1]
        sel_tris = tris[mask]
        if len(sel_tris):
            pos_parts.append(pos)
            tri_parts.append(sel_tris + offset)
            offset += len(pos)
    if not pos_parts:
        return np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.int64)
    return np.vstack(pos_parts), np.vstack(tri_parts)


def check_skirt_fit(
    recipe: Path,
    pose_names: Sequence[str] = DEFAULT_SKIRT_POSES,
    leg_weight_threshold: float = 0.5,
) -> Dict[str, Any]:
    """Measure leg-skin vs skirt triangle crossings across leg poses for a character recipe."""
    m = load_character_manifest(str(recipe))
    g, _ = compose_source(Gltf.load(m["_source_path"]), m, log=lambda _: None)
    parsed = parse_vrm(g)
    bones = parsed["humanoid"]
    facing = -1 if parsed["version"] == 0 else 1
    world = g.node_world_matrices()

    # Locate skirt garment mesh(es) and base body mesh node
    skirt_nodes: Dict[str, int] = {}
    body_node_idx: Optional[int] = None
    for i, node in enumerate(g.doc.get("nodes", [])):
        if "mesh" not in node:
            continue
        mname = g.doc["meshes"][node["mesh"]].get("name", "")
        if mname.startswith(GRAFT_GARMENT_PREFIX):
            gname = mname[len(GRAFT_GARMENT_PREFIX):]
            if SKIRT_RE.search(gname):
                skirt_nodes[gname] = i
        elif "skin" in node and re.search(r"body", mname, re.IGNORECASE):
            body_node_idx = i

    if not skirt_nodes:
        raise ValueError(f"Recipe {recipe} contains no grafted skirt garment")
    if body_node_idx is None:
        raise ValueError(f"Recipe {recipe} contains no skinned Body mesh")

    left_leg_nodes = set(subtree(g.doc, int(bones["leftUpperLeg"])))
    right_leg_nodes = set(subtree(g.doc, int(bones["rightUpperLeg"])))

    selected_prims, leg_masks = filter_leg_skin_triangles(
        g, body_node_idx, left_leg_nodes, right_leg_nodes, leg_weight_threshold=leg_weight_threshold
    )
    if not selected_prims:
        raise ValueError("No leg-skin triangles matched bone-weight filter on Body mesh")

    left_leg_tri_count = int(sum(int(m_l.sum()) for m_l, _ in leg_masks.values()))
    right_leg_tri_count = int(sum(int(m_r.sum()) for _, m_r in leg_masks.values()))

    poses_report: Dict[str, Any] = {}
    max_total_pairs = 0
    worst_pose = pose_names[0] if pose_names else "rest"

    for label in pose_names:
        if label not in POSES:
            raise ValueError(f"Unknown pose {label!r}; expected one of {sorted(POSES)}")
        angles = POSES[label]
        posed = world
        for key, angle in zip(("leftUpperLeg", "rightUpperLeg", "leftLowerLeg", "rightLowerLeg"), angles):
            posed = probe(g, posed, int(bones[key]), 0, angle * facing * (-1 if "Upper" in key else 1))

        body_prims = read_prims_world(g, body_node_idx, posed)
        l_pos, l_tris = _extract_masked_leg_mesh(body_prims, selected_prims, leg_masks, "left")
        r_pos, r_tris = _extract_masked_leg_mesh(body_prims, selected_prims, leg_masks, "right")

        pose_skirts: Dict[str, Any] = {}
        pose_total_pairs = 0
        for sname, sidx in sorted(skirt_nodes.items()):
            s_pos, s_tris = merge_prims(read_prims_world(g, sidx, posed))
            ix_l = triangle_mesh_intersections(l_pos, l_tris, s_pos, s_tris)
            ix_r = triangle_mesh_intersections(r_pos, r_tris, s_pos, s_tris)
            tot = ix_l["intersecting_pairs"] + ix_r["intersecting_pairs"]
            pose_total_pairs += tot
            pose_skirts[sname] = {
                "left_leg_vs_skirt": ix_l,
                "right_leg_vs_skirt": ix_r,
                "skirt_triangles": int(len(s_tris)),
                "total_leg_vs_skirt_pairs": tot,
            }

        if pose_total_pairs > max_total_pairs:
            max_total_pairs = pose_total_pairs
            worst_pose = label

        poses_report[label] = {
            "angles_deg": list(angles),
            "skirts": pose_skirts,
            "total_leg_vs_skirt_pairs": pose_total_pairs,
        }

    return {
        "character": m.get("id", recipe.parent.name),
        "left_leg_skin_triangles": left_leg_tri_count,
        "leg_weight_threshold": leg_weight_threshold,
        "limitations": [
            "No spring or cloth motion: poses are static rigid-bone LBS probes (probe_patterns.POSES); runtime spring-bone chains, colliders, inertia, and cloth simulation are not evaluated.",
            "Exact 3D segment-vs-triangle (Moller-Trumbore) tests do not count strictly coplanar face-only overlaps without edge crossings.",
            "Only body skin primitives with mean triangle weight >= leg_weight_threshold on left/right leg subtrees are tested; torso, arms, head, hair, and pelvis-waistband transition triangles below threshold are excluded.",
        ],
        "max_leg_vs_skirt_pairs": max_total_pairs,
        "poses": poses_report,
        "recipe": str(recipe),
        "right_leg_skin_triangles": right_leg_tri_count,
        "schema_version": SCHEMA_VERSION,
        "skirt_garments": sorted(skirt_nodes.keys()),
        "worst_pose": worst_pose,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipes", type=Path, nargs="+", help="Character actor.yaml recipe(s)")
    parser.add_argument(
        "--poses",
        nargs="+",
        default=list(DEFAULT_SKIRT_POSES),
        help="Pose names from probe_patterns.POSES (default: rest, left lift, right lift, stride, crouch, knee)",
    )
    parser.add_argument(
        "--leg-weight-threshold",
        type=float,
        default=0.5,
        help="Minimum mean triangle weight on leg subtrees to include body skin triangles (default: 0.5)",
    )
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    reports = [
        check_skirt_fit(r, args.poses, leg_weight_threshold=args.leg_weight_threshold)
        for r in args.recipes
    ]
    payload: Any = reports[0] if len(reports) == 1 else {"results": reports}
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
