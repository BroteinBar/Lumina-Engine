# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Distinct timeline regression test for LuminaStage:
## 1. Uneven batch step_tick(N) vs single-tick step_tick(1) equivalence (signals + snapshots).
## 2. Backward seek_tick() from post-completion to mid-action, verifying silence during seek,
##    is_completed() reset, and exact signal/snapshot reproduction on resumed stepping.
## 3. Negative seek_tick(-15) clamping to tick 0 and single action_completed emission past end.
##
## Run in an isolated host project (no res://samples/ required when CLI paths are supplied):
##   redot --headless --audio-driver Dummy --path <host_dir> --script res://timeline_regression.gd -- \
##     --bundle <char_dir> --weapon <weapon_dir> --motions-root <motions_dir> \
##     --choreography <choreo.yaml> --report <out.json>

const STAGE_SCENE := "res://addons/lumina/stage/lumina_stage.tscn"


func _initialize() -> void:
	call_deferred("_run")


func _parse_args() -> Dictionary:
	var out := {
		"bundle": "res://samples/compiled/characters/seed_san",
		"weapon": "res://samples/compiled/weapons/anime_sword_1h",
		"motions_root": "res://samples/compiled/motions",
		"choreography": "res://samples/choreography/combo_3hit_1h.yaml",
		"report": "",
	}
	var argv := OS.get_cmdline_user_args()
	var i := 0
	while i < argv.size():
		if i + 1 < argv.size():
			match argv[i]:
				"--bundle":
					out["bundle"] = argv[i + 1]
					i += 2
					continue
				"--weapon":
					out["weapon"] = argv[i + 1]
					i += 2
					continue
				"--motions-root":
					out["motions_root"] = argv[i + 1]
					i += 2
					continue
				"--choreography":
					out["choreography"] = argv[i + 1]
					i += 2
					continue
				"--report":
					out["report"] = argv[i + 1]
					i += 2
					continue
		i += 1
	return out


func _run() -> void:
	var args := _parse_args()
	var checks: Array[Dictionary] = []
	var failures: Array[String] = []

	var record := func(name: String, ok: bool, detail: String = "") -> void:
		checks.append({"name": name, "ok": ok, "detail": detail})
		if not ok:
			failures.append("%s: %s" % [name, detail])

	var packed := load(STAGE_SCENE) as PackedScene
	if packed == null:
		record.call("load_stage_scene", false, "Failed to load " + STAGE_SCENE)
		_finish(args, checks, failures)
		return

	var stage := packed.instantiate() as LuminaStage
	stage.auto_step = false
	root.add_child(stage)
	await process_frame

	var left := stage.spawn_actor(&"left_0", str(args["bundle"]), &"default")
	var right := stage.spawn_actor(&"right_0", str(args["bundle"]), &"default")
	record.call("spawn_actors", left != null and right != null, "left=%s right=%s" % [left != null, right != null])
	if left == null or right == null:
		_finish(args, checks, failures)
		return

	var eq_ok := stage.equip_weapon(&"left_0", str(args["weapon"]))
	record.call("equip_weapon", eq_ok, str(args["weapon"]))

	var hit_ticks: Array[int] = []
	var done_ticks: Array[int] = []
	stage.hit_frame.connect(func(_a: StringName, _c: StringName, _t: StringName, _idx: int, _pos: Vector3) -> void:
		hit_ticks.append(stage.get_tick())
	)
	stage.action_completed.connect(func(_a: StringName, _c: StringName) -> void:
		done_ticks.append(stage.get_tick())
	)

	var opts := {
		"weapon_bundle_dir": str(args["weapon"]),
		"motions_root": str(args["motions_root"]),
	}

	# --- Run A: Single-tick baseline (step_tick(1) x 108) ---
	var play_a := stage.play_choreography(str(args["choreography"]), opts)
	record.call("play_choreography_a", play_a, str(args["choreography"]))
	if not play_a:
		_finish(args, checks, failures)
		return

	var dur := stage.get_duration_ticks()
	var snap_a_70 := ""
	var snap_a_end := ""
	for _i in dur + 8:
		stage.step_tick(1)
		if stage.get_tick() == 70:
			snap_a_70 = JSON.stringify(stage.snapshot())
		if stage.get_tick() == dur:
			snap_a_end = JSON.stringify(stage.snapshot())

	var hits_a := hit_ticks.duplicate()
	var done_a := done_ticks.duplicate()
	record.call("single_tick_hits", hits_a == [36, 54, 70], "got %s" % [str(hits_a)])
	record.call("single_tick_completed_once", done_a == [dur], "got %s (dur=%d)" % [str(done_a), dur])

	# --- Run B: Uneven batch stepping (36, 18, 16, 30, 8) ---
	hit_ticks.clear()
	done_ticks.clear()
	stage.play_choreography(str(args["choreography"]), opts)
	stage.step_tick(36)
	stage.step_tick(18)
	stage.step_tick(16)
	var snap_b_70 := JSON.stringify(stage.snapshot())
	stage.step_tick(dur - 70)
	var snap_b_end := JSON.stringify(stage.snapshot())
	stage.step_tick(8)

	record.call("batch_hits_match", hit_ticks == hits_a, "batch=%s single=%s" % [str(hit_ticks), str(hits_a)])
	record.call("batch_completed_match", done_ticks == done_a, "batch=%s single=%s" % [str(done_ticks), str(done_a)])
	record.call("batch_snapshot_70_match", snap_b_70 == snap_a_70, "len_b=%d len_a=%d" % [snap_b_70.length(), snap_a_70.length()])
	record.call("batch_snapshot_end_match", snap_b_end == snap_a_end, "len_b=%d len_a=%d" % [snap_b_end.length(), snap_a_end.length()])

	# --- Run C: Backward seek from post-completion (108 -> 30), then resume stepping ---
	hit_ticks.clear()
	done_ticks.clear()
	stage.seek_tick(30)
	record.call("backward_seek_tick_30", stage.get_tick() == 30, "got %d" % stage.get_tick())
	record.call("backward_seek_silent", hit_ticks.is_empty() and done_ticks.is_empty(), "hits=%s done=%s" % [str(hit_ticks), str(done_ticks)])
	record.call("backward_seek_resets_completed", not stage.is_completed(), "is_completed=%s" % str(stage.is_completed()))

	stage.step_tick(40)  # lands on tick 70
	var snap_c_70 := JSON.stringify(stage.snapshot())
	stage.step_tick(dur - 70 + 25)  # step 25 ticks past completion
	record.call("backward_seek_resumed_hits", hit_ticks == hits_a, "resumed=%s expected=%s" % [str(hit_ticks), str(hits_a)])
	record.call("backward_seek_resumed_completed_once", done_ticks == [dur], "done=%s" % [str(done_ticks)])
	record.call("backward_seek_snapshot_70_match", snap_c_70 == snap_a_70, "len_c=%d len_a=%d" % [snap_c_70.length(), snap_a_70.length()])

	# --- Run D: Negative seek clamping (-15 -> 0) ---
	hit_ticks.clear()
	done_ticks.clear()
	stage.seek_tick(-15)
	record.call("negative_seek_clamps_to_0", stage.get_tick() == 0, "got %d" % stage.get_tick())
	record.call("negative_seek_silent", hit_ticks.is_empty() and done_ticks.is_empty(), "hits=%s done=%s" % [str(hit_ticks), str(done_ticks)])

	stage.queue_free()
	await process_frame
	await process_frame
	LuminaBundleLoader.clear_cache()
	_finish(args, checks, failures)


func _finish(args: Dictionary, checks: Array[Dictionary], failures: Array[String]) -> void:
	var payload := {
		"ok": failures.is_empty(),
		"checks_total": checks.size(),
		"checks_passed": checks.size() - failures.size(),
		"checks": checks,
		"failures": failures,
	}
	var report_path := str(args["report"])
	if report_path != "":
		var fh := FileAccess.open(report_path, FileAccess.WRITE)
		if fh != null:
			fh.store_string(JSON.stringify(payload, "  ") + "\n")
			fh.close()
	print("NEON_TIMELINE_REGRESSION=" + JSON.stringify(payload))
	quit(0 if failures.is_empty() else 1)
