# SPDX-License-Identifier: MPL-2.0
extends SceneTree

var hits := []
var counts := []
var rigs := {}


func _initialize() -> void:
	_run.call_deferred()


func _battle(stage: LuminaStage, config: Dictionary) -> String:
	for entry in config.actors:
		if not entry is Dictionary or not entry.has_all(["slot", "bundle"]):
			return "Each actor needs a slot and bundle"
		var slot := StringName(entry.slot)
		if stage.actors.has(str(slot)):
			return "Duplicate slot " + str(slot)
		var size := float(entry.get("scale", 1.0))
		if not is_finite(size) or size <= 0:
			return "Invalid scale for " + str(slot)
		var actor := stage.spawn_actor(slot, entry.bundle, StringName(entry.get("skin", "default")), size)
		if actor == null:
			return "Cannot spawn " + str(slot)
		if entry.has("idle") and (not entry.idle is Dictionary or not stage.configure_idle(slot, entry.idle)):
			return "Invalid idle settings for " + str(slot)
		actor.style = str(entry.get("style", ""))
		rigs[str(slot)] = actor.rig_kind
		if entry.has("rig_kind") and actor.rig_kind != entry.rig_kind:
			return "Unexpected rig for " + str(slot)
		if entry.has("weapon") and not stage.equip_weapon(slot, entry.weapon):
			return "Cannot equip " + str(slot)
	stage.step_tick(30)
	if not stage.play_choreography(config.choreography, {"motions_root": config.motions_root}):
		return "Cannot play choreography"
	stage.step_tick(stage.get_duration_ticks() + 8)
	return ""


func _run() -> void:
	var config = JSON.parse_string(FileAccess.get_file_as_string("res://battle.json"))
	var stage := load("res://addons/lumina/stage/lumina_stage.tscn").instantiate() as LuminaStage
	stage.auto_step = false
	root.add_child(stage)
	stage.hit_frame.connect(func(_id, source, target, _index, _pos):
		hits.append([stage.get_tick(), source, target]))
	var error := ""
	if not config is Dictionary or not config.get("actors") is Array or not config.has_all(["motions_root","choreography"]):
		error = "Invalid battle.json"
	elif config.has("formation") and not stage.set_formation_preset(config.formation):
		error = "Invalid formation"
	for cycle in range(3):
		if error != "":
			break
		error = _battle(stage, config)
		stage.stop_choreography()
		for slot in stage.actors.keys():
			stage.remove_actor(slot)
		await process_frame
		counts.append(get_node_count())
		if counts.back() != counts.front():
			error = "Node count changed after teardown"
	stage.queue_free()
	await process_frame
	LuminaBundleLoader.clear_cache()
	var result := {"ok": error == "", "errors": [] if error == "" else [error], "hits": hits, "nodes": counts, "rigs": rigs}
	print(JSON.stringify(result))
	var args := OS.get_cmdline_user_args()
	var i := args.find("--report")
	if i >= 0 and i + 1 < args.size():
		var file := FileAccess.open(args[i+1], FileAccess.WRITE)
		file.store_string(JSON.stringify(result))
		file.close()
	quit(0 if error == "" else 1)
