#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Hair facts of a VRM, for extracting its hair as a Lumina head attachment (generic: any VRM).

  chains   the model's spring chains whose joints all hang under the head (hair, ahoge, ribbons),
           by the node names the compiler gives them (sanitize_names), with their settings
  colors   each hair material's MToon colour (_Color, _ShadeColor): VRoid keeps the hair colour
           there, not in the glTF base colour, so the extractor bakes it into the texture
  head     the head bone's position and the face mesh's width at the head (for scale fitting)

    python vrm_hair_info.py model.vrm out.json"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "compiler"))
from lumina_compiler.gltf_io import Gltf  # noqa: E402
from lumina_compiler.mesh_pipeline import sanitize_names  # noqa: E402
from lumina_compiler.vrm_parser import parse_vrm  # noqa: E402


def main() -> None:
    src, out = sys.argv[1:3]
    g = Gltf.load(src)
    parsed = parse_vrm(g)
    names = sanitize_names([n.get("name") for n in g.doc["nodes"]])
    head = parsed["humanoid"]["head"]
    # every node under the head
    under, stack = set(), [head]
    while stack:
        n = stack.pop()
        for c in g.doc["nodes"][n].get("children", []):
            under.add(c)
            stack.append(c)
    chains = []
    for sp in parsed["springs"]:
        if all(j in under for j in sp["joints"]):
            c = dict(sp)
            c["joints"] = [names[j] for j in sp["joints"]]
            c.pop("colliders", None)
            chains.append(c)
    W = g.node_world_matrices()
    head_pos = W[head][:3, 3]
    # face mesh width at head height (VRoid: the mesh called Face*), for scale fitting
    width = None
    for ni, n in enumerate(g.doc["nodes"]):
        if "mesh" in n and "face" in (g.doc["meshes"][n["mesh"]].get("name") or "").lower():
            P = np.vstack([g.read_accessor(p["attributes"]["POSITION"]) for p in g.doc["meshes"][n["mesh"]]["primitives"]])
            band = P[np.abs(P[:, 1] - (head_pos[1] + 0.06)) < 0.02]
            if len(band):
                width = float(band[:, 0].max() - band[:, 0].min())
    colors = {}
    props = g.doc.get("extensions", {}).get("VRM", {}).get("materialProperties", [])
    for mp in props:
        if "hair" in (mp.get("name") or "").lower():
            vp = mp.get("vectorProperties", {})
            colors[mp["name"]] = {"color": vp.get("_Color", [1, 1, 1, 1]), "shade": vp.get("_ShadeColor", [0.8, 0.8, 0.8, 1])}
    json.dump({"source": os.path.basename(src), "vrm_version": parsed["version"], "head_node": names[head],
               "head_pos": [float(v) for v in head_pos], "face_width": width, "chains": chains, "colors": colors,
               "license": (parsed.get("meta") or {}).get("licenseName")}, open(out, "w"), indent=1)
    print("%s: %d hair chains, face width %s m, hair materials %s" % (os.path.basename(src), len(chains),
          None if width is None else round(width, 4), list(colors)))


if __name__ == "__main__":
    main()
