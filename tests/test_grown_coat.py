# SPDX-License-Identifier: MPL-2.0
"""Clothes grown from the body instead of sculpted, and the check that finds what shows through or floats."""
import numpy as np

from lumina_compiler import drawn_garment as dg
from lumina_compiler import grown_coat as gc
from lumina_compiler import outfit_check as oc
from lumina_compiler.material_classifier import linear_to_srgb, palette, srgb_to_linear

from test_drawn_garment import FakeBody, tube


def open_tube(r=0.1, n=20, m=40):
    return tube([0, 1.0, 0], [0, 1.4, 0], r, n, m)


def test_a_lining_closes_the_cloth_along_its_edges():
    V, F = open_tube()
    assert len(gc.rims(F)) == 80 and len(gc.loops(F)) == 2
    W, G = gc.two_walls(V, F)
    assert len(gc.rims(G)) == 0
    r = np.hypot(W[len(V):, 0], W[len(V):, 2])
    assert np.allclose(np.abs(r - 0.1), gc.THICK, atol=5e-4)


def test_a_drawn_front_edge_runs_on_under_a_toggle():
    cam = {"size": 1.0, "cy": 1.0, "cz": 0.0}
    own = np.ones((dg.dh.RES, dg.dh.RES), bool)
    c = dg.dh.RES // 2
    gap = int(0.05 * dg.dh.RES)
    own[:, c - gap:c + gap] = False
    mid = own.shape[0] // 2
    own[mid - 12:mid + 12, c - gap:c + gap] = True            # the toggle, in the coat's colour
    left, right = gc.edges(own, cam, np.arange(0.8, 1.2, 0.01))
    assert np.allclose(left, -0.05, atol=0.006) and np.allclose(right, 0.05, atol=0.006)


def test_sleeves_end_straight_inside_their_cuffs():
    body = FakeBody()
    a, b = body.at("leftUpperArm"), body.at("leftHand")
    V, F = tube(a, a + (b - a) * 0.5, 0.05)
    ax = (b - a) / np.linalg.norm(b - a)
    ragged = V + np.where((V - a) @ ax > 0.27, 0.01 * np.sin(np.arange(len(V)) * 1.7), 0)[:, None] * ax
    out = gc.even_ends(ragged, body, F)
    t = (out - a) @ ax
    rim = np.unique(gc.rims(F))
    end = t[rim][t[rim] > 0.12]
    assert end.max() <= ((ragged[rim] - a) @ ax)[((ragged[rim] - a) @ ax) > 0.12].mean()


def test_a_shirt_is_kept_where_the_coat_leaves_it_open():
    V = np.c_[np.linspace(-0.2, 0.2, 81), np.zeros((81, 2))]
    cover = V[np.abs(V[:, 0]) > 0.06] + [0, 0, 0.008]
    up = np.tile([0, 0, 1.0], (len(V), 1))
    gone = dg.well_under(V, cover, up[:len(cover)])
    assert not gone[np.abs(V[:, 0]) < 0.065].any() and gone[np.abs(V[:, 0]) > 0.08].all()
    assert dg.well_under(V, V + [0, 0, 0.005], up).all() and not dg.well_under(V, V + [0, 0, 0.5], up).any()
    narrow = V[np.abs(V[:, 0]) > 0.025] + [0, 0, 0.008]       # a gap narrower than the reach of both edges is still a gap
    assert not dg.well_under(V, narrow, up[:len(narrow)])[np.abs(V[:, 0]) < 0.012].any()


def test_a_lining_that_stays_near_the_edges_is_still_sewn_on():
    V, F = open_tube(n=60)
    W, G = gc.two_walls(V, F, deep=0.05)
    assert len(gc.rims(G)) == 40 * 2 and np.abs(W[len(V):, 1] - 1.2).min() > 0.12     # open only where the lining stops


def test_what_shows_through_is_counted_and_what_floats_is_named():
    skin, coat = tube([0, 0.5, 0], [0, 1.5, 0], 0.10, 40, 60), tube([0, 0.5, 0], [0, 1.5, 0], 0.11, 40, 60)
    out = lambda V, F: (V, F if ((np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]) * (V[F].mean(1) * [1, 0, 1])).sum() > 0) else F[:, ::-1])
    skin, coat = out(*skin), out(*coat)
    assert oc.pokes([("skin", 0, *skin), ("coat", 3, *coat)], 1.8, res=400) == []
    bump = skin[0].copy()
    near = np.linalg.norm(bump - [0, 1.0, 0.1], axis=1) < 0.07
    bump[near, 2] += 0.02
    found = oc.pokes([("skin", 0, bump, skin[1]), ("coat", 3, *coat)], 1.8, res=400)
    assert found and found[0]["under"] == "skin" and abs(found[0]["at"] - 1.0) < 0.05
    peg = tube([-0.02, 1, 0.14], [0.02, 1, 0.14], 0.004)
    layers = [("coat", 3, *coat), ("coat_peg", 4, *peg)]
    assert oc.floats(layers, ["coat_peg"])[0]["part"] == "coat_peg"
    layers[1] = ("coat_peg", 4, peg[0] - [0, 0, 0.027], peg[1])
    assert oc.floats(layers, ["coat_peg"]) == []


def test_blonde_hair_has_honey_in_its_shade_not_red():
    import colorsys
    blonde = srgb_to_linear(np.array([0.75, 0.575, 0.367]))
    p = palette(blonde, "hair")
    for k in ("shadow_color", "terminator_color"):
        h = colorsys.rgb_to_hsv(*[float(x) for x in linear_to_srgb(np.array(p[k][:3]))])[0] * 360
        assert 20 < h < 45, (k, h)


def test_a_scarf_is_cut_only_where_it_leaves_the_collar():
    th = np.linspace(-2.4, 2.4, 60)                           # open in front
    collar = np.c_[0.07 * np.sin(th), np.zeros(60), -0.07 * np.cos(th)]
    scarf = np.array([[0.09, 0, 0], [0.06, 0, 0], [0, 0, -0.09], [0, 0, 0.12]])
    assert dg.outside_ring(scarf, collar, np.zeros(3)).tolist() == [True, False, True, False]
    assert not dg.outside_ring(scarf, collar[:0], np.zeros(3)).any()


def test_a_jacket_that_ends_above_the_belt_has_no_skirt(monkeypatch):
    import pytest
    class Whole(FakeBody):
        def at(self, bone):
            return np.array({"neck": (0, 1.45, 0), "chest": (0, 1.25, 0)}[bone], float) if bone in ("neck", "chest") else super().at(bone)

        def cloud(self, *a):
            return np.zeros((1, 3)), np.zeros((1, 3))

        def skin(self):
            return []
    body = Whole()
    monkeypatch.setattr(gc, "skirt", lambda *a, **k: pytest.fail("a short jacket was given a skirt"))
    monkeypatch.setattr(gc.dg, "shell", lambda *a, **k: open_tube(0.12))
    monkeypatch.setattr(gc, "edges", lambda own, cam, tall, *a: (np.full(len(tall), -0.02), np.full(len(tall), 0.02)))
    for name, value in (("even_rim", lambda V, F: V), ("cuff", lambda *a: None), ("even_ends", lambda V, *a: V), ("collar", lambda *a: None)):
        monkeypatch.setattr(gc, name, value)
    monkeypatch.setattr(gc.dg, "half_width", lambda *a: lambda y: np.full(np.shape(y), 0.1))
    V, F, inner, neck = gc.grow(body, np.zeros((0, 3)), np.ones((8, 8), bool), {}, waist=1.0, hem=1.1, room=0.01, flare=0.05, sleeve=0.2)
    assert len(V) == len(inner) == len(neck) and inner.any() and not neck.any()


def test_a_closed_skirt_hangs_on_where_the_ankles_stand_behind_the_hips():
    body = FakeBody()
    top, hem = 1.0, 0.1
    legs = [tube([x, top + 0.05, 0], [x, 0.05, -0.09], 0.06, 24, 60)[0] for x in (-0.09, 0.09)]
    bodice = tube([0, top - 0.05, 0], [0, top + 0.2, 0], 0.17, 40, 30)[0]
    V, F = gc.full_skirt(np.concatenate(legs), bodice, body, top, hem, 0.01, 0.10)
    assert np.isfinite(V).all() and len(gc.rims(F)) == 2 * 220
    wide = [np.hypot(V[np.abs(V[:, 1] - y) < 0.006, 0], V[np.abs(V[:, 1] - y) < 0.006, 2]).max() for y in (0.9, 0.5, 0.12)]
    assert wide[0] < wide[1] < wide[2] < 0.45


def test_a_wide_sleeve_belongs_to_its_arm_however_near_the_hip_it_hangs():
    body = FakeBody()
    t = np.array([-1.0, 0.05, 0.12, 0.4])
    W = np.zeros((4, len(body.joints)))
    W[:, body.joints.index("hips")] = 1
    got = gc.sleeve_weights(W, {"left": t, "right": np.full(4, -1.0)}, body)
    assert got[0, body.joints.index("hips")] == 1 and np.allclose(got.sum(1), 1)
    assert got[3, body.joints.index("hips")] == 0 and got[3, [body.joints.index("leftUpperArm"), body.joints.index("leftLowerArm")]].sum() == 1


def test_a_neck_ring_lies_on_the_shoulders_and_cuts_into_nothing():
    class Neck:
        def at(self, bone):
            return {"neck": np.array([0, 1.40, 0.0]), "leftUpperArm": np.array([0.15, 1.36, 0.0])}[bone]
    body = Neck()
    c, high = body.at("neck"), body.at("leftUpperArm")[1]
    x, z = [g.ravel() for g in np.meshgrid(np.linspace(-0.2, 0.2, 81), np.linspace(-0.2, 0.2, 81))]
    ground = lambda x, z: high + 0.03 - 0.5 * np.hypot(x, z) - 0.2 * z
    P = np.c_[x + c[0], ground(x, z), z + c[2]]
    V, F = gc.neck_ring(P, body, 0.07, 0.045)
    over = V[:, 1] - ground(V[:, 0] - c[0], V[:, 2] - c[2])
    assert over.min() > -0.002 and over.max() < 0.02           # it lies on the cloth, which gives a millimetre
    assert len(gc.rims(F)) == 0


def test_sand_coloured_cloth_has_no_skin_coloured_shade():
    from lumina_compiler.material_classifier import cloth_shades
    import colorsys
    hue = lambda c: 360 * colorsys.rgb_to_hsv(*linear_to_srgb(np.array(c[:3])))[0]
    sand = srgb_to_linear(np.array([201, 165, 102]) / 255.0)
    assert hue(palette(sand, "cloth")["shadow_color"]) < 25       # the way to blue led through red
    assert 30 < hue(cloth_shades(sand)["shadow_color"]) < 45
    teal = srgb_to_linear(np.array([23, 72, 67]) / 255.0)
    assert cloth_shades(teal) == palette(teal, "cloth")


def test_a_beret_goes_round_the_head_and_never_into_it():
    from lumina_compiler import hats
    th, ph = [g.ravel() for g in np.meshgrid(np.linspace(0, 2 * np.pi, 60), np.linspace(0, np.pi, 40))]
    skull = np.c_[0.09 * np.sin(ph) * np.sin(th), 1.55 + 0.11 * np.cos(ph), 0.10 * np.sin(ph) * np.cos(th)]
    V, F, c = hats.beret(skull, 0.38, 1.60)
    assert len(gc.rims(F)) == 0 and 0.34 < np.ptp(V[:, 0]) < 0.42
    inside = (V[:, 0] / 0.09) ** 2 + ((V[:, 1] - 1.55) / 0.11) ** 2 + (V[:, 2] / 0.10) ** 2 < 1
    assert not inside.any()


def test_a_tabards_sheet_shows_no_belly():
    body = FakeBody()
    y, x = [g.ravel() for g in np.meshgrid(np.linspace(0.4, 1.32, 93), np.linspace(-0.16, 0.16, 33))]
    chest = 0.10 + 0.03 * np.exp(-((y - 1.25) / 0.05) ** 2) + 0.012 * np.sin(y * 90) * (np.abs(x) < 0.08) - 0.03 * np.exp(-((y - 1.05) / 0.05) ** 2)
    P = np.r_[np.c_[x, y, chest], np.c_[x, y, -chest]]
    V, F = gc.sheet(P, body, 1, 1.30, 0.95, 0.45, 0.30, 0.02, 0.05)
    V = V.reshape(-1, 41, 3)
    trunk = V[(V[:, 0, 1] > 0.99) & (V[:, 0, 1] < 1.27), 20, 2]
    assert np.abs(np.diff(trunk, 2)).max() < 0.0015                # no ripple of the body under it
    assert (V[:, :, 2] > 0.10).all() and np.diff(V[V[:, 0, 1] < 0.93, 20, 2]).min() > -0.004


def test_sleeves_that_hang_level_with_the_belt_do_not_widen_the_skirt():
    body = FakeBody()
    a, b = body.at("leftUpperArm"), body.at("leftHand")
    top, room = float(b[1]) + 0.04, 0.016
    legs = [tube([x, top + 0.05, 0], [x, 0.05, 0], 0.06, 24, 60)[0] for x in (-0.09, 0.09)]
    waist = tube([0, top - 0.05, 0], [0, top + 0.2, 0], 0.17, 40, 30)[0]
    sleeve = tube(a, a + (b - a) * 1.05, 0.08)[0]
    plain = gc.full_skirt(np.concatenate(legs), waist, body, top, top - 0.3, room, 0.05)[0]
    sleeved = gc.full_skirt(np.concatenate(legs), np.concatenate([waist, sleeve, sleeve * [-1, 1, 1]]), body, top, top - 0.3, room, 0.05)[0]
    assert np.abs(sleeved[:, 0]).max() < np.abs(plain[:, 0]).max() + 0.02


def test_a_shirt_that_ends_at_the_hips_has_no_legs_to_straighten():
    V = np.random.default_rng(0).random((200, 3))
    np.testing.assert_array_equal(gc.hang(V, np.zeros((0, 3), int), np.ones(200, bool), 0.82, 0.70, 0.6), V)


def test_the_shade_is_a_tone_of_the_main_colour_and_not_of_the_mean():
    from lumina_compiler.material_classifier import material_entry
    tan, mean = np.array([222, 184, 112]) / 255.0, np.array([0.65, 0.21, 0.04])      # a tan jacket whose picture is half orange borders
    e = material_entry("jacket", "jacket", "cloth", {"extras": {"lumina_tone": [222, 184, 112]}}, mean, 0.3, 1.0)
    lit = srgb_to_linear(tan)
    seen = lit * np.array(e["shadow_color"][:3]) / np.array(e["shade_of"][:3])        # what the shader paints on the tan
    assert seen[0] > seen[1] > seen[2], "a darker tan, never green"
    assert "shade_of" not in material_entry("x", "x", "cloth", {}, mean, 0.3, 1.0)
