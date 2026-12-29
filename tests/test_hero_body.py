# SPDX-License-Identifier: MPL-2.0
"""Reading a build from a picture, and the body controls that follow it."""
import numpy as np
import pytest

from lumina_compiler import hero_body as hb
from lumina_compiler.anatomy import BodyShape
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.vrm_parser import parse_vrm
from vrm_fixtures import build_vrm


def figure(arm=20, calf=30, zoom=1.0):
    """A stick figure with known limb widths, and its joints."""
    from PIL import Image, ImageDraw
    P = dict(leye=(390, 90), reye=(410, 90), lear=(370, 95), rear=(430, 95), lsh=(330, 200), rsh=(470, 200), lel=(270, 330), rel=(530, 330), lwr=(220, 450),
             rwr=(580, 450), lhip=(365, 440), rhip=(435, 440), lkn=(355, 610), rkn=(445, 610), lan=(350, 780), ran=(450, 780))
    P = {k: (x * zoom, y * zoom) for k, (x, y) in P.items()}
    im = Image.new("RGB", (int(800 * zoom), int(900 * zoom)), (240, 240, 240))
    d = ImageDraw.Draw(im)
    dark = (90, 90, 100)
    d.ellipse([350 * zoom, 40 * zoom, 450 * zoom, 160 * zoom], fill=dark)
    d.rectangle([340 * zoom, 190 * zoom, 460 * zoom, 460 * zoom], fill=dark)
    for a, b, w in (("sh", "el", arm), ("el", "wr", arm), ("hip", "kn", 50), ("kn", "an", calf)):
        for s in "lr":
            d.line([P[s + a], P[s + b]], fill=dark, width=int(w * zoom))
    joints = np.zeros((70, 2))
    for k, i in hb.JOINTS.items():
        joints[i] = P[k]
    return np.asarray(im), joints


def test_widths_follow_the_drawing_and_not_its_size():
    a, b, big = hb.measure(*figure()), hb.measure(*figure(arm=30, calf=45)), hb.measure(*figure(zoom=1.5))
    assert b["upperarm"] / a["upperarm"] == pytest.approx(1.5, abs=0.1)
    assert b["calf"] / a["calf"] == pytest.approx(1.5, abs=0.1)
    assert b["thigh"] == pytest.approx(a["thigh"], rel=0.05)
    for k in a:
        assert big[k] == pytest.approx(a[k], rel=0.06), k


@pytest.fixture
def body():
    g = Gltf.from_bytes(build_vrm(0))
    return np.array([w[:3, 3] for w in g.node_world_matrices()]), parse_vrm(g)["humanoid"]


def ring(pos, hum, a, b, t=0.5):
    c = pos[hum[a]] + (pos[hum[b]] - pos[hum[a]]) * t
    return c + np.array([[0, 0, -.03], [0, 0, .03]])


def test_half_a_limb_can_thicken_alone(body):
    pos, hum = body
    s = BodyShape(pos, hum, {"lower_leg_thickness_scale": 1.5})
    np.testing.assert_allclose(s.map(pos), pos, atol=1e-8)                # joints stay
    calf, thigh = ring(pos, hum, "leftLowerLeg", "leftFoot"), ring(pos, hum, "leftUpperLeg", "leftLowerLeg")
    assert np.ptp(s.map(calf)[:, 2]) == pytest.approx(.09, rel=.02)
    assert np.ptp(s.map(thigh)[:, 2]) == pytest.approx(.06, rel=.02)
    both = BodyShape(pos, hum, {"leg_thickness_scale": 1.2, "lower_leg_thickness_scale": 1.4})
    assert np.ptp(both.map(thigh)[:, 2]) == pytest.approx(.072, rel=.02)  # a half left out follows the whole limb


def test_large_gains_do_not_fold(body):
    pos, hum = body
    s = BodyShape(pos, hum, {"upper_arm_thickness_scale": 1.6, "lower_arm_thickness_scale": 1.6, "upper_leg_thickness_scale": 1.6, "lower_leg_thickness_scale": 1.6})
    for a, b in (("leftUpperArm", "leftLowerArm"), ("leftUpperLeg", "leftLowerLeg"), ("leftLowerLeg", "leftFoot")):
        c = (pos[hum[a]] + pos[hum[b]]) / 2
        assert (np.linalg.det(s.jacobian(c + np.array([[0, 0, z] for z in np.linspace(-.3, .3, 41)]))) > 0).all()


def test_bust_volume_grows_every_way_and_leaves_the_back(body):
    pos, hum = body
    s = BodyShape(pos, hum, {"bust_volume_scale": 1.3})
    c = s.hip + np.array([.145 * s.span, .715 * s.span, s.front * .13 * s.span])
    r = .1 * s.span
    P = c + r * np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, s.front]])
    grown = np.linalg.norm(s.map(P) - c, axis=1) / r
    np.testing.assert_allclose(grown, 1.3, atol=.02)
    back = c - np.array([[0, 0, s.front * .25 * s.span]])
    np.testing.assert_allclose(s.map(back), back, atol=1e-9)


def test_a_grainy_page_is_not_part_of_the_figure():
    from lumina_compiler.hero_body import figure
    rng = np.random.default_rng(3)
    page = np.full((400, 400, 3), 232.0)
    page[80:360, 170:230] = (90, 92, 98)
    clean = figure(page)
    blotch = np.kron(rng.random((40, 40)), np.ones((10, 10)))[..., None]
    grainy = figure(np.clip(page - (blotch > 0.6) * 45 * (page > 200) - rng.random((400, 400, 1)) * 12, 0, 255))
    assert abs(int(clean.sum()) - 280 * 60) < 10 and abs(int(grainy.sum()) - 280 * 60) < 0.03 * 280 * 60


def test_a_grainy_suit_is_drawn_again_and_the_dirty_one_is_kept_to_look_at(tmp_path, monkeypatch):
    import io
    from PIL import Image
    from lumina_compiler.forge import comfy, pose_normalize
    rng, seeds = np.random.default_rng(0), []

    class Service:
        def __init__(self, *a): pass
        def upload_image(self, data, name): return name
        def free(self): pass

        def run(self, seed):
            seeds.append(seed)
            a = np.full((200, 200, 3), 225.0)
            if seed in (1, 2):                                # the first try of every drawing is dirty
                a += rng.normal(0, 40, a.shape)
            b = io.BytesIO()
            Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(b, "PNG")
            return [b.getvalue()]
    monkeypatch.setattr(comfy, "Comfy", Service)
    monkeypatch.setattr(pose_normalize, "workflow", lambda cfg, ref, seed, *a: seed)
    Image.new("RGB", (200, 300), "white").save(tmp_path / "art.png")
    from lumina_compiler import hero_body
    made = hero_body.suit(tmp_path / "art.png", tmp_path, "", None, log=lambda *_: None)
    assert seeds == [1, 11, 2, 12, 1, 11, 2, 12]
    assert all(comfy.dirt(f.read_bytes()) < comfy.DIRTY for f in made)
    assert len(list((tmp_path / "grainy").iterdir())) == 4


def test_wings_left_in_one_drawing_do_not_thicken_the_arms():
    from lumina_compiler.hero_body import agree
    said = []
    got = agree([{"upperarm": 0.059, "leg": 0.634}, {"upperarm": 0.457, "leg": 0.644}], said.append)
    assert got["upperarm"] == 0.059 and abs(got["leg"] - 0.639) < 1e-9
    assert len(said) == 1 and "upperarm" in said[0]


def test_a_side_picture_with_nobody_in_it_is_refused():
    from lumina_compiler.hero_body import JOINTS, measure_side
    from lumina_compiler.schemas import ManifestError
    J = np.zeros((max(JOINTS.values()) + 1, 2))
    for k, y in {"sh": 60, "hip": 110, "an": 190}.items():
        J[JOINTS["l" + k]] = J[JOINTS["r" + k]] = (100, y)
    with pytest.raises(ManifestError):
        measure_side(np.full((200, 200, 3), 225, np.uint8), J)
