# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Pass a heavy hammer biped and optionally an existing frame directory after --.
const SAMPLE := "res://samples/choreography/boss_relay.yaml"
const HERO := "res://samples/compiled/characters/vroid_male"
const WEAPON := "res://samples/compiled/weapons/anime_sword_1h"
var stage: LuminaStage
var errors := []
var hits := []
var frames := ""


func _initialize() -> void:
	run.call_deferred()


func check(ok: bool, detail: String) -> void:
	if not ok:
		errors.append(detail)


func capture(label: String) -> void:
	if frames.is_empty():
		return
	await RenderingServer.frame_post_draw
	check(root.get_texture().get_image().save_png(frames.path_join(label + ".png")) == OK, "capture " + label)


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.is_empty():
		quit(2)
		return
	if args.size() > 1:
		frames = args[1]
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset("boss_4v1")
	for i in 4:
		var slot := StringName("left_%d" % i)
		var hero := stage.spawn_actor(slot, HERO)
		if hero == null:
			quit(2)
			return
		hero.style = "light_quick"
		if i in [1,2]:
			check(stage.equip_weapon(slot, WEAPON), "weapon")
	var boss := stage.spawn_actor(&"right_0",args[0],&"default",1.0/1.7)
	if boss == null:
		quit(2)
		return
	boss.style = "heavy_deliberate"
	stage.hit_frame.connect(func(_id, src, dst, index, pos):
		hits.append([stage.get_tick(),str(src),str(dst),index])
		check(pos.is_equal_approx(stage.get_actor(dst).get_anchor("chest")), "hit position"))
	if not stage.play_choreography(SAMPLE):
		quit(3)
		return
	var home := {}
	for id in stage.actors:
		home[id] = stage.actors[id].global_position
	stage.step_tick(50)
	check(hits == [[50,"right_0","left_0",1],[50,"right_0","left_3",1]], "ordered slam")
	check(stage._hitstop.has("left_0") and stage._hitstop.has("left_3") and not stage._hitstop.has("left_1"), "hitstop")
	check(stage.fsms.left_0.state == &"hit_heavy" and stage.fsms.left_3.state == &"hit_heavy", "victims")
	var effects := stage._vfx.filter(func(v): return v is LuminaHitImpact)
	check(effects.size() == 2, "simultaneous impacts")
	for fx in effects:
		check(fx._streaks.multimesh.instance_count == 9 and fx.get_child_count() == 4, "batched geometry")
	stage.step_tick(3)
	await capture("slam")
	stage.step_tick(32)
	await capture("reply")
	stage.step_tick(135)
	var played := hits.duplicate(true)
	check(hits.size() == 4 and hits[2] == [82,"left_1","right_0",2] and hits[3][1] == "left_2"
		and hits[3][2] == "right_0" and hits[3][0] > 85, "relay order")
	for id in home:
		check(stage.actors[id].global_position.distance_to(home[id]) < .002, "home " + id)
	stage.seek_tick(49)
	check(hits == played, "seek emitted")
	hits.clear()
	stage.step_tick(171)
	check(hits == played, "seek replay")
	var interrupted: Dictionary = LuminaYamlParser.parse_file(SAMPLE)
	interrupted.tracks.events = [{"t":27,"type":"hit_frame","source":"left_1","target":"caster",
		"hit_index":4,"id":"counter","target_reaction":"hit_light"}]
	hits.clear()
	check(stage.play_choreography(interrupted), "counter play")
	stage.step_tick(50)
	check(hits == [[27,"left_1","right_0",4]], "cancelled both hits")
	check(not stage._vfx.any(func(v): return v is LuminaHitImpact), "cancelled effects")
	stage.step_tick(170)
	check(hits.size() == 3, "independent replies")
	interrupted.tracks.moves[1].cancel_with_parent = true
	interrupted.tracks.moves[2].cancel_with_parent = true
	hits.clear()
	check(stage.play_choreography(interrupted), "conditional play")
	stage.step_tick(150)
	check(hits.size() == 1 and stage.spec.track("clips").size() == 1, "chain suppression")
	stage.seek_tick(20)
	check(stage.spec.track("clips").size() == 3, "rewind restores clips")
	hits.clear()
	stage.step_tick(130)
	check(hits.size() == 1 and stage.spec.track("clips").size() == 1, "repeat cancellation")
	stage.queue_free()
	await process_frame
	LuminaBundleLoader.clear_cache()
	print("BOSS_RELAY ", played, " failures=",errors)
	quit(0 if errors.is_empty() else 1)
