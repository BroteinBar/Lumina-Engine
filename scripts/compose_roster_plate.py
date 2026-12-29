#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Compose a roster customisation plate from rendered stills (generic: every input is a CLI arg).

    compose_roster_plate.py --out plate.png \
        --row "Label|art.png|front.png|bust34.png|variant.png|battle.png" [--row ...] \
        [--headers "Original 2D art,Matched VRM front,..."] [--art-crop left_third]

Each row is one hero: the original drawing (the leftmost third of a turnaround sheet with
--art-crop left_third), then any number of Redot renders, each centre-cropped to the cell aspect."""
import argparse

from PIL import Image, ImageDraw, ImageFont

CELL_W, CELL_H, HEAD, LABEL_W = 360, 420, 30, 120


def fit(im: Image.Image, crop: str = "center") -> Image.Image:
    im = im.convert("RGB")
    if crop == "left_third":
        im = im.crop((0, 0, im.size[0] // 3, im.size[1]))
    w, h = im.size
    tw = int(h * CELL_W / CELL_H)
    if tw < w:
        x0 = (w - tw) // 2
        im = im.crop((x0, 0, x0 + tw, h))
    else:
        th = int(w * CELL_H / CELL_W)
        y0 = 0 if crop == "left_third" else (h - th) // 2     # a drawing keeps its head
        im = im.crop((0, y0, w, y0 + th))
    return im.resize((CELL_W, CELL_H), Image.LANCZOS)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--row", action="append", required=True)
    ap.add_argument("--headers", default="")
    ap.add_argument("--art-crop", default="left_third")
    a = ap.parse_args()
    rows = [r.split("|") for r in a.row]
    ncol = max(len(r) - 1 for r in rows)
    heads = a.headers.split(",") if a.headers else [""] * ncol
    S = Image.new("RGB", (LABEL_W + ncol * CELL_W, HEAD + len(rows) * CELL_H), (24, 24, 28))
    d = ImageDraw.Draw(S)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 17)
    except OSError:
        font = ImageFont.load_default()
    for c, h in enumerate(heads):
        d.text((LABEL_W + c * CELL_W + 8, 6), h, fill=(255, 230, 120), font=font)
    for r, row in enumerate(rows):
        y = HEAD + r * CELL_H
        d.text((8, y + CELL_H // 2 - 10), row[0], fill=(255, 255, 255), font=font)
        for c, path in enumerate(row[1:]):
            S.paste(fit(Image.open(path), a.art_crop if c == 0 else "center"), (LABEL_W + c * CELL_W, y))
    S.save(a.out)
    print("plate %dx%d -> %s" % (S.size[0], S.size[1], a.out))


if __name__ == "__main__":
    main()
