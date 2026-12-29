# SPDX-License-Identifier: MPL-2.0
"""Strict authoring check for local creature recipes. Emit JSON for automation."""
from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "compiler"))
from lumina_compiler.creature_compiler import compile_creature_recipe
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.material_classifier import PROFILE_DEFAULTS
from lumina_compiler.motion_gen.skeleton import generic_from_gltf
from lumina_compiler.schemas import ATTACHMENT_SLOTS

# Keep authoring vocabulary separate from the permissive loader for existing bundles.
TERMS = {
    "recipe": {
        "version": "integer 1 (default)",
        "id": "bundle identifier, defaults to recipe filename stem",
        "base_rig": "required skinned glTF or GLB path relative to recipe",
        "rest_height": "positive metres from lowest to highest rest vertex, excludes hover",
        "hip_height": "positive metres from support to pelvis, or skeleton span for legless rigs, default 0.6",
        "scale_class": ["small", "standard", "heavy", "colossal", "boss"],
        "body_plan": "optional joint and role overrides",
        "materials": "source material name to material overrides",
        "style": "style YAML path relative to recipe, required with moves",
        "moves": "list of move YAML paths relative to recipe, default empty",
    },
    "body_plan": {
        "archetype": ["biped", "quadruped", "winged", "serpentine", "floating", "multi_limbed"],
        "locomotion": ["grounded", "hover", "flight", "slither"],
        "hover_height": "nonnegative metres, default 0.6 for hover and 0 otherwise",
        "pelvis": "joint name", "head": "joint name", "jaw": "joint name",
        "orbit_bones": "list of pivot joint names or mapping keyed by joint name",
        "roles": "inferred limb ID to leg, arm, wing or tail",
        "arm_clavicles": "boolean, default false, arm chain begins with a clavicle",
    },
    "material": {
        "profile": sorted(PROFILE_DEFAULTS),
        "tint": "three or four nonnegative linear RGB(A) multipliers, default ones",
        "emissive_color": "three nonnegative linear RGB channels, default glTF emissiveFactor",
        "outline_width": "nonnegative outline width, default 0.35",
    },
    "playback": {
        "slots": list(ATTACHMENT_SLOTS),
        "attachment.bone": "semantic name or exact skeleton joint in generic equip_attachment overrides",
        "attachment.reach_extension_m": "extra world metres past contact after fitting, nonnegative, default 0",
        "approach.clearance_slot": "one equipped slot, only with gap: move, absent or hidden adds zero",
        "camera.frame_actor": "caster, target or formation slot, omitted disables fitting on this cue",
        "camera.frame_blade": "boolean, include caster blade endpoints, default false",
        "pose.open": "0 faces the battle axis, 1 uses formation stance, default 1",
        "move.striker": "use a resolved limb ID such as arm_fr for an arm strike",
        "move.params.fist_height": "aim in leg lengths above ground, default chest height plus 0.1 rig units",
    },
    "rules": ["Choose at most one of hip_height and rest_height.",
              "Omitted anatomy and locomotion are inferred. Scale class is descriptive.",
              "Use rest_height for floor placement with hover_height."],
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def mapping(value, where):
    require(isinstance(value, dict), f"{where} must be a mapping")
    return value


def fields(data, group):
    for key, value in mapping(data, group).items():
        term = TERMS[group].get(key)
        require(term is not None, f"unknown {group} field {key!r}")
        if isinstance(term, list):
            require(value in term, f"{group}.{key} must be one of {term}")


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def name(value):
    return isinstance(value, str) and bool(value.strip())


def check(path: Path):
    recipe = yaml.safe_load(path.read_text(encoding="utf-8"))
    fields(recipe, "recipe")
    version = recipe.get("version", 1)
    require(type(version) is int and version == 1, "version must be integer 1")
    for key in ("base_rig", "id", "style"):
        if key == "base_rig" or key in recipe:
            require(name(recipe.get(key)), f"{key} requires a nonempty string")
    moves = recipe.get("moves", [])
    require(isinstance(moves, list) and all(map(name, moves)), "moves must be a list of paths")
    require(not moves or "style" in recipe, "moves require style")
    for file in [recipe["base_rig"], *moves] + ([recipe["style"]] if "style" in recipe else []):
        require((path.parent / file).is_file(), f"missing source {file}")
    source = str(path.parent / recipe["base_rig"])
    sk = generic_from_gltf(source)
    plan = recipe.get("body_plan", {})
    fields(plan, "body_plan")
    require(type(plan.get("arm_clavicles", False)) is bool, "arm_clavicles must be boolean")
    require(number(plan.get("hover_height", 0)), "invalid hover_height")
    for key in ("head", "jaw", "pelvis"):
        if key in plan:
            require(name(plan[key]) and plan[key] in sk.index, f"unknown {key} joint {plan[key]}")
    pivots = plan.get("orbit_bones", [])
    require(isinstance(pivots, (list, dict)), "orbit_bones must be a list or mapping")
    for joint in pivots:
        require(name(joint) and joint in sk.index, f"unknown orbit joint {joint}")
    roles = mapping(plan.get("roles", {}), "roles")
    for limb, role in roles.items():
        require(role in ("leg", "arm", "wing", "tail"), f"unsupported role {role} for {limb}")
    materials = Gltf.load(source).doc.get("materials", [])
    names = {m.get("name", f"material{i}") for i, m in enumerate(materials)}
    for key, mat in mapping(recipe.get("materials", {}), "materials").items():
        require(key in names, f"unknown material {key!r}")
        fields(mat, "material")
        require(number(mat.get("outline_width", .35)), f"invalid outline_width on {key}")
        for prop, lengths in (("tint", (3, 4)), ("emissive_color", (3,))):
            if prop in mat:
                v = mat[prop]
                require(isinstance(v, list) and len(v) in lengths and all(map(number, v)),
                        f"invalid {prop} on {key}")
    with tempfile.TemporaryDirectory() as out:
        rig = compile_creature_recipe(str(path), out, log=lambda *_: None)
        generated = rig.get("generated_moves", [])
        require(len(set(generated)) == len(moves), "duplicate or missing generated clip IDs")
        actual = rig["body_plan"]
        for limb in roles:
            require(limb in actual["limbs"], f"unknown limb {limb}")
        return {"ok": True, "body_plan": actual, "clips": generated, "materials": sorted(names)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--terms", action="store_true")
    mode.add_argument("--recipe", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(TERMS if args.terms else check(args.recipe), indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, yaml.YAMLError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
