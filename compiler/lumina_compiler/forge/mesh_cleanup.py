# SPDX-License-Identifier: MPL-2.0
"""Stage 2b: deterministic clean-up of a generated character mesh.

* load the textured OBJ and weld it to one vertex per (position, uv) pair;
* orient it facing +Z, Y up — `source_forward` names the generator's facing axis, or "auto" decides
  from the feet (toes reach forward of the ankles);
* scale it to the target height, stand it on y = 0 and centre the torso on x = z = 0;
* drop degenerate and unreferenced geometry and report what is left (triangle budget, UV range).

Everything is plain numpy on the mesh, so the same input always gives the same bytes.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import numpy as np

AXES = {"+x": (0, 1.0), "-x": (0, -1.0), "+z": (2, 1.0), "-z": (2, -1.0)}


@dataclass
class Mesh:
    pos: np.ndarray                    # (V,3) float64
    uv: np.ndarray                     # (V,2) float64, glTF convention (v down from the top)
    tris: np.ndarray                   # (F,3) int64
    texture: Optional[str] = None      # albedo image path
    info: Dict[str, Any] = field(default_factory=dict)


def load_obj(path: str) -> Mesh:
    vs, vts, faces = [], [], []
    mtl = None
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("v "):
                vs.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("vt "):
                vts.append([float(x) for x in line.split()[1:3]])
            elif line.startswith("f "):
                corners = []
                for tok in line.split()[1:]:
                    parts = tok.split("/")
                    vi = int(parts[0])
                    ti = int(parts[1]) if len(parts) > 1 and parts[1] else 0
                    corners.append((vi, ti))
                for k in range(1, len(corners) - 1):          # fan-triangulate polygons
                    faces.append([corners[0], corners[k], corners[k + 1]])
            elif line.startswith("mtllib "):
                mtl = line.split(None, 1)[1].strip()
    v = np.array(vs, dtype=np.float64)
    vt = np.array(vts, dtype=np.float64) if vts else np.zeros((1, 2))
    f = np.array(faces, dtype=np.int64)                        # (F,3,2), 1-based (negative = relative)
    vi = np.where(f[..., 0] < 0, len(v) + f[..., 0], f[..., 0] - 1)
    ti = np.where(f[..., 1] < 0, len(vt) + f[..., 1], np.maximum(f[..., 1] - 1, 0))
    pairs = np.stack([vi.reshape(-1), ti.reshape(-1)], axis=1)
    uniq, inv = np.unique(pairs, axis=0, return_inverse=True)
    pos = v[uniq[:, 0]]
    uv = vt[uniq[:, 1]].copy()
    uv[:, 1] = 1.0 - uv[:, 1]                                  # OBJ v up -> glTF v down
    texture = None
    if mtl:
        mtl_path = os.path.join(os.path.dirname(path), mtl)
        if os.path.isfile(mtl_path):
            for line in open(mtl_path, encoding="utf-8", errors="replace"):
                if line.strip().lower().startswith("map_kd"):
                    texture = os.path.join(os.path.dirname(path), line.split(None, 1)[1].strip())
                    break
    return Mesh(pos=pos, uv=uv, tris=inv.reshape(-1, 3).astype(np.int64), texture=texture)


def rotation_to_forward(source_forward: str) -> np.ndarray:
    """Rotation about Y taking the generator's facing axis to +Z."""
    ang = {("+z"): 0.0, ("-z"): np.pi, ("+x"): -np.pi / 2, ("-x"): np.pi / 2}[source_forward]
    c, s = np.cos(ang), np.sin(ang)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _band(pos: np.ndarray, tris: Optional[np.ndarray], y0: float, y1: float) -> np.ndarray:
    """Vertices of the triangles overlapping the height band (all vertices in it without tris) —
    a sparse mesh can have long triangles crossing a band with no vertex inside it."""
    if tris is None:
        return pos[(pos[:, 1] > y0) & (pos[:, 1] < y1)]
    ty = pos[tris][:, :, 1]
    hit = (ty.min(axis=1) < y1) & (ty.max(axis=1) > y0)
    return pos[np.unique(tris[hit])]


def feet_point_forward(pos: np.ndarray, tris: Optional[np.ndarray] = None) -> float:
    """How far (metres per metre of height) the toes reach in front of the ankles along +Z; positive
    when the character faces +Z. Uses the soles (lowest 3%) against the ankles (6-10% of height)."""
    y = pos[:, 1]
    lo, h = y.min(), y.max() - y.min()
    sole = _band(pos, tris, lo - 1.0, lo + 0.03 * h)
    ankle = _band(pos, tris, lo + 0.06 * h, lo + 0.10 * h)
    # the ankle band also catches the soles' top edge on a coarse mesh: keep the parts above them
    ankle = ankle[ankle[:, 1] > lo + 0.03 * h] if (ankle[:, 1] > lo + 0.03 * h).sum() >= 3 else ankle
    if len(sole) < 3 or len(ankle) < 3:
        return 0.0
    # the toe tip, not the centroid: heels also stick out behind the ankle, a little
    return float((np.percentile(sole[:, 2], 95) - np.percentile(ankle[:, 2], 95)) / max(h, 1e-6))


def remove_degenerate(mesh: Mesh, min_area: float = 1e-12) -> int:
    p = mesh.pos[mesh.tris]
    area = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    dup = (mesh.tris[:, 0] == mesh.tris[:, 1]) | (mesh.tris[:, 1] == mesh.tris[:, 2]) | (mesh.tris[:, 0] == mesh.tris[:, 2])
    keep = (area > min_area) & ~dup
    mesh.tris = mesh.tris[keep]
    used = np.unique(mesh.tris)
    remap = np.full(len(mesh.pos), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    mesh.pos, mesh.uv, mesh.tris = mesh.pos[used], mesh.uv[used], remap[mesh.tris]
    return int((~keep).sum())


def cleanup(mesh: Mesh, height: float = 1.65, source_forward: str = "auto", min_tris: int = 25000,
            max_tris: int = 50000) -> Dict[str, Any]:
    """In place; returns a report. Raises ValueError when the mesh cannot be made usable."""
    rep: Dict[str, Any] = {"input_vertices": int(len(mesh.pos)), "input_triangles": int(len(mesh.tris))}
    rep["degenerate_removed"] = remove_degenerate(mesh)
    if len(mesh.tris) == 0:
        raise ValueError("mesh has no usable triangles")
    if source_forward == "auto":
        best = max(AXES, key=lambda a: feet_point_forward(mesh.pos @ rotation_to_forward(a).T, mesh.tris))
        rep["source_forward_detected"] = best
        source_forward = best
    mesh.pos = mesh.pos @ rotation_to_forward(source_forward).T
    rep["source_forward"] = source_forward
    y0, y1 = mesh.pos[:, 1].min(), mesh.pos[:, 1].max()
    if y1 - y0 <= 0:
        raise ValueError("mesh has zero height")
    mesh.pos *= height / (y1 - y0)
    mesh.pos[:, 1] -= mesh.pos[:, 1].min()
    torso = mesh.pos[(mesh.pos[:, 1] > 0.45 * height) & (mesh.pos[:, 1] < 0.70 * height)]
    centre = np.median(torso if len(torso) else mesh.pos, axis=0)
    mesh.pos[:, 0] -= centre[0]
    mesh.pos[:, 2] -= centre[2]
    rep["feet_forward"] = round(feet_point_forward(mesh.pos, mesh.tris), 4)
    rep["height"] = round(float(mesh.pos[:, 1].max()), 5)
    rep["min_y"] = round(float(mesh.pos[:, 1].min()), 6)
    rep["triangles"] = int(len(mesh.tris))
    rep["vertices"] = int(len(mesh.pos))
    rep["triangle_budget_ok"] = bool(min_tris <= len(mesh.tris) <= max_tris)
    rep["uv_in_range"] = bool(np.all((mesh.uv >= -1e-4) & (mesh.uv <= 1 + 1e-4)))
    rep["bounds"] = [[round(float(v), 4) for v in mesh.pos.min(axis=0)], [round(float(v), 4) for v in mesh.pos.max(axis=0)]]
    return rep
