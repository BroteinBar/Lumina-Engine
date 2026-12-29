# SPDX-License-Identifier: MPL-2.0
extends SceneTree

var failures := []
var checks := 0


func _initialize() -> void:
	run.call_deferred()


func check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		failures.append(label)


func run() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var bundle := "res://samples/compiled/characters/seed_san"
	var slot := &"right_0"
	var a := stage.spawn_actor(slot, bundle)
	var b := stage.spawn_actor(&"left_0", bundle)
	var play := {"version":1,"id":"wait","duration_ticks":90,"caster":"left_0","target":"right_0",
		"tracks":{"pose":[{"actor":"caster","t":0,"open":1.0}]}}
	check(stage.play_choreography(play), "play")
	stage.step_tick(1)
	var cam := stage.camera
	cam.look_at_from_position(Vector3(0,1,9), Vector3(0,1,0))
	var info := stage.ui_anchor(slot)
	if info.is_empty():
		print("Missing anchor ", failures)
		quit(1)
		return
	check(info.position == cam.unproject_position(a.get_anchor("head")), "projection")
	b.global_position = a.global_position
	var sizes := {slot:Vector2(80,20), &"left_0":Vector2(80,20)}
	var boxes := stage.layout_panels(sizes)
	check(boxes.size() == 2 and not boxes[slot].intersects(boxes.left_0), "collision")
	if boxes.has(slot):
		var reserved := [boxes[slot]]
		var moved := stage.layout_panels(sizes, reserved)
		check(moved.has(slot) and not moved[slot].intersects(reserved[0]), "reserved")
	check(stage.layout_panels(sizes, [], Rect2(0,0,30,30)).is_empty(), "no space")
	cam.rotate_y(PI)
	check(stage.ui_anchor(slot).is_empty(), "behind camera")
	cam.rotate_y(-PI)
	a.hide()
	check(stage.ui_anchor(slot).is_empty(), "hidden")
	a.show()
	var statuses := [{"id":"weak","category":"debuff"},{"id":"ward","category":"buff","persistent":"shell"},
		{"id":"slow","persistent":"mist","priority":5}]
	check(stage.register_status_visual("mist", load("res://samples/status_ring.tscn")), "register")
	check(stage.sync_statuses(slot, statuses), "sync")
	var ring: Node3D = stage._status_nodes[slot].slow.node
	check(ring.global_position.is_equal_approx(a.get_anchor("chest")), "ring follows")
	check(stage.apply_status(slot, {"id":"extra","persistent":"mist","priority":2}), "second ring")
	stage.apply_status(slot, {"id":"third","persistent":"mist","priority":9})
	check(stage._status_nodes[slot].size()==2 and not stage._status_nodes[slot].has("extra"), "suppression")
	stage.remove_status(slot, "third")
	check(stage._status_nodes[slot].has("extra"), "restored")
	stage.remove_status(slot, "extra")
	statuses[0].id = "changed"
	check(stage.get_statuses(slot)[0].id == "weak", "snapshot")
	check(stage.status_visuals(slot,1)[0].id == "slow" and stage.status_visuals(slot).size() == 2, "priority")
	check(not stage.sync_statuses(slot,[{"id":"a"},{"id":"a"}]) and stage.get_statuses(slot).size()==3, "atomic")
	check(stage.apply_status(slot,{"id":"weak","category":"debuff","stacks":3}) and stage.get_statuses(slot).size()==3, "refresh")
	check(stage.remove_status(slot,"ward") and stage.status_visuals(slot).size()==1, "remove")
	check(stage.update_status_stacks(slot,"weak",4) and stage.get_statuses(slot)[0].stacks == 4, "stack")
	check(not stage.update_status_stacks(slot,"weak",0), "invalid stack")
	stage.trigger_target_reaction(slot,&"ko")
	stage.step_tick(40)
	check(not ring.visible, "hide KO")
	var down: Vector3 = stage.fsms[slot].offset
	check(stage.play_choreography(play,{"preserve_ko":true}), "new turn")
	stage.seek_tick(30)
	check(stage.fsms[slot].state == &"ko" and stage.fsms[slot].offset == down, "seek KO")
	check(stage.get_statuses(slot).size()==2, "persistent")
	check(not stage.trigger_target_reaction(slot,&"hit_light"), "hold KO")
	check(stage.revive_actor(slot) and not stage.revive_actor(slot), "revive")
	stage.play_choreography(play,{"preserve_ko":true})
	check(stage.fsms[slot].state == &"idle", "revived turn")
	play.tracks.events = [{"t":4,"type":"sfx_loop","actor":"right_0","cue":"hum","duration_ticks":20}]
	check(stage.play_choreography(play), "loop play")
	stage.step_tick(5)
	var loops := stage.active_audio_loops()
	check(loops.size()==1 and loops[0].position == a.get_anchor("chest"), "loop position")
	stage.seek_tick(12)
	loops = stage.active_audio_loops()
	check(loops.size()==1 and loops[0].elapsed_ticks==8, "loop seek")
	stage.step_tick(12)
	check(stage.active_audio_loops().is_empty(), "loop end")
	stage.seek_tick(5)
	stage.trigger_target_reaction(slot,&"hit_heavy")
	check(stage.active_audio_loops().is_empty(), "interruption")
	stage.seek_tick(5)
	stage.remove_actor(slot)
	check(stage.active_audio_loops().is_empty(), "wave audio")
	check(not stage._status_nodes.has(slot) and not ring.is_inside_tree(), "release ring")
	check(stage.ui_anchor(slot).is_empty() and stage.get_statuses(slot).is_empty(), "remove actor")
	var replacement := stage.spawn_actor(slot,bundle)
	check(replacement.get_instance_id()!=info.actor_id and stage.get_statuses(slot).is_empty(), "wave")
	print("PANELS checks=",checks," failures=",failures)
	quit(0 if failures.is_empty() else 1)
