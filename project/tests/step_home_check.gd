# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A waiting pose that takes over after a skill does not drag the feet: they stay, take one step each and arrive.
## redot --headless --path project --script res://tests/step_home_check.gd -- BUNDLE
func _initialize() -> void:
	_go.call_deferred()


func _go() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var body := "res://samples/character/bundle"
	for given in OS.get_cmdline_user_args():
		body = given
	var a: LuminaActor = stage.spawn_actor(&"left_0", body)
	if a == null:
		quit(1)
		return
	stage.step_tick(2)
	stage.spec = LuminaChoreographySpec.new()
	stage.spec.settle_from = 100
	stage.spec.duration_ticks = 160
	var start: Dictionary = stage._ankles(a)
	a.global_position.y -= 0.12 * a.hip_height()               # knees bent, as in any stance: a straight leg reaches nowhere but down
	var bad := 0
	for shift in [Vector3(0.22, 0, 0.1), Vector3(0.03, 0, 0)]:
		stage._home_steps = {"to": {"left": start.left + shift, "right": start.right - shift * 0.8}}
		var last := start
		var slid := {"left": 0.0, "right": 0.0}
		var both := 0
		for t in range(100, 160):
			a.apply_pose({})
			a.put_foot("left", start.left)
			a.put_foot("right", start.right)
			stage._step_home(a, t)
			var now: Dictionary = stage._ankles(a)
			var up := 0
			for side in now:
				if now[side].y > start[side].y + 0.03:
					up += 1
				else:
					slid[side] += Vector2(now[side].x - last[side].x, now[side].z - last[side].z).length()
			both += int(up == 2)
			last = now
		var steps: bool = shift.length() > 0.1
		for side in last:
			if steps and (last[side].distance_to(stage._home_steps.to[side]) > 0.02 or slid[side] > 0.09):
				bad += 1
				printerr("STEP HOME FAIL: %s foot ends %.3f m off and slid %.2f m" % [side, last[side].distance_to(stage._home_steps.to[side]), slid[side]])
			if not steps and last[side].distance_to(start[side]) > 0.001:
				bad += 1
				printerr("STEP HOME FAIL: a step for a hand's breadth")
		if both > 0:
			bad += 1
			printerr("STEP HOME FAIL: both feet are in the air")
	stage.spec = null
	print("STEP HOME ", "OK" if bad == 0 else "%d failed" % bad)
	quit(bad)
