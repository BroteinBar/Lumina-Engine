# SPDX-License-Identifier: MPL-2.0
extends Node
## Lumina Director: a standalone viewer that drives a LuminaStage the way a host game would
## (commands in, signals out) plus the controls an animator needs: choreography picker with YAML
## hot-reload, play / pause / step, a tick scrubber, playback speed, caster / target skin and weapon
## switchers, shader debug views, style presets, a free orbit camera, a character focus orbit
## camera (pick any spawned formation slot, up to 8 fighters) and a live signal log.
##
## Launch with scripts/run_director.sh (optionally `-- --choreography <name>`).

const SAMPLES := "res://samples/"
const CHARACTER := SAMPLES + "compiled/characters/seed_san"
const WEAPONS := SAMPLES + "compiled/weapons"
const CHOREO_DIR := SAMPLES + "choreography"
const SPEEDS := [0.25, 0.5, 1.0]
const DEBUG_VIEWS := ["Full composite", "Cel only", "Ink only", "Face SDF debug"]
const ROSTERS := ["1v1 (2)", "4v4 (8)", "boss_4v1 (5)"]

var stage: LuminaStage
var _choreos: PackedStringArray = []
var _weapons: PackedStringArray = []
var _skins: PackedStringArray = []
var _character_slots: PackedStringArray = []
var _current := ""
var _mtime := 0
var _dragging := false

var _ui: Control
var _choreo_btn: OptionButton
var _play_btn: Button
var _scrub: HSlider
var _tick_label: Label
var _log: RichTextLabel
var _skin_btn: OptionButton
var _target_skin_btn: OptionButton
var _weapon_btn: OptionButton
var _roster_btn: OptionButton
var _character_btn: OptionButton
var _character_cam: CheckButton
var _free_orbit_cb: CheckButton
var _syncing := false


func _ready() -> void:
	stage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	add_child(stage)
	for f in DirAccess.get_files_at(CHOREO_DIR):
		if f.ends_with(".yaml") or f.ends_with(".json"):
			_choreos.append(f.get_basename())
	_choreos.sort()
	for d in DirAccess.get_directories_at(WEAPONS):
		_weapons.append(d)
	_weapons.sort()
	if stage.spawn_actor(&"left_0", CHARACTER) == null or stage.spawn_actor(&"right_0", CHARACTER, &"moonlight_crimson") == null:
		push_error("Director: compile the samples first (scripts/compile_samples.sh)")
		return
	_skins = PackedStringArray((stage.get_actor(&"left_0").rig.get("skins", {}) as Dictionary).keys())
	_refresh_character_slots()
	_build_ui()
	stage.hit_frame.connect(func(id, c, t, i, p): _log_line("[color=#ff8080]hit_frame[/color] %s %s->%s #%d %s" % [id, c, t, i, _v(p)]))
	stage.sfx_cue.connect(func(cue, p): _log_line("[color=#80c0ff]sfx_cue[/color] %s %s" % [cue, _v(p)]))
	stage.vfx_event.connect(func(ev, payload): _log_line("[color=#c0a0ff]vfx_event[/color] %s" % ev))
	stage.projectile_spawned.connect(func(id, c, pid): _log_line("projectile_spawned %s %s" % [id, pid]))
	stage.action_completed.connect(func(id, c): _log_line("[color=#a0ffa0]action_completed[/color] %s by %s" % [id, c]))
	stage.tick_advanced.connect(_on_tick)
	var start := 0
	var args := OS.get_cmdline_user_args()
	var i := args.find("--choreography")
	if i >= 0 and i + 1 < args.size() and _choreos.has(args[i + 1]):
		start = _choreos.find(args[i + 1])
	_choreo_btn.select(start)
	_load_choreo(start)
	var timer := Timer.new()
	timer.wait_time = 0.5
	timer.autostart = true
	timer.timeout.connect(_poll_hot_reload)
	add_child(timer)


static func _v(p: Vector3) -> String:
	return "(%.2f, %.2f, %.2f)" % [p.x, p.y, p.z]


func _build_ui() -> void:
	var layer := CanvasLayer.new()
	layer.layer = 100
	add_child(layer)
	_ui = VBoxContainer.new()
	_ui.set_anchors_preset(Control.PRESET_TOP_WIDE)
	_ui.offset_left = 8
	_ui.offset_right = -8
	_ui.offset_top = 6
	layer.add_child(_ui)
	var bar := HBoxContainer.new()
	_ui.add_child(bar)
	_choreo_btn = _option(bar, "Choreography", Array(_choreos), func(i): _load_choreo(i))
	_button(bar, "Reload", func(): _load_choreo(_choreo_btn.selected, stage.get_tick()))
	_play_btn = _button(bar, "Pause", _toggle_play)
	_button(bar, "Step", func(): stage.set_paused(true); _play_btn.text = "Play"; stage.step_tick(1))
	_button(bar, "Restart", func(): _load_choreo(_choreo_btn.selected))
	var speed := _option(bar, "Speed", SPEEDS.map(func(s): return "%sx" % s), func(i): stage.playback_speed = SPEEDS[i])
	speed.select(2)
	_skin_btn = _option(bar, "Caster skin", Array(_skins), func(i): stage.swap_skin(&"left_0", StringName(_skins[i])))
	_target_skin_btn = _option(bar, "Target skin", Array(_skins), func(i): stage.swap_skin(&"right_0", StringName(_skins[i])))
	_target_skin_btn.select(maxi(_skins.find("moonlight_crimson"), 0))
	_weapon_btn = _option(bar, "Weapon", Array(_weapons), func(i): stage.equip_weapon(&"left_0", WEAPONS.path_join(_weapons[i])))
	var bar2 := HBoxContainer.new()
	_ui.add_child(bar2)
	_option(bar2, "Shader", DEBUG_VIEWS, func(i): stage.set_debug_view(i))
	_option(bar2, "Style", LuminaMaterialFactory.STYLE_PRESETS.keys(), func(i): stage.set_style_preset(LuminaMaterialFactory.STYLE_PRESETS.keys()[i]))
	_scrub = HSlider.new()
	_scrub.custom_minimum_size = Vector2(520, 0)
	_scrub.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_scrub.step = 1
	_scrub.value_changed.connect(func(v):
		if not _syncing:
			stage.set_paused(true)
			_play_btn.text = "Play"
			stage.seek_tick(int(v)))
	bar2.add_child(_scrub)
	_tick_label = Label.new()
	_tick_label.custom_minimum_size = Vector2(120, 0)
	bar2.add_child(_tick_label)
	var bar3 := HBoxContainer.new()
	_ui.add_child(bar3)
	_roster_btn = _option(bar3, "Roster", ROSTERS, func(i): _apply_roster(i))
	_character_btn = _option(bar3, "Character", Array(_character_slots), func(i): _on_character_selected(i))
	_character_cam = CheckButton.new()
	_character_cam.text = "Character orbit camera"
	_character_cam.toggled.connect(func(on): _toggle_character_camera(on))
	bar3.add_child(_character_cam)
	_free_orbit_cb = CheckButton.new()
	_free_orbit_cb.text = "Free orbit (drag / wheel)"
	_free_orbit_cb.toggled.connect(func(on): _toggle_free_orbit(on))
	bar3.add_child(_free_orbit_cb)
	_log = RichTextLabel.new()
	_log.bbcode_enabled = true
	_log.scroll_following = true
	_log.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
	_log.offset_left = -520
	_log.offset_top = -260
	_log.offset_right = -8
	_log.offset_bottom = -8
	_log.add_theme_color_override("default_color", Color(0.95, 0.95, 1.0))
	var bg := StyleBoxFlat.new()
	bg.bg_color = Color(0, 0, 0, 0.55)
	_log.add_theme_stylebox_override("normal", bg)
	layer.add_child(_log)


func _option(parent: Control, label: String, items: Array, on_select: Callable) -> OptionButton:
	var l := Label.new()
	l.text = label
	parent.add_child(l)
	var o := OptionButton.new()
	for it in items:
		o.add_item(str(it))
	o.item_selected.connect(on_select)
	parent.add_child(o)
	return o


func _button(parent: Control, text: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = text
	b.pressed.connect(cb)
	parent.add_child(b)
	return b


func _refresh_character_slots() -> void:
	_character_slots = PackedStringArray(stage.actors.keys())
	_character_slots.sort()
	if _character_btn == null:
		return
	var keep := stage.character_camera_slot
	_character_btn.clear()
	for s in _character_slots:
		_character_btn.add_item(s)
	if _character_slots.is_empty():
		return
	var idx := _character_slots.find(keep)
	_character_btn.select(idx if idx >= 0 else 0)


func _apply_roster(i: int) -> void:
	var slots := ["left_0", "right_0"]
	if i == 1:
		slots += ["left_1", "left_2", "left_3", "right_1", "right_2", "right_3"]
	elif i == 2:
		slots += ["left_1", "left_2", "left_3"]
	for s in slots:
		if stage.get_actor(StringName(s)) == null:
			var skin := &"moonlight_crimson" if s == "right_0" else &"default"
			stage.spawn_actor(StringName(s), CHARACTER, skin)
	for s in stage.actors.keys():
		if not slots.has(s):
			stage.remove_actor(StringName(s))
	var preset := "duel_1v1"
	if i == 1:
		preset = "diamond_4v4"
	elif i == 2:
		preset = "boss_4v1"
	stage.set_formation_preset(preset)
	_refresh_character_slots()
	if stage.character_camera:
		var slot := stage.character_camera_slot
		if stage.get_actor(StringName(slot)) != null:
			stage.set_character_camera(StringName(slot), {})
		else:
			stage.clear_character_camera()


func _on_character_selected(i: int) -> void:
	if i < 0 or i >= _character_slots.size():
		return
	if stage.character_camera:
		stage.set_character_camera(StringName(_character_slots[i]), {})


func _toggle_character_camera(on: bool) -> void:
	if on:
		if _free_orbit_cb != null and _free_orbit_cb.button_pressed:
			_free_orbit_cb.set_pressed_no_signal(false)
			stage.set_free_camera(false)
		if _character_slots.is_empty():
			_character_cam.set_pressed_no_signal(false)
			return
		var idx := _character_btn.selected
		if idx < 0 or idx >= _character_slots.size():
			idx = 0
		if not stage.set_character_camera(StringName(_character_slots[idx]), {}):
			_character_cam.set_pressed_no_signal(false)
	else:
		stage.clear_character_camera()


func _toggle_free_orbit(on: bool) -> void:
	if on:
		if _character_cam != null and _character_cam.button_pressed:
			_character_cam.set_pressed_no_signal(false)
		stage.set_free_camera(true)
	else:
		stage.set_free_camera(false)


func _toggle_play() -> void:
	stage.set_paused(not stage.paused)
	_play_btn.text = "Play" if stage.paused else "Pause"


func _choreo_path(i: int) -> String:
	var base := CHOREO_DIR.path_join(_choreos[i])
	return base + ".yaml" if FileAccess.file_exists(base + ".yaml") else base + ".json"


func _load_choreo(i: int, at_tick := 0) -> void:
	if i < 0 or i >= _choreos.size():
		return
	_current = _choreo_path(i)
	_mtime = FileAccess.get_modified_time(_current)
	var spec := LuminaChoreographySpec.load_file(_current)
	if spec.is_valid() and spec.formation != "":
		var want := -1
		if spec.formation == "duel_1v1":
			want = 0
		elif spec.formation == "diamond_4v4":
			want = 1
		elif spec.formation == "boss_4v1":
			want = 2
		if want >= 0 and _roster_btn.selected != want:
			_roster_btn.select(want)
			_apply_roster(want)
	if not stage.play_choreography(_current, {"weapons_root": WEAPONS}):
		_log_line("[color=#ff6060]failed to load %s (see errors)[/color]" % _current.get_file())
		return
	_log_line("[b]%s[/b] loaded (%d ticks)" % [_current.get_file(), stage.get_duration_ticks()])
	if at_tick > 0:
		stage.seek_tick(at_tick)
	_scrub.max_value = stage.get_duration_ticks() + 20
	var wid := stage.get_actor(&"left_0").get_weapon_id()
	if _weapons.has(wid):
		_weapon_btn.select(_weapons.find(wid))
	_on_tick(stage.get_tick())


func _poll_hot_reload() -> void:
	if _current != "" and FileAccess.get_modified_time(_current) != _mtime:
		_log_line("hot-reload " + _current.get_file())
		_load_choreo(_choreo_btn.selected, stage.get_tick())


func _on_tick(t: int) -> void:
	_syncing = true
	_scrub.value = t
	_syncing = false
	_tick_label.text = "tick %d / %d" % [t, stage.get_duration_ticks()]
	if stage.is_completed() and t >= stage.get_duration_ticks() + 20:
		stage.seek_tick(0)


func _log_line(s: String) -> void:
	if _log != null:
		_log.append_text("[%d] %s\n" % [stage.get_tick(), s])


func _unhandled_input(event: InputEvent) -> void:
	if not stage.free_camera:
		return
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			_dragging = mb.pressed
		elif mb.button_index == MOUSE_BUTTON_WHEEL_UP and mb.pressed:
			stage.free_camera_orbit(0, 0, -0.08)
		elif mb.button_index == MOUSE_BUTTON_WHEEL_DOWN and mb.pressed:
			stage.free_camera_orbit(0, 0, 0.08)
	elif event is InputEventMouseMotion and _dragging:
		var mm := event as InputEventMouseMotion
		stage.free_camera_orbit(-mm.relative.x * 0.3, mm.relative.y * 0.3, 0)
