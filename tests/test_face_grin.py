# SPDX-License-Identifier: MPL-2.0
"""A grin through clenched teeth: the lips part and the two rows of teeth still meet."""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compiler"))
from lumina_compiler.face_parts import bared_grin, painted_white, split_sides  # noqa: E402


def _mouth():
    """Two rows of teeth, each two edges high, and a lip above and below: joy pulls all of it apart."""
    x = np.linspace(-0.03, 0.03, 13)
    rows = [(0.010, 0.006), (0.002, 0.006), (0.001, -0.009), (-0.007, -0.009), (0.012, 0.006), (-0.009, -0.009)]     # height, how joy moves it
    pos = np.concatenate([np.stack([x, 0 * x + y, 0 * x], 1) for y, _ in rows])
    joy = np.concatenate([np.stack([0.3 * x, 0 * x + d, 0 * x], 1) for _, d in rows])
    white = np.repeat([True, True, True, True, False, False], len(x))
    p = SimpleNamespace(attrs={"POSITION": pos}, targets=[{"POSITION": joy}, {"POSITION": 0.1 * joy}])
    return p, white, len(x)


def test_teeth_meet_and_lips_part():
    p, white, n = _mouth()
    names = ["F_Fcl_MTH_Joy", "F_Fcl_MTH_Fun"]
    assert bared_grin([p], names, [white])
    assert names[-1] == "F_Fcl_MTH_Grin" and len(p.targets) == 3
    y = (p.attrs["POSITION"] + p.targets[2]["POSITION"])[:, 1].reshape(-1, n)
    assert np.all(y[1] <= y[2] + 1e-6)                        # the biting edges meet or overlap a little
    assert np.all(y[4] - y[5] > 0.025)                        # while the lips are wide apart
    assert y[4][0] > y[4][n // 2] + 0.003                     # and the corners are up


def test_other_heads_are_left_alone():
    p, white, _ = _mouth()
    names = ["A", "B"]
    assert not bared_grin([p], names, [white]) and names == ["A", "B"] and len(p.targets) == 2


def test_it_also_splits_into_sides():
    p, white, _ = _mouth()
    names = ["F_Fcl_MTH_Joy", "F_Fcl_MTH_Fun"]
    bared_grin([p], names, [white])
    split_sides([p], names)
    assert "F_Fcl_MTH_Grin_L" in names and len(names) == len(p.targets)


def test_white_paint():
    pic = np.zeros((4, 4, 3)); pic[:, 2:] = 240
    assert list(painted_white(np.array([[0.1, 0.5], [0.9, 0.5]]), pic)) == [False, True]


def test_a_stare_keeps_the_iris_large():
    from lumina_compiler.face_parts import wide_stare
    a = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    ring = np.stack([0.016 * np.cos(a), 0.016 * np.sin(a), 0 * a], 1)
    eyes = np.concatenate([ring + [0.04, 0, 0], ring - [0.04, 0, 0]])
    small = np.concatenate([-0.18 * ring, -0.18 * ring])      # what surprise does to an iris
    lid = np.stack([np.linspace(0.02, 0.06, 10), np.full(10, 0.02), np.zeros(10)], 1)
    iris = SimpleNamespace(attrs={"POSITION": eyes}, targets=[{"POSITION": small}])
    lids = SimpleNamespace(attrs={"POSITION": lid}, targets=[{"POSITION": np.tile([0, 0.003, 0], (10, 1))}])
    names = ["F_Fcl_EYE_Surprised"]
    assert wide_stare([iris, lids], names) and names[-1] == "F_Fcl_EYE_Stare"
    now = eyes + iris.targets[1]["POSITION"]
    left = now[:16]
    assert np.ptp(left[:, 0]) > 0.032 and left[:, 1].mean() < -0.001      # larger than at rest, and lower
    assert np.allclose(lids.targets[1]["POSITION"], lids.targets[0]["POSITION"])      # the lids open as they did
