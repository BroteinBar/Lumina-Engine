# SPDX-License-Identifier: MPL-2.0
"""Manifest loading and strict validation: character.yaml, skins, weapon.yaml, choreography.

YAML is read with YAML 1.2 boolean rules (only true/false are booleans). PyYAML's default 1.1 rules
turn `blink: off` into False; the runtime's GDScript parser keeps it as the string "off", and the
two must agree on what a choreography file means.
"""
from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List, Optional

import yaml

from .material_classifier import PROFILES


class ManifestError(ValueError):
    pass


class _Yaml12Loader(yaml.SafeLoader):
    pass


_Yaml12Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


def load_yaml(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.load(fh, Loader=_Yaml12Loader)


def loads_yaml(text: str) -> Any:
    return yaml.load(text, Loader=_Yaml12Loader)


def _refuse_unknown(kind: str, data: Any, where: str) -> None:
    from .fields import unknown_fields
    problems = unknown_fields(kind, data, where)
    if problems:
        raise ManifestError("\n".join(problems))


def plain_name(value: Any, where: str) -> str:
    """An id or a name out of a recipe becomes part of file names, here and on the machine with the models: no way out of the folder, and
    nothing a shell reads as a command."""
    if not re.fullmatch(r"\w[\w-]*", str(value)):
        raise ManifestError("%s: %r is no name: letters, digits, _ and - only" % (where, value))
    return str(value)


def _require(d: Dict[str, Any], key: str, where: str) -> Any:
    if key not in d:
        raise ManifestError("%s: missing required field '%s'" % (where, key))
    return d[key]


def _output_path(manifest_path: str, output: Any, kind: str, ident: str) -> str:
    """Resolve a manifest's `output:`.

    Sample manifests live at samples/<kind>/<id>/<kind-file>.yaml and say
    `output: ../compiled/<kind>/<id>`, meaning relative to the category folder samples/<kind>/ —
    which lands at samples/compiled/<kind>/<id>, the bundle path the runtime expects."""
    category = os.path.dirname(os.path.dirname(os.path.abspath(manifest_path)))
    rel = output or os.path.join("..", "compiled", kind, ident)
    return os.path.normpath(os.path.join(category, rel))


# -------------------------------------------------------------------------------- attachments

## Canonical modular-equipment slots. Every slot snaps to one canonical humanoid bone; the runtime
## hangs the compiled attachment bundle off that bone with a BoneAttachment3D, so gear tracks 100%
## of mocap and IK motion.
ATTACHMENT_SLOTS = ("chest", "left_shoulder", "right_shoulder", "left_forearm", "right_forearm",
                    "hips", "back", "head", "left_shin", "right_shin", "left_hand_shield", "left_hand", "right_hand", "hair")
ATTACHMENT_BONES = ("chest", "leftUpperArm", "rightUpperArm", "leftLowerArm", "rightLowerArm",
                    "hips", "head", "leftLowerLeg", "rightLowerLeg", "leftHand", "rightHand")
ATTACHMENT_SLOT_DEFAULT_BONE = {
    "chest": "chest",
    "left_shoulder": "leftUpperArm",
    "right_shoulder": "rightUpperArm",
    "left_forearm": "leftLowerArm",
    "right_forearm": "rightLowerArm",
    "hips": "hips",
    "back": "chest",
    "head": "head",
    "left_shin": "leftLowerLeg",
    "right_shin": "rightLowerLeg",
    "left_hand_shield": "leftLowerArm",
    "left_hand": "leftHand",
    "right_hand": "rightHand",
    "hair": "head",                     # apart from `head`, so a hat and hair are worn together
}

# Per-character slot overrides a skin may carry (offsets/scale re-applied on apply_skin).
ATTACHMENT_OVERRIDE_KEYS = ("offset_pos", "offset_rot_deg", "scale", "bone", "hidden")


def _validate_vec3(value: Any, where: str, key: str) -> List[float]:
    if not (isinstance(value, list) and len(value) == 3
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value)):
        raise ManifestError("%s: %s must be [x, y, z]" % (where, key))
    return [float(x) for x in value]


def validate_attachments(entries: Any, where: str, base: str) -> List[Dict[str, Any]]:
    """Normalise a character manifest's optional `attachments:` list.

    Each entry: {bundle: <path to a compiled attachment bundle dir>, slot: <canonical slot>,
    bone?: <canonical bone, default per slot>, offset_pos?: [x,y,z], offset_rot_deg?: [x,y,z],
    scale?: float, attachment_id?: str, hidden?: bool}. `bundle` is resolved relative to the
    manifest's directory and stored absolute under `_bundle_abs`."""
    out: List[Dict[str, Any]] = []
    if entries is None:
        return out
    if not isinstance(entries, list):
        raise ManifestError("%s: attachments must be a list" % where)
    for i, a in enumerate(entries):
        w = "%s attachments[%d]" % (where, i)
        if not isinstance(a, dict):
            raise ManifestError("%s: not a mapping" % w)
        bundle = _require(a, "bundle", w)
        slot = _require(a, "slot", w)
        if slot not in ATTACHMENT_SLOTS:
            raise ManifestError("%s: unknown attachment slot '%s' (valid: %s)" % (w, slot, ", ".join(ATTACHMENT_SLOTS)))
        bone = a.get("bone") or ATTACHMENT_SLOT_DEFAULT_BONE[slot]
        if bone not in ATTACHMENT_BONES:
            raise ManifestError("%s: unknown attachment bone '%s' (valid: %s)" % (w, bone, ", ".join(ATTACHMENT_BONES)))
        entry: Dict[str, Any] = {"slot": slot, "bone": bone,
                                 "_bundle_abs": os.path.normpath(os.path.join(base, str(bundle)))}
        if "reach_extension_m" in a:
            reach = a["reach_extension_m"]
            if not _is_num(reach) or not math.isfinite(reach) or reach < 0:
                raise ManifestError("%s: reach_extension_m must be finite and nonnegative" % w)
            entry["reach_extension_m"] = float(reach)
        if a.get("offset_pos") is not None:
            entry["offset_pos"] = _validate_vec3(a["offset_pos"], w, "offset_pos")
        if a.get("offset_rot_deg") is not None:
            entry["offset_rot_deg"] = _validate_vec3(a["offset_rot_deg"], w, "offset_rot_deg")
        if a.get("scale") is not None:
            entry["scale"] = float(a["scale"])
        if a.get("attachment_id"):
            entry["attachment_id"] = str(a["attachment_id"])
        if a.get("hidden"):
            entry["hidden"] = True
        out.append(entry)
    return out


# -------------------------------------------------------------------------------- character

CONTOUR_SCALES = ("neck_scale", "trapezius_scale", "deltoid_scale", "bust_scale", "bust_volume_scale", "seat_scale")
LENGTH_SCALES = ("torso_length_scale", "neck_length_scale", "crown_scale", "upper_arm_length_scale", "lower_arm_length_scale",
                 "upper_leg_length_scale", "lower_leg_length_scale", "hand_scale", "foot_scale")
BODY_SCALES = LENGTH_SCALES + CONTOUR_SCALES + ("hip_scale", "waist_scale", "chest_scale", "arm_length_scale", "leg_length_scale",
               "arm_thickness_scale", "leg_thickness_scale", "torso_taper_scale", "upper_arm_thickness_scale",
               "lower_arm_thickness_scale", "upper_leg_thickness_scale", "lower_leg_thickness_scale", "neck_thickness_scale")
# How far a control may go. Girths reach further than lengths: a broad fighter and a slight mage share a base body.
SCALE_LIMITS = {**{k: (0.8, 1.2) for k in BODY_SCALES},
                **{k: (0.7, 1.4) for k in ("hip_scale", "waist_scale", "chest_scale")},
                **{k: (0.7, 1.6) for k in BODY_SCALES if k.endswith("thickness_scale")},
                **{k: (0.7, 1.6) for k in ("bust_scale", "bust_volume_scale", "seat_scale", "deltoid_scale")},
                # A drawn giant's upper arm is half as long again as the base body's, and his hands are broad to match.
                "upper_arm_length_scale": (0.8, 1.6), "lower_arm_length_scale": (0.8, 1.6), "hand_scale": (0.8, 1.5),
                "neck_length_scale": (0.8, 1.8), "crown_scale": (0.6, 1.2)}


def _validate_parts(m: Dict[str, Any], where: str, base: str) -> None:
    """Recipe parts: `hair:` {source, scale?, offset?, match?}, `outfit:` {source, match?} and
    `proportions:` {height_m?, shoulder_scale?, head_scale?}. Sources resolve against the manifest."""
    from .face_recipe import validate_face
    validate_face(m, where, base)
    from .face_portrait import validate_portrait
    validate_portrait(m, where, base)
    if "hair_locks" in m:
        from .hair_locks import validate
        validate(m["hair_locks"], m.get("scalp_style"))
    if "scalp_style" in m:
        from .scalp_sections import validate_style
        validate_style(m["scalp_style"])
    if "scalp_sections" in m:
        from .scalp_sections import validate as validate_scalp
        validate_scalp(m["scalp_sections"])
    if "facial_hair" in m:
        from .facial_hair import validate
        validate(m["facial_hair"])
    for key in ("hair", "outfit"):
        part = m.get(key)
        if part is None:
            continue
        if isinstance(part, str):
            part = {"source": part}
        if not isinstance(part, dict) or not part.get("source"):
            raise ManifestError("%s: %s needs a source" % (where, key))
        part["_source_abs"] = os.path.normpath(os.path.join(base, str(part["source"])))
        if key == "hair":
            part["scale"] = float(part.get("scale", 1.0))
            if not 0.5 <= part["scale"] <= 2.0:
                raise ManifestError("%s: hair scale %.3f is outside 0.5..2.0" % (where, part["scale"]))
            part["offset"] = _validate_vec3(part.get("offset", [0, 0, 0]), where, "hair offset")
        if part.get("match") is not None:
            re.compile(str(part["match"]))
        m[key] = part
    if m.get("garments") is not None:
        g = m["garments"]
        if isinstance(g, str):
            g = [g]
        if not isinstance(g, list) or not all(isinstance(x, str) for x in g):
            raise ManifestError("%s: garments must be a list of fitted-garment .glb paths" % where)
        m["_garments_abs"] = [os.path.normpath(os.path.join(base, x)) for x in g]
    if type(m.get("bare_legs", False)) is not bool:
        raise ManifestError("%s: bare_legs is true or false: the base's painted stockings become skin" % where)
    if m.get("skin_shade") is not None:
        m["_skin_shade_abs"] = os.path.normpath(os.path.join(base, str(m["skin_shade"])))
        if not os.path.isfile(m["_skin_shade_abs"]):
            raise ManifestError("%s: skin_shade: no picture at %s (made by draw-skin)" % (where, m["_skin_shade_abs"]))
    if m.get("drawn_garments") is not None:
        g = m["drawn_garments"]
        if not isinstance(g, list) or not all(isinstance(x, str) for x in g):
            raise ManifestError("%s: drawn_garments must be a list of .glb paths written by draw-garment" % where)
        m["_drawn_garments_abs"] = [os.path.normpath(os.path.join(base, x)) for x in g]
    if "rigid_garments" in m:
        rigid = m["rigid_garments"]
        if not m.get("garments") or not isinstance(rigid, dict) or not all(
                isinstance(s, str) and s.strip() for pair in rigid.items() for s in pair):
            raise ManifestError("%s: rigid_garments requires garments and a mesh-to-bone mapping" % where)
    if m.get("hide_materials") is not None:
        re.compile(str(m["hide_materials"]))
    if "body_template" in m:
        template = m["body_template"]
        if not isinstance(template, str) or not template.strip():
            raise ManifestError("%s: body_template needs a YAML path" % where)
        data = load_yaml(os.path.join(base, template))
        if (not isinstance(data, dict) or data.get("version") != 1 or set(data) != {"version", "proportions"}
                or not isinstance(data["proportions"], dict)):
            raise ManifestError("%s: expected a version 1 body_template with proportions" % template)
        if not isinstance(m.get("proportions", {}), dict):
            raise ManifestError("%s: proportions must be a mapping" % where)
        m["proportions"] = {**data["proportions"], **m.get("proportions", {})}
    pr = m.get("proportions")
    if pr is not None:
        if not isinstance(pr, dict):
            raise ManifestError("%s: proportions must be a mapping" % where)
        unknown = set(pr) - {"height_m", "shoulder_scale", "head_scale"} - set(BODY_SCALES)
        if unknown:
            raise ManifestError("%s: unknown proportions %s" % (where, ", ".join(sorted(unknown))))
        for key in BODY_SCALES:
            low, high = SCALE_LIMITS[key]
            if key in pr and (type(pr[key]) not in (int, float) or not low <= pr[key] <= high):
                raise ManifestError("%s: %s must be a number in %s..%s" % (where, key, low, high))
        if pr.get("height_m") is not None and not 0.5 <= float(pr["height_m"]) <= 3.0:
            raise ManifestError("%s: height_m %.3f is outside 0.5..3.0" % (where, float(pr["height_m"])))
        for k, high in (("shoulder_scale", 2.0), ("head_scale", 1.3)):       # the joints of a man in plate stand twice as far out as a slim boy's
            if k in pr and not 0.7 <= float(pr[k]) <= high:
                raise ManifestError("%s: %s %.3f is outside 0.7..%.1f" % (where, k, float(pr[k]), high))
        m["proportions"] = {k: float(v) for k, v in pr.items() if v is not None}


def load_character_manifest(path: str) -> Dict[str, Any]:
    m = load_yaml(path)
    where = os.path.basename(path)
    if not isinstance(m, dict):
        raise ManifestError("%s: not a mapping" % where)
    if m.get("version") != 1:
        raise ManifestError("%s: version must be 1" % where)
    _refuse_unknown("character", m, where)
    if "source" not in m and m.get("base_body"):
        m["source"] = m["base_body"]          # recipe spelling: the clean base body the parts go onto
    for key in ("id", "source"):
        _require(m, key, where)
    base = os.path.dirname(os.path.abspath(path))
    m["_base_dir"] = base
    m["_source_path"] = os.path.normpath(os.path.join(base, m["source"]))
    plain_name(m["id"], where)
    m["_output_path"] = _output_path(path, m.get("output"), "characters", m["id"])
    _validate_parts(m, where, base)
    m.setdefault("scale", 1.0)
    m.setdefault("default_skin", "default")
    m.setdefault("material_profiles", [])
    m.setdefault("hide_nodes", [])
    if not isinstance(m["hide_nodes"], list):
        raise ManifestError("%s: hide_nodes must be a list of node names" % where)
    for rule in m["material_profiles"]:
        if rule.get("profile") not in PROFILES:
            raise ManifestError("%s: unknown profile '%s'" % (where, rule.get("profile")))
        re.compile(rule["match"])
    bake = {"face_sdf": True, "inner_ink": True, "smooth_normals": True, "outline_width": 1.0}
    bake.update(m.get("bake") or {})
    m["bake"] = bake
    m["attachments"] = validate_attachments(m.get("attachments"), where, base)
    skins: Dict[str, Any] = {}
    for sid, rel in (m.get("skins") or {}).items():
        skins[sid] = load_skin(os.path.join(base, rel))
        if skins[sid]["id"] != sid:
            raise ManifestError("%s: skin '%s' file declares id '%s'" % (where, sid, skins[sid]["id"]))
    if "default" not in skins:
        skins["default"] = {"version": 1, "id": "default", "type": "palette", "display_name": "Default", "material_overrides": {}}
    m["_skins"] = skins
    return m


SKIN_KEYS = {"albedo_color", "shadow_color", "terminator_color", "ink_color", "rim_color", "outline_width", "shadow_threshold",
             "shadow_feather", "rim_width", "rim_strength", "inner_ink_strength", "albedo_texture_mix",
             "emission_strength", "albedo_texture"}


def load_skin(path: str) -> Dict[str, Any]:
    s = load_yaml(path)
    where = os.path.basename(path)
    if not isinstance(s, dict) or s.get("version") != 1:
        raise ManifestError("%s: skin must be a mapping with version 1" % where)
    _refuse_unknown("skin", s, where)
    _require(s, "id", where)
    s.setdefault("type", "palette")
    s.setdefault("display_name", s["id"])
    overrides = s.get("material_overrides") or {}
    for key, fields in overrides.items():
        if key.startswith("profile:") and key[len("profile:"):] not in PROFILES:
            raise ManifestError("%s: unknown profile in override key '%s'" % (where, key))
        for f, v in (fields or {}).items():
            if f not in SKIN_KEYS:
                raise ManifestError("%s: unknown override field '%s' under '%s'" % (where, f, key))
            if f.endswith("_color") and (not isinstance(v, list) or len(v) not in (3, 4)):
                raise ManifestError("%s: '%s.%s' must be an RGB(A) list" % (where, key, f))
    s["material_overrides"] = overrides
    # optional per-character modular-equipment slot overrides (re-applied on apply_skin)
    att_over = s.get("attachments") or {}
    if not isinstance(att_over, dict):
        raise ManifestError("%s: attachments must be a mapping of slot -> overrides" % where)
    for slot, ov in att_over.items():
        if slot not in ATTACHMENT_SLOTS:
            raise ManifestError("%s: unknown attachment slot '%s' in skin attachments" % (where, slot))
        if not isinstance(ov, dict):
            raise ManifestError("%s: attachments.%s must be a mapping" % (where, slot))
        for k in ov:
            if k not in ATTACHMENT_OVERRIDE_KEYS:
                raise ManifestError("%s: unknown attachment override key '%s' (valid: %s)"
                                    % (where, k, ", ".join(ATTACHMENT_OVERRIDE_KEYS)))
        if "offset_pos" in ov:
            ov["offset_pos"] = _validate_vec3(ov["offset_pos"], "%s attachments.%s" % (where, slot), "offset_pos")
        if "offset_rot_deg" in ov:
            ov["offset_rot_deg"] = _validate_vec3(ov["offset_rot_deg"], "%s attachments.%s" % (where, slot), "offset_rot_deg")
        if "scale" in ov:
            ov["scale"] = float(ov["scale"])
        if "bone" in ov and ov["bone"] not in ATTACHMENT_BONES:
            raise ManifestError("%s: unknown attachment bone '%s' in skin attachments" % (where, ov["bone"]))
    s["attachments"] = att_over
    return s


# ----------------------------------------------------------------------------------- weapon

# Weapon archetypes are an open label: a known one supplies defaults (grip mode, finger preset,
# holding hand), any other well-formed label falls back to one-handed / sword grip / right hand, so a
# new kind of weapon needs only its own weapon.yaml. Version 2 adds skinned weapons, parts by role,
# sockets riding a weapon bone, any socket name, and a weapon's own finger curls; version 1 files
# (and the version-1 bow `string:` block) still load and are converted.
WEAPON_VERSIONS = (1, 2)
ARCHETYPE_DEFAULTS = {
    "1h_sword": {}, "dagger": {}, "axe": {},
    "2h_greatsword": {"default_grip_mode": "two_handed", "finger_preset": "greatsword_grip"},
    "polearm": {"default_grip_mode": "two_handed", "finger_preset": "polearm_grip"},
    "staff": {"finger_preset": "staff_grip"},
    "bow": {"finger_preset": "bow_grip", "primary_hand": "left"},
}
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
GRIP_MODES = {"one_handed", "two_handed"}
FINGER_PRESETS = {"open", "fist", "sword_grip", "greatsword_grip", "polearm_grip", "relaxed",
                  "staff_grip", "bow_grip", "bow_draw", "book_hold", "snap"}
FINGER_NAMES = ("Thumb", "Index", "Middle", "Ring", "Little")
PRIMARY_HANDS = {"right", "left"}
SOCKETS = {"primary_grip", "secondary_grip", "blade_base", "blade_tip", "holster_socket"}   # the well-known ones
# Part roles the compiler knows how to check. Any other role passes through untouched for a part
# behaviour a host registers at runtime (LuminaWeaponParts.register).
PART_CHECKS = {}


def _part_chain(part: Dict[str, Any], where: str) -> None:
    """A flexible run of weapon bones (a whip blade's segments, a flail's chain), driven by the
    spring solver: {joints: [bone, ...], stiffness, drag, gravity_power, gravity_dir, hit_radius}."""
    joints = part.get("joints")
    if not (isinstance(joints, list) and len(joints) >= 2 and all(isinstance(j, str) and j for j in joints)):
        raise ManifestError("%s: a chain part needs joints: [two or more bone names]" % where)
    for k in ("stiffness", "drag", "gravity_power", "hit_radius"):
        if k in part and (not _is_num(part[k]) or part[k] < 0):
            raise ManifestError("%s: %s must be a non-negative number" % (where, k))
    if "gravity_dir" in part:
        part["gravity_dir"] = _validate_vec3(part["gravity_dir"], where, "gravity_dir")


def _part_string(part: Dict[str, Any], where: str) -> None:
    """A string between two points pulled at a third by a hand (a bowstring):
    {top, bottom, nock: [x, y, z], draw_length, drawn_by: right|left}."""
    for k in ("top", "bottom", "nock"):
        if not (isinstance(part.get(k), list) and len(part[k]) == 3 and all(_is_num(v) for v in part[k])):
            raise ManifestError("%s: string.%s must be [x, y, z]" % (where, k))
    part.setdefault("draw_length", 0.55)
    if not _is_num(part["draw_length"]) or part["draw_length"] < 0:
        raise ManifestError("%s: draw_length must be a non-negative number" % where)
    part.setdefault("drawn_by", "right")
    if part["drawn_by"] not in PRIMARY_HANDS:
        raise ManifestError("%s: drawn_by must be right or left" % where)


PART_CHECKS.update({"chain": _part_chain, "string": _part_string})


def load_weapon_manifest(path: str) -> Dict[str, Any]:
    m = load_yaml(path)
    where = os.path.basename(path)
    if not isinstance(m, dict) or m.get("version") not in WEAPON_VERSIONS:
        raise ManifestError("%s: weapon must be a mapping with version 1 or 2" % where)
    _refuse_unknown("weapon", m, where)
    for key in ("id", "source", "archetype", "sockets"):
        _require(m, key, where)
    if not (isinstance(m["archetype"], str) and LABEL_RE.match(m["archetype"])):
        raise ManifestError("%s: archetype must be a lower-case label (letters, digits and _, like '2h_greatsword')" % where)
    for k, v in ARCHETYPE_DEFAULTS.get(m["archetype"], {}).items():
        m.setdefault(k, v)
    m.setdefault("finger_preset", "sword_grip")
    fingers = m.get("fingers")
    if fingers is not None:
        # the weapon's own grip: [proximal, intermediate, distal] curl degrees per finger
        if not (isinstance(fingers, dict) and set(fingers) <= set(FINGER_NAMES) and all(
                isinstance(v, list) and len(v) == 3 and all(_is_num(x) for x in v) for v in fingers.values())):
            raise ManifestError("%s: fingers must map Thumb/Index/Middle/Ring/Little to three curl angles" % where)
    elif m["finger_preset"] not in FINGER_PRESETS:
        raise ManifestError("%s: unknown finger_preset '%s' (or give the weapon its own `fingers`)" % (where, m["finger_preset"]))
    m.setdefault("default_grip_mode", "two_handed" if m["archetype"].startswith("2h") else "one_handed")
    if m["default_grip_mode"] not in GRIP_MODES:
        raise ManifestError("%s: unknown default_grip_mode" % where)
    for req in ("primary_grip", "blade_base", "blade_tip"):
        if req not in m["sockets"]:
            raise ManifestError("%s: socket '%s' is required" % (where, req))
    for name, sock in m["sockets"].items():
        if not (isinstance(name, str) and LABEL_RE.match(name)):
            raise ManifestError("%s: socket names are lower-case labels ('%s')" % (where, name))
        if m["version"] == 1 and name not in SOCKETS:
            raise ManifestError("%s: unknown socket '%s' (version 2 allows any socket name)" % (where, name))
        pos = sock.get("pos")
        if not (isinstance(pos, list) and len(pos) == 3):
            raise ManifestError("%s: socket '%s' needs pos [x,y,z]" % (where, name))
        sock.setdefault("rot_deg", [0.0, 0.0, 0.0])
        if "bone" in sock and not (isinstance(sock["bone"], str) and sock["bone"]):
            raise ManifestError("%s: socket '%s' bone must be a bone name" % (where, name))
    if m["default_grip_mode"] == "two_handed" and "secondary_grip" not in m["sockets"]:
        raise ManifestError("%s: two-handed weapons need a secondary_grip socket" % where)
    if not isinstance(m.setdefault("pair", False), bool):
        raise ManifestError("%s: pair must be true or false" % where)
    if m["pair"] and (m["default_grip_mode"] != "one_handed" or m.get("primary_hand", "right") != "right"):
        raise ManifestError("%s: a pair is one-handed weapons, the first in the right hand" % where)
    if m.setdefault("blade_follow", "hand") not in ("hand", "forearm") or not _is_num(m.setdefault("blade_tilt_deg", 12.0)):
        raise ManifestError("%s: blade_follow must be hand or forearm, blade_tilt_deg a number" % where)
    head = m.get("heavy_head")
    block = isinstance(head, list) and len(head) == 2 and isinstance(head[1], list) and len(head[1]) == 3
    if head is not None and not (isinstance(head, list) and len(head) == 2 and all(_is_num(x) and x > 0 for x in ([head[0], *head[1]] if block else head))):
        raise ManifestError("%s: heavy_head is [metres up the shaft, its radius], or for a block [metres, [half its width, half its height along the shaft, half its length]]: it lies on the floor instead of passing through it" % where)
    m.setdefault("primary_hand", "right")
    if m["primary_hand"] not in PRIMARY_HANDS:
        raise ManifestError("%s: primary_hand must be right or left" % where)
    parts = list(m.get("parts") or [])
    if not isinstance(m.get("parts", []), list):
        raise ManifestError("%s: parts must be a list" % where)
    if "string" in m:
        # version 1's bowstring block is a string part
        st = dict(m.pop("string")) if isinstance(m["string"], dict) else {}
        st.setdefault("name", "string")
        st["role"] = "string"
        parts.append(st)
    names = set()
    for k, part in enumerate(parts):
        pw = "%s: parts[%d]" % (where, k)
        if not isinstance(part, dict) or not isinstance(part.get("role"), str) or not LABEL_RE.match(part["role"]):
            raise ManifestError("%s needs a role (a lower-case label)" % pw)
        part.setdefault("name", "%s_%d" % (part["role"], k))
        if part["name"] in names:
            raise ManifestError("%s: part name '%s' is used twice" % (pw, part["name"]))
        names.add(part["name"])
        check = PART_CHECKS.get(part["role"])
        if check is not None:
            check(part, pw)
    m["parts"] = parts
    # the source model's own scale / orientation, baked in (KayKit props are modelled larger)
    tr = m.get("source_transform") or {}
    if not isinstance(tr, dict):
        raise ManifestError("%s: source_transform must be a mapping" % where)
    tr.setdefault("scale", 1.0)
    tr.setdefault("rot_deg", [0.0, 0.0, 0.0])
    if not _is_num(tr["scale"]) or tr["scale"] <= 0:
        raise ManifestError("%s: source_transform.scale must be a positive number" % where)
    tr["rot_deg"] = _validate_vec3(tr["rot_deg"], where, "source_transform.rot_deg")
    m["source_transform"] = tr
    base = os.path.dirname(os.path.abspath(path))
    m["_source_path"] = os.path.normpath(os.path.join(base, m["source"]))
    plain_name(m["id"], where)
    m["_output_path"] = _output_path(path, m.get("output"), "weapons", m["id"])
    return m


# ------------------------------------------------------------------------------ choreography

HUMANOID_POSE_BONES = {
    "hips", "spine", "chest", "upperChest", "neck", "head", "leftEye", "rightEye", "jaw",
    "leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand", "rightShoulder", "rightUpperArm",
    "rightLowerArm", "rightHand", "leftUpperLeg", "leftLowerLeg", "leftFoot", "leftToes",
    "rightUpperLeg", "rightLowerLeg", "rightFoot", "rightToes",
}
TRACKS = ("timing", "aim", "pose", "clips", "weapon", "face", "camera", "lighting", "vfx", "cutin", "events",
          "projectiles", "aoe_sigils", "moves")
ACTORS = {"caster", "target"}
EASES = {"linear", "ease_in", "ease_out", "ease_in_out", "step"}
EXPRESSIONS = {"neutral", "angry", "happy", "sad", "surprised", "relaxed", "blink", "aa", "ih", "ou", "ee", "oh"}
LOOK_AT = {"caster", "target", "camera", "forward"}
CAMERA_SPACES = {"neutral_25d", "midpoint", "world", "caster_relative", "viewpoint"}
RECOLOR_PARTS = ("core", "body", "edge", "deep")      # a skill in other colours: see lumina_recolor.gd


def _is_recolor(v):
    return isinstance(v, dict) and set(v) - {"glow"} == set(RECOLOR_PARTS) and _is_num(v.get("glow", 1)) and 0 <= v.get("glow", 1) <= 2 and all(
        isinstance(v[p], list) and len(v[p]) == 3 and all(_is_num(x) and x >= 0 for x in v[p]) for p in RECOLOR_PARTS)


VFX_TYPES = {"slash_ribbon", "slash_arc", "hit_spark", "hit_impact", "afterimage", "vfx_burst", "impact_frame", "speedlines", "letterbox", "eclipse", "doubles", "screen_cut", "flash",
             "decal", "flipbook", "effekseer"}
# any other lower-case label is a visual for a type the host registers at runtime (LuminaVfxTypes)
VFX_LABEL_RE = re.compile(r"^[a-z][a-z0-9_]*$")
# FX system: ground decal styles and the cel flipbook sheets shipped with the addon (fx/textures/)
DECAL_STYLES = {"crack", "scorch", "rune_ring", "line", "shadow"}
FLIPBOOK_ORIENT = {"billboard", "upright", "ground"}
GLYPH_STYLES = ("disc", "crescent", "slice_burst", "radiance")
SPARK_STYLES = {"star", "cross", "ring", "shockwave", *GLYPH_STYLES}
IMPACT_MODES = {"bw_ink", "inverted", "chromatic_flash"}
EVENT_TYPES = {"sfx_loop", "hit_frame", "sfx_cue", "vfx_event", "projectile_spawn"}
# Reaction states a `target_reaction` cue / projectile / sigil may fire, and the cel
# projectile kinds. Formation slots are valid actor references too, so a 4v4 choreography can
# drive any of the eight fighters by slot alongside the caster/target roles.
REACTIONS = {"hit_light", "hit_heavy", "knockdown", "guard", "evade", "ko"}
PROJECTILE_KINDS = {"bolt", "arrow", "crescent"}
SLOT_RE = re.compile(r"^(left|right)_[0-9]+$")
_SOCKET = r"socket:(?:other_)?(blade_tip|blade_base|primary_grip|secondary_grip)"
AT_RE = re.compile(rf"^((caster|target|(left|right)_[0-9]+)\.(chest|root|head|leftHand|rightHand|{_SOCKET}|attachment:({'|'.join(ATTACHMENT_SLOTS)}))|{_SOCKET})$")


def check_clip_overflows(data: Any, name: str = "choreography") -> List[str]:
    """Opt-in diagnostic for clip bounds: negative starts, inverted trims, and t+duration > duration_ticks."""
    if not isinstance(data, dict):
        return []
    dur = data.get("duration_ticks")
    if not isinstance(dur, int) or isinstance(dur, bool) or dur <= 0:
        return []
    tracks = data.get("tracks")
    if not isinstance(tracks, dict):
        return []
    clips = tracks.get("clips")
    if not isinstance(clips, list):
        return []
    issues: List[str] = []
    for i, c in enumerate(clips):
        if not isinstance(c, dict):
            continue
        where = f"{name}: clips[{i}]"
        t = c.get("t")
        if isinstance(t, int) and not isinstance(t, bool) and t < 0:
            issues.append(f"{where}: negative start tick t={t}")
        f_v = c.get("from", 0.0)
        t_v = c.get("to", 1.0)
        if _is_num(f_v) and _is_num(t_v) and float(f_v) >= float(t_v):
            issues.append(f"{where}: invalid trim range from={f_v} >= to={t_v}")
        cd = c.get("duration")
        if isinstance(t, int) and not isinstance(t, bool) and isinstance(cd, int) and not isinstance(cd, bool):
            end = t + cd
            if end > dur:
                issues.append(f"{where}: clip end {end} (t={t} + duration={cd}) exceeds duration_ticks ({dur}) by {end - dur}")
    return issues


def validate_choreography(
    data: Any,
    name: str = "choreography",
    path: Optional[str] = None,
    *,
    strict_clip_bounds: bool = False,
) -> List[str]:
    """All schema problems as human-readable strings (empty list = valid). FX invocations
    (`type: fx` vfx entries) are expanded first with the preset library the file sees (see fx.py),
    so their layers are validated as the concrete entries the runtime will play."""
    from .fields import unknown_fields
    typos = unknown_fields("choreography", data, name)
    if typos:
        return typos
    if isinstance(data, dict) and _has_fx(data):
        from .fx import FxError, expand_choreography, library_for
        try:
            lib = library_for(path, data)
        except FxError as exc:
            return ["%s: fx library: %s" % (name, exc)]
        data, fx_errs = expand_choreography(data, lib)
        if fx_errs:
            return ["%s: %s" % (name, m) for m in fx_errs]
    errs: List[str] = []

    def err(msg: str) -> None:
        errs.append("%s: %s" % (name, msg))

    if not isinstance(data, dict):
        return ["%s: top level must be a mapping" % name]
    if data.get("version") != 1:
        err("version must be 1")
    if not isinstance(data.get("id"), str) or not data.get("id"):
        err("id must be a non-empty string")
    dur = data.get("duration_ticks")
    if not isinstance(dur, int) or isinstance(dur, bool) or dur <= 0:
        err("duration_ticks must be a positive integer")
        dur = 10 ** 9
    _own_faces.clear()
    if "faces" in data:
        _check_faces(data["faces"], err)
        if isinstance(data["faces"], dict):
            _own_faces.update(data["faces"])
    if "recolor" in data and not _is_recolor(data["recolor"]):
        err("recolor needs core, body, edge and deep, each [r, g, b], 0 or more")
    if "settle" in data and (data["settle"] not in ("exact", "planted") or "settle_from" not in data):
        err("settle requires exact or planted and a settle_from tick")
    settle = data.get("settle_from")
    if "settle_from" in data and (type(settle) is not int or not 0 < settle < dur):
        err("settle_from must be a tick inside the action")
    for role in ("caster", "target"):
        if not isinstance(data.get(role), str) or not SLOT_RE.match(data.get(role, "")):
            err("%s must be a formation slot like left_0 / right_0" % role)
    # Optional top-level `approach` / `return` blocks (actor FSM dash / leap-back).
    _check_approach_block(data.get("approach"), "approach", err)
    _check_approach_block(data.get("return"), "return", err)
    # Optional top-level `formation` preset declaration (name or custom mapping).
    formation = data.get("formation")
    if formation is not None:
        if isinstance(formation, str):
            if not formation:
                err("formation must be a non-empty preset name when present")
        elif not isinstance(formation, dict):
            err("formation must be a preset name or a mapping")
        elif "backdrop" in formation:
            backdrop = formation["backdrop"]
            if not isinstance(backdrop, dict):
                err("formation backdrop must be a mapping")
            else:
                frac = backdrop.get("horizon_frame_frac")
                if not _is_num(frac) or not 0 < frac <= 0.5:
                    err("formation backdrop horizon_frame_frac must be a number in (0, 0.5]")
                extra = set(backdrop) - {"horizon_frame_frac"}
                if extra:
                    err("formation backdrop has unknown keys: %s" % ", ".join(sorted(extra)))
    fps = data.get("default_pose_fps", 60)
    if not _is_int(fps) or not 1 <= fps <= 60:
        err("default_pose_fps must be an integer in 1..60")
    tracks = data.get("tracks")
    if not isinstance(tracks, dict):
        err("tracks must be a mapping")
        return errs
    for key in tracks:
        if key not in TRACKS:
            err("unknown track '%s'" % key)
    for track in TRACKS:
        entries = tracks.get(track, [])
        if entries is None:
            entries = []
        if not isinstance(entries, list):
            err("track '%s' must be a list" % track)
            continue
        stages = set()
        for i, e in enumerate(entries):
            where = "%s[%d]" % (track, i)
            if not isinstance(e, dict):
                err("%s must be a mapping" % where)
                continue
            t = e.get("t")
            if track == "moves":
                if "after" in e:
                    ref = e["after"]
                    if "t" in e or "align" in e or not isinstance(ref, str) or (ref != "previous" and ref not in stages) or i == 0:
                        err("%s: after requires an earlier stage and replaces t and align" % where)
                if "stage_id" in e:
                    sid = e["stage_id"]
                    if not isinstance(sid,str) or not sid or sid == "previous" or sid in stages:
                        err("%s: invalid or duplicate stage_id" % where)
                    else:
                        stages.add(sid)
            if track == "moves" and "after" in e:
                pass
            elif not _is_int(t):
                err("%s: t must be an integer tick" % where)
            elif not 0 <= t <= dur:
                err("%s: t=%d outside 0..duration_ticks (%d)" % (where, t, dur))
            _CHECKS[track](e, where, err)
    if strict_clip_bounds:
        errs.extend(check_clip_overflows(data, name))
    return errs


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _vec(v: Any, n: int) -> bool:
    return isinstance(v, list) and len(v) == n and all(_is_num(x) for x in v)


def _color(v: Any) -> bool:
    return isinstance(v, list) and len(v) in (3, 4) and all(_is_num(x) for x in v)


def _check_actor(e, where, err):
    # roles, or any formation slot: a 4v4 choreography drives all eight fighters
    a = e.get("actor")
    if not (isinstance(a, str) and (a in ACTORS or SLOT_RE.match(a))):
        err("%s: actor must be caster, target or a formation slot (left_N / right_N)" % where)


def _check_timing(e, where, err):
    if not _is_int(e.get("pose_fps")) or not 1 <= e["pose_fps"] <= 60:
        err("%s: pose_fps must be an integer in 1..60" % where)
    for k in ("hold_ticks", "hitstop_ticks"):
        if k in e and (not _is_int(e[k]) or e[k] < 0):
            err("%s: %s must be a non-negative integer" % (where, k))


def _check_aim(e, where, err):
    _check_actor(e, where, err)
    if "share" in e and (not _is_num(e["share"]) or not 0 <= e["share"] <= 1):
        err("%s: share (how far the body faces the enemy) must be in 0..1" % where)
    if "way" in e and (not _is_num(e["way"]) or not 0 <= e["way"] <= 1):
        err("%s: way (how much of the way to the enemy lies behind him) must be in 0..1" % where)
    for k in ("clear", "above"):
        if k in e and (not _is_num(e[k]) or not 0 <= e[k] <= 1):
            err("%s: %s (how much room is made for an enemy larger than a person) must be in 0..1" % (where, k))
    if "heading" in e and (not _is_num(e["heading"]) or not -180 <= e["heading"] <= 180):
        err("%s: heading (where the movement was drawn to go) must be in -180..180 degrees" % where)


def _check_pose(e, where, err):
    _check_actor(e, where, err)
    if "ease" in e and e["ease"] not in EASES | {"flow"}:
        err("%s: unknown ease '%s'" % (where, e["ease"]))
    if "smear" in e and (not _is_num(e["smear"]) or not 0 <= e["smear"] <= 1):
        err("%s: smear must be in 0..1" % where)
    if "root" in e and not _vec(e["root"], 3):
        err("%s: root must be [forward, up, depth]" % where)
    if "open" in e and (not _is_num(e["open"]) or not 0 <= e["open"] <= 1):
        err("%s: open (3/4 camera-open stance amount) must be in 0..1" % where)
    if "turn" in e and not _is_num(e["turn"]):
        err("%s: turn must be degrees away from the opponent" % where)
    if "tilt" in e and (not _is_num(e["tilt"]) or not -180 <= e["tilt"] <= 180):
        err("%s: tilt must be in -180..180 degrees" % where)
    if "burn" in e and (not _is_num(e["burn"]) or not 0 <= e["burn"] <= 1):
        err("%s: burn (0 whole, 1 burnt away) must be in 0..1" % where)
    for bone, rot in (e.get("bones") or {}).items():
        if bone not in HUMANOID_POSE_BONES and not (isinstance(bone, str) and bone.startswith("spring:") and bone[7:].strip()):
            err("%s: unknown humanoid bone '%s'" % (where, bone))
        if not _vec(rot, 3):
            err("%s: bone '%s' needs [x,y,z] degrees" % (where, bone))


def _check_move(e, where, err):
    """A generated move: the fighter's clip for `move` in its style, its contact as a hit."""
    _check_actor(e, where, err)
    if not isinstance(e.get("move"), str) or not e.get("move"):
        err("%s: moves entry needs a move id" % where)
    if "style" in e and (not isinstance(e["style"], str) or not e["style"]):
        err("%s: style must be a style id" % where)
    if e.get("align", "start") not in ("start", "contact"):
        err("%s: align must be start or contact" % where)
    if "blend_ticks" in e and (not _is_int(e["blend_ticks"]) or e["blend_ticks"] < 0):
        err("%s: blend_ticks must be a non-negative integer" % where)
    lift = e.get("jump_height", 0)
    if not _is_num(lift) or not math.isfinite(lift) or lift < 0:
        err("%s: jump_height must be nonnegative metres" % where)
    tuck = e.get("jump_pose", 0)
    if not _is_num(tuck) or not 0 <= tuck <= 1:
        err("%s: jump_pose must be in [0,1]" % where)
    if e.get("cancel_with_parent") and "after" not in e:
        err("%s: cancel_with_parent requires after" % where)
    for flag in ("intercept_height", "interruptible", "cancel_with_parent"):
        if flag in e and not isinstance(e[flag], bool):
            err("%s: %s must be boolean" % (where, flag))
    if e.get("intercept_height") and "pursue" not in e:
        err("%s: intercept_height requires pursue" % where)
    if "pursue" in e and not _is_actor_ref(e["pursue"]):
        err("%s: pursue must name an actor" % where)
    if "pursuit_gap_m" in e:
        gap = e["pursuit_gap_m"]
        if "pursue" not in e or not _is_num(gap) or not math.isfinite(gap) or gap <= 0:
            err("%s: pursuit_gap_m requires pursue and a positive finite distance" % where)
    if "aim_blade" in e and not _is_camera_slot(e["aim_blade"]):
        err("%s: invalid aim_blade actor" % where)
    if "gap_ticks" in e and not _is_int(e["gap_ticks"]):
        err("%s: gap_ticks must be an integer" % where)
    if "speed_curve" in e:
        err("%s: speed_curve is supported on clips only" % where)
    start, end = e.get("from",0), e.get("to",1)
    if not (_is_num(start) and _is_num(end) and 0 <= start < end <= 1):
        err("%s: expected 0 <= from < to <= 1" % where)
    if not isinstance(e.get("root_motion",True),bool) or not _is_num(e.get("root_scale",1)) or e.get("root_scale",1)<0:
        err("%s: invalid root_motion or root_scale" % where)
    for key in ("hits","camera_cues","timing_cues","weapon_cues","face_cues"):
        cues = e.get(key, [])
        if not isinstance(cues,list) or not all(isinstance(c,dict) for c in cues):
            err("%s: %s requires a list of mappings" % (where,key))
            continue
        for j,cue in enumerate(cues):
            place = f"{where}.{key}[{j}]"
            if not isinstance(cue.get("at","contact"),str) and not _is_int(cue.get("at")):
                err("%s: expected marker or tick offset" % place)
            if key == "camera_cues":
                if not _is_int(cue.get("offset_ticks",0)):
                    err("%s: invalid offset_ticks" % place)
                _check_camera(cue,place,err)
    hits = e.get("hits", [])
    for h in [e.get("hit")] + (hits if isinstance(hits, list) else []):
        if isinstance(h, dict):
            _check_hit_targets(h, where, err)
    if "hit" in e and not isinstance(e["hit"], dict):
        err("%s: hit must be a mapping (hit_frame fields)" % where)
    if "fx" in e and not (isinstance(e["fx"], list) and all(isinstance(f, dict) and ("fx" in f or "type" in f) for f in e["fx"])):
        err("%s: fx must be a list of {at, fx: <preset>} or {at, type: <vfx type>, ...}" % where)


def _check_clip(e, where, err):
    _check_actor(e, where, err)
    if not isinstance(e.get("clip"), str) or not e.get("clip"):
        err("%s: clips entry needs a clip id" % where)
    if "duration" in e and (not _is_int(e["duration"]) or e["duration"] <= 0):
        err("%s: duration must be a positive integer (ticks)" % where)
    for field in ("left_steps", "right_steps"):
        if field not in e:
            continue
        rows = e[field]
        if not (isinstance(rows, list) and rows and
                all(_vec(q, 4) and _is_int(q[0]) and q[0] >= 0 and q[3] >= 0 and
                    all(math.isfinite(v) for v in q) for q in rows) and
                rows[0][0] == 0 and all(a[0] < b[0] for a, b in zip(rows, rows[1:])) and
                (not _is_int(e.get("duration")) or rows[-1][0] <= e["duration"])):
            err(f"{where}: {field} needs [tick, forward, depth, lift] rows in increasing order from zero within the clip")
    for k in ("from", "to"):
        if k in e and (not _is_num(e[k]) or not 0 <= e[k] <= 1):
            err("%s: %s must be in 0..1 (normalised clip time)" % (where, k))
    if "speed_curve" in e:
        c = e["speed_curve"]
        ok = isinstance(c, list) and len(c) >= 2 and all(_vec(p, 2) and 0 <= p[0] <= 1 and 0 <= p[1] <= 1 for p in c)
        if ok and any(c[i][0] < c[i - 1][0] or c[i][1] < c[i - 1][1] for i in range(1, len(c))):
            ok = False
        if not ok:
            err("%s: speed_curve must be [[u, c], ...] in 0..1, non-decreasing in both" % where)
    if "root_scale" in e and (not _is_num(e["root_scale"]) or e["root_scale"] < 0):
        err("%s: root_scale must be a non-negative number" % where)
    if "root_motion" in e and not isinstance(e["root_motion"], bool):
        err("%s: root_motion must be true/false" % where)
    if "root_from" in e and e["root_from"] != "clip":
        err("%s: root_from can only be 'clip'" % where)


def _check_weapon(e, where, err):
    _check_actor(e, where, err)
    if "grip_mode" in e and e["grip_mode"] not in GRIP_MODES:
        err("%s: unknown grip_mode '%s'" % (where, e["grip_mode"]))
    if "finger_preset" in e and e["finger_preset"] not in FINGER_PRESETS:
        err("%s: unknown finger_preset '%s'" % (where, e["finger_preset"]))
    if "secondary_ik_weight" in e and (not _is_num(e["secondary_ik_weight"]) or not 0 <= e["secondary_ik_weight"] <= 1):
        err("%s: secondary_ik_weight must be in 0..1" % where)
    if "blade_trail" in e and not isinstance(e["blade_trail"], bool):
        err("%s: blade_trail must be true/false" % where)
    if "blade_follow" in e and e["blade_follow"] not in ("hand", "forearm"):
        err("%s: blade_follow must be hand or forearm" % where)
    if "other_hand" in e and not isinstance(e["other_hand"], bool):
        err("%s: other_hand (a pair's second weapon is out) must be true/false" % where)
    if "other_fingers" in e and e["other_fingers"] not in FINGER_PRESETS:
        err("%s: unknown other_fingers '%s'" % (where, e["other_fingers"]))
    if "blade_tilt_deg" in e and not _is_num(e["blade_tilt_deg"]):
        err("%s: blade_tilt_deg must be a number" % where)
    # `weapon:` switches the held bundle for the segment (a compiled weapon id, or "none")
    if "weapon" in e and not (isinstance(e["weapon"], str) and re.fullmatch(r"[a-z0-9_]+", e["weapon"])):
        err("%s: weapon must be a compiled weapon id or none" % where)
    if e.get("blade_point") is not None and not (isinstance(e["blade_point"], list) and len(e["blade_point"]) in (0, 2) and all(_vec(d, 3) and any(d) for d in e["blade_point"])):
        err("%s: blade_point is [right hand, left hand], each a direction [to the character's left, up, ahead]; [] ends it" % where)
    for k, whose in (("hands_at", "[right wrist, left wrist], each [to the character's left, up, ahead] of the shoulder line in shoulder widths"),
                     ("feet_at", "[right foot, left foot], each [to the character's left, up, ahead] of the hips in leg lengths")):
        if e.get(k) is not None and not (isinstance(e[k], list) and len(e[k]) in (0, 2) and all(_vec(d, 3) for d in e[k])):
            err("%s: %s is %s; [] ends it" % (where, k, whose))
    for k in ("heat", "heat_reach"):
        if k in e and not all(_is_num(x) and 0 <= x <= 1 for x in (e[k] if isinstance(e[k], list) and len(e[k]) == 2 else [e[k]])):
            err("%s: %s (of the blades) must be in 0..1, one number or [right hand, left hand]" % (where, k))
    if "draw" in e and (not _is_num(e["draw"]) or not 0 <= e["draw"] <= 1):
        err("%s: draw must be in 0..1" % where)
    if "aim" in e and (not _is_num(e["aim"]) or not 0 <= e["aim"] <= 1):
        err("%s: aim must be in 0..1" % where)


_own_faces: set = set()                                    # the expressions the choreography being checked defines itself


def _check_faces(faces, err):
    """`faces: {name: {part: weight}}`: expressions of one's own, mixed from the parts of a face or from other expressions."""
    if not isinstance(faces, dict):
        err("faces is a mapping of names to {part: weight}")
        return
    for name, mix in faces.items():
        if name in EXPRESSIONS:
            err("faces: '%s' is a built-in expression" % name)
        if not isinstance(mix, dict) or not mix or not all(isinstance(k, str) and _is_num(v) and 0 <= v <= 1.6 for k, v in mix.items()):
            err("faces: %s must be {part: weight 0..1.6}, such as {mouth.joy.left: 0.8, brow.angry: 0.6}" % name)


def _check_face(e, where, err):
    _check_actor(e, where, err)
    if "eye_glow" in e and (not _is_num(e["eye_glow"]) or not 0 <= e["eye_glow"] <= 12):
        err("%s: eye_glow must be in 0..12" % where)
    if "shade" in e and (not _is_num(e["shade"]) or not 0 <= e["shade"] <= 1):
        err("%s: shade must be in 0..1" % where)
    if "turn_head" in e and (not _is_num(e["turn_head"]) or not 0 <= e["turn_head"] <= 1):
        err("%s: turn_head must be in 0..1" % where)
    if "watch" in e and (not _is_num(e["watch"]) or not 0 <= e["watch"] <= 1):
        err("%s: watch must be in 0..1" % where)
    if "expression" not in e and ("eye_glow" in e or "shade" in e or "turn_head" in e or "watch" in e):
        return
    if e.get("expression") not in EXPRESSIONS and e.get("expression") not in _own_faces:
        err("%s: unknown expression '%s' (the skill's own go under `faces`)" % (where, e.get("expression")))
    if "weight" in e and (not _is_num(e["weight"]) or not 0 <= e["weight"] <= 1):
        err("%s: weight must be in 0..1" % where)
    if "look_at" in e and e["look_at"] not in LOOK_AT:
        err("%s: unknown look_at '%s'" % (where, e["look_at"]))
    if "blink" in e and e["blink"] not in ("auto", "off"):
        err("%s: blink must be auto or off" % where)


def _is_finite_vec3(v) -> bool:
    if not _vec(v, 3):
        return False
    return all(math.isfinite(float(x)) for x in v)


def _is_camera_slot(v) -> bool:
    return isinstance(v, str) and (v in ACTORS or bool(SLOT_RE.match(v)))


def _check_camera(e, where, err):
    if not isinstance(e.get("clear_foreground", False), bool):
        err("%s: clear_foreground must be boolean" % where)
    if not isinstance(e.get("isolate_duel", False), bool):
        err("%s: isolate_duel must be boolean" % where)
    if "frame_actor" in e and not _is_camera_slot(e["frame_actor"]):
        err("%s: frame_actor must be caster, target or a slot" % where)
    if not isinstance(e.get("frame_blade", False), bool):
        err("%s: frame_blade must be boolean" % where)
    if "space" in e and e["space"] not in CAMERA_SPACES:
        err("%s: unknown camera space '%s'" % (where, e["space"]))
    if "orbit" in e:
        o = e["orbit"]
        if not isinstance(o, dict) or not all(_is_num(o.get(k, 0)) for k in ("yaw_deg", "pitch_deg", "distance", "height")):
            err("%s: orbit needs numeric yaw_deg/pitch_deg/distance/height" % where)
    for k in ("pos", "look_at"):
        if k in e and not _is_finite_vec3(e[k]):
            err("%s: %s must be finite [x,y,z]" % (where, k))
    for k in ("eye", "aim"):
        if k in e and not _is_finite_vec3(e[k]):
            err("%s: %s must be finite [x,y,z]" % (where, k))
    for k in ("eye_slot", "aim_slot"):
        if k in e and e[k] is not None and not _is_camera_slot(e[k]):
            err("%s: %s must be caster, target, or left_N/right_N" % (where, k))
    if e.get("space") == "viewpoint":
        if "eye" not in e:
            err("%s: viewpoint space requires 'eye' [x,y,z]" % where)
        if "aim" not in e:
            err("%s: viewpoint space requires 'aim' [x,y,z]" % where)
    if "eye" in e and "aim" in e and _is_finite_vec3(e["eye"]) and _is_finite_vec3(e["aim"]):
        if e.get("eye_slot") == e.get("aim_slot"):
            dx = float(e["eye"][0]) - float(e["aim"][0])
            dy = float(e["eye"][1]) - float(e["aim"][1])
            dz = float(e["eye"][2]) - float(e["aim"][2])
            if dx * dx + dy * dy + dz * dz < 1e-8:
                err("%s: degenerate viewpoint (eye and aim coincide)" % where)
    if "cut" in e and not isinstance(e["cut"], bool):
        err("%s: cut must be a boolean" % where)
    if "ease" in e and e["ease"] not in EASES:
        err("%s: unknown ease '%s'" % (where, e["ease"]))
    if "shake" in e:
        s = e["shake"]
        if not isinstance(s, dict) or not all(_is_num(s.get(k)) for k in ("amp", "decay_ticks", "freq")):
            err("%s: shake needs amp, decay_ticks, freq" % where)
    for k in ("fov", "distance", "height", "roll_deg", "z_flatten", "blend_ticks", "pitch_deg"):
        if k in e and not _is_num(e[k]):
            err("%s: %s must be a number" % (where, k))
    if "fov" in e and _is_num(e["fov"]) and not 1 <= e["fov"] <= 179:
        err("%s: fov out of range" % where)


def _check_lighting(e, where, err):
    if "fighters_dim" in e and (not _is_num(e["fighters_dim"]) or not 0 <= e["fighters_dim"] <= 1):
        err("%s: fighters_dim must be in 0..1" % where)
    if "backdrop_dim" in e and (not _is_num(e["backdrop_dim"]) or not 0 <= e["backdrop_dim"] <= 1):
        err("%s: backdrop_dim must be in 0..1" % where)
    if "backdrop_tint" in e and not _color(e["backdrop_tint"]):
        err("%s: backdrop_tint must be an RGB(A) list" % where)
    if "ease" in e and e["ease"] not in EASES:
        err("%s: unknown ease '%s'" % (where, e["ease"]))


def _has_fx(data: Dict[str, Any]) -> bool:
    vfx = (data.get("tracks") or {}).get("vfx") if isinstance(data.get("tracks"), dict) else None
    return isinstance(vfx, list) and any(isinstance(e, dict) and e.get("type") == "fx" for e in vfx)


def _check_vfx(e, where, err):
    typ = e.get("type")
    if typ not in VFX_TYPES:
        if not (isinstance(typ, str) and VFX_LABEL_RE.match(typ)):
            err("%s: unknown vfx type '%s'" % (where, typ))
        return                                             # a host-registered type: its own runtime checks
    if typ == "effekseer":
        if not isinstance(e.get("effect"), str) or not e["effect"]:
            err("%s: an effekseer layer needs an effect (a .efkefc path)" % where)
        if not isinstance(e.get("at", "target.chest"), str) or not AT_RE.match(e.get("at", "target.chest")):
            err("%s: bad 'at' anchor '%s'" % (where, e.get("at")))
        if "duration" in e and (not _is_int(e["duration"]) or e["duration"] < 1):
            err("%s: duration must be a positive tick count" % where)
        if "fallback" in e and not isinstance(e["fallback"], dict):
            err("%s: fallback must be a vfx entry (used where the effect runtime is not installed)" % where)
    if "recolor" in e and e["recolor"] is not False and not _is_recolor(e["recolor"]):
        err("%s: recolor needs core, body, edge and deep, each [r, g, b], or false" % where)
    if typ in ("slash_ribbon", "slash_arc", "afterimage"):
        _check_actor(e, where, err)
    if typ in ("hit_spark", "vfx_burst") and not isinstance(e.get("follow", False), bool):
        err("%s: follow must be boolean" % where)
    if typ in ("hit_spark", "hit_impact", "vfx_burst"):
        if not isinstance(e.get("at"), str) or not AT_RE.match(e["at"]):
            err("%s: bad 'at' anchor '%s'" % (where, e.get("at")))
    if typ == "hit_impact" and "strength" in e and not _is_num(e["strength"]):
        err("%s: hit_impact strength must be a number" % where)
    for k in ("scale_from", "scale_to"):
        if k in e and (typ != "hit_spark" or e.get("style") not in GLYPH_STYLES or not _is_num(e[k]) or not 0 <= e[k] <= 10):
            err(f"{where}: {k} is the size a light (disc, crescent, slice_burst, radiance) begins or ends with, 0 to 10")
    if "gesture_radius" in e:
        radius = e["gesture_radius"]
        if (typ != "hit_spark" or "spiral_turns" not in e or not _is_num(radius)
                or not 0 < radius <= 0.6 or e.get("at") not in ("caster.rightHand", "caster.leftHand")):
            err(f"{where}: gesture_radius needs a hand-launched spiral and radius in (0, 0.6] metres")
    if typ == "hit_spark" and "spiral_turns" in e and e.get("style") not in GLYPH_STYLES:
        err(f"{where}: spiral_turns requires a travelling glyph")
    if typ == "hit_spark" and e.get("style") in GLYPH_STYLES:
        if "spiral_turns" in e:
            turns = e["spiral_turns"]
            if not _is_num(turns) or not 0 < abs(turns) <= 3 or "to" not in e or "arc" in e:
                err(f"{where}: spiral_turns needs a destination, no arc and 0 < |turns| <= 3")
        for key in ("offset", "to_offset", "arc"):
            if key in e and not _vec(e[key], 3):
                err(f"{where}: {key} requires three numbers")
        if "to" in e and (not isinstance(e["to"], str) or not AT_RE.match(e["to"]) or e.get("follow")):
            err(f"{where}: use a valid to anchor without follow")
        if "angle_deg" in e and not _is_num(e["angle_deg"]):
            err(f"{where}: angle_deg must be numeric")
        if "duration" in e and (not _is_int(e["duration"]) or e["duration"] < 2):
            err(f"{where}: duration must be at least two ticks")
    if typ == "hit_spark" and e.get("style") not in SPARK_STYLES:
        err("%s: unknown spark style '%s'" % (where, e.get("style")))
    if typ == "vfx_burst" and not e.get("name"):
        err("%s: vfx_burst needs a name" % where)
    if typ in ("decal", "flipbook"):
        if not isinstance(e.get("at", "target.root"), str) or not AT_RE.match(e.get("at", "target.root")):
            err("%s: bad 'at' anchor '%s'" % (where, e.get("at")))
        if not isinstance(e.get("duration", 1), int) or e.get("duration", 1) < 1:
            err("%s: duration must be a positive tick count" % where)
    if typ == "decal" and e.get("style", "crack") not in DECAL_STYLES:
        err("%s: unknown decal style '%s'" % (where, e.get("style")))
    if typ == "flipbook":
        if not isinstance(e.get("sheet"), str) or not e["sheet"]:
            err("%s: flipbook needs a sheet name" % where)
        if e.get("orient", "billboard") not in FLIPBOOK_ORIENT:
            err("%s: unknown flipbook orient '%s'" % (where, e.get("orient")))
    if typ == "impact_frame" and e.get("mode") not in IMPACT_MODES:
        err("%s: unknown impact_frame mode '%s'" % (where, e.get("mode")))
    if typ == "speedlines" and e.get("style") not in ("radial", "linear"):
        err("%s: speedlines style must be radial or linear" % where)
    for k in ("color", "edge_color"):
        if k in e and not _color(e[k]):
            err("%s: %s must be an RGB(A) list" % (where, k))
    if typ == "effekseer" and "duration" not in e:            # it knows its own length
        return
    if not _is_int(e.get("duration")) or e.get("duration", 0) <= 0:
        err("%s: duration must be a positive integer" % where)


def _check_cutin(e, where, err):
    _check_actor(e, where, err)
    if not _is_int(e.get("duration")) or e.get("duration", 0) <= 0:
        err("%s: duration must be a positive integer" % where)
    if e.get("style", "slash_banner") != "slash_banner":
        err("%s: unknown cut-in style '%s'" % (where, e.get("style")))
    for k in ("banner_color", "border_color"):
        if k in e and not _color(e[k]):
            err("%s: %s must be an RGB(A) list" % (where, k))
    fc = e.get("face_camera")
    if fc is not None and not isinstance(fc, dict):
        err("%s: face_camera must be a mapping" % where)


def _check_hit_targets(e, where, err):
    for key in ("source", "target"):
        if key in e and not _is_actor_ref(e[key]):
            err(f"{where}: invalid hit_frame {key}")
    if "target_reaction" in e and (not isinstance(e["target_reaction"], str) or e["target_reaction"] not in REACTIONS):
        err("%s: unknown target_reaction '%s'" % (where, e["target_reaction"]))
    if "knockback" in e and (not _is_num(e["knockback"]) or not 0 <= e["knockback"] <= 3):
        err("%s: knockback (0 = flinches on the spot) must be in 0..3" % where)
    if "target_slots" in e:
        ts = e["target_slots"]
        if not isinstance(ts, list) or not ts or not all(isinstance(s, str) and SLOT_RE.match(s) for s in ts):
            err("%s: target_slots must be a non-empty list of formation slots" % where)
        elif len(set(ts)) != len(ts):
            err(f"{where}: duplicate hit target")


def _check_event(e, where, err):
    typ = e.get("type")
    if typ not in EVENT_TYPES:
        err("%s: unknown event type '%s'" % (where, typ))
        return
    if typ == "hit_frame":
        for k in ("id", "source", "hit_index"):
            if k not in e:
                err("%s: hit_frame needs '%s'" % (where, k))
        if "target" not in e and "target_slots" not in e:
            err("%s: hit_frame needs 'target' or target_slots" % where)
        _check_hit_targets(e, where, err)
        if "share" in e and not (isinstance(e["share"], (int, float)) and 0 < e["share"] <= 1):
            err("%s: share is this hit's part of its attack's damage, above 0 and up to 1" % where)
        if "fatal" in e and not isinstance(e["fatal"], bool):
            err("%s: fatal is true on the hit the target may die of" % where)
        if "attack" in e and not (type(e["attack"]) is int and e["attack"] >= 1):
            err("%s: attack counts from 1" % where)
    if typ == "sfx_loop":
        if not isinstance(e.get("cue"), str) or not e["cue"].strip():
            err("%s: sfx_loop needs a cue" % where)
        if type(e.get("duration_ticks")) is not int or e["duration_ticks"] <= 0:
            err("%s: sfx_loop needs positive duration_ticks" % where)
        if not _is_actor_ref(e.get("actor", "caster")):
            err("%s: invalid sfx_loop actor" % where)
    if typ == "sfx_cue" and not e.get("cue"):
        err("%s: sfx_cue needs a cue" % where)
    if typ == "vfx_event" and not e.get("name"):
        err("%s: vfx_event needs a name" % where)


def _is_actor_ref(v: Any) -> bool:
    return isinstance(v, str) and (v in ACTORS or bool(SLOT_RE.match(v)))


def _check_projectile(e, where, err):
    # One cel-shaded ink-outlined projectile per target slot from the firing actor's
    # hand / weapon socket; travel_ticks is the exact arrival-tick offset, and the impact fires
    # the authored hit_reaction on the target(s).
    if e.get("kind", "bolt") not in PROJECTILE_KINDS:
        err("%s: unknown projectile kind '%s'" % (where, e.get("kind")))
    if "travel_ticks" in e and (not _is_int(e["travel_ticks"]) or not 1 <= e["travel_ticks"] <= 240):
        err("%s: travel_ticks must be an integer in 1..240" % where)
    if "target" in e and not _is_actor_ref(e["target"]):
        err("%s: target must be caster, target or a formation slot" % where)
    if "knockback" in e and (not _is_num(e["knockback"]) or not 0 <= e["knockback"] <= 3):
        err("%s: knockback (0 = flinches on the spot) must be in 0..3" % where)
    if "target_slots" in e:
        ts = e["target_slots"]
        if not isinstance(ts, list) or not ts or not all(isinstance(s, str) and SLOT_RE.match(s) for s in ts):
            err("%s: target_slots must be a non-empty list of formation slots" % where)
    if "target" not in e and "target_slots" not in e:
        err("%s: needs a target or target_slots" % where)
    if "hit_reaction" in e and e["hit_reaction"] not in REACTIONS:
        err("%s: unknown hit_reaction '%s'" % (where, e["hit_reaction"]))
    if "scale" in e and (not _is_num(e["scale"]) or e["scale"] <= 0):
        err("%s: scale must be a positive number" % where)
    if "hitstop_ticks" in e and (not _is_int(e["hitstop_ticks"]) or e["hitstop_ticks"] < 0):
        err("%s: hitstop_ticks must be a non-negative integer" % where)
    if "strength" in e and not _is_num(e["strength"]):
        err("%s: strength must be a number" % where)
    if "color" in e and not _color(e["color"]):
        err("%s: color must be an RGB(A) list" % where)


def _check_aoe_sigil(e, where, err):
    # A ground magic circle + vertical cel energy pillars under every target slot; on
    # the shared hit_tick all of them react synchronously (multi-target hit / KO).
    ts = e.get("target_slots")
    if not isinstance(ts, list) or not ts or not all(isinstance(s, str) and SLOT_RE.match(s) for s in ts):
        err("%s: aoe_sigils entry needs target_slots (a non-empty list of formation slots)" % where)
    if "hit_tick" in e and (not _is_int(e["hit_tick"]) or e["hit_tick"] < 0):
        err("%s: hit_tick must be a non-negative integer" % where)
    if "reaction" in e and e["reaction"] not in REACTIONS:
        err("%s: unknown reaction '%s'" % (where, e["reaction"]))
    if "ko_slots" in e:
        ko = e["ko_slots"]
        if not isinstance(ko, list) or not all(isinstance(s, str) and SLOT_RE.match(s) for s in ko):
            err("%s: ko_slots must be a list of formation slots" % where)
        elif isinstance(ts, list) and not set(ko).issubset(set(ts)):
            err("%s: ko_slots must be a subset of target_slots" % where)
    if "sustain_ticks" in e and (not _is_int(e["sustain_ticks"]) or e["sustain_ticks"] < 1):
        err(f"{where}: sustain_ticks must be a positive integer")
    if "knockback" in e and (not _is_num(e["knockback"]) or not 0 <= e["knockback"] <= 3):
        err(f"{where}: knockback scales how far the targets are pushed, 0 to 3 (0: they flinch where they stand)")
    for k in ("sunbeam", "lock_on_hit", "default_impact"):
        if k in e and not isinstance(e[k], bool):
            err(f"{where}: {k} must be boolean")
    for k in ("radius", "pillar_height", "duration"):
        if k in e and (not _is_num(e[k]) or e[k] <= 0):
            err("%s: %s must be a positive number" % (where, k))
    if "hitstop_ticks" in e and (not _is_int(e["hitstop_ticks"]) or e["hitstop_ticks"] < 0):
        err("%s: hitstop_ticks must be a non-negative integer" % where)
    if "color" in e and not _color(e["color"]):
        err("%s: color must be an RGB(A) list" % where)


def _check_approach_block(block: Any, label: str, err) -> None:
    """The optional top-level `approach` / `return` blocks: {actor, ticks, arc, gap, toward,
    afterimage, dust, spark}. `actor` defaults to the caster; everything is optional."""
    if block is None:
        return
    if not isinstance(block, dict):
        err("%s must be a mapping" % label)
        return
    if "actor" in block and not _is_actor_ref(block["actor"]):
        err("%s: actor must be caster, target or a formation slot" % label)
    if "toward" in block and not _is_actor_ref(block["toward"]):
        err("%s: toward must be caster, target or a formation slot" % label)
    if "ticks" in block and (not _is_int(block["ticks"]) or not 1 <= block["ticks"] <= 120):
        err("%s: ticks must be an integer in 1..120" % label)
    if "arc" in block and (not _is_num(block["arc"]) or not 0 <= block["arc"] <= 1):
        err("%s: arc must be in 0..1" % label)
    if "gap" in block and block["gap"] != "move" and (not _is_num(block["gap"]) or block["gap"] <= 0):
        err("%s: gap must be a positive number or \"move\" (the first move's reach)" % label)
    for k in ("afterimage", "dust", "spark"):
        if k in block and not isinstance(block[k], bool):
            err("%s: %s must be true/false" % (label, k))
    for k in block:
        if k == "actors" and label == "return":
            ids = block[k]
            if ("actor" in block or not isinstance(ids, list) or not ids
                    or not all(isinstance(v, str) and SLOT_RE.fullmatch(v) for v in ids)
                    or len(set(ids)) != len(ids)):
                err("return: actors needs distinct formation slots and replaces actor")
            continue
        if k == "clearance_slot":
            if label != "approach" or block.get("gap") != "move" or block[k] not in ATTACHMENT_SLOTS:
                err("%s: clearance_slot requires an attachment slot and approach gap: move" % label)
            continue
        if label == "return" and k == "reset_root" and isinstance(block[k], bool):
            continue
        if k not in ("actor", "toward", "ticks", "arc", "gap", "afterimage", "dust", "spark"):
            err("%s: unknown field '%s'" % (label, k))


_CHECKS = {
    "timing": _check_timing, "pose": _check_pose, "clips": _check_clip, "weapon": _check_weapon, "face": _check_face,
    "aim": _check_aim, "camera": _check_camera, "lighting": _check_lighting, "vfx": _check_vfx, "cutin": _check_cutin,
    "events": _check_event, "projectiles": _check_projectile, "aoe_sigils": _check_aoe_sigil,
    "moves": _check_move,
}


def load_choreography(path: str) -> Dict[str, Any]:
    """The choreography with its FX invocations expanded (what the runtime plays)."""
    data = load_yaml(path)
    errs = validate_choreography(data, os.path.basename(path), path)
    if errs:
        raise ManifestError("\n".join(errs))
    if _has_fx(data):
        from .fx import expand_choreography, library_for
        data, _ = expand_choreography(data, library_for(path, data))
    return data


def expected_events(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The signal trace a correct runtime must emit for a choreography (tick-ordered, stable)."""
    out: List[Dict[str, Any]] = []
    for e in data["tracks"].get("events") or []:
        if e["type"] == "sfx_loop":
            continue  # persistent mixer state, no one-shot signal
        sig = {"hit_frame": "hit_frame", "sfx_cue": "sfx_cue", "vfx_event": "vfx_event",
               "projectile_spawn": "projectile_spawned"}[e["type"]]
        if sig == "hit_frame" and "target" not in e and "target_slots" in e:
            out.extend({"tick": e["t"], "signal": sig, "key": f"{e['id']}_{slot}"} for slot in e["target_slots"])
            continue
        out.append({"tick": e["t"], "signal": sig, "key": e.get("id") or e.get("cue") or e.get("name") or e.get("projectile_id")})
    for e in data["tracks"].get("vfx") or []:
        if e["type"] == "vfx_burst":
            out.append({"tick": e["t"], "signal": "vfx_event", "key": e["name"]})
    # A projectile emits projectile_spawned on its launch tick and hit_frame on the exact
    # arrival tick (one hit_frame per target slot, suffixed with the slot for multi-target volleys)
    for e in data["tracks"].get("projectiles") or []:
        pid = e.get("id") or "proj_%s_%d" % (e.get("actor", "caster"), e["t"])
        out.append({"tick": e["t"], "signal": "projectile_spawned", "key": pid})
        arrive = e["t"] + e.get("travel_ticks", 16)
        if "target_slots" in e:
            for s in e["target_slots"]:
                out.append({"tick": arrive, "signal": "hit_frame", "key": "%s_%s" % (pid, s)})
        else:
            out.append({"tick": arrive, "signal": "hit_frame", "key": pid})
    # An AoE sigil emits vfx_event when the circle ignites and one hit_frame per target
    # slot on the shared hit tick (synchronized multi-target reaction)
    for e in data["tracks"].get("aoe_sigils") or []:
        sid = e.get("id") or "sigil_%d" % e["t"]
        out.append({"tick": e["t"], "signal": "vfx_event", "key": sid})
        hit = e["t"] + e.get("hit_tick", 14)
        for s in e.get("target_slots") or []:
            out.append({"tick": hit, "signal": "hit_frame", "key": "%s_%s" % (sid, s)})
    out.append({"tick": data["duration_ticks"], "signal": "action_completed", "key": data["id"]})
    out.sort(key=lambda x: (x["tick"], x["signal"], str(x["key"])))
    return out


# ----------------------------------------------------------------------------- stage theme

def validate_stage_theme(data: Any, base_dir: str = "", name: str = "stage_theme") -> List[str]:
    """Errors in a stage_theme.yaml (the painted parallax set LuminaStage.set_stage_theme loads).
    Texture paths are relative to the theme file; with `base_dir` they must exist."""
    errs: List[str] = []
    err = lambda m: errs.append("%s: %s" % (name, m))
    if not isinstance(data, dict):
        return ["%s: must be a mapping" % name]
    if data.get("version") != 1:
        err("version must be 1")
    if not isinstance(data.get("id"), str) or not data.get("id"):
        err("id must be a non-empty string")

    def texture(where: str, v: Any, required: bool) -> None:
        if v is None and not required:
            return
        if not isinstance(v, str) or not v:
            err("%s: texture must be a file name" % where)
        elif base_dir and not os.path.isfile(os.path.join(base_dir, v)):
            err("%s: texture %s not found" % (where, v))

    def color(where: str, v: Any) -> None:
        if not (isinstance(v, list) and len(v) in (3, 4) and all(_is_num(x) and 0 <= x <= 1 for x in v)):
            err("%s must be 3 or 4 numbers in 0..1" % where)

    if "background_color" in data:
        color("background_color", data["background_color"])
    layers = data.get("layers", [])
    if not isinstance(layers, list) or not layers:
        err("layers must be a non-empty list")
        layers = []
    for i, l in enumerate(layers):
        where = "layers[%d]" % i
        if not isinstance(l, dict):
            err(where + " must be a mapping")
            continue
        texture(where, l.get("texture"), True)
        for k in ("distance", "width"):
            if not _is_num(l.get(k)) or l[k] <= 0:
                err("%s: %s must be a positive number" % (where, k))
        if "horizon" in l and (not _is_num(l["horizon"]) or not 0 <= l["horizon"] <= 1):
            err(where + ": horizon is a fraction of the image height, 0..1")
        if "wrap" in l and not isinstance(l["wrap"], bool):
            err(where + ": wrap must be true or false")
        if "tint" in l:
            color(where + ": tint", l["tint"])
    dists = [l.get("distance") for l in layers if isinstance(l, dict) and _is_num(l.get("distance"))]
    if dists != sorted(dists, reverse=True):
        err("layers must be listed far to near (decreasing distance)")
    fl = data.get("floor", {})
    if not isinstance(fl, dict):
        err("floor must be a mapping")
    else:
        texture("floor", fl.get("texture"), False)
        if "tile_size" in fl and (not _is_num(fl["tile_size"]) or fl["tile_size"] <= 0):
            err("floor: tile_size must be a positive number")
        if _is_num(fl.get("fog_start")) and _is_num(fl.get("fog_end")) and fl["fog_end"] <= fl["fog_start"]:
            err("floor: fog_end must be beyond fog_start")
        for k in ("tint", "fog_color"):
            if k in fl:
                color("floor: " + k, fl[k])
    fg = data.get("foreground")
    if fg is not None:
        if not isinstance(fg, dict):
            err("foreground must be a mapping")
        else:
            texture("foreground", fg.get("texture"), True)
            for k in ("height", "alpha"):
                if k in fg and (not _is_num(fg[k]) or not 0 <= fg[k] <= 1):
                    err("foreground: %s must be in 0..1" % k)
    dust = data.get("dust")
    if dust is not None:
        if not isinstance(dust, dict) or set(dust) != {"ink", "body", "light"}:
            err("dust needs exactly ink, body and light colours")
        else:
            for k in ("ink", "body", "light"):
                color("dust: " + k, dust[k])
    cs = data.get("contact_shadow")
    if isinstance(cs, dict) and "color" in cs:
        color("contact_shadow: color", cs["color"])
    return errs
