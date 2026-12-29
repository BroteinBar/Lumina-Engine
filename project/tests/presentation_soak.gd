# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Headless scene churn. Recreate the stage every four swaps and sample after deferred frees.
func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var ok := await soak()
	quit(0 if ok else 1)


func soak() -> bool:
	var folders := ["res://samples/compiled/characters/vroid_male","res://samples/compiled/characters/vroid_female"]
	var counts := []
	var memory := []
	var times := []
	for cycle in 8:
		var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
		stage.auto_step = false
		root.add_child(stage)
		var director := LuminaAmbientDirector.new()
		stage.ambient = director
		if not director.configure({"actors":{"left_0":["nod"]}}):
			return false
		for i in 4:
			if not stage.prewarm_actor(&"left_0",folders[i%2]):
				return false
			var start := Time.get_ticks_usec()
			var actor := stage.activate_prewarm(&"left_0")
			times.append(Time.get_ticks_usec()-start)
			if actor == null or not director.set_activity("left_0","stand",Transform3D.IDENTITY):
				return false
			var prop := Node3D.new()
			stage.add_child(prop)
			if not director.hold_prop(prop,actor):
				return false
			var seq := preload("res://addons/lumina/stage/lumina_presentation.gd").new()
			var recipe := {"actor":"left_0","beats":[{"mode":"offer","ticks":16,"drink":"cup"}]}
			if not seq.start(stage,recipe,Transform3D.IDENTITY,{"cup":prop}):
				return false
			for t in (8 if i%2 == 0 else 16):
				if not seq.step():
					return false
			seq.cancel()
			if not director.release_prop(prop):
				return false
			prop.queue_free()
			await process_frame
		stage.queue_free()
		await process_frame
		await process_frame
		if is_instance_valid(stage) or Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT) != 0:
			return false
		counts.append(get_node_count())
		memory.append(OS.get_static_memory_usage())
	times.sort()
	print("SOAK ",JSON.stringify({"nodes":counts,"memory":memory,"swaps":times.size(),"activate_p95_us":times[30]}))
	LuminaBundleLoader.clear_cache()
	return counts.min() == counts.max()
