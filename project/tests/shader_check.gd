# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Compiles every Lumina shader (and every material-factory variant) under the current renderer
## and the contour compute shader through glslang. Exit 0 iff all compile.

func _init() -> void:
	var bad := 0
	var dir := "res://addons/lumina/rendering/shaders/"
	for f in DirAccess.get_files_at(dir):
		if f.ends_with(".gdshader"):
			var s := load(dir + f) as Shader
			var n := s.get_shader_uniform_list().size() if s != null else 0
			print("%-34s uniforms=%d" % [f, n])
			if n == 0:
				bad += 1
	for defs in [["LUMINA_DOUBLE_SIDED"], ["LUMINA_ALPHA_SCISSOR"], ["LUMINA_ALPHA_BLEND"], ["LUMINA_DOUBLE_SIDED", "LUMINA_ALPHA_BLEND"]]:
		var v := LuminaMaterialFactory.shader_variant(LuminaMaterialFactory.CEL_SHADER, PackedStringArray(defs))
		var n2 := v.get_shader_uniform_list().size()
		print("cel variant %-40s uniforms=%d" % [str(defs), n2])
		if n2 == 0:
			bad += 1
	var rd := load(dir + "lumina_contour.glsl") as RDShaderFile
	var err := rd.get_spirv().compile_error_compute if rd != null else "not imported"
	print("lumina_contour.glsl spirv: ", "ok" if err == "" else err)
	if err != "":
		bad += 1
	print("shader_check: %d failures" % bad)
	quit(1 if bad else 0)
