# SPDX-License-Identifier: MPL-2.0
class_name LuminaCutinOverlay
extends CanvasLayer
## S3-style skill cut-in:
## * a full-screen dark radial speed-line backdrop that takes the stage out of the picture (nothing
##   from the battle — legs, the floor — pokes out under the panel);
## * a skewed slash banner with a gradient fill, diagonal speed lines and a white border;
## * inside it, a live 3D *telephoto* portrait (FOV 18-22) framing the caster's eyes and upper face
##   at a three-quarter angle, from a second camera in a SubViewport sharing the stage's World3D;
## * a bold skewed title card with an accent slash bar and a drop shadow, plus the character name.
## The stage gives the caster a dedicated key + rim light while the cut-in is up (see LuminaStage).
## An optional `image` (2D cut-in illustration) replaces the live portrait.

const BACKDROP_SHADER := """
shader_type canvas_item;
uniform float alpha = 0.0;
uniform vec4 inner : source_color = vec4(0.16, 0.04, 0.12, 1.0);
uniform vec4 outer : source_color = vec4(0.02, 0.01, 0.04, 1.0);
uniform vec4 line_color : source_color = vec4(0.95, 0.35, 0.5, 1.0);
uniform float time = 0.0;
float h11(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }
void fragment() {
	vec2 p = (UV - vec2(0.42, 0.5)) * vec2(1.78, 1.0);
	float r = length(p);
	vec3 c = mix(inner.rgb, outer.rgb, smoothstep(0.1, 1.1, r));
	float a = (atan(p.y, p.x) + PI) / (2.0 * PI) * 200.0;
	float slot = floor(a);
	float h = h11(slot + floor(time * 20.0) * 5.0);
	float line = step(0.72, h) * step(0.3 + h * 0.2, r) * step(abs(fract(a) - 0.5), 0.12);
	c = mix(c, line_color.rgb, line * 0.55);
	COLOR = vec4(c, alpha);
}
"""

var actor: LuminaActor
var entry: Dictionary = {}
var start_tick := 0
var duration := 24
var viewport: SubViewport
var portrait_camera: Camera3D

var _root: Node2D
var _backdrop: ColorRect
var _backdrop_mat: ShaderMaterial
var _lines: Array = []
var _age := 0
var _size := Vector2(1600, 900)
var _banner_w := 0.0


func setup(a: LuminaActor, e: Dictionary, tick: int, screen_size: Vector2) -> void:
	actor = a
	entry = e
	start_tick = tick
	duration = maxi(1, int(e.get("duration", 24)))
	_size = screen_size if screen_size.x > 0 else _size
	layer = 60   # above LuminaScreenFx (50): the banner is a panel on top of everything

	_backdrop = ColorRect.new()
	_backdrop.position = Vector2.ZERO
	_backdrop.size = _size
	_backdrop.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_backdrop_mat = ShaderMaterial.new()
	_backdrop_mat.shader = LuminaTypes.shader_from_code(BACKDROP_SHADER)
	var banner_col := LuminaTypes.srgb_color(e.get("banner_color", [0.55, 0.04, 0.18, 0.92]))
	_backdrop_mat.set_shader_parameter("inner", banner_col.darkened(0.55))
	_backdrop_mat.set_shader_parameter("line_color", banner_col.lightened(0.35))
	_backdrop.material = _backdrop_mat
	add_child(_backdrop)

	_root = Node2D.new()
	add_child(_root)
	var skew := tan(deg_to_rad(float(e.get("skew_deg", -12.0))))
	var h := _size.y * 0.40
	var w := _size.x * 0.66
	_banner_w = w
	var y0 := _size.y * 0.27
	var shear := h * skew
	var shape := PackedVector2Array([Vector2(0, y0), Vector2(w, y0), Vector2(w + shear, y0 + h), Vector2(shear, y0 + h)])
	var banner := Polygon2D.new()
	banner.polygon = shape
	banner.vertex_colors = PackedColorArray([banner_col.lightened(0.25), banner_col.darkened(0.15), banner_col.darkened(0.55), banner_col.darkened(0.1)])
	_root.add_child(banner)

	# diagonal speed lines inside the banner, behind the portrait
	var sl: Dictionary = e.get("speedlines", {})
	var rng := RandomNumberGenerator.new()
	rng.seed = LuminaTypes.stable_hash(str(e.get("title", "cutin")))
	var line_col := LuminaTypes.srgb_color(sl.get("color", [1, 1, 1, 0.9]))
	line_col.a *= 0.55
	var lines_root := Node2D.new()
	_root.add_child(lines_root)
	for i in int(26 * float(sl.get("intensity", 0.9))):
		var ln := Line2D.new()
		ln.width = rng.randf_range(1.0, 3.0)
		ln.default_color = line_col
		var y := y0 + rng.randf_range(0.03, 0.97) * h
		var x0 := rng.randf_range(0.0, w * 0.7)
		ln.points = PackedVector2Array([Vector2(x0, y), Vector2(x0 + rng.randf_range(0.12, 0.3) * w, y - 0.08 * h)])
		ln.set_meta("speed", rng.randf_range(0.004, 0.009) * w)
		lines_root.add_child(ln)
		_lines.append(ln)

	viewport = SubViewport.new()
	viewport.size = Vector2i(int(w), int(h))
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	viewport.transparent_bg = true
	viewport.msaa_3d = Viewport.MSAA_4X
	add_child(viewport)
	portrait_camera = Camera3D.new()
	var fc: Dictionary = e.get("face_camera", {})
	portrait_camera.fov = clampf(float(fc.get("fov", 20.0)), 18.0, 22.0)   # telephoto portrait lens
	portrait_camera.near = 0.02
	# its own transparent environment: the banner's gradient shows behind the head, not the stage sky
	var penv := Environment.new()
	penv.background_mode = Environment.BG_CLEAR_COLOR
	penv.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	penv.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	portrait_camera.environment = penv
	portrait_camera.cull_mask = 0xFFFFF & ~2   # no stage set (LuminaStage.SET_LAYER) behind the face
	viewport.add_child(portrait_camera)
	portrait_camera.current = true

	var portrait := Polygon2D.new()
	portrait.polygon = shape
	var image_path := str(e.get("image", "")) if e.get("image") != null else ""
	var tex: Texture2D = null
	if image_path != "" and FileAccess.file_exists(image_path):
		var img := Image.load_from_file(image_path)
		if img != null and not img.is_empty():
			tex = ImageTexture.create_from_image(img)
	portrait.texture = tex if tex != null else viewport.get_texture()
	portrait.uv = PackedVector2Array([Vector2(0, 0), Vector2(w, 0), Vector2(w, h), Vector2(0, h)]) if tex == null else \
		PackedVector2Array([Vector2(0, 0), Vector2(tex.get_width(), 0), Vector2(tex.get_width(), tex.get_height()), Vector2(0, tex.get_height())])
	_root.add_child(portrait)

	var border := Line2D.new()
	border.points = shape + PackedVector2Array([shape[0]])
	border.width = 7.0
	border.joint_mode = Line2D.LINE_JOINT_SHARP
	border.default_color = LuminaTypes.srgb_color(e.get("border_color", [1, 1, 1, 1]))
	_root.add_child(border)
	_title_card(str(e.get("title", "")), str(e.get("name", "")), Vector2(maxf(shear, 0.0) + w * 0.06, y0 + h - 18.0), banner_col)


## Bold skewed title: an accent slash bar, a drop-shadowed heavy title, and the name tag above it.
func _title_card(title: String, char_name: String, pos: Vector2, accent: Color) -> void:
	var card := Node2D.new()
	card.position = pos
	card.skew = deg_to_rad(-14.0)
	_root.add_child(card)
	var bar := Polygon2D.new()
	bar.polygon = PackedVector2Array([Vector2(-20, -12), Vector2(_banner_w * 0.62, -12), Vector2(_banner_w * 0.62 - 26, 6), Vector2(-46, 6)])
	bar.color = accent.lightened(0.45)
	card.add_child(bar)
	var font := FontVariation.new()
	font.base_font = ThemeDB.fallback_font
	font.variation_embolden = 1.1
	var t := Label.new()
	t.text = title
	t.position = Vector2(0, -78)
	t.add_theme_font_override("font", font)
	t.add_theme_font_size_override("font_size", 58)
	t.add_theme_color_override("font_color", Color.WHITE)
	t.add_theme_color_override("font_outline_color", accent.darkened(0.7))
	t.add_theme_constant_override("outline_size", 12)
	t.add_theme_color_override("font_shadow_color", Color(0, 0, 0, 0.65))
	t.add_theme_constant_override("shadow_offset_x", 6)
	t.add_theme_constant_override("shadow_offset_y", 6)
	card.add_child(t)
	var n := Label.new()
	n.text = char_name.to_upper()
	n.position = Vector2(6, -106)
	n.add_theme_font_override("font", font)
	n.add_theme_font_size_override("font_size", 22)
	n.add_theme_color_override("font_color", accent.lightened(0.6))
	n.add_theme_color_override("font_outline_color", Color(0.05, 0.0, 0.03))
	n.add_theme_constant_override("outline_size", 6)
	card.add_child(n)


func is_finished() -> bool:
	return _age >= duration


## 0..1 visibility envelope (slide in / hold / slide out).
func envelope() -> float:
	var sin_t := maxi(1, int(entry.get("slide_in_ticks", 5)))
	var sout_t := maxi(1, int(entry.get("slide_out_ticks", 5)))
	return minf(LuminaTypes.ease("ease_out", float(_age) / float(sin_t)), LuminaTypes.ease("ease_in", float(duration - _age) / float(sout_t)))


## Advance one tick: slide, backdrop fade, speed lines, and re-aim the portrait camera.
func step_tick() -> void:
	_age += 1
	var sin_t := maxi(1, int(entry.get("slide_in_ticks", 5)))
	var sout_t := maxi(1, int(entry.get("slide_out_ticks", 5)))
	var k_in := LuminaTypes.ease("ease_out", float(_age) / float(sin_t))
	var k_out := LuminaTypes.ease("ease_in", float(duration - _age) / float(sout_t))
	var from_left := str(entry.get("anchor", "left")) == "left"
	var off := (1.0 - minf(k_in, 1.0)) * -_size.x * (1.0 if from_left else -1.0)
	off += (1.0 - minf(k_out, 1.0)) * _size.x * (1.0 if from_left else -1.0)
	_root.position = Vector2(off + (0.0 if from_left else _size.x * 0.34), 0)
	_backdrop_mat.set_shader_parameter("alpha", 0.93 * envelope())
	_backdrop_mat.set_shader_parameter("time", float(_age) / 60.0)
	for ln in _lines:
		(ln as Line2D).position = Vector2(float(ln.get_meta("speed")) * _age, -0.04 * float(ln.get_meta("speed")) * _age)
	_aim_camera()


## Three-quarter telephoto eye-strip framing: the camera sits off the caster's facing toward the
## main camera side, at the distance where the vertical field of view spans brows to chin. By default
## pulled back, lifted and offset laterally out of the weapon's sweep plane so a swinging blade can
## never swallow the portrait — the face stays razor-sharp inside the banner at every tick.
func _aim_camera() -> void:
	if actor == null or not is_instance_valid(actor) or not actor.has_bone("head"):
		return
	var fc: Dictionary = entry.get("face_camera", {})
	var eyes := actor.get_anchor("head") + Vector3(0, float(fc.get("height_offset", 0.0)) - 0.025, 0)
	var fwd := actor.get_forward()
	var dir := fwd.rotated(Vector3.UP, deg_to_rad(32.0 * (1.0 if fwd.x >= 0.0 else -1.0)))
	var strip := 0.28    # metres of face the frame's height covers (brows to chin)
	var dist := (strip * 0.5) / tan(deg_to_rad(portrait_camera.fov) * 0.5)
	var side_off := float(fc.get("side_offset", 0.24))
	var side := fwd.cross(Vector3.UP).normalized() * side_off
	var pos := eyes + dir * dist + side + Vector3(0, 0.07, 0)
	portrait_camera.global_transform = Transform3D(Basis.looking_at(eyes - pos, Vector3.UP), pos)


func get_camera_position() -> Vector3:
	return portrait_camera.global_position if portrait_camera != null and portrait_camera.is_inside_tree() else Vector3(NAN, NAN, NAN)


## Dedicated cut-in key light direction (toward the light): from the portrait camera's side and above.
func key_light_direction() -> Vector3:
	if portrait_camera == null or not portrait_camera.is_inside_tree() or actor == null:
		return Vector3(NAN, NAN, NAN)
	var to_cam := (portrait_camera.global_position - actor.get_anchor("head")).normalized()
	return (to_cam.rotated(Vector3.UP, deg_to_rad(40.0)) + Vector3(0, 0.55, 0)).normalized()
