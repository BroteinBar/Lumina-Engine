# SPDX-License-Identifier: MPL-2.0
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
import yaml

from lumina_compiler import platework as plate
from lumina_compiler.gltf_io import Gltf


@pytest.mark.parametrize("axis", ["x", "y", "z"])
def test_closed_outward_solid(axis):
    v, f = plate.solid([[-1, 1, 2], [0, 2, 2], [1, 1, 2]], axis, .5, 12)
    edges = Counter((i, j) for face in f for i, j in zip(face, np.roll(face, -1)))
    assert all(n == edges[j, i] == 1 for (i, j), n in edges.items())
    a, b, c = v[f].transpose(1, 0, 2)
    assert (np.cross(b-a, c-a) * a).sum(1).min() > 0
    baked = plate.brushed(v, f, 12, [90, 110, 120], True)
    np.testing.assert_array_equal(baked["src"][baked["tri"]], f)
    side_uv = baked["uv"][baked["tri"][:48], 0]
    assert np.ptp(side_uv, axis=1).max() < .09


@pytest.mark.parametrize("row", [[0, 1, 1], [1, 0, 1], [1, 1, np.nan]])
def test_invalid_ring(row):
    with pytest.raises(ValueError):
        plate.solid([[0, 1, 1], row])


def test_mirrored_plates(tmp_path, monkeypatch):
    class Body:
        joints = ["leftUpperArm", "rightUpperArm"]

        def at(self, bone):
            return np.array([1 if bone.startswith("left") else -1, 0, 0])

    monkeypatch.setattr(plate.dg, "Body", lambda *args, **kwargs: Body())
    monkeypatch.setattr(plate.dg, "write", lambda out, pieces, *args, **kwargs: pieces)
    path = tmp_path / "pair.yaml"
    path.write_text(yaml.safe_dump(dict(palette=dict(iron=[80]*3), parts=dict(
        cap=dict(pair=True, bone="UpperArm", finish="iron", rings=[[0, 1, 1], [1, 1, 1]])))))
    left, right = plate.build(path, tmp_path / "pair.glb", "body")
    np.testing.assert_allclose(left["V"] * [-1, 1, 1], right["V"])
    np.testing.assert_array_equal(left["F"][:, ::-1], right["F"])
    for i, piece in enumerate((left, right)):
        assert np.all(piece["W"][:, i] == 1)
        assert np.all(piece["W"][:, 1-i] == 0)


def test_maul(tmp_path):
    path = Path(__file__).resolve().parents[1] / "project/samples/demo/dunstan/maul.yaml"
    out = tmp_path / "maul.glb"
    plate.build(path, out)
    g = Gltf.load(str(out))
    parts = g.doc["meshes"][0]["primitives"]
    assert len(parts) == len(yaml.safe_load(path.read_text())["parts"])
    for part in parts:
        pos = g.read_accessor(part["attributes"]["POSITION"])
        assert np.isfinite(pos).all()
        assert g.read_accessor(part["indices"]).max() < len(pos)
