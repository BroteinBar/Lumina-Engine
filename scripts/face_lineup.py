# SPDX-License-Identifier: MPL-2.0
"""Local, unlit orthographic geometry review for VRoid eye controls."""

import sys
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "compiler"))
from lumina_compiler.face_shape import face_layout
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.part_swap import compose_source


def render(g, cache, weight, center, *, yaw=0, portrait=False, expression=None):
    parts, slots, roles = face_layout(g)
    first = parts[0]
    mesh = next(m for m in g.doc["meshes"] if m["primitives"] is parts)
    names = mesh.get("extras", {}).get("targetNames") or first["extras"]["targetNames"]
    strengths = [(slots["EYE_Close"], weight)]
    for suffix, strength in (expression or {}).items():
        strengths.append((next(j for j, name in enumerate(names) if name.endswith(suffix)), strength))
    streams, coords, offsets = [], [], {}
    for part in parts:
        attr = part["attributes"]
        key = attr["POSITION"]
        if key in offsets:
            continue
        offsets[key] = sum(map(len, streams))
        points = g.read_accessor(key).copy()
        for slot, strength in strengths:
            points += strength * g.read_accessor(part["targets"][slot]["POSITION"])
        streams.append(points)
        coords.append(g.read_accessor(attr["TEXCOORD_0"]))
    v, uv = np.concatenate(streams), np.concatenate(coords)
    w, h = 680, 336
    xy = (v[:, :2] - center) * [3800, -3800] + [w / 2, h / 2]
    if portrait:
        w, h = 520, 560
        angle = np.radians(yaw)
        x, z = v[:, 0].copy() - center[0], v[:, 2].copy() + 0.035
        v[:, 0] = x * np.cos(angle) - z * np.sin(angle)
        v[:, 2] = x * np.sin(angle) + z * np.cos(angle)
        xy = (v[:, :2] - [0, center[1] - 0.003]) * [1850, -1850] + [w / 2, h / 2]
    depth = np.full((h, w), np.inf)
    rgb = np.full((h, w, 3), 42, np.uint8)
    for p in parts:
        mat = g.doc["materials"][p["material"]]
        tex = mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        if tex not in cache:
            source = g.doc["textures"][tex]["source"]
            cache[tex] = np.asarray(Image.open(BytesIO(g.image_bytes(source)[0])).convert("RGBA"))
        pixels = cache[tex]
        tri = g.read_accessor(p["indices"]).reshape(-1, 3).astype(int) + offsets[p["attributes"]["POSITION"]]
        lo = np.maximum(np.ceil(xy[tri].min(1)).astype(int), 0)
        hi = np.minimum(np.floor(xy[tri].max(1)).astype(int), [w - 1, h - 1])
        for j in np.flatnonzero((hi >= lo).all(1)):
            ids = tri[j]
            a, b, c = xy[ids]
            dx, dy = b - a
            ex, ey = c - a
            det = dx * ey - dy * ex
            if abs(det) < 1e-8:
                continue
            x0, y0 = lo[j]
            x1, y1 = hi[j]
            yy, xx = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
            u = ((xx - a[0]) * ey - (yy - a[1]) * ex) / det
            t = ((yy - a[1]) * dx - (xx - a[0]) * dy) / det
            inside = (u >= 0) & (t >= 0) & (u + t <= 1)
            x, y = xx[inside], yy[inside]
            weights = np.column_stack([(1 - u - t)[inside], u[inside], t[inside]])
            z = weights @ v[ids, 2]
            s, r = ((weights @ uv[ids] % 1) * pixels.shape[1::-1]).astype(int).T
            rgba = pixels[r, s]
            ok = (z < depth[y, x]) & (rgba[:, 3] >= 100)
            depth[y[ok], x[ok]] = z[ok]
            rgb[y[ok], x[ok]] = rgba[ok, :3]
    return Image.fromarray(rgb).resize((w // 2, h // 2), Image.Resampling.LANCZOS)


def main():
    if "--catalog" in sys.argv:
        from lumina_compiler.face_recipe import RANGES

        for group, file in (("male", "HairSample_Male"), ("female", "Sendagaya_Shino")):
            src = Gltf.load(str(ROOT / "project/samples/raw/vroid" / (file + ".vrm")))
            parts, _, roles = face_layout(src)
            white = src.read_accessor(parts[0]["attributes"]["POSITION"])[roles["EyeWhite"], :2]
            center = (white.min(0) + white.max(0)) / 2
            folder = ROOT / ".work/face_lineup" / group
            folder.mkdir(parents=True, exist_ok=True)
            for page in range(0, len(RANGES), 5):
                if "--page" in sys.argv and page // 5 != int(sys.argv[sys.argv.index("--page") + 1]):
                    continue
                path = folder / f"{page // 5:02}.png"
                if path.exists() and "--resume" in sys.argv:
                    continue
                keys = list(RANGES)[page : page + 5]
                sheet = Image.new("RGB", (1596, 58 + 324 * len(keys)), "#111c28")
                pen = ImageDraw.Draw(sheet)
                font = ImageFont.truetype("DejaVuSans.ttf", 20)
                pen.text(
                    (18, 12),
                    f"LUMINA    /    {group.upper()}     /    {page // 5 + 1:02}          Low                                          Neutral                                          High",
                    font=font,
                    fill="#eff4ff",
                )
                for row, key in enumerate(keys):
                    lo, hi = RANGES[key]
                    for col, value in enumerate((lo, 0, hi)):
                        g, _ = compose_source(src, {"face_shape": {key: value}})
                        x, y = 9 + col * 528, 58 + row * 324
                        pen.text((x + 6, y), f"{key}    {value:+.2f}", font=font, fill="#ffc679")
                        cache = {}
                        for j, yaw in enumerate(
                            (0, 80 if key.startswith(("nose", "chin", "lip", "forehead", "ear")) else 35)
                        ):
                            sheet.paste(
                                render(g, cache, 0, center, portrait=True, yaw=yaw), (x + j * 260, y + 32)
                            )
                sheet.save(path)
                print(path, flush=True)
        return
    folder = ROOT / ".work/face_lineup"
    folder.mkdir(parents=True, exist_ok=True)
    studies = [
        ("Lid opening", "lid_opening", -0.32, 0.12),
        ("Outer corner", "outer_corner", -0.10, 0.10),
        ("Inner brow", "inner_brow", -0.14, 0.14),
    ]
    for group, file in (("male", "HairSample_Male"), ("female", "Sendagaya_Shino")):
        src = Gltf.load(str(ROOT / "project/samples/raw/vroid" / (file + ".vrm")))
        parts, _, roles = face_layout(src)
        v = src.read_accessor(parts[0]["attributes"]["POSITION"])[roles["EyeWhite"], :2]
        center = (v.min(0) + v.max(0)) / 2 + [0, 0.009]
        sheet = Image.new("RGB", (1110, 1330), "#111c28")
        draw = ImageDraw.Draw(sheet)

        def label(x, y, msg, size=18, color="#e6edf5"):
            draw.text((x, y), msg, fill=color, font=ImageFont.truetype("DejaVuSans.ttf", size))

        label(30, 18, "LUMINA    /    " + group.upper() + "     •     Rest, half blink and full blink", 26)
        cache = {}
        for row, (title, key, low, high) in enumerate(studies):
            top = 76 + row * 414
            for col, val in enumerate((low, 0, high)):
                x = 26 + 358 * col
                label(x, top, title + "   " + (f"{val:+.2f}" if val else "base"), 20, "#ffc679")
                g, _ = compose_source(src, {"face_shape": {key: val}})
                for k, weight in enumerate((0, 0.5, 1)):
                    tile = render(g, cache, weight, center)
                    if k:
                        tile = tile.crop((0, 60, 340, 147))
                    sheet.paste(tile, (x, top + [37, 210, 302][k]))
        sheet.save(folder / (group + ".png"))
        print(group, flush=True)


if __name__ == "__main__":
    main()
