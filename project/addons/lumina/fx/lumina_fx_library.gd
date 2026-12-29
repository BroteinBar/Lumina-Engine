# SPDX-License-Identifier: MPL-2.0
class_name LuminaFxLibrary
extends RefCounted
## Composable FX presets (`*.fx.yaml`) and their expansion into choreography track entries.
##
## The runtime twin of the compiler's `lumina_compiler/fx.py` — the same file must expand to the same
## entries in both (a parity test checks it). A choreography's `vfx` track may hold invocations:
##     - {t: 33, type: fx, fx: heavy_slash, caster: caster, target: target, overrides: {color: [..]}}
## Each is replaced, in place, by the preset's layers at absolute ticks `t + at`, routed to the track
## that already plays that kind of entry (`vfx` for visual primitives, `events` for `sfx` cues,
## `projectiles`, `aoe_sigils`). So timing, validation, expected events and seek determinism are
## exactly those of hand-written entries: an FX preset is authoring, not a new runtime path.
##
## Values: a field whose whole value is `$name`, `$name*k` or `k*$name` takes the (scaled) parameter;
## strings may use `@caster`, `@target`, `@id`, and a list field may be `"@targets"`. A layer's tick
## offset is `at`; the anchor a primitive calls `at` is written `at_anchor` in a layer.
##
## Presets are found in the built-in folder (res://addons/lumina/fx/presets), then in folders a host
## registers with `add_path()`, then in a choreography's own `fx_paths` (relative to its file); a
## later folder's preset overrides an earlier one with the same id.

const BUILTIN_DIR := "res://addons/lumina/fx/presets"
const VFX_LAYER_TYPES := ["slash_ribbon", "slash_arc", "hit_spark", "hit_impact", "afterimage", "vfx_burst",
	"impact_frame", "speedlines", "letterbox", "eclipse", "doubles", "screen_cut", "flash", "decal", "flipbook", "effekseer"]
const PARAM_TYPES := ["number", "color", "string", "bool", "list"]
const PARAM_PATTERN := "^\\s*(?:\\$([A-Za-z_]\\w*)\\s*(?:\\*\\s*([-+]?\\d*\\.?\\d+(?:[eE][-+]?\\d+)?))?|([-+]?\\d*\\.?\\d+(?:[eE][-+]?\\d+)?)\\s*\\*\\s*\\$([A-Za-z_]\\w*))\\s*$"

static var _extra_dirs: Array = []
static var _cache := {}            # folder -> {id: preset}
static var _re: RegEx


## Register a host-game preset folder (searched after the built-in one).
static func add_path(dir: String) -> void:
	if not _extra_dirs.has(dir):
		_extra_dirs.append(dir)


static func clear_cache() -> void:
	_cache.clear()


## The track a layer type's entries go to ("" for a malformed type). Layer types are open: any other
## lower-case label is a visual layer for a type the host registers (LuminaVfxTypes.register).
static func track_of(layer_type: String) -> String:
	if VFX_LAYER_TYPES.has(layer_type):
		return "vfx"
	var other: String = {"sfx": "events", "projectile": "projectiles", "aoe_sigil": "aoe_sigils"}.get(layer_type, "")
	if other != "":
		return other
	return "vfx" if _label_re().search(layer_type) != null else ""


static var _label: RegEx


static func _label_re() -> RegEx:
	if _label == null:
		_label = RegEx.new()
		_label.compile("^[a-z][a-z0-9_]*$")
	return _label


static func _regex() -> RegEx:
	if _re == null:
		_re = RegEx.new()
		_re.compile(PARAM_PATTERN)
	return _re


## {id: preset} from one folder (cached).
static func load_dir(dir: String) -> Dictionary:
	if _cache.has(dir):
		return _cache[dir]
	var lib := {}
	var files := Array(DirAccess.get_files_at(dir)) if DirAccess.dir_exists_absolute(dir) else []
	files.sort()
	for f in files:
		if not str(f).ends_with(".fx.yaml"):
			continue
		var data: Variant = LuminaYamlParser.parse_file(dir.path_join(f))
		var errs := validate_preset(data, str(f))
		if not errs.is_empty():
			for m in errs:
				push_error("LuminaFxLibrary: " + m)
			continue
		lib[str((data as Dictionary)["id"])] = data
	_cache[dir] = lib
	return lib


## The library a choreography sees: built-in, host folders, then its `fx_paths`.
static func library_for(source_path: String, data: Dictionary) -> Dictionary:
	var dirs: Array = [BUILTIN_DIR] + _extra_dirs
	var base := source_path.get_base_dir() if source_path != "" else "res://"
	for p in data.get("fx_paths", []):
		dirs.append(base.path_join(str(p)).simplify_path())
	var lib := {}
	for d in dirs:
		lib.merge(load_dir(d), true)
	return lib


# ------------------------------------------------------------------------------------ validation

static func _is_num(v: Variant) -> bool:
	return v is int or v is float


static func _type_ok(kind: String, v: Variant) -> bool:
	match kind:
		"number":
			return _is_num(v)
		"color":
			if not v is Array or not ((v as Array).size() in [3, 4]):
				return false
			for x in v:
				if not _is_num(x):
					return false
			return true
		"string":
			return v is String
		"bool":
			return v is bool
	return v is Array


static func _refs(value: Variant, out: Array) -> void:
	if value is String:
		var m := _regex().search(value)
		if m != null:
			out.append(m.get_string(1) if m.get_string(1) != "" else m.get_string(4))
	elif value is Array:
		for v in value:
			_refs(v, out)
	elif value is Dictionary:
		for k in value:
			_refs(value[k], out)


static func validate_preset(data: Variant, where: String) -> PackedStringArray:
	var errs := PackedStringArray()
	if not data is Dictionary:
		errs.append("%s: an FX preset must be a mapping" % where)
		return errs
	var d: Dictionary = data
	if int(d.get("version", 0)) != 1:
		errs.append("%s: version must be 1" % where)
	var id_re := RegEx.new()
	id_re.compile("^[a-z0-9_]+$")
	if not d.get("id") is String or id_re.search(str(d.get("id"))) == null:
		errs.append("%s: id must be lower_snake_case" % where)
	var params: Dictionary = d.get("params", {}) if d.get("params") is Dictionary else {}
	for name in params:
		var spec: Variant = params[name]
		if not spec is Dictionary or not PARAM_TYPES.has(str(spec.get("type", ""))) or not spec.has("default"):
			errs.append("%s: param '%s' needs a type and a default" % [where, name])
		elif not _type_ok(str(spec["type"]), spec["default"]):
			errs.append("%s: param '%s': default does not match its type" % [where, name])
	var layers: Variant = d.get("layers")
	if not layers is Array or (layers as Array).is_empty():
		errs.append("%s: layers must be a non-empty list" % where)
		return errs
	var i := 0
	for layer in layers:
		var w := "%s: layers[%d]" % [where, i]
		i += 1
		if not layer is Dictionary:
			errs.append(w + " must be a mapping")
			continue
		if track_of(str(layer.get("type", ""))) == "":
			errs.append("%s: unknown layer type '%s'" % [w, layer.get("type")])
		var at: Variant = layer.get("at", 0)
		if not at is int or int(at) < 0:
			errs.append(w + ": at must be a tick offset >= 0")
		if layer.has("t"):
			errs.append(w + ": use `at` (ticks from the invocation), not `t`")
		var refs := []
		for k in layer:
			if k != "type" and k != "at":
				_refs(layer[k], refs)
		for r in refs:
			if not params.has(r):
				errs.append("%s: refers to undeclared param '$%s'" % [w, r])
		if str(layer.get("type")) == "sfx" and not layer.get("cue") is String:
			errs.append(w + ": an sfx layer needs a cue name")
	return errs


static func validate_invocation(e: Dictionary, lib: Dictionary, where: String) -> PackedStringArray:
	var errs := PackedStringArray()
	var fid := str(e.get("fx", ""))
	if not lib.has(fid):
		errs.append("%s: unknown fx preset '%s'" % [where, fid])
		return errs
	var params: Dictionary = (lib[fid] as Dictionary).get("params", {})
	var over: Variant = e.get("overrides", {})
	if not over is Dictionary:
		errs.append(where + ": overrides must be a mapping")
		return errs
	for k in over:
		if not params.has(k):
			errs.append("%s: fx '%s' has no param '%s'" % [where, fid, k])
		elif not _type_ok(str(params[k]["type"]), over[k]):
			errs.append("%s: override '%s' must be a %s" % [where, k, params[k]["type"]])
	return errs


# ------------------------------------------------------------------------------------ expansion

static func _subst(value: Variant, params: Dictionary, roles: Dictionary) -> Variant:
	if value is String:
		var m := _regex().search(value)
		if m != null:
			var name := m.get_string(1) if m.get_string(1) != "" else m.get_string(4)
			var k := m.get_string(2) if m.get_string(2) != "" else m.get_string(3)
			var v: Variant = params[name]
			if k == "":
				return v.duplicate(true) if (v is Array or v is Dictionary) else v
			return float(v) * float(k)
		if value == "@targets":
			return (roles["targets"] as Array).duplicate()
		var s: String = value
		for tok in ["caster", "target", "id"]:
			s = s.replace("@" + tok, str(roles[tok]))
		return s
	if value is Array:
		var out := []
		for v in value:
			out.append(_subst(v, params, roles))
		return out
	if value is Dictionary:
		var out2 := {}
		for k in value:
			out2[k] = _subst(value[k], params, roles)
		return out2
	return value


## [[track, entry], ...] for one invocation, in layer order.
static func expand_invocation(e: Dictionary, preset: Dictionary) -> Array:
	var params := {}
	var decl: Dictionary = preset.get("params", {})
	for k in decl:
		var dv: Variant = decl[k]["default"]
		params[k] = dv.duplicate(true) if (dv is Array or dv is Dictionary) else dv
	var over: Dictionary = e.get("overrides", {})
	for k in over:
		params[k] = over[k]
	var target := str(e.get("target", "target"))
	var roles := {"caster": str(e.get("caster", "caster")), "target": target,
		"targets": e.get("targets", [target]), "id": str(e.get("id", "%s_%d" % [preset["id"], int(e["t"])]))}
	var out := []
	for layer in preset["layers"]:
		var entry := {}
		for k in layer:
			if k != "at" and k != "type":
				entry[k] = _subst(layer[k], params, roles)
		if entry.has("at_anchor"):
			entry["at"] = entry["at_anchor"]
			entry.erase("at_anchor")
		var kind := str(layer["type"])
		entry["t"] = int(e["t"]) + int(layer.get("at", 0))
		if kind == "sfx":
			entry["type"] = "sfx_cue"
		elif track_of(kind) == "vfx":
			entry["type"] = kind
		entry["fx"] = preset["id"]
		out.append([track_of(kind), entry])
	return out


## Expand every `type: fx` entry of a choreography dictionary in place. Returns error strings.
static func expand(d: Dictionary, source_path: String = "") -> PackedStringArray:
	var errs := PackedStringArray()
	var tracks: Variant = d.get("tracks")
	if not tracks is Dictionary or not (tracks as Dictionary).get("vfx") is Array:
		return errs
	var vfx: Array = tracks["vfx"]
	var any := false
	for e in vfx:
		if e is Dictionary and str(e.get("type")) == "fx":
			any = true
			break
	if not any:
		return errs
	var lib := library_for(source_path, d)
	var new_vfx := []
	var added := {}
	var end := int(d.get("duration_ticks", -1))
	var i := -1
	for e in vfx:
		i += 1
		if not (e is Dictionary and str(e.get("type")) == "fx"):
			new_vfx.append(e)
			continue
		var where := "vfx[%d] (fx)" % i
		if not e.get("t") is int:
			errs.append(where + ": t must be an integer tick")
			continue
		var verrs := validate_invocation(e, lib, where)
		if not verrs.is_empty():
			errs.append_array(verrs)
			continue
		for pair in expand_invocation(e, lib[str(e["fx"])]):
			var entry: Dictionary = pair[1]
			if end >= 0 and int(entry["t"]) > end:
				errs.append("%s: fx '%s' layer at t=%d runs past duration_ticks (%d)" % [where, e["fx"], entry["t"], end])
			if pair[0] == "vfx":
				new_vfx.append(entry)
			else:
				if not added.has(pair[0]):
					added[pair[0]] = []
				added[pair[0]].append(entry)
	tracks["vfx"] = new_vfx
	for track in added:
		var base: Array = (tracks as Dictionary).get(track, []) if (tracks as Dictionary).get(track) is Array else []
		tracks[track] = base + added[track]
	return errs
