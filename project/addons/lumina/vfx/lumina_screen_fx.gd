# SPDX-License-Identifier: MPL-2.0
class_name LuminaScreenFx
extends CanvasLayer
## Screen-space anime overlay driven by the stage tick: impact frames, speed lines, letterbox,
## flash, vignette, dim, and `screen_cut`: the picture sliced in two along a line, its halves sliding apart and home again. Each effect is (start tick, duration) data evaluated per tick, so seeking
## and replaying give identical frames.

const SHADER := "res://addons/lumina/rendering/shaders/lumina_screen_fx.gdshader"

var rect: ColorRect
var mat: ShaderMaterial
var _effects: Array = []   # Dictionary per effect
var _tick := 0


func _init() -> void:
	layer = 50
	rect = ColorRect.new()
	rect.name = "ScreenFx"
	rect.set_anchors_preset(Control.PRESET_FULL_RECT)
	rect.mouse_filter = Control.MOUSE_FILTER_IGNORE
	mat = ShaderMaterial.new()
	mat.shader = LuminaTypes.shader(SHADER)
	rect.material = mat
	add_child(rect)


func clear() -> void:
	_effects.clear()
	_tick = 0
	_apply()


func add_effect(entry: Dictionary, tick: int) -> void:
	var e := entry.duplicate()
	e["start"] = tick
	_effects.append(e)


## Impact-frame mode active at the current tick (0 = none).
func impact_mode() -> int:
	for e in _effects:
		if str(e.get("type")) == "impact_frame" and _active(e):
			return int(LuminaTypes.IMPACT_MODE_NAMES.get(str(e.get("mode", "bw_ink")), 1))
	return 0


func _active(e: Dictionary) -> bool:
	return _tick >= int(e["start"]) and _tick < int(e["start"]) + int(e.get("duration", 1))


func step_to(tick: int) -> void:
	_tick = tick
	_apply()


func _apply() -> void:
	var impact := 0
	var speed := 0.0
	var speed_mode := 0
	var speed_dir := Vector2(1, 0)
	var speed_col := Color(1, 1, 1, 0.85)
	var letterbox := 0.0
	var flash := 0.0
	var flash_col := Color(1, 1, 1, 1)
	for e in _effects:
		var start := int(e["start"])
		var dur := int(e.get("duration", 1))
		var age := _tick - start
		if age < 0 or age >= dur:
			continue
		match str(e.get("type")):
			"impact_frame":
				impact = int(LuminaTypes.IMPACT_MODE_NAMES.get(str(e.get("mode", "bw_ink")), 1))
			"speedlines":
				speed = maxf(speed, float(e.get("intensity", 0.8)) * (1.0 - float(age) / float(dur) * 0.4))
				speed_mode = 0 if str(e.get("style", "radial")) == "radial" else 1
				var a := deg_to_rad(float(e.get("direction_deg", 0.0)))
				speed_dir = Vector2(cos(a), -sin(a))
				speed_col = LuminaTypes.srgb_color(e.get("color", [1, 1, 1, 0.85]))
			"letterbox":
				var amount := float(e.get("amount", 0.1))
				var ein := maxi(1, int(e.get("ease_in_ticks", 8)))
				var eout := maxi(1, int(e.get("ease_out_ticks", 8)))
				var k := minf(LuminaTypes.ease("ease_out", float(age) / float(ein)), LuminaTypes.ease("ease_in_out", float(dur - age) / float(eout)))
				letterbox = maxf(letterbox, amount * k)
			"flash":
				flash = maxf(flash, float(e.get("alpha", 0.7)) * (1.0 - float(age) / float(dur)))
				flash_col = LuminaTypes.srgb_color(e.get("color", [1, 1, 1, 1]))
	var cut := _cut_now()
	for k in cut:
		mat.set_shader_parameter(k, cut[k])
	mat.set_shader_parameter("impact_frame", 1.0 if impact > 0 else 0.0)
	mat.set_shader_parameter("impact_mode", impact)
	mat.set_shader_parameter("speed_lines", speed)
	mat.set_shader_parameter("speed_line_mode", speed_mode)
	mat.set_shader_parameter("speed_line_dir", speed_dir)
	mat.set_shader_parameter("speed_line_color", speed_col)
	mat.set_shader_parameter("letterbox", letterbox)
	mat.set_shader_parameter("flash", flash)
	mat.set_shader_parameter("flash_color", flash_col)
	mat.set_shader_parameter("time", float(_tick) / 60.0)
	rect.visible = impact > 0 or speed > 0.0 or letterbox > 0.0 or flash > 0.0 or float(cut["cut_drawn"]) > 0.0


## `screen_cut`: angle_deg (0 lies flat, positive rises to the right), through [x, y] (0..1 of the picture), draw_ticks (the
## line runs across), hold (it only glows), open_ticks (the halves slide by `slide` and part by `gap`, in picture heights),
## close_ticks (home again at the end; 0: it stays open until its last tick), color, glow_color.
func _cut_now() -> Dictionary:
	var out := {"cut_drawn": 0.0}
	for e in _effects:
		if str(e.get("type")) != "screen_cut" or not _active(e):
			continue
		var age := float(_tick - int(e["start"]))
		var dur := float(e.get("duration", 1))
		var draw := maxf(1.0, float(e.get("draw_ticks", 3)))
		var opens := draw + float(e.get("hold", 0))
		var close := float(e.get("close_ticks", 0))
		var k := LuminaTypes.ease("ease_out", clampf((age - opens) / maxf(1.0, float(e.get("open_ticks", 12))), 0.0, 1.0))
		var heals := 1.0                                        # the line thins away as the halves come home
		if close > 0.0:
			heals = 1.0 - LuminaTypes.ease("ease_in", clampf((age - (dur - close)) / close, 0.0, 1.0))
			k *= heals
		var a := deg_to_rad(float(e.get("angle_deg", 0.0)))
		var at: Array = e.get("through", [0.5, 0.5])
		out = {"cut_drawn": clampf((age + 1.0) / draw, 0.0, 1.0), "cut_slide": float(e.get("slide", 0.06)) * k, "cut_gap": float(e.get("gap", 0.004)) * k,
			"cut_width": float(e.get("width", 0.004)) * heals, "cut_dir": Vector2(cos(a), -sin(a)), "cut_through": Vector2(float(at[0]), float(at[1])),
			"cut_color": LuminaTypes.srgb_color(e.get("color", [1, 1, 1, 1])), "cut_glow": LuminaTypes.srgb_color(e.get("glow_color", [0.3, 0.08, 1.0, 1.0]))}
	return out


func state() -> Dictionary:
	return {"impact": impact_mode(), "letterbox": snappedf(float(mat.get_shader_parameter("letterbox")), 0.0001),
		"speed_lines": snappedf(float(mat.get_shader_parameter("speed_lines")), 0.0001),
		"flash": snappedf(float(mat.get_shader_parameter("flash")), 0.0001)}
