# SPDX-License-Identifier: MPL-2.0
"""Starts ComfyUI for the 8060S with one operation replaced. AMD's convolution library crashes on this chip (gfx1151) in the 3D convolution that cuts a picture into tiles for the text encoder.
Where the tiles do not overlap that is nothing but a multiplication of every tile with the weights, and is done as one."""
import runpy
import sys

import torch
import torch.nn.functional as F

real = F.conv3d


def conv3d(x, weight, bias=None, stride=1, padding=0, dilation=1, groups=1):
    three = lambda v: (v,) * 3 if isinstance(v, int) else tuple(v)
    k = tuple(weight.shape[2:])
    if three(stride) == k and three(dilation) == (1, 1, 1) and groups == 1 and padding in (0, (0, 0, 0), [0, 0, 0], "valid") and x.dim() == 5 and min(k[1:]) > 1:
        n, c, t, h, w = x.shape
        a, b, d = t // k[0], h // k[1], w // k[2]
        tiles = x[:, :, :a * k[0], :b * k[1], :d * k[2]].reshape(n, c, a, k[0], b, k[1], d, k[2]).permute(0, 2, 4, 6, 1, 3, 5, 7).reshape(n, a, b, d, -1)
        y = tiles @ weight.reshape(weight.shape[0], -1).T
        return (y if bias is None else y + bias).permute(0, 4, 1, 2, 3).contiguous()
    return real(x, weight, bias, stride, padding, dilation, groups)


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:                           # the same numbers as the real one, on the processor
        x, w, b = torch.randn(3, 3, 2, 32, 48), torch.randn(20, 3, 2, 16, 16), torch.randn(20)
        print("largest difference", float((conv3d(x, w, b, (2, 16, 16)) - real(x, w, b, (2, 16, 16))).abs().max()))
        sys.exit()
    F.conv3d = conv3d
    sys.path.insert(0, ".")
    sys.argv = ["main.py", *sys.argv[1:]]
    runpy.run_path("main.py", run_name="__main__")
