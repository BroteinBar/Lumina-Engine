# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A skill filmed for people, on a taller target: the head comes into the picture, the feet stay in it, and it moves without a jerk.
## On a target of a person's size the camera stands exactly where it was written.
##   redot --headless --path project --script res://tests/tall_target_check.gd

const CHARACTER := "res://samples/compiled/characters/seed_san"
const PLAY := {"version": 1, "id": "tall_check", "duration_ticks": 90, "tracks": {
	"pose": [{"t": 0, "actor": "target", "root": [0, 0, 0], "open": 0.0}, {"t": 60, "actor": "target", "root": [-3.0, 0, 0], "open": 0.0}],
	"camera": [{"t": 0, "space": "viewpoint", "eye": [0.3, 1.1, 5.0], "aim": [0.4, 1.0, 0.0], "fov": 34, "z_flatten": 0.0}]}}

var _failed := 0


func _initialize() -> void:
	_run.call_deferred()


func _check(what: String, ok: bool, detail: Variant = "") -> void:
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", what, detail])
	_failed += 0 if ok else 1


func _film(tall: float) -> Array:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	stage.spawn_actor(&"left_0", CHARACTER)
	var foe := stage.spawn_actor(&"right_0", CHARACTER)
	if tall > 0.0:
		foe.rig["body_plan"] = {"rest_height": tall * float(foe.rig.get("scale", 1.0)) / foe.scale_factor()}
	_check("the skill plays", stage.play_choreography(PLAY, {"caster": "left_0", "target": "right_0"}))
	var out := []
	for t in 80:
		stage.step_tick(1)
		var high := stage.get_viewport().get_visible_rect().size.y
		out.append({"eye": stage.camera.global_position, "fov": stage.camera.fov,
			"head": stage.camera.unproject_position(foe.global_position + Vector3.UP * maxf(tall, 1.7)).y / high,
			"feet": stage.camera.unproject_position(foe.global_position).y / high})
	stage.queue_free()
	return out


func _run() -> void:
	root.size = Vector2i(1280, 720)
	var plain := _film(0.0)
	var person := _film(1.7)
	var tall := _film(2.6)
	_check("a person's size changes nothing", range(80).all(func(i): return plain[i].eye.is_equal_approx(person[i].eye) and is_equal_approx(plain[i].fov, person[i].fov)))
	_check("the head is in the picture", tall[2].head > 0.08, tall[2].head)
	_check("the feet are in it too", tall[2].feet < 0.97, tall[2].feet)
	var jerk := 0.0
	for i in range(3, 80):
		jerk = maxf(jerk, tall[i].eye.distance_to(tall[i - 1].eye) + absf(tall[i].fov - tall[i - 1].fov) * 0.05)
	_check("no jerk while it is thrown out of the picture", jerk < 0.08, jerk)
	print("TALL_TARGET_CHECK failed: %d" % _failed)
	quit(0 if _failed == 0 else 1)
