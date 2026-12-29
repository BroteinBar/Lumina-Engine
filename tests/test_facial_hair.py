# SPDX-License-Identifier: MPL-2.0
from pathlib import Path

import numpy as np
import pytest
from lumina_compiler.facial_hair import validate
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.part_swap import compose_source
from lumina_compiler.schemas import ManifestError


@pytest.mark.parametrize(
    "config",
    [
        None,
        {"parts": []},
        {"parts": ["chin", "chin"]},
        {"parts": ["hair"]},
        {"length": True},
        {"width": 2},
        {"taper": float("nan")},
        {"color": "bad"},
    ],
)
def test_invalid_beard(config):
    with pytest.raises(ManifestError):
        validate(config)


@pytest.mark.parametrize("name", ["HairSample_Male", "Sendagaya_Shino"])
def test_beard(name, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB, face_layout

    path = LIB.parent / "raw/vroid" / (name + ".vrm")
    if not path.exists():
        pytest.skip("VRoid sample unavailable")
    src = Gltf.load(str(path))
    cfg = {
        "facial_hair": {"parts": ["chin", "moustache", "brows"]},
        "hide_materials": "(?i)_hair",
        "face_shape": {"jaw_width": 0.08},
    }
    g, report = compose_source(src, cfg)
    parts, _, _ = face_layout(g)
    p = parts[-1]
    pos = g.read_accessor(p["attributes"]["POSITION"])
    assert len(pos) == report["facial_hair"]["vertices"]
    assert (
        pos[:, 1].min()
        < g.read_accessor(parts[0]["attributes"]["POSITION"])[:, 1].min()
    )
    assert np.isfinite(pos).all()
    assert g.read_accessor(p["indices"]).max() < len(pos)
    assert len(p["targets"]) == len(parts[0]["targets"])
    assert max(np.abs(g.read_accessor(t["POSITION"])).max() for t in p["targets"]) > 0
    np.testing.assert_allclose(
        g.read_accessor(p["attributes"]["WEIGHTS_0"]).sum(1), 1, atol=1e-4
    )
    assert len(face_layout(src)[0]) == len(parts) - 1


def test_mobile_cap(tmp_path, monkeypatch):
    from zipfile import ZipFile

    from PIL import Image

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_mobile import pack_file

    path = tmp_path / "skin_albedo.png"
    Image.new("RGBA", (1024, 512), (20, 40, 50, 150)).save(path)
    with ZipFile(tmp_path / "review.zip", "w") as archive:
        pack_file(archive, path, "test.png", 512)
        with archive.open("test.png") as data:
            im = Image.open(data)
            assert im.size == (512, 256) and im.getpixel((0, 0))[3] == 150
    assert Image.open(path).size == (1024, 512)


@pytest.mark.parametrize("name", ["HairSample_Male", "Sendagaya_Shino"])
def test_scalp_sections(name, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB
    from lumina_compiler.scalp_sections import SECTIONS

    path = LIB.parent / "raw/vroid" / (name + ".vrm")
    if not path.exists():
        pytest.skip("VRoid sample unavailable")
    src = Gltf.load(str(path))

    def count(g):
        return sum(len(m["primitives"]) for m in g.doc["meshes"])

    bare, report = compose_source(src, {"scalp_sections": []})
    counts = report["scalp_sections"]["available"]
    assert count(src) - count(bare) == sum(counts.values()) > 0
    for k in SECTIONS:
        partial, _ = compose_source(src, {"scalp_sections": [k]})
        assert count(partial) == count(bare) + counts[k]


def test_oblique_guard(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_optimize import optimize

    def depth(shape, baseline):
        return shape, {
            "targets": {"profile_lip": 0.2},
            "after": {"profile_lip": 0.2 if baseline else 0.3},
        }

    measured = iter([0.23, 0.29])
    result = optimize(
        {"face_shape": {}},
        {"eye_h_over_w": 0.3},
        {},
        1,
        lambda path: {"eye_h_over_w": next(measured)},
        tmp_path,
        depth,
    )
    assert result["best_round"] == 0
    assert result["history"][1]["depth_rms"]["profile"] == pytest.approx(0.1)


def test_surface_attachment_and_brush_variation():
    from lumina_compiler.hair_surface import Surface, brush_atlas

    surface = Surface(
        np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]]), np.array([[0, 1, 2]])
    )
    np.testing.assert_allclose(surface.bind([0.2, 0.3, 1])[1], [0.5, 0.2, 0.3])
    np.testing.assert_allclose(surface.bind([0.5, -1, 0])[1], [0.5, 0.5, 0])
    color = np.array([160, 130, 120])
    atlas = brush_atlas(color, 2)
    np.testing.assert_array_equal(atlas, brush_atlas(color, 2))
    assert not np.array_equal(atlas[:64, :64], atlas[:64, 64:128])


def test_detail_levels(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB, face_layout

    path = LIB.parent / "raw/vroid/HairSample_Male.vrm"
    if not path.exists():
        pytest.skip("VRoid sample unavailable")
    src = Gltf.load(str(path))
    counts = []
    for detail in ["portrait", "battle"]:
        g, r = compose_source(
            src, {"facial_hair": {"detail": detail}, "scalp_sections": []}
        )
        p = face_layout(g)[0][-1]
        n = r["facial_hair"]["vertices"]
        assert g.read_accessor(p["indices"]).max() < n
        assert all(len(g.read_accessor(t["POSITION"])) == n for t in p["targets"])
        counts.append(r["facial_hair"]["triangles"])
    assert counts[0] > counts[1]


def test_scalp_style(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB
    from lumina_compiler.scalp_sections import validate_style

    for cfg in ({"wave": -1}, {"color": "red"}, {"length": True}):
        with pytest.raises(ManifestError):
            validate_style(cfg)
    path = LIB.parent / "raw/vroid/Sendagaya_Shino.vrm"
    if not path.exists():
        pytest.skip("VRoid sample unavailable")
    src = Gltf.load(str(path))
    g, _ = compose_source(src, {"scalp_style": {"length": 0.4, "color": "#AA7788"}})
    assert len(g.doc["accessors"]) > len(src.doc["accessors"])


def test_bald_join(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB, face_layout, rest_shape

    path = LIB.parent / "raw/vroid/HairSample_Male.vrm"
    if not path.exists():
        pytest.skip("VRoid sample unavailable")
    src = Gltf.load(str(path))
    parts, _, roles = face_layout(src)
    base = src.read_accessor(parts[0]["attributes"]["POSITION"])
    points = set()
    for mesh in src.doc["meshes"]:
        for prim in mesh["primitives"]:
            if "_Body_00_SKIN" in src.doc["materials"][prim["material"]]["name"]:
                body = src.read_accessor(prim["attributes"]["POSITION"])
                points.update(map(tuple, body.round(5)))
    seam = [
        i
        for i in roles["Face_00_SKIN"]
        if tuple(base[i].round(5)) in points and base[i, 1] > 1.61
    ]
    assert len(seam) > 5
    shaped = rest_shape(src, {"face_width": 0.04, "forehead_height": 0.045})[0]
    np.testing.assert_array_equal(base[seam], shaped[seam])


def test_aged_skin():
    from lumina_compiler.face_art import _skin
    from lumina_compiler.face_recipe import validate_face
    from PIL import Image

    im = Image.new("RGBA", (512, 512), "#80583E")
    baseline = np.asarray(im)
    aged = np.asarray(_skin(im, {"age_marks": 0.9}))
    assert np.any(aged[140:200] != baseline[140:200])
    np.testing.assert_array_equal(aged[:80], baseline[:80])
    np.testing.assert_array_equal(aged[:, :, 3], baseline[:, :, 3])
    with pytest.raises(ManifestError):
        validate_face({"face_art": {"age_marks": 1.1}}, "study", ".")


def test_bob_tuck(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB
    from lumina_compiler.scalp_sections import validate_style

    with pytest.raises(ManifestError):
        validate_style({"tuck": 1.1})
    path = LIB.parent / "raw/vroid/Sendagaya_Shino.vrm"
    if not path.exists():
        pytest.skip("VRoid sample unavailable")
    src = Gltf.load(str(path))

    def locks(tuck):
        g, _ = compose_source(src, {"scalp_style": {"length": 0.36, "tuck": tuck}})
        return np.concatenate(
            [
                g.read_accessor(p["attributes"]["POSITION"])[
                    g.read_accessor(p["indices"])
                ]
                for m in g.doc["meshes"]
                for p in m["primitives"]
                if "Hair" in g.doc["materials"][p["material"]]["name"]
            ]
        )

    before, after = locks(0), locks(1)
    high = before[:, 1] > 1.48
    np.testing.assert_array_equal(before[high], after[high])
    low = before[:, 1] < 1.37
    assert low.any()
    assert np.ptp(after[low, 0]) < np.ptp(before[low, 0])


def test_painted_fringe(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import LIB
    from lumina_compiler.scalp_sections import validate_style

    for bad in [
        {"highlight": "#abcdef"},
        {"sweep": 1},
        {"fringe_inset": -1},
        {"tip_taper": True},
    ]:
        with pytest.raises(ManifestError):
            validate_style(bad)
    path = LIB.parent / "raw/vroid/Sendagaya_Shino.vrm"
    if not path.exists():
        pytest.skip("VRoid sample unavailable")
    src = Gltf.load(str(path))
    style = {
        "color": "#B8CAE7",
        "highlight": "#F4F3F6",
        "bangs": 0.24,
        "tip_taper": 0.82,
        "fringe_inset": 0.135,
        "length": 0.36,
        "tuck": 1,
    }
    with np.errstate(all="raise"):
        g, _ = compose_source(src, {"scalp_style": style})
    tiles = set()
    for mesh in g.doc["meshes"]:
        for p in mesh["primitives"]:
            if not g.doc["materials"][p["material"]]["name"].endswith("_locks"):
                continue
            a = p["attributes"]
            assert np.isfinite(g.read_accessor(a["POSITION"])).all()
            uv = g.read_accessor(a["TEXCOORD_0"])[g.read_accessor(p["indices"])]
            assert uv.min() > 0 and uv.max() < 1
            tiles.add(tuple(np.floor(uv.mean(0) * 8)))
    assert len(tiles) > 20


def test_plane_ink():
    from lumina_compiler.face_art import _skin
    from lumina_compiler.face_recipe import validate_face
    from PIL import Image

    im = Image.new("RGBA", (512, 512), "#80583E")
    shaded = np.asarray(_skin(im, {"plane_ink": 0.85}))
    assert np.any(shaded[235:270] != np.asarray(im)[235:270])
    np.testing.assert_array_equal(shaded[:85], np.asarray(im)[:85])
    with pytest.raises(ManifestError):
        validate_face({"face_art": {"plane_ink": -1}}, "study", ".")


def test_hair_swatch(monkeypatch, tmp_path):
    from PIL import Image

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from face_study import hair_palette

    im = Image.new("RGB", (50, 50), "#804010")
    im.paste("#F8DDA0", (0, 0, 50, 6))
    path = tmp_path / "image.png"
    im.save(path)
    assert hair_palette(path, [0, 0, 50, 50]) == {
        "color": "#804010",
        "highlight": "#F8DDA0",
    }
    with pytest.raises(ValueError):
        hair_palette(path, [1, 2, 51, 10])
