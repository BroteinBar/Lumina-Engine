# SPDX-License-Identifier: MPL-2.0
"""Drawn shadows on bare skin, and a guard seen from its outer side."""
import json

import numpy as np
from PIL import Image

from lumina_compiler import around, bare_skin


def test_only_what_is_darker_than_the_lit_skin_is_taken_over():
    img = np.full((80, 80, 3), (150, 95, 55), np.uint8)
    img[20:30] = (90, 55, 30)
    img[50:60] = (175, 112, 66)                               # a highlight stays out of it: the tone is the face's
    got = bare_skin.shade_of(img, np.ones((80, 80), bool))
    assert got[25, 40].mean() < 0.7 and got[5, 40].min() == 1.0 and got[55, 40].min() == 1.0


def test_the_shadows_are_laid_over_the_body_and_nothing_else(tmp_path):
    (tmp_path / "textures").mkdir()
    for n in ("body", "cloth"):
        Image.new("RGBA", (16, 16), (200, 120, 80, 255)).save(tmp_path / "textures" / (n + ".png"))
    (tmp_path / "lumina_rig.json").write_text(json.dumps({"materials": [{"name": "Cloth", "albedo_texture": "textures/cloth.png"}, {"name": "Body_00_SKIN", "albedo_texture": "textures/body.png"}]}))
    shade = np.full((32, 32, 3), 255, np.uint8)
    shade[:, 16:] = 128
    Image.fromarray(shade).save(tmp_path / "s.png")
    bare_skin.lay_on(str(tmp_path), str(tmp_path / "s.png"), 1.0, log=lambda *_: None)
    a = np.asarray(Image.open(tmp_path / "textures/body.png"))
    assert tuple(a[8, 2]) == (200, 120, 80, 255) and abs(int(a[8, 14, 0]) - 100) < 4 and a[8, 14, 3] == 255
    assert np.asarray(Image.open(tmp_path / "textures/cloth.png")).std(axis=(0, 1)).max() == 0


def test_another_view_is_brought_to_the_height_of_the_front():
    front, side = np.zeros((200, 200), bool), np.zeros((200, 200), bool)
    front[40:100, 80:120] = True
    side[50:125, 60:110] = True
    img = np.zeros((200, 200, 3), np.uint8)
    img[side] = 200
    out, m = around.level(front, side, img)
    rows = np.nonzero(m.any(1))[0]
    assert abs(rows[0] - 40) <= 1 and abs(rows[-1] - 99) <= 1 and out[70, 85, 0] == 200
    tiny = np.zeros((200, 200), bool)
    tiny[50:60, 60:70] = True                                 # not the same thing: left alone
    assert (around.level(front, tiny, img)[1] == tiny).all()
