# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Roster stills for compiled characters (generic: every input is a CLI argument).
##
##   redot --path project --script res://tests/roster_plate.gd -- \
##       --bundles <dir>,<dir> [--skins id,id] --out <dir> [--views front,bust34] [--preset clean_cel]
##
## Optional --cape DIR equips a back attachment and probes its spring response.
## Each bundle stands alone at the stage centre wearing its skin (default when not given) and is
## framed per view: `front` = head to hips facing the camera, `bust34` = a 3/4 head-and-shoulders
## close-up (the view where the fringe draws over the eyes), `side` = profile bust, `full` / `full34` / `full_side` / `full_back` = head to toe. One PNG per
## bundle and view: <out>/<index>_<bundle name>_<view>.png. Checks print as PASS/FAIL lines.

var _args := {}
var _fails := 0

const VIEWS := {
	"front": {"yaw": 0.0, "dist": 2.9, "drop": 0.34, "fov": 26.0},
	"bust34": {"yaw": 32.0, "dist": 1.15, "drop": 0.06, "fov": 26.0},
	"side": {"yaw": 80.0, "dist": 1.25, "drop": 0.06, "fov": 26.0},
	"full": {"yaw": 0.0, "dist": 5.4, "drop": 0.72, "fov": 26.0},
	"full34": {"yaw": 35.0, "dist": 5.4, "drop": 0.72, "fov": 26.0},
	"full_side": {"yaw": 90.0, "dist": 5.4, "drop": 0.72, "fov": 26.0},
	"full_back": {"yaw": 180.0, "dist": 5.4, "drop": 0.72, "fov": 26.0},
}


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
	var bundles: PackedStringArray = str(_args.get("bundles", "")).split(",", false)
	var skins: PackedStringArray = str(_args.get("skins", "")).split(",", false)
	var out := str(_args.get("out", "user://roster_plate"))
	var views: PackedStringArray = str(_args.get("views", "front,bust34")).split(",", false)
	DirAccess.make_dir_recursive_absolute(out)
	root.size = Vector2i(int(_args.get("w", "1280")), int(_args.get("h", "720")))
	for bi in bundles.size():
		var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
		stage.auto_step = false
		root.add_child(stage)
		stage.set_style_preset(str(_args.get("preset", "clean_cel")))
		await process_frame
		var skin := StringName(skins[bi] if bi < skins.size() else "default")
		var act := stage.spawn_actor(&"left_0", bundles[bi], skin)
		_check("spawn_%d_%s" % [bi, bundles[bi].get_file()], act != null)
		if act == null:
			stage.queue_free()
			continue
		_check("skin_%d_%s" % [bi, skin], act.apply_skin(skin) or skin == &"default")
		stage.step_tick(1)
		if _args.has("cape"):
			_check("equip_back", act.equip_attachment(&"back", str(_args["cape"])))
			var spring = act._attachments.get("back", {}).get("springs")
			_check("back_chain", spring != null and spring.joint_count() > 0)
			if spring != null and spring.joint_count() > 0:
				var sk: Skeleton3D = spring._skel()
				var joint: int = spring.driven_bones()[0]
				var before := sk.get_bone_pose_rotation(joint)
				for tick in 20:
					act.update_rig(tick, false, Vector3(NAN, NAN, NAN), Vector3(1.5, 0, 0))
				var angle := before.angle_to(sk.get_bone_pose_rotation(joint))
				_check("back_wind", is_finite(angle) and angle > 0.001, str(angle))
				act.reset_secondary()
		var head := act.get_bone_world("head").origin
		for view in views:
			var v: Dictionary = VIEWS.get(view, VIEWS["front"])
			act.global_position = Vector3.ZERO
			act.rotation = Vector3(0.0, deg_to_rad(float(v["yaw"])), 0.0)
			for _t in 3:
				stage.step_tick(1)          # springs settle in the new facing
			var look := Vector3(0.0, head.y + 0.04 - float(v["drop"]), 0.0)
			var cam: Camera3D = stage.camera
			cam.global_position = look + Vector3(0.0, 0.02, float(v["dist"]))
			cam.look_at(look, Vector3.UP)
			cam.fov = float(v["fov"])
			for _f in 4:
				await process_frame
			var png := out.path_join("%02d_%s_%s.png" % [bi, bundles[bi].get_file(), view])
			_check("frame_%s" % png.get_file(), root.get_texture().get_image().save_png(png) == OK)
		stage.queue_free()
		await process_frame
	print("roster_plate: %d failed" % _fails)
	quit(0 if _fails == 0 else 1)
