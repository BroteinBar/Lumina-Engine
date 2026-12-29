# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## A heavy head comes to rest on the floor. Arguments: a compiled humanoid, a two-handed weapon with `heavy_head`.
## Points the weapon straight down in front of him and measures where the head ends up, then level, where nothing may change.

func _initialize() -> void:
	run.call_deferred()


func run() -> void:
	var args := OS.get_cmdline_user_args()
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	var actor := stage.spawn_actor("left_0", args[0])
	var ok := actor != null and stage.equip_weapon(&"left_0", args[1])
	if ok:
		var head := [float(actor.weapon_bundle["heavy_head"][0]), 0.5]      # half a metre thick: standing upright he reaches the floor with nothing less
		actor.grip.bundle = actor.weapon_bundle.duplicate()
		actor.grip.bundle["heavy_head"] = head
		for way in [[0.0, -1.0, 0.05], [0.0, 0.0, 1.0]]:
			actor.apply_pose({})
			actor.grip.set_state({"grip_mode": "two_handed", "secondary_ik_weight": 1.0, "blade_point": [way, way], "blade_sure": 1.0, "wrist_limit": 115.0})
			actor.grip.apply()
			var up := (actor.get_socket_world("blade_tip").origin - actor.get_socket_world("primary_grip").origin).normalized()
			var y: float = (actor.get_socket_world("primary_grip").origin + up * float(head[0])).y
			print("HEAVY_HEAD asked ", way, " head at ", snappedf(y, 0.001), " off hand ", snappedf(actor.grip.last_offhand_error, 0.001))
			ok = ok and y > float(head[1]) - 0.01 and (way[1] == 0.0 or y < float(head[1]) + 0.01)
		# a block: whichever corner is lowest is the one that rests
		var half := Vector3(0.45, 0.5, 0.8)      # again too big to swing free
		actor.grip.bundle["heavy_head"] = [float(head[0]), [half.x, half.y, half.z]]
		for way in [[0.0, -1.0, 0.05], [0.3, -0.8, 0.5], [-0.5, -0.7, 0.2]]:
			actor.apply_pose({})
			actor.grip.set_state({"grip_mode": "two_handed", "secondary_ik_weight": 1.0, "blade_point": [way, way], "blade_sure": 1.0, "wrist_limit": 115.0})
			actor.grip.apply()
			var at := actor.get_socket_world("primary_grip") * actor.grip.socket_local("primary_grip").affine_inverse()
			var middle := actor.get_socket_world("primary_grip").origin + at.basis.orthonormalized() * Vector3(0, float(head[0]), 0)
			var lowest := INF
			for i in 8:
				lowest = minf(lowest, (middle + at.basis.orthonormalized() * (half * Vector3(1 if i & 1 else -1, 1 if i & 2 else -1, 1 if i & 4 else -1))).y)
			print("HEAVY_HEAD block ", way, " lowest corner ", snappedf(lowest, 0.001))
			ok = ok and absf(lowest) < 0.02
		# set down: upright on its head, front where it was told, the hand above the given place, whichever way the fists lie
		actor.grip.bundle["heavy_head"] = [float(head[0]), [0.2, 0.17, 0.3]]
		for fists in [[0.0, 0.0], [1.0, 1.0]]:
			actor.apply_pose({})
			actor.grip.reset()
			for i in 40:                                              # what the grip is moved by comes in evenly
				actor.grip.set_state({"grip_mode": "two_handed", "secondary_ik_weight": 1.0, "blade_point": [[0.0, -1.0, 0.02], [0.0, -1.0, 0.02]], "blade_sure": 1.0, "wrist_limit": 115.0,
						"grip_point": [0.0, 0.2, 0.4], "grip_sure": 1.0, "face_point": [1.0, 0.0, 0.0], "face_sure": 1.0, "hands_apart": 0.17, "fists_turned": fists})
				actor.apply_pose({})
				actor.grip.apply()
			var held := actor.get_socket_world("primary_grip")
			var own := (held.basis * actor.grip.socket_local("primary_grip").basis.inverse()).orthonormalized()
			var way := actor.get_forward()
			var feet := (actor.get_bone_world("leftFoot").origin + actor.get_bone_world("rightFoot").origin) * 0.5
			var off := Vector2((held.origin - feet).dot(way) - 0.4, (held.origin - feet).dot(Vector3.UP.cross(way))).length()
			var bottom := held.origin.y + own.y.y * float(head[0]) - 0.17
			print("HEAVY_HEAD set down, fists ", fists, " shaft ", own.y.snappedf(0.01), " front off by ", snappedf(rad_to_deg(own.z.angle_to(Vector3.UP.cross(way))), 0.1), " beside its place ", snappedf(off, 0.001), " under its head ", snappedf(bottom, 0.001))
			ok = ok and own.y.y < -0.99 and own.z.dot(Vector3.UP.cross(way)) > 0.99 and off < 0.02 and absf(bottom) < 0.02
	print("HEAVY_HEAD ok=", ok)
	quit(0 if ok else 1)
