# SPDX-License-Identifier: MPL-2.0
"""Stage 1: redraw any character illustration as a clean front-facing A-pose reference.

Dynamic battle art (a weapon across the torso, a turned stance, overlapping limbs) fuses into one
lump when fed to an image-to-3D model. An instruction-following image model (Qwen-Image 2.1, given
the input as its reference picture) redraws the same character front-on in a symmetrical A-pose,
empty-handed, on a flat background; `cutout` then lifts it onto transparency.

Several seeds are drawn and scored on the silhouette alone — clear gaps between the arms and the
torso, a gap between the legs, the whole figure in frame, left/right balance — and the best is kept.
Every candidate and its score are written out so a person can overrule the pick.
"""
from __future__ import annotations

import io
import json
import os
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from .comfy import Comfy
from .cutout import cutout

PROMPT = (
    "Image 1 shows a character illustration. Redraw exactly the same character as a clean full-body character "
    "turnaround reference: facing straight toward the viewer, perfectly front view, standing in a symmetrical A-pose. "
    "Both arms are lifted away from the body halfway to a T-pose: each arm is straight and points diagonally down and "
    "outward at 45 degrees below horizontal, so the hands are out to the sides at hip height, far from the thighs, with "
    "wide empty space under each armpit; hands open and flat, palms facing down, fingers together. Legs straight "
    "and slightly apart with a clear gap between them, feet flat, toes forward. Empty hands: no weapon, no sword, no "
    "shield, no staff, no props. Keep the character's exact face, eyes, hairstyle, hair colour, skin tone, outfit, "
    "armour, accessories, colours and proportions. Same anime illustration style with clean lineart and cel "
    "colouring. Flat even studio lighting, no cast shadows, no floor shadow. Plain flat solid light grey background. "
    "The whole body from the top of the hair to the soles of the feet is visible and centred with margin around it."
)
NEGATIVE = ("weapon, sword, blade, shield, staff, holding object, side view, three-quarter view, turned body, crossed "
            "arms, arms touching body, hands on hips, cropped feet, cropped head, multiple characters, extra limbs, "
            "deformed hands, background scenery, floor shadow, text, watermark")


def workflow(cfg: Dict[str, Any], ref_name: str, seed: int, prompt: str = PROMPT, negative: str = NEGATIVE,
             lora: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Qwen-Image 2.1 reference-image workflow. lora: {name, strength, trigger} (optional) — the
    trigger phrase is prefixed to the prompt and the LoRA patches the diffusion model only."""
    c = cfg["comfy"]
    if lora and lora.get("trigger"):
        prompt = "%s, %s" % (lora["trigger"], prompt)
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": c["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": c["clip"], "type": c["clip_type"], "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": c["vae"]}},
        "8": {"class_type": "LoadImage", "inputs": {"image": ref_name}},
        "4": {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "resolution": 1024,
                                                               "prompt": prompt, "negative_prompt": negative,
                                                               "images.image_1": ["8", 0]}},
        "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["4", 1],
                                                  "latent_image": ["4", 2], "seed": int(seed), "steps": int(c["steps"]),
                                                  "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["3", 0]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "lumina_forge"}},
    }
    if lora and lora.get("name"):
        wf["10"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": lora["name"],
                                                                   "strength_model": float(lora.get("strength", 0.9))}}
        wf["5"]["inputs"]["model"] = ["10", 0]
    return wf


def _runs(row: np.ndarray) -> int:
    r = row.astype(np.int8)
    return int(((r[1:] == 1) & (r[:-1] == 0)).sum() + (r[0] == 1))


def arm_angle_deg(m: np.ndarray, y0: int, h: int) -> float:
    """Mean angle of the two arms below horizontal, from the outermost silhouette runs: the arm is the
    outer run of each row that has three or more runs; its outer edge from the armpit row down to the
    lowest such row gives the slope."""
    pts = {"l": [], "r": []}
    for f in np.linspace(0.18, 0.6, 60):
        y = int(y0 + f * h)
        row = m[y].astype(np.int8)
        d = np.diff(np.r_[0, row, 0])
        starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
        if len(starts) >= 3:
            pts["l"].append((y, (starts[0] + ends[0]) * 0.5))
            pts["r"].append((y, (starts[-1] + ends[-1]) * 0.5))
    angs = []
    for side in ("l", "r"):
        if len(pts[side]) >= 6:
            ys, xs = np.array(pts[side]).T
            slope = np.polyfit(ys, xs, 1)[0]          # dx per dy along the arm
            angs.append(float(np.degrees(np.arctan2(1.0, abs(slope)))))
    return float(np.mean(angs)) if angs else 90.0


def score_apose(alpha: np.ndarray) -> Dict[str, float]:
    """Silhouette-only A-pose quality in 0..1 terms (higher is better)."""
    m = alpha > 128
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        return {"score": 0.0}
    y0, y1 = ys.min(), ys.max()
    h = max(1, y1 - y0)
    def rows(a, b):
        return [m[int(y0 + f * h)] for f in np.linspace(a, b, 40)]
    # arms clear of the torso: three separate runs (arm | torso | arm) through the waist band
    arm_sep = float(np.mean([_runs(r) >= 3 for r in rows(0.32, 0.48)]))
    leg_gap = float(np.mean([_runs(r) >= 2 for r in rows(0.70, 0.94)]))
    # balance: mass either side of the body's centre column
    cx = np.median(xs)
    left, right = float((xs < cx).sum()), float((xs > cx).sum())
    symmetry = 1.0 - abs(left - right) / max(left + right, 1.0)
    framed = float(y0 > 2 and y1 < m.shape[0] - 3 and xs.min() > 2 and xs.max() < m.shape[1] - 3)
    ang = arm_angle_deg(m, y0, h)
    # 1 inside the 35-45 degree A-pose band, falling off to 0 at 25 degrees away from it
    arm_pose = float(np.clip(1.0 - max(0.0, abs(ang - 40.0) - 5.0) / 25.0, 0.0, 1.0))
    score = 0.3 * arm_sep + 0.2 * arm_pose + 0.25 * leg_gap + 0.15 * symmetry + 0.1 * framed
    return {"score": round(score, 4), "arm_separation": round(arm_sep, 4), "arm_angle_deg": round(ang, 1),
            "arm_pose": round(arm_pose, 4), "leg_gap": round(leg_gap, 4), "symmetry": round(symmetry, 4), "framed": framed}


def normalize(input_png: str, out_dir: str, cfg: Dict[str, Any], log=print, lora: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Writes <out_dir>/apose_candidates/*, apose.png (the pick) and apose.json; returns the report."""
    os.makedirs(os.path.join(out_dir, "apose_candidates"), exist_ok=True)
    comfy = Comfy(cfg["comfy"]["url"], cfg["comfy"]["timeout_s"])
    src = Image.open(input_png).convert("RGB")
    buf = io.BytesIO()
    src.save(buf, "PNG")
    ref = comfy.upload_image(buf.getvalue(), "lumina_forge_ref.png")
    cands: List[Dict[str, Any]] = []
    for seed in cfg["normalize"]["seeds"]:
        png = comfy.run(workflow(cfg, ref, seed, lora=lora))[0]
        raw = Image.open(io.BytesIO(png)).convert("RGB")
        raw_p = os.path.join(out_dir, "apose_candidates", "seed_%d_raw.png" % seed)
        raw.save(raw_p)
        cut, cstats = cutout(raw, cfg["normalize"]["canvas"], cfg["normalize"]["margin"])
        cut_p = os.path.join(out_dir, "apose_candidates", "seed_%d.png" % seed)
        cut.save(cut_p)
        sc = score_apose(np.asarray(cut)[..., 3])
        if cstats["touches_border"]:
            sc["score"] = round(sc["score"] * 0.5, 4)
        cands.append({"seed": seed, "raw": os.path.relpath(raw_p, out_dir), "cutout": os.path.relpath(cut_p, out_dir),
                      "cutout_stats": cstats, **sc})
        log("[forge] A-pose seed %d: score %.3f (arm gap %.2f, arms %.0f deg below horizontal, legs %.2f, sym %.2f)" % (
            seed, sc["score"], sc.get("arm_separation", 0), sc.get("arm_angle_deg", 0), sc.get("leg_gap", 0), sc.get("symmetry", 0)))
    rep = choose(cands, out_dir)
    rep["lora"] = lora
    return rep


VIEW_PROMPTS = {
    "side": ("Image 1 shows a character standing in an A-pose, seen from the front. Draw exactly the same character in "
             "exactly the same A-pose seen from the character's left side: a true 90-degree profile view, the body "
             "turned so the nose points to the left edge of the image, arms angled down and away from the body, legs "
             "straight. Same proportions, same height, same outfit, colours and details, empty hands, no weapon. Flat "
             "even studio lighting, no shadows. Plain flat solid light grey background. The whole body from the top of "
             "the hair to the soles of the feet, centred with margin."),
    "back": ("Image 1 shows a character standing in an A-pose, seen from the front. Draw exactly the same character in "
             "exactly the same A-pose seen from directly behind: a back view, the back of the head and the back of the "
             "outfit facing the viewer, arms angled down and away from the body, legs straight and slightly apart. "
             "Same proportions, same height, same outfit, colours and details, empty hands, no weapon. Flat even "
             "studio lighting, no shadows. Plain flat solid light grey background. The whole body from the top of the "
             "hair to the soles of the feet, centred with margin."),
}


def views(apose_png: str, out_dir: str, cfg: Dict[str, Any], log=print, lora: Optional[Dict[str, Any]] = None,
          seed: int = 7301) -> Dict[str, Any]:
    """Side and back A-pose views drawn from the front A-pose, cut out like it (views/<name>.png)."""
    os.makedirs(os.path.join(out_dir, "views"), exist_ok=True)
    comfy = Comfy(cfg["comfy"]["url"], cfg["comfy"]["timeout_s"])
    front = Image.open(apose_png).convert("RGBA")
    flat = Image.new("RGBA", front.size, (200, 200, 202, 255))
    flat.alpha_composite(front)
    buf = io.BytesIO()
    flat.convert("RGB").save(buf, "PNG")
    ref = comfy.upload_image(buf.getvalue(), "lumina_forge_front_apose.png")
    rep: Dict[str, Any] = {}
    for name, prompt in VIEW_PROMPTS.items():
        png = comfy.run(workflow(cfg, ref, seed, prompt, NEGATIVE.replace("side view, ", ""), lora))[0]
        raw = Image.open(io.BytesIO(png)).convert("RGB")
        raw.save(os.path.join(out_dir, "views", name + "_raw.png"))
        cut, st = cutout(raw, cfg["normalize"]["canvas"], cfg["normalize"]["margin"])
        cut.save(os.path.join(out_dir, "views", name + ".png"))
        rep[name] = {"seed": seed, "cutout_stats": st}
        log("[forge] view %s: drawn" % name)
    return rep


def choose(cands: List[Dict[str, Any]], out_dir: str, pick_seed: Optional[int] = None) -> Dict[str, Any]:
    best = next((c for c in cands if c["seed"] == pick_seed), None) if pick_seed is not None else None
    best = best or max(cands, key=lambda c: (c["score"], -c["seed"]))
    Image.open(os.path.join(out_dir, best["cutout"])).save(os.path.join(out_dir, "apose.png"))
    report = {"picked_seed": best["seed"], "picked_by": "operator" if pick_seed is not None else "score", "candidates": cands}
    with open(os.path.join(out_dir, "apose.json"), "w") as fh:
        json.dump(report, fh, indent=1, sort_keys=True)
    return report


def adopt(apose_png: str, out_dir: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """--skip-normalize: the input already is a clean A-pose sheet; only cut it out."""
    os.makedirs(out_dir, exist_ok=True)
    img = Image.open(apose_png)
    if img.mode == "RGBA" and (np.asarray(img)[..., 3] < 10).mean() > 0.05:
        cut = img
    else:
        cut, _ = cutout(img, cfg["normalize"]["canvas"], cfg["normalize"]["margin"])
    cut.save(os.path.join(out_dir, "apose.png"))
    report = {"picked_by": "input (--skip-normalize)", **score_apose(np.asarray(cut.convert("RGBA"))[..., 3])}
    with open(os.path.join(out_dir, "apose.json"), "w") as fh:
        json.dump(report, fh, indent=1, sort_keys=True)
    return report
