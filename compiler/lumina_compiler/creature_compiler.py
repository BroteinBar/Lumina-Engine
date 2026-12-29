# SPDX-License-Identifier: MPL-2.0
"""Any skinned glTF/GLB body (or declarative creature.yaml recipe) -> a Lumina character bundle
with a generic rig (monsters, animals, bosses).

    lumina-compile creature <rig.glb | creature.yaml> --out <dir> [--id ID] [--hip-height 0.6] [--hints hints.yaml]

The body plan is inferred from the rest pose (see motion_gen/body_plan.py; hints override it) and
written into the rig file, so the runtime and the move generator agree on which bones are the
pelvis, spine, head, legs, wings, tails and orbit pivots. The model is wrapped in a root rotated
into Lumina's body frame (+Z the way the body faces) when it does not already face that way, and
scaled so the reference height matches `hip_height`. Materials become Lumina cel materials from
the source albedo textures, PBR metallic/emissive factors, and optional recipe overrides.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

import numpy as np
import yaml

from .material_classifier import image_mean_linear, palette
from .gltf_io import Gltf, encode_glb
from .motion_gen.body_plan import generic_plan, humanoid_plan
from .motion_gen.moves import generate as generate_move, load_move, load_profile
from .motion_gen.skeleton import generic_from_gltf, humanoid_from_bundle, mat_to_quat


def _resolve_rel(base_dir: str, rel_or_abs: str) -> str:
    return rel_or_abs if os.path.isabs(rel_or_abs) else os.path.normpath(os.path.join(base_dir, rel_or_abs))


def _rest_bounds(g: Gltf, rotation: np.ndarray):
    """Active scene triangle bounds in the same upright frame as the compiled mesh."""
    from .part_swap import read_prims_world, subtree

    world = g.node_world_matrices()
    scene = g.doc["scenes"][g.doc.get("scene", 0)]
    low, high = np.inf, -np.inf
    for root in scene.get("nodes", []):
        for node in subtree(g.doc, root):
            if "mesh" not in g.doc["nodes"][node]:
                continue
            for prim in read_prims_world(g, node, world):
                y = prim["pos"][np.unique(prim["tris"])] @ rotation[1]
                if y.size:
                    if not np.isfinite(y).all():
                        raise ValueError("rest_height requires finite mesh positions")
                    low, high = min(low, float(y.min())), max(high, float(y.max()))
    if high - low <= 1e-8:
        raise ValueError("rest_height requires a nonzero triangle mesh height")
    return low, high


def compile_creature_recipe(recipe_path: str, out_dir: str, creature_id: Optional[str] = None,
                            hip_height: Optional[float] = None, log=print) -> Dict[str, Any]:
    """Compile a creature from a declarative YAML recipe (base_rig, body_plan, materials, style, moves)."""
    recipe = yaml.safe_load(open(recipe_path, "r", encoding="utf-8"))
    if not isinstance(recipe, dict):
        raise ValueError("creature recipe must be a YAML mapping: %s" % recipe_path)
    ver = recipe.get("version", 1)
    if ver != 1:
        raise ValueError("creature recipe '%s' has unsupported version %r (expected 1)" % (recipe_path, ver))
    base_rig = recipe.get("base_rig")
    if not isinstance(base_rig, str) or not base_rig.strip():
        raise ValueError("creature recipe '%s' missing 'base_rig'" % recipe_path)
    base_dir = os.path.dirname(os.path.abspath(recipe_path))
    rig_src = _resolve_rel(base_dir, base_rig)
    hints: Dict[str, Any] = dict(recipe.get("body_plan") or {})
    if recipe.get("materials"):
        hints["materials"] = dict(recipe["materials"])
    cid = creature_id or str(recipe.get("id") or _slug(os.path.splitext(os.path.basename(recipe_path))[0]))
    if "rest_height" in recipe and "hip_height" in recipe:
        raise ValueError("choose either rest_height or hip_height")
    rest = "rest_height" in recipe and hip_height is None
    hh = hip_height if hip_height is not None else recipe.get("rest_height" if rest else "hip_height", 0.6)
    if isinstance(hh, bool) or not isinstance(hh, (int, float)) or not np.isfinite(hh) or hh <= 0:
        raise ValueError("creature height must be a positive finite number")
    clearance = hints.get("hover_height", 0.0)
    if rest and (isinstance(clearance, bool) or not isinstance(clearance, (int, float))
                 or not np.isfinite(clearance) or clearance < 0):
        raise ValueError("hover_height must be nonnegative finite metres")
    rig = _compile_creature_glb(rig_src, out_dir, creature_id=cid, hip_height=hh, hints=hints, log=log,
                                use_rest_height=rest)
    rig["source"]["recipe"] = os.path.basename(recipe_path)
    if recipe.get("scale_class"):
        rig["body_plan"]["scale_class"] = str(recipe["scale_class"])

    style_path = recipe.get("style")
    move_paths: List[str] = list(recipe.get("moves") or [])
    generated: List[str] = []
    if style_path and move_paths:
        prof = load_profile(_resolve_rel(base_dir, str(style_path)))
        if rig["rig_kind"] == "humanoid":
            json.dump(rig, open(os.path.join(out_dir, "lumina_rig.json"), "w"), indent=1)
            sk = humanoid_from_bundle(out_dir)
            plan = humanoid_plan(sk)
        else:
            plan, sk = generic_plan(generic_from_gltf(rig_src), hints)
        moves_out = os.path.join(out_dir, "moves")
        os.makedirs(moves_out, exist_ok=True)
        for mp in move_paths:
            mv = load_move(_resolve_rel(base_dir, str(mp)))
            clip = generate_move(sk, plan, mv, prof)
            clip_file = os.path.join(moves_out, "%s.lumina_motion.json" % clip["id"])
            with open(clip_file, "w", encoding="utf-8") as fh:
                json.dump(clip, fh)
            generated.append(clip["id"])
        rig["generated_moves"] = generated
        log("[lumina] creature %s: generated %d moves (%s)" % (cid, len(generated), ", ".join(generated)))

    json.dump(rig, open(os.path.join(out_dir, "lumina_rig.json"), "w"), indent=1)
    return rig


PERSON = ["hips", "spine", "chest", "upperChest", "neck", "head"] + [s + b for s in ("left", "right") for b in (
    "Shoulder", "UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot", "Toes")]


def compile_creature(src: str, out_dir: str, creature_id: Optional[str] = None, hip_height: Optional[float] = None,
                     hints_path: Optional[str] = None, log=print) -> Dict[str, Any]:
    if src.lower().endswith((".yaml", ".yml")):
        return compile_creature_recipe(src, out_dir, creature_id=creature_id, hip_height=hip_height, log=log)
    hints = yaml.safe_load(open(hints_path)) if hints_path else None
    return _compile_creature_glb(src, out_dir, creature_id=creature_id,
                                 hip_height=0.6 if hip_height is None else hip_height, hints=hints, log=log)


def _compile_creature_glb(src: str, out_dir: str, creature_id: Optional[str] = None, hip_height: float = 0.6,
                          hints: Optional[Dict[str, Any]] = None, log=print,
                          use_rest_height: bool = False) -> Dict[str, Any]:
    raw = generic_from_gltf(src)
    plan, sk = generic_plan(raw, hints)
    R = np.array(sk.extra["body_rotation"])
    g = Gltf.load(src)
    doc = json.loads(json.dumps(g.doc))
    os.makedirs(os.path.join(out_dir, "textures"), exist_ok=True)
    if not np.allclose(R, np.eye(3), atol=1e-6):
        scene = doc["scenes"][doc.get("scene", 0)]
        doc["nodes"].append({"name": "LuminaBodyFrame", "rotation": mat_to_quat(R), "children": list(scene["nodes"])})
        scene["nodes"] = [len(doc["nodes"]) - 1]
    with open(os.path.join(out_dir, "model.glb"), "wb") as f:
        f.write(encode_glb(doc, g.bin))
    mat_hints = (hints or {}).get("materials") or {}
    materials, files = [], set()
    for mi, m in enumerate(doc.get("materials", [])):
        pbr = m.get("pbrMetallicRoughness", {})
        mname = m.get("name", "material%d" % mi)
        mhint = mat_hints.get(mname) or {}
        metallic = float(pbr.get("metallicFactor", 0.0))
        emissive = [float(v) for v in m.get("emissiveFactor", [0.0, 0.0, 0.0])]
        default_profile = "metal" if metallic >= 0.5 else ("eye" if "eye" in mname.lower() else "cloth")
        albedo = [float(v) for v in pbr.get("baseColorFactor", [1, 1, 1, 1])]
        if "tint" in mhint and isinstance(mhint["tint"], (list, tuple)):
            tint = [float(v) for v in mhint["tint"]]
            albedo = [round(albedo[i] * (tint[i] if i < len(tint) else 1.0), 5) for i in range(4)]
        if "emissive_color" in mhint and isinstance(mhint["emissive_color"], (list, tuple)):
            emissive = [float(v) for v in mhint["emissive_color"][:3]]
        entry = {"name": mname, "profile": str(mhint.get("profile", default_profile)),
                 "albedo_color": albedo,
                 "alpha_mode": m.get("alphaMode", "OPAQUE"), "alpha_cutoff": float(m.get("alphaCutoff", 0.5)),
                 "double_sided": bool(m.get("doubleSided", False)),
                 "outline_width": float(mhint.get("outline_width", 0.35))}
        if "glow_strength" in mhint:                             # what the albedo's alpha marks shines by itself (drawn_creature.shining)
            entry["glow_strength"] = float(mhint["glow_strength"])
        if "wet" in mhint:                                       # ink, slime, polished shell: it shines where a light lies on it
            entry["wet"] = float(mhint["wet"])
        if any(v > 1e-4 for v in emissive):
            entry["emissive_color"] = emissive
        mean = np.array(albedo[:3])
        tex = pbr.get("baseColorTexture")
        if tex is not None:
            img = doc["textures"][tex["index"]]["source"]
            data, mime = g.image_bytes(img)
            name = "textures/%s_albedo.%s" % (_free(_slug(entry["name"]), files), "jpg" if "jpeg" in mime else "png")
            open(os.path.join(out_dir, name), "wb").write(data)
            entry["albedo_texture"] = name
            mean *= image_mean_linear(data)[0]
        entry["albedo_mean"] = [*np.clip(mean, 0, 1).tolist(), 1.0]
        entry.update(palette(mean, entry["profile"]))
        if entry["profile"] == "emissive":
            ext = m.get("extensions", {}).get("KHR_materials_emissive_strength", {})
            entry["emission_strength"] = float(ext.get("emissiveStrength", 1.0))
        materials.append(entry)
    legs = [l for l in plan.limbs.values() if l.role == "leg"]
    if use_rest_height:
        low, high = _rest_bounds(g, R)
        ref_h = high - low
    elif legs:
        ref_h = float(sk.rest[plan.pelvis, 1] - min(sk.rest[l.effector, 1] for l in legs))
    else:
        ys = sk.rest[:, 1]
        ref_h = float(max(ys.max() - ys.min(), plan.units["leg"]))
    scale = hip_height / ref_h if ref_h > 1e-9 else 1.0
    cid = creature_id or _slug(os.path.splitext(os.path.basename(src))[0])
    N = sk.names
    hover_h = float((hints or {}).get("hover_height", 0.6 if plan.locomotion == "hover" else 0.0))
    rig = {
        "schema_version": 1, "character_id": cid, "display_name": cid, "generator": "lumina-compiler creature",
        "model_file": "model.glb", "scale": round(scale, 6), "rig_kind": "generic",
        "body_plan": {
            "archetype": plan.archetype, "locomotion": plan.locomotion, "hover_height": round(hover_h, 4),
            "pelvis": N[plan.pelvis], "spine": [N[j] for j in plan.spine], "neck": [N[j] for j in plan.neck],
            "head": N[plan.head], "jaw": N[plan.jaw] if plan.jaw is not None else None,
            "orbit_bones": [N[j] for j in plan.orbit_bones],
            "limbs": {n: {"role": l.role, "side": l.side, "ik": [N[j] for j in l.ik], "effector": N[l.effector],
                          "end": [N[j] for j in l.end]} for n, l in plan.limbs.items()},
            "units": {k: round(v * scale, 5) for k, v in plan.units.items()},
        },
        "humanoid_bones": {}, "materials": materials, "skins": {"default": {}}, "spring_chains": [],
        "expressions": {}, "face": {}, "source": {"format": "gltf", "file": os.path.basename(src)},
    }
    person = {n[0].upper() + n[1:]: n for n in PERSON if n in N}
    if all(n in person for n in ("Hips", "Head", "LeftUpperArm", "RightUpperArm", "LeftHand", "RightHand", "LeftUpperLeg", "RightUpperLeg", "LeftFoot", "RightFoot")):
        rig["rig_kind"], rig["humanoid_bones"] = "humanoid", person      # draw-creature's `upright`: moves, falls and gets up with the movements made for people
    if use_rest_height:
        rig["body_plan"]["rest_height"] = hip_height
        rig["body_plan"]["model_offset_y"] = round(hover_h - low * scale, 6)
    json.dump(rig, open(os.path.join(out_dir, "lumina_rig.json"), "w"), indent=1)
    log("[lumina] creature %s (%s/%s): %d joints, %s, ref %.2f m (scale %.4f) -> %s" % (
        cid, plan.archetype, plan.locomotion, len(N),
        ", ".join("%s(%s)" % (n, l.role) for n, l in plan.limbs.items()) or "no-limbs", hip_height, scale, out_dir))
    return rig


def _free(name: str, taken: set) -> str:
    """The name, or with a number where two materials come down to the same one."""
    out, n = name, 1
    while out in taken:
        n += 1
        out = "%s_%d" % (name, n)
    taken.add(out)
    return out


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in s).strip("_").lower() or "x"
