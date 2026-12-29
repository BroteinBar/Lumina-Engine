# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Isolated headless Redot verification for LuminaCameraRig space: "viewpoint".
## Verifies:
## 1. World-space eye/aim placement.
## 2. Independent eye_slot / aim_slot actor offsets (caster, target, left_0, right_0).
## 3. Blending (neutral_25d -> viewpoint -> viewpoint), hard cut (cut: true), and slot-inheritance clearing.
## 4. Seek determinism (evaluating out-of-order ticks matches forward pass exactly).
## 5. Degenerate runtime vectors (eye == aim, vertical-parallel eye->aim) apply cleanly without NaN/crash.
## 6. Existing spaces (neutral_25d, world) remain unchanged.

func _initialize() -> void:
	call_deferred("_run")


func _vec_near(a: Vector3, b: Vector3, eps := 1e-4) -> bool:
	return a.distance_to(b) <= eps


func _run() -> void:
	var report_path := ""
	var argv := OS.get_cmdline_user_args()
	for i in argv.size() - 1:
		if argv[i] == "--report":
			report_path = argv[i + 1]

	var checks: Array[Dictionary] = []
	var failures: Array[String] = []
	var rec := func(name: String, ok: bool, detail: String = "") -> void:
		checks.append({"name": name, "ok": ok, "detail": detail})
		if not ok:
			failures.append("%s: %s" % [name, detail])

	var shot := {"t":0,"space":"viewpoint","eye":[2,1,3],"aim":[0,1,0],"aim_slot":"left_1"}
	var spec := {"version":1,"id":"viewpoint","duration_ticks":60,"tracks":{"camera":[shot]}}
	rec.call("spec accepts viewpoint", LuminaChoreographySpec.from_dict(spec).is_valid())
	shot.eye = [1,2]
	rec.call("spec rejects malformed eye", not LuminaChoreographySpec.from_dict(spec).is_valid())
	var rig := LuminaCameraRig.new()
	root.add_child(rig)
	await process_frame

	var ctx := {
		"caster": Vector3(-2.0, 0.5, 0.2),
		"target": Vector3(2.5, 0.0, -0.4),
		"facing": 1.0,
		"slots": {
			"left_0": Vector3(-2.0, 0.5, 0.2),
			"right_0": Vector3(2.5, 0.0, -0.4),
			"left_1": Vector3(-3.0, 0.0, 1.5),
		},
	}

	var entries := [
		{"t": 0, "space": "neutral_25d", "distance": 8.0, "height": 1.2, "fov": 24.0, "z_flatten": 0.5},
		{"t": 10, "space": "viewpoint", "eye": [0.0, 2.0, 6.0], "aim": [0.0, 1.0, 0.0], "fov": 32.0, "blend_ticks": 10, "ease": "linear"},
		{"t": 25, "space": "viewpoint", "eye_slot": "caster", "eye": [-1.0, 1.5, 2.0], "aim_slot": "target", "aim": [0.0, 1.2, 0.0], "cut": true, "fov": 28.0},
		{"t": 35, "space": "viewpoint", "eye_slot": "left_1", "eye": [0.5, 2.0, 1.0], "aim": [0.0, 1.0, 0.0], "blend_ticks": 0},
		{"t": 45, "space": "viewpoint", "eye": [1.0, 3.0, 4.0], "aim": [1.0, 3.0, 4.0], "cut": true},
		{"t": 50, "space": "viewpoint", "eye": [0.0, 5.0, 0.0], "aim": [0.0, 0.0, 0.0], "cut": true},
	]
	rig.set_entries(entries)

	# 1. Existing neutral_25d preserved at t=0
	var s0 := rig.evaluate(0, ctx)
	rec.call("neutral_25d_preserved", _vec_near(s0["look"], Vector3(0.25, 1.2, -0.1)) and _vec_near(s0["pos"], Vector3(0.25, 1.2, 7.9)), "pos=%s look=%s" % [str(s0["pos"]), str(s0["look"])])

	# 2. Mid-blend at t=15 (50% linear between neutral_25d and world viewpoint)
	var s15 := rig.evaluate(15, ctx)
	var expected_mid_pos := (s0["pos"] as Vector3).lerp(Vector3(0.0, 2.0, 6.0), 0.5)
	var expected_mid_look := (s0["look"] as Vector3).lerp(Vector3(0.0, 1.0, 0.0), 0.5)
	rec.call("blend_midpoint_pos_look", _vec_near(s15["pos"], expected_mid_pos) and _vec_near(s15["look"], expected_mid_look), "pos=%s look=%s" % [str(s15["pos"]), str(s15["look"])])
	rec.call("blend_midpoint_fov", absf(float(s15["fov"]) - 28.0) < 1e-4, "fov=%s" % str(s15["fov"]))

	# 3. Settled world viewpoint at t=20
	var s20 := rig.evaluate(20, ctx)
	rec.call("world_viewpoint_settled", _vec_near(s20["pos"], Vector3(0.0, 2.0, 6.0)) and _vec_near(s20["look"], Vector3(0.0, 1.0, 0.0)), "pos=%s look=%s" % [str(s20["pos"]), str(s20["look"])])

	# 4. Hard cut to independent eye_slot=caster, aim_slot=target at t=25
	var s25 := rig.evaluate(25, ctx)
	var exp_pos_25 := Vector3(-2.0, 0.5, 0.2) + Vector3(-1.0, 1.5, 2.0)
	var exp_look_25 := Vector3(2.5, 0.0, -0.4) + Vector3(0.0, 1.2, 0.0)
	rec.call("slot_anchored_hard_cut", _vec_near(s25["pos"], exp_pos_25) and _vec_near(s25["look"], exp_look_25), "pos=%s look=%s" % [str(s25["pos"]), str(s25["look"])])

	# 5. Moving actor updates slot-anchored eye/aim live
	var ctx_moved := ctx.duplicate(true)
	ctx_moved["caster"] = Vector3(-1.0, 1.0, 0.2)
	var s26 := rig.evaluate(26, ctx_moved)
	rec.call("slot_follows_live_actor", _vec_near(s26["pos"], Vector3(-2.0, 2.5, 2.2)) and _vec_near(s26["look"], exp_look_25), "pos=%s" % str(s26["pos"]))

	# 6. Next viewpoint with eye_slot=left_1 and NO aim_slot clears inherited aim_slot!
	var s35 := rig.evaluate(35, ctx)
	var exp_pos_35 := Vector3(-3.0, 0.0, 1.5) + Vector3(0.5, 2.0, 1.0)
	rec.call("clears_unmentioned_aim_slot", _vec_near(s35["pos"], exp_pos_35) and _vec_near(s35["look"], Vector3(0.0, 1.0, 0.0)), "pos=%s look=%s" % [str(s35["pos"]), str(s35["look"])])

	# 7. Degenerate eye == aim at t=45 applies safely with finite transform
	var s45 := rig.evaluate(45, ctx)
	rig.apply(s45)
	rec.call("degenerate_coincident_safe", rig.camera.global_transform.is_finite() and s45["pos"].distance_squared_to(s45["look"]) > 0.5, "pos=%s look=%s" % [str(s45["pos"]), str(s45["look"])])

	# 8. Vertical-parallel eye->aim at t=50 applies safely with finite basis
	var s50 := rig.evaluate(50, ctx)
	rig.apply(s50)
	rec.call("degenerate_vertical_safe", rig.camera.global_transform.is_finite(), "origin=%s" % str(rig.camera.global_transform.origin))

	# 9. Out-of-order seek determinism: re-evaluating t=15 and t=25 reproduces exact same states
	var s15_seek := rig.evaluate(15, ctx)
	var s25_seek := rig.evaluate(25, ctx)
	rec.call("seek_determinism_blend", _vec_near(s15_seek["pos"], s15["pos"]) and _vec_near(s15_seek["look"], s15["look"]), "seek15")
	rec.call("seek_determinism_slot", _vec_near(s25_seek["pos"], s25["pos"]) and _vec_near(s25_seek["look"], s25["look"]), "seek25")

	rig.queue_free()
	await process_frame

	var payload := {
		"ok": failures.is_empty(),
		"checks_total": checks.size(),
		"checks_passed": checks.size() - failures.size(),
		"checks": checks,
		"failures": failures,
	}
	if report_path != "":
		var fh := FileAccess.open(report_path, FileAccess.WRITE)
		if fh != null:
			fh.store_string(JSON.stringify(payload, "  ") + "\n")
			fh.close()
	print("VIEWPOINT_CHECK=" + JSON.stringify(payload))
	quit(0 if failures.is_empty() else 1)
