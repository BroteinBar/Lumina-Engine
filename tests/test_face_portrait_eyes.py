# SPDX-License-Identifier: MPL-2.0
"""Which of the four ways of finding a drawn iris is believed."""
import numpy as np

from lumina_compiler import face_portrait as fp


def _eye(shape, at, r):
    y, x = np.mgrid[0:fp.RES, 0:fp.RES]
    disc = np.hypot(x - at[0], y - at[1]) < r
    if shape == "wedge":                                      # what stands between two glints
        disc &= np.abs((x - at[0]) - (y - at[1])) < r * 0.35
    return {"iris": disc, "white": ~disc, "open": disc}


def _read(monkeypatch, answers):
    F = np.zeros((68, 2))
    for e, cx in ((slice(36, 42), 350), (slice(42, 48), 650)):
        F[e] = np.array([[-48, 0], [-20, -20], [20, -20], [48, 0], [20, 20], [-20, 20]]) + [cx, 500]
    left = list(answers)
    monkeypatch.setattr(fp, "_find_eyes", lambda *a, **k: left.pop(0))
    return fp.read_eyes(np.zeros((fp.RES, fp.RES, 3)), F, np.array([200.0, 150.0, 110.0]))


def test_wedges_between_glints_give_way_to_two_round_irises(monkeypatch):
    wedges = [_eye("wedge", (350, 500), 24), _eye("wedge", (640, 500), 16)]
    discs = [_eye("disc", (350, 500), 30), _eye("disc", (650, 500), 31)]
    assert _read(monkeypatch, [[None, None], wedges, wedges, discs]) is discs


def test_the_first_way_that_finds_a_pair_is_kept(monkeypatch):
    first, last = ([_eye("disc", (350, 500), r), _eye("disc", (650, 500), r)] for r in (25, 30))
    assert _read(monkeypatch, [first, last, last, last]) is first


def test_an_uneven_pair_is_better_than_none(monkeypatch):
    uneven = [_eye("disc", (350, 500), 30), _eye("disc", (650, 500), 20)]
    assert _read(monkeypatch, [[None, None], uneven, [None, None], [None, None]]) is uneven
