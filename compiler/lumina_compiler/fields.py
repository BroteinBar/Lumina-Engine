# SPDX-License-Identifier: MPL-2.0
"""The fields each authored file may contain. A field nobody reads is a mistake, usually a misspelling, so it is
refused instead of silently doing nothing.

`unknown_fields(kind, data)` lists the problems, each with the field that was probably meant. The loaders in
schemas.py, fx.py and motion_gen/moves.py raise on them, so checking and compiling agree. `notes` is allowed
at the top of any file for free text. Keep this list in step with the code: tests/test_fields.py reads the
runtime's sources and fails when a skill field is read there and missing here.
"""
from __future__ import annotations

import difflib
from typing import Any, Dict, Iterable, List

COMMON = {"version", "id", "display_name", "description", "license", "notes"}

CHARACTER = COMMON | {
    "source", "base_body", "source_format", "output", "scale", "default_skin", "skins", "material_profiles", "bake",
    "hide_nodes", "hide_materials", "attachments", "hair", "outfit", "garments", "drawn_garments", "skin_shade", "skin_shade_strength", "bare_legs", "rigid_garments", "proportions",
    "body_template", "face_shape", "face_art", "face_template", "face_portrait", "facial_hair", "scalp_sections",
    "scalp_style", "hair_locks"}
OUTFIT = COMMON | {"leg_clearance", "character", "art", "arm", "stand_in", "pieces"}
OUTFIT_PIECE = {"match", "outward", "size", "bodice_hold", "beret", "colours", "long", "ruffle", "arm", "share", "trim_width", "inner", "closed", "bell", "panels", "stand", "split", "points", "neck", "name", "kind", "words", "back_words", "vent", "trims", "colour", "lining", "top", "hem", "height", "tall", "thick", "wide", "buckle", "rope", "turns", "shell", "grown", "sleeve", "toggles", "straps", "cinch", "room", "flare", "bone", "gem", "spring", "triangles", "notes", "side_words", "reach", "fingers", "sash", "detail", "loose", "on", "falls", "wraps", "pair", "moves", "bare", "art", "close", "views"}
WEAPON = COMMON | {
    "archetype", "source", "source_transform", "output", "sockets", "parts", "string", "trail", "primary_hand",
    "default_grip_mode", "finger_preset", "fingers",
    "pair", "blade_follow", "blade_tilt_deg", "heavy_head"}
SKIN = COMMON | {"type", "material_overrides", "attachments"}
MOVE = COMMON | {
    "kind", "striker", "path", "params", "initial", "phases", "contact", "loop", "fx", "channel_groups", "reference"}
FX = COMMON | {"params", "layers"}
CHOREOGRAPHY = COMMON | {
    "duration_ticks", "recolor", "faces", "settle_from", "settle", "default_pose_fps", "caster", "target", "caster_weapon", "tracks", "formation", "approach",
    "return", "fx_paths"}

# {kind: (top-level fields, {field holding a mapping or a list of mappings: its fields})}
SPEC: Dict[str, Any] = {
    "outfit": (OUTFIT, {"art": {"front", "back", "side"}, "pieces": OUTFIT_PIECE}),
    "character": (CHARACTER, {
        "material_profiles": {"match", "profile"},
        "bake": {"face_grin", "face_sides", "face_sdf", "inner_ink", "smooth_normals", "outline_width"},
        "hair": {"source", "scale", "offset", "match"},
        "outfit": {"source", "match"},
        "attachments": {"slot", "bundle", "bone", "offset_pos", "offset_rot_deg", "reach_extension_m", "scale",
                        "attachment_id", "hidden"}}),
    "weapon": (WEAPON, {"trail": {"color", "width"}, "source_transform": {"scale", "rot_deg"}}),
    "skin": (SKIN, {}),
    "move": (MOVE, {"phases": {"name", "duration", "ease", "commit", "keys"}, "contact": {"phase", "at"}}),
    "fx": (FX, {}),
    "choreography": (CHOREOGRAPHY, {
        "approach": {"actor", "toward", "ticks", "start", "arc", "gap", "ease", "afterimage", "dust", "spark",
                     "clearance_slot"},
        "return": {"actor", "actors", "toward", "ticks", "start", "arc", "gap", "ease", "afterimage", "dust", "spark",
                   "reset_root"}}),
}

# every field the stage reads from an entry of a skill's tracks
ENTRY = set("""
    actor after aim aim_blade aim_slot align alpha amount amp anchor anchor_marker at at_anchor backdrop_dim
    backdrop_tint banner_color blade_follow blade_tilt_deg blade_trail blend_ticks blink bones border_color camera_cues
    cancel_with_parent caster clear_foreground clip clip_path color core_color cue curve cut direction_deg
    dissolve_ticks distance draw duration duration_ticks dynamic_inputs ease ease_in_ticks ease_out_ticks edge_color
    effect expression eye eye_slot face_camera face_cues facing fade_ticks fallback finger_preset follow fov fps
    frame_actor frame_blade from fx gap_ticks glow glow_color grip_mode grow_ticks height hero_light_yaw_deg hit
    gesture_radius scale_from scale_to spiral_turns to_offset arc heat heat_reach eye_glow shade turn_head watch heading tilt fighters_dim fighters_tint fighters_rim lift recolor place cover_ticks goes_out flares sun_color eyes_out copies ring from_deg
    rise_ticks stagger rush_at rush_ticks body edge eyes path orbit angle_deg through draw_ticks hold open_ticks close_ticks slide gap blade_point hands_at feet_at reach flare_at hand trail_mode trail_samples ghost_life burn turn
    knockback share attack root_from other_hand other_fingers travel way fatal clear above each takes_effect
    hit_index hit_reaction hit_tick hits hitstop_ticks hold_ticks id image ink_color intensity intercept_height
    interruptible interval isolate_duel jump_height jump_pose kind ko_slots look_at mode move name offset offset_ticks
    open orbit orient overrides sunbeam sustain_ticks lock_on_hit default_impact pillar_height pitch_deg pose_fps projectile_id pursue pursuit_gap_m radius reaction
    roll_deg pos root root_motion root_scale rotation_deg scale secondary_ik_weight seed shake sheet size skew_deg
    slide_in_ticks slide_out_ticks smear source space speed speed_curve left_steps right_steps speedlines stage_id start start_frame stop_at
    strength style t tags target target_at target_reaction target_slots targets timing_cues title to travel_ticks
    triggers type weapon weapon_cues weight width yaw_deg z_flatten""".split())
# where a host may add fields of its own (weapon parts read any key, registered visuals and events carry more):
# only a near miss of a known field is refused there
OPEN_TRACKS = {"weapon", "events", "vfx"}


def _problem(field: Any, known: Iterable[str], where: str, open_ended: bool = False) -> List[str]:
    near = difflib.get_close_matches(str(field), sorted(known), 1, 0.8)
    if open_ended and not near:
        return []
    return ["%s: unknown field '%s'%s" % (where, field, " (did you mean '%s'?)" % near[0] if near else "")]


def _entries(value: Any):
    if isinstance(value, dict):
        yield "", value
    elif isinstance(value, list):
        for i, item in enumerate(value):
            if isinstance(item, dict):
                yield "[%d]" % i, item


def unknown_fields(kind: str, data: Any, where: str = "") -> List[str]:
    if not isinstance(data, dict):
        return []
    top, nested = SPEC[kind]
    where = where or kind
    out: List[str] = []
    for k in data:
        if k not in top and not str(k).startswith("_"):
            out += _problem(k, top, where)
    for name, known in nested.items():
        for i, item in _entries(data.get(name)):
            for k in item:
                if k not in known and not str(k).startswith("_"):
                    out += _problem(k, known, "%s: %s%s" % (where, name, i))
    if kind == "choreography":
        for track, items in (data.get("tracks") or {}).items() if isinstance(data.get("tracks"), dict) else ():
            for i, item in _entries(items):
                for k in item:
                    if k not in ENTRY:
                        out += _problem(k, ENTRY, "%s: %s%s" % (where, track, i), track in OPEN_TRACKS)
    if kind == "fx":
        for i, item in _entries(data.get("layers")):
            for k in item:
                if k not in ENTRY:
                    out += _problem(k, ENTRY, "%s: layers%s" % (where, i), True)
    return out
