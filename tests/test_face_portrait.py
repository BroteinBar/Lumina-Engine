# SPDX-License-Identifier: MPL-2.0
"""The `face_portrait` recipe field: validation, a detector-free rebuild and what it changes in a bundle."""

import json
import os
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from lumina_compiler import face_portrait as fp
from lumina_compiler.character_compiler import compile_character
from lumina_compiler.schemas import ManifestError

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "project/samples/characters/vroid_female/character.yaml"
HEAD = ROOT / "tests/fixtures/vroid_female_head_points.json"  # the detector's points on the sample head
VRM = ROOT / "project/samples/raw/vroid/Sendagaya_Shino.vrm"


def face_points(cx, cy, s):
    """A symmetric 68-point face, s = half the cheek width in pixels."""
    P = np.zeros((68, 2))
    t = np.linspace(-1, 1, 17)
    P[:17] = np.c_[t, 1.25 * np.sqrt(1 - (t * 0.98) ** 2)]
    for a, sg in ((17, -1), (22, 1)):
        x = np.linspace(0.8, 0.25, 5) if sg < 0 else np.linspace(0.25, 0.8, 5)
        P[a : a + 5] = np.c_[sg * x, np.full(5, -0.35)]
    P[27:31] = np.c_[np.zeros(4), np.linspace(0, 0.45, 4)]
    P[31:36] = np.c_[np.linspace(-0.15, 0.15, 5), np.full(5, 0.55)]
    eye = np.array([[-0.22, 0], [-0.08, -0.1], [0.08, -0.1], [0.22, 0], [0.08, 0.1], [-0.08, 0.1]])
    P[36:42] = eye + [-0.5, 0]
    P[42:48] = eye + [0.5, 0]
    th = np.linspace(np.pi, 3 * np.pi, 13)[:-1]
    P[48:60] = np.c_[0.3 * np.cos(th), 0.85 + 0.07 * np.sin(th)]
    P[60:68] = np.c_[0.2 * np.cos(th[:8]), 0.85 + 0.03 * np.sin(th[:8])]
    return P * s + [cx, cy]


@pytest.fixture
def recipe(tmp_path):
    if not VRM.is_file():
        pytest.skip("run scripts/fetch_sample_assets.py")
    P = face_points(300, 300, 150)
    yy, xx = np.mgrid[0:640, 0:600]
    art = np.full((640, 600, 3), 250, np.uint8)
    art[((xx - 300) / 170) ** 2 + ((yy - 330) / 220) ** 2 < 1] = (230, 180, 150)
    for c in (P[36:42].mean(0), P[42:48].mean(0)):
        art[((xx - c[0]) / 33) ** 2 + ((yy - c[1]) / 16) ** 2 < 1] = (240, 236, 232)
        art[((xx - c[0]) / 13) ** 2 + ((yy - c[1]) / 14) ** 2 < 1] = (20, 60, 220)
    Image.fromarray(art).save(tmp_path / "art.png")
    m = yaml.safe_load(SAMPLE.read_text())
    m.update(source=str(VRM), face_portrait={"image": "art.png"})
    m.pop("output", None)
    m.pop("skins", None)
    m.pop("default_skin", None)
    path = tmp_path / "character.yaml"
    path.write_text(yaml.safe_dump(m))
    return path, m, P


def quiet(_msg):
    pass


@pytest.mark.parametrize(
    "value, message",
    [
        ({"image": "none.png"}, "missing face_portrait.image"),
        ({}, "needs an `image`"),
        ({"image": "art.png", "strength": 2}, "strength"),
        ({"image": "art.png", "paint": 1}, "paint"),
        ({"image": "art.png", "blur": 1}, "unknown face_portrait field"),
    ],
)
def test_bad_recipes_are_refused(tmp_path, value, message):
    (tmp_path / "art.png").touch()
    with pytest.raises(ManifestError, match=message):
        fp.validate_portrait({"face_portrait": value}, "x.yaml", str(tmp_path))


def test_missing_detector_says_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setenv("LUMINA_FACE_MODELS", str(tmp_path))
    with pytest.raises(ManifestError, match="landmarks"):
        fp.detect({"head": np.zeros((4, 4, 3), np.uint8)})


def test_portrait_fit_and_detector_free_rebuild(recipe, tmp_path, monkeypatch):
    path, m, P = recipe
    calls = []

    def fake(images):
        calls.append(sorted(images))
        return {k: P if k == "portrait" else np.array(json.loads(HEAD.read_text())) for k in images}

    monkeypatch.setattr(fp, "detect", fake)
    stats = compile_character(str(path), str(tmp_path / "a"), quiet)
    assert calls == [["head", "portrait"]]
    rep = stats["face_portrait"]
    assert rep["eyes"] == "drawn" and rep["eye_opening_error_mm"] < 1.0
    rig = json.loads((tmp_path / "a/lumina_rig.json").read_text())
    iris = next(e for e in rig["materials"] if "EyeIris" in e["name"])
    px = np.asarray(Image.open(tmp_path / "a" / iris["albedo_texture"]))
    r, g, b = np.median(px[px[..., 3] > 200][:, :3], 0)
    assert b > 180 and r < 60 and g < 100                       # the drawn blue

    # the saved landmarks rebuild the same bytes without a detector
    m["face_portrait"]["landmarks"] = str(tmp_path / "a/face_portrait.json")
    path.write_text(yaml.safe_dump(m))
    compile_character(str(path), str(tmp_path / "b"), quiet)
    assert len(calls) == 1
    for f in ("model.glb", "lumina_rig.json", iris["albedo_texture"]):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes(), f


def test_landmarks_that_miss_the_head_are_reported(recipe, tmp_path, monkeypatch):
    path, _, P = recipe
    monkeypatch.setattr(fp, "detect", lambda images: {"portrait": P, "head": face_points(500, 480, 235)})
    with pytest.raises(ManifestError, match="do not match this head"):
        compile_character(str(path), str(tmp_path / "a"), quiet)


def test_no_portrait_leaves_the_bundle_alone(recipe, tmp_path):
    path, m, _ = recipe
    del m["face_portrait"]
    path.write_text(yaml.safe_dump(m))
    assert "face_portrait" not in compile_character(str(path), str(tmp_path / "c"), quiet)
    assert not os.path.exists(tmp_path / "c/face_portrait.json")


@pytest.mark.parametrize("length", [2, 5])
def test_iris_specks_have_no_hull(monkeypatch, length):
    monkeypatch.setattr(fp, "RES", 64)
    points = np.full((68, 2), 32.)
    points[36:48, 0] = [20, 24, 28, 36, 40, 44] * 2
    raw = np.zeros((64, 64, 3))
    raw[32, 31:31+length, 0] = 255
    assert fp.read_eyes(raw, points, np.array([170., 140., 120.])) == [None, None]


def test_an_iris_is_not_looked_for_under_the_brow(monkeypatch):
    F = np.zeros((68, 2))
    F[36:42] = [[100, 200], [115, 190], [135, 190], [150, 200], [135, 210], [115, 210]]
    F[42:48] = F[36:42] + [100, 0]

    def eye(x, y, r):
        m = np.zeros((400, 400), bool)
        m[y - r:y + r, x - r:x + r] = True
        return dict(iris=m, white=m, open=m)

    crease, right = [eye(130, 184, 9), eye(230, 200, 10)], [eye(125, 200, 10), eye(225, 200, 10)]
    passes = iter([crease, [None, eye(230, 200, 10)], right])
    monkeypatch.setattr(fp, "_find_eyes", lambda *_: next(passes))
    assert fp.read_eyes(None, F, None) is right


def test_a_beard_goes_on_past_the_jaw_and_not_up_the_nose():
    LA = np.zeros((68, 2))
    t = np.linspace(-np.pi / 2, np.pi / 2, 17)
    LA[:17] = np.c_[200 + 100 * np.sin(t), 150 + 130 * np.cos(t)]
    LA[33] = [200, 180]
    img = np.full((400, 400, 3), 200.0)
    img[210:] = 90.0                                          # beard, and below the jaw a neck
    img[282:] = 200.0
    out = fp.past_the_edge(img, fp.poly_mask(img.shape, LA[1:16], 0), LA, 2)
    assert out[295, 200, 0] < 110 and out[180, 200, 0] == 200 and out[399, 200, 0] == 200


def test_brown_irises_in_cream_whites_are_read():
    from PIL import Image, ImageDraw
    tone = np.array([206.0, 150.0, 112.0])
    im = Image.new("RGB", (fp.RES, fp.RES), tuple(int(x) for x in tone))
    d, F = ImageDraw.Draw(im), np.zeros((68, 2))
    k = fp.RES / 1024
    for i, x in ((36, 380), (42, 640)):
        x, y, w, h = x * k, 480 * k, 60 * k, 24 * k
        F[i:i + 6] = [[x - w, y], [x - w / 2, y - h], [x + w / 2, y - h], [x + w, y], [x + w / 2, y + h], [x - w / 2, y + h]]
        d.ellipse([x - w, y - h, x + w, y + h], fill=(226, 206, 184))
        d.ellipse([x - 21 * k, y - 21 * k, x + 21 * k, y + 21 * k], fill=(92, 58, 40))
    got = fp.read_eyes(np.asarray(im).astype(float), F, tone)
    assert None not in got
    for e, x in zip(got, (380, 640)):
        yy, xx = np.nonzero(e["iris"])
        assert abs(xx.mean() - x * k) < 4 * k and abs(np.ptp(xx) - 42 * k) < 12 * k
