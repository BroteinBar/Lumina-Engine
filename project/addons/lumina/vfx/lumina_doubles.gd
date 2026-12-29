# SPDX-License-Identifier: MPL-2.0
class_name LuminaDoubles
extends Node3D
## `type: doubles`: dark copies of a fighter rise out of the floor in a ring round someone, stand in the middle of a strike, and
## all go through at once.
##   copies [{clip, hold: frame, to: frame}, ...] one for each; hold is the pose it stands in, `to` the one it strikes to
##   at (whose feet the ring is round), ring (metres), from_deg (where the first one stands; 0 is behind the target)
##   rise_ticks, stagger (ticks between two of them), rush_at (tick of the entry's life), rush_ticks, fade_ticks, duration
##   body, edge, eyes: colours (linear); `recolor` gives body and edge
##   A copy can also have a turn of its own: `rise_at`, `strike_at`, `strike_ticks`, `gone_at` (ticks of the entry's life), `deg` (where it
##   stands), `ring`, `lift: [from, to]` metres off the floor and `ends` (how far from the middle it ends, negative beyond it).
##   eyes_out: metres from the eye bones forward to the face
## Every tick is a function of its age, so a seek or replay shows the same.

const CODE := """
shader_type spatial;
render_mode unshaded, cull_back, blend_mix, depth_draw_always, shadows_disabled;
uniform vec3 body_color = vec3(0.012, 0.004, 0.03);
uniform vec3 edge_color = vec3(0.35, 0.06, 1.1);
uniform float floor_y = 0.0;
uniform float risen = 1.0;      // metres of it that are out of the floor
uniform float gone = 0.0;
uniform float is_blade = 0.0;
varying vec3 w;
float h(vec3 p) { p = fract(p * 0.1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
float n3(vec3 p) {
	vec3 i = floor(p); vec3 f = fract(p); f = f * f * (3.0 - 2.0 * f);
	return mix(mix(mix(h(i), h(i + vec3(1, 0, 0)), f.x), mix(h(i + vec3(0, 1, 0)), h(i + vec3(1, 1, 0)), f.x), f.y),
		mix(mix(h(i + vec3(0, 0, 1)), h(i + vec3(1, 0, 1)), f.x), mix(h(i + vec3(0, 1, 1)), h(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
void vertex() { w = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz; }
void fragment() {
	float n = 0.65 * n3(w * vec3(9.0, 6.0, 9.0)) + 0.35 * n3(w * vec3(23.0, 13.0, 23.0));
	float left = min(risen - (w.y - floor_y) + (n - 0.5) * 0.22, n - gone * 1.15 + 0.05);
	if (left < 0.0) { discard; }
	float hot = 1.0 - smoothstep(0.0, 0.05, left);
	float rim = 1.0 - smoothstep(0.10, 0.42, clamp(dot(normalize(NORMAL), normalize(VIEW)), 0.0, 1.0));
	vec3 c = mix(body_color * 0.28, edge_color * 0.9, pow(rim, 2.5) * 0.8);
	c = mix(c, edge_color * 1.5, max(hot, is_blade * 0.85));
	ALBEDO = c;
	ALPHA = 1.0;
}
"""

var age := -1
var duration := 120
var _cfg: Dictionary
var _actor: LuminaActor
var _centre := Vector3.ZERO
var _ones: Array = []       # {node, skeleton, mat, blades: [[node, bone, offset]], blade_mat, eyes: [node, node], clip, hold, to, way}


func setup(actor: LuminaActor, centre: Vector3, forward: Vector3, cfg: Dictionary, motions_root: String) -> bool:
	_cfg = cfg
	_actor = actor
	_centre = Vector3(centre.x, actor.global_position.y, centre.z)
	duration = maxi(2, int(cfg.get("duration", 120)))
	top_level = true
	var colours: Dictionary = cfg.get("recolor", {})
	var body := LuminaTypes.linear_color(cfg.get("body", colours.get("body", [0.012, 0.004, 0.03])))
	var edge := LuminaTypes.linear_color(cfg.get("edge", colours.get("edge", [0.35, 0.06, 1.1])))
	var eyes := LuminaTypes.linear_color(cfg.get("eyes", [6.0, 0.25, 0.12]))
	var copies: Array = cfg.get("copies", [])
	var fwd := Vector3(forward.x, 0, forward.z).normalized()
	for i in copies.size():
		var clip := LuminaMotionClip.load_clip(motions_root.path_join(str(copies[i]["clip"]) + ".lumina_motion.json"))
		if clip == null:
			push_error("LuminaDoubles: no clip '%s'" % copies[i]["clip"])
			return false
		var node := actor.model.duplicate() as Node3D
		node.top_level = true
		add_child(node)
		var mat := ShaderMaterial.new()
		mat.shader = LuminaTypes.shader_from_code(CODE)
		mat.set_shader_parameter("body_color", Vector3(body.r, body.g, body.b))
		mat.set_shader_parameter("edge_color", Vector3(edge.r, edge.g, edge.b))
		mat.set_shader_parameter("floor_y", _centre.y)
		var skeleton: Skeleton3D = null
		for sk in node.find_children("*", "Skeleton3D", true, false):
			if skeleton == null or (sk as Skeleton3D).get_bone_count() > skeleton.get_bone_count():
				skeleton = sk
		for m in node.find_children("*", "MeshInstance3D", true, false):
			(m as MeshInstance3D).material_override = mat
			(m as MeshInstance3D).cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		var blade_mat := mat.duplicate() as ShaderMaterial
		blade_mat.set_shader_parameter("is_blade", 1.0)
		var blades := []
		for pair in actor.held_weapons():                        # [node, bone name]
			var b := (pair[0] as Node3D).duplicate() as Node3D
			b.top_level = true
			add_child(b)
			for m in b.find_children("*", "MeshInstance3D", true, false) + ([b] if b is MeshInstance3D else []):
				(m as MeshInstance3D).material_override = blade_mat
			blades.append([b, str(pair[1]), actor.get_bone_world(str(pair[1])).affine_inverse() * (pair[0] as Node3D).global_transform])
		var lights := []
		for k in 2:
			var e := MeshInstance3D.new()
			var ball := SphereMesh.new()
			ball.radius = 0.011
			ball.height = 0.014
			e.mesh = ball
			var em := StandardMaterial3D.new()
			em.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			em.albedo_color = eyes
			e.material_override = em
			e.top_level = true
			e.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			add_child(e)
			lights.append(e)
		var a := deg_to_rad(float(cfg.get("from_deg", 30.0)) + 360.0 * i / copies.size())
		var way := fwd.rotated(Vector3.UP, a)                    # from the middle out to where it stands
		_ones.append({"node": node, "skeleton": skeleton, "mat": mat, "blades": blades, "blade_mat": blade_mat, "eyes": lights, "clip": clip,
			"hold": float(copies[i].get("hold", 0)), "to": float(copies[i].get("to", copies[i].get("hold", 0))), "way": way if not copies[i].has("deg") else fwd.rotated(Vector3.UP, deg_to_rad(float(copies[i]["deg"]))), "posed": -1.0, "own": copies[i]})
	step_tick()
	return true


func step_tick() -> void:
	age += 1
	var rise := maxf(1.0, float(_cfg.get("rise_ticks", 16)))
	var rush_at := float(_cfg.get("rush_at", duration))
	var rush := maxf(1.0, float(_cfg.get("rush_ticks", 8)))
	var fade := maxf(1.0, float(_cfg.get("fade_ticks", 14)))
	var ring := float(_cfg.get("ring", 1.9))
	for i in _ones.size():
		var one: Dictionary = _ones[i]
		var own: Dictionary = one["own"]
		var from := float(own.get("strike_at", rush_at))
		var takes := maxf(1.0, float(own.get("strike_ticks", rush)))
		var up := LuminaTypes.ease("ease_out", clampf((age - float(own.get("rise_at", i * float(_cfg.get("stagger", 3))))) / rise, 0.0, 1.0))
		var u := clampf((age - from) / takes, 0.0, 1.0)
		var go := u * u * (3.0 - 2.0 * u)
		var gone := clampf((age - float(own.get("gone_at", from + takes))) / fade, 0.0, 1.0)
		var near := float(own.get("ring", ring))
		var beyond := float(own.get("ends", -near * 1.15))
		var lift: Array = own.get("lift", [0.0, 0.0])
		var way: Vector3 = one["way"]
		var node: Node3D = one["node"]
		# it passes a hand's breadth beside the middle, each on its own side, and ends beyond
		var beside := way.cross(Vector3.UP) * 0.28
		node.global_transform = Transform3D(Basis.looking_at(way, Vector3.UP), _centre + way * lerpf(near, beyond, go) + beside * sin(PI * go) + Vector3.UP * lerpf(float(lift[0]), float(lift[1]), go))
		var frame := lerpf(one["hold"], one["to"], clampf(u * 1.25, 0.0, 1.0))
		if frame != one["posed"]:
			_pose(one, frame)
		node.visible = up > 0.0 and gone < 1.0
		for m in [one["mat"], one["blade_mat"]]:
			m.set_shader_parameter("risen", up * 2.3 + (100.0 if up >= 1.0 else 0.0))
			m.set_shader_parameter("gone", gone)
		var sk: Skeleton3D = one["skeleton"]
		for b in one["blades"]:
			b[0].visible = node.visible
			b[0].global_transform = _bone(sk, b[1]) * (b[2] as Transform3D)
		var head := _bone(sk, "head")
		var face := -way
		for k in 2:
			var e: MeshInstance3D = one["eyes"][k]
			var bone: String = ["leftEye", "rightEye"][k]
			e.visible = up > 0.85 and gone < 0.3
			e.global_position = (_bone(sk, bone).origin if _actor.has_bone(bone) else head.origin + Vector3.UP * 0.07) + face * float(_cfg.get("eyes_out", 0.078))


func _bone(sk: Skeleton3D, name: String) -> Transform3D:
	var i := _actor.bone_index(name)
	return sk.global_transform * sk.get_bone_global_pose(i) if i >= 0 else sk.global_transform


## The fighter's own skeleton works the pose out, hands and spring bones included; then it gets its own back.
func _pose(one: Dictionary, frame: float) -> void:
	one["posed"] = frame
	var clip: LuminaMotionClip = one["clip"]
	var src := _actor.skeleton
	var kept := []
	for i in src.get_bone_count():
		kept.append([src.get_bone_pose_rotation(i), src.get_bone_pose_position(i)])
	_actor.apply_pose(clip.sample(clampf(frame / maxf(1.0, float(clip.frame_count - 1)), 0.0, 1.0))["bones"])
	var sk: Skeleton3D = one["skeleton"]
	for i in mini(sk.get_bone_count(), src.get_bone_count()):
		sk.set_bone_pose_rotation(i, src.get_bone_pose_rotation(i))
		sk.set_bone_pose_position(i, src.get_bone_pose_position(i))
	for i in src.get_bone_count():
		src.set_bone_pose_rotation(i, kept[i][0])
		src.set_bone_pose_position(i, kept[i][1])


func is_finished() -> bool:
	return age >= duration


func set_impact_mode(_mode: int) -> void:
	pass
