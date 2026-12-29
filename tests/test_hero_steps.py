# SPDX-License-Identifier: MPL-2.0
"""The steps around the art: what a command does when the image model did only half of what it was asked."""
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lumina_compiler import drawn_hair as dh
from lumina_compiler import face_portrait as fp
from lumina_compiler import outfit, portrait
from lumina_compiler.schemas import ManifestError

from test_keepsakes import face


def test_undressed_legs_are_drawn_again_and_then_named():
    mk = outfit.Maker.__new__(outfit.Maker)
    mk.config, mk.out, mk.said, asked = {"comfy": "http://x"}, None, [], []
    mk.log = asked.append
    grey = {1: 0.9, 2: 0.1}
    mk.worn = lambda p, cam, side, attempt=1: attempt
    mk.left_grey = lambda p, cam, img, side: grey.get(img, 0.8)
    assert mk.dressed({"name": "suit"}, {}, "front") == 2 and not mk.said and "drawing it again" in asked[0]
    grey = {1: 0.9, 2: 0.6, 3: 0.7}
    assert mk.dressed({"name": "suit"}, {}, "front") == 2                               # the best of three, and a word about it
    assert "two pieces" in mk.said[0]


class Service:
    """Stands in for the image service and counts what it is asked for."""
    drawn = 0

    def __init__(self, url, timeout):
        assert url == "http://image"

    def upload_image(self, data, name):
        return name

    def run(self, wf):
        Service.drawn += 1
        buf = io.BytesIO()
        Image.fromarray(face(iris=(150, 80, 60))[0]).save(buf, "PNG")
        return [buf.getvalue()]


def test_a_portrait_keeps_the_scar_and_is_not_drawn_twice(tmp_path, monkeypatch):
    art, A = face(iris=(235, 70, 20), slit=True, scar=True)
    _, B = face()
    Image.fromarray(art).save(tmp_path / "art.png")
    monkeypatch.setattr("lumina_compiler.forge.comfy.Comfy", Service)
    monkeypatch.setattr("lumina_compiler.forge.face_portrait.head_reference", lambda p: Image.open(p))
    monkeypatch.setattr(fp, "detect", lambda images, whole=False: {k: (A if k == "art" else B) for k in images})
    out = tmp_path / "portrait"
    rep = portrait.draw(str(tmp_path / "art.png"), str(out), "http://image", seeds=2, log=lambda *_: None)
    assert Service.drawn == 2 and len(rep["kept"]["marks"]) == 1 and len(rep["kept"]["irises"]) == 2
    done, model = (np.asarray(Image.open(out / f)).astype(int) for f in ("portrait.png", "portrait_drawn.png"))
    assert np.abs(done - model).max() > 60
    portrait.draw(str(tmp_path / "art.png"), str(out), "http://image", seeds=2, log=lambda *_: None)
    assert Service.drawn == 2                                                           # same words, same folder: kept
    portrait.draw(str(tmp_path / "art.png"), str(out), "http://image", trigger="x", seeds=2, hair_back=True, log=lambda *_: None)
    assert Service.drawn == 4
    rep = portrait.draw(str(tmp_path / "art.png"), str(out), "http://image", trigger="x", seeds=2, hair_back=True, keep=False, log=lambda *_: None)
    assert rep["kept"] == {}


def test_the_generators_file_names_the_face_reader(tmp_path, monkeypatch):
    f = tmp_path / "generators.yaml"
    f.write_text("comfy: http://x\nface: {python: /a/python, models: /a/models}\n")
    for k in ("LUMINA_POSE_PYTHON", "LUMINA_FACE_MODELS", "LUMINA_GENERATORS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(fp, "READER", {})
    dh.load_config(str(f))
    assert fp.reader()[0] == "/a/python" and str(fp.reader()[1]) == "/a/models"
    monkeypatch.setattr(fp, "READER", {})
    monkeypatch.setenv("LUMINA_GENERATORS", str(f))                                     # `character` has no --config
    assert fp.reader()[0] == "/a/python"
    monkeypatch.setenv("LUMINA_POSE_PYTHON", "/b/python")
    assert fp.reader()[0] == "/b/python"


def test_a_missing_base_body_says_where_to_get_one(tmp_path):
    from lumina_compiler.character_compiler import compile_character
    f = tmp_path / "hero.yaml"
    f.write_text("version: 1\nid: hero\nbase_body: raw/vroid/Nobody.vrm\nlicense: CC0\n")
    with pytest.raises(ManifestError, match="fetch_sample_assets.py --only vroid"):
        compile_character(str(f), str(tmp_path / "out"))


def test_a_standing_collar_takes_nothing_out_of_the_skull(tmp_path):
    from pathlib import Path

    from lumina_compiler import drawn_garment as dg
    from lumina_compiler import grown_coat as gc
    from lumina_compiler.character_compiler import compile_character
    base = Path(__file__).parents[1] / "project/samples/raw/vroid/HairSample_Male.vrm"
    if not base.is_file():
        pytest.skip("run scripts/fetch_sample_assets.py --only vroid")
    recipe = ("version: 1\nid: hero\nbase_body: %s\nlicense: CC0\nmaterial_profiles: [{match: '(?i)body|skin', profile: skin}]\n"
              "bake: {face_sdf: false, inner_ink: false}\nhide_materials: '(?i)tops|bottoms|shoes|accessory|hair'\n" % base)
    (tmp_path / "bare.yaml").write_text(recipe)
    compile_character(str(tmp_path / "bare.yaml"), str(tmp_path / "bare"))
    body = dg.Body(str(tmp_path / "bare"), 50)
    V, F = dg.shell(body, 1.0, 0.010)
    W, G = gc.two_walls(*gc.standing_collar(V, F, body, 0.055, 0.02), 0.003)
    V, F = np.concatenate([V, W]), np.concatenate([F, G + len(V)])
    dg.write(tmp_path / "vest.glb", [{"name": "vest", "V": V, "F": F, "W": dg.weigh(V, F, body), "colour": (40, 40, 44)}], body, ["vest"])
    (tmp_path / "hero.yaml").write_text(recipe + "drawn_garments: [vest.glb]\n")
    compile_character(str(tmp_path / "hero.yaml"), str(tmp_path / "hero"))
    after = dg.Body(str(tmp_path / "hero"), 50)

    def skull(b):
        head = b.joints.index("head")
        return sum(int((q["W"][q["tri"], head] > 0.5).all(1).sum()) for q in b.layers if "Body" in q["mat"] and "SKIN" in q["mat"])

    def skin(b):
        return sum(len(q["tri"]) for q in b.layers if "Body" in q["mat"] and "SKIN" in q["mat"])
    assert skull(body) == skull(after) > 200 and skin(after) < skin(body) - 500        # and what is under the vest is gone


def test_a_portrait_is_told_what_the_face_must_keep(tmp_path, monkeypatch):
    from lumina_compiler import portrait
    from lumina_compiler.forge import comfy, face_portrait as forge_face, pose_normalize
    asked = []

    class Stop(Exception):
        pass

    class Fake:
        def __init__(self, *_): pass
        def upload_image(self, *_): return "ref.png"
        def run(self, *_): raise Stop

    monkeypatch.setattr(comfy, "Comfy", Fake)
    monkeypatch.setattr(forge_face, "head_reference", lambda _: Image.new("RGB", (8, 8)))
    monkeypatch.setattr(pose_normalize, "workflow", lambda cfg, name, seed, prompt, *_: asked.append(prompt))
    for words in ("", "a short full ginger beard."):
        with pytest.raises(Stop):
            portrait.draw("art.png", str(tmp_path), "http://image", seeds=1, words=words)
    assert "must keep" not in asked[0]
    assert asked[1].endswith("exactly as in Image 1: a short full ginger beard.")


def test_a_shadow_on_one_cheek_is_measured():
    from lumina_compiler import portrait
    P = np.zeros((68, 2))
    P[[36, 45, 17, 26, 27, 29, 30, 31, 35, 1, 15, 2, 14]] = [[35, 40], [65, 40], [28, 32], [72, 32], [50, 40], [50, 50], [50, 55], [46, 58], [54, 58], [22, 50], [78, 50], [24, 60], [76, 60]]
    even = np.full((100, 100, 3), 200, np.uint8)
    dark = even.copy()
    dark[:, 52:] = 150
    assert portrait.lopsided(P, even) == 0 and portrait.lopsided(P, dark) > 0.2


def test_skin_goes_back_to_the_tone_of_the_art_and_nothing_else_does():
    from lumina_compiler import portrait
    img = np.zeros((4, 40, 3), np.uint8)
    img[:, :10], img[:, 10:20], img[:, 20:30], img[:, 30:] = (245, 200, 140), (235, 235, 235), (150, 70, 20), (30, 20, 15)     # skin, ground, hair, lines
    out = portrait.toned(img, np.array([245, 200, 140]), np.array([225, 150, 100]))
    assert np.abs(out[0, 5].astype(int) - (225, 150, 100)).max() <= 1
    assert np.array_equal(out[:, 10:], img[:, 10:])


def test_trousers_that_were_never_drawn_are_named_and_not_cut_out():
    mk = outfit.Maker.__new__(outfit.Maker)
    mk.config, mk.out, mk.said, mk.log = {"comfy": "x"}, Path("work"), [], lambda *_: None
    mk.worn = lambda p, cam, side, attempt=1: attempt
    mk.left_grey = lambda p, cam, img, side: 0.9
    with pytest.raises(ManifestError, match="patch on one knee"):
        mk.dressed({"name": "trousers", "shell": True, "top": 1.0}, {}, "front")


def test_a_belt_goes_round_a_tabard_in_front_and_behind():
    def sheet(z, n):
        x, y = np.meshgrid(np.linspace(-0.16, 0.16, n), np.linspace(0.6, 1.5, 3 * n))
        i, j = np.meshgrid(np.arange(3 * n - 1), np.arange(n - 1), indexing="ij")
        a = (i * n + j).ravel()
        return np.c_[x.ravel(), y.ravel(), np.full(x.size, z)], np.r_[np.c_[a, a + 1, a + n], np.c_[a + 1, a + n + 1, a + n]]
    th, h = np.meshgrid(np.linspace(0, 2 * np.pi, 160, endpoint=False), np.linspace(0.9, 1.5, 120))
    shirt = np.c_[(0.15 * np.sin(th)).ravel(), h.ravel(), (0.11 * np.cos(th)).ravel()]
    i, j = np.meshgrid(np.arange(119), np.arange(160), indexing="ij")
    a, b = (i * 160 + j).ravel(), (i * 160 + (j + 1) % 160).ravel()
    (A, FA), (B, FB) = sheet(0.15, 24), sheet(-0.14, 20)
    mk = outfit.Maker.__new__(outfit.Maker)
    mk.m = {"pieces": [{"name": "shirt", "kind": "fitted"}, {"name": "tabard", "kind": "coat", "grown": True, "closed": True, "panels": 0.32}]}
    mk.done = {"shirt": (shirt, np.r_[np.c_[a, b, a + 160], np.c_[b, b + 160, a + 160]]), "tabard": (np.r_[A, B], np.r_[FA, FB + len(A)])}
    mk.bells = {"tabard": {s: np.full(len(A) + len(B), -1.0) for s in ("left", "right")}}      # no wide sleeves
    assert len(shirt) > len(A) + len(B)                       # the piece with the most points is not the outermost
    mk._band({"name": "belt", "height": 1.1, "tall": 0.035})
    V = mk.done["belt"][0]
    mid = V[np.abs(V[:, 0]) < 0.03]
    assert mid[mid[:, 2] > 0][:, 2].min() > 0.15 and mid[mid[:, 2] < 0][:, 2].max() < -0.14


def test_the_whole_face_is_cut_out_even_when_hair_hides_the_forehead(tmp_path, monkeypatch):
    P = np.zeros((68, 2))
    P[2], P[14], P[27], P[33], P[30] = (400, 500), (600, 500), (500, 440), (500, 540), (500, 520)
    Image.new("RGB", (1000, 1000), (240, 240, 240)).save(tmp_path / "art.png")
    monkeypatch.setattr(fp, "detect", lambda images, whole=False: {k: P for k in images})
    head, own = portrait.face_crop(str(tmp_path / "art.png"))
    assert head.size == (1024, 1024)
    assert np.allclose(own[2, 0], 1024 * (400 - 240) / 520, atol=3) and 0.3 * 1024 < own[30, 1] < 0.7 * 1024      # with room for chin and hair


def test_another_persons_proportions_cost_a_portrait_its_place():
    _, A = face()
    wide = A.copy()
    wide[6:11, 1] += 0.35 * np.linalg.norm(A[42:48].mean(0) - A[36:42].mean(0))     # a much longer chin
    assert portrait.resemblance(A * 3 + 40, A)[0] < 1e-6
    far, said = portrait.resemblance(wide, A)
    assert far > 0.03 and any("face longer" in t for t in said)
