# SPDX-License-Identifier: MPL-2.0
"""Tidies sculpted clothes as solids: fills cavities and pinholes, cuts drawn openings, returns a clean closed mesh.
Runs with the sculptor's Python (needs numpy, scipy, scikit-image, fast-simplification). solid_worker.py job.npz out.npz

job.npz: v, f, voxel, close, smooth, faces, and cuts: a list of view planes, each (right, up, toward, origin, size, mask).
A cut removes, from the side facing that view, the first layer of material wherever the mask is set."""
import sys

import numpy as np
from scipy import ndimage


def shell(V, F, lo, h, shape):
    """Voxels touched by the surface, sampled densely enough to leave no gaps."""
    A, B, C = (V[F[:, i]] for i in range(3))
    longest = np.maximum.reduce([np.linalg.norm(A - B, axis=1), np.linalg.norm(B - C, axis=1), np.linalg.norm(C - A, axis=1)])
    steps = np.maximum(np.ceil(longest / (h * 0.45)).astype(int), 1)
    grid = np.zeros(shape, bool)
    for n in np.unique(steps):
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        ok = i + j <= n
        a, b = i[ok] / n, j[ok] / n
        for part in np.array_split(np.nonzero(steps == n)[0], max(1, (steps == n).sum() * len(a) // 4_000_000 + 1)):
            P = A[part, None] * (1 - a - b)[None, :, None] + B[part, None] * a[None, :, None] + C[part, None] * b[None, :, None]
            q = ((P.reshape(-1, 3) - lo) / h).astype(int)
            grid[q[:, 0], q[:, 1], q[:, 2]] = True
    return grid


def main():
    import fast_simplification
    from skimage.measure import marching_cubes
    job = np.load(sys.argv[1], allow_pickle=True)
    V, F = job["v"].astype(float), job["f"].astype(int)
    h, close = float(job["voxel"]), float(job["close"])
    pad = close + 4 * h
    lo = V.min(0) - pad
    shape = tuple(np.ceil((V.max(0) + pad - lo) / h).astype(int) + 1)
    solid = ndimage.binary_fill_holes(shell(V, F, lo, h, shape))
    r = close / h
    if r >= 1:                                                # closing by distance: a ball, not a box
        near = ndimage.distance_transform_edt(~solid) <= r
        solid |= ndimage.distance_transform_edt(near) > r
        solid = ndimage.binary_fill_holes(solid)
    if "patch" in job.files and float(job["patch"]) > 0:       # narrow holes in the front or back where the drawing shows cloth
        w = int(float(job["patch"]) / h) | 1
        view = job["shown"].item() if "shown" in job.files else {}
        z = np.arange(shape[2])
        for sign, plan in view.items():
            m = np.asarray(plan["mask"])
            res, size = m.shape[0], float(plan["size"])
            px = np.clip((sign * ((np.arange(shape[0]) + 0.5) * h + lo[0] - plan["x"]) / size + 0.5) * res, 0, res - 1).astype(int)
            py = np.clip((0.5 - ((np.arange(shape[1]) + 0.5) * h + lo[1] - plan["y"]) / size) * res, 0, res - 1).astype(int)
            inside = m[np.ix_(py, px)].T
            front = np.where(solid.any(2), np.where(solid, sign * z, -10 ** 6).max(2), -10 ** 6).astype(float)
            full = ndimage.grey_closing(front, size=(w, w))
            hole = inside & (full - front > 0.022 / h) & (full > -10 ** 5)
            for i, j in np.argwhere(hole):
                at = int(round(sign * full[i, j]))
                a, b = sorted((at, at - sign * 3))
                solid[i, j, max(a, 0):b + 1] = True
    for cut in job["cuts"]:
        right, up, toward = (np.asarray(cut[k], float) for k in ("right", "up", "toward"))
        idx = np.argwhere(solid)
        P = idx * h + lo + h / 2 - np.asarray(cut["origin"], float)
        m = np.asarray(cut["mask"])
        res, size = m.shape[0], float(cut["size"])
        x = np.clip(((P @ right) / size + 0.5) * res, 0, res - 1).astype(int)
        y = np.clip((0.5 - (P @ up) / size) * res, 0, res - 1).astype(int)
        hit = m[y, x]
        d = P[hit] @ toward
        key = y[hit].astype(np.int64) * res + x[hit]
        first = np.full(res * res, -1e9)
        np.maximum.at(first, key, d)
        gone = d > first[key] - float(cut["depth"])
        q = idx[hit][gone]
        solid[q[:, 0], q[:, 1], q[:, 2]] = False
    if "apart" in job.files and float(job["apart"]) > 0:      # trouser legs that touch are sculpted as one: part them
        mid, top = job["between"]
        x = (np.arange(shape[0]) + 0.5) * h + lo[0]
        y = (np.arange(shape[1]) + 0.5) * h + lo[1]
        solid[np.ix_(np.abs(x - mid) < float(job["apart"]) / 2, y < top, np.ones(shape[2], bool))] = False
    lab, n = ndimage.label(solid)
    if n > 1:
        size = np.bincount(lab.ravel())
        size[0] = 0
        solid = size[lab] > 0.01 * size.max()
        solid &= lab > 0
    field = ndimage.gaussian_filter(solid.astype(np.float32), float(job["smooth"]) / h)
    v, f, _, _ = marching_cubes(field, 0.5)
    v = v * h + lo + h / 2
    faces = int(job["faces"])
    if len(f) > faces:
        v, f = fast_simplification.simplify(v.astype(np.float32), f.astype(np.int32), target_reduction=1 - faces / len(f))
    area = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    if (area * v[f].mean(1)).sum() < 0:
        f = f[:, ::-1]
    np.savez(sys.argv[2], v=np.asarray(v, "f4"), f=np.asarray(f, "i4"))
    print("solid: %d -> %d triangles" % (len(F), len(f)))


main()
