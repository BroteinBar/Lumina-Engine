# SPDX-License-Identifier: MPL-2.0
"""Composable FX presets (`*.fx.yaml`) and their expansion into choreography track entries.

A choreography's `vfx` track may contain *invocations*:

    - {t: 33, type: fx, fx: heavy_slash, caster: caster, target: target, overrides: {color: [...]}}

An FX preset is a reusable multi-layer recipe — slash arc + layered impact + ground crack + dust +
screen punch + sound cue, say — with typed, overridable parameters:

    version: 1
    id: heavy_slash
    params:
      color: {type: color, default: [0.7, 0.9, 1.0, 1.0]}
      scale: {type: number, default: 1.0}
    layers:
      - {at: 0, type: slash_arc, actor: "@caster", color: "$color", width: "$scale*0.4"}
      - {at: 3, type: hit_impact, at_anchor: "@target.chest", strength: 2.0}
      - {at: 3, type: sfx, cue: heavy_hit, actor: "@target"}

Expansion is a pure data transform done when a choreography is loaded, identically here and in the
runtime (`addons/lumina/fx/lumina_fx_library.gd`): each invocation is replaced, in place, by its
layers at absolute ticks `t + at`, routed to the track that already plays that kind of entry —
`vfx` for visual primitives, `events` for `sfx` cues, `projectiles` and `aoe_sigils` for those. So
the runtime, its validation, `expected_events` and every headless check keep working unchanged, and
the same file always expands to the same entries.

Values: a field whose whole value is `$name`, `$name*k` or `k*$name` takes the parameter (scaled);
strings may use `@caster`, `@target`, `@id` (the invocation's roles / id) and a list field may be
`"@targets"` (the invocation's target list). Layer timing is `at` (ticks from the invocation); the
anchor field that a primitive itself calls `at` is written `at_anchor` in a layer, so the two never
collide.
"""
from __future__ import annotations

import copy
import glob
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import yaml

# layer type -> the track its expanded entry belongs to
VFX_LAYER_TYPES = {"slash_ribbon", "slash_arc", "hit_spark", "hit_impact", "afterimage", "vfx_burst", "impact_frame",
                   "speedlines", "letterbox", "eclipse", "doubles", "screen_cut", "flash", "decal", "flipbook", "effekseer"}
LAYER_TRACKS = {**{t: "vfx" for t in VFX_LAYER_TYPES}, "sfx": "events", "projectile": "projectiles", "aoe_sigil": "aoe_sigils"}
# Layer types are open: any other lower-case label is a visual layer for a type the host registers at
# runtime (LuminaVfxTypes.register) and goes to the vfx track. The runtime twin follows the same rule.
LAYER_LABEL_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def track_of(kind) -> str:
    """The track a layer type's entries go to ('' for a malformed type)."""
    if kind in LAYER_TRACKS:
        return LAYER_TRACKS[kind]
    return "vfx" if isinstance(kind, str) and LAYER_LABEL_RE.match(kind) else ""
PARAM_TYPES = {"number", "color", "string", "bool", "list"}
_PARAM_RE = re.compile(r"^\s*(?:\$([A-Za-z_]\w*)\s*(?:\*\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?))?|"
                       r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*\*\s*\$([A-Za-z_]\w*))\s*$")


class FxError(ValueError):
    pass


# ----------------------------------------------------------------------------------- library

def default_library_dirs(start: Optional[str] = None) -> List[str]:
    """The addon's built-in preset folder, found by walking up from `start` (a choreography file or
    folder) or from this package to a directory that contains addons/lumina/fx/presets."""
    seeds = [os.path.abspath(start)] if start else []
    seeds.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    out = []
    for s in seeds:
        d = s if os.path.isdir(s) else os.path.dirname(s)
        while True:
            for cand in (os.path.join(d, "addons", "lumina", "fx", "presets"),
                         os.path.join(d, "project", "addons", "lumina", "fx", "presets")):
                if os.path.isdir(cand) and cand not in out:
                    out.append(cand)
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        if out:
            break
    return out


def load_preset_file(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    errs = validate_preset(data, os.path.basename(path))
    if errs:
        raise FxError("; ".join(errs))
    return data


def load_library(dirs: List[str]) -> Dict[str, Dict[str, Any]]:
    """{id: preset} from every *.fx.yaml in `dirs`, in order; a later folder overrides an earlier one."""
    lib: Dict[str, Dict[str, Any]] = {}
    for d in dirs:
        for p in sorted(glob.glob(os.path.join(d, "*.fx.yaml"))):
            data = load_preset_file(p)
            lib[str(data["id"])] = data
    return lib


# ----------------------------------------------------------------------------------- validation

def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _type_ok(kind: str, v: Any) -> bool:
    if kind == "number":
        return _is_num(v)
    if kind == "color":
        return isinstance(v, list) and len(v) in (3, 4) and all(_is_num(x) for x in v)
    if kind == "string":
        return isinstance(v, str)
    if kind == "bool":
        return isinstance(v, bool)
    return isinstance(v, list)


def _refs(value: Any) -> List[str]:
    """Parameter names a layer value refers to."""
    if isinstance(value, str):
        m = _PARAM_RE.match(value)
        return [m.group(1) or m.group(4)] if m else []
    if isinstance(value, list):
        return [r for v in value for r in _refs(v)]
    if isinstance(value, dict):
        return [r for v in value.values() for r in _refs(v)]
    return []


def validate_preset(data: Any, where: str = "fx") -> List[str]:
    errs: List[str] = []
    err = lambda m: errs.append("%s: %s" % (where, m))
    if not isinstance(data, dict):
        return ["%s: an FX preset must be a mapping" % where]
    from .fields import unknown_fields
    errs += unknown_fields("fx", data, where)
    if data.get("version") != 1:
        err("version must be 1")
    pid = data.get("id")
    if not isinstance(pid, str) or not re.match(r"^[a-z0-9_]+$", pid or ""):
        err("id must be lower_snake_case")
    params = data.get("params", {}) or {}
    if not isinstance(params, dict):
        err("params must be a mapping")
        params = {}
    for name, spec in params.items():
        if not isinstance(spec, dict) or spec.get("type") not in PARAM_TYPES or "default" not in spec:
            err("param '%s' needs a type (%s) and a default" % (name, ", ".join(sorted(PARAM_TYPES))))
        elif not _type_ok(spec["type"], spec["default"]):
            err("param '%s': default does not match its type '%s'" % (name, spec["type"]))
    layers = data.get("layers")
    if not isinstance(layers, list) or not layers:
        err("layers must be a non-empty list")
        layers = []
    for i, layer in enumerate(layers):
        w = "layers[%d]" % i
        if not isinstance(layer, dict):
            err(w + " must be a mapping")
            continue
        if not track_of(layer.get("type")):
            err("%s: unknown layer type '%s'" % (w, layer.get("type")))
        at = layer.get("at", 0)
        if not isinstance(at, int) or isinstance(at, bool) or at < 0:
            err(w + ": at must be a tick offset >= 0")
        if "t" in layer:
            err(w + ": use `at` (ticks from the invocation), not `t`")
        for ref in _refs({k: v for k, v in layer.items() if k not in ("type", "at")}):
            if ref not in params:
                err("%s: refers to undeclared param '$%s'" % (w, ref))
        if layer.get("type") == "sfx" and not isinstance(layer.get("cue"), str):
            err(w + ": an sfx layer needs a cue name")
    return errs


def validate_invocation(e: Dict[str, Any], lib: Dict[str, Dict[str, Any]], where: str) -> List[str]:
    errs: List[str] = []
    fid = e.get("fx")
    if fid not in lib:
        return ["%s: unknown fx preset '%s'" % (where, fid)]
    params = lib[fid].get("params", {}) or {}
    over = e.get("overrides", {}) or {}
    if not isinstance(over, dict):
        return ["%s: overrides must be a mapping" % where]
    for k, v in over.items():
        if k not in params:
            errs.append("%s: fx '%s' has no param '%s'" % (where, fid, k))
        elif not _type_ok(params[k]["type"], v):
            errs.append("%s: override '%s' must be a %s" % (where, k, params[k]["type"]))
    if "targets" in e and not (isinstance(e["targets"], list) and all(isinstance(x, str) for x in e["targets"])):
        errs.append("%s: targets must be a list of slot / role names" % where)
    return errs


# ----------------------------------------------------------------------------------- expansion

def _subst(value: Any, params: Dict[str, Any], roles: Dict[str, Any]) -> Any:
    if isinstance(value, str):
        m = _PARAM_RE.match(value)
        if m:
            name = m.group(1) or m.group(4)
            k = m.group(2) or m.group(3)
            v = params[name]
            if k is None:
                return copy.deepcopy(v)
            if not _is_num(v):
                raise FxError("param '%s' is scaled but is not a number" % name)
            return float(v) * float(k)
        if value == "@targets":
            return list(roles["targets"])
        out = value
        for tok in ("@caster", "@target", "@id"):
            out = out.replace(tok, str(roles[tok[1:]]))
        return out
    if isinstance(value, list):
        return [_subst(v, params, roles) for v in value]
    if isinstance(value, dict):
        return {k: _subst(v, params, roles) for k, v in value.items()}
    return value


def expand_invocation(e: Dict[str, Any], preset: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """[(track, entry)] for one invocation, in layer order."""
    params = {k: copy.deepcopy(v["default"]) for k, v in (preset.get("params", {}) or {}).items()}
    params.update(copy.deepcopy(e.get("overrides", {}) or {}))
    caster = str(e.get("caster", "caster"))
    target = str(e.get("target", "target"))
    roles = {"caster": caster, "target": target, "targets": list(e.get("targets", [target])),
             "id": str(e.get("id", "%s_%d" % (preset["id"], int(e["t"]))))}
    out = []
    for layer in preset["layers"]:
        entry = {k: _subst(v, params, roles) for k, v in layer.items() if k not in ("at", "type")}
        if "at_anchor" in entry:
            entry["at"] = entry.pop("at_anchor")
        kind = layer["type"]
        entry["t"] = int(e["t"]) + int(layer.get("at", 0))
        if kind == "sfx":
            entry["type"] = "sfx_cue"
        elif track_of(kind) == "vfx":
            entry["type"] = kind
        entry["fx"] = preset["id"]                      # provenance: which preset made this entry
        out.append((track_of(kind), entry))
    return out


def expand_choreography(data: Dict[str, Any], lib: Dict[str, Dict[str, Any]]) -> Tuple[Dict[str, Any], List[str]]:
    """(expanded copy, errors). Every `type: fx` entry in the vfx track is replaced by its layers;
    entries appended to other tracks keep file order relative to each other. Ticks past the
    choreography's end are an error (a preset whose tail would be cut off)."""
    out = copy.deepcopy(data)
    errs: List[str] = []
    tracks = out.get("tracks")
    if not isinstance(tracks, dict):
        return out, errs
    vfx = tracks.get("vfx") or []
    if not isinstance(vfx, list) or not any(isinstance(e, dict) and e.get("type") == "fx" for e in vfx):
        return out, errs
    new_vfx: List[Any] = []
    added: Dict[str, List[Dict[str, Any]]] = {}
    end = out.get("duration_ticks")
    for i, e in enumerate(vfx):
        if not (isinstance(e, dict) and e.get("type") == "fx"):
            new_vfx.append(e)
            continue
        where = "vfx[%d] (fx)" % i
        if not isinstance(e.get("t"), int):
            errs.append(where + ": t must be an integer tick")
            continue
        verrs = validate_invocation(e, lib, where)
        if verrs:
            errs += verrs
            continue
        for track, entry in expand_invocation(e, lib[e["fx"]]):
            if isinstance(end, int) and entry["t"] > end:
                errs.append("%s: fx '%s' layer at t=%d runs past duration_ticks (%d)" % (where, e["fx"], entry["t"], end))
            if track == "vfx":
                new_vfx.append(entry)
            else:
                added.setdefault(track, []).append(entry)
    tracks["vfx"] = new_vfx
    for track, entries in added.items():
        tracks[track] = list(tracks.get(track) or []) + entries
    return out, errs


def library_for(path: Optional[str], data: Dict[str, Any], extra_dirs: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    """The preset library a choreography file sees: the built-in presets, then its `fx_paths`
    (relative to the file), then `extra_dirs`."""
    dirs = default_library_dirs(path)
    base = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
    for p in data.get("fx_paths", []) or []:
        dirs.append(os.path.normpath(os.path.join(base, p)))
    dirs += extra_dirs or []
    return load_library(dirs)
