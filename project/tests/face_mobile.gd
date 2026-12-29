# SPDX-License-Identifier: MPL-2.0
extends Node
## Standalone Android review. Only reads the archive packaged by face_mobile.py.
func _ready() -> void:
	run.call_deferred()

func run() -> void:
	var archive := ZIPReader.new()
	# Avoid repeated seeks inside a compressed APK asset.
	var local := FileAccess.open("user://review.zip", FileAccess.WRITE)
	local.store_buffer(FileAccess.get_file_as_bytes("res://review.bin"))
	local.close()
	if archive.open("user://review.zip") != OK:
		push_error("LUMINA_FACE archive read failed")
		return
	var bundles := PackedStringArray()
	for file in archive.get_files():
		var group := file.get_slice("/", 0)
		if not bundles.has(group):
			bundles.append(group)
		var path := "user://inputs/".path_join(file)
		DirAccess.make_dir_recursive_absolute(path.get_base_dir())
		var handle := FileAccess.open(path, FileAccess.WRITE)
		handle.store_buffer(archive.read_file(file))
		handle.close()
	archive.close()
	var cycles := int(ProjectSettings.get_setting("lumina_review/navigation_cycles",0))
	if cycles > 0:
		var host = load("res://navigation.gd").new()
		add_child(host)
		var paths := ["user://inputs/00_vroid_male","user://inputs/01_vroid_female"]
		var opts := {"motions_root":"user://inputs/motions","weapon_bundle_dir":"user://inputs/weapon"}
		var ok: bool = await host.run(paths,opts,"res://battle.yaml",cycles,true)
		print("LUMINA_NAV done ",ok," phase ",host.phase)
		get_tree().quit(0 if ok else 1)
		return
	if FileAccess.file_exists("res://presentation.json"):
		var probe = load("res://tests/presentation_probe.gd").new()
		add_child(probe)
		var recipe = JSON.parse_string(FileAccess.get_file_as_string("res://presentation.json"))
		var inputs := PackedStringArray()
		for bundle in bundles:
			inputs.append("user://inputs/"+bundle)
		var success: bool = await probe.run(inputs,recipe,6,"")
		print("LUMINA_PRESENT done ",success)
		get_tree().quit(0 if success else 1)
		return
	if ResourceLoader.exists("res://samples/ambient/room.gd"):
		await ambient_room(bundles)
		return
	if FileAccess.file_exists("res://battle.yaml"):
		await battle(bundles)
		return
	var tool = load("res://tests/face_review.gd").new()
	add_child(tool)
	for name in bundles:
		var dest := "user://results/".path_join(name)
		print("LUMINA_FACE start ", name)
		if not await tool.review("user://inputs/".path_join(name), dest, true, true):
			push_error("LUMINA_FACE failed " + name)
			return
	print("LUMINA_FACE done ", ProjectSettings.globalize_path("user://results"))
	get_tree().quit()

var _room: Node3D


func ambient_room(bundles: PackedStringArray) -> void:
	Engine.max_fps = 30
	_room = load("res://samples/ambient/room.gd").new()
	add_child(_room)
	await get_tree().process_frame
	if not _room.setup("user://inputs/"+bundles[0],"user://inputs/"+bundles[1]):
		push_error("LUMINA_ROOM setup failed")
		get_tree().quit(1)
		return
	for mode in ["lobby","inspect","reveal","offer","lobby"]:
		if not _room.show_screen(mode):
			push_error("LUMINA_ROOM switch failed")
			get_tree().quit(1)
			return
		var frames := []
		var prior := Time.get_ticks_usec()
		var start: int = _room.director.tick
		_remaining = 360 if mode == "lobby" else 240
		while _remaining > 0:
			await RenderingServer.frame_post_draw
			var now := Time.get_ticks_usec()
			frames.append((now-prior)/1000.0)
			prior = now
		frames.sort()
		print("LUMINA_ROOM ",JSON.stringify({"mode":mode,"frames":frames.size(),
			"ticks":_room.director.tick-start,"median":frames[frames.size()/2],
			"p95":frames[ceili(frames.size()*.95)-1],"max":frames.back(),
			"nodes":get_tree().get_node_count(),"orphans":Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT),
			"specials":_room.starts.size()}))
	get_tree().quit()


func spawn_roster(stage: LuminaStage, bundles: PackedStringArray) -> bool:
	for i in 8:
		var slot := ("left_" if i < 4 else "right_") + str(i % 4)
		var folder := "user://inputs/".path_join(bundles[i])
		var actor := stage.spawn_actor(slot, folder)
		if not actor:
			push_error("LUMINA_FACE spawn failed " + slot)
			return false
		if ProjectSettings.get_setting("lumina_review/compare_impacts", false):
			actor.style = "light_quick" if i in [1,6] else "heavy_deliberate"
			stage.configure_idle(slot, {"phase_ticks": i * 31, "gestures":["look_left","shift_weight","adjust_grip"]})
			if i == 1 and not stage.equip_weapon(slot, folder.path_join("weapon")):
				return false
		if i == 1 and FileAccess.file_exists(folder.path_join("head/attachment_bundle.json")):
			if not actor.equip_attachment(&"head", folder.path_join("head")):
				push_error("LUMINA_FACE head attachment failed")
				return false
	return true


func battle(bundles: PackedStringArray) -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	add_child(stage)
	await get_tree().process_frame
	stage.set_formation_preset("diamond_4v4")
	if not spawn_roster(stage, bundles):
		get_tree().quit(1)
		return
	DirAccess.make_dir_recursive_absolute("user://results")
	var times := []
	var draws := []
	var trace := []
	var opts := {}
	var weapon := "user://inputs/".path_join(bundles[1]).path_join("weapon")
	var combo := FileAccess.file_exists(weapon.path_join("weapon_bundle.json"))
	if combo:
		opts = {"weapon_bundle_dir":weapon,"styles":{"left_1":"light_quick"},"strict_clip_bounds":true}
	var hits := []
	stage.hit_frame.connect(func(_a,_c,_t,_i,_p): hits.append(stage.get_tick()))
	var pacing := bool(ProjectSettings.get_setting("lumina_review/pacing", false))
	if ProjectSettings.get_setting("lumina_review/realtime", false):
		await realtime_battle(stage, opts, hits, pacing, bundles)
		return
	var caps := [0, 30, 30, 0] if pacing else [Engine.max_fps]
	for trial in caps.size():
		Engine.max_fps = caps[trial]
		trace.clear()
		times.clear()
		draws.clear()
		for run_index in 2:
			hits.clear()
			if not stage.play_choreography("res://battle.yaml", opts):
				push_error("LUMINA_FACE invalid battle")
				return
			for tick in 210:
				var start := Time.get_ticks_usec()
				stage.step_tick(1)
				var stepped := Time.get_ticks_usec()
				await RenderingServer.frame_post_draw
				if run_index == 0 and tick in ([32,57,91,160] if combo else [12,64,95,160]):
					get_viewport().get_texture().get_image().save_png("user://results/battle_%03d.png" % tick)
				if run_index == 1:
					times.append((Time.get_ticks_usec() - start) / 1000.0)
					draws.append(Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME))
					trace.append({"tick":tick,"step_ms":(stepped-start)/1000.0,
						"frame_ms":times.back(),"draws":draws.back()})
		times.sort()
		var report := {"trace":trace,"hits":hits, "actors":stage.actors.size(), "frames":times.size(), "median_ms":times[105],
			"p95_ms":times[199], "max_ms":times.back(), "peak_draws":draws.max(),
			"video_bytes":Performance.get_monitor(Performance.RENDER_VIDEO_MEM_USED)}
		var filename := "metrics_%d.json" % trial if pacing else "metrics.json"
		if pacing:
			report["max_fps"] = Engine.max_fps
		var f := FileAccess.open("user://results/".path_join(filename), FileAccess.WRITE)
		f.store_string(JSON.stringify(report))
		f.close()
		if pacing:
			print("trial ", trial, " p95 ", report.p95_ms)
		else:
			print("LUMINA_FACE done ", JSON.stringify(report))
	if pacing:
		print("LUMINA_FACE done")
	get_tree().quit()

# One engine physics callback per simulation tick, independent of the display cap.
var _active_stage: LuminaStage
var _remaining := 0
var _capture_cost := false
var _step_us := 0


func _physics_process(_delta: float) -> void:
	if _remaining > 0:
		if _room != null:
			_room.step()
			_remaining -= 1
			return
		var start := Time.get_ticks_usec() if _capture_cost else 0
		_active_stage.step_tick(1)
		if _capture_cost:
			_step_us += Time.get_ticks_usec() - start
		_remaining -= 1


func realtime_battle(stage: LuminaStage, opts: Dictionary, hits: Array, pacing: bool, bundles: PackedStringArray) -> void:
	_active_stage = stage
	var caps := [0, 30, 30, 0] if pacing else [Engine.max_fps]
	var trials := int(ProjectSettings.get_setting("lumina_review/soak_trials", 0))
	if trials > 0:
		caps.resize(trials)
		caps.fill(30)
	var compare := bool(ProjectSettings.get_setting("lumina_review/compare_impacts", false))
	var vp := get_viewport().get_viewport_rid()
	if compare:
		RenderingServer.viewport_set_measure_render_time(vp, true)
		stage.perf_enabled = true
	var modes := ["idle", "full", "no_impact", "no_camera", "neither", "neither", "no_camera", "no_impact", "full", "idle"]
	var panels := bool(ProjectSettings.get_setting("lumina_review/panel_probe", false))
	var profiles := bool(ProjectSettings.get_setting("lumina_review/quality_trials", false))
	var widgets := {}
	var sizes := {}
	var reserved := [Rect2(0,0,400,48)]
	var collisions := 0
	var placements := 0
	var samples := 0
	if panels:
		modes = ["performance","balanced","quality","quality","balanced","performance"] if profiles else ["panels"]
		if profiles and trials > 0:
			modes.resize(trials)
			modes.fill("balanced")
		stage.register_status_visual("ring", load("res://status_ring.tscn"))
		for slot in stage.actors:
			stage.apply_status(slot, {"id":"mark","persistent":"ring"})
			var widget := ColorRect.new()
			widget.color = Color(0.1,0.85,0.6,0.9)
			widget.size = Vector2(85,18)
			add_child(widget)
			widgets[slot] = widget
			sizes[slot] = widget.size
	if compare:
		caps.resize(modes.size())
		caps.fill(30)
	for trial in caps.size():
		var mode: String = modes[trial] if compare else "normal"
		if profiles and trials > 0 and trial > 0:
			var incoming := {}
			for i in range(4,8):
				incoming["right_%d" % (i-4)] = "user://inputs/".path_join(bundles[i])
			var begin := Time.get_ticks_usec()
			if not stage.replace_wave(incoming.keys(), incoming, 8):
				push_error("LUMINA_RT wave failed")
				get_tree().quit(1)
				return
			for i in range(4,8):
				var slot := "right_%d" % (i-4)
				stage.get_actor(slot).style = "light_quick" if i == 6 else "heavy_deliberate"
				stage.configure_idle(slot, {"phase_ticks":i*31,"gestures":["look_left","shift_weight","adjust_grip"]})
				stage.apply_status(slot, {"id":"mark","persistent":"ring"})
			print("LUMINA_WAVE ", trial, " ", Time.get_ticks_usec() - begin)
			_remaining = 8
			while _remaining > 0:
				await RenderingServer.frame_post_draw
		if profiles:
			if not stage.set_quality_profile(mode):
				get_tree().quit(1)
				return
			placements = 0
			collisions = 0
			samples = 0
			await RenderingServer.frame_post_draw
		var scenario: Variant = "res://battle.yaml"
		var contact_ms := []
		var costs := []
		if compare:
			scenario = LuminaYamlParser.parse_file("res://battle.yaml")
			var last_move: Dictionary = scenario.tracks.moves.back()
			if mode in ["no_impact", "neither"]:
				last_move.erase("fx")
			if mode in ["no_camera", "neither"]:
				last_move.erase("camera_cues")
		Engine.max_fps = caps[trial]
		var intervals := []
		var draws := 0
		var elapsed := 0
		var sequences := []
		var slow_frames := []
		var worst_ms := 0.0
		# One warmup and three measured plays. Exclude setup between plays.
		for run_index in 4:
			hits.clear()
			if mode == "idle":
				stage.stop_choreography()
			elif not stage.play_choreography(scenario.duplicate(true) if compare else scenario, opts):
				push_error("LUMINA_RT invalid battle")
				get_tree().quit(1)
				return
			var start := Time.get_ticks_usec()
			var last := start
			_capture_cost = compare and run_index > 0
			if compare:
				stage.get_perf_stats()
			_step_us = 0
			_remaining = 210
			while _remaining > 0:
				if panels:
					var layout := stage.layout_panels(sizes,reserved)
					samples += 1
					placements += layout.size()
					var used := reserved.duplicate()
					for slot in widgets:
						widgets[slot].visible = layout.has(slot)
						if layout.has(slot):
							widgets[slot].position = layout[slot].position
							for rect in used:
								if rect.intersects(layout[slot]):
									collisions += 1
							used.append(layout[slot])
				await RenderingServer.frame_post_draw
				var now := Time.get_ticks_usec()
				if _capture_cost:
					var phases := stage.get_perf_stats()
					var end_tick := stage.get_tick()
					if end_tick >= 86 and end_tick <= 105 and last != start:
						costs.append([end_tick, _step_us / 1000.0,
							RenderingServer.viewport_get_measured_render_time_cpu(vp),
							RenderingServer.viewport_get_measured_render_time_gpu(vp),
							phases.get("vfx", 0.0) * phases.ticks,
							int(Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME))])
				_step_us = 0
				if run_index > 0 and last != start:
					var ms := (now - last) / 1000.0
					intervals.append(ms)
					if stage.get_tick() >= 86 and stage.get_tick() <= 105:
						contact_ms.append(ms)
					worst_ms = maxf(worst_ms, ms)
					if ms > 41.67:
						slow_frames.append([run_index, stage.get_tick(), ms])
					draws = maxi(draws, int(Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME)))
				last = now
			if run_index > 0:
				elapsed += last - start
				sequences.append(hits.duplicate())
		intervals.sort()
		if intervals.is_empty():
			push_error("LUMINA_RT no frame samples")
			get_tree().quit(1)
			return
		var report := {"trial": trial, "actors": stage.actors.size(), "max_fps": caps[trial],
			"physics_hz": Engine.physics_ticks_per_second, "measured_ticks": 630,
			"elapsed_s": elapsed / 1e6, "ticks_per_s": 630e6 / elapsed,
			"frames": intervals.size(), "hits": sequences, "peak_draws": draws,
			"median_ms": intervals[intervals.size() / 2],
			"p95_ms": intervals[ceili(intervals.size() * .95) - 1],
			"nodes": Performance.get_monitor(Performance.OBJECT_NODE_COUNT),
			"objects": Performance.get_monitor(Performance.OBJECT_COUNT),
			"resources": Performance.get_monitor(Performance.OBJECT_RESOURCE_COUNT),
			"orphans": Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT),
			"video_bytes": Performance.get_monitor(Performance.RENDER_VIDEO_MEM_USED)}
		report["mode"] = mode
		if profiles:
			report["render_scale"] = get_viewport().scaling_3d_scale
			report["msaa"] = get_viewport().msaa_3d
			report["ui_size"] = str(get_viewport().get_visible_rect().size)
		report["contact_ms"] = contact_ms
		if compare:
			# Separate records stay below the Android log line limit.
			for i in costs.size():
				for j in range(1, 5):
					costs[i][j] = snappedf(costs[i][j], .001)
			for start in range(0, costs.size(), 12):
				print("LUMINA_COST ", JSON.stringify({"trial":trial, "mode":mode,
					"offset":start, "samples":costs.slice(start, start+12)}))
		report["slow_frame_count"] = slow_frames.size()
		report["slow_frames"] = slow_frames.slice(0,6) if profiles else slow_frames
		report["worst_ms"] = worst_ms
		if ProjectSettings.get_setting("lumina_review/reload_roster", false):
			stage.stop_choreography()
			for slot in stage.actors.keys():
				stage.remove_actor(slot)
			LuminaBundleLoader.clear_cache()
			await get_tree().process_frame
			await RenderingServer.frame_post_draw
			report["empty_nodes"] = get_tree().get_node_count()
			report["empty_orphans"] = Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT)
			report["empty_video_bytes"] = Performance.get_monitor(Performance.RENDER_VIDEO_MEM_USED)
			if trial + 1 < caps.size() and not spawn_roster(stage, bundles):
				get_tree().quit(1)
				return
		var f := FileAccess.open("user://results/realtime_%d.json" % trial, FileAccess.WRITE)
		f.store_string(JSON.stringify(report))
		f.close()
		if panels:
			print("LUMINA_UI ", [samples, placements, collisions, stage._status_nodes.size()])
		print("LUMINA_RT ", JSON.stringify(report))
	get_tree().quit()
