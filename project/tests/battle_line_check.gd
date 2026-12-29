# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A skill written for the front pair, played from all eight places at all enemies: the hit lands as far from the enemy as written, the
## body goes at the enemy, a shot shows both where it showed them (mirrored for the right team), and bystanders fade when asked.
##   redot --headless --path project --script res://tests/battle_line_check.gd

const CHARACTER := "res://samples/compiled/characters/seed_san"
const PLAY := {"version": 1, "id": "line_check", "duration_ticks": 70, "tracks": {
	"pose": [{"t": 0, "actor": "caster", "root": [0, 0, 0], "open": 0.0}, {"t": 20, "actor": "caster", "root": [1.4, 0, 0.2], "open": 0.0},
		{"t": 45, "actor": "caster", "root": [1.4, 0, 0.2], "open": 0.0}, {"t": 60, "actor": "caster", "root": [0, 0, 0], "open": 0.0}],
	"camera": [{"t": 0, "space": "viewpoint", "eye": [0.3, 1.1, 5.0], "aim": [0.4, 1.0, 0.0], "fov": 40, "z_flatten": 0.0}]}}

var _failed := 0


func _initialize() -> void:
	_run.call_deferred()


func _check(what: String, ok: bool, detail: Variant = "") -> void:
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", what, detail])
	_failed += 0 if ok else 1


func _look(stage: LuminaStage, me: String, foe: String) -> Dictionary:
	var a: LuminaActor = stage.actors[me]
	var b: LuminaActor = stage.actors[foe]
	var way := b.global_position - a.global_position
	var ahead := a.global_transform.basis.z
	var wide := stage.get_viewport().get_visible_rect().size.x
	var side := 1.0 if me.begins_with("left") else -1.0
	var at := []
	for who in [a, b]:
		at.append(0.5 + side * (stage.camera.unproject_position(who.global_position).x / wide - 0.5))
	return {"far": Vector2(way.x, way.z).length(), "off": rad_to_deg(Vector2(ahead.x, ahead.z).angle_to(Vector2(way.x, way.z))) * side, "me": at[0], "foe": at[1]}


func _run() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	for side in ["left", "right"]:
		for i in 4:
			stage.spawn_actor(StringName("%s_%d" % [side, i]), CHARACTER)
	stage.play_choreography(PLAY, {"caster": "left_0", "target": "right_0"})
	stage.step_tick(30)
	var written := _look(stage, "left_0", "right_0")
	stage.set_formation_preset("diamond_4v4")
	var worst := {"far": 0.0, "off": 0.0, "me": 0.0, "foe": 0.0}
	for side in [["left", "right"], ["right", "left"]]:
		for i in 4:
			for j in 4:
				var me := "%s_%d" % [side[0], i]
				var foe := "%s_%d" % [side[1], j]
				stage.play_choreography(PLAY, {"caster": me, "target": foe})
				stage.step_tick(30)
				var now := _look(stage, me, foe)
				for k in worst:
					worst[k] = maxf(worst[k], absf(now[k] - written[k]))
	_check("the hit lands as far from the enemy as written", worst.far < 0.02, worst.far)
	_check("the body goes at the enemy", worst.off < 1.0, worst.off)
	_check("both are where the shot had them", worst.me < 0.02 and worst.foe < 0.02, [worst.me, worst.foe])

	var home: Vector3 = stage.actors["left_2"].global_position
	stage.play_choreography(PLAY, {"caster": "left_2", "target": "right_1", "bystanders": "gone"})
	stage.step_tick(30)
	_check("bystanders are gone, the two are not", stage.actors["left_0"]._actor_opacity < 0.001 and stage.actors["right_3"]._actor_opacity < 0.001 \
		and stage.actors["left_2"]._actor_opacity > 0.999 and stage.actors["right_1"]._actor_opacity > 0.999)
	var away: LuminaActor = stage.actors["left_0"]
	var arm := away.get_bone_world("rightHand")
	stage.step_tick(5)
	_check("who is gone is not drawn and costs nothing", not away.visible and away.get_bone_world("rightHand") == arm and stage.actors["left_2"].visible)
	stage.step_tick(55)
	_check("everyone is drawn again", stage.actors.values().all(func(a): return a.visible))
	_check("everyone is back afterwards", stage.actors.values().all(func(a): return a._actor_opacity > 0.999))
	_check("and the caster at home", stage.actors["left_2"].global_position.distance_to(home) < 0.02, stage.actors["left_2"].global_position.distance_to(home))
	stage.play_choreography(PLAY, {"caster": "left_2", "target": "right_1", "bystanders": "stay"})
	stage.step_tick(90)
	var stayed := away.get_bone_world("rightHand").origin
	stage.play_choreography(PLAY, {"caster": "left_2", "target": "right_1", "bystanders": "gone"})
	stage.step_tick(90)
	_check("back in the same idle as if it had stayed", away.is_faded_out() == false and away.get_bone_world("rightHand").origin.distance_to(stayed) < 0.12, away.get_bone_world("rightHand").origin.distance_to(stayed))
	var wide: Dictionary = PLAY.duplicate(true)
	wide.tracks["events"] = [{"t": 25, "type": "hit_frame", "target_slots": ["right_1", "right_3"]}]
	stage.play_choreography(wide, {"caster": "left_2", "target": "right_1", "bystanders": "gone"})
	stage.step_tick(24)
	_check("everyone it hits stays in the picture", stage.actors["right_3"].visible and not stage.actors["right_0"].visible)
	var each: Dictionary = PLAY.duplicate(true)
	each.tracks["vfx"] = [{"t": 20, "type": "vfx_burst", "name": "mark", "style": "dust", "at": "target.root", "each": true, "duration": 30}]
	var marked := []
	stage.vfx_event.connect(func(_what, about): marked.append(str(about.at)))
	stage.play_choreography(each, {"caster": "left_2", "target": "right_1", "bystanders": "gone", "reaches": ["right_1", "right_3", "right_9"]})
	stage.step_tick(24)
	_check("what shows on each shows on all it reaches, and they stay in the picture", marked == ["right_1.root", "right_3.root"] \
		and stage.actors["right_3"].visible and not stage.actors["right_0"].visible, marked)
	marked.clear()
	stage.play_choreography(each, {"caster": "left_2", "target": "right_1"})
	stage.step_tick(24)
	_check("and on the target alone when the host names nobody", marked == ["right_1.root"], marked)
	stage.stop_choreography()
	stage.step_tick(1)
	var fresh: Vector3 = stage.camera.global_position
	stage.play_choreography(PLAY, {"caster": "right_1", "target": "left_3"})
	stage.step_tick(80)
	var last: Vector3 = stage.camera.global_position
	stage.stop_choreography()
	stage.step_tick(1)
	_check("whoever fought last, the camera rests on the middle of the field", stage.camera.global_position.distance_to(fresh) < 0.001 and absf(fresh.x) < 0.001, [fresh, stage.camera.global_position])
	stage.play_choreography(PLAY, {"caster": "right_1", "target": "left_3"})
	stage.step_tick(80)
	stage.stop_choreography(20)
	var way := []
	for i in 22:
		way.append(stage.camera.global_position)
		stage.step_tick(1)
	var most := 0.0
	for i in range(1, way.size()):
		most = maxf(most, (way[i] as Vector3).distance_to(way[i - 1]))
	_check("asked to glide, it goes home in small steps and arrives", most < 0.12 * last.distance_to(fresh) and stage.camera.global_position.distance_to(fresh) < 0.001, [snappedf(most, 0.001), snappedf(last.distance_to(fresh), 0.001)])
	stage.step_tick(2)
	_check("a stopped skill leaves nobody hidden", stage.actors.values().all(func(a): return a.visible))
	print("BATTLE_LINE_CHECK failed: %d" % _failed)
	quit(1 if _failed else 0)
