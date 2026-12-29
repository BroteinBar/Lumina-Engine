# SPDX-License-Identifier: MPL-2.0
class_name LuminaRecolor
extends RefCounted
## A skill in other colours, without a second copy of anything. A choreography (or a look file) says
## `recolor: {core, body, edge, deep}` and everything follows: Effekseer effects, the heat in a blade, the fire torn off it, burning
## ghosts, lines burnt into the floor, a body burning away. One vfx entry can carry its own `recolor`, or `recolor: false` to
## keep the colours it was made in. Linear colours; above 1 blooms.
##   core  the hottest part                       body  what covers: smoke-thick colours (near black for a dark one)
##   glow  optional, 0..2: how much of the soft inner glow to keep (1: as made). Low lets a dark
##         body show; burning rims, slashes and sparks stay
##   edge  the glow, sparks and burning rims      deep  the last of it, and steel that is only just warm

const PARTS := ["core", "body", "edge", "deep"]

## shader parameter: [part, brightness], one table for each thing that burns
const RIBBON := {"core_color": ["core", 0.40], "ribbon_color": ["body", 1.0], "edge_color": ["edge", 1.0]}
const GHOST := {"ghost_color": ["body", 1.0], "hot_color": ["edge", 1.0]}
const LINE := {"line_halo": ["deep", 1.0], "line_cool": ["edge", 0.8], "line_fresh": ["core", 1.0]}
const HEAT := {"heat_1": ["deep", 0.35], "heat_2": ["deep", 1.0], "heat_3": ["edge", 0.7], "heat_4": ["edge", 1.25], "heat_5": ["core", 1.0]}
const BURN := {"burn_cool": ["deep", 1.0], "burn_hot": ["edge", 1.25]}


## Give a material these colours. An empty table of them puts the shader's own back, so nothing leaks into the next skill.
static func colour(m: ShaderMaterial, colours: Dictionary, table: Dictionary) -> void:
	for param in table:
		if colours.is_empty():
			if not param.ends_with("_color") or param == "hot_color":
				m.set_shader_parameter(param, null)
			continue
		var c := LuminaTypes.linear_color(colours[table[param][0]])
		var k: float = table[param][1]
		c = Color(c.r * k, c.g * k, c.b * k)
		# a `source_color` parameter is read as sRGB, the others as they are
		m.set_shader_parameter(param, LuminaTypes.srgb_color([c.r, c.g, c.b, 1.0]) if param.ends_with("_color") and param != "hot_color" else Vector3(c.r, c.g, c.b))


static var _warned := false


## What the effect player's `recolor` takes: four colours from cool to hot for layers that add light, four for layers that
## cover, a tint for greys, and the glow. In sRGB, at most 1: a particle's brightness is its own.
static func particles(colours: Dictionary) -> PackedVector3Array:
	var c := {}
	for part in PARTS:
		var l := LuminaTypes.linear_color(colours[part])
		var top := maxf(1.0, maxf(l.r, maxf(l.g, l.b)))
		var s := Color(l.r / top, l.g / top, l.b / top).linear_to_srgb()
		c[part] = Vector3(s.r, s.g, s.b)
	var core: Vector3 = c["core"]
	var body: Vector3 = c["body"]
	var edge: Vector3 = c["edge"]
	var deep: Vector3 = c["deep"]
	return PackedVector3Array([deep, edge, edge.lerp(core, 0.35), core, body * 0.6, body, body.lerp(deep, 0.45), edge, deep.lerp(Vector3.ONE, 0.75),
		Vector3(float(colours.get("glow", 1.0)), 0.0, 0.0)])


## Recolour an Effekseer emitter. An effect player without the property (an upstream build) keeps the effect's own colours.
static func emitter(node: Object, colours: Dictionary) -> void:
	if colours.is_empty():
		return
	if not "recolor" in node:
		if not _warned:
			push_warning("LuminaRecolor: this build of Effekseer cannot recolour; effects keep their own colours")
		_warned = true
		return
	node.set("recolor", particles(colours))
