# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Pass compiled hammer biped, serpent, and floating bundles followed by
## an optional existing directory for rendered frames. An optional fifth
## argument supplies a humanoid bundle with all three heavy guard clips.
## Append a winged and a multi-legged bundle to run the extended suite.
var hits := []
var failures := []
var stage: LuminaStage


func _initialize() -> void:
	run.call_deferred()


func check(ok: bool, label: String) -> void:
	if not ok:
		failures.append(label)


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 3:
		quit(2)
		return
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset("diamond_4v4")
	var target := stage.spawn_actor(&"left_1", args[4] if args.size() > 4 else "res://samples/compiled/characters/vroid_male")
	var observer := stage.spawn_actor(&"right_2", args[2])
	if observer == null or target == null:
		quit(2)
		return
	if args.size() > 4:
		target.style = "heavy_deliberate"
		var guard: LuminaActorFSM = stage.fsms["left_1"]
		for entry in [["","idle_unarmed"],["anime_sword_1h","idle_stance"],["anime_greatsword_2h","idle_two_handed"]]:
			if entry[0] != "":
				check(stage.equip_weapon(&"left_1", "res://samples/compiled/weapons/" + entry[0]), entry[0])
			var clip := guard.generated_clip("idle")
			check(clip != null and clip.id == entry[1] + "__heavy_deliberate", entry[1])
			guard.configure_idle({})
			var rest := guard.idle_pose(30)
			guard.configure_idle({"gestures":["adjust_grip"]})
			check((guard.idle_pose(30) != rest) == (entry[1] == "idle_stance"), entry[1] + " grip")
			stage.step_tick(30)
			if args[3] != "":
				await RenderingServer.frame_post_draw
				check(root.get_texture().get_image().save_png(args[3].path_join(entry[1] + ".png")) == OK, entry[1] + " capture")
		target.unequip_weapon()
		guard.configure_idle({"move":"idle_stance"})
		check(guard.generated_clip("idle").id.begins_with("idle_stance"), "explicit clip")
		guard.configure_idle({})
	observer.style = "light_quick"
	var watcher: LuminaActorFSM = stage.fsms["right_2"]
	var orbit := watcher.generated_clip("idle")
	check(orbit != null and orbit.id.begins_with("floating_orbit_idle"), "floating idle")
	stage.hit_frame.connect(func(_id, source, _target, _index, _pos):
		hits.append([stage.get_tick(), str(source)]))
	var cases := {"creature_hammer":args[0], "serpent_coil_strike":args[1]}
	if args.size() == 7:
		cases["winged_swoop_strike"] = args[5]
		cases["creature_bite_lunge"] = args[6]
	for move: String in cases:
		var fighter := stage.spawn_actor(&"right_1", cases[move])
		if fighter == null:
			quit(2)
			return
		fighter.style = "heavy_deliberate"
		var fsm: LuminaActorFSM = stage.fsms["right_1"]
		stage.configure_idle(&"right_1", {"phase_ticks":13, "after_action":true})
		check(fsm.generated_clip("idle") != null and fsm.generated_clip("hit_heavy") != null, move + " clips")
		var spec := {"version":1, "id":"creature_turn", "duration_ticks":120,
			"caster":"right_1", "target":"left_1",
			"return":{"actor":"caster","ticks":12,"arc":0.0,"reset_root":true,"afterimage":false},
			"tracks":{"pose":[{"actor":"caster","t":0,"open":1.0},{"actor":"caster","t":30,"open":0.0},
				{"actor":"caster","t":52,"open":0.0},{"actor":"caster","t":78,"open":1.0}],
			"camera":[{"t":0,"space":"world","pos":[0.5,4.5,12],"look_at":[0.5,1.3,0],"fov":26}],
			"moves":[{"actor":"caster","move":move,"t":12,"interruptible":true,"root_motion":false,
				"pursue":"target","hit":{"at":"contact","hit_index":1,"target":"target","target_reaction":"hit_light"}}]}}
		if move == "serpent_coil_strike":
			# The eel's snout extends beyond the head joint used to measure reach.
			var bite := LuminaMotionClip.load_clip(str(cases[move]).path_join("moves/" + move + "__heavy_deliberate.lumina_motion.json"))
			spec.tracks.moves[0].pursuit_gap_m = bite.reach_at_contact * fighter.hip_height() + 0.40
		for counter in [false, true]:
			if counter:
				spec.tracks.events = [{"t":30,"type":"hit_frame","id":"counter","source":"target",
					"target":"caster","hit_index":2,"target_reaction":"hit_heavy"}]
			hits.clear()
			if not stage.play_choreography(spec):
				failures.append(move + " play")
				continue
			var home := fighter.global_position
			var tick := 35 if counter else int(stage.spec.track("clips")[0].contact_tick)
			stage.step_tick(tick)
			var label := move + ("_counter" if counter else "_attack")
			check(hits == ([[30,"left_1"]] if counter else [[tick,"right_1"]]), label + " hits")
			check(fighter.global_position.distance_to(home) > .1, label + " displacement")
			check(watcher.last_base == watcher.idle_pose(tick), label + " waiting")
			if counter:
				check(fsm.state == &"hit_heavy" and fsm.overlay_weight > 0, label + " recoil")
			if args.size() > 3 and args[3] != "":
				await RenderingServer.frame_post_draw
				check(root.get_texture().get_image().save_png(args[3].path_join(label + ".png")) == OK, label + " frame")
			var position := fighter.global_position
			stage.seek_tick(tick)
			check(position.is_equal_approx(fighter.global_position), label + " replay")
			stage.step_tick(135 - tick)
			check(hits.size() == 1 and fsm.last_base == fsm.idle_pose(135), label + " recovery")
			check(fsm.state == &"idle" and fsm.offset.is_zero_approx()
				and home.distance_to(fighter.global_position) < .001, label + " home")
			print(label, " ", hits, " root drift ", home.distance_to(fighter.global_position))
			stage.stop_choreography()
		stage.remove_actor(&"right_1")
	stage.queue_free()
	await process_frame
	LuminaBundleLoader.clear_cache()
	print("CREATURE_TURN_FAILURES=", failures)
	quit(0 if failures.is_empty() else 1)
