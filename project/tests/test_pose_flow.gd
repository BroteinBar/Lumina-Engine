# SPDX-License-Identifier: MPL-2.0
extends SceneTree

func _initialize() -> void:
	var spec := LuminaChoreographySpec.new()
	spec.tracks["pose"] = []
	for t in [0, 10, 24, 34]:
		spec.tracks["pose"].append({"actor": "caster", "t": t, "ease": "flow",
			"root": [t * 0.01, 0, 0], "bones": {"chest": [0, t, 0]}})
	var player := LuminaTimelinePlayer.new()
	player.set_spec(spec)
	var a := player.pose_at("caster", 9)
	var b := player.pose_at("caster", 10)
	var c := player.pose_at("caster", 11)
	var ok: bool = is_equal_approx(b.root.x, 0.1) and a.root.x < b.root.x and c.root.x > b.root.x
	ok = ok and absf(b.root.x * 2 - a.root.x - c.root.x) < 0.001
	ok = ok and a.bones.chest.angle_to(c.bones.chest) > deg_to_rad(1.8)
	var spark := LuminaHitSpark.new()
	spark.set_travel(Vector3.LEFT, Vector3.ZERO, 61)
	spark._turns = -1
	var quarter := (-0.55 + sqrt(0.55 * 0.55 + 4 * 0.45 * 0.25)) / 0.9
	ok = ok and spark.travel_point(0) == Vector3.LEFT and spark.travel_point(1) == Vector3.ZERO
	ok = ok and spark.travel_point(quarter).is_equal_approx(Vector3.UP / 1.61803398875)
	spark.free()
	print("FLOW_AND_SPIRAL_OK=", ok)
	quit(0 if ok else 1)
