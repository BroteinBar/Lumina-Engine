# SPDX-License-Identifier: MPL-2.0
"""Sample real motion leg rotations against a skinned skirt without spring simulation."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "compiler"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "parts"))

from audit_garments import (  # noqa: E402
    GRAFT_GARMENT_PREFIX,
    Gltf,
    compose_source,
    load_character_manifest,
    parse_vrm,
    read_prims_world,
    subtree,
)
from check_clearance import merge_prims, triangle_mesh_intersections  # noqa: E402
from check_skirt_fit import (  # noqa: E402
    SKIRT_RE,
    _extract_masked_leg_mesh,
    check_skirt_fit,
    filter_leg_skin_triangles,
)
from lumina_compiler.gltf_io import quat_to_matrix  # noqa: E402

LEG_BONES = ("leftUpperLeg", "rightUpperLeg", "leftLowerLeg", "rightLowerLeg")


def _apply_quat_subtree(
    g: Gltf,
    world: List[np.ndarray],
    root_idx: int,
    quat_xyzw: Sequence[float],
    facing: int,
) -> List[np.ndarray]:
    q = list(quat_xyzw)
    if facing < 0:
        # VRM 0.x faces -Z: flip X and Z rotation components
        q = [-q[0], q[1], -q[2], q[3]]
    rot = quat_to_matrix(q)
    transform = np.eye(4, dtype=np.float64)
    transform[:3, :3] = rot
    pivot = world[root_idx][:3, 3]
    transform[:3, 3] = pivot - rot @ pivot
    posed = list(world)
    for idx in subtree(g.doc, root_idx):
        posed[idx] = transform @ world[idx]
    return posed


def check_skirt_on_motion_clips(
    recipe: Path,
    motion_paths: Sequence[Path],
) -> Dict[str, Any]:
    m = load_character_manifest(str(recipe))
    g, _ = compose_source(Gltf.load(m["_source_path"]), m, log=lambda _: None)
    parsed = parse_vrm(g)
    bones = parsed["humanoid"]
    facing = -1 if parsed["version"] == 0 else 1
    world = g.node_world_matrices()

    body_idx = None
    skirt_idx = None
    for i, node in enumerate(g.doc.get("nodes", [])):
        if "mesh" not in node:
            continue
        mname = g.doc["meshes"][node["mesh"]].get("name", "")
        if mname.startswith(GRAFT_GARMENT_PREFIX) and SKIRT_RE.search(mname):
            skirt_idx = i
        elif "skin" in node and "body" in mname.lower():
            body_idx = i
    assert body_idx is not None and skirt_idx is not None

    left_leg_nodes = set(subtree(g.doc, int(bones["leftUpperLeg"])))
    right_leg_nodes = set(subtree(g.doc, int(bones["rightUpperLeg"])))
    sel_prims, leg_masks = filter_leg_skin_triangles(g, body_idx, left_leg_nodes, right_leg_nodes)

    static_baseline = check_skirt_fit(recipe, ("rest", "stride", "knee", "crouch"))
    motion_results: Dict[str, Any] = {}

    for mp in motion_paths:
        clip = json.loads(mp.read_text(encoding="utf-8"))
        fc = int(clip["frame_count"])
        markers = clip.get("markers", {})
        sample_keys = {
            "start": 0,
            "strike": min(fc - 1, int(round(float(markers.get("strike", 0.25)) * (fc - 1)))),
            "contact": min(fc - 1, int(round(float(markers.get("contact", 0.5)) * (fc - 1)))),
            "recovery": min(fc - 1, int(round(float(markers.get("recover", markers.get("recovery", 0.75))) * (fc - 1)))),
            "end": fc - 1,
        }
        frames_out: Dict[str, Any] = {}
        worst_l = 0
        worst_r = 0
        worst_tot = 0
        worst_label = "start"

        for label, fidx in sample_keys.items():
            posed = world
            for bname in LEG_BONES:
                track = (clip.get("bones") or {}).get(bname)
                if track and fidx < len(track) and bname in bones:
                    posed = _apply_quat_subtree(g, posed, int(bones[bname]), track[fidx], facing)
            body_prims = read_prims_world(g, body_idx, posed)
            l_pos, l_tris = _extract_masked_leg_mesh(body_prims, sel_prims, leg_masks, "left")
            r_pos, r_tris = _extract_masked_leg_mesh(body_prims, sel_prims, leg_masks, "right")
            s_pos, s_tris = merge_prims(read_prims_world(g, skirt_idx, posed))
            ix_l = triangle_mesh_intersections(l_pos, l_tris, s_pos, s_tris)["intersecting_pairs"]
            ix_r = triangle_mesh_intersections(r_pos, r_tris, s_pos, s_tris)["intersecting_pairs"]
            tot = ix_l + ix_r
            frames_out[label] = {"frame": fidx, "left_pairs": ix_l, "right_pairs": ix_r, "total_pairs": tot}
            worst_l = max(worst_l, ix_l)
            worst_r = max(worst_r, ix_r)
            if tot > worst_tot:
                worst_tot = tot
                worst_label = label

        motion_results[mp.stem] = {
            "frames": frames_out,
            "worst_left_pairs": worst_l,
            "worst_right_pairs": worst_r,
            "worst_total_pairs": worst_tot,
            "worst_phase": worst_label,
        }

    return {
        "character": m.get("id", recipe.parent.name),
        "springs_ran": False,
        "springs_note": "Static per-frame quaternion LBS replay only; VRM/Lumina spring-bone chains and colliders did NOT run.",
        "static_probe_totals": {
            k: v["total_leg_vs_skirt_pairs"] for k, v in static_baseline["poses"].items()
        },
        "motion_clips": motion_results,
    }



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe",type=Path)
    parser.add_argument("clips",type=Path,nargs="+")
    args = parser.parse_args()
    print(json.dumps(check_skirt_on_motion_clips(args.recipe, args.clips),indent=2))
