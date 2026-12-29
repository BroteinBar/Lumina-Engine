# SPDX-License-Identifier: MPL-2.0
"""Measure fitted garment deformation in a character recipe or compiled humanoid bundle."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "compiler"))
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.part_swap import GRAFT_GARMENT_PREFIX, compose_source, read_prims_world, subtree
from lumina_compiler.schemas import load_character_manifest
from lumina_compiler.vrm_parser import parse_vrm


def probe(g, world, root, axis, degrees):
    """Rotate a joint subtree about its rest pivot in world space."""
    c, s = np.cos(np.deg2rad(degrees)), np.sin(np.deg2rad(degrees))
    i, j = (axis + 1) % 3, (axis + 2) % 3
    transform = np.eye(4)
    transform[i, i] = transform[j, j] = c
    transform[i, j], transform[j, i] = -s, s
    pivot = world[root][:3, 3]
    transform[:3, 3] = pivot - transform[:3, :3] @ pivot
    posed = list(world)
    for index in subtree(g.doc, root):
        posed[index] = transform @ world[index]
    return posed


def measure(rest, posed, plot=None):
    displacement, strain = [], []
    for a, b in zip(rest, posed):
        faces = a["tris"]
        used = np.unique(faces)
        displacement.append(np.linalg.norm(b["pos"][used] - a["pos"][used], axis=1))
        lengths = []
        for p in (a, b):
            corners = p["pos"][faces]
            lengths.append(np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2))
        # Ignore very short edges where small absolute errors dominate the ratio.
        valid = lengths[0] >= 0.001
        change = np.zeros_like(lengths[0])
        change[valid] = np.abs(lengths[1][valid] / lengths[0][valid] - 1)
        strain.append(change[valid])
        if plot is not None:
            plot.append((corners, (change > 0.2).any(axis=1)))
    delta = np.concatenate(displacement)
    change = np.concatenate(strain)
    return {"max_motion_mm": round(float(delta.max()) * 1000, 3),
            "vertices_over_1mm": int((delta > 0.001).sum()),
            "edges_tested": len(change),
            "edges_changed_over_20pct": int((change > 0.2).sum())}


def draw_row(name, plots, facing):
    """Orthographic triangle silhouettes. Draw flagged triangles last, including hidden ones."""
    row = Image.new("RGB", (1200, 236), "#101824")
    pen = ImageDraw.Draw(row)
    pen.text((14, 8), name, fill="white")
    for column, (bone, plot) in enumerate(plots.items()):
        horizontal = 2 if bone.endswith("Leg") else 0
        points = np.concatenate([p[:, :, [horizontal, 1]] for p, _ in plot]) * [facing, -1]
        flags = np.concatenate([flag for _, flag in plot])
        lo, hi = points.min(axis=(0, 1)), points.max(axis=(0, 1))
        scale = np.min([276, 166] / np.maximum(hi - lo, 1e-6))
        xy = ((points - (lo + hi) / 2) * scale + [150 + 300 * column, 140]).round().astype(int)
        pen.text((14 + 300 * column, 32), bone, fill="#c1d2e2")
        for flagged, color in [(False, "#66cfca"), (True, "#ff815c")]:
            for triangle in xy[flags == flagged].reshape(-1, 6).tolist():
                pen.polygon(triangle, fill=color)
    return row


def audit(source, sheet=None):
    if source.is_dir():
        rig = json.loads((source / "lumina_rig.json").read_text())
        g = Gltf.load(str(source / rig["model_file"]))
        character = rig["character_id"]
        bones = {}
        for bone, name in rig["humanoid_bones"].items():
            if bone in ("LeftUpperLeg", "RightUpperLeg", "LeftUpperArm", "RightUpperArm"):
                bones[bone], = [i for i, n in enumerate(g.doc["nodes"]) if n.get("name") == name]
        facing = 1
    else:
        recipe = load_character_manifest(str(source))
        character = recipe["id"]
        g, _ = compose_source(Gltf.load(recipe["_source_path"]), recipe, log=lambda msg: None)
        parsed = parse_vrm(g)
        bones = {k[0].upper() + k[1:]: int(v) for k, v in parsed["humanoid"].items()}
        # VRM 0.x faces -Z before compilation. Both X and Z rotation axes flip.
        facing = -1 if parsed["version"] == 0 else 1
    world = g.node_world_matrices()
    nodes = g.doc["nodes"]
    poses = {}
    for side in ("Left", "Right"):
        for limb, axis, angle in (("UpperLeg", 0, -60), ("UpperArm", 2, -60 if side == "Left" else 60)):
            bone = side + limb
            poses[bone] = probe(g, world, bones[bone], axis, facing * angle)
    garments, rows = [], []
    for i, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        name = g.doc["meshes"][node["mesh"]].get("name", "")
        if not name.startswith(GRAFT_GARMENT_PREFIX):
            continue
        rest = read_prims_world(g, i, world)
        name = name[len(GRAFT_GARMENT_PREFIX):]
        plots = {key: [] if sheet else None for key in poses}
        probes = {key: measure(rest, read_prims_world(g, i, pose), plots[key]) for key, pose in poses.items()}
        garments.append({"mesh": name, "triangles": sum(len(p["tris"]) for p in rest), "probes": probes})
        if sheet:
            rows.append(draw_row(name, plots, facing))
    if not garments:
        raise ValueError("No fitted garment meshes in this character")
    if sheet:
        image = Image.new("RGB", (1200, 40 + len(rows) * 238), "#273749")
        ImageDraw.Draw(image).text((14, 12), f"{character}    |    Orange indicates a triangle with an edge "
                                   "changing length by over 20%    |    Each view fits its own bounds", fill="white")
        for index, row in enumerate(rows):
            image.paste(row, (0, 40 + 238 * index))
        image.save(sheet)
    return {"version": 1, "character": character, "garments": garments}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Character YAML or compiled bundle directory")
    parser.add_argument("--sheet", type=Path, help="Write a diagnostic PNG of the four poses per mesh")
    args = parser.parse_args()
    print(json.dumps(audit(args.source, args.sheet), indent=2))
