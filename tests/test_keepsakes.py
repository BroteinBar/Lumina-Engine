# SPDX-License-Identifier: MPL-2.0
"""Irises and skin marks carried from the art to a redrawn portrait."""
import numpy as np
from PIL import Image, ImageDraw

from lumina_compiler import keepsakes as ks

SKIN = (146, 97, 62)


def face(iris=(210, 60, 20), slit=False, scar=False, size=500, grow=1.0):
    """A plain drawn face with its 68 points."""
    c, k = size / 2, size / 500 * grow
    im = Image.new("RGB", (size, size), (230, 230, 230))
    d = ImageDraw.Draw(im)
    at = lambda x, y: (c + x * k, c + y * k)
    d.ellipse([*at(-150, -190), *at(150, 190)], fill=SKIN)
    P = np.zeros((68, 2))
    a = np.radians(np.linspace(172, 8, 17))
    P[:17] = np.c_[150 * np.cos(a), 190 * np.sin(a)]
    for e, x in ((36, -65), (42, 65)):
        P[e:e + 6] = [(x - 32, 0), (x - 12, -14), (x + 12, -14), (x + 32, 0), (x + 12, 14), (x - 12, 14)]
        d.polygon([at(*p) for p in P[e:e + 6]], fill=(238, 236, 232))
        d.ellipse([*at(x - 11, -10), *at(x + 11, 12)], fill=iris)
        if slit:
            d.rectangle([*at(x - 1.5, -8), *at(x + 1.5, 10)], fill=(15, 8, 8))
    for b, x in ((17, -65), (22, 65)):
        P[b:b + 5] = [(x + i, -45) for i in (-36, -18, 0, 18, 36)]
    P[27:31] = [(0, y) for y in (-10, 10, 30, 50)]
    P[31:36] = [(x, 60) for x in (-16, -8, 0, 8, 16)]
    th = np.linspace(np.pi, 3 * np.pi, 20, endpoint=False)
    P[48:68] = np.c_[40 * np.cos(th), 105 + 10 * np.sin(th)]
    if scar:
        d.polygon([at(-105, 75), at(-60, 25), at(-55, 32), at(-88, 88)], fill=(222, 196, 180))
    return np.asarray(im), c + P * k


def test_a_scar_and_a_slit_pupil_come_back():
    art, A = face(iris=(235, 70, 20), slit=True, scar=True, grow=0.8)
    new, B = face(iris=(150, 80, 60))
    out, did, said = ks.carry(art, A, new, B)
    assert len(did["irises"]) == 2 and len(did["marks"]) == 1 and not said
    x, y = B[36:42].mean(0).astype(int)
    assert out[y + 3, x].sum() < 160 < out[y + 6, x + 6, 0]                              # the slit, and the red beside it
    x, y = (250 - 78, 250 + 55)
    assert out[y, x].min() > 150 and new[y, x].max() < 160
    x, y = (250 + 78, 250 + 55)                                                         # the other cheek stays as it was
    assert np.array_equal(out[y, x], new[y, x])


def test_a_clean_face_gets_no_marks():
    art, A = face()
    assert ks.marks(art, A, ks.skin_of(art, A))[1] == []


def test_a_mark_the_model_kept_is_not_laid_on_twice():
    art, A = face(scar=True)
    out, did, _ = ks.carry(art, A, art, A)
    assert did["marks"][0]["kept_by"] == "the model"


def test_an_iris_lost_under_the_lid_is_not_carried():
    """A soldier with narrowed eyes: only pupil and lash line are drawn, and he came back with black blocks, then with the base's blue eyes."""
    art, A = face(iris=(12, 8, 8))
    new, B = face(iris=(120, 72, 40))
    out, did, said = ks.carry(art, A, new, B)
    assert not did["irises"] and len(said) == 2 and np.array_equal(out, new)
