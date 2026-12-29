# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Dump a skinned FBX / glTF animation as per-frame world joint positions and rotations (JSON).
## Reference measurement only: the numbers feed motion priors, the clips themselves are never shipped.
##
##   redot --headless --script scripts/motion_ref/fbx_dump.gd -- --out <dir> --fps 30 <file> [<file> ...]

func _initialize() -> void:
	_main.call_deferred()


func _main() -> void:
	var args := OS.get_cmdline_user_args()
	var out := "."
	var fps := 30.0
	var files := []
	var i := 0
	while i < args.size():
		match args[i]:
			"--out":
				out = args[i + 1]; i += 1
			"--fps":
				fps = float(args[i + 1]); i += 1
			_:
				files.append(args[i])
		i += 1
	DirAccess.make_dir_recursive_absolute(out)
	for f in files:
		_dump(str(f), out, fps)
	quit(0)


func _load_scene(path: String) -> Node:
	var doc: Variant = FBXDocument.new() if path.get_extension().to_lower() == "fbx" else GLTFDocument.new()
	var state: Variant = FBXState.new() if path.get_extension().to_lower() == "fbx" else GLTFState.new()
	if doc.append_from_file(path, state) != OK:
		return null
	return doc.generate_scene(state)


func _dump(path: String, out: String, fps: float) -> void:
	var scene := _load_scene(path)
	if scene == null:
		print("FAIL load ", path)
		return
	root.add_child(scene)
	var sk: Skeleton3D = scene.find_children("*", "Skeleton3D", true, false)[0]
	var ap: AnimationPlayer = scene.find_children("*", "AnimationPlayer", true, false)[0] if not scene.find_children("*", "AnimationPlayer", true, false).is_empty() else null
	var names := []
	var parents := []
	for b in sk.get_bone_count():
		names.append(sk.get_bone_name(b).get_slice(":", sk.get_bone_name(b).get_slice_count(":") - 1).trim_prefix("mixamorig_"))
		parents.append(sk.get_bone_parent(b))
	var anims := ap.get_animation_list() if ap != null else PackedStringArray()
	for an in anims:
		var anim := ap.get_animation(an)
		if anim.length <= 0.0:
			continue
		ap.play(an)
		var frames := []
		var n := int(floor(anim.length * fps)) + 1
		for k in n:
			ap.seek(minf(k / fps, anim.length), true)
			var fr := []
			var skx := sk.global_transform
			for b in sk.get_bone_count():
				var g := skx * sk.get_bone_global_pose(b)
				var bs := g.basis.orthonormalized()
				fr.append([g.origin.x, g.origin.y, g.origin.z, bs.x.x, bs.x.y, bs.x.z, bs.y.x, bs.y.y, bs.y.z, bs.z.x, bs.z.y, bs.z.z])
			frames.append(fr)
		var base := path.get_file().get_basename()
		var name := base if anims.size() == 1 else "%s__%s" % [base, an]
		var f := FileAccess.open(out.path_join(name.validate_filename() + ".json"), FileAccess.WRITE)
		f.store_string(JSON.stringify({"source": path.get_file(), "animation": an, "fps": fps, "names": names, "parents": parents, "frames": frames}))
		f.close()
		print("OK %s %s %d frames %d bones" % [path.get_file(), an, n, names.size()])
	scene.queue_free()
