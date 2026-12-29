# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import numpy as np
from vrm_fixtures import _box

from lumina_compiler.smooth_normals import (angle_weighted_normals, control_colors, decode_tangent_space,
                                            encode_tangent_space, generate_tangents, oct_decode, oct_encode,
                                            weld_groups)


def _unit(rng, n):
    v = rng.normal(size=(n, 3))
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def _angle(a, b):
    return np.arccos(np.clip(np.einsum("ij,ij->i", a, b), -1, 1))


def test_octahedral_round_trip_error():
    rng = np.random.default_rng(7)
    n = _unit(rng, 20000)
    n = np.concatenate([n, np.eye(3), -np.eye(3)])
    e = oct_encode(n)
    assert np.all(np.abs(e) <= 1.0 + 1e-12)
    assert _angle(oct_decode(e), n).max() < 1e-6
    # what the GPU sees: float32 storage in TEXCOORD_1
    uv2 = (e * 0.5 + 0.5).astype(np.float32)
    assert uv2.min() >= 0.0 and uv2.max() <= 1.0
    assert _angle(oct_decode(uv2.astype(np.float64) * 2 - 1), n).max() < 1e-3


def _cube():
    pos, nrm, uv, tris, _ = _box((0, 0, 0), (1, 1, 1), 0)
    return pos, nrm, uv, tris


def test_weld_merges_split_corners():
    pos, nrm, uv, tris = _cube()
    groups, count = weld_groups(pos)
    assert len(pos) == 24 and count == 8


def test_zero_crack_smoothed_normals_on_split_cube():
    pos, nrm, uv, tris = _cube()
    groups, _ = weld_groups(pos)
    smooth = angle_weighted_normals(pos, tris, groups, reference=nrm)
    # every split copy of a corner gets the identical normal -> the hull cannot tear open
    for g in np.unique(groups):
        copies = smooth[groups == g]
        assert np.allclose(copies, copies[0], atol=1e-12)
    # and it is the corner diagonal (angle-weighted: three 90 degree corners)
    np.testing.assert_allclose(np.abs(smooth), 1 / np.sqrt(3), atol=1e-9)
    assert np.all(np.einsum("ij,ij->i", smooth, pos) > 0), "outline normals point outward"


def test_double_sided_sheet_does_not_cancel():
    quad = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
    pos = np.concatenate([quad, quad])
    tris = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6]])
    ref = np.array([[0, 0, 1]] * 4 + [[0, 0, -1]] * 4, dtype=float)
    groups, _ = weld_groups(pos)
    smooth = angle_weighted_normals(pos, tris, groups, reference=ref)
    np.testing.assert_allclose(smooth, ref, atol=1e-9)


def test_tangents_are_orthonormal_with_handedness():
    pos, nrm, uv, tris = _cube()
    t = generate_tangents(pos, nrm, uv, tris)
    assert t.shape == (24, 4)
    assert np.allclose(np.linalg.norm(t[:, :3], axis=1), 1.0)
    assert np.abs(np.einsum("ij,ij->i", t[:, :3], nrm)).max() < 1e-9
    assert set(np.unique(t[:, 3])) <= {-1.0, 1.0}
    mirrored = uv.copy()
    mirrored[:, 0] = 1.0 - mirrored[:, 0]
    t2 = generate_tangents(pos, nrm, mirrored, tris)
    assert np.all(t2[:, 3] == -t[:, 3]), "mirrored UVs flip the tangent-space handedness"


def test_tangent_space_encoding_survives_skinning():
    """Rotate the vertex frame the way GPU skinning does (UV2 untouched): the decoded outline
    normal must rotate with it. This is why the normal is stored in tangent space."""
    pos, nrm, uv, tris = _cube()
    groups, _ = weld_groups(pos)
    smooth = angle_weighted_normals(pos, tris, groups, reference=nrm)
    tan = generate_tangents(pos, nrm, uv, tris)
    uv2 = encode_tangent_space(smooth, nrm, tan).astype(np.float32)
    assert uv2.min() >= 0 and uv2.max() <= 1
    np.testing.assert_allclose(decode_tangent_space(uv2, nrm, tan), smooth, atol=2e-3)
    a = np.radians(70.0)
    rot = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]]) @ \
        np.array([[1, 0, 0], [0, np.cos(0.4), -np.sin(0.4)], [0, np.sin(0.4), np.cos(0.4)]])
    skinned_n = nrm @ rot.T
    skinned_t = np.concatenate([tan[:, :3] @ rot.T, tan[:, 3:]], axis=1)
    decoded = decode_tangent_space(uv2, skinned_n, skinned_t)
    assert _angle(decoded, smooth @ rot.T).max() < 2e-3


def test_control_colors_are_clamped():
    c = control_colors(np.array([1.5, -0.2]), np.array([0.5, 2.0]), np.array([-1.0, 0.3]), np.array([0.2, 9.0]))
    assert c.dtype == np.float32
    assert c.min() >= 0.0 and c.max() <= 1.0
    np.testing.assert_allclose(c[0], [1.0, 0.5, 0.0, 0.2])
