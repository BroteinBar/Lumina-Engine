# SPDX-License-Identifier: MPL-2.0
"""draw-creature: the body and not its crust, bones that move only what is near them, and mistakes named."""
import numpy as np
import pytest
import yaml
from PIL import Image

from lumina_compiler import drawn_creature as dc
from lumina_compiler.schemas import ManifestError


def ball(r, n=40, rough=0.0, at=(0, 0, 0)):
    u, v = np.meshgrid(np.linspace(0, 2 * np.pi, 2 * n, endpoint=False), np.linspace(0, np.pi, n))
    k = r + rough * ((np.arange(n)[:, None] + np.arange(2 * n)[None]) % 2)
    V = np.stack([k * np.sin(v) * np.cos(u), k * np.cos(v), k * np.sin(v) * np.sin(u)], -1).reshape(-1, 3) + at
    i, j = np.meshgrid(np.arange(n - 1), np.arange(2 * n), indexing="ij")
    a, b, c, d = i * 2 * n + j, i * 2 * n + (j + 1) % (2 * n), (i + 1) * 2 * n + j, (i + 1) * 2 * n + (j + 1) % (2 * n)
    return V, np.concatenate([np.stack([a, b, c], -1), np.stack([b, d, c], -1)]).reshape(-1, 3)


def test_the_smooth_body_is_taken_and_not_the_crust_or_the_crumbs():
    parts = [ball(1.08, rough=0.05), ball(1.0), ball(0.1, 12, at=(3, 0, 0))]
    V = np.concatenate([p[0] for p in parts])
    F = np.concatenate([p[1] + sum(len(q[0]) for q in parts[:k]) for k, p in enumerate(parts)])
    got, tri = dc.outer_skin(V, F, 0)
    assert np.linalg.norm(got, axis=1).max() == pytest.approx(1.0, abs=1e-6)
    assert np.einsum("ij,ij->i", got[tri[:, 0]], np.cross(got[tri[:, 1]], got[tri[:, 2]])).sum() > 0      # and it faces outward


def test_a_body_is_turned_to_face_the_way_it_was_drawn(tmp_path):
    parts = [(ball(1.0, 24), [0.5, 1.6, 0.35], [0, 0, 0]), (ball(1.0, 24), [0.25, 0.3, 0.7], [0, 1.2, 0.7]), (ball(1.0, 24), [1.3, 0.2, 0.2], [0, 0.6, 0])]     # trunk, a long snout, arms
    V = np.concatenate([p[0] * size + at for p, size, at in parts])
    F = np.concatenate([p[1] + sum(len(q[0][0]) for q in parts[:k]) for k, (p, _, _) in enumerate(parts)])
    art = {}
    for side in ("left", "front"):
        Image.fromarray(np.where(dc.silhouette(V, F, dc.SIDES[side])[..., None], 40, 235).astype(np.uint8).repeat(3, 2)).save(tmp_path / (side + ".png"))
        art[side] = str(tmp_path / (side + ".png"))
    for turned in (V, V[:, [2, 1, 0]] * [1, 1, -1], V * [-1, 1, -1], V[:, [2, 1, 0]] * [-1, 1, 1]):
        got, fits = dc.facing(turned, F, art)
        assert np.allclose(got, V) and fits > 0.9


def test_a_tail_tip_lets_go_of_a_leg():
    rest = np.array([[0, 1, 0], [0, 1, -2.0], [0, 1, -4.0], [0.3, 1, 0], [0.3, 0, 0]], float)     # body, tail, its tip, hip, paw
    parent = [-1, 0, 1, 0, 3]
    leg = np.c_[np.full(20, 0.35), np.linspace(0, 0.8, 20), np.zeros(20)]
    tail = np.c_[np.zeros(20), np.full(20, 1.05), np.linspace(-2.2, -4, 20)]
    V, W = np.r_[leg, tail], np.zeros((40, 5))
    W[:20, 3], W[:20, 2] = 0.89, 0.11
    W[20:, 1] = 1.0
    W[35:, 1], W[35:, 2] = 0.6, 0.4                           # the last quarter of the tail is rightly the tip's
    out, lost = dc.near_only(W, V, rest, parent)
    assert out[:20, 2].max() == 0 and out[37:, 2].min() > 0.3 and np.allclose(out.sum(1), 1) and 0.04 < lost < 0.07


def test_a_tail_hung_above_the_hips_is_brought_down_to_them():
    # root, hips, two legs of three joints, a tail of three joints on the root, a neck of two on the hips
    rest = np.array([[0, 1, 0], [0, 1, .1], [.2, .9, .1], [.2, .5, .1], [.2, 0, .1], [-.2, .9, .1], [-.2, .5, .1], [-.2, 0, .1],
                     [0, .9, -.3], [0, .8, -.6], [0, .7, -.9], [0, 1, .5], [0, 1.1, .8]], float)
    parent = [-1, 0, 1, 2, 3, 1, 5, 6, 0, 8, 9, 1, 11]
    now = dc.tail_on_the_hips(rest, parent)
    assert now[8] == 1 and [p for i, p in enumerate(now) if i != 8] == [p for i, p in enumerate(parent) if i != 8]
    assert dc.tail_on_the_hips(rest, now) == now


def test_what_is_missing_is_named(tmp_path):
    Image.new("RGB", (8, 8)).save(tmp_path / "a.png")
    m = {"version": 1, "id": "x", "words": "a beast", "art": {"quarter": "a.png", "left": "a.png"}, "length": 2}
    p = tmp_path / "b.yaml"
    for change, what in (({"art": {"quarter": "a.png"}}, "art.left"), ({"art": {**m["art"], "top": "no.png"}}, "no.png"), ({"height": 1}, "length"), ({"legs": 4}, "legs"), ({"paintings": {"back": "s3"}}, "paintings.back"), ({"evened": 0.5}, "evened")):
        p.write_text(yaml.safe_dump({**m, **change}))
        with pytest.raises(ManifestError, match=what):
            dc.load(str(p))


def test_a_mouth_opens_along_the_lips_and_nothing_gapes_when_it_is_shut():
    from lumina_compiler.mouth import lips, open_mouth
    V, F = ball(1.0, 30)
    V = V * [0.5, 0.5, 1.5]                                   # a snout along +z
    line = np.array([[0.4, 0.0], [1.0, -0.02], [1.5, -0.05]])
    m = open_mouth(V, np.zeros((len(V), 2)), np.ones((len(V), 1)), F, line, 0, teeth=5)
    jaw = m["W"][:, 1]
    assert np.allclose(m["W"].sum(1), 1) and jaw[~m["lower"]].max() == 0
    chin = m["lower"] & (m["V"][:, 2] > 1.1) & (m["V"][:, 1] < -0.1)
    assert chin.any() and jaw[chin].min() > 0.95 and jaw[m["V"][:, 2] < 0].max() == 0
    # shut, the surface is what it was: the cut halves meet, point on point
    up, low = m["rim"], m["rim"] + 2
    assert np.allclose(m["V"][up], m["V"][low]) and (m["lower"][up] != m["lower"][low]).all()
    # and the inside stays inside
    q = m["inside"]["V"]
    assert ((q[:, 0] / 0.5) ** 2 + (q[:, 1] / 0.5) ** 2 + (q[:, 2] / 1.5) ** 2).max() < 1.03
    cam = {"size": 2.0, "cy": 0.5, "cz": 0.0}
    assert np.allclose(lips([[0, 512], [512, 512]], cam), [[0.0, 0.5], [1.0, 0.5]])


def monster():
    """Hips, three of back, neck, head, arms hanging at an angle, legs astride, a tail. +x is its left."""
    rest = [[0, 1.0, 0], [0, 1.2, 0], [0, 1.4, 0], [0, 1.6, 0], [0, 1.8, 0], [0, 1.95, 0.05]]
    parent = [-1, 0, 1, 2, 3, 4]
    for x in (-1, 1):
        n = len(rest)
        rest += [[0.12 * x, 1.65, 0], [0.4 * x, 1.6, 0], [0.7 * x, 1.2, 0], [0.85 * x, 0.8, 0.1]]
        parent += [3, n, n + 1, n + 2]
    for x in (-1, 1):
        n = len(rest)
        rest += [[0.15 * x, 0.95, 0], [0.3 * x, 0.5, 0.1], [0.35 * x, 0.1, 0], [0.4 * x, 0.0, 0.2]]
        parent += [0, n, n + 1, n + 2]
    n = len(rest)
    rest += [[0, 0.95, -0.2], [0, 0.9, -0.6], [0, 0.85, -1.0]]
    return np.array(rest, float), parent + [0, n, n + 1]


def test_an_upright_monster_gets_the_joints_of_a_person_and_stands_in_a_t():
    rest, parent = monster()
    who = dc.person_joints(rest, parent)
    assert len(who) == 22 and who["hips"] == 0 and who["head"] == 5 and rest[who["leftHand"], 0] > 0 > rest[who["rightHand"], 0] and 22 not in who.values()
    V, J = dc.in_a_t(rest.copy(), np.eye(len(rest)), rest, parent, who)        # a point of skin on every joint
    assert np.allclose(V, J) and V[:, 1].min() == pytest.approx(0)
    aside = rest + [0.1, 0, -0.25]                            # sculpted beside its place, it stands on it all the same: it turns about its hips
    assert np.allclose(dc.in_a_t(aside.copy(), np.eye(len(rest)), aside, parent, who)[1], J) and np.allclose(J[who["hips"], [0, 2]], 0)
    for side, x in (("left", 1), ("right", -1)):
        arm = J[[who[side + b] for b in ("UpperArm", "LowerArm", "Hand")]]
        leg = J[[who[side + b] for b in ("UpperLeg", "LowerLeg", "Foot")]]
        assert np.allclose(np.ptp(arm[:, 1:], axis=0), 0, atol=1e-9) and (np.diff(arm[:, 0]) * x > 0).all() and np.allclose(np.ptp(leg[:, [0, 2]], axis=0), 0, atol=1e-9)
        assert np.linalg.norm(np.diff(arm, axis=0), axis=1) == pytest.approx(np.linalg.norm(np.diff(rest[[who[side + b] for b in ("UpperArm", "LowerArm", "Hand")]], axis=0), axis=1))
    with pytest.raises(ManifestError, match="leg"):
        dc.person_joints(rest[:14], parent[:14])


def test_the_paint_is_as_light_as_the_drawing_and_embers_are_marked(tmp_path):
    from PIL import Image
    drawn = np.full((64, 64, 3), 240, np.uint8)
    drawn[20:60, 10:54] = np.linspace(40, 120, 44)[None, :, None]
    Image.fromarray(drawn).save(tmp_path / "front.png")
    dark = np.full((64, 64, 3), 240, np.uint8)
    dark[20:60, 10:54] = np.linspace(20, 60, 44)[None, :, None]
    ok = np.zeros((64, 64), bool)
    ok[20:60, 10:54] = True
    out = dc.as_light_as(dark, {"front": {"img": dark, "ok": ok}}, {"front": tmp_path / "front.png"})
    assert np.percentile(out[ok], [20, 50, 80]) == pytest.approx(np.percentile(drawn[ok], [20, 50, 80]), abs=6)
    skin = np.full((40, 40, 3), (40, 36, 44), np.uint8)
    skin[10:30, 10:30] = (255, 150, 30)
    a = dc.shining(skin, [10, 55])[..., 3]
    assert a[20, 20] == round(255 * (1 - dc.GLOW_ALPHA)) and a[2, 2] == 255


def test_a_lean_body_keeps_its_relief_in_the_light():
    """`evened` smooths the light only: the less of it, the more a bump on the body turns the surface."""
    V, F = ball(1.0, 60, rough=0.01)                          # bumps as fine as a tendon
    out = V / np.linalg.norm(V, axis=1, keepdims=True)
    ribs = [float(np.degrees(np.arccos(np.clip((dc.dg.light_normals(V, F, k * 2.0) * out).sum(1), -1, 1))).mean()) for k in (0.012, 0.04)]
    assert ribs[0] > 1.5 * ribs[1]
