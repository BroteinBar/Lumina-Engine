# SPDX-License-Identifier: MPL-2.0
class_name LuminaWeaponGripIK
extends RefCounted
## Weapon grips: primary-hand attachment, analytical two-bone off-hand IK and finger curl presets.
##
## The weapon hangs off the right hand: its `primary_grip` socket is placed at the palm centre with
## the blade (+Y in weapon space) leaving the fist on the thumb side. In two-handed mode the left
## arm is solved every tick so the left palm lands exactly on `secondary_grip`: law of cosines for
## the elbow angle, an explicit pole (down and behind the actor) for the elbow direction, then
## shortest-arc rotations for upper arm and forearm and the hand matched to the grip. The arm's
## bone lengths come from the rig, so the grip holds for any character height or arm proportion.
##
## A bundle with `primary_hand: left` (a bow) hangs off the LEFT hand through the mirrored grip
## basis instead. What a weapon's pieces do beyond being held — a bowstring drawn by the other hand,
## a whip blade's chain trailing the swing — is not here: those are weapon parts (LuminaWeaponPart),
## which the actor runs after the grip has placed the weapon, using solve_arm / palm / apply_fingers.

## Finger curl presets: per finger [proximal/metacarpal, intermediate/proximal, distal] degrees.
const FINGER_PRESETS := {
	"open": {"Thumb": [0, 0, 0], "Index": [4, 4, 2], "Middle": [5, 5, 3], "Ring": [6, 6, 3], "Little": [7, 7, 4]},
	"relaxed": {"Thumb": [10, 12, 10], "Index": [14, 18, 12], "Middle": [18, 22, 14], "Ring": [22, 25, 16], "Little": [26, 28, 18]},
	"fist": {"Thumb": [30, 40, 45], "Index": [80, 95, 70], "Middle": [85, 100, 70], "Ring": [88, 100, 70], "Little": [90, 100, 70]},
	"sword_grip": {"Thumb": [28, 35, 30], "Index": [62, 75, 55], "Middle": [80, 92, 65], "Ring": [86, 95, 65], "Little": [90, 95, 65]},
	"greatsword_grip": {"Thumb": [32, 38, 30], "Index": [70, 82, 60], "Middle": [82, 94, 66], "Ring": [86, 96, 66], "Little": [88, 96, 66]},
	"polearm_grip": {"Thumb": [36, 42, 34], "Index": [75, 88, 62], "Middle": [82, 94, 66], "Ring": [84, 95, 66], "Little": [86, 95, 66]},
	# a staff is held lightly: the index runs along the shaft, the rest close around it
	"staff_grip": {"Thumb": [26, 30, 24], "Index": [38, 48, 34], "Middle": [74, 86, 60], "Ring": [80, 90, 62], "Little": [84, 92, 62]},
	# the bow hand closes firmly round the riser; the draw hand hooks index + middle on the string
	"bow_grip": {"Thumb": [34, 40, 34], "Index": [72, 86, 62], "Middle": [80, 94, 66], "Ring": [84, 96, 66], "Little": [86, 96, 66]},
	"bow_draw": {"Thumb": [40, 55, 50], "Index": [40, 70, 40], "Middle": [42, 72, 42], "Ring": [80, 95, 70], "Little": [84, 95, 70]},
	# finger and thumb pressed together, about to click (or just after)
	"snap": {"Thumb": [34, 46, 30], "Index": [18, 26, 16], "Middle": [58, 62, 30], "Ring": [84, 95, 66], "Little": [88, 96, 66]},
	# an open palm under a book
	"book_hold": {"Thumb": [6, 4, 2], "Index": [8, 10, 6], "Middle": [9, 11, 6], "Ring": [10, 12, 7], "Little": [12, 14, 8]},
}
const FINGER_JOINTS := {
	"Thumb": ["ThumbMetacarpal", "ThumbProximal", "ThumbDistal"],
	"Index": ["IndexProximal", "IndexIntermediate", "IndexDistal"],
	"Middle": ["MiddleProximal", "MiddleIntermediate", "MiddleDistal"],
	"Ring": ["RingProximal", "RingIntermediate", "RingDistal"],
	"Little": ["LittleProximal", "LittleIntermediate", "LittleDistal"],
}
## Weapon axes in the hand's normalised frame (columns = weapon X, Y, Z): blade (+Y) out of the
## thumb side (+Z), edges along -Y/+Y of the hand.
const GRIP_BASIS := Basis(Vector3(0, -1, 0), Vector3(0, 0, 1), Vector3(-1, 0, 0))
## The same grip mirrored for the left hand (M * GRIP_BASIS * M with M = diag(-1, 1, 1)): still a
## proper rotation, so a left-held weapon sits in the left fist exactly as a right-held one does.
const GRIP_BASIS_LEFT := Basis(Vector3(0, 1, 0), Vector3(0, 0, 1), Vector3(1, 0, 0))

var actor: LuminaActor
var weapon: Node3D
## The twin of a weapon made as a pair (`pair: true`): held by the left hand exactly as the first is by the right. With
## `other_held` off it is put away, and the hand takes `other_fingers`.
var other: Node3D
var other_held := true
var other_fingers := "relaxed"
var bundle: Dictionary = {}
var grip_mode := LuminaTypes.GripMode.ONE_HANDED
var finger_preset := "relaxed"
var secondary_ik_weight := 1.0
## "hand": the blade follows the authored hand frame. "forearm": the blade continues the forearm
## (tilted `blade_tilt_deg` toward the thumb) with its edge turned to lead the hand's motion, and
## both hands are re-posed onto that grip — the arm arc alone decides where the blade sweeps.
var blade_follow := "hand"
var blade_tilt_deg := 12.0
## Where the blades point, said outright: [right hand, left hand], each [to the character's left, up, ahead]. Empty: `blade_follow`
## decides. The hand closes round the handle square to it, so the nearer to square with the forearm, the straighter the wrist.
var blade_point: Array = []
## How far `blade_point` is followed: between 0 and 1 the blade is on its way from how the weapon is held anyway.
var blade_sure := 1.0
## Which way the front of a two-handed weapon's head (+Z) looks, [to his left, up, ahead], and how far that is followed. Nothing said, the
## head lies as the forearm has it, and with the arm along the shaft that is no way at all: a hammer rolled over in his hands.
var face_point: Array = []
var face_sure := 0.0
## Where the first hand holds it, metres [to his left, up, ahead] from the floor midway between his feet: a hammer that stands on the floor stays there while he breathes.
var grip_point: Array = []
var grip_sure := 0.0
## The metres between two hands on one shaft; below zero as the weapon says.
var hands_apart := -1.0
## How far each fist, [right, left], is turned over on the shaft: 0 thumbs toward the head, as one swings it, 1 thumbs away from it, as one
## leans on a hammer that stands on its head. In between the hand is open and off the shaft: turn them one after the other.
var fists_turned: Array = []
## The widest angle between forearm and blade, in degrees; 0 asks for none. A movement that carries the blade itself sets it.
var wrist_limit := 0.0
## Where the wrists are, said outright: [right hand, left hand], each [to the character's left, up, ahead] of the middle of the shoulder
## line, in shoulder widths, leaning with the body. Empty: the movement decides. Two hands that cross are exact here, where a pose read
## from a drawing has to guess the arm it cannot see.
var hands_at: Array = []
## The same for the ankles: [right foot, left foot], each [to the character's left, up, ahead] of the hips, in leg lengths, leaning with
## the body; the knees bend forward and out. For a body that touches nothing: a dive, a leap, a fall.
var feet_at: Array = []
## Bow aim: 0 = the bow arm follows the clip, 1 = it is solved straight out at shoulder height
## toward the actor's facing with the bow upright (most clip libraries have no bow-hold pose).
var aim := 0.0
## The finger preset hands show with no weapon (unarmed archetype: "fist"); "" = relaxed.
var unarmed_preset := ""
var primary_hand := "right"
## A weapon's own finger curls (the bundle's `finger_curls`), used as the preset "weapon".
var _weapon_curls := {}
var _curled := {}                  # side + preset -> [[bone, its rotation], ...]
var _last_wrist := {}
var _last_lead := {}
var _moved_by := Vector3.INF         # how far a heavy weapon was moved from where the arms had it, last tick
var _own_follow := "hand"          # how this weapon is held unless the weapon track says otherwise
var _own_tilt := 12.0
var _own_mode := LuminaTypes.GripMode.ONE_HANDED
var _own_fingers := "relaxed"
## Off-hand world-space error of the last solve (metres) — the capture checks this.
var last_offhand_error := -1.0
## How far each wrist was bent when a heavy weapon was last held, in degrees between forearm and knuckles.
var last_wrist_bend := {}

var _sockets := {}
var _palm_r := Vector3(-0.045, -0.018, 0.0)
var _palm_l := Vector3(0.045, -0.018, 0.0)


func setup(a: LuminaActor) -> void:
	actor = a
	var scale := 1.0
	if a.has_bone("rightHand") and a.has_bone("rightMiddleProximal"):
		var sk := a.skeleton
		var d := sk.get_bone_global_rest(a.bone_index("rightMiddleProximal")).origin.distance_to(sk.get_bone_global_rest(a.bone_index("rightHand")).origin)
		scale = clampf(d / 0.085, 0.5, 2.0)
	_palm_r *= scale
	_palm_l *= scale


func set_weapon(w: Node3D, b: Dictionary, mode: int) -> void:
	weapon = w
	bundle = b
	grip_mode = mode
	_sockets.clear()
	var socks: Dictionary = b.get("sockets", {})
	for name in socks:
		var s: Dictionary = socks[name]
		var basis := Basis.from_euler(LuminaTypes.vec3(s.get("rot_deg")) * (PI / 180.0), EULER_ORDER_YXZ)
		_sockets[name] = Transform3D(basis, LuminaTypes.vec3(s.get("pos")))
	primary_hand = str(b.get("primary_hand", "right")) if w != null else "right"
	_weapon_curls = b.get("finger_curls", {}) if w != null else {}
	_curled.clear()
	_own_follow = str(b.get("blade_follow", "hand"))
	_own_tilt = float(b.get("blade_tilt_deg", 12.0))
	blade_follow = _own_follow
	blade_tilt_deg = _own_tilt
	other = null
	blade_point = []
	hands_at = []
	feet_at = []
	other_held = true
	other_fingers = "relaxed"
	if w != null:
		finger_preset = "weapon" if not _weapon_curls.is_empty() else str(b.get("finger_preset", "sword_grip"))
	else:
		finger_preset = "relaxed"
	_own_mode = grip_mode
	_own_fingers = finger_preset


func socket_local(name: String) -> Transform3D:
	return _sockets.get(name, Transform3D.IDENTITY)


func set_state(state: Dictionary) -> void:
	if state.has("grip_mode"):
		grip_mode = LuminaTypes.grip_mode_from_string(str(state["grip_mode"]))
	if state.has("finger_preset"):
		finger_preset = str(state["finger_preset"])
	if state.has("secondary_ik_weight"):
		secondary_ik_weight = clampf(float(state["secondary_ik_weight"]), 0.0, 1.0)
	if state.has("blade_follow"):
		blade_follow = str(state["blade_follow"])
	if state.has("blade_tilt_deg"):
		blade_tilt_deg = float(state["blade_tilt_deg"])
	blade_point = state["blade_point"] if state.get("blade_point") is Array else []
	blade_sure = clampf(float(state.get("blade_sure", 1.0)), 0.0, 1.0)
	wrist_limit = float(state.get("wrist_limit", 0.0))
	face_point = state["face_point"] if state.get("face_point") is Array else []
	face_sure = clampf(float(state.get("face_sure", 0.0)), 0.0, 1.0)
	grip_point = state["grip_point"] if state.get("grip_point") is Array else []
	grip_sure = clampf(float(state.get("grip_sure", 0.0)), 0.0, 1.0)
	hands_apart = float(state.get("hands_apart", -1.0))
	fists_turned = state["fists_turned"] if state.get("fists_turned") is Array else []
	hands_at = state["hands_at"] if state.get("hands_at") is Array else []
	feet_at = state["feet_at"] if state.get("feet_at") is Array else []
	if state.has("aim"):
		aim = clampf(float(state["aim"]), 0.0, 1.0)
	other_held = bool(state.get("other_hand", true))
	other_fingers = str(state.get("other_fingers", "relaxed"))
	if weapon == null and state.has("finger_preset"):
		unarmed_preset = str(state["finger_preset"])


func reset() -> void:
	_last_wrist.clear()
	_moved_by = Vector3.INF
	_last_lead.clear()
	blade_follow = _own_follow
	blade_tilt_deg = _own_tilt
	# What a skill said outright ends with it, also when it is broken off: else the hands stay where it held them last.
	grip_mode = _own_mode
	finger_preset = _own_fingers
	secondary_ik_weight = 1.0
	aim = 0.0
	blade_point = []
	blade_sure = 1.0
	wrist_limit = 0.0
	hands_at = []
	feet_at = []
	other_held = true
	other_fingers = "relaxed"


## Weapon orientation for "forearm" mode: blade along the forearm, edge leading the motion.
func _forearm_weapon_basis(hn: Basis, wrist: Vector3, side := "right") -> Basis:
	var elbow := actor.get_bone_world(side + "LowerArm").origin
	var before: Vector3 = _last_lead.get(side, Vector3.ZERO)
	var fdir := (wrist - elbow).normalized()
	var thumb := (hn * Vector3(0, 0, 1)).normalized()
	var perp := thumb - fdir * thumb.dot(fdir)
	perp = perp.normalized() if perp.length_squared() > 1e-8 else fdir.cross(Vector3.UP).normalized()
	var t := deg_to_rad(blade_tilt_deg)
	var blade := (fdir * cos(t) + perp * sin(t)).normalized()
	var lead := Vector3.ZERO
	if _last_wrist.has(side):
		var v: Vector3 = wrist - (_last_wrist[side] as Vector3)
		lead = v - blade * v.dot(blade)
	if lead.length() < 0.004:
		lead = before - blade * before.dot(blade) if before != Vector3.ZERO else (Vector3.UP - blade * blade.y)
	lead = lead.normalized()
	if before != Vector3.ZERO and lead.dot(before) < 0.0:
		lead = -lead   # the blade is double-edged: never flip it over for a reversing hand
	_last_lead[side] = lead
	return Basis(lead, blade, lead.cross(blade).normalized()).orthonormalized()


## One hand, "forearm" mode: how far a wrist gives toward the little finger, and how far a handle lies
## diagonally across the palm. A blade can only come as near to the arm's line as these two let it.
const WRIST_GIVES := 30.0
const HANDLE_LEANS := 30.0
const FIST_LEANS := 42.0             # of a fist closed round a shaft with both hands on it, near its end


## The blade carried on along the arm by a hand that could really do it: [the hand's frame, the weapon's].
## Turning the wrist alone would bend it further than a hand can.
func _held_along_arm(hn: Basis, wrist: Vector3, side: String) -> Array:
	var fdir := (wrist - actor.get_bone_world(side + "LowerArm").origin).normalized()
	var thumb := (hn * Vector3(0, 0, 1)).normalized()
	var perp := thumb - fdir * thumb.dot(fdir)
	perp = perp.normalized() if perp.length_squared() > 1e-6 else fdir.cross(Vector3.UP).normalized()
	var t := deg_to_rad(maxf(blade_tilt_deg, 90.0 - WRIST_GIVES - HANDLE_LEANS))
	var blade := fdir * cos(t) + perp * sin(t)
	var fingers := fdir * sin(t) - perp * cos(t)              # square to the blade: a handle straight across the palm
	var x := fingers if side == "left" else -fingers
	var said := _pointed(side)
	if said != Vector3.ZERO and blade_sure > 0.0:
		blade = blade.slerp(said, blade_sure) if blade.dot(said) > -0.98 else said
		if wrist_limit > 0.0 and rad_to_deg(blade.angle_to(fdir)) > wrist_limit:
			var off := (blade - fdir * blade.dot(fdir)).normalized()
			blade = fdir * cos(deg_to_rad(wrist_limit)) + off * sin(deg_to_rad(wrist_limit))
		fingers = fdir - blade * fdir.dot(blade)
		fingers = fingers.normalized() if fingers.length_squared() > 1e-4 else perp
		x = fingers if side == "left" else -fingers
		t = lerpf(t, PI / 2, blade_sure)
	var straight := Basis(x, blade.cross(x), blade).orthonormalized()
	# then the hand turns back toward the arm's line while the handle stays
	var lean := minf(deg_to_rad(HANDLE_LEANS), maxf(0.0, PI / 2 - t))
	var hand := Basis(fingers.cross(blade).normalized(), lean) * straight
	return [hand.orthonormalized(), (straight * (GRIP_BASIS_LEFT if side == "left" else GRIP_BASIS)).orthonormalized()]


## A two-handed weapon between how it is held anyway and where it is told to point. It starts from the very hold it has when nothing is
## said: fading toward any other made the head jump on the tick the fade ended.
func _on_its_way(hn: Basis, wrist: Vector3) -> Array:
	var free := (_forearm_weapon_basis(hn, wrist) * GRIP_BASIS.inverse()).orthonormalized() if blade_follow == "forearm" else hn
	var sure := blade_sure
	blade_sure = 1.0
	var said := _held_along_arm(hn, wrist, "right")
	blade_sure = sure
	return [Basis(Quaternion(free).slerp(Quaternion(said[0]), sure)), Basis(Quaternion((free * GRIP_BASIS).orthonormalized()).slerp(Quaternion(said[1]), sure))]


## The other hand's place on the shaft, `hands_apart` from the first.
func _second_grip() -> Vector3:
	var at := socket_local("secondary_grip").origin
	var first := socket_local("primary_grip").origin
	return at if hands_apart < 0.0 else first + (at - first).normalized() * hands_apart


## The weapon turned about its own shaft until its front looks as near to `face_point` as it can.
func _faced(basis: Basis) -> Basis:
	if face_point.size() != 3 or face_sure <= 0.0:
		return basis
	var d := LuminaTypes.vec3(face_point)
	var ahead := actor.get_forward()
	var own := basis * socket_local("primary_grip").basis.inverse()
	var shaft := own.y.normalized()
	var want := Vector3.UP.cross(ahead) * d.x + Vector3.UP * d.y + ahead * d.z
	want -= shaft * want.dot(shaft)
	if want.length() < 0.05:
		return basis
	return (Basis(shaft, own.z.normalized().signed_angle_to(want.normalized(), shaft) * face_sure) * basis).orthonormalized()


## The direction a scene gave this hand's blade, in the world; zero when it gave none.
func _pointed(side: String) -> Vector3:
	if blade_point.size() != 2:
		return Vector3.ZERO
	var d := LuminaTypes.vec3(blade_point[1 if side == "left" else 0])
	var ahead := actor.get_forward()
	return (Vector3.UP.cross(ahead) * d.x + Vector3.UP * d.y + ahead * d.z).normalized()


## Pose a hand bone so its normalised frame is `hand_basis` (world).
func _set_hand_basis(side: String, hand_basis: Basis) -> void:
	var sk := actor.skeleton
	var ih := actor.bone_index(side + "Hand")
	var il := actor.bone_index(side + "LowerArm")
	if ih < 0 or il < 0:
		return
	var lower_global := (sk.global_transform.basis * sk.get_bone_global_pose(il).basis).orthonormalized()
	var desired := (hand_basis * actor.model.global_transform.basis.orthonormalized().inverse()
		* sk.global_transform.basis.orthonormalized() * actor.rest_global_basis(ih)).orthonormalized()
	sk.set_bone_pose_rotation(ih, (lower_global.inverse() * desired).get_rotation_quaternion())


## Fingers, weapon placement, then the off-hand IK. Call after the FK pose for the tick.
##
## Two-handed grips are a closed loop (both hands on one handle), which authored FK angles alone
## cannot guarantee on every body: a pose keyed for a long-armed rig can leave the handle out of a
## short-armed character's off-hand reach. The weapon keeps the orientation the primary hand's FK
## gives it, but when either hand could not reach its socket the handle slides toward the
## chest-front centreline until both can; then both arms are solved onto their sockets. Poses that
## are reachable are left exactly as authored.
func apply() -> void:
	_place_hands()
	_place_feet()
	if weapon == null:
		# unarmed: both hands take the authored preset (a brawler's fists), else relax
		var bare := unarmed_preset if unarmed_preset != "" else "relaxed"
		_apply_fingers("right", bare)
		_apply_fingers("left", bare)
		last_offhand_error = -1.0
		return
	if primary_hand == "left":
		_apply_left_primary()
		return
	_apply_fingers("right", finger_preset)
	var two := grip_mode == LuminaTypes.GripMode.TWO_HANDED
	var paired := other != null and not two
	_apply_fingers("left", finger_preset if two or (paired and other_held) else (other_fingers if paired else "relaxed"))
	last_offhand_error = -1.0
	if not actor.has_bone("rightHand"):
		return
	var hand_t := actor.get_bone_world("rightHand")
	var hn := actor.normalized_world_basis(actor.bone_index("rightHand"))
	var held := Basis()
	var along := (blade_follow == "forearm" and not two) or (blade_point.size() == 2 and blade_sure > 0.0)
	if along:
		var both := _held_along_arm(hn, hand_t.origin, "right") if not two or blade_sure >= 1.0 else _on_its_way(hn, hand_t.origin)
		hn = both[0]
		held = both[1]
		_set_hand_basis("right", hn)
		hand_t = actor.get_bone_world("rightHand")
	elif blade_follow == "forearm":
		# derive the weapon frame from the arm, then turn the hand to hold it that way
		var wb := _forearm_weapon_basis(hn, hand_t.origin)
		hn = (wb * GRIP_BASIS.inverse()).orthonormalized()
		_set_hand_basis("right", hn)
		hand_t = actor.get_bone_world("rightHand")
	_last_wrist["right"] = hand_t.origin
	var grip_world := Transform3D(held if along else hn * GRIP_BASIS, hand_t.origin + hn * _palm_r)
	var prim_inv := socket_local("primary_grip").affine_inverse()
	if two and _sockets.has("secondary_grip") and _arm_ok("left") and _arm_ok("right"):
		grip_world.basis = _faced(grip_world.basis)
		var set_at := Vector3.ZERO
		var set_down := grip_point.size() == 3 and grip_sure > 0.0 and actor.has_bone("leftFoot") and actor.has_bone("rightFoot")
		if set_down:
			var g := LuminaTypes.vec3(grip_point)
			var from := (actor.get_bone_world("leftFoot").origin + actor.get_bone_world("rightFoot").origin) * 0.5
			var way := actor.get_forward()
			# never lower than the head needs under it: a finger's breadth short and it would tip over onto a corner
			set_at = Vector3(from.x, maxf(g.y, _standing_height(grip_world.basis)), from.z) + Vector3.UP.cross(way) * g.x + way * g.z
			grip_world.origin = grip_world.origin.lerp(set_at, grip_sure)
		var sec_from_prim := prim_inv * _second_grip()
		var p := grip_world.origin
		var basis := grip_world.basis
		# aim the midpoint between the two grips at the chest front, not the primary grip itself
		var center := _chest_front() - (basis * sec_from_prim) * 0.5
		var moved := set_down
		# measured as the shaft will lie once its head has come to rest on the floor
		var out := _clear_of_body(Transform3D(_off_the_floor(grip_world) * basis, p), sec_from_prim)
		if out != Vector3.ZERO:
			p += out
			moved = true
		var before := p
		var reached := false
		for _i in 40:
			var sec := basis * sec_from_prim + p
			if _reachable("left", sec - hn * _palm_l) and _reachable("right", p - hn * _palm_r):
				reached = true
				break
			p = p.lerp(center, 0.1)
			moved = true
		if not reached and bundle.has("heavy_head"):
			p = _nearest_to_both(before, center, basis * sec_from_prim, hn)
		# Broad shoulders on short arms can leave even the chest-front point out of the off-hand's
		# reach for some blade angles: then carry both grips the rest of the way toward the off-hand
		# shoulder, to 96% of its reach, and let the primary arm follow.
		var wl := basis * sec_from_prim + p - hn * _palm_l
		var sh := actor.get_bone_world("leftUpperArm").origin
		var reach_l := _arm_lengths("left")
		var max_d := (reach_l.x + reach_l.y) * 0.96
		if wl.distance_to(sh) > max_d:
			p += sh + (wl - sh).normalized() * max_d - wl
			moved = true
		# reaching for the handle must not have drawn it back into him
		p += _clear_of_body(Transform3D(_off_the_floor(Transform3D(basis, p)) * basis, p), sec_from_prim) * 0.8
		if set_down:                                           # what stands on the floor does not follow his arms; they follow it
			p = p.lerp(set_at, grip_sure)
		if bundle.has("heavy_head"):                           # so much steel does not hop: what the grip is moved by changes evenly
			var by := p - grip_world.origin
			_moved_by = _moved_by.lerp(by, 0.4) if _moved_by != Vector3.INF else by
			p = grip_world.origin + _moved_by
		if set_down:                                           # a block goes over its corner on the way to its flat, and the hands rise with it: held lower, it would snap over
			p.y = lerpf(p.y, maxf(p.y, _standing_height(basis)), smoothstep(0.0, 0.4, grip_sure))
		p = grip_world.origin.lerp(p, secondary_ik_weight)         # a hand on its way to the handle moves it only as far as it has come
		grip_world.origin = p
		if moved and secondary_ik_weight > 0.0:
			_solve_arm("right", p - hn * _palm_r, hn, 1.0)
	var lifted := _off_the_floor(grip_world)
	if lifted != Basis.IDENTITY:                               # the hand tips with the shaft it holds
		grip_world.basis = lifted * grip_world.basis
		hn = (lifted * hn).orthonormalized()
		_solve_arm("right", grip_world.origin - hn * _palm_r, hn, 1.0)
	weapon.global_transform = grip_world * prim_inv
	if other != null:
		other.visible = paired and other_held and actor.has_bone("leftHand")
		if other.visible:
			_place_other(prim_inv)
	if two and _sockets.has("secondary_grip") and _arm_ok("left"):
		var socket := weapon.global_transform * Transform3D(socket_local("secondary_grip").basis, _second_grip())
		if bundle.has("heavy_head"):
			var shaft := (weapon.global_transform.basis * Vector3.UP).normalized()
			_close_round("right", grip_world.origin, shaft, hn, secondary_ik_weight)
			hn = _close_round("left", socket.origin, shaft, hn, secondary_ik_weight)
		else:
			_solve_arm("left", socket.origin - hn * _palm_l, hn, secondary_ik_weight)
		var palm := actor.get_bone_world("leftHand").origin + hn * _palm_l
		last_offhand_error = palm.distance_to(socket.origin)


## One hand closed round a shaft that is where it is. A round shaft turns in the fist, so the hand need not sit on it as the weapon's
## edge says: the knuckles go the way the forearm comes, the handle lies a little across the palm, and what is still missing the elbow gives
## by swinging out. Taking the hand from the weapon alone broke the wrist by a right angle whenever arm and shaft ran the same way.
func _close_round(side: String, at: Vector3, shaft: Vector3, was: Basis, weight: float) -> Basis:
	var over := clampf(float(fists_turned[1 if side == "left" else 0]), 0.0, 1.0) if fists_turned.size() == 2 else 0.0
	if over <= 0.0:
		return _closed(side, at, shaft, was, weight)
	if over >= 1.0:
		return _closed(side, at, -shaft, was, weight)
	# on its way from one to the other: it opens, comes off toward him and turns about the forearm
	var one := _closed(side, at, shaft, was, 0.0)
	var two := _closed(side, at, -shaft, was, 0.0)
	var arm := (_fingers_of(side, one) + _fingers_of(side, two)).normalized()
	var u := smoothstep(0.0, 1.0, over)
	var half := Basis(arm, (PI if side == "left" else -PI) * 0.5) * one          # by way of the thumb up, not down
	var hand := Basis(Quaternion(one.orthonormalized()).slerp(Quaternion(half.orthonormalized()), u * 2.0)) if u < 0.5 \
		else Basis(Quaternion(half.orthonormalized()).slerp(Quaternion(two.orthonormalized()), u * 2.0 - 1.0))
	var palm := _palm_l if side == "left" else _palm_r
	_solve_arm(side, at - hand * palm - arm * 0.05 * sin(PI * u), hand, weight)
	_apply_fingers(side, "relaxed")
	last_wrist_bend[side] = rad_to_deg((actor.get_bone_world(side + "Hand").origin - actor.get_bone_world(side + "LowerArm").origin).angle_to(_fingers_of(side, hand)))
	return hand


func _closed(side: String, at: Vector3, shaft: Vector3, was: Basis, weight: float) -> Basis:
	var shoulder := actor.get_bone_world(side + "UpperArm").origin
	var len := _arm_lengths(side)
	var palm := _palm_l if side == "left" else _palm_r
	var sum := 0.0
	var swing := 0.0
	var least := INF
	var tries: Array[Vector2] = []
	for k in 13:                                               # from a little inward to well out
		var turn := deg_to_rad(-20.0 + 10.0 * k)
		var hand := was
		var bend := 0.0
		for _i in 3:
			var wrist := at - hand * palm
			var arm := (wrist - _elbow(side, shoulder, wrist, len, turn)).normalized()
			hand = _fist(side, shaft, arm, hand)
			bend = rad_to_deg(arm.angle_to(_fingers_of(side, hand)))
		var cost := pow(maxf(bend - 15.0, 0.0) / 12.0, 2.0) + pow(rad_to_deg(turn) / 45.0, 2.0)
		tries.append(Vector2(turn, cost))
		least = minf(least, cost)
	for q in tries:                                            # leaning to the best rather than choosing it: a choice would flip from one tick to the next
		var share := exp(-(q.y - least) / 0.6)
		sum += share
		swing += q.x * share
	swing /= sum
	var hand := was
	for _i in 4:
		var wrist := at - hand * palm
		hand = _fist(side, shaft, (wrist - _elbow(side, shoulder, wrist, len, swing)).normalized(), hand)
	_solve_arm(side, at - hand * palm, hand, weight, swing)
	last_wrist_bend[side] = rad_to_deg((actor.get_bone_world(side + "Hand").origin - actor.get_bone_world(side + "LowerArm").origin).angle_to(_fingers_of(side, hand)))
	return hand


func _fingers_of(side: String, hand: Basis) -> Vector3:
	return hand.x if side == "left" else -hand.x


## A fist round `shaft`, its knuckles as near to the forearm's line as the handle lets them.
func _fist(side: String, shaft: Vector3, arm: Vector3, was: Basis) -> Basis:
	var over := arm - shaft * arm.dot(shaft)
	var old := _fingers_of(side, was)
	old = (old - shaft * old.dot(shaft)).normalized()
	# along the shaft the arm says nothing, and the hand stays as it was
	var fingers := (old * 0.08 + over).normalized() if (old * 0.08 + over).length() > 0.01 else old
	var x := fingers if side == "left" else -fingers
	var straight := Basis(x, shaft.cross(x), shaft).orthonormalized()
	var off := fingers.signed_angle_to(arm, fingers.cross(shaft).normalized())
	return (Basis(fingers.cross(shaft).normalized(), deg_to_rad(FIST_LEANS) * tanh(off / deg_to_rad(FIST_LEANS))) * straight).orthonormalized()


## Where the elbow comes, swung out by `swing` from where it hangs.
func _elbow(side: String, s: Vector3, wrist: Vector3, len: Vector2, swing: float) -> Vector3:
	var to := wrist - s
	var d := clampf(to.length(), absf(len.x - len.y) + 1e-4, len.x + len.y - 1e-4)
	var dir := to.normalized()
	var cos_a := clampf((len.x * len.x + d * d - len.y * len.y) / (2.0 * len.x * d), -1.0, 1.0)
	return s + dir * (len.x * cos_a) + _elbow_way(side, dir, swing) * (len.x * sqrt(1.0 - cos_a * cos_a))


func _elbow_way(side: String, dir: Vector3, swing := 0.0) -> Vector3:
	var facing := _facing()
	var outward := (Vector3.UP.cross(facing) if bundle.has("heavy_head") else actor.global_transform.basis.x.normalized()) * (1.0 if side == "left" else -1.0)
	var pole := (Vector3.DOWN * 0.75 - facing * 0.35 + outward * 0.15).normalized()
	var perp := pole - dir * pole.dot(dir)
	if perp.length_squared() < 1e-8:
		perp = Vector3.DOWN - dir * dir.y
	perp = perp.normalized()
	if swing == 0.0:
		return perp
	return perp.rotated(dir, swing * (1.0 if dir.cross(perp).dot(outward) >= 0.0 else -1.0))


## Where between two places the hands come nearest to reaching both grips when nowhere is in reach. Going all the way to the chest
## instead made the weapon jump a quarter of a metre on the tick some place in between came into reach.
func _nearest_to_both(from: Vector3, to: Vector3, sec: Vector3, hn: Basis) -> Vector3:
	var short := func(p: Vector3) -> float:
		var out := 0.0
		for side: String in ["left", "right"]:
			var len := _arm_lengths(side)
			var wrist := p + sec - hn * _palm_l if side == "left" else p - hn * _palm_r
			out = maxf(out, actor.get_bone_world(side + "UpperArm").origin.distance_to(wrist) - (len.x + len.y) * _stretch())
		return out
	var a := 0.0
	var b := 1.0
	for _i in 24:
		var third := (b - a) / 3.0
		if short.call(from.lerp(to, a + third)) < short.call(from.lerp(to, b - third)):
			b -= third
		else:
			a += third
	return from.lerp(to, (a + b) * 0.5)


## How high the first hand is on a weapon with a heavy head that is held as `grip` says and just touches the floor with it.
func _standing_height(grip: Basis) -> float:
	var head: Array = bundle.get("heavy_head", [])
	if head.size() != 2:
		return 0.0
	var b := (grip * socket_local("primary_grip").basis.inverse()).orthonormalized()
	return _head_depth(b, head[1]) - b.y.y * float(head[0]) + 0.002


## From the middle of a heavy head down to its lowest point.
func _head_depth(b: Basis, size: Variant) -> float:
	if not size is Array:
		return float(size)
	var block := LuminaTypes.vec3(size)
	return absf(b.x.y) * block.x + absf(b.y.y) * block.y + absf(b.z.y) * block.z


## The turn that keeps a heavy head (`heavy_head` of the weapon: [metres up the shaft, radius or half sizes]) on the floor when the arms swing it deeper:
## it comes to rest there and is dragged. Any other weapon is left alone.
func _off_the_floor(grip: Transform3D, floor_y := 0.0) -> Basis:
	var head: Array = bundle.get("heavy_head", [])
	if head.size() != 2:
		return Basis.IDENTITY
	var own := socket_local("primary_grip").basis.inverse()
	var turned := Basis.IDENTITY
	for _i in 4 if head[1] is Array else 1:                    # a block stands on whichever corner is lowest, and which that is changes as it tips
		var b := (turned * grip.basis * own).orthonormalized()
		var shaft := b.y
		var deep := _head_depth(b, head[1])
		var lowest := clampf((floor_y + deep - grip.origin.y) / float(head[0]), -1.0, 0.98)
		if shaft.y >= lowest - 1e-4:
			break
		var flat := Vector3(shaft.x, 0.0, shaft.z)
		flat = flat.normalized() if flat.length() > 0.02 else actor.get_forward()
		turned = Basis(Quaternion(shaft, (flat * sqrt(1.0 - lowest * lowest) + Vector3.UP * lowest).normalized())) * turned
	return turned


## How far a long shaft in two hands must come forward so that neither it nor the hand at its lower end passes through the body: metres
## ahead of the chest. Only for a weapon with a heavy head on a body that knows its own `girth` (half its width, and how far it stands
## out in front and behind the chest bone); what is beside, above or below the trunk is left alone, and it sets in gently.
func _clear_of_body(grip: Transform3D, sec: Vector3) -> Vector3:
	var girth: Dictionary = actor.rig.get("girth", {})
	if girth.is_empty() or not bundle.has("heavy_head") or not actor.has_bone("hips"):
		return Vector3.ZERO
	var l := actor.get_bone_world("leftUpperArm").origin
	var r := actor.get_bone_world("rightUpperArm").origin
	var hip := actor.get_bone_world("hips").origin
	var chest := actor.get_bone_world("chest").origin
	var up := (chest - hip).normalized()
	var left := (l - r).normalized()
	left = (left - up * left.dot(up)).normalized()
	var ahead := left.cross(up)
	var tall := ((l + r) * 0.5 - hip).dot(up)
	var side := float(girth["side"]) + 0.05
	var front := float(girth["front"]) + 0.06
	var need := 0.0
	for k in 11:
		var q := grip.origin + grip.basis * sec * lerpf(-0.6, 1.6, k / 10.0) - hip
		var h := q.dot(up)
		var inside := 1.0 - pow(q.dot(left) / side, 2.0)
		if inside <= 0.0:
			continue
		var level := smoothstep(-0.25, -0.05, h) * (1.0 - smoothstep(tall - 0.05, tall + 0.15, h))
		need = maxf(need, (front * sqrt(inside) - q.dot(ahead)) * smoothstep(0.0, 0.35, inside) * level)
	return ahead * minf(need, 0.6)


## The left hand's blade, by the same rules as the right's, mirrored.
func _place_other(prim_inv: Transform3D) -> void:
	var hand_t := actor.get_bone_world("leftHand")
	var hn := actor.normalized_world_basis(actor.bone_index("leftHand"))
	var held := hn * GRIP_BASIS_LEFT
	if blade_follow == "forearm" or blade_point.size() == 2:
		var both := _held_along_arm(hn, hand_t.origin, "left")
		hn = both[0]
		held = both[1]
		_set_hand_basis("left", hn)
		hand_t = actor.get_bone_world("leftHand")
	_last_wrist["left"] = hand_t.origin
	other.global_transform = Transform3D(held, hand_t.origin + hn * _palm_l) * prim_inv


## A weapon held in the left hand (a bow): it hangs off the left palm through the mirrored grip.
func _apply_left_primary() -> void:
	_apply_fingers("left", finger_preset)
	_apply_fingers("right", "relaxed")
	last_offhand_error = -1.0
	if not actor.has_bone("leftHand"):
		return
	if aim > 0.0 and _arm_ok("left"):
		# bow upright in front of the bow shoulder: limbs (+X) toward the facing, +Y up, canted a
		# little toward the draw side as archers hold it
		var fwd := actor.get_forward()
		var wb := Basis(fwd, Vector3.UP, fwd.cross(Vector3.UP)).orthonormalized()
		wb = Basis(fwd, deg_to_rad(-8.0)) * wb
		var hb := (wb * GRIP_BASIS_LEFT.inverse()).orthonormalized()
		var len := _arm_lengths("left")
		var grip := actor.get_bone_world("leftUpperArm").origin + fwd * (len.x + len.y) * 0.9 + Vector3.UP * 0.02
		_solve_arm("left", grip - hb * _palm_l, hb, aim)
	var hand_t := actor.get_bone_world("leftHand")
	var hn := actor.normalized_world_basis(actor.bone_index("leftHand"))
	var grip_world := Transform3D(hn * GRIP_BASIS_LEFT, hand_t.origin + hn * _palm_l)
	weapon.global_transform = grip_world * socket_local("primary_grip").affine_inverse()


# ------------------------------------------------------------------ for weapon parts

func arm_ok(side: String) -> bool:
	return _arm_ok(side)


## The palm centre's offset from the wrist, in the hand's normalised frame.
func palm(side: String) -> Vector3:
	return _palm_r if side == "right" else _palm_l


func solve_arm(side: String, target: Vector3, hand_basis: Basis, weight: float) -> void:
	_solve_arm(side, target, hand_basis, weight)


func apply_fingers(side: String, preset: String) -> void:
	_apply_fingers(side, preset)


func _arm_ok(side: String) -> bool:
	return actor.has_bone(side + "UpperArm") and actor.has_bone(side + "LowerArm") and actor.has_bone(side + "Hand")


func _arm_lengths(side: String) -> Vector2:
	var sk := actor.skeleton
	var u := sk.get_bone_global_rest(actor.bone_index(side + "UpperArm")).origin
	var l := sk.get_bone_global_rest(actor.bone_index(side + "LowerArm")).origin
	var h := sk.get_bone_global_rest(actor.bone_index(side + "Hand")).origin
	var s := actor.model.global_transform.basis.get_scale().x
	return Vector2(u.distance_to(l), l.distance_to(h)) * s


func _reachable(side: String, wrist: Vector3) -> bool:
	var len := _arm_lengths(side)
	return actor.get_bone_world(side + "UpperArm").origin.distance_to(wrist) <= (len.x + len.y) * _stretch()


## How straight an arm may be on the handle. With a heavy head less: an arm at full stretch has no elbow left to spare its wrist.
func _stretch() -> float:
	return 0.91 if bundle.has("heavy_head") else 0.97


func _place_hands() -> void:
	if hands_at.size() != 2 or not _arm_ok("left") or not _arm_ok("right") or not actor.has_bone("hips"):
		return
	var l := actor.get_bone_world("leftUpperArm").origin
	var r := actor.get_bone_world("rightUpperArm").origin
	var middle := (l + r) * 0.5
	var width := l.distance_to(r)
	var left := (l - r) / maxf(width, 1e-4)
	var up := middle - actor.get_bone_world("hips").origin
	up = (up - left * up.dot(left)).normalized()
	var ahead := left.cross(up)
	for side: String in ["right", "left"]:
		var at := LuminaTypes.vec3(hands_at[0 if side == "right" else 1]) * width
		var out := left if side == "left" else -left
		LuminaLimbIK.solve(actor, side + "UpperArm", side + "LowerArm", side + "Hand", middle + left * at.x + up * at.y + ahead * at.z, (out * 0.45 - up + ahead * 0.2).normalized())


func _place_feet() -> void:
	if feet_at.size() != 2 or not actor.has_bone("chest"):
		return
	for bone in ["leftUpperLeg", "leftLowerLeg", "leftFoot", "rightUpperLeg", "rightLowerLeg", "rightFoot"]:
		if not actor.has_bone(bone):
			return
	var l := actor.get_bone_world("leftUpperLeg").origin
	var r := actor.get_bone_world("rightUpperLeg").origin
	var middle := (l + r) * 0.5
	var left := (l - r).normalized()
	var up := actor.get_bone_world("chest").origin - middle
	up = (up - left * up.dot(left)).normalized()
	var ahead := left.cross(up)
	var knee := actor.get_bone_world("leftLowerLeg").origin
	var leg := l.distance_to(knee) + knee.distance_to(actor.get_bone_world("leftFoot").origin)
	for side: String in ["right", "left"]:
		var at := LuminaTypes.vec3(feet_at[0 if side == "right" else 1]) * leg
		var out := left if side == "left" else -left
		LuminaLimbIK.solve(actor, side + "UpperLeg", side + "LowerLeg", side + "Foot", middle + left * at.x + up * at.y + ahead * at.z, (ahead + out * 0.9).normalized())


## Which way he faces. With a heavy head it is read from his shoulders: the actor's own heading turns on the tick a scene hands over to an
## idle that stands half sideways, though nothing of him moves, and the maul jumped with it.
func _facing() -> Vector3:
	if bundle.has("heavy_head"):
		var across := (actor.get_bone_world("leftUpperArm").origin - actor.get_bone_world("rightUpperArm").origin) * Vector3(1, 0, 1)
		if across.length() > 0.05:
			return across.normalized().cross(Vector3.UP)
	return actor.get_forward()


## A point in front of the chest between the shoulders, where two hands can always meet.
func _chest_front() -> Vector3:
	var l := actor.get_bone_world("leftUpperArm").origin
	var r := actor.get_bone_world("rightUpperArm").origin
	var reach := _arm_lengths("right")
	return (l + r) * 0.5 + _facing() * (reach.x + reach.y) * 0.55 + Vector3.DOWN * reach.x * 0.6


func _apply_fingers(side: String, preset: String) -> void:
	var key := side + preset
	if not _curled.has(key):
		_curled[key] = _curl(side, preset)
	for joint: Array in _curled[key]:
		actor.skeleton.set_bone_pose_rotation(joint[0], joint[1])


func _curl(side: String, preset: String) -> Array:
	var out := []
	var p: Dictionary = FINGER_PRESETS.get(preset, FINGER_PRESETS["relaxed"])
	if preset == "weapon" and not _weapon_curls.is_empty():
		p = FINGER_PRESETS["relaxed"].duplicate()
		p.merge(_weapon_curls, true)
	var sgn := 1.0 if side == "right" else -1.0
	for finger in FINGER_JOINTS:
		var curls: Array = p[finger]
		var joints: Array = FINGER_JOINTS[finger]
		var axis := Vector3(0, 0, sgn)
		if finger == "Thumb":
			# across the palm and over the closed fingers, not straight down away from them
			axis = Vector3(0.49, -0.73 * sgn, 0.49 * sgn).normalized()
		for j in 3:
			var name: String = side + str(joints[j])
			if actor.has_bone(name):
				var bone := actor.bone_index(name)
				out.append([bone, actor.bone_rotation(bone, Quaternion(axis, deg_to_rad(float(curls[j]))))])
	return out


## Analytical two-bone solve of one arm: wrist onto `target`, elbow toward a pole below, behind
## and outside the shoulder, hand matched to the normalised grip basis `hand_basis`. `weight` blends
## from the FK rotations (0) to the solve (1).
func _solve_arm(side: String, target: Vector3, hand_basis: Basis, weight: float, swing := 0.0) -> void:
	var sk := actor.skeleton
	var iu := actor.bone_index(side + "UpperArm")
	var il := actor.bone_index(side + "LowerArm")
	var ih := actor.bone_index(side + "Hand")
	var fk := [sk.get_bone_pose_rotation(iu), sk.get_bone_pose_rotation(il), sk.get_bone_pose_rotation(ih)]
	var s := actor.get_bone_world(side + "UpperArm").origin
	var e0 := actor.get_bone_world(side + "LowerArm").origin
	var w0 := actor.get_bone_world(side + "Hand").origin
	var a := s.distance_to(e0)
	var b := e0.distance_to(w0)
	var to_t := target - s
	var d := clampf(to_t.length(), absf(a - b) + 1e-4, a + b - 1e-4)
	var dir := to_t.normalized() if to_t.length_squared() > 1e-10 else actor.get_forward()
	var perp := _elbow_way(side, dir, swing)
	var cos_a := clampf((a * a + d * d - b * b) / (2.0 * a * d), -1.0, 1.0)
	var elbow := s + dir * (a * cos_a) + perp * (a * sqrt(1.0 - cos_a * cos_a))
	_aim_bone(iu, s, e0, elbow)
	var e1 := actor.get_bone_world(side + "LowerArm").origin
	var w1 := actor.get_bone_world(side + "Hand").origin
	_aim_bone(il, e1, w1, s + dir * d)
	var lower_global := (sk.global_transform.basis * sk.get_bone_global_pose(il).basis).orthonormalized()
	var desired_hand := (hand_basis * actor.model.global_transform.basis.orthonormalized().inverse()
		* sk.global_transform.basis.orthonormalized() * actor.rest_global_basis(ih)).orthonormalized()
	sk.set_bone_pose_rotation(ih, (lower_global.inverse() * desired_hand).get_rotation_quaternion())
	if weight < 0.999:
		var ik := [sk.get_bone_pose_rotation(iu), sk.get_bone_pose_rotation(il), sk.get_bone_pose_rotation(ih)]
		var idxs := [iu, il, ih]
		for k in 3:
			sk.set_bone_pose_rotation(idxs[k], (fk[k] as Quaternion).slerp(ik[k], weight))


## Rotate bone `idx` (whose child currently sits at `child_now`, the bone at `origin`) so the child
## points at `goal`, keeping the change as a shortest arc in world space.
func _aim_bone(idx: int, origin: Vector3, child_now: Vector3, goal: Vector3) -> void:
	var sk := actor.skeleton
	var from := (child_now - origin).normalized()
	var to := (goal - origin).normalized()
	if from.length_squared() < 1e-10 or to.length_squared() < 1e-10 or from.dot(to) > 0.999999:
		return
	var arc := Quaternion(from, to)
	var global_now := (sk.global_transform.basis * sk.get_bone_global_pose(idx).basis).orthonormalized()
	var global_new := Basis(arc) * global_now
	var parent := sk.get_bone_parent(idx)
	var parent_global := (sk.global_transform.basis * (sk.get_bone_global_pose(parent).basis if parent >= 0 else Basis.IDENTITY)).orthonormalized()
	sk.set_bone_pose_rotation(idx, (parent_global.inverse() * global_new).get_rotation_quaternion())
