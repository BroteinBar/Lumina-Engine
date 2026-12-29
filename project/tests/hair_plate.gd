# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Comparison plate for base bodies x head attachments (generic: every input is a CLI argument).
##
##   redot --path project --script res://tests/hair_plate.gd -- \
##       --bases res://a,res://b --hairs res://h1,res://h2,own --out /tmp/plate [--views front,three_quarter]
##
## For every hair (an attachment bundle dir, or `own` = the bases as compiled), the bases stand
## side by side facing the camera, the hair is equipped on each (slot head), and one PNG per view
## is written: <out>/<hair index>_<hair name>_<view>.png. Checks print as PASS/FAIL lines.

var _args := {}
var _fails := 0


func _initialize() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() and not a[i + 1].begins_with("--") else "1"
	_main.call_deferred()


func _check(name: String, ok: bool, detail := "") -> void:
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", name, detail])
	if not ok:
		_fails += 1


func _main() -> void:
	var bases: PackedStringArray = str(_args.get("bases", "")).split(",", false)
	var hairs: PackedStringArray = str(_args.get("hairs", "own")).split(",", false)
	var out := str(_args.get("out", "user://plate"))
	var views: PackedStringArray = str(_args.get("views", "front,three_quarter")).split(",", false)
	DirAccess.make_dir_recursive_absolute(out)
	root.size = Vector2i(int(_args.get("w", "1280")), int(_args.get("h", "720")))
	for hi in hairs.size():
		var hair := hairs[hi]
		var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
		stage.auto_step = false
		root.add_child(stage)
		await process_frame
		var slots := [&"left_0", &"right_0"]
		var actors := []
		for bi in mini(bases.size(), 2):
			var act := stage.spawn_actor(slots[bi], bases[bi])
			_check("spawn_%d_%s" % [hi, bases[bi].get_file()], act != null)
			if act == null:
				continue
			if hair != "own":
				_check("equip_%d_%s_on_%s" % [hi, hair.get_file(), bases[bi].get_file()], stage.equip_attachment(slots[bi], hair))
			actors.append(act)
		stage.step_tick(1)
		var cam: Camera3D = stage.camera
		var head_y := 0.0
		for act in actors:
			head_y = maxf(head_y, (act as LuminaActor).get_bone_world("head").origin.y)
		for vi in views.size():
			var view := views[vi]
			var yaw := 0.0 if view == "front" else (35.0 if view == "three_quarter" else 90.0)
			for k in actors.size():
				var act: LuminaActor = actors[k]
				act.global_position = Vector3((-0.32 + 0.64 * k) if actors.size() > 1 else 0.0, 0.0, 0.0)
				act.rotation = Vector3(0.0, deg_to_rad(yaw), 0.0)
			stage.step_tick(1)          # springs settle a tick in the new pose
			var look := Vector3(0.0, head_y + 0.05, 0.0)
			cam.global_position = look + Vector3(0.0, 0.03, 2.6)
			cam.look_at(look, Vector3.UP)
			cam.fov = 26.0
			for _f in 4:
				await process_frame
			var png := out.path_join("%02d_%s_%s.png" % [hi, hair.get_file() if hair != "own" else "own", view])
			var err := root.get_texture().get_image().save_png(png)
			_check("frame_%s" % png.get_file(), err == OK)
		stage.queue_free()
		await process_frame
	print("hair_plate: %d failed" % _fails)
	quit(0 if _fails == 0 else 1)
