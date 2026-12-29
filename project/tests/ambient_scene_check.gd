# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Optional argument after -- is an existing capture directory.
var stage: LuminaStage
var frames := ""
var sequence := false
var failures := []
var starts := []


func _initialize() -> void:
	run.call_deferred()


func barrel(x: float) -> void:
	for band in [0.0, .1, .44]:
		var mesh := CylinderMesh.new()
		mesh.height = .54 if band == 0.0 else .046
		mesh.top_radius = .31 if band == 0.0 else .318
		mesh.bottom_radius = mesh.top_radius
		var mat := StandardMaterial3D.new()
		mat.albedo_color = Color("865133") if band == 0.0 else Color("342f35")
		mesh.material = mat
		var node := MeshInstance3D.new()
		node.mesh = mesh
		stage.add_child(node)
		node.position = Vector3(x * 1.08, .27 if band == 0.0 else band, -.09)


func capture(label: String) -> void:
	if frames == "":
		return
	stage.camera.position = Vector3(0, 1.8, 4.8)
	stage.camera.look_at(Vector3(0,.80,0))
	stage.camera.fov = 28
	await RenderingServer.frame_post_draw
	if root.get_texture().get_image().save_png(frames.path_join(label+".png")) != OK:
		failures.append(label)


func advance(count: int) -> void:
	for i in count:
		stage.step_tick()
		if sequence and stage.ambient.tick % 4 == 0:
			await capture("frame_%04d" % (stage.ambient.tick / 4))


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if not args.is_empty():
		frames = args[0]
		sequence = args.has("--sequence")
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var left := stage.spawn_actor(&"left_0", "res://samples/compiled/characters/vroid_male")
	var right := stage.spawn_actor(&"right_0", "res://samples/compiled/characters/vroid_female")
	var director := LuminaAmbientDirector.new()
	stage.ambient = director
	var cfg = JSON.parse_string(FileAccess.get_file_as_string("res://samples/ambient/gathering.json"))
	if left == null or right == null or not director.configure(cfg):
		quit(2)
		return
	director.special_started.connect(func(id, action, at): starts.append([id,action,at]))
	for a in [left,right]:
		var side := -1 if a == left else 1
		barrel(.68*side)
		director.set_activity(str(a.slot),"sit",Transform3D(Basis(Vector3.UP,-side*.58),Vector3(.68*side,.64,0)))
	await advance(20)
	await capture("seated")
	for a: LuminaActor in [left,right]:
		var hip := a.get_bone_world("hips").origin
		if absf(hip.y - .64) > .01:
			failures.append("hip %s" % hip)
	var seat := left.position
	for i in 990:
		await advance(1)
		if not starts.is_empty() and director.tick == starts.back()[2]+100:
			await capture(starts.back()[1])
		if not left.position.is_equal_approx(seat):
			failures.append("seat drift")
			break
	if starts.size() < 2:
		failures.append("no specials")
	var stand := Transform3D(Basis(Vector3.UP,.58),Vector3(-.38,0,.74))
	var finish := Transform3D(Basis(Vector3.UP,PI/2),Vector3(.87,0,.74))
	var route: Array = JSON.parse_string(FileAccess.get_file_as_string("res://samples/ambient/visit.json"))
	var cues := []
	var start := director.tick
	director.route_cue.connect(func(id,cue,t): cues.append([id,cue,t-start]))
	director.route_finished.connect(func(id,t): cues.append([id,"done",t-start]))
	if not director.play_route("left_0",route,{"aisle":stand,"counter":finish}):
		failures.append("route")
	if director.play_route("left_0",route,{"aisle":stand}):
		failures.append("missing anchor accepted")
	await advance(21)
	await capture("rising")
	await advance(21)
	if not left.transform.is_equal_approx(stand):
		failures.append("stand")
	await advance(18)
	await capture("walking")
	await advance(54)
	if not left.transform.is_equal_approx(finish):
		failures.append("walk")
	await advance(100)
	await capture("offer")
	await advance(170)
	if cues != [["left_0","footsteps",42],["left_0","offer",114],["left_0","done",384]]:
		failures.append("sequence " + str(cues))
	print("AMBIENT_SCENE ",starts," failures ",failures)
	stage.queue_free()
	await process_frame
	LuminaBundleLoader.clear_cache()
	quit(0 if failures.is_empty() else 1)
