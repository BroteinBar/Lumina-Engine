# SPDX-License-Identifier: MPL-2.0
"""Stands in for `diso` (CUDA only) where TripoSG asks for its surface: marching cubes on the processor.

The sculptor works out the field near the surface only and leaves the rest unknown (nan). Cells that touch an unknown value must not be left out, or
the body comes out torn: what is unknown and reaches the edge of the box is outside, every other unknown pocket is inside."""
import numpy as np
import torch
from scipy import ndimage
from skimage import measure


class DiffDMC:
    def __init__(self, dtype=torch.float32):
        pass

    def to(self, device):
        return self

    def __call__(self, sdf, deform=None, return_quads=False, normalize=False):
        field = sdf.detach().float().cpu().numpy()
        lost = ~np.isfinite(field) | (np.abs(field) > 1e3)
        if lost.any():
            lab, _ = ndimage.label(lost)
            rim = np.unique(np.concatenate([lab[[0, -1]].ravel(), lab[:, [0, -1]].ravel(), lab[:, :, [0, -1]].ravel()]))
            outside = np.isin(lab, rim[rim > 0])
            much = float(np.abs(field[~lost]).max())
            field[lost] = -much
            field[outside] = much
        print("unknown %.1f%%" % (100 * lost.mean()), flush=True)
        v, f, _, _ = measure.marching_cubes(field, 0.0)
        return torch.from_numpy(v.copy()), torch.from_numpy(f.astype(np.int64).copy())
