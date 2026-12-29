# SPDX-License-Identifier: MPL-2.0
class_name LuminaAoeSigil
extends Node3D
## Crisp flat-shaded anime ground magic circle / sigil + vertical cel energy pillars that target
## multiple formation slots simultaneously (AoE ultimate primitive).
##
## One ground sigil per target slot (a procedural polar magic circle: concentric rings, radial
## ticks, a counter-rotating hexagram web — drawn by `lumina_aoe.gdshader` in mode 0, zero
## textures) plus camera-facing vertical energy pillars (mode 1) that rise through each target on
## the AoE hit tick. Everything is a pure function of the integer tick: the sigil spins, the
## pillars rise with a hard cel leading edge, and `impacted` fires on the exact hit tick so the
## stage can trigger synchronized reactions (hit_heavy / ko …) on every target slot at once.

const SHADER := "res://addons/lumina/rendering/shaders/lumina_aoe.gdshader"
const PILLARS_PER_TARGET := 3

signal impacted(positions: Array)   # [{slot: StringName, pos: Vector3}] on the exact hit tick

var slots: Array = []               # target slot names (parallel to _targets)
var _targets: Array = []            # LuminaActor per slot (may be null)
var _lock_on_hit := false
var _contacts: Array[Vector3] = []
var duration := 46
var sustain_ticks := 18
var hit_tick := 14
var radius := 1.05
var pillar_height := 3.2
var color := Color(0.55, 0.75, 1.0)
## Age starts at -1 so the spawn tick is age 0 after the first step: `impacted` fires exactly on
## launch_tick + hit_tick, matching expected_events.
var age := -1

var _camera: Camera3D
var _grounds := {}                  # index -> MeshInstance3D
var _pillars := {}                  # index -> [MeshInstance3D, ...]
var _pillar_offsets := {}           # index -> [Vector3, ...]
var _fired := false
var _impact_mode := 0


func setup(target_actors: Array, cfg: Dictionary, cam: Camera3D) -> void:
	## target_actors: [{slot: StringName, actor: LuminaActor}, ...] — every slot gets a sigil.
	_lock_on_hit = bool(cfg.get("lock_on_hit", false))
	_contacts.clear()
	_targets = []
	slots = []
	for t in target_actors:
		slots.append(StringName(str(t.get("slot", ""))))
		_targets.append(t.get("actor"))
	hit_tick = maxi(1, int(cfg.get("hit_tick", 14)))
	sustain_ticks = maxi(1, int(cfg.get("sustain_ticks", 18)))
	duration = maxi(int(cfg.get("duration", 46)), hit_tick + sustain_ticks + (10 if cfg.has("sustain_ticks") else 0))
	radius = float(cfg.get("radius", 1.05))
	pillar_height = float(cfg.get("pillar_height", 3.2))
	color = LuminaTypes.srgb_color(cfg.get("color", [0.55, 0.75, 1.0, 1.0]))
	_camera = cam
	top_level = true
	for i in _targets.size():
		# ground magic circle: a flat quad lying on the stage floor, following its target
		var g := MeshInstance3D.new()
		var pg := PlaneMesh.new()
		pg.size = Vector2.ONE * radius * 2.4
		g.mesh = pg
		g.material_override = _make_mat(0)
		g.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		add_child(g)
		_grounds[i] = g
		# vertical cel energy pillars: camera-facing quads at slight offsets around the target,
		# each quad's base sitting on the floor (UV.y 1 = ground, 0 = top)
		var list := []
		var offs := []
		for k in PILLARS_PER_TARGET:
			var p := MeshInstance3D.new()
			var pm := PlaneMesh.new()
			pm.orientation = PlaneMesh.FACE_Z
			pm.size = Vector2(radius * 0.55, pillar_height)
			pm.subdivide_width = 1
			pm.subdivide_depth = 6
			p.mesh = pm
			p.material_override = _make_mat(1)
			(p.material_override as ShaderMaterial).set_shader_parameter("sunbeam", cfg.get("sunbeam", false))
			p.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			var off := Vector3(cos(float(k) * TAU / 3.0) * radius * 0.42, pillar_height * 0.5,
				sin(float(k) * TAU / 3.0) * radius * 0.42)
			offs.append(off)
			p.position = off
			add_child(p)
			list.append(p)
		_pillars[i] = list
		_pillar_offsets[i] = offs


func _make_mat(mode: int) -> ShaderMaterial:
	var m := ShaderMaterial.new()
	m.shader = LuminaTypes.shader(SHADER)
	m.set_shader_parameter("mode", mode)
	m.set_shader_parameter("sigil_color", color)
	m.set_shader_parameter("pillar_color", Color(minf(1.0, color.r * 1.2 + 0.1),
		minf(1.0, color.g * 1.2 + 0.1), minf(1.0, color.b * 1.15 + 0.12)))
	return m


func target_pos(i: int) -> Vector3:
	if i < _contacts.size():
		return _contacts[i]
	var a = _targets[i]
	if a != null and is_instance_valid(a):
		var p: Vector3 = a.global_position
		p.y = 0.0
		return p
	return Vector3.ZERO


func step_tick() -> void:
	age += 1
	var t := float(age)
	# envelope: quick crisp birth (stepped), hold, then a stepped dissolve after the impact
	var opacity := clampf(t / 4.0, 0.0, 1.0)
	var death := clampf((t - float(hit_tick + sustain_ticks)) / 10.0, 0.0, 1.0)
	opacity *= 1.0 - death
	var pulse := clampf(1.0 - (t - float(hit_tick)) / 6.0, 0.0, 1.0) if t >= float(hit_tick) else 0.0
	var spin := t * 0.021
	for i in _targets.size():
		var gp: Vector3 = target_pos(i)
		var g: MeshInstance3D = _grounds[i]
		g.global_position = gp + Vector3(0.0, 0.03, 0.0)
		var gm := g.material_override as ShaderMaterial
		gm.set_shader_parameter("opacity", opacity)
		gm.set_shader_parameter("rotation", spin + float(i) * 0.7)
		gm.set_shader_parameter("pulse", pulse)
		gm.set_shader_parameter("time_ticks", t)
		gm.set_shader_parameter("impact_mode", _impact_mode)
		# pillars rise just before the hit tick and flash on impact
		var rise := clampf((t - float(hit_tick - 6)) / 6.0, 0.0, 1.0)
		var offs: Array = _pillar_offsets[i]
		for k in _pillars[i].size():
			var p: MeshInstance3D = _pillars[i][k]
			var pm := p.material_override as ShaderMaterial
			pm.set_shader_parameter("rise", rise)
			pm.set_shader_parameter("opacity", opacity * (0.55 + 0.45 * pulse))
			pm.set_shader_parameter("pulse", pulse)
			pm.set_shader_parameter("time_ticks", t)
			pm.set_shader_parameter("impact_mode", _impact_mode)
			if _camera != null and is_instance_valid(_camera):
				# camera-facing column: keep only the camera yaw so pillars stay vertical
				var cb := _camera.global_basis
				p.global_basis = Basis(Vector3.UP, atan2(-cb.z.x, -cb.z.z))
			p.global_position = gp + (offs[k] as Vector3)
	if age == hit_tick and not _fired:
		_fired = true
		var positions := []
		for i in _targets.size():
			if _lock_on_hit:
				_contacts.append(target_pos(i))
			positions.append({"slot": slots[i], "pos": target_pos(i) + Vector3(0.0, 1.1, 0.0)})
		impacted.emit(positions)


func is_finished() -> bool:
	return age > duration


func set_impact_mode(mode: int) -> void:
	_impact_mode = mode