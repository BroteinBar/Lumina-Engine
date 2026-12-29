# SPDX-License-Identifier: MPL-2.0
"""Lumina's reader for ComfyUI: the same numbers as a 3D convolution, read once, and used only where that is right."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "compiler"))
from lumina_compiler.forge.comfy import Comfy  # noqa: E402
from lumina_compiler.forge.config import DEFAULTS  # noqa: E402
from lumina_compiler.forge.pose_normalize import workflow  # noqa: E402


def _addon():
    pytest.importorskip("torch")
    spec = importlib.util.spec_from_file_location("lumina_fast_reader", ROOT / "comfyui/lumina_fast_reader/__init__.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_tiles_side_by_side_come_out_as_the_convolution_makes_them():
    m = _addon()
    import torch
    import torch.nn.functional as F
    x, w, b = torch.randn(3, 3, 2, 32, 48), torch.randn(20, 3, 2, 16, 16), torch.randn(20)
    assert float((m.tiles(F.conv3d)(x, w, b, (2, 16, 16)) - F.conv3d(x, w, b, (2, 16, 16))).abs().max()) < 1e-3
    y, v = torch.randn(1, 3, 4, 16, 16), torch.randn(5, 3, 3, 3, 3)
    assert torch.equal(m.tiles(F.conv3d)(y, v, None, 1, 1), F.conv3d(y, v, None, 1, 1))        # overlapping ones are left alone


def test_the_second_reading_is_the_first():
    m = _addon()

    class Clip:
        reads = 0

        def tokenize(self, words, **k):
            return words

        def encode_from_tokens_scheduled(self, tokens):
            Clip.reads += 1
            return [[tokens, {}]]
    o = m.Once(Clip())
    first = o.encode_from_tokens_scheduled(o.tokenize("a knight"))
    assert o.encode_from_tokens_scheduled(o.tokenize("not this")) is first and Clip.reads == 1


def test_only_a_service_that_has_it_and_only_at_guidance_one(monkeypatch):
    wf = workflow({"comfy": DEFAULTS["comfy"]}, "a.png", 1)
    c = Comfy("http://nowhere")
    monkeypatch.setattr(c, "_get", lambda path: b'{"LuminaReadReference": {}}')
    assert c.quicker(wf)["4"]["class_type"] == "LuminaReadReference" and wf["4"]["class_type"] == "TextEncodeQwenImage21"
    wf["5"]["inputs"]["cfg"] = 4.0
    assert c.quicker(wf) is wf
    wf["5"]["inputs"]["cfg"] = 1.0
    old = Comfy("http://nowhere")
    monkeypatch.setattr(old, "_get", lambda path: b"{}")
    assert old.quicker(wf) is wf
