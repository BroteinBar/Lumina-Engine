# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import numpy as np
from vrm_fixtures import _box

from lumina_compiler.inner_ink import ILM_SIZE, bake_ilm, edge_segments, feature_edges
from lumina_compiler.smooth_normals import weld_groups


def _fold(angle_deg):
    """Two unit quads sharing the x axis, the second bent by `angle_deg` (dihedral = angle)."""
    a = np.radians(angle_deg)
    pos = np.array([[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1],
                    [0, 0, 0], [1, 0, 0], [1, -np.sin(a), -np.cos(a)], [0, -np.sin(a), -np.cos(a)]], dtype=float)
    tris = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7]])
    uv = pos[:, [0, 2]] * 0.4 + 0.3
    return pos, tris, uv


def _interior_flags(pos, tris, mats=None):
    groups, _ = weld_groups(pos)
    mats = np.zeros(len(tris), dtype=int) if mats is None else mats
    e = feature_edges(pos, tris, groups, mats)
    shared = ~e["hem"]
    return e, shared


def test_crease_threshold_is_38_degrees():
    for angle, expect in ((30.0, False), (45.0, True), (90.0, True)):
        pos, tris, _uv = _fold(angle)
        e, shared = _interior_flags(pos, tris)
        # the shared hinge edge: occurrences that are not hems and not quad diagonals
        hinge = shared & e["crease"]
        assert bool(hinge.any()) == expect, angle


def test_cube_edges_are_creases_and_diagonals_are_not():
    pos, _n, _uv, tris, _ = _box((0, 0, 0), (1, 1, 1), 0)
    e, _ = _interior_flags(pos, tris)
    assert e["crease"].sum() == 24, "12 cube edges x 2 face occurrences"
    assert not e["hem"].any() and not e["seam"].any()


def test_open_hems_and_material_seams():
    pos, tris, _uv = _fold(0.0)  # flat
    e, _ = _interior_flags(pos, tris)
    assert not e["crease"].any()
    assert e["hem"].sum() == 6, "open border of the 2x1 sheet"
    e2, _ = _interior_flags(pos, tris, mats=np.array([0, 0, 1, 1]))
    assert e2["seam"].sum() == 2, "the shared edge between the two materials"


def test_ilm_bake_draws_lines_and_masks():
    pos, _n, uv, tris, _ = _box((0, 0, 0), (1, 1, 1), 0)
    groups, _ = weld_groups(pos)
    e = feature_edges(pos, tris, groups, np.zeros(len(tris), dtype=int))
    segs = edge_segments(uv, tris, e, np.ones(len(tris), dtype=bool))
    ilm = bake_ilm("cloth", pos, uv, tris, np.zeros(len(pos)), segs)
    assert ilm.shape == (ILM_SIZE, ILM_SIZE, 4)
    assert (ilm[..., 0] > 0.5).mean() > 0.002, "crease ink was rasterised"
    assert ilm[..., 3].max() == 1.0, "rim allowed on cloth"
    eye = bake_ilm("eye", pos, uv, tris, np.zeros(len(pos)), segs)
    assert eye[..., 0].max() == 0.0, "eyes never get inner ink"
    again = bake_ilm("cloth", pos, uv, tris, np.zeros(len(pos)), segs)
    assert np.array_equal(ilm, again)


def _cylinder(sides=8, split=False):
    """Low-poly cylinder: faces meet at 360/sides degrees. Smooth-shaded unless split."""
    ang = np.arange(sides) * 2 * np.pi / sides
    ring = lambda y: np.stack([np.cos(ang), np.full(sides, y), np.sin(ang)], axis=1)
    pos = np.concatenate([ring(0.0), ring(1.0)])
    nrm = np.concatenate([ring(0.0) * [1, 0, 1], ring(0.0) * [1, 0, 1]])
    tris = []
    for i in range(sides):
        a, b, c, d = i, (i + 1) % sides, i + sides, (i + 1) % sides + sides
        tris += [[a, c, b], [b, c, d]]
    tris = np.array(tris)
    if split:  # hard edges: every triangle gets its own flat-normal vertices
        p = pos[tris].reshape(-1, 3)
        fn = np.cross(p[1::3] - p[0::3], p[2::3] - p[0::3])
        fn /= np.linalg.norm(fn, axis=1, keepdims=True)
        return p, np.repeat(fn, 3, axis=0), np.arange(len(p)).reshape(-1, 3)
    return pos, nrm, tris


def test_smooth_shaded_limb_is_not_inked_but_hard_edges_are():
    """A smooth-shaded 8-sided limb meets at 45 degrees everywhere; only artist hard edges ink."""
    for split, expect in ((False, False), (True, True)):
        pos, nrm, tris = _cylinder(split=split)
        groups, _ = weld_groups(pos)
        e = feature_edges(pos, tris, groups, np.zeros(len(tris), dtype=int), crease_degrees=38.0, normals=nrm)
        assert bool(e["crease"].any()) == expect, split


def test_per_face_crease_thresholds():
    pos, tris, _uv = _fold(45.0)
    groups, _ = weld_groups(pos)
    mats = np.zeros(len(tris), dtype=int)
    skin = feature_edges(pos, tris, groups, mats, face_crease_degrees=np.full(len(tris), 50.0))
    cloth = feature_edges(pos, tris, groups, mats, face_crease_degrees=np.full(len(tris), 38.0))
    assert not skin["crease"].any() and cloth["crease"].any()
