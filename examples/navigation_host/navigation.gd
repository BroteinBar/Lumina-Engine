# SPDX-License-Identifier: MPL-2.0
extends Node
## Fixed-tick host acceptance. A rendered run samples two ticks per frame at a 30 FPS cap.
var stage: LuminaStage
var hits := []
var audio := []
var frames := []
var loads := []
var rendered := false
var last_frame := 0
var counts := []
var phase := "setup"


func advance(ticks: int) -> void:
	for i in ticks:
		stage.step_tick()
		if rendered and i % 2 == 1:
			await RenderingServer.frame_post_draw
			var now := Time.get_ticks_usec()
			if last_frame:
				frames.append((now-last_frame)/1000.0)
			last_frame = now


func encounter(paths: Array, opts: Dictionary, combo: String) -> bool:
	stage.ambient = null
	stage.stop_choreography()
	for wave in 2:
		phase = "wave " + str(wave)
		var start := Time.get_ticks_usec()
		if not stage.replace_wave(["right_0"] if stage.get_actor("right_0") else [],{"right_0":paths[1-wave]},12):
			return false
		loads.append((Time.get_ticks_usec()-start)/1000.0)
		if not stage.get_statuses("right_0").is_empty():
			return false
		await advance(12)
		if not stage.apply_status("right_0",{"id":"slow","category":"debuff","persistent":"ring"}):
			return false
		if not stage.update_status_stacks("right_0","slow",2):
			return false
		phase = "combo"
		hits.clear()
		audio.clear()
		if not stage.play_choreography(combo,opts):
			return false
		var camera_start := stage.camera.global_position
		await advance(60)
		if stage.camera.global_position.is_equal_approx(camera_start) or stage.get_statuses("right_0")[0].stacks != 2:
			return false
		if not stage.remove_status("right_0","slow") or not stage.get_statuses("right_0").is_empty():
			return false
		await advance(40)
		phase = "events"
		if hits != [36,54,70] or audio != [18,34,36,50,54,58,66,70,82]:
			return false
		stage.stop_choreography()
		phase = "revival"
		if not stage.set_actor_state("right_0","ko"):
			return false
		await advance(36)
		if not stage.revive_actor("right_0") or stage.revive_actor("right_0"):
			return false
		await advance(12)
		if not stage.apply_status("right_0",{"id":"ward","category":"buff"}):
			return false
	return true


func menus() -> bool:
	phase = "lobby"
	stage.clear_statuses("right_0")
	var actor := stage.get_actor("left_0")
	actor.unequip_weapon()
	var d := LuminaAmbientDirector.new()
	stage.ambient = d
	if not d.configure({"actors":{"left_0":["nod"],"right_0":["look_left"]}}):
		return false
	for side in [-1,1]:
		var id := "left_0" if side < 0 else "right_0"
		if not d.set_activity(id,"sit",Transform3D(Basis.IDENTITY,Vector3(.65*side,.65,0))):
			return false
	await advance(60)
	d.set_activity("right_0","stand",Transform3D.IDENTITY.translated(Vector3(-6,0,0)))
	for mode in ["inspect","reveal","offer"]:
		phase = mode
		if not stage.present_actor("left_0",mode,Transform3D.IDENTITY):
			return false
		if mode == "reveal":
			if not d.speak(actor,[{"tick":0,"mix":{"aa":.7}}],60):
				return false
			await advance(18)
			if not stage.skip_presentation() or actor.face.look_mode == "camera":
				return false
		elif mode == "offer":
			var item := MeshInstance3D.new()
			var box := BoxMesh.new()
			box.size = Vector3.ONE*.09
			item.mesh = box
			stage.add_child(item)
			if not d.hold_prop(item,actor):
				return false
			await advance(78)
			if not d.release_prop(item):
				return false
			item.queue_free()
		else:
			await advance(48)
	stage.end_presentation()
	await get_tree().process_frame
	return not stage.character_camera and stage.active_audio_loops().is_empty()


func run(paths: Array, opts: Dictionary, combo: String, cycles: int, draw: bool) -> bool:
	rendered = draw
	if rendered:
		Engine.max_fps = 30
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	add_child(stage)
	await get_tree().process_frame
	if not stage.register_status_visual("ring",load("res://status_ring.tscn")):
		return false
	if not stage.set_formation_preset("duel_1v1") or not stage.spawn_actor("left_0",paths[0]):
		return false
	stage.hit_frame.connect(func(_id,_from,_to,_i,_pos): hits.append(stage.get_tick()))
	stage.sfx_cue.connect(func(_cue,_pos): audio.append(stage.get_tick()))
	for cycle in cycles:
		frames.clear()
		loads.clear()
		if not await encounter(paths,opts,combo) or not await menus():
			return false
		counts.append(get_tree().get_node_count())
		frames.sort()
		print("LUMINA_NAV ",JSON.stringify({"cycle":cycle,"loads":loads,"nodes":counts.back(),
			"orphans":Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT),
			"memory":OS.get_static_memory_usage(),"frames":frames.size(),
			"p95":frames[ceili(.95*frames.size())-1] if rendered else 0,
			"median":frames[frames.size()/2] if rendered else 0,"max":frames.back() if rendered else 0}))
	phase = "cleanup"
	stage.queue_free()
	await get_tree().process_frame
	await get_tree().process_frame
	LuminaBundleLoader.clear_cache()
	return not is_instance_valid(stage) and counts.min() == counts.max() and Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT) == 0
