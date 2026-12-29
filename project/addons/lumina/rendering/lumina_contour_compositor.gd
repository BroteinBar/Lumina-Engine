# SPDX-License-Identifier: MPL-2.0
@tool
class_name LuminaContourCompositor
extends CompositorEffect
## Forward+ contact-contour + depth-tested rim pass (see shaders/lumina_contour.glsl).
##
## Use `LuminaContourCompositor.attach_to_camera(camera, preset)`. Requires Forward+ storage images. On other renderers
## (`--headless`, Mobile, Compatibility) the effect is created disabled and every callback is a
## no-op, so the same stage code runs in CI.

const SHADER_PATH := "res://addons/lumina/rendering/shaders/lumina_contour.glsl"
const PRESETS := {
	"clean_cel": {"contour_strength": 0.35, "depth_threshold": 0.02, "rim_strength": 0.25, "rim_px": 2.0,
		"ink_color": Color(0.12, 0.07, 0.12)},
	"bold_ink": {"contour_strength": 0.85, "depth_threshold": 0.012, "rim_strength": 0.4, "rim_px": 3.0,
		"ink_color": Color(0.05, 0.02, 0.05)},
}

@export_range(0.0, 1.0) var contour_strength := 0.35
@export var depth_threshold := 0.02
@export var ink_color := Color(0.12, 0.07, 0.12)
@export var rim_color := Color(1.0, 0.97, 0.92)
@export_range(0.0, 1.0) var rim_strength := 0.25
@export var rim_px := 2.0
@export var far_cutoff := 80.0
## Screen-space direction toward the hero light, updated by LuminaStage every tick.
var light_dir_screen := Vector2(0.7, -0.7)
## 1 as usual, 0 in total darkness, where neither the ink nor the lit edge is seen. Set by LuminaStage every tick.
var light_left := 1.0

var _rd: RenderingDevice
var _shader := RID()
var _pipeline := RID()
var _sampler := RID()


func _init() -> void:
	effect_callback_type = EFFECT_CALLBACK_TYPE_POST_OPAQUE
	access_resolved_depth = true
	_rd = RenderingServer.get_rendering_device()
	if not is_supported():
		enabled = false
		return
	RenderingServer.call_on_render_thread(_create_resources)


static func attach_to_camera(camera: Camera3D, preset := "clean_cel") -> LuminaContourCompositor:
	var fx := LuminaContourCompositor.new()
	fx.apply_preset(preset)
	if camera == null:
		return fx
	fx.configure_for_msaa(camera.get_viewport().msaa_3d != Viewport.MSAA_DISABLED if camera.get_viewport() != null else false)
	var comp: Compositor = camera.compositor if camera.compositor != null else Compositor.new()
	var effects: Array[CompositorEffect] = comp.compositor_effects
	effects.append(fx)
	comp.compositor_effects = effects
	camera.compositor = comp
	return fx


static func is_supported() -> bool:
	return RenderingServer.get_rendering_device() != null and RenderingServer.get_current_rendering_method() == "forward_plus"


## Where in the frame the pass runs. Without MSAA it runs right after the opaque pass, so
## transparent VFX (slash ribbons, sparks) stay on top of the ink. With MSAA, Forward+ renders into a
## multisampled colour buffer and resolves it again after the transparent pass, which silently
## discards anything written at POST_OPAQUE (verified on RADV: a full-screen red fill at POST_OPAQUE
## left 0% of the 2x-MSAA frame red, 100% without MSAA). So under MSAA the pass runs after the
## resolve (POST_TRANSPARENT); its depth-only contours can then also cross a transparent effect that
## sits over a character edge.
func configure_for_msaa(msaa_enabled: bool) -> void:
	effect_callback_type = EFFECT_CALLBACK_TYPE_POST_TRANSPARENT if msaa_enabled else EFFECT_CALLBACK_TYPE_POST_OPAQUE


func apply_preset(preset: String) -> void:
	var p: Dictionary = PRESETS.get(preset, PRESETS["clean_cel"])
	contour_strength = p["contour_strength"]
	depth_threshold = p["depth_threshold"]
	rim_strength = p["rim_strength"]
	rim_px = p["rim_px"]
	ink_color = p["ink_color"]


func _create_resources() -> void:
	var file := load(SHADER_PATH) as RDShaderFile
	if file == null:
		push_error("LuminaContourCompositor: cannot load " + SHADER_PATH)
		enabled = false
		return
	var spirv := file.get_spirv()
	if spirv.compile_error_compute != "":
		push_error("LuminaContourCompositor: " + spirv.compile_error_compute)
		enabled = false
		return
	_shader = _rd.shader_create_from_spirv(spirv)
	_pipeline = _rd.compute_pipeline_create(_shader)
	var ss := RDSamplerState.new()
	ss.min_filter = RenderingDevice.SAMPLER_FILTER_NEAREST
	ss.mag_filter = RenderingDevice.SAMPLER_FILTER_NEAREST
	_sampler = _rd.sampler_create(ss)


func _notification(what: int) -> void:
	if what == NOTIFICATION_PREDELETE and _rd != null:
		for rid in [_pipeline, _shader, _sampler]:
			if rid.is_valid():
				_rd.free_rid(rid)


func _render_callback(_callback_type: int, render_data: RenderData) -> void:
	if _rd == null or not _pipeline.is_valid():
		return
	var buffers := render_data.get_render_scene_buffers() as RenderSceneBuffersRD
	var scene_data := render_data.get_render_scene_data()
	if buffers == null or scene_data == null:
		return
	var size := buffers.get_internal_size()
	if size.x == 0 or size.y == 0:
		return
	var groups := Vector3i((size.x - 1) / 8 + 1, (size.y - 1) / 8 + 1, 1)
	for view in buffers.get_view_count():
		var inv := scene_data.get_view_projection(view).inverse()
		var cam := scene_data.get_cam_transform()
		var up := Vector4(cam.basis.x.y, cam.basis.y.y, cam.basis.z.y, cam.origin.y)
		var height := Vector4(up.dot(inv.x), up.dot(inv.y), up.dot(inv.z), up.dot(inv.w))
		var pc := PackedFloat32Array([
			size.x, size.y, contour_strength, depth_threshold,
			ink_color.r * light_left, ink_color.g * light_left, ink_color.b * light_left, 1.0,
			rim_color.r * light_left, rim_color.g * light_left, rim_color.b * light_left, rim_strength,
			light_dir_screen.x, light_dir_screen.y, rim_px, far_cutoff,
			inv.x.z, inv.y.z, inv.z.z, inv.w.z,
			inv.x.w, inv.y.w, inv.z.w, inv.w.w,
			height.x, height.y, height.z, height.w,
		])
		var u_color := RDUniform.new()
		u_color.uniform_type = RenderingDevice.UNIFORM_TYPE_IMAGE
		u_color.binding = 0
		u_color.add_id(buffers.get_color_layer(view))
		var u_depth := RDUniform.new()
		u_depth.uniform_type = RenderingDevice.UNIFORM_TYPE_SAMPLER_WITH_TEXTURE
		u_depth.binding = 1
		u_depth.add_id(_sampler)
		u_depth.add_id(buffers.get_depth_layer(view))
		var uset := UniformSetCacheRD.get_cache(_shader, 0, [u_color, u_depth])
		if not uset.is_valid():
			continue
		var bytes := pc.to_byte_array()
		var cl := _rd.compute_list_begin()
		_rd.compute_list_bind_compute_pipeline(cl, _pipeline)
		_rd.compute_list_bind_uniform_set(cl, uset, 0)
		_rd.compute_list_set_push_constant(cl, bytes, bytes.size())
		_rd.compute_list_dispatch(cl, groups.x, groups.y, groups.z)
		_rd.compute_list_end()
