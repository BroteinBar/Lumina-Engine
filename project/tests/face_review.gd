# SPDX-License-Identifier: MPL-2.0
extends Node
## Deterministic facial pose review. Bundles must be readable by LuminaBundleLoader.
const POSES := ["neutral", "half", "blink", "blinkLeft", "blinkRight", "left", "right",
	"up", "down", "aa", "ih", "ou", "ee", "oh", "happy", "angry", "sad", "surprised",
	"relaxed", "smile_blink", "speech_blink", "gaze_blink", "attack_blink", "hurt_blink", "victory_blink", "attack", "shout", "hurt", "defeat", "victory", "return"]
const MIXES := {
	"attack":{"angry":0.7,"ih":0.3}, "shout":{"angry":0.55,"aa":0.8},
	"hurt":{"sad":0.65,"oh":0.45}, "defeat":{"sad":0.8,"blink":1.0},
	"victory":{"happy":0.70,"ee":0.35},
}
const ANGLES := {"front": 0.0, "quarter": 35.0, "profile": 90.0, "battle": 0.0}

func pose(actor: LuminaActor, key: String) -> void:
	var face := actor.face
	face.reset()
	var expr: String = {"half":"blink", "smile_blink":"happy", "speech_blink":"aa",
		"return":"neutral"}.get(key, key)
	var gaze: Vector3 = {"gaze_blink":Vector3(0.3,0,1),"left":Vector3(0.3,0,1), "right":Vector3(-0.3,0,1),
		"up":Vector3(0,0.2,1), "down":Vector3(0,-0.2,1)}.get(key, Vector3.ZERO)
	var target := Vector3(NAN, NAN, NAN)
	if gaze != Vector3.ZERO:
		expr = "neutral"
		face.look_mode = "target"
		target = actor.get_anchor("head") + actor.normalized_world_basis(actor.bone_index("head")) * gaze
	var combined := key.ends_with("_blink")
	face.blink_mode = "auto" if combined else "off"
	face.set_expression("neutral" if MIXES.has(key.trim_suffix("_blink")) else expr, 0.5 if key == "half" or key == "smile_blink" else 1.0, 1)
	var mix_key := key.trim_suffix("_blink")
	if MIXES.has(mix_key):
		face.set_expression_mix(MIXES[mix_key], 1)
	var tick := 0
	while combined and face.blink_weight(tick) < 1.0:
		tick += 1
	actor.update_rig(tick, false, target)


func review(bundle: String, output: String, full: bool = true, benchmark: bool = false, turn: bool = false) -> bool:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	add_child(stage)
	await get_tree().process_frame
	var actor := stage.spawn_actor(&"left_0", bundle)
	if actor == null:
		stage.queue_free()
		return false
	stage.step_tick(1)
	actor.global_position = Vector3.ZERO
	var head := actor.get_bone_world("head").origin
	var cam := stage.camera
	var ok := true
	DirAccess.make_dir_recursive_absolute(output)
	for view in ANGLES:
		actor.rotation.y = deg_to_rad(ANGLES[view])
		# A camera study teleports between angles. Discard momentum from the previous view.
		actor.reset_secondary()
		var far: bool = view == "battle"
		var aim := Vector3(0, head.y - (0.72 if far else -0.04), 0)
		cam.global_position = aim + Vector3(0,0,5.4 if far else 0.94)
		cam.look_at(aim, Vector3.UP)
		cam.fov = 26.0
		var poses: Array = POSES if full and view == "front" else ["neutral"]
		for key in poses:
			pose(actor, key)
			await RenderingServer.frame_post_draw
			var file := output.path_join("%s_%s.png" % [view, key])
			if get_viewport().get_texture().get_image().save_png(file) != OK:
				ok = false
	if turn:
		actor.face.reset()
		actor.rotation.y = 0.0
		actor.reset_secondary()
		var target := Vector3(0, head.y + 0.04, 0)
		cam.global_position = target + Vector3(0, 0, 0.94)
		cam.look_at(target, Vector3.UP)
		for tick in 91:
			actor.rotation.y = sin(tick * TAU / 60.0) * 0.75 if tick < 60 else 0.0
			actor.update_rig(tick, false, Vector3(NAN, NAN, NAN))
			if tick in [0, 15, 30, 45, 60, 90]:
				await RenderingServer.frame_post_draw
				var path := output.path_join("turn_%02d.png" % tick)
				if get_viewport().get_texture().get_image().save_png(path) != OK:
					ok = false
	if benchmark:
		actor.face.reset()
		var samples := []
		for frame in 140:
			var start := Time.get_ticks_usec()
			actor.rotation.y = sin(frame * 0.05) * 0.55
			if frame % 30 == 0:
				actor.face.set_expression_mix(MIXES["attack" if frame % 60 == 0 else "victory"], 6)
			actor.update_rig(frame, false, Vector3(NAN,NAN,NAN))
			await RenderingServer.frame_post_draw
			if frame >= 20:
				samples.append(float(Time.get_ticks_usec()-start)/1000.0)
		samples.sort()
		var report := {"bundle":bundle, "median_ms":samples[60], "p95_ms":samples[113],
			"draw_calls":Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME),
			"video_bytes":Performance.get_monitor(Performance.RENDER_VIDEO_MEM_USED),
			"texture_bytes":Performance.get_monitor(Performance.RENDER_TEXTURE_MEM_USED),
			"static_bytes":Performance.get_monitor(Performance.MEMORY_STATIC)}
		print("LUMINA_FACE ", JSON.stringify(report))
		var f := FileAccess.open(output.path_join("metrics.json"), FileAccess.WRITE)
		if f:
			f.store_string(JSON.stringify(report))
	stage.queue_free()
	await get_tree().process_frame
	# Each sample should have only its own textures resident.
	LuminaBundleLoader.clear_cache()
	await RenderingServer.frame_post_draw
	return ok
