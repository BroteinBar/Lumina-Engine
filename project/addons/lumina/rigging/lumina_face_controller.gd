# SPDX-License-Identifier: MPL-2.0
class_name LuminaFaceController
extends RefCounted
## VRM expressions, deterministic auto-blink and eye look-at for one actor.
##
## Expression changes blend linearly over `blend_ticks`. Blinking is a fixed 8-tick shape on a
## per-actor phase derived from the slot name, so two runs blink on the same ticks. Look-at drives
## the eye bones when the VRM uses bone look-at, or the lookLeft/Right/Up/Down expressions when it
## uses expression look-at (Seed-san does).

## Besides the ready-made expressions every part of the face can be mixed by itself: `brow.angry`, `eye.joy`, `mouth.fun`,
## `teeth.fung1` and so on, with `.left` or `.right` for one side only. Which there are comes from the head (`parts()`). An expression
## of one's own is a mix of them: {"mouth.joy.right": 0.7, "eye.angry": 0.6, "brow.angry": 0.5}, given to `set_expression_mix`, or named
## under `faces` in a skill or a look file and then used like any other expression.

const PART_KINDS := {"BRW": "brow", "EYE": "eye", "MTH": "mouth", "HA": "teeth"}

const BLINK_PERIOD := 197
const BLINK_SHAPE := [0.35, 0.7, 1.0, 1.0, 0.75, 0.5, 0.25, 0.0]
const LOOK_RANGE_DEG := Vector2(28.0, 18.0)
## How far the eyeballs turn at most: sideways and up or down. More, and in narrow drawn eyes the iris goes into the corner or
## under a lid. They near these limits softly, so a look keeps following its target.
const EYE_LIMIT_DEG := Vector2(8.0, 4.0)
## Upward they turn less: with the chin down a fighter looks at the enemy from under the brows, and in a narrow eye the whole iris
## would go under the upper lid and leave only white.
const EYE_LIMIT_UP_DEG := 1.0

var actor: LuminaActor
var blink_mode := "auto"
var look_mode := "forward"
var current_expression := "neutral"

var _binds := {}         # expression -> Array of [MeshInstance3D, blend index, weight]
var _closed_binds := {}  # optional mouth and brow components during eye closure
var _flags := {}
var _uv_binds := {}
var _weights := {}       # expression -> current weight
var _from := {}
var _to := {}
var _blend_ticks := 1
var _blend_t := 0
var _phase := 0
var _look_type := "bone"
var _touched: Array = []
var _touched_on: Array[MeshInstance3D] = []
var _missing: Array = []
var _shown := []             # what the face shows was mixed from this
var _eyes_turn := false
var _mixed := false          # an expression of one's own may go past what the head's maker thought was enough


func setup(a: LuminaActor, rig: Dictionary) -> void:
	actor = a
	_flags = rig.get("expression_flags", {})
	_uv_binds = rig.get("expression_uv_binds", {})
	_look_type = str((rig.get("look_at", {}) as Dictionary).get("type", "bone"))
	var by_name := {}
	for mi in a.meshes:
		by_name[str(mi.name)] = mi
	var exprs: Dictionary = rig.get("expressions", {})
	for name in exprs:
		var list := []
		for bnd in exprs[name]:
			var mi: MeshInstance3D = by_name.get(str(bnd.get("mesh")))
			if mi == null:
				continue
			var idx := mi.find_blend_shape_by_name(StringName(str(bnd.get("morph"))))
			if idx < 0:
				continue
			list.append([mi, idx, float(bnd.get("weight", 1.0))])
			if not _touched.has([mi, idx]):
				_touched.append([mi, idx])
		_binds[name] = list
		# Customized VRoid heads have separate expression components. When the
		# blink closes the lids, remove duplicate eye motion from full-face poses.
		if rig.get("parts", {}).has("face_shape") and list.size() == 1:
			var mesh: MeshInstance3D = list[0][0]
			var full := str(mesh.mesh.get_blend_shape_name(int(list[0][1])))
			if "_ALL_" in full:
				var components := []
				for part in ["_BRW_", "_MTH_"]:
					var index := mesh.find_blend_shape_by_name(full.replace("_ALL_", part))
					if index >= 0:
						components.append([mesh, index, list[0][2]])
				if components.size() == 2:
					_closed_binds[name] = components
					for item in components:
						if not _touched.has([mesh, item[1]]):
							_touched.append([mesh, item[1]])
	_find_parts(a)
	for pair in _touched:
		if not _touched_on.has(pair[0]):
			_touched_on.append(pair[0])
	_eyes_turn = _look_type != "expression" and (a.has_bone("leftEye") or a.has_bone("rightEye"))
	reset()


## The parts of this head that can be mixed, from the names of its shapes.
func _find_parts(a: LuminaActor) -> void:
	var form := RegEx.create_from_string("Fcl_(BRW|EYE|MTH|HA)_(\\w+?)(_L|_R)?$")
	for mi in a.meshes:
		if mi.mesh == null:
			continue
		for i in mi.mesh.get_blend_shape_count():
			var m := form.search(str(mi.mesh.get_blend_shape_name(i)))
			if m == null:
				continue
			var name: String = PART_KINDS[m.get_string(1)] + "." + m.get_string(2).to_lower() + {"": "", "_L": ".left", "_R": ".right"}[m.get_string(3)]
			if not _binds.has(name):
				_binds[name] = []
			_binds[name].append([mi, i, 1.0])
			if not _touched.has([mi, i]):
				_touched.append([mi, i])


func parts() -> PackedStringArray:
	var out := PackedStringArray()
	for name in _binds:
		if "." in name:
			out.append(name)
	out.sort()
	return out


func reset() -> void:
	_shown = []
	_weights = {"neutral": 1.0}
	_from = _weights.duplicate()
	_to = _weights.duplicate()
	_blend_ticks = 1
	_blend_t = 1
	blink_mode = "auto"
	look_mode = "forward"
	current_expression = "neutral"
	_phase = LuminaTypes.stable_hash(str(actor.slot) + actor.character_id) % BLINK_PERIOD if actor != null else 0


func has_expression(name: String) -> bool:
	return not (_binds.get(name, []) as Array).is_empty()


func set_expression(name: String, weight := 1.0, blend_ticks := 4) -> void:
	_from = _evaluate()
	_to = {name: clampf(weight, 0.0, 1.0)}
	if name != "neutral" and weight < 1.0:
		_to["neutral"] = 1.0 - weight
	_blend_ticks = maxi(1, blend_ticks)
	_blend_t = 0
	current_expression = name


## Mix a speech vowel and an emotion using independent, clamped weights.
func set_expression_mix(weights: Dictionary, blend_ticks := 4) -> void:
	_from = _evaluate()
	_to = {}
	for name in weights:
		var side := str(name).get_extension()
		if not has_expression(name) and side in ["left", "right"] and has_expression(str(name).get_basename()):
			# a head compiled without `face_sides`: half as much of the whole part
			var whole := str(name).get_basename()
			_to[whole] = clampf(float(_to.get(whole, 0.0)) + 0.5 * float(weights[name]), 0.0, 1.6)
			continue
		if has_expression(name):
			_to[name] = clampf(float(weights[name]), 0.0, 1.6)
		elif not name in _missing:
			_missing.append(name)
			push_warning("LuminaFaceController: %s has no '%s'; it has %s" % [actor.character_id, name, ", ".join(parts())])
	if _to.is_empty():
		_to["neutral"] = 1.0
	_blend_ticks = maxi(1, blend_ticks)
	_blend_t = 0
	current_expression = str(_to.keys()[0])


func set_state(entry: Dictionary, own := {}) -> void:
	if own.has(str(entry.get("expression", ""))):
		var mix := {}
		for part in own[entry["expression"]]:
			mix[part] = float(own[entry["expression"]][part]) * float(entry.get("weight", 1.0))
		set_expression_mix(mix, int(entry.get("blend_ticks", 4)))
		_mixed = true
		current_expression = str(entry["expression"])
	elif entry.has("expression"):
		_mixed = false
		set_expression(str(entry["expression"]), float(entry.get("weight", 1.0)), int(entry.get("blend_ticks", 4)))
	if entry.has("look_at"):
		look_mode = str(entry["look_at"])
	if entry.has("blink"):
		blink_mode = str(entry["blink"])


func _evaluate() -> Dictionary:
	var t := clampf(float(_blend_t) / float(_blend_ticks), 0.0, 1.0)
	var out := {}
	for k in _from:
		out[k] = float(_from[k]) * (1.0 - t)
	for k in _to:
		out[k] = float(out.get(k, 0.0)) + float(_to[k]) * t
	return out


func blink_weight(tick: int) -> float:
	if blink_mode != "auto":
		return 0.0
	var local := (tick + _phase) % BLINK_PERIOD
	return BLINK_SHAPE[local] if local < BLINK_SHAPE.size() else 0.0


## Advance one tick. `look_target` is a world position (NAN components = look straight ahead).
func step(tick: int, look_target: Vector3) -> void:
	_blend_t = mini(_blend_t + 1, _blend_ticks)
	_weights = _evaluate()
	var blink := blink_weight(tick)
	var look := _look_angles(look_target)
	if _eyes_turn:
		var q := Quaternion.from_euler(Vector3(-deg_to_rad((EYE_LIMIT_UP_DEG if look.y > 0.0 else EYE_LIMIT_DEG.y) * tanh(look.y / 12.0)),
			deg_to_rad(EYE_LIMIT_DEG.x * tanh(look.x / 16.0)), 0.0))
		actor.set_normalized_rotation("leftEye", q)
		actor.set_normalized_rotation("rightEye", q)
	var now := [_weights, blink, Vector2.ZERO if _eyes_turn else look, _mixed]
	for mi in _touched_on:
		now.append(mi.mesh)                                  # another mesh begins with an empty face
	if now == _shown:                                    # most of the time a face stands still
		return
	_shown = now
	var values := {}
	for pair in _touched:
		values[pair] = 0.0
	for name in _weights:
		var w := float(_weights[name])
		var flag := str((_flags.get(name, {}) as Dictionary).get("override_blink", "none"))
		if flag == "block":
			blink *= 1.0 - w
		elif flag == "blend":
			blink *= 1.0 - 0.5 * w
	var closure := clampf(blink + float(_weights.get("blink", 0.0)), 0.0, 1.0)
	for name in _weights:
		var weight := float(_weights[name])
		if closure > 0.0 and _closed_binds.has(name):
			for bind in _closed_binds[name]:
				var pair := [bind[0], bind[1]]
				values[pair] = float(values.get(pair, 0.0)) + weight * closure * float(bind[2])
			weight *= 1.0 - closure
		elif name.begins_with("eye."):                       # a closed lid is closed, whatever the eye was doing
			weight *= 1.0 - closure
		_accumulate(values, name, weight)
	_accumulate(values, "blink", blink)
	if not _eyes_turn:
		_accumulate(values, "lookLeft", clampf(look.x / LOOK_RANGE_DEG.x, 0.0, 1.0))
		_accumulate(values, "lookRight", clampf(-look.x / LOOK_RANGE_DEG.x, 0.0, 1.0))
		_accumulate(values, "lookUp", clampf(look.y / LOOK_RANGE_DEG.y, 0.0, 1.0))
		_accumulate(values, "lookDown", clampf(-look.y / LOOK_RANGE_DEG.y, 0.0, 1.0))
	for pair in values:
		(pair[0] as MeshInstance3D).set_blend_shape_value(pair[1], clampf(values[pair], 0.0, 1.0 if not _mixed else 1.6))
	_apply_uv_binds()


func _accumulate(values: Dictionary, name: String, w: float) -> void:
	if w <= 0.0:
		return
	for b in _binds.get(name, []):
		var key := [b[0], b[1]]
		values[key] = float(values.get(key, 0.0)) + w * float(b[2])


## (yaw, pitch) degrees of the look target in the head's normalised frame; +yaw = toward the
## character's left (+X), +pitch = up.
func _look_angles(target: Vector3) -> Vector2:
	if is_nan(target.x) or not actor.has_bone("head"):
		return Vector2.ZERO
	var head := actor.get_anchor("head")
	var b := actor.normalized_world_basis(actor.bone_index("head"))
	var local := b.inverse() * (target - head)
	if local.length_squared() < 1e-8:
		return Vector2.ZERO
	var yaw := rad_to_deg(atan2(local.x, local.z))
	var pitch := rad_to_deg(atan2(local.y, Vector2(local.x, local.z).length()))
	return Vector2(clampf(yaw, -60.0, 60.0), clampf(pitch, -45.0, 45.0))


func _apply_uv_binds() -> void:
	if _uv_binds.is_empty():
		return
	var offsets := {}
	for name in _uv_binds:
		var w := float(_weights.get(name, 0.0))
		for b in _uv_binds[name]:
			var m := actor.get_material_by_name(str(b.get("material")))
			if m == null:
				continue
			var base: Vector2 = offsets.get(m, m.get_meta("lumina_uv_offset", Vector2.ZERO))
			var off: Array = b.get("offset", [0, 0])
			offsets[m] = base + Vector2(off[0], off[1]) * w
	for m in offsets:
		(m as ShaderMaterial).set_shader_parameter("uv_offset", offsets[m])
