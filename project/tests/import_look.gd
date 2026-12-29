# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A row of pictures of every imported hero in a folder: as it was put into its T, waiting, gathering, striking, hit, and in one of its own clips.
##
##   redot --path project --script res://tests/import_look.gd -- --heroes <folder of import-model folders, or one of them> --out <dir> [--play <pose attack>] [--clip <name>]
##
## Needs a screen, or `xvfb-run -a`: with --headless nothing is drawn. Writes <hero>.png. What to look for: palms down and toes ahead in the T, nothing torn at the shoulders, feet on the floor, a hand that closes the right way.

const SIZE := Vector2i(420, 560)
var _args := {}


func _initialize() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() else ""
	_main.call_deferred()


func _main() -> void:
	if DisplayServer.get_name() == "headless":
		print("FAIL this takes pictures: run it without --headless, on a screen or under `xvfb-run -a`")
		quit(1)
		return
	DirAccess.make_dir_recursive_absolute(str(_args["out"]))
	var from := str(_args["heroes"])
	var folders := [from] if DirAccess.dir_exists_absolute(from.path_join("bundle")) else Array(DirAccess.get_directories_at(from)).map(func(d): return from.path_join(d))
	root.size = SIZE
	for f: String in folders:
		if DirAccess.dir_exists_absolute(f.path_join("bundle")):
			await _one(f)
	quit()


func _one(folder: String) -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var hero := stage.spawn_actor(&"left_0", folder.path_join("bundle"))
	var foe := stage.spawn_actor(&"right_0", folder.path_join("bundle"))
	if hero == null or foe == null:
		print("FAIL ", folder)
		return
	for slot in [&"left_0", &"right_0"]:
		stage.actors[str(slot)].style = "light_quick"
		stage.fsms[str(slot)].configure_idle({"move": "idle_commanding", "after_action": true})
	var cam := Camera3D.new()
	cam.fov = 26
	stage.add_child(cam)
	var shots: Array[Image] = []
	hero.apply_pose({})
	shots.append(await _shot(cam, hero, 0.0))
	stage.step_tick(60)
	shots.append(await _shot(cam, hero, -0.5))
	if not stage.play_choreography(str(_args.get("play", "res://samples/demo/first_poses.yaml")), {}):
		print("FAIL poses ", folder)
	for t in [24, 18]:
		stage.step_tick(t)
		shots.append(await _shot(cam, hero, -0.5))
	stage.step_tick(12)
	shots.append(await _shot(cam, foe, 0.5))
	stage.step_tick(140)
	var clips := Array(DirAccess.get_files_at(folder.path_join("motions"))) if DirAccess.dir_exists_absolute(folder.path_join("motions")) else []
	var want := str(_args.get("clip", ""))
	for word in [want, "punch", "slash", "slice", "attack", "kick", "run", "walk", ""]:
		var got := clips.filter(func(c): return word in c)
		if got.is_empty() or (word == "" and want != ""):
			continue
		var id := str(got[0]).trim_suffix(".lumina_motion.json")
		stage.play_choreography({"version": 1, "id": "own", "duration_ticks": 60, "caster": "left_0", "target": "right_0", "tracks": {"clips": [{"t": 0, "actor": "caster", "clip": id, "duration": 60}]}}, {"motions_root": folder.path_join("motions")})
		for t in [18, 16]:
			stage.step_tick(t)
			shots.append(await _shot(cam, hero, -0.5))
		print(folder.get_file(), ": ", id)
		break
	var page := Image.create(SIZE.x * shots.size(), SIZE.y, false, Image.FORMAT_RGB8)
	for i in shots.size():
		page.blit_rect(shots[i], Rect2i(Vector2i.ZERO, SIZE), Vector2i(SIZE.x * i, 0))
	page.save_png(str(_args["out"]).path_join(folder.get_file() + ".png"))
	stage.queue_free()
	await process_frame


func _shot(cam: Camera3D, who: LuminaActor, side: float) -> Image:
	var mid := who.get_bone_world("hips").origin
	mid.y = maxf(0.9, who.get_bone_world("head").origin.y * 0.68)
	var ahead := who.get_forward().rotated(Vector3.UP, side)
	cam.global_position = mid + ahead * 5.0 + Vector3(0, 0.35, 0)
	cam.look_at(mid)
	cam.make_current()
	await process_frame
	await RenderingServer.frame_post_draw
	var im := root.get_texture().get_image()
	im.convert(Image.FORMAT_RGB8)
	return im
