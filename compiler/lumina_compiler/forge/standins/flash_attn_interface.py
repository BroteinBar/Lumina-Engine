# SPDX-License-Identifier: MPL-2.0
"""Stands in for flash-attn (CUDA only): PyTorch's own attention, same shapes."""
import torch.nn.functional as F


def flash_attn_func(q, k, v, *a, **kw):
    q, k, v = (x.permute(0, 2, 1, 3) for x in (q, k, v))      # batch, heads, length, width
    if q.shape[1] != k.shape[1]:
        n = q.shape[1] // k.shape[1]
        k, v = k.repeat_interleave(n, 1), v.repeat_interleave(n, 1)
    return F.scaled_dot_product_attention(q, k, v).permute(0, 2, 1, 3), None
