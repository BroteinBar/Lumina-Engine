# SPDX-License-Identifier: MPL-2.0
"""Optional UV-space texture painting hook for `lumina-compile paint-skin --uv-paint-endpoint`.

Lumina never runs a diffusion model itself. When a host wants high-detail painting on a clean flat
UV atlas (armour filigree, embroidery), paint-skin hands the repainted atlas to an external painter
over plain HTTP and composites the answer back inside the atlas' own alpha, so UV islands, seams
and transparency stay exactly as authored. Any service can sit behind the endpoint (a ComfyUI
workflow wrapper, an img2img server, a human-in-the-loop tool) as long as it speaks this contract:

    POST <endpoint>   Content-Type: application/json
      {"version": 1, "image": <base64 PNG, RGBA atlas>, "mask": <base64 PNG, L: 255 = paint here>,
       "prompt": str, "negative_prompt": str, "lora": str|null, "lora_strength": float,
       "strength": float (0..1, how far the painter may move from the input), "seed": int,
       "material": str, "width": int, "height": int}
    200 ->  {"image": <base64 PNG, same width x height>, "info": {...optional}}

`file://<dir>` endpoints are served offline from `<dir>/<material slug>.png` (fixtures and CI).
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.request
from typing import Any, Dict, Optional

import numpy as np
from PIL import Image

CONTRACT_VERSION = 1


def _b64png(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def request_paint(endpoint: str, atlas: Image.Image, material: str, prompt: str, lora: Optional[str] = None,
                  lora_strength: float = 0.8, strength: float = 0.35, seed: int = 0,
                  negative_prompt: str = "", timeout: float = 600.0) -> Image.Image:
    """Ask the painter for a new version of `atlas`; returns an RGBA image the same size."""
    atlas = atlas.convert("RGBA")
    w, h = atlas.size
    slug = re.sub(r"[^A-Za-z0-9_]+", "_", material).strip("_").lower()
    if endpoint.startswith("file://"):
        path = os.path.join(endpoint[len("file://"):], slug + ".png")
        out = Image.open(path).convert("RGBA")
    else:
        mask = Image.fromarray(((np.asarray(atlas)[..., 3] > 127) * 255).astype(np.uint8))
        body = {"version": CONTRACT_VERSION, "image": _b64png(atlas), "mask": _b64png(mask), "prompt": prompt,
                "negative_prompt": negative_prompt, "lora": lora, "lora_strength": float(lora_strength),
                "strength": float(strength), "seed": int(seed), "material": material, "width": w, "height": h}
        req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply: Dict[str, Any] = json.loads(r.read().decode("utf-8"))
        if "image" not in reply:
            raise ValueError("uv-paint endpoint reply has no image")
        out = Image.open(io.BytesIO(base64.b64decode(reply["image"]))).convert("RGBA")
    if out.size != (w, h):
        out = out.resize((w, h), Image.LANCZOS)
    return out


def composite_inside_alpha(original: Image.Image, painted: Image.Image) -> Image.Image:
    """The painter's colours where the atlas is opaque, the atlas' own alpha everywhere."""
    o = np.asarray(original.convert("RGBA")).copy()
    p = np.asarray(painted.convert("RGBA"))
    op = o[..., 3] > 127
    o[op, :3] = p[op, :3]
    return Image.fromarray(o)
