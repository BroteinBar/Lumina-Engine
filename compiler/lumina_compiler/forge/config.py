# SPDX-License-Identifier: MPL-2.0
"""Forge configuration: where the generative models live and the knobs of each stage.

All machine- and model-specific values come from a YAML file passed with `--config`, so the forge
itself carries no host names or install paths. Unset keys fall back to DEFAULTS.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, Optional

import yaml

DEFAULTS: Dict[str, Any] = {
    "comfy": {
        "url": None,                 # ComfyUI HTTP endpoint for stage 1, e.g. http://127.0.0.1:8188
        "unet": "qwen_image_2.1_turbo_int8_convrot.safetensors",
        "clip": "qwen3vl_8b_int8_convrot.safetensors",
        "clip_type": "qwen_image",
        "vae": "qwen_image_2.1_vae_bf16.safetensors",
        "steps": 8,
        "sigmas": "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0",
        "timeout_s": 600,
    },
    "normalize": {
        "seeds": [7201, 7202, 7203, 7204],   # candidates; the best-scoring A-pose is kept
        "canvas": 1024,
        "margin": 0.06,
    },
    "mesh": {
        # The image-to-3D worker runs where the model is installed: locally, or over ssh on `host`.
        "host": None,
        "workdir": None,             # scratch folder on that host
        "python": None,              # interpreter with the model's dependencies
        "python_path": [],           # extra site-packages appended to sys.path in the worker
        "model_root": None,          # the image-to-3D code checkout (Hunyuan3D-2.1 layout)
        "weights": None,             # its weights folder
        "free_url": None,            # optional: POST here first to free another service's VRAM
        "seed": 42,
        "steps": 50,
        "octree_resolution": 384,
        "guidance": 5.0,
        "target_faces": 40000,
        "texture_size": 2048,
        "views": 6,
        "timeout_s": 3600,
    },
    "cleanup": {
        "height": 1.65,              # metres, crown to sole
        "source_forward": "auto",    # the generator's facing axis, or "auto" (from the feet)
        "min_tris": 25000,
        "max_tris": 50000,
    },
    "rig": {
        "max_influences": 4,
        "smooth_iterations": 30,
        "tpose": True,               # re-pose arms to horizontal and legs straight before binding
    },
    # Forge v2: the canonical anime head graft and the multi-view body texture projection
    "head": {
        "bangs_mm": 6.0,             # how far the front bangs float forward (+Z), in millimetres
    },
    "texture": {
        "size": 2048,                # body texture atlas resolution (px)
        "min_iou": 0.94,             # silhouette registration IoU target for the sheet alignment
    },
}


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: Optional[str]) -> Dict[str, Any]:
    if not path:
        return copy.deepcopy(DEFAULTS)
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError("%s: forge config must be a mapping" % path)
    return _merge(DEFAULTS, data)
