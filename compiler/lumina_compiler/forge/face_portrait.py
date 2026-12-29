# SPDX-License-Identifier: MPL-2.0
"""Stage 1b: a sharp 1024x1024 front face portrait of the character.

The face is the one part a battle camera and a cut-in look at closely, and a full-body sheet gives
it far too few pixels (see docs/FORGE_INPUT_SPEC.md). So the face gets its own image: either
`--face-input`, or one drawn here by Qwen-Image 2.1 from a crop of the sheet's head (identity
reference) plus the optional character LoRA — front-facing, neutral, eyes open, flat light.

Candidates are scored on what the head graft needs: all landmarks found (face_landmarks), the eyes
level and symmetric about the centre line, a big enough face, and sharpness. The best one is kept
as portrait.png with its landmarks in portrait.json.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shlex
import subprocess
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from .comfy import Comfy
from .face_landmarks import FaceLandmarkError, detect
from .input_validator import face_box, figure_mask, sharpness
from .pose_normalize import workflow

PROMPT = (
    "Image 1 shows a character's face. Draw a close-up face portrait of exactly this character: the face "
    "looking straight at the viewer, perfectly front view, head level and symmetrical, neutral expression, both eyes "
    "fully open with detailed irises and lashes, mouth closed, hair parted so it does not cover the eyes. Keep the "
    "exact face shape, eye colour, hairstyle, hair colour and skin tone. Crisp clean anime lineart, flat cel "
    "colouring, flat even studio lighting with no cast shadows on the face. Plain flat solid light grey background. "
    "Close-up framing: the head fills most of the image, from just above the top of the hair to the neck, the face "
    "large and centred; no shoulders or armour in frame."
)
NEGATIVE = ("side view, three-quarter view, tilted head, looking away, closed eyes, smile, open mouth, hand, weapon, "
            "shoulders, armour, full body, upper body, small face, "
            "hat, hair covering eyes, dramatic lighting, rim light, shadow on face, blurry, text, watermark, background scenery")


def ensure_lora(cfg: Dict[str, Any], lora: Optional[str], log=print) -> Optional[str]:
    """The LoRA name ComfyUI should load. A local file is copied into the ComfyUI host's LoRA folder
    (comfy.lora_dir on comfy.host, default mesh.host) unless an identical file is already there."""
    if not lora:
        return None
    if not os.path.isfile(lora):
        return lora                                   # already a name ComfyUI knows
    name = os.path.basename(lora)
    host = cfg["comfy"].get("host") or cfg["mesh"].get("host")
    lora_dir = cfg["comfy"].get("lora_dir")
    if not lora_dir:
        raise ValueError("--lora is a local file but comfy.lora_dir is not set in the forge config")
    local = hashlib.sha256(open(lora, "rb").read()).hexdigest()
    target = "%s/%s" % (lora_dir.rstrip("/"), name)
    probe = ["sha256sum", target] if not host else ["ssh", host, "sha256sum %s 2>/dev/null" % shlex.quote(target)]
    have = subprocess.run(probe, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout.split()
    if have and have[0] == local:
        log("[forge] LoRA %s already on the ComfyUI host (sha256 %s)" % (name, local[:12]))
        return name
    dest = target if not host else "%s:%s" % (host, target)
    subprocess.run(["cp" if not host else "scp", "-q", lora, dest] if host else ["cp", lora, dest], check=True)
    log("[forge] LoRA %s copied to the ComfyUI host" % name)
    return name


def head_reference(sheet: str, size: int = 1024) -> Image.Image:
    """Square crop of the sheet around the head (face box x2.6, biased upward for the hair),
    upscaled: the identity reference for the portrait."""
    img = Image.open(sheet).convert("RGB")
    fb = face_box(img, figure_mask(img))
    if fb.get("method") == "skin":
        cx, cy = fb["x0"] + fb["width"] / 2, fb["y0"] + fb["height"] / 2
        edge = 2.6 * max(fb["width"], fb["height"])
    else:
        m = figure_mask(img)
        ys, xs = np.nonzero(m)
        edge = 0.2 * (ys.max() - ys.min())
        cx, cy = float(np.median(xs[ys < ys.min() + 0.1 * (ys.max() - ys.min())])), ys.min() + 0.45 * edge
    box = [int(cx - edge / 2), int(cy - edge * 0.45), int(cx + edge / 2), int(cy + edge * 0.55)]
    canvas = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), (200, 200, 202))
    canvas.paste(img.crop(box), (0, 0))
    return canvas.resize((size, size), Image.LANCZOS)


def score(rgb: np.ndarray) -> Dict[str, Any]:
    try:
        lm = detect(rgb)
    except FaceLandmarkError as exc:
        return {"score": 0.0, "error": str(exc)}
    rgb.shape[1]
    el, er = lm["eyes"]["left"]["center"], lm["eyes"]["right"]["center"]
    level = 1.0 - min(abs(el[1] - er[1]) / max(lm["eye_distance"], 1.0) * 4.0, 1.0)
    face_frac = (lm["chin"][1] - lm["face_top"]) / rgb.shape[0]
    size_ok = float(np.clip((face_frac - 0.25) / 0.2, 0.0, 1.0))
    lum = rgb.astype(np.float64) @ np.array([0.2126, 0.7152, 0.0722])
    sharp = sharpness(lum)
    s = 0.35 * lm["symmetry"] + 0.25 * level + 0.25 * size_ok + 0.15 * float(min(sharp / 300.0, 1.0))
    return {"score": round(s, 4), "symmetry": lm["symmetry"], "eyes_level": round(level, 4),
            "face_height_frac": round(face_frac, 4), "sharpness": round(sharp, 1), "eye_distance_px": round(lm["eye_distance"], 1)}


def synthesize(sheet: str, out_dir: str, cfg: Dict[str, Any], lora: Optional[Dict[str, Any]] = None,
               seeds: List[int] = (8101, 8102, 8103), log=print) -> Dict[str, Any]:
    os.makedirs(os.path.join(out_dir, "portrait_candidates"), exist_ok=True)
    comfy = Comfy(cfg["comfy"]["url"], cfg["comfy"]["timeout_s"])
    ref = head_reference(sheet)
    ref.save(os.path.join(out_dir, "portrait_reference.png"))
    buf = io.BytesIO()
    ref.save(buf, "PNG")
    name = comfy.upload_image(buf.getvalue(), "lumina_forge_head_ref.png")
    cands = []
    for seed in seeds:
        png = comfy.run(workflow(cfg, name, seed, PROMPT, NEGATIVE, lora))[0]
        img = Image.open(io.BytesIO(png)).convert("RGB")
        if img.size != (1024, 1024):
            img = img.resize((1024, 1024), Image.LANCZOS)
        p = os.path.join(out_dir, "portrait_candidates", "seed_%d.png" % seed)
        img.save(p)
        sc = score(np.asarray(img))
        cands.append({"seed": seed, "file": os.path.relpath(p, out_dir), **sc})
        log("[forge] portrait seed %d: score %.3f %s" % (seed, sc["score"], sc.get("error", "")))
    return pick(cands, out_dir, lora)


def pick(cands: List[Dict[str, Any]], out_dir: str, lora: Optional[Dict[str, Any]] = None,
         seed: Optional[int] = None) -> Dict[str, Any]:
    best = next((c for c in cands if c["seed"] == seed), None) if seed is not None else None
    best = best or max(cands, key=lambda c: (c["score"], -c["seed"]))
    if best["score"] <= 0.0:
        raise FaceLandmarkError("no portrait candidate had readable facial landmarks")
    img = Image.open(os.path.join(out_dir, best["file"]))
    img.save(os.path.join(out_dir, "portrait.png"))
    rep = {"picked_seed": best["seed"], "candidates": cands, "lora": lora,
           "landmarks": detect(np.asarray(img.convert("RGB")))}
    with open(os.path.join(out_dir, "portrait.json"), "w") as fh:
        json.dump(rep, fh, indent=1, sort_keys=True)
    return rep


def adopt(face_input: str, out_dir: str) -> Dict[str, Any]:
    """--face-input: use the given portrait (resized to 1024) as is."""
    os.makedirs(out_dir, exist_ok=True)
    img = Image.open(face_input).convert("RGB")
    if img.size != (1024, 1024):
        side = min(img.size)
        img = img.crop(((img.width - side) // 2, (img.height - side) // 2, (img.width + side) // 2,
                        (img.height + side) // 2)).resize((1024, 1024), Image.LANCZOS)
    img.save(os.path.join(out_dir, "portrait.png"))
    rep = {"picked_seed": None, "source": face_input, "landmarks": detect(np.asarray(img)), **score(np.asarray(img))}
    with open(os.path.join(out_dir, "portrait.json"), "w") as fh:
        json.dump(rep, fh, indent=1, sort_keys=True)
    return rep
