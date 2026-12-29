# SPDX-License-Identifier: MPL-2.0
"""A finished hero in one file: everything it needs, nothing else, the same file every time, and it opens in a project that has only the engine."""
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
import yaml
from PIL import Image

from lumina_compiler.hero_pack import load, pack, used_by_effect
from lumina_compiler.schemas import ManifestError
from scripts.engine import REDOT as _REDOT

ROOT = Path(__file__).resolve().parents[1]

REDOT = Path(_REDOT)


@pytest.fixture
def hero(tmp_path):
    """A character bundle with two cuffs that share a picture, a skill, its clip and its effect."""
    c = tmp_path / "bundle"
    (c / "textures").mkdir(parents=True)
    (c / "moves").mkdir()
    Image.effect_noise((3000, 3000), 60).convert("RGB").save(c / "textures/coat_albedo.png")
    Image.new("RGB", (64, 64), "red").save(c / "textures/cuff_l_albedo.png")
    shutil.copy(c / "textures/cuff_l_albedo.png", c / "textures/cuff_r_albedo.png")
    Image.new("RGB", (8, 8)).save(c / "textures/leftover_albedo.png")
    (c / "model.glb").write_bytes(b"glTF")
    (c / "moves/idle_calm__own.lumina_motion.json").write_text("{}")
    (c / "lumina_rig.json").write_text(json.dumps({"model_file": "model.glb", "attachments": [{"bundle": "../../somewhere"}], "materials": [
        {"albedo_texture": "textures/%s_albedo.png" % n} for n in ("coat", "cuff_l", "cuff_r")]}))
    project = tmp_path / "project"
    (project / "fx/resources").mkdir(parents=True)
    (project / "fx/Blaze.efkefc").write_bytes(b"EFKE" + "resources/flame.png".encode("utf-16-le") + b"\0\0")
    Image.new("RGBA", (16, 16)).save(project / "fx/resources/flame.png")
    (tmp_path / "motions").mkdir()
    for n in ("slash", "unused"):
        (tmp_path / "motions" / (n + ".lumina_motion.json")).write_text("{}")
    (tmp_path / "slash.yaml").write_text(yaml.safe_dump({"version": 1, "id": "s", "duration_ticks": 90, "tracks": {
        "clips": [{"t": 0, "actor": "caster", "clip": "slash"}], "vfx": [{"t": 1, "type": "effekseer", "effect": "res://fx/Blaze.efkefc"}]}}))
    recipe = {"version": 1, "id": "tess", "character": "bundle", "style": "own", "idle": {"move": "idle_calm"}, "skills": {"slash": {"play": "slash.yaml", "motions": "motions"}}}

    def write(**more):
        (tmp_path / "hero.pack.yaml").write_text(yaml.safe_dump({**recipe, **more}))
        return str(tmp_path / "hero.pack.yaml")
    write.project, write.dir = str(project), tmp_path
    return write


def test_everything_it_needs_and_nothing_else(hero):
    done = pack(hero(), str(hero.dir / "a.zip"), hero.project, log=lambda s: None)
    z = zipfile.ZipFile(hero.dir / "a.zip")
    names = {n[len("heroes/tess/"):] for n in z.namelist()}
    assert names == {"hero.json", "character/lumina_rig.json", "character/model.glb", "character/textures/coat_albedo.png", "character/textures/cuff_l_albedo.png",
                     "character/moves/idle_calm__own.lumina_motion.json", "motions/slash.lumina_motion.json", "skills/slash.yaml", "fx/Blaze.efkefc", "fx/resources/flame.png"}
    rig = json.loads(z.read("heroes/tess/character/lumina_rig.json"))
    assert [m["albedo_texture"] for m in rig["materials"]][1:] == ["textures/cuff_l_albedo.png"] * 2 and rig["attachments"] == []
    assert "res://heroes/tess/fx/Blaze.efkefc" in z.read("heroes/tess/skills/slash.yaml").decode()
    head = json.loads(z.read("heroes/tess/hero.json"))
    assert head["effects"] == {"fx/Blaze.efkefc": "res://fx/Blaze.efkefc"} and head["pack"] == 1 and done["skills"] == {"slash": [""]}
    with z.open("heroes/tess/character/textures/coat_albedo.png") as f:
        assert Image.open(f).size == (2048, 2048)


PLAIN = r"""extends SceneTree
func same(a: Variant, b: Variant) -> bool:
	if typeof(a) != typeof(b):
		return false
	if a is Dictionary:
		return a.keys() == b.keys() and a.keys().all(func(k): return same(a[k], b[k]))
	if a is Array:
		return a.size() == b.size() and range(a.size()).all(func(i): return same(a[i], b[i]))
	return a == b
func _initialize() -> void:
	var files := OS.get_cmdline_user_args()
	for i in range(0, files.size(), 2):
		var text := FileAccess.get_file_as_string(files[i + 1])
		print("PLAIN ", files[i].get_file(), " ", LuminaYamlParser._parse_plain(text) != null and same(LuminaYamlParser.parse_file(files[i]), LuminaYamlParser.parse(text)))
	print("PLAIN quotes ", LuminaYamlParser._parse_plain('{"g": "a\\\\ \\"b(1)"}').g == 'a\\ "b(1)')
	for bad in ['{"a": Object(Node,"name":"x")}', '{"a": Resource("res://x.gd")}', '{"a": "x\\\\", "b": Object(Node)}', '{"a": &"b"}', '{"a": Vector2(1, 2)}']:
		print("REFUSED ", LuminaYamlParser._parse_plain(bad) == null)
	quit()
"""


@pytest.mark.skipif(not REDOT.is_file(), reason="Redot binary not present")
def test_a_packed_skill_reads_as_it_was_written_and_brings_no_object(tmp_path):
    from lumina_compiler.hero_pack import plain
    (tmp_path / "odd.yaml").write_text('id: "it\'s (one)"\nn: {a: 1, b: 1.0, c: -0.5, d: true, e: null, f: "true", h: 0.00001}\nl: [1, [2.0, x], {}]\nw: "Zoë"\n')
    files = []
    for f in [tmp_path / "odd.yaml", *sorted((ROOT / "project/samples").rglob("choreography/*.yaml"))[:6]]:
        (tmp_path / ("p_" + f.name)).write_bytes(plain(f.read_bytes()))
        files += [str(f), str(tmp_path / ("p_" + f.name))]
    (tmp_path / "go.gd").write_text(PLAIN)
    out = subprocess.run([str(REDOT), "--headless", "--path", str(ROOT / "project"), "--script", str(tmp_path / "go.gd"), "--", *files], capture_output=True, text=True, timeout=120).stdout
    assert out.count("PLAIN ") == len(files) / 2 + 1 > 4 and out.count("REFUSED true") == 5 and "false" not in out.split("PLAIN", 1)[1], out[-2000:]


def test_the_same_hero_is_the_same_file(hero):
    a, b = (pack(hero(), str(hero.dir / n), hero.project, log=lambda s: None) for n in ("a.zip", "b.zip"))
    assert a["sha256"] == b["sha256"]
    assert pack(hero(pack=2), str(hero.dir / "c.zip"), hero.project, log=lambda s: None)["sha256"] != a["sha256"]


def test_a_missing_file_is_named_and_nothing_is_written(hero):
    (hero.dir / "project/fx/resources/flame.png").unlink()
    with pytest.raises(ManifestError, match="flame.png"):
        pack(hero(), str(hero.dir / "a.zip"), hero.project, log=lambda s: None)
    assert not (hero.dir / "a.zip").exists()


def test_a_hero_without_its_own_idle_is_refused(hero):
    with pytest.raises(ManifestError, match="idle"):
        pack(hero(idle={"move": "idle_proud"}), str(hero.dir / "a.zip"), hero.project, log=lambda s: None)


def test_an_idle_made_in_an_attack_needs_no_second_copy(hero):
    (hero.dir / "bundle/moves/tess_idle.lumina_motion.json").write_text('{"own": 1}')
    pack(hero(idle={"move": "tess_idle"}), str(hero.dir / "a.zip"), hero.project, log=lambda s: None)
    names = zipfile.ZipFile(hero.dir / "a.zip").namelist()
    assert any(n.endswith("moves/tess_idle__own.lumina_motion.json") for n in names)


def test_the_hair_its_own_recipe_put_on_comes_along(hero):
    rig = hero.dir / "bundle/lumina_rig.json"
    told = []
    pack(hero(), str(hero.dir / "bald.zip"), hero.project, log=told.append)
    assert any("warning" in t and "somewhere" in t for t in told)     # it wears something that is not there: say so
    (hero.dir / "hair").mkdir()
    (hero.dir / "hair/attachment_bundle.json").write_text(json.dumps({"slot": "hair", "model_file": "attachment.glb"}))
    (hero.dir / "hair/attachment.glb").write_bytes(b"glTF")
    rig.write_text(json.dumps({**json.loads(rig.read_text()), "attachments": [{"slot": "hair", "bundle": "../hair"}]}))
    pack(hero(), str(hero.dir / "a.zip"), hero.project, log=lambda s: None)
    z = zipfile.ZipFile(hero.dir / "a.zip")
    assert json.loads(z.read("heroes/tess/hero.json"))["attachments"] == [{"slot": "hair", "bundle": "worn_0"}] and "heroes/tess/worn_0/attachment.glb" in z.namelist()


@pytest.mark.parametrize("more, says", [({"id": "Tess!"}, "id"), ({"skills": {"x": {"motions": "m"}}}, "skills.x"), ({"wings": 2}, "wings"), ({"pack": 0}, "pack")])
def test_what_a_recipe_must_say(hero, more, says):
    with pytest.raises(ManifestError, match=says):
        load(hero(**more))


def test_names_in_an_effect_are_found_at_any_offset():
    assert used_by_effect(b"EFKE\1" + "resources/a_b.png".encode("utf-16-le") + b"\0\0") == ["resources/a_b.png"]


@pytest.mark.skipif(not REDOT.is_file(), reason="Redot binary not present")
def test_it_opens_in_a_project_that_has_only_the_engine(tmp_path):
    samples = ROOT / "project/samples/compiled/characters/seed_san"
    if not samples.is_dir():
        pytest.skip("samples not compiled")
    (tmp_path / "hero.pack.yaml").write_text(yaml.safe_dump({"version": 1, "id": "seed", "character": str(samples)}))
    pack(str(tmp_path / "hero.pack.yaml"), str(tmp_path / "seed.zip"), log=lambda s: None)
    host = tmp_path / "host"
    shutil.copytree(ROOT / "project/addons/lumina", host / "addons/lumina")
    (host / "project.godot").write_text('config_version=5\n[application]\nconfig/name="host"\n')
    (host / "go.gd").write_text('''extends SceneTree
func _initialize() -> void:
	_go.call_deferred()
func _go() -> void:
	var none := LuminaHero.open("res://nothing.zip")
	var bad := LuminaHero.open(OS.get_cmdline_user_args()[0].replace("seed.zip", "bad.zip"))
	var why := LuminaHero.error
	var hero := LuminaHero.open(OS.get_cmdline_user_args()[0])
	print("BAD ", bad == null, " ", "lumina_stage.gd" in why)
	var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
	stage.auto_step = false
	root.add_child(stage)
	await process_frame
	var gone := await LuminaHero.open_beside("res://nothing.zip", self)
	var worse := await LuminaHero.open_beside(OS.get_cmdline_user_args()[0].replace("seed.zip", "bad.zip"), self)
	LuminaBundleLoader.clear_cache()
	var beside := await LuminaHero.open_beside(OS.get_cmdline_user_args()[0], self)
	print("BESIDE ", gone == null, " ", worse == null, " ", beside.id, " ", beside.info == hero.info, " ", LuminaBundleLoader._json_cache.size() > 0, " ", beside.enter(stage, &"left_1") != null)
	print("RESULT ", none == null, " ", LuminaHero.error, " ", hero.id, " ", hero.sound(), " ", hero.enter(stage, &"left_0") != null, " ", hero.play(stage, "none"))
	quit()
''')
    shutil.copy(tmp_path / "seed.zip", tmp_path / "bad.zip")
    with zipfile.ZipFile(tmp_path / "bad.zip", "a") as z:         # a hero that tries to bring code along
        z.writestr("addons/lumina/stage/lumina_stage.gd", "extends Node")
    env = {**os.environ, "HOME": str(tmp_path)}
    subprocess.run([str(REDOT), "--headless", "--path", str(host), "--import"], env=env, capture_output=True, timeout=180)
    out = subprocess.run([str(REDOT), "--headless", "--path", str(host), "--script", "res://go.gd", "--", str(tmp_path / "seed.zip")], env=env, capture_output=True, text=True, timeout=180).stdout
    assert "BAD true true" in out, out[-2000:]
    assert "BESIDE true true seed true true true" in out, out[-2000:]
    assert "RESULT true  seed true true false" in out, out[-2000:]


def test_its_licence_travels_with_it(hero):
    (hero.dir / "LICENSE.md").write_text("free for everybody")
    pack(hero(license="LICENSE.md"), str(hero.dir / "a.zip"), hero.project, log=lambda s: None)
    assert json.loads(zipfile.ZipFile(hero.dir / "a.zip").read("heroes/tess/hero.json"))["license"] == "free for everybody"
    with pytest.raises(ManifestError, match="nowhere.md"):
        pack(hero(license="nowhere.md"), str(hero.dir / "a.zip"), hero.project, log=lambda s: None)
