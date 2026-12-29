# SPDX-License-Identifier: MPL-2.0
class_name LuminaStage
extends Node3D
## The single entry point for host games: a battle stage that loads compiled characters and
## weapons, plays choreographies at a deterministic 60 Hz tick, and reports what happened through
## signals. It contains no game rules — no HP, damage, stats or turn order. A host decides what a
## hit *means* when `hit_frame` arrives; Lumina only shows it.
##
## Commands: spawn_actor, remove_actor, swap_skin, equip_weapon, equip_attachment, remove_attachment, play_choreography, step_tick, seek_tick,
## get_tick, get_duration_ticks, set_paused / auto_step, set_free_camera, set_character_camera,
## clear_character_camera, set_style_preset, set_debug_view, trigger_hitstop, get_actor,
## set_actor_state, trigger_target_reaction, set_formation_preset (data-driven formations
## — see LuminaFormationPreset).
##
## Per tick, in order: actor FSMs -> hitstops -> FK pose (stepped sampling) -> weapon state, grip and
## off-hand IK -> face -> spring bones -> head basis -> camera -> hero light -> backdrop -> VFX
## spawn/advance -> events (signals) -> action_completed -> tick_advanced.

signal hit_frame(action_id: StringName, caster_slot: StringName, target_slot: StringName, hit_index: int, world_pos: Vector3)
signal projectile_spawned(action_id: StringName, caster_slot: StringName, projectile_id: StringName)
signal sfx_cue(cue_id: StringName, world_pos: Vector3)
signal vfx_event(event_id: StringName, payload: Dictionary)
signal action_completed(action_id: StringName, caster_slot: StringName)
signal tick_advanced(tick: int)

## Advance one tick per physics frame (60 Hz) while not paused.
@export var auto_step := true
@export_range(0.05, 4.0) var playback_speed := 1.0
## Maximum ticks past the choreography end that seek_tick() will replay. The character focus camera
## can orbit past the clip end; this cap keeps a huge host tick from replaying forever.
@export var max_seek_ticks := 3600
@export_enum("clean_cel", "bold_ink") var style_preset := "clean_cel"
## Build a WorldEnvironment, floor and backdrop. Turn off when the host provides its own set.
@export var use_builtin_environment := true
@export var use_contour_compositor := true
@export var slot_spacing := 1.1
## The active formation preset (a built-in name, a Dictionary or a YAML path — see
## set_formation_preset / LuminaFormationPreset). "duel_1v1" is the same as
## no preset.
@export var formation_preset := "duel_1v1"
## Camera-open stance: fighters turn this many degrees from the battle axis
## toward the camera (left slots show their front-right, right slots their front-left), so both eyes
## and the front of the silhouette read. Choreography pose keys scale it with `open` (0..1).
@export_range(0.0, 60.0) var stance_open_deg := 46.0
## Fraction of the remaining yaw toward the opponent the neck + head add on top of the pose.
@export_range(0.0, 1.0) var head_turn_toward_opponent := 0.15

var camera_rig: LuminaCameraRig
var _audio_loops: Array[Dictionary] = []
var _status_library := {}
var _status_nodes := {}
var _statuses := {}
var _initial_ko := {}
var camera: Camera3D
var hero_light: LuminaHeroLight
var screen_fx: LuminaScreenFx
var contour: LuminaContourCompositor
var spec: LuminaChoreographySpec
var player := LuminaTimelinePlayer.new()
var actors := {}                 # slot (String) -> LuminaActor
## One per-actor combat state machine (pure animation / visual states — no game rules).
## slot (String) -> LuminaActorFSM.
var fsms := {}                   # slot (String) -> LuminaActorFSM
var paused := false
var free_camera := false
## Character focus camera mode: when true, the camera slowly orbits `character_camera_slot` (one
## of the spawned formation slots) instead of following the choreography camera. Mutually
## exclusive with the free orbit camera.
var character_camera := false
var character_camera_slot := ""
var _character_camera_opts := {}
## Character focus camera: slot -> eased opacity for actors that occlude the focused fighter.
var _occluder_opacity := {}
var _placed := {}                  # slot -> how far from its own place a fighter is put, on the floor
var _struck := {}                  # slot -> where a blow left somebody, and their way home (see _walk_back)
var _stepped_aside := {}           # who has been in the way in this skill
var debug_view := 0
## Every signal emitted since the last play_choreography: [{tick, signal, args}].
var trace: Array = []
## Last play_choreography opts (auto_approach / auto_return live here or in the spec itself).
var _play_opts := {}
## Active-turn focus configuration, re-armed by seek_tick() so replays match the play.
var _glide_from := {}                                         # the shot the camera goes home from, after stop_choreography(glide)
var _glide_ticks := 0
var _focus_slots: Array = []
var _focus_zoom := 0.14
var _focus_hold := 0
## slot (String) -> raw actor id ("caster" / "target" / a formation slot) of the running spec.
var _slot_roles := {}
var _return_started := false
var _approached := []            # slots an approach dash was started for
var _pursuits: Array[Dictionary] = []
var _interrupt_windows: Array[Dictionary] = []
var _cancelled_at := {}
var _original_tracks := {}
var _air_lift := {}
var _move_reach := {}            # slot -> metres its first generated move reaches at contact

var ambient: LuminaAmbientDirector
var _warm := {}
var _presentation := ""
var _tick := 0
## The resolved active formation (normalised preset Dictionary) and its name.
var _preset_name := ""
var _preset: Dictionary = {}
var _roles := {}                 # "caster" / "target" -> slot
var _actor_root: Node3D
var _fell_at := {}  # slot -> the root somebody knocked out for good was last pushed to
var _vfx_root: Node3D
var _vfx: Array = []
var _cutins: Array = []
var _trails := {}
var _play_weapons := {}          # slot -> weapon bundle dir held when the current play began ("" = none)
var _weapons_root := ""
var _hitstop := {}
var _silent := false
var _completed := false
var _acc := 0.0
var _env: WorldEnvironment
var _floor_mat: ShaderMaterial
var _sky_mat: ShaderMaterial
var _contact := {}             # slot -> contact shadow MeshInstance3D
var _theme_root: Node3D
var _theme_layer_mats: Array = []
## Painted theme layers (node + original horizon data) so a preset's backdrop can re-place them.
var _theme_layers: Array = []
## Another tick follows within the same picture (a host playing at double speed). Nobody sees this one, so fighters who
## only stand there keep the pose they have; the ones in the skill, its blows and its effects go through every tick.
var _unseen := false
## Character focus camera surround: a full 360 deg sky cylinder plus saved theme-layer transforms
## so clear_character_camera() restores the battle backdrop exactly.
var _surround_sky: MeshInstance3D
var _surround_sky_mat: ShaderMaterial
var _character_backdrop_saved: Array = []
var _character_floor_saved := {}
var _character_backdrop_active := false
## Active preset backdrop horizon frame fraction (-1 when the preset has no backdrop).
var _backdrop_frac := -1.0
var _floor_far_z_set := false
var _fg_layer: CanvasLayer
var _contact_color := Color(0.10, 0.06, 0.20, 0.62)
var _dust_palette: Array = []   # theme override for dust puffs: [ink, body, light] Colors
var _cutin_lit := false
var _last_pose_root := {}
var _home_steps := {}              # where the caster's feet go while the waiting pose takes over
var _impact := 0
var _free_orbit := Vector3(0.0, 8.0, 7.5)   # yaw deg, pitch deg, distance
var _wind := Vector3.ZERO
var _built := false


func _ready() -> void:
	_build()


## Parse every VFX shader once, when the stage is built, and keep it: otherwise the first slash,
## sigil or dust puff of a fight compiles its shader on the tick it appears.
func _prewarm_vfx_shaders() -> void:
	for path in [LuminaHitSpark.SHADER, LuminaHitImpact.SHADER, LuminaAoeSigil.SHADER, LuminaSlashArc.SHADER,
			LuminaSlashRibbon.SHADER, LuminaGroundDecal.SHADER, LuminaFlipbook.SHADER, LuminaScreenFx.SHADER]:
		LuminaTypes.shader(path)
	for code in [LuminaAfterimage.GHOST_SHADER, LuminaProjectile.BODY_SHADER, LuminaProjectile.TRAIL_SHADER,
			LuminaCutinOverlay.BACKDROP_SHADER]:
		LuminaTypes.shader_from_code(code)


## Opt-in. 3D resolution and MSAA affect every 3D camera sharing this viewport.
## The host retains its 2D canvas resolution, renderer, simulation clock and frame cap.
const QUALITY_PROFILES := {
	"performance": [0.70, Viewport.MSAA_DISABLED, 0.50, "high", "high"],
	"balanced": [0.85, Viewport.MSAA_2X, 0.75, "high", "high"],
	"quality": [1.0, Viewport.MSAA_4X, 1.0, "high", "high"],
	"phone_medium": [0.85, Viewport.MSAA_2X, 0.75, "medium", "medium"],
	"phone_low": [0.70, Viewport.MSAA_DISABLED, 0.50, "low", "low"],
}
var _effect_density := 1.0
var _outline_detail := "high"
var _spring_detail := "high"


func set_quality_profile(profile: String) -> bool:
	if not QUALITY_PROFILES.has(profile) or not is_inside_tree():
		return false
	var values: Array = QUALITY_PROFILES[profile]
	var viewport := get_viewport()
	var smooth: bool = values[1] == Viewport.MSAA_DISABLED or not _smoothing_leaks()
	viewport.scaling_3d_scale = values[0] if smooth else 1.0      # without smoothed edges, at least every point of the screen
	viewport.msaa_3d = values[1] if smooth else Viewport.MSAA_DISABLED
	_effect_density = values[2]
	set_outline_detail(values[3])
	set_spring_detail(values[4])
	return true


## The ink line of every fighter, now and later: "high" as made, "medium" the same line drawn cheaper and none on trinkets, "low" one
## plain colour and only on pieces that make the silhouette (LuminaMaterialFactory.OUTLINE_DETAILS).
func set_outline_detail(detail: String) -> bool:
	if not LuminaMaterialFactory.OUTLINE_DETAILS.has(detail):
		return false
	_outline_detail = detail
	for a: LuminaActor in actors.values() + _warm.values():
		a.set_outline_detail(detail)
	return true


## Hair, coats and capes of every fighter, now and later: "high" every tick, "medium" every second tick, "low" only large pieces
## (LuminaSpringBones.DETAILS).
func set_spring_detail(detail: String) -> bool:
	if not LuminaSpringBones.DETAILS.has(detail):
		return false
	_spring_detail = detail
	for a: LuminaActor in actors.values() + _warm.values():
		a.set_spring_detail(detail)
	return true


func set_render_scale(scale_3d: float) -> bool:
	if not is_inside_tree() or not is_finite(scale_3d) or scale_3d < 0.5 or scale_3d > 1.0:
		return false
	get_viewport().scaling_3d_scale = scale_3d
	return true


## On a phone's OpenGL, smoothed edges (MSAA) together with glow or a smaller picture lose a quarter of a megabyte of memory with every
## frame (measured on a Galaxy S20, Adreno 650), until Android ends the game after a few minutes. The glow stays, the smoothing goes.
func _smoothing_leaks() -> bool:
	return OS.has_feature("mobile") and RenderingServer.get_current_rendering_method() == "gl_compatibility"


## Affects decorative streak counts for subsequent impacts only.
func set_effect_density(density: float) -> bool:
	if not is_finite(density) or density < 0.0 or density > 1.0:
		return false
	_effect_density = density
	return true


func _build() -> void:
	if _built:
		return
	_built = true
	_prewarm_vfx_shaders()
	set_formation_preset(formation_preset)
	_actor_root = Node3D.new()
	_actor_root.name = "Actors"
	add_child(_actor_root)
	_vfx_root = Node3D.new()
	_vfx_root.name = "Vfx"
	add_child(_vfx_root)
	camera_rig = LuminaCameraRig.new()
	camera_rig.name = "CameraRig"
	add_child(camera_rig)
	camera = camera_rig.camera
	camera.current = true
	hero_light = LuminaHeroLight.new()
	hero_light.name = "HeroLight"
	hero_light.camera = camera
	hero_light.light_energy = 1.1
	hero_light.shadow_enabled = false
	add_child(hero_light)
	screen_fx = LuminaScreenFx.new()
	screen_fx.name = "ScreenFxLayer"
	add_child(screen_fx)
	if use_builtin_environment:
		_build_set()
	if use_contour_compositor:
		contour = LuminaContourCompositor.attach_to_camera(camera, style_preset)
	if use_builtin_environment and stage_theme_path != "":
		set_stage_theme(stage_theme_path)
	camera_rig.set_entries([])
	_apply_camera(camera_rig.evaluate(0, _camera_ctx()))


const SKY_SHADER := "res://addons/lumina/rendering/shaders/lumina_stage_sky.gdshader"
const FLOOR_SHADER := "res://addons/lumina/rendering/shaders/lumina_stage_floor.gdshader"
## Edge-fading floor, swapped in only while the character focus camera orbits (writing ALPHA puts a
## shader in the transparent pass, which would draw the battle floor over the backdrop cards).
const FLOOR_FADE_SHADER := "res://addons/lumina/rendering/shaders/lumina_stage_floor_fade.gdshader"
const CONTACT_SHADER := "res://addons/lumina/rendering/shaders/lumina_contact_shadow.gdshader"
const SURROUND_SHADER := "res://addons/lumina/rendering/shaders/lumina_stage_surround.gdshader"
## Render layer (bit 2) of the built-in set (floor, contact shadows); cut-in portraits exclude it.
const SET_LAYER := 2
const LAYER_SHADER := "res://addons/lumina/rendering/shaders/lumina_stage_layer.gdshader"
## Optional stage theme (stage_theme.yaml) loaded when the stage is built; see set_stage_theme().
@export_file("*.yaml") var stage_theme_path := ""


## The built-in illustrated set: twilight sky, arena floor, and the environment's selective glow.
##
## Tonemapping stays Linear on purpose: ACES / Filmic would re-grade every authored cel colour
## (white cloth to grey, saturated shadows muddied). Bloom only needs HDR values: character shading
## is clamped to <= 1.0 in the cel shader, so with glow_hdr_threshold > 1 only VFX that are pushed
## above 1 (slash ribbon cores, spark cores) glow, and bodies stay razor sharp.
func _build_set() -> void:
	_env = WorldEnvironment.new()
	_env.name = "Environment"
	var env := Environment.new()
	_sky_mat = ShaderMaterial.new()
	_sky_mat.shader = load(SKY_SHADER)
	var sky := Sky.new()
	sky.sky_material = _sky_mat
	sky.radiance_size = Sky.RADIANCE_SIZE_256   # realtime skies only support 256
	sky.process_mode = Sky.PROCESS_MODE_REALTIME
	env.background_mode = Environment.BG_SKY
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.5, 0.5, 0.6)
	env.reflected_light_source = Environment.REFLECTION_SOURCE_DISABLED
	env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	env.glow_enabled = true
	env.glow_hdr_threshold = 1.05
	env.glow_hdr_scale = 2.0
	env.glow_intensity = 0.6
	env.glow_strength = 0.9
	env.glow_bloom = 0.0
	env.glow_blend_mode = Environment.GLOW_BLEND_MODE_SCREEN
	for i in 7:
		env.set_glow_level(i, 1.0 if i in [1, 2, 3, 4] else 0.0)
	_env.environment = env
	add_child(_env)
	var floor_mi := MeshInstance3D.new()
	floor_mi.name = "Floor"
	var plane := PlaneMesh.new()
	plane.size = Vector2(320, 320)
	floor_mi.mesh = plane
	_floor_mat = ShaderMaterial.new()
	_floor_mat.shader = load(FLOOR_SHADER)
	floor_mi.material_override = _floor_mat
	floor_mi.layers = SET_LAYER   # the cut-in portrait camera leaves the set out of its frame
	add_child(floor_mi)


## Load a painted stage theme (generic data, see samples/stages/*/stage_theme.yaml): parallax
## cards standing behind the battle lane at their own distances (each places its painted horizon
## line at `horizon_y`), a tiled painted floor with horizon fog, a screen-space foreground vignette
## and the contact-shadow colour. Returns false (keeping the procedural set) if it cannot load.
func set_stage_theme(path: String) -> bool:
	_build()
	var th: Variant = LuminaYamlParser.parse_file(path)
	if not th is Dictionary or int((th as Dictionary).get("version", 0)) != 1:
		push_error("LuminaStage: %s is not a version 1 stage theme" % path)
		return false
	if _env == null:
		push_error("LuminaStage: a stage theme needs the built-in environment (use_builtin_environment)")
		return false
	if _theme_root != null:
		_theme_root.queue_free()
	_theme_layer_mats.clear()
	_theme_layers.clear()
	_surround_sky = null
	_surround_sky_mat = null
	_character_backdrop_saved.clear()
	_character_backdrop_active = false
	_theme_root = Node3D.new()
	_theme_root.name = "Theme"
	add_child(_theme_root)
	var dir := path.get_base_dir()
	var env := _env.environment
	env.background_mode = Environment.BG_COLOR
	env.background_color = LuminaTypes.srgb_color((th as Dictionary).get("background_color", [0.05, 0.05, 0.15]))
	# With glow on, OpenGL keeps the picture at a quarter of its brightness and gives it back at the end, but
	# fills in the background colour whole: left alone it shows four times too bright, white over a dusk sky.
	if RenderingServer.get_current_rendering_method() == "gl_compatibility" and env.glow_enabled:
		env.background_energy_multiplier = 0.25
	for l in (th as Dictionary).get("layers", []):
		var tex := LuminaBundleLoader.load_texture(dir, l.get("texture"))
		if tex == null:
			continue
		var width := float(l.get("width", 100.0))
		var height := width * float(tex.get_height()) / float(tex.get_width())
		var horizon := float(l.get("horizon", 0.9))       # fraction of the image height, from the top
		var distance := float(l.get("distance", 50.0))
		var room := bool(l.get("room", false))            # four walls that stand on the floor, see _layer_room
		var wrap := bool(l.get("wrap", false)) and not room
		var mi := MeshInstance3D.new()
		mi.name = "Layer_" + str(l.get("name", "layer"))
		if room:
			mi.mesh = _layer_room(width, float(l.get("depth", width)), distance, height)
		elif wrap:
			mi.mesh = _layer_band(distance, width, height)
		else:
			var q := QuadMesh.new()
			q.size = Vector2(width, height)
			mi.mesh = q
		var m := ShaderMaterial.new()
		m.set_shader_parameter("mirror_repeat", wrap or room)
		m.set_shader_parameter("inside_only", room)
		m.set_shader_parameter("travel", 0.0)
		m.shader = load(LAYER_SHADER)
		m.set_shader_parameter("layer_texture", tex)
		m.set_shader_parameter("tint", LuminaTypes.srgb_color(l.get("tint", [1, 1, 1, 1])))
		# painted cards are transparent with no depth writes, so draw order decides overlap:
		# farther cards first (lower priority), always behind VFX (priority 0)
		m.render_priority = -1 - clampi(int(distance / 10.0), 0, 60)
		mi.material_override = m
		mi.layers = SET_LAYER
		mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		# the image's horizon row sits at horizon_y; the card's centre is (0.5 - horizon) * height above it
		var horizon_y := float(l.get("horizon_y", 0.0))
		var cy := horizon_y + (horizon - 0.5) * height
		mi.position = Vector3(0.0, cy, 0.0) if wrap or room else Vector3(float(l.get("x", 0.0)), cy, -distance)
		_theme_root.add_child(mi)
		_theme_layer_mats.append(m)
		_theme_layers.append({"node": mi, "horizon": horizon, "horizon_y": horizon_y,
			"height": height, "distance": distance, "wrap": wrap, "room": room, "x": float(l.get("x", 0.0)),
			"texture": tex, "width": width})
	_build_surround_sky(th as Dictionary)
	var fl: Dictionary = (th as Dictionary).get("floor", {})
	var ftex := LuminaBundleLoader.load_texture(dir, fl.get("texture"))
	_floor_mat.set_shader_parameter("use_texture", ftex != null)
	if ftex != null:
		_floor_mat.set_shader_parameter("floor_texture", ftex)
		_floor_mat.set_shader_parameter("texture_tile", float(fl.get("tile_size", 3.2)))
		_floor_mat.set_shader_parameter("texture_tint", LuminaTypes.srgb_color(fl.get("tint", [1, 1, 1, 1])))
	var places := PackedVector4Array()
	var colors := PackedColorArray()
	for l in (fl.get("lights", []) as Array).slice(0, 4):  # {at: [x, z], radius, color, strength}
		places.append(Vector4(float(l["at"][0]), float(l["at"][1]), float(l.get("radius", 5.0)), float(l.get("strength", 1.0))))
		colors.append(LuminaTypes.srgb_color(l.get("color", [1, 1, 1])))
	while places.size() < 4:
		places.append(Vector4.ZERO)
		colors.append(Color.BLACK)
	_floor_mat.set_shader_parameter("light_place", places)
	_floor_mat.set_shader_parameter("light_color", colors)
	var walls := _theme_layers.filter(func(l): return l.room)
	var mirror := float(fl.get("mirror", 0.0)) if not walls.is_empty() else 0.0      # a polished floor: the back wall shows in it
	_floor_mat.set_shader_parameter("mirror", mirror)
	_floor_mat.set_shader_parameter("room_width", float(walls[0].width) if not walls.is_empty() else 0.0)
	_travelled = 0.0
	_floor_mat.set_shader_parameter("travel", 0.0)
	if mirror > 0.0:
		_floor_mat.set_shader_parameter("mirror_texture", walls[0].texture)
		_floor_mat.set_shader_parameter("mirror_wall", Vector4(walls[0].width, walls[0].height, walls[0].distance, walls[0].horizon))
	if fl.has("fog_color"):
		_floor_mat.set_shader_parameter("fog_color", LuminaTypes.srgb_color(fl["fog_color"]))
	_floor_mat.set_shader_parameter("fog_start", float(fl.get("fog_start", 9.0)))
	_floor_mat.set_shader_parameter("fog_end", float(fl.get("fog_end", 32.0)))
	var fg: Dictionary = (th as Dictionary).get("foreground", {})
	var fgtex := LuminaBundleLoader.load_texture(dir, fg.get("texture"))
	if _fg_layer != null:
		_fg_layer.queue_free()
		_fg_layer = null
	if fgtex != null:
		_fg_layer = CanvasLayer.new()
		_fg_layer.layer = 40
		var tr := TextureRect.new()
		tr.texture = fgtex
		tr.stretch_mode = TextureRect.STRETCH_SCALE
		tr.anchor_left = 0.0
		tr.anchor_right = 1.0
		tr.anchor_top = 1.0 - float(fg.get("height", 0.12))
		tr.anchor_bottom = 1.0
		tr.modulate = Color(1, 1, 1, float(fg.get("alpha", 0.9)))
		tr.mouse_filter = Control.MOUSE_FILTER_IGNORE
		_fg_layer.add_child(tr)
		add_child(_fg_layer)
	var dust: Dictionary = (th as Dictionary).get("dust", {})
	_dust_palette = []
	if dust.has("ink") and dust.has("body") and dust.has("light"):
		for k in ["ink", "body", "light"]:
			_dust_palette.append(LuminaTypes.srgb_color(dust[k]))
	var cs: Dictionary = (th as Dictionary).get("contact_shadow", {})
	if cs.has("color"):
		var col: Array = cs["color"]
		_contact_color = LuminaTypes.srgb_color([col[0], col[1], col[2], float(cs.get("alpha", 0.6))])
		_contact_color.a = float(cs.get("alpha", 0.6))
	stage_theme_path = path
	_apply_backdrop()
	if character_camera:
		_apply_character_backdrop()
	return true


## A full cylinder band of `radius` around the stage for a `wrap: true` layer, so orbiting and
## close-up cameras never see past the painting's edge. UV.x counts painting widths along the arc
## (0.5 straight behind the lane, -Z); the layer shader mirrors each repeat.
func _layer_band(radius: float, width: float, height: float) -> ArrayMesh:
	var seg := 128
	var verts := PackedVector3Array()
	var uvs := PackedVector2Array()
	var idx := PackedInt32Array()
	for i in seg + 1:
		var th := TAU * float(i) / float(seg) - PI   # -PI..PI around, 0 = -Z
		var p := Vector3(sin(th) * radius, 0.0, -cos(th) * radius)
		var u := 0.5 + th * radius / width
		verts.append(p + Vector3(0, height * 0.5, 0))
		uvs.append(Vector2(u, 0.0))
		verts.append(p - Vector3(0, height * 0.5, 0))
		uvs.append(Vector2(u, 1.0))
	for i in seg:
		var a := i * 2
		idx.append_array([a, a + 1, a + 2, a + 2, a + 1, a + 3])
	var arr := []
	arr.resize(Mesh.ARRAY_MAX)
	arr[Mesh.ARRAY_VERTEX] = verts
	arr[Mesh.ARRAY_TEX_UV] = uvs
	arr[Mesh.ARRAY_INDEX] = idx
	var m := ArrayMesh.new()
	m.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arr)
	return m


## Four walls around the stage for a `room: true` layer: the back wall is one whole painting `width` metres wide,
## `distance` behind the lane, and the painting goes on mirrored over the sides and the front, `depth` metres long. The
## row `horizon` stands on the floor. Only the inside is drawn, so a camera outside a wall looks through it.
func _layer_room(width: float, depth: float, distance: float, height: float) -> ArrayMesh:
	var x := width * 0.5
	var corners := [Vector3(-x, 0, depth - distance), Vector3(-x, 0, -distance), Vector3(x, 0, -distance),
		Vector3(x, 0, depth - distance), Vector3(-x, 0, depth - distance)]
	var side := depth / width
	var us := [-side, 0.0, 1.0, 1.0 + side, 2.0 + side]
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var up := Vector3(0, height * 0.5, 0)
	for i in 4:
		for v in [[i, 0.0], [i + 1, 0.0], [i + 1, 1.0], [i, 0.0], [i + 1, 1.0], [i, 1.0]]:  # clockwise from inside
			st.set_uv(Vector2(us[v[0]], v[1]))
			st.add_vertex(corners[v[0]] + (up if v[1] == 0.0 else -up))
	# the ceiling carries on the painting's top row: a low camera would otherwise see out over the walls
	for i in [1, 0, 3, 1, 3, 2]:
		st.set_uv(Vector2(0.0 if i < 2 else 1.0, 0.0))
		st.add_vertex(corners[i] + up)
	return st.commit()


func _has_room() -> bool:
	return _theme_layers.any(func(l): return bool(l["room"]))


## Build the full-surround sky cylinder used while the character focus camera is active. It uses
## the theme's sky painting colours as a vertical gradient and wraps 360 deg around the stage, so
## an orbit never sees the painted sky band's bottom edge or a gap. Hidden until the mode starts.
func _build_surround_sky(th: Dictionary) -> void:
	var sky_layer := {}
	for layer in _theme_layers:
		if bool(layer["wrap"]):
			sky_layer = layer
			break
	if sky_layer.is_empty():  # a room, or cards alone: there is no painted sky to carry on around the stage
		return
	var horizon := float(sky_layer.get("horizon", 0.8))
	var horizon_y := float(sky_layer.get("horizon_y", 0.0))
	var radius := float(sky_layer.get("distance", 95.0))
	var width := float(sky_layer.get("width", 175.0))
	var height := 300.0
	var mi := MeshInstance3D.new()
	mi.name = "SurroundSky"
	mi.mesh = _layer_band(radius, width, height)
	var m := ShaderMaterial.new()
	m.shader = load(SURROUND_SHADER)
	var colors := _sky_gradient_colors(sky_layer.get("texture"), horizon, th)
	m.set_shader_parameter("zenith_color", colors["zenith"])
	m.set_shader_parameter("upper_color", colors["upper"])
	m.set_shader_parameter("horizon_color", colors["horizon"])
	m.set_shader_parameter("ground_color", colors["ground"])
	m.set_shader_parameter("bottom_color", colors["bottom"])
	# Map the painted sky's actual gradient stops onto the surround cylinder, keeping the warm
	# horizon band on the horizon line (UV.y = horizon) and spreading the sky above/below it, so
	# switching modes keeps the stage's sunset palette instead of averaging it to navy.
	var warm_frac := horizon - 0.2
	var tex: Variant = sky_layer.get("texture")
	if tex is Texture2D:
		var img := (tex as Texture2D).get_image()
		if img != null and not img.is_empty():
			warm_frac = float(_sky_warm_row(img, horizon)) / float(img.get_height())
	var upper_y := minf(horizon * (0.3 / maxf(warm_frac, 0.001)), horizon)
	m.set_shader_parameter("zenith_y", 0.0)
	m.set_shader_parameter("upper_y", upper_y)
	m.set_shader_parameter("warm_y", horizon)
	m.set_shader_parameter("ground_y", minf(horizon + 0.1, 0.95))
	m.set_shader_parameter("bottom_y", 1.0)
	# Sample the theme's sky painting with the same world-to-texture mapping as the battle sky
	# layer, so the battle view and the character camera show the same sky at the same world
	# heights (including the painting's clouds). The gradient uniforms above are the fallback for
	# themes without a sky texture.
	var sky_tex: Variant = sky_layer.get("texture")
	var sky_mat: ShaderMaterial = sky_layer["node"].material_override
	m.set_shader_parameter("use_texture", sky_tex is Texture2D)
	if sky_tex is Texture2D:
		m.set_shader_parameter("sky_texture", sky_tex)
	m.set_shader_parameter("sky_tint", sky_mat.get_shader_parameter("tint"))
	m.set_shader_parameter("sky_center_y", (sky_layer["node"] as MeshInstance3D).position.y)
	m.set_shader_parameter("sky_height", float(sky_layer["height"]))
	m.set_shader_parameter("surround_center_y", horizon_y + (horizon - 0.5) * height)
	m.set_shader_parameter("surround_height", height)
	m.render_priority = -100
	mi.material_override = m
	mi.layers = SET_LAYER
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	mi.position = Vector3(0.0, horizon_y + (horizon - 0.5) * height, 0.0)
	mi.visible = false
	_theme_root.add_child(mi)
	_surround_sky = mi
	_surround_sky_mat = m


## Sample the theme's sky painting at the gradient stops (zenith, upper sky, warm horizon, ground,
## bottom) so the surround cylinder matches the painted sky's colours.
func _sky_gradient_colors(tex: Variant, horizon: float, th: Dictionary) -> Dictionary:
	var bg := LuminaTypes.srgb_color(th.get("background_color", [0.05, 0.05, 0.16]))
	var out := {"zenith": bg, "upper": bg, "horizon": bg, "ground": bg, "bottom": bg}
	if tex is Texture2D:
		var img := (tex as Texture2D).get_image()
		if img != null and not img.is_empty():
			var h := img.get_height()
			out["zenith"] = _sample_image_row(img, 0)
			out["upper"] = _sample_image_row(img, int(h * 0.3))
			out["horizon"] = _sample_image_row(img, _sky_warm_row(img, horizon))
			out["ground"] = _sample_image_row(img, int(h * horizon))
			out["bottom"] = _sample_image_row(img, h - 1)
	return out


## Row of the sky painting's warm horizon band: the warmest row above the authored horizon line.
## The surround uses this row as its horizon stop so the sunset band stays at the horizon line.
func _sky_warm_row(img: Image, horizon: float) -> int:
	var h := img.get_height()
	var limit := clampi(int(h * horizon), 1, h - 1)
	var best_y := clampi(int(h * maxf(horizon - 0.2, 0.0)), 0, h - 1)
	var best := -INF
	for y in limit:
		var c := _sample_image_row(img, y)
		var warmth := c.r + c.g - c.b
		if warmth > best:
			best = warmth
			best_y = y
	return best_y


func _sample_image_row(img: Image, y: int) -> Color:
	var w := img.get_width()
	var h := img.get_height()
	y = clampi(y, 0, h - 1)
	var r := 0.0
	var g := 0.0
	var b := 0.0
	for i in 5:
		var x := clampi(int(float(w - 1) * float(i) / 4.0), 0, w - 1)
		var c := img.get_pixel(x, y)
		r += c.r
		g += c.g
		b += c.b
	return Color(r / 5.0, g / 5.0, b / 5.0)


## Recompute the painted backdrop for the active preset: place every theme layer's horizon row at
## the preset's `horizon_frame_frac` and cut the floor just before the nearest card. Called from
## both set_stage_theme() and set_formation_preset() so either order works.
func _apply_backdrop() -> void:
	var cam: Dictionary = _preset.get("camera", LuminaFormationPreset.LEGACY_CAMERA)
	var frac := _backdrop_frac
	for layer in _theme_layers:
		var node: MeshInstance3D = layer["node"]
		var cy := _layer_center_y(layer, cam, frac)
		node.position = Vector3(0.0, cy, 0.0) if bool(layer["wrap"]) or bool(layer["room"]) else Vector3(float(layer["x"]), cy, -float(layer["distance"]))
	if frac > 0.0 and not _theme_layers.is_empty() and not _has_room():  # a room's floor runs up to its walls
		_apply_floor_far_z(cam, frac)
	else:
		_reset_floor_far_z()
	_update_surround_sky_mapping()


## Keep the surround sky's world-to-texture mapping in step with the battle sky layer's position
## (the preset's backdrop horizon moves the sky layer, so the surround must follow it).
func _update_surround_sky_mapping() -> void:
	if _surround_sky_mat == null:
		return
	for layer in _theme_layers:
		if bool(layer["wrap"]):
			_surround_sky_mat.set_shader_parameter("sky_center_y", (layer["node"] as MeshInstance3D).position.y)
			_surround_sky_mat.set_shader_parameter("sky_height", float(layer["height"]))
			return


## Switch the painted theme to the character-camera surround: hide the fixed-camera sky band, show
## the 360 deg surround sky cylinder, and save the theme-layer transforms so clear restores them.
func _apply_character_backdrop() -> void:
	if _theme_root == null or _theme_layers.is_empty() or _has_room():  # a room is whole from every side already
		return
	if _character_backdrop_active:
		_update_character_backdrop()
		return
	_character_backdrop_saved.clear()
	for layer in _theme_layers:
		var node: MeshInstance3D = layer["node"]
		_character_backdrop_saved.append({"node": node, "transform": node.transform, "visible": node.visible})
		if bool(layer["wrap"]):
			node.visible = false
	_character_floor_saved = {
		"far_z": _floor_mat.get_shader_parameter("far_z"),
		"far_fade": _floor_mat.get_shader_parameter("far_fade"),
		"surround_fade": _floor_mat.get_shader_parameter("surround_fade"),
		"surround_center": _floor_mat.get_shader_parameter("surround_center"),
		"surround_start": _floor_mat.get_shader_parameter("surround_start"),
		"surround_end": _floor_mat.get_shader_parameter("surround_end"),
	}
	# Fade the floor's outer edge to transparent with a radial alpha so the floor cut blends into
	# the surround sky behind it while orbiting. The cut stays at the preset's far_z; the fade
	# completes at that distance.
	_floor_mat.shader = load(FLOOR_FADE_SHADER)
	for key in _character_floor_saved:
		_floor_mat.set_shader_parameter(key, _character_floor_saved[key])
	_floor_mat.set_shader_parameter("surround_fade", 1.0)
	_floor_mat.set_shader_parameter("surround_center", Vector2(0.0, 0.0))
	_floor_mat.set_shader_parameter("surround_start", 5.0)
	_floor_mat.set_shader_parameter("surround_end", 9.365)
	_character_backdrop_active = true
	if _surround_sky != null:
		_surround_sky.visible = true
	_update_character_backdrop()


## Turn every non-wrap theme card into a cylindrical billboard behind the focused actor, facing
## the live camera, so an orbit never sees a tilted card edge. Pure function of the camera and
## focused actor positions.
func _update_character_backdrop() -> void:
	if not _character_backdrop_active:
		return
	var actor: LuminaActor = actors.get(character_camera_slot)
	var focus_pos := actor.global_position if actor != null else Vector3.ZERO
	var cam_forward := -camera.global_transform.basis.z
	cam_forward.y = 0.0
	if cam_forward.length_squared() < 1e-6:
		cam_forward = Vector3(0.0, 0.0, -1.0)
	cam_forward = cam_forward.normalized()
	var cam_preset: Dictionary = _preset.get("camera", LuminaFormationPreset.LEGACY_CAMERA)
	for layer in _theme_layers:
		if bool(layer["wrap"]):
			continue
		var node: MeshInstance3D = layer["node"]
		var distance := float(layer["distance"])
		var cy := _layer_center_y(layer, cam_preset, _backdrop_frac)
		node.transform = Transform3D(Basis.looking_at(cam_forward, Vector3.UP),
			Vector3(focus_pos.x + cam_forward.x * distance, cy, focus_pos.z + cam_forward.z * distance))


## Restore the battle backdrop exactly: original theme-layer transforms and visibility, hide the
## surround sky, and leave the normal sky band visible again.
func _restore_character_backdrop() -> void:
	if not _character_backdrop_active:
		return
	for saved in _character_backdrop_saved:
		var node: MeshInstance3D = saved["node"]
		if is_instance_valid(node):
			node.transform = saved["transform"]
			node.visible = saved["visible"]
	_character_backdrop_saved.clear()
	if not _character_floor_saved.is_empty():
		_floor_mat.shader = load(FLOOR_SHADER)
		for key in _character_floor_saved:
			_floor_mat.set_shader_parameter(key, _character_floor_saved[key])
		_character_floor_saved.clear()
	_character_backdrop_active = false
	if _surround_sky != null:
		_surround_sky.visible = false


## Restore every actor to full opacity (leaving the character focus camera).
func _reset_character_visibility() -> void:
	_occluder_opacity.clear()
	_stepped_aside.clear()
	for key in actors:
		(actors[key] as LuminaActor).set_actor_opacity(1.0)


## Character focus camera: fade any other actor whose projected body overlaps the focused fighter's
## screen box and sits closer to the camera. The opacity eases over ~6 ticks; the state is reset
## by _restart() so seek_tick() replays the same fade. `isolate: true` hides every other actor.
func _update_character_visibility(_tick: int) -> void:
	if not character_camera:
		return
	var focus: LuminaActor = actors.get(character_camera_slot)
	if focus == null:
		return
	var isolate := bool(_character_camera_opts.get("isolate", false))
	var focus_box := _actor_screen_box(focus)
	var focus_area := maxf(focus_box.size.x * focus_box.size.y, 1.0)
	var focus_depth := _actor_depth(focus)
	for key in actors:
		if key == character_camera_slot:
			continue
		var other: LuminaActor = actors[key]
		var target := 1.0
		if isolate:
			target = 0.0
		else:
			var other_box := _actor_screen_box(other)
			var coverage := _rect_overlap_area(focus_box, other_box) / focus_area
			var gap := _rect_gap(focus_box, other_box)
			var other_depth := _actor_depth(other)
			var in_front := other_depth < focus_depth - 0.05
			# Start fading before the actor actually covers the focus: overlap, a near miss in
			# screen space, or an actor close to the camera in front of the focus.
			if in_front and (coverage > 0.02 or gap < 120.0 or other_depth < focus_depth - 0.5):
				target = 0.0
		var current := float(_occluder_opacity.get(key, 1.0))
		current = move_toward(current, target, 1.0 / 6.0)
		_occluder_opacity[key] = current
		other.set_actor_opacity(current)


## Panel coordinates are local to the camera viewport. The host owns all Controls.
func ui_anchor(slot: StringName, anchor := "head") -> Dictionary:
	var actor := get_actor(slot)
	if actor == null or not actor.is_visible_in_tree() or camera == null:
		return {}
	var point := actor.get_anchor(anchor)
	if not camera.is_position_in_frustum(point):
		return {}
	return {"position": camera.unproject_position(point), "world": point,
		"ko": fsms[str(slot)].state == &"ko", "actor_id": actor.get_instance_id()}


## Process requests in host priority order. Never place an unfit panel over reserved UI.
func layout_panels(sizes: Dictionary, reserved: Array = [], safe := Rect2(), gap := 8.0) -> Dictionary:
	var placed := {}
	if camera == null or gap < 0.0 or not is_finite(gap):
		return placed
	var bounds := camera.get_viewport().get_visible_rect()
	if safe != Rect2():
		bounds = bounds.intersection(safe)
	var occupied := reserved.duplicate()
	for slot in sizes:
		var size: Vector2 = sizes[slot]
		if not size.is_finite() or size.x <= 0 or size.y <= 0 or size.x > bounds.size.x or size.y > bounds.size.y:
			continue
		var info := ui_anchor(slot)
		if info.is_empty():
			continue
		var pos: Vector2 = info.position
		var x := clampf(pos.x - size.x * 0.5, bounds.position.x, bounds.end.x - size.x)
		var y := minf(pos.y - gap, bounds.end.y) - size.y
		# Move above each obstacle at most once. No frame history or layout feedback.
		for attempt in occupied.size() + 1:
			if y < bounds.position.y:
				break
			var panel := Rect2(Vector2(x, y), size)
			var next := y
			for rect: Rect2 in occupied:
				if rect.grow(gap).intersects(panel):
					next = minf(next, rect.position.y - gap - size.y)
			if next == y:
				if bounds.encloses(panel):
					placed[slot] = panel
					occupied.append(panel)
				break
			y = next
	return placed


## The host supplies reusable, passive 3D scenes. Reconcile only on status changes.
func register_status_visual(id: String, scene: PackedScene) -> bool:
	if id.strip_edges().is_empty() or scene == null or not scene.can_instantiate():
		return false
	var probe := scene.instantiate()
	if probe == null:
		return false
	var valid := probe is Node3D
	probe.free()
	if not valid:
		return false
	_status_library[id] = scene
	for key in _statuses:
		_reconcile_status_nodes(key)
	return true


func _reconcile_status_nodes(key: String) -> void:
	var active: Dictionary = _status_nodes.get(key, {})
	var wanted := {}
	for entry in status_visuals(key, _statuses.get(key, {}).size()):
		if not _status_library.has(entry.persistent):
			continue
		wanted[entry.id] = entry
		if wanted.size() == 2:
			break
	for id in active.keys():
		if not wanted.has(id) or active[id].scene != _status_library[wanted[id].persistent]:
			var old: Node3D = active[id].node
			remove_child(old)
			old.queue_free()
			active.erase(id)
	for id in wanted:
		var entry: Dictionary = wanted[id]
		if not active.has(id):
			var scene: PackedScene = _status_library[entry.persistent]
			var node: Node3D = scene.instantiate()
			add_child(node)
			active[id] = {"node":node, "scene":scene, "origin":node.position}
		active[id].anchor = entry.get("anchor", "chest")
		var instance: Node3D = active[id].node
		if instance.has_method("configure_status"):
			instance.call("configure_status", entry.duplicate(true))
	if active.is_empty():
		_status_nodes.erase(key)
	else:
		_status_nodes[key] = active
		_position_status_nodes(key)


func _position_status_nodes(key: String) -> void:
	var actor: LuminaActor = actors[key]
	var active: Dictionary = _status_nodes[key]
	for id in active:
		var item: Dictionary = active[id]
		var node: Node3D = item.node
		node.visible = actor.is_visible_in_tree() and fsms[key].state != &"ko"
		node.global_position = actor.get_anchor(item.anchor) + Vector3(item.origin)
		if node.has_method("sample_status"):
			node.call("sample_status", _tick)


## Host-authoritative status snapshots. Only persistent effects compete for visual slots.
func sync_statuses(slot: StringName, entries: Array) -> bool:
	var key := str(slot)
	if not actors.has(key):
		return false
	var snapshot := {}
	for entry in entries:
		if not entry is Dictionary or not entry.get("id") is String or entry.id.strip_edges().is_empty():
			return false
		if snapshot.has(entry.id) or entry.get("category", "neutral") not in ["buff", "debuff", "neutral"]:
			return false
		if not entry.get("stacks", 1) is int or entry.get("stacks", 1) < 1:
			return false
		if not entry.get("priority", 0) is int or not entry.get("persistent", "") is String:
			return false
		if entry.get("anchor", "chest") not in ["chest","head","root"]:
			return false
		snapshot[entry.id] = entry.duplicate(true)
	_statuses[key] = snapshot
	_reconcile_status_nodes(key)
	return true


func get_statuses(slot: StringName) -> Array:
	return _statuses.get(str(slot), {}).values().duplicate(true)


func status_visuals(slot: StringName, limit := 2) -> Array:
	var entries := get_statuses(slot).filter(func(e): return not e.get("persistent", "").is_empty())
	entries.sort_custom(func(a, b):
		var pa: int = a.get("priority", 0)
		var pb: int = b.get("priority", 0)
		return a.id < b.id if pa == pb else pa > pb)
	return entries.slice(0, maxi(0, limit))


func apply_status(slot: StringName, entry: Dictionary) -> bool:
	var entries := get_statuses(slot)
	for i in entries.size():
		if entries[i].id == entry.get("id"):
			entries[i] = entry
			return sync_statuses(slot, entries)
	entries.append(entry)
	return sync_statuses(slot, entries)


func refresh_status(slot: StringName, id: String, changes: Dictionary) -> bool:
	var entries: Dictionary = _statuses.get(str(slot), {})
	if not entries.has(id) or changes.has("id"):
		return false
	return apply_status(slot, entries[id].merged(changes, true))


func update_status_stacks(slot: StringName, id: String, stacks: int) -> bool:
	return refresh_status(slot, id, {"stacks": stacks})


func remove_status(slot: StringName, id: String) -> bool:
	var key := str(slot)
	if not _statuses.has(key) or not _statuses[key].erase(id):
		return false
	_reconcile_status_nodes(key)
	return true


func clear_statuses(slot: StringName) -> bool:
	return sync_statuses(slot, [])


## Explicit host transition. A subsequent play captures the new state for seek.
func revive_actor(slot: StringName) -> bool:
	var fsm: LuminaActorFSM = fsms.get(str(slot))
	if fsm == null or fsm.state != &"ko":
		return false
	fsm.reset()
	fsm.step(_tick)
	return true


## Projected screen-space bounds of an actor from its humanoid bone positions.
func _actor_screen_box(actor: LuminaActor) -> Rect2:
	var min_x := INF
	var max_x := -INF
	var min_y := INF
	var max_y := -INF
	for bone in LuminaTypes.POSE_BONES:
		if not actor.has_bone(bone):
			continue
		var p := actor.get_bone_world(bone).origin
		var s := camera.unproject_position(p)
		min_x = minf(min_x, s.x)
		max_x = maxf(max_x, s.x)
		min_y = minf(min_y, s.y)
		max_y = maxf(max_y, s.y)
	if min_x == INF:
		return Rect2()
	return Rect2(min_x, min_y, max_x - min_x, max_y - min_y)


func _actor_depth(actor: LuminaActor) -> float:
	return camera.global_position.distance_to(actor.get_anchor("chest"))


func _rect_overlap_area(a: Rect2, b: Rect2) -> float:
	var x0 := maxf(a.position.x, b.position.x)
	var y0 := maxf(a.position.y, b.position.y)
	var x1 := minf(a.end.x, b.end.x)
	var y1 := minf(a.end.y, b.end.y)
	if x1 <= x0 or y1 <= y0:
		return 0.0
	return (x1 - x0) * (y1 - y0)


func _rect_gap(a: Rect2, b: Rect2) -> float:
	var dx := maxf(0.0, maxf(a.position.x - b.end.x, b.position.x - a.end.x))
	var dy := maxf(0.0, maxf(a.position.y - b.end.y, b.position.y - a.end.y))
	return Vector2(dx, dy).length()


## The card centre height for a theme layer: its horizon row sits at the preset's backdrop height
## when one is active, otherwise at the theme's authored `horizon_y`.
func _layer_center_y(layer: Dictionary, cam: Dictionary, frac: float) -> float:
	var horizon_y := float(layer["horizon_y"])
	if frac > 0.0 and not bool(layer["room"]):  # a wall stands on the floor, whatever the camera would like
		horizon_y = _backdrop_horizon_y(cam, frac, float(layer["distance"]))
	return horizon_y + (float(layer["horizon"]) - 0.5) * float(layer["height"])


## The neutral camera's pitch, distance, height and the view angle `a` (radians) for a backdrop
## horizon fraction: a = p + (0.5 - frac) * fov, with p = pitch in radians.
static func _backdrop_camera(cam: Dictionary, frac: float) -> Dictionary:
	var p := deg_to_rad(float(cam.get("pitch_deg", 0.0)))
	var dist := float(cam.get("distance", 8.0))
	var height := float(cam.get("height", 1.15))
	var fov := float(cam.get("fov", 22.0))
	var a := p + deg_to_rad((0.5 - frac) * fov)
	return {"pitch": p, "distance": dist, "cam_y": height - sin(p) * dist, "angle": a}


## World height of a layer's painted horizon row at `distance` behind the lane: the ray at angle
## `a` from the neutral camera reaches the layer at horizontal distance d + cos(p) * distance.
static func _backdrop_horizon_y(cam: Dictionary, frac: float, distance: float) -> float:
	var g := _backdrop_camera(cam, frac)
	var d_h := distance + cos(float(g["pitch"])) * float(g["distance"])
	return float(g["cam_y"]) + d_h * tan(float(g["angle"]))


## World -Z distance behind the lane where the backdrop horizon ray meets the ground: the floor
## stops there so the painted cards are not hidden. Returns -1.0 when the ray does not hit the
## ground (a >= 0) or the meeting point is not behind the lane.
static func _backdrop_far_z(cam: Dictionary, frac: float) -> float:
	var g := _backdrop_camera(cam, frac)
	var a := float(g["angle"])
	if a >= 0.0:
		return -1.0
	var far_z := float(g["cam_y"]) / tan(-a) - cos(float(g["pitch"])) * float(g["distance"])
	return far_z if far_z > 0.0 else -1.0


func _apply_floor_far_z(cam: Dictionary, frac: float) -> void:
	if _floor_mat == null:
		return
	var far_z := _backdrop_far_z(cam, frac)
	if far_z <= 0.0:
		_reset_floor_far_z()
		return
	_floor_mat.set_shader_parameter("far_z", far_z)
	_floor_mat.set_shader_parameter("far_fade", 1.5)
	_floor_far_z_set = true


func _reset_floor_far_z() -> void:
	if not _floor_far_z_set or _floor_mat == null:
		return
	_floor_mat.set_shader_parameter("far_z", null)
	_floor_mat.set_shader_parameter("far_fade", null)
	_floor_far_z_set = false


func _set_backdrop(dim: float, tint: Color, impact_white: float) -> void:
	for m in _theme_layer_mats:
		(m as ShaderMaterial).set_shader_parameter("dim", dim)
		(m as ShaderMaterial).set_shader_parameter("dim_tint", tint)
		(m as ShaderMaterial).set_shader_parameter("impact_white", impact_white)
	if _fg_layer != null:
		_fg_layer.visible = impact_white < 0.5
	for m in [_sky_mat, _floor_mat]:
		if m != null:
			m.set_shader_parameter("dim", dim)
			m.set_shader_parameter("tint", tint)
			m.set_shader_parameter("impact_white", impact_white)
	if _surround_sky_mat != null:
		_surround_sky_mat.set_shader_parameter("dim", dim)
		_surround_sky_mat.set_shader_parameter("dim_tint", tint)
		_surround_sky_mat.set_shader_parameter("impact_white", impact_white)
	for cs in _contact.values():
		((cs as MeshInstance3D).material_override as ShaderMaterial).set_shader_parameter("impact_white", impact_white)


## Crisp oval contact shadow under each fighter's hips; smaller and fainter the higher they are.
func _update_contact_shadows() -> void:
	for key in actors:
		var a: LuminaActor = actors[key]
		var cs: MeshInstance3D = _contact.get(key)
		if cs == null:
			cs = MeshInstance3D.new()
			cs.name = "ContactShadow_" + key
			var q := QuadMesh.new()
			q.size = Vector2(1, 1)
			cs.mesh = q
			var m := ShaderMaterial.new()
			m.shader = load(CONTACT_SHADER)
			cs.material_override = m
			cs.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			cs.top_level = true
			cs.layers = SET_LAYER
			add_child(cs)
			_contact[key] = cs
		cs.visible = a.visible and not a.is_faded_out()       # a host may take a fallen fighter out of the picture
		if not cs.visible:
			continue
		var hips := a.get_bone_world("hips").origin if a.has_bone("hips") else a.global_position
		var rest_h := 0.9 * a.scale_factor()
		var lift := clampf((hips.y - rest_h) / 1.2, 0.0, 1.0)
		var size := lerpf(1.0, 0.45, lift)
		var fwd := a.get_forward()
		var side := Vector3.UP.cross(fwd).normalized()
		# the quad lies in its local XY plane: X along the facing, Y across it, its normal (Z) up
		cs.global_transform = Transform3D(Basis(fwd * 0.95 * size, side * 0.6 * size, Vector3.UP), Vector3(hips.x, 0.012, hips.z))
		(cs.material_override as ShaderMaterial).set_shader_parameter("strength", lerpf(1.0, 0.3, lift) * float(_occluder_opacity.get(key, 1.0)) * (1.0 - a.burn))
		(cs.material_override as ShaderMaterial).set_shader_parameter("shadow_color", _contact_color)


# ------------------------------------------------------------------------------------ actors

## Synchronously prepare one hidden replacement per slot during a host loading window.
func prewarm_actor(slot: StringName, bundle_dir: String, skin: StringName = &"default", scale_mult := 1.0) -> bool:
	if slot == &"" or not is_finite(scale_mult) or scale_mult <= 0:
		return false
	var actor := _prepare_actor(slot,bundle_dir,skin,scale_mult)
	if actor == null:
		return false
	discard_prewarm(slot)
	actor.hide()
	_warm[str(slot)] = actor
	return true


func discard_prewarm(slot: StringName) -> bool:
	var key := str(slot)
	if not _warm.has(key):
		return false
	var actor: LuminaActor = _warm[key]
	_warm.erase(key)
	_actor_root.remove_child(actor)
	actor.queue_free()
	return true


func activate_prewarm(slot: StringName) -> LuminaActor:
	var key := str(slot)
	if spec != null or not _warm.has(key):
		return null
	var actor: LuminaActor = _warm[key]
	_warm.erase(key)
	if actors.has(key):
		_remove_actor(key)
	actor.show()
	return _install_actor(actor)


## Presets only direct animation and framing. The host owns content and input.
func present_actor(slot: StringName, mode: String, anchor: Transform3D, camera_options := {}) -> bool:
	var key := str(slot)
	if spec != null or ambient == null or not actors.has(key) or actors[key].rig_kind != "humanoid":
		return false
	if mode not in ["inspect","reveal","offer"] or not anchor.is_finite():
		return false
	if not ambient.set_activity(key,"stand",anchor):
		return false
	end_presentation()
	ambient.interrupt(key)
	var opts := {"orbit_speed_deg_per_sec":8.0 if mode == "inspect" else 0.0,
		"pitch_min_deg":0.0,"pitch_max_deg":0.0,"distance":3.6 if mode == "offer" else 4.8,
		"height":1.2 if mode == "offer" else 1.0,"blend_ticks":36 if mode == "reveal" else 12}
	opts.merge(camera_options,true)
	if mode != "inspect":
		ambient.gesture(key,"raise_hand" if mode == "reveal" else "present_palm")
	_presentation = key
	return set_character_camera(slot,opts)


func skip_presentation() -> bool:
	if _presentation == "" or ambient == null:
		return false
	ambient.interrupt(_presentation)
	var opts := _character_camera_opts.duplicate()
	opts.blend_ticks = 0
	return set_character_camera(_presentation,opts)


func end_presentation() -> void:
	if _presentation != "":
		if ambient != null:
			ambient.interrupt(_presentation)
		_presentation = ""
		clear_character_camera()


## Load a compiled character bundle into a formation slot ("left_0", "right_1", ...).
## `scale_mult` multiplies the active formation preset's slot scale (boss_4v1 gives right_0 a
## 1.7x boss scale; hosts can override or extend it per spawn).
func spawn_actor(slot: StringName, bundle_dir: String, skin: StringName = &"default", scale_mult := 1.0) -> LuminaActor:
	var actor := _prepare_actor(slot, bundle_dir, skin, scale_mult)
	if actor == null:
		return null
	if actors.has(str(slot)):
		_remove_actor(str(slot))
	return _install_actor(actor)


## Prepare every replacement before releasing the old roster. Incoming maps slot to bundle path.
## Hosts step entrance_ticks before playing the next action. Empty incoming clears the listed slots.
func replace_wave(outgoing: Array, incoming: Dictionary, entrance_ticks := 0) -> bool:
	if entrance_ticks < 0:
		return false
	var slots := {}
	for slot in outgoing:
		if not actors.has(str(slot)) or slots.has(str(slot)):
			return false
		slots[str(slot)] = true
	var pattern := RegEx.create_from_string("^(left|right)_[0-9]+$")
	for slot in incoming:
		if pattern.search(str(slot)) == null or (actors.has(str(slot)) and not slots.has(str(slot))):
			return false
		if not incoming[slot] is String or incoming[slot].is_empty():
			return false
	_build()
	var prepared := {}
	for slot in incoming:
		var actor := _prepare_actor(StringName(slot), incoming[slot], &"default", 1.0)
		if actor == null:
			for pending in prepared.values():
				_actor_root.remove_child(pending)
				pending.queue_free()
			return false
		prepared[str(slot)] = actor
	stop_choreography()
	for slot in slots:
		remove_actor(slot)
	for key in prepared:
		_install_actor(prepared[key])
		if entrance_ticks > 0:
			var fsm: LuminaActorFSM = fsms[key]
			fsm.offset = Vector3(-1.6 * LuminaTypes.slot_side(key), 0, 0)
			fsm.set_state(&"return_to_slot", {"duration":entrance_ticks,"arc":0.08,"afterimage":false})
			_place_in_formation(prepared[key], Vector3.ZERO, 1.0, fsm.offset)
	return true


func _prepare_actor(slot: StringName, bundle_dir: String, skin: StringName, scale_mult: float) -> LuminaActor:
	_build()
	var bundle := LuminaBundleLoader.load_character(bundle_dir)
	if bundle.is_empty():
		return null
	var key := str(slot)
	var actor := LuminaActor.new()
	actor.name = "Actor_" + key
	actor.slot = slot
	_actor_root.add_child(actor)
	_place_in_formation(actor, Vector3.ZERO)
	var skins: Dictionary = bundle["rig"].get("skins", {})
	var use_skin: StringName = skin if skins.has(str(skin)) else StringName(str(bundle["rig"].get("default_skin", "default")))
	if not actor.setup(bundle, use_skin, style_preset):
		_actor_root.remove_child(actor)
		actor.queue_free()
		return null
	var slot_scale := LuminaFormationPreset.slot_scale(_preset, key) if not _preset.is_empty() else 1.0
	if slot_scale * scale_mult != 1.0:
		actor.set_scale_mult(slot_scale * scale_mult)
	# neighbours and opposites take turns
	actor.spring_phase = (key.get_slice("_", 1).to_int() + int(LuminaTypes.slot_side(key) < 0)) % 2
	actor.set_outline_detail(_outline_detail)
	actor.set_spring_detail(_spring_detail)
	return actor


func _install_actor(actor: LuminaActor) -> LuminaActor:
	var key := str(actor.slot)
	actor.name = "Actor_" + key
	actors[key] = actor
	# Every actor gets a combat FSM (idle by default; host commands / choreography cues
	# drive dash, guard, hit reactions and KO — pure visual states, no game rules)
	var fsm := LuminaActorFSM.new()
	fsm.setup(actor)
	fsms[key] = fsm
	hero_light.register_actor(actor)
	actor.set_debug_view(debug_view)
	actor.apply_pose({})
	actor.update_rig(_tick, false, Vector3(NAN, NAN, NAN))
	hero_light.step_tick(0)
	if _env != null:
		_update_contact_shadows()
	return actor


func _remove_actor(key: String) -> void:
	if _presentation == key:
		end_presentation()
	_stop_actor_loops(key)
	_statuses.erase(key)
	_reconcile_status_nodes(key)
	_initial_ko.erase(key)
	if ambient != null:
		ambient.remove(key)
	var a: LuminaActor = actors[key]
	if _contact.has(key):
		(_contact[key] as Node).queue_free()
		_contact.erase(key)
	hero_light.unregister_actor(a)
	for ways: Dictionary in [_jogs, _jumps, _struck, _rests_on, _walk.get("who", {})]:
		ways.erase(key)
	actors.erase(key)
	fsms.erase(key)
	_actor_root.remove_child(a)
	a.queue_free()


func get_actor(slot: StringName) -> LuminaActor:
	return actors.get(str(slot))


## Remove an actor from a formation slot (host roster changes). Returns false when the slot is
## empty. If the character focus camera was orbiting that slot, the mode is cleared.
func remove_actor(slot: StringName) -> bool:
	var key := str(slot)
	if not actors.has(key):
		return false
	if character_camera and character_camera_slot == key:
		clear_character_camera()
	_occluder_opacity.erase(key)
	_remove_actor(key)
	return true


func swap_skin(slot: StringName, skin: StringName) -> bool:
	var a := get_actor(slot)
	return a != null and a.apply_skin(skin)


## Equip a compiled weapon bundle; grip_mode -1 uses the weapon's default (1H / 2H).
func equip_weapon(slot: StringName, weapon_bundle_dir: String, grip_mode := -1) -> bool:
	var a := get_actor(slot)
	if a == null:
		push_error("LuminaStage: no actor in slot " + str(slot))
		return false
	var wb := LuminaBundleLoader.load_weapon(weapon_bundle_dir)
	if wb.is_empty():
		return false
	var ok := a.equip_weapon(wb, grip_mode)
	_kill_trail(str(slot))
	a.update_rig(_tick, false, Vector3(NAN, NAN, NAN))
	return ok


## Equip a compiled modular-equipment attachment bundle on a canonical slot (BoneAttachment3D snap
## to the slot's canonical bone; tracks all mocap/IK). `overrides`: {bone, offset_pos,
## offset_rot_deg, scale, hidden} — per-character placement on top of the bundle's authored values.
func equip_attachment(slot: StringName, attachment_bundle_dir: String, overrides := {}) -> bool:
	var a := get_actor(slot)
	if a == null:
		push_error("LuminaStage: no actor in slot " + str(slot))
		return false
	# `slot` names the actor (formation slot); the equipment slot is the bundle's own (or an explicit
	# overrides.slot) — passing the actor slot through made every stage-level equip fail
	var att_slot := str(overrides.get("slot", ""))
	if att_slot == "":
		att_slot = str(LuminaBundleLoader.load_json(attachment_bundle_dir.path_join("attachment_bundle.json")).get("slot", ""))
	var ok := a.equip_attachment(StringName(att_slot), attachment_bundle_dir, overrides)
	if ok:
		a.update_rig(_tick, false, Vector3(NAN, NAN, NAN))
	return ok


func remove_attachment(slot: StringName, attachment_slot: StringName) -> void:
	var a := get_actor(slot)
	if a != null:
		a.remove_attachment(attachment_slot)


## Fallback places for slots the active formation preset does not define (see set_formation_preset). Index 0 is the front
## fighter, at x = ±slot_spacing, z = 0. [x = extra depth into the battle axis,
## z = camera-plane depth]
const FORMATION_STAGGER := [Vector3(0.0, 0.0, 0.0), Vector3(0.7, 0.0, -0.7), Vector3(0.7, 0.0, 0.55), Vector3(1.5, 0.0, -1.3)]


## Select the battle formation. `preset` is a built-in name
## ("duel_1v1" / "diamond_4v4" / "boss_4v1"), a custom Dictionary, or the path of a
## YAML file with the same shape (see LuminaFormationPreset). Existing actors are re-seated in
## their new slots, the neutral camera defaults switch to the preset's framing, and a choreography
## that declares `formation:` re-applies it on play. Returns false (keeping the current preset)
## when the input cannot be resolved.
func set_formation_preset(preset: Variant) -> bool:
	_build()
	var p := LuminaFormationPreset.parse(preset)
	if p.is_empty():
		return false
	_preset = p
	_preset_name = str(preset) if preset is String else str(p.get("display_name", "custom"))
	_backdrop_frac = LuminaFormationPreset.backdrop_frac(p)
	if p.has("stance_open_deg"):
		stance_open_deg = clampf(float(p["stance_open_deg"]), 0.0, 60.0)
	for key in actors:
		_place_in_formation(actors[key], Vector3.ZERO, 1.0, fsms[key].offset if fsms.has(key) else Vector3.ZERO)
	if camera_rig != null:
		camera_rig.set_defaults(p.get("camera", LuminaFormationPreset.LEGACY_CAMERA))
		_update_camera(_tick)
	if character_camera:
		_restore_character_backdrop()
	_apply_backdrop()
	if character_camera:
		_apply_character_backdrop()
	return true


func _formation_origin(slot: String) -> Vector3:
	var side := LuminaTypes.slot_side(slot)
	var st: Vector3 = _preset_slot_offset(slot)
	return Vector3(-side * (slot_spacing + st.x), 0.0, st.z)


func _preset_slot_offset(slot: String) -> Vector3:
	if _preset.is_empty():
		var i := clampi(LuminaTypes.slot_index(slot), 0, FORMATION_STAGGER.size() - 1)
		return FORMATION_STAGGER[i]
	return LuminaFormationPreset.slot_offset(_preset, slot)


## Whoever goes down for good may still be thrown on by the blow, but is not led back to their place with the living: the body stays
## where it fell, after the skill as well, until it gets up.
func _where_it_fell(slot: String, root: Vector3) -> Vector3:
	if not fsms.has(slot) or fsms[slot].state != &"ko":
		_fell_at.erase(slot)
		return root
	var at: Vector3 = _fell_at.get(slot, root)
	if Vector2(root.x, root.z).length() >= Vector2(at.x, at.z).length():
		at = root
	_fell_at[slot] = at
	return Vector3(at.x, root.y, at.z)


func _place_in_formation(actor: LuminaActor, root: Vector3, open := 1.0, world_offset := Vector3.ZERO, turn := 0.0) -> void:
	root = _where_it_fell(str(actor.slot), root)
	var side := LuminaTypes.slot_side(str(actor.slot))
	_placed[str(actor.slot)] = Vector3(side * root.x + world_offset.x, 0.0, root.z + world_offset.z)
	# facing: along the battle axis, turned `open` x stance_open_deg toward the camera (+Z)
	var basis := Basis(Vector3.UP, side * (PI * 0.5 - deg_to_rad(stance_open_deg) * clampf(open, -2.0, 2.0) - deg_to_rad(turn)))
	# root = [forward (toward the opponent), up, depth (toward the neutral camera)]
	# world_offset = the actor FSM's dash / knockback displacement
	actor.transform = Transform3D(basis, _formation_origin(str(actor.slot)) + Vector3(side * root.x, root.y, root.z) + world_offset)


# ------------------------------------------------------------------------------ choreography

## Per-slot idle and reaction settings, independent of the host's turn order.
func configure_idle(slot: StringName, settings: Dictionary) -> bool:
	var fsm: LuminaActorFSM = fsms.get(str(slot))
	return fsm != null and fsm.configure_idle(settings)


func _advance_idle_origin() -> void:
	for fsm: LuminaActorFSM in fsms.values():
		fsm.idle_origin += _tick


func _plant_guard(fsm: LuminaActorFSM) -> bool:
	return fsm.overlay_weight == 0.0 or fsm.state in [&"dash_to_target", &"return_to_slot"]


## A hero whose idle was made as a movement: hips that sway, feet that stay. Returns false for every other idle.
func _pose_standing(a: LuminaActor, fsm: LuminaActorFSM, tick: int) -> bool:
	var struck := fsm.state in [&"hit_light", &"hit_heavy"]
	var shaken := fsm.overlay_weight
	if fsm.standing_idle(struck) == null or (shaken > 0.0 and not struck):
		return false
	var smp := fsm.standing_sample(tick)
	var ahead := a.get_forward()
	var at: Vector3 = (smp["root"] as Vector3) * a.hip_height() * (1.0 - shaken)
	a.global_position += Vector3.UP.cross(ahead) * at.x + Vector3.UP * at.y + ahead * at.z
	a.swing_only_upper_arms = false
	fsm.last_base = smp["bones"]
	a.apply_pose(LuminaActorFSM.blend(smp["bones"], fsm.overlay, shaken) if struck else smp["bones"])
	a.stand_feet(smp["feet"], 1.0 - shaken, ahead)
	a.ground_feet({}, false)
	return true


## How far to turn somebody whose waiting pose was itself made turned round, so that the two cancel and they wait as they fight. The pose is
## turned to the same hand on both sides of the field and the stage turns the sides to opposite ones, so on the right it goes the other way.
func _opened(own: LuminaMotionClip, a: LuminaActor) -> float:
	return own.opened * LuminaTypes.slot_side(str(a.slot)) * (-1.0 if own.mirrored else 1.0)


## How far somebody who waits is turned toward the viewer, in parts of the stage's own opening.
func _waits_open(a: LuminaActor, fsm: LuminaActorFSM) -> float:
	var own := fsm.standing_idle(true)
	return _opened(own, a) / stance_open_deg if own != null and own.opened >= 0.0 and stance_open_deg > 0.0 else 1.0


const JOG := "res://addons/lumina/motions/everyone_jog.lumina_motion.json"
const JOG_SPEED := 2.8        # metres a second, the same for everybody: long legs take fewer steps
const JOG_SETS_OFF := 14.0    # ticks from standing to full speed
const JOG_STOPS := 28.0       # and from full speed to standing
const JOG_BLADES := [[-0.35, -0.5, 0.8], [0.35, -0.5, 0.8]]      # right hand, left hand: to his left, up, ahead
var _jogs := {}               # slot -> {metres, ticks, now, rolling, start}


## Everybody named jogs `metres` to the place where they stand, and stops exactly there. One movement serves every humanoid hero: the ground
## they cover is the same, the number of steps follows from the length of their legs, and a foot on the floor stays where it stands.
## `rolling`: they come in already at full speed. Only between skills. Returns how many ticks it takes, 0 if nobody can.
func jog(slots: Array, metres: float, rolling := false) -> int:
	if spec != null or metres <= 0.0:
		return 0
	var ramps := JOG_STOPS * 0.5 + (0.0 if rolling else JOG_SETS_OFF * 0.5)
	var ticks := maxi(ceili(metres / JOG_SPEED * 60.0 + ramps), int(2.0 * ramps) + 1)
	for slot in slots:
		var a: LuminaActor = actors.get(str(slot))
		if a != null and a.rig_kind == "humanoid":
			_jogs[str(slot)] = {"metres": metres, "ticks": ticks, "now": 0, "tick": -1, "rolling": rolling, "start": 0.0}
			var fsm: LuminaActorFSM = fsms[str(slot)]
			_place_in_formation(a, Vector3.ZERO, _waits_open(a, fsm), fsm.offset)
			if not _pose_standing(a, fsm, _tick):                # an older waiting pose, which knows of no feet
				a.apply_pose(fsm.idle_pose(_tick), fsm.uses_generated())
				a.ground_feet({}, false)
			var way: Dictionary = _jogs[str(slot)]
			way.home = _ankles(a)                                # where the feet will stand in the end
			if way.home.size() < 2:
				_jogs.erase(str(slot))
				continue
			way.rest = _rests(a, way.home)
			way.start = _stops_on(a, way)
	return ticks if not _jogs.is_empty() else 0


## Where the feet of somebody who waits are from the hips, in hip heights, for a waiting pose that knows of no feet.
func _rests(a: LuminaActor, home: Dictionary) -> Dictionary:
	var ahead := a.get_forward()
	var out := {}
	for side in home:
		var off: Vector3 = home[side] - a.global_position
		out[side] = Vector4(off.dot(Vector3.UP.cross(ahead)), 0.0, off.dot(ahead), 0.0) / a.hip_height()
	return out


## With which part of a stride to begin, so that one foot comes down just as he starts to stop: the one that will stand farther back. It stays
## where it is, the other swings over it to its place, and he stands.
func _stops_on(a: LuminaActor, way: Dictionary) -> float:
	var home := _formation_origin(str(a.slot))
	var ahead := LuminaTypes.slot_side(str(a.slot))
	var feet: Dictionary = way.home
	way.first = "right" if ((feet.right as Vector3).x - (feet.left as Vector3).x) * ahead > 0.0 else "left"      # the foot in front is the one that swings
	var stays := "left" if way.first == "right" else "right"
	var clip := LuminaMotionClip.load_clip(JOG)
	var lands := 0.0
	for n in 48:
		if clip.stride_at(n / 48.0)[stays].y < 0.02 and clip.stride_at(fposmod(n / 48.0 - 1.0 / 48.0, 1.0))[stays].y >= 0.02:
			lands = n / 48.0
	var left := float(way.metres) - float(_jogged(way.merged({"now": way.ticks - int(JOG_STOPS)}, true))[0])
	return lands + left / (clip.stride * a.hip_height() / clip.hip_height)


## The last steps, foot by foot on the floor of the world. `u`: how much of the stopping is over.
func _stop_steps(a: LuminaActor, way: Dictionary, u: float) -> void:
	if not way.has("stood"):
		way.stood = _ankles(a)
	for side: String in way.stood:
		var from: Vector3 = way.stood[side]
		var to: Vector3 = way.home[side]
		var w := clampf(u / 0.62, 0.0, 1.0) if side == way.first else clampf((u - 0.62) / 0.38, 0.0, 1.0)
		var spot := from.lerp(to, smoothstep(0.0, 1.0, w))
		if w > 0.0 and w < 1.0:
			spot.y += sin(PI * w) * 0.10 * clampf(Vector2(to.x - from.x, to.z - from.z).length() / 0.35, 0.0, 1.0)
		a.put_foot(side, spot)


func jogging() -> bool:
	return not _jogs.is_empty()


## [how far the jog has come in metres, how fast it goes: 0 standing, 1 full speed]
func _jogged(way: Dictionary) -> Array:
	var sets_off := 0.0 if way.rolling else JOG_SETS_OFF
	var long := float(way.ticks)
	var t := clampf(float(way.now), 0.0, long)
	var risen := func(u: float) -> float: return u * u * u - 0.5 * u * u * u * u      # the ground covered while the speed rises smoothly
	var full := long - 0.5 * (sets_off + JOG_STOPS)
	var gone := 0.0
	var fast := 1.0
	if t < sets_off:
		gone = risen.call(t / sets_off) * sets_off
		fast = smoothstep(0.0, sets_off, t)
	elif t <= long - JOG_STOPS:
		gone = t - 0.5 * sets_off
	else:
		var left := (long - t) / JOG_STOPS
		gone = full - risen.call(left) * JOG_STOPS
		fast = smoothstep(0.0, 1.0, left)
	return [gone / full * float(way.metres), fast]


func _pose_jogging(a: LuminaActor, fsm: LuminaActorFSM, tick: int) -> bool:
	var way: Dictionary = _jogs.get(str(a.slot), {})
	if way.is_empty():
		return false
	if way.tick != tick:
		way.tick = tick
		way.now += 1
	if way.now >= way.ticks or not fsm.state == &"idle":
		_jogs.erase(str(a.slot))
		a.grip.blade_point = []
		a.grip.blade_sure = 1.0
		return false
	var clip := LuminaMotionClip.load_clip(JOG)
	var run := _jogged(way)
	var fast: float = run[1]
	var size := a.hip_height() / clip.hip_height
	var smp := clip.sample(fposmod((float(run[0]) - float(way.metres)) / (clip.stride * size) + float(way.start), 1.0))
	_pose_stride(a, fsm, tick, smp, clip.hip_height, fast, way, float(run[0]) - float(way.metres))
	var stops := (float(way.now) - float(way.ticks) + JOG_STOPS) / JOG_STOPS
	if stops >= 0.0:
		_stop_steps(a, way, stops)
	return true


## One picture of the jog, `ahead_by` metres before the runner's own place, faded with the waiting pose where they are not at full speed.
func _pose_stride(a: LuminaActor, fsm: LuminaActorFSM, tick: int, smp: Dictionary, legs: float, fast: float, way: Dictionary, ahead_by: float) -> void:
	_place_in_formation(a, Vector3(ahead_by, 0.0, 0.0), _waits_open(a, fsm) * (1.0 - fast), fsm.offset)
	a.set_burn(0.0)
	var at: Vector3 = smp.root
	var feet := {}
	for side in smp.feet:                                        # from the hips, in hip heights
		var f: Vector4 = smp.feet[side]
		feet[side] = Vector4(f.x - at.x, f.y, f.z - at.z, f.w) / legs
	var hips := Vector3(at.x, at.y, 0.0) / legs
	var bones: Dictionary = smp.bones
	if fast < 1.0:
		var still: Dictionary = fsm.standing_sample(tick) if fsm.standing_idle() != null else {"bones": fsm.idle_pose(tick), "root": Vector3.ZERO, "feet": way.rest}
		bones = LuminaActorFSM.blend(still.bones, bones, fast)
		hips = (still.root as Vector3).lerp(hips, fast)
		for side in feet:
			feet[side] = (still.feet[side] as Vector4).lerp(feet[side], fast)
	var ahead := a.get_forward()
	hips *= a.hip_height()
	a.global_position += Vector3.UP.cross(ahead) * hips.x + Vector3.UP * hips.y + ahead * hips.z
	a.swing_only_upper_arms = false
	fsm.last_base = bones
	a.grip.blade_point = JOG_BLADES                              # low, ahead and off to his own side: at arm's swing a blade would wave about
	a.grip.blade_sure = fast
	a.apply_pose(bones)
	a.stand_feet(feet, 1.0, ahead)
	a.ground_feet({}, false)
	a.update_smear(0.0)


const WALK_LEAST := 1.2       # metres: with less than that to go nobody stops once more
const WALK_LETS_GO := 9.0     # ticks a foot has in the air to come from where it stood into the stride
var _walk := {}               # {slots, metres, gone, held, phase, u, scale, who}
var _travelled := 0.0         # metres the set has passed by so far


## The way to the next wave: everybody named jogs on the spot, and the walls and the floor pass them by, `metres` in all. They go while
## `walk_hold(true)` holds and stop with their own steps when it is let go; the last steps end exactly at `metres`. Only between skills.
func walk_on(slots: Array, metres: float) -> bool:
	var who := {}
	for slot in slots:
		var a: LuminaActor = actors.get(str(slot))
		if a != null and a.rig_kind == "humanoid" and fsms[str(slot)].state == &"idle":
			who[str(slot)] = {}
	if spec != null or who.is_empty() or metres < WALK_LEAST:
		return false
	_walk = {"metres": metres, "gone": 0.0, "held": false, "phase": "stands", "u": 0, "scale": 1.0, "fast": 0.0, "step": 0.0, "who": who}
	return true


func walk_hold(on: bool) -> void:
	if not _walk.is_empty():
		_walk.held = on


func walking() -> bool:
	return not _walk.is_empty()


## Metres still to go; 0 when nobody walks.
func walk_left() -> float:
	return float(_walk.metres) - float(_walk.gone) if walking() else 0.0


func _step_walk() -> void:
	if spec != null:                                             # a skill cuts it short
		_walk = {}
		_jumps.clear()
		return
	if _walk.is_empty():
		return
	var full := JOG_SPEED / 60.0
	var stop := 0.5 * (JOG_STOPS - 1.0) * full                   # metres the last steps take from full speed
	var left := walk_left()
	_walk.u += 1
	match _walk.phase:
		"stands":
			_walk.fast = 0.0
			if _walk.held:
				_walk.phase = "goes"
				_walk.u = 0
				for slot in _walk.who:
					_sets_off(actors[slot], _walk.who[slot])
		"goes":
			_walk.fast = smoothstep(0.0, JOG_SETS_OFF, float(_walk.u))
			var ends: bool = left <= stop + full
			if _walk.u >= JOG_SETS_OFF and (ends or (not _walk.held and left - stop >= WALK_LEAST)):
				_walk.scale = left / stop if ends else 1.0
				_walk.phase = "stops"
				_walk.u = 1
				for slot in _walk.who:
					_walk.who[slot].erase("stood")
	if _walk.phase == "stops":
		_walk.fast = 1.0 - smoothstep(0.0, JOG_STOPS, float(_walk.u))
		if _walk.u >= JOG_STOPS:
			_walk.phase = "stands"
			_walk.u = 0
	_walk.step = full * float(_walk.fast) * (float(_walk.scale) if _walk.phase == "stops" else 1.0)
	_walk.gone += _walk.step
	_travel(_travelled + _walk.step)
	if _walk.phase == "stands" and walk_left() < 0.01:
		_walk = {}


## The set, this far along. Walls that go round and the floor repeat themselves; the painting comes back mirrored, so no seam shows.
func _travel(metres: float) -> void:
	_travelled = metres
	for i in _theme_layers.size():
		if _theme_layers[i].wrap or _theme_layers[i].room:
			_theme_layer_mats[i].set_shader_parameter("travel", metres / float(_theme_layers[i].width))
	if _floor_mat != null:
		_floor_mat.set_shader_parameter("travel", metres)


## Where the stride has this foot now: its ankle, over the place the walker keeps.
func _strides(a: LuminaActor, clip: LuminaMotionClip, at: float, side: String) -> Vector3:
	var smp := clip.sample(fposmod(at, 1.0))
	var size := a.hip_height() / clip.hip_height
	var f: Vector4 = smp.feet[side] * size
	var ahead := Vector3(LuminaTypes.slot_side(str(a.slot)), 0.0, 0.0)
	return _formation_origin(str(a.slot)) + Vector3.UP.cross(ahead) * f.x + ahead * (f.z - smp.root.z * size) + Vector3.UP * f.y


## The foot in front stays where it stands and the other swings: the part of the stride that is most like that is where he begins.
func _sets_off(a: LuminaActor, way: Dictionary) -> void:
	var clip := LuminaMotionClip.load_clip(JOG)
	var ahead := LuminaTypes.slot_side(str(a.slot))
	way.home = _ankles(a)
	way.rest = _rests(a, way.home)
	var front := "right" if ((way.home.right as Vector3).x - (way.home.left as Vector3).x) * ahead > 0.0 else "left"
	var other := "left" if front == "right" else "right"
	var best := INF
	way.start = 0.0
	for n in 48:
		var stands := _strides(a, clip, n / 48.0, front)
		if clip.stride_at(n / 48.0)[front].y < 0.02 and clip.stride_at(n / 48.0)[other].y >= 0.02 and absf(stands.x - way.home[front].x) < best:
			best = absf(stands.x - way.home[front].x)
			way.start = n / 48.0
	way.gone = float(_walk.gone)
	way.off = {}
	for side in way.home:
		var o: Vector3 = way.home[side] - _strides(a, clip, way.start, side)
		o.y = 0.0
		way.off[side] = [o, 1.0]                                 # how far from the stride a foot still is; it only comes nearer while it is in the air


func _pose_walking(a: LuminaActor, fsm: LuminaActorFSM, tick: int) -> bool:
	if _walk.is_empty() or _walk.phase == "stands" or not _walk.who.has(str(a.slot)) or not fsm.state == &"idle":
		return false
	var way: Dictionary = _walk.who[str(a.slot)]
	if way.is_empty():
		return false
	var clip := LuminaMotionClip.load_clip(JOG)
	var size := a.hip_height() / clip.hip_height
	var at := float(way.start) + (float(_walk.gone) - float(way.gone)) / (clip.stride * size)
	if way.get("tick", -1) != tick:                              # once a tick: the floor takes a standing foot along
		way.tick = tick
		if _walk.phase == "goes":
			for side: String in way.off:
				if clip.stride_at(fposmod(at, 1.0))[side].y >= 0.02:
					way.off[side][1] = maxf(0.0, way.off[side][1] - 1.0 / WALK_LETS_GO)
		elif way.has("stood"):
			for side: String in way.stood:
				way.stood[side] -= Vector3(LuminaTypes.slot_side(str(a.slot)) * float(_walk.step), 0.0, 0.0)
	_pose_stride(a, fsm, tick, clip.sample(fposmod(at, 1.0)), clip.hip_height, float(_walk.fast), way, 0.0)
	if _walk.phase == "stops":
		if not way.has("stood"):
			way.stood = _ankles(a)
			var high: Dictionary = clip.stride_at(fposmod(at, 1.0))
			way.first = "left" if high.left.y > high.right.y else "right"
			if maxf(high.left.y, high.right.y) < 0.02:               # both are down: the one behind goes first
				way.first = "left" if (way.stood.left.x - way.stood.right.x) * LuminaTypes.slot_side(str(a.slot)) < 0.0 else "right"
		_stop_steps(a, way, float(_walk.u) / JOG_STOPS)
	else:
		for side: String in way.off:
			var w: float = smoothstep(0.0, 1.0, way.off[side][1])
			if w > 0.0:
				var to := _strides(a, clip, at, side)
				var up := a.get_bone_world(side + "Foot").origin.y if w < 1.0 else (way.home[side] as Vector3).y
				a.put_foot(side, Vector3(to.x, maxf(up, 0.0), to.z) + (way.off[side][0] as Vector3) * w)
	return true


const JUMP_TICKS := 32.0      # in the air
const JUMP_LANDS := 26.0      # from the floor under the feet until they stand as they wait
const JUMP_FROM := 6.0        # metres behind their place, out of the picture
const JUMP_HIGH := 1.5
const JUMP_SINKS := 0.24      # hip heights the knees give way by
const JUMP_POSE := {"spine": [14, 0, 0], "chest": [6, 0, 0], "head": [-10, 0, 0], "leftUpperLeg": [-48, 0, 0], "leftLowerLeg": [72, 0, 0],
	"rightUpperLeg": [-26, 0, 0], "rightLowerLeg": [58, 0, 0]}
var _jumps := {}              # slot -> {now, home, dust}


## Everybody named leaps in from behind their own place, out of the picture, and lands there in their waiting pose: the first at once, each
## of the others `apart` ticks after the one before. Returns the ticks until the last one stands. Only between skills.
func jump_in(slots: Array, apart := 9) -> int:
	if spec != null:
		return 0
	var nth := 0
	for slot in slots:
		var a: LuminaActor = actors.get(str(slot))
		if a == null or a.rig_kind != "humanoid":
			continue
		var fsm: LuminaActorFSM = fsms[str(slot)]
		_pose_waiting(a, fsm, _tick)
		_jumps[str(slot)] = {"now": -nth * apart, "tick": _tick, "home": _ankles(a)}
		_pose_jumping(a, fsm, _tick)
		nth += 1
	return int(JUMP_TICKS + JUMP_LANDS) + (nth - 1) * apart if nth > 0 else 0


func jumping_in() -> bool:
	return not _jumps.is_empty()


func _pose_jumping(a: LuminaActor, fsm: LuminaActorFSM, tick: int) -> bool:
	var way: Dictionary = _jumps.get(str(a.slot), {})
	if way.is_empty():
		return false
	if way.tick != tick:
		way.tick = tick
		way.now += 1
	if way.now >= JUMP_TICKS + JUMP_LANDS or not fsm.state == &"idle":
		_jumps.erase(str(a.slot))
		return false
	var x := clampf(way.now / JUMP_TICKS, 0.0, 1.0)
	var down := clampf((way.now - JUMP_TICKS) / JUMP_LANDS, 0.0, 1.0)
	var sinks := JUMP_SINKS * a.hip_height() * (smoothstep(0.0, 0.25, down) - smoothstep(0.25, 1.0, down))
	_place_in_formation(a, Vector3((x - 1.0) * JUMP_FROM, JUMP_HIGH * 4.0 * x * (1.0 - x) - sinks, 0.0), _waits_open(a, fsm), fsm.offset)
	a.set_burn(0.0)
	var still: Dictionary = fsm.standing_sample(tick) if fsm.standing_idle() != null else {"bones": fsm.idle_pose(tick), "root": Vector3.ZERO}
	var ahead := a.get_forward()
	var hips: Vector3 = (still.root as Vector3) * a.hip_height()
	a.global_position += Vector3.UP.cross(ahead) * hips.x + Vector3.UP * hips.y + ahead * hips.z
	var tucked := smoothstep(0.0, 0.3, x) * (1.0 - smoothstep(0.55, 1.0, x))
	var bent := smoothstep(0.0, 0.25, down) - smoothstep(0.25, 1.0, down)
	var over := {}
	for bone in JUMP_POSE:
		if tucked > 0.0 or not bone.ends_with("Leg"):
			var bend := Quaternion.IDENTITY.slerp(LuminaTypes.euler_deg_to_quat(JUMP_POSE[bone]), maxf(tucked, bent))
			over[bone] = (still.bones.get(bone, Quaternion.IDENTITY) as Quaternion) * bend
	var bones: Dictionary = still.bones.duplicate()
	bones.merge(over, true)
	a.swing_only_upper_arms = fsm.standing_idle() == null and not fsm.uses_generated()
	fsm.last_base = bones
	a.apply_pose(bones)
	if way.now >= JUMP_TICKS:
		for side: String in way.home:
			a.put_foot(side, way.home[side])
		if not way.has("dust"):
			way.dust = true
			fsm.fx_requests.append({"kind": "dust", "pos": _formation_origin(str(a.slot))})
	a.update_smear(0.0)
	return true


var _rests_on := {}           # slots whose weapon is held the way their own idle says


func _pose_waiting(a: LuminaActor, fsm: LuminaActorFSM, tick: int) -> void:
	if spec == null and (_pose_jumping(a, fsm, tick) or _pose_walking(a, fsm, tick) or _pose_jogging(a, fsm, tick)):
		if _rests_on.erase(str(a.slot)):                         # what stood on the floor while he waited comes along now
			a.set_weapon_state({})
		return
	if spec == null and ambient != null and ambient.apply(a, fsm):
		return
	_place_in_formation(a, Vector3.ZERO, _waits_open(a, fsm), fsm.offset)
	a.set_burn(0.0)
	if _pose_standing(a, fsm, tick):
		var hold := _idle_hold(fsm)
		if float(hold.get("two", 0.0)) > 0.0:                    # also before his first skill: else a maul lies across the arms instead of standing on the floor
			a.set_weapon_state(_holding({}, hold))
			_rests_on[str(a.slot)] = true
		_walk_back(a, fsm, tick)
		a.update_smear(fsm.smear)
		return
	a.swing_only_upper_arms = not fsm.uses_generated()
	fsm.last_base = fsm.idle_pose(tick)
	a.apply_pose(LuminaActorFSM.blend(fsm.last_base, fsm.overlay, fsm.overlay_weight),
		fsm.uses_generated() and _plant_guard(fsm))
	a.ground_feet({}, false)
	_walk_back(a, fsm, tick)
	a.update_smear(fsm.smear)


## Stop any active choreography playback and clear active VFX/trails/spec so subsequent
## step_tick() calls do not emit stale signals from a prior or failed play_choreography().
## `glide`: ticks in which the camera goes home from the last shot. Without it, it is home at once.
func stop_choreography(glide := 0) -> void:
	_glide_from = camera_rig.current.duplicate() if glide > 0 and camera_rig != null and spec != null else {}
	_glide_ticks = glide
	_snapshot_ko(_play_opts.get("preserve_ko", false))
	_advance_idle_origin()
	spec = null
	if player != null:
		player.set_spec(null)
	_focus_slots.clear()
	if camera_rig != null:
		camera_rig.clear_focus()
		camera_rig.set_entries([])
	_slot_roles.clear()
	_move_reach.clear()
	_pursuits.clear()
	_interrupt_windows.clear()
	_original_tracks.clear()
	if not _built:
		return
	var walking := {}                                       # who is still on the way back to their place goes on while the camera goes home
	for slot in _struck:
		var way: Dictionary = _struck[slot]
		if glide > 0 and way.has("since") and _tick - int(way.since) < way.steps * way.long:
			way.since -= _tick
			walking[slot] = way
	_restart()
	_struck = walking
	if glide <= 0:                                          # broken off, not brought to its end: no blade is left hot
		for a: LuminaActor in actors.values():
			if a.blade_heat != Vector2.ZERO:
				a.set_blade_heat(Vector2.ZERO)


## Play a choreography (a YAML/JSON path or an already-parsed Dictionary).
## opts: caster / target slot overrides, weapon_bundle_dir (explicit weapon), weapons_root (folder
## of compiled weapons; the choreography's caster_weapon id is looked up there), bystanders ("gone": everyone but the two fades out
## for the play, "aside": only who stands before them, "stay": nobody, the default), reaches (slots the skill takes effect on when
## that is more than the target, a struck team or healed allies: a vfx entry with `each: true` shows on all of them, and they stay in the picture).
func play_choreography(path_or_dict: Variant, opts := {}) -> bool:
	_build()
	var s: LuminaChoreographySpec
	if path_or_dict is Dictionary:
		s = LuminaChoreographySpec.from_dict(path_or_dict, "<dict>")
	else:
		s = LuminaChoreographySpec.load_file(str(path_or_dict))
	if not s.is_valid():
		for e in s.errors:
			push_error("LuminaStage: " + e)
		stop_choreography()
		return false
	if bool(opts.get("strict_clip_bounds", false)) and not s.warnings.is_empty():
		for w in s.warnings:
			push_error("LuminaStage (strict_clip_bounds): " + w)
		stop_choreography()
		return false
	var caster := str(opts.get("caster", s.caster_slot))
	var target := str(opts.get("target", s.target_slot))
	for slot in [caster, target]:
		if not actors.has(slot):
			push_error("LuminaStage: choreography '%s' needs an actor in slot %s" % [s.id, slot])
			stop_choreography()
			return false
	var prior_roles := _roles
	_roles = {"caster": caster, "target": target}
	if not _expand_moves(s, opts):
		_roles = prior_roles
		stop_choreography()
		return false
	var required: Array = s.return_home.get("actors", []).duplicate()
	for entry in s.track("events"):
		if entry.get("type") == "sfx_loop":
			required.append(entry.get("actor", "caster"))
		if entry.get("type") == "hit_frame":
			required.append_array(entry.get("target_slots", []))
			required.append(entry.get("source", "caster"))
			if entry.has("target"):
				required.append(entry.target)
	for ref in required:
		if not actors.has(_slot_for(str(ref))):
			push_error("Missing battle participant " + str(ref))
			_roles = prior_roles
			stop_choreography()
			return false
	if opts.has("motions_root"):
		player.motions_root = str(opts["motions_root"])
	elif DirAccess.dir_exists_absolute("res://samples/compiled/motions"):
		player.motions_root = "res://samples/compiled/motions"
	else:
		player.motions_root = ""
	player.set_spec(s)
	if not player.missing_clips.is_empty():
		push_error("LuminaStage: choreography '%s' missing %d motion clip(s): %s" % [s.id, player.missing_clips.size(), ", ".join(player.missing_clips)])
		_roles = prior_roles
		stop_choreography()
		return false
	var ca: LuminaActor = actors[caster]
	var wdir := str(opts.get("weapon_bundle_dir", ""))
	if wdir == "" and s.caster_weapon != "" and ca.get_weapon_id() != s.caster_weapon and opts.has("weapons_root"):
		wdir = str(opts["weapons_root"]).path_join(s.caster_weapon)
	if wdir != "" and not equip_weapon(StringName(caster), wdir):
		_roles = prior_roles
		stop_choreography()
		return false
	# what every actor holds when the play starts: a weapon track's `weapon:` switch is relative to
	# this, so seeking back before the first switch restores it (seek-deterministic swaps)
	_play_weapons = {}
	for slot_name in actors:
		var act: LuminaActor = actors[slot_name]
		_play_weapons[slot_name] = act.weapon_dir if act.weapon != null else ""
	if opts.has("weapons_root"):
		_weapons_root = str(opts["weapons_root"])
	elif DirAccess.dir_exists_absolute("res://samples/compiled/weapons"):
		_weapons_root = "res://samples/compiled/weapons"
	else:
		_weapons_root = ""
	# A choreography may declare the formation it was authored against (e.g.
	# `formation: diamond_4v4`); the stage re-seats itself so the plate always matches
	# the YAML. Optional; without it nothing changes.
	if s.formation != "" and _preset_name != s.formation:
		set_formation_preset(s.formation)
	# a play's `styles` set each fighter's style, which its generated idle and reactions follow too
	var play_styles: Dictionary = opts.get("styles", {})
	for slot_name in play_styles:
		if actors.has(slot_name):
			(actors[slot_name] as LuminaActor).style = str(play_styles[slot_name])
	_advance_idle_origin()
	end_presentation()
	spec = s
	_snapshot_ko(opts.get("preserve_ko", false))
	_play_opts = opts.duplicate()
	player.pose_fps_cap = int(LuminaMaterialFactory.STYLE_PRESETS[style_preset]["pose_fps_cap"])
	camera_rig.set_entries(spec.track("camera"))
	_restart()
	# Active-turn camera focus — presets with `focus_on_play` smoothly pan & zoom toward
	# the active fighters (the approach actor + its target when the choreography dashes, else the
	# caster + target roles) for the skill and glide back to neutral when it completes.
	if bool(_preset.get("focus_on_play", false)):
		var focus_a := caster
		var focus_b := target
		if not s.approach.is_empty():
			var a_raw := str(s.approach.get("actor", "caster"))
			if actors.has(_slot_for(a_raw)):
				focus_a = _slot_for(a_raw)
			var t_raw := str(s.approach.get("toward", "target"))
			if actors.has(_slot_for(t_raw)):
				focus_b = _slot_for(t_raw)
		_focus_slots = [focus_a, focus_b]
		_focus_zoom = float(opts.get("focus_zoom", 0.14))
		_focus_hold = int(opts.get("focus_hold_ticks", s.duration_ticks))
		camera_rig.focus_slots(_focus_slots, _focus_zoom, _focus_hold)
	else:
		_focus_slots.clear()
		camera_rig.clear_focus()
	# Map every actor the choreography references (roles + formation slots) to its slot
	_slot_roles.clear()
	for raw in player.actor_ids():
		var sl := _slot_for(raw)
		if sl != "":
			_slot_roles[sl] = raw
	# Auto-approach — dash from the home formation slot to strike distance before the
	# skill. Driven by the spec's optional `approach:` block or the host's `auto_approach` opt;
	# optional; without it nothing changes.
	if not s.approach.is_empty() or bool(opts.get("auto_approach", false)):
		_start_approach(s.approach)
	_process_tick(0)
	return true


func step_tick(ticks := 1) -> void:
	for _i in ticks:
		_tick += 1
		_process_tick(_tick)


## Jump to tick `t` by replaying silently from 0 (springs, VFX and faces come out exactly as if
## played). No signals are emitted for the skipped or the landing ticks. `t` is clamped to
## `0 .. duration_ticks + max_seek_ticks` (default 3600 extra ticks) so a huge host tick cannot
## replay forever.
func seek_tick(t: int) -> void:
	if spec == null:
		return
	t = clampi(t, 0, spec.duration_ticks + max_seek_ticks)
	_restart()
	# Re-arm the approach dash so a seeked run reproduces the played run exactly —
	# _restart() resets every FSM to idle, and the dash is a pure function of the formation origins.
	if not spec.approach.is_empty():
		_start_approach(spec.approach)
	# Re-arm the active-turn focus ramp. The played run clears the focus slots once the
	# glide-back finishes, so a replay must restore the same slots/hold before tick 0.
	if not _focus_slots.is_empty():
		camera_rig.focus_slots(_focus_slots, _focus_zoom, _focus_hold)
	_silent = true
	for i in t + 1:
		_tick = i
		_process_tick(i)
	_silent = false


func get_tick() -> int:
	return _tick


## The hits of the skill that is playing, in order: [{hit_index, tick, attack, share}, ...]. `share` is the part of one attack's damage that this hit
## deals; hits of a second attack (one that only sometimes follows) carry `attack: 2` and have a whole of their own. A skill that says nothing
## spreads one attack evenly. Lumina does no damage itself: on `hit_frame` the host looks up the `hit_index` here and multiplies.
func get_hits() -> Array:
	if spec == null:
		return []
	var out := []
	for e in spec.track("events"):
		if str(e.get("type")) == "hit_frame":
			out.append({"hit_index": int(e.get("hit_index", 1)), "tick": int(e["t"]), "attack": int(e.get("attack", 1)), "share": float(e.get("share", -1.0))})
	for h in out:
		if h["share"] < 0.0:
			h["share"] = 1.0 / float(out.filter(func(o): return o["attack"] == h["attack"]).size())
	return out


func get_duration_ticks() -> int:
	return spec.duration_ticks if spec != null else 0


func set_paused(p: bool) -> void:
	paused = p


func is_completed() -> bool:
	return _completed


func set_free_camera(on: bool) -> void:
	free_camera = on
	if on:
		clear_character_camera()
	_update_camera(_tick)


## Character focus camera mode: slowly orbit the actor in `slot` (any spawned formation slot,
## e.g. left_0..left_3 / right_0..right_3) at varying pitch angles. `opts` overrides the defaults
## in LuminaCameraRig.CHARACTER_CAMERA_DEFAULTS: orbit_speed_deg_per_sec, direction, yaw_start_deg,
## pitch_min_deg, pitch_max_deg, pitch_period_ticks, pitch_phase_deg, distance, height, fov,
## roll_deg, z_flatten, blend_ticks. The mode persists until clear_character_camera() or
## set_free_camera(true); it overrides the choreography camera while active. Returns false when
## no actor is spawned in `slot`.
func set_character_camera(slot: StringName, opts := {}) -> bool:
	_build()
	var key := str(slot)
	if not actors.has(key):
		push_error("LuminaStage: no actor in slot " + key)
		return false
	var was_active := character_camera
	free_camera = false
	character_camera = true
	character_camera_slot = key
	_character_camera_opts = opts.duplicate()
	if not was_active:
		_reset_character_visibility()
	elif _occluder_opacity.has(key):                  # it may have been faded for standing before the one looked at until now
		_occluder_opacity.erase(key)
		(actors[key] as LuminaActor).set_actor_opacity(1.0)
	camera_rig.set_character_camera(key, _character_camera_opts, _tick)
	_apply_character_backdrop()
	_update_camera(_tick)
	return true


## Leave character focus mode and return to the choreography camera immediately.
func clear_character_camera() -> void:
	character_camera = false
	character_camera_slot = ""
	_character_camera_opts.clear()
	if camera_rig != null:
		camera_rig.clear_character_camera()
	_restore_character_backdrop()
	_reset_character_visibility()
	_update_camera(_tick)


## Debug orbit for the free camera (the Director feeds mouse input here).
func free_camera_orbit(d_yaw: float, d_pitch: float, d_zoom: float) -> void:
	_free_orbit.x += d_yaw
	_free_orbit.y = clampf(_free_orbit.y + d_pitch, -60.0, 80.0)
	_free_orbit.z = clampf(_free_orbit.z * (1.0 + d_zoom), 1.0, 30.0)
	_update_camera(_tick)


func set_style_preset(preset: String) -> void:
	if not LuminaMaterialFactory.STYLE_PRESETS.has(preset):
		push_error("LuminaStage: unknown style preset " + preset)
		return
	style_preset = preset
	for a in actors.values():
		(a as LuminaActor).set_style_preset(preset)
	if contour != null:
		contour.apply_preset(str(LuminaMaterialFactory.STYLE_PRESETS[preset]["contour"]))
	player.pose_fps_cap = int(LuminaMaterialFactory.STYLE_PRESETS[preset]["pose_fps_cap"])
	if spec != null:
		seek_tick(_tick)


func set_debug_view(mode: int) -> void:
	debug_view = clampi(mode, 0, 3)
	for a in actors.values():
		(a as LuminaActor).set_debug_view(debug_view)


## Freeze spring bones (and add a micro shake) for `ticks`; empty `slots` = every actor.
func trigger_hitstop(ticks: int, slots := []) -> void:
	var list: Array = slots if not slots.is_empty() else actors.keys()
	for s in list:
		_hitstop[str(s)] = maxi(int(_hitstop.get(str(s), 0)), ticks)
	camera_rig.add_shake(_tick, 0.006, ticks + 2, 42.0)


func add_wind_impulse(wind: Vector3) -> void:
	_wind += wind


func _snapshot_ko(preserve: bool) -> void:
	_initial_ko.clear()
	if preserve:
		for key in fsms:
			if fsms[key].state == &"ko":
				_initial_ko[key] = fsms[key].offset


func _restart() -> void:
	if not _original_tracks.is_empty():
		spec.tracks = _original_tracks.duplicate()
		_original_tracks.clear()
		player.set_spec(spec)
		camera_rig.set_entries(spec.track("camera"))
	_audio_loops.clear()
	for n in _vfx:
		if is_instance_valid(n):
			n.queue_free()
	_vfx.clear()
	_loosened.clear()
	for c in _cutins:
		if is_instance_valid(c):
			c.queue_free()
	_cutins.clear()
	for k in _trails.keys():
		_kill_trail(k)
	_hitstop.clear()
	screen_fx.clear()
	camera_rig.clear_shakes()
	camera_rig.reset_focus_ramp()
	trace.clear()
	_last_pose_root.clear()
	_home_steps = {}
	_struck.clear()
	_completed = false
	_tick = 0
	_wind = Vector3.ZERO
	_return_started = false
	_approached.clear()
	_cancelled_at.clear()
	_air_lift.clear()
	for move in _pursuits:
		move.height = 0.0
	for f in fsms.values():
		(f as LuminaActorFSM).reset()
	for key in _initial_ko:
		fsms[key].hold_ko(_initial_ko[key])
	hero_light.clear_override()
	hero_light.reset_follow()
	_reset_character_visibility()
	for a in actors.values():
		(a as LuminaActor).reset_secondary()
		(a as LuminaActor).reset_motion()


func _physics_process(_delta: float) -> void:
	if not auto_step or paused or not _built:
		return
	_acc += playback_speed
	while _acc >= 1.0:
		_acc -= 1.0
		_unseen = _acc >= 1.0
		step_tick(1)
	_unseen = false


# ------------------------------------------------------------------------------- tick pipeline

func _role_actor(role: String) -> LuminaActor:
	return actors.get(str(_roles.get(role, "")))


## Opt-in per-phase tick timing for profiling (see get_perf_stats). Off by default: one check per phase.
var perf_enabled := false
var _perf := {}
var _perf_ticks := 0


func _pt(key: String, t0: int) -> int:
	var now := Time.get_ticks_usec()
	_perf[key] = int(_perf.get(key, 0)) + now - t0
	return now


## Mean milliseconds per tick of each tick phase since the last call (actor rig phases summed over
## every actor), then resets. Empty while perf_enabled is off.
func get_perf_stats() -> Dictionary:
	var out := {}
	var n := maxi(1, _perf_ticks)
	for k in _perf:
		out[k] = float(_perf[k]) / 1000.0 / n
	for key in actors:
		var a: LuminaActor = actors[key]
		if a.perf != null:
			for k in a.perf:
				out[k] = float(out.get(k, 0.0)) + float(a.perf[k]) / 1000.0 / n
			a.perf.clear()
	out["ticks"] = _perf_ticks
	_perf.clear()
	_perf_ticks = 0
	return out


## Whether the skill on the stage moves this slot from its own keys.
func _drives(slot_name: String) -> bool:
	return spec != null and player.actor_ids().any(func(raw): return _slot_for(raw) == slot_name)


func _process_tick(t: int) -> void:
	var t0 := Time.get_ticks_usec() if perf_enabled else 0
	if perf_enabled:
		_perf_ticks += 1
		for key in actors:
			var pa: LuminaActor = actors[key]
			if pa.perf == null:
				pa.perf = {}
	_step_walk()
	if spec != null:
		_step_pursuits(t)
	_step_fsms(t)
	if perf_enabled:
		t0 = _pt("fsms", t0)
	if spec != null:
		for e in player.entries_at("timing", t):
			if int(e.get("hitstop_ticks", 0)) > 0:
				trigger_hitstop(int(e["hitstop_ticks"]))
		var st := player.sample_tick(t)
		# Every actor the choreography references — the caster/target roles (one against one, byte-for-
		# byte legacy behaviour) plus any formation slots a 4v4 choreography drives directly — is
		# posed from its own keys with the actor FSM's dash offset / reaction overlay on top.
		var driven := {}
		for raw in player.actor_ids():
			var slot_name := _slot_for(raw)
			if slot_name == "" or not actors.has(slot_name) or driven.has(slot_name):
				continue
			driven[slot_name] = true
			var a: LuminaActor = actors[slot_name]
			var fsm: LuminaActorFSM = fsms[slot_name]
			# Once the blend reaches the sampled standing idle, continue that same
			# sample clock and foot frame. Ordinary recovery would restore the last
			# clip root and discard the idle's opening angle on the very next tick.
			var planted_idle := spec.settle_planted and fsm.idle_after_action and t >= spec.duration_ticks
			if raw == "caster" and (planted_idle or (spec.settle_exact and t >= spec.settle_from)) and fsm.standing_idle() != null and fsm.overlay_weight <= 0.0:
				if spec.settle_exact and t == spec.settle_from:
					fsm.restart_idle(t)
				a.set_recolor(spec.recolor)
				_pose_waiting(a, fsm, t)
				a.set_weapon_state(_held_waiting(player.sticky_state("weapon", raw, t), fsm))
				continue
			var cp := _compose_pose(a, raw, st)
			var bones: Dictionary = cp["bones"]
			if fsm.recovery_start >= 0 and cp.clip_start > fsm.recovery_start:
				fsm.recovery_start = -1
			if fsm.idle_after_action and t > spec.duration_ticks and fsm.recovery_start < 0:
				fsm.begin_recovery(spec.duration_ticks)
			var recovering := fsm.recovery_start >= 0
			var stepping := false
			if recovering or not cp.authored:
				bones = fsm.recovering_pose(t) if recovering else fsm.idle_pose(t)
				cp.full_rotation = fsm.uses_generated()
				cp.has_clip = false
				cp.contacts = {}
			elif raw == "caster" and spec.settle_from > 0 and t >= spec.settle_from and fsm.idle_after_action and fsm.uses_generated():
				if not bool(cp["full_rotation"]):              # as it was shown until now: the idle keeps its arms' twist, this clip did not
					bones = bones.duplicate()
					for arm in ["leftUpperArm", "rightUpperArm"]:
						if bones.has(arm):
							bones[arm] = LuminaActor.swing_part(bones[arm], Vector3.RIGHT if arm == "leftUpperArm" else Vector3.LEFT)
					cp.full_rotation = true
				bones = fsm.settling_pose(t, bones, spec.settle_from, spec.duration_ticks)
				if spec.settle_planted and fsm.overlay_weight <= 0.0 and fsm.standing_idle() != null and not cp.feet.is_empty():
					_blend_standing_contact(a, fsm, cp, t)
				elif t < spec.duration_ticks:
					if t <= spec.settle_from or _home_steps.is_empty():
						_home_steps = {"to": _waiting_feet(a, fsm)}
					stepping = true
			fsm.last_base = bones
			bones = LuminaActorFSM.blend(bones, fsm.overlay, fsm.overlay_weight)
			if fsm.state in [&"ko", &"knockdown"]:              # the fall has its own way down; what the last clip lowered is not added to it
				cp["root"] = (cp["root"] as Vector3).lerp(cp["pose_root"], fsm.overlay_weight)
			# Whoever is only struck waits as they did before the skill, and turns to it as far as the blow shakes them.
			var waits: bool = raw != "caster" and not cp.has_clip and (recovering or not cp.authored) and fsm.state in [&"idle", &"hit_light", &"hit_heavy"]
			var stands := waits and fsm.standing_idle(true) != null
			if waits:
				var turned := fsm.overlay_weight if stands else smoothstep(0.0, 12.0, t) * smoothstep(0.0, 14.0, spec.duration_ticks - t)
				cp.open = lerpf(_waits_open(a, fsm), cp.open, turned)
			_place_in_formation(a, cp["root"], cp["open"], fsm.offset, cp["turn"])
			a.set_recolor(spec.recolor if raw == "caster" else {})
			a.set_burn(cp["burn"])
			a.swing_only_upper_arms = not bool(cp["full_rotation"])
			if absf(float(cp.get("tilt", 0.0))) > 0.01:         # the whole body tipped forward about its hips: a dive follows its path
				bones = bones.duplicate()
				bones["hips"] = Quaternion(Vector3.RIGHT, deg_to_rad(float(cp["tilt"]))) * (bones.get("hips", Quaternion.IDENTITY) as Quaternion)
			var heads := player.face_value_at(raw, "turn_head", 0.0, st)
			stands = stands and _pose_standing(a, fsm, t)
			if not stands:
				a.apply_pose(bones, not cp.authored and not recovering and cp.full_rotation and _plant_guard(fsm))
			if heads > 0.0:
				a.turn_head_to(_look_target(a), heads)
			var watching := player.face_value_at(raw, "watch", 0.0, st)
			if watching > 0.0:
				a.watch(_look_target(a), watching)
			var additive_root_moving: bool = _last_pose_root.has(raw) and (_last_pose_root[raw] as Vector3).distance_to(cp["pose_root"]) > 0.01
			_last_pose_root[raw] = cp["pose_root"]
			if not stands:
				_stand(a, cp, raw, t)
				a.ground_feet(cp["contacts"] if (cp.get("feet", {}) as Dictionary).is_empty() else {}, bool(cp["has_clip"]) and not additive_root_moving and not cp.airborne)
			if stepping:
				_step_home(a, t)
			_walk_back(a, fsm, t, cp.authored and not recovering)
			a.keep_hands_up()
			a.update_smear(maxf(float(cp["smear"]), fsm.smear))
			_sync_weapon(raw, a, t)
			var ws := player.sticky_state("weapon", raw, t)
			if not ws.is_empty():
				ws = _carried(ws, cp, raw, t)
				a.set_weapon_state(ws)
				var hot := player.blade_heat_at(raw, st)
				if not hot.is_empty() and not hot.cooling:
					a.set_blade_heat(hot["heat"], hot["heat_reach"], t / 60.0)
				_update_trail(raw, a, not recovering and bool(ws.get("blade_trail", false)))
			a.set_eye_glow(player.face_value_at(raw, "eye_glow", 1.0, st))
			a.set_face_shade(player.face_value_at(raw, "shade", 0.0, st))
			for fe in player.entries_at("face", t):
				if str(fe.get("actor")) == raw and fe.has("expression"):
					a.face.set_state(fe, spec.faces)
		for slot_name in actors:
			if not driven.has(slot_name) and not _at_rest(slot_name) and not _unseen:
				_pose_waiting(actors[slot_name], fsms[slot_name], t)
		# All actors now have a pose at this tick, including moving targets.
		for raw in player.actor_ids():
			var slot := _slot_for(raw)
			if actors.has(slot) and fsms[slot].recovery_start < 0:
				_aim_blade(actors[slot], raw, st)
	else:
		if ambient != null:
			ambient.advance(actors, fsms)
		for slot_name in actors:
			if not _unseen:
				_pose_waiting(actors[slot_name], fsms[slot_name], t)
	if perf_enabled:
		t0 = _pt("pose_and_feet", t0)
	for key in actors:
		var a: LuminaActor = actors[key]
		a.cool_blade()
		if _at_rest(key) or (_unseen and not _drives(key)):
			continue
		a.update_rig(t, int(_hitstop.get(key, 0)) > 0, _look_target(a), _wind)
	if perf_enabled:
		t0 = _pt("rig_total", t0)
	if spec == null and ambient != null:
		ambient.follow_props(actors)
	_update_camera(t)
	if _env != null:
		_update_contact_shadows()
	_update_lighting(t)
	if perf_enabled:
		t0 = _pt("shadows_camera_light", t0)
	if spec != null:
		_spawn_vfx(t)
		_spawn_cutins(t)
		_spawn_projectiles(t)
		_spawn_aoe_sigils(t)
		_sample_ribbons(t)
	screen_fx.step_to(t)
	_update_impact()
	_drive_effect_clock(t)
	for key in _status_nodes:
		_position_status_nodes(key)
	_step_vfx()
	if perf_enabled:
		t0 = _pt("vfx", t0)
	if spec != null:
		for i in range(_audio_loops.size()-1, -1, -1):
			if t >= _audio_loops[i].end_tick:
				_audio_loops.remove_at(i)
		_fire_events(t)
		if t == spec.duration_ticks and not _completed:
			# Crisp leap back to the home formation slot after the skill — driven by the
			# spec's optional `return:` block or the host's `auto_return` opt (absent from every
			# 1v1 YAML, so existing choreographies are untouched)
			if not s_return_block().is_empty() or bool(_play_opts.get("auto_return", false)):
				_start_auto_return()
			_audio_loops.clear()
			_completed = true
			_emit("action_completed", [StringName(spec.id), StringName(str(_roles["caster"]))], t)
	for key in _hitstop.keys():
		_hitstop[key] = int(_hitstop[key]) - 1
		if int(_hitstop[key]) <= 0:
			_hitstop.erase(key)
	_wind *= 0.9
	if not _silent:
		tick_advanced.emit(t)


func s_return_block() -> Dictionary:
	return spec.return_home if spec != null else {}


## Resolve a raw choreography actor reference ("caster" / "target" role, or a formation slot) to
## the slot string it maps to in this stage, or "" when nothing is spawned there.
func _slot_for(raw: String) -> String:
	if raw == "":
		return ""
	if _roles.has(raw):
		return str(_roles[raw])
	return raw if actors.has(raw) else ""


## The actor a raw choreography reference maps to, or null.
func _actor_for(raw: String) -> LuminaActor:
	var sl := _slot_for(raw)
	return actors.get(sl) if sl != "" else null


## Advance every per-actor combat FSM one deterministic tick and drain its fx requests
## (dash afterimages, dash dust, guard sparks) into stage VFX.
func _step_fsms(t: int) -> void:
	for slot_name in fsms:
		var fsm: LuminaActorFSM = fsms[slot_name]
		fsm.step(t)
		if fsm.fx_requests.is_empty():
			continue
		var a: LuminaActor = actors.get(slot_name)
		for req in fsm.fx_requests:
			_spawn_fsm_fx(slot_name, a, req)
		fsm.fx_requests.clear()


func _spawn_fsm_fx(slot_name: String, a: LuminaActor, req: Dictionary) -> void:
	match str(req.get("kind")):
		"afterimage":
			if a == null:
				return
			# a one-shot afterimage: exactly one ghost, spawned at the actor's current (dash) pose
			var ai := LuminaAfterimage.new()
			ai.name = "FSM_Afterimage_%s" % slot_name
			_vfx_root.add_child(ai)
			ai.setup(a, {"interval": 1, "duration": 1, "ghost_life": int(req.get("life",8))})
			_vfx.append(ai)
		"dust":
			var sp := LuminaHitSpark.new()
			sp.name = "FSM_Dust_%s" % slot_name
			_vfx_root.add_child(sp)
			var pos: Vector3 = req.get("pos", Vector3.ZERO)
			pos.y = 0.05
			sp.setup({"style": "dust", "scale": 0.9}, pos, camera, LuminaTypes.stable_hash("%s|dust|%s" % [spec.id if spec != null else "", slot_name]))
			_vfx.append(sp)
		"guard_spark":
			var gp := LuminaHitSpark.new()
			gp.name = "FSM_GuardSpark_%s" % slot_name
			_vfx_root.add_child(gp)
			var gpos: Vector3 = req.get("pos", Vector3.ZERO)
			gp.setup({"style": "ring", "scale": 0.8, "color": [0.85, 0.92, 1.0, 1.0]}, gpos, camera, LuminaTypes.stable_hash("%s|guard|%s" % [spec.id if spec != null else "", slot_name]))
			_vfx.append(gp)


## Resolve simultaneous hits before cancelling later cues from the interrupted move.
func _interrupted(entry: Dictionary, t: int) -> bool:
	return int(_cancelled_at.get(entry.get("_window", -1), t)) < t


func _interrupt(slot: String, reaction: StringName) -> void:
	if reaction not in [&"hit_light", &"hit_heavy", &"knockdown", &"ko"]:
		return
	_stop_actor_loops(slot)
	for i in _interrupt_windows.size():
		var window := _interrupt_windows[i]
		if window.direct and window.actor == slot and _tick >= window.start and _tick <= window.end and not _cancelled_at.has(i):
			_cancelled_at[i] = _tick
			fsms[slot].begin_recovery(_tick, true)
			_cancel_pending_children(i)


## Only cancel moves that have not started. Entries are ordered parent before child.
func _cancel_pending_children(parent: int) -> void:
	var dropped := {}
	for i in range(parent + 1, _interrupt_windows.size()):
		var child := _interrupt_windows[i]
		if child.start > _tick and (child.parent == parent or dropped.has(child.parent)):
			dropped[i] = true
			_cancelled_at[i] = _tick
	if dropped.is_empty():
		return
	if _original_tracks.is_empty():
		_original_tracks = spec.tracks.duplicate()
	for track in spec.tracks:
		spec.tracks[track] = spec.tracks[track].filter(func(e): return not dropped.has(e.get("_window",-1)))
	player.set_spec(spec)
	camera_rig.set_entries(spec.track("camera"))


## Follow the last simulated target root until the strike. Read every destination
## before stepping any FSM, so a second attacker cannot depend on actor iteration order.
func _step_pursuits(t: int) -> void:
	_air_lift.clear()
	for move in _pursuits:
		if t <= move.t or t > move.end_tick or int(_cancelled_at.get(move._window, move.t)) < move.t:
			continue
		var apex := mini(int(move.contact_tick), int(_cancelled_at.get(move._window, move.contact_tick)))
		if t > apex:
			if move.intercept:
				_air_lift[move.actor] = move.height * (1.0 - smoothstep(apex, move.end_tick, t))
			continue
		var target: LuminaActor = actors.get(move.target)
		var fsm: LuminaActorFSM = fsms.get(move.actor)
		if target == null or fsm == null or fsm.state == &"ko":
			continue
		if move.intercept:
			# A hovering rig carries floor clearance in its model transform.
			var plan: Dictionary = target.rig.get("body_plan", {})
			var clearance := 0.0
			if plan.has("rest_height"):
				clearance = float(plan.get("hover_height", 0)) * target.scale_factor() / maxf(float(target.rig.scale), .0001)
			var elevation := target.global_position.y - _formation_origin(move.target).y + clearance
			move.height = maxf(0.0, elevation) * smoothstep(move.t, move.contact_tick, t)
			_air_lift[move.actor] = move.height
		var to := target.global_position - _formation_origin(move.actor)
		to.y = 0
		to.x -= LuminaTypes.slot_side(move.actor) * float(move.gap)
		if t == move.t + 1:
			fsm.set_state(&"dash_to_target", {"duration": move.contact_tick - move.t,
				"to": to, "arc": 0.0, "dust": false, "afterimage": false})
			if not _approached.has(move.actor):
				_approached.append(move.actor)
		else:
			fsm.retarget_dash(to)


## Dash from the home formation slot to strike distance in front of the enemy. `block` is
## the spec's optional `approach:` dictionary ({actor, ticks, arc, gap, afterimage, dust, spark});
## an empty block with auto_approach still dashes the caster at the default distance.
func _start_approach(block: Dictionary) -> void:
	var raw := str(block.get("actor", "caster"))
	var slot_name := _slot_for(raw)
	if slot_name == "" or not fsms.has(slot_name):
		push_error("LuminaStage: approach actor '%s' is not on the stage" % raw)
		return
	if fsms[slot_name].state == &"ko":
		return
	var gap := 1.2
	if str(block.get("gap", "")) == "move":
		# stop where the fighter's first move lands its contact on the target
		gap = float(_move_reach.get(slot_name, 1.2))
		if block.has("clearance_slot"):
			var item: Dictionary = actors[slot_name].get_attachment(StringName(block.clearance_slot))
			if not item.is_empty() and not item.hidden:
				gap += float(item.get("reach_extension_m", 0.0))
	elif block.has("gap"):
		gap = float(block["gap"])
	var home := _formation_origin(slot_name)
	# Deterministic: the dash offset is a pure function of the two formation origins (never the live
	# actor positions, which hit reactions displace), so seek_tick() reproduces the run-A approach
	# byte-for-byte after _restart() has reset every FSM to idle.
	var t_raw := str(block.get("toward", "target"))
	var t_slot := _slot_for(t_raw)
	var to := Vector3.ZERO
	if t_slot != "" and actors.has(t_slot):
		var tgt_pos := _formation_origin(t_slot)
		var dir := home - tgt_pos
		dir.y = 0.0
		if dir.length_squared() > 1e-6:
			dir = dir.normalized()
			to = (tgt_pos + dir * gap) - home
	var ok: bool = fsms[slot_name].set_state(&"dash_to_target", {
		"to": to,
		"duration": int(block.get("ticks", 14)),
		"arc": float(block.get("arc", 0.18)),
		"afterimage": bool(block.get("afterimage", true)),
		"dust": bool(block.get("dust", true))})
	if ok and not _approached.has(slot_name):
		_approached.append(slot_name)


## Generated moves (the `moves` track) become what the rest of the stage already plays: each entry
## turns into the fighter's own clip for that move in its style (`<bundle>/moves/<move>__<style>`,
## made by `lumina-compile generate-moves`) and, when it has a `hit`, a hit_frame event on the exact
## tick of the move's contact. `align: contact` makes `t` the contact tick instead of the start.
func _move_marker_tick(start_tick: int, eff_dur: int, from_n: float, to_n: float, markers: Dictionary, at: Variant) -> int:
	if at is int or at is float:
		return start_tick + int(at)
	var key := str(at)
	if key == "start":
		return start_tick
	if key == "end":
		return start_tick + eff_dur
	var norm := float(markers.get(key, markers.get("contact", 0.5)))
	var span := maxf(to_n - from_n, 1e-6)
	var clamped := clampf(norm, from_n, to_n)
	return start_tick + roundi(((clamped - from_n) / span) * float(eff_dur))


func _expand_moves(s: LuminaChoreographySpec, opts: Dictionary) -> bool:
	_move_reach.clear()
	_pursuits.clear()
	_interrupt_windows.clear()
	_original_tracks.clear()
	var moves := s.track("moves")
	if moves.is_empty():
		return true
	var clips := s.track("clips").duplicate()
	var events := s.track("events").duplicate()
	var timing := s.track("timing").duplicate()
	var weapon_tr := s.track("weapon").duplicate()
	var face_tr := s.track("face").duplicate()
	var cam_tr := s.track("camera").duplicate()
	var keyed := []
	var extra := []        # [track, entry] from the moves' effects
	var lib := {}
	var styles: Dictionary = opts.get("styles", {})
	var limits = opts.get("jump_pose_limits", {})
	if not limits is Dictionary:
		push_error("LuminaStage: jump_pose_limits must map slots to strengths")
		return false
	for slot in limits:
		var limit = limits[slot]
		if not ((limit is int or limit is float) and is_finite(float(limit)) and limit >= 0 and limit <= 1):
			push_error("LuminaStage: jump_pose_limits values must be in [0,1]")
			return false
	var last_stage_by_slot := {}
	var stage_by_id := {}
	for e in moves:
		var raw := str(e.get("actor", "caster"))
		var slot_name := _slot_for(raw)
		if slot_name == "" or not actors.has(slot_name):
			push_error("LuminaStage: move '%s' needs an actor in %s" % [e.get("move"), raw])
			return false
		var a: LuminaActor = actors[slot_name]
		var style := str(e.get("style", styles.get(slot_name, a.style)))
		var path := a.bundle_dir.path_join("moves/%s__%s.lumina_motion.json" % [e.get("move"), style])
		var clip := LuminaMotionClip.load_clip(path)
		if clip == null:
			push_error("LuminaStage: %s has no '%s' move in style '%s' (generate it into %s)" % [slot_name, e.get("move"), style, a.bundle_dir.path_join("moves")])
			return false
		var raw_dur := maxi(1, roundi(clip.duration_ticks()))
		var from_n := clampf(float(e.get("from", 0.0)), 0.0, 1.0)
		var to_n := clampf(float(e.get("to", 1.0)), 0.0, 1.0)
		if from_n >= to_n:
			push_error("LuminaStage: move '%s' has invalid trim from=%.2f >= to=%.2f" % [e.get("move"), from_n, to_n])
			return false
		var dur := maxi(1, roundi(float(raw_dur) * (to_n - from_n)))
		var contact := _move_marker_tick(0, dur, from_n, to_n, clip.markers, "contact")
		var start := 0
		var parent := -1
		if e.has("after"):
			var ref := str(e["after"])
			var prior: Variant = last_stage_by_slot.get(slot_name) if ref == "previous" else stage_by_id.get(ref)
			if prior == null:
				push_error("LuminaStage: move '%s' references unknown or out-of-order prior stage '%s'" % [e.get("move"), ref])
				return false
			var pdict: Dictionary = prior
			if e.get("cancel_with_parent", false):
				parent = pdict.window
			var anchor := str(e.get("anchor_marker", "end"))
			if anchor != "start" and anchor != "end" and not (pdict["markers"] as Dictionary).has(anchor):
				push_error("LuminaStage: move '%s' references missing anchor_marker '%s' on stage '%s'" % [e.get("move"), anchor, ref])
				return false
			var gap := int(e.get("gap_ticks", 0))
			start = _move_marker_tick(int(pdict["start"]), int(pdict["dur"]), float(pdict["from"]), float(pdict["to"]), pdict["markers"], anchor) + gap
		else:
			start = int(e["t"]) - (contact if str(e.get("align", "start")) == "contact" else 0)
		if start < 0:
			push_error("LuminaStage: move '%s' would start before tick 0 (start=%d)" % [e.get("move"), start])
			return false
		var clip_entry := {"t": start, "actor": raw, "clip": str(e.get("move")), "clip_path": path, "duration": dur,
			"from": from_n, "to": to_n, "blend_ticks": int(e.get("blend_ticks", 4)),
			"root_motion": bool(e.get("root_motion", true)), "root_scale": float(e.get("root_scale", 1.0))}
		if start + dur > s.duration_ticks:
			var warning := "Move %s ends at %d beyond duration %d" % [e.move,start+dur,s.duration_ticks]
			s.warnings.append(warning)
			if opts.get("strict_clip_bounds",false):
				push_error(warning)
				return false
		for field in ["camera_cues","timing_cues","weapon_cues","face_cues","fx","hits"]:
			for cue in e.get(field, []):
				var marker: Variant = cue.get("at","start")
				if not (marker is int or (marker is String and (marker in ["start","end"] or clip.markers.has(marker)))):
					push_error("Invalid %s marker %s" % [field,marker])
					return false
		clip_entry["contact_tick"] = start + contact
		var window := -1
		if e.get("interruptible", false) or parent >= 0:
			window = _interrupt_windows.size()
			_interrupt_windows.append({"actor": slot_name, "start": start, "end": start + dur,
				"direct": e.get("interruptible", false), "parent":parent})
			clip_entry["_window"] = window
		if e.has("pursue"):
			if e.get("intercept_height", false) and contact >= dur:
				push_error("Air interception requires time to land after contact")
				return false
			var dest := _slot_for(str(e.pursue))
			var distance := float(e.get("pursuit_gap_m", clip.reach_at_contact * a.hip_height()))
			if dest == "" or dest == slot_name or contact <= 0 or not is_finite(distance) or distance <= 0:
				push_error("Pursuit needs another actor, positive reach and time before contact")
				return false
			for prior in _pursuits:
				var stop := start + (dur if e.get("intercept_height", false) else contact)
				var prior_stop := int(prior.end_tick if prior.intercept else prior.contact_tick)
				if prior.actor == slot_name and prior.t < stop and start < prior_stop:
					push_error("Overlapping pursuits for " + slot_name)
					return false
			_pursuits.append({"actor": slot_name, "target": dest, "gap": distance,
				"t": start, "contact_tick": start + contact, "end_tick": start + dur,
				"intercept": e.get("intercept_height", false), "height": 0.0, "_window": window})
		clip_entry["jump_height"] = float(e.get("jump_height", 0.0))
		clip_entry["jump_pose"] = minf(float(e.get("jump_pose", 0.0)), limits.get(slot_name, 1.0))
		clip_entry["aim_blade"] = str(e.get("aim_blade", ""))
		if clip_entry.aim_blade != "" and not actors.has(_slot_for(clip_entry.aim_blade)):
			push_error("Missing blade target: " + clip_entry.aim_blade)
			return false
		clips.append(clip_entry)
		for k in [_move_marker_tick(start, dur, from_n, to_n, clip.markers, "strike"), start + contact]:
			if not keyed.has(k):
				keyed.append(k)
				timing.append({"t": k, "pose_fps": _pose_fps_at(s, k)})
		var hit_list: Array = []
		if e.get("hit") is Dictionary:
			hit_list.append(e["hit"])
		if e.get("hits") is Array:
			for hi in e["hits"]:
				if hi is Dictionary:
					hit_list.append(hi)
		var hit_idx := 1
		for h_raw in hit_list:
			var h: Dictionary = (h_raw as Dictionary).duplicate()
			var h_at: Variant = h.get("at", "contact")
			if h_at is String and h_at != "start" and h_at != "end" and not clip.markers.has(h_at):
				push_error("LuminaStage: move '%s' hit references missing marker '%s'" % [e.get("move"), h_at])
				return false
			h.erase("at")
			h["t"] = _move_marker_tick(start, dur, from_n, to_n, clip.markers, h_at)
			h["type"] = "hit_frame"
			h["_window"] = window
			if e.has("pursue") and not h.has("target") and not h.has("target_slots"):
				h["target"] = e.pursue
			if not h.has("source"):
				h["source"] = raw
			if not h.has("hit_index"):
				h["hit_index"] = hit_idx
			hit_idx += 1
			events.append(h)
		for field in ["weapon","face","timing","camera"]:
			for authored in e.get(field+"_cues",[]):
				var cue: Dictionary = authored.duplicate()
				var marker: Variant = cue.get("at","strike" if field == "weapon" else "contact")
				var cue_tick := _move_marker_tick(start,dur,from_n,to_n,clip.markers,marker)
				cue["t"] = maxi(0, cue_tick + int(cue.get("offset_ticks",0)))
				cue.erase("at")
				cue.erase("offset_ticks")
				cue["_window"] = window
				if field in ["weapon","face"] and not cue.has("actor"):
					cue["actor"] = raw
				match field:
					"weapon": weapon_tr.append(cue)
					"face": face_tr.append(cue)
					"timing": timing.append(cue)
					"camera": cam_tr.append(cue)
		if not _move_reach.has(slot_name):
			_move_reach[slot_name] = clip.reach_at_contact * a.hip_height()
		# effects on the move's own moments: the move file's, then the entry's
		var items: Array = (clip.fx as Array).duplicate(true)
		items.append_array((e.get("fx", []) as Array).duplicate(true))
		for item in items:
			if not item is Dictionary:
				continue
			var at: Variant = item.get("at", "contact")
			var k := _move_marker_tick(start, dur, from_n, to_n, clip.markers, at) - start
			var hit_ref: Dictionary = hit_list[0] if not hit_list.is_empty() else {}
			var tgt := str(item.get("target", hit_ref.get("target", e.get("pursue", "target"))))
			if item.has("fx"):
				if lib.is_empty():
					lib = LuminaFxLibrary.library_for(s.source_path, s.raw)
				var inv := {"t": start + k, "type": "fx", "fx": str(item["fx"]), "caster": raw, "target": tgt,
					"overrides": item.get("overrides", {})}
				var errs := LuminaFxLibrary.validate_invocation(inv, lib, "move '%s' fx" % e.get("move"))
				if not errs.is_empty():
					for m in errs:
						push_error("LuminaStage: " + m)
					return false
				for pair in LuminaFxLibrary.expand_invocation(inv, lib[str(item["fx"])]):
					pair[1]["_window"] = window
					extra.append(pair)
			else:
				var ve: Dictionary = item.duplicate(true)
				ve.erase("at")
				ve["t"] = start + k
				if item.has("anchor"):
					var anchor := str(item["anchor"])
					if anchor.begins_with("target."):
						anchor = tgt + anchor.substr(6)
					elif anchor.begins_with("caster."):
						anchor = raw + anchor.substr(6)
					ve["at"] = anchor
					ve.erase("anchor")
				ve["_window"] = window
				extra.append(["vfx", ve])
		var srec := {"window":window, "start": start, "dur": dur, "from": from_n, "to": to_n, "markers": clip.markers}
		last_stage_by_slot[slot_name] = srec
		if e.has("stage_id"):
			stage_by_id[str(e["stage_id"])] = srec
	var vfx := s.track("vfx").duplicate()
	var by_track := {"vfx": vfx, "events": events}
	for pair in extra:
		var tr := str(pair[0])
		if not by_track.has(tr):
			by_track[tr] = s.track(tr).duplicate()
		(by_track[tr] as Array).append(pair[1])
	for tr in by_track:
		s.tracks[tr] = _by_tick(by_track[tr])
	s.tracks["clips"] = _by_tick(clips)
	s.tracks["timing"] = _by_tick(timing)
	s.tracks["weapon"] = _by_tick(weapon_tr)
	s.tracks["face"] = _by_tick(face_tr)
	s.tracks["camera"] = _by_tick(cam_tr)
	return true


static func _pose_fps_at(s: LuminaChoreographySpec, tick: int) -> int:
	var fps := s.default_pose_fps
	for e in s.track("timing"):
		if int(e["t"]) <= tick:
			fps = int(e.get("pose_fps", fps))
	return fps


static func _by_tick(entries: Array) -> Array:
	var indexed := []
	for i in entries.size():
		indexed.append([int(entries[i].get("t", 0)), i, entries[i]])
	indexed.sort_custom(func(x, y): return x[0] < y[0] or (x[0] == y[0] and x[1] < y[1]))
	return indexed.map(func(x): return x[2])


## At the end of the choreography, leap back to the home formation slot (the crisp
## anime "return to stance" beat). Only fires for slots an approach actually moved.
func _start_auto_return() -> void:
	if _return_started:
		return
	_return_started = true
	var block := s_return_block()
	for raw in block.get("actors", [block.get("actor","caster")]):
		_return_participant(_slot_for(str(raw)), block)


func _return_participant(slot_name: String, block: Dictionary) -> void:
	if slot_name == "" or not fsms.has(slot_name):
		return
	var fsm: LuminaActorFSM = fsms[slot_name]
	if fsm.state in [&"ko", &"knockdown", &"hit_light", &"hit_heavy"]:
		return
	if fsm.offset.length_squared() < 1e-6 and not _approached.has(slot_name):
		return   # never moved: nothing to return from
	fsm.set_state(&"return_to_slot", {
		"duration": int(block.get("ticks", 12)),
		"arc": float(block.get("arc", 0.25)),
		"afterimage": bool(block.get("afterimage", true))})


## The full pose of an actor at sample time `st`: the motion clip (if any) as the base layer with
## the pose track additive on top, clip root motion carried onto the battle axis, the camera-open
## stance amount and the head turn toward the opponent. Used by the tick pipeline and by the
## continuous-pose blade sampling, which must agree exactly.
func _compose_pose(a: LuminaActor, role: String, st: float) -> Dictionary:
	var pose := player.pose_at(role, st)
	var open := float(pose.get("open", -1.0))
	open = 1.0 if open < 0.0 else open
	var bones: Dictionary = pose["bones"]
	var root: Vector3 = pose["root"]
	var aim := player.value_at("aim", role, "share", 0.0, st)
	if aim > 0.0:
		pose["turn"] = lerpf(float(pose["turn"]) + stance_open_deg * open, _aim_turn(a, role, st), aim) - stance_open_deg * open * (1.0 - aim)
		open *= 1.0 - aim
	# Lift the root through the wind-up. Land on the resolved contact marker.
	var lift := 0.0
	var tuck := 0.0
	var compress := 0.0
	for entry in spec.track("clips"):
		if entry.get("actor") != role or float(entry.get("jump_height",0)) <= 0.0:
			continue
		var span := float(entry.contact_tick) - float(entry.t)
		if span <= 0.0 or st <= entry.t or st >= entry.t + entry.duration:
			continue
		var strength := float(entry.get("jump_pose", 0.0))
		if st < entry.contact_tick:
			var u := (st - float(entry.t)) / span
			var windup := 0.16 * strength
			if u < windup:
				compress = strength * pow(sin(PI * u / windup), 2)
			else:
				var flight := (u - windup) / (1.0 - windup)
				lift = float(entry.jump_height) * 4.0 * flight * (1.0 - flight)
				tuck = strength * smoothstep(0.0, 0.42, flight) * (1.0 - smoothstep(0.55, 1.0, flight))
			break
		var settle := minf(10.0, float(entry.duration) - span)
		if strength > 0.0 and st < entry.contact_tick + settle:
			compress = strength * pow(sin(PI * (st - entry.contact_tick) / settle), 2)
			break
	lift += float(_air_lift.get(str(a.slot), 0.0))
	root.y += lift - 0.055 * compress * a.hip_height()
	var cs := player.clip_state(role, st)
	if not cs.is_empty():
		var side := LuminaTypes.slot_side(str(a.slot))
		var rn: Vector3 = (cs["root"] as Vector3) * a.hip_height()
		# clip frame: +X the character's left, +Z forward -> battle axis [forward, up, depth]
		var steps := Vector3(rn.z, rn.y, -side * rn.x)
		var turned := float(pose.get("turn", 0.0))
		if turned != 0.0:                      # and turned round, the clip's own steps go the way he faces
			steps = Basis(Vector3.UP, -deg_to_rad(turned)) * steps
		root = steps + root
		if cs.has("floor_marks"):
			# Transform fixed formation marks back into stand_feet's rotating hip frame.
			var way := deg_to_rad(turned)
			var ahead := Vector3(side * cos(way), 0, sin(way))
			var aside := Vector3.UP.cross(ahead)
			for leg in cs.floor_marks:
				var mark: Vector3 = cs.floor_marks[leg]
				var delta := Vector3(side * (mark.x - root.x), mark.y, mark.z - root.z)
				cs.feet[leg] = Vector4(delta.dot(aside), mark.y, delta.dot(ahead), mark.y) / a.hip_height()
		var merged := {}
		for b in cs["bones"]:
			merged[b] = (cs["bones"][b] as Quaternion) * (bones.get(b, Quaternion.IDENTITY) as Quaternion)
		for b in bones:
			if not merged.has(b):
				merged[b] = bones[b]
		bones = merged
	if tuck + compress > 0.0:
		bones = bones.duplicate()
		# Opposed thighs keep the lead knee distinct from the trailing foot.
		var angles := {"leftUpperLeg": -53.0 * tuck - 19.0 * compress,
			"leftLowerLeg": 71.0 * tuck + 38.0 * compress,
			"rightUpperLeg": 12.0 * tuck - 19.0 * compress,
			"rightLowerLeg": 49.0 * tuck + 38.0 * compress,
			"leftFoot": -19.0 * compress, "rightFoot": -19.0 * compress}
		for bone in angles:
			bones[bone] = Quaternion(Vector3.RIGHT, deg_to_rad(angles[bone])) * (bones.get(bone, Quaternion.IDENTITY) as Quaternion)
	# Fade out accumulated clip travel alongside the FSM's return arc.
	if _return_started and spec.return_home.get("reset_root",false) and _slot_for(role) in spec.return_home.get("actors", [_slot_for(spec.return_home.get("actor","caster"))]):
		var elapsed := float(_tick - spec.duration_ticks)
		root *= 1.0 - LuminaTypes.ease("ease_out",clampf(elapsed / float(spec.return_home.get("ticks",12)),0.0,1.0))
	if role == "caster":                       # skills are made for an enemy of a person's size: before a larger one he stops earlier, and falls from higher
		var foe := _role_actor("target")
		var more := maxf(_stands(foe) - PERSON, 0.0) if foe != null else 0.0
		if more > 0.0:
			var room := Vector3(-ROOM_FOR_SIZE * more * player.value_at("aim", role, "clear", 0.0, st), more * player.value_at("aim", role, "above", 0.0, st), 0.0)
			pose["root"] = (pose["root"] as Vector3) + room
			root += room
	var line := _battle_line(role)
	if not line.is_empty():
		line.passed = player.value_at("aim", role, "way", -1.0, st)
		var w := _line_share(st)
		var stood: Vector3 = pose["root"]
		pose["root"] = _step_on_line(line, stood, w)
		root = _step_on_line(line, root, w)
		pose["turn"] = float(pose["turn"]) + line.slant * w
	return {"authored": not bones.is_empty(), "clip_start": int(cs.get("start_tick", -1)),
		"bones": _turn_head(a, bones, role, open), "root": root, "open": open, "turn": pose["turn"], "burn": pose["burn"], "tilt": pose["tilt"], "smear": pose["smear"],
		"pose_root": pose["root"], "airborne": lift > 0.0, "contacts": cs.get("contacts", {}), "has_clip": not cs.is_empty(), "held": cs.get("held", {}), "feet": cs.get("feet", {}),
		"full_rotation": bool(cs.get("full_rotation", false))}


## A skill is written for two who stand opposite each other, one duel apart. Between other places it is played on the line from one to
## the other: turned to it, and the way across made longer or shorter early on, so that whoever has left their place is as far from
## the enemy as the skill says. Empty when there is no such line: an ally as target, or a play that names its formation or has its own
## way across. {slant: degrees toward the camera, longer: metres, across: metres of the duel}, seen from `role`.
func _battle_line(role: String) -> Dictionary:
	if spec == null or not role in ["caster", "target"] or spec.formation != "" or not spec.approach.is_empty() or not spec.track("moves").is_empty() \
			or bool(_play_opts.get("auto_approach", false)):
		return {}
	var me := _slot_for(role)
	var other := _slot_for("target" if role == "caster" else "caster")
	if me == "" or other == "" or LuminaTypes.slot_side(me) == LuminaTypes.slot_side(other):
		return {}
	var way := _formation_origin(other) - _formation_origin(me)
	way.y = 0.0
	var ahead := LuminaTypes.slot_side(me) * way.x
	var across := 2.0 * slot_spacing
	return {"slant": rad_to_deg(atan2(way.z, ahead)), "longer": way.length() - across, "across": across, "role": role}


## In over the first ticks and out over the last ones, unless the play opens on a cut: then both are in place from the start.
func _line_share(st: float) -> float:
	var opens := 1.0 if spec.opens_on_cut() else smoothstep(0.0, LINE_TICKS, st)
	return opens * (1.0 - smoothstep(float(spec.duration_ticks) - LINE_TICKS, float(spec.duration_ticks), st))


## How much of the longer way lies behind somebody who stands `s` metres from the caster's place. The play may say it itself (`way` in the
## aim track, 0 to 1): somebody who walks home cannot cover it in a few ticks, so it goes by on a cut or in a leap.
func _line_passed(line: Dictionary, s: float) -> float:
	if float(line.get("passed", -1.0)) >= 0.0:
		return float(line.passed)
	return smoothstep(0.05, 0.3, s / float(line.across))


func _step_on_line(line: Dictionary, root: Vector3, share: float) -> Vector3:
	var x := root.x
	if line.role == "caster":
		x += line.longer * _line_passed(line, root.x)
	else:
		x += line.longer * (1.0 - _line_passed(line, line.across - root.x))
	return root.lerp(Basis(Vector3.UP, -deg_to_rad(line.slant)) * Vector3(x, root.y, root.z), share)


## The `turn` that makes a movement go straight along the line to the enemy instead of open to the camera. `heading` is where the
## movement itself was drawn to go, in degrees to the hero's own left of straight ahead. It is the same turn of the body for both
## teams, unlike the opening, which is mirrored.
func _aim_turn(a: LuminaActor, role: String, st: float) -> float:
	return LuminaTypes.slot_side(str(a.slot)) * player.value_at("aim", role, "heading", 0.0, st)


## Turn neck and head part of the way from the body's (camera-open) facing toward the opponent, so
## the fighter's attention reads along the battle axis while the body stays open to the camera.
func _turn_head(a: LuminaActor, bones: Dictionary, role: String, open: float) -> Dictionary:
	if head_turn_toward_opponent <= 0.0:
		return bones
	var yaw := deg_to_rad(stance_open_deg) * open * head_turn_toward_opponent
	var side := LuminaTypes.slot_side(str(a.slot))
	var out := bones.duplicate()
	# the opponent lies `yaw` further round from the camera-open facing: about +Y for a left-slot
	# fighter (toward its own +X), about -Y for a right-slot one
	var turn := Quaternion(Vector3.UP, side * yaw)
	out["neck"] = turn.slerp(Quaternion.IDENTITY, 0.6) * (bones.get("neck", Quaternion.IDENTITY) as Quaternion)
	out["head"] = turn.slerp(Quaternion.IDENTITY, 0.4) * (bones.get("head", Quaternion.IDENTITY) as Quaternion)
	return out


func _look_target(a: LuminaActor) -> Vector3:
	if spec == null and ambient != null:
		var partner := ambient.partner_of(str(a.slot))
		if actors.has(partner):
			return actors[partner].get_anchor("head")
	var mode := a.face.look_mode
	var none := Vector3(NAN, NAN, NAN)
	match mode:
		"caster", "target":
			var other := _role_actor(mode)
			if other == null or other == a:
				return none
			return other.get_anchor("head")
		"camera":
			for c in _cutins:
				if is_instance_valid(c) and (c as LuminaCutinOverlay).actor == a:
					return (c as LuminaCutinOverlay).get_camera_position()
			return camera.global_position
	return none


## The way of the attack over the floor, from the attacker's place to the enemy's.
func attack_way() -> Vector3:
	var way := _formation_origin(_slot_for("target")) - _formation_origin(_slot_for("caster"))
	way.y = 0.0
	return way.normalized() if way.length() > 1e-3 else Vector3(LuminaTypes.slot_side(str(_roles.get("caster", "left_0"))), 0, 0)


func _camera_ctx() -> Dictionary:
	var c := _role_actor("caster")
	var tg := _role_actor("target")
	var cp := c.global_position if c != null else _formation_origin("left_0")
	var tp := tg.global_position if tg != null else _formation_origin("right_0")
	var facing := LuminaTypes.slot_side(str(_roles.get("caster", "left_0")))
	if spec == null:                                          # nobody fights: the middle of the field, whoever fought last and however they sway
		cp = _formation_origin("left_0")
		tp = _formation_origin("right_0")
		facing = 1.0
	# Every actor's live position, so the camera rig can focus arbitrary formation slots
	var slots := {}
	for key in actors:
		slots[key] = actors[key].global_position
	var ctx := {"caster": cp, "target": tp, "facing": facing, "slots": slots}
	var line := _battle_line("caster")
	if not line.is_empty():
		var home := _formation_origin(_slot_for("caster"))
		var along := Basis(Vector3.UP, -facing * deg_to_rad(line.slant)) * Vector3(facing, 0, 0)
		# what of the longer way still lies between the two; the caster may stand at home, or beyond the enemy
		var gone := (cp - home).dot(along)
		var gap: float = line.longer * (1.0 - smoothstep(0.05 * line.across, 0.3 * line.across + maxf(line.longer, 0.0), gone))
		var size := get_viewport().get_visible_rect().size
		ctx["line"] = {"middle": home + along * (line.across * 0.5 + line.longer - gap * 0.5), "turn": -facing * deg_to_rad(line.slant),
			"side": facing, "along": along, "gap": maxf(gap, 0.0), "aspect": size.x / maxf(size.y, 1.0)}
	return ctx


const ROOM_FOR_SIZE := 1.0    # metres farther from its middle for every metre it is taller


## How tall a character stands, whatever it is doing just now. 0 if its bundle does not say.
func _stands(a: LuminaActor) -> float:
	var plan: Dictionary = a.rig.get("body_plan", {})
	if not plan.has("rest_height"):
		return 0.0
	return (float(plan.rest_height) + float(plan.get("hover_height", 0.0))) * a.scale_factor() / maxf(float(a.rig.get("scale", 1.0)), 0.0001)


## Skills are filmed for people. Where a shot shows the head of a person standing in the target's place, it shows that of a taller one too:
## half of what is missing the camera rises, the other half the picture widens, so the feet stay in it. Nothing changes for a target of a
## person's size, nor in a close shot that would not have shown a head there. Between skills it is so for everyone on the field.
const PERSON := 1.9
const HEADROOM := 0.76                                    # as far up as a head may stand, of half the picture

func _make_room(state: Dictionary) -> void:
	if not state.has("pos") or camera.keep_aspect == Camera3D.KEEP_WIDTH:
		return
	var pos: Vector3 = state.pos
	var ahead: Vector3 = (state.look as Vector3) - pos
	if ahead.length_squared() < 1e-6 or absf(ahead.normalized().y) > 0.98:
		return
	var eye := Transform3D(Basis.looking_at(ahead), pos)
	var half := tan(deg_to_rad(float(state.fov)) * 0.5)
	var size := get_viewport().get_visible_rect().size
	var missing := 0.0
	var depth := 1.0
	for a: LuminaActor in ([_role_actor("target")] if spec != null else actors.values()):
		if a == null or not a.visible or _stands(a) <= PERSON:
			continue
		var head := eye.affine_inverse() * (a.global_position + Vector3.UP * PERSON)
		var top := eye.affine_inverse() * (a.global_position + Vector3.UP * _stands(a))
		if head.z > -0.5 or top.z > -0.5:
			continue
		var beside := absf(head.x) / (-head.z * half * size.x / maxf(size.y, 1.0))
		var above := head.y / (-head.z * half)
		# in and out of the picture without a jerk
		var seen := (1.0 - smoothstep(0.85, 1.15, beside)) * (1.0 - smoothstep(1.0, 1.4, above)) * smoothstep(-1.2, -0.9, above)
		var lacks := maxf(top.y + top.z * half * HEADROOM, 0.0) * seen
		if lacks > missing:
			missing = lacks
			depth = -top.z
	if missing <= 0.0:
		return
	state.pos = pos + Vector3.UP * missing * 0.5
	state.look = (state.look as Vector3) + Vector3.UP * missing * 0.5
	state.fov = rad_to_deg(2.0 * atan(half + missing * 0.5 / (depth * HEADROOM)))


func _update_camera(t: int) -> void:
	var state := camera_rig.evaluate(t, _camera_ctx())
	if spec == null and not _glide_from.is_empty():
		if t < _glide_ticks:
			state.merge(camera_rig._lerp_state(_glide_from, state, smoothstep(0.0, 1.0, float(t) / _glide_ticks)), true)
		else:
			_glide_from = {}
	if free_camera:
		var ctx := _camera_ctx()
		var mid: Vector3 = ((ctx["caster"] as Vector3) + (ctx["target"] as Vector3)) * 0.5
		var yaw := deg_to_rad(_free_orbit.x)
		var pitch := deg_to_rad(_free_orbit.y)
		var look := Vector3(mid.x, 1.1, mid.z)
		state = {"pos": look + Vector3(sin(yaw) * cos(pitch), sin(pitch), cos(yaw) * cos(pitch)) * _free_orbit.z,
			"look": look, "fov": 30.0, "roll": 0.0, "z_flatten": 0.0, "shake": Vector3.ZERO}
	elif not character_camera:
		_make_room(state)
	_apply_camera(state)
	if character_camera:
		_update_character_backdrop()
		_update_character_visibility(t)
	elif state.get("isolate_duel", false):
		_clear_duel_foreground(true)
	elif state.get("clear_foreground",false):
		_clear_duel_foreground(false)
	elif spec != null and not _completed and str(_play_opts.get("bystanders", "stay")) != "stay":
		if t < spec.duration_ticks - 14:
			_clear_duel_foreground(_play_opts.bystanders == "gone", 0.1, _taking_part())
		else:
			_show_everyone(0.1)
	elif not _occluder_opacity.is_empty():
		_reset_character_visibility()


func _show_everyone(pace: float) -> void:
	for key in _occluder_opacity:
		if actors.has(key):
			_fade(key, move_toward(float(_occluder_opacity[key]), 1.0, pace))


## Faded out completely and with no part in the skill: neither posed nor simulated until it comes back.
func _at_rest(slot: String) -> bool:
	return spec != null and (actors[slot] as LuminaActor).is_faded_out() and not _slot_roles.has(slot)


func _fade(slot: String, opacity: float) -> void:
	var a: LuminaActor = actors[slot]
	var rested := _at_rest(slot)
	_occluder_opacity[slot] = opacity
	a.set_actor_opacity(opacity)
	if rested and not a.is_faded_out():                     # back in the picture: standing as it would by now, from the first frame
		_pose_waiting(a, fsms[slot], _tick)
		a.update_rig(_tick, false, _look_target(a), _wind)


## Everyone the skill is about: the two, whoever it moves, and whoever it hits.
func _taking_part() -> Array:
	var out := [_role_actor("caster"), _role_actor("target")]
	for slot in _reached():
		out.append(actors[slot])
	for slot in _slot_roles:
		out.append(actors.get(slot))
	for e in spec.track("events"):
		for slot in e.get("target_slots", []):
			out.append(actors.get(_slot_for(str(slot))))
	return out


## The slots a skill takes effect on: whom the host named, or the target alone.
func _reached() -> Array:
	return Array(_play_opts.get("reaches", [_slot_for("target")])).map(func(s): return str(s)).filter(func(s): return actors.has(s))


## How near to a fighter in the picture somebody in front of them is in the way, in heights of that fighter.
const IN_THE_WAY := 0.04


## Isolate the principals or fade only nearer bystanders overlapping them.
## Hidden actors that the skill moves continue playing their timelines.
func _clear_duel_foreground(isolate: bool, pace := 0.34, principals := [_role_actor("caster"), _role_actor("target")]) -> void:
	var boxes := []
	for actor in principals:
		if not isolate and actor != null and not camera.is_position_behind(actor.global_position):
			boxes.append([_actor_screen_box(actor),_actor_depth(actor)])
	for key in actors:
		var other: LuminaActor = actors[key]
		var opacity := 1.0
		if isolate and not other in principals:
			opacity = 0.0
		elif not other in principals and not camera.is_position_behind(other.global_position):
			var depth := _actor_depth(other)
			var rect := Rect2()
			if _stepped_aside.has(key):                           # until the skill ends: with every move of the camera they would come and go
				opacity = 0.0
			for pair in boxes:
				if depth + 0.05 >= float(pair[1]):
					continue
				if not rect.has_area():
					rect = _actor_screen_box(other)
				var near: Rect2 = pair[0]
				near = near.grow(near.size.y * IN_THE_WAY)            # a little before they touch
				if _rect_overlap_area(rect, near) > 0.01 * near.get_area():
					opacity = 0.0
					_stepped_aside[key] = true
					break
		_fade(key, move_toward(float(_occluder_opacity.get(key,1.0)),opacity,pace))


## Widen only enough to keep the selected joints and blade inside a 5% screen margin.
## Evaluate after shake and roll. Limit widening for weapons near the lens.
func _frame_subjects(blade: bool, subject: String) -> void:
	var caster := _role_actor("caster")
	var points := PackedVector3Array()
	if blade and caster != null and caster.weapon != null:
		for socket in ["blade_base", "blade_tip"]:
			if caster.weapon_bundle.get("sockets", {}).has(socket):
				points.append(caster.get_socket_world(socket).origin)
	var actor := _actor_for(subject)
	if actor != null and actor.skeleton != null:
		# Joint origins alone miss armor above the head and feet below the ankle.
		var plan: Dictionary = actor.rig.get("body_plan", {})
		if plan.has("rest_height"):
			var mult := actor.scale_factor() / maxf(float(actor.rig.get("scale", 1.0)), 0.0001)
			var floor_pt := actor.global_position + Vector3.UP * float(plan.get("hover_height", 0.0)) * mult
			points.append(floor_pt)
			points.append(floor_pt + Vector3.UP * float(plan.rest_height) * mult)
		var sk := actor.skeleton
		var world := sk.global_transform
		for i in sk.get_bone_count():
			points.append(world * sk.get_bone_global_pose(i).origin)
	var size := camera.get_viewport().get_visible_rect().size
	if size.y <= 0.0 or size.x <= 0.0:
		return
	var aspect := size.x / size.y
	var required := camera.fov
	for point in points:
		var p := camera.to_local(point)
		if -p.z <= camera.near:
			continue
		var extent := maxf(absf(p.y), absf(p.x) / aspect)
		if camera.keep_aspect == Camera3D.KEEP_WIDTH:
			extent *= aspect
		required = maxf(required, rad_to_deg(2.0 * atan2(extent, -p.z * 0.9)))
	camera.fov = minf(required, minf(camera.fov + 16.0, 170.0))


func _apply_camera(state: Dictionary) -> void:
	camera_rig.apply(state)
	var subject := str(state.get("frame_actor", ""))
	var blade := bool(state.get("frame_blade", false))
	if (blade or subject != "") and not character_camera and not free_camera:
		_frame_subjects(blade, subject)
	var zf := float(state.get("z_flatten", 0.0))
	if zf > 0.0:
		zf = clampf(zf + float(LuminaMaterialFactory.STYLE_PRESETS[style_preset]["z_flatten_bias"]), 0.0, 1.0)
	for a in actors.values():
		(a as LuminaActor).set_z_flatten(zf)


func _update_lighting(t: int) -> void:
	var light := player.lighting_at(t) if spec != null else {"yaw": 35.0, "dim": 0.0, "tint": Color(0, 0, 0)}
	hero_light.set_hero_angle(float(light["yaw"]))
	if t == 0:
		hero_light.snap()
	# cut-in: a dedicated key from the portrait camera's side and a boosted rim on the caster
	var key := Vector3(NAN, NAN, NAN)
	var boosted: LuminaActor = null
	for c in _cutins:
		if is_instance_valid(c):
			key = (c as LuminaCutinOverlay).key_light_direction()
			boosted = (c as LuminaCutinOverlay).actor
	if not is_nan(key.x):
		hero_light.set_override_direction(key)
		_cutin_lit = true
	elif _cutin_lit:
		hero_light.clear_override()
		_cutin_lit = false
	for a in actors.values():
		(a as LuminaActor).set_rim_boost(2.2 if a == boosted else 1.0)
		(a as LuminaActor).set_night(float(light.get("fighters", 0.0)), light.get("left", Color.WHITE), light.get("behind", Color.BLACK))
	hero_light.step_tick(1)
	if contour != null:
		var to_light := hero_light.get_light_direction()
		var v := camera.global_transform.basis.inverse() * to_light
		var sd := Vector2(v.x, -v.y)
		var left: Color = light.get("left", Color.WHITE)          # where the fighters are given no light at all, their edges catch none either
		var catches := lerpf(1.0, clampf(maxf(left.r, maxf(left.g, left.b)) * 40.0, 0.0, 1.0), clampf(float(light.get("fighters", 0.0)), 0.0, 1.0))
		contour.light_left = catches
		contour.light_dir_screen = sd.normalized() if sd.length_squared() > 1e-6 else Vector2(0.7, -0.7)
	if _env != null:
		_set_backdrop(float(light["dim"]), light["tint"], 1.0 if _impact == LuminaTypes.ImpactMode.BW_INK else 0.0)


func _update_impact() -> void:
	var mode := screen_fx.impact_mode()
	if mode == _impact:
		return
	_impact = mode
	var actor_mode := 1 if mode == LuminaTypes.ImpactMode.BW_INK else (3 if mode == LuminaTypes.ImpactMode.CHROMATIC_FLASH else 0)
	for a in actors.values():
		(a as LuminaActor).set_impact_mode(actor_mode)
	for n in _vfx:
		if is_instance_valid(n) and n.has_method("set_impact_mode"):
			n.call("set_impact_mode", actor_mode)
	if _env != null:
		var light := player.lighting_at(_tick) if spec != null else {"dim": 0.0, "tint": Color(0, 0, 0)}
		_set_backdrop(float(light["dim"]), light["tint"], 1.0 if mode == LuminaTypes.ImpactMode.BW_INK else 0.0)


## Hold the weapon the weapon track asks for at `t`: the latest entry for this actor with a `weapon:`
## key (a compiled weapon id under weapons_root, or "none" for bare hands), else what the actor held
## when the play began. Only a change re-equips, so a steady segment costs nothing.
func _sync_weapon(role: String, a: LuminaActor, t: int) -> void:
	var want := str(_play_weapons.get(str(a.slot), ""))
	var authored := false
	for e in spec.track("weapon"):
		if int(e["t"]) > t:
			break
		if str(e.get("actor")) == role and e.has("weapon"):
			var w := str(e["weapon"])
			want = "" if w == "none" else _weapons_root.path_join(w)
			authored = true
	if not authored and not _play_weapons.has(str(a.slot)):
		return
	var have := a.weapon_dir if a.weapon != null else ""
	if want == have:
		return
	_kill_trail(str(a.slot))
	if want == "":
		a.unequip_weapon()
	else:
		var wb := LuminaBundleLoader.load_weapon(want)
		if wb.is_empty() or not a.equip_weapon(wb):
			push_error("LuminaStage: weapon track: cannot equip %s" % want)
			a.unequip_weapon()


func _update_trail(role: String, a: LuminaActor, on: bool) -> void:
	var key := str(a.slot)
	if _trails.has(key) and not is_instance_valid(_trails[key]):
		_trails.erase(key)
	var trail: LuminaSlashRibbon = _trails.get(key)
	if on and a.weapon != null and (trail == null or not trail.recording):
		var tr: Dictionary = a.weapon_bundle.get("trail", {})
		var ribbon := LuminaSlashRibbon.new()
		ribbon.name = "Trail_" + key
		_vfx_root.add_child(ribbon)
		var col: Array = tr.get("color", [1, 1, 1, 1])
		ribbon.setup(a, {"color": col, "edge_color": [col[0] * 0.6, col[1] * 0.6, col[2], 1.0], "width": float(tr.get("width", 0.3)) * 0.6,
			"trail_mode": true, "dissolve_ticks": 5})
		_trails[key] = ribbon
		_vfx.append(ribbon)
	elif not on and trail != null and trail.recording:
		trail.stop()


func _kill_trail(key: String) -> void:
	if _trails.has(key) and is_instance_valid(_trails[key]):
		(_trails[key] as LuminaSlashRibbon).stop()
	_trails.erase(key)


## World position for a VFX `at:` anchor ("target.chest", "caster.root", "socket:blade_tip").
func resolve_anchor(at: String) -> Vector3:
	if at.begins_with("socket:"):
		var c := _role_actor("caster")
		return c.get_socket_world(at.substr(7)).origin if c != null else Vector3.ZERO
	var parts := at.split(".")
	var a := _role_actor(parts[0])
	if a == null:
		a = actors.get(parts[0])   # Formation-slot anchors ("left_3.chest", "right_1.root")
	if a == null:
		return Vector3.ZERO
	return a.get_anchor(parts[1] if parts.size() > 1 else "root")


## The actor an `at:` anchor names ("target.chest" -> the target, "right_1.root" -> that slot), or
## null for socket / unknown anchors — what a following flipbook or decal tracks.
func _anchor_actor(at: String) -> LuminaActor:
	if at.begins_with("socket:"):
		return null
	var who := at.get_slice(".", 0)
	var a := _role_actor(who)
	return a if a != null else actors.get(who)


func _spawn_vfx(t: int) -> void:
	var seq := 0
	for e in player.entries_at("vfx", t):
		if _interrupted(e, t):
			continue
		seq += 1
		_spawn_vfx_entry(e, t, seq)


const LINE_TICKS := 14.0
const SCREEN_VFX := ["impact_frame", "speedlines", "letterbox", "screen_cut", "flash"]
var _warned_vfx := {}
var _loosened := {}


## `each: together`: one picture over everybody the skill reaches, in their middle and wider the farther apart they stand.
## It is made for a single target, three metres across.
func _over_all(e: Dictionary) -> Dictionary:
	var one := e.duplicate()
	one.erase("each")
	var at := str(e.get("at", "target.chest"))
	var box := AABB()
	var spots := _reached().map(func(slot): return resolve_anchor("%s.%s" % [slot, at.get_slice(".", 1)]))
	for i in spots.size():
		box = AABB(spots[i], Vector3.ZERO) if i == 0 else box.expand(spots[i])
	if spots.size() > 1:
		one["moved"] = box.get_center() - resolve_anchor(at)
		one["scale"] = float(e.get("scale", 1.0)) * (1.0 + Vector2(box.size.x, box.size.z).length() / 3.0)
	return one


func _spawn_vfx_entry(e: Dictionary, t: int, seq: int) -> void:
	if str(e.get("each", "")) == "together":
		_spawn_vfx_entry(_over_all(e), t, seq)
		return
	if e.get("each", false):
		var part := str(e.get("at", "target.chest")).get_slice(".", 1)
		for slot in _reached():
			var one := e.duplicate()
			one.erase("each")
			one["at"] = "%s.%s" % [slot, part]
			_spawn_vfx_entry(one, t, seq)
		return
	var typ := str(e.get("type"))
	if e.has("recolor") or not spec.recolor.is_empty():
		e = e.duplicate()
		var own: Variant = e.get("recolor", spec.recolor)
		e["recolor"] = own if own is Dictionary else {}     # `recolor: false`: as it was made
	match typ:
		"slash_ribbon":
			var a := _actor_for(str(e.get("actor", "caster")))
			if a == null or a.weapon == null:
				return
			var r := LuminaSlashRibbon.new()
			r.name = "Slash_%d_%d" % [t, seq]
			_vfx_root.add_child(r)
			r.setup(a, e)
			_vfx.append(r)
		"slash_arc":
			var aa := _actor_for(str(e.get("actor", "caster")))
			if aa == null or aa.weapon == null:
				return
			var arc := LuminaSlashArc.new()
			arc.name = "SlashArc_%d_%d" % [t, seq]
			_vfx_root.add_child(arc)
			var acfg: Dictionary = e.duplicate()
			arc.setup(aa, acfg)
			_vfx.append(arc)
		"hit_impact":
			var hi := LuminaHitImpact.new()
			hi.name = "Impact_%d_%d" % [t, seq]
			_vfx_root.add_child(hi)
			var ipos := resolve_anchor(str(e.get("at", "target.chest")))
			hi.setup(e, ipos, camera, _slash_direction(), LuminaTypes.stable_hash("%s|%d|%d" % [spec.id, t, seq]), _effect_density)
			_vfx.append(hi)
			var strength := float(e.get("strength", 1.0))
			# screen punch: every hit gets a micro-shake; screen-wide frames are kept for the heavy
			# ones so a light combo does not strobe — a 1-frame chromatic flash from strength 1.5,
			# a 2-frame black & white Sakuga impact frame from 2
			if strength >= 1.5:
				screen_fx.add_effect({"type": "impact_frame", "mode": "bw_ink" if strength >= 2.0 else "chromatic_flash",
					"duration": 2 if strength >= 2.0 else 1}, t)
			camera_rig.add_shake(t, 0.01 * strength, 8 + int(4 * strength), 36.0)
		"afterimage":
			var ga := _actor_for(str(e.get("actor", "caster")))
			if ga == null:
				return
			var ai := LuminaAfterimage.new()
			ai.name = "Afterimage_%d_%d" % [t, seq]
			_vfx_root.add_child(ai)
			ai.setup(ga, e)
			_vfx.append(ai)
		"decal":
			var dc := LuminaGroundDecal.new()
			dc.name = "Decal_%d_%d" % [t, seq]
			_vfx_root.add_child(dc)
			var dat := str(e.get("at", "target.root"))
			dc.setup(e, resolve_anchor(dat), LuminaTypes.stable_hash("%s|%d|%d" % [spec.id, t, seq]), _anchor_actor(dat))
			_vfx.append(dc)
		"eclipse":
			var ec := LuminaEclipse.new()
			ec.name = "Eclipse_%d_%d" % [t, seq]
			_vfx_root.add_child(ec)
			ec.setup(e)
			_vfx.append(ec)
		"doubles":
			var who := _actor_for(str(e.get("actor", "caster")))
			var round_whom := str(e.get("at", "target.root"))
			var middle := _anchor_actor(round_whom)
			if who == null or middle == null:
				return
			var db := LuminaDoubles.new()
			db.name = "Doubles_%d_%d" % [t, seq]
			_vfx_root.add_child(db)
			if db.setup(who, resolve_anchor(round_whom), middle.global_position - who.global_position, e, player.motions_root):
				_vfx.append(db)
			else:
				db.queue_free()
		"flipbook":
			var fb := LuminaFlipbook.new()
			fb.name = "Flipbook_%d_%d" % [t, seq]
			_vfx_root.add_child(fb)
			var fat := str(e.get("at", "target.chest"))
			if fb.setup(e, resolve_anchor(fat), camera, _anchor_actor(fat), fat.get_slice(".", 1) if fat.contains(".") else "root"):
				_vfx.append(fb)
			else:
				fb.queue_free()
		"hit_spark", "vfx_burst":
			var sp := LuminaHitSpark.new()
			sp.name = "Spark_%d_%d" % [t, seq]
			_vfx_root.add_child(sp)
			var pos := resolve_anchor(str(e.get("at", "target.chest")))
			var cfg: Dictionary = e.duplicate()
			var anchor := str(e.get("at", "target.chest"))
			var owner := _actor_for("caster") if anchor.begins_with("socket:") else _anchor_actor(anchor)
			if owner != null:
				cfg["dir"] = LuminaTypes.round_vec3(owner.get_forward())
			if not _dust_palette.is_empty() and not cfg.has("dust_palette"):
				cfg["dust_palette"] = _dust_palette
			sp.setup(cfg, pos, camera, LuminaTypes.stable_hash("%s|%d|%d" % [spec.id, t, seq]))
			if LuminaHitSpark.GLYPHS.has(sp.style) and e.has("to"):
				if e.has("gesture_radius"):
					sp.gesture_actor = owner
					sp.gesture_side = "left" if anchor.ends_with(".leftHand") else "right"
					sp.gesture_radius = float(e["gesture_radius"])
				sp.set_travel(sp.global_position, resolve_anchor(str(e["to"])) + LuminaTypes.vec3(e.get("to_offset")), sp.duration)
			if e.get("follow", false):
				sp.follow_actor = owner
				sp.follow_anchor = anchor.get_slice(".", 1) if anchor.contains(".") else anchor
			_vfx.append(sp)
			if typ == "vfx_burst":
				_emit("vfx_event", [StringName(str(e.get("name"))), {"tick": t, "style": str(e.get("style", "")),
					"at": str(e.get("at", "")), "world_pos": pos}], t)
		_:
			if SCREEN_VFX.has(typ):
				screen_fx.add_effect(e, t)
			elif LuminaVfxTypes.has_type(typ):
				# a registered layer type (the built-in `effekseer`, or one a host added); when it
				# cannot show (an optional runtime missing) its `fallback` entry stands in
				var node := LuminaVfxTypes.create(typ)
				node.name = "Vfx_%s_%d_%d" % [typ, t, seq]
				_vfx_root.add_child(node)
				if node.call("setup", self, e, t, seq):
					_vfx.append(node)
				else:
					node.queue_free()
					if e.get("fallback") is Dictionary:
						var fb: Dictionary = (e["fallback"] as Dictionary).duplicate()
						fb["t"] = t
						if not fb.has("at") and e.has("at"):
							fb["at"] = e["at"]
						_spawn_vfx_entry(fb, t, seq)
			elif not _warned_vfx.has(typ):
				_warned_vfx[typ] = true
				push_warning("LuminaStage: no visual layer type registered for '%s' — skipped" % typ)


## Rotate the whole weapon arm toward the hit anchor near contact.
## For two hands rotate at the wrist, then let grip IK re-seat both palms.
func _aim_blade(a: LuminaActor, role: String, sample: float) -> void:
	if a.weapon == null:
		return
	var two := a.grip.grip_mode == LuminaTypes.GripMode.TWO_HANDED
	if two and a.grip.blade_follow != "hand":
		return
	for entry in spec.track("clips"):
		if entry.get("actor") != role or entry.get("aim_blade","") == "":
			continue
		var distance := absf(sample - float(entry.contact_tick))
		if distance >= 7.0 or sample < entry.t or sample > entry.t + entry.duration:
			continue
		var target: LuminaActor = actors.get(_slot_for(entry.aim_blade))
		var arm := a.grip.primary_hand + ("Hand" if two else "UpperArm")
		if target == null or not a.has_bone(arm):
			return
		var sockets: Dictionary = a.weapon_bundle.get("sockets",{})
		if not sockets.has("blade_tip") or not sockets.has("blade_base"):
			return
		# Re-seating the support hand can translate the blade. Correct the
		# residual once, sharing one angular budget across both passes.
		var remaining := deg_to_rad(75.0 if two else 56.0)
		for _iteration in (2 if two else 1):
			a.grip.apply()
			var pivot := a.get_bone_world(arm)
			var goal := target.get_anchor("chest") - pivot.origin
			var base := a.get_socket_world("blade_base").origin - pivot.origin
			var edge := a.get_socket_world("blade_tip").origin - pivot.origin - base
			# Intersect the blade with a sphere centred at the pivot. Rotating
			# this point onto the target aligns the blade before grip IK.
			var length := edge.length()
			if length < 0.001 or goal.length_squared() < 0.0001:
				return
			var axis := edge / length
			var along := base.dot(axis)
			var disc := along*along + goal.length_squared() - base.length_squared()
			var point := base + axis * clampf(sqrt(maxf(0,disc))-along,0,length)
			if point.length_squared() < 0.0001:
				return
			var turn := Quaternion(point.normalized(),goal.normalized())
			var weight := (1.0-smoothstep(0.0,7.0,distance)) * minf(1.0,remaining / maxf(0.001,turn.get_angle()))
			remaining -= weight * turn.get_angle()
			var adjusted := Basis(Quaternion.IDENTITY.slerp(turn,weight)) * pivot.basis.orthonormalized()
			LuminaLimbIK.set_world_basis(a,arm,adjusted)
		return


## Feed active slash ribbons / blade trails from the *continuous* pose at t-0.5 and t, then restore
## the stepped pose that is displayed. The body animates on held 12-24 fps drawings while the blade
## arc stays a smooth 120 Hz brush stroke.
## How far the caster has gone over into the idle that ends a skill: 0 the clip's own, 1 the idle's.
func _settled(role: String, t: float) -> float:
	return 0.0 if role != "caster" or spec.settle_from <= 0 else clampf((t - float(spec.settle_from)) / 14.0, 0.0, 1.0)


## Where the caster's ankles will be when the skill is over and the waiting pose has taken over whole.
func _waiting_feet(a: LuminaActor, fsm: LuminaActorFSM) -> Dictionary:
	var end := _compose_pose(a, "caster", spec.duration_ticks)
	_place_in_formation(a, end.root, end.open, fsm.offset, end.turn)
	a.apply_pose(fsm.idle_pose(spec.duration_ticks))
	a.ground_feet({}, false)
	return _ankles(a)


func _ankles(a: LuminaActor) -> Dictionary:
	var out := {}
	for side in ["left", "right"]:
		if a.has_bone(side + "UpperLeg") and a.has_bone(side + "LowerLeg") and a.has_bone(side + "Foot"):
			out[side] = a.get_bone_world(side + "Foot").origin
	return out


const STEP_WORTH := 0.10                 # metres: less than that a foot may shift, more is a step
const STEP_GROUND := 0.12                # metres an ankle may be above where it will wait and still count as standing

## A waiting pose that is blended in moves the feet with it, and they glide over the floor. Whoever stands somewhere else than they will wait
## keeps both feet down instead and takes one small step with each, the farther one first.
func _step_home(a: LuminaActor, t: int) -> void:
	var to: Dictionary = _home_steps.to
	if not _home_steps.has("from"):
		_home_steps.from = _ankles(a)
		var far := {}
		var stands := to.size() == 2
		for side: String in to:
			var way: Vector3 = to[side] - _home_steps.from[side]
			far[side] = Vector2(way.x, way.z).length()
			stands = stands and absf(way.y) < STEP_GROUND
		_home_steps.far = far
		_home_steps.go = stands and maxf(far.left, far.right) > STEP_WORTH
	if not _home_steps.go:
		return
	var whole := float(spec.duration_ticks - spec.settle_from)
	var long := clampf(whole * 0.34, 8.0, 20.0)
	var first := "left" if _home_steps.far.left >= _home_steps.far.right else "right"
	for side: String in to:
		var far: float = _home_steps.far[side]
		var begin := whole * 0.12 + (0.0 if side == first else long + 2.0)
		var u := smoothstep(0.0, 1.0, (float(t - spec.settle_from) - begin) / long)
		var at: Vector3 = (_home_steps.from[side] as Vector3).lerp(to[side], u)
		if far > STEP_WORTH:
			at.y += sin(PI * u) * clampf(0.28 * far, 0.05, 0.12)
		a.put_foot(side, at)


const STRIDE := 0.85                     # metres one foot goes in a step home after a blow
const STEP_TICKS := 15
const STEP_TICKS_LEAST := 9              # where the skill is nearly over

## Whoever a blow drove back stays where it left them until they have recovered, and then steps home. A skill only says how far they are
## pushed: led home by it they would glide, and at a new scene they would be there at once. Called when the body is posed.
func _walk_back(a: LuminaActor, fsm: LuminaActorFSM, t: int, led := false) -> void:
	var slot := str(a.slot)
	if spec != null and slot == _slot_for("caster"):
		return
	var put: Vector3 = _placed.get(slot, Vector3.ZERO)
	if spec == null:
		if not _struck.has(slot):
			return
	elif led or t <= _last_blow() or fsm.state in [&"ko", &"knockdown"]:
		_struck[slot] = {"at": put}                              # until the last blow has fallen, and in a movement of their own, the skill decides
		return
	var way: Dictionary = _struck.get(slot, {})
	if way.is_empty():
		return
	if not way.has("since"):
		if put.length_squared() > (way.at as Vector3).length_squared():
			way.at = put
		var steps := 2 * ceili((way.at as Vector3).length() / STRIDE)
		var left := spec.duration_ticks - t
		if (way.at as Vector3).length() > STEP_WORTH and (fsm.state == &"idle" or left <= steps * STEP_TICKS_LEAST):
			way.since = t
			way.steps = steps
			way.long = clampf(float(left) / steps, STEP_TICKS_LEAST, STEP_TICKS)
	var from: Vector3 = way.at
	if not way.has("since"):
		a.global_position += from - put if from.length() > STEP_WORTH else Vector3.ZERO
		return
	var done := (t - int(way.since)) / float(way.long)           # in steps
	if done >= way.steps:
		a.global_position -= put                                 # home, whatever the skill says of its later scenes
		return
	a.global_position += from * (1.0 - smoothstep(0.0, 1.0, done / way.steps)) - put
	var feet := _ankles(a)
	if feet.size() < 2:
		return
	if not way.has("first"):
		way.first = "left" if (feet.left - feet.right).dot(from) < 0.0 else "right"
	var body := from * (1.0 - smoothstep(0.0, 1.0, done / way.steps))
	for side: String in feet:
		var nth := 0 if side == way.first else 1                 # the feet take turns: the first goes in the steps 0, 2, ..., the other in 1, 3, ...
		var gone := clampf(floorf((done - nth) / 2.0), -1.0, way.steps)
		var going := clampf(done - nth - 2.0 * gone, 0.0, 1.0) if gone >= 0.0 else 0.0
		var before := minf(1.0, (2.0 * gone + nth - 1.0) / (way.steps - 1.0)) if gone > 0.0 else 0.0
		var after := minf(1.0, (2.0 * gone + nth + 1.0) / (way.steps - 1.0)) if gone >= 0.0 else 0.0
		var share := lerpf(before, after, smoothstep(0.0, 1.0, going))
		a.put_foot(side, feet[side] - body + from * (1.0 - share) + Vector3.UP * sin(PI * going) * 0.09)


func _last_blow() -> int:
	var last := -1
	for e in spec.track("events"):
		if str(e.get("type")) == "hit_frame":
			last = maxi(last, int(e.t))
	return last


## Feet where the clip says they stand, along the lane he travels and not where his body is opened to: else each step of the hips would
## drag them aside.
func _blend_standing_contact(a: LuminaActor, fsm: LuminaActorFSM, cp: Dictionary, tick: int) -> void:
	# Match the idle pose, root and ankle targets together. Turning the actor without
	# turning the foot frame would swing both feet around the hips on the last tick.
	var u := smoothstep(spec.settle_from, spec.duration_ticks, tick)
	var sample := fsm.standing_sample(tick)
	var opened := fsm.standing_idle().opened
	var angle := clampf(_opened(fsm.standing_idle(), a), -2.0 * stance_open_deg, 2.0 * stance_open_deg) if opened >= 0.0 else stance_open_deg
	var side := LuminaTypes.slot_side(str(a.slot))
	var ahead := Vector3(side * cos(deg_to_rad(angle)), 0.0, sin(deg_to_rad(angle)))
	var at: Vector3 = sample.root * a.hip_height()
	var world := Vector3.UP.cross(ahead) * at.x + Vector3.UP * at.y + ahead * at.z
	cp.root = (cp.root as Vector3).lerp(Vector3(side * world.x, world.y, world.z), u)
	var was := [float(cp.open), float(cp.turn)]
	cp.open = lerpf(cp.open, 0.0, u)
	cp.turn = lerpf(cp.turn, angle, u)
	cp.turns_from = [stance_open_deg * was[0] + was[1], angle]
	cp.feet = cp.feet.duplicate()
	for leg in cp.feet:
		if sample.feet.has(leg):
			cp.feet[leg] = (cp.feet[leg] as Vector4).lerp(sample.feet[leg], u)
	cp.planted = true


func _stand(a: LuminaActor, cp: Dictionary, role: String, t: float) -> void:
	if not bool(cp["has_clip"]) or (cp.get("feet", {}) as Dictionary).is_empty():
		return
	var way := deg_to_rad(float(cp["turn"]))
	a.stand_feet(cp["feet"], 1.0 if cp.get("planted", false) else 1.0 - _settled(role, t), Vector3(LuminaTypes.slot_side(str(a.slot)) * cos(way), 0.0, sin(way)))


## How an idle holds its weapon (`two_hands`, `blade`, `faces`, `grip_at`, `hands_apart` of the move): its first frame, for a hold does not change while he waits.
func _held_waiting(ws: Dictionary, fsm: LuminaActorFSM) -> Dictionary:
	var hold := _idle_hold(fsm)
	if float(hold.get("two", 0.0)) <= 0.0:
		return ws
	return _holding(ws, hold)


func _idle_hold(fsm: LuminaActorFSM) -> Dictionary:
	var clip := fsm.standing_idle() if fsm != null else null
	return _stayed(clip.sample(0.0).get("held", {}), fsm.actor) if clip != null and not clip.held.is_empty() else {}


## What stands on the floor stays there while his feet step: `stay` of a clip, in hip heights, taken into the place of the grip.
func _stayed(hold: Dictionary, a: LuminaActor) -> Dictionary:
	if a == null or not (hold.has("stay") and hold.has("grip")):
		return hold
	var out := hold.duplicate()
	var by: Vector2 = hold["stay"] * a.hip_height()
	out["grip"] = (hold["grip"] as Vector4) + Vector4(by.x, 0.0, by.y, 0.0)
	return out


## The weapon track's state with what the movement itself says about carrying the weapon. A scene that points the blades overrules it.
func _carried(ws: Dictionary, cp: Dictionary, role: String, t: float) -> Dictionary:
	var hold: Dictionary = cp.get("held", {}) if bool(cp["has_clip"]) else {}
	if hold.is_empty():
		return ws
	hold = _stayed(hold, actors.get(_slot_for(role)))
	var settled := _settled(role, t)
	var rest := _idle_hold(fsms.get(_slot_for(role)))
	if settled > 0.0 and cp.has("turns_from"):
		# clip and idle each speak from their own opening, and he turns from the one to the other just now: a hammer on the floor does not turn with him
		var side := LuminaTypes.slot_side(_slot_for(role))
		var now := stance_open_deg * float(cp["open"]) + float(cp["turn"])
		hold = _turned_hold(hold, side * (float(cp["turns_from"][0]) - now))
		rest = _turned_hold(rest, side * (float(cp["turns_from"][1]) - now))
	return _holding(ws, hold if settled <= 0.0 else _between(hold, rest, settled))


## A hold told from a body `degrees` further round to his right, as this one has it.
func _turned_hold(hold: Dictionary, degrees: float) -> Dictionary:
	var out := hold.duplicate()
	var about := Basis(Vector3.UP, -deg_to_rad(degrees))       # x is his left, z ahead: the same turn as in the world
	for what in ["blade", "face", "grip"]:
		if out.has(what):
			var v: Variant = out[what]
			var d := about * Vector3(v.x, v.y, v.z)
			out[what] = d if v is Vector3 else Vector4(d.x, d.y, d.z, v.w)
	return out


## Two holds on one weapon, `u` of the way from the first to the second. What only one of them says fades with its share.
func _between(a: Dictionary, b: Dictionary, u: float) -> Dictionary:
	var out := {}
	if a.has("two") or b.has("two"):
		out["two"] = lerpf(float(a.get("two", 0.0)), float(b.get("two", 0.0)), u)
	if a.has("apart") or b.has("apart"):
		out["apart"] = lerpf(float(a.get("apart", b.get("apart"))), float(b.get("apart", a.get("apart"))), u)
	if a.has("turned") or b.has("turned"):
		out["turned"] = (a.get("turned", Vector2.ZERO) as Vector2).lerp(b.get("turned", Vector2.ZERO), u)
	if a.has("blade") or b.has("blade"):
		var from: Vector3 = a.get("blade", b.get("blade"))
		var to: Vector3 = b.get("blade", a.get("blade"))
		out["blade"] = from.slerp(to, u) if from.dot(to) > -0.98 else (from if u < 0.5 else to)
		out["sure"] = lerpf(float(a.get("sure", 0.0)), float(b.get("sure", 0.0)), u)
	for what in ["face", "grip"]:
		if a.has(what) or b.has(what):
			var p: Vector4 = a.get(what, Vector4(b.get(what).x, b.get(what).y, b.get(what).z, 0.0))
			var q: Vector4 = b.get(what, Vector4(p.x, p.y, p.z, 0.0))
			out[what] = p.lerp(q, u)
	return out


func _holding(ws: Dictionary, hold: Dictionary) -> Dictionary:
	ws = ws.duplicate()
	if hold.has("blade") and (ws.get("blade_point", []) as Array).is_empty():
		var d: Vector3 = hold["blade"]
		ws["blade_point"] = [[d.x, d.y, d.z], [d.x, d.y, d.z]]
		ws["blade_sure"] = float(hold["sure"])
		ws["wrist_limit"] = 115.0
	for what in ["face", "grip"]:
		if hold.has(what):
			var v: Vector4 = hold[what]
			ws[what + "_point"] = [v.x, v.y, v.z]
			ws[what + "_sure"] = v.w
	if hold.has("turned"):
		ws["fists_turned"] = [hold["turned"].x, hold["turned"].y]
	if hold.has("apart"):
		ws["hands_apart"] = float(hold["apart"])
	if hold.has("two"):
		var two := float(hold["two"])
		ws["grip_mode"] = "two_handed" if two > 0.001 else "one_handed"
		ws["secondary_ik_weight"] = two
	return ws


func _sample_ribbons(t: int) -> void:
	for role in ["caster", "target"]:
		var a := _role_actor(role)
		if a == null or a.weapon == null:
			continue
		var fsm: LuminaActorFSM = fsms.get(str(a.slot))
		var foff := fsm.offset if fsm != null else Vector3.ZERO
		var ribbons: Array = []
		for n in _vfx:
			if is_instance_valid(n) and n.has_method("add_sample") and n.get("actor") == a and bool(n.get("recording")):
				n.set("external_sampling", true)
				ribbons.append(n)
		if ribbons.is_empty():
			continue
		for sub in [float(t) - 0.5, float(t)]:
			var pc := _compose_pose(a, role, maxf(sub, 0.0))
			_place_in_formation(a, pc["root"], pc["open"], foff, pc["turn"])
			a.apply_pose(pc["bones"])
			_stand(a, pc, role, sub)
			if not (pc.get("held", {}) as Dictionary).is_empty():
				a.set_weapon_state(_carried(player.sticky_state("weapon", role, t), pc, role, sub))
			_aim_blade(a,role,sub)
			a.grip.apply()
			var base := a.get_socket_world("blade_base").origin
			var tip := a.get_socket_world("blade_tip").origin
			for r in ribbons:
				if str(r.get("hand")) == "left":
					r.call("add_sample", a.get_socket_world("other_blade_base").origin, a.get_socket_world("other_blade_tip").origin)
				else:
					r.call("add_sample", base, tip)
		var ps := _compose_pose(a, role, player.sample_tick(t))
		_place_in_formation(a, ps["root"], ps["open"], foff, ps["turn"])
		a.apply_pose(ps["bones"])
		_stand(a, ps, role, t)
		if not (ps.get("held", {}) as Dictionary).is_empty():
			a.set_weapon_state(_carried(player.sticky_state("weapon", role, t), ps, role, t))
		a.ground_feet(ps["contacts"] if (ps.get("feet", {}) as Dictionary).is_empty() else {}, false)
		_aim_blade(a,role,player.sample_tick(t))
		a.reapply_rig_pose()


## Current slash direction (world): the caster's most recent arc / ribbon tip motion, else the
## battle axis toward the target.
func _slash_direction() -> Vector3:
	var c := _role_actor("caster")
	for i in range(_vfx.size() - 1, -1, -1):
		var n = _vfx[i]
		if is_instance_valid(n) and n is LuminaSlashArc and (n as LuminaSlashArc).actor == c:
			var tips: PackedVector3Array = n.get("_tips")
			if tips.size() >= 2:
				var d := tips[tips.size() - 1] - tips[maxi(tips.size() - 4, 0)]
				if d.length_squared() > 1e-6:
					return d.normalized()
	return Vector3(LuminaTypes.slot_side(str(_roles.get("caster", "left_0"))), 0, 0)


func _spawn_cutins(t: int) -> void:
	for e in player.entries_at("cutin", t):
		var a := _role_actor(str(e.get("actor", "caster")))
		if a == null:
			continue
		if not e.has("name"):
			# the banner names whoever performs it: the caster's own display name from its bundle
			e = e.duplicate()
			e["name"] = str(a.rig.get("display_name", a.character_id))
		var c := LuminaCutinOverlay.new()
		c.name = "Cutin_%d" % t
		add_child(c)
		var vp := get_viewport()
		c.setup(a, e, t, Vector2(vp.get_visible_rect().size) if vp != null else Vector2(1600, 900))
		_cutins.append(c)


## `projectiles:` track entries — each entry fires one cel-shaded ink-outlined bolt /
## arrow / crescent per target slot from the firing actor's hand / weapon socket. The
## `projectile_spawned` signal fires on the launch tick; each projectile's `impacted` (on the exact
## arrival tick, launch + travel_ticks) fires `hit_frame` with a per-slot key and the authored
## `hit_reaction` on the target.
func _spawn_projectiles(t: int) -> void:
	for e in player.entries_at("projectiles", t):
		if _interrupted(e, t):
			continue
		var raw := str(e.get("actor", "caster"))
		var caster := _actor_for(raw)
		if caster == null:
			push_error("LuminaStage: projectile actor '%s' is not on the stage" % raw)
			continue
		var caster_slot := _slot_for(raw)
		var pid := str(e.get("id", "proj_%s_%d" % [raw, t]))
		for tg in _projectile_targets(e):
			var proj := LuminaProjectile.new()
			proj.name = "Projectile_%s_%s" % [pid, str(tg["slot"])]
			_vfx_root.add_child(proj)
			var cfg: Dictionary = e.duplicate()
			cfg["target"] = str(tg["slot"])
			proj.setup(caster, tg["actor"], cfg, camera)
			# signal args (world_pos, target_slot) + 3 bound -> handler(world_pos, tslot, caster_slot, entry, pid)
			proj.impacted.connect(_on_projectile_impact.bind(caster_slot, e, pid))
			proj.set_impact_mode(1 if _impact == LuminaTypes.ImpactMode.BW_INK else (3 if _impact == LuminaTypes.ImpactMode.CHROMATIC_FLASH else 0))
			_vfx.append(proj)
		_emit("projectile_spawned", [StringName(spec.id), StringName(caster_slot), StringName(pid)], t)


## The target slots of a projectile entry (empty when none of them is spawned on the stage).
func _projectile_targets(e: Dictionary) -> Array:
	var out := []
	if e.has("target_slots"):
		for s in e.get("target_slots", []):
			var a := _actor_for(str(s))
			if a == null:
				push_error("LuminaStage: projectile target slot '%s' is not on the stage" % str(s))
				continue
			out.append({"slot": str(s), "actor": a})
	elif e.has("target"):
		var raw := str(e.get("target"))
		var a := _actor_for(raw)
		if a == null:
			push_error("LuminaStage: projectile target '%s' is not on the stage" % raw)
		else:
			out.append({"slot": _slot_for(raw), "actor": a})
	return out


func _on_projectile_impact(world_pos: Vector3, tslot: String, caster_slot: String, entry: Dictionary, pid: String) -> void:
	# impact burst: a crisp cel star + a shockwave ring at the exact arrival point
	for style in ["star", "ring"]:
		var sp := LuminaHitSpark.new()
		sp.name = "ProjImpact_%s_%s" % [pid, style]
		_vfx_root.add_child(sp)
		var cfg := {"style": style, "scale": float(entry.get("scale", 1.0)) * (1.1 if style == "star" else 1.5)}
		if entry.has("color"):
			cfg["color"] = entry["color"]
		sp.setup(cfg, world_pos, camera, LuminaTypes.stable_hash("%s|%s|%s" % [spec.id, pid, style]))
		_vfx.append(sp)
	# knockback direction: away from the firing actor's chest
	var dir := Vector3(-LuminaTypes.slot_side(tslot), 0.0, 0.0)
	var src := _actor_for(str(entry.get("actor", "caster")))
	if src != null:
		var d := world_pos - src.get_anchor("chest")
		if d.length_squared() > 1e-6:
			dir = d.normalized()
	# multi-target volleys key each hit "<id>_<slot>", single targets key "<id>" (expected_events)
	var key := "%s_%s" % [pid, tslot] if entry.has("target_slots") else pid
	_emit("hit_frame", [StringName(spec.id), StringName(caster_slot), StringName(tslot), 1, world_pos], _tick,
		{"id": key, "strength": float(entry.get("strength", 1.0)), "tags": ["projectile"]})
	var reaction := str(entry.get("hit_reaction", ""))
	if reaction != "" and fsms.has(tslot):
		trigger_target_reaction(StringName(tslot), StringName(reaction), dir)
	if int(entry.get("hitstop_ticks", 0)) > 0:
		trigger_hitstop(int(entry["hitstop_ticks"]), [caster_slot, tslot])
	camera_rig.add_shake(_tick, 0.008, 8, 36.0)


## `aoe_sigils:` track entries — a ground magic circle + vertical cel energy pillars under
## every target slot. The `vfx_event` signal fires when the circle ignites; on the shared hit tick
## (launch + hit_tick) every target reacts synchronously (`reaction`, or `ko` for `ko_slots`).
func _spawn_aoe_sigils(t: int) -> void:
	for e in player.entries_at("aoe_sigils", t):
		if _interrupted(e, t):
			continue
		var sid := str(e.get("id", "sigil_%d" % t))
		var targets := []
		var ok := true
		for s in e.get("target_slots", []):
			var a := _actor_for(str(s))
			if a == null:
				push_error("LuminaStage: AoE sigil target slot '%s' is not on the stage" % str(s))
				ok = false
				continue
			targets.append({"slot": str(s), "actor": a})
		if not ok or targets.is_empty():
			continue
		var sig := LuminaAoeSigil.new()
		sig.name = "AoESigil_%s" % sid
		_vfx_root.add_child(sig)
		sig.setup(targets, e, camera)
		sig.impacted.connect(_on_sigil_impact.bind(sid, e))
		sig.set_impact_mode(1 if _impact == LuminaTypes.ImpactMode.BW_INK else (3 if _impact == LuminaTypes.ImpactMode.CHROMATIC_FLASH else 0))
		_vfx.append(sig)
		_emit("vfx_event", [StringName(sid), {"tick": t, "name": sid, "kind": "aoe_sigil",
			"target_slots": e.get("target_slots", [])}], t)


func _on_sigil_impact(positions: Array, sid: String, entry: Dictionary) -> void:
	var reaction := str(entry.get("reaction", "hit_heavy"))
	var ko_slots: Array = entry.get("ko_slots", [])
	for p in positions:
		var slot := str((p as Dictionary)["slot"])
		var pos: Vector3 = (p as Dictionary)["pos"]
		if entry.get("default_impact", true):
			# impact burst at every target of the sigil
			var sp := LuminaHitSpark.new()
			sp.name = "SigilImpact_%s_%s" % [sid, slot]
			_vfx_root.add_child(sp)
			var cfg := {"style": "star", "scale": 1.35}
			if entry.has("color"):
				cfg["color"] = entry["color"]
			sp.setup(cfg, pos, camera, LuminaTypes.stable_hash("%s|%s" % [sid, slot]))
			_vfx.append(sp)
		_emit("hit_frame", [StringName(spec.id), StringName(str(_roles.get("caster", ""))), StringName(slot), 1, pos], _tick,
			{"id": "%s_%s" % [sid, slot], "strength": 2.0, "tags": ["aoe"]})
		if fsms.has(slot):
			var r := "ko" if ko_slots.has(slot) else reaction
			trigger_target_reaction(StringName(slot), StringName(r), Vector3(-LuminaTypes.slot_side(slot), 0.0, 0.0), float(entry.get("knockback", 1.0)))
	if int(entry.get("hitstop_ticks", 0)) > 0:
		trigger_hitstop(int(entry["hitstop_ticks"]))
	if not entry.get("default_impact", true):
		return
	# Default ink flash and shake for sigils without authored impact effects.
	screen_fx.add_effect({"type": "impact_frame", "mode": "bw_ink", "duration": 2}, _tick)
	camera_rig.add_shake(_tick, 0.02, 14, 42.0)


## Force a combat state on the actor in `slot` — a pure visual state machine
## (no HP, no damage). `opts` mirror LuminaActorFSM.set_state: {duration, to, arc, impulse,
## afterimage, dust, spark}. Returns false for unknown states or missing slots.
func set_actor_state(slot: StringName, state: StringName, opts := {}) -> bool:
	var key := str(slot)
	if not fsms.has(key):
		push_error("LuminaStage: no actor in slot " + key)
		return false
	if not fsms[key].set_state(state, opts):
		return false
	_interrupt(key, state)
	return true


## Fire a reaction (hit_light / hit_heavy / knockdown / guard / evade / ko) on the actor
## in `slot`. `impulse`: world-space knockback direction (zero = pushed away from the enemy side).
## `knockback` scales how far (0 = flinches on the spot, for the early hits of a combo).
func trigger_target_reaction(slot: StringName, reaction: StringName, impulse := Vector3.ZERO, knockback := 1.0) -> bool:
	var key := str(slot)
	if not fsms.has(key):
		push_error("LuminaStage: no actor in slot " + key)
		return false
	if _play_opts.get("preserve_ko", false) and fsms[key].state == &"ko":
		return false
	var ok: bool = fsms[key].trigger(reaction, impulse, knockback)
	if ok:
		_interrupt(key, reaction)
		# hurt expression on flinch / KO beats — only for formation members the choreography does
		# not drive (driven actors keep their authored face track)
		var a: LuminaActor = actors[key]
		if a != null and not _slot_roles.has(key):
			match str(reaction):
				"hit_light":
					a.face.set_expression("surprised")
				"hit_heavy", "knockdown", "ko":
					a.face.set_expression("angry")
				_:
					pass
	return ok


## Effects with a shader clock of their own (Effekseer's scrolling / distorting materials) follow the
## stage's tick rather than the engine's frame time, so the same tick renders the same frame.
func _drive_effect_clock(t: int) -> void:
	if not Engine.has_singleton("EffekseerSystem"):
		return
	var sys := Engine.get_singleton("EffekseerSystem")
	if sys.has_method("set_time"):
		sys.call("set_manual_time", true)
		sys.call("set_time", float(t) / 60.0)


## A fighter who has just gone down for good loses what was not held on to.
func _loosen() -> void:
	for key in fsms:
		if fsms[key].state != &"ko" or _loosened.has(key) or not actors.has(key) or fsms[key].lying():
			continue
		_loosened[key] = true
		var a: LuminaActor = actors[key]
		if a.rig_kind == "generic":
			continue
		var lt := LuminaLooseThings.new()
		lt.name = "Loose_" + str(key)
		_vfx_root.add_child(lt)
		lt.setup(a, _formation_origin(key).y)
		_vfx.append(lt)


func _step_vfx() -> void:
	_loosen()
	var alive: Array = []
	for n in _vfx:
		if not is_instance_valid(n):
			continue
		n.call("step_tick")
		if n.call("is_finished"):
			n.queue_free()
		else:
			alive.append(n)
	_vfx = alive
	var live: Array = []
	for c in _cutins:
		if not is_instance_valid(c):
			continue
		(c as LuminaCutinOverlay).step_tick()
		if (c as LuminaCutinOverlay).is_finished():
			c.queue_free()
		else:
			live.append(c)
	_cutins = live


## A host mixer reconciles this snapshot after stepping or seeking. No one-shot replay.
func active_audio_loops() -> Array:
	var out := []
	for loop in _audio_loops:
		var actor: LuminaActor = actors[loop.slot]
		var item := loop.duplicate()
		item.position = actor.get_anchor("chest")
		item.elapsed_ticks = _tick - loop.start_tick
		out.append(item)
	return out


func _stop_actor_loops(slot: String, cue := "") -> void:
	for i in range(_audio_loops.size()-1, -1, -1):
		var loop := _audio_loops[i]
		if loop.slot == slot and (cue == "" or cue == loop.cue):
			_audio_loops.remove_at(i)


## The hit a target dies of when the host names it in `ko_slots`: the one marked `fatal: true`, else the last hit of the skill. Death
## takes the place of whatever that hit does to somebody who lives (a flinch, a knockdown) and keeps its `knockback`.
func _fatal_hit() -> Dictionary:
	var last := {}
	for e in spec.track("events"):
		if str(e.get("type")) == "hit_frame":
			if e.get("fatal", false):
				return e
			if last.is_empty() or int(e.t) >= int(last.t):
				last = e
	return last


func _fire_events(t: int) -> void:
	for e in player.entries_at("events", t):
		if _interrupted(e, t):
			continue
		var role := str(e.get("actor", e.get("source", "caster")))
		match str(e.get("type")):
			"hit_frame":
				var src := _slot_for(str(e.get("source", "caster")))
				# Explicit target keeps legacy single-signal + reaction-list semantics.
				var multi: bool = e.has("target_slots") and not e.has("target")
				var slots: Array = e.target_slots if multi else [_slot_for(str(e.get("target","target")))]
				for dst in slots:
					var tgt: LuminaActor = actors.get(dst)
					if tgt == null:
						continue
					var key := str(e.get("id","")) + ("_" + str(dst) if multi else "")
					_emit("hit_frame", [StringName(spec.id), StringName(src), StringName(dst), int(e.get("hit_index",1)), tgt.get_anchor("chest")], t,
						{"id":key, "strength":float(e.get("strength",1.0)), "tags":e.get("tags",[])})
				if int(e.get("hitstop_ticks",0)) > 0:
					trigger_hitstop(int(e.hitstop_ticks), [src] + slots)
				var dying: Array = _play_opts.get("ko_slots", []) if e == _fatal_hit() else []
				if e.has("target_reaction") or not dying.is_empty():
					var source: LuminaActor = actors.get(src)
					for dst in e.get("target_slots",slots):
						var victim: LuminaActor = actors.get(dst)
						if source == null or victim == null:
							continue
						var direction := victim.get_anchor("chest") - source.get_anchor("chest")
						var reaction := "ko" if dying.any(func(s: Variant) -> bool: return str(s) == str(dst)) else str(e.get("target_reaction", ""))
						if reaction == "":
							continue
						trigger_target_reaction(StringName(dst), StringName(reaction), direction.normalized(), float(e.get("knockback", 1.0)))
			"sfx_loop":
				var slot := _slot_for(role)
				if actors.has(slot) and fsms[slot].state != &"ko":
					_stop_actor_loops(slot, e.cue)
					_audio_loops.append({"slot": slot, "cue": e.cue, "start_tick": t,
						"end_tick": mini(spec.duration_ticks, t + int(e.duration_ticks))})
			"sfx_cue":
				var a: LuminaActor = actors.get(_slot_for(role))
				_emit("sfx_cue", [StringName(str(e.get("cue"))), a.get_anchor("chest") if a != null else Vector3.ZERO], t)
			"vfx_event":
				var a2 := _actor_for(role)
				_emit("vfx_event", [StringName(str(e.get("name"))), {"tick": t, "actor": _slot_for(role),
					"world_pos": a2.get_anchor("chest") if a2 != null else Vector3.ZERO}], t)
			"projectile_spawn":
				var pid := str(e.get("projectile_id", e.get("id", "projectile")))
				var from := resolve_anchor("caster.chest")
				var to := resolve_anchor(str(e.get("to", "target.chest")))
				var p := LuminaHitSpark.new()
				p.name = "Projectile_%d" % t
				_vfx_root.add_child(p)
				p.setup({"style": "projectile", "color": e.get("color", [1.0, 0.8, 0.4, 1.0]), "scale": float(e.get("scale", 1.0))}, from, camera, t)
				p.set_travel(from, to, int(e.get("travel_ticks", 12)))
				_vfx.append(p)
				_emit("projectile_spawned", [StringName(spec.id), StringName(str(_roles["caster"])), StringName(pid)], t)


func _emit(sig: String, args: Array, t: int, extra := {}) -> void:
	if _silent:
		return
	var rec := {"tick": t, "signal": sig, "args": _plain(args)}
	if not extra.is_empty():
		rec["extra"] = _plain(extra)
	trace.append(rec)
	callv("emit_signal", [StringName(sig)] + args)


static func _plain(v: Variant) -> Variant:
	if v is Vector3:
		return LuminaTypes.round_vec3(v)
	if v is StringName:
		return str(v)
	if v is Array:
		var out := []
		for x in v:
			out.append(_plain(x))
		return out
	if v is Dictionary:
		var d := {}
		for k in v:
			d[str(k)] = _plain(v[k])
		return d
	if v is float:
		return snappedf(v, 0.0001)
	return v


## A compact deterministic snapshot of the stage (capture determinism checks and events.json).
func snapshot() -> Dictionary:
	var a := {}
	for key in actors:
		var act: LuminaActor = actors[key]
		var fsm: LuminaActorFSM = fsms.get(key)
		a[key] = {"pose": act.pose_digest(), "root": LuminaTypes.round_vec3(act.global_position),
			"expression": act.face.current_expression, "skin": str(act.skin_id), "weapon": act.get_weapon_id(),
			"attachments": act.get_attachment_ids(),
			"offhand_error": snappedf(act.grip.last_offhand_error, 0.0001), "smear": snappedf(act.smear, 0.0001),
			"opacity": snappedf(act._actor_opacity, 0.0001),
			"fsm": str(fsm.state) if fsm != null else "", "fsm_offset": LuminaTypes.round_vec3(fsm.offset) if fsm != null else [0, 0, 0]}
	var cam := camera.global_transform
	return {"tick": _tick, "actors": a, "camera": {"pos": LuminaTypes.round_vec3(cam.origin), "fov": snappedf(camera.fov, 0.001),
		"forward": LuminaTypes.round_vec3(-cam.basis.z)}, "screen_fx": screen_fx.state(), "vfx_active": _vfx.size(),
		"cutins_active": _cutins.size(), "hero_light": LuminaTypes.round_vec3(hero_light.get_light_direction()),
		"hitstop": _hitstop.duplicate()}
