# SPDX-License-Identifier: MPL-2.0
class_name LuminaFormationPreset
extends RefCounted
## Data-driven battle formations. A preset is plain data — per-slot stage offsets plus
## the neutral camera framing that suits the roster — so a host game can ship its own formations
## without touching the engine. `LuminaStage.set_formation_preset()` accepts a built-in name,
## a Dictionary, or the path of a YAML file with the same shape.
##
## Slot geometry (per side; the stage mirrors X for the right team and keeps 3/4 camera-open
## facing): each slot stores
##   x — extra metres away from the battle centre line, beyond `LuminaStage.slot_spacing`;
##   z — metres of camera-plane depth (+Z toward the neutral camera = lower on screen,
##       -Z deeper into the stage = higher on screen under an elevated camera);
##   scale (optional) — spawn scale multiplier for that slot (e.g. a boss).
##
## Camera: the default `neutral_25d` framing used when a choreography does not author its own
## camera track (pitch_deg < 0 elevates the camera and looks down onto the lane).
##
## backdrop (optional): {horizon_frame_frac: 0..0.5} — where the painted theme horizon should
## land as a fraction of the frame height from the top under this preset's neutral camera; the
## stage re-places the theme layers and cuts the floor just before the nearest card.
##
## focus_on_play: when true, `LuminaStage.play_choreography()` smoothly focuses the camera on
## the active caster + target for the duration of the skill, then glides back to neutral.
##
## Built-in presets keep 100 % backwards compatibility: `duel_1v1` reproduces the original
## 1v1 spacing (and the stagger for indices 1..3) byte-for-byte, so every choreography
## authored before formations existed runs unchanged.

## A formation slot name: `left_N` / `right_N` with 0..99 (kept as a function, not a RegEx const,
## so the script stays a valid constant expression set).
static func is_slot_name(s: String) -> bool:
	var i := s.find("_")
	if i <= 0:
		return false
	var side := s.substr(0, i)
	if side != "left" and side != "right":
		return false
	var num := s.substr(i + 1)
	if num.is_empty() or num.length() > 2:
		return false
	for c in num:
		if c < "0" or c > "9":
			return false
	return true

## stagger, kept as the fallback for slots a custom preset does not define.
const LEGACY_STAGGER := [Vector3(0.0, 0.0, 0.0), Vector3(0.7, 0.0, -0.7),
	Vector3(0.7, 0.0, 0.55), Vector3(1.5, 0.0, -1.3)]

## The original camera defaults (Telephoto 2.5D side view).
const LEGACY_CAMERA := {"pitch_deg": 0.0, "distance": 8.0, "height": 1.15, "fov": 22.0, "z_flatten": 0.5}

## The 4v4 diamond: each team forms a wide diamond — front vanguard nearest the
## centre line at mid depth, top-mid pushed deep into -Z (reads higher on screen), bottom-mid
## forward into +Z (reads lower), and the back anchor furthest out on X framed in the open gap
## between the two mid slots, so all eight fighters get clean, unobstructed silhouettes. The
## elevated -19 deg camera tightens the framing to ~32-38 % of frame height per fighter.
const E7_DIAMOND_SLOTS := {
	"left_0": {"x": 0.15, "z": 0.10}, "right_0": {"x": 0.15, "z": 0.10},
	"left_1": {"x": 1.05, "z": -1.25}, "right_1": {"x": 1.05, "z": -1.25},
	"left_2": {"x": 1.05, "z": 1.15}, "right_2": {"x": 1.05, "z": 1.15},
	"left_3": {"x": 2.05, "z": -0.15}, "right_3": {"x": 2.05, "z": -0.15},
}

const PRESETS := {
	"duel_1v1": {
		"display_name": "Duel 1v1",
		"description": "Classic 1v1 neutral spacing (byte-identical to the original choreography era).",
		"slots": {
			"left_0": {"x": 0.0, "z": 0.0}, "right_0": {"x": 0.0, "z": 0.0},
			"left_1": {"x": 0.7, "z": -0.7}, "right_1": {"x": 0.7, "z": -0.7},
			"left_2": {"x": 0.7, "z": 0.55}, "right_2": {"x": 0.7, "z": 0.55},
			"left_3": {"x": 1.5, "z": -1.3}, "right_3": {"x": 1.5, "z": -1.3},
		},
		"camera": LEGACY_CAMERA,
		"focus_on_play": false,
	},
	"diamond_4v4": {
		"display_name": "Diamond 4v4",
		"description": "Wide 2.5D diamond per side under an elevated camera; all 8 silhouettes read.",
		"slots": E7_DIAMOND_SLOTS,
		"camera": {"pitch_deg": -19.0, "distance": 10.9, "height": 1.0, "fov": 23.0, "z_flatten": 0.32},
		"backdrop": {"horizon_frame_frac": 0.24},
		"stance_open_deg": 42.0,
		"focus_on_play": true,
	},
	"boss_4v1": {
		"display_name": "Boss 4v1",
		"description": "Four-unit diamond on the left facing one large centre-right boss slot.",
		"slots": {
			"left_0": {"x": 0.15, "z": 0.10},
			"left_1": {"x": 1.05, "z": -1.25},
			"left_2": {"x": 1.05, "z": 1.15},
			"left_3": {"x": 2.05, "z": -0.15},
			"right_0": {"x": 0.55, "z": 0.0, "scale": 1.7},
		},
		"camera": {"pitch_deg": -16.0, "distance": 10.8, "height": 1.05, "fov": 23.0, "z_flatten": 0.32},
		"backdrop": {"horizon_frame_frac": 0.24},
		"stance_open_deg": 42.0,
		"focus_on_play": false,
	},
}


## Resolve any host input into a normalised preset Dictionary:
## * String  — a built-in preset name, or the path of a YAML file (same shape as PRESETS values);
## * Dictionary — a custom formation definition (validated like a built-in).
## Returns {} (and reports) when the input cannot be used.
static func parse(value: Variant) -> Dictionary:
	if value is String:
		var s := str(value)
		if PRESETS.has(s):
			return normalize(PRESETS[s], s)
		if s.get_extension().to_lower() in ["yaml", "yml"] and FileAccess.file_exists(s):
			var th: Variant = LuminaYamlParser.parse_file(s)
			if th is Dictionary:
				return normalize(th as Dictionary, s.get_file())
			push_error("LuminaFormationPreset: %s could not be parsed" % s)
			return {}
		push_error("LuminaFormationPreset: unknown formation '%s' (built-ins: %s)" % [s, ", ".join(PRESETS.keys())])
		return {}
	if value is Dictionary:
		return normalize(value as Dictionary, str((value as Dictionary).get("display_name", "custom")))
	push_error("LuminaFormationPreset: a formation must be a preset name, a Dictionary or a YAML path")
	return {}


## Validate + fill in defaults. Returns {} on any structural problem.
static func normalize(p: Dictionary, where := "preset") -> Dictionary:
	var out := p.duplicate(true)
	var slots: Variant = out.get("slots")
	if not slots is Dictionary or (slots as Dictionary).is_empty():
		push_error("LuminaFormationPreset %s: 'slots' must be a non-empty mapping" % where)
		return {}
	for k in slots:
		if not is_slot_name(str(k)):
			push_error("LuminaFormationPreset %s: slot '%s' is not left_N / right_N" % [where, k])
			return {}
		var s: Variant = (slots as Dictionary)[k]
		if not s is Dictionary:
			push_error("LuminaFormationPreset %s: slot '%s' must be a mapping" % [where, k])
			return {}
		for f in ["x", "z"]:
			if s.has(f) and not (s[f] is float or s[f] is int):
				push_error("LuminaFormationPreset %s: slot '%s' field '%s' must be a number" % [where, k, f])
				return {}
		if s.has("scale") and not (s["scale"] is float or s["scale"] is int) or (s.has("scale") and float(s["scale"]) <= 0.0):
			push_error("LuminaFormationPreset %s: slot '%s' scale must be a positive number" % [where, k])
			return {}
	var cam: Variant = out.get("camera", {})
	if not cam is Dictionary:
		push_error("LuminaFormationPreset %s: 'camera' must be a mapping" % where)
		return {}
	for f in ["pitch_deg", "distance", "height", "fov", "z_flatten"]:
		if cam.has(f) and not (cam[f] is float or cam[f] is int):
			push_error("LuminaFormationPreset %s: camera '%s' must be a number" % [where, f])
			return {}
	if cam.has("distance") and float(cam["distance"]) <= 0.0:
		push_error("LuminaFormationPreset %s: camera distance must be positive" % where)
		return {}
	if out.has("backdrop"):
		var b: Variant = out["backdrop"]
		if not b is Dictionary:
			push_error("LuminaFormationPreset %s: 'backdrop' must be a mapping" % where)
			return {}
		var bd := b as Dictionary
		for k in bd:
			if str(k) != "horizon_frame_frac":
				push_error("LuminaFormationPreset %s: backdrop has unknown field '%s'" % [where, k])
				return {}
		if not bd.has("horizon_frame_frac") or not (bd["horizon_frame_frac"] is float or bd["horizon_frame_frac"] is int):
			push_error("LuminaFormationPreset %s: backdrop horizon_frame_frac must be a number" % where)
			return {}
		var frac := float(bd["horizon_frame_frac"])
		if is_nan(frac) or frac <= 0.0 or frac > 0.5:
			push_error("LuminaFormationPreset %s: backdrop horizon_frame_frac must be in (0, 0.5]" % where)
			return {}
	if out.has("stance_open_deg") and not (out["stance_open_deg"] is float or out["stance_open_deg"] is int):
		push_error("LuminaFormationPreset %s: stance_open_deg must be a number" % where)
		return {}
	out["display_name"] = str(out.get("display_name", where))
	return out


## The (x, z) offset of `slot` under preset `p`: the preset's own value when defined, otherwise
## the older stagger for the slot's index (so custom formations only need the slots
## they care about).
static func slot_offset(p: Dictionary, slot: String) -> Vector3:
	var slots: Dictionary = p.get("slots", {})
	if slots.has(slot):
		var s: Dictionary = slots[slot]
		return Vector3(float(s.get("x", 0.0)), 0.0, float(s.get("z", 0.0)))
	var i := clampi(LuminaTypes.slot_index(slot), 0, LEGACY_STAGGER.size() - 1)
	return LEGACY_STAGGER[i]


## The spawn scale multiplier a preset assigns to `slot` (1.0 when none).
static func slot_scale(p: Dictionary, slot: String) -> float:
	var slots: Dictionary = p.get("slots", {})
	if slots.has(slot):
		return maxf(float((slots[slot] as Dictionary).get("scale", 1.0)), 0.01)
	return 1.0


## The backdrop horizon frame fraction of preset `p`, or -1.0 when it has no backdrop.
static func backdrop_frac(p: Dictionary) -> float:
	var b: Variant = p.get("backdrop")
	if b is Dictionary:
		return float((b as Dictionary).get("horizon_frame_frac", -1.0))
	return -1.0