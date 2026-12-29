#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Measure left/right boot overlap and boot-vs-trouser cuff intersections across leg poses.

Uses existing ``probe_patterns`` and ``audit_garments`` helpers. Left and right boots are
separated strictly by mesh topology (connected triangle components on welded rest vertices),
never by splitting vertices on X=0.

Explicit limitations:
- Triangle-triangle intersection uses 3D segment-vs-triangle (Moller-Trumbore) tests
  with AABB broadphase; coplanar face-to-face overlaps without edge crossings are not counted.
- Poses are rigid-bone LBS probes (rest, stride, knee) without cloth simulation or contact
  resolution.
- Sampled section radial clearance compares mean/min/max radial distances around each ring's
  horizontal centroid inside the vertical overlap band.
"""
from __future__ import annotations

import argparse
import json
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
    parse_vrm,
    probe,
    read_prims_world,
)
from probe_patterns import POSES  # noqa: E402

DEFAULT_POSES = ("rest", "stride", "knee")
EPS = 1e-8


def merge_prims(prims: Sequence[Dict[str, Any]]) -> Tuple[np.ndarray, np.ndarray]:
    """Merge primitive list into a single (pos, tris) pair."""
    pos_parts: List[np.ndarray] = []
    tri_parts: List[np.ndarray] = []
    offset = 0
    for p in prims:
        pos = np.asarray(p["pos"], dtype=np.float64)
        tris = np.asarray(p["tris"], dtype=np.int64)
        pos_parts.append(pos)
        if len(tris):
            tri_parts.append(tris + offset)
        offset += len(pos)
    if not pos_parts:
        return np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.int64)
    all_pos = np.vstack(pos_parts)
    all_tris = np.vstack(tri_parts) if tri_parts else np.zeros((0, 3), dtype=np.int64)
    return all_pos, all_tris


def connected_triangle_components(
    pos: np.ndarray, tris: np.ndarray, weld_decimals: int = 5
) -> List[np.ndarray]:
    """Partition triangle indices into topologically connected shells.

    Vertices at identical rest positions (up to ``weld_decimals``) are welded so UV seams
    do not artificially split one physical shell into multiple components.
    """
    n_tris = len(tris)
    if n_tris == 0:
        return []

    # Map each vertex to a canonical welded vertex id
    rounded = np.round(pos, weld_decimals)
    _, inv = np.unique(rounded, axis=0, return_inverse=True)
    w_tris = inv[tris]
    n_wverts = int(w_tris.max()) + 1

    parent = np.arange(n_wverts, dtype=np.int64)

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = int(parent[x])
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b, c in w_tris:
        ia, ib, ic = int(a), int(b), int(c)
        union(ia, ib)
        union(ib, ic)

    groups: Dict[int, List[int]] = {}
    for ti in range(n_tris):
        root = find(int(w_tris[ti, 0]))
        groups.setdefault(root, []).append(ti)

    # Sort descending by triangle count for deterministic ordering
    comps = [np.array(idxs, dtype=np.int64) for idxs in groups.values()]
    comps.sort(key=lambda arr: (-len(arr), int(arr[0])))
    return comps


def separate_sides_by_topology(
    pos: np.ndarray,
    tris: np.ndarray,
    left_anchor: np.ndarray,
    right_anchor: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, List[int]]:
    """Assign topological triangle components to left vs right side using rest anchors.

    Never splits vertices or triangles across X=0; each connected component stays intact
    and is assigned as a whole to whichever anchor (left_anchor or right_anchor) its
    centroid is closer to.
    """
    comps = connected_triangle_components(pos, tris)
    if len(comps) < 2:
        raise ValueError(f"Expected at least 2 topological components for bilateral garment, found {len(comps)}")

    left_list: List[np.ndarray] = []
    right_list: List[np.ndarray] = []
    for comp in comps:
        verts = pos[np.unique(tris[comp])]
        centroid = verts.mean(axis=0)
        d_left = float(np.linalg.norm(centroid - left_anchor))
        d_right = float(np.linalg.norm(centroid - right_anchor))
        if d_left <= d_right:
            left_list.append(comp)
        else:
            right_list.append(comp)

    if not left_list or not right_list:
        raise ValueError("Topological components could not be assigned to both left and right anchors")

    left_tris = np.sort(np.concatenate(left_list))
    right_tris = np.sort(np.concatenate(right_list))
    return left_tris, right_tris, [len(c) for c in comps]


def _segments_hit_triangles(
    p0: np.ndarray,
    p1: np.ndarray,
    v0: np.ndarray,
    v1: np.ndarray,
    v2: np.ndarray,
    eps: float = EPS,
) -> np.ndarray:
    """Vectorized Moller-Trumbore test for N segments (p0->p1) against N triangles (v0,v1,v2)."""
    d = p1 - p0
    e1 = v1 - v0
    e2 = v2 - v0
    h = np.cross(d, e2)
    a = np.einsum("ij,ij->i", e1, h)
    valid = np.abs(a) > eps

    inv_a = np.zeros_like(a)
    inv_a[valid] = 1.0 / a[valid]

    s = p0 - v0
    u = inv_a * np.einsum("ij,ij->i", s, h)
    valid &= (u >= -eps) & (u <= 1.0 + eps)

    q = np.cross(s, e1)
    v = inv_a * np.einsum("ij,ij->i", d, q)
    valid &= (v >= -eps) & (u + v <= 1.0 + eps)

    t = inv_a * np.einsum("ij,ij->i", e2, q)
    # Interior segment crossing (avoid counting purely touching endpoints at t=0 or t=1)
    valid &= (t > eps) & (t < 1.0 - eps)
    return valid


def triangle_mesh_intersections(
    pos_a: np.ndarray,
    tris_a: np.ndarray,
    pos_b: np.ndarray,
    tris_b: np.ndarray,
) -> Dict[str, Any]:
    """Compute 3D triangle-triangle intersections between two triangle meshes."""
    if len(tris_a) == 0 or len(tris_b) == 0:
        return {
            "aabb_candidate_pairs": 0,
            "intersecting_pairs": 0,
            "intersecting_tris_a": 0,
            "intersecting_tris_b": 0,
            "intersection_y_range_m": None,
        }

    ta = pos_a[tris_a]  # (Na, 3, 3)
    tb = pos_b[tris_b]  # (Nb, 3, 3)

    a_min = ta.min(axis=1)
    a_max = ta.max(axis=1)
    b_min = tb.min(axis=1)
    b_max = tb.max(axis=1)

    # Global AABB quick reject
    if np.any(a_min.min(axis=0) > b_max.max(axis=0)) or np.any(b_min.min(axis=0) > a_max.max(axis=0)):
        return {
            "aabb_candidate_pairs": 0,
            "intersecting_pairs": 0,
            "intersecting_tris_a": 0,
            "intersecting_tris_b": 0,
            "intersection_y_range_m": None,
        }

    # Pairwise AABB broadphase
    overlap = (
        (a_min[:, None, 0] <= b_max[None, :, 0])
        & (a_max[:, None, 0] >= b_min[None, :, 0])
        & (a_min[:, None, 1] <= b_max[None, :, 1])
        & (a_max[:, None, 1] >= b_min[None, :, 1])
        & (a_min[:, None, 2] <= b_max[None, :, 2])
        & (a_max[:, None, 2] >= b_min[None, :, 2])
    )
    ia, ib = np.nonzero(overlap)
    n_cand = int(len(ia))
    if n_cand == 0:
        return {
            "aabb_candidate_pairs": 0,
            "intersecting_pairs": 0,
            "intersecting_tris_a": 0,
            "intersecting_tris_b": 0,
            "intersection_y_range_m": None,
        }

    a0, a1, a2 = ta[ia, 0], ta[ia, 1], ta[ia, 2]
    b0, b1, b2 = tb[ib, 0], tb[ib, 1], tb[ib, 2]

    hit = (
        _segments_hit_triangles(a0, a1, b0, b1, b2)
        | _segments_hit_triangles(a1, a2, b0, b1, b2)
        | _segments_hit_triangles(a2, a0, b0, b1, b2)
        | _segments_hit_triangles(b0, b1, a0, a1, a2)
        | _segments_hit_triangles(b1, b2, a0, a1, a2)
        | _segments_hit_triangles(b2, b0, a0, a1, a2)
    )

    hit_ia = ia[hit]
    hit_ib = ib[hit]
    y_range = None
    if len(hit_ia) > 0:
        ys = np.concatenate([ta[hit_ia, :, 1].reshape(-1), tb[hit_ib, :, 1].reshape(-1)])
        y_range = [round(float(ys.min()), 4), round(float(ys.max()), 4)]

    return {
        "aabb_candidate_pairs": n_cand,
        "intersecting_pairs": int(len(hit_ia)),
        "intersecting_tris_a": int(len(np.unique(hit_ia))),
        "intersecting_tris_b": int(len(np.unique(hit_ib))),
        "intersection_y_range_m": y_range,
    }


def _min_vertex_distance_mm(pts_a: np.ndarray, pts_b: np.ndarray) -> float:
    if len(pts_a) == 0 or len(pts_b) == 0:
        return float("inf")
    d2 = np.sum((pts_a[:, None, :] - pts_b[None, :, :]) ** 2, axis=2)
    return round(float(np.sqrt(d2.min())) * 1000.0, 3)


def _section_clearance_mm(
    boot_pts: np.ndarray,
    trouser_pts: np.ndarray,
    n_bands: int = 4,
) -> Dict[str, Any]:
    """Sample horizontal Y bands in the boot/trouser vertical overlap zone.

    Positive clearance means trouser cuff sits outside the boot; negative means trouser
    vertices sit inside the boot radius (or boot protrudes outside trousers).
    """
    if len(boot_pts) == 0 or len(trouser_pts) == 0:
        return {"overlap_height_mm": 0.0, "bands": []}

    b_ymin, b_ymax = float(boot_pts[:, 1].min()), float(boot_pts[:, 1].max())
    t_ymin, t_ymax = float(trouser_pts[:, 1].min()), float(trouser_pts[:, 1].max())
    lo = max(b_ymin, t_ymin)
    hi = min(b_ymax, t_ymax)
    if hi <= lo:
        return {"overlap_height_mm": 0.0, "bands": []}

    edges = np.linspace(lo, hi, n_bands + 1)
    bands: List[Dict[str, Any]] = []
    for k in range(n_bands):
        y0, y1 = float(edges[k]), float(edges[k + 1])
        b_mask = (boot_pts[:, 1] >= y0) & (boot_pts[:, 1] <= y1)
        if not np.any(b_mask):
            continue
        bp = boot_pts[b_mask]
        center_xz = bp[:, [0, 2]].mean(axis=0)
        # Filter trouser points to the same leg neighborhood (within 20 cm of boot ring center)
        t_mask = (trouser_pts[:, 1] >= y0) & (trouser_pts[:, 1] <= y1)
        tp = trouser_pts[t_mask]
        if len(tp) > 0:
            dist_xz = np.linalg.norm(tp[:, [0, 2]] - center_xz[None, :], axis=1)
            tp = tp[dist_xz < 0.20]
        if len(tp) == 0:
            continue
        r_boot = np.linalg.norm(bp[:, [0, 2]] - center_xz[None, :], axis=1)
        r_trouser = np.linalg.norm(tp[:, [0, 2]] - center_xz[None, :], axis=1)
        bands.append({
            "y_mid_m": round(0.5 * (y0 + y1), 4),
            "boot_mean_r_mm": round(float(r_boot.mean()) * 1000.0, 2),
            "boot_max_r_mm": round(float(r_boot.max()) * 1000.0, 2),
            "trouser_mean_r_mm": round(float(r_trouser.mean()) * 1000.0, 2),
            "trouser_min_r_mm": round(float(r_trouser.min()) * 1000.0, 2),
            "mean_clearance_mm": round(float(r_trouser.mean() - r_boot.mean()) * 1000.0, 2),
        })

    return {
        "overlap_height_mm": round((hi - lo) * 1000.0, 2),
        "y_overlap_m": [round(lo, 4), round(hi, 4)],
        "bands": bands,
    }


def check_recipe_clearance(
    recipe: Path,
    pose_names: Sequence[str] = DEFAULT_POSES,
) -> Dict[str, Any]:
    """Measure boot-to-boot overlap and boot-vs-trouser cuff intersections for a recipe."""
    m = load_character_manifest(str(recipe))
    g, _ = compose_source(Gltf.load(m["_source_path"]), m, log=lambda _: None)
    parsed = parse_vrm(g)
    bones = parsed["humanoid"]
    facing = -1 if parsed["version"] == 0 else 1
    world = g.node_world_matrices()

    meshes = {
        g.doc["meshes"][n["mesh"]]["name"][len(GRAFT_GARMENT_PREFIX):]: i
        for i, n in enumerate(g.doc["nodes"])
        if "mesh" in n and g.doc["meshes"][n["mesh"]]["name"].startswith(GRAFT_GARMENT_PREFIX)
    }
    if "garment_boots" not in meshes:
        raise ValueError("Recipe does not contain grafted garment_boots")
    if "garment_trousers" not in meshes:
        raise ValueError("Recipe does not contain grafted garment_trousers")

    boot_idx = meshes["garment_boots"]
    trouser_idx = meshes["garment_trousers"]

    # Determine topological left/right boot triangle sets at rest (never split by X=0)
    rest_boot_pos, rest_boot_tris = merge_prims(read_prims_world(g, boot_idx, world))
    left_anchor = world[int(bones["leftFoot"])][:3, 3]
    right_anchor = world[int(bones["rightFoot"])][:3, 3]
    left_boot_tidx, right_boot_tidx, comp_sizes = separate_sides_by_topology(
        rest_boot_pos, rest_boot_tris, left_anchor, right_anchor
    )

    # Keep both legs in the intersection test. For radial samples use only
    # vertices weighted to that leg, even when knees pass one another.
    rest_pants = read_prims_world(g, trouser_idx, world)
    def leg_vertices(side):
        ids = [int(bones[side+key]) for key in ("UpperLeg", "LowerLeg", "Foot")]
        return np.concatenate([np.sum(np.isin(p["joints"], ids)*p["weights"], axis=1) > .5
                               for p in rest_pants])

    left_leg, right_leg = leg_vertices("left"), leg_vertices("right")
    pose_reports: Dict[str, Any] = {}
    for label in pose_names:
        if label not in POSES:
            raise ValueError(f"Unknown pose {label!r}; expected one of {sorted(POSES)}")
        angles = POSES[label]
        posed = world
        for key, angle in zip(("leftUpperLeg", "rightUpperLeg", "leftLowerLeg", "rightLowerLeg"), angles):
            posed = probe(g, posed, int(bones[key]), 0, angle * facing * (-1 if "Upper" in key else 1))

        boot_pos, boot_tris = merge_prims(read_prims_world(g, boot_idx, posed))
        trouser_pos, trouser_tris = merge_prims(read_prims_world(g, trouser_idx, posed))

        l_tris = boot_tris[left_boot_tidx]
        r_tris = boot_tris[right_boot_tidx]
        l_pts = boot_pos[np.unique(l_tris)]
        r_pts = boot_pos[np.unique(r_tris)]


        # Left/right boot overlap
        lr_ix = triangle_mesh_intersections(boot_pos, l_tris, boot_pos, r_tris)
        # Signed X gap between boot AABBs (negative = medial X overlap)
        l_xmin, l_xmax = float(l_pts[:, 0].min()), float(l_pts[:, 0].max())
        r_xmin, r_xmax = float(r_pts[:, 0].min()), float(r_pts[:, 0].max())
        if l_pts[:, 0].mean() >= r_pts[:, 0].mean():
            medial_x_gap_mm = round((l_xmin - r_xmax) * 1000.0, 2)
        else:
            medial_x_gap_mm = round((r_xmin - l_xmax) * 1000.0, 2)

        # Boot vs trouser cuff intersections (per topological boot side + combined)
        l_cuff_ix = triangle_mesh_intersections(boot_pos, l_tris, trouser_pos, trouser_tris)
        r_cuff_ix = triangle_mesh_intersections(boot_pos, r_tris, trouser_pos, trouser_tris)

        pose_reports[label] = {
            "angles_deg": list(angles),
            "left_vs_right_boot": {
                **lr_ix,
                "min_vertex_distance_mm": _min_vertex_distance_mm(l_pts, r_pts),
                "medial_x_gap_mm": medial_x_gap_mm,
            },
            "left_boot_vs_trousers": {
                **l_cuff_ix,
                "section_clearance": _section_clearance_mm(l_pts, trouser_pos[left_leg]),
            },
            "right_boot_vs_trousers": {
                **r_cuff_ix,
                "section_clearance": _section_clearance_mm(r_pts, trouser_pos[right_leg]),
            },
            "total_boot_vs_trouser_intersecting_pairs": (
                l_cuff_ix["intersecting_pairs"] + r_cuff_ix["intersecting_pairs"]
            ),
        }

    return {
        "version": 1,
        "character": m.get("id", recipe.parent.name),
        "recipe": str(recipe),
        "boot_topology_components": comp_sizes,
        "left_boot_triangles": int(len(left_boot_tidx)),
        "right_boot_triangles": int(len(right_boot_tidx)),
        "limitations": [
            "3D segment-vs-triangle (Moller-Trumbore) tests; coplanar face-only overlaps without edge crossings are not counted.",
            "Rigid-bone LBS probes without cloth simulation or soft-tissue contact resolution.",
            "Section radial clearance approximates leg/boot cross-sections around local horizontal ring centroids.",
        ],
        "poses": pose_reports,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipes", type=Path, nargs="+", help="Character actor.yaml recipe(s)")
    parser.add_argument(
        "--poses",
        nargs="+",
        default=list(DEFAULT_POSES),
        help="Pose names from probe_patterns.POSES (default: rest stride knee)",
    )
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    reports = [check_recipe_clearance(r, args.poses) for r in args.recipes]
    payload: Any = reports[0] if len(reports) == 1 else {"results": reports}
    text = json.dumps(payload, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
