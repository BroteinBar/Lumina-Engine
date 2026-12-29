# SPDX-License-Identifier: MPL-2.0
class_name LuminaChoreographySpec
extends RefCounted
## A loaded, validated choreography (YAML or JSON; see samples/choreography/SCHEMA.md).
##
## Validation mirrors the Python compiler's `validate_choreography`, so a file that passes
## `lumina-compile validate-choreography` in CI also loads here, and vice versa.

const TRACKS := ["timing", "aim", "pose", "clips", "weapon", "face", "camera", "lighting", "vfx", "cutin", "events",
	"projectiles", "aoe_sigils", "moves"]
const EASES := ["linear", "ease_in", "ease_out", "ease_in_out", "step"]
const EXPRESSIONS := ["neutral", "angry", "happy", "sad", "surprised", "relaxed", "blink", "aa", "ih", "ou", "ee", "oh"]
const VFX_TYPES := ["slash_ribbon", "slash_arc", "hit_spark", "hit_impact", "afterimage", "vfx_burst", "impact_frame", "speedlines", "letterbox", "eclipse", "doubles", "screen_cut", "flash",
	"decal", "flipbook", "effekseer"]
const EVENT_TYPES := ["sfx_loop", "hit_frame", "sfx_cue", "vfx_event", "projectile_spawn"]
const CAMERA_SPACES := ["neutral_25d", "midpoint", "world", "caster_relative", "viewpoint"]
## Formation slots are valid `actor` references too, so a 4v4 choreography can drive any
## of the eight fighters by slot ("left_3" firing a volley) alongside the caster/target roles.
var SLOT_RE := RegEx.create_from_string("^(left|right)_[0-9]+$")
## Reaction states a `target_reaction` cue / projectile / sigil may fire (pure visual states).
const REACTIONS := ["hit_light", "hit_heavy", "knockdown", "guard", "evade", "ko"]
const PROJECTILE_KINDS := ["bolt", "arrow", "crescent"]

var id := ""
var version := 1
var duration_ticks := 0
## From this tick the caster eases into its own idle while the action ends. 0: no easing.
var settle_from := 0
var settle_planted := false
var settle_exact := false      # the last clip ends in the first frame of the caster's own idle: from settle_from on it simply is the idle
## The colours its fire burns in, {core, body, edge, deep} (LuminaRecolor). {}: ordinary fire.
var recolor := {}
## Expressions of its own: name -> {part: weight} (LuminaFaceController).
var faces := {}
var default_pose_fps := 60
var caster_slot := "left_0"
var target_slot := "right_0"
var caster_weapon := ""
## optional top-level blocks: `approach` / `return` drive the actor FSM (dash from the
## home slot to strike distance before the skill, crisp leap back afterwards). Both default to
## {} (disabled), and then nothing changes.
var approach := {}
var return_home := {}
## optional top-level field: the formation preset this choreography was authored against
## (a built-in name like "diamond_4v4", or a custom Dictionary). When set, LuminaStage
## applies it on play. Optional; without it nothing changes.
var formation: Variant = ""
var tracks := {}
var errors := PackedStringArray()
var warnings := PackedStringArray()
var source_path := ""
var raw: Dictionary = {}


## Parsed YAML by path, reused while the file's modification time is unchanged. Parsing is the bulk
## of starting a choreography (~15 ms for a 4v4 ultimate in GDScript), and a fight replays the same
## skills over and over; an edited file is re-read on its next play.
static var _parsed := {}


static func load_file(path: String) -> LuminaChoreographySpec:
	var data: Variant = _read(path)
	if data is Dictionary:
		data = (data as Dictionary).duplicate(true)    # the cached copy is never handed out
	var spec := from_dict(data if data is Dictionary else {}, path)
	if not data is Dictionary:
		spec.errors.append("%s: could not parse" % path)
	return spec


## Reads a skill and its movements ahead of time, so that its first play does not stop the picture.
static func warm(path: String, motions_root: String) -> void:
	var data: Variant = _read(path)
	if not data is Dictionary or not (data as Dictionary).get("tracks") is Dictionary:
		return
	for e in data["tracks"].get("clips", []):
		var clip := str(e["clip_path"]) if e.has("clip_path") else motions_root.path_join(str(e.get("clip", "")) + ".lumina_motion.json")
		if FileAccess.file_exists(clip):
			LuminaMotionClip.load_clip(clip)


## Hands over what LuminaYamlParser.parse_file made of a skill beside the picture.
static func keep(path: String, data: Variant) -> void:
	if data is Dictionary:
		_parsed[path] = [FileAccess.get_modified_time(path), data]


static func _read(path: String) -> Variant:
	var mtime := FileAccess.get_modified_time(path)
	var hit: Array = _parsed.get(path, [])
	var data: Variant
	if not hit.is_empty() and int(hit[0]) == mtime:
		data = hit[1]
	else:
		data = LuminaYamlParser.parse_file(path)
		_parsed[path] = [mtime, data]
	return data


static func from_dict(d: Dictionary, source := "") -> LuminaChoreographySpec:
	var s := LuminaChoreographySpec.new()
	s.raw = d
	s.source_path = source
	# FX presets are authoring: expand `type: fx` invocations into the concrete entries they stand
	# for before anything reads the tracks (on a copy — the caller's dictionary stays as written)
	var fx_errs := PackedStringArray()
	if d.get("tracks") is Dictionary:
		d = d.duplicate(true)
		fx_errs = LuminaFxLibrary.expand(d, source)
	s.id = str(d.get("id", ""))
	s.version = int(d.get("version", 0))
	s.duration_ticks = int(d.get("duration_ticks", 0))
	s.settle_from = int(d.get("settle_from", 0))
	s.settle_planted = str(d.get("settle", "")) == "planted"
	s.settle_exact = str(d.get("settle", "")) == "exact"
	s.recolor = d.get("recolor", {}) if d.get("recolor") is Dictionary else {}
	s.faces = d.get("faces", {}) if d.get("faces") is Dictionary else {}
	s.default_pose_fps = int(d.get("default_pose_fps", 60))
	s.caster_slot = str(d.get("caster", "left_0"))
	s.target_slot = str(d.get("target", "right_0"))
	s.caster_weapon = str(d.get("caster_weapon", "")) if d.get("caster_weapon") != null else ""
	s.approach = d.get("approach", {}) if d.get("approach") is Dictionary else {}
	s.return_home = d.get("return", {}) if d.get("return") is Dictionary else {}
	s.formation = d.get("formation", "")
	var tr: Variant = d.get("tracks", {})
	for t in TRACKS:
		var entries: Array = []
		if tr is Dictionary and (tr as Dictionary).get(t) is Array:
			entries = (tr as Dictionary)[t]
		if t == "moves" and entries.any(func(item): return item is Dictionary and (item as Dictionary).has("after")):
			s.tracks[t] = entries.duplicate()
			continue
		# stable sort by tick: entries authored at the same tick keep file order
		var indexed := []
		for i in entries.size():
			indexed.append([int((entries[i] as Dictionary).get("t", 0)) if entries[i] is Dictionary else 0, i, entries[i]])
		indexed.sort_custom(func(a, b): return a[0] < b[0] or (a[0] == b[0] and a[1] < b[1]))
		var sorted := []
		for e in indexed:
			sorted.append(e[2])
		s.tracks[t] = sorted
	s._validate(d)
	for m in fx_errs:
		s._err(m)
	return s


func is_valid() -> bool:
	return errors.is_empty()


func track(name: String) -> Array:
	return tracks.get(name, [])


func _err(msg: String) -> void:
	errors.append("%s: %s" % [id if id != "" else source_path.get_file(), msg])


func _validate(d: Dictionary) -> void:
	if version != 1:
		_err("version must be 1")
	if id == "":
		_err("id must be a non-empty string")
	if duration_ticks <= 0:
		_err("duration_ticks must be a positive integer")
	if raw.has("recolor"):
		for part in LuminaRecolor.PARTS:
			var c: Variant = recolor.get(part)
			if not (c is Array and (c as Array).size() == 3 and (c as Array).all(func(v): return v is float or v is int)):
				_err("recolor needs core, body, edge and deep, each [r, g, b]")
				recolor = {}
				break
	if raw.has("settle") and (not raw.has("settle_from") or raw["settle"] not in ["exact", "planted"]):
		_err("settle requires exact or planted and a settle_from tick")
	if raw.has("settle_from") and (not raw["settle_from"] is int or settle_from <= 0 or settle_from >= duration_ticks):
		_err("settle_from must be a tick inside the action")
	for slot in [caster_slot, target_slot]:
		if not (slot.begins_with("left_") or slot.begins_with("right_")):
			_err("'%s' is not a formation slot (left_N / right_N)" % slot)
	_validate_approach_block(approach, "approach")
	_validate_approach_block(return_home, "return")
	var tr: Variant = d.get("tracks")
	if not tr is Dictionary:
		_err("tracks must be a mapping")
		return
	for k in tr:
		if not TRACKS.has(k):
			_err("unknown track '%s'" % k)
	var stage_ids := {}
	for t in TRACKS:
		var i := 0
		for e in tracks[t]:
			var where := "%s[%d]" % [t, i]
			i += 1
			if not e is Dictionary:
				_err(where + " must be a mapping")
				continue
			var tick: Variant = e.get("t")
			if t == "moves" and e.has("after"):
				if str(e.get("after", "")) == "":
					_err(where + ": after must be a non-empty stage id or 'previous'")
			elif not tick is int:
				_err(where + ": t must be an integer tick")
			elif int(tick) < 0 or int(tick) > duration_ticks:
				_err("%s: t=%d outside 0..duration_ticks (%d)" % [where, tick, duration_ticks])
			if t in ["aim", "pose", "clips", "weapon", "face", "cutin", "moves"] or (t == "vfx" and str(e.get("type")) in ["slash_ribbon", "slash_arc", "afterimage"]):
				# roles, or any formation slot: a 4v4 choreography drives all eight
				var actor_ref := str(e.get("actor", ""))
				if not (["caster", "target"].has(actor_ref) or SLOT_RE.search(actor_ref) != null):
					_err(where + ": actor must be caster, target or a formation slot (left_N / right_N)")
			if t in ["moves","clips"]:
				var first = e.get("from",0.0)
				var last = e.get("to",1.0)
				if not ((first is int or first is float) and (last is int or last is float)
						and first >= 0 and first < last and last <= 1):
					_err(where + ": expected 0 <= from < to <= 1")
				var scale_value = e.get("root_scale",1.0)
				if not ((scale_value is int or scale_value is float) and is_finite(float(scale_value)) and scale_value >= 0 and e.get("root_motion",true) is bool):
					_err(where + ": invalid root controls")
			match t:
				"timing":
					if not e.get("pose_fps") is int or int(e["pose_fps"]) < 1 or int(e["pose_fps"]) > 60:
						_err(where + ": pose_fps must be an integer in 1..60")
				"pose":
					if e.has("ease") and e["ease"] != "flow" and not EASES.has(str(e["ease"])):
						_err(where + ": unknown ease '%s'" % e["ease"])
					for bone in (e.get("bones", {}) as Dictionary):
						if str(bone).begins_with("spring:") and not str(bone).substr(7).strip_edges().is_empty():
							var angles = e["bones"][bone]
							if not angles is Array or angles.size() != 3:
								_err(where + ": spring joint needs three angles")
							else:
								for angle in angles:
									if not (angle is int or angle is float) or not is_finite(float(angle)):
										_err(where + ": invalid spring joint angle")
						elif not LuminaTypes.POSE_BONES.has(bone):
							_err(where + ": unknown humanoid bone '%s'" % bone)
				"clips":
					if str(e.get("clip", "")) == "":
						_err(where + ": clips entry needs a clip id")
					for field in ["left_steps", "right_steps"]:
						if not e.has(field):
							continue
						if not e[field] is Array or e[field].is_empty():
							_err(where + ": " + field + " needs step rows")
							continue
						var last_tick := -1
						for row in e[field]:
							if not row is Array or row.size() != 4 or not row[0] is int or row[0] <= last_tick or (last_tick < 0 and row[0] != 0) or (e.get("duration") is int and row[0] > e.duration) or not row.all(func(v): return (v is float or v is int) and is_finite(v)) or row[3] < 0:
								_err(where + ": invalid " + field + " [tick, forward, depth, lift]")
								break
							last_tick = row[0]

					if tick is int and e.has("duration") and e["duration"] is int:
						var c_end := int(e["t"]) + int(e["duration"])
						if c_end > duration_ticks:
							warnings.append("%s: %s: clip end %d exceeds duration_ticks (%d) by %d" % [id, where, c_end, duration_ticks, c_end - duration_ticks])
				"moves":
					var lift = e.get("jump_height",0.0)
					if not ((lift is float or lift is int) and is_finite(float(lift)) and lift >= 0):
						_err(where + ": jump_height must be nonnegative metres")
					var tuck = e.get("jump_pose", 0.0)
					if not ((tuck is float or tuck is int) and is_finite(float(tuck)) and tuck >= 0 and tuck <= 1):
						_err(where + ": jump_pose must be in [0,1]")
					if e.get("cancel_with_parent", false) and not e.has("after"):
						_err(where + ": cancel_with_parent requires after")
					for flag in ["intercept_height", "interruptible", "cancel_with_parent"]:
						if e.has(flag) and not e[flag] is bool:
							_err(where + ": " + flag + " must be boolean")
					if e.get("intercept_height", false) and not e.has("pursue"):
						_err(where + ": intercept_height requires pursue")
					if e.has("pursue") and not (e.pursue is String and (e.pursue in ["caster","target"] or SLOT_RE.search(e.pursue) != null)):
						_err(where + ": pursue must name an actor")
					if e.has("pursuit_gap_m"):
						var gap = e.pursuit_gap_m
						if not e.has("pursue") or not (gap is float or gap is int) or not is_finite(float(gap)) or gap <= 0:
							_err(where + ": pursuit_gap_m requires pursue and a positive finite distance")
					var aim = e.get("aim_blade","target")
					if not (aim is String and (aim in ["target","caster"] or SLOT_RE.search(aim) != null)):
						_err(where + ": invalid aim_blade actor")
					if e.has("after") and (e.has("t") or e.has("align") or i == 1 or not e.after is String or (e.after != "previous" and not stage_ids.has(e.after))):
						_err(where + ": after requires an earlier stage and replaces t and align")
					if e.has("stage_id"):
						if not e.stage_id is String or e.stage_id in ["","previous"] or stage_ids.has(e.stage_id):
							_err(where + ": invalid or duplicate stage_id")
						else:
							stage_ids[e.stage_id] = true
					if e.has("speed_curve"):
						_err(where + ": speed_curve is supported on clips only")
					for field in ["camera_cues","weapon_cues","face_cues","timing_cues"]:
						if not e.get(field,[]) is Array:
							_err(where + ": expected cue list")
							continue
						for cue in e.get(field,[]):
							if not cue is Dictionary or not cue.get("offset_ticks",0) is int:
								_err(where + ": invalid cue")
							elif field == "camera_cues":
								_check_camera(cue,where)
					if str(e.get("move", "")) == "":
						_err(where + ": moves entry needs a move id")
					if e.has("style") and str(e["style"]) == "":
						_err(where + ": style must be a style id")
					if not ["start", "contact"].has(str(e.get("align", "start"))):
						_err(where + ": align must be start or contact")
					if e.has("blend_ticks") and (not e["blend_ticks"] is int or int(e["blend_ticks"]) < 0):
						_err(where + ": blend_ticks must be a non-negative integer")
					if e.get("hit") is Dictionary:
						_check_hit_targets(e.hit, where)
					if e.get("hits") is Array:
						for h in e.hits:
							if h is Dictionary:
								_check_hit_targets(h, where)
					if e.has("hit") and not e["hit"] is Dictionary:
						_err(where + ": hit must be a mapping (hit_frame fields)")
					if e.has("hits") and not (e["hits"] is Array and (e["hits"] as Array).all(func(h): return h is Dictionary)):
						_err(where + ": hits must be a list of hit mappings")

					if e.has("gap_ticks") and not e["gap_ticks"] is int:
						_err(where + ": gap_ticks must be an integer")
					if e.has("fx") and not (e["fx"] is Array and (e["fx"] as Array).all(func(f): return f is Dictionary and (f.has("fx") or f.has("type")))):
						_err(where + ": fx must be a list of {at, fx: <preset>} or {at, type: <vfx type>, ...}")
				"aim":
					if e.has("share") and not (float(e["share"]) >= 0.0 and float(e["share"]) <= 1.0):
						_err(where + ": share must be in 0..1")
					if e.has("way") and not (float(e["way"]) >= 0.0 and float(e["way"]) <= 1.0):
						_err(where + ": way must be in 0..1")
					for part in ["clear", "above"]:
						if e.has(part) and not (float(e[part]) >= 0.0 and float(e[part]) <= 1.0):
							_err(where + ": %s must be in 0..1" % part)
				"face":
					if not ((e.has("eye_glow") or e.has("shade") or e.has("turn_head") or e.has("watch")) and not e.has("expression")) and not EXPRESSIONS.has(str(e.get("expression", ""))) and not faces.has(str(e.get("expression", ""))):
						_err(where + ": unknown expression '%s'" % e.get("expression"))
				"camera":
					_check_camera(e,where)
				"vfx":
					var vt := str(e.get("type", ""))
					if e.has("gesture_radius"):
						var radius = e["gesture_radius"]
						if vt != "hit_spark" or not e.has("spiral_turns") or e.get("at") not in ["caster.leftHand", "caster.rightHand"] or not (radius is float or radius is int) or not is_finite(float(radius)) or radius <= 0 or radius > 0.6:
							_err(where + ": gesture_radius requires a hand-launched spiral and radius in (0, 0.6] metres")
					if vt == "hit_spark" and e.has("spiral_turns"):
						var turns = e["spiral_turns"]
						if not (turns is float or turns is int) or not is_finite(float(turns)) or absf(turns) > 3.0 or turns == 0:
							_err(where + ": spiral_turns must be nonzero and within three turns")
						if not LuminaHitSpark.GLYPHS.has(e.get("style", "")) or not e.has("to") or e.has("arc") or e.get("follow", false):
							_err(where + ": a spiral requires a travelling glyph without arc or follow")
					if vt in ["hit_spark", "vfx_burst"] and not e.get("follow", false) is bool:
						_err(where + ": follow must be boolean")
					if vt in ["hit_spark", "vfx_burst", "hit_impact", "flipbook", "decal", "effekseer"]:
						var anchor := str(e.get("at", "target.chest"))
						var part := anchor.get_slice(".", 1) if anchor.contains(".") else anchor
						if part.begins_with("attachment:") and not LuminaTypes.ATTACHMENT_SLOTS.has(part.substr(11)):
							_err(where + ": unknown attachment anchor")
						if part.begins_with("socket:") and part.substr(7).trim_prefix("other_") not in ["primary_grip","secondary_grip","blade_base","blade_tip"]:
							_err(where + ": unknown socket anchor")
					# known types, or any lower-case label: a type the host registers (LuminaVfxTypes)
					if not VFX_TYPES.has(vt) and LuminaFxLibrary.track_of(vt) != "vfx":
						_err(where + ": unknown vfx type '%s'" % e["type"])
					elif vt == "effekseer" and str(e.get("effect", "")) == "":
						_err(where + ": an effekseer layer needs an effect (a .efkefc path)")
				"events":
					if not EVENT_TYPES.has(str(e.get("type", ""))):
						_err(where + ": unknown event type '%s'" % e["type"])
					elif str(e.get("type")) == "sfx_loop":
						var owner: Variant = e.get("actor", "caster")
						if not owner is String or (owner not in ["caster","target"] and SLOT_RE.search(owner) == null):
							_err(where + ": invalid sfx_loop actor")
						if not e.get("cue") is String or e.cue.strip_edges().is_empty():
							_err(where + ": sfx_loop needs a cue")
						if not e.get("duration_ticks") is int or e.duration_ticks <= 0:
							_err(where + ": sfx_loop needs positive duration_ticks")
					elif str(e.get("type")) == "hit_frame":
						_check_hit_targets(e, where)
				"projectiles":
					_validate_projectile(e, where)
				"aoe_sigils":
					_validate_aoe_sigil(e, where)


## A `projectiles:` entry fires one cel-shaded ink-outlined projectile per target slot
## from the caster's hand/weapon socket; `travel_ticks` is the exact arrival-tick offset, and the
## impact fires the authored `hit_reaction` on the target(s).
func _validate_projectile(e: Dictionary, where: String) -> void:
	if not PROJECTILE_KINDS.has(str(e.get("kind", "bolt"))):
		_err("%s: unknown projectile kind '%s'" % [where, e.get("kind")])
	if e.has("travel_ticks"):
		var tt: Variant = e.get("travel_ticks")
		if not (tt is int and int(tt) >= 1 and int(tt) <= 240):
			_err("%s: travel_ticks must be an integer in 1..240" % where)
	if e.has("target"):
		var tg: Variant = e.get("target")
		if not (tg is String and (["caster", "target"].has(str(tg)) or SLOT_RE.search(str(tg)) != null)):
			_err("%s: target must be caster, target or a formation slot" % where)
	if e.has("target_slots"):
		var slots := e.get("target_slots") as Array
		if slots.is_empty():
			_err("%s: target_slots must not be empty" % where)
		for s in slots:
			if not (s is String and SLOT_RE.search(str(s)) != null):
				_err("%s: target_slots entries must be formation slots" % where)
	if not e.has("target") and not e.has("target_slots"):
		_err("%s: needs a target or target_slots" % where)
	if e.has("hit_reaction") and not REACTIONS.has(str(e.get("hit_reaction"))):
		_err("%s: unknown hit_reaction '%s'" % [where, e.get("hit_reaction")])
	if e.has("scale"):
		var sc: Variant = e.get("scale")
		if not (sc is float or sc is int) or float(sc) <= 0.0:
			_err("%s: scale must be a positive number" % where)


## An `aoe_sigils:` entry drops a ground magic circle + vertical cel energy pillars under
## every slot in `target_slots`; on `hit_tick` all of them react synchronously (multi-target hit).
func _validate_aoe_sigil(e: Dictionary, where: String) -> void:
	if e.has("sustain_ticks") and (not e["sustain_ticks"] is int or e["sustain_ticks"] < 1):
		_err(where + ": sustain_ticks must be a positive integer")
	for option in ["sunbeam", "lock_on_hit", "default_impact"]:
		if e.has(option) and not e[option] is bool:
			_err(where + ": " + option + " must be boolean")
	if not e.has("target_slots"):
		_err("%s: aoe_sigils entry needs target_slots" % where)
	else:
		var slots := e.get("target_slots") as Array
		if slots.is_empty():
			_err("%s: target_slots must not be empty" % where)
		for s in slots:
			if not (s is String and SLOT_RE.search(str(s)) != null):
				_err("%s: target_slots entries must be formation slots" % where)
	if e.has("hit_tick"):
		var ht: Variant = e.get("hit_tick")
		if not (ht is int and int(ht) >= 0):
			_err("%s: hit_tick must be a non-negative integer" % where)
	if e.has("reaction") and not REACTIONS.has(str(e.get("reaction"))):
		_err("%s: unknown reaction '%s'" % [where, e.get("reaction")])
	if e.has("ko_slots"):
		var ko := e.get("ko_slots") as Array
		var declared: Array = e.get("target_slots", [])
		for s in ko:
			if not (s is String and SLOT_RE.search(str(s)) != null):
				_err("%s: ko_slots entries must be formation slots" % where)
			elif not declared.has(s):
				_err("%s: ko_slots must be a subset of target_slots" % where)
	for k in ["radius", "pillar_height", "duration"]:
		if e.has(k):
			var v: Variant = e.get(k)
			if not (v is float or v is int) or float(v) <= 0.0:
				_err("%s: %s must be a positive number" % [where, k])


## The optional top-level `approach` / `return` blocks: {actor, ticks, arc, gap, afterimage,
## dust, spark}. `actor` defaults to the caster; every field is optional, so existing 1v1 YAMLs
## (which carry no blocks at all) keep their exact behaviour.
func _validate_approach_block(block: Dictionary, label: String) -> void:
	if block.is_empty():
		return
	for key in block:
		match key:
			"actors":
				if label != "return" or block.has("actor"):
					_err("return: actors replaces actor")
				_check_slot_list(block[key], "return.actors")
			"reset_root":
				if label != "return" or not block[key] is bool:
					_err("reset_root must be boolean and only applies to return")
			"actor":
				var a := str(block.get("actor"))
				if not (["caster", "target"].has(a) or SLOT_RE.search(a) != null):
					_err("%s: actor must be caster, target or a formation slot" % label)
			"toward":
				var tw := str(block.get("toward"))
				if not (["caster", "target"].has(tw) or SLOT_RE.search(tw) != null):
					_err("%s: toward must be caster, target or a formation slot" % label)
			"ticks":
				var tk: Variant = block.get("ticks")
				if not (tk is int and int(tk) >= 1 and int(tk) <= 120):
					_err("%s: ticks must be an integer in 1..120" % label)
			"arc":
				var arc: Variant = block.get("arc")
				if not (arc is float or arc is int) or float(arc) < 0.0 or float(arc) > 1.0:
					_err("%s: arc must be in 0..1" % label)
			"clearance_slot":
				if label != "approach" or str(block.get("gap", "")) != "move" or not LuminaTypes.ATTACHMENT_SLOTS.has(block[key]):
					_err(label + ": clearance_slot requires an attachment slot and approach gap: move")
			"gap":
				var gap: Variant = block.get("gap")
				if str(gap) != "move" and (not (gap is float or gap is int) or float(gap) <= 0.0):
					_err("%s: gap must be a positive number or \"move\" (the first move's reach)" % label)
			"afterimage", "dust", "spark":
				if not (block.get(key) is bool):
					_err("%s: %s must be a boolean" % [label, key])
			_:
				_err("%s: unknown field '%s'" % [label, key])


## The signal trace a correct run must produce: [{tick, signal, key}] sorted like the Python
## compiler's `expected_events`.
func expected_events() -> Array:
	var out := []
	var sig_of := {"hit_frame": "hit_frame", "sfx_cue": "sfx_cue", "vfx_event": "vfx_event", "projectile_spawn": "projectile_spawned"}
	for e in track("events"):
		if e.type == "sfx_loop":
			continue
		var key: Variant = e.get("id", e.get("cue", e.get("name", e.get("projectile_id", ""))))
		if e.type == "hit_frame" and not e.has("target") and e.has("target_slots"):
			for slot in e.target_slots:
				out.append({"tick": int(e.t), "signal":"hit_frame", "key":"%s_%s" % [key,slot]})
			continue
		out.append({"tick": int(e["t"]), "signal": sig_of[str(e["type"])], "key": str(key)})
	for e in track("vfx"):
		if str(e.get("type")) == "vfx_burst":
			out.append({"tick": int(e["t"]), "signal": "vfx_event", "key": str(e["name"])})
	# A projectile emits projectile_spawned on its launch tick and hit_frame on the exact
	# arrival tick (one hit_frame per target slot, suffixed with the slot for multi-target volleys)
	for e in track("projectiles"):
		var pid := str(e.get("id", "proj_%s_%d" % [str(e.get("actor", "caster")), int(e["t"])]))
		out.append({"tick": int(e["t"]), "signal": "projectile_spawned", "key": pid})
		var arrive := int(e["t"]) + int(e.get("travel_ticks", 16))
		if e.has("target_slots"):
			for s in e.get("target_slots", []):
				out.append({"tick": arrive, "signal": "hit_frame", "key": "%s_%s" % [pid, str(s)]})
		else:
			out.append({"tick": arrive, "signal": "hit_frame", "key": pid})
	# An AoE sigil emits vfx_event when the circle ignites and one hit_frame per target
	# slot on the shared hit tick (synchronized multi-target reaction)
	for e in track("aoe_sigils"):
		var sid := str(e.get("id", "sigil_%d" % int(e["t"])))
		out.append({"tick": int(e["t"]), "signal": "vfx_event", "key": sid})
		var hit := int(e["t"]) + int(e.get("hit_tick", 14))
		for s in e.get("target_slots", []):
			out.append({"tick": hit, "signal": "hit_frame", "key": "%s_%s" % [sid, str(s)]})
	out.append({"tick": duration_ticks, "signal": "action_completed", "key": id})
	out.sort_custom(func(a, b):
		if a["tick"] != b["tick"]:
			return a["tick"] < b["tick"]
		if a["signal"] != b["signal"]:
			return a["signal"] < b["signal"]
		return a["key"] < b["key"])
	return out


func _check_camera(e: Dictionary, where: String) -> void:
	if not e.get("clear_foreground",false) is bool:
		_err(where + ": clear_foreground must be boolean")
	if not e.get("isolate_duel",false) is bool:
		_err(where + ": isolate_duel must be boolean")
	if e.has("frame_actor") and not (["caster", "target"].has(e.frame_actor) or SLOT_RE.search(str(e.frame_actor)) != null):
		_err(where + ": frame_actor must be caster, target or a slot")
	if not e.get("frame_blade",false) is bool:
		_err(where + ": frame_blade must be boolean")
	if e.has("space") and not CAMERA_SPACES.has(str(e["space"])):
		_err(where + ": unknown camera space '%s'" % e["space"])
	for endpoint in ["eye", "aim"]:
		if e.get("space") == "viewpoint" or e.has(endpoint):
			var v = e.get(endpoint)
			if not (v is Array and v.size() == 3 and v.all(func(x): return (x is float or x is int) and is_finite(float(x)))):
				_err(where + ": invalid camera " + endpoint)
		var anchor = e.get(endpoint + "_slot")
		if anchor != null and anchor not in ["caster","target"] and not (anchor is String and SLOT_RE.search(str(anchor)) != null):
			_err(where + ": invalid camera anchor")
	if e.has("eye") and e.has("aim") and e.eye == e.aim and e.get("eye_slot") == e.get("aim_slot"):
		_err(where + ": coincident camera endpoints")

func _check_slot_list(slots: Variant, where: String) -> void:
	if not slots is Array or slots.is_empty():
		_err(where + ": expected nonempty slot list")
		return
	var seen := {}
	for slot in slots:
		if not slot is String or SLOT_RE.search(slot) == null or seen.has(slot):
			_err(where + ": expected distinct formation slots")
			return
		seen[slot] = true


func _check_hit_targets(hit: Dictionary, where: String) -> void:
	for key in ["source","target"]:
		if hit.has(key) and not (hit[key] is String and (hit[key] in ["caster","target"] or SLOT_RE.search(hit[key]) != null)):
			_err(where + ": invalid hit " + key)
	if hit.has("target_reaction") and not REACTIONS.has(str(hit.target_reaction)):
		_err(where + ": unknown target_reaction")
	if hit.has("target_slots"):
		_check_slot_list(hit.target_slots, where + ".target_slots")


## True when the first picture is a shot of its own and not the view of the whole field.
func opens_on_cut() -> bool:
	for e in track("camera"):
		if int(e.get("t", 0)) <= 0 and str(e.get("space", "")) == "viewpoint":
			return true
	return false
