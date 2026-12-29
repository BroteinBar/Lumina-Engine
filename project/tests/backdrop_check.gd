# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Headless check for the painted stage backdrop under elevated formation cameras.
##   redot --headless --path project --script res://tests/backdrop_check.gd
## Prints PASS/FAIL lines and a BACKDROP_CHECK_JSON summary; exits 1 on any failure.

const THEME := "res://samples/stages/twilight_ruins/stage_theme.yaml"
const DIAMOND := "diamond_4v4"
const BOSS := "boss_4v1"
const DUEL := "duel_1v1"
const FRAC := 0.24

var _checks: Array = []
var _errors: Array = []


func _initialize() -> void:
	_run.call_deferred()


func _check(name: String, ok: bool, detail: Variant = "") -> void:
	_checks.append({"name": name, "ok": ok, "detail": detail})
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", name, str(detail)])
	if not ok:
		_errors.append(name)


func _camera_geometry(cam: Dictionary, frac: float) -> Dictionary:
	var p := deg_to_rad(float(cam.get("pitch_deg", 0.0)))
	var dist := float(cam.get("distance", 8.0))
	var height := float(cam.get("height", 1.15))
	var fov := float(cam.get("fov", 22.0))
	var a := p + deg_to_rad((0.5 - frac) * fov)
	return {"p": p, "dist": dist, "cam_y": height - sin(p) * dist, "a": a}


func _expected_horizon_y(cam: Dictionary, frac: float, distance: float) -> float:
	var g := _camera_geometry(cam, frac)
	return float(g["cam_y"]) + (distance + cos(float(g["p"])) * float(g["dist"])) * tan(float(g["a"]))


func _expected_far_z(cam: Dictionary, frac: float) -> float:
	var g := _camera_geometry(cam, frac)
	return float(g["cam_y"]) / tan(-float(g["a"])) - cos(float(g["p"])) * float(g["dist"])


func _expected_center_y(layer: Dictionary, cam: Dictionary, frac: float) -> float:
	var horizon_y := float(layer["horizon_y"])
	if frac > 0.0:
		horizon_y = _expected_horizon_y(cam, frac, float(layer["distance"]))
	return horizon_y + (float(layer["horizon"]) - 0.5) * float(layer["height"])


func _layer_positions(stage: LuminaStage) -> Dictionary:
	var out := {}
	for layer in stage._theme_layers:
		var node: MeshInstance3D = layer["node"]
		out[str(node.name)] = var_to_str(node.position)
	return out


func _param_repr(v: Variant) -> String:
	if v == null:
		return "null"
	if v is Resource:
		return "res:" + str((v as Resource).resource_path)
	return var_to_str(v)


func _floor_params(stage: LuminaStage) -> Dictionary:
	var out := {}
	for u in stage._floor_mat.shader.get_shader_uniform_list():
		var name := str(u["name"])
		out[name] = _param_repr(stage._floor_mat.get_shader_parameter(name))
	return out


func _check_preset(stage: LuminaStage, preset_name: String, frac: float) -> void:
	var preset: Dictionary = LuminaFormationPreset.PRESETS[preset_name]
	var cam: Dictionary = preset["camera"]
	var expected_far_z := _expected_far_z(cam, frac)
	var far_z: Variant = stage._floor_mat.get_shader_parameter("far_z")
	_check("%s_floor_far_z" % preset_name, far_z != null and absf(float(far_z) - expected_far_z) < 1e-4,
		"got %s expected %.6f" % [str(far_z), expected_far_z])
	var far_fade: Variant = stage._floor_mat.get_shader_parameter("far_fade")
	_check("%s_floor_far_fade" % preset_name, far_fade != null and absf(float(far_fade) - 1.5) < 1e-6,
		"got %s expected 1.5" % str(far_fade))
	var vp := stage.get_viewport().get_visible_rect().size
	for layer in stage._theme_layers:
		var node: MeshInstance3D = layer["node"]
		var expected_cy := _expected_center_y(layer, cam, frac)
		_check("%s_layer_%s_y" % [preset_name, node.name], absf(node.position.y - expected_cy) < 1e-4,
			"got %.6f expected %.6f" % [node.position.y, expected_cy])
		var horizon_y := node.position.y - (float(layer["horizon"]) - 0.5) * float(layer["height"])
		var world := Vector3(0.0, horizon_y, -float(layer["distance"])) if bool(layer["wrap"]) else Vector3(node.position.x, horizon_y, node.position.z)
		var screen := stage.camera.unproject_position(world)
		var frac_y := screen.y / vp.y
		_check("%s_layer_%s_screen" % [preset_name, node.name], absf(frac_y - frac) <= 0.02,
			"screen frac %.4f expected %.4f (screen %s vp %s)" % [frac_y, frac, str(screen), str(vp)])


func _run() -> void:
	root.size = Vector2i(1280, 720)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	_check("theme_loaded", stage.set_stage_theme(THEME))
	_check("diamond_backdrop_frac", absf(LuminaFormationPreset.backdrop_frac(LuminaFormationPreset.PRESETS[DIAMOND]) - FRAC) < 1e-9,
		"got %s expected %.2f" % [str(LuminaFormationPreset.backdrop_frac(LuminaFormationPreset.PRESETS[DIAMOND])), FRAC])
	_check("duel_backdrop_frac_none", LuminaFormationPreset.backdrop_frac(LuminaFormationPreset.PRESETS[DUEL]) < 0.0,
		"got %s expected < 0" % str(LuminaFormationPreset.backdrop_frac(LuminaFormationPreset.PRESETS[DUEL])))
	var custom := LuminaFormationPreset.parse({"slots": {"left_0": {"x": 0.0, "z": 0.0}}, "backdrop": {"horizon_frame_frac": 0.3}})
	_check("custom_backdrop_parsed", not custom.is_empty() and absf(LuminaFormationPreset.backdrop_frac(custom) - 0.3) < 1e-9,
		"got %s" % str(LuminaFormationPreset.backdrop_frac(custom)))
	var baseline_layers := _layer_positions(stage)
	var baseline_floor := _floor_params(stage)
	_check("duel_floor_far_z_unset", stage._floor_mat.get_shader_parameter("far_z") == null,
		"far_z=%s" % str(stage._floor_mat.get_shader_parameter("far_z")))
	_check("duel_floor_far_fade_unset", stage._floor_mat.get_shader_parameter("far_fade") == null,
		"far_fade=%s" % str(stage._floor_mat.get_shader_parameter("far_fade")))
	_check("diamond_applied", stage.set_formation_preset(DIAMOND))
	_check_preset(stage, DIAMOND, FRAC)
	_check("boss_applied", stage.set_formation_preset(BOSS))
	_check_preset(stage, BOSS, FRAC)
	_check("duel_applied", stage.set_formation_preset(DUEL))
	_check("duel_layers_restored", _layer_positions(stage) == baseline_layers,
		"layers changed after duel_1v1")
	_check("duel_floor_restored", _floor_params(stage) == baseline_floor,
		"floor params changed after duel_1v1")
	_check("duel_floor_far_z_unset_after", stage._floor_mat.get_shader_parameter("far_z") == null,
		"far_z=%s" % str(stage._floor_mat.get_shader_parameter("far_z")))
	# preset before theme: the stage must recompute when the theme arrives
	var stage2: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage2.auto_step = false
	root.add_child(stage2)
	await process_frame
	_check("diamond_before_theme", stage2.set_formation_preset(DIAMOND))
	_check("theme_after_diamond", stage2.set_stage_theme(THEME))
	_check_preset(stage2, DIAMOND, FRAC)
	stage2.free()
	await _check_room(stage)
	stage.free()
	var summary := {"checks": _checks.size(), "failed": _errors.size(), "errors": _errors}
	print("BACKDROP_CHECK_JSON:" + JSON.stringify(summary))
	print("backdrop_check: %d checks, %d failed" % [_checks.size(), _errors.size()])
	quit(1 if not _errors.is_empty() else 0)


## A `room: true` layer: four walls on the floor around everybody, the same under any formation camera.
func _check_room(stage: LuminaStage) -> void:
	var img := Image.create(64, 24, false, Image.FORMAT_RGBA8)
	img.fill(Color(0.6, 0.4, 0.3))
	img.save_png("user://room_wall.png")
	var f := FileAccess.open("user://room_theme.yaml", FileAccess.WRITE)
	f.store_string("version: 1\nid: room\nlayers:\n  - {name: walls, texture: room_wall.png, room: true, distance: 9.0, width: 24.0, depth: 26.0, horizon: 0.875}\n")
	f.close()
	_check("room_loaded", stage.set_stage_theme("user://room_theme.yaml") and stage._theme_layers.size() == 1)
	_check("dull_floor_mirrors_nothing", stage._floor_mat.get_shader_parameter("mirror") == 0.0)
	f = FileAccess.open("user://room_polished.yaml", FileAccess.WRITE)
	f.store_string(FileAccess.get_file_as_string("user://room_theme.yaml") + "floor: {mirror: 0.8}\n")
	f.close()
	stage.set_stage_theme("user://room_polished.yaml")
	_check("polished_floor_mirrors_the_wall", stage._floor_mat.get_shader_parameter("mirror") == 0.8
		and stage._floor_mat.get_shader_parameter("mirror_wall") == Vector4(24.0, 9.0, 9.0, 0.875), str(stage._floor_mat.get_shader_parameter("mirror_wall")))
	stage.set_stage_theme("user://room_theme.yaml")
	var node: MeshInstance3D = stage._theme_layers[0]["node"]
	for preset in [DUEL, DIAMOND]:
		stage.set_formation_preset(preset)
		var box := node.get_aabb()
		box.position += node.position
		_check("room_%s_walls" % preset, absf(box.position.z + 9.0) < 1e-3 and absf(box.end.z - 17.0) < 1e-3
			and absf(box.position.x + 12.0) < 1e-3 and absf(box.end.x - 12.0) < 1e-3, str(box))
		_check("room_%s_stands_on_the_floor" % preset, absf(box.end.y - 0.875 * 9.0) < 1e-3, str(box))
		_check("room_%s_floor_whole" % preset, stage._floor_mat.get_shader_parameter("far_z") == null)
	var a := node.mesh.surface_get_arrays(0)
	var verts: PackedVector3Array = a[Mesh.ARRAY_VERTEX]
	var inward := true
	for i in range(0, verts.size(), 3):  # clockwise seen from the middle of the room
		var n := (verts[i + 2] - verts[i]).cross(verts[i + 1] - verts[i])
		inward = inward and n.dot(Vector3(0, 0, 4) - verts[i]) > 0.0
	_check("room_walls_face_inward", inward)
	await process_frame
