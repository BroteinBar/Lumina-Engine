# SPDX-License-Identifier: MPL-2.0
"""Select complete locks on Y-up, forward -Z VRoid hair meshes."""

import re

import numpy as np
from PIL import ImageColor

from .schemas import ManifestError

SECTIONS = ("fringe", "sides", "crown", "back")


def validate(selection):
    if (
        not isinstance(selection, list)
        or any(s not in SECTIONS for s in selection)
        or len(selection) != len(set(selection))
    ):
        raise ManifestError(f"scalp_sections expects unique entries from {SECTIONS}")


STYLE_RANGES = {
    "sweep": (-0.95, 0.95),
    "tip_taper": (0, 1),
    "bangs": (-0.25, 0.48),
    "fringe_inset": (0, 0.24),
    "tuck": (0, 1),
    "length": (0.32, 1.3),
    "wave": (0, 0.4),
    "flare": (-0.25, 0.45),
}


def validate_style(style):
    ranges = STYLE_RANGES
    if not isinstance(style, dict) or set(style) - set(ranges) - {"color", "highlight"}:
        raise ManifestError("Invalid scalp_style")
    for key, (lo, hi) in ranges.items():
        if key in style and (
            type(style[key]) not in (int, float) or not lo <= style[key] <= hi
        ):
            raise ManifestError(f"scalp_style.{key} outside {lo}..{hi}")
    if "highlight" in style and (
        "color" not in style
        or not re.fullmatch("#[0-9a-fA-F]{6}", str(style["highlight"]))
    ):
        raise ManifestError("scalp_style.highlight requires two hex colours")
    if "color" in style and not re.fullmatch("#[0-9a-fA-F]{6}", str(style["color"])):
        raise ManifestError("Invalid scalp_style.color")


def select(app, selection, style=None):
    """Classify by the free end, preserving original UVs, weights and springs."""
    from .face_shape import face_layout

    validate(selection)
    style = {} if style is None else style
    validate_style(style)
    painted = {}
    texture = None
    tile = 0
    shaped = {}
    streams = {}
    g = app.gltf()
    parts, _, roles = face_layout(g)
    v = g.read_accessor(parts[0]["attributes"]["POSITION"])
    eye = v[roles["EyeWhite"]]
    mid = (eye.min(0) + eye.max(0)) / 2
    half = np.ptp(eye[:, 0]) / 2
    counts = dict.fromkeys(SECTIONS, 0)
    for mesh in g.doc["meshes"]:
        keep = []
        for p in mesh["primitives"]:
            name = (
                g.doc["materials"][p["material"]].get("name", "")
                if "material" in p
                else ""
            )
            if "hair" not in name.lower() or p.get("extras", {}).get(
                "lumina_facial_hair"
            ):
                keep.append(p)
                continue
            pos = g.read_accessor(p["attributes"]["POSITION"])
            ids = (
                np.unique(g.read_accessor(p["indices"]))
                if "indices" in p
                else np.arange(len(pos))
            )
            pos = pos[ids]
            tip = pos[pos[:, 1] <= np.percentile(pos[:, 1], 15)].mean(0)
            x, y, z = (tip - mid) / half
            if y > 0.95:
                region = "crown"
            elif z > 1.32:
                region = "back"
            elif abs(x) > 0.94:
                region = "sides"
            else:
                region = "fringe"
            counts[region] += 1
            if region in selection:
                keep.append(p)
                if style:
                    material = g.doc["materials"][p["material"]]
                    if "color" in style:
                        rgb = np.array(ImageColor.getrgb(style["color"])) / 255
                        linear = np.where(
                            rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4
                        )
                        material.setdefault("pbrMetallicRoughness", {})[
                            "baseColorFactor"
                        ] = [*linear.tolist(), 1.0]
                    key = p["attributes"]["POSITION"]
                    if key not in streams:
                        points = g.read_accessor(key).copy()
                        fall = np.maximum(0, (mid[1] - points[:, 1]) / half - 0.35)
                        fade = np.minimum(fall, 1)
                        wave = style.get("wave", 0) * np.sin(
                            fall * 2.8 + points[:, 2] / half
                        )
                        points[:, 0] += (
                            np.sign(points[:, 0] - mid[0])
                            * half
                            * fade
                            * (style.get("flare", 0) + wave)
                        )
                        points[:, 1] += half * fall * (1 - style.get("length", 1))
                        tuck = style.get("tuck", 0)
                        if tuck:
                            # Pull the ends into a rounded hem below the jaw.
                            d = (mid[1] - points[:, 1]) / half
                            blend = tuck * np.clip((d - 0.68) / 0.9, 0, 1)
                            blend = blend * blend * (3 - 2 * blend)
                            center = np.array([mid[0], mid[2] + 1.47 * half])
                            radial = (points[:, [0, 2]] - center) / half
                            radius = np.linalg.norm(radial, axis=1)
                            goal = 1.56 - 0.35 * np.clip((d - 1.1) / 0.8, 0, 1) ** 2
                            factor = 1 + blend * (goal / np.maximum(0.4, radius) - 1)
                            points[:, [0, 2]] += radial * (factor[:, None] - 1) * half
                            points[:, 1] += half * blend * 0.72 * (d - 1.7)
                        shaped[key] = points
                        streams[key] = app.accessor(points, bounds=True)
                    p["attributes"] = dict(p["attributes"], POSITION=streams[key])
                    points = shaped[key]
                    # Only reshape full crown-to-tip locks. The scalp cap and
                    # clips use different UV layouts and retain their texture.
                    strand = (
                        np.ptp(pos[:, 1]) > 1.3 * half
                        and "hairback" not in name.lower()
                    )
                    if strand and region == "fringe":
                        extent = pos[:, 1].max() - pos[:, 1].min()
                        t = np.clip(
                            (pos[:, 1].max() - g.read_accessor(key)[:, 1]) / extent,
                            0,
                            1,
                        )
                        sweep = style.get("sweep", 0)
                        x = (points[:, 0] - mid[0]) / half
                        points = points.copy()
                        points[:, 0] += (
                            half
                            * t**3
                            * (
                                sweep * (0.95 - 0.6 * abs(x))
                                - 0.16 * x * style.get("bangs", 0)
                            )
                        )
                        points[:, 1] -= (
                            half
                            * t**3
                            * style.get("bangs", 0)
                            * np.clip(1.14 - abs(x), 0.12, 1)
                        )
                        points[:, 2] += half * t**3 * style.get("fringe_inset", 0)
                        taper = style.get("tip_taper", 0)
                        if taper:
                            ends = ids[t[ids] > 0.90]
                            axis = points[ends, 0].mean()
                            # Narrow each terminal ring while keeping the roots and part fixed.
                            edge = np.clip((t - 0.80) / 0.20, 0, 1)
                            edge = edge * edge * (3 - 2 * edge)
                            points[:, 0] += (axis - points[:, 0]) * edge * 0.65 * taper
                            points[:, 1] -= half * 0.075 * taper * edge
                            points[:, 0] += (
                                half
                                * taper
                                * edge
                                * (0.09 * sweep + 0.036 * np.sin(tile * 4))
                            )
                        p["attributes"]["POSITION"] = app.accessor(points, bounds=True)
                    if strand and "highlight" in style:
                        from .hair_paint import install

                        if texture is None:
                            texture = install(app, style)
                        old = p["material"]
                        if old not in painted:
                            import copy

                            mat = copy.deepcopy(material)
                            mat["name"] += "_locks"
                            mat["pbrMetallicRoughness"].update(
                                baseColorTexture={"index": texture},
                                baseColorFactor=[1, 1, 1, 1],
                            )
                            painted[old] = len(g.doc["materials"])
                            g.doc["materials"].append(mat)
                        p["material"] = painted[old]
                        uv = g.read_accessor(p["attributes"]["TEXCOORD_0"]).copy()
                        uv = (uv - uv[ids].min(0)) / np.maximum(
                            np.ptp(uv[ids], axis=0), 1e-6
                        )
                        uv = (uv * 0.94 + 0.03 + [tile % 8, (tile // 8) % 8]) / 8
                        p["attributes"]["TEXCOORD_0"] = app.accessor(uv)
                        tile += 1
        mesh["primitives"] = keep
    for node in g.doc["nodes"]:
        if "mesh" in node and not g.doc["meshes"][node["mesh"]]["primitives"]:
            node.pop("mesh")
            node.pop("skin", None)
    return {"available": counts, "selected": selection}
