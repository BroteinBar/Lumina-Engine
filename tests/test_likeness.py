# SPDX-License-Identifier: MPL-2.0
"""The comparison with the art: it reads lengths off a drawing, and only ever talks."""
import numpy as np
from PIL import Image, ImageDraw

from lumina_compiler import drawn_hair as dh
from lumina_compiler import likeness as lk


def figure(wrap=(0.2, 2.0), sash=None):
    """A flat drawn figure with its 133 points, one bandage on each arm."""
    im = Image.new("RGB", (700, 1000), (225, 225, 225))
    d = ImageDraw.Draw(im)
    P = np.zeros((133, 3))
    P[:, 2] = 5
    spots = {5: (420, 250), 6: (280, 250), 7: (490, 400), 8: (210, 400), 9: (540, 530), 10: (160, 530), 11: (395, 520), 12: (305, 520),
             13: (410, 720), 14: (290, 720), 15: (415, 900), 16: (285, 900)}
    for k, v in spots.items():
        P[k, :2] = v
    d.rectangle([290, 230, 410, 530], fill=(40, 40, 46))
    for s in ("left", "right"):
        hip, ankle = P[lk.HIP[s], :2], P[lk.ANKLE[s], :2]
        d.line([tuple(hip), tuple(ankle)], fill=(52, 50, 60), width=60)
        fore = P[lk.WRIST[s], :2] - P[lk.ELBOW[s], :2]
        P[lk.KNUCKLES[s], :2] = P[lk.WRIST[s], :2] + 0.4 * fore
        line = lk.arm_points(P, s)
        d.line([tuple(p) for p in line] + [tuple(line[3] + 0.2 * fore)], fill=(140, 92, 60), width=44)
        t = lk.on_arm(line, np.linspace(wrap[0], wrap[1], 60))
        d.line([tuple(p) for p in t], fill=(232, 226, 216), width=46)
    if sash:
        d.rectangle([285, 470, 415, 505], fill=(158, 28, 28))
        d.rectangle([385, 505, 410, 505 + sash], fill=(158, 28, 28))
    d.ellipse([310, 90, 390, 220], fill=(140, 92, 60))
    f = np.zeros((68, 2))
    f[36], f[45], f[31], f[3], f[35], f[13], f[28] = (330, 150), (370, 150), (344, 170), (318, 170), (356, 170), (382, 170), (350, 160)
    P[23:91, :2] = f
    return np.asarray(im), P


def test_a_bandage_is_measured_on_the_recipes_scale():
    img, P = figure((0.2, 1.8))
    pal = {"wraps": (232, 226, 216), "skin": (140, 92, 60), "page": lk.page_of(img)}
    for side in ("left", "right"):
        a, b = lk.along_arm(img, P, side, pal, "wraps")
        assert abs(a - 0.2) < 0.07 and abs(b - 1.8) < 0.09


def test_differences_are_named_with_the_field_that_closes_them():
    img, P = figure((0.2, 1.8), sash=120)
    pieces = [{"name": "wraps", "kind": "cuffs", "colour": np.array([232.0, 226, 216])}, {"name": "sash", "kind": "band", "colour": np.array([158.0, 28, 28])}]
    made = {"wraps": {"reach": (-0.26, 1.02)}, "sash": {"at": 1.02, "tall": 0.065, "tails": 0.0}}
    rows = lk.outfit({"front": img}, {"front": P}, pieces, made, {"shoulder": 1.45, "hip": 0.93, "knee": 0.5, "ankle": 0.1})
    said = {(r["part"], r["what"]): r["say"] for r in rows}
    assert "`reach: [0." in said["wraps", "reach"] and "tails" in said["sash", "tails"] and "side: left" in said["sash", "tails"]
    a, b = next(r["art"] for r in rows if r["what"] == "reach")
    made["wraps"]["reach"] = (a, b)
    assert not [r for r in lk.outfit({"front": img}, {"front": P}, pieces[:1], made, {"shoulder": 1.45, "hip": 0.93, "knee": 0.5, "ankle": 0.1})]


def test_nothing_is_changed_by_looking():
    img, P = figure()
    before = img.copy(), P.copy()
    lk.outfit({"front": img}, {"front": P}, [{"name": "w", "kind": "cuffs", "colour": np.array([232.0, 226, 216])}], {"w": {"reach": (0.0, 1.0)}},
              {"shoulder": 1.45, "hip": 0.93, "knee": 0.5, "ankle": 0.1})
    assert np.array_equal(before[0], img) and np.array_equal(before[1], P)


def star(points, deep, r=200):
    th = np.linspace(0, 2 * np.pi, points * 2, endpoint=False)
    q = [(512 + (r if i % 2 else r * deep) * np.cos(t), 512 + (r if i % 2 else r * deep) * np.sin(t)) for i, t in enumerate(th)]
    im = Image.new("L", (1024, 1024))
    ImageDraw.Draw(im).polygon(q, fill=255)
    return np.asarray(im) > 0


def test_smoothed_spikes_are_noticed():
    sharp, dull = star(18, 0.75), star(18, 0.96)
    assert lk.spikes(sharp)["points"] > 2 * lk.spikes(dull)["points"] and lk.spikes(sharp)["fill"] < lk.spikes(dull)["fill"]
    rows = lk.hair({"front": sharp}, {"front": dull})
    assert {r["what"] for r in rows} >= {"spikes"} and "--spikes" in rows[0]["say"]
    assert lk.hair({"front": sharp}, {"front": sharp}) == []


def test_locks_keep_their_length_over_a_larger_head():
    """A sculpt whose own skull is too small: its hollows rise, its tips stay tips."""
    rng = np.arange(4000) + 0.5
    up, th = 1 - 2 * rng / 4000, np.pi * (1 + 5 ** 0.5) * rng
    D = np.c_[np.cos(th) * np.sqrt(1 - up ** 2), up, np.sin(th) * np.sqrt(1 - up ** 2)]
    r = 0.095 + 0.03 * (np.cos(9 * th) > 0.2)                 # hollows at 95 mm, locks at 125
    V = D * r[:, None]
    need = D * np.clip(0.104 - r, 0, None)[:, None]           # the head is 104 mm wide there
    W = V + dh.lifted(V, np.arange(4000), need, np.zeros(3))
    s = np.linalg.norm(W, axis=1)
    low, high = np.median(s[r < 0.1]), np.median(s[r > 0.1])
    assert low > 0.1025 and high - low > 0.02 and high < 0.131


def test_dark_skin_is_told_from_dark_red_hair():
    guide = np.full((dh.RES, dh.RES, 3), 238, np.uint8)
    im = Image.fromarray(guide.copy())
    d = ImageDraw.Draw(im)
    for box in ([400, 250, 624, 600], [450, 560, 574, 760]):
        d.ellipse(box, fill=(145, 94, 54)) if box[1] < 300 else d.rectangle(box, fill=(145, 94, 54))
    guide = np.asarray(im)
    d.pieslice([380, 210, 644, 620], 180, 360, fill=(150, 26, 22))
    d.rectangle([400, 410, 624, 560], fill=(95, 21, 19))
    c = dh.cut(np.asarray(im), guide)
    assert c["hair"][300, 512] and c["hair"][500, 512] and not c["hair"][700, 512]


def test_a_head_drawn_too_small_is_measured_by_its_face():
    from scipy import ndimage
    guide = Image.new("RGB", (dh.RES, dh.RES), (238, 238, 238))
    ImageDraw.Draw(guide).ellipse([380, 250, 644, 700], fill=(200, 150, 120))
    guide = np.asarray(guide)
    head = np.abs(guide.astype(int) - 238).max(-1) > 12
    k = 0.90
    yy, xx = np.mgrid[0:dh.RES, 0:dh.RES].astype(float)
    small = ndimage.map_coordinates(head.astype(float), [512 + (yy - 512) / k, 512 + (xx - 512) / k], order=1) > 0.5
    hair = small & (yy < 420)
    c = {"skin": small & ~hair, "hair": hair | ((np.hypot(xx - 512, yy - 330) < 150) & (yy < 420)), "figure": small}
    fit = dh.head_fit(c, guide, 700 / dh.RES)
    assert abs(fit[0] - 1 / k) < 0.03
    assert (dh.moved(c["skin"], fit) & head)[430:].sum() > 0.95 * head[430:].sum()


def test_legs_that_touch_are_measured_one_by_one():
    img, P = figure()
    mine = {s + b: P[k[s], :2] for s in ("left", "right") for b, k in (("UpperArm", lk.SHOULDER), ("LowerArm", lk.ELBOW), ("UpperLeg", lk.HIP), ("LowerLeg", lk.KNEE), ("Foot", lk.ANKLE))}
    fig = lk.figure(img)
    assert lk.shapes(img, P, 270.0, fig, mine, 270.0) == []
    wide = fig.copy()
    wide[520:900, 240:460] = True                             # one block of cloth from the outside of one leg to the outside of the other
    rows = lk.shapes(img, P, 270.0, wide, mine, 270.0)
    assert rows and all(r["made"] < 2.1 * r["art"] and "more than the art" in r["say"] for r in rows)
    thin = Image.fromarray(img)
    d = ImageDraw.Draw(thin)
    for s in ("left", "right"):
        a, b = (P[k[s], :2] + (0, 12 * (k is lk.HIP)) for k in (lk.HIP, lk.ANKLE))
        d.line([tuple(a), tuple(b)], fill=(225, 225, 225), width=80)
        d.line([tuple(a), tuple(b)], fill=(52, 50, 60), width=34)
    rows = lk.shapes(img, P, 270.0, lk.figure(np.asarray(thin)), mine, 270.0)
    assert any("`loose` on the trousers gives" in r["say"] for r in rows)



def test_check_pictures_round_a_shape_and_keep_a_hard_edge():
    from lumina_compiler.drawn_hair import rounded
    a = np.linspace(0, np.pi, 9)
    ring = np.c_[np.cos(a), np.zeros(9), np.sin(a)]
    P = np.r_[ring, ring + [0, 1, 0]]
    T = np.array([t for i in range(8) for t in ((i, i + 1, i + 10), (i, i + 10, i + 9))])
    n = rounded(P, T)
    out = np.stack([P[T][..., 0], np.zeros(T.shape), P[T][..., 2]], -1)
    inner = (T % 9 > 0) & (T % 9 < 8)
    assert np.abs((n * out).sum(-1))[inner].min() > 0.99       # a barrel of eight planks is lit as a round one
    P = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, -1.0]])
    n = rounded(P, np.array([[0, 1, 2], [0, 3, 1]]))
    assert abs(n[0, 0] @ n[1, 0]) < 1e-6                       # two plates at a right angle stay two plates
