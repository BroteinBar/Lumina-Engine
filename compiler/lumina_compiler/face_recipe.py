# SPDX-License-Identifier: MPL-2.0
"""Version-one face recipes. All shape values are signed offsets from the base."""

import os
import re

from .schemas import ManifestError, load_yaml

RANGES = {"lid_opening": (-0.32, 0.12), "jaw_fullness": (-0.10, 0.29)}
for limit, keys in [
    (0.14, "inner_brow eye_width iris_scale brow_length mouth_width ear_size"),
    (0.10, "outer_corner brow_height brow_arch brow_spacing jaw_width chin_width cheek_width"),
    (
        0.08,
        "inner_corner upper_lid_curve lower_lid_curve eye_spacing eye_height brow_angle "
        "face_width face_length forehead_width forehead_height forehead_slope temple_width "
        "cheek_height cheek_projection cheek_fullness cheek_taper jaw_height jaw_angle "
        "chin_length chin_roundness chin_projection ear_height ear_angle nose_length "
        "nose_bridge nose_projection mouth_height mouth_curve mouth_corner mouth_asymmetry philtrum lip_projection",
    ),
    (0.22, "nose_width pupil_scale lip_upper lip_lower"),
    (0.40, "brow_thickness brow_taper lash_length lash_thickness lash_extension liner_weight"),
]:
    RANGES.update({k: (-limit, limit) for k in keys.split()})

EYES = {
    "sharp": dict(lid_opening=-0.19, outer_corner=0.07, upper_lid_curve=-0.04),
    "soft": dict(outer_corner=-0.03, lower_lid_curve=-0.025),
    "rounded": dict(upper_lid_curve=0.045, iris_scale=0.05),
    "narrow": dict(lid_opening=-0.25, eye_width=0.05),
    "mature": dict(lid_opening=-0.1, iris_scale=-0.08),
    "expressive": dict(lid_opening=0.06, eye_width=0.06, outer_corner=0.035),
}
BROWS = {
    "heavy": dict(brow_thickness=0.35, inner_brow=-0.07),
    "fine": dict(brow_thickness=-0.22),
    "arched": dict(brow_arch=0.06),
    "straight": dict(brow_arch=-0.045),
}
COLORS = (
    "freckle_color",
    "nose_color",
    "beard_color",
    "skin_color",
    "shadow_color",
    "iris_color",
    "iris_ring",
    "pupil_color",
    "highlight_color",
    "brow_color",
    "lash_color",
    "liner_color",
)
LAYERS = (
    "blush",
    "creases",
    "nose",
    "lips",
    "under_eye",
    "freckles",
    "scars",
    "facial_hair",
    "makeup",
    "markings",
)
ART_RANGES = {
    "plane_ink": (0, 1),
    "age_marks": (0,1),
    "freckle_density": (0, 1),
    "freckle_seed": (0, 2147483647),
    "nose_ink": (0, 1),
    "mouth_ink": (0, 1),
    "beard_opacity": (0, 1),
    "highlight_x": (-0.12, 0.12),
    "highlight_y": (-0.12, 0.12),
    "highlight_intensity": (0, 2),
    "highlight_scale": (0.5, 1.5),
    "iris_gradient": (0, 1),
    "lash_density": (0.5, 2),
}


def validate_face(m, where, base):
    if not any(k in m for k in ("face_shape", "face_art", "face_template")):
        return

    def fail(msg):
        raise ManifestError(f"{where}: {msg}")

    def checked(obj, field, directory):
        values = obj.get(field, {})
        if not isinstance(values, dict):
            fail(f"{field} must be a mapping")
        result = {}
        for k, v in values.items():
            ranges = RANGES if field == "face_shape" else ART_RANGES
            if k in ranges:
                if k == "freckle_seed" and type(v) is not int:
                    fail("freckle_seed requires an integer")
                lo, hi = ranges[k]
                if type(v) not in (int, float) or not lo <= v <= hi:
                    fail(f"{field}.{k} must be within {lo}..{hi}")
            elif field == "face_shape":
                fail(f"unknown face_shape control {k!r}")
            elif k in COLORS:
                if not isinstance(v, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
                    fail(f"{field}.{k} requires a quoted #RRGGBB colour")
            elif k in LAYERS:
                if not isinstance(v, str) or not os.path.isfile(os.path.join(directory, v)):
                    fail(f"missing {field}.{k} UV layer")
                v = os.path.abspath(os.path.join(directory, v))
            elif k in ("eye_template", "brow_template", "pupil_shape", "highlight_pattern"):
                choices = {
                    "eye_template": EYES,
                    "brow_template": BROWS,
                    "highlight_pattern": ("original", "twin", "none"),
                    "pupil_shape": ("round", "slit", "oval"),
                }
                if not isinstance(v, str) or v not in choices[k]:
                    fail(f"invalid {field}.{k}")
            else:
                fail(f"unknown face_art control {k!r}")
            result[k] = v
        return result

    template = {}
    directory = base
    if "face_template" in m:
        if not isinstance(m["face_template"], str):
            fail("face_template requires a path")
        path = os.path.join(base, m["face_template"])
        directory = os.path.dirname(path)
        if not os.path.isfile(path):
            fail("missing face_template")
        template = load_yaml(path)
        if (
            not isinstance(template, dict)
            or template.get("version") != 1
            or set(template) - {"version", "face_shape", "face_art"}
        ):
            fail("expected a version 1 face_template")
    shape = {}
    art = {}
    for obj, folder in ((template, directory), (m, base)):
        layer = checked(obj, "face_art", folder)
        art.update(layer)
        shape.update(EYES.get(layer.get("eye_template"), {}))
        shape.update(BROWS.get(layer.get("brow_template"), {}))
        shape.update(checked(obj, "face_shape", folder))
    m["face_shape"] = shape
    m["face_art"] = art
