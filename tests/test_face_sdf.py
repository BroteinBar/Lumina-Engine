# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import numpy as np
import pytest
from vrm_fixtures import HEAD_CENTER, _sphere

from lumina_compiler.face_sdf import (SDF_SIZE, bake_face_sdf, face_uv_rect, fit_face_frame, sdf_values,
                                      transfer_head_normals)


def _face(uv_rect=(0.0, 0.0, 1.0, 1.0)):
    pos, nrm, uv, tris, _ = _sphere(HEAD_CENTER, 0.1, 0.25, 2.2, 16, 24, lambda p: 0, uv_rect=uv_rect, z_min=0.0)
    return pos, nrm, uv, tris


def _frame(pos):
    return fit_face_frame(pos, HEAD_CENTER - np.array([0, 0.07, 0]), [0, 0.07, 0.09])


def test_sdf_values_centreline_to_silhouette():
    pos, _n, _uv, _t = _face()
    f = _frame(pos)
    pts = np.array([[0.0, f.eye_y, 0.1], [f.half_width, f.eye_y, 0.0], [-f.half_width, f.eye_y, 0.0]]) + [f.center[0], 0, 0]
    v = sdf_values(f, pts)
    assert v[0] == pytest.approx(1.0)
    assert v[1] == pytest.approx(0.0, abs=1e-9) and v[2] == pytest.approx(0.0, abs=1e-9)


def test_face_sdf_bake_is_256_deterministic_and_symmetric():
    pos, _n, uv, tris = _face()
    f = _frame(pos)
    a = bake_face_sdf(f, pos, uv, tris)
    b = bake_face_sdf(f, pos, uv, tris)
    assert a.shape == (SDF_SIZE, SDF_SIZE)
    assert np.array_equal(a, b)
    assert 0.0 <= a.min() and a.max() <= 1.0
    row = a[SDF_SIZE // 3]
    # the sphere's UV u runs across the face: centre column bright, silhouette columns dark
    assert row[SDF_SIZE // 2] > 0.9 and row[2] < 0.15 and row[-3] < 0.15
    # left/right symmetry of a symmetric face (UV u is mirrored about the centreline)
    assert np.abs(a - a[:, ::-1]).mean() < 0.02


def test_face_uv_rect():
    pos, _n, uv, _t = _face()
    assert face_uv_rect(uv) is None
    _p, _n2, uv2, _t2 = _face(uv_rect=(0.25, 0.5, 0.25, 0.25))
    rect = face_uv_rect(uv2)
    assert rect[0] == pytest.approx(0.25 - 2 / 256, abs=1e-6) and rect[2] == pytest.approx(0.25 + 4 / 256, abs=1e-6)


def test_ellipsoid_head_normal_transfer():
    pos, nrm, _uv, _t = _face()
    noisy = nrm + np.random.default_rng(3).normal(scale=0.3, size=nrm.shape)
    noisy /= np.linalg.norm(noisy, axis=1, keepdims=True)
    f = _frame(pos)
    out = transfer_head_normals(f, pos, noisy)
    assert np.allclose(np.linalg.norm(out, axis=1), 1.0)
    front = f.frontness(pos) > 0.8
    err_before = np.arccos(np.clip((noisy[front] * nrm[front]).sum(1), -1, 1)).mean()
    err_after = np.arccos(np.clip((out[front] * nrm[front]).sum(1), -1, 1)).mean()
    assert err_after < err_before * 0.5, "front of the face is smoothed toward the head ellipsoid"
    np.testing.assert_allclose(transfer_head_normals(f, pos, noisy, weight=0.0), noisy, atol=1e-12)


def test_sdf_shape_is_a_crescent_not_a_straight_line():
    """The terminator for a given light angle must bend (cheek lobe under the eye, earlier jaw),
    otherwise every light angle draws a ruler-straight line down the face."""
    from lumina_compiler.face_sdf import sdf_shape
    xs = np.linspace(0, 1, 2001)
    def boundary(y, m=0.6):  # far-side terminator for light angle s = m / 2
        return xs[np.argmin(np.abs(sdf_shape(xs, np.full_like(xs, y)) - m))]
    forehead, cheek, jaw = boundary(0.4), boundary(-0.4), boundary(-0.9)
    assert cheek > forehead + 0.08, "the lit cheek lobe reaches further toward the far silhouette"
    assert jaw < cheek - 0.08, "the jaw turns into shadow earlier than the cheek"
    for y in (0.4, -0.4, -0.9):
        assert sdf_shape(np.array([0.0]), np.array([y]))[0] == pytest.approx(1.0)
        assert sdf_shape(np.array([1.0]), np.array([y]))[0] == pytest.approx(0.0)
