# SPDX-License-Identifier: MPL-2.0
"""Clean rigid hard-surface sample weapons, generated as plain glTF 2.0 (.glb).

These are original, deterministic props (dedicated CC0 by this project): swords (a faceted
diamond-section blade, a box crossguard, an octagonal wrapped grip and a faceted pommel), a spear
(ash shaft, gold collar, leaf-shaped steel head, butt cap) and a recurve bow (riser and two faceted
limbs curving away from the archer and recurving at the tips — the string is not modelled: the
runtime draws it live between the bundle's string points, so it can bend to the drawing hand). Every face is flat-shaded
(split normals) on purpose — hard edges are exactly what the welded outline normals and the
crease ink exist to handle. They are weapons only; characters always come from a real VRM.

The whip blade is the one skinned prop: a wrapped handle and a run of short, tapering blade
segments, each bound wholly to its own bone in a chain along +Y, so the blade bends and the
segments part as it does (the weapon's `chain` part drives the bones at runtime).

Weapon space: +Y runs along the blade, the primary grip sits at the origin, the blade's edges face
+-X, metres.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np

from .gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder

Part = Tuple[np.ndarray, np.ndarray]  # (positions (N,3), triangles (F,3))

SPECS: Dict[str, Dict[str, float]] = {
    "anime_sword_1h": {"blade_base": 0.12, "blade_tip": 1.05, "blade_w": 0.055, "blade_t": 0.012, "tip_len": 0.14,
                       "guard_w": 0.24, "guard_h": 0.03, "guard_d": 0.045, "grip_lo": -0.12, "grip_r": 0.016,
                       "pommel_r": 0.028},
    "anime_greatsword_2h": {"blade_base": 0.16, "blade_tip": 1.55, "blade_w": 0.11, "blade_t": 0.02, "tip_len": 0.24,
                            "guard_w": 0.40, "guard_h": 0.05, "guard_d": 0.07, "grip_lo": -0.32, "grip_r": 0.021,
                            "pommel_r": 0.04},
}


def _prism(rings: List[np.ndarray], cap_bottom: bool = True, cap_top: bool = True) -> Part:
    """Loft closed polygon rings (each (K,3)) into a faceted solid."""
    k = len(rings[0])
    pos = np.concatenate(rings)
    tris = []
    for r in range(len(rings) - 1):
        for i in range(k):
            a = r * k + i
            b = r * k + (i + 1) % k
            c = (r + 1) * k + i
            d = (r + 1) * k + (i + 1) % k
            tris += [[a, d, b], [a, c, d]]
    if cap_bottom:
        for i in range(1, k - 1):
            tris.append([0, i, i + 1])
    if cap_top:
        base = (len(rings) - 1) * k
        for i in range(1, k - 1):
            tris.append([base, base + i + 1, base + i])
    return pos, np.array(tris, dtype=np.int64)


def _blade(s: Dict[str, float]) -> Part:
    w, t = s["blade_w"] * 0.5, s["blade_t"] * 0.5
    y0, y1 = s["blade_base"], s["blade_tip"] - s["tip_len"]

    def ring(y, scale=1.0):
        return np.array([[w * scale, y, 0], [0, y, t * scale], [-w * scale, y, 0], [0, y, -t * scale]])

    pos, tris = _prism([ring(y0), ring((y0 + y1) * 0.5, 0.96), ring(y1, 0.92)], cap_top=False)
    tip = len(pos)
    pos = np.concatenate([pos, [[0, s["blade_tip"], 0]]])
    base = 2 * 4
    extra = [[base + i, tip, base + (i + 1) % 4] for i in range(4)]
    return pos, np.concatenate([tris, np.array(extra)])


def _box(cx, cy, cz, hx, hy, hz) -> Part:
    lo = np.array([[-hx, -hz], [hx, -hz], [hx, hz], [-hx, hz]])
    rings = [np.array([[cx + x, cy + y, cz + z] for x, z in lo]) for y in (-hy, hy)]
    return _prism(rings)


def _cylinder(y0, y1, r, sides=8, flare=1.0) -> Part:
    ang = np.arange(sides) * 2 * np.pi / sides + np.pi / sides
    def ring(y, rr):
        return np.stack([np.cos(ang) * rr, np.full(sides, y), np.sin(ang) * rr], axis=1)
    return _prism([ring(y0, r * flare), ring((y0 + y1) * 0.5, r), ring(y1, r * flare)])


def _pommel(y, r) -> Part:
    pts = np.array([[r, y, 0], [0, y, r], [-r, y, 0], [0, y, -r], [0, y + r, 0], [0, y - r * 1.2, 0]])
    tris = np.array([[0, 4, 1], [1, 4, 2], [2, 4, 3], [3, 4, 0], [1, 5, 0], [2, 5, 1], [3, 5, 2], [0, 5, 3]])
    return pts, tris


def _flat_shade(part: Part, uv_axis: Tuple[int, int]) -> Dict[str, np.ndarray]:
    """Unweld every triangle (hard edges), with planar UVs on two axes fitted to the part.

    Each part has its own material and therefore its own ILM, so every part may use the whole
    0..1 square; fitting keeps the baked ink at a usable resolution."""
    pos, tris = part
    p = pos[tris].reshape(-1, 3)
    a, b, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    n = np.cross(b - a, c - a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    normals = np.repeat(n, 3, axis=0)
    planar = p[:, list(uv_axis)]
    lo = planar.min(axis=0)
    span = np.maximum(planar.max(axis=0) - lo, 1e-6)
    uv = 0.05 + (planar - lo) / span * 0.9
    return {"POSITION": p, "NORMAL": normals, "TEXCOORD_0": uv,
            "indices": np.arange(len(p), dtype=np.uint16)}


def _spear_head(y0: float, y1: float, w: float, t: float) -> Part:
    """Leaf-shaped, diamond-section spearhead: widest a third of the way up, tapering to a point."""
    ys = [y0, y0 + (y1 - y0) * 0.33, y0 + (y1 - y0) * 0.72]
    widths = [0.35, 1.0, 0.55]
    rings = [np.array([[w * k * 0.5, y, 0], [0, y, t * k * 0.5], [-w * k * 0.5, y, 0], [0, y, -t * k * 0.5]])
             for y, k in zip(ys, widths)]
    pos, tris = _prism(rings, cap_top=False)
    tip = len(pos)
    pos = np.concatenate([pos, [[0, y1, 0]]])
    base = 2 * 4
    return pos, np.concatenate([tris, np.array([[base + i, tip, base + (i + 1) % 4] for i in range(4)])])


def _bow_limbs(half: float, depth: float, curl: float, w: float, t_mid: float, t_tip: float, n: int = 24) -> Part:
    """Both limbs of a recurve bow as one swept, flat-shaded strip in the weapon's X-Y plane: +Y along
    the bow, the limbs bow toward +X (away from the archer, who draws the string toward -X), and
    each tip curls back toward -X (the recurve)."""
    ys = np.linspace(-half, half, n)
    u = np.abs(ys) / half
    x = depth * np.sin(np.pi * 0.5 * u) - curl * np.clip((u - 0.82) / 0.18, 0, 1) ** 2
    x = depth - x                                          # riser at +depth, tips near 0, curling past it
    thick = t_mid + (t_tip - t_mid) * u
    rings = []
    for xi, yi, ti in zip(x, ys, thick):
        rings.append(np.array([[xi + ti * 0.5, yi, -w * 0.5], [xi + ti * 0.5, yi, w * 0.5],
                               [xi - ti * 0.5, yi, w * 0.5], [xi - ti * 0.5, yi, -w * 0.5]]))
    return _prism(rings)


def _bow_parts() -> List[Tuple[str, str, Dict[str, np.ndarray], List[float]]]:
    half, depth, curl = BOW["half"], BOW["depth"], BOW["curl"]
    limbs = _bow_limbs(half, depth, curl, BOW["limb_w"], BOW["limb_t"], BOW["tip_t"])
    riser = _box(depth, 0.0, 0.0, 0.022, 0.11, 0.018)
    return [("limbs", "bow_wood", _flat_shade(limbs, (0, 1)), [0.36, 0.2, 0.12, 1.0]),
            ("riser", "grip_wrap", _flat_shade(riser, (0, 1)), [0.18, 0.10, 0.14, 1.0]),
            ("tips", "tip_gold", _flat_shade(_merge([_box(depth - _limb_x(BOW, sgn * half), sgn * half, 0, 0.012, 0.03, 0.012)
                                                      for sgn in (-1, 1)]), (0, 1)), [0.85, 0.62, 0.22, 1.0])]


def _limb_x(b: Dict[str, float], y: float) -> float:
    u = abs(y) / b["half"]
    return b["depth"] * np.sin(np.pi * 0.5 * u) - b["curl"] * max(0.0, (u - 0.82) / 0.18) ** 2


def _merge(parts: List[Part]) -> Part:
    pos, tris, off = [], [], 0
    for p, t in parts:
        pos.append(p)
        tris.append(t + off)
        off += len(p)
    return np.concatenate(pos), np.concatenate(tris)


# Recurve bow proportions (metres): half-length, how far the riser stands in front of the limb tips,
# the recurve curl, limb width / thickness. The string rests at the tips (x ~ 0).
BOW = {"half": 0.62, "depth": 0.14, "curl": 0.05, "limb_w": 0.034, "limb_t": 0.028, "tip_t": 0.014}
SPEAR = {"butt": -0.78, "head_base": 1.12, "head_tip": 1.5, "shaft_r": 0.017, "head_w": 0.08, "head_t": 0.018}


# Whip blade (metres): handle below the grip, then `segments` blade pieces of `seg_len` with a small
# gap, each a flat diamond-section tooth tapering toward the tip.
WHIP = {"handle_lo": -0.22, "guard_y": 0.1, "first": 0.14, "segments": 10, "seg_len": 0.125, "gap": 0.012,
        "w0": 0.07, "w1": 0.028, "t": 0.014, "grip_r": 0.018}


def build_weapon_glb(weapon_id: str) -> bytes:
    if weapon_id == "lumina_whip_blade":
        return _whip_blade()
    if weapon_id == "lumina_recurve_bow":
        return _assemble(weapon_id, _bow_parts())
    if weapon_id == "lumina_spear":
        sp = SPEAR
        return _assemble(weapon_id, [
            ("shaft", "shaft_wood", _flat_shade(_cylinder(sp["butt"], sp["head_base"], sp["shaft_r"], flare=1.04), (0, 1)), [0.55, 0.38, 0.24, 1.0]),
            ("collar", "collar_gold", _flat_shade(_cylinder(sp["head_base"] - 0.06, sp["head_base"] + 0.01, sp["shaft_r"] * 1.45, flare=1.1), (0, 1)), [0.85, 0.62, 0.22, 1.0]),
            ("head", "head_steel", _flat_shade(_spear_head(sp["head_base"], sp["head_tip"], sp["head_w"], sp["head_t"]), (0, 1)), [0.80, 0.84, 0.92, 1.0]),
            ("butt", "butt_gold", _flat_shade(_cylinder(sp["butt"] - 0.05, sp["butt"], sp["shaft_r"] * 1.3), (0, 1)), [0.85, 0.62, 0.22, 1.0]),
        ])
    s = SPECS[weapon_id]
    parts = [
        ("blade", "blade_steel", _flat_shade(_blade(s), (0, 1)), [0.80, 0.84, 0.92, 1.0]),
        ("guard", "guard_gold", _flat_shade(_box(0, s["blade_base"] - s["guard_h"], 0, s["guard_w"] * 0.5, s["guard_h"] * 0.5, s["guard_d"] * 0.5), (0, 2)), [0.85, 0.62, 0.22, 1.0]),
        ("grip", "grip_wrap", _flat_shade(_cylinder(s["grip_lo"], s["blade_base"] - 1.5 * s["guard_h"], s["grip_r"], flare=1.12), (0, 1)), [0.18, 0.10, 0.14, 1.0]),
        ("pommel", "pommel_gold", _flat_shade(_pommel(s["grip_lo"] - s["pommel_r"] * 0.9, s["pommel_r"]), (0, 1)), [0.85, 0.62, 0.22, 1.0]),
    ]
    return _assemble(weapon_id, parts)


def _assemble(weapon_id: str, parts) -> bytes:
    b = GlbBuilder()
    nodes, meshes, materials = [], [], []
    for i, (node_name, mat_name, attrs, color) in enumerate(parts):
        materials.append({"name": mat_name, "pbrMetallicRoughness": {"baseColorFactor": color,
                          "metallicFactor": 0.9 if "steel" in mat_name or "gold" in mat_name else 0.0, "roughnessFactor": 0.35}})
        prim = {"attributes": {
            "POSITION": b.add_accessor(attrs["POSITION"].astype(np.float32), ARRAY_BUFFER, with_bounds=True),
            "NORMAL": b.add_accessor(attrs["NORMAL"].astype(np.float32), ARRAY_BUFFER),
            "TEXCOORD_0": b.add_accessor(attrs["TEXCOORD_0"].astype(np.float32), ARRAY_BUFFER)},
            "indices": b.add_accessor(attrs["indices"], ELEMENT_ARRAY_BUFFER), "material": i, "mode": 4}
        meshes.append({"name": node_name, "primitives": [prim]})
        nodes.append({"name": node_name, "mesh": i})
    doc = {"asset": {"version": "2.0", "generator": "lumina sample_props"}, "scene": 0,
           "scenes": [{"nodes": [len(nodes)]}],
           "nodes": nodes + [{"name": weapon_id, "children": list(range(len(nodes)))}],
           "meshes": meshes, "materials": materials,
           "extras": {"license": "CC0-1.0", "author": "Lumina sample props"}}
    return b.finish(doc)


def _whip_segment(y0: float, y1: float, w_base: float, w_top: float, t: float, point: bool) -> Part:
    """One blade tooth: diamond section, wide at its base, narrower (or pointed) at its top."""
    def ring(y, w):
        return np.array([[w * 0.5, y, 0], [0, y, t * 0.5], [-w * 0.5, y, 0], [0, y, -t * 0.5]])
    if not point:
        return _prism([ring(y0, w_base), ring(y1, w_top)])
    pos, tris = _prism([ring(y0, w_base), ring(y0 + (y1 - y0) * 0.45, w_top)], cap_top=False)
    tip = len(pos)
    pos = np.concatenate([pos, [[0, y1, 0]]])
    return pos, np.concatenate([tris, np.array([[4 + i, tip, 4 + (i + 1) % 4] for i in range(4)])])


def _whip_blade() -> bytes:
    """The skinned sample: handle + guard on the root bone, one bone per blade segment."""
    w = WHIP
    n = int(w["segments"])
    starts = [w["first"] + k * (w["seg_len"] + w["gap"]) for k in range(n)]
    tip_y = starts[-1] + w["seg_len"]
    pieces = [("grip_wrap", _cylinder(w["handle_lo"], w["guard_y"] - 0.02, w["grip_r"], flare=1.12), 0, [0.18, 0.10, 0.14, 1.0]),
              ("guard_gold", _box(0, w["guard_y"], 0, 0.06, 0.018, 0.03), 0, [0.85, 0.62, 0.22, 1.0])]
    for k, y0 in enumerate(starts):
        u0, u1 = k / n, (k + 1) / n
        wb = w["w0"] + (w["w1"] - w["w0"]) * u0
        wt = w["w0"] + (w["w1"] - w["w0"]) * u1
        pieces.append(("blade_steel", _whip_segment(y0, y0 + w["seg_len"], wb, wt * 0.55, w["t"], k == n - 1), k + 1,
                       [0.80, 0.84, 0.92, 1.0]))
    b = GlbBuilder()
    mats = []
    mat_index = {}
    prims = []
    for name, part, joint, color in pieces:
        if name not in mat_index:
            mat_index[name] = len(mats)
            mats.append({"name": name, "pbrMetallicRoughness": {"baseColorFactor": color,
                         "metallicFactor": 0.9 if name != "grip_wrap" else 0.0, "roughnessFactor": 0.35}})
        prims.append((mat_index[name], _flat_shade(part, (0, 1)), joint))
    by_mat = {}
    for mi, attrs, joint in prims:
        by_mat.setdefault(mi, []).append((attrs, joint))
    primitives = []
    for mi, items in sorted(by_mat.items()):
        pos = np.concatenate([a["POSITION"] for a, _ in items])
        nrm = np.concatenate([a["NORMAL"] for a, _ in items])
        uv = np.concatenate([a["TEXCOORD_0"] for a, _ in items])
        joints = np.concatenate([np.tile([j, 0, 0, 0], (len(a["POSITION"]), 1)) for a, j in items]).astype(np.uint16)
        weights = np.tile([1.0, 0.0, 0.0, 0.0], (len(pos), 1)).astype(np.float32)
        primitives.append({"attributes": {
            "POSITION": b.add_accessor(pos.astype(np.float32), ARRAY_BUFFER, with_bounds=True),
            "NORMAL": b.add_accessor(nrm.astype(np.float32), ARRAY_BUFFER),
            "TEXCOORD_0": b.add_accessor(uv.astype(np.float32), ARRAY_BUFFER),
            "JOINTS_0": b.add_accessor(joints, ARRAY_BUFFER),
            "WEIGHTS_0": b.add_accessor(weights, ARRAY_BUFFER)},
            "indices": b.add_accessor(np.arange(len(pos), dtype=np.uint32), ELEMENT_ARRAY_BUFFER), "material": mi, "mode": 4})
    # bones: the handle at the grip, then one per segment (at its base) and an end bone at the tip
    bone_y = [0.0] + starts + [tip_y]
    names = ["whip_handle"] + ["seg_%02d" % k for k in range(n)] + ["seg_tip"]
    nodes = []
    for k, (nm, y) in enumerate(zip(names, bone_y)):
        node = {"name": nm, "translation": [0.0, float(y - (bone_y[k - 1] if k else 0.0)), 0.0]}
        if k + 1 < len(names):
            node["children"] = [k + 1]
        nodes.append(node)
    ibm = np.stack([np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, -y, 0, 1]], dtype=np.float32) for y in bone_y])
    mesh_node = len(nodes)
    nodes.append({"name": "whip_blade_mesh", "mesh": 0, "skin": 0})
    nodes.append({"name": "lumina_whip_blade", "children": [0, mesh_node]})
    doc = {"asset": {"version": "2.0", "generator": "lumina sample_props"}, "scene": 0,
           "scenes": [{"nodes": [len(nodes) - 1]}], "nodes": nodes,
           "meshes": [{"name": "whip_blade", "primitives": primitives}], "materials": mats,
           "skins": [{"joints": list(range(len(names))), "skeleton": 0,
                      "inverseBindMatrices": b.add_accessor(ibm.reshape(-1, 16), None, type_override="MAT4")}],
           "extras": {"license": "CC0-1.0", "author": "Lumina sample props"}}
    return b.finish(doc)
