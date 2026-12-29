# SPDX-License-Identifier: MPL-2.0
class_name LuminaFlipbook
extends Node3D
## FX system flipbook (`type: flipbook` vfx entries): a cel sprite-sheet animation on a quad.
##
## cfg: sheet (name of an atlas in the FX texture folders, e.g. "ink_burst"), at (anchor), offset
## ([x, y, z] m from the anchor), size ([w, h] m), orient (billboard = faces the camera, upright =
## turns with the camera's yaw only, so pillars and flames stay vertical, ground = lies on the floor),
## fps (sheet frames per second, held between frames — limited animation like the bodies), loop,
## duration (ticks alive), fade_ticks, color (tint), ink_color, glow, alpha (0..1 overall opacity),
## follow (default true: when the anchor is on an actor the sheet moves with it every tick, and
## `offset` is in that actor's frame — +z toward whoever it faces — so a barrier sits in front of its
## defender and an aura stays on a dashing caster).
##
## A sheet is `<name>.png` with a sidecar `<name>.sheet.json` {cols, rows, frames}; folders are
## searched like presets (built-in res://addons/lumina/fx/textures, then host folders).

const SHADER := "res://addons/lumina/rendering/shaders/lumina_flipbook.gdshader"
const BUILTIN_TEXTURES := "res://addons/lumina/fx/textures"

static var _extra_dirs: Array = []
static var _sheet_cache := {}

var duration := 30
var fps := 24.0
var loop := false
var fade_ticks := 6
var frames := 16
var orient := "billboard"
var offset := Vector3.ZERO
var anchor := Vector3.ZERO
var alpha := 1.0
var age := -1
var _follow: LuminaActor
var _follow_anchor := "root"
var _mat: ShaderMaterial
var _quad: MeshInstance3D
var _camera: Camera3D


static func add_texture_path(dir: String) -> void:
	if not _extra_dirs.has(dir):
		_extra_dirs.append(dir)


## {texture, cols, rows, frames} for a sheet name, or {} when it cannot be found.
static func find_sheet(sheet_name: String) -> Dictionary:
	if _sheet_cache.has(sheet_name):
		return _sheet_cache[sheet_name]
	for d in [BUILTIN_TEXTURES] + _extra_dirs:
		var png: String = (d as String).path_join(sheet_name + ".png")
		var meta: String = (d as String).path_join(sheet_name + ".sheet.json")
		if not FileAccess.file_exists(meta):
			continue
		var info: Variant = JSON.parse_string(FileAccess.get_file_as_string(meta))
		var tex := LuminaBundleLoader.load_texture(d, sheet_name + ".png")
		if tex == null or not info is Dictionary:
			continue
		var out := {"texture": tex, "cols": int(info.get("cols", 4)), "rows": int(info.get("rows", 4)),
			"frames": int(info.get("frames", 16))}
		_sheet_cache[sheet_name] = out
		return out
	return {}


func setup(cfg: Dictionary, anchor_pos: Vector3, cam: Camera3D, actor: LuminaActor = null, anchor_name := "root") -> bool:
	var sh := find_sheet(str(cfg.get("sheet", "")))
	if sh.is_empty():
		push_error("LuminaFlipbook: no sheet '%s' in the FX texture folders" % cfg.get("sheet"))
		return false
	duration = maxi(1, int(cfg.get("duration", 30)))
	fps = maxf(1.0, float(cfg.get("fps", 24.0)))
	loop = bool(cfg.get("loop", false))
	fade_ticks = clampi(int(cfg.get("fade_ticks", 6)), 1, duration)
	frames = int(sh["frames"])
	orient = str(cfg.get("orient", "billboard"))
	offset = LuminaTypes.vec3(cfg.get("offset", [0.0, 0.0, 0.0]))
	anchor = anchor_pos
	alpha = clampf(float(cfg.get("alpha", 1.0)), 0.0, 1.0)
	if bool(cfg.get("follow", true)) and actor != null:
		_follow = actor
		_follow_anchor = anchor_name
	_camera = cam
	top_level = true
	var size: Array = cfg.get("size", [1.2, 1.2])
	_mat = ShaderMaterial.new()
	_mat.shader = LuminaTypes.shader(SHADER)
	_mat.set_shader_parameter("sheet", sh["texture"])
	_mat.set_shader_parameter("grid", Vector2(float(sh["cols"]), float(sh["rows"])))
	_mat.set_shader_parameter("tint", LuminaTypes.srgb_color(cfg.get("color", [1.0, 1.0, 1.0, 1.0])))
	_mat.set_shader_parameter("ink_color", LuminaTypes.srgb_color(cfg.get("ink_color", [0.06, 0.04, 0.1, 1.0])))
	_mat.set_shader_parameter("glow", float(cfg.get("glow", 0.0)))
	_quad = MeshInstance3D.new()
	var q := QuadMesh.new()
	q.size = Vector2(float(size[0]), float(size[1]))
	# upright sheets grow from their base; billboards and ground sheets are centred
	if orient == "upright":
		q.center_offset = Vector3(0.0, float(size[1]) * 0.5, 0.0)
	_quad.mesh = q
	_quad.material_override = _mat
	_quad.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_quad)
	step_tick()
	return true


func step_tick() -> void:
	age += 1
	var f := floorf(float(age) * fps / 60.0)
	f = fmod(f, float(frames)) if loop else minf(f, float(frames - 1))
	_mat.set_shader_parameter("frame", f)
	var left := float(duration - age)
	var fade := ceilf(clampf(left / float(fade_ticks), 0.0, 1.0) * 3.0) / 3.0
	_mat.set_shader_parameter("opacity", fade * alpha)
	var off := offset
	if _follow != null and is_instance_valid(_follow):
		anchor = _follow.get_anchor(_follow_anchor)
		var fwd := _follow.get_forward()
		var right := Vector3.UP.cross(fwd).normalized()
		off = right * offset.x + Vector3.UP * offset.y + fwd * offset.z
	var b := Basis.IDENTITY
	if _camera != null and is_instance_valid(_camera):
		var cb := _camera.global_basis
		if orient == "billboard":
			b = cb
		elif orient == "upright":
			b = Basis(Vector3.UP, atan2(-cb.z.x, -cb.z.z))
	if orient == "ground":
		b = Basis(Vector3.RIGHT, -PI * 0.5)
	global_transform = Transform3D(b, anchor + off + (Vector3(0.0, 0.02, 0.0) if orient == "ground" else Vector3.ZERO))


func is_finished() -> bool:
	return age >= duration


func set_impact_mode(mode: int) -> void:
	if _mat != null:
		_mat.set_shader_parameter("impact_mode", mode)
