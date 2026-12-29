# SPDX-License-Identifier: CC0-1.0
"""Ilka's blade, one of a pair: short, a little curved, bright steel with a teal wrapped grip and an orange tassel ring. Edge along +Y, metres. Writes blade.glb beside this file."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "compiler"))
import numpy as np

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder

LONG, BASE, BOW = 0.43, 0.075, 0.045                          # tip above the grip, where the blade begins, how far it bows


def bend(y):
    t = np.clip((y - BASE) / (LONG - BASE), 0, 1)
    return BOW * t ** 1.8


def loft(rows):
    """Rings of points, one after the other, closed at both ends."""
    n = len(rows[0])
    V = np.concatenate(rows)
    F = [[i * n + j, (i + 1) * n + j, i * n + (j + 1) % n] for i in range(len(rows) - 1) for j in range(n)]
    F += [[i * n + (j + 1) % n, (i + 1) * n + j, (i + 1) * n + (j + 1) % n] for i in range(len(rows) - 1) for j in range(n)]
    for i, flip in ((0, False), (len(rows) - 1, True)):
        c = len(V)
        V = np.r_[V, rows[i].mean(0)[None]]
        F += [[c, i * n + j, i * n + (j + 1) % n][:: -1 if flip else 1] for j in range(n)]
    return V, np.array(F)


def blade():
    rows = []
    for y in np.r_[np.linspace(BASE, LONG - 0.06, 14), np.linspace(LONG - 0.055, LONG, 7)]:
        t = (y - BASE) / (LONG - BASE)
        wide = 0.0165 * (1 + 0.25 * np.sin(np.pi * min(t * 1.2, 1))) * min(1.0, ((1 - t) / 0.17) ** 0.6 if t > 0.83 else 1.0) + 0.0003
        thick = 0.0042 * (1 - 0.6 * t)
        x = bend(y)
        rows.append(np.array([[x + wide, y, 0], [x + wide * 0.25, y, thick], [x - wide * 0.8, y, thick * 0.8], [x - wide, y, 0], [x - wide * 0.8, y, -thick * 0.8], [x + wide * 0.25, y, -thick]]))
    return loft(rows)


def round_(ys, rs, n=10, x=1.0, z=1.0):
    a = np.arange(n) * 2 * np.pi / n
    return loft([np.c_[r * x * np.cos(a), np.full(n, y), r * z * np.sin(a)] for y, r in zip(ys, rs)])


grip_y = np.linspace(-0.060, 0.056, 25)
PARTS = [("blade_steel_metal", blade(), (0.62, 0.66, 0.70)),
         ("blade_guard_metal", round_([0.056, 0.060, 0.070, 0.076], [0.013, 0.027, 0.027, 0.014], 12, 1.0, 0.72), (0.52, 0.36, 0.14)),
         ("blade_grip_leather", round_(grip_y, 0.0125 + 0.0012 * (np.arange(25) % 2), 12), (0.020, 0.115, 0.105)),
         ("blade_pommel_metal", round_([-0.082, -0.077, -0.066, -0.060], [0.006, 0.0155, 0.0155, 0.011], 12), (0.52, 0.36, 0.14)),
         ("blade_ring_cloth", round_([-0.094, -0.091, -0.084, -0.081], [0.006, 0.0125, 0.0125, 0.006], 10), (0.80, 0.16, 0.02))]

b, materials, prims = GlbBuilder(), [], []
for name, (V, F), colour in PARTS:
    P = V[F].reshape(-1, 3)                                   # flat facets: a small blade needs its edges
    N = np.cross(P[1::3] - P[0::3], P[2::3] - P[0::3])
    if (N * (P[0::3] - [0, 0, 0]) * [1, 0, 1]).sum() < 0:
        F, P, N = F[:, ::-1], V[F[:, ::-1]].reshape(-1, 3), -N
    N = np.repeat(N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12), 3, 0)
    materials.append({"name": name, "pbrMetallicRoughness": {"baseColorFactor": [*colour, 1], "metallicFactor": 1 if "metal" in name else 0, "roughnessFactor": 0.4}})
    prims.append({"attributes": {"POSITION": b.add_accessor(P.astype(np.float32), ARRAY_BUFFER, with_bounds=True), "NORMAL": b.add_accessor(N.astype(np.float32), ARRAY_BUFFER)},
                  "indices": b.add_accessor(np.arange(len(P), dtype=np.uint32), ELEMENT_ARRAY_BUFFER), "material": len(materials) - 1})
Path(__file__).with_name("blade.glb").write_bytes(b.finish({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "blade", "mesh": 0}], "meshes": [{"name": "blade", "primitives": prims}], "materials": materials}))
