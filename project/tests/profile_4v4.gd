# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Real-time 4v4 profile (generic: every input is a CLI argument).
##
##   redot --path project --script res://tests/profile_4v4.gd -- --out <dir> \
##       --bundles <dir>[,<dir>...] [--choreography aoe_ultimate_4v4] [--seconds 10] [--warmup 3] \
##       [--w 1920 --h 1080] [--weapon res://samples/compiled/weapons/anime_sword_1h]
##       [--trace-ticks 78,112] [--snap-ticks 4,8]
##
## Eight fighters (the bundles cycle over left_0..3 / right_0..3) play the choreography on a loop in
## real time with vsync off and no frame cap. After a warm-up (shader compilation, first spring
## settle) every frame records: wall time, script process time, CPU and GPU render time of the
## viewport, draw calls, primitives and objects. Writes <out>/profile.json and prints a summary.

var _args := {}


func _initialize() -> void:
	var a := OS.get_cmdline_user_args()
	for i in a.size():
		if a[i].begins_with("--"):
			_args[a[i].substr(2)] = a[i + 1] if i + 1 < a.size() and not a[i + 1].begins_with("--") else "1"
	_main.call_deferred()


func _pct(sorted: Array, p: float) -> float:
	if sorted.is_empty():
		return 0.0
	return float(sorted[mini(sorted.size() - 1, int(p * sorted.size()))])


func _stats(values: Array) -> Dictionary:
	var s := values.duplicate()
	s.sort()
	var total := 0.0
	for v in s:
		total += float(v)
	return {"mean": total / maxf(1.0, s.size()), "p50": _pct(s, 0.5), "p95": _pct(s, 0.95), "p99": _pct(s, 0.99),
		"max": float(s.back()) if not s.is_empty() else 0.0}


func _main() -> void:
	var out := str(_args.get("out", "user://profile_4v4"))
	DirAccess.make_dir_recursive_absolute(out)
	root.size = Vector2i(int(_args.get("w", "1920")), int(_args.get("h", "1080")))
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	Engine.max_fps = 0
	var bundles: PackedStringArray = str(_args.get("bundles", "res://samples/compiled/characters/seed_san")).split(",", false)
	var chor := str(_args.get("choreography", "aoe_ultimate_4v4"))
	var chor_path := chor if chor.contains("/") else "res://samples/choreography/%s.yaml" % chor
	var weapon := str(_args.get("weapon", "res://samples/compiled/weapons/anime_sword_1h"))
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.stage_theme_path = "res://samples/stages/twilight_ruins/stage_theme.yaml"
	# the profile steps the stage itself (one 60 Hz tick per rendered frame) so Lumina's own tick
	# cost (animation, IK, springs, faces, VFX updates) is timed directly
	stage.auto_step = false
	stage.perf_enabled = true
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset("diamond_4v4")
	var slots := [&"left_0", &"left_1", &"left_2", &"left_3", &"right_0", &"right_1", &"right_2", &"right_3"]
	var spawned := 0
	var load_t0 := Time.get_ticks_usec()
	for i in slots.size():
		if stage.spawn_actor(slots[i], bundles[i % bundles.size()]) != null:
			spawned += 1
			stage.equip_weapon(slots[i], weapon)
	var load_ms := (Time.get_ticks_usec() - load_t0) / 1000.0
	print("profile_4v4: %d actors loaded in %.0f ms" % [spawned, load_ms])
	if not stage.play_choreography(chor_path, {"loop": true}):
		print("FAIL  play_choreography %s" % chor_path)
		quit(1)
		return
	# scene inventory: mesh surfaces and material passes (draw-call sources), actors vs the rest
	var inv := {"actor_surfaces": 0, "actor_passes": 0, "other_surfaces": 0, "other_passes": 0, "transparent_passes": 0}
	var by_name := {}
	var stack: Array = [stage]
	while not stack.is_empty():
		var nd: Node = stack.pop_back()
		stack.append_array(nd.get_children())
		if nd is MeshInstance3D and (nd as MeshInstance3D).is_visible_in_tree() and (nd as MeshInstance3D).mesh != null:
			var mi := nd as MeshInstance3D
			var in_actor := false
			var up: Node = mi
			while up != null:
				if up is LuminaActor:
					in_actor = true
					break
				up = up.get_parent()
			for si in mi.mesh.get_surface_count():
				var m: Material = mi.get_active_material(si)
				var passes := 0
				while m != null:
					passes += 1
					if m is ShaderMaterial and str((m as ShaderMaterial).shader.code if (m as ShaderMaterial).shader else "").contains("blend_mix"):
						inv["transparent_passes"] += 1
					m = m.next_pass
				inv["actor_surfaces" if in_actor else "other_surfaces"] += 1
				inv["actor_passes" if in_actor else "other_passes"] += passes
				if in_actor:
					var nm := mi.name
					by_name[nm] = int(by_name.get(nm, 0)) + passes
	print("profile_4v4: inventory %s" % JSON.stringify(inv))
	print("profile_4v4: actor passes by mesh %s" % JSON.stringify(by_name))
	var vp := root.get_viewport_rid()
	RenderingServer.viewport_set_measure_render_time(vp, true)
	var warmup := float(_args.get("warmup", "3"))
	var seconds := float(_args.get("seconds", "10"))
	var t0 := Time.get_ticks_usec()
	while (Time.get_ticks_usec() - t0) / 1e6 < warmup:
		stage.step_tick(1)
		await process_frame
		if stage.get_tick() >= stage.get_duration_ticks() - 1:
			stage.play_choreography(chor_path, {"loop": true})
	var frame_ms := []
	var tick_at := []
	var tick_ms := []
	var process_ms := []
	var cpu_ms := []
	var gpu_ms := []
	var draws := []
	var prims := []
	var objects := []
	stage.get_perf_stats()          # drop the warm-up's counters
	var last := Time.get_ticks_usec()
	t0 = last
	var replays := 0
	while (Time.get_ticks_usec() - t0) / 1e6 < seconds:
		if _args.has("trace-ticks") and str(stage.get_tick() + 1) in str(_args["trace-ticks"]).split(","):
			stage.get_perf_stats()          # reset so the trace shows this tick alone
		var ts := Time.get_ticks_usec()
		tick_at.append(stage.get_tick() + 1)
		stage.step_tick(1)
		tick_ms.append((Time.get_ticks_usec() - ts) / 1000.0)
		if _args.has("trace-ticks") and str(tick_at.back()) in str(_args["trace-ticks"]).split(","):
			print("  trace tick %d: %.2f ms %s" % [tick_at.back(), tick_ms.back(), JSON.stringify(stage.get_perf_stats())])
		await process_frame
		if _args.has("snap-ticks") and replays < 2 and str(tick_at.back()) in str(_args["snap-ticks"]).split(","):
			# a frame from the first two plays: the second shows pooled VFX (afterimage ghosts) reused
			root.get_texture().get_image().save_png(out.path_join("snap_play%d_t%03d.png" % [replays, int(tick_at.back())]))
		var now := Time.get_ticks_usec()
		frame_ms.append((now - last) / 1000.0)
		last = now
		process_ms.append(Performance.get_monitor(Performance.TIME_PROCESS) * 1000.0)
		cpu_ms.append(RenderingServer.viewport_get_measured_render_time_cpu(vp))
		gpu_ms.append(RenderingServer.viewport_get_measured_render_time_gpu(vp))
		draws.append(Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME))
		prims.append(Performance.get_monitor(Performance.RENDER_TOTAL_PRIMITIVES_IN_FRAME))
		objects.append(Performance.get_monitor(Performance.RENDER_TOTAL_OBJECTS_IN_FRAME))
		if stage.get_tick() >= stage.get_duration_ticks() - 1:
			stage.get_perf_stats()          # so the replay line shows the restart tick alone
			var tp := Time.get_ticks_usec()
			stage.play_choreography(chor_path, {"loop": true})
			replays += 1
			if replays <= 2:
				var ph := stage.get_perf_stats()
				print("  replay start %.2f ms: %s" % [(Time.get_ticks_usec() - tp) / 1000.0, JSON.stringify(ph)])
	var phases := stage.get_perf_stats()
	# spike frames: more than twice the median frame, with the choreography tick they landed on
	var med := float(_stats(frame_ms)["p50"])
	var spikes := []
	for i in frame_ms.size():
		if float(frame_ms[i]) > 2.0 * med:
			spikes.append({"frame_ms": snappedf(frame_ms[i], 0.01), "tick": tick_at[i], "lumina_tick_ms": snappedf(tick_ms[i], 0.01),
				"render_cpu_ms": snappedf(cpu_ms[i], 0.01), "render_gpu_ms": snappedf(gpu_ms[i], 0.01)})
	print("profile_4v4: %d spike frames (> 2x median %.2f ms)" % [spikes.size(), med])
	for sp in spikes.slice(0, 12):
		print("  spike %s" % JSON.stringify(sp))
	var fs := _stats(frame_ms)
	var result := {
		"actors": spawned, "bundles": bundles, "choreography": chor, "resolution": [root.size.x, root.size.y],
		"frames": frame_ms.size(), "seconds": seconds, "fps_mean": 1000.0 / maxf(0.001, float(fs["mean"])),
		"load_ms": load_ms, "frame_ms": fs, "lumina_tick_ms": _stats(tick_ms), "process_ms": _stats(process_ms), "render_cpu_ms": _stats(cpu_ms), "render_gpu_ms": _stats(gpu_ms),
		"draw_calls": _stats(draws), "primitives": _stats(prims), "objects": _stats(objects),
		"video_mem_mb": Performance.get_monitor(Performance.RENDER_VIDEO_MEM_USED) / 1048576.0,
		"tick_phases_ms": phases, "spikes": spikes, "replays": replays, "adapter": RenderingServer.get_video_adapter_name(),
		"cpu": OS.get_processor_name(), "threads": OS.get_processor_count(),
	}
	var f := FileAccess.open(out.path_join("profile.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(result, "  "))
	f.close()
	print("profile_4v4: %.1f fps mean, frame p50 %.2f / p95 %.2f / p99 %.2f ms, lumina tick %.2f ms (p95 %.2f), render cpu %.2f gpu %.2f ms, %d draws, %d prims" % [
		result["fps_mean"], fs["p50"], fs["p95"], fs["p99"], result["lumina_tick_ms"]["mean"], result["lumina_tick_ms"]["p95"], result["render_cpu_ms"]["mean"],
		result["render_gpu_ms"]["mean"], int(result["draw_calls"]["mean"]), int(result["primitives"]["mean"])])
	var keys := phases.keys()
	keys.sort()
	for k in keys:
		if k != "ticks":
			print("  phase %-26s %.3f ms/tick" % [k, float(phases[k])])
	quit(0)
