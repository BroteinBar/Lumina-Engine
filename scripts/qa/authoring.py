# SPDX-License-Identifier: MPL-2.0
"""Machine-readable vocabulary and compiler-backed checks for local authoring."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "compiler"))
from lumina_compiler import face_recipe, facial_hair, fx, scalp_sections, schemas
from lumina_compiler.motion_gen import moves
from lumina_compiler.material_classifier import PROFILE_DEFAULTS
if __package__:
    from . import ambient, creature_recipe
else:
    import ambient, creature_recipe


def terms():
    return {
        "character": {
            "required": ["version: 1", "id", "source or base_body"],
            "proportions": {"height_m": [.5, 3], "shoulder_scale": [.7, 1.3],
                            "head_scale": [.7, 1.3], **dict.fromkeys(schemas.BODY_SCALES, [.8, 1.2])},
            "units": "Height in metres. Scales are multipliers with neutral 1. Face offsets are signed.",
            "face_portrait": {"use": "start here when the character has a portrait", "image": "level front portrait path",
                              "landmarks": "optional face_portrait.json from an earlier build", "strength": [0, 1],
                              "paint": "boolean, default true",
                              "make_one": "lumina-compile draw-portrait --reference ART --out DIR --comfy URL"},
            "drawn_hair": {"use": "start here when the art shows the hair", "guide": "docs/DRAWN_CHARACTERS.md",
                           "command": "lumina-compile draw-hair --character BALD_BUNDLE --portrait ART --hair WORDS "
                                      "--length short|long --config generators.yaml --out DIR",
                           "wear_it": "attachments: [{slot: hair, bundle: DIR/hair_bundle}]"},
            "drawn_garments": {"use": "start here when the art shows the clothes", "guide": "docs/DRAWN_CHARACTERS.md",
                               "command": "lumina-compile draw-outfit OUTFIT.yaml --config generators.yaml --out DIR",
                               "piece_kinds": ["shoes", "fitted", "coat", "cuffs", "band", "ring"],
                               "wear_it": "drawn_garments: [DIR/outfit.glb]"},
            "face_shape": face_recipe.RANGES, "face_art": face_recipe.ART_RANGES,
            "face_art_choices": {"eye_template": sorted(face_recipe.EYES), "brow_template": sorted(face_recipe.BROWS),
                                 "pupil_shape": ["round", "slit", "oval"],
                                 "highlight_pattern": ["original", "twin", "none"]},
            "face_art_hex_colors": face_recipe.COLORS, "face_art_uv_paths": face_recipe.LAYERS,
            "scalp_sections": scalp_sections.SECTIONS, "scalp_style": scalp_sections.STYLE_RANGES,
            "facial_hair": {"groups": facial_hair.GROUPS, "limits": facial_hair.LIMITS},
        },
        "skin": {"material_fields": sorted(schemas.SKIN_KEYS), "profiles": sorted(PROFILE_DEFAULTS),
                 "slot_overrides": schemas.ATTACHMENT_OVERRIDE_KEYS},
        "attachments": {
            "format": "A list of attachment entries, each with slot and bundle path",
            "default_bones": schemas.ATTACHMENT_SLOT_DEFAULT_BONE,
            "bones": schemas.ATTACHMENT_BONES,
            "offset_pos": "bone-local XYZ metres", "offset_rot_deg": "XYZ degrees applied in YXZ order",
            "scale": "uniform multiplier", "hidden": "boolean, default false",
            "reach_extension_m": "nonnegative additional world metres for approach.clearance_slot",
        },
        "weapon": {"versions": schemas.WEAPON_VERSIONS, "required": ["id", "source", "archetype", "sockets"],
                   "required_sockets": ["primary_grip", "blade_base", "blade_tip"],
                   "known_sockets": sorted(schemas.SOCKETS), "grips": sorted(schemas.GRIP_MODES),
                   "finger_presets": sorted(schemas.FINGER_PRESETS), "defaults": schemas.ARCHETYPE_DEFAULTS},
        "creature": creature_recipe.TERMS,
        "ambient": ambient.TERMS,
        "route": ambient.ROUTE_TERMS,
        "presentation": ambient.PRESENTATION_TERMS,
        "style": {"traits": moves.TRAITS, "range": [0, 1], "default": .5,
                  "lead_side": ["left", "right"], "lead_s": "seconds per drive group, default 0.045",
                  "commitment": "0 to 1, defaults to weight"},
        "move": {"phase_duration": "seconds or [fast, slow]", "channels_by_group": moves.GROUPS,
                 "additional_channels": ["jaw", "step_<limb>"],
                 "ease": sorted(moves.EASES), "strikers": sorted(moves.STRIKERS),
                 "paths": sorted(moves.PATHS), "additional_strikers": "resolved limb IDs and hand/foot sides"},
        "fx": {"parameter_types": sorted(fx.PARAM_TYPES), "layer_tracks": fx.LAYER_TRACKS,
               "anchor_pattern": schemas.AT_RE.pattern, "impact_modes": sorted(schemas.IMPACT_MODES),
               "projectiles": sorted(schemas.PROJECTILE_KINDS)},
        "choreography": {"ticks_per_second": moves.FPS, "tracks": schemas.TRACKS,
                         "camera_spaces": sorted(schemas.CAMERA_SPACES), "ease": sorted(schemas.EASES),
                         "events": sorted(schemas.EVENT_TYPES), "reactions": sorted(schemas.REACTIONS),
                         "hit_frame": {"source": "role or slot", "target": "one signal",
                                       "target_slots": "ordered distinct slots, one signal per slot when target omitted"},
                         "return": {"actor": "role or slot", "actors": "distinct slots instead of actor"},
                         "host_idle": {"scope": "actor entry in battle.json or stage.configure_idle(slot, settings)",
                                       "ticks": "integers 0..3600 at 60 Hz", "phase_ticks": 0,
                                       "blend_in_ticks": 2, "recovery_ticks": 6, "after_action": False,
                                       "move": "optional bundle move ID, without style suffix",
                                       "gestures": [], "gesture_choices": ["look_left", "look_right", "shift_weight", "adjust_grip"],
                                       "gesture_period_ticks": 240, "gesture_duration_ticks": 72},
                         "pursue": "move entry actor reference, follows from start to contact",
                         "intercept_height": "boolean, pursue target elevation and descend after contact",
                         "interruptible": "boolean, incoming hit_light, hit_heavy or ko cancels later move cues",
                         "pursuit_gap_m": "positive metres along battle axis, defaults to measured reach",
                         "playback": creature_recipe.TERMS["playback"]},
    }


def check(kind, path):
    if kind == "presentation":
        return ambient.check_presentation(path)
    if kind == "route":
        return ambient.check_route(path)
    if kind == "ambient":
        return ambient.check(path)
    if kind == "creature":
        return creature_recipe.check(path)
    filename = str(path)
    if kind == "attachments":
        source = schemas.load_yaml(filename)
        if not isinstance(source, list):
            raise ValueError("attachments must be a list")
        entries = schemas.validate_attachments(source, filename, str(path.parent))
        fields = {"slot", "bundle", "bone", "offset_pos", "offset_rot_deg", "reach_extension_m",
                  "scale", "attachment_id", "hidden"}
        for entry in source:
            if set(entry) - fields:
                raise ValueError(f"unknown attachment fields {set(entry) - fields}")
        return {"ok": True, "slots": [a["slot"] for a in entries]}
    if kind == "style":
        profile = moves.load_profile(filename)
        raw = schemas.load_yaml(filename)
        numeric = {"stance", "seed", "lead_s", "elbow_flare", "commitment"}
        unknown = set(raw) - numeric - {"version", "id", "traits", "base", "lead_side", "overrides"}
        if unknown:
            raise ValueError(f"unknown style fields {unknown}")
        if any(isinstance(raw.get(k), bool) for k in numeric) or any(
                isinstance(v, bool) for v in raw.get("traits", {}).values()):
            raise ValueError("style numbers cannot be booleans")
        if profile.lead_side not in ("left", "right"):
            raise ValueError("lead_side must be left or right")
        for key, value in (("stance", profile.stance), ("elbow_flare", profile.elbow_flare),
                           ("commitment", profile.commitment)):
            if value is not None and not 0 <= value <= 1:
                raise ValueError(f"{key} must be in 0..1")
        if not math.isfinite(profile.lead_s) or profile.lead_s < 0:
            raise ValueError("lead_s must be finite and nonnegative")
        for key, value in profile.traits.items():
            if key not in moves.TRAITS or not 0 <= value <= 1:
                raise ValueError(f"invalid trait {key}")
        return {"ok": True, "id": profile.id}
    if kind == "move":
        move = moves.load_move(filename)
        phases, _ = moves.resolve_move(move, moves.load_profile({"id": "neutral"}))
        if not phases:
            raise ValueError("move requires phases")
        contact = (move.get("contact") or {}).get("phase")
        if contact is not None and contact not in {p.name for p in phases}:
            raise ValueError(f"unknown contact phase {contact}")
        channels = set().union(*moves.GROUPS.values())
        for raw in move["phases"]:
            duration = raw.get("duration", .1)
            if isinstance(duration, dict):
                duration = duration.get("range", [])
            for value in duration if isinstance(duration, list) else [duration]:
                if isinstance(value, bool) or not math.isfinite(value) or value < 0 or (value == 0 and raw.get("name") != "hold"):
                    raise ValueError("only hold can have zero duration, all durations must be finite and nonnegative")
        for phase in phases:
            unknown = {k for k in phase.keys if k not in channels and k != "jaw"
                       and not (k.startswith("step_") and len(k) > 5)}
            if unknown:
                raise ValueError(f"unknown channels {unknown}")
            if phase.ease not in moves.EASES or not math.isfinite(phase.duration):
                raise ValueError(f"invalid ease or duration in {phase.name}")
        return {"ok": True, "id": move["id"], "phases": [p.name for p in phases]}
    loader = {"character": schemas.load_character_manifest, "weapon": schemas.load_weapon_manifest,
              "skin": schemas.load_skin, "choreography": schemas.load_choreography, "fx": fx.load_preset_file}
    data = loader[kind](filename)
    if kind == "skin" and "materials" in data:
        raise ValueError("use material_overrides instead of materials")
    return {"ok": True, "id": data.get("id")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["terms", *terms()])
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    if args.kind == "terms":
        if args.files:
            parser.error("terms takes no files")
        print(json.dumps(terms(), indent=2, sort_keys=True))
        return 0
    if not args.files:
        parser.error("provide one or more YAML paths")
    failed = False
    for path in args.files:
        try:
            result = check(args.kind, path)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, yaml.YAMLError) as exc:
            result = {"ok": False, "error": str(exc)}
        print(json.dumps({"path": str(path), **result}))
        failed |= not result["ok"]
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
