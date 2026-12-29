# SPDX-License-Identifier: MPL-2.0
class_name LuminaWeaponChainPart
extends LuminaWeaponPart
## A run of the weapon's own bones that trails the hand: the spring solver (the one hair and capes
## use) on the weapon's skeleton, simulated in the weapon's frame, so the chain lags behind a swing,
## overshoots as it stops and settles. Part fields: joints (bone names, root first), stiffness, drag,
## gravity_power, gravity_dir, hit_radius. Hitstop freezes it like every other spring.

var springs: LuminaSpringBones


func setup(a: LuminaActor, w: Node3D, p: Dictionary) -> bool:
	super.setup(a, w, p)
	var sk := weapon_skeleton()
	if sk == null:
		push_warning("LuminaWeaponChainPart: weapon '%s' has no skeleton for chain '%s'" % [a.get_weapon_id(), p.get("name")])
		return false
	var chain := {"joints": p.get("joints", []), "stiffness": float(p.get("stiffness", 0.6)),
		"drag": float(p.get("drag", 0.35)), "gravity_power": float(p.get("gravity_power", 0.2)),
		"gravity_dir": p.get("gravity_dir", [0, -1, 0]), "hit_radius": float(p.get("hit_radius", 0.01))}
	springs = LuminaSpringBones.new()
	springs.setup(a, [chain], sk, w, w.global_transform.basis.get_scale().x if w.is_inside_tree() else 1.0)
	return springs.joint_count() > 0


func step(frozen: bool, wind: Vector3) -> void:
	springs.step(frozen, wind)


func reset() -> void:
	springs.reset()
