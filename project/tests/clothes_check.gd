# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Writes the hero's clothes as they really lie in the poses of a play, for `lumina-compile check-clothes`: the garments once, and
## where every bone is on each tick. Needs no picture and no graphics card.
##
##   redot --headless --path project --script res://tests/clothes_check.gd -- --play <yaml> --motions <dir> --bundle <dir> --target <dir> --out <dir>
##         [--every 6] [--style <id>] [--weapon <dir>]
const JOINTS := ["leftUpperLeg", "leftLowerLeg", "leftFoot", "rightUpperLeg", "rightLowerLeg", "rightFoot", "leftHand", "rightHand"]

var _args := {}


func _initialize() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() and not a[i + 1].begins_with("--") else "1"
	_main.call_deferred()


func _write(path: String, data: PackedByteArray) -> void:
	FileAccess.open(path, FileAccess.WRITE).store_buffer(data)


func _main() -> void:
	var out := str(_args["out"])
	DirAccess.make_dir_recursive_absolute(out)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var hero := stage.spawn_actor(&"left_0", str(_args["bundle"]))
	var foe := stage.spawn_actor(&"right_0", str(_args.get("target", _args["bundle"])))
	if hero == null or foe == null:
		quit(1)
		return
	if _args.has("weapon"):
		stage.equip_weapon(&"left_0", str(_args["weapon"]))
	if _args.has("style"):
		hero.style = str(_args["style"])
	stage.step_tick(40)
	if not stage.play_choreography(str(_args["play"]), {"motions_root": str(_args["motions"])}):
		quit(1)
		return
	var every := int(_args.get("every", "6"))
	var index := {"ticks": [], "meshes": {}}
	for t in range(0, stage.get_duration_ticks(), every):
		stage.step_tick(every)
		await process_frame
		if hero.burn > 0.0:
			continue
		index["ticks"].append(t)
		var joints := PackedFloat32Array()
		for bone in JOINTS:
			var at: Vector3 = hero.global_transform.affine_inverse() * hero.get_bone_world(bone).origin
			joints.append_array([at.x, at.y, at.z])
		_write(out.path_join("joints_%04d.at" % t), joints.to_byte_array())
		for mi in hero.meshes:
			for s in mi.mesh.get_surface_count():
				var mat := mi.mesh.surface_get_material(s)
				var name := mat.resource_name if mat != null else ""
				if not (name.contains("garment__") or name.to_lower().contains("body") or name.to_lower().contains("glove")):
					continue
				if not index["meshes"].has(name):
					var arrays: Array = mi.mesh.surface_get_arrays(s)
					var n := (arrays[Mesh.ARRAY_VERTEX] as PackedVector3Array).size()
					index["meshes"][name] = {"points": n, "per_point": (arrays[Mesh.ARRAY_WEIGHTS] as PackedFloat32Array).size() / n, "binds": mi.skin.get_bind_count()}
					_write(out.path_join(name + ".points"), (arrays[Mesh.ARRAY_VERTEX] as PackedVector3Array).to_byte_array())
					_write(out.path_join(name + ".triangles"), (arrays[Mesh.ARRAY_INDEX] as PackedInt32Array).to_byte_array())
					_write(out.path_join(name + ".bones"), PackedInt32Array(Array(arrays[Mesh.ARRAY_BONES])).to_byte_array())
					_write(out.path_join(name + ".weights"), (arrays[Mesh.ARRAY_WEIGHTS] as PackedFloat32Array).to_byte_array())
				var where := PackedFloat32Array()         # one 3x4 matrix per bind, row by row
				for i in mi.skin.get_bind_count():
					var bone := mi.skin.get_bind_bone(i)
					if bone < 0:
						bone = hero.skeleton.find_bone(mi.skin.get_bind_name(i))
					var m := hero.skeleton.transform * hero.skeleton.get_bone_global_pose(bone) * mi.skin.get_bind_pose(i)
					for r in 3:
						where.append_array([m.basis.x[r], m.basis.y[r], m.basis.z[r], m.origin[r]])
				_write(out.path_join("%s_%04d.pose" % [name, t]), where.to_byte_array())
	FileAccess.open(out.path_join("index.json"), FileAccess.WRITE).store_string(JSON.stringify(index))
	print("clothes_check: %d poses, %d garments" % [index["ticks"].size(), index["meshes"].size()])
	quit(0)
