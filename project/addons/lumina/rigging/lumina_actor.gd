# SPDX-License-Identifier: MPL-2.0
class_name LuminaActor
extends Node3D
## One character on a LuminaStage, built from a compiled bundle.
##
## Poses are given in VRM *normalised* humanoid space: every bone's rest orientation is treated as
## identity and axes are the model's (+Y up, facing +Z, +X the character's left). A real VRM bone
## can have any rest rotation, so a normalised local rotation q for bone b (parent rest rotation P,
## rest local rotation R) is applied as  pose = P^-1 * q * P * R.  The same YAML then poses any VRM
## identically, whatever its rig conventions.

var slot: StringName = &""
var rig: Dictionary = {}
var bundle_dir := ""
var character_id := ""
var model: Node3D
var skeleton: Skeleton3D
var meshes: Array[MeshInstance3D] = []
var skin_id: StringName = &"default"
var style_preset := "clean_cel"
var face: LuminaFaceController
var springs: LuminaSpringBones
var _over_legs: Array[ShaderMaterial] = []            # what hangs over the legs: a coat, a skirt
var grip: LuminaWeaponGripIK
var weapon: Node3D = null
var weapon_bundle: Dictionary = {}
var weapon_dir := ""
## Behaviours of the held weapon's parts (a bowstring, a whip blade's chain), by declared part.
var weapon_parts: Array[LuminaWeaponPart] = []
## Squash/stretch smear 0..1 for this tick (scaled by root speed).
var smear := 0.0

var _materials: Array[ShaderMaterial] = []
var _weapon_materials: Array[ShaderMaterial] = []
var blade_heat := Vector2.ZERO
var _heat_reach := Vector2.ONE
var _heat_seconds := 0.0
var _heated := false                                   # a skill has said how hot it is in this tick
var _other_materials: Array[ShaderMaterial] = []
var _other_weapon: Node3D = null                     # the left hand's, when the weapon is a pair
## Equipped modular gear: slot -> {node (BoneAttachment3D), mesh, bundle, dir, materials, springs,
## bone, offset_pos, offset_rot_deg, scale, hidden}. Every entry snaps to a canonical bone with a
## BoneAttachment3D, so attachments track 100% of mocap and IK motion for free.
var _attachments := {}
var _attachment_materials: Array[ShaderMaterial] = []
## Last-set runtime state, re-applied to gear equipped later (hero light direction flows through
## get_lumina_materials() every tick; these three are event-driven).
var _z_flatten := 0.0
var _actor_opacity := 1.0
var _faded_out := false
var _impact_mode := 0
var _debug_view := 0
## What the materials were told last. Telling a material something costs as much as working it out, and most of it stays the same
## from tick to tick; NAN after new materials came (_tell_anew).
var _smear_told := 0.0
var _flatten_told := NAN
var _feet_told := Vector3(NAN, NAN, NAN)
var _light_told := Vector3(NAN, NAN, NAN)
var _head_materials: Array[ShaderMaterial] = []      # the ones whose shader asks where the head looks
## How much of the ink line and of the swinging is done: "high", "medium" or "low" (LuminaStage.set_quality_profile).
var outline_detail := "high"
var spring_detail := "high"
var spring_phase := 0
var _bones := {}            # VRM camelCase name ("rightUpperArm", "leftIndexProximal") -> bone index
## Generic rigs (creatures: `rig_kind: generic`) are posed by their own bone names; their body plan's
## pelvis and head are also mapped as "hips" and "head" so hip height, head shading and anything
## else that asks for those roles keeps working.
var rig_kind := "humanoid"
## The style profile this fighter's generated moves were made in (`<bundle>/moves/<move>__<style>`):
## the rig's `style` by default; a host may set another it has generated.
var style := ""
var _generic_bones := {}    # rig bone name -> bone index (generic rigs only)
var _parent_rest_q := {}    # bone index -> parent's global rest rotation (skeleton space)
var _parent_rest_inv := {}
var _pose_order: Array = []          # the humanoid bones apply_pose sets: [name, bone index, the arm's axis or null]
var _skel_q_inv := Quaternion.IDENTITY
var _rest_local_q := {}     # bone index -> rest local rotation
var _rest_global_b := {}    # bone index -> global rest basis (skeleton space)
var _skel_q := Quaternion.IDENTITY   # skeleton frame relative to the model frame
var _head_offset := Vector3.ZERO
var _base_scale := 1.0
var _prev_root := Vector3.ZERO
var _has_prev_root := false
var _constraints: Array = []   # resolved VRMC_node_constraint entries (see _apply_constraints)
const LEG_CLEAR := 0.010                                # cloth keeps this far off what the legs wear, metres
const FOOT_LOCK_REACH := 0.22                        # metres
var _foot_lock := {"left": null, "right": null}
var _ankle_height := 0.08
var _stance_origin_y := 0.0
var _stance_shifted := false
## Drop the twist part of authored upper-arm rotations (see apply_pose).
var swing_only_upper_arms := true


## Build from LuminaBundleLoader.load_character(). Returns false (and reports) on a broken bundle.
func setup(bundle: Dictionary, skin: StringName = &"default", style := "clean_cel") -> bool:
	rig = bundle.get("rig", {})
	bundle_dir = str(bundle.get("dir", ""))
	style = str(rig.get("style", ""))
	character_id = str(rig.get("character_id", ""))
	style_preset = style
	model = bundle.get("scene")
	if model == null:
		push_error("LuminaActor: bundle has no scene")
		return false
	model.name = "Model"
	add_child(model)
	_base_scale = float(rig.get("scale", 1.0))
	model.scale = Vector3.ONE * _base_scale
	if rig.get("body_plan", {}).has("model_offset_y"):
		model.position.y = float(rig.body_plan.model_offset_y)
	for n in model.find_children("*", "Skeleton3D", true, false):
		skeleton = n
		break
	if skeleton == null:
		push_error("LuminaActor: %s has no skeleton" % bundle_dir)
		return false
	for n in model.find_children("*", "MeshInstance3D", true, false):
		meshes.append(n)
	_map_bones()
	skeleton.reset_bone_poses()
	_build_materials(skin)
	face = LuminaFaceController.new()
	face.setup(self, rig)
	springs = LuminaSpringBones.new()
	springs.setup(self, rig.get("spring_chains", []))
	_over_legs = _find_leg_cloth()
	grip = LuminaWeaponGripIK.new()
	grip.setup(self)
	_resolve_constraints(rig.get("node_constraints", []))
	# rig-declared modular equipment (character.yaml `attachments:`): equip every declared slot,
	# placement overrides from the manifest win over the bundle's authored defaults
	for a in rig.get("attachments", []):
		var rel := str(a.get("bundle", ""))
		if rel == "":
			continue
		var ov := {}
		if str(a.get("bone", "")) != "":
			ov["bone"] = str(a.get("bone"))
		for k in ["offset_pos", "offset_rot_deg", "scale", "reach_extension_m"]:
			if a.has(k):
				ov[k] = a[k]
		if bool(a.get("hidden", false)):
			ov["hidden"] = true
		equip_attachment(StringName(str(a.get("slot", "chest"))), bundle_dir.path_join(rel), ov)
	if has_bone("leftFoot"):
		_ankle_height = skeleton.get_bone_global_rest(bone_index("leftFoot")).origin.y * _base_scale
	# optional silhouette clean-up (character.yaml hide_nodes): hidden meshes keep their rig
	var hidden: Array = rig.get("hidden_nodes", [])
	for mi in meshes:
		if hidden.has(str(mi.name)):
			mi.visible = false
	var fb: Dictionary = rig.get("face", {})
	_head_offset = LuminaTypes.vec3(fb.get("center_offset_from_head"), Vector3(0, 0.07, 0.02))
	return true


## Multiply this actor's overall scale on top of its bundle scale (formation presets use
## it for boss slots; call right after setup()). Keeps ankle height and shader body height in sync.
func set_scale_mult(mult: float) -> void:
	if rig.get("body_plan", {}).has("model_offset_y"):
		model.position.y *= maxf(mult, 0.01)
	_base_scale *= maxf(mult, 0.01)
	model.scale = Vector3.ONE * _base_scale
	if has_bone("leftFoot"):
		_ankle_height = skeleton.get_bone_global_rest(bone_index("leftFoot")).origin.y * _base_scale


## The actor's total scale (bundle scale x any formation-preset / host multiplier).
func scale_factor() -> float:
	return _base_scale


func _map_bones() -> void:
	var rel := model.global_transform.affine_inverse() * skeleton.global_transform if model.is_inside_tree() else skeleton.transform
	_skel_q = rel.basis.orthonormalized().get_rotation_quaternion()
	_skel_q_inv = _skel_q.inverse()
	rig_kind = str(rig.get("rig_kind", "humanoid"))
	if rig_kind == "generic":
		for idx in skeleton.get_bone_count():
			_generic_bones[skeleton.get_bone_name(idx)] = idx
		var plan: Dictionary = rig.get("body_plan", {})
		for role in ["pelvis", "head"]:
			var idx := skeleton.find_bone(str(plan.get(role, "")))
			if idx >= 0:
				_bones["hips" if role == "pelvis" else "head"] = idx
	var hb: Dictionary = rig.get("humanoid_bones", {})
	for key in hb:
		if key == "fingers":
			continue
		var idx := skeleton.find_bone(str(hb[key]))
		if idx >= 0:
			_bones[str(key).substr(0, 1).to_lower() + str(key).substr(1)] = idx
	var fingers: Dictionary = hb.get("fingers", {})
	for side in ["left", "right"]:
		var f: Dictionary = fingers.get(side, {})
		for joint in f:
			var idx := skeleton.find_bone(str(f[joint]))
			if idx >= 0:
				_bones[side + str(joint)] = idx
	for idx in skeleton.get_bone_count():
		_rest_local_q[idx] = skeleton.get_bone_rest(idx).basis.orthonormalized().get_rotation_quaternion()
		_rest_global_b[idx] = skeleton.get_bone_global_rest(idx).basis.orthonormalized()
		var parent := skeleton.get_bone_parent(idx)
		_parent_rest_q[idx] = skeleton.get_bone_global_rest(parent).basis.orthonormalized().get_rotation_quaternion() if parent >= 0 else Quaternion.IDENTITY
		_parent_rest_inv[idx] = (_parent_rest_q[idx] as Quaternion).inverse()
	for name in LuminaTypes.POSE_BONES:
		if has_bone(name):
			_pose_order.append([name, bone_index(name), Vector3(-1, 0, 0) if name == "rightUpperArm" else (Vector3(1, 0, 0) if name == "leftUpperArm" else null)])


func _build_materials(skin: StringName) -> void:
	skin_id = skin
	var by_name := {}
	for e in rig.get("materials", []):
		by_name[str(e.get("name"))] = e
	var skin_def: Dictionary = (rig.get("skins", {}) as Dictionary).get(str(skin), {})
	var made := {}
	for mi in meshes:
		var mesh := mi.mesh
		if mesh == null:
			continue
		for i in mesh.get_surface_count():
			var src := mesh.surface_get_material(i)
			var name := src.resource_name if src != null else ""
			if not made.has(name):
				var entry: Dictionary = by_name.get(name, {"name": name, "profile": "cloth"})
				var m := LuminaMaterialFactory.create_from_rig_entry(entry, bundle_dir,
					LuminaMaterialFactory.overrides_for(entry, skin_def), style_preset)
				# character surfaces get the vertical body gradient (weapons do not: their origin is
				# not the feet)
				m.set_meta("lumina_gradient", true)
				m.set_shader_parameter("body_height", 1.55 * _base_scale)
				LuminaMaterialFactory.apply_style_preset([m], style_preset)
				made[name] = m
				_materials.append(made[name])
				if str(m.get_meta("lumina_profile", "")) in ["face", "eyebrow_lash"]:
					_head_materials.append(m)
			mi.set_surface_override_material(i, made[name])
	LuminaMaterialFactory.set_actor_opacity(_materials, _actor_opacity)


# ---------------------------------------------------------------------------------- materials

var burn := 0.0
var _night: Array = [0.0]
var _eye_glow := 1.0
var _face_shade := 0.0
var recolor := {}          # the colours it burns in (LuminaRecolor); {} is fire


func get_lumina_materials() -> Array[ShaderMaterial]:
	var out: Array[ShaderMaterial] = _materials.duplicate()
	out.append_array(_weapon_materials)
	out.append_array(_attachment_materials)
	return out


func get_material_by_name(name: String) -> ShaderMaterial:
	for m in _materials:
		if m.resource_name == name:
			return m
	return null


func apply_skin(new_skin: StringName) -> bool:
	var skins: Dictionary = rig.get("skins", {})
	if not skins.has(str(new_skin)):
		push_error("LuminaActor %s: unknown skin '%s'" % [slot, new_skin])
		return false
	for m in _materials:
		var entry: Dictionary = m.get_meta("lumina_entry", {})
		LuminaMaterialFactory.apply_overrides(m, LuminaMaterialFactory.overrides_for(entry, skins[str(new_skin)]))
	LuminaMaterialFactory.apply_style_preset(_materials, style_preset)
	_apply_all_attachment_skins()
	LuminaMaterialFactory.set_actor_opacity(get_lumina_materials(), _actor_opacity)
	skin_id = new_skin
	return true


var _rim_boost := 1.0


## Multiply every material's rim strength / width (the cut-in's dramatic rim light); 1 = authored.
func set_rim_boost(k: float) -> void:
	if is_equal_approx(k, _rim_boost):
		return
	_rim_boost = k
	for m in get_lumina_materials():
		var entry: Dictionary = m.get_meta("lumina_entry", {})
		m.set_shader_parameter("rim_strength", clampf(float(entry.get("rim_strength", 0.5)) * k, 0.0, 1.0))
		m.set_shader_parameter("rim_width", float(entry.get("rim_width", 2.0)) * (1.0 + 0.4 * (k - 1.0)))


func set_style_preset(preset: String) -> void:
	style_preset = preset
	LuminaMaterialFactory.apply_style_preset(get_lumina_materials(), preset)


func set_outline_detail(detail: String) -> bool:
	if not LuminaMaterialFactory.OUTLINE_DETAILS.has(detail):
		return false
	if detail != outline_detail:
		outline_detail = detail
		_apply_outline_detail()
	return true


## The line of every piece, by the size of the piece in its rest pose. A material on several surfaces goes by the largest.
func _apply_outline_detail() -> void:
	var sizes := {}
	if outline_detail != "high":
		var hip := hip_height()
		for mi: MeshInstance3D in find_children("*", "MeshInstance3D", true, false):
			if mi.mesh == null or mi.get_surface_override_material_count() == 0:
				continue
			var facts := LuminaTypes.surface_facts(mi.mesh)
			var grown := mi.global_transform.basis.get_scale().x if mi.is_inside_tree() else 1.0
			for i in mi.get_surface_override_material_count():
				var mat := mi.get_surface_override_material(i)
				if mat != null:
					sizes[mat] = maxf(float(sizes.get(mat, 0.0)), float(facts[i]["size"]) * grown / hip)
	for m in get_lumina_materials():
		LuminaMaterialFactory.set_outline_detail(m, outline_detail, float(sizes.get(m, INF)))


## Weapon chains always swing in full: they are the attack itself.
func set_spring_detail(detail: String) -> bool:
	if not LuminaSpringBones.DETAILS.has(detail):
		return false
	if detail != spring_detail:
		spring_detail = detail
		_apply_spring_detail()
	return true


func _apply_spring_detail() -> void:
	springs.phase = spring_phase
	springs.set_detail(spring_detail, true)
	for s in _attachments:
		var sp: LuminaSpringBones = _attachments[s].get("springs")
		if sp != null:
			sp.phase = 1 - spring_phase                         # its hair on the tick on which the body has less to do
			sp.set_detail(spring_detail)


# --------------------------------------------------------------------------------------- pose

func has_bone(vrm_name: String) -> bool:
	return _bones.has(vrm_name)


func bone_index(vrm_name: String) -> int:
	return int(_bones.get(vrm_name, -1))


func rest_global_basis(idx: int) -> Basis:
	return _rest_global_b.get(idx, Basis.IDENTITY)


## Set a bone's local rotation in normalised humanoid space.
func set_normalized_rotation(vrm_name: String, q: Quaternion) -> void:
	var idx := bone_index(vrm_name)
	if idx >= 0:
		set_normalized_rotation_idx(idx, q)


func set_normalized_rotation_idx(idx: int, q: Quaternion) -> void:
	skeleton.set_bone_pose_rotation(idx, bone_rotation(idx, q))


## A rotation in normalised humanoid space as this skeleton's bone wants it.
func bone_rotation(idx: int, q: Quaternion) -> Quaternion:
	var p: Quaternion = _parent_rest_q[idx]
	var p_inv: Quaternion = _parent_rest_inv[idx]
	var rest: Quaternion = _rest_local_q[idx]
	return (p_inv * (_skel_q_inv * q * _skel_q) * p * rest).normalized()


## Apply a full humanoid pose ({vrm_name: Quaternion}); humanoid bones not listed go to rest.
##
## Upper arms keep only the *swing* of their authored rotation, not the twist about the arm's own
## axis. Choreography Euler angles pitch an arm with X, which is a pitch while the arm hangs down but
## turns into a roll of the whole limb once the arm is lifted sideways — e.g. [-140, 10, 30] lowers
## the arm only 30 degrees and then spins it 140 degrees about itself, rolling the hand and flipping
## the held blade edge-on to its own swing. The swing (where the arm points) is exactly as authored.
func apply_pose(bones: Dictionary, settle_stance := false) -> void:
	if springs != null:
		springs.pose_channels(bones)
	if _sunk:                                                # hips lowered for a wide stance (see stand_feet) come back before the next pose
		skeleton.set_bone_pose_position(bone_index("hips"), skeleton.get_bone_rest(bone_index("hips")).origin)
		_sunk = false
	if _stance_shifted:
		model.position.y = _stance_origin_y
		_stance_shifted = false
	if rig_kind == "generic":
		for name in _generic_bones:
			set_normalized_rotation_idx(_generic_bones[name], bones.get(name, Quaternion.IDENTITY))
		return
	for bone: Array in _pose_order:
		var q: Quaternion = bones.get(bone[0], Quaternion.IDENTITY)
		if swing_only_upper_arms and bone[2] != null:
			q = swing_part(q, bone[2])
		skeleton.set_bone_pose_rotation(bone[1], bone_rotation(bone[1], q))

	# Generated idle clips supply rotations without their crouch translation.
	# Lower the model until the lower ankle rests at its bind height. Measuring
	# relative to the actor preserves formation elevation and authored dash arcs.
	if settle_stance and has_bone("leftFoot") and has_bone("rightFoot"):
		var left := to_local(get_bone_world("leftFoot").origin)
		var right := to_local(get_bone_world("rightFoot").origin)
		_stance_origin_y = model.position.y
		_stance_shifted = true
		model.position.y -= maxf(0.0, minf(left.y, right.y) - _ankle_height)


## Turn the head toward a point, by `weight` of the way and never further than a body goes. What a neck cannot do, the upper back
## does first: a diver who looks ahead arches. The eyes do the rest.
## `weight` holds back the lifting alone: below 1 the brow stays lower and he looks up from under it, but the face is always in line
## with its goal, neither turned aside nor tilted.
const NECK_GOES := 70.0
const BACK_GOES := 45.0
func turn_head_to(at: Vector3, weight: float) -> void:
	if not at.is_finite() or not has_bone("neck") or not has_bone("head"):
		return
	var goal := (at - get_bone_world("head").origin).normalized()
	var across := (get_bone_world("leftUpperArm").origin - get_bone_world("rightUpperArm").origin) if has_bone("leftUpperArm") and has_bone("rightUpperArm") else global_transform.basis.x
	across = (across - goal * across.dot(goal)).normalized()
	if weight < 1.0:
		var now := normalized_world_basis(bone_index("head")).z.normalized()
		var straight := now - across * now.dot(across)
		if straight.length_squared() > 1e-4 and straight.normalized().dot(goal) > -0.99:
			goal = straight.normalized().slerp(goal, weight)
	for bone: String in ["chest", "neck", "head"]:
		var idx := bone_index(bone)
		if idx < 0:
			continue
		var to := goal
		var from := normalized_world_basis(bone_index("head")).z.normalized()
		var axis := from.cross(to)
		if axis.length_squared() < 1e-8:
			continue
		var left := rad_to_deg(from.angle_to(to))
		var angle := left
		match bone:
			"chest":
				angle = clampf(left - NECK_GOES * 0.8, 0.0, BACK_GOES)
			"neck":
				angle = minf(left, NECK_GOES) * 0.5
			"head":
				angle = minf(left, NECK_GOES * 0.6)
		var now := (skeleton.global_transform.basis * skeleton.get_bone_global_pose(idx).basis).orthonormalized()
		LuminaLimbIK.set_world_basis(self, bone, Basis(axis.normalized(), deg_to_rad(angle)) * now)
	if weight < 1.0:                                            # and upright on its own line
		var h := bone_index("head")
		var b := normalized_world_basis(h)
		var x := across - b.z * across.dot(b.z)
		if x.length_squared() > 1e-4:
			var roll := clampf(b.x.signed_angle_to(x.normalized(), b.z), -0.6, 0.6)
			LuminaLimbIK.set_world_basis(self, "head", Basis(b.z.normalized(), roll) * (skeleton.global_transform.basis * skeleton.get_bone_global_pose(h).basis).orthonormalized())


## Follow a point with the whole head: `share` of the way that `turn_head_to` would go, so that it can ease in and out.
func watch(at: Vector3, share: float) -> void:
	var before := {}
	for bone: String in ["chest", "neck", "head"]:
		if has_bone(bone):
			before[bone] = skeleton.get_bone_pose_rotation(bone_index(bone))
	turn_head_to(at, 1.0)
	for bone: String in before:
		var idx := bone_index(bone)
		skeleton.set_bone_pose_rotation(idx, (before[bone] as Quaternion).slerp(skeleton.get_bone_pose_rotation(idx), clampf(share, 0.0, 1.0)))


## Swing component of q relative to the twist axis (unit vector): q = swing * twist.
static func swing_part(q: Quaternion, axis: Vector3) -> Quaternion:
	var v := Vector3(q.x, q.y, q.z)
	var p := axis * v.dot(axis)
	var twist := Quaternion(p.x, p.y, p.z, q.w)
	if twist.length_squared() < 1e-12:
		return q
	return (q * twist.normalized().inverse()).normalized()


func get_bone_world(vrm_name: String) -> Transform3D:
	var idx := bone_index(vrm_name)
	if idx < 0:
		return global_transform
	return skeleton.global_transform * skeleton.get_bone_global_pose(idx)


## World basis of a bone with its rest orientation removed (the bone's normalised frame in world).
func normalized_world_basis(idx: int) -> Basis:
	var posed := (skeleton.global_transform.basis * skeleton.get_bone_global_pose(idx).basis).orthonormalized()
	var rest_world := (skeleton.global_transform.basis.orthonormalized() * rest_global_basis(idx)).orthonormalized()
	return (posed * rest_world.inverse() * model.global_transform.basis.orthonormalized()).orthonormalized()


## World position of an anchor: "root", "chest", "head" (VFX `at:` targets, event positions).
func get_anchor(anchor: String) -> Vector3:
	if anchor.begins_with("socket:"):
		return get_socket_world(anchor.substr(7)).origin if weapon != null else get_anchor("chest")
	if anchor.begins_with("attachment:"):
		var mesh: Node3D = get_attachment(StringName(anchor.substr(11))).get("mesh")
		return mesh.global_position if is_instance_valid(mesh) and mesh.is_visible_in_tree() else get_anchor("chest")
	match anchor:
		"leftHand", "rightHand":
			if has_bone(anchor):
				return get_bone_world(anchor).origin
		"root":
			return global_position
		"head":
			if has_bone("head"):
				var t := get_bone_world("head")
				return t.origin + normalized_world_basis(bone_index("head")) * (_head_offset * _base_scale)
		"chest":
			if rig_kind == "generic":
				var spine: Array = rig.get("body_plan", {}).get("spine", [])
				if not spine.is_empty():
					var idx := int(_generic_bones.get(str(spine.back()), -1))
					if idx >= 0:
						return skeleton.global_transform * skeleton.get_bone_global_pose(idx).origin
				if has_bone("head"):
					return get_bone_world("head").origin
			for b in ["upperChest", "chest", "spine"]:
				if has_bone(b):
					return get_bone_world(b).origin
	return global_position + Vector3(0, 1.0, 0)


## Facing direction in world space (+Z of the model frame).
func get_forward() -> Vector3:
	return (global_transform.basis * Vector3(0, 0, 1)).normalized()


## Smear along the root's motion this tick (0..1 authored amount, scaled by root speed). Applied
## by the shaders in world space; see lumina_smear() in lumina_common.gdshaderinc.
func update_smear(amount: float) -> void:
	var p := global_position
	var vel := (p - _prev_root) if _has_prev_root else Vector3.ZERO
	_prev_root = p
	_has_prev_root = true
	var s := clampf(amount, 0.0, 1.0) * clampf(vel.length() / 0.06, 0.0, 1.0)
	smear = s
	if s == 0.0 and _smear_told == 0.0:                   # a body that is not smeared does not ask which way it would be
		return
	_smear_told = s
	var dir := vel.normalized() if vel.length_squared() > 1e-10 else get_forward()
	var origin := get_anchor("chest")
	for m in get_lumina_materials():
		for pass_mat in LuminaMaterialFactory.chain(m):
			pass_mat.set_shader_parameter("smear_amount", 0.16 * s)
			pass_mat.set_shader_parameter("smear_dir", dir)
			pass_mat.set_shader_parameter("smear_origin", origin)


func reset_motion() -> void:
	_has_prev_root = false
	update_smear(0.0)
	_has_prev_root = false


# ------------------------------------------------------------------------------------- weapon

func equip_weapon(bundle: Dictionary, grip_mode := -1) -> bool:
	unequip_weapon()
	weapon = bundle.get("scene")
	if weapon == null:
		return false
	weapon_bundle = bundle.get("bundle", {})
	weapon_dir = str(bundle.get("dir", ""))
	weapon.name = "Weapon"
	add_child(weapon)
	var by_name := {}
	for e in weapon_bundle.get("materials", []):
		by_name[str(e.get("name"))] = e
	var made := {}
	for mi in weapon.find_children("*", "MeshInstance3D", true, false):
		var mesh: Mesh = (mi as MeshInstance3D).mesh
		for i in mesh.get_surface_count():
			var src := mesh.surface_get_material(i)
			var name := src.resource_name if src != null else ""
			if not made.has(name):
				made[name] = LuminaMaterialFactory.create_from_rig_entry(by_name.get(name, {"name": name, "profile": "metal"}), weapon_dir, {}, style_preset)
				_weapon_materials.append(made[name])
			(mi as MeshInstance3D).set_surface_override_material(i, made[name])
	_tell_anew()
	LuminaMaterialFactory.set_actor_opacity(_weapon_materials, _actor_opacity)
	var mode := grip_mode if grip_mode >= 0 else LuminaTypes.grip_mode_from_string(str(weapon_bundle.get("default_grip_mode", "one_handed")))
	grip.set_weapon(weapon, weapon_bundle, mode)
	if bool(weapon_bundle.get("pair", false)):
		_other_weapon = weapon.duplicate() as Node3D      # same meshes, materials of its own: each blade has its own heat
		_other_materials = _own_materials(_other_weapon)
		_other_weapon.name = "OtherWeapon"
		add_child(_other_weapon)
		grip.other = _other_weapon
	for p in LuminaWeaponParts.declared(weapon_bundle):
		var role := str(p.get("role", ""))
		var part := LuminaWeaponParts.create(role)
		if part == null:
			push_warning("LuminaActor: no behaviour registered for weapon part role '%s' (%s) — skipped" % [role, get_weapon_id()])
			continue
		if part.setup(self, weapon, p):
			weapon_parts.append(part)
	if outline_detail != "high":
		_apply_outline_detail()
	return true


func _own_materials(node: Node3D) -> Array[ShaderMaterial]:
	var out: Array[ShaderMaterial] = []
	var made := {}
	for mi: MeshInstance3D in node.find_children("*", "MeshInstance3D", true, false):
		for i in mi.mesh.get_surface_count():
			var was := mi.get_surface_override_material(i) as ShaderMaterial
			if was == null:
				continue
			if not made.has(was):
				var copy := was.duplicate() as ShaderMaterial
				var m := copy
				while m.next_pass is ShaderMaterial:
					m.next_pass = m.next_pass.duplicate()
					m = m.next_pass
				made[was] = copy
				out.append(copy)
				_weapon_materials.append(copy)            # it still burns, fades and takes the light with the first
			mi.set_surface_override_material(i, made[was])
	return out


func _tell_anew() -> void:
	_flatten_told = NAN
	_feet_told = Vector3(NAN, NAN, NAN)
	_light_told = Vector3(NAN, NAN, NAN)


## The direction toward the key light, for all materials.
func set_hero_light_dir(dir: Vector3) -> void:
	if dir != _light_told:
		_light_told = dir
		LuminaMaterialFactory.set_hero_light_dir(get_lumina_materials(), dir)


## How hot the blades are: x the right hand's, y the left hand's (0 cold, 1 white-hot), and how far up from the grip the
## heat has crept. They keep it until told otherwise.
func set_blade_heat(amount: Vector2, reach := Vector2.ONE, seconds := 0.0) -> void:
	if weapon == null:
		return
	blade_heat = amount
	_heat_reach = reach
	_heat_seconds = seconds
	_heated = true
	var from := grip.socket_local("blade_base").origin
	var way := grip.socket_local("blade_tip").origin - from
	if way.length() < 0.01:
		return
	way /= way.length_squared()
	var first := _weapon_materials.filter(func(m: ShaderMaterial) -> bool: return not _other_materials.has(m))
	LuminaMaterialFactory.set_blade_heat(first, amount.x, reach.x, from, way, seconds)
	LuminaMaterialFactory.set_blade_heat(_other_materials, amount.y, reach.y, from, way, seconds + 3.7)


const COOLS := 0.97                      # of its heat a blade keeps from one tick to the next: from glowing to cold in some two seconds
const COLD := 0.01

## A blade no skill heats any more cools by itself, also while somebody else already fights. Once per tick.
func cool_blade() -> void:
	if not _heated and blade_heat != Vector2.ZERO:
		var left := blade_heat * COOLS
		set_blade_heat(left if maxf(left.x, left.y) > COLD else Vector2.ZERO, _heat_reach, _heat_seconds + 1.0 / 60.0)
	_heated = false


## The weapon track's merged state for this tick: the grip's settings, and whatever the weapon's
## parts read (a bowstring's `draw`, or any key a host-registered part looks for).
func set_weapon_state(state: Dictionary) -> void:
	grip.set_state(state)
	for p in weapon_parts:
		p.set_state(state)


## The weapons in its hands: [[node, the bone that carries it], ...].
func held_weapons() -> Array:
	var out := []
	if weapon != null:
		out.append([weapon, "rightHand"])
	if _other_weapon != null:
		out.append([_other_weapon, "leftHand"])
	return out


func unequip_weapon() -> void:
	for p in weapon_parts:
		p.clear()
	weapon_parts.clear()
	if weapon != null:
		remove_child(weapon)
		weapon.queue_free()
	if _other_weapon != null:
		remove_child(_other_weapon)
		_other_weapon.queue_free()
		_other_weapon = null
	weapon = null
	weapon_bundle = {}
	_weapon_materials.clear()
	_other_materials.clear()
	blade_heat = Vector2.ZERO
	if grip != null:
		grip.set_weapon(null, {}, LuminaTypes.GripMode.ONE_HANDED)


func get_weapon_id() -> String:
	return str(weapon_bundle.get("weapon_id", ""))


## World transform of a weapon socket ("blade_tip", "secondary_grip", ...), or of the right hand when
## no weapon is held. A socket that rides one of the weapon's bones (a whip blade's tip) follows it.
func get_socket_world(socket: String) -> Transform3D:
	if weapon == null:
		return get_bone_world("rightHand")
	if socket.begins_with("other_"):                     # the twin's sockets: other_blade_tip, other_blade_base, ...
		if _other_weapon == null:
			return get_bone_world("leftHand")
		return _other_weapon.global_transform * grip.socket_local(socket.substr(6))
	var bone := str((weapon_bundle.get("sockets", {}) as Dictionary).get(socket, {}).get("bone", ""))
	if bone != "":
		for n in weapon.find_children("*", "Skeleton3D", true, false):
			var sk := n as Skeleton3D
			var bi := sk.find_bone(bone)
			if bi >= 0:
				return sk.global_transform * sk.get_bone_global_pose(bi) * grip.socket_local(socket)
	return weapon.global_transform * grip.socket_local(socket)


# --------------------------------------------------------------------------------- attachments

## Equip a compiled attachment bundle (armor / accessory gear) on a canonical slot. The piece is
## snapped to its canonical bone with a BoneAttachment3D — position-welded, cel-shaded through the
## same Lumina pipeline as the character, and tracking 100% of mocap and IK motion. `overrides`
## may carry per-character placement: {bone, offset_pos, offset_rot_deg, scale, hidden}; anything
## missing falls back to the bundle's authored placement.
func equip_attachment(slot: StringName, attachment_bundle_dir: String, overrides := {}) -> bool:
	var slot_s := str(slot)
	if not LuminaTypes.ATTACHMENT_SLOTS.has(slot_s):
		push_error("LuminaActor %s: unknown attachment slot '%s'" % [slot, slot_s])
		return false
	# Explicit world-space contact allowance for the fitted item.
	var reach: Variant = overrides.get("reach_extension_m", 0.0)
	if not (reach is float or reach is int) or not is_finite(float(reach)) or float(reach) < 0.0:
		push_error("reach_extension_m must be finite and nonnegative")
		return false
	remove_attachment(slot)
	var loaded := LuminaBundleLoader.load_attachment(attachment_bundle_dir)
	if loaded.is_empty():
		return false
	var bundle: Dictionary = loaded.get("bundle", {})
	var scene: Node3D = loaded.get("scene")
	if scene == null:
		return false
	var bone_name := str(overrides.get("bone", ""))
	if bone_name == "":
		bone_name = str(bundle.get("bone", LuminaTypes.attachment_slot_bone(slot_s)))
	var bi := bone_index(bone_name)
	if bi < 0 and rig_kind == "generic":
		bi = int(_generic_bones.get(bone_name, -1))
	if bi < 0:
		push_error("LuminaActor %s: attachment bone '%s' not in skeleton" % [slot_s, bone_name])
		scene.free()
		return false
	var off_pos: Vector3 = LuminaTypes.vec3(overrides.get("offset_pos", bundle.get("offset_pos", [0, 0, 0])))
	var off_rot: Vector3 = LuminaTypes.vec3(overrides.get("offset_rot_deg", bundle.get("offset_rot_deg", [0, 0, 0])))
	var scl := float(overrides.get("scale", bundle.get("scale", 1.0)))
	var ba := BoneAttachment3D.new()
	ba.name = "Attachment_%s" % slot_s
	ba.bone_name = skeleton.get_bone_name(bi)
	skeleton.add_child(ba)
	scene.name = "AttachmentMesh"
	ba.add_child(scene)
	# placement = bone-local T(offset_pos) * R(offset_rot_deg, yaw/pitch/roll) * S(scale)
	var rot := Basis.from_euler(Vector3(deg_to_rad(off_rot.x), deg_to_rad(off_rot.y), deg_to_rad(off_rot.z)), EULER_ORDER_YXZ)
	scene.transform = Transform3D(rot, off_pos)
	scene.scale = Vector3.ONE * scl
	# cel + coloured-ink materials through the same factory as characters and weapons
	var by_name := {}
	for e in bundle.get("materials", []):
		by_name[str(e.get("name"))] = e
	var made := {}
	var att_mats: Array[ShaderMaterial] = []
	for mi in scene.find_children("*", "MeshInstance3D", true, false):
		var mesh: Mesh = (mi as MeshInstance3D).mesh
		for i in mesh.get_surface_count():
			var src := mesh.surface_get_material(i)
			var mname := src.resource_name if src != null else ""
			if not made.has(mname):
				made[mname] = LuminaMaterialFactory.create_from_rig_entry(
					by_name.get(mname, {"name": mname, "profile": "metal"}), attachment_bundle_dir, {}, style_preset)
				att_mats.append(made[mname])
			(mi as MeshInstance3D).set_surface_override_material(i, made[mname])
	# spring-bone gear (capes / tabards / dangling straps): its own skeleton, simulated in the
	# attachment's local space so it rides the bone and swings with the character
	var att_springs = null
	var chains: Array = bundle.get("spring_chains", [])
	if not chains.is_empty():
		var att_skel: Skeleton3D = null
		for n in scene.find_children("*", "Skeleton3D", true, false):
			att_skel = n
			break
		if att_skel != null:
			att_springs = LuminaSpringBones.new()
			att_springs.setup(self, chains, att_skel, scene, scl)
	_attachments[slot_s] = {"node": ba, "mesh": scene, "bundle": bundle, "dir": attachment_bundle_dir,
		"materials": att_mats, "springs": att_springs, "bone": bone_name,
		"offset_pos": off_pos, "offset_rot_deg": off_rot, "scale": scl,
		"reach_extension_m": float(reach),
		"hidden": bool(overrides.get("hidden", false))}
	_attachment_materials.append_array(att_mats)
	_tell_anew()
	if bool(_attachments[slot_s]["hidden"]):
		scene.visible = false
	# sync the runtime state every material of this actor already carries
	_apply_attachment_skin_state(slot_s)
	LuminaMaterialFactory.apply_style_preset(att_mats, style_preset)
	LuminaMaterialFactory.set_z_flatten(att_mats, _z_flatten)
	LuminaMaterialFactory.set_impact_mode(att_mats, _impact_mode)
	LuminaMaterialFactory.set_debug_view(att_mats, _debug_view)
	LuminaMaterialFactory.set_actor_opacity(att_mats, _actor_opacity)
	if outline_detail != "high":
		_apply_outline_detail()
	if spring_detail != "high":
		_apply_spring_detail()
	return true


func remove_attachment(slot: StringName) -> void:
	var s := str(slot)
	if not _attachments.has(s):
		return
	var rec: Dictionary = _attachments[s]
	for m in rec.get("materials", []):
		_attachment_materials.erase(m)
	var ba: Node = rec.get("node")
	if ba != null and is_instance_valid(ba) and ba.get_parent() != null:
		ba.get_parent().remove_child(ba)
		ba.queue_free()
	_attachments.erase(s)
	if spring_detail != "high":
		_apply_spring_detail()


func get_attachment(slot: StringName) -> Dictionary:
	return _attachments.get(str(slot), {})


func get_attachment_ids() -> Array:
	return _attachments.keys()


## Skin sync for one equipped slot: per-character slot placement overrides from the skin, then the
## chromatic metal/cloth palette sync paint-skin wrote under `attachment_overrides`.
func _apply_attachment_skin_state(slot_s: String) -> void:
	if not _attachments.has(slot_s):
		return
	var rec: Dictionary = _attachments[slot_s]
	var skin_def: Dictionary = (rig.get("skins", {}) as Dictionary).get(str(skin_id), {})
	var slot_over: Dictionary = skin_def.get("attachments", {}).get(slot_s, {})
	if not slot_over.is_empty():
		var mesh: Node3D = rec["mesh"]
		var op: Vector3 = LuminaTypes.vec3(slot_over.get("offset_pos", rec["offset_pos"]))
		var orot: Vector3 = LuminaTypes.vec3(slot_over.get("offset_rot_deg", rec["offset_rot_deg"]))
		var rot := Basis.from_euler(Vector3(deg_to_rad(orot.x), deg_to_rad(orot.y), deg_to_rad(orot.z)), EULER_ORDER_YXZ)
		mesh.transform = Transform3D(rot, op)
		if slot_over.has("scale"):
			mesh.scale = Vector3.ONE * float(slot_over["scale"])
		rec["offset_pos"] = op
		rec["offset_rot_deg"] = orot
		if slot_over.has("scale"):
			rec["scale"] = float(slot_over["scale"])
	var att_id := str(rec["bundle"].get("attachment_id", ""))
	var att_over: Dictionary = skin_def.get("attachment_overrides", {}).get(att_id, {})
	if att_over.is_empty():
		return
	for m in rec.get("materials", []):
		var entry: Dictionary = m.get_meta("lumina_entry", {})
		var mname := str(entry.get("name", ""))
		if att_over.has(mname):
			LuminaMaterialFactory.apply_overrides(m, att_over[mname])


func _apply_all_attachment_skins() -> void:
	for s in _attachments.keys():
		_apply_attachment_skin_state(str(s))
		LuminaMaterialFactory.apply_style_preset(_attachments[str(s)]["materials"], style_preset)


# ------------------------------------------------------------------------------- per-tick rig

## Everything after the timeline's FK pose, in dependency order: fingers, weapon placement and
## off-hand IK, face, spring bones, then the head basis the face shader needs.
## Opt-in per-phase timing (microseconds, accumulated): the stage sets this to a Dictionary when
## its `perf_enabled` is on; null costs one check per phase.
var perf = null


func _perf_add(key: String, t0: int) -> void:
	perf[key] = int(perf.get(key, 0)) + Time.get_ticks_usec() - t0


func update_rig(tick: int, frozen: bool, look_target: Vector3, wind := Vector3.ZERO) -> void:
	var t0 := Time.get_ticks_usec() if perf != null else 0
	grip.apply()
	_out_of_the_skirt()
	for p in weapon_parts:
		p.apply()
	_apply_constraints()
	if perf != null:
		_perf_add("rig_grip_ik", t0); t0 = Time.get_ticks_usec()
	face.step(tick, look_target)
	if perf != null:
		_perf_add("rig_face", t0); t0 = Time.get_ticks_usec()
	springs.step(frozen, wind)
	_update_legs()
	if perf != null:
		_perf_add("rig_springs_body", t0); t0 = Time.get_ticks_usec()
	for s in _attachments.keys():
		var sp = _attachments[str(s)].get("springs")
		if sp != null:
			sp.step(frozen, wind)
	for p in weapon_parts:
		p.step(frozen, wind)
	_update_head_basis()
	if perf != null:
		_perf_add("rig_springs_attachments", t0)


## The materials of every garment that the cloth bones before the legs move.
## Hands at rest beside a wide closed skirt hang inside it: movements are made for bodies in trousers. Such a hand goes straight out to
## the cloth, as if it lay against it. `skirt` in the rig: rows of [below the hips, half its width, ahead, behind], measured when it was compiled.
func _out_of_the_skirt() -> void:
	var rows: Array = rig.get("skirt", [])
	if rows.is_empty() or not has_bone("hips") or not has_bone("leftUpperLeg"):
		return
	var s := model.global_transform.basis.get_scale().x
	var hips := get_bone_world("hips").origin
	var left := get_bone_world("leftUpperLeg").origin - get_bone_world("rightUpperLeg").origin
	left = Vector3(left.x, 0, left.z).normalized()
	var ahead := left.cross(Vector3.UP)
	for side: String in ["left", "right"]:
		if not has_bone(side + "Hand") or not has_bone(side + "LowerArm") or (weapon != null and grip.grip_mode == LuminaTypes.GripMode.TWO_HANDED):
			continue
		var wrist := get_bone_world(side + "Hand")
		var palm := wrist.origin + (wrist.origin - get_bone_world(side + "LowerArm").origin).normalized() * 0.07 * s
		var d := (palm - hips) / s
		var at := (-d.y - float(rows[0][0])) / 0.05
		if at < 0.0 or at > rows.size() - 1:
			continue
		var i := mini(int(at), rows.size() - 2)
		var row := func(k: int) -> float: return lerpf(float(rows[i][k]), float(rows[i + 1][k]), at - i) + 0.04
		var x := d.dot(left)
		var z := d.dot(ahead)
		var deep := Vector2(x / row.call(1), z / (row.call(2) if z > 0.0 else row.call(3))).length()
		if deep >= 1.0 or deep < 0.05:
			continue
		var out := (left * x + ahead * z) * (1.0 / deep - 1.0) * s * smoothstep(0.0, 1.5, at)      # higher up there is a belt and no skirt
		var bone := bone_index(side + "Hand")
		var turned := skeleton.get_bone_pose_rotation(bone)
		grip.solve_arm(side, wrist.origin + out, wrist.basis.orthonormalized(), 1.0)
		skeleton.set_bone_pose_rotation(bone, turned)


func _find_leg_cloth() -> Array[ShaderMaterial]:
	var out: Array[ShaderMaterial] = []
	if springs.leg_cloth.is_empty():
		return out
	for mi in meshes:
		if mi.skin == null:
			continue
		var binds := {}
		for i in mi.skin.get_bind_count():
			var bone := mi.skin.get_bind_bone(i)
			if springs.leg_cloth.has(bone if bone >= 0 else skeleton.find_bone(mi.skin.get_bind_name(i))):
				binds[i] = true
		for s in mi.mesh.get_surface_count():
			var mat := mi.get_active_material(s) as ShaderMaterial
			if mat == null or out.has(mat) or binds.is_empty():
				continue
			var arrays := mi.mesh.surface_get_arrays(s)
			var bones: PackedInt32Array = PackedInt32Array(Array(arrays[Mesh.ARRAY_BONES]))
			var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
			for k in bones.size():
				if weights[k] > 0.05 and binds.has(bones[k]):
					out.append(mat)
					break
	return out


func _update_legs() -> void:
	if _over_legs.is_empty():
		return
	var from := PackedVector4Array()
	var to := PackedVector4Array()
	var out := PackedVector4Array()
	var ahead := get_forward()
	var left := Vector3.UP.cross(ahead).normalized()
	for side in ["left", "right"]:
		var hip := get_bone_world(side + "UpperLeg").origin
		var knee := get_bone_world(side + "LowerLeg").origin
		var ankle := get_bone_world(side + "Foot").origin
		var raised := smoothstep(0.3, 0.7, (knee - hip).normalized().dot(ahead))
		var aside := left if side == "left" else -left
		for part in [[hip, knee, "UpperLeg"], [knee, ankle, "LowerLeg"]]:
			var r: Vector2 = springs.leg_radius.get(bone_index(side + part[2]), Vector2(0.09, 0.07)) + Vector2.ONE * LEG_CLEAR
			from.append(Vector4(part[0].x, part[0].y, part[0].z, r.x))
			to.append(Vector4(part[1].x, part[1].y, part[1].z, r.y))
			out.append(Vector4(aside.x, aside.y, aside.z, raised))
	var inside := Vector4.ZERO
	if not (rig.get("skirt", []) as Array).is_empty():
		var mid := (from[0] + from[2]) * 0.5
		inside = Vector4(mid.x, mid.y, mid.z, 1.0)
		_update_skirt()
	LuminaMaterialFactory.set_legs(_over_legs, from, to, out, inside)


const SKIRT_ROWS := 6
const SKIRT_DOWN := Vector2(-0.05, 0.1)                # metres on the model: where the first row lies below the hips, and the way to the next


## Sleeves are cut in one piece with a closed skirt but hang outside it. A skirt goes with the thighs and swings, so where it is now is
## read from its strands: at a few heights, the round shape that holds them all.
func _update_skirt() -> void:
	if springs.skirt_lines.size() < 6:
		return
	var s := model.global_transform.basis.get_scale().x
	var hips := get_bone_world("hips").origin
	var left := get_bone_world("leftUpperLeg").origin - get_bone_world("rightUpperLeg").origin
	left = Vector3(left.x, 0, left.z).normalized()
	var ahead := left.cross(Vector3.UP)
	var xf := skeleton.global_transform
	var points: Array[PackedVector2Array] = []
	points.resize(SKIRT_ROWS)
	for line in springs.skirt_lines:
		var above := Vector3.ZERO
		var row := 0
		for i in line.size():
			var d := xf * skeleton.get_bone_global_pose(line[i]).origin - hips
			var here := Vector3(d.dot(left), -d.y, d.dot(ahead))
			while row < SKIRT_ROWS:
				var y := (SKIRT_DOWN.x + SKIRT_DOWN.y * row) * s
				if y > here.y and (i < line.size() - 1):
					break
				var p := here
				if i > 0 and here.y - above.y > 1e-4:
					p = above.lerp(here, (y - above.y) / (here.y - above.y))
				points[row].append(Vector2(p.x, p.z))
				row += 1
			above = here
	var rows := PackedVector4Array()
	for at in points:
		var least := at[0]
		var most := at[0]
		for p in at:
			least = least.min(p)
			most = most.max(p)
		var mid := (least + most) * 0.5
		var half := ((most - least) * 0.5).max(Vector2.ONE * 0.02)
		var out := 1.0
		for p in at:
			out = maxf(out, ((p - mid) / half).length())
		rows.append(Vector4(mid.x, mid.y, half.x * out, half.y * out))
	var hands: Array[Vector2] = []
	for side: String in ["left", "right"]:
		var d := get_bone_world(side + "Hand").origin - hips
		var way := Vector2(d.dot(left), d.dot(ahead))
		hands.append(way.normalized() if way.length() > 0.02 else Vector2(0.0, 1.0))
	LuminaMaterialFactory.set_skirt(_over_legs, rows, SKIRT_DOWN * s, hips, left, Vector4(hands[0].x, hands[0].y, hands[1].x, hands[1].y))
	var arms := PackedVector3Array()                       # each forearm, as far as the fingers
	for side: String in ["left", "right"]:
		var elbow := get_bone_world(side + "LowerArm").origin
		var wrist := get_bone_world(side + "Hand").origin
		arms.append_array(PackedVector3Array([elbow, wrist + (wrist - elbow).normalized() * 0.10 * s]))
	var near := Geometry3D.get_closest_points_between_segments(arms[0], arms[1], arms[2], arms[3])
	var way := near[0] - near[1]
	way = way.normalized() if way.length() > 0.005 else left
	LuminaMaterialFactory.set_sleeves(_over_legs, (near[0] + near[1]) * 0.5, way, smoothstep(0.5, 0.85, way.dot(left)),
		0.5 * (1.0 - smoothstep(0.10, 0.40, near[0].distance_to(near[1]) / s)), arms)


## Re-run the pose-derived parts of the rig (grip / IK, constraints) without advancing anything
## time-based (face, springs) — used after the stage borrows the skeleton for ribbon sampling.
func reapply_rig_pose() -> void:
	grip.apply()
	_out_of_the_skirt()
	for p in weapon_parts:
		p.apply()
	_apply_constraints()


func reset_secondary() -> void:
	springs.reset()
	face.reset()
	grip.reset()
	for p in weapon_parts:
		p.reset()
	for s in _attachments.keys():
		var sp = _attachments[str(s)].get("springs")
		if sp != null:
			sp.reset()
	_foot_lock = {"left": null, "right": null}


## Standing hip height (metres, this character) — scales motion-clip root motion.
func hip_height() -> float:
	if has_bone("hips"):
		return skeleton.get_bone_global_rest(bone_index("hips")).origin.y * _base_scale
	return 0.9


## Foot grounding after the pose is applied. A foot flagged as planted (`contacts[side]`) is locked
## where it touched down — at floor height — and the leg is solved onto it with two-bone IK, so
## swings and lunges do not slide or sink the planted foot. Feet that would dip below the floor
## are lifted onto it. `allow_lock` is false while the choreography itself is sliding the root (a
## locked foot would stretch the leg across the stage).
var _sunk := false                                     # the hips stand lower than their rest (see stand_feet)


## Legs solved onto where a clip says the ankles are: {left, right}, each from the hips [to the left, higher than when it stands, ahead, height of the toes] in hip heights. `ahead` is the way he travels.
func stand_feet(feet: Dictionary, weight: float, ahead: Vector3, floor_y := 0.0) -> void:
	if weight <= 0.0 or not has_bone("hips"):
		return
	var hips := get_bone_world("hips").origin
	var aside := Vector3.UP.cross(ahead)
	# legs shorter than the ones the movement was made for do not reach the floor in a wide stance, and the feet would hover: he sinks until they do
	var sink := 0.0
	for side: String in feet:
		if not (has_bone(side + "UpperLeg") and has_bone(side + "LowerLeg") and has_bone(side + "Foot")):
			continue
		var q: Vector4 = feet[side] * hip_height()
		var socket := get_bone_world(side + "UpperLeg").origin
		var spot := hips + aside * q.x + ahead * q.z
		spot.y = floor_y + _ankle_height + maxf(q.y, 0.0)
		var knee := get_bone_world(side + "LowerLeg").origin
		var long := 0.985 * (socket.distance_to(knee) + knee.distance_to(get_bone_world(side + "Foot").origin))
		if q.w > 0.05 * hip_height():                        # a foot in the air needs no floor
			continue
		var flat := minf(Vector2(spot.x - socket.x, spot.z - socket.z).length(), long * 0.80)
		sink = maxf(sink, socket.y - spot.y - sqrt(long * long - flat * flat))
	sink = minf(sink, 0.30 * hip_height()) * weight
	if sink > 0.0005:
		var ih := bone_index("hips")
		var up := (skeleton.global_transform.basis.inverse() * Vector3.UP * sink)
		var parent := skeleton.get_bone_parent(ih)
		if parent >= 0:
			up = skeleton.get_bone_global_pose(parent).basis.inverse() * up
		skeleton.set_bone_pose_position(ih, skeleton.get_bone_rest(ih).origin - up)
		_sunk = true
	for side: String in feet:
		if not (has_bone(side + "UpperLeg") and has_bone(side + "LowerLeg") and has_bone(side + "Foot")):
			continue
		var f: Vector4 = feet[side] * hip_height()
		var ankle := get_bone_world(side + "Foot").origin
		var target := hips + aside * f.x + ahead * f.z
		target.y = floor_y + _ankle_height + maxf(f.y, 0.0)
		target = ankle.lerp(target, weight)
		var foot_basis := (skeleton.global_transform.basis * skeleton.get_bone_global_pose(bone_index(side + "Foot")).basis).orthonormalized()
		var hip := get_bone_world(side + "UpperLeg").origin
		var knee := get_bone_world(side + "LowerLeg").origin     # the knee keeps pointing where the movement had it
		var way := (ankle - hip).normalized()
		var out := knee - hip - way * (knee - hip).dot(way)
		LuminaLimbIK.solve(self, side + "UpperLeg", side + "LowerLeg", side + "Foot", target, (out.normalized() * clampf(out.length() / 0.05, 0.0, 1.0) + ahead * 0.35).normalized())
		if f.w >= 0.0 and has_bone(side + "Toes"):              # a heel comes up over toes that stay down
			var rest := skeleton.get_bone_global_rest(bone_index(side + "Toes")).origin
			var sole := rest.y * _base_scale
			var long := rest.distance_to(skeleton.get_bone_global_rest(bone_index(side + "Foot")).origin) * _base_scale
			LuminaLimbIK.set_world_basis(self, side + "Foot", foot_basis)
			var from := get_bone_world(side + "Foot").origin
			var tip := get_bone_world(side + "Toes").origin - from
			var flat := Vector3(tip.x, 0.0, tip.z)
			if flat.length() > 0.02:
				var want := asin(clampf((floor_y + sole + f.w - from.y) / long, -0.94, 0.7))
				var is_ := asin(clampf(tip.y / maxf(tip.length(), 1e-4), -1.0, 1.0))
				foot_basis = Basis(flat.normalized().cross(Vector3.UP).normalized(), (want - is_) * weight) * foot_basis
		LuminaLimbIK.set_world_basis(self, side + "Foot", foot_basis)


func ground_feet(contacts: Dictionary, allow_lock: bool, floor_y := 0.0) -> void:
	for side in ["left", "right"]:
		if not (has_bone(side + "UpperLeg") and has_bone(side + "LowerLeg") and has_bone(side + "Foot")):
			continue
		var ankle := get_bone_world(side + "Foot").origin
		var ground := floor_y + _ankle_height
		var target := ankle
		if allow_lock and bool(contacts.get(side, false)):
			# a new clip may stand somewhere else: hold a foot against small slips, never drag a leg back to an old step
			if _foot_lock[side] == null or Vector2(ankle.x - _foot_lock[side].x, ankle.z - _foot_lock[side].z).length() > FOOT_LOCK_REACH:
				_foot_lock[side] = Vector3(ankle.x, ground, ankle.z)
			target = _foot_lock[side]
		else:
			_foot_lock[side] = null
			if ankle.y >= ground:
				continue
			target.y = ground
		if target.distance_squared_to(ankle) < 1e-8:
			continue
		put_foot(side, target)


const HAND_THICK := 0.35                 # of the way from wrist to middle finger: how thick a hand is under its bones
var _hand_parts := {}


## Nobody reaches through the floor: a hand that would is held on it, and the elbow gives way. Movements are made for a person's arms,
## and a monster's are longer. Someone who goes through the floor himself is left alone.
func keep_hands_up(floor_y := 0.0) -> void:
	for side: String in ["left", "right"]:
		if not (has_bone(side + "UpperArm") and has_bone(side + "LowerArm") and has_bone(side + "Hand")):
			continue
		var hand := bone_index(side + "Hand")
		if not _hand_parts.has(side):
			var parts := [hand]
			var reach := 0.0
			for i in skeleton.get_bone_count():
				if skeleton.get_bone_parent(i) in parts:
					parts.append(i)
					reach = maxf(reach, skeleton.get_bone_global_rest(i).origin.distance_to(skeleton.get_bone_global_rest(hand).origin))
			_hand_parts[side] = [parts, HAND_THICK * reach * _base_scale]
		var low := INF
		for i: int in _hand_parts[side][0]:
			low = minf(low, (skeleton.global_transform * skeleton.get_bone_global_pose(i)).origin.y)
		var under: float = floor_y + float(_hand_parts[side][1]) - low
		var shoulder := get_bone_world(side + "UpperArm").origin
		if under <= 0.0 or shoulder.y < floor_y + 0.15 * hip_height():
			continue
		var wrist := get_bone_world(side + "Hand").origin
		var elbow := get_bone_world(side + "LowerArm").origin
		var along := (wrist - shoulder).normalized()
		var out := elbow - shoulder - along * (elbow - shoulder).dot(along)
		var turned := (skeleton.global_transform.basis * skeleton.get_bone_global_pose(hand).basis).orthonormalized()
		LuminaLimbIK.solve(self, side + "UpperArm", side + "LowerArm", side + "Hand", wrist + Vector3.UP * under, out.normalized() + Vector3.UP * 0.2)
		LuminaLimbIK.set_world_basis(self, side + "Hand", turned)


## One ankle there, the foot turned as it was.
func put_foot(side: String, target: Vector3) -> void:
	var foot_basis := (skeleton.global_transform.basis * skeleton.get_bone_global_pose(bone_index(side + "Foot")).basis).orthonormalized()
	var pole := (get_forward() + Vector3.DOWN * 0.1).normalized()
	LuminaLimbIK.solve(self, side + "UpperLeg", side + "LowerLeg", side + "Foot", target, pole)
	LuminaLimbIK.set_world_basis(self, side + "Foot", foot_basis)


func _update_head_basis() -> void:
	if not has_bone("head"):
		return
	var idx := bone_index("head")
	var b := normalized_world_basis(idx)
	var origin := get_bone_world("head").origin + b * (_head_offset * _base_scale)
	LuminaMaterialFactory.set_head_basis(_head_materials, origin, b.x.normalized(), b.z.normalized())


func set_impact_mode(mode: int) -> void:
	_impact_mode = mode
	LuminaMaterialFactory.set_impact_mode(get_lumina_materials(), mode)


func set_debug_view(mode: int) -> void:
	_debug_view = mode
	LuminaMaterialFactory.set_debug_view(get_lumina_materials(), mode)


func set_z_flatten(f: float) -> void:
	_z_flatten = f
	if f != _flatten_told:
		_flatten_told = f
		LuminaMaterialFactory.set_z_flatten(get_lumina_materials(), f)
	if f > 0.0 and skeleton != null and skeleton.global_position != _feet_told:
		_feet_told = skeleton.global_position
		var carried := _weapon_materials + _attachment_materials
		if not carried.is_empty():
			LuminaMaterialFactory.set_z_flatten_feet(carried, skeleton.global_position)


## Builds what its first fade, first burning away and first glowing blade need, while a loading screen may still wait for it. Once per
## kind of material and run of the game; it leaves the actor as it was.
func warm() -> void:
	var o := _actor_opacity
	var b := burn
	set_actor_opacity(0.5)
	set_actor_opacity(1.0)
	set_burn(0.5)
	set_burn(b)
	if weapon != null and blade_heat == Vector2.ZERO:
		set_blade_heat(Vector2(0.5, 0.5))
		set_blade_heat(Vector2.ZERO)
	set_actor_opacity(o)


## Out of the picture for now, by its opacity alone (not because a host hid it).
func is_faded_out() -> bool:
	return _faded_out


## Character focus camera: fade this actor's whole material chain (1 = visible, 0 = hidden).
func set_actor_opacity(opacity: float) -> void:
	var o := clampf(opacity, 0.0, 1.0) if opacity > 0.001 else 0.0      # tenths taken off ten times do not end on zero
	if o == _actor_opacity or (o > 0.0 and is_equal_approx(o, _actor_opacity)):
		return
	_actor_opacity = o
	LuminaMaterialFactory.set_actor_opacity(get_lumina_materials(), o)
	if o <= 0.0 and visible:
		_faded_out = true
		hide()                                              # drawn at opacity 0 it would cost as much as in full view
	elif o > 0.0 and _faded_out:
		_faded_out = false
		show()


## A shadow over the upper face, 0..1: the eyes shine out of it.
func set_face_shade(amount: float) -> void:
	if is_equal_approx(amount, _face_shade):
		return
	_face_shade = amount
	for mat in get_lumina_materials():
		for m in LuminaMaterialFactory.chain(mat):
			m.set_shader_parameter("face_shade", amount)


## How strongly burning eyes burn (0 out, 1 as painted, above 1 they bloom): emissive parts with `_glow` in their material name.
## Above 1.5 everybody's irises shine with them.
func set_eye_glow(amount: float) -> void:
	if is_equal_approx(amount, _eye_glow):
		return
	_eye_glow = amount
	for mat in get_lumina_materials():
		var entry: Dictionary = mat.get_meta("lumina_entry", {})
		var name := str(entry.get("name", "")).to_lower()
		var burns := str(entry.get("profile", "")) == "emissive" and "_glow" in name and not _weapon_materials.has(mat)
		# the real iris lights up as well, once it is asked to more than glimmer: the other eye of a mask, or a look that has to carry a scene
		if burns or (str(entry.get("profile", "")) == "eye" and "iris" in name):
			for m in LuminaMaterialFactory.chain(mat):
				m.set_shader_parameter("glow_gain", amount if burns or amount > 1.5 else 1.0)



## How dark it is round the fighter: 0 day, 1 the full `tint`; `rim` is the light from behind.
func set_night(amount: float, tint: Color, rim: Color) -> void:
	var now := [amount, tint, rim]
	if now == _night or (amount == 0.0 and float(_night[0]) == 0.0):
		return
	_night = now
	for mat in get_lumina_materials():
		for m in LuminaMaterialFactory.chain(mat):
			m.set_shader_parameter("night", amount)
			m.set_shader_parameter("night_tint", Vector3(tint.r, tint.g, tint.b))
			m.set_shader_parameter("night_rim", Vector3(rim.r, rim.g, rim.b))


func set_recolor(colours: Dictionary) -> void:
	if colours == recolor:
		return
	recolor = colours
	LuminaMaterialFactory.set_recolor(get_lumina_materials(), recolor)


## Burn the actor away (0 = whole, 1 = gone): body, clothes, hair and weapon are eaten from the feet up
## along a glowing edge. Used to vanish and re-form in a flicker.
func set_burn(amount: float) -> void:
	var b := clampf(amount, 0.0, 1.0)
	if b == 0.0 and burn == 0.0:
		return
	burn = b
	LuminaMaterialFactory.set_actor_burn(get_lumina_materials(), b, global_position)


## A deterministic digest of the current skeleton pose (for capture determinism checks).
func pose_digest() -> String:
	var parts := PackedStringArray()
	for name in LuminaTypes.POSE_BONES:
		var idx := bone_index(name)
		if idx >= 0:
			var q := skeleton.get_bone_pose_rotation(idx)
			parts.append("%.5f,%.5f,%.5f,%.5f" % [q.x, q.y, q.z, q.w])
	var p := global_position
	parts.append("%.5f,%.5f,%.5f" % [p.x, p.y, p.z])
	return "|".join(parts).md5_text()


# --------------------------------------------------------------------------- node constraints

## VRMC_node_constraint (rotation / roll / aim), carried over by the compiler. Seed-san's backpack
## robot arm, for example, copies her left arm's rotations bone by bone; without this it sticks out
## stiffly at its rest pose whatever the arm does.
func _resolve_constraints(list: Array) -> void:
	_constraints.clear()
	for c in list:
		var dst := skeleton.find_bone(str(c.get("bone")))
		var src := skeleton.find_bone(str(c.get("source")))
		if dst < 0 or src < 0:
			continue
		var axis := Vector3(1, 0, 0)
		match str(c.get("axis", "X")).trim_prefix("Positive").trim_prefix("Negative"):
			"Y":
				axis = Vector3(0, 1, 0)
			"Z":
				axis = Vector3(0, 0, 1)
		if str(c.get("axis", "")).begins_with("Negative"):
			axis = -axis
		if str(c.get("type", "")) == "swing":                   # along the limb itself: toward its farthest child
			var far := Vector3.ZERO
			for child in skeleton.get_bone_children(src):
				var at := skeleton.get_bone_rest(child).origin
				if at.length() > far.length():
					far = at
			axis = far.normalized() if far.length() > 1e-4 else axis
		_constraints.append({"dst": dst, "src": src, "type": str(c.get("type", "rotation")),
			"weight": float(c.get("weight", 1.0)), "axis": axis, "fitted": _quat(c.get("fitted", [0, 0, 0, 1]))})


static func _quat(v: Array) -> Quaternion:
	return Quaternion(float(v[0]), float(v[1]), float(v[2]), float(v[3])).normalized()


## How a guard strapped to a limb sits: along the limb, its outside away from the body. `out` is where the limb points at rest, arms held out;
## there its outside is up.
static func _strapped(out: Vector3, limb: Vector3) -> Basis:
	var side := out.lerp(Vector3.UP, smoothstep(0.7, 0.98, limb.dot(out)))
	side = (side - limb * side.dot(limb)).normalized()
	return Basis(side, limb, side.cross(limb)).orthonormalized()


func _apply_constraints() -> void:
	for c in _constraints:
		var dst: int = c["dst"]
		var src: int = c["src"]
		var w: float = c["weight"]
		var dst_rest: Quaternion = _rest_local_q[dst]
		var src_rest: Quaternion = _rest_local_q[src]
		var delta := src_rest.inverse() * skeleton.get_bone_pose_rotation(src)
		match str(c["type"]):
			"rotation":
				skeleton.set_bone_pose_rotation(dst, dst_rest * Quaternion.IDENTITY.slerp(delta, w))
			"swing":                                               # a plate goes where the limb points, but does not spin with it: a shoulder guard that did stood off like a wing
				var along: Vector3 = c["axis"]
				# counted from the pose it was fitted in, where it sits exactly, not from arms held out
				var fitted: Quaternion = c["fitted"]
				var turn := (_strapped(along, delta * along) * _strapped(along, fitted * along).inverse()).get_rotation_quaternion()
				skeleton.set_bone_pose_rotation(dst, dst_rest * turn * Quaternion.IDENTITY.slerp(fitted, w))
			"roll":
				var in_dst := dst_rest.inverse() * (src_rest * delta * src_rest.inverse()) * dst_rest
				var ax: Vector3 = c["axis"]
				var v := Vector3(in_dst.x, in_dst.y, in_dst.z)
				var p := ax * v.dot(ax)
				var twist := Quaternion(p.x, p.y, p.z, in_dst.w).normalized()
				skeleton.set_bone_pose_rotation(dst, dst_rest * Quaternion.IDENTITY.slerp(twist, w))
			"aim":
				skeleton.set_bone_pose_rotation(dst, dst_rest)
				var parent := skeleton.get_bone_parent(dst)
				var pg := skeleton.get_bone_global_pose(parent).basis.orthonormalized() if parent >= 0 else Basis.IDENTITY
				var dg := skeleton.get_bone_global_pose(dst)
				var from: Vector3 = (dg.basis.orthonormalized() * (c["axis"] as Vector3)).normalized()
				var to := (skeleton.get_bone_global_pose(src).origin - dg.origin).normalized()
				if to.length_squared() > 1e-10 and from.dot(to) < 0.999999:
					var aimed := Basis(Quaternion(from, to)) * dg.basis.orthonormalized()
					var local := (pg.inverse() * aimed).get_rotation_quaternion()
					skeleton.set_bone_pose_rotation(dst, dst_rest.slerp(local, w))
