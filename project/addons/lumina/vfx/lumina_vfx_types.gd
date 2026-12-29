# SPDX-License-Identifier: MPL-2.0
class_name LuminaVfxTypes
extends RefCounted
## The registry of visual layer types a host adds to the stage's `vfx` track (and so to FX presets)
## without changing the engine. A type is a Node3D script with:
##
##   func setup(stage: LuminaStage, entry: Dictionary, tick: int, seq: int) -> bool   # false = do not show
##   func step_tick() -> void                 # once per 60 Hz tick
##   func is_finished() -> bool               # the stage frees it then
##   func set_impact_mode(mode: int) -> void  # the Sakuga impact frame (optional)
##
## LuminaVfxTypes.register("lightning_chain", MyLightning) at startup; then a preset layer or a vfx
## entry with `type: lightning_chain` makes one. The built-in `effekseer` type is registered here.
## A type nobody registered is skipped with a warning, so content made for a newer game still loads.

static var _types := {}


static func register(type_name: String, script: Script) -> void:
	_types[type_name] = script


static func has_type(type_name: String) -> bool:
	_builtins()
	return _types.has(type_name)


static func create(type_name: String) -> Node3D:
	_builtins()
	var s: Script = _types.get(type_name)
	return s.new() as Node3D if s != null else null


static func _builtins() -> void:
	if not _types.has("effekseer"):
		_types["effekseer"] = LuminaEffekseerFx
