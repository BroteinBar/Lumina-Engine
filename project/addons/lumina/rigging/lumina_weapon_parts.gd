# SPDX-License-Identifier: MPL-2.0
class_name LuminaWeaponParts
extends RefCounted
## The registry of weapon part behaviours, by role name. Two ship with the engine:
##
##   chain   a run of the weapon's own bones driven by the spring solver: a whip blade's segments,
##           a flail's links, a tasselled pommel cord (LuminaWeaponChainPart)
##   string  a string between two points pulled at a third by a hand: a bowstring (LuminaWeaponStringPart)
##
## A host registers more at startup — LuminaWeaponParts.register("grapple", MyGrapplePart) — and any
## weapon that declares a part with that role gets one. A role nobody registered is skipped with a
## warning, so a weapon made for a newer game still loads in an older one.

static var _roles := {}


static func register(role: String, script: Script) -> void:
	_roles[role] = script


static func has_role(role: String) -> bool:
	_builtins()
	return _roles.has(role)


static func roles() -> Array:
	_builtins()
	return _roles.keys()


## A new part for `role`, or null when no behaviour is registered for it.
static func create(role: String) -> LuminaWeaponPart:
	_builtins()
	var s: Script = _roles.get(role)
	return s.new() as LuminaWeaponPart if s != null else null


## The bundle's parts, upgrading a version-1 bundle's `string` block into a string part.
static func declared(bundle: Dictionary) -> Array:
	var out: Array = (bundle.get("parts", []) as Array).duplicate(true)
	if bundle.has("string") and not out.any(func(p): return str(p.get("role", "")) == "string"):
		var st: Dictionary = (bundle["string"] as Dictionary).duplicate()
		st["role"] = "string"
		st["name"] = "string"
		out.append(st)
	return out


static func _builtins() -> void:
	if not _roles.has("chain"):
		_roles["chain"] = LuminaWeaponChainPart
	if not _roles.has("string"):
		_roles["string"] = LuminaWeaponStringPart
