# SPDX-License-Identifier: MPL-2.0
"""Cloth that is wound and tied, and pieces that begin and end where the recipe says."""
import numpy as np
import pytest

from lumina_compiler import drawn_garment as dg
from lumina_compiler import grown_coat as gc
from lumina_compiler import tied
from lumina_compiler.schemas import ManifestError

from test_drawn_garment import FakeBody, tube


def test_a_cut_runs_straight_through_the_triangles():
    V, F = tube([0, 0, 0], [0, 1.0, 0], 0.1, 14, 9)
    W, G, y = tied.clip(V, F, V[:, 1] - 0.333, V[:, 1])
    assert np.allclose(W[np.unique(gc.rims(G)), 1].min(), 0.333, atol=1e-9) and np.allclose(W[:, 1], y)
    area = lambda P, T: np.linalg.norm(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]), axis=1).sum()
    assert area(W, G) == pytest.approx(area(V, F) * 0.667, rel=1e-6)


@pytest.mark.parametrize("reach", [(0.2, 1.0), (-0.1, 0.8), (0.0, 0.5)])
def test_a_sculpted_cuff_is_as_long_as_the_recipe_says(reach):
    body = FakeBody()
    line = tied.arm_line(body, "left")
    fore = line[2] - line[1]
    V, F = tube(line[1] - fore * 0.05, line[1] + fore * 0.9, 0.05, 24, 30)
    W, G = tied.to_reach(V, F, body, "left", reach)
    t = (W - line[1]) @ fore / (fore @ fore)
    assert t.min() == pytest.approx(reach[0], abs=0.01) and t.max() == pytest.approx(reach[1], abs=0.01)


def test_a_cuff_over_the_hand_must_be_grown():
    with pytest.raises(ManifestError, match="grown"):
        tied.to_reach(np.zeros((3, 3)), np.array([[0, 1, 2]]), FakeBody(), "left", (0.2, 2.0))


@pytest.mark.parametrize("bad", [[0.5], [1.0, 0.2], ["a", 1], [0, 3.0]])
def test_a_wrong_reach_is_named(bad):
    with pytest.raises(ManifestError, match="elbow"):
        tied.reach_of({"reach": bad}, "piece")


def test_a_sash_has_a_knot_on_the_side_asked_and_tails_that_hang():
    ring = np.full(96, 0.14)
    for side, sign in (("left", 1), ("right", -1)):
        s = tied.sash(ring, np.array([0, 1.0, 0]), 1.0, 0.07, (158, 28, 28), side=side, tails=0.4)
        hang = s["tail"] >= 0
        assert np.sign(s["V"][hang][:, 0].mean()) == sign
        assert 0.36 < 1.0 - s["V"][hang][:, 1].min() < 0.47
        W = tied.hold(s, ["hips", "head"])
        assert np.allclose(W.sum(1), 1) and W[~hang, 0].min() == 1 and W[hang, 0].max() == 0
        assert len(s["nodes"]) == 10 and s["nodes"][0]["parent"] == "hips"
        assert s["F"].max() < len(s["V"])


def test_a_vest_ends_where_the_drawing_shows_the_shoulder():
    V, F = tube([-0.3, 1.0, 0], [0.3, 1.0, 0], 0.08, 40, 61)
    cam = {"size": 1.0, "cy": 1.0, "cz": 0.0, "chin": 0.0}
    cloth = np.zeros((dg.dh.RES, dg.dh.RES), bool)
    c = dg.dh.RES // 2
    cloth[:, c - int(0.24 * dg.dh.RES):c + int(0.24 * dg.dh.RES)] = True
    W, G, _ = tied.cut_to(V, F, [(cloth, cam, 0), (cloth, cam, 180)])
    assert np.abs(W[:, 0]).max() == pytest.approx(0.24, abs=0.012)
    nothing = np.zeros_like(cloth)                            # a drawing of something else cuts nothing away
    assert len(tied.cut_to(V, F, [(nothing, cam, 0), (nothing, cam, 180)])[1]) >= 0.6 * len(F)


def test_baggy_legs_are_wide_at_the_knee_and_gathered_at_the_hem():
    body = FakeBody()
    for side, x in (("left", 0.1), ("right", -0.1)):          # this test's own body has shins
        body.rest[side + "LowerLeg"], body.rest[side + "Foot"] = np.array([x, 0.5, 0.0]), np.array([x, 0.1, 0.0])
    hip, foot = body.at("leftUpperLeg"), body.at("leftFoot")
    V, F = tube([hip[0], foot[1] + 0.1, hip[2]], [hip[0], hip[1] - 0.05, hip[2]], 0.07, 40, 40)
    W = gc.baggy(V, F, body, 0.03, float(V[:, 1].min()))
    grown = np.hypot(W[:, 0] - V[:, 0], W[:, 2] - V[:, 2])
    y = (V[:, 1] - V[:, 1].min()) / np.ptp(V[:, 1])
    assert grown[y < 0.01].max() < 0.004 and grown[(y > 0.1) & (y < 0.4)].max() > 0.02 and grown[y > 0.97].max() < 0.006


def test_white_cloth_on_a_pale_page_is_seen():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1024, 1024), (236, 236, 236))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([400, 200, 620, 800], 40, fill=(244, 240, 234), outline=(30, 26, 26), width=6)
    img = np.asarray(im)
    assert dg.pale(img) and dg.enclosed(img)[500, 510] and not dg.enclosed(img)[500, 200]
    dark = im.copy()
    ImageDraw.Draw(dark).rounded_rectangle([400, 200, 620, 800], 40, fill=(60, 40, 40))
    assert not dg.pale(np.asarray(dark))


def test_calm_paint_keeps_its_colour():
    rng = np.random.default_rng(0)
    img = np.clip(100 + rng.normal(0, 25, (200, 200, 1)) + np.zeros((1, 1, 3)), 0, 255).astype(np.uint8)
    own = np.ones((200, 200), bool)
    out = dg.calm(img, own, 0.4)
    assert out.std() < 0.6 * img.std() and abs(out.mean() - img.mean()) < 2


def test_both_sides_of_a_boot_come_from_its_one_drawing():
    from PIL import Image, ImageDraw
    V, F = tube([0, 0.0, 0], [0, 0.35, 0], 0.05, 20, 40)
    V[V[:, 1] < 0.08, 2] *= np.where(V[V[:, 1] < 0.08, 2] > 0, 3.0, 1.0)                  # a toe, ahead
    im = Image.new("RGB", (1024, 1024), (236, 236, 236))
    ImageDraw.Draw(im).polygon([(520, 150), (760, 150), (760, 860), (230, 860), (230, 700), (520, 640)], fill=(60, 40, 30))
    ImageDraw.Draw(im).rectangle([230, 760, 330, 860], fill=(190, 150, 90))                # its toe cap
    got = dg.profile(np.asarray(im), V, F, dg.frame(V))
    assert set(got) == {"left", "right"} and max(g["miss"] for g in got.values()) < 0.12
    for side, end in (("left", 0), ("right", -1)):                                        # the cap is at the toe from either side
        ys, xs = np.nonzero(got[side]["ok"])
        x = np.sort(xs)[len(xs) // 60 if end == 0 else -len(xs) // 60]
        y = int(np.percentile(ys[np.abs(xs - x) < 4], 60))
        assert got[side]["img"][y, x, 0] > 130
