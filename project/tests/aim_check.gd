# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Does a hero attack the enemy, or the camera? Plays one skill from each of the eight places at each of the four enemies and measures, seen from
## above, how many degrees head, chest and body point away from the enemy, averaged up to the first hit (or --until ticks).
##   redot --headless --path project --script res://tests/aim_check.gd -- --pack=/full/path/hero.zip [--skill=name] [--until=61]
## Fails when a head is more than 20 degrees off, or when two places differ by more than 15.

const FORMATION := "diamond_4v4"
const HEAD_OFF := 20.0
const APART := 15.0
const SETTLE := 14          # ticks from the stance into the movement, not counted

var _opt := {}
var _hits := 0


func _initialize() -> void:
	for a in OS.get_cmdline_user_args():
		_opt[a.get_slice("=", 0).trim_prefix("--")] = a.get_slice("=", 1)
	_run.call_deferred()


func _run() -> void:
	var hero := LuminaHero.open(str(_opt.get("pack", "")))
	if hero == null or hero.skills().is_empty():
		print("FAIL  no hero with a skill in --pack=%s" % _opt.get("pack", ""))
		quit(1)
		return
	var skill := str(_opt.get("skill", hero.skills()[0]))
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	stage.set_formation_preset(FORMATION)
	stage.hit_frame.connect((func(): _hits += 1).unbind(5))
	for side in ["left", "right"]:
		for i in 4:
			hero.enter(stage, "%s_%d" % [side, i])
	stage.step_tick(5)
	var heads: Array[float] = []
	for side in [["left", "right"], ["right", "left"]]:
		for i in 4:
			for j in 4:
				var off := _attack(stage, hero, skill, "%s_%d" % [side[0], i], "%s_%d" % [side[1], j])
				heads.append(off.head)
				print("  %s_%d at %s_%d   head %4.0f   chest %4.0f   body %4.0f" % [side[0], i, side[1], j, off.head, off.chest, off.body])
	var worst := 0.0
	for h in heads:
		worst = maxf(worst, absf(h))
	var apart: float = heads.max() - heads.min()
	var ok := worst <= HEAD_OFF and apart <= APART
	print("%s  %s: head at most %.0f degrees off, places %.0f apart" % ["PASS" if ok else "FAIL", skill, worst, apart])
	quit(0 if ok else 1)


func _attack(stage: LuminaStage, hero: LuminaHero, skill: String, me: String, foe: String) -> Dictionary:
	_hits = 0
	hero.play(stage, skill, {"caster": me, "target": foe, "ending": hero.endings(skill)[-1]})
	var a: LuminaActor = stage.actors[me]
	var t: LuminaActor = stage.actors[foe]
	var from := stage.get_tick()
	var until := int(_opt.get("until", "100000"))
	var sums := {"head": 0.0, "chest": 0.0, "body": 0.0}
	var n := 0
	while not stage.is_completed() and stage.get_tick() - from < until and (_hits == 0 or _opt.has("until")):
		stage.step_tick(1)
		if stage.get_tick() - from <= SETTLE:
			continue
		var way := t.get_bone_world("chest").origin - a.get_bone_world("head").origin
		sums.head += _off(a.normalized_world_basis(a.bone_index("head")).z, way)
		sums.chest += _off(a.normalized_world_basis(a.bone_index("chest")).z, way)
		sums.body += _off(a.global_transform.basis.z, way)
		n += 1
	for k in sums:
		sums[k] /= maxi(n, 1)
	stage.stop_choreography()
	for s in stage.actors:
		stage.revive_actor(s)
	stage.step_tick(30)
	return sums


func _off(v: Vector3, way: Vector3) -> float:
	return rad_to_deg(Vector2(v.x, v.z).angle_to(Vector2(way.x, way.z)))
