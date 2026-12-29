# SPDX-License-Identifier: MPL-2.0
"""Anime face lighting: the Face Shadow SDF and the ellipsoidal head-normal transfer.

A real face mesh lit by its own normals throws polygon shadows under the nose and across the
cheeks — the single clearest "this is 3D" tell. Lumina replaces face lighting with a map:

* `bake_face_sdf` writes a 256x256 greyscale map in the face's UV space whose value is 1.0 on the
  facial centreline and falls to 0.0 at the cheek silhouette, with a slightly earlier fall-off on
  the lower cheek so the shadow arrives as a crescent. The shader compares it to the light's
  horizontal angle in head space (which side of the face a texel is on comes from the head basis,
  not the UV layout, so atlased or mirrored face UVs still work), so the terminator is always a
  clean illustrated shape at any yaw.
* `transfer_head_normals` blends face normals toward an ellipsoid fitted to the face so rim light
  and vertical light changes read as one smooth surface rather than nose and lip facets.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from .raster import box_blur, dilate, raster_triangles

SDF_SIZE = 256


@dataclass
class FaceFrame:
    """Frontal head space for a +Z facing model (x = character's left, y = up)."""
    center: np.ndarray          # face centre (x, y at eye height, z at the head's mid-depth)
    half_width: float           # cheek silhouette distance from the centreline
    half_height: float
    radii: np.ndarray           # ellipsoid radii for the normal transfer
    eye_y: float
    front_z: float              # nose-tip depth

    def frontal(self, positions: np.ndarray) -> np.ndarray:
        """(N,3) -> (N,2) normalised frontal coordinates, |x| = 1 at the cheek silhouette."""
        p = np.asarray(positions, dtype=np.float64)
        x = (p[:, 0] - self.center[0]) / max(self.half_width, 1e-6)
        y = (p[:, 1] - self.center[1]) / max(self.half_height, 1e-6)
        return np.stack([x, y], axis=1)

    def frontness(self, positions: np.ndarray) -> np.ndarray:
        """0 behind the head's mid-depth, 1 at the nose tip."""
        p = np.asarray(positions, dtype=np.float64)
        depth = max(self.front_z - self.center[2], 1e-6)
        return np.clip((p[:, 2] - self.center[2]) / depth, 0.0, 1.0)

    def to_json(self) -> dict:
        return {"center": [round(float(v), 5) for v in self.center], "half_width": round(self.half_width, 5),
                "half_height": round(self.half_height, 5), "eye_y": round(self.eye_y, 5),
                "front_z": round(self.front_z, 5)}


def fit_face_frame(face_positions: np.ndarray, head_pos: Sequence[float], eye_offset: Sequence[float]) -> FaceFrame:
    """Fit the frontal frame from the face-skin vertices plus the head bone and VRM eye offset."""
    p = np.asarray(face_positions, dtype=np.float64)
    head = np.asarray(head_pos, dtype=np.float64)
    eye_y = float(head[1] + eye_offset[1])
    lo = p.min(axis=0)
    hi = p.max(axis=0)
    cx = float(head[0])
    mid_z = float((lo[2] + hi[2]) * 0.5)
    front = p[p[:, 2] >= mid_z]
    if len(front) < 3:
        front = p
    half_w = float(np.percentile(np.abs(front[:, 0] - cx), 97)) or float((hi[0] - lo[0]) * 0.5)
    half_h = float(max(hi[1] - eye_y, eye_y - lo[1], 1e-3))
    radii = np.maximum((hi - lo) * 0.5, 1e-3)
    center = np.array([cx, eye_y, mid_z])
    return FaceFrame(center=center, half_width=half_w, half_height=half_h, radii=radii, eye_y=eye_y,
                     front_z=float(hi[2]))


def sdf_shape(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The illustrated shadow-progression shape in frontal face space.

    x = distance from the centreline (0) to the cheek silhouette (1); y = height from eye level in
    face half-heights (+ up). Every threshold contour of this function is a terminator the shader can
    show, so its shape *is* the drawing: a plain 1 - x map gives a ruler-straight vertical line
    across the face at every light angle. Shaping x by a height-dependent exponent keeps the ends
    fixed (1 on the centreline, 0 at the silhouette) while bending the contours:
    * a lobe under the eye: the cheekbone stays lit longer, so the far-cheek shadow is a crescent;
    * a notch at eye level: the shadow tucks into the eye socket beside the nose bridge;
    * an earlier fall-off along the jaw, so the chin turns away from the light first.
    """
    x = np.clip(x, 0.0, 1.0)
    cheek = np.exp(-((y + 0.4) / 0.36) ** 2)
    socket = np.exp(-((y - 0.02) / 0.2) ** 2)
    jaw = np.clip((-y - 0.55) / 0.4, 0.0, 1.0)
    k = np.maximum(1.0 + 0.75 * cheek - 0.15 * socket - 0.4 * jaw, 0.35)
    return (1.0 - x ** k) ** 1.4


def sdf_values(frame: FaceFrame, positions: np.ndarray) -> np.ndarray:
    """Per-vertex SDF value: 1 on the centreline -> 0 at the cheek silhouette (see sdf_shape)."""
    f = frame.frontal(positions)
    return np.clip(sdf_shape(np.abs(f[:, 0]), f[:, 1]), 0.0, 1.0)


def face_uv_rect(uvs: np.ndarray, pad: float = 2.0 / SDF_SIZE) -> Optional[list]:
    """[u0, v0, w, h] of the face UV island, or None when it already spans the whole 0..1 square."""
    lo = np.clip(uvs.min(axis=0) - pad, 0.0, 1.0)
    hi = np.clip(uvs.max(axis=0) + pad, 0.0, 1.0)
    if lo[0] <= 0.01 and lo[1] <= 0.01 and hi[0] >= 0.99 and hi[1] >= 0.99:
        return None
    return [round(float(lo[0]), 6), round(float(lo[1]), 6), round(float(hi[0] - lo[0]), 6), round(float(hi[1] - lo[1]), 6)]


def bake_face_sdf(frame: FaceFrame, positions: np.ndarray, uvs: np.ndarray, tris: np.ndarray,
                  rect: Optional[list] = None, size: int = SDF_SIZE) -> np.ndarray:
    """(size,size) float map in [0,1], laid out over `rect` of the face UV space."""
    uv = np.asarray(uvs, dtype=np.float64)
    if rect is not None:
        u0, v0, w, h = rect
        uv = (uv - np.array([u0, v0])) / np.array([max(w, 1e-9), max(h, 1e-9)])
    vals = sdf_values(frame, positions)
    coverage = np.zeros((size, size), dtype=bool)
    img = raster_triangles(size, uv, tris, vals, coverage=coverage)
    img = dilate(img, coverage, iterations=size // 8)
    img = box_blur(img[..., 0], 1)
    return np.clip(img, 0.0, 1.0)


def transfer_head_normals(frame: FaceFrame, positions: np.ndarray, normals: np.ndarray, weight: float = 0.85) -> np.ndarray:
    """Blend normals toward the fitted ellipsoid's normals; strongest on the front of the face."""
    p = np.asarray(positions, dtype=np.float64)
    n = np.asarray(normals, dtype=np.float64)
    c = np.array([frame.center[0], frame.center[1], frame.center[2]])
    r = frame.radii
    ne = (p - c) / (r * r)
    ne /= np.maximum(np.linalg.norm(ne, axis=1, keepdims=True), 1e-12)
    w = weight * frame.frontness(p)[:, None]
    out = n * (1.0 - w) + ne * w
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)
    return out
