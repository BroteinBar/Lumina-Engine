# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Move review frames: play motion clips one at a time on a fighter (with an optional opponent to
## show where contact lands) and save frames from fixed cameras. Generic: every input is an argument.
##
##   redot --path project --script res://tests/move_sheet.gd -- --out <dir> --bundle <character dir> \
##       --motions <dir of .lumina_motion.json> --clips a,b,c [--weapon <weapon dir>] [--grip two_handed] \
##       [--fingers greatsword_grip] [--target <character dir>] [--every 3] [--views side,front34] \
##       [--pose-fps 60] [--view-scale 1] [--w 960 --h 720]
##
## Writes <out>/<clip>_<view>_t<tick>.png and <out>/<clip>.json with the ticks, the clip's markers
## and per-tick numbers (striker and feet positions) for measurement.

var _args := {}

const VIEWS := {
	# yaw of the camera around the fighter, measured from the battle axis's side; distance; height
	"side": {"yaw": 0.0, "dist": 6.2, "height": 1.15, "fov": 34.0},
	"front34": {"yaw": 50.0, "dist": 6.0, "height": 1.25, "fov": 34.0},
	"back34": {"yaw": -130.0, "dist": 6.0, "height": 1.25, "fov": 34.0},
}


func _initialize() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() and not a[i + 1].begins_with("--") else "1"
	_main.call_deferred()


func _main() -> void:
	var out := str(_args.get("out", "user://move_sheet"))
	DirAccess.make_dir_recursive_absolute(out)
	root.size = Vector2i(int(_args.get("w", "960")), int(_args.get("h", "720")))
	var clips: PackedStringArray = str(_args.get("clips", "")).split(",", false)
	var views: PackedStringArray = str(_args.get("views", "side,front34")).split(",", false)
	var every := maxi(1, int(_args.get("every", "3")))
	var fails := 0
	for clip_id in clips:
		var clip := LuminaMotionClip.load_clip(str(_args["motions"]).path_join(clip_id + ".lumina_motion.json"))
		if clip == null:
			print("FAIL  missing clip ", clip_id)
			fails += 1
			continue
		var ticks := int(ceil(clip.duration_ticks())) + 1
		var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
		stage.auto_step = false
		stage.stage_theme_path = str(_args.get("theme", "res://samples/stages/twilight_ruins/stage_theme.yaml"))
		root.add_child(stage)
		await process_frame
		var act := stage.spawn_actor(&"left_0", str(_args["bundle"]))
		# a choreography needs an opponent; without --target it is there but hidden
		var opp := stage.spawn_actor(&"right_0", str(_args.get("target", _args["bundle"])))
		if opp != null and not _args.has("target"):
			opp.visible = false
		var weapon_track := []
		if _args.has("weapon"):
			stage.equip_weapon(&"left_0", str(_args["weapon"]))
			weapon_track.append({"t": 0, "actor": "caster", "grip_mode": str(_args.get("grip", "one_handed")),
				"finger_preset": str(_args.get("fingers", "sword_grip")), "blade_follow": "hand", "blade_trail": false})
		elif _args.has("fingers"):
			weapon_track.append({"t": 0, "actor": "caster", "finger_preset": str(_args["fingers"])})
		var chor := {"version": 1, "id": "move_sheet_" + clip_id, "duration_ticks": ticks + 2,
			"default_pose_fps": int(_args.get("pose-fps", "60")), "caster": "left_0", "target": "right_0",
			"tracks": {"clips": [{"t": 0, "actor": "caster", "clip": clip_id, "duration": ticks - 1, "blend_ticks": 0}],
				"weapon": weapon_track}}
		if not stage.play_choreography(chor, {"motions_root": str(_args["motions"])}):
			print("FAIL  play ", clip_id)
			fails += 1
			stage.queue_free()
			continue
		# the battle camera's side of the fighter: the side view looks from there
		var cam_side := (stage.camera.global_position - act.global_position)
		cam_side.y = 0.0
		stage.set_free_camera(true)
		var home := act.global_position
		var rows := []
		for t in ticks:
			if t > 0:
				stage.step_tick(1)
			if t % every != 0 and t != ticks - 1:
				continue
			var p := act.global_position
			# the fighter's battle facing (toward the opponent's side), not its camera-opened body
			var fwd := Vector3(signf(-home.x) if absf(home.x) > 0.01 else 1.0, 0.0, 0.0)
			for view in views:
				var v: Dictionary = VIEWS.get(view, VIEWS["side"])
				var side := Vector3(0, 0, signf(cam_side.z) if absf(cam_side.z) > 0.01 else 1.0)
				var dir := side.rotated(Vector3.UP, deg_to_rad(float(v["yaw"])) * fwd.x * side.z)
				# framed on the fighter's start so its travel shows
				var k := float(_args.get("view-scale", "1"))     # smaller bodies: a closer, lower camera
				var look := Vector3(home.x, float(v["height"]) * k, home.z) + fwd * 0.5 * k
				var cam: Camera3D = stage.camera
				cam.global_position = look + dir * float(v["dist"]) * k
				cam.look_at(look, Vector3.UP)
				cam.fov = float(v["fov"])
				await process_frame
				await process_frame
				root.get_texture().get_image().save_png(out.path_join("%s_%s_t%03d.png" % [clip_id, view, t]))
			var row := {"tick": t, "root": [p.x, p.y, p.z]}
			for b in ["rightHand", "leftHand", "rightFoot", "leftFoot", "head", "hips"]:
				if act.has_bone(b):
					var o := act.get_bone_world(b).origin
					row[b] = [snappedf(o.x, 0.001), snappedf(o.y, 0.001), snappedf(o.z, 0.001)]
			if act.weapon != null:
				var tip := act.get_socket_world("blade_tip").origin
				row["blade_tip"] = [snappedf(tip.x, 0.001), snappedf(tip.y, 0.001), snappedf(tip.z, 0.001)]
			rows.append(row)
		var f := FileAccess.open(out.path_join(clip_id + ".json"), FileAccess.WRITE)
		f.store_string(JSON.stringify({"clip": clip_id, "ticks": ticks, "markers": clip.markers, "rows": rows}, " "))
		f.close()
		print("move_sheet: %s %d ticks" % [clip_id, ticks])
		stage.queue_free()
		await process_frame
	quit(0 if fails == 0 else 1)
