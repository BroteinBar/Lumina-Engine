# SPDX-License-Identifier: MPL-2.0
"""Drawn shadows and lines on bare arms: `lumina-compile draw-skin body --front art.png --words "..." --out DIR`

A base body's skin is one even tone with a breath of shading. Under clothes nobody sees it; a hero with bare arms looks like clay beside his own drawing, which has
hard shadow shapes and an ink line for every muscle. The arms are drawn on this very body from four sides, in the hero's style, and only what is darker than the lit skin is
taken over, as a share of it. So the tone stays the one of the face and neck, whatever colour the picture model chose.

Writes `skin_shade.png`, in the layout of the body's own texture: how much of the skin's colour is left, 255 for all of it. For the recipe field `skin_shade`."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import numpy as np
from PIL import Image

from . import drawn_garment as dg
from . import drawn_hair as dh
from . import face_portrait as fp
from .schemas import ManifestError

VIEWS = {"front": 0, "back": 180, "left": 90, "right": -90}
SEEN = {"front": "seen straight from the front", "back": "seen straight from behind", "left": "in side view, facing the left edge of the picture", "right": "in side view, facing the right edge of the picture"}
SIZE = 2048
DEEPEST = 0.42                                                # no shadow or line leaves less of the skin's colour than this


def arms_of(body: dg.Body, q: Dict[str, Any]) -> np.ndarray:
    """1 on the arms, fading out over the shoulder and into the hand."""
    J = body.joints
    up = q["W"][:, [k for k, j in enumerate(J) if "UpperArm" in j or "LowerArm" in j]].sum(1)
    return np.clip(up * 1.6 - 0.3, 0, 1)


def shade_of(img: np.ndarray, on: np.ndarray) -> np.ndarray:
    """What is left of the lit skin's colour at every point, channel by channel."""
    from scipy import ndimage
    a = img.astype(float)
    light = a.sum(-1)
    lit = np.median(a[on & (light >= np.percentile(light[on], 55)) & (light <= np.percentile(light[on], 92))], 0)
    out = np.clip(a / np.maximum(lit, 1), DEEPEST, 1.0)
    out[out.mean(-1) > 0.955] = 1.0                           # the paper's grain is not a shadow
    return ndimage.gaussian_filter(out, (0.6, 0.6, 0))


def bake(body: dg.Body, q: Dict[str, Any], cam, drawn: Dict[str, np.ndarray]) -> np.ndarray:
    from scipy import ndimage
    half, N = cam["size"] / 2, dh.vertex_normals(q["pos"], q["tri"])
    on_arm = arms_of(body, q)
    uv = q["uv"] % 1.0
    flat = {"pos": np.c_[uv[:, 0], 1 - uv[:, 1], np.zeros(len(uv))], "tri": q["tri"], "uv": np.c_[q["pos"], N, on_arm]}
    _, pid, at = fp.raster([flat], (0.0, 0.0, 1.0), SIZE)
    there = (pid >= 0) & (at[..., 6] > 0.01)
    P, M, w = at[there][:, :3], at[there][:, 3:6], at[there][:, 6]
    M = M / np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-6)
    total, weight = np.zeros((len(P), 3)), np.zeros(len(P))
    parts = [{"pos": None, "tri": x["tri"], "uv": np.zeros((len(x["pos"]), 2)), "src": x} for x in body.skin()]
    for side, img in drawn.items():
        yaw = VIEWS[side]
        depth, ids, _ = fp.raster([dict(p, pos=dh.toward(p["src"]["pos"], cam, yaw)) for p in parts], (-half, cam["cy"] - half, 2 * half), dh.RES)
        paper = np.abs(img.astype(float) - np.median(img[:20].reshape(-1, 3), 0)).max(-1) > 24
        inside = ndimage.binary_erosion(paper & (ids >= 0), iterations=5)       # the outline is drawn by the engine itself
        shade = shade_of(img, inside & arm_mask(body, q, cam, yaw))
        i = ndimage.distance_transform_edt(~inside, return_distances=False, return_indices=True)
        shade = shade[i[0], i[1]]
        px = dh.pixels(P, cam, yaw)
        see = dh.toward(P, cam, yaw)[:, 2] > ndimage.map_coordinates(ndimage.minimum_filter(depth, 3), [px[:, 1], px[:, 0]], order=0, mode="nearest") - 0.012
        faces = np.clip(dh.turn(M, yaw)[:, 2], 0, 1) ** 4 * see
        val = np.stack([ndimage.map_coordinates(shade[..., c], [px[:, 1], px[:, 0]], order=1, mode="nearest") for c in range(3)], 1)
        total += val * faces[:, None]
        weight += faces
    got = np.where(weight[:, None] > 0.02, total / np.maximum(weight[:, None], 1e-6), 1.0)
    out = np.ones((SIZE, SIZE, 3))
    out[there] = 1 - (1 - got) * w[:, None]
    i = ndimage.distance_transform_edt(pid < 0, return_distances=False, return_indices=True)
    return (out[i[0], i[1]] * 255).round().astype(np.uint8)   # carried on past the seams


def arm_mask(body, q, cam, yaw) -> np.ndarray:
    half = cam["size"] / 2
    _, ids, w = fp.raster([{"pos": dh.toward(q["pos"], cam, yaw), "tri": q["tri"], "uv": np.c_[arms_of(body, q), arms_of(body, q)]}], (-half, cam["cy"] - half, 2 * half), dh.RES)
    return (ids >= 0) & (w[..., 0] > 0.8)


def guide(body: dg.Body, cam, yaw) -> np.ndarray:
    """The dummy, its arms in the hero's own skin."""
    parts = []
    for q in body.mannequin():
        parts.append(q)
    for q in body.drawable():
        if "Body" in q["mat"] and "SKIN" in q["mat"]:
            arm = (arms_of(body, q) > 0.5)[q["tri"]].all(1)
            parts = [dict(p, tri=p["tri"][~(arms_of(body, p) > 0.5)[p["tri"]].all(1)]) if p.get("rgb") is not None and p["mat"] == q["mat"] else p for p in parts]
            parts.append(dict(q, tri=q["tri"][arm]))
    return dh.shaded(parts, cam, yaw, dh.RES)[0]


def lay_on(bundle: str, shade: str, strength: float = 1.4, log: Callable[[str], None] = print) -> None:
    """The shadows laid over a compiled character's own skin. `strength` above 1 deepens them: seen from a battle camera they are small."""
    folder = Path(bundle)
    rig = json.loads((folder / "lumina_rig.json").read_text())
    m = next((x for x in rig["materials"] if "Body" in x["name"] and "SKIN" in x["name"]), None)
    if m is None:
        raise ManifestError("skin_shade: this character has no body skin to shade")
    f = folder / m["albedo_texture"]
    a = Image.open(f)
    s = np.asarray(Image.open(shade).convert("RGB").resize(a.size, Image.LANCZOS)).astype(float) / 255
    x = np.asarray(a.convert("RGBA")).astype(float).copy()
    x[..., :3] *= np.clip(s, 0.02, 1) ** strength
    Image.fromarray(x.round().astype(np.uint8)).convert(a.mode).save(f)
    log("[lumina] skin: drawn shadows laid over %s" % m["name"])


def without_socks(a: np.ndarray) -> np.ndarray:
    """A body's texture without the dark stockings and shorts that are painted on it: they take the tone of the skin beside them."""
    from scipy import ndimage
    x = a[..., :3].astype(float)
    light = x.mean(-1)
    skin = np.median(x[light >= np.percentile(light, 60)], 0)
    socks = ndimage.binary_opening(light < 0.45 * skin.mean(), iterations=max(2, len(a) // 512))
    socks = ndimage.binary_dilation(socks, iterations=max(4, len(a) // 200))      # with the soft seam round them
    if not socks.any():
        return a
    out = a.copy()
    out[..., :3][socks] = skin.round()
    soft = ndimage.binary_dilation(socks, iterations=max(4, len(a) // 200))
    even = np.stack([ndimage.gaussian_filter(out[..., k].astype(float), len(a) / 250) for k in range(3)], -1)
    out[..., :3][soft] = even[soft].round()
    return out


def bare_legs(bundle: str, log: Callable[[str], None] = print) -> None:
    folder = Path(bundle)
    rig = json.loads((folder / "lumina_rig.json").read_text())
    m = next((x for x in rig["materials"] if "Body" in x["name"] and "SKIN" in x["name"]), None)
    if m is None:
        raise ManifestError("bare_legs: this character has no body skin")
    f = folder / m["albedo_texture"]
    im = Image.open(f)
    Image.fromarray(without_socks(np.asarray(im.convert("RGBA")))).convert(im.mode).save(f)
    log("[lumina] skin: no stockings on %s" % m["name"])


def draw_skin(character: str, front: str, words: str, out_dir: str, config: Dict[str, Any], lora: Optional[Dict[str, Any]] = None, arm: float = 65.0,
              log: Callable[[str], None] = print) -> Dict[str, Any]:
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    body, out = dg.Body(character, arm), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    skin = next(q for q in body.layers if "Body" in q["mat"] and "SKIN" in q["mat"])
    hand, neck = body.at("leftHand"), body.at("neck")
    cam = {"size": 1.06 * 2 * max(abs(hand[0]) + 0.12, 0.45), "cy": float((hand[1] + neck[1]) / 2), "cz": 0.0, "chin": 0.0}
    drawn, comfy = {}, None
    for side, yaw in VIEWS.items():
        f = out / ("arms_%s.png" % side)
        g = guide(body, cam, yaw)
        Image.fromarray(g).save(out / ("guide_%s.png" % side))
        if not f.is_file():
            comfy = comfy or Comfy(config.get("comfy", ""), DEFAULTS["comfy"]["timeout_s"])
            prompt = ("Edit picture 1, a mannequin %s: draw its bare arms the way the bare arms of the character in picture 2 are drawn. %s. Clean dark brown ink lines where the muscles meet, at the shoulder, "
                      "along the upper arm and at the bend of the elbow, and hard-edged cel shading in one darker tone of the same brown skin. The arms keep exactly the same outline, size, pose and place. "
                      "Bare skin only. The grey suit and everything else stay as they are. Plain light grey background." % (SEEN[side], words))
            wf = workflow({"comfy": DEFAULTS["comfy"]}, comfy.upload_image((out / ("guide_%s.png" % side)).read_bytes(), "lumina_arms_%s.png" % side), 1, prompt,
                          "sleeves, bandages, gloves, armour, tattoos, veins, blood, changed pose, text, soft airbrush shading", lora)
            wf["9"] = {"class_type": "LoadImage", "inputs": {"image": comfy.upload_image(Path(front).read_bytes(), "lumina_arms_like.png")}}
            wf["4"]["inputs"]["images.image_2"] = ["9", 0]
            f.write_bytes(comfy.run(wf)[0])
            log("[lumina] skin: drew the arms, %s" % side)
        drawn[side] = np.asarray(Image.open(f).convert("RGB").resize((dh.RES, dh.RES), Image.LANCZOS))
    if comfy is not None:
        comfy.free()
    shade = bake(body, skin, cam, drawn)
    Image.fromarray(shade).save(out / "skin_shade.png")
    return {"skin_shade": str(out / "skin_shade.png"), "darkened": round(float((shade.min(-1) < 250).mean()), 4)}
