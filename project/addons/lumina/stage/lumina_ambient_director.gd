# SPDX-License-Identifier: MPL-2.0
class_name LuminaAmbientDirector
extends RefCounted
## Optional 60 Hz scene animation. Anchors are local to the actor's parent.
## A seated anchor is the hip joint. Standing and walking anchors are on the floor.
signal transfer_failed(prop: Node3D, receiver: String)
signal route_blocked(actor_id: String, place: String, tick: int)
signal route_cue(actor_id: String, cue: String, tick: int)
signal route_finished(actor_id: String, tick: int)
signal special_started(actor_id: String, action: String, tick: int)

const ACTIONS := ["look_left","look_right","shift_weight","adjust_grip","stretch","nod","raise_hand","present_palm"]
const LENGTH := 270
const RANGES := ["first_ticks","gap_ticks","rest_ticks"]
var tick := 0
var _rng := RandomNumberGenerator.new()
var _config := {}
var _states := {}
var _places := {}
var _props := {}
var _lines := {}
var _last := ""
var _next := 0


static func _integer(value: Variant, lo: int, hi: int) -> bool:
	return (value is int or value is float) and is_finite(value) and value == floor(value) and value >= lo and value <= hi


func configure(config: Dictionary) -> bool:
	if not config.get("actors") is Dictionary or config.actors.is_empty():
		return false
	for key in config:
		if key in RANGES:
			var v = config[key]
			if not v is Array or v.size() != 2 or not _integer(v[0],1,36000) or not _integer(v[1],1,36000) or v[0] > v[1]:
				return false
		elif key not in ["actors","seed","max_active"]:
			return false
	if not _integer(config.get("seed",0),0,2147483647) or not _integer(config.get("max_active",2),1,32):
		return false
	for id in config.actors:
		var pool = config.actors[id]
		if not id is String or id.strip_edges() == "" or not pool is Array or pool.is_empty() or pool.size() > 32:
			return false
		for action in pool:
			if action is Dictionary:
				for field in action:
					if field not in ["action","weight","cooldown_ticks"]:
						return false
				if action.get("action") not in ACTIONS or not _integer(action.get("weight",1),1,1000) or not _integer(action.get("cooldown_ticks",0),0,36000):
					return false
			elif action not in ACTIONS:
				return false
	_config = config.duplicate(true)
	_rng.seed = int(config.get("seed",0))
	for id in _lines.keys():
		_end_line(id)
	_states.clear()
	_places.clear()
	_props.clear()
	tick = 0
	_last = ""
	_next = _draw("first_ticks", [150,360])
	var ids: Array = config.actors.keys()
	ids.sort()
	for id in ids:
		_states[id] = {"phase":_rng.randi_range(0,479),"ready":0,"action":"","start":-LENGTH,
			"pose":"","cooldowns":{},"bones":{},"end":0}
	return true


func _draw(key: String, fallback: Array) -> int:
	var limits: Array = _config.get(key, fallback)
	return _rng.randi_range(int(limits[0]), int(limits[1]))


## Named places are exclusive within a director. Validate before relinquishing the old place.
func occupant(place: String) -> String:
	return _places.get(place, "")


func _vacate(id: String) -> void:
	for place in _places.keys():
		if _places[place] == id:
			_places.erase(place)


func place_at(id: String, place: String, pose: String, anchors: Dictionary, ticks := 0) -> bool:
	if place.strip_edges().is_empty() or occupant(place) not in ["",id]:
		return false
	if not anchors.get(place) is Transform3D or not set_activity(id, pose, anchors[place], ticks):
		return false
	_places[place] = id
	return true


## Interrupt pending route steps, gestures and paired gaze without teleporting.
func interrupt(id: String) -> bool:
	if not _states.has(id) or _states[id].pose == "":
		return false
	var state: Dictionary = _states[id]
	_end_line(id)
	for held in _props.values():
		if held.id == id or held.get("motion",{}).get("to") == id:
			held.erase("motion")
	state.erase("route")
	state.action = ""
	state.ready = tick + _draw("rest_ticks",[360,840])
	var other: String = state.get("partner","")
	if other != "":
		_states[other].erase("partner")
		_states[other].action = ""
		state.erase("partner")
	if state.pose == "walk":
		_place(state, "stand", state.current, 0)
		_vacate(id)
	return true


## Scripted gestures bypass random cooldowns. Two participants start on the same tick.
func gesture(id: String, action: String, partner := "", response := "nod") -> bool:
	var participants := {id:action}
	if partner != "":
		if partner == id:
			return false
		participants[partner] = response
	for who in participants:
		var s: Dictionary = _states.get(who,{})
		if s.is_empty() or s.pose not in ["stand","sit"] or tick < s.end or participants[who] not in ACTIONS:
			return false
	for who in participants:
		interrupt(who)
	for who in participants:
		var s: Dictionary = _states[who]
		s.action = participants[who]
		s.start = tick
		s.ready = tick + LENGTH + _draw("rest_ticks",[360,840])
		if partner != "":
			s.partner = partner if who == id else id
	for who in participants:
		special_started.emit(who, participants[who], tick)
	return true


## Cues are relative to the next ambient tick. The host schedules audio separately.
func valid_line(actor: LuminaActor, cues: Array, duration: int, gaze := "camera") -> bool:
	if not is_instance_valid(actor) or duration < 1 or cues.is_empty():
		return false
	var id := str(actor.slot)
	if not _states.has(id) or actor.face == null:
		return false
	if gaze != "camera" and (gaze == id or not _states.has(gaze)):
		return false
	var last := -1
	for cue in cues:
		if not cue is Dictionary or not _integer(cue.get("tick"), last+1, duration-1):
			return false
		if not cue.get("mix") is Dictionary or cue.mix.is_empty() or cue.size() != 2:
			return false
		for key in cue.mix:
			var w = cue.mix[key]
			if not key is String or not actor.face.has_expression(key):
				return false
			if not (w is int or w is float) or not is_finite(w) or w < 0 or w > 1:
				return false
		last = int(cue.tick)
	return true


func speak(actor: LuminaActor, cues: Array, duration: int, gaze := "camera") -> bool:
	if not valid_line(actor,cues,duration,gaze):
		return false
	var id := str(actor.slot)
	if _states[id].pose == "":
		return false
	_end_line(id)
	_lines[id] = {"face":actor.face,"look":actor.face.look_mode,"expression":actor.face.current_expression,
		"gaze":gaze,"start":tick+1,"duration":duration,"cues":cues.duplicate(true),"index":0}
	actor.face.look_mode = "camera" if gaze == "camera" else "forward"
	return true


func _end_line(id: String) -> void:
	if _lines.has(id):
		var line: Dictionary = _lines[id]
		line.face.look_mode = line.look
		line.face.set_expression(line.expression)
		_lines.erase(id)


func _advance_lines() -> void:
	for id in _lines.keys():
		var line: Dictionary = _lines[id]
		var age: int = tick - line.start
		if age >= line.duration:
			_end_line(id)
		elif line.index < line.cues.size() and line.cues[line.index].tick == age:
			line.face.set_expression_mix(line.cues[line.index].mix, 2)
			line.index += 1


func _arm_ready(actor: LuminaActor, hand: String) -> bool:
	return is_instance_valid(actor) and actor.weapon == null and actor.grip != null and hand in ["left","right"] \
		and actor.has_bone(hand+"UpperArm") and actor.has_bone(hand+"LowerArm") and actor.has_bone(hand+"Hand")


## Wrist destination relative to the head in actor-facing coordinates, in metres.
func drink(prop: Node3D, duration := 90, wrist := Vector3(0,-.10,.16)) -> bool:
	if duration < 4 or not wrist.is_finite() or not is_instance_valid(prop):
		return false
	var held: Dictionary = _props.get(prop.get_instance_id(),{})
	if held.is_empty() or held.has("motion") or not _arm_ready(held.actor,held.hand):
		return false
	held.motion = {"start":tick,"duration":duration,"wrist":wrist}
	return true


## The giver offers a prop. The receiver reaches its grip and takes ownership on contact.
func handoff(prop: Node3D, receiver: LuminaActor, hand := "left", duration := 60, offset := Transform3D.IDENTITY) -> bool:
	if not is_instance_valid(prop) or not _arm_ready(receiver,hand) or duration < 4 or not offset.is_finite() or absf(offset.basis.determinant()) < .0001:
		return false
	var held: Dictionary = _props.get(prop.get_instance_id(),{})
	var id := str(receiver.slot)
	if held.is_empty() or held.id == id or held.has("motion") or _states.get(id,{}).get("pose","") == "":
		return false
	for other in _props.values():
		if (other.id == id and other.hand == hand) or _reserved(other,id,hand):
			return false
	held.motion = {"start":tick,"duration":duration,"to":id,"receiver":receiver,"hand":hand,"offset":offset}
	return true


static func _reserved(held: Dictionary, id: String, hand: String) -> bool:
	var m: Dictionary = held.get("motion",{})
	return m.get("to") == id and m.hand == hand


func _move_prop(held: Dictionary, actor: LuminaActor, actors: Dictionary) -> void:
	var m: Dictionary = held.motion
	var u := clampf(float(tick-m.start)/m.duration,0,1)
	var w := smoothstep(0,.4,u)*(1.0-smoothstep(.6,1,u))
	if m.has("wrist"):
		if _arm_ready(actor,held.hand):
			var facing := actor.global_basis.orthonormalized()
			var target: Vector3 = actor.get_anchor("head") + facing * m.wrist
			actor.grip.solve_arm(held.hand,target,facing * Basis(Vector3.RIGHT,-.5),w)
	else:
		var receiver: LuminaActor = actors.get(m.to)
		if not _arm_ready(receiver,m.hand) or receiver != m.receiver:
			held.erase("motion")
			return
		var grip: Transform3D = actor.get_bone_world(held.hand+"Hand") * held.offset
		if not m.has("contact"):
			m.target = grip * m.offset.affine_inverse()
		receiver.grip.solve_arm(m.hand,m.target.origin,m.target.basis.orthonormalized(),w)
		var hand_world := receiver.get_bone_world(m.hand+"Hand")
		if u >= .5 and not m.has("contact"):
			if hand_world.origin.distance_to(m.target.origin) > .035:
				held.erase("motion")
				transfer_failed.emit(held.node,m.to)
				return
			m.contact = hand_world.affine_inverse() * grip
			held.id = m.to
			held.actor = receiver
			held.hand = m.hand
		if m.has("contact"):
			held.offset = m.contact.interpolate_with(m.offset,smoothstep(.5,1,u))
	if u >= 1:
		held.erase("motion")


func partner_of(id: String) -> String:
	if _lines.has(id):
		return "" if _lines[id].gaze == "camera" else _lines[id].gaze
	return _states.get(id,{}).get("partner","")


## Caller retains ownership of the Node3D. Rebinding transfers the same instance.
func hold_prop(prop: Node3D, actor: LuminaActor, hand := "right", offset := Transform3D.IDENTITY) -> bool:
	if not is_instance_valid(prop) or not is_instance_valid(actor) or not offset.is_finite():
		return false
	var id := str(actor.slot)
	if not prop.is_inside_tree() or prop == actor or prop.is_ancestor_of(actor):
		return false
	if hand not in ["left","right"] or not actor.has_bone(hand+"Hand") or not _states.has(id) or _states[id].pose == "":
		return false
	for key in _props:
		var held: Dictionary = _props[key]
		if _reserved(held,id,hand):
			return false
		if held.id == id and held.hand == hand and key != prop.get_instance_id() and is_instance_valid(held.node):
			return false
	_props[prop.get_instance_id()] = {"id":id,"hand":hand,"offset":offset,"node":prop,"actor":actor}
	prop.global_transform = actor.get_bone_world(hand+"Hand") * offset
	return true


func prop_holder(prop: Node3D) -> String:
	if not is_instance_valid(prop):
		return ""
	return _props.get(prop.get_instance_id(),{}).get("id","")


func release_prop(prop: Node3D) -> bool:
	return is_instance_valid(prop) and _props.erase(prop.get_instance_id())


func follow_props(actors: Dictionary) -> void:
	if _props.is_empty():
		return
	for key in _props.keys():
		if not _props.has(key): # A transfer_failed listener can release other props.
			continue
		var held: Dictionary = _props[key]
		var actor: LuminaActor = actors.get(held.id)
		if not is_instance_valid(held.node) or not held.node.is_inside_tree() or actor == null or held.actor != actor:
			_props.erase(key)
			continue
		if held.has("motion"):
			_move_prop(held,actor,actors)
			if not _props.has(key) or _props[key] != held or not is_instance_valid(held.node):
				continue
		held.node.global_transform = held.actor.get_bone_world(held.hand+"Hand") * held.offset


func _available(id: String) -> Array:
	var choices := []
	for entry in _config.actors[id]:
		var action: String = entry if entry is String else entry.action
		if tick >= _states[id].cooldowns.get(action, 0):
			choices.append(entry)
	return choices


func _choose(id: String) -> void:
	var pool := _available(id)
	var total := 0
	for entry in pool:
		total += 1 if entry is String else int(entry.get("weight",1))
	var roll := _rng.randi_range(0,total-1)
	var state: Dictionary = _states[id]
	for entry in pool:
		roll -= 1 if entry is String else int(entry.get("weight",1))
		if roll < 0:
			state.action = entry if entry is String else entry.action
			if entry is Dictionary:
				state.cooldowns[state.action] = tick + LENGTH + int(entry.get("cooldown_ticks",0))
			return


func remove(id: String) -> void:
	if _states.has(id):
		interrupt(id)
		_vacate(id)
		for key in _props.keys():
			if _props[key].id == id:
				_props.erase(key)
		_states[id].cooldowns.clear()
		_states[id].ready = 0
		_states[id].pose = ""
		_states[id].action = ""


func set_activity(id: String, pose: String, anchor: Transform3D, ticks := 0) -> bool:
	if not _states.has(id) or pose not in ["stand","sit","walk"] or not anchor.is_finite() or ticks < 0:
		return false
	var state: Dictionary = _states[id]
	if pose == "walk" and (ticks == 0 or state.pose == ""):
		return false
	if state.pose == "":
		ticks = 0
	if state.has("partner"):
		interrupt(id)
	state.erase("route")
	_vacate(id)
	_place(state, pose, anchor, ticks)
	return true


func _place(state: Dictionary, pose: String, anchor: Transform3D, ticks: int) -> void:
	state.from_pose = state.bones
	state.from_anchor = state.get("current", anchor)
	state.anchor = anchor
	state.current = state.from_anchor if ticks > 0 else anchor
	state.pose = pose
	state.begin = tick
	state.end = tick + ticks
	state.action = ""


## A route starts from a placed actor. Resolve every anchor before replacing an active route.
func play_route(id: String, steps: Array, anchors: Dictionary) -> bool:
	if not _states.has(id) or _states[id].pose == "" or steps.is_empty():
		return false
	var resolved := []
	for step in steps:
		if not step is Dictionary or not _integer(step.get("ticks"),1,36000):
			return false
		for key in step:
			if key not in ["pose","anchor","ticks","action","cue"]:
				return false
		if not step.get("cue","") is String:
			return false
		if step.has("action"):
			if step.has("pose") or step.has("anchor") or step.action not in ACTIONS or step.ticks != LENGTH:
				return false
		else:
			if step.get("pose") not in ["stand","walk","sit"] or not step.get("anchor") is String or step.anchor.strip_edges().is_empty():
				return false
			var anchor: Variant = anchors.get(step.anchor)
			if not anchor is Transform3D or not anchor.is_finite():
				return false
		var item: Dictionary = step.duplicate()
		if step.has("anchor"):
			if occupant(step.anchor) not in ["",id]:
				return false
			item.place = step.anchor
			item.anchor = anchors[step.anchor]
		resolved.append(item)
	var state: Dictionary = _states[id]
	if state.pose == "walk" and resolved[0].has("action"):
		return false
	if state.has("partner"):
		interrupt(id)
	state.route = resolved
	_begin_step(id, state)
	return true


func _begin_step(id: String, state: Dictionary) -> void:
	var item: Dictionary = state.route.pop_front()
	state.until = tick + int(item.ticks)
	if item.has("action"):
		state.action = item.action
		state.start = tick
		state.ready = state.until + _draw("rest_ticks",[360,840])
		special_started.emit(id, item.action, tick)
	else:
		_vacate(id)
		_places[item.place] = id
		_place(state, item.pose, item.anchor, int(item.ticks))
	if item.get("cue","") != "":
		route_cue.emit(id, item.cue, tick)


func advance(actors: Dictionary, fsms: Dictionary) -> void:
	tick += 1
	_advance_lines()
	var ready := []
	var playing := 0
	for id in _states:
		var s: Dictionary = _states[id]
		if s.pose == "" or not actors.has(id):
			continue
		if s.pose == "walk" and tick >= s.end:
			s.pose = "stand"
		if s.action != "" and tick >= s.start + LENGTH:
			s.action = ""
			s.erase("partner")
		if s.has("route") and tick >= s.until:
			if s.route.is_empty():
				s.erase("route")
				route_finished.emit(id, tick)
			else:
				# Finish the exact previous transform before the next segment samples it.
				if s.end == tick:
					var dest: Transform3D = s.anchor
					if s.pose == "sit":
						dest.origin.y -= actors[id].hip_height()
					s.current = dest
				var next: Dictionary = s.route.front()
				if next.has("place") and occupant(next.place) not in ["",id]:
					s.erase("route")
					route_blocked.emit(id, next.place, tick)
				else:
					_begin_step(id, s)
		if s.action != "":
			playing += 1
		elif s.has("route") or _lines.has(id):
			continue
		elif tick >= _next and tick >= maxi(s.ready, s.end) and fsms[id].state == &"idle":
			if actors[id] is LuminaActor and not actors[id].is_visible_in_tree():
				continue
			if _available(id).is_empty():
				continue
			ready.append(id)
	if tick < _next:
		return
	if ready.is_empty() or playing >= int(_config.get("max_active",2)):
		_next = tick + 60
		return
	if ready.size() > 1:
		ready.erase(_last)
	_last = ready[_rng.randi_range(0,ready.size()-1)]
	_choose(_last)
	var chosen: Dictionary = _states[_last]
	chosen.start = tick
	chosen.ready = tick + LENGTH + _draw("rest_ticks",[360,840])
	_next = tick + _draw("gap_ticks",[150,480])
	special_started.emit(_last, chosen.action, tick)


func apply(actor: LuminaActor, fsm: LuminaActorFSM) -> bool:
	var s: Dictionary = _states.get(str(actor.slot), {})
	if s.is_empty() or s.pose == "" or actor.rig_kind != "humanoid":
		return false
	var span := maxi(1, s.end - s.begin)
	var u := clampf(float(tick - s.begin) / span, 0, 1)
	var weight := smoothstep(0,1,u)
	var sit: bool = s.pose == "sit"
	var breath := sin((tick + s.phase) * TAU / 192.0)
	var bones := {"spine":Quaternion(Vector3.RIGHT, deg_to_rad((6.0 if sit else 1.0) + breath)),
		"head":Quaternion(Vector3.RIGHT, deg_to_rad(-2.0 - breath))}
	var stride := 0.0
	if s.pose == "walk":
		var distance: float = s.from_anchor.origin.distance_to(s.anchor.origin)
		var cycles := maxi(1, roundi(distance / maxf(.1, actor.hip_height() * 1.35)))
		stride = sin(TAU * cycles * u) * minf(1.0, distance / cycles)
	for side in ["left","right"]:
		var sign_side := 1.0 if side == "left" else -1.0
		var swing := stride * sign_side
		bones[side+"UpperLeg"] = Quaternion(Vector3.RIGHT, deg_to_rad(-88.0 if sit else -27.0*swing))
		bones[side+"LowerLeg"] = Quaternion(Vector3.RIGHT, deg_to_rad(93.0 if sit else 30.0*maxf(swing,0)))
		bones[side+"UpperArm"] = LuminaTypes.euler_deg_to_quat([0, -sign_side*(22 if sit else -16*swing), -sign_side*73])
		bones[side+"LowerArm"] = Quaternion(Vector3.UP, deg_to_rad(-sign_side*(36 if sit else 8)))
	if s.action != "":
		_special(bones, s.action, tick-s.start, actor)
	if s.has("partner"):
		# Keep hips planted and turn toward the other person's position in the room.
		var other: Dictionary = _states[s.partner]
		var anchor: Transform3D = s.anchor
		var local: Vector3 = anchor.basis.inverse() * (other.anchor.origin - anchor.origin)
		var turn := clampf(atan2(local.x, local.z), -.65, .65)
		var age: int = tick - s.start
		var amount := smoothstep(0,24,age) * (1.0 - smoothstep(LENGTH-24,LENGTH,age))
		bones.head *= Quaternion(Vector3.UP, turn * amount)
	var dest: Transform3D = s.anchor
	if sit:
		dest.origin.y -= actor.hip_height()
	if tick < s.end:
		var walking: bool = s.pose == "walk"
		var mix := minf(1.0,float(tick-s.begin)/8.0) if walking else weight
		for bone in bones:
			var prev: Quaternion = s.from_pose.get(bone, Quaternion.IDENTITY)
			bones[bone] = prev.slerp(bones[bone], mix)
		var start: Transform3D = s.from_anchor
		dest = start.interpolate_with(dest, u if walking else weight)
		if walking:
			dest.basis = start.basis.slerp(s.anchor.basis, smoothstep(0.0, .2, u))
	s.current = dest
	s.bones = bones
	actor.transform = dest
	actor.position += fsm.offset
	fsm.last_base = bones
	actor.swing_only_upper_arms = false
	actor.apply_pose(LuminaActorFSM.blend(bones, fsm.overlay, fsm.overlay_weight))
	actor.ground_feet({}, false)
	actor.update_smear(fsm.smear)
	return true


static func _special(bones: Dictionary, action: String, age: int, actor: LuminaActor) -> void:
	var w := smoothstep(0,70,age) * (1.0-smoothstep(175,LENGTH,age))
	match action:
		"look_left","look_right":
			bones.head *= Quaternion(Vector3.UP, w * (.42 if action == "look_left" else -.42))
		"nod":
			bones.head *= Quaternion(Vector3.RIGHT, w * .21 * sin(age*TAU/78))
		"shift_weight":
			bones.spine *= Quaternion(Vector3.BACK, w * .12)
		"adjust_grip":
			if actor.weapon != null and actor.grip.grip_mode != LuminaTypes.GripMode.TWO_HANDED:
				bones[actor.grip.primary_hand+"Hand"] = Quaternion(Vector3.RIGHT, w*.14)
		"stretch","raise_hand","present_palm":
			for side in ["right","left"]:
				if side == "left" and action != "stretch":
					continue
				var sign_side := 1 if side == "right" else -1
				var angle := -58 if action == "stretch" else (7 if action == "raise_hand" else 48)
				var upper := LuminaTypes.euler_deg_to_quat([0,sign_side*38,sign_side*angle])
				bones[side+"UpperArm"] = (bones[side+"UpperArm"] as Quaternion).slerp(upper,w)
				bones[side+"LowerArm"] *= Quaternion(Vector3.BACK, -sign_side*w*.9)
				if action == "present_palm":
					bones[side+"Hand"] = Quaternion(Vector3.RIGHT, w*PI)
