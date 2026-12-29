# SPDX-License-Identifier: MPL-2.0
extends Node
## Shared desktop and phone review. One rendered frame per two simulation ticks.
func run(paths: PackedStringArray, recipe: Dictionary, cycles: int, capture: String) -> bool:
	Engine.max_fps = 30
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	add_child(stage)
	await get_tree().process_frame
	var d := LuminaAmbientDirector.new()
	stage.ambient = d
	if not d.configure({"actors":{"left_0":["nod"],"right_0":["nod"]},"first_ticks":[36000,36000]}):
		return false
	var b := stage.spawn_actor(&"right_0",paths[1])
	if b == null:
		return false
	var misses := []
	d.transfer_failed.connect(func(_node,id): misses.append(id))
	for i in cycles:
		var start := Time.get_ticks_usec()
		if not stage.prewarm_actor(&"left_0",paths[i%paths.size()]):
			return false
		var ready := Time.get_ticks_usec()
		var a := stage.activate_prewarm(&"left_0")
		var active := Time.get_ticks_usec()
		if a == null or not d.set_activity("left_0","stand",Transform3D.IDENTITY):
			return false
		d.set_activity("right_0","stand",Transform3D.IDENTITY.translated(Vector3(-6,0,0)))
		stage.step_tick()
		var cup := MeshInstance3D.new()
		var mesh := CylinderMesh.new()
		mesh.top_radius = .047
		mesh.bottom_radius = .038
		mesh.height = .11
		cup.mesh = mesh
		stage.add_child(cup)
		if not d.hold_prop(cup,a):
			return false
		var seq := preload("res://addons/lumina/stage/lumina_presentation.gd").new()
		if not seq.start(stage,recipe,Transform3D.IDENTITY,{"cup":cup}):
			return false
		var frames := []
		var prior := Time.get_ticks_usec()
		var t := 0
		while seq.running():
			if t == 240:
				# Bring the second actor alongside for the exchange.
				d.set_activity("right_0","stand",Transform3D.IDENTITY.translated(Vector3(-.68,0,0)))
			for j in 2:
				if seq.running() and not seq.step():
					return false
				t += 1
			if not capture.is_empty() and t not in [48,124,200,280,320]:
				continue
			await RenderingServer.frame_post_draw
			var now := Time.get_ticks_usec()
			frames.append((now-prior)/1000.0)
			prior = now
			if not capture.is_empty() and t in [48,124,200,280,320]:
				get_viewport().get_texture().get_image().save_png(capture.path_join(str(i)+"_"+str(t)+".png"))
		stage.end_presentation()
		d.release_prop(cup)
		cup.queue_free()
		await get_tree().process_frame
		await get_tree().process_frame
		frames.sort()
		print("LUMINA_PRESENT ",JSON.stringify({"cycle":i,"prepare_ms":(ready-start)/1000.0,
			"activate_ms":(active-ready)/1000.0,"frames":frames.size(),"p95_ms":frames[ceili(.95*frames.size())-1],
			"median_ms":frames[frames.size()/2],"misses":misses.size(),"nodes":get_tree().get_node_count(),
			"orphans":Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT),"memory":OS.get_static_memory_usage()}))
	stage.queue_free()
	await get_tree().process_frame
	return misses.is_empty()
