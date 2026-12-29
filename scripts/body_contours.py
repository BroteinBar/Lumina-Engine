# SPDX-License-Identifier: MPL-2.0
"""Sweep five surface controls on the same two bases as body_lineup.py."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from body_lineup import GROUPS, ROOT, Gltf, compose_source, load_character_manifest, measure_body, project
from lumina_compiler.schemas import CONTOUR_SCALES

FACTORS = (.8, 1., 1.2)


def build(folder):
    for group in GROUPS:
        recipe = folder / (group + "_bulky.yaml")
        for factor in FACTORS:
            m = load_character_manifest(str(recipe))
            m["proportions"].update(dict.fromkeys(CONTOUR_SCALES, factor))
            g, _ = compose_source(Gltf.load(m["_source_path"]), m, log=lambda msg: None)
            stem = f"{group}_contours_{factor:.1f}"
            report = measure_body(g, m["material_profiles"])
            (folder / (stem + ".json")).write_text(json.dumps(report, indent=2))
            np.save(folder / (stem + ".npy"), project(g, m["material_profiles"]))
            np.save(folder / (stem + "_side.npy"), project(g, m["material_profiles"], profile=True))
            print(stem, flush=True)


def draw_sheet(folder):
    image = Image.new("RGB", (1452, 1196), "#0e1823")
    pen = ImageDraw.Draw(image)
    gold = "#f7c579"

    def label(x, y, text, size=18, color="#dce9f4"):
        try:
            font = ImageFont.truetype("DejaVuSans.ttf", size)
        except OSError:
            font = ImageFont.load_default()
        pen.text((x, y), text, font=font, fill=color)

    label(36, 20, "LUMINA   /   BODY STUDIES     02", 17, gold)
    label(36, 48, "Shoulder line and torso profile", 32)
    label(673, 57, "Same bulky base in each row   /   All five controls varied together", 19)
    for row, group in enumerate(GROUPS):
        top = 107 + 506 * row
        for col, factor in enumerate(FACTORS):
            left = 34 + 466 * col
            stem = f"{group}_contours_{factor:.1f}"
            points = np.load(folder / (stem + ".npy"))
            report = json.loads((folder / (stem + ".json")).read_text())
            pen.rounded_rectangle((left, top, left + 448, top + 490), radius=10, fill="#1a2a39")
            label(left + 16, top + 14, group.upper(), 16)
            label(left + 320, top + 12, f"{factor:.2f} x", 21, gold)
            color = gold if col == 1 else "#91d8ce"
            side = np.load(folder / (stem + "_side.npy"))
            # Exclude distant hands and forearms seen end-on in the T-pose.
            side = side[np.abs(side[:, :, 0].mean(axis=1)) < report["joint_spans_m"]["shoulder"] * 1.2]
            y0 = report["sections"]["chest"]["y_m"]
            for axis, width, height, scale, yref, dx, dy in (
                    (0, 426, 165, 635, 148, 11, 51), (2, 180, 244, 404, 56, 12, 230)):
                mask = Image.new("L", (width * 3, height * 3))
                brush = ImageDraw.Draw(mask)
                if axis == 0:
                    coords = points[:, :, [0, 1]] - [0, y0 - side[:, :, 1].min()]
                else:
                    coords = side[:, :, [2, 1]] - [0, y0]
                xy = np.rint((coords * [scale, -scale] + [width/2, yref]) * 3).astype(int)
                for triangle in xy.reshape(-1, 6).tolist():
                    brush.polygon(triangle, fill=255)
                if axis == 2:
                    # A side silhouette spans the back-to-front envelope across the open arm cut.
                    pixels = np.asarray(mask) > 0
                    envelope = np.maximum.accumulate(pixels, axis=1) & np.maximum.accumulate(pixels[:, ::-1], axis=1)[:, ::-1]
                    mask = Image.fromarray(envelope.astype(np.uint8) * 255)
                mask = mask.resize((width, height), Image.Resampling.LANCZOS)
                x, y = left + dx, top + dy
                image.paste(color, (x, y, x + width, y + height), mask)
            pen.line((left + 15, top + 223, left + 432, top + 223), fill="#3c5366")
            for index, (key, name) in enumerate((("chest", "Chest"), ("waist", "Waist"), ("hip", "Hip"))):
                depth = report["sections"][key]["skin"]["depth_m"]
                y = top + 289 + index * 45
                label(left + 200, y, name, 17)
                label(left + 308, y, f"{depth * 100:.1f} cm", 17, color)
            label(left + 201, top + 252, "PROFILE DEPTH", 15, "#94afc5")
    label(36, 1132, "Front detail above, side view below. The figure faces right. Depth spans the full skin section at each level.", 18)
    image.save(folder / "contours.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / ".work/body_lineup")
    args = parser.parse_args()
    build(args.out)
    draw_sheet(args.out)
