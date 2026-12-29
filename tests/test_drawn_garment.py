# SPDX-License-Identifier: MPL-2.0
"""Clothes from artwork: recipe checks, fitting layers, splits, springs and the fitted-garment recipe field."""

import numpy as np
import pytest

from lumina_compiler import drawn_garment as dg
from lumina_compiler import drawn_hair as dh
from lumina_compiler import outfit
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.schemas import ManifestError

from test_drawn_hair import ball


class FakeBody:
    """Two arms, a trunk and two legs: just the parts of Body the fitting maths uses."""
    def __init__(self):
        self.joints = ["hips", "chest", "leftUpperArm", "leftLowerArm", "leftHand", "rightUpperArm", "rightLowerArm", "rightHand",
                       "leftUpperLeg", "rightUpperLeg"]
        spots = [(0, 1, 0), (0, 1.3, 0), (.2, 1.4, 0), (.4, 1.2, 0), (.6, 1.0, 0), (-.2, 1.4, 0), (-.4, 1.2, 0), (-.6, 1.0, 0), (.1, .9, 0), (-.1, .9, 0)]
        self.rest = {j: np.array(s, float) for j, s in zip(self.joints, spots)}
        self.D = np.tile(np.eye(4), (len(self.joints), 1, 1))

    def at(self, bone):
        return self.rest[bone]

    move = dg.Body.move


def tube(a, b, r, n=30, m=24):
    a, b = np.array(a, float), np.array(b, float)
    ax = (b - a) / np.linalg.norm(b - a)
    u = np.cross(ax, [0, 0, 1.0])
    u /= np.linalg.norm(u)
    w, th = np.cross(ax, u), np.arange(m) * 2 * np.pi / m
    V = np.concatenate([a + (b - a) * t + r * (np.cos(th)[:, None] * u + np.sin(th)[:, None] * w) for t in np.linspace(0, 1, n)])
    F = [[i * m + j, (i + 1) * m + j, i * m + (j + 1) % m] for i in range(n - 1) for j in range(m)]
    F += [[i * m + (j + 1) % m, (i + 1) * m + j, (i + 1) * m + (j + 1) % m] for i in range(n - 1) for j in range(m)]
    return V, np.array(F)


def test_cloth_is_moved_out_of_the_body_without_swapping_its_sides():
    P, PF = ball([0, 1, 0], 0.10, 40)
    outer_v, of = ball([0, 1, 0], 0.099, 40)                  # a shell that sits just inside the skin
    inner_v = (outer_v - [0, 1, 0]) * 0.97 + [0, 1, 0]
    V, F = np.r_[outer_v, inner_v], np.r_[of, of[:, ::-1] + len(outer_v)]
    out = dg.clear(V, F, P, dh.vertex_normals(P, PF), margin=0.004, cloth=0.006, rounds=8)
    r = np.linalg.norm(out - [0, 1, 0], axis=1)
    assert r[len(outer_v):].min() > 0.102
    assert (r[: len(outer_v)] > r[len(outer_v):]).mean() > 0.99


def test_only_the_outside_of_a_layer_pushes_the_next_one():
    P, PF = ball([0, 1, 0], 0.10, 40)
    a, f = ball([0, 1, 0], 0.12, 40)
    b, _ = ball([0, 1, 0], 0.11, 40)
    V, N = dg.outer(np.r_[a, b], np.r_[f, f[:, ::-1] + len(a)], P, dh.vertex_normals(P, PF))
    assert np.allclose(np.linalg.norm(V - [0, 1, 0], axis=1), 0.12, atol=1e-6)
    assert ((V - [0, 1, 0]) * N).sum(1).min() > 0


def test_a_drawn_split_is_found_and_seams_are_not():
    m = np.zeros((1024, 1024), bool)
    m[200:900, 300:700] = True
    m[200:900, 499:501] = False                               # a seam
    assert not dg.opening(m).any()
    for y in range(600, 900):                                 # a slit that widens to the hem, with a leg showing in it
        w = (y - 600) // 8
        m[y, 500 - w: 500 + w] = False
    m[700:900, 495:505] = True
    gap = dg.opening(m)
    assert gap[880, 500] and gap[880, 480] and not gap[400].any() and not gap[880, 440]


def test_tails_never_hang_from_across_the_split():
    th = np.linspace(-np.pi, np.pi, 200)
    V = np.array([[0.2 * np.sin(t), y, 0.2 * np.cos(t)] for y in np.linspace(0.4, 1.1, 30) for t in th])
    W = np.zeros((len(V), 1))
    W[:, 0] = 1
    nodes, big = dg.hang(V, W, ["hips"], 1.0, np.zeros(3))
    assert np.allclose(big.sum(1), 1)
    assert (big[V[:, 1] > 1.0, 0] == 1).all()                 # nothing above the hips swings
    x = np.array([n["at"][0] for n in nodes])
    right = (V[:, 0] > 0.01) & (V[:, 1] < 0.9)
    assert big[right][:, 1:][:, x < -0.01].max() < 1e-9


def test_a_sleeve_goes_inside_the_cuff():
    body = FakeBody()
    sleeve, _ = tube((0.2, 1.4, 0), (0.46, 1.14, 0), 0.07)
    cuff, _ = tube((0.43, 1.17, 0), (0.6, 1.0, 0), 0.05)
    out = dg.tuck(sleeve, body, "left", cuff)
    ax = np.array([1, -1, 0]) / np.sqrt(2)
    t = (out - [0.4, 1.2, 0]) @ ax
    r = np.linalg.norm(out - [0.4, 1.2, 0] - t[:, None] * ax, axis=1)
    assert r[t > 0.055].max() < 0.05
    assert t.max() > ((sleeve - [0.4, 1.2, 0]) @ ax).max() + 0.02   # and reaches further in
    assert np.allclose(out[:100], sleeve[:100])               # the shoulder stays


def test_sleeves_come_onto_the_arm():
    body = FakeBody()
    V, F = tube((0.22, 1.38, 0.0), (0.55, 1.05, 0.0), 0.05)
    bent = V + np.c_[np.zeros((len(V), 2)), np.linspace(0, 0.12, len(V))]
    out = dg.onto_arms(bent, F, body)
    end = out[-240:]
    assert abs(end[:, 2].mean()) < 0.02 and np.allclose(out[:, :2], bent[:, :2])


def test_small_parts_are_exact():
    V, F = tube((0, 0.9, 0), (0, 1.2, 0), 0.15, 60, 48)
    B, BF, ring = dg.band(V, F, np.array([0, 1.05, 0]), 1.05, 0.04, 0.005)
    assert np.allclose(ring, 0.152, atol=0.002) and np.ptp(B[:, 1]) == pytest.approx(0.04)
    for P, T in (dg.rod(np.c_[np.cos(np.arange(24) * np.pi / 12), np.zeros(24), np.sin(np.arange(24) * np.pi / 12)] * 0.01, 0.002),
                 dg.gem(np.zeros(3), np.array([0, 0, 1.0]), 0.006), (B - [0, 1.05, 0], BF)):
        n = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
        assert np.isfinite(n).all() and (n * P[T].mean(1)).sum() > 0   # faces look outward


def test_written_garment_binds_to_bones_and_carries_its_springs(tmp_path):
    body = FakeBody()
    V, F = tube((0, 1.2, 0), (0, 0.5, 0), 0.2, 40, 40)
    W = np.zeros((len(V), len(body.joints)))
    W[:, 0] = 1
    nodes, W2 = dg.hang(V, W, body.joints, 0.98, np.zeros(3))
    rep = dg.write(tmp_path / "o.glb", [{"name": "coat", "V": V, "F": F, "W": W2, "nodes": nodes, "colour": (180, 30, 30)}], body, ["coat"])
    assert rep["spring_chains"] == 16
    g = Gltf.load(str(tmp_path / "o.glb"))
    a = g.doc["meshes"][0]["primitives"][0]["attributes"]
    w = g.read_accessor(a["WEIGHTS_0"])
    assert np.allclose(w.sum(1), 1, atol=1e-4)
    assert g.read_accessor(a["JOINTS_0"]).max() < len(g.doc["skins"][0]["joints"])
    names = {n.get("name") for n in g.doc["nodes"]}
    assert all(j in names for c in g.doc["extras"]["lumina_chains"] for j in c["joints"])
    assert g.doc["extras"]["lumina_covers"] == ["coat"]


def test_gloves_are_erased_before_a_sleeve_is_redrawn():
    img = np.full((1024, 1024, 3), 238, np.uint8)
    img[300:500, 300:700] = (170, 30, 28)
    img[380:430, 700:860] = (40, 38, 44)                      # a black glove on the end of the sleeve
    zone = np.zeros((1024, 1024), bool)
    zone[340:470, 640:900] = True
    out = outfit.without_gloves(img, zone, np.array([172.0, 34, 30]))
    assert (out[400, 780] > 200).all() and (out[400, 660] == (170, 30, 28)).all()


def test_recipe_mistakes_are_named(tmp_path):
    (tmp_path / "a.png").write_bytes(b"x")
    def recipe(pieces, extra=""):
        p = tmp_path / "o.yaml"
        p.write_text("version: 1\ncharacter: c\nart: {front: a.png}\n%spieces:\n%s" % (extra, pieces))
        return str(p)
    good = "  - {name: coat, kind: coat, words: a coat, colour: '#a8201c'}\n"
    assert outfit.load(recipe(good))["pieces"][0]["colour"].tolist() == [168, 32, 28]
    for pieces, extra, match in ((good.replace("colour", "color"), "", "colour"), (good.replace("kind: coat", "kind: cape"), "", "kind must be"),
                                 (good + good, "", "unique name"), (good.replace("'#a8201c'", "red"), "", "written like"),
                                 (good, "arms: 5\n", "arm"), ("  - {name: b, kind: band}\n", "", "height")):
        with pytest.raises(ManifestError, match=match):
            outfit.load(recipe(pieces, extra))


def test_a_trouser_leg_goes_round_the_calf_without_crumpling():
    body = FakeBody()
    leg, _ = tube((0.1, 0.75, -0.04), (0.1, 0.2, -0.04), 0.05)     # the calf stands behind the cloth drawn for it
    other = leg * [-1, 1, 1]
    V, F = tube((0.1, 0.78, 0.0), (0.1, 0.15, 0.0), 0.055, 60, 32)
    out = dg.surround(V, F, body, np.r_[leg, other])
    mid = (out[:, 1] > 0.25) & (out[:, 1] < 0.7)
    r = np.linalg.norm(out[mid][:, [0, 2]] - [0.1, -0.04], axis=1)
    assert r.min() > 0.052
    edge = np.linalg.norm(out[F[:, 0]] - out[F[:, 1]], axis=1) / np.linalg.norm(V[F[:, 0]] - V[F[:, 1]], axis=1)
    assert 0.8 < edge.min() and edge.max() < 1.6


def test_hems_are_level():
    V, F = tube((0.1, 0.8, 0), (0.1, 0.1, 0), 0.05, 70, 24)
    rng = np.random.default_rng(0)
    V = V + np.c_[np.zeros(len(V)), rng.normal(0, 0.002, len(V)), np.zeros(len(V))]
    out, G = dg.hemmed(V, F, 0.18)
    low = np.sort(out[np.unique(G), 1])[:24]
    assert np.allclose(low, 0.18)


def test_a_coat_lies_on_the_chest_and_flares_below_the_hips():
    body = FakeBody()
    chest, _ = tube((0, 1.6, 0), (0, 0.2, 0), 0.10, 80, 48)
    V, F = tube((0, 1.45, 0.1), (0, 0.4, 0.1), 0.17, 80, 48)   # stands far off the chest
    out = dg.rest_on(V, F, body, chest)
    up = (out[:, 1] > 1.08) & (out[:, 1] < 1.32)
    assert 0.112 < out[up, 2].max() < 0.135 and -0.13 < out[up, 2].min() < -0.108
    hem = out[:, 1] < 0.5
    assert np.ptp(out[hem, 2]) == pytest.approx(np.ptp(V[V[:, 1] < 0.5, 2]), rel=0.05)
    assert np.allclose(out[:, :2], V[:, :2])


def test_paint_is_blended_without_following_the_triangles():
    V, F = tube((0, 1.2, 0), (0, 0.8, 0), 0.1, 14, 14)         # few, large triangles
    F = F[:, ::-1]                                            # facing out
    cam = dg.frame(V)
    y = np.linspace(0, 1, dh.RES)[:, None]
    ramp = np.clip(np.concatenate([80 + 120 * y, 40 + 0 * y, 40 + 0 * y], 1), 0, 255)
    img = np.repeat(ramp[:, None], dh.RES, 1).astype(np.uint8)
    on = {s: dh.shaded([{"pos": V, "tri": F, "uv": np.zeros((len(V), 2)), "mat": "x"}], cam, yaw, dh.RES)[1] for s, yaw in dg.SIDES.items()}
    got = dg.bake(V, F, {s: {"img": img, "ok": on[s], "miss": 0.0} for s in dg.SIDES}, cam)
    assert len(got["tri"]) == len(F) and got["uv"].min() >= 0 and got["uv"].max() <= 1
    h, w = got["atlas"].shape[:2]
    outward = (got["N"][got["src"]] * (V[got["src"]] * [1, 0, 1])).sum(1) > 0
    at = (got["uv"] * [w, h]).astype(int)
    red = got["atlas"][np.clip(at[:, 1], 0, h - 1), np.clip(at[:, 0], 0, w - 1), 0].astype(float)
    want = 80 + 120 * np.clip(dh.pixels(V[got["src"]], cam, 0)[:, 1] / dh.RES, 0, 1)
    assert np.abs(red - want)[outward].mean() < 6


def test_every_triangle_gets_its_own_place():
    a, f = tube((0, 1.2, 0), (0, 0.8, 0), 0.10, 30, 40)
    b, _ = tube((0, 1.2, 0), (0, 0.8, 0), 0.08, 30, 40)
    V, F = np.r_[a, b], np.r_[f, f[:, ::-1] + len(a)]
    charts = dg.layers_of(V, F, dg.SIDES, dg.frame(V))
    used = np.concatenate([t for _, t in charts])
    assert len(np.unique(used)) == len(used) == len(F)


def test_a_leg_that_reaches_across_the_middle_still_follows_its_own_leg():
    body = FakeBody()
    P = np.concatenate([tube((x, 0.75, 0), (x, 0.1, 0), 0.05)[0] for x in (0.06, -0.06)])
    W = np.zeros((len(P), len(body.joints)))
    W[np.arange(len(P)), [body.joints.index("leftUpperLeg" if x > 0 else "rightUpperLeg") for x in P[:, 0]]] = 1
    body.skin = lambda: []
    body.cloud = lambda layers=None: (P, P, W)
    V, F = tube((0.045, 0.75, 0), (0.045, 0.1, 0), 0.06)         # its inner side lies past x = 0
    assert V[:, 0].min() < -0.01
    got = dg.weigh(V, F, body, soft=0)
    assert got[V[:, 1] < 0.7][:, body.joints.index("rightUpperLeg")].max() < 1e-6
    # two legs in one piece, still joined below the seat: neither may take the other along
    R, G = dg.mirror(V, F)
    both, H = np.r_[V, R], np.r_[F, G + len(V), [[300, 301, 300 + len(V)]]]
    got = dg.weigh(both, H, body, soft=0)
    x, y = both[:, 0], both[:, 1]
    for bone, sign in (("leftUpperLeg", 1), ("rightUpperLeg", -1)):
        assert got[(x * sign > 0.03) & (y < 0.7)][:, body.joints.index(bone)].min() > 0.99


def test_a_shoe_drawn_at_an_angle_is_straightened():
    body = FakeBody()
    body.joints += ["leftFoot", "leftToes"]
    body.rest.update(leftFoot=np.array([0.1, 0.08, 0.0]), leftToes=np.array([0.1, 0.02, 0.14]))
    body.D = np.tile(np.eye(4), (len(body.joints), 1, 1))
    foot = np.random.default_rng(0).uniform([0.06, 0, -0.06], [0.14, 0.08, 0.18], (400, 3))
    W = np.zeros((400, len(body.joints)))
    W[:, -2] = 1
    body.skin, body.cloud = (lambda: []), (lambda layers=None: (foot, foot, W))
    rng = np.random.default_rng(1)
    sole = rng.uniform([-1.0, 0, -0.18], [0.35, 0.1, 0.18], (3000, 3))   # toe at -x
    shaft = rng.uniform([-0.1, 0.2, -0.15], [0.3, 1.2, 0.15], (3000, 3))
    for deg in (0, 35, -25):
        V = dh.turn(np.r_[sole, shaft], deg)
        out = dg.shoe(V, body, "left")
        flat = out[: len(sole)]
        assert np.ptp(flat[:, 2]) == pytest.approx(0.285, abs=0.03) and np.ptp(flat[:, 0]) < 0.11
        assert out[len(sole):, 2].mean() < flat[:, 2].mean() - 0.03      # the shaft stands at the heel end


def test_a_painting_that_drifted_in_size_is_lined_up():
    on = np.zeros((1024, 1024), bool)
    on[200:900, 400:600] = True
    on[700:900, 300:600] = True                               # a boot
    img = np.full((1024, 1024, 3), 238, np.uint8)
    img[300:800, 450:600] = (60, 50, 45)
    img[660:800, 380:600] = (60, 50, 45)
    got, m, miss = dg.line_up(img, on)
    assert miss < 0.06
    same, _, none = dg.line_up(np.repeat(np.where(on[..., None], 60, 238), 3, 2).astype(np.uint8), on)
    assert none < 0.01


def test_a_tilted_brim_is_measured_all_the_way_round():
    th = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    brim = np.concatenate([np.c_[r * np.cos(th), 0.4 * r * np.cos(th), r * np.sin(th)] for r in np.linspace(0.08, 0.3, 12)])
    crown = np.random.default_rng(0).uniform([-0.07, 0, -0.07], [0.07, 0.3, 0.07], (4000, 3))
    assert abs(dg.rim(np.r_[brim, crown])[:, 1].mean()) < 0.01


def test_open_tails_keep_their_shape_behind_the_legs():
    body = FakeBody()
    legs = np.concatenate([tube((0, 1.6, 0), (0, 0.9, 0), 0.10, 60, 48)[0], *(tube((x, 0.95, 0), (x, 0.1, 0), 0.07, 60, 24)[0] for x in (0.08, -0.08))])
    V, F = tube((0, 1.45, 0.02), (0, 0.4, 0.02), 0.16, 80, 48)
    keep = ~((V[:, 1] < 0.85) & (V[:, 2] > -0.125))            # below the hips only a strip at the back is left
    V, F = dg.trim(V, F, keep)
    out = dg.rest_on(V, F, body, legs)
    assert np.abs(out[:, 2] - V[:, 2]).max() < 0.12


def test_a_skirt_is_brought_to_its_drawn_length():
    V, _ = tube((0, 1.4, 0), (0, 0.65, 0), 0.15)
    out = dg.lengthen(V, 0.85, 0.58)
    assert out[:, 1].min() == pytest.approx(0.58) and np.allclose(out[V[:, 1] > 0.85], V[V[:, 1] > 0.85])
    assert (np.diff(np.unique(np.round(out[:, 1], 6))) > 0).all()


def test_the_drawing_is_lengthened_with_the_skirt():
    cam = {"size": 1.2, "cy": 0.9, "cz": 0.0, "chin": 0.0}
    row = lambda y: int((0.5 - (y - 0.9) / 1.2) * dh.RES)
    img = np.full((dh.RES, dh.RES, 3), 238, np.uint8)
    img[row(1.3):row(0.65)] = (170, 30, 28)
    img[row(0.68):row(0.65)] = (150, 110, 50)                 # a border along the hem
    out = dg.lengthen_picture(img, cam, 0.65, 0.85, 0.58)
    assert (out[row(0.59), 500] == (150, 110, 50)).all() and (out[row(0.67), 500] == (170, 30, 28)).all()
    assert (out[row(0.56), 500] == 238).all() and (out[: row(0.86)] == img[: row(0.86)]).all()


def test_a_surface_seen_only_at_a_slant_keeps_its_own_colour():
    V, F = tube((0, 1.1, 0), (0, 0.9, 0), 0.1, 41, 40)         # a ball: a pale cap that no side view meets square on
    y = np.clip((V[:, 1] - 1.0) / 0.1, -1, 1)
    r = np.sqrt(1 - y * y * 0.995)
    V = np.c_[V[:, 0] * r, V[:, 1], V[:, 2] * r]
    F = F[:, ::-1]
    cam = dg.frame(V)
    row = int(dh.pixels(np.array([[0, 1.085, 0]]), cam, 0)[0, 1])
    img = np.full((dh.RES, dh.RES, 3), 50, np.uint8)
    img[:row] = 230
    on = {s: dh.shaded([{"pos": V, "tri": F, "uv": np.zeros((len(V), 2)), "mat": "x"}], cam, yaw, dh.RES)[1] for s, yaw in dg.SIDES.items()}
    got = dg.bake(V, F, {s: {"img": img, "ok": on[s], "miss": 0.0} for s in dg.SIDES}, cam)
    h, w = got["atlas"].shape[:2]
    at = (got["uv"] * [w, h]).astype(int)
    seen = got["atlas"][np.clip(at[:, 1], 0, h - 1), np.clip(at[:, 0], 0, w - 1), 0]
    P = V[got["src"]]
    cap = (P[:, 1] > 1.089) & (P[:, 1] < 1.099)
    assert cap.sum() > 20 and np.median(seen[cap]) > 190


def test_pale_trim_on_a_dark_piece_is_not_the_page():
    img = np.full((dh.RES, dh.RES, 3), 242, np.uint8)
    img[200:900, 300:700] = (45, 38, 36)
    img[780:880, 400:600] = (232, 212, 196)                   # a cream toe cap
    img[300:420, 450:550] = 242                               # a gap that shows the page
    got = dg.paper(img, np.abs(img.astype(int) - 242).max(-1) > 12)
    assert not got[790:870, 410:590].any() and got[320:400, 470:530].all() and got[:190].all()


def test_an_open_coat_is_told_from_a_dress_done_up():
    def coat(gap):
        m = np.zeros((dh.RES, dh.RES), bool)
        m[200:900, 350:674] = True
        m[200:900, 512 - gap // 2:512 + gap // 2] = False
        return m
    assert dg.closed(coat(12), 560, 80, 26) and not dg.closed(coat(110), 560, 80, 26) and not dg.closed(coat(400), 560, 80, 26)


def test_bumps_in_a_sculpt_do_not_break_the_light_into_islands():
    V, F = tube([0, 1.6, 0], [0, 1.0, 0], 0.07, 90, 64)
    clean = dh.vertex_normals(V, F)
    wave = np.sin(V[:, 1] * 90) * np.sin(np.arctan2(V[:, 2], V[:, 0]) * 5)
    bumpy = V + clean * 0.006 * wave[:, None]
    light = np.array([0.8, 0.0, 0.6])
    mid = (V[:, 1] > 1.1) & (V[:, 1] < 1.5)

    def wrong(N):
        return (((N @ light) > 0.2) != ((clean @ light) > 0.2))[mid].mean()
    assert wrong(dh.vertex_normals(bumpy, F)) > 0.04          # the trouble is real
    assert wrong(dg.light_normals(bumpy, F)) < 0.02


def test_the_inside_of_a_hem_does_not_light_the_outside():
    a, f = tube([0, 1.4, 0], [0, 1.0, 0], 0.100, 60, 48)
    b, _ = tube([0, 1.4, 0], [0, 1.0, 0], 0.096, 60, 48)
    m, last = 48, 59 * 48
    k = np.arange(m)
    lip = np.r_[np.c_[last + k, last + (k + 1) % m, last + k + len(a)],
                np.c_[last + (k + 1) % m, last + (k + 1) % m + len(a), last + k + len(a)]]
    V, F = np.r_[a, b], np.r_[f, f[:, ::-1] + len(a), lip]
    N, own = dg.light_normals(V, F), dh.vertex_normals(a, f)
    rows = slice(len(a) - 3 * m, len(a) - m)                  # just above the lip
    assert (N[: len(a)][rows] * own[rows]).sum(1).min() > 0.9


def test_light_on_a_lowered_arm_is_the_light_it_was_fitted_with(tmp_path):
    body = FakeBody()
    t, i = 1.0, body.joints.index("leftUpperArm")
    R = np.array([[np.cos(t), np.sin(t), 0], [-np.sin(t), np.cos(t), 0], [0, 0, 1]])
    body.D[i, :3, :3], body.D[i, :3, 3] = R, body.rest["leftUpperArm"] - R @ body.rest["leftUpperArm"]
    V, F = tube([0.05, 1.4, 0], [0.35, 1.2, 0], 0.06)
    W = np.zeros((len(V), len(body.joints)))
    W[:, i] = np.clip((V[:, 0] - 0.1) / 0.2, 0, 1)            # a shoulder: half chest, half arm
    W[:, body.joints.index("chest")] = 1 - W[:, i]
    dg.write(tmp_path / "o.glb", [{"name": "coat", "V": V, "F": F, "W": W, "colour": (180, 30, 30)}], body)
    g = Gltf.load(str(tmp_path / "o.glb"))
    at = g.doc["meshes"][0]["primitives"][0]["attributes"]["NORMAL"]
    N = np.asarray(g.read_accessor(at), float)
    back = np.einsum("vab,vb->va", np.einsum("vj,jab->vab", W, body.D)[:, :3, :3], N)
    back /= np.linalg.norm(back, axis=1, keepdims=True)
    assert (back * dg.light_normals(V, F)).sum(1).min() > 0.999


def test_what_no_picture_sees_takes_the_main_colour_not_the_nearest_ornament():
    V, F = ball([0, 1, 0], 0.15, 60)
    cam = dg.frame(V)
    img = np.full((dh.RES, dh.RES, 3), 40, np.uint8)
    edge = dh.pixels(np.array([[0.09, 1, 0]]), cam, 0)[0, 0]
    img[:, int(edge):] = (220, 150, 40)                       # an ornament where the front drawing runs out
    on = dh.shaded([{"pos": V, "tri": F, "uv": np.zeros((len(V), 2)), "mat": "x"}], cam, 0, dh.RES)[1]
    pics = {"front": {"img": img, "ok": on, "miss": 0.0, "drawn": True}, "back": {"img": img, "ok": on & False, "miss": 0.0}}
    got = dg.bake(V, F, pics, cam, {"front": 0, "back": 180})
    h, w = got["atlas"].shape[:2]
    at = (got["uv"] * [w, h]).astype(int)
    seen = got["atlas"][np.clip(at[:, 1], 0, h - 1), np.clip(at[:, 0], 0, w - 1), 0]
    P = V[got["src"]]
    behind = (P[:, 2] < -0.08) & (P[:, 0] > 0.03)
    assert behind.sum() > 20 and np.median(seen[behind]) < 80


class _Post:
    """A body that is a plain upright tube with two hanging arms, enough for the tailoring functions."""
    joints = ["hips", "leftUpperArm", "rightUpperArm", "leftLowerArm", "rightLowerArm", "leftHand", "rightHand"]
    spots = {"hips": (0, .95, 0), "leftUpperArm": (.12, 1.34, 0), "leftLowerArm": (.28, 1.14, 0), "leftHand": (.44, .94, 0)}

    def at(self, bone):
        x, y, z = self.spots[bone.replace("right", "left")]
        return np.array([-x if bone.startswith("right") else x, y, z], float)


def _tube(r, low=.75, high=1.40, around=72, rows=60):
    th, y = np.arange(around) * 2 * np.pi / around, np.linspace(low, high, rows)
    V = np.concatenate([np.c_[np.sin(th) * r, np.full(around, h), np.cos(th) * r] for h in y])
    F = [[i * around + j, (i + 1) * around + j, i * around + (j + 1) % around] for i in range(rows - 1) for j in range(around)]
    F += [[i * around + (j + 1) % around, (i + 1) * around + j, (i + 1) * around + (j + 1) % around] for i in range(rows - 1) for j in range(around)]
    return V, np.array(F)[:, ::-1]                            # facing out


def _wide(V, y):
    return np.linalg.norm(V[np.abs(V[:, 1] - y) < .012][:, [0, 2]], axis=1).mean()


def test_a_puffy_coat_is_taken_in_to_the_body_and_flares_at_the_hem():
    under, _ = _tube(.11, .6)
    V, F = _tube(.19)
    T = dg.tailor(V, F, under, _Post(), room=.015, flare=.04)
    assert _wide(T, 1.15) == pytest.approx(.125, abs=.004)
    assert _wide(T, .77) == pytest.approx(.148, abs=.006)
    np.testing.assert_allclose(T[:, 1], V[:, 1])
    snug, G = _tube(.118)
    np.testing.assert_allclose(dg.tailor(snug, G, under, _Post(), room=.015), snug, atol=1e-6)      # it only ever takes in


def test_a_tied_belt_draws_the_waist_in_and_leaves_the_rest():
    under, _ = _tube(.10, .6)
    V, F = _tube(.15)
    C = dg.cinch(V, F, under, 1.07, .028)
    assert _wide(C, 1.07) < .118
    assert _wide(C, 1.30) == pytest.approx(.15, abs=.001)


def test_thumbs_are_not_hips():
    P = np.array([[.17, .90, 0], [.40, .83, .05], [.47, .88, 0], [.10, 1.1, 0]])
    assert dg.off_arms(P, _Post()).tolist() == [True, False, False, True]


def test_a_crease_is_not_lining():
    """A double-walled tube: its inner wall is lining, and a dent in the outer one that faces the body is not."""
    under, G = _tube(.10, .6)
    Vo, Fo = _tube(.15)
    Vi, Fi = _tube(.145)
    dent = np.linalg.norm(Vo - [0, 1.1, .15], axis=1)
    Vo = Vo * [1, 1, 1] - np.c_[np.zeros((len(Vo), 2)), .03 * np.exp(-(dent / .012) ** 2)]
    V, F = np.concatenate([Vo, Vi]), np.concatenate([Fo, Fi[:, ::-1] + len(Vo)])
    inside = dg.lined_side(V, F, under, dh.vertex_normals(under, G))
    assert not inside[:len(Vo)].any() and inside[len(Vo):].all()


def test_layers_lie_in_their_order_again():
    under, G = _tube(.10, .6)
    N = dh.vertex_normals(under, G)
    Vo, Fo = _tube(.15)
    Vi, Fi = _tube(.145)
    bump = np.exp(-(np.linalg.norm(Vi - [0, 1.1, .145], axis=1) / .03) ** 2)
    Vi = Vi + np.c_[np.zeros((len(Vi), 2)), .012 * bump]                   # the lining comes through the front
    V, F = np.concatenate([Vo, Vi]), np.concatenate([Fo, Fi[:, ::-1] + len(Vo)])
    T, inside = dg.nested(V, F, under, N)
    assert np.linalg.norm(V[inside][:, [0, 2]], axis=1).max() > .155
    assert np.linalg.norm(T[inside][:, [0, 2]], axis=1).max() < .1505
    np.testing.assert_allclose(T[~inside], V[~inside])
