# SPDX-License-Identifier: MPL-2.0
"""Recipe validation and VRoid blink regression checks."""

from pathlib import Path

import numpy as np
import pytest
import yaml
from lumina_compiler.face_shape import face_layout
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.part_swap import compose_source
from lumina_compiler.schemas import ManifestError, load_character_manifest
from vrm_fixtures import build_vrm


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        {"bogus": 1},
        {"lid_opening": True},
        {"lid_opening": -0.33},
        {"outer_corner": 0.11},
        {"inner_brow": float("nan")},
    ],
)
def test_invalid_face(tmp_path, bad):
    path = tmp_path / "face.yaml"
    path.write_text(
        yaml.safe_dump(dict(version=1, id="test", source="base.vrm", face_shape=bad))
    )
    with pytest.raises(ManifestError, match="face_shape"):
        load_character_manifest(str(path))


def test_unsupported_face():
    src = Gltf.from_bytes(build_vrm())
    assert compose_source(src, {"face_shape": {"lid_opening": 0}})[0] is src
    with pytest.raises(ManifestError, match="face_shape"):
        compose_source(src, {"face_shape": {"inner_brow": 0.1}})


@pytest.mark.parametrize("file", ["HairSample_Male", "Sendagaya_Shino"])
def test_face_sweep(file):
    path = (
        Path(__file__).resolve().parents[1]
        / "project/samples/raw/vroid"
        / (file + ".vrm")
    )
    if not path.exists():
        pytest.skip("local VRoid samples unavailable")
    src = Gltf.load(str(path))
    parts, slots, roles = face_layout(src)
    first = parts[0]
    base = src.read_accessor(first["attributes"]["POSITION"])
    eye = roles["EyeWhite"]
    mid = (base[eye, 0].max() + base[eye, 0].min()) / 2
    for controls in (
        {"lid_opening": -0.32},
        {"lid_opening": 0.12},
        {"outer_corner": -0.1},
        {"outer_corner": 0.1},
        {"inner_brow": -0.14},
        {"inner_brow": 0.14},
        {"lid_opening": -0.3, "outer_corner": 0.08, "inner_brow": -0.08},
    ):
        g, report = compose_source(src, {"face_shape": controls})
        assert report["face_shape"] == controls
        new = face_layout(g)[0][0]
        v = g.read_accessor(new["attributes"]["POSITION"])
        np.testing.assert_array_equal(v[roles["EyeIris"]], base[roles["EyeIris"]])
        if len(controls) == 1:
            key, value = next(iter(controls.items()))
            changed = roles["FaceBrow"] if key == "inner_brow" else eye
            fixed = eye if key == "inner_brow" else roles["FaceBrow"]
            assert (v[changed, 1] - base[changed, 1]).mean() * value > 0
            np.testing.assert_array_equal(v[fixed], base[fixed])
        for key, slot in slots.items():
            d = src.read_accessor(first["targets"][slot]["POSITION"])
            delta = g.read_accessor(new["targets"][slot]["POSITION"])
            mask = np.ones(len(v), bool)
            mask[roles["FaceBrow"]] = False
            if key != "EYE_Close":
                side = base[np.argmax(abs(d[:, 1])), 0] > mid
                mask &= (base[:, 0] > mid) == side
                np.testing.assert_array_equal(delta[~mask], d[~mask])
            np.testing.assert_allclose(
                (v + delta)[mask], (base + d)[mask], atol=3e-7, rtol=0
            )
            assert np.isfinite(v + 0.5 * delta).all()


@pytest.mark.parametrize("group", ["male", "female"])
def test_compile_face_with_body(tmp_path, group):
    from lumina_compiler.character_compiler import compile_character

    root = (
        Path(__file__).resolve().parents[1]
        / "project/samples/library/bases"
        / ("vroid_" + group)
    )
    recipe = yaml.safe_load((root / "base.yaml").read_text())
    source = (root / recipe["base_body"]).resolve()
    if not source.exists():
        pytest.skip("local VRoid samples unavailable")
    controls = dict(lid_opening=-0.2, outer_corner=0.06, inner_brow=-0.08)
    recipe.update(
        version=1,
        id="study",
        base_body=str(source),
        face_shape=controls,
        proportions={"head_scale": 1.04},
    )
    path = tmp_path / "recipe.yaml"
    path.write_text(yaml.safe_dump(recipe))
    out = tmp_path / "out"
    compile_character(str(path), str(out))
    bundle = Gltf.load(str(out / "model.glb"))
    mesh = next(m for m in bundle.doc["meshes"] if m["primitives"][0].get("targets"))
    names = mesh["extras"]["targetNames"]
    assert any(name.endswith("EYE_Close") for name in names)
    assert len(names) == len(face_layout(Gltf.load(str(source)))[0][0]["targets"])


@pytest.mark.parametrize("group", ["male", "female"])
def test_extended_face_controls(group, tmp_path):
    from lumina_compiler.face_recipe import RANGES
    from lumina_compiler.face_shape import rest_shape
    from lumina_compiler.vrm_parser import parse_vrm

    root = Path(__file__).resolve().parents[1] / "project/samples/library"
    folder = root / "bases" / ("vroid_" + group)
    recipe = yaml.safe_load((folder / "base.yaml").read_text())
    path = folder / recipe["base_body"]
    if not path.exists():
        pytest.skip("missing local VRoid sample")
    g = Gltf.load(str(path))
    parts, slots, roles = face_layout(g)
    a = parts[0]["attributes"]
    v = g.read_accessor(a["POSITION"])
    smile = rest_shape(g, {"mouth_asymmetry": 0.04})[0]
    mouth = roles["FaceMouth"]
    shift = smile[mouth, 1] - v[mouth, 1]
    assert shift.min() < 0 < shift.max()
    np.testing.assert_array_equal(smile[roles["EyeWhite"]], v[roles["EyeWhite"]])
    fuller = rest_shape(g, {"jaw_fullness": 0.29})[0]
    for role in ("FaceMouth", "EyeWhite", "EyeIris", "FaceBrow"):
        np.testing.assert_array_equal(fuller[roles[role]], v[roles[role]])
    mid = v[roles["EyeWhite"], 0].mean()
    assert np.abs(fuller[:, 0] - mid).max() <= np.abs(v[:, 0] - mid).max()
    assert np.max(np.abs(fuller[:, 0] - v[:, 0])) > 0.005
    tex = {
        "iris_scale",
        "pupil_scale",
        "brow_thickness",
        "brow_taper",
        "lash_thickness",
        "lash_extension",
        "lash_length",
        "liner_weight",
    }
    for key, limits in RANGES.items():
        for value in limits:
            if key in tex:
                continue
            pos = rest_shape(g, {key: value})[0]
            assert np.isfinite(pos).all() and np.max(abs(v - pos)) > 1e-5, key
            assert np.max(abs(v - pos)) < 0.015, key
    for template in sorted((root / "face_templates").glob("*.yaml")):
        mpath = tmp_path / "recipe.yaml"
        mpath.write_text(
            yaml.safe_dump(
                dict(
                    version=1,
                    id="trial",
                    source=str(path),
                    face_template=str(template),
                    face_shape={
                        "eye_height": 0.04,
                        "eye_spacing": 0.06,
                        "lid_opening": -0.1,
                    },
                )
            )
        )
        m = load_character_manifest(str(mpath))
        assert m["face_shape"]["lid_opening"] == -0.1
        shaped, _ = compose_source(g, m)
        new = face_layout(shaped)[0][0]
        for key in ("JOINTS_0", "WEIGHTS_0", "TEXCOORD_0"):
            assert a[key] == new["attributes"][key]
        eyes = set(parse_vrm(g)["humanoid"][k] for k in ("leftEye", "rightEye"))
        for model in (g, shaped):
            world = model.node_world_matrices()
            matrices = []
            for skin in model.doc["skins"]:
                ib = model.read_accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4)
                for j, b in zip(skin["joints"], ib):
                    if j in eyes:
                        matrices.append(world[j] @ b.T)
            assert matrices
            if model is g:
                original = matrices
            else:
                np.testing.assert_allclose(matrices, original, atol=3e-7)
        for morph in new["targets"]:
            for attr in ("POSITION", "NORMAL"):
                assert np.isfinite(shaped.read_accessor(morph[attr])).all()
        p = shaped.read_accessor(new["attributes"]["POSITION"])
        closed = p + shaped.read_accessor(
            new["targets"][slots["EYE_Close"]]["POSITION"]
        )
        wink = p.copy()
        for side in ("L", "R"):
            wink += shaped.read_accessor(
                new["targets"][slots["EYE_Close_" + side]]["POSITION"]
            )
        original_delta = g.read_accessor(
            parts[0]["targets"][slots["EYE_Close"]]["POSITION"]
        )
        for side in ("L", "R"):
            original_delta = original_delta - g.read_accessor(
                parts[0]["targets"][slots["EYE_Close_" + side]]["POSITION"]
            )
        assert np.max(abs(closed - wink)) <= np.max(abs(original_delta)) * 1.5 + 1e-6


def test_art_and_template_validation(tmp_path):
    template = tmp_path / "base.yaml"
    template.write_text(
        "version: 1\nface_art: {eye_template: sharp}\nface_shape: {nose_length: 0.02}\n"
    )
    path = tmp_path / "recipe.yaml"
    for invalid in (
        {"iris_color": "purple"},
        {"eye_template": "missing"},
        {"freckles": "gone.png"},
        {"highlight_intensity": 3},
        {"pupil_shape": []},
        {"unknown": 0},
    ):
        path.write_text(
            yaml.safe_dump(dict(id="trial", version=1, source="x", face_art=invalid))
        )
        with pytest.raises(ManifestError, match="face_art"):
            load_character_manifest(str(path))
    path.write_text(
        yaml.safe_dump(
            dict(
                id="trial",
                version=1,
                source="x",
                face_template="base.yaml",
                face_shape={"outer_corner": 0.02},
            )
        )
    )
    face = load_character_manifest(str(path))["face_shape"]
    assert (
        face["lid_opening"] < 0
        and face["outer_corner"] == 0.02
        and face["nose_length"] == 0.02
    )


def test_custom_texture_islands_and_layers(tmp_path):
    from lumina_compiler.face_art import _eyes, _ink, _skin
    from PIL import Image

    pixels = np.full((64, 128, 4), 120, dtype=np.uint8)
    pixels[:, :, 3] = 255
    pixels[:, :64, 0] = 200
    im = Image.fromarray(pixels)
    iris = np.asarray(
        _eyes(
            im,
            {"iris_color": "#cc0000", "pupil_color": "#101010", "pupil_shape": "slit"},
            {"iris_scale": -0.14, "pupil_scale": 0.2},
            False,
        )
    )
    assert np.array_equal(iris[32, 32, :3], [16] * 3)
    assert iris[32, 48, 0] > iris[32, 48, 1]
    assert not iris[:, 64, 3].any()
    line = np.zeros_like(pixels)
    line[30:35, :, 3] = 255
    heavy = _ink(
        Image.fromarray(line),
        {"brow_color": "#321111"},
        {"brow_thickness": 0.4},
        "brow",
        False,
    )
    assert np.asarray(heavy)[:, :, 3].sum() > line[:, :, 3].sum()
    path = tmp_path / "layer.png"
    Image.new("RGBA", im.size, "red").save(path)
    assert _skin(im, {"freckles": path}).getpixel((0, 0)) == (255, 0, 0, 255)
    Image.new("RGB", im.size, "red").save(path)
    with pytest.raises(ManifestError):
        _skin(im, {"markings": path})


def test_measurement_and_fit(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB, fit, measure, ratios

    with pytest.raises(ValueError):
        ratios(np.zeros((68, 2)))
    points = np.random.default_rng(0).normal(size=(68, 2))
    rotated = points @ np.array([[0, 1], [-1, 0]]) * 200 + 37
    assert ratios(points) == pytest.approx(ratios(rotated))
    source = LIB.parent / "raw/vroid/HairSample_Male.vrm"
    if not source.exists():
        pytest.skip("missing sample")
    g = Gltf.load(str(source))
    goal = measure(g, {"lid_opening": -0.18, "eye_spacing": 0.02})
    path, shape, result = fit(g, goal, {"outer_corner": 0.05}, "balanced")
    assert shape["outer_corner"] == 0.05
    assert result["error"] < result["iterations"][0]["error"]
    assert path.stem == "balanced"
    assert fit(g, goal, {"outer_corner": 0.05}, "balanced")[1] == shape


def test_landmark_colour_and_template(tmp_path, monkeypatch):
    from PIL import Image, ImageDraw

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import eye_samples, seed_template

    portrait = Image.new("RGB", (120, 80), "#E6A072")
    draw = ImageDraw.Draw(portrait)
    points = [[0, 0]] * 68
    for i, x in [(36, 20), (42, 70)]:
        polygon = [
            (x, 30),
            (x + 10, 25),
            (x + 20, 25),
            (x + 30, 30),
            (x + 20, 35),
            (x + 10, 35),
        ]
        points[i : i + 6] = polygon
        draw.polygon(polygon, fill="#CE1122")
    path = tmp_path / "sample.png"
    portrait.save(path)
    assert eye_samples(path, points) == "#CE1122"
    assert (
        seed_template({"jaw_w_over_face_w": 0.9, "eye_h_over_w": 0.28}, points)
        == "strong_broad"
    )


def test_highlight_patterns():
    from lumina_compiler.face_art import _eyes
    from PIL import Image

    glint = Image.new("RGBA", (256, 128), "white")
    assert _eyes(glint, {"highlight_pattern": "none"}, {}, True).getbbox() is None
    assert _eyes(glint, {"highlight_pattern": "twin"}, {}, True).getbbox() is not None


@pytest.mark.parametrize("file", ["HairSample_Male", "Sendagaya_Shino"])
def test_body_receives_face_palette_without_face_layers(file, tmp_path):
    from io import BytesIO

    from PIL import Image

    source = (
        Path(__file__).resolve().parents[1]
        / "project/samples/raw/vroid"
        / (file + ".vrm")
    )
    if not source.exists():
        pytest.skip("local VRoid samples unavailable")
    src = Gltf.load(str(source))
    layer = tmp_path / "layer.png"
    Image.new("RGBA", (1024, 1024), "lime").save(layer)
    g, _ = compose_source(
        src, {"face_art": {"skin_color": "#895E44", "markings": str(layer)}}
    )

    def texture(model, role):
        mat = next(m for m in model.doc["materials"] if m["name"].endswith(role))
        index = mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        return model.image_bytes(model.doc["textures"][index]["source"])[0]

    body = texture(g, "_Body_00_SKIN")
    assert body != texture(src, "_Body_00_SKIN")
    assert Image.open(BytesIO(body)).getpixel((0, 0))[:3] != (0, 255, 0)
    assert Image.open(BytesIO(texture(g, "_Face_00_SKIN"))).getpixel((0, 0))[:3] == (
        0,
        255,
        0,
    )


def test_render_fit_limits_and_locks(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_optimize import loss, propose

    target = dict(eye_h_over_w=0.3, jaw_w_over_face_w=0.8, chin_w_over_face_w=0.4)
    observed = {k: v / 2 for k, v in target.items()}
    shape = dict(lid_opening=-0.2, outer_corner=0.02)
    result = propose(shape, target, observed, {"lid_opening"}, 1)
    assert result == dict(shape, jaw_width=0.1, chin_width=0.1, jaw_fullness=0.29)
    assert propose(shape, target, observed, result.keys(), 1) == shape
    with pytest.raises(ValueError):
        loss(target, dict(observed, eye_h_over_w=float("nan")))


def test_render_fit_backtracks(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_optimize import optimize

    samples = iter(np.array([0.27, 0.36, 0.297, 0.32]))
    recipe = dict(face_shape={}, face_art={"iris_color": "#654321"})
    report = optimize(
        recipe,
        {"eye_h_over_w": 0.3},
        {},
        3,
        lambda path: {"eye_h_over_w": next(samples)},
        tmp_path,
    )
    assert [r["accepted"] for r in report["history"]] == [True, False, True, False]
    assert report["best_round"] == 2
    best = yaml.safe_load((tmp_path / "best.yaml").read_text())
    assert best["face_shape"] == {"lid_opening": 0.0325}
    assert best["face_art"] == recipe["face_art"]
    assert recipe["face_shape"] == {}


def test_render_review_locked_study(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_optimize import optimize, write_review

    recipe = {"face_shape": {"eye_width": 0.04}}
    report = optimize(
        recipe,
        {"eye_w_over_face_w": 0.22},
        {"eye_width"},
        4,
        lambda path: {"eye_w_over_face_w": 0.2},
        tmp_path,
    )
    assert len(report["history"]) == 1
    write_review(tmp_path, tmp_path / "source image.png", report)
    page = (tmp_path / "index.html").read_text()
    assert "source%20image.png" in page
    assert "render/round_0/profile_neutral.png" in page
    assert "Best score" in page


def test_brow_taper_changes_stroke_width():
    from PIL import Image
    from lumina_compiler.face_art import _ink

    alpha = np.zeros((41, 101), dtype=np.uint8)
    alpha[15:26, 5:96] = 255
    image = Image.new("RGBA", (101, 41))
    image.putalpha(Image.fromarray(alpha))
    tapered = _ink(image, {}, {"brow_taper": 0.4}, "brow", False)
    ink = np.asarray(tapered.getchannel("A"))
    assert ink[:, 10].sum() < alpha[:, 10].sum() < ink[:, 40].sum()
    assert ink[20, 10] == ink[20, 40] == 255
    np.testing.assert_array_equal(ink[:, 10], ink[:, 90])
    np.testing.assert_array_equal(ink, ink[::-1])


def test_cheek_palette_fallback(tmp_path, monkeypatch):
    from PIL import Image

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import cheek_palette

    p = np.zeros((68, 2))
    p[0], p[16], p[3], p[13], p[33] = (0, 40), (100, 40), (10, 60), (90, 60), (50, 60)
    image = Image.new("RGB", (101, 101), "#FDEADA")
    path = tmp_path / "source.png"
    image.save(path)
    assert cheek_palette(path, p)["skin_color"] == "#FDEADA"
    image.paste("#472518", (0, 0, 50, 100))
    image.save(path)
    assert cheek_palette(path, p) is None


def test_face_pigment_is_repeatable():
    from PIL import Image
    from lumina_compiler.face_art import _skin
    from lumina_compiler.face_recipe import validate_face

    base = Image.new("RGBA", (512, 512), "#F9CBA0")
    art = {"freckle_density": 0.8, "freckle_seed": 45, "nose_ink": 0.8}
    validate_face({"face_art": art}, "study", ".")
    a = np.array(_skin(base, art))
    np.testing.assert_array_equal(a, np.array(_skin(base, art)))
    assert not np.array_equal(a, np.array(_skin(base, dict(art, freckle_seed=46))))
    np.testing.assert_array_equal(a[:275], np.array(base)[:275])
    np.testing.assert_array_equal(a[370:], np.array(base)[370:])
    assert not np.array_equal(base, _skin(base, {"beard_opacity": 0.7}))
    for bad in ({"freckle_seed": 0.5}, {"nose_ink": 2}, {"freckle_density": -0.1}):
        with pytest.raises(ManifestError):
            validate_face({"face_art": bad}, "study", ".")


@pytest.mark.parametrize("name", ["HairSample_Male", "Sendagaya_Shino"])
def test_depth_fit(name, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB, depth_fit

    path = LIB.parent / "raw/vroid" / (name + ".vrm")
    if not path.exists():
        pytest.skip("missing local VRoid sample")
    g = Gltf.load(str(path))
    marks = {
        "profile": {
            "yaw": 90,
            "nose": [80, 50],
            "lip": [63, 70],
            "chin": [50, 110],
            "eye_y": 10,
        }
    }
    shape, report = depth_fit(g, {"nose_projection": 0.01}, {"nose_projection"}, marks)
    assert shape["nose_projection"] == 0.01
    assert report["final_mse"] < report["initial_mse"]
    marks["profile"]["yaw"] = 0
    with pytest.raises(ValueError):
        depth_fit(g, {}, {}, marks)


def test_battle_review_rejects_duplicate_bundles(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_mobile import stage

    with pytest.raises(ValueError, match="eight distinct"):
        stage(tmp_path / "android", [tmp_path / "bundle"] * 8, battle=True)
    assert not (tmp_path / "android").exists()


def test_mobile_pacing_requires_battle(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_mobile import stage

    with pytest.raises(ValueError, match="--pacing requires --battle"):
        stage(tmp_path / "android", [], pacing=True)
    assert not (tmp_path / "android").exists()
