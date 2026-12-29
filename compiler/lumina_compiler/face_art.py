# SPDX-License-Identifier: MPL-2.0
"""Offline VRoid material operations. All output is baked into the composed copy."""

from io import BytesIO

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter

from .face_recipe import LAYERS
from .face_shape import face_layout
from .schemas import ManifestError


def _colour(art, key):
    return np.array(ImageColor.getrgb(art[key]), dtype=np.float32)


def _eyes(image, art, shape, highlight):
    # Two side-by-side UV islands. Resample each independently to avoid cross-bleed.
    out = Image.new("RGBA", image.size)
    w, h = image.width // 2, image.height
    for i in range(2):
        tile = image.crop((i * w, 0, (i + 1) * w, h))
        box = tile.getbbox()
        if not box:
            continue
        x0, y0, x1, y1 = box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        yy, xx = np.indices((h, w), dtype=np.float32)
        scale = 1 + shape.get("iris_scale", 0)
        if highlight:
            scale *= art.get("highlight_scale", 1)
            xx -= art.get("highlight_x", 0) * w
            yy += art.get("highlight_y", 0) * h
        u, v = (xx - cx) / scale, (yy - cy) / scale
        r = np.hypot(u * 2 / (x1 - x0), v * 2 / (y1 - y0))
        if not highlight:
            center = np.clip(1 - r / 0.64, 0, 1)
            stretch = {"slit": 0.28, "oval": 0.7, "round": 1}[
                art.get("pupil_shape", "round")
            ]
            u /= 1 + center * ((1 + shape.get("pupil_scale", 0)) * stretch - 1)
            v /= 1 + center * shape.get("pupil_scale", 0)
        x = np.rint(u + cx).astype(int)
        y = np.rint(v + cy).astype(int)
        pixels = np.asarray(tile)[y.clip(0, h - 1), x.clip(0, w - 1)].astype(np.float32)
        pixels[(x < 0) | (x >= w) | (y < 0) | (y >= h), 3] = 0
        rgb = pixels[:, :, :3]
        if highlight:
            pattern = art.get("highlight_pattern", "original")
            if pattern == "none":
                pixels[:, :, 3] = 0
            elif pattern == "twin":
                # Add a smaller glint below and to the right of the original.
                extra = np.hypot(u - 0.09 * w, v - 0.07 * h) < 0.024 * min(w, h)
                pixels[extra] = 255
            if "highlight_color" in art:
                rgb[:] = _colour(art, "highlight_color")
            pixels[:, :, 3] *= art.get("highlight_intensity", 1)
        else:
            if "iris_color" in art:
                light = rgb.mean(2) / 150
                keep = (light > 0.25) & (light < 1.55)
                rgb[keep] = light[keep, None] * _colour(art, "iris_color")
            rgb *= 1 + art.get("iris_gradient", 0) * v[:, :, None] / h
            if "iris_ring" in art:
                rgb[r > 0.87] = _colour(art, "iris_ring")
            if "pupil_color" in art:
                rgb[np.hypot(u * 2 / (x1 - x0), v * 2 / (y1 - y0)) < 0.23] = _colour(
                    art, "pupil_color"
                )
        out.paste(Image.fromarray(pixels.clip(0, 255).astype("uint8")), (i * w, 0))
    return out


def _ink(image, art, shape, kind, fallback):
    brow = kind == "brow"
    lash = kind == "lash" or fallback
    weight = shape.get("brow_thickness" if brow else "liner_weight", 0)
    if lash:
        weight += shape.get("lash_thickness", 0)
    radius = round(abs(weight) * 9)
    alpha = image.getchannel("A")
    if radius:
        alpha = alpha.filter(
            (ImageFilter.MaxFilter if weight > 0 else ImageFilter.MinFilter)(
                2 * radius + 1
            )
        )
    a = np.asarray(alpha).astype(float)
    h, w = a.shape
    x = np.arange(w)
    outer = np.abs(x / (w - 1) - 0.5) * 2
    if brow and shape.get("brow_taper"):
        # The two VRoid brow islands point away from the texture centre.
        # Scale each column around its own ink centre to preserve the arch.
        mass = a.sum(axis=0)
        rows = np.arange(h)[:, None]
        centre = (rows * a).sum(axis=0) / np.maximum(mass, 1)
        taper = shape["brow_taper"]
        scale = 1 + taper * (1 - 2 * np.clip((outer - 0.1) / 0.8, 0, 1))
        source = centre + (rows - centre) / scale
        lo = np.floor(source).astype(int)
        frac = source - lo
        a = a[lo.clip(0, h - 1), x] * (1 - frac) + a[(lo + 1).clip(0, h - 1), x] * frac
        a[(source < 0) | (source > h - 1)] = 0
    if lash:
        a *= art.get("lash_density", 1)
        ix = np.rint(
            x - (x - w / 2) * outer**2 * shape.get("lash_extension", 0) * 0.25
        ).astype(int)
        iy = np.rint(
            h * 0.52
            + (np.arange(h) - h * 0.52) / (1 + shape.get("lash_length", 0) * 0.5)
        ).astype(int)
        a = a[iy.clip(0, h - 1)][:, ix.clip(0, w - 1)]
    key = kind + "_color"
    if fallback and "lash_color" in art and key not in art:
        key = "lash_color"
    if key in art:
        image = Image.new("RGBA", image.size, art[key])
    image.putalpha(Image.fromarray(a.clip(0, 255).astype("uint8")))
    return image


def _planes(image, strength):
    """Facial plane accents on the VRoid sample atlas, leaving the mouth seam free."""
    w, h = image.size
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)

    def plane(points, alpha, light=False):
        tint = (255, 197, 134) if light else (35, 16, 16)
        draw.polygon(
            [(round(x * w), round(y * h)) for x, y in points],
            fill=(*tint, int(strength * alpha)),
        )

    for sign in (-1, 1):

        def half(points, alpha, sign=sign):
            plane([(0.5 + sign * x, y) for x, y in points], alpha)

        half(
            [
                (0.024, 0.466),
                (0.09, 0.463),
                (0.19, 0.443),
                (0.26, 0.485),
                (0.22, 0.509),
                (0.12, 0.525),
                (0.059, 0.53),
            ],
            148,
        )
        half(
            [
                (0.233, 0.55),
                (0.176, 0.589),
                (0.088, 0.571),
                (0.054, 0.548),
                (0.079, 0.583),
                (0.158, 0.604),
            ],
            93,
        )
        half([(0.081, 0.573), (0.188, 0.635), (0.136, 0.609)], 91)
        half([(0.19, 0.64), (0.292, 0.571), (0.242, 0.625), (0.185, 0.734)], 92)
        half([(0.044, 0.668), (0.098, 0.71), (0.15, 0.795), (0.116, 0.759)], 149)
        half([(0.013, 0.69), (0.05, 0.654), (0.042, 0.687), (0.0, 0.707)], 177)
    plane(
        [(0.48, 0.476), (0.465, 0.56), (0.45, 0.64), (0.478, 0.666), (0.488, 0.553)], 88
    )
    plane([(0.505, 0.666), (0.52, 0.559), (0.539, 0.64), (0.532, 0.668)], 37, True)
    plane([(0.484, 0.68), (0.495, 0.675), (0.525, 0.667), (0.511, 0.683)], 90, True)
    plane([(0.365, 0.224), (0.373, 0.261), (0.345, 0.314), (0.357, 0.261)], 63, True)
    plane([(0.601, 0.351), (0.675, 0.379), (0.662, 0.363)], 85)
    return Image.alpha_composite(
        image, layer.filter(ImageFilter.GaussianBlur(w * 0.0014))
    )


def _age_marks(image, strength):
    """Tapered creases, recessed planes and scattered pigment on the sample face UV."""
    w, h = image.size
    layer = Image.new("RGBA", image.size)
    pen = ImageDraw.Draw(layer)

    def line(points, alpha, width=2):
        pts = np.array(points) * [w, h]
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            weight = np.sin(np.pi * (i + 0.5) / (len(pts) - 1)) ** 0.6
            pen.line(
                [tuple(a), tuple(b)],
                fill=(48, 21, 15, round(strength * alpha * weight)),
                width=max(1, round(w * width / 1024 * weight)),
            )

    for sign in (-1, 1):

        def side(pts, sign=sign):
            return [(0.5 + sign * x, y) for x, y in pts]

        for pts in [
            [
                (0.07, 0.475),
                (0.145, 0.462),
                (0.235, 0.48),
                (0.18, 0.531),
                (0.085, 0.53),
            ],
            [(0.272, 0.584), (0.207, 0.652), (0.181, 0.74), (0.185, 0.659)],
            [(0.014, 0.485), (0.055, 0.477), (0.03, 0.62), (0.012, 0.64)],
        ]:
            pen.polygon(
                [(x * w, y * h) for x, y in side(pts)],
                fill=(46, 20, 15, int(110 * strength)),
            )
    image = Image.alpha_composite(
        image, layer.filter(ImageFilter.GaussianBlur(w * 0.009))
    )
    layer = Image.new("RGBA", image.size)
    pen = ImageDraw.Draw(layer)
    line(
        [
            (0.34, 0.295),
            (0.39, 0.299),
            (0.45, 0.311),
            (0.524, 0.314),
            (0.59, 0.303),
            (0.63, 0.292),
        ],
        180,
    )
    line(
        [(0.38, 0.343), (0.426, 0.347), (0.477, 0.362), (0.54, 0.355), (0.606, 0.335)],
        210,
        2.6,
    )
    line([(0.422, 0.37), (0.46, 0.377), (0.499, 0.384), (0.55, 0.374)], 145)
    rng = np.random.default_rng(67)
    for sign in (-1, 1):

        def stroke(pts, alpha=190, width=2, sign=sign):
            line(
                [(0.5 + sign * x, y + (0.003 if sign < 0 else 0)) for x, y in pts],
                alpha,
                width,
            )

        stroke([(0.011, 0.46), (0.017, 0.427), (0.039, 0.401), (0.043, 0.374)], 230, 3)
        stroke(
            [
                (0.074, 0.57),
                (0.114, 0.589),
                (0.154, 0.596),
                (0.2, 0.587),
                (0.222, 0.567),
            ],
            210,
        )
        stroke([(0.105, 0.601), (0.147, 0.615), (0.179, 0.611), (0.201, 0.599)], 120)
        stroke([(0.218, 0.544), (0.248, 0.535), (0.288, 0.515)])
        stroke([(0.224, 0.556), (0.26, 0.563), (0.299, 0.587)])
        stroke([(0.287, 0.572), (0.234, 0.624), (0.197, 0.667), (0.174, 0.726)], 178, 3)
        stroke([(0.047, 0.656), (0.054, 0.69), (0.087, 0.72), (0.116, 0.772)], 210, 3)
        stroke([(0.012, 0.682), (0.034, 0.69), (0.054, 0.675), (0.055, 0.65)], 212, 3)
        for _ in range(32):
            x = (0.5 + sign * rng.uniform(0.16, 0.248)) * w
            y = rng.uniform(0.59, 0.665) * h
            r = rng.uniform(0.6, 2.5) * w / 1024
            pen.ellipse(
                (x - r, y - r, x + r, y + r),
                fill=(65, 28, 17, int(strength * rng.uniform(30, 110))),
            )
    return Image.alpha_composite(
        image, layer.filter(ImageFilter.GaussianBlur(w * 0.00055))
    )


def _details(image, art):
    """Small pigment marks in the shared VRoid face atlas, before hand-painted layers."""
    if art.get("plane_ink"):
        image = _planes(image, art["plane_ink"])
    if art.get("age_marks"):
        image = _age_marks(image, art["age_marks"])
    density = art.get("freckle_density", 0)
    nose = art.get("nose_ink", 0)
    mouth = art.get("mouth_ink", 0)
    beard = art.get("beard_opacity", 0)
    if not (density or nose or mouth or beard):
        return image
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    w, h = image.size
    rng = np.random.default_rng(int(art.get("freckle_seed", 0)))
    color = ImageColor.getrgb(art.get("freckle_color", "#943D22"))
    for _ in range(round(210 * density)):
        u = rng.uniform(-0.186, 0.186)
        v = 0.628 + 0.14 * abs(u) + rng.normal(0, 0.014)
        radius = rng.uniform(0.0012, 0.0039)
        x, y = (0.5 + u) * w, v * h
        draw.ellipse(
            (x - radius * w, y - radius * h, x + radius * w, y + radius * h),
            fill=(*color, int(rng.uniform(85, 210))),
        )
    if nose:
        draw.line(
            [
                (int(w * x), int(h * y))
                for x, y in ((0.485, 0.677), (0.5, 0.686), (0.512, 0.679))
            ],
            fill=(
                *ImageColor.getrgb(art.get("nose_color", "#743C32")),
                round(255 * nose),
            ),
            width=max(1, round(w * 0.003)),
        )
    if mouth:
        # Darken the existing seam, including its corners, without drawing
        # across the opening when an expression moves the lip vertices.
        y0, y1 = int(h * 0.74), int(h * 0.775)
        x0, x1 = int(w * 0.41), int(w * 0.59)
        if y1 > y0 and x1 > x0:
            crop = np.array(image.crop((x0, y0, x1, y1)))
            light = crop[:, :, :3].mean(axis=2)
            contrast = np.maximum(0, np.percentile(light, 80, axis=0) - light)
            amount = mouth * np.clip(contrast / 32, 0, 1)
            crop[:, :, :3] = crop[:, :, :3] * (1 - 0.72 * amount[:, :, None])
            image.paste(Image.fromarray(crop), (x0, y0))
    if beard:
        color = ImageColor.getrgb(art.get("beard_color", "#49352C"))
        # Both halves surround a clear mouth island. Keep the moustache off
        # the lip seam so that it follows the upper lip during speech.
        outline = [
            (0, 0.71),
            (0.035, 0.708),
            (0.085, 0.733),
            (0.113, 0.752),
            (0.152, 0.728),
            (0.21, 0.656),
            (0.22, 0.77),
            (0.15, 0.87),
            (0, 0.905),
            (0, 0.805),
            (0.04, 0.808),
            (0.082, 0.784),
            (0.09, 0.765),
            (0.066, 0.749),
            (0.022, 0.74),
            (0, 0.731),
        ]
        for sign in (-1, 1):
            draw.polygon(
                [(w * (0.5 + sign * x), h * y) for x, y in outline],
                fill=(*color, round(255 * beard)),
            )
            for j in range(21):
                x = 0.5 + sign * (0.008 + j * 0.006)
                y = 0.824 - 0.046 * (j / 20) ** 2
                draw.line(
                    [(x * w, y * h), ((x - sign * 0.012) * w, (y + 0.038) * h)],
                    fill=(*(int(v * 0.72) for v in color), round(255 * beard)),
                    width=max(1, round(w * 0.002)),
                )
    return Image.alpha_composite(image, layer)


def _skin(image, art):
    if "skin_color" in art or "shadow_color" in art:
        pixels = np.asarray(image).copy()
        rgb = pixels[:, :, :3].astype(np.float32)
        light = rgb.mean(2)
        ref = np.percentile(light, 75)
        lit = (
            _colour(art, "skin_color")
            if "skin_color" in art
            else np.median(rgb.reshape(-1, 3), 0)
        )
        shadow = _colour(art, "shadow_color") if "shadow_color" in art else lit * 0.72
        mix = np.clip((light - ref * 0.72) / max(1, ref * 0.28), 0, 1)[:, :, None]
        tint = shadow * (1 - mix) + lit * mix
        pixels[:, :, :3] = (
            tint
            * (light / np.maximum(1, ref * (0.72 + 0.28 * mix[:, :, 0])))[:, :, None]
        ).clip(0, 255)
        # Keep the line work of the base atlas through the colour transfer.
        detail = rgb - light[:, :, None]
        pixels[:, :, :3] = (pixels[:, :, :3].astype(float) + 0.28 * detail).clip(0, 255)
        image = Image.fromarray(pixels)
    image = _details(image, art)
    for key in LAYERS:
        if key in art:
            with Image.open(art[key]) as layer:
                if layer.size != image.size or "A" not in layer.getbands():
                    raise ManifestError(
                        f"face_art.{key} needs an RGBA layer matching {image.size}"
                    )
                image = Image.alpha_composite(image, layer.convert("RGBA"))
    return image


def bake_art(app, art, shape):
    g = app.gltf()
    parts, _, _ = face_layout(g)
    materials = {}
    for p in parts:
        mat = g.doc["materials"][p["material"]]
        tex = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if tex:
            materials[mat["name"]] = tex

    # Share only palette values with the body. Face UV layers would land on
    # unrelated parts of the body atlas.
    palette = {k: art[k] for k in ("skin_color", "shadow_color") if k in art}
    if palette:
        for mat in g.doc["materials"]:
            name = mat.get("name", "")
            tex = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
            if tex and name.endswith("_Body_00_SKIN"):
                materials[name] = tex

    def read(tex):
        src = g.doc["textures"][tex["index"]]["source"]
        return Image.open(BytesIO(g.image_bytes(src)[0])).convert("RGBA")

    fallback = not any(
        read(t).getbbox() for n, t in materials.items() if "FaceEyelash" in n
    )
    baked = []
    for name, tex in materials.items():
        if "EyeIris" in name or "EyeHighlight" in name:
            im = _eyes(read(tex), art, shape, "EyeHighlight" in name)
        elif name.endswith("_Body_00_SKIN"):
            im = _skin(read(tex), palette)
        elif "Face_00_SKIN" in name:
            if not set(art).intersection(
                (
                    *LAYERS,
                    "skin_color",
                    "shadow_color",
                    "freckle_density",
                    "nose_ink",
                    "age_marks",
                    "plane_ink",
                    "mouth_ink",
                    "beard_opacity",
                )
            ):
                continue
            im = _skin(read(tex), art)
        elif any(k in name for k in ("FaceBrow", "FaceEyelash", "FaceEyeline")):
            kind = (
                "brow"
                if "FaceBrow" in name
                else "lash"
                if "FaceEyelash" in name
                else "liner"
            )
            im = _ink(read(tex), art, shape, kind, fallback and kind == "liner")
        else:
            continue
        data = BytesIO()
        im.save(data, format="PNG")
        texture = dict(g.doc["textures"][tex["index"]])
        texture["source"] = app.image(data.getvalue(), name + "_custom")
        tex["index"] = len(app.doc["textures"])
        app.doc["textures"].append(texture)
        baked.append(name)
    return {
        "materials": baked,
        "layers": [k for k in LAYERS if k in art],
        "lash_fallback": fallback,
    }
