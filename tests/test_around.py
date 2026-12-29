# SPDX-License-Identifier: MPL-2.0
"""Any piece as a surface round a part of the body, cut to the outline it was drawn with."""
import numpy as np
import pytest

from lumina_compiler import around as ar
from lumina_compiler import drawn_hair as dh
from lumina_compiler import outfit
from lumina_compiler.schemas import ManifestError

CAM = {"size": 2.0, "cy": 1.0, "cz": 0.0, "chin": 1.5}


class Dummy:
    """A pillar 0.15 m thick with a wider chest, and arms held out."""
    joints = ["hips", "chest", "neck", "head", "leftUpperArm", "leftLowerArm", "leftHand", "rightUpperArm", "rightLowerArm", "rightHand"]
    where = {"hips": (0, 0.9, 0), "chest": (0, 1.2, 0), "neck": (0, 1.45, 0), "head": (0, 1.55, 0), "leftUpperArm": (0.2, 1.4, 0), "leftLowerArm": (0.4, 1.2, 0),
             "leftHand": (0.6, 1.0, 0), "rightUpperArm": (-0.2, 1.4, 0), "rightLowerArm": (-0.4, 1.2, 0), "rightHand": (-0.6, 1.0, 0)}

    def at(self, bone):
        return np.array(self.where[bone], float)


@pytest.fixture(autouse=True)
def no_arms(monkeypatch):
    monkeypatch.setattr(ar.dg, "off_arms", lambda P, body, room=0.1: np.ones(len(P), bool))


def pillar():
    y, a = np.meshgrid(np.arange(0.1, 1.5, 0.004), np.arange(0, 2 * np.pi, 0.02), indexing="ij")
    r = np.where((y > 1.1) & (y < 1.35), 0.20, 0.15)
    return np.c_[(r * np.sin(a)).ravel(), y.ravel(), (r * np.cos(a)).ravel()]


def box(x0, x1, y0, y1):
    m = np.zeros((dh.RES, dh.RES), bool)
    px = lambda x: int((x + 1) / 2 * dh.RES)
    row = lambda y: int((2 - y) / 2 * dh.RES)
    m[row(y1):row(y0), px(x0):px(x1)] = True
    return m


def test_a_cape_falls_from_the_widest_thing_above_it_and_is_open_in_front():
    r = ar.wrap(Dummy(), pillar(), "trunk", {"back": box(-0.3, 0.3, 0.4, 1.4)}, CAM, falls=True)
    V = r["V"][~r["lining"]]
    assert V[:, 1].min() == pytest.approx(0.4, abs=0.03) and V[:, 1].max() == pytest.approx(1.4, abs=0.03)
    low = V[np.abs(V[:, 1] - 0.6) < 0.02]
    middle = low[np.abs(low[:, 0]) < 0.03]
    assert (middle[:, 2] < 0).all() and -middle[:, 2].min() > 0.17       # well clear of the thinner pillar below the chest
    assert np.abs(low[:, 0]).max() == pytest.approx(0.3, abs=0.04)       # as wide as it is drawn


def test_a_plate_lies_close_and_a_closed_edge_gives_it_thickness():
    r = ar.wrap(Dummy(), pillar(), "trunk", {"front": box(-0.1, 0.1, 0.7, 0.9)}, CAM, room=0.01, thick=0.006)
    V, F = r["V"], r["F"]
    out = V[~r["lining"]]
    assert (out[:, 2] > 0).all() and np.hypot(out[:, 0], out[:, 2]).max() < 0.185
    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
    assert (np.unique(E, axis=0, return_counts=True)[1] == 2).all()      # no open edge anywhere


def test_the_front_decides_how_long_and_wide_the_back_is():
    front, back = box(-0.4, 0.4, 0.2, 1.4), box(-0.2, 0.2, 0.6, 1.3)
    m, img = ar.agree(front, back, np.where(back[..., None], 40, 230).astype(np.uint8).repeat(3, -1), CAM)
    a, b = np.nonzero(front), np.nonzero(m)
    for axis in (0, 1):
        assert abs(a[axis].min() - b[axis].min()) < 8 and abs(a[axis].max() - b[axis].max()) < 8
    assert (img[m].mean() < 60)                                          # the paint went with it


def recipe(tmp_path, piece):
    (tmp_path / "front.png").write_bytes(b"")
    f = tmp_path / "o.yaml"
    f.write_text("version: 1\ncharacter: c\nart: {front: front.png}\npieces:\n  - {name: cape, kind: piece, words: a cape, %s}\n" % piece)
    return str(f)


@pytest.mark.parametrize("piece, says", [("colour: '#222233'", "on"), ("on: trunk", "colour"), ("on: elbow, colour: '#222233'", "on"),
                                         ("on: trunk, colour: '#222233', moves: flies", "moves"), ("on: trunk, colour: '#222233', pair: true", "pair"),
                                         ("on: trunk, colour: '#222233', close: 0.8", "close"), ("on: leftKnee, colour: '#222233', art: {left: front.png}", "art is"),
                                         ("on: leftKnee, colour: '#222233', art: {front: gone.png}", "no file"), ("on: leftKnee, colour: '#222233', bare: 1", "bare"),
                                         ("on: leftKnee, colour: '#222233', views: [left]", "views")])
def test_what_a_piece_must_say(tmp_path, piece, says):
    with pytest.raises(ManifestError, match=says):
        outfit.load(recipe(tmp_path, piece))


def test_a_piece_is_accepted(tmp_path):
    m = outfit.load(recipe(tmp_path, "on: trunk, falls: true, colour: '#222233'"))
    assert m["pieces"][0]["falls"] is True


def test_a_small_plate_has_its_own_picture_and_a_close_view(tmp_path):
    m = outfit.load(recipe(tmp_path, "on: leftKnee, colour: '#222233', close: 0.7, art: {front: front.png}"))
    assert m["pieces"][0]["art"]["front"] == str(tmp_path / "front.png")
    mk = outfit.Maker.__new__(outfit.Maker)
    mk.body, mk.tall = Dummy(), 1.0
    elbow, forearm = mk.near({"on": "leftElbow", "close": 0.7}), mk.near({"on": "rightLowerArm", "close": 0.9})
    assert elbow["size"] == 0.7 and elbow["cy"] == pytest.approx(1.2) and forearm["cy"] == pytest.approx(1.1)
    asked = []
    mk.m, mk.lora, mk.guide = m, None, lambda *a: None
    mk.draw = lambda name, first, second, prompt, *_: asked.append((str(second), prompt))
    for side in ("front", "back"):
        mk.worn(m["pieces"][0], elbow, side)
    assert asked[0][0].endswith("front.png") and "leg at the RIGHT side" in asked[0][1] and "leg at the LEFT side" in asked[1][1]


def test_grey_steel_is_told_from_the_dummy_whatever_its_shade():
    mk = outfit.Maker.__new__(outfit.Maker)
    p = {"kind": "piece", "bare": True, "on": "leftKnee", "colour": np.array([111.0, 114, 118]), "trims": []}
    assert mk.suited(p) and not mk.suited({**p, "bare": False}) and not mk.suited({**p, "colour": np.array([40.0, 90, 40])})
    page = np.full((dh.RES, dh.RES, 3), 238.0)
    body = box(-0.3, 0.3, 0.2, 1.8)
    was = np.where(body[..., None], outfit.PINK * 0.9, page)
    mk.guide = lambda *a: was.astype(np.uint8)
    plate, img = box(-0.2, 0.1, 0.8, 1.2), was.copy()
    ramp = np.linspace(30, 245, plate.sum())                              # black hollows, the dummy's own old grey, white lights
    img[plate] = ramp[:, None]
    got = mk.apart(p, img.astype(np.uint8), CAM, "front")
    assert (got & plate).sum() > 0.97 * plate.sum() and (got & ~plate).sum() < 0.03 * plate.sum()
    mk.body, big, small = Dummy(), box(0.1, 0.3, 1.25, 1.7), box(0.36, 0.44, 1.16, 1.22)      # the elbow is at 0.4, 1.2
    assert (mk.inside_rim({**p, "on": "leftElbow"}, None, big | small, CAM, "front") == small).all()


def test_a_robe_is_closed_round_the_sides_and_drawn_in_where_it_is_drawn_narrow():
    wide, narrow = box(-0.3, 0.3, 0.9, 1.4), box(-0.17, 0.17, 0.4, 0.9)
    r = ar.wrap(Dummy(), pillar(), "trunk", {"front": wide | narrow, "back": wide | narrow}, CAM, falls=True, closed=True)
    V = r["V"][~r["lining"]]
    low = V[np.abs(V[:, 1] - 0.6) < 0.01]
    assert np.abs(low[:, 0]).max() < 0.20                                 # not as wide as the shoulders it falls from
    turns = np.sort(np.arctan2(low[:, 0], low[:, 2]))
    assert np.diff(turns).max() < 0.12                                    # cloth all the way round


def test_a_cap_is_closed_on_top_and_has_one_even_rim():
    from lumina_compiler import drawn_garment as dg

    class Dummy:
        joints = ["rightUpperArm"]

        def at(self, bone):
            return np.array([-0.18, 1.40, 0.0])
    rng = np.random.default_rng(1)
    q = rng.normal(size=(6000, 3))
    ball = np.array([-0.18, 1.40, 0.0]) + q / np.linalg.norm(q, axis=1, keepdims=True) * 0.07
    cam = {"size": 1.0, "cy": 1.35, "cz": 0.0, "chin": 0.0}
    yy, xx = np.mgrid[0:dh.RES, 0:dh.RES]
    masks = {}
    for i, side in enumerate(("front", "back", "right")):     # three drawings that do not quite agree
        c = dh.pixels(np.array([[-0.19, 1.42, 0.0]]), cam, dg.SIDES[side])[0]
        masks[side] = (np.hypot(xx - c[0], yy - c[1]) < (0.10 + 0.006 * i) * dh.RES) & (yy < c[1] + 0.05 * dh.RES)
    made = ar.cap(Dummy(), ball, "rightShoulder", masks, cam)
    V, _F = made["V"], made["F"]
    pole = np.array([-0.62, 0.78, 0.0]) / np.hypot(0.62, 0.78)
    top = (V - [-0.18, 1.40, 0.0]) @ pole
    assert (np.linalg.norm((V - [-0.18, 1.40, 0.0]) - top[:, None] * pole, axis=1) < 0.01).any()      # metal where a tube has a hole
    assert abs(made["edge"].min()) < 0.02 and made["edge"].max() > 0.08
    assert np.linalg.norm(V - [-0.18, 1.40, 0.0], axis=1).min() > 0.07                               # it clears what it lies on


def test_an_orange_edge_does_not_take_a_sand_coloured_jacket_with_it():
    img = np.full((60, 90, 3), 238, np.uint8)
    img[:, 20:70] = (201, 165, 102)                           # the cloth
    img[:, 20:28] = (239, 106, 30)                            # its edge
    got = outfit.trim_only(img, np.array([239.0, 106, 30]), np.array([201.0, 165, 102]))
    assert got[5:55, 21:27].all() and not got[:, 32:].any()


def test_an_outline_drawn_on_the_bare_body_keeps_its_size_over_thick_clothes_and_can_sit_further_round():
    y, a = np.meshgrid(np.arange(0.55, 1.55, 0.004), np.arange(0, 2 * np.pi, 0.05), indexing="ij")
    leg = lambda r: np.c_[(0.12 + r * np.sin(a)).ravel(), y.ravel(), (r * np.cos(a)).ravel()]
    class Legs(Dummy):
        where = dict(Dummy.where, leftUpperLeg=(0.12, 1.4, 0), leftLowerLeg=(0.12, 0.7, 0))
    kw = dict(room=0.01, nude=leg(0.08))
    outline = {"front": box(0.06, 0.20, 0.9, 1.2)}
    made = ar.wrap(Legs(), leg(0.13), "leftUpperLeg", outline, CAM, **kw)
    V, was = made["V"][~made["lining"]], made["was"][~made["lining"]]
    assert np.hypot(V[:, 0] - 0.12, V[:, 2]).min() > 0.13                # over the clothes
    assert np.hypot(was[:, 0] - 0.12, was[:, 2]).max() < 0.10            # and painted where it was drawn
    turned = ar.wrap(Legs(), leg(0.13), "leftUpperLeg", outline, CAM, outward=40, **kw)
    T = turned["V"][~turned["lining"]]
    angle = lambda P: np.degrees(np.median(np.arctan2(P[:, 0] - 0.12, P[:, 2])))
    assert angle(T) - angle(V) == pytest.approx(40, abs=8)


def test_plain_steel_beside_a_dull_green_rim_stays_steel():
    from lumina_compiler import drawn_garment as dg
    atlas = np.full((64, 64, 3), 118, np.uint8)
    atlas[30:32, 30:32] = 2                                              # a rivet in deep shadow
    uv = np.array([[0.05, 0.05], [0.95, 0.05], [0.95, 0.95], [0.05, 0.95]])
    baked = {"atlas": atlas, "uv": uv, "tri": np.array([[0, 1, 2], [0, 2, 3]]), "src": np.arange(4)}
    out = dg.rimmed(baked, np.full(4, 0.1), (53, 86, 47), own=(111, 114, 118))["atlas"]
    assert np.median(out[10:50, 10:50]) == pytest.approx(118, abs=3)
