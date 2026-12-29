# SPDX-License-Identifier: MPL-2.0
"""Rebuild the eight sample body recipes, measurement reports and silhouette sheet."""
import argparse
import json
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "compiler"))
from lumina_compiler.anatomy import measure_body
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.material_classifier import classify
from lumina_compiler.part_swap import compose_source, read_prims_world
from lumina_compiler.schemas import load_character_manifest
from lumina_compiler.vrm_parser import parse_vrm
from parts.audit_garments import probe

BUILDS = ("petite", "thin", "average", "bulky")
GROUPS = ("male", "female")


def project(g, rules, *, profile=False):
    world = g.node_world_matrices()
    parsed = parse_vrm(g)
    bones = parsed["humanoid"]
    facing = -1 if parsed["version"] == 0 else 1
    if not profile:
        for side, angle in (("left", -64), ("right", 64)):
            world = probe(g, world, int(bones[side + "UpperArm"]), 2, facing * angle)
    triangles = []
    for i, node in enumerate(g.doc["nodes"]):
        if "mesh" not in node:
            continue
        for p in read_prims_world(g, i, world):
            if p["material"] is None:
                continue
            mat = g.doc["materials"][p["material"]]
            if classify(mat.get("name", ""), rules, mat) in ("skin", "face"):
                triangles.append(p["pos"][p["tris"]])
    vertices = np.concatenate(triangles)
    vertices[:, :, 0] -= world[int(bones["hips"])][0, 3]
    if not profile:
        vertices[:, :, 1] -= vertices[:, :, 1].min()
    vertices[:, :, [0, 2]] *= facing
    return vertices


def build(folder):
    library = ROOT / "project/samples/library"
    folder.mkdir(parents=True, exist_ok=True)
    for group in GROUPS:
        base = library / "bases" / ("vroid_" + group)
        for build_name in BUILDS:
            key = group + "_" + build_name
            recipe = yaml.safe_load((base / "base.yaml").read_text())
            recipe["version"] = 1
            recipe["id"] = key
            recipe["base_body"] = os.path.relpath(base / recipe["base_body"], folder)
            template = library / "body_templates" / (key + ".yaml")
            recipe["body_template"] = os.path.relpath(template, folder)
            path = folder / (key + ".yaml")
            path.write_text(yaml.safe_dump(recipe, sort_keys=False))
            m = load_character_manifest(str(path))
            g, _ = compose_source(Gltf.load(m["_source_path"]), m, log=lambda msg: None)
            report = measure_body(g, m["material_profiles"])
            (folder / (key + ".json")).write_text(json.dumps(report, indent=2))
            np.save(folder / (key + ".npy"), project(g, m["material_profiles"]))
            print(key, report["geometry_height_m"], flush=True)


def draw_sheet(folder):
    image = Image.new("RGB", (1360, 1390), "#101922")
    pen = ImageDraw.Draw(image)
    paper, dim, accent = "#edf3fa", "#aabed0", "#f1bf72"

    def label(x, y, text, size=18, color=paper, bold=False):
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)
        except OSError:
            font = ImageFont.load_default()
        pen.text((x, y), text, font=font, fill=color)

    label(42, 25, "LUMINA    /    BODY STUDIES     01", 17, accent, True)
    label(42, 56, "Stature and build", 36, paper, True)
    label(585, 75, "One scale across both rows    /    25 cm grid    /    Front view", 20, dim)
    scale = 240
    for row, group in enumerate(GROUPS):
        top = 132 + 600 * row
        floor = top + 489
        for column, build_name in enumerate(BUILDS):
            key = group + "_" + build_name
            left = 38 + column * 324
            centre = left + 153
            report = json.loads((folder / (key + ".json")).read_text())
            points = np.load(folder / (key + ".npy"))
            reference = build_name == "average"
            pen.rounded_rectangle((left, top, left + 306, top + 575), radius=12,
                                  fill="#202e39" if reference else "#192631",
                                  outline=accent if reference else "#283946", width=2)
            label(left + 15, top + 13, build_name.title(), 21, accent if reference else paper, True)
            label(left + 213, top + 18, group.upper(), 15, dim, True)
            for grid in range(8):
                y = floor - grid * scale // 4
                pen.line((left + 15, y, left + 290, y), fill="#62788b" if grid == 0 else "#2d3e4b")
            mask = Image.new("L", (306 * 3, 437 * 3))
            brush = ImageDraw.Draw(mask)
            xy = np.rint((points[:, :, :2] * [scale, -scale] + [153, 437]) * 3).astype(int)
            for triangle in xy.reshape(-1, 6).tolist():
                brush.polygon(triangle, fill=255)
            mask = mask.resize((306, 437), Image.Resampling.LANCZOS)
            image.paste(accent if reference else "#93d6d0", (centre - 153, floor - 437, centre + 153, floor), mask)
            label(left + 15, floor + 12, "Height   %.0f cm" % (report["geometry_height_m"] * 100), 18, paper, True)
            values = [report["sections"][k]["skin"]["width_m"] * 100 for k in ("chest", "waist", "hip")]
            label(left + 15, floor + 44, "Widths   %.1f  /  %.1f  /  %.1f" % tuple(values), 17, dim)
    label(42, 1342, "Widths in cm at chest, waist and hip. Height includes hair and shoes, hidden here to show the body.", 19, dim)
    image.save(folder / "lineup.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / ".work/body_lineup")
    args = parser.parse_args()
    build(args.out)
    draw_sheet(args.out)
