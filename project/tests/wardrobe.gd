# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A dressed character standing and moving, for judging clothes: how they sit, hang and follow.
##
##   redot --path project --script res://tests/wardrobe.gd -- --bundle <dir> --out <dir> [--hair <dir>] [--weapon <dir>] [--style <id> --idle <move id>] [--w 900 --h 900]
##
## Writes stand_<yaw>.png, close_<view>.png and move_<state>_<tick>.png.

var _args := {}

const MOVES := [["dash_to_target", 10], ["dash_to_target", 24], ["evade", 8], ["hit_heavy", 8], ["hit_heavy", 22], ["guard", 20]]


func _initialize() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() and not a[i + 1].begins_with("--") else "1"
	_main.call_deferred()


func _shot(stage: LuminaStage, act: LuminaActor, name: String, yaw: float, dist: float, height: float, bone := "", fov := 26.0) -> void:
	var at := act.global_position
	var from := Basis(Vector3.UP, deg_to_rad(yaw)) * act.global_transform.basis.orthonormalized() * Vector3(0, 0, dist)
	var look := Vector3(at.x, height, at.z) if bone == "" else act.get_bone_world(bone).origin
	stage.camera.global_position = look + from + Vector3(0, 0.05, 0)
	stage.camera.look_at(look, Vector3.UP)
	stage.camera.fov = fov
	for _f in 4:
		await process_frame
	root.get_texture().get_image().save_png(str(_args["out"]).path_join(name + ".png"))


func _main() -> void:
	DirAccess.make_dir_recursive_absolute(str(_args["out"]))
	root.size = Vector2i(int(_args.get("w", "900")), int(_args.get("h", "900")))
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	stage.set_style_preset(str(_args.get("preset", "clean_cel")))
	await process_frame
	var act := stage.spawn_actor(&"left_0", str(_args["bundle"]))
	if act == null:
		push_error("no actor")
		quit(1)
		return
	if _args.has("hair"):
		act.equip_attachment(&"hair", str(_args["hair"]))
	if _args.has("weapon"):
		if not stage.equip_weapon(&"left_0", str(_args["weapon"])):
			push_error("weapon refused")
	if _args.has("style"):
		act.style = str(_args["style"])
		if not stage.fsms.left_0.configure_idle({"move": str(_args.get("idle", "")), "after_action": true}):
			push_error("idle settings refused")
	stage.step_tick(40)
	for yaw in [0, 35, 90, 180, 215]:
		await _shot(stage, act, "stand_%03d" % yaw, yaw, 4.6, 0.92)
	await _shot(stage, act, "close_front", 10, 2.1, 1.30)
	await _shot(stage, act, "close_back", 190, 2.1, 1.25)
	await _shot(stage, act, "close_arm", 60, 1.9, 1.15)
	for yaw in [20, 290]:                                    # how the hand closes on what it holds
		await _shot(stage, act, "hand_%03d" % yaw, yaw, 0.75, 0.0, "rightHand")
	for m in MOVES:
		stage.set_actor_state(&"left_0", &"idle")
		stage.step_tick(40)
		stage.set_actor_state(&"left_0", StringName(m[0]))
		stage.step_tick(int(m[1]))
		await _shot(stage, act, "move_%s_%02d" % m, 35, 4.6, 0.92)
	print("wardrobe: done")
	quit(0)
