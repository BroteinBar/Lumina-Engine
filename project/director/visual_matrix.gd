# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Visual test matrix: renders fixed portrait / turntable / style / skin / debug-view shots of the
## sample character to PNG (needs a real renderer — run without --headless).
##
##   redot --path project --rendering-driver vulkan --resolution 1280x720 \
##         --script res://director/visual_matrix.gd -- --out <dir> [--only <prefix>]
##
## Shots are written as <out>/<group>/<name>.png. Every shot poses the actor in a relaxed idle
## (arms down, slight elbow bend), places the camera relative to its head, and sets the hero light
## yaw relative to the camera, so the shots are comparable run to run.

const BUNDLE := "res://samples/compiled/characters/seed_san"
const WEAPONS := "res://samples/compiled/weapons/"
const IDLE := {
	"spine": [4, 0, 0], "chest": [2, 0, 0],
	"rightUpperArm": [0, 12, 70], "rightLowerArm": [0, 25, 0],
	"leftUpperArm": [0, -12, -70], "leftLowerArm": [0, -25, 0],
	"leftUpperLeg": [-4, 0, -2], "rightUpperLeg": [3, 0, 2], "leftLowerLeg": [6, 0, 0], "rightLowerLeg": [4, 0, 0],
}

var _args := {}
var stage: LuminaStage
var actor: LuminaActor
var out_dir := ""


func _initialize() -> void:
	_main.call_deferred()


func _main() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() and not a[i + 1].begins_with("--") else true
	out_dir = str(_args.get("out", "user://visual_matrix"))
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	stage.use_contour_compositor = not _args.has("no-contour")
	# painted sample stage theme (generic data); --stage-theme none keeps the procedural set
	var theme := str(_args.get("stage-theme", "res://samples/stages/twilight_ruins/stage_theme.yaml"))
	if theme != "none" and FileAccess.file_exists(theme):
		stage.stage_theme_path = theme
	if _args.has("msaa"):
		root.msaa_3d = int(_args["msaa"]) as Viewport.MSAA
	root.add_child(stage)
	await process_frame
	actor = stage.spawn_actor(&"left_0", str(_args.get("bundle", BUNDLE)))   # --bundle: any compiled character
	# --attachments "slot=res://path/to/bundle;slot2=res://path/to/bundle2": equip modular gear on
	# top of whatever the rig declares (rig-declared attachments equip automatically at spawn)
	var att_arg := str(_args.get("attachments", ""))
	if att_arg != "":
		for pair in att_arg.split(";"):
			var kv := pair.split("=")
			if kv.size() == 2:
				if not stage.equip_attachment(StringName(kv[0]), kv[1]):
					push_error("visual_matrix: failed to equip attachment %s from %s" % [kv[0], kv[1]])
	print("contour compositor: ", "absent" if stage.contour == null else ("enabled" if stage.contour.enabled else "disabled (no RenderingDevice)"))
	print("attachments equipped: ", actor.get_attachment_ids())
	if _args.has("turntable"):
		await _turntable(str(_args["turntable"]))
		stage.free()
		LuminaBundleLoader.clear_cache()
		LuminaMaterialFactory.clear_cache()
		quit()
		return
	var only := str(_args.get("only", ""))
	var shots := _shots()
	for s in shots:
		if only != "" and not str(s["name"]).begins_with(only):
			continue
		await _render(s)
	stage.free()
	LuminaBundleLoader.clear_cache()
	LuminaMaterialFactory.clear_cache()
	print("visual_matrix: done")
	quit()


func _shots() -> Array:
	var s := []
	for yaw in [-75, -35, 0, 35, 75]:
		s.append({"name": "turntable/bust_yaw_%+d" % yaw, "yaw": yaw, "frame": "bust", "light": 35})
	for ly in [-75, -35, 0, 35, 75]:
		s.append({"name": "turntable/face_light_%+d" % ly, "yaw": 0, "frame": "face", "light": ly, "light_sweep": true})
	s.append({"name": "turntable/full_front", "yaw": 0, "frame": "full", "light": 35})
	s.append({"name": "turntable/full_three_quarter", "yaw": 35, "frame": "full", "light": 35})
	s.append({"name": "turntable/full_back", "yaw": 180, "frame": "full", "light": 35})
	for preset in ["clean_cel", "bold_ink"]:
		s.append({"name": "styles/preset_%s_bust" % preset, "yaw": 30, "frame": "bust", "light": 35, "preset": preset})
		s.append({"name": "styles/preset_%s_full" % preset, "yaw": 30, "frame": "full", "light": 35, "preset": preset, "weapon": "anime_sword_1h"})
	for skin in _skins():
		s.append({"name": "styles/skin_%s_full" % skin, "yaw": 30, "frame": "full", "light": 35, "skin": skin})
		s.append({"name": "styles/skin_%s_bust" % skin, "yaw": 30, "frame": "bust", "light": 35, "skin": skin})
	var views := ["composite", "cel_only", "ink_only", "face_sdf"]
	for i in 4:
		s.append({"name": "styles/debug_%d_%s" % [i, views[i]], "yaw": 30, "frame": "face", "light": 55, "debug": i})
	s.append({"name": "styles/debug_2_ink_only_legs", "yaw": 60, "frame": "legs", "light": 35, "debug": 2})
	s.append({"name": "styles/debug_0_composite_legs", "yaw": 60, "frame": "legs", "light": 35, "debug": 0})
	s.append({"name": "styles/grip_1h_closeup", "yaw": 60, "frame": "hands", "light": 35, "weapon": "anime_sword_1h"})
	s.append({"name": "styles/grip_2h_closeup", "yaw": 60, "frame": "hands", "light": 35, "weapon": "anime_greatsword_2h", "guard": true})
	for expr in ["neutral", "blink", "angry", "surprised", "happy"]:
		s.append({"name": "expressions/%s" % expr, "yaw": 0, "frame": "face", "light": 35, "expression": expr})
	s.append({"name": "plate/battle_stance", "yaw": 20, "frame": "full", "light": 35,
	          "weapon": "anime_sword_1h", "guard": true})
	s.append({"name": "plate/face_yaw_0", "yaw": 0, "frame": "face", "light": 35})
	s.append({"name": "plate/face_yaw_p35", "yaw": 35, "frame": "face", "light": 35})
	s.append({"name": "plate/face_yaw_m75", "yaw": -75, "frame": "face", "light": 35})
	s.append({"name": "plate/hair_over_eyes", "yaw": -25, "frame": "face", "light": 35})
	return s


func _render(s: Dictionary) -> void:
	stage.set_style_preset(str(s.get("preset", "clean_cel")))
	actor.apply_skin(StringName(str(s.get("skin", "default"))))
	stage.set_debug_view(int(s.get("debug", 0)))
	if s.has("weapon"):
		if actor.get_weapon_id() != s["weapon"]:
			stage.equip_weapon(&"left_0", WEAPONS + str(s["weapon"]))
	elif actor.weapon != null:
		actor.unequip_weapon()
	actor.transform = Transform3D(Basis(Vector3.UP, deg_to_rad(float(s["yaw"]))), Vector3.ZERO)
	var pose := {}
	var src: Dictionary = IDLE.duplicate()
	if s.get("guard", false) or s.has("weapon"):
		src["rightUpperArm"] = [10, 40, 62]
		src["rightLowerArm"] = [0, 75, 0]
		src["rightHand"] = [0, 0, -20]
	for b in src:
		pose[b] = LuminaTypes.euler_deg_to_quat(src[b])
	actor.apply_pose(pose)
	actor.reset_motion()
	actor.reset_secondary()
	if s.has("expression"):
		actor.face.set_expression(str(s["expression"]), 1.0, 4)
	for i in 30:   # settle springs and the face
		actor.update_rig(1000 + i, false, Vector3(NAN, NAN, NAN))
	stage._update_contact_shadows()   # the matrix poses the actor directly, without stage ticks
	var head := actor.get_anchor("head")
	var cam_pos: Vector3
	var look: Vector3
	var fov := 30.0
	match str(s["frame"]):
		"face":
			look = head + Vector3(0, -0.02, 0)
			cam_pos = look + Vector3(0, 0.02, 0.62)
			fov = 26.0
		"bust":
			look = head + Vector3(0, -0.18, 0)
			cam_pos = look + Vector3(0, 0.05, 1.45)
			fov = 28.0
		"legs":
			look = Vector3(0, 0.45, 0)
			cam_pos = look + Vector3(0, 0.05, 1.3)
			fov = 30.0
		"hands":
			look = actor.get_bone_world("rightHand").origin + Vector3(0, 0.1, 0)
			cam_pos = look + Vector3(0, 0.08, 1.2)
			fov = 34.0
		_:
			look = Vector3(0, head.y * 0.52, 0)
			cam_pos = look + Vector3(0, 0.1, 4.2)
			fov = 30.0
	stage.free_camera = true   # keep the stage from moving our camera
	stage.camera_rig.apply({"pos": cam_pos, "look": look, "fov": fov, "roll": 0.0, "shake": Vector3.ZERO})
	if s.has("light_sweep"):
		# lighting-direction probe: swing the key relative to the camera
		stage.hero_light.clear_override()
		stage.hero_light.set_hero_angle(float(s["light"]))
		stage.hero_light.snap()
	else:
		# calibrated 60/40 oblique anime key, pinned in world space (az 45 / el 26)
		stage.hero_light.set_oblique_fixed(45.0, 26.0)
	stage.hero_light.step_tick(1)
	actor.set_z_flatten(0.0)
	await RenderingServer.frame_post_draw
	await RenderingServer.frame_post_draw
	var path := out_dir.path_join(str(s["name"]) + ".png")
	DirAccess.make_dir_recursive_absolute(path.get_base_dir())
	root.get_texture().get_image().save_png(path)
	print("shot ", s["name"])


## The subject's skins, default first (the matrix and turntable show only skins the bundle has).
func _skins() -> Array:
	var out := ["default"]
	var ids: Array = (actor.rig.get("skins", {}) as Dictionary).keys()
	ids.sort()
	for sid in ids:
		if str(sid) != "default":
			out.append(str(sid))
	return out


## 360-degree turntable for video: one degree per frame (6 s at 60 fps). FIXED-LIGHT
## turntable: the hero light is pinned to a fixed-world oblique key (azimuth 45 deg, elevation
## 26 deg) instead of chasing the camera, so cel shadows, Face SDF crescents, the angel ring and
## the rim sweep across the character as it rotates — the 60/40 oblique split stays readable from
## every angle. Frames 0-119 clean_cel / default, 120-239 bold_ink / default,
## 240-359 bold_ink / the bundle's second skin (azure_knight for the bundle).
## Rig-declared attachments (character.yaml `attachments:`) are equipped at spawn and ride along.
func _turntable(dir: String) -> void:
	var alt: String = _skins()[1] if _skins().size() > 1 else "default"
	DirAccess.make_dir_recursive_absolute(dir)
	if actor.weapon != null:
		actor.unequip_weapon()
	stage.hero_light.set_oblique_fixed(45.0, 26.0)
	stage.hero_light.step_tick(1)
	var pose := {}
	for b in IDLE:
		pose[b] = LuminaTypes.euler_deg_to_quat(IDLE[b])
	actor.reset_secondary()
	var segment := -1
	for i in 360:
		var seg := i / 120
		if seg != segment:
			segment = seg
			stage.set_style_preset("clean_cel" if seg == 0 else "bold_ink")
			actor.apply_skin(StringName(alt) if seg == 2 else &"default")
		actor.transform = Transform3D(Basis(Vector3.UP, deg_to_rad(float(i) - 20.0)), Vector3.ZERO)
		actor.apply_pose(pose)
		actor.update_rig(2000 + i, false, Vector3(NAN, NAN, NAN))
		stage._update_contact_shadows()
		var head := actor.get_anchor("head")
		var look := Vector3(0, head.y - 0.42, 0)
		stage.free_camera = true
		stage.camera_rig.apply({"pos": look + Vector3(0, 0.12, 2.6), "look": look, "fov": 30.0, "roll": 0.0, "shake": Vector3.ZERO})
		stage.hero_light.step_tick(1)
		actor.set_z_flatten(0.0)
		await RenderingServer.frame_post_draw
		root.get_texture().get_image().save_png(dir.path_join("frame_%04d.png" % i))
	print("turntable: 360 frames -> ", dir)
