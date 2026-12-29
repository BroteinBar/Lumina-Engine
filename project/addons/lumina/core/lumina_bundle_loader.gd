# SPDX-License-Identifier: MPL-2.0
class_name LuminaBundleLoader
extends RefCounted
## Loads compiled Lumina bundles at runtime with GLTFDocument + GLTFState (no editor import, no VRM
## plugin): a character bundle is model.glb + lumina_rig.json + textures/, a weapon bundle is
## weapon.glb + weapon_bundle.json + textures/. Textures load with Image.load_from_file and are
## cached per absolute path, so swapping skins never re-reads a file.

static var _texture_cache := {}
static var _json_cache := {}
static var _scene_cache := {}     # path -> PackedScene: a body is read once, and two of the same share its meshes


static func load_character(bundle_dir: String) -> Dictionary:
	var rig := load_json(bundle_dir.path_join("lumina_rig.json"))
	if rig.is_empty():
		return {}
	if int(rig.get("schema_version", 0)) != 1:
		push_error("Lumina: %s has unsupported schema_version %s" % [bundle_dir, rig.get("schema_version")])
		return {}
	var scene := load_gltf_scene(bundle_dir.path_join(str(rig.get("model_file", "model.glb"))))
	if scene == null:
		return {}
	return {"kind": "character", "dir": bundle_dir, "rig": rig, "scene": scene}


static func load_weapon(bundle_dir: String) -> Dictionary:
	var bundle := load_json(bundle_dir.path_join("weapon_bundle.json"))
	if bundle.is_empty():
		return {}
	var scene := load_gltf_scene(bundle_dir.path_join(str(bundle.get("model_file", "weapon.glb"))))
	if scene == null:
		return {}
	return {"kind": "weapon", "dir": bundle_dir, "bundle": bundle, "scene": scene}


## A compiled modular-equipment bundle: attachment.glb + attachment_bundle.json + textures/.
## The bundle declares slot / bone / offset_pos / offset_rot_deg / scale / spring_chains / materials.
static func load_attachment(bundle_dir: String) -> Dictionary:
	var bundle := load_json(bundle_dir.path_join("attachment_bundle.json"))
	if bundle.is_empty():
		return {}
	if int(bundle.get("schema_version", 0)) != 1:
		push_error("Lumina: %s has unsupported attachment schema_version %s" % [bundle_dir, bundle.get("schema_version")])
		return {}
	var scene := load_gltf_scene(bundle_dir.path_join(str(bundle.get("model_file", "attachment.glb"))))
	if scene == null:
		return {}
	return {"kind": "attachment", "dir": bundle_dir, "bundle": bundle, "scene": scene}


static func load_json(path: String) -> Dictionary:
	if _json_cache.has(path):
		return (_json_cache[path] as Dictionary).duplicate(true)
	if not FileAccess.file_exists(path):
		push_error("Lumina: missing bundle file " + path)
		return {}
	var data: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
	if not data is Dictionary:
		push_error("Lumina: %s is not a JSON object" % path)
		return {}
	_json_cache[path] = data
	return (data as Dictionary).duplicate(true)


static func load_gltf_scene(path: String) -> Node3D:
	if _scene_cache.get(path) != null:
		return (_scene_cache[path] as PackedScene).instantiate() as Node3D
	var node := read_scene(path)
	if node != null:
		_scene_cache[path] = pack_scene(node)
	return node


static func pack_scene(node: Node3D) -> PackedScene:
	for n in node.find_children("*", "", true, false):
		if n != node:
			n.owner = node
	var kept := PackedScene.new()
	return kept if kept.pack(node) == OK else null


## Hands over what was read beside the picture: {"json": {path: data}, "scenes": {path: PackedScene}}.
static func keep(made: Dictionary) -> void:
	_json_cache.merge(made.get("json", {}))
	_scene_cache.merge(made.get("scenes", {}))


## An image decoded beside the picture, as the texture `load_texture` would have made of it.
static func keep_image(path: String, img: Image) -> void:
	if not _texture_cache.has(path + "#m"):
		_texture_cache[path + "#m"] = ImageTexture.create_from_image(img)


## The model as nodes, and nothing else touched: may run on any thread.
static func read_scene(path: String) -> Node3D:
	if not FileAccess.file_exists(path):
		push_error("Lumina: missing model " + path)
		return null
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(path, state)
	if err != OK:
		push_error("Lumina: GLTFDocument failed on %s (%s)" % [path, error_string(err)])
		return null
	var node := doc.generate_scene(state)
	if not node is Node3D:
		if node != null:
			node.free()
		push_error("Lumina: %s produced no 3D scene" % path)
		return null
	return node as Node3D


## Texture2D for a bundle-relative path (null when the path is empty or the file is missing).
static func load_texture(bundle_dir: String, rel_path: Variant, mipmaps := true) -> Texture2D:
	if rel_path == null or str(rel_path) == "":
		return null
	var path := bundle_dir.path_join(str(rel_path))
	var key := path + ("#m" if mipmaps else "#n")
	if _texture_cache.has(key):
		return _texture_cache[key]
	if not FileAccess.file_exists(path):
		push_error("Lumina: missing texture " + path)
		return null
	var img := Image.load_from_file(path)
	if img == null or img.is_empty():
		push_error("Lumina: could not decode texture " + path)
		return null
	if mipmaps:
		img.generate_mipmaps()
	var tex := ImageTexture.create_from_image(img)
	_texture_cache[key] = tex
	return tex


static func clear_cache() -> void:
	_texture_cache.clear()
	_json_cache.clear()
	_scene_cache.clear()
