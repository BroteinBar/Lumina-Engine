# SPDX-License-Identifier: MPL-2.0
class_name LuminaMaterialFactory
extends RefCounted
## Builds Lumina ShaderMaterials from lumina_rig.json / weapon_bundle.json material entries.
##
## Every surface gets the cel material with the ink outline as its next_pass (plus the
## hair-over-eyes pass after that for eyebrow_lash). Shader variants (double-sided, alpha scissor,
## alpha blend) are compiled once by injecting #defines and cached. Rig colours are linear RGB and
## are converted to sRGB here because `source_color` uniforms expect sRGB.

const CEL_SHADER := "res://addons/lumina/rendering/shaders/lumina_cel.gdshader"
const OUTLINE_SHADER := "res://addons/lumina/rendering/shaders/lumina_outline.gdshader"
const HAIR_OVER_EYES_SHADER := "res://addons/lumina/rendering/shaders/lumina_hair_over_eyes.gdshader"

## Style presets. `pose_fps_cap` is read by the timeline (0 = choreography's own stepping).
const STYLE_PRESETS := {
	# refined: crisp thin coloured ink (1.2-1.6 px), luminous chromatic shadows, a bright warm
	# terminator accent and a soft cool shadow-side rim so the 60/40 oblique split reads bold.
	# matte de-gloss: face / skin / cloth are crisp matte gouache — their broad sheen
	# (rims, counter-light) is scaled down to `rim_matte_scale` and the rim thinned, so only metal
	# and eye glints keep a hard bright specular.
	"clean_cel": {
		"outline_px_min": 1.2, "outline_px_max": 1.6, "outline_width_scale": 1.0, "inner_ink_scale": 1.0,
		"inner_ink_width": 1.0, "shadow_feather_scale": 1.0, "core_shadow_strength": 0.0, "z_flatten_bias": 0.0,
		"pose_fps_cap": 0, "contour": "clean_cel", "ink_value": 1.0, "shadow_value": 1.05,
		"terminator_strength": 0.45, "terminator_width": 0.035, "threshold_shift": 0.0, "gradient_strength": 0.6,
		"shadow_rim_strength": 0.22, "shadow_rim_color": Color(0.78, 0.84, 1.0),
		"rim_matte_scale": 0.28, "rim_matte_width_scale": 0.8,
	},
	# bold: heavy variable-width ink (2.2-3.0 px), darker inner creases, deep shadows with a deeper
	# high-contrast 2nd shadow core, a tighter terminator, punchy comic contrast and a stronger
	# shadow-side rim
	"bold_ink": {
		"outline_px_min": 2.2, "outline_px_max": 3.0, "outline_width_scale": 2.0, "inner_ink_scale": 1.7,
		"inner_ink_width": 2.2, "shadow_feather_scale": 0.2, "core_shadow_strength": 0.8, "z_flatten_bias": 0.15,
		"pose_fps_cap": 12, "contour": "bold_ink", "ink_value": 0.5, "shadow_value": 0.72,
		"terminator_strength": 0.35, "terminator_width": 0.025, "threshold_shift": 0.1, "gradient_strength": 0.8,
		"shadow_rim_strength": 0.32, "shadow_rim_color": Color(0.72, 0.85, 1.0),
		"rim_matte_scale": 0.6, "rim_matte_width_scale": 0.9,
	},
}

## Material profiles that read as matte hand-painted gouache: no plastic specular sheen.
const MATTE_PROFILES := ["face", "skin", "cloth"]

const COLOR_KEYS := ["albedo_color", "shadow_color", "terminator_color", "ink_color", "rim_color"]
const FLOAT_KEYS := ["shadow_threshold", "shadow_feather", "rim_width", "rim_strength", "emission_strength", "glow_strength", "wet", "albedo_texture_mix"]

## How much of the ink line is drawn. `least`: pieces smaller than this (diagonal of the rest pose, in hip heights) get none.
## The cheap line is drawn after everything solid and without a `discard`, so a phone throws away at once what a body hides, which
## is nearly all of it; `plain` also leaves out the look into the texture, so the line has one colour per material.
const OUTLINE_DETAILS := {
	"high": {"least": 0.0, "defines": []},
	"medium": {"least": 0.10, "defines": ["LUMINA_LEAN_LINE"]},
	"low": {"least": 0.30, "defines": ["LUMINA_LEAN_LINE", "LUMINA_PLAIN_LINE"]},
}

static var _shader_cache := {}


static func shader_variant(path: String, defines: PackedStringArray) -> Shader:
	var key := path + "|" + ",".join(defines)
	if _shader_cache.has(key):
		return _shader_cache[key]
	var base := load(path) as Shader
	if defines.is_empty():
		_shader_cache[key] = base
		return base
	var code := base.code
	var nl := code.find("\n")
	var header := ""
	for d in defines:
		header += "#define %s\n" % d
	var s := Shader.new()
	s.code = code.substr(0, nl + 1) + header + code.substr(nl + 1)
	_shader_cache[key] = s
	return s


## Cel material for `meta` (a rig material entry). `textures` maps "albedo"/"ilm"/"face_sdf" to
## Texture2D (or null); `profile` overrides the entry's profile string when non-empty.
static func create_material(meta: Dictionary, textures: Dictionary, profile := "") -> ShaderMaterial:
	var prof := profile if profile != "" else str(meta.get("profile", "cloth"))
	var alpha_mode := str(meta.get("alpha_mode", "OPAQUE"))
	var defines := PackedStringArray()
	if bool(meta.get("double_sided", false)):
		defines.append("LUMINA_DOUBLE_SIDED")
	if alpha_mode == "MASK":
		defines.append("LUMINA_ALPHA_SCISSOR")
	elif alpha_mode == "BLEND":
		defines.append("LUMINA_ALPHA_BLEND")
	var mat := ShaderMaterial.new()
	mat.shader = shader_variant(CEL_SHADER, defines)
	mat.resource_name = str(meta.get("name", "lumina_material"))
	mat.set_meta("lumina_entry", meta)
	mat.set_meta("lumina_profile", prof)
	mat.set_meta("lumina_shader_path", CEL_SHADER)
	mat.set_meta("lumina_defines", defines)
	mat.set_shader_parameter("profile", LuminaTypes.profile_from_string(prof))
	var albedo: Texture2D = textures.get("albedo")
	mat.set_shader_parameter("use_albedo_texture", albedo != null)
	if albedo != null:
		mat.set_shader_parameter("albedo_texture", albedo)
	var ilm: Texture2D = textures.get("ilm")
	mat.set_shader_parameter("use_ilm", ilm != null)
	if ilm != null:
		mat.set_shader_parameter("ilm_texture", ilm)
	var sdf: Texture2D = textures.get("face_sdf")
	mat.set_shader_parameter("use_face_sdf", sdf != null and prof == "face")
	if sdf != null:
		mat.set_shader_parameter("face_sdf_texture", sdf)
	var rect: Variant = meta.get("face_uv_rect")
	if rect is Array and (rect as Array).size() == 4:
		mat.set_shader_parameter("face_uv_rect", Vector4(rect[0], rect[1], rect[2], rect[3]))
	mat.set_shader_parameter("albedo_luma", float(meta.get("albedo_luma", 0.5)))
	mat.set_shader_parameter("alpha_cutoff", float(meta.get("alpha_cutoff", 0.5)))
	mat.set_shader_parameter("inner_ink_strength", float(meta.get("inner_ink_strength", 0.7)))
	var off: Variant = meta.get("albedo_uv_offset", [0, 0])
	var scl: Variant = meta.get("albedo_uv_scale", [1, 1])
	mat.set_shader_parameter("uv_offset", Vector2(off[0], off[1]))
	mat.set_shader_parameter("uv_scale", Vector2(scl[0], scl[1]))
	mat.set_meta("lumina_uv_offset", Vector2(off[0], off[1]))
	_apply_palette(mat, meta, {}, "")
	if prof == "hair" or prof == "hair_front":
		# a weak highlight, so that dark hair does not look wet
		mat.set_shader_parameter("spec_strength", 0.26)
	elif prof == "metal":
		mat.set_shader_parameter("spec_strength", 0.85)
		mat.set_shader_parameter("spec_threshold", 0.45)

	var outline_w := float(meta.get("outline_width", 1.0))
	# a little less light on face and skin keeps the drawn lines crisp; the shader scales the
	# ambient and the warm lift by lit_gain too, so nothing brightens them again
	match prof:
		"face":
			mat.set_shader_parameter("lit_gain", 0.85)
		"skin":
			mat.set_shader_parameter("lit_gain", 0.87)
	if alpha_mode != "BLEND" and outline_w > 0.0:
		var ol := ShaderMaterial.new()
		ol.shader = shader_variant(OUTLINE_SHADER, PackedStringArray())
		ol.resource_name = mat.resource_name + "_outline"
		ol.set_meta("lumina_pass", "outline")
		ol.set_meta("lumina_shader_path", OUTLINE_SHADER)
		ol.set_meta("lumina_defines", PackedStringArray())
		ol.set_shader_parameter("material_outline_width", outline_w)
		ol.set_shader_parameter("use_albedo_texture", albedo != null)
		if albedo != null:
			ol.set_shader_parameter("albedo_texture", albedo)
		ol.set_shader_parameter("alpha_test", alpha_mode == "MASK")
		ol.set_shader_parameter("alpha_cutoff", float(meta.get("alpha_cutoff", 0.5)))
		ol.set_shader_parameter("uv_offset", Vector2(off[0], off[1]))
		ol.set_shader_parameter("uv_scale", Vector2(scl[0], scl[1]))
		mat.next_pass = ol
	if prof == "eyebrow_lash":
		var see := ShaderMaterial.new()
		see.shader = shader_variant(HAIR_OVER_EYES_SHADER, PackedStringArray())
		see.resource_name = mat.resource_name + "_see_through"
		see.set_meta("lumina_pass", "hair_over_eyes")
		see.set_meta("lumina_shader_path", HAIR_OVER_EYES_SHADER)
		see.set_meta("lumina_defines", PackedStringArray())
		see.render_priority = 1
		see.set_shader_parameter("use_albedo_texture", albedo != null)
		if albedo != null:
			see.set_shader_parameter("albedo_texture", albedo)
		see.set_shader_parameter("uv_offset", Vector2(off[0], off[1]))
		see.set_shader_parameter("uv_scale", Vector2(scl[0], scl[1]))
		var tail: ShaderMaterial = mat.next_pass if mat.next_pass != null else mat
		tail.next_pass = see
	_sync_passes(mat)
	return mat


## Material for a rig entry with its textures loaded from `base_dir`, an override dictionary from a
## skin, and a style preset applied.
static func create_from_rig_entry(entry: Dictionary, base_dir: String, overrides := {}, style := "clean_cel") -> ShaderMaterial:
	var textures := {
		"albedo": LuminaBundleLoader.load_texture(base_dir, entry.get("albedo_texture")),
		"ilm": LuminaBundleLoader.load_texture(base_dir, entry.get("ilm_texture")),
		"face_sdf": LuminaBundleLoader.load_texture(base_dir, entry.get("face_sdf_texture"), false),
	}
	var mat := create_material(entry, textures)
	mat.set_meta("lumina_base_dir", base_dir)
	if not overrides.is_empty():
		apply_overrides(mat, overrides)
	apply_style_preset([mat], style)
	return mat


## Resolve a skin's material_overrides for one entry: "profile:<name>" first, then the exact
## material name or slug (names win over profiles).
static func overrides_for(entry: Dictionary, skin: Dictionary) -> Dictionary:
	var all: Dictionary = skin.get("material_overrides", {})
	var out := {}
	var pkey := "profile:" + str(entry.get("profile", ""))
	if all.has(pkey):
		out.merge(all[pkey], true)
	for key in [str(entry.get("slug", "")), str(entry.get("source_material", "")), str(entry.get("name", ""))]:
		if key != "" and all.has(key):
			out.merge(all[key], true)
	# Palette skins recolour hair, cloth and hard surfaces from the texture's luminance; skin, face and
	# eyes keep their painted texture and are only tinted (recolouring a skin atlas from its average
	# luminance blows bare skin out to white).
	var prof := str(entry.get("profile", ""))
	if not out.is_empty() and str(skin.get("type", "palette")) == "palette" and out.has("albedo_color") and not out.has("albedo_texture_mix"):
		out["albedo_texture_mix"] = 1.0 if prof in ["skin", "face", "eye"] else 0.15
	return out


## Apply a skin override dictionary (colour arrays in linear RGB, plus scalar tunables). An empty
## dictionary restores the entry's authored palette.
static func apply_overrides(mat: ShaderMaterial, overrides: Dictionary) -> void:
	var entry: Dictionary = mat.get_meta("lumina_entry", {})
	_apply_palette(mat, entry, overrides, "")
	if overrides.has("outline_width"):
		for m in chain(mat).slice(1, 2):
			m.set_shader_parameter("material_outline_width", float(overrides["outline_width"]))
	if overrides.has("inner_ink_strength"):
		mat.set_shader_parameter("inner_ink_strength", float(overrides["inner_ink_strength"]))
	_swap_albedo_texture(mat, str(overrides.get("albedo_texture", "")))
	_sync_passes(mat)


## Texture skins (`lumina-compile paint-skin`) override the authored albedo with a repainted UV
## atlas shipped under textures/skins/<skin_id>/. An empty `rel` restores the entry's authored
## texture. The outline and hair-over-eyes passes share the same albedo, so they swap together.
static func _swap_albedo_texture(mat: ShaderMaterial, rel: String) -> void:
	var base_dir := str(mat.get_meta("lumina_base_dir", ""))
	var entry: Dictionary = mat.get_meta("lumina_entry", {})
	var rel_path := rel if rel != "" else str(entry.get("albedo_texture", ""))
	var tex: Texture2D = LuminaBundleLoader.load_texture(base_dir, rel_path if rel_path != "" else null)
	_apply_albedo_tex(mat, tex)
	for m in chain(mat):
		if str(m.get_meta("lumina_pass", "")) in ["outline", "hair_over_eyes"]:
			_apply_albedo_tex(m, tex)


static func _apply_albedo_tex(mat: ShaderMaterial, tex: Texture2D) -> void:
	mat.set_shader_parameter("use_albedo_texture", tex != null)
	if tex != null:
		mat.set_shader_parameter("albedo_texture", tex)


static func _apply_palette(mat: ShaderMaterial, entry: Dictionary, overrides: Dictionary, _unused: String) -> void:
	var c := {}
	for k in COLOR_KEYS:
		c[k] = overrides.get(k, entry.get(k, entry.get("shadow_color", [1, 1, 1, 1]) if k == "terminator_color" else [1, 1, 1, 1]))
	var recolor := overrides.has("albedo_color")
	var mix := float(overrides.get("albedo_texture_mix", 1.0 if not recolor else 0.15))
	mat.set_shader_parameter("albedo_texture_mix", mix)
	mat.set_shader_parameter("albedo_color", LuminaTypes.srgb_color(c["albedo_color"]))
	mat.set_shader_parameter("shadow_color", LuminaTypes.srgb_color(c["shadow_color"]))
	mat.set_shader_parameter("ink_color", LuminaTypes.srgb_color(c["ink_color"]))
	mat.set_shader_parameter("rim_color", LuminaTypes.srgb_color(c["rim_color"]))
	if c["terminator_color"] is Array:
		mat.set_shader_parameter("terminator_color", LuminaTypes.srgb_color(c["terminator_color"]))
	mat.set_meta("lumina_ink", LuminaTypes.srgb_color(c["ink_color"]))
	# The colour shadow_color is a tone *of*: the cloth's main colour where the compiler names it (`shade_of`), else the textured mean for authored palettes, the new
	# albedo for recolours (whose texture contributes only luminance detail).
	var ref_c := LuminaTypes.linear_color(c["albedo_color"])
	if mix >= 0.999 and bool(mat.get_shader_parameter("use_albedo_texture")):
		# textured, tinted: the tone is of (texture mean x tint)
		# albedo_mean already includes the authored factor; a tint override replaces that factor
		var mean := LuminaTypes.linear_color(entry.get("shade_of", entry.get("albedo_mean", [1, 1, 1, 1])))
		var tint := LuminaTypes.linear_color(c["albedo_color"])
		var authored := LuminaTypes.linear_color(entry.get("albedo_color", [1, 1, 1, 1]))
		ref_c = Color(mean.r * tint.r / maxf(authored.r, 0.02), mean.g * tint.g / maxf(authored.g, 0.02),
			mean.b * tint.b / maxf(authored.b, 0.02), 1.0)
	mat.set_shader_parameter("base_color_ref", LuminaTypes.srgb_color([ref_c.r, ref_c.g, ref_c.b, 1.0]))
	# hair highlight (angel ring) is a cool, light tint of the hair's rim colour, never flat white
	var ring := Color(1, 1, 1, 1)
	if str(entry.get("profile", "")) in ["hair", "hair_front"]:
		var rim := LuminaTypes.srgb_color(c["rim_color"])
		ring = Color.from_hsv(rim.h, rim.s * 0.6, maxf(rim.v, 0.72))
	mat.set_shader_parameter("spec_color", ring)
	for k in FLOAT_KEYS:
		if overrides.has(k) or entry.has(k):
			if k == "albedo_texture_mix":
				continue
			mat.set_shader_parameter(k, float(overrides.get(k, entry.get(k))))
	mat.set_meta("lumina_base_feather", float(overrides.get("shadow_feather", entry.get("shadow_feather", 0.02))))


## Copy the colours and transforms the extra passes share with the cel pass.
static func _sync_passes(mat: ShaderMaterial) -> void:
	for p in chain(mat):
		match str(p.get_meta("lumina_pass", "")):
			"outline":
				p.set_shader_parameter("ink_color", mat.get_shader_parameter("ink_color"))
				p.set_shader_parameter("base_color_ref", mat.get_shader_parameter("base_color_ref"))
			"hair_over_eyes":
				p.set_shader_parameter("albedo_color", mat.get_shader_parameter("albedo_color"))


## Every ShaderMaterial of a material chain (cel pass and its next_passes). An outline that is not drawn at the moment is told
## everything all the same, so that it can come back at any time.
static func chain(mat: ShaderMaterial) -> Array[ShaderMaterial]:
	var out: Array[ShaderMaterial] = [mat]
	if mat.has_meta("lumina_undrawn"):
		out.append(mat.get_meta("lumina_undrawn"))
	var m: Material = mat.next_pass
	while m is ShaderMaterial:
		out.append(m)
		m = m.next_pass
	return out


## Draw this material's outline as OUTLINE_DETAILS says. `size` is the piece it is on, in hip heights.
static func set_outline_detail(mat: ShaderMaterial, detail: String, size: float) -> void:
	var line: ShaderMaterial = null
	for m in chain(mat):
		if str(m.get_meta("lumina_pass", "")) == "outline":
			line = m
	if line == null:
		return
	var how: Dictionary = OUTLINE_DETAILS[detail]
	var glows := detail == "low" and str(mat.get_meta("lumina_profile", "")) == "emissive"     # a glow has no edge to draw
	var drawn := size >= float(how["least"]) and not glows
	if drawn and mat.has_meta("lumina_undrawn"):
		mat.remove_meta("lumina_undrawn")
		mat.next_pass = line
	elif not drawn and mat.next_pass == line:
		mat.next_pass = line.next_pass
		mat.set_meta("lumina_undrawn", line)
	var defines := PackedStringArray(how["defines"])
	if detail != "high" and bool(line.get_shader_parameter("alpha_test")):
		defines.append("LUMINA_CUT_LINE")
	line.set_meta("lumina_defines", defines)
	line.render_priority = 0 if detail == "high" else 1
	var now := defines.duplicate()
	now.append_array(_passing_defines(line))
	var opacity: Variant = line.get_shader_parameter("actor_opacity")
	if opacity != null and float(opacity) < 0.999:
		now.append("LUMINA_ACTOR_FADE")
	line.shader = shader_variant(OUTLINE_SHADER, now)


static func _set_all(materials: Array, param: StringName, value: Variant) -> void:
	for mat in materials:
		for m in chain(mat):
			m.set_shader_parameter(param, value)


## Character focus camera: fade an actor's whole material chain. Opaque/MASK passes switch to a
## LUMINA_ACTOR_FADE variant only while faded, so normal actors pay nothing for it.
static func set_actor_opacity(materials: Array, opacity: float) -> void:
	var o := clampf(opacity, 0.0, 1.0)
	var fade := o < 0.999
	for mat in materials:
		for m in chain(mat):
			var path := str(m.get_meta("lumina_shader_path", ""))
			if path == "":
				continue
			var base_defines: PackedStringArray = m.get_meta("lumina_defines", PackedStringArray())
			var defines := base_defines.duplicate()
			defines.append_array(_passing_defines(m))
			if fade and path != HAIR_OVER_EYES_SHADER and not base_defines.has("LUMINA_ALPHA_BLEND"):
				if not defines.has("LUMINA_ACTOR_FADE"):
					defines.append("LUMINA_ACTOR_FADE")
			m.shader = shader_variant(path, defines)
			m.set_shader_parameter("actor_opacity", o)


## What a pass needs only for now: burning away, a searing blade.
static func _passing_defines(m: ShaderMaterial) -> PackedStringArray:
	var out := PackedStringArray()
	if (m.get_meta("lumina_burn", 0.0) as float) > 0.0:
		out.append("LUMINA_ACTOR_BURN")
	if bool(m.get_meta("lumina_heat", false)):
		out.append("LUMINA_BLADE_HEAT")
	return out


## Make a blade glow with heat (0 cold, 1 white-hot). `from` and `along` say where the blade lies in the weapon's own
## space, `reach` how far up it the heat has crept, `seconds` drives the waver.
static func set_blade_heat(materials: Array, amount: float, reach: float, from: Vector3, along: Vector3, seconds: float) -> void:
	for mat in materials:
		for m in chain(mat):
			var path := str(m.get_meta("lumina_shader_path", ""))
			if path == "":
				continue
			m.set_meta("lumina_heat", true)          # from now on it has a temperature, even a cold one
			var now := PackedStringArray(m.get_meta("lumina_defines", PackedStringArray()))
			now.append_array(_passing_defines(m))
			var shader := shader_variant(path, now)
			if m.shader != shader:
				m.shader = shader
			m.set_shader_parameter("heat", amount)
			m.set_shader_parameter("heat_reach", reach)
			m.set_shader_parameter("heat_from", from)
			m.set_shader_parameter("heat_along", along)
			m.set_shader_parameter("heat_time", seconds)


## The colours these materials heat up and burn away in (LuminaRecolor); {} is ordinary fire.
static func set_recolor(materials: Array, colours: Dictionary) -> void:
	for mat in materials:
		for m in chain(mat):
			if str(m.get_meta("lumina_shader_path", "")) != "":
				LuminaRecolor.colour(m, colours, LuminaRecolor.HEAT)
				LuminaRecolor.colour(m, colours, LuminaRecolor.BURN)


## Burn an actor's whole material chain away. Like the fade, the passes only switch to their burning variant
## while something burns, so a whole actor keeps its cheap opaque shader (no discard).
static func set_actor_burn(materials: Array, amount: float, feet := Vector3.ZERO) -> void:
	for mat in materials:
		for m in chain(mat):
			var path := str(m.get_meta("lumina_shader_path", ""))
			if path == "":
				continue
			m.set_meta("lumina_burn", amount)
			var now := PackedStringArray(m.get_meta("lumina_defines", PackedStringArray()))
			now.append_array(_passing_defines(m))
			var shader := shader_variant(path, now)
			if m.shader != shader:
				m.shader = shader
			m.set_shader_parameter("burn", amount)
			m.set_shader_parameter("burn_origin", feet)


static func apply_style_preset(materials: Array, preset_name: String) -> void:
	var p: Dictionary = STYLE_PRESETS.get(preset_name, STYLE_PRESETS["clean_cel"])
	for mat in materials:
		var cel := mat as ShaderMaterial
		var entry: Dictionary = cel.get_meta("lumina_entry", {})
		cel.set_shader_parameter("inner_ink_width", p["inner_ink_width"])
		cel.set_shader_parameter("inner_ink_strength", clampf(float(entry.get("inner_ink_strength", 0.7)) * p["inner_ink_scale"], 0.0, 1.0))
		cel.set_shader_parameter("shadow_feather", float(cel.get_meta("lumina_base_feather", 0.02)) * p["shadow_feather_scale"])
		cel.set_shader_parameter("core_shadow_strength", p["core_shadow_strength"])
		cel.set_shader_parameter("shadow_value", p["shadow_value"])
		# the warm terminator glow is subsurface skin: on cloth, metal and hair it read as painted-on
		# neon stripes, so it exists only on skin and face
		var skin := str(entry.get("profile", "")) in ["skin", "face"]
		cel.set_shader_parameter("terminator_strength", float(p["terminator_strength"]) * float(entry.get("terminator_scale", 1.0)) if skin else 0.0)
		# matte de-gloss: face / skin / cloth lose their broad glossy sheen (rims and the
		# shadow-side counter-light are scaled down and the rim thinned), so they read like crisp
		# matte hand-painted anime cels; metal keeps the hard bright specular, eyes their glint.
		var matte := MATTE_PROFILES.has(str(entry.get("profile", "")))
		var matte_scale := float(p.get("rim_matte_scale", 1.0)) if matte else 1.0
		cel.set_shader_parameter("rim_matte_scale", matte_scale)
		# rim width is authored per material; rescale from the entry so repeated preset / skin
		# applications stay idempotent
		var rw := float(entry.get("rim_width", 2.0))
		if matte and matte_scale < 1.0:
			rw *= float(p.get("rim_matte_width_scale", 1.0))
		cel.set_shader_parameter("rim_width", rw)
		if cel.get_meta("lumina_gradient", false):
			cel.set_shader_parameter("gradient_strength", float(p["gradient_strength"]))
		cel.set_shader_parameter("terminator_width", p["terminator_width"])
		cel.set_shader_parameter("shadow_threshold", float(entry.get("shadow_threshold", 0.5)) + p["threshold_shift"])
		# crisp shadow-side rim highlight (the oblique key's counter-light): per preset
		cel.set_shader_parameter("shadow_rim_strength", float(p.get("shadow_rim_strength", 0.0)))
		var src: Variant = p.get("shadow_rim_color", Color(0.78, 0.84, 1.0))
		if src is Color:
			cel.set_shader_parameter("shadow_rim_color", src)
		var ink: Color = cel.get_meta("lumina_ink", Color(0.15, 0.1, 0.15))
		ink = Color(ink.r * p["ink_value"], ink.g * p["ink_value"], ink.b * p["ink_value"], 1.0)
		cel.set_shader_parameter("ink_color", ink)
		cel.set_meta("lumina_style", preset_name)
		for m in chain(cel):
			if str(m.get_meta("lumina_pass", "")) == "outline":
				m.set_shader_parameter("outline_px_min", p["outline_px_min"])
				m.set_shader_parameter("outline_px_max", p["outline_px_max"])
				m.set_shader_parameter("outline_width_scale", p["outline_width_scale"])
				m.set_shader_parameter("ink_color", cel.get_shader_parameter("ink_color"))


static func set_debug_view(materials: Array, mode: int) -> void:
	_set_all(materials, &"debug_view", mode)


static func set_impact_mode(materials: Array, mode: int) -> void:
	_set_all(materials, &"impact_mode", mode)


static func set_z_flatten(materials: Array, factor: float) -> void:
	_set_all(materials, &"z_flatten_factor", clampf(factor, 0.0, 1.0))


## Everything a character carries is flattened around the character's own feet.
## Where the legs are, for cloth that hangs over them (LuminaActor finds that cloth and calls this every tick).
static func set_legs(materials: Array, from: PackedVector4Array, to: PackedVector4Array, out: PackedVector4Array, inside := Vector4.ZERO) -> void:
	_set_all(materials, &"over_legs", true)
	_set_all(materials, &"leg_from", from)
	_set_all(materials, &"leg_to", to)
	_set_all(materials, &"leg_out", out)
	_set_all(materials, &"leg_inside", inside)


## The closed skirt that sleeves must stay outside of (`LuminaActor._update_legs`): rows of [its middle, to the left and ahead of the hips; half its size both ways],
## the first `down.x` below the hips and then every `down.y`.
static func set_skirt(materials: Array, rows: PackedVector4Array, down: Vector2, hips: Vector3, left: Vector3, hands: Vector4) -> void:
	_set_all(materials, &"skirt_rows", rows.size())
	_set_all(materials, &"skirt_row", rows)
	_set_all(materials, &"skirt_down", down)
	_set_all(materials, &"skirt_hips", hips)
	_set_all(materials, &"skirt_left", left)
	_set_all(materials, &"skirt_hands", hands)


## The plane between the two forearms that neither sleeve crosses: a point of it, the way from the right arm to the left, how
## much of the rule holds, how far a sleeve swings aside per metre it hangs, and the ends of the forearms.
static func set_sleeves(materials: Array, mid: Vector3, way: Vector3, share: float, aside: float, arms: PackedVector3Array) -> void:
	_set_all(materials, &"sleeves_mid", Vector4(mid.x, mid.y, mid.z, share))
	_set_all(materials, &"sleeves_way", Vector4(way.x, way.y, way.z, aside * share))
	_set_all(materials, &"sleeves_arm", arms)


static func set_z_flatten_feet(materials: Array, feet: Vector3) -> void:
	_set_all(materials, &"z_flatten_feet", Vector4(feet.x, feet.y, feet.z, 1.0))


static func set_head_basis(materials: Array, origin: Vector3, right: Vector3, forward: Vector3) -> void:
	for mat in materials:
		var m := mat as ShaderMaterial
		m.set_shader_parameter("head_origin", origin)
		m.set_shader_parameter("head_right", right)
		m.set_shader_parameter("head_forward", forward)


static func set_hero_light_dir(materials: Array, dir: Vector3) -> void:
	for mat in materials:
		(mat as ShaderMaterial).set_shader_parameter("hero_light_dir", dir.normalized())


## Cel materials (chain heads) assigned to every MeshInstance3D under `root`.
static func collect_materials(root: Node) -> Array[ShaderMaterial]:
	var out: Array[ShaderMaterial] = []
	if root == null:
		return out
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var n: Node = stack.pop_back()
		if n is MeshInstance3D:
			var mi := n as MeshInstance3D
			for i in mi.get_surface_override_material_count():
				var m := mi.get_surface_override_material(i) as ShaderMaterial
				if m != null and m.has_meta("lumina_entry") and not out.has(m):
					out.append(m)
		for c in n.get_children():
			stack.append(c)
	return out


static func clear_cache() -> void:
	_shader_cache.clear()
