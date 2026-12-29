# SPDX-License-Identifier: MPL-2.0
"""The parts of `draw-suit` that need no picture model."""
from pathlib import Path

import numpy as np
import pytest

from lumina_compiler import sculpted_suit as ss
from lumina_compiler.schemas import ManifestError

DUNSTAN = Path(__file__).resolve().parents[1] / "project/samples/demo/dunstan"


def turn(axis, deg):
    from lumina_compiler.motion_gen.solver import axis_angle
    return axis_angle(np.array(axis, float) / np.linalg.norm(axis), np.radians(deg))


def test_the_middle_of_a_figure_is_found_though_something_sticks_out_on_one_side():
    on = np.zeros((200, 200), bool)
    on[20:180, 70:111] = True                                 # the same on both sides of 90
    on[100:110, 111:140] = True                               # a hand on one side
    assert abs(ss.middle_of(on) - 90) <= 0.5


def test_a_flat_map_is_read_back_though_its_colours_are_off():
    plates = [{"flat": "pure red"}, {"flat": "pure blue"}]
    img = np.full((60, 90, 3), 236, np.uint8)
    img[10:50, 10:40], img[10:50, 42:80] = (225, 30, 35), (25, 20, 215)
    img[10:50, 40:42] = (10, 10, 10)                          # a line the model drew between them
    k = ss.fields_of(img, plates)
    assert k[30, 25] == 0 and k[30, 60] == 1 and k[2, 2] == 2
    assert set(np.unique(k[30, 12:78])) == {0, 1}


def test_a_limb_bends_like_a_hinge():
    rest = [np.array(p, float) for p in ((0, 0, 0), (0.3, 0, 0), (0.55, 0, 0))]
    flex = np.array([0, 0, 1.0])
    now = [rest[0], turn((0, 0, 1), -70) @ rest[1]]
    now.append(now[1] + turn((0, 0, 1), -70) @ turn((0, 1, 0), -40) @ (rest[2] - rest[1]))
    upper, lower = ss.as_bent(rest, now, flex)
    assert np.allclose(upper @ rest[1], now[1], atol=1e-6) and np.allclose(lower @ (rest[2] - rest[1]), now[2] - now[1], atol=1e-6)
    assert np.allclose(upper @ np.array([0, 1.0, 0]), turn((0, 0, 1), -70) @ np.array([0, 1.0, 0]), atol=1e-6)     # no roll that was not asked for


def test_a_limb_at_rest_is_not_turned():
    rest = [np.array(p, float) for p in ((0, 0, 0), (0.3, 0, 0), (0.55, 0, 0.0))]
    for t in ss.as_bent(rest, rest, np.array([0, 0, 1.0])):
        assert np.allclose(t, np.eye(3), atol=1e-6)


def test_a_cut_edge_is_turned_in():
    g = np.linspace(0, 1, 9)
    V = np.array([(x, y, 0.0) for y in g for x in g])
    F = np.array([t for r in range(8) for c in range(8) for a in [r * 9 + c] for t in ((a, a + 1, a + 10), (a, a + 10, a + 9))])
    W, G, n = ss.turned_in(V, F, 0.01)
    assert n == len(V) and len(W) == n + 32 and len(G) == len(F) + 64
    assert np.isfinite(W).all() and (W[n:, 2] < 0).all()      # behind the plate, never in front of it


def test_the_tracked_recipe_loads_and_mistakes_are_named(tmp_path):
    m = ss.load(str(DUNSTAN / "suit.yaml"))
    assert len(m["plates"]) == 13
    text = (DUNSTAN / "suit.yaml").read_text().replace("art/", str(DUNSTAN / "art") + "/")
    for a, b, said in (("flat: pure blue", "flat: pure red", "own flat colour"), ("half: right", "half: both", "half"), ("height: 1.97", "tall: 1.97", "tall")):
        (tmp_path / "s.yaml").write_text(text.replace(a, b))
        with pytest.raises(ManifestError, match=said):
            ss.load(str(tmp_path / "s.yaml"))


def test_a_padded_coat_fills_the_breastplate_and_is_closed():
    class Body:
        joints = ["hips", "chest", "upperChest", "neck"]
        at = staticmethod(lambda b: np.array([0, {"hips": 1.0, "neck": 1.6}[b], 0.0]))
    a, y = [g.ravel() for g in np.meshgrid(np.linspace(0, 2 * np.pi, 80, endpoint=False), np.linspace(0, 1, 40))]

    def barrel(lo, hi, bone):
        gap = ~((np.abs(np.sin(a)) > 0.95) & (y > 0.6) & (bone == 2))                       # armholes
        W = np.zeros((gap.sum(), 4))
        W[:, bone] = 1
        return {"V": np.c_[0.25 * np.sin(a), lo + (hi - lo) * y, 0.2 * np.cos(a)][gap], "W": W}
    q = ss.padding([barrel(1.2, 1.6, 2), barrel(1.05, 1.22, 0)], Body(), [36, 52, 34])
    V, F, W = q["V"], q["F"], q["W"]
    body = V[(V[:, 1] > 1.1) & (V[:, 1] < 1.5)]
    r = np.hypot(body[:, 0] / 0.25, body[:, 2] / 0.2)
    assert 0.75 < r.min() and r.max() < 0.95                                                # just inside the steel all round, across the armholes as well
    _, one = np.unique(V.round(6), axis=0, return_inverse=True)
    T = one.ravel()[F]
    e = np.sort(np.r_[T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]], 1)
    _, times = np.unique(e[e[:, 0] != e[:, 1]], axis=0, return_counts=True)
    assert (times == 1).sum() == 64                                                         # open only at the throat
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    side = np.abs(n[:, 1]) < 0.3 * np.linalg.norm(n, axis=1)
    assert ((n * (V[F].mean(1) * [1, 0, 1])).sum(1)[side] > 0).all()                        # faces outward
    assert W[V[:, 1] > 1.4][:, 2].min() == 1 and W[V[:, 1] < 1.1][:, 0].min() == 1 and np.allclose(W.sum(1), 1)


def test_girth_is_the_suits_not_the_bodys():
    from lumina_compiler.girth import around
    a = np.linspace(0, 2 * np.pi, 400)
    P = np.concatenate([np.c_[0.25 * np.sin(a), np.full(400, y), 0.05 + 0.2 * np.cos(a)] for y in np.linspace(1.05, 1.4, 20)])
    g = around(P, np.array([0, 1.4, 0.0]), np.array([0, 1.0, 0.0]))
    assert g["side"] == pytest.approx(0.25, abs=0.01) and g["front"] == pytest.approx(0.25, abs=0.01) and g["back"] == pytest.approx(0.15, abs=0.01)


def test_cloth_is_drawn_in_under_a_shoulder_guard_and_nowhere_else():
    class Body:
        at = staticmethod(lambda b: np.array([0.2 if b.startswith("left") else -0.2, 1.5, 0.0]))
    V = np.array([[0.2, 1.58, 0.0], [0.2, 1.3, 0.0], [0.0, 1.0, 0.0], [-0.28, 1.5, 0.0]])
    out = ss.under_the_guards(V, Body())
    assert out[0, 1] == pytest.approx(1.564, abs=1e-3) and out[3, 0] == pytest.approx(-0.264, abs=1e-3)
    assert np.allclose(out[1:3], V[1:3])


def test_arming_clothes_end_where_the_padded_coat_begins():
    class Body:
        joints = ["hips", "chest", "leftUpperArm"]
    W = np.array([[0, 1, 0], [0, .9, .1], [0, .8, .2], [0, .2, .8], [0, 0, 1.0]])
    q = {"V": np.zeros((5, 3)), "W": W, "F": np.array([[0, 1, 2], [1, 2, 3], [2, 3, 4]]), "baked": {"tri": np.array([[5, 6, 7], [6, 7, 8], [7, 8, 9]])}}
    got = ss.off_the_trunk(q, Body())
    assert got["F"].tolist() == [[1, 2, 3], [2, 3, 4]] and got["baked"]["tri"].tolist() == [[6, 7, 8], [7, 8, 9]]
    assert ss.off_the_trunk(dict(q, baked=None), Body())["baked"] is None


def test_no_arming_cloth_about_a_shoulder_under_a_guard():
    class Body:
        joints = ["chest", "leftUpperArm"]

        def at(self, bone):
            return np.array([0.2 if bone.startswith("left") else -0.2, 1.5, 0])
    V = np.array([[.30, 1.5, 0], [.25, 1.6, 0], [.28, 1.45, .1], [.4, 1.32, 0], [.42, 1.4, 0], [.4, 1.3, .05], [-.3, 1.5, 0], [-.25, 1.6, 0], [-.28, 1.45, .1]])
    q = {"V": V, "W": np.zeros((9, 2)), "F": np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]]), "baked": None}
    assert ss.off_the_shoulders(q, Body())["F"].tolist() == [[3, 4, 5]]      # the arm keeps its cloth


def test_a_grainy_page_is_made_plain_and_the_white_cloth_stays():
    rng = np.random.default_rng(1)
    img = (244 + rng.integers(-9, 10, (120, 80, 3))).astype(np.uint8)
    img[30:90, 25:55] = (40, 60, 120)
    img[45:75, 32:48] = 240                                   # white cloth inside the figure
    img[50, 40] = 226
    got = ss.plain_page(img)
    assert np.ptp(got[:25].reshape(-1, 3), axis=0).max() == 0 and (got[45:75, 32:48] == img[45:75, 32:48]).all()
