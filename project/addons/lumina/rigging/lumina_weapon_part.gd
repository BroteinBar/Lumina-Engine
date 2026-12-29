# SPDX-License-Identifier: MPL-2.0
class_name LuminaWeaponPart
extends RefCounted
## One piece of a weapon with behaviour of its own, declared by role in the weapon bundle's
## `parts` (a whip blade's chain, a bowstring). The actor makes one per declared part through
## LuminaWeaponParts and calls it each tick:
##
##   apply()             after the grip has placed the weapon (pose-derived work: a string's nock)
##   step(frozen, wind)  with the springs (time-based work: a chain trailing the hand)
##   set_state(state)    with the weapon track's merged state (`draw`, or any key a part reads)
##
## A host adds a new kind of part by extending this class and registering it under a role name:
## LuminaWeaponParts.register("my_role", MyPart). Nothing else in the engine needs to know it.

var actor: LuminaActor
var weapon: Node3D
var part: Dictionary = {}


## Called once when the weapon is equipped. Return false to drop the part (missing bones, ...).
func setup(a: LuminaActor, w: Node3D, p: Dictionary) -> bool:
	actor = a
	weapon = w
	part = p
	return true


func apply() -> void:
	pass


func step(_frozen: bool, _wind: Vector3) -> void:
	pass


func set_state(_state: Dictionary) -> void:
	pass


func reset() -> void:
	pass


## Called when the weapon is unequipped: free anything the part added to the scene.
func clear() -> void:
	pass


## The weapon's own skeleton (skinned weapons), or null for a rigid prop.
func weapon_skeleton() -> Skeleton3D:
	if weapon == null:
		return null
	for n in weapon.find_children("*", "Skeleton3D", true, false):
		return n
	return null
