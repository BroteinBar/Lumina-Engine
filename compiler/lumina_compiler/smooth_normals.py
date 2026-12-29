# SPDX-License-Identifier: MPL-2.0
"""Smoothed outline normals, tangents and per-vertex anime control weights.

The inverted-hull outline needs one normal per *position*, not per split vertex: a UV seam or a
hard edge splits a vertex into copies with different normals, and pushing those copies apart along
their own normals tears the hull open ("cracks"). So vertices are welded purely by position, the
welded normal is the angle-weighted average of every incident face, and the result is stored in
each split vertex.

The welded normal cannot be stored in model space: Godot skins VERTEX/NORMAL/TANGENT/BINORMAL on the
GPU but not UV2 or COLOR, so a model-space vector stops matching the surface the moment a bone
bends. Instead it is expressed in the vertex's own tangent frame (T, B, N), octahedral-encoded to
two numbers and written to TEXCOORD_1; the outline shader rebuilds it from the *skinned* frame.
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np

WELD_EPSILON = 1e-5


# ------------------------------------------------------------------------- octahedral mapping

def oct_encode(n: np.ndarray) -> np.ndarray:
    """Unit vectors (N,3) -> octahedral coordinates in [-1,1]^2 (N,2)."""
    n = np.asarray(n, dtype=np.float64)
    l1 = np.abs(n).sum(axis=1, keepdims=True)
    l1[l1 == 0] = 1.0
    p = n / l1
    xy = p[:, :2].copy()
    neg = p[:, 2] < 0
    sx = np.where(xy[neg, 0] >= 0, 1.0, -1.0)
    sy = np.where(xy[neg, 1] >= 0, 1.0, -1.0)
    fx = (1.0 - np.abs(xy[neg, 1])) * sx
    fy = (1.0 - np.abs(xy[neg, 0])) * sy
    xy[neg, 0] = fx
    xy[neg, 1] = fy
    return xy


def oct_decode(e: np.ndarray) -> np.ndarray:
    """Octahedral coordinates (N,2) in [-1,1]^2 -> unit vectors (N,3). Mirrors the shader."""
    e = np.asarray(e, dtype=np.float64)
    n = np.stack([e[:, 0], e[:, 1], 1.0 - np.abs(e[:, 0]) - np.abs(e[:, 1])], axis=1)
    t = np.maximum(-n[:, 2], 0.0)
    n[:, 0] += np.where(n[:, 0] >= 0, -t, t)
    n[:, 1] += np.where(n[:, 1] >= 0, -t, t)
    return _normalize(n)


def _normalize(v: np.ndarray, fallback: Optional[np.ndarray] = None) -> np.ndarray:
    length = np.linalg.norm(v, axis=1, keepdims=True)
    out = v / np.where(length > 1e-12, length, 1.0)
    if fallback is not None:
        bad = length[:, 0] <= 1e-12
        out[bad] = fallback[bad]
    return out


# ------------------------------------------------------------------------------- welding

def weld_groups(positions: np.ndarray, eps: float = WELD_EPSILON) -> Tuple[np.ndarray, int]:
    """Group ids per vertex: vertices whose positions agree to `eps` share a group.

    Quantised to an eps grid; deterministic because np.unique sorts the keys."""
    q = np.round(np.asarray(positions, dtype=np.float64) / eps).astype(np.int64)
    _keys, inverse = np.unique(q, axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    return inverse, int(inverse.max() + 1) if len(inverse) else 0


def face_normals_and_angles(positions: np.ndarray, tris: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unit face normals (F,3), corner angles (F,3) and a validity mask (F,)."""
    p = np.asarray(positions, dtype=np.float64)
    a, b, c = p[tris[:, 0]], p[tris[:, 1]], p[tris[:, 2]]
    cross = np.cross(b - a, c - a)
    area2 = np.linalg.norm(cross, axis=1)
    valid = area2 > 1e-14
    fn = cross / np.where(area2 > 1e-14, area2, 1.0)[:, None]

    def angle(u, v):
        nu = np.linalg.norm(u, axis=1)
        nv = np.linalg.norm(v, axis=1)
        d = np.einsum("ij,ij->i", u, v) / np.maximum(nu * nv, 1e-20)
        return np.arccos(np.clip(d, -1.0, 1.0))

    angles = np.stack([angle(b - a, c - a), angle(a - b, c - b), angle(a - c, b - c)], axis=1)
    return fn, angles, valid


def angle_weighted_normals(positions: np.ndarray, tris: np.ndarray, groups: Optional[np.ndarray] = None,
                           reference: Optional[np.ndarray] = None) -> np.ndarray:
    """Angle-weighted vertex normals accumulated over weld `groups` (or per vertex).

    With a `reference` normal per vertex, a group whose contributions cancel out (the two sides of
    coincident back-to-back sheets welded together: the summed normal is under 1% of the summed
    weights) or that points against a vertex's own shading normal is re-solved for that vertex
    from only the faces that agree with it. A knife edge or needle tip (a blade's front and back
    faces meeting) is not cancellation — its welded normal is small but points out of the edge, and
    is kept so the hull stays closed along it."""
    n_vert = len(positions)
    if groups is None:
        groups = np.arange(n_vert)
    n_groups = int(groups.max()) + 1 if n_vert else 0
    fn, angles, valid = face_normals_and_angles(positions, tris)
    fn_v = fn[valid]
    tri_v = tris[valid]
    ang_v = angles[valid]
    acc = np.zeros((n_groups, 3))
    weight = np.zeros(n_groups)
    for k in range(3):
        np.add.at(acc, groups[tri_v[:, k]], fn_v * ang_v[:, k:k + 1])
        np.add.at(weight, groups[tri_v[:, k]], ang_v[:, k])
    strength = np.linalg.norm(acc, axis=1) / np.maximum(weight, 1e-20)
    out = acc[groups]
    fallback = reference if reference is not None else np.tile([0.0, 1.0, 0.0], (n_vert, 1))
    out = _normalize(out, fallback)
    if reference is not None and len(tri_v):
        ref = _normalize(np.asarray(reference, dtype=np.float64), fallback)
        agree = np.einsum("ij,ij->i", out, ref)
        bad = np.nonzero((strength[groups] < 0.01) | (agree < -0.3))[0]
        if len(bad):
            corner_group = groups[tri_v].reshape(-1)
            corner_face = np.repeat(np.arange(len(tri_v)), 3)
            corner_angle = ang_v.reshape(-1)
            order = np.argsort(corner_group, kind="stable")
            sorted_groups = corner_group[order]
            for v in bad:
                g = groups[v]
                lo = np.searchsorted(sorted_groups, g, side="left")
                hi = np.searchsorted(sorted_groups, g, side="right")
                sel = order[lo:hi]
                faces = corner_face[sel]
                fnorm = fn_v[faces]
                keep = fnorm @ ref[v] > 0.0
                if keep.any():
                    s = (fnorm[keep] * corner_angle[sel][keep][:, None]).sum(axis=0)
                    ln = np.linalg.norm(s)
                    out[v] = s / ln if ln > 1e-12 else ref[v]
                else:
                    out[v] = ref[v]
    return out


# ------------------------------------------------------------------------------- tangents

def generate_tangents(positions: np.ndarray, normals: np.ndarray, uvs: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Per-vertex tangents (N,4) in the glTF/MikkTSpace layout: xyz orthonormal to the normal,
    w = +-1 handedness with bitangent = cross(N, T.xyz) * w.

    Accumulates per-triangle UV-gradient tangents per split vertex (so UV seams keep their own
    frames), then Gram-Schmidt orthonormalises. Degenerate UVs fall back to a stable axis."""
    p = np.asarray(positions, dtype=np.float64)
    n = _normalize(np.asarray(normals, dtype=np.float64))
    uv = np.asarray(uvs, dtype=np.float64)
    i0, i1, i2 = tris[:, 0], tris[:, 1], tris[:, 2]
    e1 = p[i1] - p[i0]
    e2 = p[i2] - p[i0]
    d1 = uv[i1] - uv[i0]
    d2 = uv[i2] - uv[i0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    ok = np.abs(det) > 1e-20
    r = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    sdir = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * r[:, None]
    tdir = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * r[:, None]
    tan1 = np.zeros_like(p)
    tan2 = np.zeros_like(p)
    for k in range(3):
        np.add.at(tan1, tris[:, k], sdir)
        np.add.at(tan2, tris[:, k], tdir)
    t = tan1 - n * np.einsum("ij,ij->i", n, tan1)[:, None]
    # fallback axis: anything not parallel to the normal
    axis = np.where(np.abs(n[:, 0:1]) < 0.9, np.array([[1.0, 0.0, 0.0]]), np.array([[0.0, 1.0, 0.0]]))
    alt = axis - n * np.einsum("ij,ij->i", n, axis)[:, None]
    t = _normalize(t, _normalize(alt))
    w = np.where(np.einsum("ij,ij->i", np.cross(n, t), tan2) < 0.0, -1.0, 1.0)
    return np.concatenate([t, w[:, None]], axis=1)


def bitangents(normals: np.ndarray, tangents: np.ndarray) -> np.ndarray:
    return np.cross(normals, tangents[:, :3]) * tangents[:, 3:4]


def encode_tangent_space(smooth: np.ndarray, normals: np.ndarray, tangents: np.ndarray) -> np.ndarray:
    """Model-space smoothed normals -> TEXCOORD_1 values in [0,1]^2 (oct(n_ts) * 0.5 + 0.5)."""
    n = _normalize(np.asarray(normals, dtype=np.float64))
    t = np.asarray(tangents[:, :3], dtype=np.float64)
    b = bitangents(n, tangents)
    s = _normalize(np.asarray(smooth, dtype=np.float64))
    n_ts = np.stack([np.einsum("ij,ij->i", s, t), np.einsum("ij,ij->i", s, b), np.einsum("ij,ij->i", s, n)], axis=1)
    return oct_encode(_normalize(n_ts)) * 0.5 + 0.5


def decode_tangent_space(uv2: np.ndarray, normals: np.ndarray, tangents: np.ndarray) -> np.ndarray:
    """Inverse of encode_tangent_space, exactly as the outline shader does it."""
    n_ts = oct_decode(np.asarray(uv2, dtype=np.float64) * 2.0 - 1.0)
    n = _normalize(np.asarray(normals, dtype=np.float64))
    t = np.asarray(tangents[:, :3], dtype=np.float64)
    b = bitangents(n, tangents)
    return _normalize(t * n_ts[:, 0:1] + b * n_ts[:, 1:2] + n * n_ts[:, 2:3])


# ---------------------------------------------------------------------------- cavity / AO

def cavity(positions: np.ndarray, tris: np.ndarray, smooth: np.ndarray, groups: np.ndarray) -> np.ndarray:
    """Concavity per vertex in [-1,1]: mean of dot(normalize(neighbour - p), n) over welded edges.

    Positive = the neighbourhood rises above the tangent plane (a crease or cavity)."""
    p = np.asarray(positions, dtype=np.float64)
    edges = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]], axis=0)
    edges = np.concatenate([edges, edges[:, ::-1]], axis=0)
    d = p[edges[:, 1]] - p[edges[:, 0]]
    d = _normalize(d)
    dots = np.einsum("ij,ij->i", d, smooth[edges[:, 0]])
    n_groups = int(groups.max()) + 1 if len(groups) else 0
    total = np.zeros(n_groups)
    count = np.zeros(n_groups)
    np.add.at(total, groups[edges[:, 0]], dots)
    np.add.at(count, groups[edges[:, 0]], 1.0)
    mean = total / np.maximum(count, 1.0)
    return np.clip(mean[groups], -1.0, 1.0)


def control_colors(outline: np.ndarray, zpush: np.ndarray, shadow_bias: np.ndarray, ao: np.ndarray) -> np.ndarray:
    """Pack the four anime control channels into COLOR_0 (float RGBA), clamped to [0,1]."""
    c = np.stack([outline, zpush, shadow_bias, ao], axis=1).astype(np.float64)
    return np.clip(c, 0.0, 1.0).astype(np.float32)


def ao_from_cavity(cav: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(ao_cavity, cel_shadow_bias) from concavity. AO never drops below 0.4 so cavities darken
    without going muddy; only deep creases get a forced-shadow bias."""
    c = np.clip(cav, 0.0, 1.0)
    ao = 1.0 - np.clip(c * 2.0, 0.0, 1.0) * 0.6
    bias = np.clip((c - 0.35) * 2.0, 0.0, 1.0) * 0.5
    return ao, bias


def summarize(arr: np.ndarray) -> Dict[str, float]:
    return {"min": float(np.min(arr)), "max": float(np.max(arr)), "mean": float(np.mean(arr))}
