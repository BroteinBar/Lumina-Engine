# SPDX-License-Identifier: MPL-2.0
class_name LuminaYamlParser
extends RefCounted
## Deterministic pure-GDScript YAML subset parser (plus JSON).
##
## Covers what Lumina's data files use: comments, nested block mappings and sequences, block
## sequences of mappings (`- t: 0` with continuation keys), flow collections (`{k: v, k2: [a, b]}`)
## nested to any depth (including flow collections that span lines), single/double quoted strings
## and quoted keys, ints, floats, null, and YAML 1.2 booleans. Only `true`/`false` are booleans —
## `off`, `yes`, `no` stay strings, so `blink: off` means the string "off" here exactly as it does in
## the Python compiler's validator.

var _lines: Array = []   # [indent: int, text: String, line_no: int]
var _pos := 0
var _error := ""


static func parse(text: String) -> Variant:
	if text.begins_with("{\""):
		var plain: Variant = _parse_plain(text)
		if plain != null:
			return plain
	var r := parse_with_error(text)
	if not r.ok:
		push_error("LuminaYamlParser: " + str(r.error))
	return r.data


## Text that `pack-hero` wrote as plain data: the engine's own reader takes it, a hundred times faster than this one, and keeps 1 and 1.0
## apart as its JSON reader would not. That reader can also build objects, code included, so anything but quoted words, numbers, true,
## false and null is left to the slow one, which cannot. null when it is not such text.
static func _parse_plain(text: String) -> Variant:
	var quoted := RegEx.create_from_string("\"(?:[^\"\\\\]|\\\\.)*+\"")
	var other := RegEx.create_from_string("[^\\s\\d\\[\\]{}:,.eE+-]")
	var bare := quoted.sub(text, "", true)
	if not bare.begins_with("{"):                           # the search gave up on this text and says nothing about it
		return null
	for word in ["true", "false", "null"]:
		bare = bare.replace(word, "")
	return null if other.search(bare) != null else str_to_var(text)


static func parse_with_error(text: String) -> Dictionary:
	var p := LuminaYamlParser.new()
	var data: Variant = p._parse_document(text)
	return {"ok": p._error == "", "data": data if p._error == "" else null, "error": p._error}


static func parse_file(path: String) -> Variant:
	if not FileAccess.file_exists(path):
		push_error("LuminaYamlParser: no such file " + path)
		return null
	var text := FileAccess.get_file_as_string(path)
	if path.get_extension().to_lower() == "json":
		return JSON.parse_string(text)
	return parse(text)


# ------------------------------------------------------------------------------- structure

func _parse_document(text: String) -> Variant:
	var stripped := text.strip_edges()
	if stripped.begins_with("{") or stripped.begins_with("["):
		var flow := _FlowCursor.new(stripped)
		var v: Variant = _flow_value(flow, "")
		if flow.err != "":
			_error = flow.err
		return v
	_preprocess(text)
	if _error != "" or _lines.is_empty():
		return null
	var v: Variant = _parse_block(_lines[0][0])
	if _error == "" and _pos < _lines.size():
		_fail("unexpected content", _lines[_pos][2])
	return v


func _preprocess(text: String) -> void:
	var raw := text.replace("\r\n", "\n").split("\n")
	var i := 0
	while i < raw.size():
		var line: String = raw[i]
		var line_no := i + 1
		i += 1
		var lead := line.substr(0, line.length() - line.strip_edges(true, false).length())
		if lead.contains("\t"):
			_fail("tab indentation is not allowed", line_no)
			return
		var body := _strip_comment(line).strip_edges(false, true)
		if body.strip_edges() == "" or body.strip_edges() == "---" or body.strip_edges() == "...":
			continue
		var indent := body.length() - body.strip_edges(true, false).length()
		var content := body.strip_edges()
		# join flow collections that span several lines
		while _flow_depth(content) > 0 and i < raw.size():
			content += " " + _strip_comment(raw[i]).strip_edges()
			i += 1
		_lines.append([indent, content, line_no])


## Which characters stand inside quotes, the marks included; empty where there are none. A mark opens only where a value begins:
## in "Ilka's cut" it is an apostrophe.
static func _quoted(s: String) -> PackedByteArray:
	var inside := PackedByteArray()
	if not (s.contains("\"") or s.contains("'")):
		return inside
	inside.resize(s.length())
	var quote := ""
	var i := 0
	while i < s.length():
		var c := s[i]
		if quote != "":
			inside[i] = 1
			var pair := (quote == "'" and c == "'" and i + 1 < s.length() and s[i + 1] == "'") or (quote == "\"" and c == "\\")
			if pair and i + 1 < s.length():                 # '' and \" are marks within the text
				i += 1
				inside[i] = 1
			elif c == quote:
				quote = ""
		elif (c == "\"" or c == "'") and _begins(s, i):
			quote = c
			inside[i] = 1
		i += 1
	return inside


static func _begins(s: String, at: int) -> bool:
	var before := s.substr(0, at).strip_edges(false, true)
	if before == "" or before[-1] in "{[,:":
		return true
	return before.replace("-", "").strip_edges() == ""      # the dashes of a list


static func _strip_comment(line: String) -> String:
	if not line.contains("#"):
		return line
	var inside := _quoted(line)
	for i in line.length():
		if line[i] == "#" and (i == 0 or line[i - 1] == " ") and (inside.is_empty() or inside[i] == 0):
			return line.substr(0, i)
	return line


static func _flow_depth(s: String) -> int:
	if not (s.contains("{") or s.contains("[")):
		return 0
	var depth := 0
	var inside := _quoted(s)
	for i in s.length():
		if not inside.is_empty() and inside[i] == 1:
			continue
		var c := s[i]
		if c == "{" or c == "[":
			depth += 1
		elif c == "}" or c == "]":
			depth -= 1
	return depth


func _fail(msg: String, line_no: int) -> void:
	if _error == "":
		_error = "line %d: %s" % [line_no, msg]


static func _is_list_item(text: String) -> bool:
	return text == "-" or text.begins_with("- ")


func _parse_block(indent: int) -> Variant:
	if _pos >= _lines.size():
		return null
	if _is_list_item(_lines[_pos][1]):
		return _parse_list(indent)
	return _parse_map(indent)


func _parse_map(indent: int) -> Dictionary:
	var d := {}
	while _error == "" and _pos < _lines.size():
		var line: Array = _lines[_pos]
		if line[0] < indent:
			break
		if line[0] > indent:
			_fail("unexpected indentation", line[2])
			break
		var text: String = line[1]
		if _is_list_item(text):
			break
		var colon := _key_colon(text)
		if colon < 0:
			_fail("expected 'key: value'", line[2])
			break
		var key := _unquote(text.substr(0, colon).strip_edges())
		var rest := text.substr(colon + 1).strip_edges()
		_pos += 1
		if rest == "":
			if _pos < _lines.size() and (_lines[_pos][0] > indent or (_lines[_pos][0] == indent and _is_list_item(_lines[_pos][1]))):
				d[key] = _parse_block(_lines[_pos][0])
			else:
				d[key] = null
		else:
			d[key] = _inline_value(rest, line[2])
	return d


func _parse_list(indent: int) -> Array:
	var arr := []
	while _error == "" and _pos < _lines.size():
		var line: Array = _lines[_pos]
		if line[0] != indent or not _is_list_item(line[1]):
			if line[0] > indent:
				_fail("unexpected indentation in list", line[2])
			break
		var text: String = line[1]
		var after := text.substr(1)
		var content := after.strip_edges()
		var item_indent: int = indent + 1 + (after.length() - after.strip_edges(true, false).length())
		if content == "":
			_pos += 1
			if _pos < _lines.size() and _lines[_pos][0] > indent:
				arr.append(_parse_block(_lines[_pos][0]))
			else:
				arr.append(null)
		elif content.begins_with("{") or content.begins_with("[") or content.begins_with("\"") or content.begins_with("'") or _key_colon(content) < 0:
			_pos += 1
			arr.append(_inline_value(content, line[2]))
		else:
			# "- key: value" starts a mapping whose further keys sit at the content column
			_lines[_pos] = [item_indent, content, line[2]]
			arr.append(_parse_map(item_indent))
	return arr


## Index of the ':' that separates a block key from its value, or -1.
static func _key_colon(text: String) -> int:
	var inside := _quoted(text)
	var depth := 0
	for i in text.length():
		if not inside.is_empty() and inside[i] == 1:
			continue
		var c := text[i]
		if c == "{" or c == "[":
			depth += 1
		elif c == "}" or c == "]":
			depth -= 1
		elif c == ":" and depth == 0 and (i == text.length() - 1 or text[i + 1] == " "):
			return i
	return -1


func _inline_value(text: String, line_no: int) -> Variant:
	if text.begins_with("{") or text.begins_with("["):
		var cur := _FlowCursor.new(text)
		var v: Variant = _flow_value(cur, "")
		cur.skip_ws()
		if cur.err == "" and not cur.at_end():
			cur.err = "trailing characters after flow collection"
		if cur.err != "":
			_fail(cur.err, line_no)
		return v
	return scalar(text)


# ----------------------------------------------------------------------------------- flow

class _FlowCursor:
	var s: String
	var i := 0
	var err := ""

	func _init(text: String) -> void:
		s = text

	func at_end() -> bool:
		return i >= s.length()

	func peek() -> String:
		return s[i] if i < s.length() else ""

	func skip_ws() -> void:
		while i < s.length() and (s[i] == " " or s[i] == "\t"):
			i += 1


func _flow_value(c: _FlowCursor, terminators: String) -> Variant:
	c.skip_ws()
	var ch := c.peek()
	if ch == "{":
		c.i += 1
		var d := {}
		while c.err == "":
			c.skip_ws()
			if c.peek() == "}":
				c.i += 1
				return d
			var key := str(_flow_scalar(c, ":,}", true))
			c.skip_ws()
			if c.peek() != ":":
				c.err = "expected ':' in flow mapping"
				return d
			c.i += 1
			d[key] = _flow_value(c, ",}")
			c.skip_ws()
			if c.peek() == ",":
				c.i += 1
			elif c.peek() != "}":
				c.err = "expected ',' or '}' in flow mapping"
		return d
	if ch == "[":
		c.i += 1
		var a := []
		while c.err == "":
			c.skip_ws()
			if c.peek() == "]":
				c.i += 1
				return a
			a.append(_flow_value(c, ",]"))
			c.skip_ws()
			if c.peek() == ",":
				c.i += 1
			elif c.peek() != "]":
				c.err = "expected ',' or ']' in flow sequence"
		return a
	if ch == "":
		c.err = "unexpected end of flow collection"
		return null
	return _flow_scalar(c, terminators, false)


func _flow_scalar(c: _FlowCursor, terminators: String, as_key: bool) -> Variant:
	c.skip_ws()
	var ch := c.peek()
	if ch == "\"" or ch == "'":
		var start := c.i
		c.i += 1
		while c.i < c.s.length() and c.s[c.i] != ch:
			if ch == "\"" and c.s[c.i] == "\\":
				c.i += 1
			c.i += 1
		if c.i >= c.s.length():
			c.err = "unterminated quoted string"
			return ""
		c.i += 1
		return _unquote(c.s.substr(start, c.i - start))
	var start2 := c.i
	while c.i < c.s.length() and not terminators.contains(c.s[c.i]):
		c.i += 1
	var raw := c.s.substr(start2, c.i - start2).strip_edges()
	return raw if as_key else scalar(raw)


# -------------------------------------------------------------------------------- scalars

static func _unquote(s: String) -> String:
	if s.length() >= 2 and s.begins_with("\"") and s.ends_with("\""):
		var parts := s.substr(1, s.length() - 2).split("\\\\")        # a doubled backslash first: what follows it is plain text
		for i in parts.size():
			parts[i] = parts[i].replace("\\\"", "\"").replace("\\n", "\n").replace("\\t", "\t")
		return "\\".join(parts)
	if s.length() >= 2 and s.begins_with("'") and s.ends_with("'"):
		return s.substr(1, s.length() - 2).replace("''", "'")
	return s


static var _int_re: RegEx
static var _float_re: RegEx


static func scalar(raw: String) -> Variant:
	var s := raw.strip_edges()
	if s == "" or s == "~" or s == "null" or s == "Null" or s == "NULL":
		return null
	if s.begins_with("\"") or s.begins_with("'"):
		return _unquote(s)
	if s == "true" or s == "True" or s == "TRUE":
		return true
	if s == "false" or s == "False" or s == "FALSE":
		return false
	if _int_re == null:
		_int_re = RegEx.create_from_string("^[-+]?[0-9]+$")
		_float_re = RegEx.create_from_string("^[-+]?(\\.[0-9]+|[0-9]+(\\.[0-9]*)?)([eE][-+]?[0-9]+)?$")
	if _int_re.search(s) != null:
		return int(s)
	if _float_re.search(s) != null:
		return float(s)
	return s
