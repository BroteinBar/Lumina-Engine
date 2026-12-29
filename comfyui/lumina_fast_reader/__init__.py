# SPDX-License-Identifier: MPL-2.0
"""Reads a reference picture for Qwen-Image 2.1 several times faster. Copy this folder into ComfyUI's custom_nodes and start ComfyUI again; Lumina finds it by itself.

Two things are saved, and the drawing stays what it was:
- ComfyUI's own node reads words and pictures twice, the second time with the words that are not wanted. A turbo model runs at guidance 1, where that second
  reading is never looked at. Here it is a copy of the first.
- The reader's eye cuts a picture into tiles with a 3D convolution. AMD's library takes 15 seconds for it on an R9700 and crashes on some other chips. Tiles that do
  not overlap need no convolution: each is multiplied with the weights once."""
import torch
import torch.nn.functional as F


def tiles(real):
    """The 3D convolution `real`, with the case of tiles side by side done as one multiplication."""
    def conv3d(x, weight, bias=None, stride=1, padding=0, dilation=1, groups=1):
        three = lambda v: (v,) * 3 if isinstance(v, int) else tuple(v)
        k = tuple(weight.shape[2:])
        if (three(stride) == k and three(dilation) == (1, 1, 1) and groups == 1 and padding in (0, (0, 0, 0), [0, 0, 0], "valid")
                and x.dim() == 5 and min(k[1:]) > 1):
            n, c, t, h, w = x.shape
            a, b, d = t // k[0], h // k[1], w // k[2]
            cut = x[:, :, :a * k[0], :b * k[1], :d * k[2]].reshape(n, c, a, k[0], b, k[1], d, k[2])
            y = cut.permute(0, 2, 4, 6, 1, 3, 5, 7).reshape(n, a, b, d, -1) @ weight.reshape(weight.shape[0], -1).T
            return (y if bias is None else y + bias).permute(0, 4, 1, 2, 3).contiguous()
        return real(x, weight, bias, stride, padding, dilation, groups)
    return conv3d


class Once:
    """A text reader that reads the first time it is asked and answers the same after that."""

    def __init__(self, clip):
        self.clip, self.read = clip, None

    def tokenize(self, *a, **k):
        return self.clip.tokenize(*a, **k) if self.read is None else None

    def encode_from_tokens_scheduled(self, tokens, **k):
        if self.read is None:
            self.read = self.clip.encode_from_tokens_scheduled(tokens, **k)
        return self.read


try:
    from comfy_api.latest import io
    from comfy_extras.nodes_qwen import TextEncodeQwenImage21
except ImportError:                                           # read outside ComfyUI, or by one without Qwen-Image 2.1
    NODE_CLASS_MAPPINGS = {}
else:
    class LuminaReadReference(TextEncodeQwenImage21):
        @classmethod
        def define_schema(cls):
            s = super().define_schema()
            s.node_id, s.display_name = "LuminaReadReference", "Read Reference Once (Lumina, guidance 1 only)"
            return s

        @classmethod
        def execute(cls, clip, prompt, negative_prompt, vae=None, resolution=1024, images=None) -> io.NodeOutput:
            real = F.conv3d
            F.conv3d = tiles(real)
            try:
                return super().execute(Once(clip), prompt, negative_prompt, vae, resolution, images)
            finally:
                F.conv3d = real

    NODE_CLASS_MAPPINGS = {"LuminaReadReference": LuminaReadReference}
