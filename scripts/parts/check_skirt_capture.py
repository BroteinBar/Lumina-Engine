# SPDX-License-Identifier: MPL-2.0
"""Check leg intersections from Redot contact_review.gd skeletal captures."""
import argparse
import json
from pathlib import Path

import numpy as np

from audit_garments import Gltf, read_prims_world, subtree
from check_clearance import merge_prims, triangle_mesh_intersections
from check_skirt_fit import SKIRT_RE, filter_leg_skin_triangles, _extract_masked_leg_mesh


def inspect(bundle, capture):
    g = Gltf.load(str(bundle/"model.glb"))
    names = json.loads((bundle/"lumina_rig.json").read_text())["humanoid_bones"]
    nodes = g.doc["nodes"]
    ids = {node.get("name"):i for i,node in enumerate(nodes)}
    legs = [set(subtree(g.doc, ids[names[side+"UpperLeg"]])) for side in ("Left","Right")]
    meshes = {i:g.doc["meshes"][n["mesh"]]["name"] for i,n in enumerate(nodes) if "mesh" in n}
    body, = [i for i,name in meshes.items() if "body" in name.lower()]
    skirt, = [i for i,name in meshes.items() if SKIRT_RE.search(name)]
    selection, masks = filter_leg_skin_triangles(g, body, *legs)
    required = {nodes[j]["name"] for mesh in (body,skirt)
                for j in g.doc["skins"][nodes[mesh]["skin"]]["joints"]}
    result = {}
    for tick, bones in capture["frames"].items():
        world = list(g.node_world_matrices())
        for name in required:
            matrix = np.asarray(bones[name],dtype=float)
            if matrix.shape != (4,4) or not np.isfinite(matrix).all():
                raise ValueError(f"Invalid transform for {name}")
            world[ids[name]] = matrix
        cloth = merge_prims(read_prims_world(g,skirt,world))
        skin = read_prims_world(g,body,world)
        row = {}
        for side in ("left","right"):
            leg = _extract_masked_leg_mesh(skin,selection,masks,side)
            if not len(leg[1]):
                raise ValueError(f"No {side} leg triangles")
            row[side] = triangle_mesh_intersections(*leg,*cloth)["intersecting_pairs"]
        result[tick] = row
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.bundle,json.loads(args.capture.read_text()))))
