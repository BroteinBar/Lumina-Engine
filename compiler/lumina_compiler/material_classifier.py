# SPDX-License-Identifier: MPL-2.0
"""Semantic material profiles and chromatic anime palettes.

Shadows are never albedo times grey: skin and face shadows rotate toward warm coral, hair and cloth
toward cool violet with a saturation lift, the way a colourist picks a shadow tone. Ink is a dark,
saturated version of the surface colour instead of black. All colours are emitted in linear RGB,
which is what lumina_rig.json and the skin YAML files use.
"""
from __future__ import annotations

import colorsys
import io
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

PROFILES = ["face", "eye", "eyebrow_lash", "hair", "hair_front", "skin", "cloth", "metal", "emissive"]

# Per-profile shading defaults. outline_width multiplies the manifest's bake.outline_width.
PROFILE_DEFAULTS: Dict[str, Dict[str, float]] = {
    "face":         {"outline_width": 0.8, "shadow_threshold": 0.50, "shadow_feather": 0.02, "rim_width": 1.5, "rim_strength": 0.35, "inner_ink_strength": 0.55},
    "eye":          {"outline_width": 0.0, "shadow_threshold": 0.20, "shadow_feather": 0.05, "rim_width": 0.0, "rim_strength": 0.00, "inner_ink_strength": 0.00},
    "eyebrow_lash": {"outline_width": 0.3, "shadow_threshold": 0.20, "shadow_feather": 0.05, "rim_width": 0.0, "rim_strength": 0.00, "inner_ink_strength": 0.30},
    "hair":         {"outline_width": 1.1, "shadow_threshold": 0.62, "shadow_feather": 0.015, "rim_width": 2.0, "rim_strength": 0.55, "inner_ink_strength": 0.55},
    "hair_front":   {"outline_width": 0.9, "shadow_threshold": 0.62, "shadow_feather": 0.015, "rim_width": 2.0, "rim_strength": 0.50, "inner_ink_strength": 0.55},
    "skin":         {"outline_width": 1.0, "shadow_threshold": 0.6, "shadow_feather": 0.02, "rim_width": 2.0, "rim_strength": 0.45, "inner_ink_strength": 0.60},
    "cloth":        {"outline_width": 1.0, "shadow_threshold": 0.7, "shadow_feather": 0.012, "rim_width": 2.0, "rim_strength": 0.50, "inner_ink_strength": 0.85},
    "metal":        {"outline_width": 1.0, "shadow_threshold": 0.66, "shadow_feather": 0.008, "rim_width": 2.5, "rim_strength": 0.70, "inner_ink_strength": 0.90},
    "emissive":     {"outline_width": 0.6, "shadow_threshold": 0.00, "shadow_feather": 0.05, "rim_width": 0.0, "rim_strength": 0.00, "inner_ink_strength": 0.20},
}

# Fallback name rules after the manifest's own `material_profiles` rules.
AUTO_RULES: List[Tuple[str, str]] = [
    (r"(?i)emit|emiss|glow|neon|(?<![a-z])led(?![a-z])", "emissive"),
    (r"(?i)metal|steel|iron|blade|silver|gold|chrome|(?<![a-z])guard|pommel", "metal"),
    # hard-surface mechanical parts (robot arms, backpacks, armour plates) shade like metal/plastic
    (r"(?i)plastic|robo|mech|armou?r|backpack|^arm_", "metal"),
    (r"(?i)hair.*(front|bang|fringe)|bang|fringe", "hair_front"),
    (r"(?i)hair|kami|beard|mou?stache", "hair"),
    (r"(?i)brow(?!n)|(?<!s)(?<!f)(?<!p)lash|mayu", "eyebrow_lash"),
    (r"(?i)iris|pupil|eye|(?<![a-z])me_|hitomi", "eye"),
    (r"(?i)(?<!sur)face|kao", "face"),
    (r"(?i)body|skin|hada", "skin"),
    (r"(?i)cloth|huku|fuku|wear|dress|shirt|skirt|uniform|shoe|boot|grip|wrap|leather|plastic|gear|backpack|glass|logo", "cloth"),
]


def classify(name: str, rules: Sequence[Dict[str, str]] = (), material: Optional[Dict[str, Any]] = None) -> str:
    """Manifest rules first (in order), then the automatic rules, then emissive by factor, then cloth."""
    for rule in rules:
        if re.search(rule["match"], name):
            return rule["profile"]
    for pattern, profile in AUTO_RULES:
        if re.search(pattern, name):
            return profile
    if material is not None and is_emissive(material):
        return "emissive"
    return "cloth"


def is_emissive(material: Dict[str, Any]) -> bool:
    ext = material.get("extensions", {})
    if "KHR_materials_emissive_strength" in ext:
        return True
    ef = material.get("emissiveFactor", [0, 0, 0])
    return max(ef) > 0.5


# ------------------------------------------------------------------------------- colours

def srgb_to_linear(c: np.ndarray) -> np.ndarray:
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(np.asarray(c, dtype=np.float64), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1.0 / 2.4) - 0.055)


def image_mean_linear(png_bytes: bytes) -> Tuple[np.ndarray, float]:
    """Alpha-weighted mean colour (linear RGB) and mean luminance of an sRGB texture."""
    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    img.thumbnail((128, 128), Image.BILINEAR)
    a = np.asarray(img, dtype=np.float64) / 255.0
    w = a[..., 3:4]
    total = w.sum()
    if total < 1e-6:
        rgb = a[..., :3].reshape(-1, 3).mean(axis=0)
    else:
        rgb = (a[..., :3] * w).reshape(-1, 3).sum(axis=0) / total
    lin = srgb_to_linear(rgb)
    luma = float(lin @ np.array([0.2126, 0.7152, 0.0722]))
    return lin, luma


def _hsv_shift(lin_rgb: np.ndarray, dh: float, s_mul: float, v_mul: float, s_add: float = 0.0) -> np.ndarray:
    r, g, b = [float(x) for x in linear_to_srgb(lin_rgb)]
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    h = (h + dh) % 1.0
    s = min(1.0, s * s_mul + s_add)
    v = max(0.0, min(1.0, v * v_mul))
    return srgb_to_linear(np.array(colorsys.hsv_to_rgb(h, s, v)))


def _toward_hue(lin_rgb: np.ndarray, target_hue: float, amount: float) -> float:
    r, g, b = [float(x) for x in linear_to_srgb(lin_rgb)]
    h, _s, _v = colorsys.rgb_to_hsv(r, g, b)
    d = ((target_hue - h + 0.5) % 1.0) - 0.5
    return d * amount


WARM_HUE = 0.0 / 360.0      # coral/red
COOL_HUE = 255.0 / 360.0    # blue-violet


def _with_chroma(lin_rgb: np.ndarray, hue: float, min_sat: float, value_mul: float) -> np.ndarray:
    """A shadow tone that always has colour: near-white or grey albedos (white cloth, silver, black
    hair) have no hue of their own to shift, so the shadow takes the target hue at `min_sat`."""
    r, g, b = [float(x) for x in linear_to_srgb(lin_rgb)]
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    w = float(np.clip((0.35 - s) / 0.35, 0.0, 1.0))      # 1 = achromatic, 0 = already colourful
    d = ((hue - h + 0.5) % 1.0) - 0.5
    h = (h + d * w) % 1.0 if s > 1e-3 else hue
    s = max(s, min_sat * w + s * (1.0 - w))
    return srgb_to_linear(np.array(colorsys.hsv_to_rgb(h, min(1.0, s), max(0.0, min(1.0, v * value_mul)))))


LAVENDER_HUE = 248.0 / 360.0
CORAL_HUE = 12.0 / 360.0


def palette(albedo_lin: np.ndarray, profile: str) -> Dict[str, List[float]]:
    """Chromatic shadow, terminator, ink and rim colours (linear RGBA) for an average albedo.

    Shadows are a deliberate second colour, never albedo times grey: skin and face go to warm
    terracotta, cloth / metal / hair to cool lavender-indigo (with a saturation floor, so white cloth
    gets a real lavender shadow instead of grey). The terminator colour is the narrow saturated band
    painted right at the light/shadow edge — warm coral on skin, a vivid version of the shadow hue
    elsewhere."""
    a = np.clip(np.asarray(albedo_lin[:3], dtype=np.float64), 0.0, 1.0)
    if profile in ("skin", "face"):
        # warm illustrated shadow: a soft rose-terracotta with a light touch of chroma, not a
        # saturated orange block — a -75 deg face-SDF side light must read as a cel plane
        shadow = _with_chroma(_hsv_shift(a, _toward_hue(a, WARM_HUE, 0.35), 1.2, 0.74, 0.08), CORAL_HUE, 0.28, 1.0)
        term = srgb_to_linear(np.array(colorsys.hsv_to_rgb((CORAL_HUE + 0.012) % 1.0, 0.5, 0.96)))
        ink = _hsv_shift(a, _toward_hue(a, WARM_HUE, 0.5), 1.5, 0.38, 0.25)
        rim = _hsv_shift(a, 0.0, 0.4, 1.25)
    elif profile in ("hair", "hair_front", "cloth", "eyebrow_lash", "metal"):
        vmul = 0.66 if profile != "metal" else 0.5
        # a vivid colour has little room left: pushed as hard as a muted one it loses its weaker channels and
        # orange turns blood red in the shade
        sat = colorsys.rgb_to_hsv(*[float(x) for x in linear_to_srgb(a)])[1]
        vivid = float(np.clip((sat - 0.55) / 0.3, 0.0, 1.0))
        mul, add, turn = 1.25 + (1.0 - 1.25) * vivid, 0.06 * (1.0 - vivid), 0.12 * (1.0 - 0.8 * vivid)
        shadow = _with_chroma(_hsv_shift(a, _toward_hue(a, COOL_HUE, turn), mul, vmul, add), LAVENDER_HUE, 0.3, 1.0)
        sr, sg, sb = [float(x) for x in linear_to_srgb(shadow)]
        sh, ss, sv = colorsys.rgb_to_hsv(sr, sg, sb)
        term = srgb_to_linear(np.array(colorsys.hsv_to_rgb(sh, min(1.0, max(ss * 1.6, 0.45)), min(1.0, max(sv * 1.25, 0.55)))))
        ink = _with_chroma(_hsv_shift(a, _toward_hue(a, COOL_HUE, 0.15), 1.4, 0.30, 0.2), LAVENDER_HUE, 0.35, 1.0)
        # rim: a rich, saturated lift of the surface colour — deep royal-navy hair keeps a blue rim
        # (the shader's angel ring is tinted from it), never a dusty pale grey; metal keeps white
        rim = (_with_chroma(_hsv_shift(a, _toward_hue(a, COOL_HUE, 0.12), 1.0, 1.3, 0.04), LAVENDER_HUE, 0.18, 1.0)
               if profile != "metal" else np.array([1.0, 1.0, 1.0]))
        h, s, v = colorsys.rgb_to_hsv(*[float(x) for x in linear_to_srgb(a)])
        if profile.startswith("hair") and 30 / 360 <= h <= 75 / 360 and s > 0.25:
            # Blonde: every way from yellow to blue leads through red or green, and a blonde with red shade is a redhead
            # from behind. Honey in the shade, straw in the light.
            tone = lambda dh, ks, kv: srgb_to_linear(np.array(colorsys.hsv_to_rgb(h + dh / 360, min(1.0, s * ks), min(1.0, v * kv))))
            shadow, term, ink, rim = tone(-5, 1.12, 0.70), tone(-7, 1.22, 0.82), tone(-10, 1.25, 0.30), tone(2, 0.62, 1.25)
    else:  # eye, emissive
        shadow = _hsv_shift(a, 0.0, 1.1, 0.85)
        term = shadow
        ink = _hsv_shift(a, 0.0, 1.3, 0.35, 0.2)
        rim = _hsv_shift(a, 0.0, 0.5, 1.2)
    return {
        "shadow_color": _rgba(shadow),
        "terminator_color": _rgba(np.clip(term, 0.0, 1.0)),
        "ink_color": _rgba(ink),
        "rim_color": _rgba(np.clip(rim, 0.0, 1.0)),
    }


def cloth_shades(main_lin: np.ndarray) -> Dict[str, List[float]]:
    """`palette` for cloth, save for sand, straw, tan and buff: from yellow to blue every way leads through red or green, and sand with a red shade is the
    colour of skin in the shade. Those go a little browner instead."""
    out = palette(main_lin, "cloth")
    h, s, v = colorsys.rgb_to_hsv(*[float(x) for x in linear_to_srgb(np.clip(main_lin, 0, 1))])
    if 28 / 360 <= h <= 68 / 360 and 0.15 < s < 0.72 and v > 0.45:
        tone = lambda dh, ks, kv: srgb_to_linear(np.array(colorsys.hsv_to_rgb(h + dh / 360, min(1.0, s * ks), min(1.0, v * kv))))
        out.update(shadow_color=_rgba(tone(-3, 1.10, 0.74)), terminator_color=_rgba(tone(-5, 1.20, 0.86)), ink_color=_rgba(tone(-8, 1.25, 0.30)), rim_color=_rgba(tone(2, 0.62, 1.25)))
    return out


def _rgba(rgb: Iterable[float], a: float = 1.0) -> List[float]:
    return [round(float(x), 5) for x in list(rgb)[:3]] + [round(float(a), 5)]


def material_entry(name: str, slug: str, profile: str, material: Dict[str, Any], albedo_mean: np.ndarray,
                   albedo_luma: float, outline_scale: float) -> Dict[str, Any]:
    """The lumina_rig.json / weapon_bundle.json material record (textures filled in by the caller)."""
    pbr = material.get("pbrMetallicRoughness", {})
    factor = np.array(pbr.get("baseColorFactor", [1, 1, 1, 1]), dtype=np.float64)
    d = PROFILE_DEFAULTS[profile]
    entry: Dict[str, Any] = {
        "name": name,
        "slug": slug,
        "profile": profile,
        "albedo_color": _rgba(factor[:3], factor[3]),
        "albedo_mean": _rgba(np.clip(albedo_mean, 0.0, 1.0)),
        "albedo_luma": round(float(albedo_luma), 5),
        "face_sdf_texture": None,
        "ilm_texture": None,
        "outline_width": round(d["outline_width"] * outline_scale, 4),
        "shadow_threshold": d["shadow_threshold"],
        "shadow_feather": d["shadow_feather"],
        "rim_width": d["rim_width"],
        "rim_strength": d["rim_strength"],
        "inner_ink_strength": d["inner_ink_strength"],
        "alpha_mode": material.get("alphaMode", "OPAQUE"),
        "alpha_cutoff": float(material.get("alphaCutoff", 0.5)),
        "double_sided": bool(material.get("doubleSided", False)),
    }
    entry.update(palette(albedo_mean, profile))
    tone = (material.get("extras") or {}).get("lumina_tone")
    if tone and profile == "cloth":                           # a drawn piece knows its main colour; averaged over its picture, trims and lining would tint its shade
        main = srgb_to_linear(np.asarray(tone, float) / 255.0)
        entry.update(cloth_shades(main))
        entry["shade_of"] = _rgba(main)                       # what the shade is a tone of: the mean of tan cloth with orange borders is neither, and tan came out green
    ef = material.get("emissiveFactor")
    if profile == "emissive":
        strength = material.get("extensions", {}).get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1.0)
        entry["emission_strength"] = round(float(strength), 4)
        if ef:
            entry["emission_color"] = _rgba(ef)
    return entry


def slugify(name: str, taken: Dict[str, int]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "material"
    n = taken.get(base, 0) + 1
    while n > 1 and "%s_%d" % (base, n) in taken:             # some other material is called that
        n += 1
    taken[base] = n
    out = base if n == 1 else "%s_%d" % (base, n)
    taken.setdefault(out, 1)
    return out
