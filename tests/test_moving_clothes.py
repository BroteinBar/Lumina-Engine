# SPDX-License-Identifier: MPL-2.0
"""Clothes in motion: what counts as breaking through, and the repair of a strap that was drawn on a coat."""
import json

import numpy as np
import pytest
from PIL import Image

from lumina_compiler import coat_repair, outfit_check as oc
from lumina_compiler.attack import load, plan
from lumina_compiler.schemas import ManifestError


def tube(r, low=0.0, high=1.0, n=48, rows=20, gap=0.0, wall=1):
    """A tube round the Y axis; with `gap` (radians) open in front."""
    a = np.linspace(gap / 2, 2 * np.pi - gap / 2, n)
    y = np.linspace(low, high, rows)
    V = np.array([[r * np.sin(t), h, r * np.cos(t)] for h in y for t in a])
    F = []
    for i in range(rows - 1):
        for k in range(n - 1):
            p, q = i * n + k, i * n + k + 1
            F += [[p, q, p + n], [q, q + n, p + n]]
    F = np.array(F)
    return V, F if wall > 0 else F[:, ::-1]


def test_a_shirt_under_a_coat_is_clean_until_it_comes_through():
    U, G = tube(0.12)
    V, F = tube(0.15, gap=1.0)
    pair = oc.Pair(U, G, V, F)
    assert pair.under.any() and not pair.under.all()          # beside the open front it is meant to be seen
    assert pair.through(U, V)[0] == 0
    out = U.copy()
    side = (U[:, 0] > 0.08) & (np.abs(U[:, 1] - 0.5) < 0.2)
    out[side, 0] += 0.06
    area, deep, _ = pair.through(out, V)
    assert area > 20 and 0.01 < deep < 0.12          # seen at a slant it looks a little deeper than the 6 cm it moved


def test_posed_clothes_are_read_back_as_the_engine_left_them(tmp_path):
    V, F = tube(0.1, rows=3, n=6)
    (tmp_path / "suit.points").write_bytes(V.astype(np.float32).tobytes())
    (tmp_path / "suit.triangles").write_bytes(F[:, ::-1].astype(np.int32).tobytes())
    (tmp_path / "suit.bones").write_bytes(np.zeros((len(V), 4), np.int32).tobytes())
    (tmp_path / "suit.weights").write_bytes(np.tile(np.float32([1, 0, 0, 0]), (len(V), 1)).tobytes())
    (tmp_path / "suit_0006.pose").write_bytes(np.float32([[1, 0, 0, 2], [0, 1, 0, 0], [0, 0, 1, 0]]).tobytes())
    (tmp_path / "index.json").write_text(json.dumps({"ticks": [6], "meshes": {"suit": {"points": len(V), "per_point": 4, "binds": 1}}}))
    ticks, worn = oc.worn(str(tmp_path))
    assert ticks == [6] and np.allclose(worn["suit"]["at"](6), V + [2, 0, 0], atol=1e-6)
    assert (worn["suit"]["F"] == F).all()


def test_strap_paint_goes_and_seams_and_folds_stay():
    red = np.full((120, 120, 3), (172, 34, 30), np.uint8)
    red[:, 60:62] = (40, 8, 8)                                # a seam
    red[80:110, 80:110] = (110, 20, 18)                       # a fold in shadow
    red[20:40, 10:40] = (24, 25, 28)                          # the strap
    red[90:100, 10:30] = (228, 190, 160)                      # a piece of neck
    all_ = np.ones((120, 120), bool)
    spots = coat_repair.off_colour(red, np.array([172, 34, 30.0]), all_, all_)
    assert spots[30, 25] and spots[95, 20] and not spots[10, 61] and not spots[95, 95]
    done = coat_repair.paint_over(red, spots, all_)
    assert np.abs(done[30, 25].astype(int) - [172, 34, 30]).max() < 12 and (done[95, 95] == red[95, 95]).all()


def test_a_strap_end_lies_on_the_cloth_with_its_outside_out():
    V, F = tube(0.15, n=200, rows=80)
    N = V * [1, 0, 1] / 0.15
    P, T = coat_repair.strap_end(V, N, np.array([0.0, 0.55, 0.15]), np.array([0.02, 0.48, 0.149]), 0.02)
    off = np.linalg.norm(P[:, [0, 2]], axis=1) - 0.15
    assert off.min() > -0.006 and off.max() < 0.009
    top = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    top /= np.linalg.norm(top, axis=1, keepdims=True)
    mid = P[T].mean(1) * [1, 0, 1]
    face = (top * mid).sum(1) / np.linalg.norm(mid, axis=1)
    upper = (np.linalg.norm(mid, axis=1) > 0.152) & (np.abs(face) > 0.5)      # the ends and sides look along the cloth
    assert upper.sum() > 20 and (face[upper] > 0).all()


def reactions(tmp_path, **move):
    Image.new("RGB", (8, 8)).save(tmp_path / "s.png")
    f = tmp_path / "r.yaml"
    f.write_text(json.dumps({"version": 1, "id": "r", "hero": {"stance": "s.png"}, "moves": {"fall": {"told": 3.0, "words": "Falls down.", **move}}}))
    return str(f)


def test_a_move_can_be_told_in_words_alone(tmp_path):
    m = load(reactions(tmp_path, ends="free"))
    p = plan(m["moves"]["fall"])
    assert m["only_moves"] and [k["pose"] for k in p["keys"]] == ["stance"] and p["frames"] == 92
    assert [k["pose"] for k in plan(load(reactions(tmp_path))["moves"]["fall"])["keys"]] == ["stance", "stance"]
    with pytest.raises(ManifestError, match="told"):
        load(reactions(tmp_path, told=30))
    with pytest.raises(ManifestError, match="arms"):
        load(reactions(tmp_path, arms="loose"))


def test_a_flaw_in_the_mesh_is_no_opening():
    V, F = tube(0.15, n=60, rows=40)
    assert not oc.rim(V, F, 0.08)[(V[:, 1] > 0.2) & (V[:, 1] < 0.8) & (np.abs(V[:, 0]) > 0.05)].any()
    holed = np.delete(F, 2000, 0)
    assert oc.rim(V, holed).sum() > oc.rim(V, F).sum() and oc.rim(V, holed, 0.08).sum() == oc.rim(V, F, 0.08).sum()


def test_a_copied_work_folder_is_not_made_again():
    import inspect

    from lumina_compiler import attack
    assert "sha256" in inspect.getsource(attack.move) and "st_mtime" not in inspect.getsource(attack.move)


def test_a_garment_that_is_not_there_is_named_together_with_those_that_are(monkeypatch):
    import pytest
    from lumina_compiler import outfit_check
    from lumina_compiler.schemas import ManifestError
    monkeypatch.setattr(outfit_check, "worn", lambda folder: ([0], {"garment_vest": {}, "garment_trousers": {}}))
    with pytest.raises(ManifestError, match="--outer.*garment_trousers, garment_vest"):
        outfit_check.moving("anywhere")
