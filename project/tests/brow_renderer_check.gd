# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## The brows that show through a fringe, on whichever renderer this runs with, at the highest quality setting.
##
##   redot --path project [--rendering-method gl_compatibility] --script res://tests/brow_renderer_check.gd -- --bundle <dir> --out <dir> [--hair <dir>]
##
## Writes with.png and without.png, the same frame with the effect on and taken off. Apart from the brows the two are the same picture: holes in
## the hero or a floor that is gone show up as a difference far from the face. Prints FAIL when they do.

func _initialize() -> void:
	_main.call_deferred()


func _main() -> void:
	var args := {}
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() else ""
	root.size = Vector2i(1280, 720)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_quality_profile("quality")
	var actor := stage.spawn_actor(&"left_0", str(args["bundle"]))
	if actor == null:
		print("FAIL the bundle did not load")
		quit(1)
		return
	if args.has("hair"):
		actor.equip_attachment(&"hair", str(args["hair"]))
	stage.step_tick(40)
	var head := actor.get_bone_world("head").origin
	var camera := stage.camera
	camera.fov = 26.0
	camera.global_position = head + actor.global_basis.z.normalized() * 2.2 + Vector3(0, 0.05, 0)
	camera.look_at(head - Vector3(0, 0.12, 0))
	var on := await _shot(str(args["out"]).path_join("with.png"))
	var found := _take_off(actor)
	var off := await _shot(str(args["out"]).path_join("without.png"))
	var at := camera.unproject_position(head + Vector3(0, 0.08, 0)) * Vector2(on.get_size()) / root.get_visible_rect().size
	var near := 0
	var far := 0
	for y in range(0, on.get_height(), 2):
		for x in range(0, on.get_width(), 2):
			var p := on.get_pixel(x, y)
			var q := off.get_pixel(x, y)
			if absf(p.r - q.r) + absf(p.g - q.g) + absf(p.b - q.b) > 0.08:
				if Vector2(x, y).distance_to(at) < 130.0:
					near += 1
				else:
					far += 1
	print("%s: %d brow materials, %d points differ at the face, %d elsewhere (face at %s)" % [RenderingServer.get_current_rendering_method(), found, near, far, at])
	if found == 0 or far > 40:
		print("FAIL the effect changes the picture away from the brows")
	quit(0)


func _take_off(node: Node) -> int:
	var n := 0
	if node is MeshInstance3D and node.mesh != null:
		for s in node.mesh.get_surface_count():
			var mat: Material = node.get_active_material(s)
			while mat != null:
				if mat.next_pass != null and str(mat.next_pass.get_meta("lumina_pass", "")) == "hair_over_eyes":
					mat.next_pass = null
					n += 1
				mat = mat.next_pass
	for c in node.get_children():
		n += _take_off(c)
	return n


func _shot(path: String) -> Image:
	for i in 6:
		await process_frame
	var img := root.get_texture().get_image()
	img.save_png(path)
	return img
