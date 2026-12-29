# SPDX-License-Identifier: MPL-2.0
extends SceneTree
## Parses every sample YAML with LuminaYamlParser and compares it against the JSON the Python
## compiler's YAML 1.2 loader produced (passed as --expect <dir>). Exit 0 iff all match.

func _same(a: Variant, b: Variant, path: String, errs: Array) -> void:
	if (a is int or a is float) and (b is int or b is float):
		if absf(float(a) - float(b)) > 1e-9:
			errs.append("%s: %s != %s" % [path, a, b])
		return
	if typeof(a) != typeof(b):
		errs.append("%s: type %s != %s (%s vs %s)" % [path, type_string(typeof(a)), type_string(typeof(b)), a, b])
		return
	if a is Dictionary:
		if (a as Dictionary).keys() != (b as Dictionary).keys():
			errs.append("%s: keys %s != %s" % [path, (a as Dictionary).keys(), (b as Dictionary).keys()])
			return
		for k in a:
			_same(a[k], b[k], path + "." + str(k), errs)
	elif a is Array:
		if (a as Array).size() != (b as Array).size():
			errs.append("%s: len %d != %d" % [path, a.size(), b.size()])
			return
		for i in a.size():
			_same(a[i], b[i], "%s[%d]" % [path, i], errs)
	elif a != b:
		errs.append("%s: %s != %s" % [path, a, b])


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	var expect_dir := args[args.find("--expect") + 1]
	var errs := []
	var n := 0
	for f in DirAccess.get_files_at(expect_dir):
		if not f.ends_with(".json"):
			continue
		var expected: Variant = JSON.parse_string(FileAccess.get_file_as_string(expect_dir.path_join(f)))
		var src: String = expected["__source"]
		(expected as Dictionary).erase("__source")
		var got: Variant = LuminaYamlParser.parse_file(src)
		_same(got, expected, src.get_file(), errs)
		n += 1
	for e in errs:
		printerr("MISMATCH ", e)
	print("yaml_parity: %d files, %d mismatches" % [n, errs.size()])
	quit(0 if errs.is_empty() and n > 0 else 1)
