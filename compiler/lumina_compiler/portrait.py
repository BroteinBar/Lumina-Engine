# SPDX-License-Identifier: MPL-2.0
"""Draw the level, uncovered front portrait that `face_portrait` needs, and measure any portrait for it.

    lumina-compile draw-portrait --reference sheet.png --out DIR --comfy http://127.0.0.1:8188
        [--lora name.safetensors --trigger "words"] [--seeds 4] [--details face.png] [--config generators.yaml]

A local image model redraws the character's face from the art (a character LoRA keeps the identity). Each
candidate is measured with the detector the face fit uses, and the best is kept as DIR/portrait.png with
DIR/portrait.json. The hero's own irises and the marks on their skin are then carried over from the art (`keepsakes.py`), because
a redraw loses both; `--no-keep` leaves the drawing alone. `measure` is also what warns about a tilted, turned or covered portrait at compile time.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from .schemas import ManifestError

LIMITS = {"tilt_deg": 4.0, "turn": 0.10, "brow_covered": 0.45, "eye_distance_px": 70.0}
ADVICE = {
    "tilt_deg": "the head is tilted",
    "turn": "the head is turned to one side",
    "brow_covered": "hair or a hat covers a brow",
    "eye_distance_px": "the face is too small in the picture",
}


def measure(points: np.ndarray, art: np.ndarray) -> Dict[str, Any]:
    """How well a portrait suits the fit: tilt, turn, covered brows, size, and the problems in words."""
    P = np.asarray(points, float)
    left, right = P[36:42].mean(0), P[42:48].mean(0)
    axis = right - left
    span = float(np.linalg.norm(axis))
    along = axis / max(span, 1e-6)
    down = np.array([-along[1], along[0]])
    mid = (left + right) / 2
    # the nose and mouth sit off the middle of the eyes when the head turns
    turn = float(np.mean([abs((P[i] - mid) @ along) for i in (30, 33, 51, 57)]) / max(span, 1e-6))
    h, w = art.shape[:2]

    def at(p):
        return art[int(np.clip(p[1], 0, h - 1)), int(np.clip(p[0], 0, w - 1))].astype(float)

    tone = np.median([at((P[a] + P[b]) / 2) for a, b in ((31, 3), (35, 13), (33, 51))], 0)
    hue = tone / (tone.sum() + 1)
    covered = []
    for brow in (P[17:22], P[22:27]):
        spots = np.array([at(p - down * span * k) for p in brow for k in (0.14, 0.20)])
        skin = (np.abs(spots / (spots.sum(1, keepdims=True) + 1) - hue).max(1) < 0.05) & (spots.sum(1) > tone.sum() * 0.6)
        covered.append(1.0 - float(skin.mean()))
    m = {"tilt_deg": round(float(np.degrees(np.arctan2(axis[1], axis[0]))), 2), "turn": round(turn, 3),
         "brow_covered": round(max(covered), 2), "eye_distance_px": round(span, 1)}
    bad = [k for k in LIMITS if (abs(m[k]) > LIMITS[k] if k != "eye_distance_px" else m[k] < LIMITS[k])]
    cost = abs(m["tilt_deg"]) / 8 + turn / 0.2 + m["brow_covered"] * 0.6 + max(0.0, 1 - span / 160) * 0.5
    return {**m, "problems": [ADVICE[k] for k in bad], "score": round(1 / (1 + cost), 4)}


SAID = {"long": ("shorter", "longer", "face"), "jaw": ("narrower", "wider", "jaw"), "eyes_open": ("narrower", "rounder", "eyes"), "eyes_wide": ("smaller", "larger", "eyes"),
        "brows": ("lower", "higher", "eyebrows"), "nose": ("shorter", "longer", "nose"), "mouth": ("narrower", "wider", "mouth")}


def proportions(points: np.ndarray) -> Dict[str, float]:
    """What makes a face this person's, in numbers that do not care about size or tilt: lengths over the distance between the eyes."""
    P = np.asarray(points, float)
    left, right = P[36:42].mean(0), P[42:48].mean(0)
    span = max(float(np.linalg.norm(right - left)), 1e-6)
    along = (right - left) / span
    down = np.array([-along[1], along[0]])
    mid = (left + right) / 2
    wide = lambda a, b: abs(float((P[b] - P[a]) @ along)) / span
    eye = (wide(36, 39) + wide(42, 45)) / 2
    tall = np.mean([abs((P[b] - P[a]) @ down) for a, b in ((37, 41), (38, 40), (43, 47), (44, 46))]) / span
    return {"long": float((P[8] - mid) @ down) / span / max(wide(2, 14), 1e-6), "jaw": wide(5, 11) / max(wide(2, 14), 1e-6), "eyes_open": tall / max(eye, 1e-6), "eyes_wide": eye,
            "brows": float(-(P[17:27].mean(0) - mid) @ down) / span, "nose": float((P[33] - mid) @ down) / span, "mouth": wide(48, 54)}


def resemblance(points: np.ndarray, art: np.ndarray) -> Tuple[float, List[str]]:
    """How far a drawn face is from the art's own, 0 = the same proportions, and what differs in words."""
    a, b = proportions(points), proportions(art)
    off = {k: float(np.log(max(a[k], 0.02) / max(b[k], 0.02))) for k in a}
    return float(np.mean([min(abs(v), 0.5) for v in off.values()])), ["%s %s than in the art (%.0f%%)" % (SAID[k][2], SAID[k][v > 0], 100 * abs(np.exp(v) - 1)) for k, v in off.items() if abs(v) > 0.12]


EVEN = ("Edit image 1: remove the shadow from this face. The skin of the forehead, the temples, both cheeks, the nose and the jaw becomes one single even flat tone, the tone it has now where the light falls on it, "
        "the same on the left and on the right side of the face, as if lit straight from the front. No shadow shape anywhere on the face. The line art, the eyes, the eyebrows, "
        "the mouth, the stubble or beard, the hair, the expression, the size and the position stay exactly the same.")


CREASES = (" Every thin drawn line on the skin stays exactly where it is and as dark as it is: the furrow between the brows, the lines on the forehead, the creases under the eyes, "
           "the line of the cheekbone and the hollow of the cheek on both sides, the edge of the nose bridge, any scar.")


RELIT = ("Edit image 1. Keep exactly the same person: the same outline of the face, the same width of the jaw and the chin, the same nose, mouth, eyebrows, hair, size and position. "
         "Change only the light: it now comes from straight in front and a little above, so the left and the right half of the face are shaded alike. "
         "Crisp two-tone cel shadows, the same on both sides, one step darker than the skin: in the hollow of each cheek below the cheekbone, along both sides of the bridge of the nose, under the tip of the nose, "
         "in the inner corners of the eyes under the brow, below the lower lip. The forehead is evenly lit. The furrow between the brows, the lines on the forehead and the creases under the eyes stay. "
         "A beard or stubble ends in a clean dark lower edge along the jaw, and the neck below it is bare skin.")
REST = ("Edit image 1. Remove two shadows only: the dark strip on the forehead and temple on the %s side of the picture, and the dark area to the %s of the nose. There the skin gets the same light tone as on the %s side of the picture. "
        "Along the %s side of the nose bridge only a thin line stays, as on its %s side. The shadow in the hollow of the %s cheek becomes the mirror image of the one in the %s cheek. "
        "Everything else stays exactly the same: outline, jaw, eyes, eyebrows, any scar, furrows, creases, nose, mouth, beard with its dark lower edge, hair, neck, clothes, size and position.")


def matched(img: np.ndarray, art: np.ndarray) -> np.ndarray:
    """Skin and beard of a redrawn face back in the art's own colours."""
    from .face_portrait import detect
    P = detect({"img": img, "art": art})
    (w, have), (_, want) = stubble(P["img"], img), stubble(P["art"], art)
    out = toned(img, skin_tone(P["img"], img), skin_tone(P["art"], art))
    if have is not None and want is not None:
        out = np.clip(out * (1 - w) + img * (want / np.maximum(have, 1)) * w, 0, 255).round().astype(np.uint8)
    return out


def clear_forehead(img: np.ndarray, P: np.ndarray) -> np.ndarray:
    """A cast shadow left on the forehead lifted to the skin's tone; the lines and scars in it stay as dark against the skin as they were against the shadow."""
    from scipy import ndimage
    from .face_portrait import poly_mask
    a, tone, wide = img.astype(float), skin_tone(P, img), float(np.linalg.norm(P[2] - P[14]))
    up = np.array([0, -0.62 * wide])
    zone = poly_mask(img.shape, np.r_[P[[0]] + up * 0.1, P[17:27] + up * 0.02, P[[16]] + up * 0.1, P[[26]] + up, P[[17]] + up], 0)
    calm = np.stack([ndimage.median_filter(a[..., c], max(int(wide * 0.05), 3)) for c in range(3)], -1)
    share = np.abs(calm / (calm.sum(-1, keepdims=True) + 1) - tone / tone.sum()).max(-1)
    level = calm.sum(-1) / tone.sum()
    dark = zone & (share < 0.055) & (level < 0.95) & (level > 0.55)                           # skin in shadow: hair is redder and darker
    dark = ndimage.binary_opening(dark, iterations=2)
    w = ndimage.gaussian_filter(ndimage.binary_dilation(dark, iterations=2).astype(float), 1.2)[..., None] * zone[..., None]
    return np.clip(a * (1 + w * (np.clip(tone / np.maximum(calm, 1), 1, 1.8) - 1)), 0, 255).round().astype(np.uint8)


def as_drawn(reference: str, out_dir: str, comfy_url: str, seeds: int = 4, words: str = "", log: Callable[[str], None] = print) -> Dict[str, Any]:
    """The art's own face, only lit from the front: for level front art. A redraw, however close, makes another jaw."""
    from .face_portrait import detect
    from .forge.comfy import Comfy
    from .sculpted_suit import edit, png
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    art = Image.open(reference).convert("RGB")
    P = detect({"art": np.asarray(art)})["art"]
    wide, mid, y = float(np.linalg.norm(P[2] - P[14])), float(P[[27, 33], 0].mean()), float(P[30, 1])
    if min(wide * 2.1, 1e9) < 300:
        log("[lumina] warning: portrait: the face is only %d pixels wide in the art; its lines will be coarse" % wide)
    crop = np.asarray(art.crop(tuple(int(v) for v in (mid - 1.05 * wide, y - 1.10 * wide, mid + 1.05 * wide, y + 1.0 * wide))).resize((1024, 1024), Image.LANCZOS))
    Image.fromarray(crop).save(out / "crop.png")
    comfy, never = Comfy(comfy_url, 900), "side light, one dark half of the face, narrow chin, pointed chin, different face, beard on the neck"
    extra = " " + words.strip().rstrip(".") + "." if words.strip() else ""

    def drawn(name, first, said, seed):
        f, note = out / (name + ".png"), out / (name + ".txt")
        if not (f.is_file() and note.is_file() and note.read_text() == said):
            f.write_bytes(edit(comfy, first, None, said, never, seed, "relit"))
            note.write_text(said)
        img = np.asarray(Image.open(f).convert("RGB"))
        L = detect({"x": img})["x"]
        return {"file": f.name, **measure(L, img), "uneven": round(lopsided(L, img), 3)}, L, img

    tries = [drawn("lit_%d" % s, png(crop), RELIT + extra, s) for s in range(1, seeds + 1)]
    rep, L, img = min(tries, key=lambda t: t[0]["uneven"])
    a = img.astype(float).mean(-1)
    at = lambda p: float(np.median(a[int(p[1]) - 6:int(p[1]) + 7, int(p[0]) - 6:int(p[0]) + 7]))
    d, o = ("right", "left") if at(L[29] * 0.8 + L[14] * 0.2) < at(L[29] * 0.8 + L[2] * 0.2) else ("left", "right")
    again = [drawn("even_%s_%d" % (rep["file"][:-4], s), (out / rep["file"]).read_bytes(), REST % (d, d, o, d, o, d, o), s) for s in (1, 2)]
    tries += again
    rep, L, img = min(again, key=lambda t: t[0]["uneven"] + 0.2 * len(t[0]["problems"]))
    Image.fromarray(clear_forehead(matched(img, crop), L)).save(out / "portrait.png")
    report = {"kept": {}, "picked": rep["file"], "candidates": [t[0] for t in tries], "reference": str(reference), "needs_review": True}
    (out / "portrait.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    log("[lumina] portrait: the art's own face, lit from the front: %s, the sides differ by %.0f%%" % (rep["file"], 100 * rep["uneven"]))
    return report


def lopsided(points: np.ndarray, art: np.ndarray) -> float:
    """How much darker one half of a face is painted than the other: forehead, cheeks and the sides of the nose, each against its mirror."""
    P, a = np.asarray(points, float), art.astype(float).mean(-1)
    r = max(int(np.linalg.norm(P[36] - P[45]) * 0.03), 2)
    def at(p):
        x, y = int(p[0]), int(p[1])
        return float(np.median(a[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]))
    up = P[27] - P[30]
    pairs = [(P[17] * 0.8 + P[27] * 0.2 + up * 0.7, P[26] * 0.8 + P[27] * 0.2 + up * 0.7), ((P[1] * 3 + P[31]) / 4, (P[15] * 3 + P[35]) / 4),
             ((P[2] + P[31]) / 2, (P[14] + P[35]) / 2), (P[29] * 0.75 + P[1] * 0.25, P[29] * 0.75 + P[15] * 0.25)]
    return float(np.mean([abs(at(p) - at(q)) / max(at(p), at(q), 1.0) for p, q in pairs]))


def skin_tone(points: np.ndarray, art: np.ndarray) -> np.ndarray:
    """The lit skin of a face: the brighter of its two cheeks."""
    P, a = np.asarray(points, float), art.astype(float)
    r = max(int(np.linalg.norm(P[36] - P[45]) * 0.04), 2)
    spots = [(P[1] * 2 + P[31]) / 3, (P[15] * 2 + P[35]) / 3]
    cheeks = [np.median(a[int(p[1]) - r:int(p[1]) + r + 1, int(p[0]) - r:int(p[0]) + r + 1].reshape(-1, 3), 0) for p in spots]
    return max(cheeks, key=lambda c: c.sum())


def toned(img: np.ndarray, have: np.ndarray, want: np.ndarray) -> np.ndarray:
    """A face whose skin is one tone brought to another; hair, eyes, lines and ground stay. Asked to take a shadow off, a picture model bleaches the skin as well."""
    a, have, want = img.astype(float), np.maximum(np.asarray(have, float), 1), np.asarray(want, float)
    share = a / (a.sum(-1, keepdims=True) + 1)
    off = np.abs(share - have / (have.sum() + 1)).max(-1) / 0.05 + np.abs(a.sum(-1) / have.sum() - 1) / 0.45
    w = np.clip(1.6 - off, 0, 1)[..., None]
    return np.clip(a * (1 + w * (want / have - 1)), 0, 255).round().astype(np.uint8)


def stubble(points: np.ndarray, art: np.ndarray) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """How much each pixel of the lower face is hair and not skin, and that hair's middle colour (None: clean shaven)."""
    from .face_portrait import poly_mask
    P, a = np.asarray(points, float), art.astype(float)
    skin = skin_tone(P, art).sum()
    low = poly_mask(art.shape, np.r_[P[2:15], P[[33]]], 0)
    w = np.clip((0.90 - a.sum(-1) / skin) / 0.2, 0, 1) * low
    sure = (w > 0.9) & (a.sum(-1) > 0.25 * skin)
    return w[..., None], np.median(a[sure], 0) if sure.sum() > 0.08 * low.sum() else None


def keep_details(art: str, out: Path, log: Callable[[str], None] = print) -> Dict[str, Any]:
    """The irises and skin marks of `art` on DIR/portrait.png; DIR/portrait_drawn.png is the drawing as the model made it."""
    from .face_portrait import detect
    from .keepsakes import carry
    img, new = np.asarray(Image.open(art).convert("RGB")), np.asarray(Image.open(out / "portrait.png").convert("RGB"))
    try:
        P = detect({"art": img, "new": new})
        have, want = skin_tone(P["new"], new), skin_tone(P["art"], img)
        if np.abs(have / have.sum() - want / want.sum()).max() < 0.08 and 0.5 < want.sum() / have.sum() < 2:      # else a cheek is under hair or a mask
            new = toned(new, have, want)                      # a redraw comes back paler than its hero, a dark skin most of all
        done, did, said = carry(img, P["art"], new, P["new"])
    except ManifestError as why:
        log("[lumina] likeness: portrait, details: not carried over from the art: %s" % why)
        return {"problem": str(why)}
    Image.fromarray(new).save(out / "portrait_drawn.png")
    Image.fromarray(done).save(out / "portrait.png")
    log("[lumina] portrait: carried over from the art: %d irises, %d marks on the skin" % (len(did["irises"]), len(did["marks"])))
    for s in said:
        log("[lumina] likeness: portrait, details: " + s)
    return {**did, "notes": said, "from": str(art)}


def face_crop(reference: str, log: Callable[[str], None] = print) -> Tuple[Image.Image, Optional[np.ndarray]]:
    """The whole head cut out of the art, and its 68 points there. Found by the face detector: a guess from skin colour takes a forehead for the face when hair,
    a hat or a tanned coat is in the way, and a model shown only a forehead invents the rest."""
    from .face_portrait import detect
    from .forge.face_portrait import head_reference
    try:
        art = Image.open(reference).convert("RGB")
        P = np.asarray(detect({"art": np.asarray(art)})["art"], float)
        wide, mid, y = float(np.linalg.norm(P[2] - P[14])), float(P[[27, 33], 0].mean()), float(P[30, 1])
        if wide < 40:
            raise ManifestError("the face is only %d pixels wide" % wide)
        box = [int(round(v)) for v in (mid - 1.3 * wide, y - 1.45 * wide, mid + 1.3 * wide, y + 1.15 * wide)]
        page = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), art.getpixel((2, 2)))
        page.paste(art, (-box[0], -box[1]))
        return page.resize((1024, 1024), Image.LANCZOS), (P - box[:2]) * 1024 / (box[2] - box[0])
    except (ManifestError, IndexError, OSError) as exc:
        log("[lumina] portrait: the face in the art was cut out by its skin colour (%s)" % exc)
        return head_reference(reference), None


def draw(reference: str, out_dir: str, comfy_url: str, lora: Optional[str] = None, trigger: str = "",
         strength: float = 0.8, seeds: int = 4, hair_back: bool = False, log: Callable[[str], None] = print,
         details: Optional[str] = None, keep: bool = True, words: str = "",
         even_light: bool = False, creases: bool = False) -> Dict[str, Any]:
    from .face_portrait import detect
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    from .forge.face_portrait import NEGATIVE, PROMPT
    from .forge.pose_normalize import workflow
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    comfy = name = None
    head, own = face_crop(reference, log)
    head.save(out / "crop.png")                               # what the model is shown
    prompt = PROMPT + " Forehead and both eyebrows fully visible. No hat."
    if hair_back:                                             # for the face fit only: hair over a temple would be painted on the skin
        prompt += (" All the hair is pulled straight back off the face and pinned behind the head, so the whole forehead, both temples and both ears are bare, "
                   "with no strand in front of the face. Freckles, eye colour, skin tone and expression stay exactly the same.")
    if words.strip():                                         # a redraw shaves a short beard and evens out a scar unless it is told of them
        prompt += " This face has, and must keep, exactly as in Image 1: %s." % words.strip().rstrip(".")
    spec = {"name": lora, "trigger": trigger, "strength": strength} if lora else None
    images: Dict[str, np.ndarray] = {}
    for seed in range(8101, 8101 + seeds):
        key, asked = "seed_%d" % seed, json.dumps([prompt, spec, str(reference), hashlib.sha256(head.tobytes()).hexdigest()])
        note = out / (key + ".txt")
        if (out / (key + ".png")).is_file() and note.is_file() and note.read_text() == asked:     # drawn before, with these very words
            images[key] = np.asarray(Image.open(out / (key + ".png")).convert("RGB"))
            continue
        if comfy is None:
            comfy, buf = Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"]), io.BytesIO()
            head.save(buf, "PNG")
            name = comfy.upload_image(buf.getvalue(), "lumina_portrait_ref.png")
        images[key] = np.asarray(Image.open(io.BytesIO(comfy.run(workflow({"comfy": DEFAULTS["comfy"]}, name, seed, prompt, NEGATIVE, spec))[0])).convert("RGB"))
        Image.fromarray(images[key]).save(out / (key + ".png"))
        note.write_text(asked)
        log("[lumina] portrait %d of %d drawn" % (len(images), seeds))
    results: List[Dict[str, Any]] = []
    for key, img in images.items():
        try:
            results.append({"file": key + ".png", **measure(detect({key: img})[key], img)})
        except ManifestError as exc:
            results.append({"file": key + ".png", "score": 0.0, "problems": [str(exc)]})
    if own is not None:                                       # level and uncovered is not enough: a model likes to make every face younger and rounder
        for r in results:
            if r["score"] > 0:
                far, r["differs"] = resemblance(detect({"f": images[r["file"][:-4]]})["f"], own)
                r["unlike"], r["score"] = round(far, 3), round(r["score"] / (1 + 6 * far), 4)
    best = max(results, key=lambda r: r["score"])
    if best["score"] <= 0:
        raise ManifestError("draw-portrait: no candidate had a readable face; see %s" % out)
    for line in best.get("differs", []):
        log("[lumina] likeness: portrait: " + line)
    Image.open(out / best["file"]).save(out / "portrait.png")
    if even_light:                                            # a shadow painted across a cheek would stay there whichever way the light falls in the game
        if comfy is None:
            comfy = Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
        lit = comfy.upload_image((out / best["file"]).read_bytes(), "lumina_portrait_lit.png")
        flat, first = [], np.asarray(Image.open(out / best["file"]).convert("RGB"))
        tone = skin_tone(detect({"first": first})["first"], first)
        for seed in range(8201, 8201 + seeds):
            f = out / ("even_%d.png" % seed)
            f.write_bytes(comfy.run(workflow({"comfy": DEFAULTS["comfy"]}, lit, seed, EVEN + (CREASES if creases else ""), "shadow, side light, dark cheek, shading on the skin, different face"))[0])
            img = np.asarray(Image.open(f).convert("RGB"))
            try:
                P = detect({f.stem: img})[f.stem]
                flat.append({"file": f.name, **measure(P, img), "uneven": round(lopsided(P, img), 3),
                             "paler": round(float(np.abs(skin_tone(P, img) - tone).mean() / 255), 3)})
            except ManifestError as exc:
                log("[lumina] portrait: %s: %s" % (f.name, exc))
        if flat:
            first = min(flat, key=lambda r: r["uneven"] + r["paler"] + 0.2 * len(r["problems"]))
            log("[lumina] portrait: the light evened out: %s, the sides differ by %.0f%%" % (first["file"], 100 * first["uneven"]))
            img, art = np.asarray(Image.open(out / first["file"]).convert("RGB")), np.asarray(Image.open(reference).convert("RGB"))
            try:
                P = detect({"img": img, "art": art})
                (w, have), (_, want) = stubble(P["img"], img), stubble(P["art"], art)
                skin = toned(img, skin_tone(P["img"], img), skin_tone(P["art"], art))
                if have is not None and want is not None:     # a beard is bleached along with the skin
                    skin = np.clip(skin * (1 - w) + img * (want / np.maximum(have, 1)) * w, 0, 255).round().astype(np.uint8)
                img = skin
            except ManifestError as exc:
                log("[lumina] portrait: the skin keeps the tone it was drawn with: %s" % exc)
            Image.fromarray(img).save(out / "portrait.png")
            best = first
        results += flat
    kept: Dict[str, Any] = {}
    if keep:
        kept = keep_details(details or reference, out, log)
    report = {"kept": kept, "picked": best["file"], "candidates": results, "lora": lora, "trigger": trigger, "prompt": prompt,
              "reference": str(reference), "needs_review": True}
    (out / "portrait.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report
