# SPDX-License-Identifier: MPL-2.0
class_name LuminaHero
extends RefCounted
## A hero in one file, as `lumina-compile pack-hero` makes it: opened while the game runs, so a new hero is a download and not a new app.
##
##     var hero := LuminaHero.open("user://heroes/ilka.zip")
##     hero.enter(stage, "left_0")
##     hero.play(stage, "crosswind", {"target": "right_0", "ending": "falls"})
##
## Keep the object as long as the hero is on stage: it holds the pictures its effects use. A newer file of the same hero takes the place
## of the older one when it is opened the next time the game starts; what is already in memory is not swapped under a running fight.

const FORMAT := 1
## What a hero may bring. An opened archive can put a file at any path of the game, its code included, so nothing else is let in.
const DATA := ["json", "yaml", "glb", "png", "jpg", "jpeg", "webp", "ogg", "mp3", "wav", "efkefc", "efk", "efkmat", "efkmodel", "efkcurve"]

var id := ""
var name := ""
var pack := 0
var info: Dictionary = {}
var home := ""
## Why the last `open` failed, in words for a log.
static var error := ""

var _held: Array = []


## null, and `error` says why, when the file is missing, damaged, or made for a newer Lumina.
static func open(file: String) -> LuminaHero:
	error = ""
	var data := look_into(file)
	if data.has("refused"):
		return _fail(data.refused)
	if not ProjectSettings.load_resource_pack(file, true):
		return _fail("the engine would not open " + file)
	var hero := _made_of(data)
	hero._effects()
	for skill in hero.info.get("skills", {}).values():
		for way in skill.get("endings", {}).values():
			LuminaChoreographySpec.warm(hero.home.path_join(way["play"]), hero.home.path_join("motions"))
	return hero


## What a pack says of itself, or {"refused": why}. Touches nothing: may run on any thread.
static func look_into(file: String) -> Dictionary:
	var odd := _not_plain(file)
	if odd != "":
		return {"refused": "%s is not a hero pack: %s" % [file, odd]}
	var zip := ZIPReader.new()
	if zip.open(file) != OK:
		return {"refused": "cannot open " + file}
	var head := ""
	for f in zip.get_files():
		if f.begins_with("heroes/") and f.ends_with("/hero.json") and f.count("/") == 2:
			head = f
	var own := head.get_base_dir() + "/"
	for f in zip.get_files():
		if head == "" or not f.begins_with(own) or ".." in f or not f.get_extension().to_lower() in DATA:
			zip.close()
			return {"refused": "%s is not a hero pack: it holds %s" % [file, f]}
	var data: Variant = JSON.parse_string(zip.read_file(head).get_string_from_utf8()) if head != "" else null
	zip.close()
	if not data is Dictionary:
		return {"refused": file + " is not a hero pack"}
	if int(data.get("format", 0)) != FORMAT:
		return {"refused": "%s has format %s, this Lumina reads %d: update the game first" % [file, data.get("format"), FORMAT]}
	if not data.has("name") or not data.has("pack") or not data.get("files") is Dictionary:
		return {"refused": file + " does not say its name, its pack number and its files"}
	if own != "heroes/%s/" % data.get("id"):
		return {"refused": file + " does not lie where its own name says"}
	return data


## Why a file is no plain zip, or "". The engine tries its own archive format before zip, whatever the file is called, and finds it at the
## start or at the end of a file: a file that is both would show its zip here and mount the other one, code and all.
static func _not_plain(file: String) -> String:
	if file.get_extension().to_lower() != "zip":
		return "its name does not end in .zip"
	var f := FileAccess.open(file, FileAccess.READ)
	if f == null:
		return "it cannot be opened"
	if f.get_length() < 22 or f.get_32() != 0x04034b50:      # a zip begins with its first file
		return "it does not begin as a zip"
	f.seek(f.get_length() - 22)                             # and ends with its table of contents, with no remark after it
	if f.get_32() != 0x06054b50:
		return "something follows the zip"
	f.seek(f.get_length() - 2)
	return "" if f.get_16() == 0 else "something follows the zip"


static func _made_of(data: Dictionary) -> LuminaHero:
	var hero := LuminaHero.new()
	hero.info = data
	hero.id = str(data["id"])
	hero.name = str(data["name"])
	hero.pack = int(data["pack"])
	hero.home = "res://heroes/%s" % hero.id
	return hero


## Like `open`, while the picture goes on: files are read and decoded on `threads` other threads, and what has to happen between two pictures
## takes `budget_ms` of each. For the next wave of a fight; with a large budget also for a loading screen, which it makes shorter.
##
##     var hero := await LuminaHero.open_beside(file, get_tree())
static func open_beside(file: String, tree: SceneTree, threads := 2, budget_ms := 4.0) -> LuminaHero:
	error = ""
	LuminaYamlParser.parse("a: 1")                          # its patterns are made on first use, and two threads must not both do that
	var look := [{}]
	await _beside([func(): look[0] = look_into(file)], tree, 1)
	var data: Dictionary = look[0]
	if data.has("refused"):
		return _fail(data.refused)
	if not ProjectSettings.load_resource_pack(file, true):
		return _fail("the engine would not open " + file)
	var hero := _made_of(data)
	await tree.process_frame
	var made := {}                                          # path -> what a thread made of it. Every key is here before the threads start
	var jobs: Array = []
	var pictures: Array = Array(data.get("pictures", [])).map(func(f): return hero.home.path_join(f))
	for f: String in data.get("files", {}):
		var path := hero.home.path_join(f)
		var job := _reads(path, path in pictures)
		if job.is_valid():
			var box := [null]
			made[path] = box
			jobs.append(func(): box[0] = job.call())
	await _beside(jobs, tree, threads)
	var until := Time.get_ticks_usec() + int(budget_ms * 1000.0)
	for path: String in made:
		var got: Variant = made[path][0]
		if got == null:
			continue                                        # `enter` or `play` will read it again and say what is wrong
		if path in pictures:
			hero._held.append(_picture(path, got))
		elif got is Image:
			LuminaBundleLoader.keep_image(path, got)
		elif got is PackedScene:
			LuminaBundleLoader.keep({"scenes": {path: got}})
		elif got is LuminaMotionClip:
			LuminaMotionClip.keep(path, got)
		elif path.ends_with(".yaml"):
			LuminaChoreographySpec.keep(path, got)
		elif got is Dictionary:
			LuminaBundleLoader.keep({"json": {path: got}})
		if Time.get_ticks_usec() > until:
			await tree.process_frame
			until = Time.get_ticks_usec() + int(budget_ms * 1000.0)
	hero._effects()
	return hero


## How a thread reads this file; an empty Callable for what is not worth it, or read already.
static func _reads(path: String, picture: bool) -> Callable:
	if path.ends_with(".lumina_motion.json"):
		return Callable() if LuminaMotionClip.is_read(path) else func(): return LuminaMotionClip.read(path)
	match path.get_extension().to_lower():
		"glb":
			if DisplayServer.get_name() == "headless":
				return Callable()                               # a model brings materials, and the renderer that draws nothing takes them from one thread only
			return func():
				var node := LuminaBundleLoader.read_scene(path)
				if node == null:
					return null
				var kept := LuminaBundleLoader.pack_scene(node)
				node.free()
				return kept
		"yaml", "json":
			return func(): return LuminaYamlParser.parse_file(path)
		"png", "jpg":
			if picture:
				return Callable() if ResourceLoader.has_cached(path) else func(): return _decoded(path)
			return func():
				var img := Image.load_from_file(path)
				if img == null or img.is_empty():
					return null
				img.generate_mipmaps()
				return img
	return Callable()


## Runs the jobs on other threads, no more than `most` at a time, while the picture goes on.
static func _beside(jobs: Array, tree: SceneTree, most: int) -> void:
	var next := 0
	var running: Array = []
	while next < jobs.size() or not running.is_empty():
		for task in running.duplicate():
			if WorkerThreadPool.is_task_completed(task):
				WorkerThreadPool.wait_for_task_completion(task)
				running.erase(task)
		while next < jobs.size() and running.size() < most:
			running.append(WorkerThreadPool.add_task(jobs[next]))
			next += 1
		if not running.is_empty():
			await tree.process_frame


static func _decoded(path: String) -> Image:
	var img := Image.new()
	var bytes := FileAccess.get_file_as_bytes(path)
	if (img.load_png_from_buffer(bytes) if path.ends_with(".png") else img.load_jpg_from_buffer(bytes)) != OK:
		push_error("LuminaHero: cannot read " + path)
		return null
	img.fix_alpha_edges()                                   # as the editor does when it imports a picture: no dark fringe round a flame
	return img


static func _picture(path: String, img: Image) -> Texture2D:
	var tex := ImageTexture.create_from_image(img)
	tex.take_over_path(path)
	return tex


static func _fail(why: String) -> LuminaHero:
	error = why
	push_error("LuminaHero: " + why)
	return null


## Every file as it was packed? Reads all of them, so once after a download, not at every start.
func sound() -> bool:
	for f in info["files"]:
		var c := HashingContext.new()
		c.start(HashingContext.HASH_SHA256)
		c.update(FileAccess.get_file_as_bytes(home.path_join(f)))
		if c.finish().hex_encode() != str(info["files"][f]):
			push_error("LuminaHero: %s is damaged: %s" % [id, f])
			return false
	return true


## Effects are plain files in a pack; the editor never imported them. Their pictures first, then the effects themselves, each under its own path.
func _effects() -> void:
	if not ClassDB.class_exists("EffekseerEffect"):
		return
	for f in info.get("pictures", []):
		var path := home.path_join(f)
		if ResourceLoader.has_cached(path):
			_held.append(load(path))
			continue
		var img := _decoded(path)
		if img != null:
			_held.append(_picture(path, img))
	for f in info.get("effects", {}):
		var path := home.path_join(f)
		LuminaEffekseerFx.known_as(path, str(info["effects"][f]))
		if ResourceLoader.has_cached(path):
			_held.append(load(path))
			continue
		var e: Resource = ClassDB.instantiate("EffekseerEffect")
		e.call("import", path, true)
		e.take_over_path(path)
		e.call("load")
		_held.append(e)


## Puts the hero on a stage, dressed and armed, in its own way of standing.
func enter(stage: LuminaStage, slot: StringName, skin: StringName = &"default") -> LuminaActor:
	var a := stage.spawn_actor(slot, home.path_join(info["character"]), skin)
	if a == null:
		return null
	for w in info.get("attachments", []):
		a.equip_attachment(StringName(w["slot"]), home.path_join(w["bundle"]))
	if str(info.get("weapon", "")) != "" and not stage.equip_weapon(slot, home.path_join(info["weapon"])):
		push_error("LuminaHero: %s's weapon was refused" % id)
	if str(info.get("style", "")) != "":
		a.style = str(info["style"])
	var idle: Dictionary = info.get("idle", {})
	if not idle.is_empty() and not stage.fsms[str(slot)].configure_idle(idle):
		push_error("LuminaHero: %s's idle was refused" % id)
	a.warm()
	return a


func skills() -> PackedStringArray:
	return PackedStringArray(info.get("skills", {}).keys())


func endings(skill: String) -> PackedStringArray:
	return PackedStringArray(info.get("skills", {}).get(skill, {}).get("endings", {}).keys())


## Plays one of its skills. opts: caster and target (slots), ending (needed where a skill has more than one), and anything play_choreography takes.
func play(stage: LuminaStage, skill: String, opts := {}) -> bool:
	var ways: Dictionary = info.get("skills", {}).get(skill, {}).get("endings", {})
	var which := str(opts.get("ending", ways.keys()[0] if ways.size() == 1 else ""))
	if not ways.has(which):
		push_error("LuminaHero: %s: no skill '%s' ending '%s' (it has: %s)" % [id, skill, which, ", ".join(PackedStringArray(ways.keys()) if not ways.is_empty() else skills())])
		return false
	var o: Dictionary = opts.duplicate()
	o.erase("ending")
	o["motions_root"] = home.path_join("motions")
	return stage.play_choreography(home.path_join(ways[which]["play"]), o)
