# SPDX-License-Identifier: MPL-2.0
"""Bake tapered locks into the VRoid face mesh with inherited skin and expression weights."""

import re
from io import BytesIO

import numpy as np
from PIL import Image, ImageColor

from .face_shape import face_layout
from .hair_surface import Surface, brush_atlas
from .schemas import ManifestError

GROUPS = ("sideburns", "cheeks", "chin", "moustache", "brows")
LIMITS = {
    "length": (0.4, 1.6),
    "width": (0.75, 1.25),
    "volume": (0.5, 1.5),
    "taper": (0.5, 2),
    "texture_variation": (0, 1),
    "curl": (-0.2, 0.2),
}


def validate(config):
    if not isinstance(config, dict) or set(config) - set(LIMITS) - {
        "parts",
        "color",
        "seed",
        "detail",
    }:
        raise ManifestError("Invalid facial_hair mapping")
    if (
        type(config.get("seed", 0)) is not int
        or not 0 <= config.get("seed", 0) < 2**32
        or config.get("detail", "portrait") not in ("portrait", "battle")
    ):
        raise ManifestError("Invalid facial_hair seed or detail")
    parts = config.get("parts", list(GROUPS[:-1]))
    if (
        not isinstance(parts, list)
        or not parts
        or any(k not in GROUPS for k in parts)
        or len(set(parts)) != len(parts)
    ):
        raise ManifestError("Invalid facial_hair.parts")
    for key, (lo, hi) in LIMITS.items():
        v = config.get(key, 0 if key == "curl" else 1)
        if type(v) not in (int, float) or not lo <= v <= hi:
            raise ManifestError(f"facial_hair.{key} must be within {lo}..{hi}")
    if not re.fullmatch("#[0-9a-fA-F]{6}", str(config.get("color", "#483832"))):
        raise ManifestError("Expected facial_hair.color as #RRGGBB")


def locks():
    # Coordinates in eye-to-chin units. x outward, y down. Overlapping
    # lengths break up the lower edge and keep a clear space at the lips.
    for side in (-1, 1):
        yield "brows", side, 0.07, -0.158, 0.765, -0.19, 0.077, 0.042
        yield "brows", side, 0.20, -0.19, 0.79, -0.15, 0.06, 0.034
        for j in range(4):
            yield (
                "sideburns",
                side,
                0.847 - 0.035 * j,
                0.10 + 0.10 * j,
                0.94 - 0.042 * j,
                0.54 + 0.145 * j,
                0.126,
                0.125,
            )
        for j in range(5):
            yield (
                "cheeks",
                side,
                0.64 - 0.068 * j,
                0.32 + 0.086 * j,
                0.73 - 0.108 * j,
                1.01 + 0.068 * j,
                0.145,
                0.10,
            )
        for j in range(4):
            yield (
                "chin",
                side,
                0.32 - 0.094 * j,
                0.81 - 0.11 * (j == 3),
                0.25 - 0.08 * j,
                1.29 + 0.064 * j,
                0.135,
                0.115,
            )
        for j in range(3):
            yield (
                "moustache",
                side,
                0.004 + 0.072 * j,
                0.45 + 0.026 * j,
                0.32 + 0.074 * j,
                0.65 + 0.075 * j,
                0.081,
                0.07,
            )


def graft(app, config):
    validate(config)
    g = app.gltf()
    parts, _, roles = face_layout(g)
    first = parts[0]
    attrs = first["attributes"]
    v = g.read_accessor(attrs["POSITION"])
    eye = v[roles["EyeWhite"]]
    cx, ey = (eye.min(0) + eye.max(0))[:2] / 2
    skin = roles["Face_00_SKIN"]
    height = ey - v[skin, 1].min()
    local = (v - [cx, ey, 0]) / height
    local[:, 1] *= -1
    skin = skin[local[skin, 2] < -0.35]
    if not len(skin):
        raise ManifestError("Unsupported facial_hair face orientation")
    width = config.get("width", 1)
    length = config.get("length", 1)
    volume = config.get("volume", 1)
    curl = config.get("curl", 0)
    taper = config.get("taper", 1)
    vertices, uv, indices, anchors, normals = [], [], [], [], []
    groups = config.get("parts", GROUPS[:-1])

    def surface(role):
        ids = np.concatenate(
            [
                g.read_accessor(p["indices"])
                for p in parts
                if role in g.doc["materials"][p["material"]]["name"]
            ]
        )
        return Surface(local, ids.reshape(-1, 3))

    face = surface("Face_00_SKIN")
    brows = surface("FaceBrow")
    rng = np.random.default_rng(config.get("seed", 0))
    detail = config.get("detail", "portrait")
    # Sweep a continuous sheet around the mandible and fold it underneath.
    # The lower edge and cheek line are interpolated separately.
    if {"chin", "cheeks", "sideburns"} <= set(groups):
        columns = 33 if detail == "portrait" else 17
        for row, t in enumerate((0, 0.15, 0.38, 0.66, 0.87, 1, 1.12)):
            for col, s in enumerate(np.linspace(-1, 1, columns)):
                a = abs(s)
                angle = s * 1.39
                top = np.interp(
                    a,
                    [0, 0.105, 0.225, 0.38, 0.56, 0.8, 1],
                    [0.78, 0.86, 0.79, 0.59, 0.36, 0.15, 0.09],
                )
                bottom = 1.43 - 0.75 * a**1.5
                d = top + (bottom - top) * min(1, t) * length
                u = np.sin(angle) * (0.91 - 0.48 * t**2 * (1 - 0.78 * a)) * width
                z = -0.12 - 0.88 * np.cos(angle) + 0.10 * t * t + 0.15 * a * t
                root = np.array([u, min(d, 0.92), z])
                binding = face.bind(root)
                contact = binding[1] @ local[binding[0]]
                outward = np.array([np.sin(angle), 0, -np.cos(angle)])
                pt = contact + outward * (volume * (0.12 * np.sin(t * 2.65) + 0.016))
                pt[1] = d
                blend = np.clip((t - 0.32) / 0.68, 0, 1)
                pt = pt * (1 - blend) + np.array([u, d, z + curl * t * t]) * blend
                if row == 6:
                    pt[2] += 0.40 * (1 - a)
                    pt[0] *= 0.73
                    pt[1] -= 0.28 * (1 - a)
                vertices.append([cx, ey, 0] + height * pt * [1, -1, 1])
                normals.append(outward)
                anchors.append(binding)
                uv.append(
                    [
                        0.02 + 0.96 * col / (columns - 1),
                        (6.04 + 1.9 * min(t, 1)) / 8,
                    ]
                )
                if col and row:
                    k = len(vertices) - 1
                    indices.extend(
                        [k - columns - 1, k - columns, k, k - columns - 1, k, k - 1]
                    )
        # Layer swept tufts around the lateral arc, following the fitted sheet
        # rather than projecting frontal tufts onto the near cheek.
        if detail == "portrait":
            for side in (-1, 1):
                for j in range(5):
                    col = (columns - 1 if side > 0 else 0) - side * (j % 3 + 1)
                    start = len(vertices)
                    for row in range(4):
                        t = row / 3
                        center = (row + j // 3) * columns + col
                        outward = normals[center]
                        tangent = np.array([-outward[2], 0, outward[0]])
                        shift = outward * (0.012 + 0.075 * t) + [0, -0.08 * t, 0.12 * t]
                        for k in (-1, 0, 1):
                            offset = (
                                shift
                                + tangent * k * 0.105 * (1 - 0.98 * t)
                                + outward * (1 - abs(k)) * 0.05 * (1 - t)
                            )
                            vertices.append(vertices[center] + height * offset)
                            normals.append(outward)
                            anchors.append(anchors[center])
                            uv.append(
                                [((j + 1) + 0.5 + k * 0.4) / 8, (5.05 + 0.9 * t) / 8]
                            )
                        if row:
                            for k in range(2):
                                i = start + 3 * row + k
                                indices.extend([i - 3, i - 2, i, i - 2, i + 1, i])
    variation = config.get("texture_variation", 0)
    for tile, (group, sign, x, y, tx, ty, radius, depth) in enumerate(locks()):
        if group not in groups:
            continue
        upper = group == "moustache"
        brow = group == "brows"
        x *= width
        tx *= width
        if not upper and not brow:
            ty = y + (ty - y) * length
        bend = rng.uniform(-0.058, 0.058) if not (upper or brow) else 0
        radius *= rng.uniform(0.82, 1.18)
        if not (upper or brow):
            ty += rng.uniform(-0.055, 0.055)
        # Break up the comb-like edge with broad wedges and swept points.
        accent = variation * (not (brow or upper))
        hook = accent * (0.094 if tile % 3 == 0 else -0.047)
        start = len(vertices)
        for row, t in enumerate(
            (0, 0.19, 0.48, 0.76, 0.995)
            if detail == "portrait"
            else (0, 0.36, 0.70, 0.995)
        ):
            u = x + (tx - x) * t + bend * np.sin(t * np.pi)
            u += hook * t**3
            d = y + (ty - y) * (t**1.6 if upper else t)
            if brow:
                d -= 0.132 * np.sin(t**1.48 * np.pi)
            # Only the part of the centreline touching skin drives the tuft.
            follow = min(t, 0.55)
            ax = x + (tx - x) * follow
            ay = y + (ty - y) * (follow**1.6 if upper else follow)
            if upper:
                ay = min(0.55, ay)
            anchor = skin[
                np.argmin(
                    (local[skin, 0] - sign * ax) ** 2
                    + (local[skin, 1] - min(0.95, ay)) ** 2
                    + 0.025 * local[skin, 2]
                )
            ]
            z = (
                local[anchor, 2]
                - volume * (0.008 + 0.09 * np.sin(t * 2.3))
                + curl * t * t
            )
            if brow:
                candidates = roles["FaceBrow"]
                anchor = candidates[
                    np.argmin(
                        (local[candidates, 0] - sign * u) ** 2
                        + (local[candidates, 1] - d) ** 2
                    )
                ]
                z = local[anchor, 2] - 0.026
            elif upper:
                z -= 0.023
            else:
                z += (0.115 if group == "sideburns" else 0.078) * (1 - t) ** 3
                if group == "sideburns":
                    z += 0.075
            if group == "sideburns":
                z += 0.13
            binding = (brows if brow else face).bind(
                [sign * u if brow else sign * ax, d if brow else min(0.94, ay), z]
            )
            size = (1 - t ** (2 / taper)) ** 0.7 * (
                0.15 if row == 0 else 0.84 if row == 1 else 1
            )
            size *= 1 + accent * (
                (0.42 if tile % 3 == 0 else -0.24) * np.sin(t * np.pi)
            )
            tangent = np.array(
                [
                    sign * (tx - x),
                    -(ty - y) * (1.6 * max(t, 0.1) ** 0.6 if upper else 1),
                    0.0,
                ]
            )
            if brow:
                tangent[1] += 0.132 * 1.48 * np.pi * t**0.48 * np.cos(t**1.48 * np.pi)
            tangent[0] += sign * (
                3 * hook * t * t + accent * bend * np.pi * np.cos(t * np.pi)
            )
            tangent /= np.linalg.norm(tangent)
            across = np.array([-tangent[1], tangent[0], 0.0])
            for k in range(6):
                theta = k * np.pi / 3
                normal = across * np.cos(theta) + [0, 0, np.sin(theta)]
                offset = across * (radius * np.cos(theta)) + [
                    0,
                    0,
                    volume * depth * np.sin(theta),
                ]
                vertices.append(
                    [cx, ey, 0] + height * (np.array([sign * u, -d, z]) + size * offset)
                )
                normals.append(normal)
                anchors.append(binding)
                uv.append(
                    [
                        (tile % 8 + 0.06 + 0.88 * k / 5) / 8,
                        (tile // 8 + 0.05 + 0.90 * t) / 8,
                    ]
                )
                if row:
                    a = start + (row - 1) * 6 + k
                    b = start + (row - 1) * 6 + (k + 1) % 6
                    indices.extend([a, b, a + 6, b, b + 6, a + 6])
    # One small directionally shaded atlas and a single material for all parts.
    rgb = np.array(ImageColor.getrgb(config.get("color", "#483832")))
    buf = BytesIO()
    Image.fromarray(brush_atlas(rgb, config.get("seed", 0))).save(buf, format="PNG")
    ids, weights = map(np.asarray, zip(*anchors))
    anchors = ids[np.arange(len(ids)), weights.argmax(axis=1)]
    doc = app.doc
    doc["textures"].append({"source": app.image(buf.getvalue(), "BeardHair")})
    doc["materials"].append(
        {
            "name": "BeardHair",
            "doubleSided": True,
            "pbrMetallicRoughness": {
                "baseColorTexture": {"index": len(doc["textures"]) - 1},
                "metallicFactor": 0,
            },
        }
    )
    attributes = {
        "POSITION": app.accessor(np.array(vertices), bounds=True),
        "NORMAL": app.accessor(np.array(normals)),
        "TEXCOORD_0": app.accessor(np.array(uv)),
    }
    for key in ("JOINTS_0", "WEIGHTS_0"):
        attributes[key] = app.accessor(g.read_accessor(attrs[key])[anchors])
    targets = [
        {
            "POSITION": app.accessor(
                np.einsum(
                    "ij,ijk->ik", weights, g.read_accessor(target["POSITION"])[ids]
                ),
                bounds=True,
            )
        }
        for target in first["targets"]
    ]
    parts.append(
        {
            "extras": {"lumina_facial_hair": True},
            "attributes": attributes,
            "targets": targets,
            "material": len(doc["materials"]) - 1,
            "indices": app.accessor(np.array(indices, np.uint16), target=34963),
        }
    )
    return {
        "parts": list(groups),
        "vertices": len(vertices),
        "triangles": len(indices) // 3,
    }
