#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Filmstrip sheet of move_sheet.gd frames: one row per view, the contact frame outlined.

    filmstrip.py <frames dir> <clip id> <out.png> [--views side,front34] [--cell 200x260] [--max 16]
"""
import argparse
import glob
import json
import os
import re

from PIL import Image, ImageDraw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("clip")
    ap.add_argument("out")
    ap.add_argument("--views", default="side,front34")
    ap.add_argument("--cell", default="200x260")
    ap.add_argument("--max", type=int, default=16)
    a = ap.parse_args()
    cw, ch = (int(v) for v in a.cell.split("x"))
    meta = json.load(open(os.path.join(a.dir, a.clip + ".json")))
    contact_tick = meta["markers"].get("contact", 0) * (meta["ticks"] - 1)
    views = a.views.split(",")
    ticks = sorted({int(re.search(r"_t(\d+)\.png$", f).group(1)) for f in glob.glob(os.path.join(a.dir, a.clip + "_" + views[0] + "_t*.png"))})
    if len(ticks) > a.max:
        step = len(ticks) / a.max
        keep = sorted({ticks[int(i * step)] for i in range(a.max)} | {min(ticks, key=lambda t: abs(t - contact_tick))})
        ticks = keep
    near = min(ticks, key=lambda t: abs(t - contact_tick))
    sheet = Image.new("RGB", (cw * len(ticks), ch * len(views) + 18), (16, 16, 20))
    d = ImageDraw.Draw(sheet)
    for r, v in enumerate(views):
        for c, t in enumerate(ticks):
            im = Image.open(os.path.join(a.dir, "%s_%s_t%03d.png" % (a.clip, v, t))).convert("RGB")
            w, h = im.size
            box_h = int(h * 0.9)
            box_w = int(box_h * cw / ch)
            im = im.crop((w // 2 - box_w // 2, int(h * 0.05), w // 2 + box_w // 2, int(h * 0.05) + box_h)).resize((cw, ch))
            sheet.paste(im, (c * cw, 18 + r * ch))
            if t == near:
                d.rectangle((c * cw, 18 + r * ch, c * cw + cw - 1, 18 + r * ch + ch - 1), outline=(255, 60, 60), width=3)
            if r == 0:
                d.text((c * cw + 4, 3), "t%d" % t, fill=(230, 230, 230))
    d.text((cw * len(ticks) - 330, 3), a.clip, fill=(255, 220, 120))
    sheet.save(a.out)
    print(a.out)


if __name__ == "__main__":
    main()
