# SPDX-License-Identifier: MPL-2.0
class_name LuminaHeroLight
extends DirectionalLight3D
## The anime "hero light": a key light that follows the camera's yaw so characters stay luminously
## three-quarter front-lit through orbit cameras, instead of drifting into flat back-light whenever
## the camera swings round. Choreography can set its angle (`set_hero_angle`) or pin an absolute
## direction for a deliberate silhouette (`set_override_direction`).
##
## Lumina materials are unshaded and read the direction from a uniform pushed by this node; the
## DirectionalLight3D itself still lights ordinary scene props (the floor, a host game's set).

## Yaw (degrees) of the light relative to the direction back toward the camera; + swings toward +X
## of the camera frame. Pitch raises it above the horizon. Default: a three-quarter key
## (45 degrees round, 26 up), which leaves enough shadow to shape the face.
@export var hero_yaw_deg := 45.0
@export var hero_pitch_deg := 26.0
## Fraction of the remaining yaw error closed per tick (deterministic exponential follow).
@export_range(0.0, 1.0) var follow := 0.35
@export var camera: Camera3D

var _actors: Array = []
var _yaw_world := NAN
var _override := Vector3.ZERO
var _has_override := false


func set_hero_angle(yaw_deg: float, pitch_deg := NAN) -> void:
	hero_yaw_deg = yaw_deg
	if not is_nan(pitch_deg):
		hero_pitch_deg = pitch_deg


func set_override_direction(dir: Vector3) -> void:
	_override = dir.normalized()
	_has_override = dir.length_squared() > 1e-8


## Fixed-world oblique key: pin the light to an absolute world azimuth/elevation (a
## turntable under a fixed light: cel shadows, Face SDF crescents and rim sweep as the character rotates,
## instead of the light chasing the camera). Azimuth 0 = from +Z (camera side), + swings toward +X.
func set_oblique_fixed(azimuth_deg: float, elevation_deg: float) -> void:
	var az := deg_to_rad(azimuth_deg)
	var el := deg_to_rad(elevation_deg)
	_override = Vector3(sin(az) * cos(el), sin(el), cos(az) * cos(el)).normalized()
	_has_override = true


func clear_override() -> void:
	_has_override = false


## Reset the camera-follow filter so a replay (seek_tick) starts from the same light state as the
## original play. The next step_tick()/snap() re-seeds the yaw from the current camera.
func reset_follow() -> void:
	_yaw_world = NAN


## Register an actor (anything with `get_lumina_materials()`) or any node whose subtree carries
## Lumina materials.
func register_actor(root: Node) -> void:
	if root != null and not _actors.has(root):
		_actors.append(root)


func unregister_actor(root: Node) -> void:
	_actors.erase(root)


## Direction *toward* the light in world space.
func get_light_direction() -> Vector3:
	if _has_override:
		return _override
	var yaw := _yaw_world if not is_nan(_yaw_world) else _target_yaw()
	var p := deg_to_rad(hero_pitch_deg)
	return Vector3(sin(yaw) * cos(p), sin(p), cos(yaw) * cos(p)).normalized()


func snap() -> void:
	_yaw_world = _target_yaw()


func step_tick(ticks := 1) -> void:
	for _i in ticks:
		var target := _target_yaw()
		if is_nan(_yaw_world):
			_yaw_world = target
		else:
			_yaw_world = lerp_angle(_yaw_world, target, follow)
	_apply()


func _target_yaw() -> float:
	var back := Vector3(0, 0, 1)
	if camera != null and camera.is_inside_tree():
		back = camera.global_transform.basis.z
	back.y = 0.0
	if back.length_squared() < 1e-6:
		back = Vector3(0, 0, 1)
	back = back.normalized()
	return atan2(back.x, back.z) + deg_to_rad(hero_yaw_deg)


func _apply() -> void:
	var to_light := get_light_direction()
	if is_inside_tree() and to_light.length_squared() > 1e-8:
		var up := Vector3.UP if absf(to_light.dot(Vector3.UP)) < 0.99 else Vector3.FORWARD
		global_transform = Transform3D(Basis.looking_at(-to_light, up), global_transform.origin)
	for a in _actors:
		if not is_instance_valid(a):
			continue
		if a is LuminaActor:
			(a as LuminaActor).set_hero_light_dir(to_light)
			continue
		var mats: Array = a.call("get_lumina_materials") if a.has_method("get_lumina_materials") else LuminaMaterialFactory.collect_materials(a)
		LuminaMaterialFactory.set_hero_light_dir(mats, to_light)
