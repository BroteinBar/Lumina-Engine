# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Headless check for the character focus camera mode (slow orbit around one of up to 8 actors).
##   redot --headless --path project --script res://tests/character_camera_check.gd
## Prints PASS/FAIL lines and a CHARACTER_CAMERA_CHECK_JSON summary; exits 1 on any failure.

const CHARACTER := "res://samples/compiled/characters/seed_san"
const FORMATION := "diamond_4v4"
const ALL_SLOTS := ["left_0", "left_1", "left_2", "left_3", "right_0", "right_1", "right_2", "right_3"]

var _checks: Array = []
var _errors: Array = []


func _initialize() -> void:
	_run.call_deferred()


func _check(name: String, ok: bool, detail: Variant = "") -> void:
	_checks.append({"name": name, "ok": ok, "detail": detail})
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", name, str(detail)])
	if not ok:
		_errors.append(name)


func _state(stage: LuminaStage) -> Dictionary:
	var s: Dictionary = stage.camera_rig.current
	return {"pos": s.get("pos", Vector3.ZERO), "look": s.get("look", Vector3.ZERO),
		"fov": float(s.get("fov", 0.0)), "roll": float(s.get("roll", 0.0)),
		"z_flatten": float(s.get("z_flatten", 0.0))}


func _same(a: Dictionary, b: Dictionary, eps := 1e-5) -> bool:
	return (a["pos"] as Vector3).distance_to(b["pos"]) < eps \
		and (a["look"] as Vector3).distance_to(b["look"]) < eps \
		and absf(float(a["fov"]) - float(b["fov"])) < eps \
		and absf(float(a["roll"]) - float(b["roll"])) < eps \
		and absf(float(a["z_flatten"]) - float(b["z_flatten"])) < eps


func _orbit_expected(actor_pos: Vector3, tick: int, opts: Dictionary) -> Dictionary:
	var speed := float(opts.get("orbit_speed_deg_per_sec", 10.0))
	var direction := float(opts.get("direction", 1.0))
	if direction != 0.0:
		direction = 1.0 if direction > 0.0 else -1.0
	var yaw_deg := float(opts.get("yaw_start_deg", 0.0)) + speed * direction * float(tick) / 60.0
	var pitch_min := float(opts.get("pitch_min_deg", -6.0))
	var pitch_max := float(opts.get("pitch_max_deg", 18.0))
	var period := maxf(float(opts.get("pitch_period_ticks", 360)), 1.0)
	var phase := deg_to_rad(float(opts.get("pitch_phase_deg", 0.0)))
	var wave := 0.5 + 0.5 * sin(TAU * float(tick) / period + phase)
	var pitch_deg := lerpf(pitch_min, pitch_max, wave)
	var yaw := deg_to_rad(yaw_deg)
	var pitch := deg_to_rad(pitch_deg)
	var d := float(opts.get("distance", 4.8))
	var h := float(opts.get("height", 1.0))
	var center := Vector3(actor_pos.x, 0.0, actor_pos.z)
	var look := center + Vector3(0.0, h, 0.0)
	var pos := look + Vector3(sin(yaw) * cos(pitch) * d, sin(pitch) * d, cos(yaw) * cos(pitch) * d)
	return {"pos": pos, "look": look, "fov": float(opts.get("fov", 30.0)),
		"roll": float(opts.get("roll_deg", 0.0)), "z_flatten": float(opts.get("z_flatten", 0.0))}


func _seek_case(stage: LuminaStage, slot: String, opts: Dictionary, frames: Array, last: int) -> bool:
	if not stage.play_choreography("res://samples/choreography/combo_3hit_1h.yaml",
		{"weapons_root": "res://samples/compiled/weapons"}):
		return false
	if not stage.set_character_camera(StringName(slot), opts):
		return false
	var snaps := {}
	for t in last + 1:
		if t > 0:
			stage.step_tick(1)
		if frames.has(t):
			snaps[str(t)] = stage.snapshot()
	for t in frames:
		stage.seek_tick(t)
		if JSON.stringify(stage.snapshot()) != JSON.stringify(snaps[str(t)]):
			return false
	return true


func _theme_layer(stage: LuminaStage, name: String) -> Dictionary:
	for layer in stage._theme_layers:
		if str((layer["node"] as Node).name) == name:
			return layer
	return {}


func _layer_state(stage: LuminaStage) -> Dictionary:
	var out := {}
	for layer in stage._theme_layers:
		var node: MeshInstance3D = layer["node"]
		out[str(node.name)] = {"transform": var_to_str(node.transform), "visible": node.visible}
	return out


func _card_faces_camera(stage: LuminaStage, layer: Dictionary) -> bool:
	var node: MeshInstance3D = layer["node"]
	var actor: LuminaActor = stage.get_actor(StringName(stage.character_camera_slot))
	var focus_pos := actor.global_position if actor != null else Vector3.ZERO
	var cam_forward := -stage.camera.global_transform.basis.z
	cam_forward.y = 0.0
	if cam_forward.length_squared() < 1e-6:
		cam_forward = Vector3(0.0, 0.0, -1.0)
	cam_forward = cam_forward.normalized()
	var distance := float(layer["distance"])
	var expected_pos := Vector3(focus_pos.x + cam_forward.x * distance, node.position.y,
		focus_pos.z + cam_forward.z * distance)
	if node.position.distance_to(expected_pos) > 1e-4:
		return false
	return node.basis.z.normalized().dot(-cam_forward) > 0.999


func _card_edges_outside(stage: LuminaStage, layer: Dictionary) -> bool:
	var node: MeshInstance3D = layer["node"]
	var width := float(layer["width"])
	var height := float(layer["height"])
	var vp := stage.get_viewport().get_visible_rect().size
	for sx in [-1.0, 1.0]:
		for sy in [-1.0, 1.0]:
			var world := node.transform * Vector3(sx * width * 0.5, sy * height * 0.5, 0.0)
			var screen := stage.camera.unproject_position(world)
			if screen.x > 0.0 and screen.x < vp.x:
				return false
	return true


func _ruins_edges_transparent(layer: Dictionary) -> bool:
	var tex: Texture2D = layer.get("texture")
	if tex == null:
		return false
	var img := tex.get_image()
	if img == null or img.is_empty():
		return false
	var w := img.get_width()
	var h := img.get_height()
	for x in [0, w / 2, w - 1]:
		if img.get_pixel(x, 0).a > 0.05 or img.get_pixel(x, h - 1).a > 0.05:
			return false
	return true


func _surround_bottom_below_frustum(stage: LuminaStage) -> bool:
	var sky: MeshInstance3D = stage._surround_sky
	if sky == null:
		return false
	var half_h := sky.mesh.get_aabb().size.y * 0.5
	var bottom_y := sky.position.y - half_h
	var cam_pos := stage.camera.global_position
	var cam_radius := Vector2(cam_pos.x, cam_pos.z).length()
	var nearest := maxf(95.0 - cam_radius, 1.0)
	var elevation := atan2(bottom_y - cam_pos.y, nearest)
	var fwd := -stage.camera.global_transform.basis.z
	var pitch := asin(clampf(fwd.y, -1.0, 1.0))
	var bottom_frustum := pitch - deg_to_rad(stage.camera.fov * 0.5)
	return elevation < bottom_frustum


func _coverage(stage: LuminaStage, focus_slot: String) -> float:
	var focus: LuminaActor = stage.get_actor(StringName(focus_slot))
	if focus == null:
		return 1.0
	var fb := stage._actor_screen_box(focus)
	var fa := maxf(fb.size.x * fb.size.y, 1.0)
	var fd := stage._actor_depth(focus)
	var cov := 0.0
	for key in stage.actors:
		if key == focus_slot:
			continue
		var other: LuminaActor = stage.actors[key]
		var ob := stage._actor_screen_box(other)
		var overlap := stage._rect_overlap_area(fb, ob) / fa
		var op := float(stage._occluder_opacity.get(key, 1.0))
		var od := stage._actor_depth(other)
		if od < fd - 0.05:
			cov += overlap * op
	return cov


func _color_close(a: Color, b: Color, tol := 0.02) -> bool:
	return absf(a.r - b.r) <= tol and absf(a.g - b.g) <= tol and absf(a.b - b.b) <= tol


func _mean_texture_row(img: Image, v: float) -> Color:
	var w := img.get_width()
	var h := img.get_height()
	var y := clampi(int(v * float(h)), 0, h - 1)
	var r := 0.0
	var g := 0.0
	var b := 0.0
	for x in w:
		var c := img.get_pixel(x, y)
		r += c.r
		g += c.g
		b += c.b
	return Color(r / float(w), g / float(w), b / float(w))


func _run() -> void:
	root.size = Vector2i(1280, 720)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	stage.use_builtin_environment = false
	stage.use_contour_compositor = false
	root.add_child(stage)
	await process_frame
	_check("formation_applied", stage.set_formation_preset(FORMATION))
	for slot in ALL_SLOTS:
		var skin := &"moonlight_crimson" if slot == "right_0" else &"default"
		var actor := stage.spawn_actor(StringName(slot), CHARACTER, skin)
		_check("spawn_%s" % slot, actor != null)
	_check("eight_actors", stage.actors.size() == 8, "%d actors" % stage.actors.size())

	# Baseline choreography camera at tick 0 (no choreography: neutral formation framing).
	stage._update_camera(0)
	var baseline0 := _state(stage)
	stage._update_camera(60)
	var baseline60 := _state(stage)
	_check("baseline_neutral", absf(float(baseline0["fov"]) - 23.0) < 1e-4,
		"fov %.2f" % float(baseline0["fov"]))

	# Invalid slot is rejected and leaves the mode off.
	_check("invalid_slot_rejected", not stage.set_character_camera(&"left_9", {}))
	_check("invalid_slot_mode_off", not stage.character_camera and stage.character_camera_slot == "")

	# Every one of the eight actors can be focused; the look target follows that actor.
	var opts := {"blend_ticks": 0, "orbit_speed_deg_per_sec": 12.0, "yaw_start_deg": 0.0,
		"pitch_min_deg": 0.0, "pitch_max_deg": 0.0, "pitch_period_ticks": 360,
		"distance": 4.0, "height": 1.0, "fov": 30.0}
	for slot in ALL_SLOTS:
		_check("focus_%s" % slot, stage.set_character_camera(StringName(slot), opts))
		stage._update_camera(0)
		var actor: LuminaActor = stage.get_actor(StringName(slot))
		var expected := _orbit_expected(actor.global_position, 0, opts)
		var got := _state(stage)
		_check("focus_%s_geometry" % slot, _same(got, expected),
			"got %s expected %s" % [str(got), str(expected)])
		_check("focus_%s_slot" % slot, stage.character_camera and stage.character_camera_slot == slot)

	# Slow orbit: yaw advances at the configured rate and pitch sweeps between min and max.
	var orbit_opts := {"blend_ticks": 0, "orbit_speed_deg_per_sec": 10.0, "direction": 1.0,
		"yaw_start_deg": 0.0, "pitch_min_deg": -6.0, "pitch_max_deg": 18.0,
		"pitch_period_ticks": 360, "pitch_phase_deg": 0.0, "distance": 4.8, "height": 1.0, "fov": 30.0}
	_check("orbit_set", stage.set_character_camera(&"left_2", orbit_opts))
	var actor2: LuminaActor = stage.get_actor(&"left_2")
	var p0 := actor2.global_position
	stage._update_camera(0)
	var s0 := _state(stage)
	stage._update_camera(60)
	var s60 := _state(stage)
	stage._update_camera(90)
	var s90 := _state(stage)
	stage._update_camera(270)
	var s270 := _state(stage)
	stage._update_camera(360)
	var s360 := _state(stage)
	_check("orbit_tick0_geometry", _same(s0, _orbit_expected(p0, 0, orbit_opts)))
	_check("orbit_tick60_geometry", _same(s60, _orbit_expected(p0, 60, orbit_opts)))
	_check("orbit_tick90_geometry", _same(s90, _orbit_expected(p0, 90, orbit_opts)))
	_check("orbit_tick270_geometry", _same(s270, _orbit_expected(p0, 270, orbit_opts)))
	_check("orbit_tick360_geometry", _same(s360, _orbit_expected(p0, 360, orbit_opts)))
	# yaw 10 deg/s -> 10 deg at tick 60, 20 deg at tick 120; pitch 6 deg at tick 0, 18 deg at 90, -6 deg at 270.
	var yaw60 := rad_to_deg(atan2(s60["pos"].x - s60["look"].x, s60["pos"].z - s60["look"].z))
	var yaw120 := rad_to_deg(atan2(_orbit_expected(p0, 120, orbit_opts)["pos"].x - p0.x,
		_orbit_expected(p0, 120, orbit_opts)["pos"].z - p0.z))
	_check("orbit_yaw_slow", absf(yaw60 - 10.0) < 1e-4 and absf(yaw120 - 20.0) < 1e-4,
		"yaw60 %.3f yaw120 %.3f" % [yaw60, yaw120])
	var pitch0 := rad_to_deg(asin((s0["pos"].y - s0["look"].y) / 4.8))
	var pitch90 := rad_to_deg(asin((s90["pos"].y - s90["look"].y) / 4.8))
	var pitch270 := rad_to_deg(asin((s270["pos"].y - s270["look"].y) / 4.8))
	_check("orbit_pitch_varies", absf(pitch0 - 6.0) < 1e-4 and absf(pitch90 - 18.0) < 1e-4 and absf(pitch270 + 6.0) < 1e-4,
		"pitch0 %.3f pitch90 %.3f pitch270 %.3f" % [pitch0, pitch90, pitch270])

	# Deterministic: evaluating the same tick twice gives the same camera state.
	stage._update_camera(123)
	var a := _state(stage)
	stage._update_camera(123)
	var b := _state(stage)
	_check("orbit_deterministic", _same(a, b))

	# Blend-in: at tick 0 the camera is still the choreography camera; after blend_ticks it is the orbit.
	var blend_opts := orbit_opts.duplicate()
	blend_opts["blend_ticks"] = 24
	_check("blend_set", stage.set_character_camera(&"left_2", blend_opts))
	stage._update_camera(0)
	var blend0 := _state(stage)
	stage._update_camera(12)
	var blend12 := _state(stage)
	stage._update_camera(24)
	var blend24 := _state(stage)
	_check("blend_starts_at_choreography", _same(blend0, baseline0))
	_check("blend_mid_is_between", not _same(blend12, blend0) and not _same(blend12, blend24))
	_check("blend_ends_at_orbit", _same(blend24, _orbit_expected(p0, 24, blend_opts)))

	# Clear restores the choreography camera.
	stage.clear_character_camera()
	stage._update_camera(60)
	var cleared := _state(stage)
	_check("clear_mode_off", not stage.character_camera and stage.character_camera_slot == "")
	_check("clear_restores_choreography", _same(cleared, baseline60),
		"got %s expected %s" % [str(cleared), str(baseline60)])

	# Free orbit and character focus are mutually exclusive.
	_check("focus_before_free", stage.set_character_camera(&"right_1", orbit_opts))
	stage.set_free_camera(true)
	_check("free_clears_character", stage.free_camera and not stage.character_camera)
	stage.set_free_camera(false)
	_check("free_off_keeps_character_off", not stage.free_camera and not stage.character_camera)
	_check("focus_clears_free", stage.set_character_camera(&"right_1", orbit_opts) and not stage.free_camera)

	# Removing the focused actor clears the mode.
	_check("remove_focused_actor", stage.remove_actor(&"right_1"))
	_check("remove_clears_character", not stage.character_camera and stage.get_actor(&"right_1") == null)

	# Seek determinism with a real choreography: step to tick 60, then seek_tick(60) reproduces the camera.
	_check("play_choreography", stage.play_choreography("res://samples/choreography/combo_3hit_1h.yaml",
		{"weapons_root": "res://samples/compiled/weapons"}))
	_check("seek_focus_set", stage.set_character_camera(&"left_2", orbit_opts))
	stage.step_tick(60)
	var stepped := _state(stage)
	stage.seek_tick(60)
	var seeked := _state(stage)
	_check("seek_reproduces_character_camera", _same(stepped, seeked),
		"stepped %s seeked %s" % [str(stepped), str(seeked)])

	# Acceptance: seek determinism at higher orbit speeds, a fast pitch sweep, and blend lengths
	# including ticks inside the blend. The played run clears the focus slots after the glide-back,
	# so these cases also cover re-arming the preset focus ramp on seek.
	var speed_frames := [0, 30, 60, 90, 120, 150, 180, 210]
	for speed in [10.0, 60.0, 180.0]:
		var o := orbit_opts.duplicate()
		o["orbit_speed_deg_per_sec"] = speed
		_check("seek_speed_%d" % int(speed), _seek_case(stage, "left_2", o, speed_frames, 210))
	var pitch_opts := orbit_opts.duplicate()
	pitch_opts["orbit_speed_deg_per_sec"] = 60.0
	pitch_opts["pitch_period_ticks"] = 60
	_check("seek_pitch_period_60", _seek_case(stage, "left_2", pitch_opts,
		[0, 15, 30, 45, 60, 90, 120, 150, 180, 210], 210))
	var blend_frames := [0, 12, 30, 60, 90, 120, 150, 180, 210]
	for blend in [0, 24, 90]:
		var seek_blend_opts := orbit_opts.duplicate()
		seek_blend_opts["orbit_speed_deg_per_sec"] = 60.0
		seek_blend_opts["blend_ticks"] = blend
		_check("seek_blend_%d" % blend, _seek_case(stage, "left_2", seek_blend_opts, blend_frames, 210))

	# seek_tick is capped at duration_ticks + max_seek_ticks so a huge host tick cannot replay
	# forever. Use a small cap here so the test stays fast.
	var saved_max_seek := stage.max_seek_ticks
	stage.max_seek_ticks = 10
	_check("seek_cap_play", stage.play_choreography("res://samples/choreography/combo_3hit_1h.yaml",
		{"weapons_root": "res://samples/compiled/weapons"}))
	stage.seek_tick(1000000)
	_check("seek_capped", stage.get_tick() == stage.get_duration_ticks() + 10,
		"tick %d expected %d" % [stage.get_tick(), stage.get_duration_ticks() + 10])
	stage.max_seek_ticks = saved_max_seek

	stage.free()

	# Painted backdrop under the character camera: the fixed-camera sky band is replaced by a full
	# 360 deg surround sky cylinder, the ruins card becomes a cylindrical billboard facing the live
	# camera, and clear restores the battle backdrop exactly.
	var themed: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	themed.auto_step = false
	themed.use_contour_compositor = false
	themed.stage_theme_path = "res://samples/stages/twilight_ruins/stage_theme.yaml"
	root.add_child(themed)
	await process_frame
	_check("themed_formation", themed.set_formation_preset(FORMATION))
	for slot in ALL_SLOTS:
		var skin := &"moonlight_crimson" if slot == "right_0" else &"default"
		themed.spawn_actor(StringName(slot), CHARACTER, skin)
	_check("themed_eight_actors", themed.actors.size() == 8, "%d actors" % themed.actors.size())
	themed._process_tick(0)
	var sky_layer := _theme_layer(themed, "Layer_sky")
	var ruins_layer := _theme_layer(themed, "Layer_ruins")
	_check("themed_layers_found", not sky_layer.is_empty() and not ruins_layer.is_empty())
	_check("themed_surround_sky_built", themed._surround_sky != null and not themed._surround_sky.visible)
	_check("themed_ruins_edges_transparent", _ruins_edges_transparent(ruins_layer))
	var baseline_layers := _layer_state(themed)
	var baseline_far_z: Variant = themed._floor_mat.get_shader_parameter("far_z")
	var baseline_surround_fade: Variant = themed._floor_mat.get_shader_parameter("surround_fade")
	var baseline_surround_center: Variant = themed._floor_mat.get_shader_parameter("surround_center")
	var baseline_surround_start: Variant = themed._floor_mat.get_shader_parameter("surround_start")
	var baseline_surround_end: Variant = themed._floor_mat.get_shader_parameter("surround_end")
	var baseline_snap := themed.snapshot()
	var baseline_cam: Dictionary = baseline_snap["camera"]
	_check("themed_character_camera", themed.set_character_camera(&"left_2", {"orbit_speed_deg_per_sec": 60.0}))
	_check("themed_surround_sky_visible", themed._surround_sky.visible)
	_check("themed_sky_band_hidden", not (sky_layer["node"] as MeshInstance3D).visible)
	_check("themed_ruins_visible", (ruins_layer["node"] as MeshInstance3D).visible)
	# Surround sky keeps the theme's warm horizon at the horizon line, matching the battle backdrop.
	var sky_tex: Texture2D = sky_layer.get("texture")
	var sky_img := sky_tex.get_image()
	var warm_row := themed._sky_warm_row(sky_img, float(sky_layer["horizon"]))
	var battle_horizon := themed._sample_image_row(sky_img, warm_row)
	var surround_horizon: Color = themed._surround_sky_mat.get_shader_parameter("horizon_color")
	_check("themed_surround_horizon_matches_battle", _color_close(surround_horizon, battle_horizon, 0.02),
		"surround %s battle %s" % [str(surround_horizon), str(battle_horizon)])
	_check("themed_surround_warm_at_horizon",
		absf(float(themed._surround_sky_mat.get_shader_parameter("warm_y")) - float(sky_layer["horizon"])) < 1e-6)
	_check("themed_surround_stops_span_cylinder",
		absf(float(themed._surround_sky_mat.get_shader_parameter("zenith_y"))) < 1e-6
		and float(themed._surround_sky_mat.get_shader_parameter("upper_y")) > 0.0
		and float(themed._surround_sky_mat.get_shader_parameter("upper_y")) < float(sky_layer["horizon"])
		and float(themed._surround_sky_mat.get_shader_parameter("ground_y")) > float(sky_layer["horizon"])
		and absf(float(themed._surround_sky_mat.get_shader_parameter("bottom_y")) - 1.0) < 1e-6)
	# The surround sky samples the theme's sky painting with the same world-to-texture mapping as
	# the battle sky layer, so the battle view and the character camera at tick 0 match at 10%,
	# 30% and 50% of the frame height.
	_check("themed_surround_sky_uses_texture",
		bool(themed._surround_sky_mat.get_shader_parameter("use_texture"))
		and themed._surround_sky_mat.get_shader_parameter("sky_texture") == sky_layer["texture"])
	_check("themed_surround_sky_mapping",
		absf(float(themed._surround_sky_mat.get_shader_parameter("sky_center_y")) - float(sky_layer["node"].position.y)) < 1e-4
		and absf(float(themed._surround_sky_mat.get_shader_parameter("sky_height")) - float(sky_layer["height"])) < 1e-4)
	# Compare the battle view with the character camera at tick 0 at 10%, 30% and 50% of the frame
	# height. Both views share the same camera at tick 0 (the character camera blends in from the
	# choreography camera), and the surround samples the sky painting with the battle sky layer's
	# world-to-texture mapping, so the mean sky colours at those rows match.
	var row_match := true
	var row_details := []
	var vp := themed.get_viewport().get_visible_rect().size
	for frac in [0.1, 0.3, 0.5]:
		var ray_dir := themed.camera.project_ray_normal(Vector2(vp.x * 0.5, vp.y * frac))
		var pos := themed.camera.global_position
		var qa := ray_dir.x * ray_dir.x + ray_dir.z * ray_dir.z
		var qb := 2.0 * (pos.x * ray_dir.x + pos.z * ray_dir.z)
		var qc := pos.x * pos.x + pos.z * pos.z - 95.0 * 95.0
		var disc := qb * qb - 4.0 * qa * qc
		if disc < 0.0:
			row_match = false
			continue
		var tt := (-qb + sqrt(disc)) / (2.0 * qa)
		var hit := pos + ray_dir * tt
		var battle_v := 0.5 - (hit.y - float(sky_layer["node"].position.y)) / float(sky_layer["height"])
		var surround_v := 0.5 - (hit.y - float(themed._surround_sky_mat.get_shader_parameter("sky_center_y"))) / float(themed._surround_sky_mat.get_shader_parameter("sky_height"))
		var battle_mean := _mean_texture_row(sky_img, battle_v)
		var surround_mean := _mean_texture_row(sky_img, surround_v)
		var close := _color_close(battle_mean, surround_mean, 0.02)
		row_match = row_match and close
		row_details.append("%d%% battle %s surround %s" % [int(frac * 100), str(battle_mean), str(surround_mean)])
	_check("themed_surround_sky_matches_battle_rows", row_match, ", ".join(row_details))
	# Floor outer edge fades to transparent with a radial alpha so the floor cut is invisible under orbit.
	var floor_fade: Variant = themed._floor_mat.get_shader_parameter("surround_fade")
	var floor_end: Variant = themed._floor_mat.get_shader_parameter("surround_end")
	var floor_start: Variant = themed._floor_mat.get_shader_parameter("surround_start")
	var floor_far: Variant = themed._floor_mat.get_shader_parameter("far_z")
	_check("themed_floor_surround_fade", floor_fade != null and absf(float(floor_fade) - 1.0) < 1e-6)
	_check("themed_floor_fade_covers_cut", floor_end != null and floor_far != null and float(floor_end) >= float(floor_far) - 1e-4,
		"end %s far %s" % [str(floor_end), str(floor_far)])
	_check("themed_floor_fade_is_radial_alpha",
		floor_start != null and floor_end != null and float(floor_start) < float(floor_end)
		and themed._floor_mat.shader.code.contains("ALPHA") and themed._floor_mat.shader.code.contains("surround_fade"))
	var orbit_ticks := [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330, 360]
	var billboard_ok := true
	var edges_ok := true
	var sky_ok := true
	var horizon_ok := true
	for t in orbit_ticks:
		themed._update_camera(t)
		if not _card_faces_camera(themed, ruins_layer):
			billboard_ok = false
		if not _card_edges_outside(themed, ruins_layer):
			edges_ok = false
		if not _surround_bottom_below_frustum(themed):
			sky_ok = false
		var node: MeshInstance3D = ruins_layer["node"]
		var horizon_y := node.position.y + (0.5 - float(ruins_layer["horizon"])) * float(ruins_layer["height"]) * node.scale.y
		var expected_horizon := themed._backdrop_horizon_y(themed._preset.get("camera", LuminaFormationPreset.LEGACY_CAMERA),
			themed._backdrop_frac, float(ruins_layer["distance"]))
		if absf(horizon_y - expected_horizon) > 1e-4:
			horizon_ok = false
	_check("themed_ruins_billboard_faces_camera", billboard_ok)
	_check("themed_ruins_edges_outside_view", edges_ok)
	_check("themed_surround_sky_covers_bottom", sky_ok)
	_check("themed_ruins_horizon_stays_put", horizon_ok)

	# 360 deg orbit: other fighters that pass in front of the focused fighter are faded so the
	# focused fighter is never more than 10% covered. The fade is eased over ~6 ticks.
	var focus_actor: LuminaActor = themed.get_actor(&"left_2")
	var max_cov := 0.0
	var faded_seen := false
	var focus_opacity_ok := true
	for t in 361:
		if t > 0:
			themed.step_tick(1)
		max_cov = maxf(max_cov, _coverage(themed, "left_2"))
		if not is_equal_approx(focus_actor._actor_opacity, 1.0):
			focus_opacity_ok = false
		for key in themed._occluder_opacity:
			if float(themed._occluder_opacity[key]) < 0.5:
				faded_seen = true
	_check("themed_orbit_coverage_le_10pct", max_cov <= 0.10, "max %.3f" % max_cov)
	_check("themed_orbit_fades_occluders", faded_seen)
	_check("themed_focus_never_faded", focus_opacity_ok)

	themed.clear_character_camera()
	_check("themed_clear_hides_surround", not themed._surround_sky.visible)
	_check("themed_clear_restores_layers", _layer_state(themed) == baseline_layers,
		"layers changed after clear")
	_check("themed_clear_restores_floor", themed._floor_mat.get_shader_parameter("far_z") == baseline_far_z)
	_check("themed_clear_restores_floor_surround",
		themed._floor_mat.get_shader_parameter("surround_fade") == baseline_surround_fade
		and themed._floor_mat.get_shader_parameter("surround_center") == baseline_surround_center
		and themed._floor_mat.get_shader_parameter("surround_start") == baseline_surround_start
		and themed._floor_mat.get_shader_parameter("surround_end") == baseline_surround_end)
	_check("themed_clear_restores_camera_snapshot", JSON.stringify(themed.snapshot()["camera"]) == JSON.stringify(baseline_cam))

	# isolate: true hides every other actor for showcase screens.
	_check("themed_isolate_set", themed.set_character_camera(&"left_2",
		{"orbit_speed_deg_per_sec": 60.0, "isolate": true}))
	for t in 12:
		themed.step_tick(1)
	var isolate_ok := true
	for key in themed.actors:
		if key == "left_2":
			continue
		if float(themed._occluder_opacity.get(key, 1.0)) > 0.01:
			isolate_ok = false
	_check("themed_isolate_hides_others", isolate_ok)
	# The camera goes straight on to somebody who was hidden until now.
	themed.set_character_camera(&"right_1", {"orbit_speed_deg_per_sec": 60.0, "isolate": true})
	themed.step_tick(1)
	_check("a_faded_actor_comes_back_when_looked_at", is_equal_approx((themed.actors["right_1"] as LuminaActor)._actor_opacity, 1.0),
		(themed.actors["right_1"] as LuminaActor)._actor_opacity)
	themed.clear_character_camera()
	var restored_ok := true
	for key in themed.actors:
		if not is_equal_approx((themed.actors[key] as LuminaActor)._actor_opacity, 1.0):
			restored_ok = false
	_check("themed_clear_restores_opacity", restored_ok)
	themed.free()

	# Director wiring: the roster selector spawns 8 actors and the character camera toggle drives
	# the stage through the same public commands a host game uses.
	var director: Node = load("res://director/director_app.tscn").instantiate()
	root.add_child(director)
	await process_frame
	_check("director_ready", director.stage != null)
	director._apply_roster(1)
	_check("director_roster_8", director.stage.actors.size() == 8, "%d actors" % director.stage.actors.size())
	director._toggle_character_camera(true)
	_check("director_character_camera_on", director.stage.character_camera and director.stage.character_camera_slot != "")
	director._toggle_character_camera(false)
	_check("director_character_camera_off", not director.stage.character_camera)
	director.free()

	var summary := {"checks": _checks.size(), "failed": _errors.size(), "errors": _errors}
	print("CHARACTER_CAMERA_CHECK_JSON:" + JSON.stringify(summary))
	print("character_camera_check: %d checks, %d failed" % [_checks.size(), _errors.size()])
	quit(1 if not _errors.is_empty() else 0)
