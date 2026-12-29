# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A hand that a movement puts inside a wide closed skirt comes out to its cloth: -- <bundle with a `skirt`>


func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	var a := stage.spawn_actor("left_0", OS.get_cmdline_user_args()[0])
	var rows: Array = a.rig.get("skirt", [])
	var worst := 9.0
	for x: float in [0.02, 0.08, 0.14]:
		for z: float in [-0.08, 0.0, 0.10]:
			for side: String in ["left", "right"]:
				var hips := a.get_bone_world("hips").origin
				a.grip.solve_arm(side, hips + a.model.global_transform.basis.orthonormalized() * Vector3(x if side == "left" else -x, -0.02, z), Basis.IDENTITY, 1.0)
			a._out_of_the_skirt()
			for side: String in ["left", "right"]:
				var wrist := a.get_bone_world(side + "Hand").origin
				var palm := wrist + (wrist - a.get_bone_world(side + "LowerArm").origin).normalized() * 0.07
				var d := a.model.global_transform.basis.orthonormalized().inverse() * (palm - a.get_bone_world("hips").origin)
				var at := (-d.y + 0.1) / 0.05
				if at < 1.5 or at > rows.size() - 1:
					continue
				var r: Array = rows[int(at)]
				worst = minf(worst, Vector2(d.x / float(r[1]), d.z / float(r[2] if d.z > 0 else r[3])).length())
	print("SKIRT rows %d deepest hand %.2f of the way out" % [rows.size(), worst])
	print("SKIRT ok=%s" % (rows.size() >= 7 and worst > 0.93))
	quit()
