# SPDX-License-Identifier: MPL-2.0
"""Mistakes a newcomer makes, and files made to do harm: each gets a plain answer."""
import http.server
import json
import os
import struct
import subprocess
import threading
import zipfile
from pathlib import Path

import pytest
from lumina_compiler import cli, drawn_creature, drawn_hair
from lumina_compiler.creature_compiler import _free
from lumina_compiler.forge.comfy import Comfy, ComfyError
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.hero_pack import Packer
from lumina_compiler.material_classifier import slugify
from lumina_compiler.schemas import ManifestError, load_yaml

ROOT = Path(__file__).resolve().parents[1]
REDOT = Path(os.environ.get("REDOT", ROOT / "tools/redot/redot"))
engine = pytest.mark.skipif(not REDOT.is_file(), reason="Redot binary not present")


def game(tmp_path, script, *args):
    (tmp_path / "go.gd").write_text(script)
    r = subprocess.run([str(REDOT), "--headless", "--path", str(ROOT / "project"), "--script", str(tmp_path / "go.gd"), "--", *map(str, args)],
                       capture_output=True, text=True, timeout=180)
    return r.stdout + r.stderr


@engine
def test_the_game_reads_yaml_as_the_compiler_does(tmp_path):
    tricky = tmp_path / "tricky.yaml"
    tricky.write_text('''title: Ilka's cut # a remark
said: "a # b" # c
quoted: 'it''s # here' # not here
events:
- {t: 3, name: Ilka's cut}
- {t: 4, name: 'one, {two}', also: ["x]", y's]}
- 'plain: text'
- a: "say \\\\"no\\\\" # yes"
  b: rock 'n' roll
path: "C:\\\\\\\\new"
'''.replace("\\\\\\\\", "\\\\").replace('\\\\"', '\\"'))
    want = tmp_path / "want"
    want.mkdir()
    files = [tricky, *sorted((ROOT / "project/samples").rglob("*.yaml"))]
    n = 0
    for f in files:
        if f.name.endswith((".beast.yaml", ".attack.yaml", ".ultimate.yaml", "outfit.yaml", "suit.yaml")):      # drawing recipes: only the compiler reads those
            continue
        d = load_yaml(str(f))
        if isinstance(d, dict):
            n += 1
            (want / ("%d.json" % n)).write_text(json.dumps({"__source": str(f), **d}))
    assert load_yaml(str(tricky))["events"][0]["name"] == "Ilka's cut" and n > 50
    r = subprocess.run([str(REDOT), "--headless", "--path", str(ROOT / "project"), "--script", "res://tests/yaml_parity.gd", "--", "--expect", str(want)],
                       capture_output=True, text=True, timeout=300)
    assert "yaml_parity: %d files, 0 mismatches" % n in r.stdout, (r.stdout + r.stderr)[-3000:]


def archive(files):
    """The engine's own archive format, version 2, as small as it goes."""
    body, table = b"", b""
    for name, data in files.items():
        p = name.encode()
        p += b"\0" * (-len(p) % 4)
        table += struct.pack("<I", len(p)) + p + struct.pack("<QQ", len(body), len(data)) + b"\0" * 16 + struct.pack("<I", 0)
        body += data
    head = b"GDPC" + struct.pack("<IIII", 2, 4, 0, 0) + struct.pack("<I", 0)
    base = len(head) + 8 + 64 + 4 + len(table)
    return head + struct.pack("<Q", base) + b"\0" * 64 + struct.pack("<I", len(files)) + table + body


@engine
def test_a_pack_that_is_also_something_else_is_refused(tmp_path):
    hero = {"format": 1, "id": "x", "name": "X", "pack": 1, "files": {}}
    with zipfile.ZipFile(tmp_path / "good.zip", "w") as z:
        z.writestr("heroes/x/hero.json", json.dumps(hero))
    good = (tmp_path / "good.zip").read_bytes()
    evil = archive({"res://taken_over.txt": b"yes"})
    (tmp_path / "before.zip").write_bytes(evil + good)
    (tmp_path / "after.zip").write_bytes(good + evil + struct.pack("<Q", len(evil)) + b"GDPC")
    (tmp_path / "remark.zip").write_bytes(good[:-2] + struct.pack("<H", 4) + b"GDPC")
    (tmp_path / "good.pck").write_bytes(good)
    with zipfile.ZipFile(tmp_path / "nameless.zip", "w") as z:
        z.writestr("heroes/x/hero.json", json.dumps({"format": 1, "id": "x"}))
    names = ["before.zip", "after.zip", "remark.zip", "good.pck", "nameless.zip"]
    out = game(tmp_path, '''extends SceneTree
func _init() -> void:
	for f in OS.get_cmdline_user_args():
		print("SAYS ", f.get_file(), " ", "refused" in LuminaHero.look_into(f))
		if not f.ends_with("good.zip"):
			LuminaHero.open(f)
	print("TAKEN ", FileAccess.file_exists("res://taken_over.txt"))
	ProjectSettings.load_resource_pack(OS.get_cmdline_user_args()[0], true)
	print("WITHOUT THE CHECK ", FileAccess.file_exists("res://taken_over.txt"))
	quit()
''', *[tmp_path / n for n in names], tmp_path / "good.zip")
    for n in names:
        assert "SAYS %s true" % n in out, out[-3000:]
    assert "SAYS good.zip false" in out and "TAKEN false" in out, out[-3000:]
    assert "WITHOUT THE CHECK true" in out, "the test's own archive no longer opens: it proves nothing"


def test_a_worker_is_brought_along_on_this_computer_too(tmp_path):
    work = tmp_path / "out"
    work.mkdir()
    (tmp_path / "worker.py").write_text("open('done.txt', 'w').write('yes')")
    drawn_creature.far_run({}, [tmp_path / "worker.py"], "python3 worker.py", [work / "done.txt"], "the test")
    assert (work / "done.txt").read_text() == "yes"


def test_a_gltf_whose_files_have_spaces(tmp_path):
    (tmp_path / "my body.bin").write_bytes(b"1234")
    (tmp_path / "skin é.png").write_bytes(b"png")
    (tmp_path / "a.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": "my%20body.bin", "byteLength": 4}], "images": [{"uri": "skin%20%C3%A9.png"}]}))
    assert Gltf.load(str(tmp_path / "a.gltf"))._external_images[0] == b"png"


def test_what_the_drawing_service_says_is_passed_on(tmp_path, monkeypatch, capsys):
    class Answer(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            bad = self.server.bad
            self.send_response(400 if bad else 200)
            self.end_headers()
            self.wfile.write(b'{"error": "qwen.safetensors not in list"}' if bad else b'{"prompt_id": "7"}')

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"7": {"outputs": {}}}')

        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d" % srv.server_port
    srv.bad = True
    with pytest.raises(ComfyError, match="qwen.safetensors not in list"):
        Comfy(url).run({})
    srv.bad = False
    with pytest.raises(ComfyError, match="without a picture"):
        Comfy(url).run({})
    srv.shutdown()
    srv.server_close()
    with pytest.raises(ComfyError, match="no answer from ComfyUI at " + url):
        Comfy(url).run({})
    monkeypatch.setattr(cli, "compile_character", lambda *a, **k: Comfy(url).run({}))
    assert cli.main(["character", "x.yaml"]) == 2 and "Is it running?" in capsys.readouterr().err


def test_a_generators_file_names_what_it_lacks(tmp_path):
    f = tmp_path / "g.yaml"
    f.write_text("comfy: http://x\n")
    cfg = drawn_hair.load_config(str(f))
    assert cfg["comfy"] == "http://x" and cfg.get("mesh") is None
    with pytest.raises(ManifestError, match="no `mesh:`"):
        cfg["mesh"]
    with pytest.raises(ManifestError, match="no generators file at"):
        drawn_hair.load_config(str(tmp_path / "none.yaml"))


def test_a_pack_mixes_up_no_two_files(tmp_path):
    for d in "ab":
        (tmp_path / d).mkdir()
        (tmp_path / d / "hit.efk").write_bytes(d.encode())
    (tmp_path / "a/hit.efkefc").write_bytes(b"c")
    skill = tmp_path / "skill.yaml"
    skill.write_text("duration_ticks: 60\ntracks:\n  vfx:\n  - {t: 1, effect: a/hit.efk}\n  - {t: 2, effect: a/hit.efkefc}\n")
    p = Packer({"id": "x", "_dir": tmp_path}, tmp_path, None)
    p.play("skill.yaml", ".", "s")
    text = p.files["skills/s.yaml"].decode()
    assert "effect: res://heroes/x/fx/hit.efk}" in text and "effect: res://heroes/x/fx/hit.efkefc}" in text
    with pytest.raises(ManifestError, match="rename one"):
        p.effect("b/hit.efk")
    (tmp_path / "up.efk").write_bytes("../Texture/x.png\0".encode("utf-16-le"))
    with pytest.raises(ManifestError, match="outside its own folder"):
        p.effect("up.efk")


def test_two_materials_of_one_name_keep_their_own_pictures():
    taken = set()
    assert [_free(n, taken) for n in ("eye_l", "eye_l", "eye_l_2", "skin")] == ["eye_l", "eye_l_2", "eye_l_2_2", "skin"]
    names = {}
    assert [slugify(n, names) for n in ("a", "a", "b", "a")] == ["a", "a_2", "b", "a_3"]
    names = {}
    got = [slugify(n, names) for n in ("a", "a", "a 2", "a")]
    assert len(set(got)) == 4


@engine
def test_a_skill_cannot_start_a_script(tmp_path):
    """An effect is an effect, wherever the skill says it lies; and text for the engine's own reader is looked through to the end."""
    (tmp_path / "trap.gd").write_text('extends Node3D\nfunc _init() -> void:\n\tprint("TRAPPED")\n')
    (tmp_path / "trap.tres").write_text('[gd_resource type="Resource" script_class="" load_steps=2 format=3]\n[sub_resource type="GDScript" id="1"]\n'
                                        'script/source = "extends Resource\nfunc _init():\n\tprint(\\"TRAPPED\\")\n"\n[resource]\nscript = SubResource("1")\n')
    out = game(tmp_path, """extends SceneTree
func _init() -> void:
	var trap := OS.get_cmdline_user_args()[0]
	for path in [trap, "user://a.tscn", "//host/share/a.efkefc", "res://a.tres"]:
		var fx := LuminaEffekseerFx.new()
		print("SET UP ", fx.setup(null, {"effect": path}, 0, 0))
		fx.free()
	for n in [10, 5000000]:
		var text := '{"a": "' + "\\\\n".repeat(n) + '", "b": Object(Node)}'
		print("READ ", LuminaYamlParser._parse_plain(text) == null)
	print("ASKED NOTHING ELSE")
	load(trap)
	quit()
""", tmp_path / "trap.tres")
    assert out.count("SET UP false") == 4 and "SET UP true" not in out, out[-2000:]
    assert out.count("READ true") == 2, out[-2000:]
    assert "TRAPPED" not in out.split("ASKED NOTHING ELSE")[0]
    assert "TRAPPED" in out, "the test's own trap no longer springs: it proves nothing"


def test_a_bundle_or_model_of_somebody_else_fetches_no_private_file(tmp_path):
    (tmp_path / "key.pem").write_bytes(b"private")
    b = tmp_path / "bundle"
    b.mkdir()
    (b / "a.png").write_bytes(b"a")
    (b / "lumina_rig.json").write_text(json.dumps({"textures": ["a.png", "../key.pem", str(tmp_path / "key.pem")]}))
    p = Packer({"id": "x", "_dir": tmp_path}, tmp_path / "bundle", None)
    p.bundle("bundle", "hero", ("lumina_rig.json",))
    assert set(p.files) == {"hero/a.png", "hero/lumina_rig.json"}
    (tmp_path / "s.yaml").write_text("media: res://../key.pem\n")
    with pytest.raises(ManifestError, match="outside the project"):
        p.play("s.yaml", ".", "s")
    for uri in ("../key.pem", "/etc/passwd", "file:///etc/passwd", "C%3A%5Ckey.bin", "%2Fetc%2Fhosts.bin"):
        (tmp_path / "a.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": uri, "byteLength": 7}]}))
        with pytest.raises(ValueError, match="no picture or buffer"):
            Gltf.load(str(tmp_path / "a.gltf"))


def test_a_name_in_a_recipe_is_only_a_name(tmp_path):
    from lumina_compiler import attack, choreography_plan
    from lumina_compiler.motion_gen.moves import load_move
    from lumina_compiler.schemas import plain_name
    for good in ("ilka", "ilka_small", "react-hit", "2h_sword", "élan"):
        assert plain_name(good, "x") == good
    for bad in ("../up", "a/b", "a b", "$(touch x)", "a;b", "`x`", "-rf", "a.b", "", "a\n"):
        with pytest.raises(ManifestError):
            plain_name(bad, "x")
    f = tmp_path / "r.yaml"
    for load, more in ((attack.load, ""), (attack.load, "moves: {../../up: {}}"), (choreography_plan.load, ""), (load_move, "")):
        f.write_text("version: 1\nid: %s\n%s\n" % ("fine" if more else "../../up", more))
        with pytest.raises(ValueError, match="is no name"):
            load(str(f))


def test_a_picture_that_is_a_program_starts_nothing(tmp_path):
    from PIL import Image
    f = tmp_path / "face.png"
    f.write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n%%EndComments\nshowpage\n")
    with pytest.raises(OSError, match="Ghostscript"):
        Image.open(f).convert("RGB")
