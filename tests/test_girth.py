# SPDX-License-Identifier: MPL-2.0
"""How stout a dressed body is, and whether its skirt is closed all round."""
import numpy as np

from lumina_compiler import girth

HIPS = np.array([0.0, 0.95, 0.0])


def cloth(gap=0.0):
    way = np.linspace(-np.pi + gap, np.pi - gap, 200)          # 0 is ahead, so a gap at pi is behind
    return np.concatenate([np.c_[np.sin(way) * (0.16 + d * 0.2), np.full(200, HIPS[1] - d), np.cos(way) * (0.12 + d * 0.2)] for d in np.arange(-0.12, 0.5, 0.01)])


def test_a_closed_skirt_is_measured_down_to_the_hands():
    rows = girth.skirt(cloth(), HIPS)
    assert rows[0][0] == -0.1 and rows[-1][0] >= 0.3
    assert rows[-1][1] > rows[0][1] > 0.1                      # it widens downwards
    assert abs(rows[4][2] - rows[4][3]) < 0.01


def test_an_open_coat_is_no_skirt():
    assert girth.skirt(cloth(gap=0.6), HIPS) is None


def test_a_closed_skirts_chains_get_a_most_they_bend(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from lumina_compiler import face_portrait
    rig = {"spring_chains": [{"name": "robe_tail_0_0"}, {"name": "hair_3"}]}
    at = {"hips": HIPS, "chest": HIPS + [0, 0.3, 0]}
    monkeypatch.setattr(face_portrait, "Bundle", lambda path: SimpleNamespace(prims=[{"pos": cloth(), "mat": "robe"}], rig=rig, joint=at.get))
    girth.measure(str(tmp_path))
    got = json.loads((tmp_path / "lumina_rig.json").read_text())
    assert got["skirt"] and [c.get("swing") for c in got["spring_chains"]] == [girth.SWING, None]
