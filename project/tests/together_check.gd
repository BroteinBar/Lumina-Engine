# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## `each: together`: one effect in the middle of everybody a skill reaches, and wider the farther apart they stand.
## redot --headless --path project --script res://tests/together_check.gd
func _initialize() -> void:
	_go.call_deferred()


func _go() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var body := "res://samples/character/bundle"
	for a in OS.get_cmdline_user_args():
		body = a
	for slot in [&"left_0", &"right_0", &"right_1", &"right_2"]:
		stage.spawn_actor(slot, body)
	stage.step_tick(2)
	var bad := 0
	var entry := {"at": "right_0.chest", "each": "together", "scale": 1.0}
	stage._play_opts = {"reaches": ["right_0"]}
	var alone: Dictionary = stage._over_all(entry)
	if alone.scale != 1.0 or alone.has("moved") or alone.has("each"):
		bad += 1
		printerr("TOGETHER FAIL: a single target gets something else than the effect as it was made")
	stage._play_opts = {"reaches": ["right_0", "right_1", "right_2"]}
	var all: Dictionary = stage._over_all(entry)
	var low := Vector3.INF
	var high := -Vector3.INF
	for slot in ["right_0", "right_1", "right_2"]:
		low = low.min(stage.resolve_anchor(slot + ".chest"))
		high = high.max(stage.resolve_anchor(slot + ".chest"))
	var middle: Vector3 = stage.resolve_anchor("right_0.chest") + all.moved
	if middle.distance_to((low + high) * 0.5) > 0.01 or all.scale <= 1.2:
		bad += 1
		printerr("TOGETHER FAIL: at %s and %.2f wide, not in the middle of them" % [middle, all.scale])
	print("TOGETHER ", "OK" if bad == 0 else "%d failed" % bad)
	quit(bad)
