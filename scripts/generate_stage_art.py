#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Generate painted parallax layers for a Lumina stage theme with Qwen-Image 2.1 (turbo, 8 steps)
on a running ComfyUI. Base model only (no LoRAs), generic content.

    generate_stage_art.py --comfy http://127.0.0.1:8188 --out <dir> [--seed N]

Writes sky_far.png, ruins_mid.png (RGBA), floor_stone.png and foreground.png (RGBA) plus
prompts.json (exact prompts, seeds, model files) so the art is reproducible and auditable."""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request

MODEL = "qwen_image_2.1_turbo_int8_convrot.safetensors"
CLIP = "qwen3vl_8b_int8_convrot.safetensors"
VAE = "qwen_image_2.1_vae_bf16.safetensors"
SIGMAS = "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"
STYLE = ("hand-painted anime background art in the style of a 2D fighting game stage, clean painterly brushwork, "
         "flat cel colour areas with soft gradients, crisp silhouettes, no characters, no people, no text, no watermark")
LAYERS = [
    ("sky_far", 2048, 896, False,
     "A wide panoramic twilight sky over a distant mountain range. The upper half is a deep indigo sky fading to violet, "
     "streaked with long luminous coral and gold cloud bands lit from below by a sun that has just set behind the "
     "mountains in the centre. Along the bottom third, layered blue-violet mountain silhouettes recede into atmospheric "
     "haze, with the faint shapes of a ruined castle and broken towers on a far ridge. A glowing warm horizon band sits "
     "behind the mountains. " + STYLE),
    ("ruins_mid", 2048, 768, True,
     "This is an RGBA format image with transparency. A horizontal band of ancient stone ruins: broken columns of "
     "different heights, a collapsed archway, crumbling wall fragments and overgrown ivy, all standing on a thin strip "
     "of rocky ground along the bottom edge, painted in muted blue-grey stone with warm coral rim light from a sunset "
     "behind them. " + STYLE + ". The image has an alpha channel and a transparent background."),
    ("floor_stone", 1024, 1024, False,
     "A seamless top-down view of an ancient stone arena floor: large worn flagstones in warm grey and lavender tones "
     "with thin dark mortar lines, subtle cracks, small patches of moss, soft painted texture, evenly lit with no strong "
     "shadows, tileable texture. " + STYLE),
    ("foreground", 2048, 512, True,
     "This is an RGBA format image with transparency. A low foreground strip of dark silhouetted rubble, broken stone "
     "blocks and tufts of grass along the bottom edge, deep violet-black with a thin warm rim light, framing the bottom "
     "of a scene. " + STYLE + ". The image has an alpha channel and a transparent background."),
]


def workflow(prompt: str, w: int, h: int, seed: int, prefix: str) -> dict:
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": MODEL, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": CLIP, "type": "qwen_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "4": {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "resolution": 1024,
                                                                "prompt": prompt, "negative_prompt": ""}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "6": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "8": {"class_type": "ManualSigmas", "inputs": {"sigmas": SIGMAS}},
        "9": {"class_type": "CFGGuider", "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["4", 1], "cfg": 1.0}},
        "10": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["6", 0], "guider": ["9", 0], "sampler": ["7", 0],
                                                                  "sigmas": ["8", 0], "latent_image": ["5", 0]}},
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "12": {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": prefix}},
    }


def run(base: str, wf: dict) -> list:
    req = urllib.request.Request(base + "/prompt", json.dumps({"prompt": wf}).encode(), {"Content-Type": "application/json"})
    pid = json.load(urllib.request.urlopen(req))["prompt_id"]
    while True:
        h = json.load(urllib.request.urlopen(base + "/history/" + pid))
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") != "success":
                raise SystemExit("generation failed: %s" % json.dumps(st)[:1500])
            return [img for node in h[pid]["outputs"].values() for img in node.get("images", [])]
        time.sleep(2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--comfy", default="http://127.0.0.1:8188")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261213)
    ap.add_argument("--only")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    record = {"model": MODEL, "text_encoder": CLIP, "vae": VAE, "steps": 8, "sigmas": SIGMAS, "layers": []}
    for i, (name, w, h, alpha, prompt) in enumerate(LAYERS):
        if a.only and name != a.only:
            continue
        seed = a.seed + i
        t0 = time.time()
        imgs = run(a.comfy, workflow(prompt, w, h, seed, "lumina_stage_" + name))
        img = imgs[0]
        url = "%s/view?filename=%s&subfolder=%s&type=%s" % (a.comfy, img["filename"], img.get("subfolder", ""), img.get("type", "output"))
        with urllib.request.urlopen(url) as r, open(os.path.join(a.out, name + ".png"), "wb") as fh:
            fh.write(r.read())
        record["layers"].append({"name": name, "size": [w, h], "seed": seed, "alpha_requested": alpha, "prompt": prompt})
        print("%s: %dx%d seed %d in %.1fs" % (name, w, h, seed, time.time() - t0), flush=True)
    with open(os.path.join(a.out, "prompts.json"), "w") as fh:
        json.dump(record, fh, indent=2)


if __name__ == "__main__":
    main()
