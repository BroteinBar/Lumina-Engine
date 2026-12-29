# SPDX-License-Identifier: MPL-2.0
"""Clothes and skin of a cast made in a row: borders painted as drawn, skirts under long sleeves, bare shins."""
from types import SimpleNamespace

import numpy as np

from lumina_compiler import bare_skin
from lumina_compiler import drawn_garment as dg
from lumina_compiler import drawn_hair as dh
from lumina_compiler.outfit import Maker, to_guide, zoomed_out

CAM = {"size": 1.40, "cy": 1.06, "cz": 0.0, "chin": 0.0}


def row(y):
    return int((CAM["cy"] + CAM["size"] / 2 - y) / CAM["size"] * dh.RES)


def robe(low, page=236):
    """A cream robe with a red border, drawn down to `low` metres on a light page."""
    im = np.full((dh.RES, dh.RES, 3), page, np.uint8)
    c, w = dh.RES // 2, dh.RES // 8
    im[row(1.4):row(low), c - w:c + w] = (232, 216, 192)
    im[row(low + 0.06):row(low), c - w:c + w] = (156, 42, 38)
    for a, b in ((row(1.4), row(1.4) + 4), (row(low) - 4, row(low))):
        im[a:b, c - w:c + w] = 30
    im[row(1.4):row(low), c - w:c - w + 4] = im[row(1.4):row(low), c + w - 4:c + w] = 30
    return im


def maker():
    m = Maker.__new__(Maker)
    m.body, m.notes = SimpleNamespace(at=lambda j: np.array([0, 0.95, 0])), {}
    return m


def test_a_painted_border_ends_up_at_the_hem():
    piece = {"name": "robe", "hem": 0.42, "trim_width": 0, "colour": np.array([232.0, 216, 192]), "trims": [np.array([156.0, 42, 38])]}
    m, im = maker(), robe(0.55)
    got, own, _ = m.to_hem(piece, {"front": im}, {"front": im}, CAM)["front"]
    c = dh.RES // 2
    red = np.nonzero((got[:, c, 0].astype(int) - got[:, c, 1] > 80))[0]
    assert abs(red.max() - row(0.42)) < 12
    assert own[red, c].mean() > 0.9                            # the border counts as the robe,
    assert not own[row(0.42) + 6:].any()                       # the page below it does not,
    assert not own[:, : dh.RES // 4].any()                     # nor the page beside it, near as its colour is


def test_a_hem_below_the_drawing_gets_a_taller_page():
    """Drawn down to 0.45 m on a page that ends at 0.36 m, worn down to 0.20: the border is still there, at 0.20."""
    piece = {"name": "robe", "hem": 0.20, "trim_width": 0, "colour": np.array([232.0, 216, 192]), "trims": [np.array([156.0, 42, 38])]}
    im = robe(0.45)
    got, own, cam = maker().to_hem(piece, {"front": im}, {"front": im}, CAM)["front"]
    c = dh.RES // 2
    red = np.nonzero(got[:, c, 0].astype(int) - got[:, c, 1] > 80)[0]
    low = cam["cy"] + cam["size"] * (0.5 - red.max() / dh.RES)
    assert abs(low - 0.20) < 0.02
    assert own[red, c].mean() > 0.9


def test_stockings_painted_on_a_base_become_skin():
    a = np.full((512, 512, 4), 255, np.uint8)
    a[..., :3] = (180, 110, 70)
    a[400:, :100, :3] = (40, 26, 18)
    out = bare_skin.without_socks(a)
    assert np.abs(out[..., :3].astype(int) - (180, 110, 70)).max() < 4
    assert (bare_skin.without_socks(out) == out).all()


def drawing(cloth, lit, gap=False):
    im = np.full((dh.RES, dh.RES, 3), 238, np.uint8)
    a, b = dh.RES // 4, 3 * dh.RES // 4
    im[a:b, a:b] = 30
    im[a + 4:b - 4, a + 4:b - 4] = cloth
    im[a + 40:b - 40, a + 40:a + 40 + dh.RES // 8] = lit       # a fold in the light
    if gap:
        im[a + 60:b - 60, b - 200:b - 60] = 238
    return im


def test_lit_folds_of_cream_cloth_are_cloth():
    cream = drawing((230, 207, 180), (236, 226, 210))
    on = dg.enclosed(cream)
    _, drawn, miss = dg.line_up(cream, on)
    assert dg.pale(cream) and miss < 0.02
    assert not dg.pale(drawing((60, 50, 90), (120, 110, 150), gap=True))      # a gap in dark cloth stays a gap


def test_a_figure_drawn_whole_is_not_taken_for_one_cut_at_the_knees():
    page = np.full((dh.RES, dh.RES, 3), 238, np.uint8)
    n, c = dh.RES, dh.RES // 2
    floor = (CAM["cy"] + CAM["size"] / 2) / CAM["size"] * n    # rows from the top of the page to the soles
    guide, small = page.copy(), page.copy()
    guide[40:, c - 80:c + 80] = 60
    k = 0.7
    small[30:30 + int(k * (floor - 40)), c - int(80 * k):c + int(80 * k)] = 60
    hip = 700
    small[30 + int(k * (hip - 40))] = 200                      # a mark on the drawing, at the hips
    assert zoomed_out(small, guide) and not zoomed_out(guide, guide)
    back = to_guide(small, guide, CAM)
    mark = np.nonzero(back[:, c, 0] > 120)[0]
    mark = mark[mark > 60]
    assert abs(mark.mean() - hip) < 4
    assert not zoomed_out(back, guide)


def test_a_neck_that_rises_out_of_a_collar_is_seen():
    from lumina_compiler.part_swap import _above_collar
    neck = np.array([0, 1.5, 0])
    a = np.linspace(0, 2 * np.pi, 60)
    ring = lambda r, y: np.c_[r * np.sin(a), np.full(60, y), r * np.cos(a)]
    collar = np.concatenate([ring(0.07, y) for y in np.linspace(1.44, 1.55, 8)])
    collar[:, 1] -= 0.04 * (collar[:, 2] > 0.05) * (collar[:, 1] > 1.52)      # lower at the throat
    assert _above_collar(ring(0.055, 1.57), collar, neck).all()
    assert not _above_collar(ring(0.055, 1.47), collar, neck).any()
    at = _above_collar(ring(0.055, 1.53), collar, neck)
    assert at[0] and not at[30]                                # the throat is bare where the nape is covered


def test_a_mannequin_handed_back_undressed_is_noticed():
    m = Maker.__new__(Maker)
    m.body = SimpleNamespace(at=lambda j: np.array([0, {"neck": 1.5, "hips": 0.95}[j], 0]))
    page = np.full((dh.RES, dh.RES, 3), 238, np.uint8)
    c = dh.RES // 2
    guide = page.copy()
    guide[row(1.6):, c - 200:c + 200] = (150, 151, 160)
    same = guide.copy()
    same[:, c - 40:c - 30] = 90                                # folds and lines on it, and still the mannequin
    coat = guide.copy()
    coat[row(1.5):row(0.96), c - 210:c + 210] = (74, 52, 40)
    p = {"name": "jacket", "kind": "coat", "hem": 0.96, "colour": np.array([74.0, 52, 40])}
    assert m.undressed(p, CAM, same, guide) and not m.undressed(p, CAM, coat, guide)
    assert not m.undressed({**p, "colour": np.array([140.0, 140, 150])}, CAM, same, guide)      # grey cloth cannot be told from it


def test_no_hero_s_own_colours_are_in_the_suit_s_words():
    """Every armoured hero came back with green rims: the first knight's, written into the command."""
    import inspect
    from lumina_compiler import sculpted_suit
    for f in (sculpted_suit.near_side, sculpted_suit.paint_apart):
        assert "green" not in inspect.getsource(f)
    assert not any("green" in words or "quilted" in words for _, _, words, _ in sculpted_suit.APART.values())


def test_a_belt_under_a_coat_throws_no_shadow_on_it():
    m = Maker.__new__(Maker)
    ring = np.array([[0.1, 1.0, 0], [-0.1, 1.0, 0], [0, 1.0, 0.1]])
    m.done = {"coat": (ring * [1.05, 1, 1.05], None), "belt": (ring, None)}
    belt, coat = {"name": "belt", "kind": "band"}, {"name": "coat", "kind": "coat"}
    m.m = {"pieces": [belt, coat]}
    assert m.contact("coat") is None
    m.m = {"pieces": [coat, belt]}
    assert m.contact("coat").min() < 0.9


def test_a_side_drawing_may_look_either_way():
    """Laid on as it was, a knight who looks right had his breastplate painted on his back."""
    from lumina_compiler.sculpted_suit import faces_right
    on = np.zeros((1000, 600), bool)
    on[20:975, 260:340] = True
    on[970:1000, 250:420] = True                               # toes to the right
    assert faces_right(on) and not faces_right(on[:, ::-1])


def test_a_shoulder_guard_comes_half_the_way_down_with_the_arm():
    """The check used to leave it where it is with the arms held out, standing off like a wing."""
    from scipy.spatial.transform import Rotation as R
    body = dg.Body.__new__(dg.Body)
    body.joints, body.names, body.world = ["leftUpperArm"], ["arm", "guard"], [np.eye(4), np.eye(4)]
    body.world[1][:3, 3] = (0.2, 1.5, 0)
    turn = R.from_euler("z", -60, degrees=True)
    body.D = np.eye(4)[None].copy()
    body.D[0, :3, :3] = turn.as_matrix()
    rig = {"humanoid_bones": {"LeftUpperArm": "arm"},
           "node_constraints": [{"bone": "guard", "source": "arm", "type": "rotation", "weight": 0.5, "fitted": [0, 0, 0, 1]}]}
    body.b = SimpleNamespace(rig=rig)
    M = body.guards(60.0)[1]
    assert np.allclose(M[:3, :3], R.from_euler("z", -30, degrees=True).as_matrix())
    assert np.allclose(M[:3, :3] @ body.world[1][:3, 3] + M[:3, 3], body.world[1][:3, 3])      # it turns about its own hinge
    rig["node_constraints"][0].update(type="swing", weight=0.65, fitted=list(turn.as_quat()))
    assert np.allclose(body.guards(60.0)[1][:3, :3], R.from_euler("z", -39, degrees=True).as_matrix())      # in the pose it was fitted in it sits as fitted


def test_shaded_trousers_are_no_part_of_a_brown_jacket():
    jacket = {"name": "jacket", "kind": "coat", "colour": np.array([74.0, 52, 40]), "trims": []}
    legs = {"name": "trousers", "kind": "fitted", "colour": np.array([121.0, 115, 106]), "trims": []}
    m = maker()
    m.m = {"pieces": [legs, jacket]}
    im = np.full((dh.RES, dh.RES, 3), 238, np.uint8)
    im[200:500, 300:700], im[500:800, 300:700] = (74, 52, 40), (100, 94, 86)
    own = m.own(jacket, im)
    assert own[220:480, 320:680].all() and not own[520:780, 320:680].any()


def test_grey_trousers_are_drawn_on_the_pink_dummy():
    legs = {"kind": "fitted", "shell": True, "colour": np.array([121.0, 115, 106])}
    assert Maker.suited(legs)
    assert not Maker.suited({**legs, "colour": np.array([40.0, 40, 45])}) and not Maker.suited({**legs, "colour": np.array([92.0, 64, 50])})
    assert not Maker.suited({**legs, "colour": None})


def test_a_check_with_legs_apart_keeps_the_feet_flat_on_the_floor():
    from lumina_compiler.drawn_garment import Body
    b = Body.__new__(Body)
    b.joints = ["hips", "leftUpperLeg", "leftFoot", "rightUpperLeg", "rightFoot"]
    b.bones = {k: i for i, k in enumerate(b.joints)}
    b.rest = {"hips": np.array([0, 1.0, 0]), "leftUpperLeg": np.array([0.1, 0.9, 0]), "leftFoot": np.array([0.1, 0.1, 0]), "rightUpperLeg": np.array([-0.1, 0.9, 0]), "rightFoot": np.array([-0.1, 0.1, 0])}
    up = {"hips": ["hips"], "leftUpperLeg": ["hips", "leftUpperLeg"], "leftFoot": ["hips", "leftUpperLeg", "leftFoot"], "rightUpperLeg": ["hips", "rightUpperLeg"], "rightFoot": ["hips", "rightUpperLeg", "rightFoot"]}
    b.under = {k: [b.bones[x] for x in v] for k, v in up.items()}
    D = b.pose(0.0, 10.0)
    foot = {k: D[b.bones[k], :3, :3] @ b.rest[k] + D[b.bones[k], :3, 3] for k in ("leftFoot", "rightFoot")}
    assert foot["leftFoot"][0] > 0.2 and foot["rightFoot"][0] < -0.2
    assert abs(foot["leftFoot"][1] - 0.1) < 1e-6 and abs(foot["rightFoot"][1] - 0.1) < 1e-6
    assert np.allclose(D[b.bones["leftFoot"], :3, :3], np.eye(3))
