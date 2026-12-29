# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Films one choreography between two dressed characters, a picture every few ticks, for judging an attack.
##
##   redot --path project --script res://tests/attack.gd -- --play <yaml> --motions <dir> --out <dir> --bundle <dir> --target <dir>
##         [--hair <dir>] [--weapon <dir>] [--target_hair <dir>] [--target_weapon <dir>] [--style <id>] [--idle <move>]
##         [--target_style <id>] [--target_idle <move>] [--every 2] [--measure] [--steps <file.json> --after 60 --max-handoff-metres 0.02] [--lean] [--only 330,390] [--close leftHand,rightFoot] [--w 1280 --h 720]
##
## `--steps` writes where hips and feet are on every tick and draws nothing (it runs without a display): for `lumina-compile check-footwork`.
## Writes f_<tick>.png and prints where the blade was, against the target's chest, on every hit.

var _args := {}
var _hip_was := Vector2.ZERO


func _initialize() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() and not a[i + 1].begins_with("--") else "1"
	_main.call_deferred()


func _dress(stage: LuminaStage, slot: StringName, pre: String, bundle: String) -> LuminaActor:
	var act := stage.spawn_actor(slot, bundle)
	if act == null:
		return null
	if _args.has(pre + "hair"):
		act.equip_attachment(&"hair", str(_args[pre + "hair"]))
	for dir in str(_args.get(pre + "wear", "")).split(",", false):    # whatever else is worn or carried: each says itself where
		act.equip_attachment(StringName(JSON.parse_string(FileAccess.get_file_as_string(dir.path_join("attachment_bundle.json"))).slot), dir)
	if _args.has(pre + "weapon") and not stage.equip_weapon(slot, str(_args[pre + "weapon"])):
		push_error("weapon refused")
	if _args.has(pre + "style"):
		act.style = str(_args[pre + "style"])
		if _args.has(pre + "idle") and not stage.fsms[slot].configure_idle({"move": str(_args[pre + "idle"]), "after_action": true}):
			push_error("idle settings refused")
	return act


func _main() -> void:
	var out := str(_args.get("out", "user://attack"))
	DirAccess.make_dir_recursive_absolute(out)
	root.size = Vector2i(int(_args.get("w", "1280")), int(_args.get("h", "720")))
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	stage.set_style_preset(str(_args.get("preset", "clean_cel")))
	await process_frame
	var hero := _dress(stage, &"left_0", "", str(_args["bundle"]))
	var foe := _dress(stage, &"right_0", "target_", str(_args["target"]))
	if hero == null or foe == null:
		push_error("no actor")
		quit(1)
		return
	stage.step_tick(40)
	if not stage.play_choreography(str(_args["play"]), {"motions_root": str(_args["motions"])}):
		quit(1)
		return
	stage.hit_frame.connect(func(_a, _b, _c, _d, _e):
		var chest := foe.get_anchor("chest")
		var tip := hero.get_socket_world("blade_tip").origin
		var near := Geometry3D.get_closest_point_to_segment(chest, hero.get_socket_world("blade_base").origin, tip)
		if bool(hero.weapon_bundle.get("pair", false)):       # whichever of the two is nearer made the cut
			var tip2 := hero.get_socket_world("other_blade_tip").origin
			var near2 := Geometry3D.get_closest_point_to_segment(chest, hero.get_socket_world("other_blade_base").origin, tip2)
			if near2.distance_to(chest) < near.distance_to(chest):
				near = near2
				tip = tip2
		print("hit at tick ", stage.get_tick(), ": blade to chest ", snappedf(near.distance_to(chest), 0.001), " m, tip ", tip, " chest ", chest))
	if _args.has("steps"):
		var hits := []
		stage.hit_frame.connect(func(_a, _b, _c, _d, _e): hits.append(stage.get_tick()))
		var rows := []
		for t in stage.get_duration_ticks() + int(_args.get("after", "0")):
			stage.step_tick(1)
			var row := [stage.get_tick()]
			for bone in ["hips", "leftFoot", "rightFoot", "rightHand"]:
				var p := hero.get_bone_world(bone).origin
				row.append([snappedf(p.x, 0.0001), snappedf(p.y, 0.0001), snappedf(p.z, 0.0001)])
			var elbow := hero.get_bone_world("rightLowerArm").origin
			var bend := 0.0
			if hero.weapon != null:
				bend = rad_to_deg((hero.get_bone_world("rightHand").origin - elbow).angle_to(hero.get_socket_world("blade_tip").origin - hero.get_socket_world("blade_base").origin))
			var yaws := []                                    # how hips and shoulders are turned, in the hero's own frame
			for pair in [["leftUpperLeg", "rightUpperLeg"], ["leftUpperArm", "rightUpperArm"]]:
				var d := hero.get_bone_world(pair[0]).origin - hero.get_bone_world(pair[1]).origin
				yaws.append(snappedf(rad_to_deg(atan2(d.x, -d.z)), 0.1))
			rows.append(row + [snappedf(hero.burn, 0.001), snappedf(hero.smear, 0.001), snappedf(bend, 0.1)] + yaws)
		var f := FileAccess.open(str(_args["steps"]), FileAccess.WRITE)
		f.store_string(JSON.stringify({"ankle": hero._ankle_height, "hits": hits, "cuts": stage.spec.track("camera").filter(func(e): return bool(e.get("cut", false))).map(func(e): return int(e["t"])), "rows": rows}))
		f.close()
		print("steps: ", rows.size(), " ticks")
		if _args.has("max-handoff-metres"):
			var boundary := stage.get_duration_ticks()
			var limit := float(_args["max-handoff-metres"])
			if boundary < 1 or rows.size() <= boundary or limit <= 0 or not is_finite(limit):
				push_error("Handoff check needs --after >= 1 and a positive limit in metres")
				quit(1)
				return
			for i in range(1, 5):
				var a := LuminaTypes.vec3(rows[boundary - 1][i])
				var b := LuminaTypes.vec3(rows[boundary][i])
				var jump := a.distance_to(b)
				var bone_name: String = ["hips", "leftFoot", "rightFoot", "rightHand"][i - 1]
				print("handoff ", bone_name, " metres: ", jump)
				if not is_finite(jump) or jump > limit:
					push_error("Handoff displacement exceeds limit for " + bone_name)
					quit(1)
					return
		quit(0)
		return
	var every := int(_args.get("every", "2"))
	var only := str(_args.get("only", "0,999999")).split(",")          # --only 330,390 draws those ticks alone
	for t in range(0, stage.get_duration_ticks() + int(_args.get("after", "24")), every):
		stage.step_tick(every)
		if _args.has("measure"):
			var c := foe.get_anchor("chest")
			var a := hero.get_socket_world("blade_base").origin
			var b := hero.get_socket_world("blade_tip").origin
			print("m ", stage.get_tick(), " ", snappedf(Geometry3D.get_closest_point_to_segment(c, a, b).distance_to(c), 0.01), " tip ", b.snappedf(0.01), " feet ", snappedf(minf(hero.get_bone_world("leftFoot").origin.y, hero.get_bone_world("rightFoot").origin.y), 0.01), " wrists ", snappedf(hero.grip.last_wrist_bend.get("right", 0.0), 1), " ", snappedf(hero.grip.last_wrist_bend.get("left", 0.0), 1), " front ", _front(hero), " off ", snappedf(hero.grip.last_offhand_error, 0.01))
		if _args.has("lean"):                                 # how he leans in the picture, as `screen_cut` counts it: 0 flat, 90 upright, below 90 leaning like a slash /
			var cam := stage.camera
			var hip := cam.unproject_position(hero.get_bone_world("hips").origin)
			var head := cam.unproject_position(hero.get_bone_world("head").origin)
			var feet := cam.unproject_position((hero.get_bone_world("leftFoot").origin + hero.get_bone_world("rightFoot").origin) * 0.5)
			print("lean ", stage.get_tick(), " hips ", hip.round(), " head ", (head / root.get_visible_rect().size).snappedf(0.01), " at ", hero.get_bone_world("head").origin.snappedf(0.01), " neck ", snappedf(rad_to_deg((hero.get_bone_world("neck").origin - hero.get_bone_world("hips").origin).angle_to(Vector3.UP)), 1), " body ", snappedf(_angle(feet, head), 0.1), " back ", snappedf(_angle(hip, head), 0.1), " way ", snappedf(_angle(hip, _hip_was), 0.1), " cut ", stage.screen_fx.mat.get_shader_parameter("cut_dir"))
			_hip_was = hip
		if DisplayServer.get_name() == "headless":
			continue
		if _args.has("close"):                                # each named joint from two sides, effects hidden: seams and tears
			await _close_ups(stage, hero, out, t)
			continue
		if t > int(only[1]):
			break
		if t < int(only[0]):
			continue
		await process_frame
		await process_frame
		root.get_texture().get_image().save_png(out.path_join("f_%04d.png" % t))
	print("attack: done")
	quit(0)


func _angle(from: Vector2, to: Vector2) -> float:
	return fposmod(rad_to_deg(atan2(from.y - to.y, to.x - from.x)), 180.0)


func _close_ups(stage: LuminaStage, hero: LuminaActor, out: String, t: int) -> void:
	if hero.burn > 0.0:
		return
	stage._vfx_root.visible = false
	var was := stage.camera.global_transform
	var fov := stage.camera.fov
	for bone in str(_args["close"]).split(","):
		var at := hero.get_bone_world(bone).origin
		if bone.ends_with("Foot"):                           # where boot and trousers meet
			at = at.lerp(hero.get_bone_world(bone.replace("Foot", "LowerLeg")).origin, 0.35)
		var aside := Vector3.UP.cross(hero.get_forward()) * (1.0 if bone.begins_with("left") else -1.0)
		for k in 2:
			var from := (aside + hero.get_forward() * (0.6 if k == 0 else -0.8) + Vector3.UP * 0.25).normalized()
			stage.camera.global_transform = Transform3D(Basis(), at + from * 0.75).looking_at(at, Vector3.UP)
			stage.camera.fov = 32.0
			await process_frame
			await process_frame
			root.get_texture().get_image().save_png(out.path_join("c_%s%d_%04d.png" % [bone, k, t]))
	stage.camera.global_transform = was
	stage.camera.fov = fov
	stage._vfx_root.visible = true


## Where the weapon's front looks and its shaft points, and where the first hand is: a hammer that rolls over or wanders shows here.
func _front(hero: LuminaActor) -> String:
	var held := hero.get_socket_world("primary_grip")
	var own := (held.basis * hero.grip.socket_local("primary_grip").basis.inverse()).orthonormalized()
	return "%s shaft %s grip %s" % [own.z.snappedf(0.01), own.y.snappedf(0.01), held.origin.snappedf(0.01)]
