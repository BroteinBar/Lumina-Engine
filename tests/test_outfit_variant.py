# SPDX-License-Identifier: MPL-2.0
"""A finished outfit in other colours."""
import numpy as np
import pytest

from lumina_compiler import outfit_variant as ov
from lumina_compiler.schemas import ManifestError

RED, LINING = np.array([172.0, 34, 30]), np.array([90.0, 18, 20])


def test_a_dark_fold_of_the_outside_is_not_lining():
    rgb = np.stack([RED, RED * 0.55, LINING, LINING * 0.95])[None]
    assert ov._lining(rgb, np.ones((1, 4), bool), RED, LINING)[0].tolist() == [False, False, True, True]


def test_new_colour_keeps_the_folds():
    out = ov.retone(np.stack([RED * 0.5, RED, RED * 1.2])[None], RED, np.array([38.0, 38, 44]), 1.0)[0].sum(1)
    assert out[0] < out[1] < out[2] and abs(out[1] - 120) < 1


def test_an_edge_is_cut_on_its_line():
    P = np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
    F = np.array([[0, 1, 2], [1, 3, 2]])
    V, _, T, _ = ov.cut_along(P, np.tile([0.0, 0, 1], (4, 1)), F, P[:, 1] - 0.25, np.arange(4))
    assert abs(V[np.unique(T)][:, 1].min() - 0.25) < 1e-9
    size = np.linalg.norm(np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]), axis=1).sum() / 2
    assert abs(size - 0.75) < 1e-9


def test_the_recipe_is_checked(tmp_path):
    f = tmp_path / "o.yaml"
    (tmp_path / "a.glb").write_bytes(b"")
    for text in ("version: 1\npieces: {}\n", "outfit: a.glb\npieces: {coat: {hue: 3}}\n", "outfit: a.glb\npieces: {coat: {lining: '#112233'}}\n",
                 "outfit: a.glb\npieces: {coat: {colour: black}}\n", "outfit: none.glb\npieces: {}\n"):
        f.write_text(text)
        with pytest.raises(ManifestError):
            ov.load(str(f))
