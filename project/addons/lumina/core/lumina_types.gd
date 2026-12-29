# SPDX-License-Identifier: MPL-2.0
class_name LuminaTypes
extends RefCounted
## Shared enums, constants and tiny helpers for the Lumina runtime.
##
## Nothing here knows about any game: no HP, no damage, no turn order. Host games talk to Lumina
## only through LuminaStage commands and signals.

enum MaterialProfile { FACE, EYE, EYEBROW_LASH, HAIR, HAIR_FRONT, SKIN, CLOTH, METAL, EMISSIVE }
enum GripMode { ONE_HANDED, TWO_HANDED }
enum DebugView { COMPOSITE, CEL_ONLY, INK_ONLY, FACE_SDF }
enum ImpactMode { NONE, BW_INK, INVERTED, CHROMATIC_FLASH }

const TICK_RATE := 60
const TICK_SECONDS := 1.0 / 60.0

const PROFILE_NAMES := ["face", "eye", "eyebrow_lash", "hair", "hair_front", "skin", "cloth", "metal", "emissive"]
const IMPACT_MODE_NAMES := {"bw_ink": ImpactMode.BW_INK, "inverted": ImpactMode.INVERTED, "chromatic_flash": ImpactMode.CHROMATIC_FLASH}
const STYLE_PRESETS := ["clean_cel", "bold_ink"]

## VRM humanoid bone names usable in choreography `bones:` (camelCase, VRM 1.0 spelling).
const POSE_BONES := [
	"hips", "spine", "chest", "upperChest", "neck", "head", "leftEye", "rightEye", "jaw",
	"leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand",
	"rightShoulder", "rightUpperArm", "rightLowerArm", "rightHand",
	"leftUpperLeg", "leftLowerLeg", "leftFoot", "leftToes",
	"rightUpperLeg", "rightLowerLeg", "rightFoot", "rightToes",
]
const FINGER_JOINTS := [
	"ThumbMetacarpal", "ThumbProximal", "ThumbDistal",
	"IndexProximal", "IndexIntermediate", "IndexDistal",
	"MiddleProximal", "MiddleIntermediate", "MiddleDistal",
	"RingProximal", "RingIntermediate", "RingDistal",
	"LittleProximal", "LittleIntermediate", "LittleDistal",
]

## Canonical modular-equipment slots (character.yaml / skin.yaml / equip_attachment) and the
## canonical humanoid bone each slot snaps to with a BoneAttachment3D, so gear tracks 100% of mocap
## and IK motion. Mirrors compiler/lumina_compiler/schemas.py.
const ATTACHMENT_SLOTS := [
	"chest", "left_shoulder", "right_shoulder", "left_forearm", "right_forearm",
	"hips", "back", "head", "left_shin", "right_shin", "left_hand_shield", "left_hand", "right_hand", "hair",
]
const ATTACHMENT_BONES := [
	"chest", "leftUpperArm", "rightUpperArm", "leftLowerArm", "rightLowerArm",
	"hips", "head", "leftLowerLeg", "rightLowerLeg", "leftHand", "rightHand",
]
const ATTACHMENT_SLOT_DEFAULT_BONE := {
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
	"hair": "head",   # apart from "head", so a hat and hair are worn together
}


## Canonical bone for an attachment slot (the slot's default when the bundle/rig does not override).
static func attachment_slot_bone(slot: String) -> String:
	return str(ATTACHMENT_SLOT_DEFAULT_BONE.get(slot, "chest"))


static func profile_from_string(name: String) -> int:
	var i := PROFILE_NAMES.find(name)
	return i if i >= 0 else MaterialProfile.CLOTH


static func grip_mode_from_string(name: String) -> int:
	return GripMode.TWO_HANDED if name == "two_handed" else GripMode.ONE_HANDED


## camelCase VRM name -> PascalCase SkeletonProfileHumanoid name ("rightUpperArm" -> "RightUpperArm").
static func canonical_bone(vrm_name: String) -> String:
	return vrm_name.substr(0, 1).to_upper() + vrm_name.substr(1)


## Formation side of a slot: +1 for "left_*" (faces +X), -1 for "right_*" (faces -X).
static func slot_side(slot: String) -> float:
	return -1.0 if slot.begins_with("right") else 1.0


static func slot_index(slot: String) -> int:
	var parts := slot.split("_")
	return int(parts[parts.size() - 1]) if parts.size() > 1 else 0


## Ease curves used by every track (`linear|ease_in|ease_out|ease_in_out|step`).
static func ease(kind: String, x: float) -> float:
	x = clampf(x, 0.0, 1.0)
	match kind:
		"ease_in":
			return x * x
		"ease_out":
			return 1.0 - (1.0 - x) * (1.0 - x)
		"ease_in_out":
			return x * x * (3.0 - 2.0 * x)
		"step":
			return 1.0 if x >= 1.0 else 0.0
		_:
			return x


## Linear RGB(A) array from a rig/skin file -> Color in sRGB (what `source_color` uniforms expect).
static func srgb_color(arr: Variant, fallback := Color(1, 1, 1, 1)) -> Color:
	var c := linear_color(arr, fallback)
	var s := c.linear_to_srgb()
	s.a = c.a
	return s


static func linear_color(arr: Variant, fallback := Color(1, 1, 1, 1)) -> Color:
	if arr is Array and (arr as Array).size() >= 3:
		var a: Array = arr
		return Color(float(a[0]), float(a[1]), float(a[2]), float(a[3]) if a.size() > 3 else 1.0)
	if arr is Color:
		return arr
	return fallback


static func vec3(arr: Variant, fallback := Vector3.ZERO) -> Vector3:
	if arr is Array and (arr as Array).size() >= 3:
		var a: Array = arr
		return Vector3(float(a[0]), float(a[1]), float(a[2]))
	return fallback


## Euler degrees (YXZ, as authored in choreography) -> Quaternion.
static func euler_deg_to_quat(arr: Variant) -> Quaternion:
	var v := vec3(arr)
	var b := Basis.from_euler(Vector3(deg_to_rad(v.x), deg_to_rad(v.y), deg_to_rad(v.z)), EULER_ORDER_YXZ)
	return b.get_rotation_quaternion()


## Stable 32-bit string hash (FNV-1a) for deterministic per-actor phases and seeds.
static func stable_hash(s: String) -> int:
	var h := 2166136261
	for b in s.to_utf8_buffer():
		h = ((h ^ b) * 16777619) & 0xFFFFFFFF
	return h


static func round_vec3(v: Vector3, digits := 4) -> Array:
	var m := pow(10.0, digits)
	return [roundf(v.x * m) / m, roundf(v.y * m) / m, roundf(v.z * m) / m]


## One shared Shader per source string: VFX that built `Shader.new()` from inline code on every
## spawn paid a parse and compile each time (a visible hitch on hit frames).
static var _shader_cache := {}


static func shader_from_code(code: String) -> Shader:
	var key := hash(code)
	if not _shader_cache.has(key):
		var sh := Shader.new()
		sh.code = code
		_shader_cache[key] = sh
	return _shader_cache[key]


## Shaders by path, held for the life of the process. A VFX node that did `load(SHADER)` was the
## shader's only owner: when the last effect of a kind finished, the resource cache let it go, and
## the next spawn re-parsed and recompiled it on the main thread (~5 ms, a hitch on every ultimate).
static var _shader_paths := {}


static func shader(path: String) -> Shader:
	if not _shader_paths.has(path):
		_shader_paths[path] = load(path)
	return _shader_paths[path]


## What the renderer already knows about each surface of a mesh: {"size": the diagonal of its box, "bones": the binds that move a
## vertex of it (null if it cannot say)}. Read once and kept on the mesh.
static func surface_facts(mesh: Mesh) -> Array:
	if mesh.has_meta("lumina_facts"):
		return mesh.get_meta("lumina_facts")
	var out := []
	for i in mesh.get_surface_count():
		var d := RenderingServer.mesh_get_surface(mesh.get_rid(), i)
		var boxes: Array = d.get("bone_aabbs", [])
		var bones := {}
		for b in boxes.size():
			if (boxes[b] as AABB).size.x >= 0.0:
				bones[b] = true
		out.append({"size": (d.get("aabb", AABB()) as AABB).size.length(), "bones": bones if not boxes.is_empty() else null})
	mesh.set_meta("lumina_facts", out)
	return out
