# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Isolated clean-host smoke test for packaged Lumina SDK archives.
##
## Runs inside a temporary host project that contains ONLY the extracted SDK archive
## (addons/lumina and optionally addons/effekseer) plus this script and a minimal project.godot.
## It has zero access to the development project's res://samples/ or res://director/.

const STAGE_SCENE := "res://addons/lumina/stage/lumina_stage.tscn"


func _initialize() -> void:
	call_deferred("_run")


func _parse_args() -> Dictionary:
	var out := {
		"variant": "core",
		"report": "",
		"bundle": "",
		"choreography": "",
		"weapon": "",
		"motions_root": "",
	}
	var argv := OS.get_cmdline_user_args()
	var i := 0
	while i < argv.size():
		var k := argv[i]
		if i + 1 < argv.size():
			match k:
				"--variant":
					out["variant"] = argv[i + 1]
					i += 2
					continue
				"--report":
					out["report"] = argv[i + 1]
					i += 2
					continue
				"--bundle":
					out["bundle"] = argv[i + 1]
					i += 2
					continue
				"--choreography":
					out["choreography"] = argv[i + 1]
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
		i += 1
	return out


func _write_report(path: String, payload: Dictionary) -> void:
	if path == "":
		return
	var fh := FileAccess.open(path, FileAccess.WRITE)
	if fh != null:
		fh.store_string(JSON.stringify(payload, "  ") + "\n")
		fh.close()


func _run() -> void:
	var args := _parse_args()
	var errors: Array[String] = []
	var summary := {
		"ok": false,
		"variant": args["variant"],
		"effekseer_available": false,
		"samples_dir_present": DirAccess.dir_exists_absolute("res://samples"),
		"ticks_seen": [],
		"scenario_ran": false,
		"hit_frames": [],
		"action_completed": [],
		"teardown_clean": false,
		"errors": errors,
	}

	if summary["samples_dir_present"]:
		errors.append("Isolated host unexpectedly contains res://samples/")

	# 1. Verify optional Effekseer state.
	var eff_avail := LuminaEffekseerFx.available()
	summary["effekseer_available"] = eff_avail
	if str(args["variant"]) == "core" and eff_avail:
		errors.append("Core variant should load with Effekseer absent, but EffekseerEmitter3D is registered")

	if str(args["variant"]) == "effekseer":
		if not eff_avail:
			errors.append("Native variant failed to register EffekseerEmitter3D")
		elif OS.get_name() == "Linux" and not ClassDB.class_has_method("EffekseerEmitter3D", "advance"):
			errors.append("Missing manual native advancement on this host")

	# 2. Load and instantiate LuminaStage.
	var packed := load(STAGE_SCENE) as PackedScene
	if packed == null:
		errors.append("Failed to load " + STAGE_SCENE)
		_finish(args, summary, errors)
		return

	var stage := packed.instantiate() as LuminaStage
	if stage == null:
		errors.append("Instantiated root is not LuminaStage")
		_finish(args, summary, errors)
		return

	stage.auto_step = false
	root.add_child(stage)
	await process_frame

	# 3. Advance fixed ticks manually and verify tick_advanced signal.
	var ticks_seen: Array[int] = []
	var on_tick := func(t: int) -> void:
		ticks_seen.append(t)
	stage.tick_advanced.connect(on_tick)

	stage.step_tick(5)
	summary["ticks_seen"] = ticks_seen
	if ticks_seen != [1, 2, 3, 4, 5]:
		errors.append("Unexpected tick_advanced sequence: %s (expected [1, 2, 3, 4, 5])" % [str(ticks_seen)])

	# 4. Optional caller-supplied bundle + choreography scenario (external to SDK distribution).
	var bundle_dir := str(args["bundle"])
	var choreo_path := str(args["choreography"])
	if bundle_dir != "" and choreo_path != "":
		summary["scenario_ran"] = true
		var left_actor := stage.spawn_actor(&"left_0", bundle_dir, &"default")
		var right_actor := stage.spawn_actor(&"right_0", bundle_dir, &"default")
		if left_actor == null or right_actor == null:
			errors.append("Failed to spawn caller-supplied actors from " + bundle_dir)
		else:
			var weapon_dir := str(args["weapon"])
			if weapon_dir != "":
				if not stage.equip_weapon(&"left_0", weapon_dir):
					errors.append("Failed to equip caller-supplied weapon from " + weapon_dir)

			var ordered_events: Array[Dictionary] = []
			var hit_frames: Array[Dictionary] = []
			var completions: Array[Dictionary] = []

			stage.hit_frame.connect(func(action_id: StringName, caster_slot: StringName, target_slot: StringName, hit_index: int, _pos: Vector3) -> void:
				var rec := {
					"kind": "hit_frame",
					"tick": stage.get_tick(),
					"action_id": str(action_id),
					"caster": str(caster_slot),
					"target": str(target_slot),
					"hit_index": hit_index,
				}
				hit_frames.append(rec)
				ordered_events.append(rec)
			)
			stage.action_completed.connect(func(action_id: StringName, caster_slot: StringName) -> void:
				var rec := {
					"kind": "action_completed",
					"tick": stage.get_tick(),
					"action_id": str(action_id),
					"caster": str(caster_slot),
				}
				completions.append(rec)
				ordered_events.append(rec)
			)

			var opts := {}
			if weapon_dir != "":
				opts["weapon_bundle_dir"] = weapon_dir
			var motions_root := str(args["motions_root"])
			if motions_root != "":
				opts["motions_root"] = motions_root

			# Exercise failure recovery on the same loaded stage, including native hosts.
			var invalid := {"version": 1, "id": "missing_asset", "duration_ticks": 30,
				"caster": "left_0", "target": "right_0",
				"tracks": {"clips": [{"actor": "caster", "t": 0, "clip": "missing_host_fixture",
					"clip_path": "res://missing_host_fixture.lumina_motion.json"}]}}
			summary["missing_clip_rejected"] = not stage.play_choreography(invalid, opts) and stage.spec == null
			if not summary["missing_clip_rejected"]:
				errors.append("Missing clip left a live timeline")
			var ok_play := stage.play_choreography(choreo_path, opts)
			if not ok_play:
				errors.append("play_choreography returned false for " + choreo_path)
			else:
				var dur := stage.get_duration_ticks()
				var fx_path := "res://effects/ToonHit.efkefc"
				if eff_avail and FileAccess.file_exists(fx_path):
					var fx := LuminaEffekseerFx.new()
					stage.add_child(fx)
					if fx.setup(stage, {"effect": fx_path, "duration": 12}, 0, 0):
						summary["native_playing"] = fx._emitter.call("is_playing")
						if not summary["native_playing"]:
							errors.append("Native effect did not start")
						for i in 12:
							fx.step_tick()
						summary["native_finished"] = fx.is_finished()
					else:
						errors.append("Could not create the supplied native effect")
					fx.queue_free()
				stage.step_tick(dur + 8)
				if not hit_frames.is_empty():
					stage.seek_tick(int(hit_frames[0]["tick"]))
					summary["seek_tick"] = stage.get_tick()
				summary["hit_frames"] = hit_frames
				summary["action_completed"] = completions
				summary["ordered_events"] = ordered_events

				if hit_frames.is_empty():
					errors.append("Expected at least one hit_frame signal during scenario")
				if completions.size() != 1:
					errors.append("Expected exactly 1 action_completed signal, got %d" % completions.size())
				if not hit_frames.is_empty() and completions.size() == 1:
					var last_hit_tick := int(hit_frames[hit_frames.size() - 1]["tick"])
					var done_tick := int(completions[0]["tick"])
					if done_tick < last_hit_tick:
						errors.append("action_completed (%d) fired before final hit_frame (%d)" % [done_tick, last_hit_tick])
					if str(ordered_events[ordered_events.size() - 1]["kind"]) != "action_completed":
						errors.append("Final ordered event was not action_completed")

	# 5. Clean teardown verification.
	stage.queue_free()
	await process_frame
	await process_frame
	var teardown_clean := not is_instance_valid(stage)
	summary["teardown_clean"] = teardown_clean
	if not teardown_clean:
		errors.append("LuminaStage instance remained valid after queue_free()")

	LuminaBundleLoader.clear_cache()
	_finish(args, summary, errors)


func _finish(args: Dictionary, summary: Dictionary, errors: Array[String]) -> void:
	summary["ok"] = errors.is_empty()
	summary["errors"] = errors
	_write_report(str(args["report"]), summary)
	print("LUMINA_SDK_SMOKE=" + JSON.stringify(summary))
	quit(0 if errors.is_empty() else 1)
