# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Deterministic capture / verification runner.
##
##   scripts/run_director.sh --headless --choreography combo_3hit_1h --frames 0,18,36 --out /tmp/x
##
## Spawns the sample character in left_0 (caster) and right_0 (target), plays the choreography tick
## by tick, and writes <out>/events.json with the signal trace, per-frame snapshots and a list of
## checks. PNG frames are written when a real renderer is available; under --headless (dummy
## renderer) they are skipped and the file says so. Exit code 0 iff every check passed.
##
## Checks: expected events fired on the right ticks; a second full run and seek_tick() to each
## frame reproduce the trace and snapshots exactly; every Lumina shader in use compiled and the
## contour compute shader built to SPIR-V; the imported mesh's UV2 decodes to unit outline normals;
## the pose and (for two-handed weapons) the off-hand IK land where they should; skin swap, both
## style presets and all debug views run.
##
## Options: --choreography <name|path> --frames a,b,c --out <dir> [--skin <id>] [--target-skin <id>]
## [--weapon <id>] [--preset <name>] [--size WxH] [--roster 4v4] [--caster-bundle <path>] [--target-bundle <path>]
## [--styles slot=style,...]
## [--character-camera <slot>] [--character-camera-<param> <value>] [--no-strict]
## `--character-camera` enables the slow character focus orbit on that formation slot; the
## `--character-camera-*` overrides accept the LuminaCameraRig.CHARACTER_CAMERA_DEFAULTS keys.

const SAMPLES := "res://samples/"

var _args := {}
var _checks: Array = []
var _errors: Array = []


func _initialize() -> void:
	_main.call_deferred()


func _parse_args() -> void:
	var a := OS.get_cmdline_user_args()
	var i := 0
	while i < a.size():
		var k: String = a[i]
		if k.begins_with("--"):
			if i + 1 < a.size() and not a[i + 1].begins_with("--"):
				_args[k.substr(2)] = a[i + 1]
				i += 2
				continue
			_args[k.substr(2)] = true
		i += 1


func _check(name: String, ok: bool, detail: Variant = "") -> void:
	_checks.append({"name": name, "ok": ok, "detail": detail})
	print("%s  %s  %s" % ["PASS" if ok else "FAIL", name, str(detail)])
	if not ok:
		_errors.append(name)


func _main() -> void:
	_parse_args()
	var chor := str(_args.get("choreography", "combo_3hit_1h"))
	var chor_path := chor if chor.contains("/") or chor.ends_with(".yaml") or chor.ends_with(".json") else SAMPLES + "choreography/%s.yaml" % chor
	var out_dir := str(_args.get("out", "user://lumina_capture"))
	var frames: Array = []
	for f in str(_args.get("frames", "0")).split(",", false):
		frames.append(int(f))
	var all_frames := _args.has("all-frames")
	DirAccess.make_dir_recursive_absolute(out_dir)
	var rendering := DisplayServer.get_name() != "headless"
	if _args.has("size"):
		var wh := str(_args["size"]).split("x")
		if wh.size() == 2:
			root.size = Vector2i(int(wh[0]), int(wh[1]))
	print("lumina capture: %s frames=%s out=%s renderer=%s display=%s" % [chor_path, frames, out_dir,
		RenderingServer.get_current_rendering_method(), DisplayServer.get_name()])

	var spec := LuminaChoreographySpec.load_file(chor_path)
	_check("choreography_valid", spec.is_valid(), spec.errors)
	if not spec.is_valid():
		_finish(out_dir, {}, rendering)
		return
	var opts := {"weapons_root": SAMPLES + "compiled/weapons"}
	if _args.has("weapon"):
		opts["weapon_bundle_dir"] = SAMPLES + "compiled/weapons/" + str(_args["weapon"])
	if _args.has("motions-root"):
		opts["motions_root"] = str(_args["motions-root"])
	if _args.has("styles"):
		# --styles left_1=heavy_deliberate,right_0=light_quick: each fighter's generated-move style
		var st := {}
		for pair in str(_args["styles"]).split(",", false):
			if pair.contains("="):
				st[pair.get_slice("=", 0)] = pair.get_slice("=", 1)
		opts["styles"] = st

	# The formation the plate is authored against — an explicit --formation wins, then
	# the choreography's own `formation:` field, then the boss_4v1 roster's implied preset.
	if not _args.has("formation"):
		if spec.formation != null and str(spec.formation) != "":
			_args["formation"] = spec.formation
		elif str(_args.get("roster", "")) == "boss_4v1":
			_args["formation"] = "boss_4v1"

	# -------------------------------------------------------------------------------- run A
	var stage := await _make_stage()
	if stage == null:
		_finish(out_dir, {}, rendering)
		return
	_check("play_choreography", stage.play_choreography(chor_path, opts))
	# the stage's spec has the `moves` track expanded (each move's clip and its contact hit for this
	# fighter's body and style), which a spec read from the file alone cannot know
	if stage.spec != null:
		spec = stage.spec
	var duration := stage.get_duration_ticks()
	var last := maxi(duration + 20, frames.max() if not frames.is_empty() else 0)
	if all_frames:
		# video mode: one PNG per 60 Hz tick (one tick per video frame at 60 fps)
		frames.clear()
		for t in last + 1:
			frames.append(t)
	var snaps := {}
	var pngs: Array = []
	var springs_moved := false
	var blink_seen := false
	var offhand := []
	var rest_springs := _spring_state(stage)
	var lowest_ankle := 1e9
	for t in last + 1:
		if t > 0:
			stage.step_tick(1)
		if frames.has(t):
			snaps[str(t)] = stage.snapshot()
			if rendering:
				await RenderingServer.frame_post_draw
				var img := root.get_texture().get_image()
				var png := out_dir.path_join("frame_%04d.png" % t)
				img.save_png(png)
				pngs.append(png)
		if _spring_state(stage) != rest_springs:
			springs_moved = true
		var ca := stage.get_actor(StringName(spec.caster_slot))
		lowest_ankle = minf(lowest_ankle, minf(ca.get_bone_world("leftFoot").origin.y, ca.get_bone_world("rightFoot").origin.y))
		for a in stage.actors.values():
			if (a as LuminaActor).face.blink_weight(t) > 0.0:
				blink_seen = true
			var e: float = (a as LuminaActor).grip.last_offhand_error
			if e >= 0.0:
				offhand.append(e)
	var trace_a: Array = stage.trace.duplicate(true)

	# ----------------------------------------------------------------------- expected events
	var got := []
	for r in trace_a:
		var args: Array = r["args"]
		var sig: String = r["signal"]
		var key := ""
		if sig == "hit_frame":
			key = str(r.get("extra", {}).get("id", ""))
		elif sig == "projectile_spawned":
			# projectile_spawned(action_id, caster_slot, projectile_id): the projectile id is the
			# meaningful key (matches expected_events); args[0] is the choreography id.
			key = str(args[2]) if args.size() > 2 else str(args[0])
		else:
			key = str(args[0])
		got.append({"tick": r["tick"], "signal": sig, "key": key})
	got.sort_custom(func(x, y):
		if x["tick"] != y["tick"]:
			return x["tick"] < y["tick"]
		if x["signal"] != y["signal"]:
			return x["signal"] < y["signal"]
		return x["key"] < y["key"])
	var expected := spec.expected_events()
	_check("expected_events_fired", JSON.stringify(got) == JSON.stringify(expected),
		"%d expected, %d emitted" % [expected.size(), got.size()])
	var hits := trace_a.filter(func(r): return r["signal"] == "hit_frame")
	_check("hit_frames_have_world_positions", hits.all(func(r): return (r["args"][4] as Array)[1] > 0.3), hits.size())

	# ------------------------------------------------------------------------------- pose sanity
	_pose_checks(stage, spec)
	if not offhand.is_empty():
		var worst: float = offhand.max()
		_check("two_handed_offhand_ik_error_lt_2cm", worst < 0.02, "max %.4f m over %d ticks" % [worst, offhand.size()])
	_check("spring_bones_simulated", springs_moved)
	_check("feet_never_below_floor", lowest_ankle > 0.02, "lowest caster ankle %.3f m" % lowest_ankle)
	# Blink phases hash slot + character id, so whether a blink lands inside a clip's `blink: auto`
	# windows is luck. Sweep one full blink period afterwards instead: every actor's auto-blink must
	# come due, and on an actor with a blink expression it must actually move the blink morph.
	var blink_detail := []
	var blink_ok := true
	for a in stage.actors.values():
		var f: LuminaFaceController = (a as LuminaActor).face
		f.blink_mode = "auto"
		var peak := -1
		for k in LuminaFaceController.BLINK_PERIOD:
			if f.blink_weight(last + 1 + k) >= 1.0:
				peak = last + 1 + k
				break
		var morph := -1.0
		if f.has_expression("blink") and peak >= 0:
			f.step(peak, Vector3(NAN, NAN, NAN))
			for bd in f._binds["blink"]:
				morph = maxf(morph, (bd[0] as MeshInstance3D).get_blend_shape_value(bd[1]))
		blink_detail.append("%s: blink peak at tick %d, blink morph %s" % [(a as LuminaActor).character_id, peak,
			"%.2f" % morph if morph >= 0.0 else "none (no blink expression)"])
		blink_ok = blink_ok and peak >= 0 and (morph < 0.0 or morph > 0.9)
	_check("auto_blink_fired", blink_ok, ", ".join(blink_detail) + ("; blinked during the clip" if blink_seen else ""))

	# ---------------------------------------------------------------------------- determinism
	stage.play_choreography(chor_path, opts)
	var snaps_b := {}
	for t in last + 1:
		if t > 0:
			stage.step_tick(1)
		if frames.has(t):
			snaps_b[str(t)] = stage.snapshot()
	_check("deterministic_trace_rerun", JSON.stringify(stage.trace) == JSON.stringify(trace_a), "%d signals" % trace_a.size())
	_check("deterministic_snapshots_rerun", JSON.stringify(snaps_b) == JSON.stringify(snaps))
	var seek_ok := true
	var seek_frames := frames.filter(func(t): return not all_frames or int(t) % 10 == 0)
	for t in seek_frames:
		stage.seek_tick(t)
		if JSON.stringify(stage.snapshot()) != JSON.stringify(snaps[str(t)]):
			seek_ok = false
			print("  seek mismatch at tick ", t)
	_check("deterministic_seek_tick", seek_ok, "%d frames" % seek_frames.size())
	if _args.has("character-camera"):
		var slot := str(_args["character-camera"])
		var actor := stage.get_actor(StringName(slot))
		var look: Vector3 = stage.camera_rig.current.get("look", Vector3.ZERO)
		var h := float(_args.get("character-camera-height", 1.0))
		var expected_look := actor.global_position + Vector3(0, h, 0) if actor != null else Vector3.ZERO
		_check("character_camera_focuses_actor", actor != null and look.distance_to(expected_look) < 0.05,
			"look %s actor %s" % [str(look), str(expected_look)])

	# ------------------------------------------------------------------------------ rendering
	_shader_checks(stage)
	_mesh_checks(stage)

	# ------------------------------------------------------------------- commands still work
	var caster := stage.get_actor(StringName(spec.caster_slot))
	# round-trip through another skin the caster owns (a single-skin bundle re-applies its default)
	var other := "default"
	for sid in (caster.rig.get("skins", {}) as Dictionary):
		if str(sid) != "default":
			other = str(sid)
			break
	var swap_ok := stage.swap_skin(StringName(spec.caster_slot), StringName(other)) and stage.swap_skin(StringName(spec.caster_slot), &"default")
	_check("swap_skin_roundtrip", swap_ok and str(caster.skin_id) == "default")
	for preset in LuminaMaterialFactory.STYLE_PRESETS:
		stage.set_style_preset(preset)
	stage.set_style_preset(str(_args.get("preset", "clean_cel")))
	for mode in [1, 2, 3, 0]:
		stage.set_debug_view(mode)
	stage.set_free_camera(true)
	stage.free_camera_orbit(30.0, 5.0, 0.1)
	stage.set_free_camera(false)
	stage.trigger_hitstop(4)
	stage.step_tick(6)
	_check("stage_commands_run", stage.get_tick() > 0)

	var report := {"schema_version": 1, "choreography": spec.id, "source": chor_path, "duration_ticks": duration,
		"frames": frames, "trace": trace_a, "expected_events": expected, "snapshots": snaps,
		"renderer": RenderingServer.get_current_rendering_method(), "display": DisplayServer.get_name(),
		"png_frames": pngs, "png_skipped_reason": "" if rendering else "headless dummy renderer: no GPU framebuffer to read back",
		"engine": Engine.get_version_info().string}
	stage.free()
	_finish(out_dir, report, rendering)


func _make_stage() -> LuminaStage:
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	if _args.has("preset"):
		stage.style_preset = str(_args["preset"])
	# painted sample stage theme (generic data); --stage-theme none keeps the procedural set
	var theme := str(_args.get("stage-theme", "res://samples/stages/twilight_ruins/stage_theme.yaml"))
	if theme != "none" and FileAccess.file_exists(theme):
		stage.stage_theme_path = theme
	root.add_child(stage)
	await process_frame
	# Apply the formation before spawning so preset slot scales (boss_4v1) take hold
	if _args.has("formation"):
		if not stage.set_formation_preset(_args["formation"]):
			_check("formation_preset", false, str(_args["formation"]))
	var bundle := SAMPLES + "compiled/characters/seed_san"
	# --caster-bundle: any compiled character bundle (res:// or absolute path) as the caster
	var caster_bundle := str(_args.get("caster-bundle", bundle))
	var a := stage.spawn_actor(&"left_0", caster_bundle, StringName(str(_args.get("skin", "default"))))
	var b := stage.spawn_actor(&"right_0", str(_args.get("target-bundle", bundle)),
		StringName(str(_args.get("target-skin", "moonlight_crimson" if not _args.has("target-bundle") else "default"))))
	_check("spawn_actors", a != null and b != null)
	if a == null or b == null:
		stage.free()
		return null
	# --roster 4v4: fill the staggered formation (left_1..3 / right_1..3) from the caster's bundle
	# so multi-unit choreographies can drive every slot. Everyone but the two role slots carries a
	# 1H sword so hand/blade sockets and grip IK are available wherever the choreography reaches;
	# left_0 / right_0 keep the exact 1v1 loadout (the caster's weapon comes from the choreography).
	if str(_args.get("roster", "")) == "4v4":
		var roster_ok := true
		var wdir := SAMPLES + "compiled/weapons/anime_sword_1h"
		for slot in [&"left_1", &"left_2", &"left_3", &"right_1", &"right_2", &"right_3"]:
			var extra := stage.spawn_actor(slot, caster_bundle, StringName(str(_args.get("skin", "default"))))
			if extra == null:
				roster_ok = false
				continue
			if not stage.equip_weapon(slot, wdir):
				roster_ok = false
		_check("spawn_4v4_roster", roster_ok and stage.actors.size() == 8, "%d actors" % stage.actors.size())
	# --roster boss_4v1 — the four-unit diamond on the left (everyone but left_0 carries
	# a 1H sword) facing the single large right_0 boss slot (its 1.7x scale comes from the preset).
	elif str(_args.get("roster", "")) == "boss_4v1":
		var roster_ok := true
		var wdir := SAMPLES + "compiled/weapons/anime_sword_1h"
		for slot in [&"left_1", &"left_2", &"left_3"]:
			var extra := stage.spawn_actor(slot, caster_bundle, StringName(str(_args.get("skin", "default"))))
			if extra == null or not stage.equip_weapon(slot, wdir):
				roster_ok = false
		_check("spawn_boss_roster", roster_ok and stage.actors.size() == 5, "%d actors" % stage.actors.size())
	# --character-camera <slot>: slow orbit around one formation slot (see LuminaCameraRig).
	if _args.has("character-camera"):
		var slot := str(_args["character-camera"])
		var cam_opts := {}
		for k in LuminaCameraRig.CHARACTER_CAMERA_DEFAULTS:
			if _args.has("character-camera-" + str(k)):
				cam_opts[k] = float(_args["character-camera-" + str(k)])
		_check("character_camera", stage.set_character_camera(StringName(slot), cam_opts), slot)
	# --attachments "slot=res://path/to/bundle;...": modular gear on the caster (rig-declared
	# attachments already equipped automatically at spawn)
	var att_arg := str(_args.get("attachments", ""))
	var att_wanted := 0
	if att_arg != "":
		for pair in att_arg.split(";"):
			var kv := pair.split("=")
			if kv.size() == 2:
				att_wanted += 1
				if not stage.equip_attachment(StringName(kv[0]), kv[1]):
					push_error("headless_capture: failed to equip attachment %s from %s" % [kv[0], kv[1]])
	var rig_atts := len(a.rig.get("attachments", []))
	if rig_atts > 0 or att_wanted > 0:
		_check("attachments_equipped", len(a.get_attachment_ids()) >= rig_atts + att_wanted)
	return stage


func _spring_state(stage: LuminaStage) -> String:
	var parts := PackedStringArray()
	for a in stage.actors.values():
		# the bones each fighter's spring solver drives (hair, cloth), whatever the rig calls them
		var sk: Skeleton3D = (a as LuminaActor).skeleton
		for i in (a as LuminaActor).springs.driven_bones():
			var q := sk.get_bone_pose_rotation(i)
			parts.append("%.4f,%.4f,%.4f" % [q.x, q.y, q.z])
	return "|".join(parts)


func _pose_checks(stage: LuminaStage, spec: LuminaChoreographySpec) -> void:
	stage.seek_tick(0)
	var c := stage.get_actor(StringName(spec.caster_slot))
	# FK mapping check on the unarmed target (the caster's arms may be moved by the grip IK)
	var tg := stage.get_actor(StringName(spec.target_slot))
	var shoulder := tg.get_bone_world("rightUpperArm").origin
	var thand := tg.get_bone_world("rightHand").origin
	var tfsm: LuminaActorFSM = stage.fsms.get(spec.target_slot)
	if tfsm != null and tfsm.uses_generated():
		# a generated idle may hold its guard up: the mapping check is then that the arm has left
		# the T-pose (hand drawn in from straight out at the side), not that it hangs low
		var lateral := Vector2(thand.x - shoulder.x, thand.z - shoulder.z).length()
		_check("pose_target_arm_out_of_tpose_at_tick0", lateral < 0.35, "target hand %.3f m from the shoulder sideways" % lateral)
	else:
		_check("pose_right_arm_lowered_at_tick0", thand.y < shoulder.y - 0.1, "target hand %.3f vs shoulder %.3f" % [thand.y, shoulder.y])
	var hand := c.get_bone_world("rightHand").origin
	# foot grounding: at tick 0 (standing) both ankles rest on the floor at ankle height
	var la := c.get_bone_world("leftFoot").origin.y
	var ra := c.get_bone_world("rightFoot").origin.y
	_check("feet_grounded_at_tick0", absf(la - ra) < 0.03 and minf(la, ra) > 0.02 and maxf(la, ra) < 0.16, "ankles %.3f / %.3f m" % [la, ra])
	if c.weapon != null:
		var tip := c.get_socket_world("blade_tip").origin
		var grip := c.get_socket_world("primary_grip").origin
		_check("weapon_in_right_hand", grip.distance_to(hand) < 0.12, "grip-hand %.3f m" % grip.distance_to(hand))
		_check("blade_points_away_from_grip", tip.distance_to(grip) > 0.8, "%.3f m" % tip.distance_to(grip))
	var head := c.get_anchor("head")
	_check("head_anchor_above_chest", head.y > c.get_anchor("chest").y, "%.3f" % head.y)


func _shader_checks(stage: LuminaStage) -> void:
	var shaders := {}
	for a in stage.actors.values():
		for m in (a as LuminaActor).get_lumina_materials():
			for p in LuminaMaterialFactory.chain(m):
				shaders[p.shader] = true
	for path in ["lumina_slash_ribbon.gdshader", "lumina_spark.gdshader", "lumina_screen_fx.gdshader", "lumina_hair_over_eyes.gdshader"]:
		shaders[load("res://addons/lumina/rendering/shaders/" + path)] = true
	var bad := 0
	for s in shaders:
		if (s as Shader).get_shader_uniform_list().is_empty():
			bad += 1
	_check("all_shaders_compile", bad == 0, "%d shaders/variants" % shaders.size())
	var rd := load(LuminaContourCompositor.SHADER_PATH) as RDShaderFile
	var err := rd.get_spirv().compile_error_compute if rd != null else "not imported"
	_check("contour_compute_spirv", err == "", err)
	_check("contour_compositor_attached", stage.camera.compositor != null and not stage.camera.compositor.compositor_effects.is_empty(),
		"enabled=%s (RenderingDevice %s)" % [stage.contour.enabled, "present" if LuminaContourCompositor.is_supported() else "absent: no-op"])


func _mesh_checks(stage: LuminaStage) -> void:
	var a: LuminaActor = stage.actors.values()[0]
	var checked := 0
	var bad := 0
	var color_ok := true
	for mi in a.meshes:
		var mesh: ArrayMesh = mi.mesh
		for s in mesh.get_surface_count():
			var arr := mesh.surface_get_arrays(s)
			var uv2: PackedVector2Array = arr[Mesh.ARRAY_TEX_UV2]
			var nrm: PackedVector3Array = arr[Mesh.ARRAY_NORMAL]
			var tan: PackedFloat32Array = arr[Mesh.ARRAY_TANGENT]
			var col: PackedColorArray = arr[Mesh.ARRAY_COLOR]
			if uv2.is_empty() or tan.is_empty() or col.is_empty():
				bad += 1
				continue
			for i in range(0, uv2.size(), 37):
				var e := uv2[i] * 2.0 - Vector2.ONE
				var n := Vector3(e.x, e.y, 1.0 - absf(e.x) - absf(e.y))
				var t := maxf(-n.z, 0.0)
				n.x += -t if n.x >= 0.0 else t
				n.y += -t if n.y >= 0.0 else t
				n = n.normalized()
				var T := Vector3(tan[i * 4], tan[i * 4 + 1], tan[i * 4 + 2])
				var N := nrm[i]
				var B := N.cross(T) * tan[i * 4 + 3]
				var outline_n := (T * n.x + B * n.y + N * n.z)
				if absf(outline_n.length() - 1.0) > 0.02 or outline_n.dot(N) < -0.5:
					bad += 1
				var c := col[i]
				if c.r < 0.0 or c.r > 1.0 or c.a < 0.0 or c.a > 1.0:
					color_ok = false
				checked += 1
	_check("uv2_outline_normals_decode", bad == 0 and checked > 100, "%d sampled vertices, %d bad" % [checked, bad])
	_check("color0_control_weights_in_range", color_ok)


func _finish(out_dir: String, report: Dictionary, _rendering: bool) -> void:
	report["checks"] = _checks
	report["ok"] = _errors.is_empty()
	report["failed"] = _errors
	var f := FileAccess.open(out_dir.path_join("events.json"), FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify(report, "  ", true))
		f.close()
	LuminaBundleLoader.clear_cache()
	LuminaMaterialFactory.clear_cache()
	print("lumina capture: %d checks, %d failed -> %s" % [_checks.size(), _errors.size(), out_dir.path_join("events.json")])
	var strict := not _args.has("no-strict")
	quit(0 if _errors.is_empty() or not strict else 1)
