# SPDX-License-Identifier: MPL-2.0
class_name LuminaAfterimage
extends Node3D
## Dash / burst afterimages: every `interval` ticks for `duration` ticks, a frozen copy of the
## actor's posed model is left behind as a flat translucent chromatic silhouette with a bright
## rim; each ghost holds for a few frames and fades in stepped beats. Ghosts share the character's
## meshes (only the skeleton and material are per ghost).
##
## Copying a character's model costs ~1.6 ms (skeleton, every mesh instance and attachment), which
## made every dash hitch, so ghosts are pooled on their actor: a finished ghost is hidden and the
## next afterimage of that actor reuses it with a fresh pose. The pool lives under the actor
## (a sibling of its model, `top_level`, so it neither moves with the actor nor shows up in anything
## that walks the model) and is freed with it.

const POOL_META := &"lumina_ghost_pool"

const GHOST_SHADER := """
shader_type spatial;
render_mode unshaded, cull_back, blend_mix, depth_draw_never, shadows_disabled;
uniform vec4 ghost_color : source_color = vec4(0.45, 0.75, 1.0, 1.0);
uniform vec4 rim_color : source_color = vec4(1.0, 1.0, 1.0, 1.0);
uniform float alpha = 0.5;
void fragment() {
	float ndv = clamp(dot(normalize(NORMAL), normalize(VIEW)), 0.0, 1.0);
	float rim = 1.0 - smoothstep(0.25, 0.32, ndv);
	ALBEDO = mix(ghost_color.rgb, rim_color.rgb, rim);
	ALPHA = alpha * mix(0.55, 1.0, rim);
}
"""

## `style: fire`: a body of flame instead of a pale copy. It is hottest at its outline and is eaten away from below.
const FIRE_SHADER := """
shader_type spatial;
render_mode unshaded, cull_back, blend_mix, depth_draw_always, shadows_disabled;
uniform vec4 ghost_color : source_color = vec4(1.0, 0.36, 0.08, 1.0);
uniform vec3 hot_color = vec3(1.7, 0.52, 0.06);
uniform float alpha = 0.5;
varying vec3 w;
float h(vec3 p) { p = fract(p * 0.1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
float n3(vec3 p) {
	vec3 i = floor(p); vec3 f = fract(p); f = f * f * (3.0 - 2.0 * f);
	return mix(mix(mix(h(i), h(i + vec3(1, 0, 0)), f.x), mix(h(i + vec3(0, 1, 0)), h(i + vec3(1, 1, 0)), f.x), f.y),
		mix(mix(h(i + vec3(0, 0, 1)), h(i + vec3(1, 0, 1)), f.x), mix(h(i + vec3(0, 1, 1)), h(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
void vertex() { w = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz; }
void fragment() {
	float life = clamp(alpha * 2.0, 0.0, 1.0);
	float left = 0.6 * n3(w * vec3(7.0, 4.0, 7.0)) + 0.4 * n3(w * vec3(19.0, 9.0, 19.0)) + 0.18 * w.y - (1.0 - life) * 0.75 - 0.10;
	if (left < 0.0) { discard; }
	float hot = 1.0 - smoothstep(0.0, 0.10, left);
	float rim = 1.0 - smoothstep(0.15, 0.55, clamp(dot(normalize(NORMAL), normalize(VIEW)), 0.0, 1.0));
	vec3 c = mix(ghost_color.rgb * vec3(0.42, 0.30, 0.5), ghost_color.rgb, rim);
	ALBEDO = mix(c, hot_color, max(hot, rim * rim * 0.45));
	ALPHA = 0.42 + 0.45 * max(rim, hot);
}
"""

var actor: LuminaActor
var interval := 3
var duration := 12
var ghost_life := 9
var age := 0
var _ghosts: Array = []    # [Node3D, born]
var _mat_src: ShaderMaterial


func setup(a: LuminaActor, cfg: Dictionary) -> void:
	actor = a
	interval = maxi(1, int(cfg.get("interval", 3)))
	duration = maxi(1, int(cfg.get("duration", 12)))
	ghost_life = maxi(2, int(cfg.get("ghost_life", 9)))
	top_level = true
	_mat_src = ShaderMaterial.new()
	_mat_src.shader = LuminaTypes.shader_from_code(FIRE_SHADER if str(cfg.get("style", "")) == "fire" else GHOST_SHADER)
	_mat_src.set_shader_parameter("ghost_color", LuminaTypes.srgb_color(cfg.get("color", [0.45, 0.75, 1.0, 1.0])))
	if str(cfg.get("style", "")) == "fire":
		LuminaRecolor.colour(_mat_src, cfg.get("recolor", {}), LuminaRecolor.GHOST)


func set_impact_mode(_mode: int) -> void:
	pass


func is_finished() -> bool:
	return age > duration and _ghosts.is_empty()


func _spawn_ghost() -> void:
	if actor == null or not is_instance_valid(actor) or actor.model == null:
		return
	var ghost := _take_ghost()
	ghost.global_transform = actor.model.global_transform
	# freeze the current pose on the ghost's own skeleton
	var src := actor.skeleton
	for n in ghost.find_children("*", "Skeleton3D", true, false):
		var sk := n as Skeleton3D
		for i in mini(sk.get_bone_count(), src.get_bone_count()):
			sk.set_bone_pose_rotation(i, src.get_bone_pose_rotation(i))
			sk.set_bone_pose_position(i, src.get_bone_pose_position(i))
	var mat := ghost.get_meta("mat") as ShaderMaterial
	mat.shader = _mat_src.shader                          # a pooled ghost may last have been the other kind
	mat.set_shader_parameter("ghost_color", _mat_src.get_shader_parameter("ghost_color"))
	mat.set_shader_parameter("hot_color", _mat_src.get_shader_parameter("hot_color"))
	mat.set_shader_parameter("alpha", 0.5)
	ghost.visible = true
	_ghosts.append([ghost, age])


func _take_ghost() -> Node3D:
	var pool: Array = actor.get_meta(POOL_META) if actor.has_meta(POOL_META) else []
	actor.set_meta(POOL_META, pool)
	while not pool.is_empty():
		var g: Node3D = pool.pop_back()
		if is_instance_valid(g):
			return g
	var ghost := actor.model.duplicate() as Node3D
	ghost.name = "Ghost"
	ghost.top_level = true
	actor.add_child(ghost)
	var mat := _mat_src.duplicate() as ShaderMaterial
	for n in ghost.find_children("*", "MeshInstance3D", true, false):
		var mi := n as MeshInstance3D
		mi.material_override = mat
		mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	ghost.set_meta("mat", mat)
	return ghost


func _release(ghost: Node3D) -> void:
	if not is_instance_valid(ghost):
		return
	ghost.visible = false
	if actor != null and is_instance_valid(actor) and actor.has_meta(POOL_META):
		(actor.get_meta(POOL_META) as Array).append(ghost)
	else:
		ghost.queue_free()


func _exit_tree() -> void:
	# a restart or seek frees the effect mid-flight: its live ghosts go back to the pool
	for g in _ghosts:
		_release(g[0])
	_ghosts.clear()


func step_tick() -> void:
	age += 1
	if age <= duration and (age - 1) % interval == 0:
		_spawn_ghost()
	var alive: Array = []
	for g in _ghosts:
		var t := age - int(g[1])
		var node: Node3D = g[0]
		if t >= ghost_life:
			_release(node)
			continue
		# stepped fade: full, two-thirds, one-third
		var k: float = 1.0 - floor(float(t) / float(ghost_life) * 3.0) / 3.0
		(node.get_meta("mat") as ShaderMaterial).set_shader_parameter("alpha", 0.5 * k)
		alive.append(g)
	_ghosts = alive
