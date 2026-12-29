# SPDX-License-Identifier: MPL-2.0
"""The head laid onto a sculpt: what must hold whatever the face."""
import numpy as np
import pytest

from lumina_compiler import head_fit as hf
from lumina_compiler import neck_paint
from lumina_compiler.drawn_head import unlike
from lumina_compiler.face_portrait import creased, validate_portrait
from lumina_compiler.schemas import ManifestError


def sheet(n, z):
    x, y = np.meshgrid(np.linspace(-0.05, 0.05, n), np.linspace(-0.05, 0.05, n))
    P = np.c_[x.ravel(), y.ravel(), z(x, y).ravel()]
    i = np.arange(n * n).reshape(n, n)
    a, b, c, d = (q.ravel() for q in (i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]))
    return P, np.r_[np.c_[a, b, c], np.c_[a, c, d]]


def test_a_thin_sheet_is_brought_in_front_of_a_bulge_between_its_points():
    P, F = sheet(3, lambda x, y: 0 * x)
    Q, G = sheet(41, lambda x, y: 0.004 * np.exp(-((x - 0.025) ** 2 + (y - 0.02) ** 2) / 2e-4))      # stands between the sheet's points, which all lie clear of it
    need = hf.above(P, F, {"pos": Q, "tri": G}, 0.0005)
    assert need.max() > 0.003
    after = P + need[:, None] * [0, 0, 1]
    assert hf.above(after, F, {"pos": Q, "tri": G}, 0.0).max() < 1e-4


def test_a_strip_lies_on_the_surface_under_it():
    f = lambda x, y: 0.5 * x ** 2 / 0.05
    P, _ = sheet(9, lambda x, y: 0 * x + 0.03)
    Q, G = sheet(61, f)
    inside = np.abs(P[:, :2]).max(1) < 0.045
    assert np.abs(hf.lying(P, {"pos": Q, "tri": G}) - f(P[:, 0], P[:, 1]))[inside].max() < 0.0006


def test_landmarks_of_the_sculpt_come_to_rest_on_the_heads():
    r = np.random.default_rng(1)
    L = r.uniform(-0.07, 0.07, (68, 2)) + [0, 1.8]
    LS = np.c_[(L - [0.01, 1.7]) * 3.0, r.uniform(0, 0.1, 68)]
    P = hf.in_place(LS, LS, L)
    use = np.r_[2:15, 17:60]
    assert np.linalg.norm(P[use, :2] - L[use], axis=1).max() < 5e-4


def test_a_sculpt_is_measured_against_its_drawing_whatever_its_size():
    r = np.random.default_rng(2)
    D = r.uniform(0, 900, (68, 2))
    M = np.c_[D * [0.002, -0.002] + [3, 1], np.zeros(68)]
    assert unlike(D, M) < 1e-9
    M[30:36, 1] += 0.2
    assert unlike(D, M) > 0.005


def test_creases_darken_and_bare_skin_does_not():
    art = np.full((600, 600, 3), (238, 170, 105), np.uint8)
    t = np.linspace(0, np.pi, 17)
    L = np.zeros((68, 2))
    L[:17] = np.c_[300 - 200 * np.cos(t), 250 + 280 * np.sin(t)]
    for part, at in ((slice(17, 22), (210, 190)), (slice(22, 27), (390, 190)), (slice(36, 42), (210, 240)), (slice(42, 48), (390, 240)), (slice(48, 60), (300, 430)), (slice(60, 68), (300, 430))):
        n = part.stop - part.start
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        L[part] = np.array(at) + np.c_[35 * np.cos(a), 10 * np.sin(a)]
    L[27:31] = np.c_[np.full(4, 300), np.linspace(240, 330, 4)]
    L[31:36] = np.c_[np.linspace(270, 330, 5), np.full(5, 350)]
    art[330:380, 180:183] = (205, 138, 82)
    out = creased(art, L, 3.0)
    assert out[355, 181].mean() < art[355, 181].mean() - 20
    assert (out[355, 230] == art[355, 230]).all()


def test_crease_strength_is_checked(tmp_path):
    (tmp_path / "p.png").write_bytes(b"x")
    with pytest.raises(ManifestError, match="creases"):
        validate_portrait({"face_portrait": {"image": "p.png", "creases": 9}}, "here", str(tmp_path))
    with pytest.raises(ManifestError, match="head"):
        validate_portrait({"face_portrait": {"image": "p.png", "head": "none.npz"}}, "here", str(tmp_path))


def test_the_jaw_gets_the_drawn_width():
    y = np.linspace(-0.09, 0.0, 46)
    half = np.array([0.05, 0.05, 0.05, 0.049, 0.046, 0.04, 0.03, 0.018, 0.0])
    final = np.zeros((68, 2))
    for i, h in enumerate(half):
        final[i], final[16 - i] = (-h, -0.01 * i), (h, -0.01 * i)
    here = np.interp(-y, 0.01 * np.arange(9), half) * np.interp(y, [-0.05, -0.03], [0.88, 1.0]) + 1e-4      # as wide as drawn at the cheeks, an eighth too narrow at the chin
    P = np.concatenate([np.c_[x * here, y, np.zeros(46)] for x in (-1, 0, 1)])
    a = np.array([k * 46 + i for k in (0, 1) for i in range(45)])
    ratio = hf.as_wide(P, np.r_[np.c_[a, a + 1, a + 46], np.c_[a + 1, a + 47, a + 46]], final, 0.0)
    assert np.interp(-0.055, y, ratio[:46]) == pytest.approx(1 / 0.88, abs=0.03)
    assert ratio[45] == pytest.approx(1, abs=0.02)


def test_the_side_of_the_face_takes_light_as_one_curve():
    r = np.random.default_rng(3)
    P = np.c_[r.uniform(0.066, 0.076, 300), r.uniform(1.80, 1.88, 300), r.uniform(0.02, 0.05, 300)]
    N = np.array([1, 0, 0]) + r.normal(0, 0.5, (300, 3))                       # dents
    N /= np.linalg.norm(N, axis=1, keepdims=True)
    out, w = hf.side_plane(N, P, 0.0, 0.15, 1.72, 1.92, 0.0, np.ones(300, bool))
    assert w.min() > 0.85 and out[:, 0].min() > 0.7
    nose = np.array([[0.0, 1.8, 0.1]])
    assert np.allclose(hf.side_plane(N[:1], nose, 0.0, 0.15, 1.72, 1.92, 0.0, np.ones(1, bool))[0], N[:1])


def profile():
    """A face looking left: skin, a chin at row 60, a throat set back behind it, hatched beard on the jaw."""
    img = np.full((100, 100, 3), 235, np.uint8)
    img[10:60, 20:75] = (240, 170, 105)
    img[60:, 45:80] = (240, 170, 105)
    img[10:30, 30:75] = (120, 45, 10)
    return img


def test_the_chin_of_a_profile_is_found():
    on = neck_paint.outline(profile())
    assert not on[5, 50] and on[40, 50]
    assert abs(neck_paint.profile_chin(on) - 60) <= 3


def test_hair_leaves_only_shadow_on_the_neck_and_skin_stays():
    img = profile()
    tone = np.array([240, 170, 105.0])
    red = img[..., 0] / (img.astype(float).sum(-1) + 1) - tone[0] / tone.sum()
    pic = neck_paint.bare(neck_paint.share(img, tone), red, 60, neck_paint.outline(img))
    assert np.allclose(pic[20, 50], neck_paint.HIDDEN, atol=0.02)
    assert np.allclose(pic[80, 62], 1, atol=0.02)


def test_a_neck_needs_both_drawings(tmp_path):
    (tmp_path / "a.png").write_bytes(b"")
    m = {"face_portrait": {"image": "a.png", "neck": {"front": "a.png"}}}
    with pytest.raises(ManifestError, match="front.*side"):
        validate_portrait(m, "x", str(tmp_path))


def test_the_collar_is_as_high_as_its_lowest_neighbour():
    a = np.linspace(0, 2 * np.pi, 480, endpoint=False)
    ring = np.c_[0.1 * np.sin(a), np.where(np.abs(a - np.pi) < 0.3, 1.70, 1.60), 0.1 * np.cos(a)]
    rim = neck_paint.collar_rim(ring, np.zeros(2), 1.4)
    assert rim[24] == pytest.approx(1.70, abs=0.01) and rim[0] == pytest.approx(1.60, abs=0.01)
