# SPDX-License-Identifier: MPL-2.0
"""lumina-compile draw-outfit: a character's whole outfit from its artwork, one overlapping piece at a time.

    lumina-compile draw-outfit outfit.yaml --config generators.yaml --out DIR

outfit.yaml lists the pieces from the skin outwards; each one clears everything listed before it:

    version: 1
    character: compiled/hero_bare        # compiled with its own clothes and hair hidden
    art: {front: hero_front.png, back: hero_back.png, side: hero_side.png}   # back and side are optional
    stand_in: "(?i)tops"                 # optional: base clothes kept as the body where the base has none under them
    arm: 50                              # degrees the arms hang below level in the artwork
    pieces:
      - {name: boots, kind: shoes,  words: "plain black leather boots", top: 0.245}
      - {name: suit,  kind: fitted, words: "a black zip top and slim black trousers", hem: 0.165}
      - {name: belt,  kind: band,   height: 1.09, tall: 0.036, colour: "#1c1a1c", buckle: "#b0b2ba"}
      - {name: coat,  kind: coat,   words: "a long red coat worn open", colour: "#a8201c"}
      - {name: cuffs, kind: cuffs,  words: "long black leather gauntlets"}
      - {name: ring,  kind: ring,   bone: rightIndexProximal, colour: "#c49e54", gem: "#c8141e"}
      - {name: wraps, kind: cuffs,  words: "white cloth bandages", colour: "#e4e0d8", grown: true, reach: [0.2, 2.0]}   # elbow 0, wrist 1, knuckles 2
      - {name: sash,  kind: band,   height: 1.08, tall: 0.07, colour: "#9e1c1c", sash: {side: left, tails: 0.4}}

Anything else is a `piece`: a cape, a skirt, an apron, a hood, a breastplate, a shoulder plate. Say what it goes round and whether it falls:

      - {name: cape,     kind: piece, on: trunk, falls: true, words: "a long navy cape", colour: "#161e38"}
      - {name: shoulder, kind: piece, on: rightUpperArm, words: "a leather shoulder plate with a red rim", colour: "#46383a", trims: ["#a83028"]}

Kinds: `shoes`, `cuffs` are sculpted once and mirrored. `fitted` follows the body. `coat` hangs from the hips on spring
chains, split wherever the drawings show a split. `hat` is worn by the head. `band` and `ring` are built exactly: sculptors blur small hard things.

Every drawing, sculpt and painting stays in DIR. Run again to resume; delete a file to have it made again. The result is
outfit.glb for the recipe field `drawn_garments`, with review.png and report.json (`needs_review: true`).
"""
from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw

from . import drawn_garment as dg
from . import drawn_hair as dh
from . import face_portrait as fp
from . import around, likeness, tied
from .fields import unknown_fields
from .schemas import ManifestError, load_yaml

KINDS = ("shoes", "fitted", "coat", "cuffs", "hat", "band", "ring", "piece", "wings")
SCULPTED = ("shoes", "fitted", "coat", "cuffs", "hat", "piece")   # shaped and painted from drawings
LIMBS = tuple(s + b for s in ("left", "right") for b in ("UpperArm", "LowerArm", "UpperLeg", "LowerLeg"))
STYLE = "Clean anime illustration, bold dark outlines, cel shading with clear cloth folds, plain light grey background."
NEVER = "hair, changed pose, text, cropped"
PINK = np.array([206.0, 92, 168])                              # the dummy's suit under steel: on a grey one only scraps of a grey plate can be told from it
LIMBS += tuple(side + joint for side in ("left", "right") for joint in around.JOINTS)          # a cap over the joint: shoulder plates, elbow and knee guards


# ------------------------------------------------------------------------------------------ recipe

def load(path: str) -> Dict[str, Any]:
    m = load_yaml(path)
    where = str(path)
    if not isinstance(m, dict) or m.get("version") != 1:
        raise ManifestError("%s: expected a version 1 outfit" % where)
    if "leg_clearance" in m:
        extra = m["leg_clearance"]
        if not isinstance(extra, list) or len(extra) != 2 or not all(
                type(v) in (int, float) and -0.04 <= v <= 0.06 for v in extra):
            raise ManifestError(f"{where}: leg_clearance needs [hip, knee] offsets in metres between -0.04 and 0.06")
    wrong = unknown_fields("outfit", m, where)
    if wrong:
        raise ManifestError("; ".join(wrong))
    base = Path(path).resolve().parent
    if not isinstance(m.get("character"), str) or not isinstance(m.get("art"), dict) or "front" not in m["art"]:
        raise ManifestError("%s: needs `character` (a compiled bundle) and `art: {front: ..., back: ...}`" % where)
    m["character"] = str((base / m["character"]).resolve())
    m["art"] = {k: str((base / v).resolve()) for k, v in m["art"].items()}
    for k, v in m["art"].items():
        if not Path(v).is_file():
            raise ManifestError("%s: art.%s: no file %s" % (where, k, v))
    pieces = m.get("pieces")
    if not isinstance(pieces, list) or not pieces:
        raise ManifestError("%s: `pieces` lists the clothes from the skin outwards" % where)
    names = set()
    for i, p in enumerate(pieces):
        at = "%s: pieces[%d]" % (where, i)
        if not isinstance(p, dict) or p.get("kind") not in KINDS:
            raise ManifestError("%s: kind must be one of %s" % (at, ", ".join(KINDS)))
        if not str(p.get("name", "")).isidentifier() or p["name"] in names:
            raise ManifestError("%s: needs a unique name of letters, digits and _" % at)
        names.add(p["name"])
        if p["kind"] in SCULPTED and not p.get("words"):
            raise ManifestError("%s: %s needs `words` describing it" % (at, p["name"]))
        if "bodice_hold" in p:
            hold = p["bodice_hold"]
            if type(hold) not in (float, int) or not 0 <= hold <= 1 or not p.get("closed") or p.get("panels"):
                raise ManifestError(f"{at}: bodice_hold needs a closed gown and a number from 0 to 1")
        for word in ("closed", "bell", "panels", "bodice_hold"):
            if p.get(word) is not None and not (p["kind"] == "coat" and p.get("grown")):
                raise ManifestError("%s: `%s` belongs on a coat with `grown: true`" % (at, word))
        if (p.get("bell") is not None or p.get("panels") is not None) and not p.get("closed"):
            raise ManifestError("%s: `bell` and `panels` need `closed: true`" % at)
        if p.get("bell") and p.get("panels"):
            raise ManifestError("%s: `panels` has no sleeves, so no `bell`" % at)
        if p["kind"] == "band" and not isinstance(p.get("height"), (int, float)):
            raise ManifestError("%s: a band needs its `height` above the floor in metres" % at)
        if p["kind"] == "wings":
            if not isinstance(p.get("colours"), list) or len(p["colours"]) < 2:
                raise ManifestError("%s: wings need `colours`, two or more from the shoulder to the tips" % at)
            p.setdefault("colour", p["colours"][0])
            p["colours"] = [rgb(c, "%s: colours" % at) for c in p["colours"]]
        if p["kind"] == "ring" and not p.get("bone"):
            raise ManifestError("%s: a ring needs the finger `bone` it sits on, or `bone: neck`" % at)
        if p["kind"] == "piece":
            if p.get("on") not in ("trunk", "head") + LIMBS:
                raise ManifestError("%s: %s goes round one part of the body: `on:` trunk, head, %s" % (at, p["name"], ", ".join(LIMBS)))
            if p.get("colour") is None:
                raise ManifestError("%s: %s needs its main `colour` (and its other colours as `trims`): that is how it is told from the body in the drawing" % (at, p["name"]))
            if p.get("moves") not in (None, "stiff", "bends", "hangs", "rides"):
                raise ManifestError("%s: moves is stiff (one hard thing), bends (with the body), hangs (on springs) or rides (a guard over a shoulder: it goes half the way with the arm)" % at)
            if p.get("close") is not None and not (p["on"] in LIMBS and type(p["close"]) in (int, float) and 0.4 <= p["close"] <= 1.95):
                raise ManifestError("%s: close is how many metres its drawings are high, 0.4 to 1.95, for a piece on a limb or a joint" % at)
            if p.get("views") is not None and (not isinstance(p["views"], list) or not p["views"] or "front" not in p["views"] or set(p["views"]) - {"front", "back", "left", "right"}):
                raise ManifestError("%s: views lists the sides a piece is drawn from, front among them: [front, left]" % at)
            if p.get("art") is not None:
                if not isinstance(p["art"], dict) or "front" not in p["art"] or set(p["art"]) - {"front", "back", "left", "right"}:
                    raise ManifestError("%s: art is {front: file, back?, left?, right?}: pictures of this piece alone" % at)
                p["art"] = {k: str((base / v).resolve()) for k, v in p["art"].items()}
                for k, v in p["art"].items():
                    if not Path(v).is_file():
                        raise ManifestError("%s: art.%s: no file %s" % (at, k, v))
            if type(p.get("bare", False)) is not bool:
                raise ManifestError("%s: bare is true or false: the piece is drawn on the bare body, not over the clothes made before it" % at)
            for k, lo, hi, what in (("outward", -90, 90, "degrees a plate on a limb sits further round to the outside than it was drawn"),
                                    ("size", 0.5, 2.0, "how large a cap over a joint is, 1 as it was drawn")):
                if p.get(k) is not None and not (type(p[k]) in (int, float) and lo <= p[k] <= hi and p.get("bare") and p["on"] in LIMBS and (k == "size") == around.is_cap(p["on"])):
                    raise ManifestError("%s: %s is %s, from %g to %g; it needs `bare: true`" % (at, k, what, lo, hi))
            if p.get("pair") and p["on"] not in LIMBS:
                raise ManifestError("%s: pair is for a piece on a limb: the same on the other side" % at)
        if p["kind"] == "cuffs":
            tied.reach_of(p, at)
            if p.get("grown") and p.get("reach") is None:
                raise ManifestError("%s: %s is grown, so it needs `reach: [from, to]` along the arm (0 elbow, 1 wrist, 2 knuckles)" % (at, p["name"]))
        elif p.get("reach") is not None:
            raise ManifestError("%s: `reach` is for cuffs; use top, hem or sleeve" % at)
        if p.get("sash") is not None:
            known = {"side", "at", "tails", "wide", "ends"}
            if p["kind"] != "band" or not isinstance(p["sash"], dict) or set(p["sash"]) - known or p["sash"].get("side", "left") not in ("left", "right"):
                raise ManifestError("%s: sash belongs on a band and takes %s (side: left or right, the hero's own)" % (at, ", ".join(sorted(known))))
        for k, lo, hi in (("detail", 0.0, 2.0), ("loose", 0.0, 0.15)):
            if p.get(k) is not None and not (isinstance(p[k], (int, float)) and lo <= p[k] <= hi):
                raise ManifestError("%s: %s is a number from %g to %g" % (at, k, lo, hi))
        if type(p.get("match", False)) is not bool or p.get("match") and p.get("colour") is None:
            raise ManifestError("%s: match is true or false: every drawing of the piece is brought to its `colour`" % at)
        if p.get("trims") is not None and not isinstance(p["trims"], list):
            raise ManifestError("%s: trims is a list of colours" % at)
        p["trims"] = [rgb(c, "%s: trims" % at) for c in p.get("trims") or []]
        for c in ("colour", "lining", "buckle", "gem"):
            if p.get(c) is not None:
                p[c] = rgb(p[c], at)
    return m


def swap(joint: str) -> str:
    return "right" + joint[4:] if joint.startswith("left") else "left" + joint[5:] if joint.startswith("right") else joint


def rgb(text: Any, where: str) -> np.ndarray:
    t = str(text).lstrip("#")
    try:
        assert len(t) == 6
        return np.array([int(t[i:i + 2], 16) for i in (0, 2, 4)], float)
    except (AssertionError, ValueError):
        raise ManifestError("%s: colours are written like \"#a8201c\", not %r" % (where, text))


# ---------------------------------------------------------------------------------- pictures, masks

def picture(path: Path) -> np.ndarray:
    """Any picture, made square on its own background."""
    im = Image.open(path).convert("RGB")
    if im.width != im.height:
        a = np.asarray(im)
        side = max(im.size)
        page = Image.new("RGB", (side, side), tuple(int(v) for v in np.median(a[:16].reshape(-1, 3), 0)))
        page.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        im = page
    return np.asarray(im.resize((dh.RES, dh.RES), Image.LANCZOS))


def solid(img: np.ndarray, least: float = 60) -> np.ndarray:
    """The one thing drawn on a plain background."""
    from scipy import ndimage
    bg = np.median(np.concatenate([img[:20].reshape(-1, 3), img[-20:].reshape(-1, 3)]).astype(float), 0)
    m = ndimage.binary_opening(np.abs(img - bg).max(-1) > least, iterations=1)
    lab, n = ndimage.label(m)
    if not n:
        return m
    size = np.bincount(lab.ravel())
    size[0] = 0
    m = ndimage.binary_closing(lab == size.argmax(), iterations=2)
    return dg.enclosed(img) if dg.pale(img) else m


def trim_only(img: np.ndarray, trim: Sequence[float], cloth: Sequence[float]) -> np.ndarray:
    """What is of a trim's colour and not merely a relative of it: sand is a shade of orange, and the orange edge
    of a sand coloured jacket must not claim the jacket."""
    from scipy import ndimage
    m = same_colour(img, trim)
    soft = np.stack([ndimage.uniform_filter(img[..., k].astype(float), 3) for k in range(3)], -1)
    hue = lambda x: np.asarray(x, float) / np.maximum(np.asarray(x, float).sum(-1, keepdims=True), 1)
    return m & (np.linalg.norm(hue(soft) - hue(trim), axis=-1) < np.linalg.norm(hue(soft) - hue(cloth), axis=-1))


def same_colour(img: np.ndarray, colour: np.ndarray) -> np.ndarray:
    """Pixels in a cloth's colour family, lit or shaded: by hue where it has one, by darkness where it has none."""
    from scipy import ndimage
    im = img.astype(float)
    if np.ptp(colour) > 40:
        a = im - im.mean(-1, keepdims=True)
        b = colour - colour.mean()
        cos = (a @ b) / (np.linalg.norm(a, axis=-1) * np.linalg.norm(b) + 1e-6)
        m = (cos > 0.85) & (np.ptp(im, axis=-1) > 0.3 * im.max(-1)) & (im.max(-1) > 40)
    else:
        m = np.abs(im - colour).max(-1) < 60
    return ndimage.binary_opening(ndimage.binary_closing(m, iterations=3), iterations=3)


def face_tint(img: np.ndarray, cam: Dict[str, float], body: dg.Body) -> Optional[float]:
    """How warm the drawn face is, as a share of its brightness."""
    row, col = int((cam["cy"] + cam["size"] / 2 - body.at("head")[1] - 0.06) / cam["size"] * dh.RES), dh.RES // 2
    r = max(4, int(0.03 / cam["size"] * dh.RES))
    face = img[max(row - r, 0):row + r, col - r:col + r].reshape(-1, 3).astype(float)
    face = face[(face[:, 0] - face[:, 2] > 45) & (face[:, 0] > 140)]
    return float(np.median((face[:, 0] - face[:, 2]) / face.sum(1))) if len(face) > 20 else None


def bare_skin(img: np.ndarray, tint: Optional[float], loose: bool = False) -> np.ndarray:
    """Where a drawing shows skin. Warm colours count, but tan linen is warm too: what is clearly less warm than the
    drawn face is cloth."""
    from scipy import ndimage
    a = img.astype(float)
    warm = (a[..., 0] - a[..., 2] > (26 if loose else 45)) & (a[..., 0] > (62 if loose else 140))
    if tint is None:
        return warm
    even = np.stack([ndimage.uniform_filter(a[..., k], 7) for k in range(3)], -1)
    return warm & ((even[..., 0] - even[..., 2]) / (even.sum(-1) + 1) > 0.87 * tint)


def lined(img: np.ndarray, colour: np.ndarray, top: int) -> np.ndarray:
    """An empty coat with the inside of its back drawn in where the front stands open, darker toward the top as an inside is."""
    m = solid(img, 75)
    out = img.copy()
    rows = np.nonzero(m.any(1))[0]
    c = dh.RES // 2
    ends = [y for y in rows if y >= top and m[y, :c].any() and m[y, c:].any()]
    if not ends:
        return img
    stop = int(np.percentile(ends, 97))                       # the back hem hangs a little higher than the front's corners
    for y in ends:
        if y > stop:
            break
        left, right = np.nonzero(m[y, :c])[0][-1], c + np.nonzero(m[y, c:])[0][0]
        if right - left > 2:
            shade = 0.45 + 0.20 * (y - top) / max(stop - top, 1)
            out[y, left + 1:right] = np.clip(np.asarray(colour, float) * shade, 0, 255).astype(np.uint8)
    return out


def forearms(body: dg.Body, cam, yaw, grow: int = 34) -> np.ndarray:
    from scipy import ndimage
    J = body.joints
    low = [k for k, j in enumerate(J) if any(w in j for w in ("LowerArm", "Hand", "Thumb", "Index", "Middle", "Ring", "Little"))]
    half, parts = cam["size"] / 2, []
    for q in body.skin():
        t = q["tri"][(q["W"][:, low].sum(1) > 0.5)[q["tri"]].all(1)]
        parts.append({"pos": dh.toward(q["pos"], cam, yaw), "tri": t, "uv": np.zeros((len(q["pos"]), 2))})
    _, pid, _ = fp.raster(parts, (-half, cam["cy"] - half, 2 * half), dh.RES)
    return ndimage.binary_dilation(pid >= 0, iterations=grow)


def without_gloves(img: np.ndarray, zone: np.ndarray, colour: np.ndarray) -> np.ndarray:
    """Erase what the forearms and hands wear, so it cannot melt into the sleeve when the piece is redrawn alone."""
    from scipy import ndimage
    bg = np.median(img[:24].reshape(-1, 3).astype(float), 0)
    out = img.astype(float)
    out[zone & ~ndimage.binary_dilation(same_colour(img, colour), iterations=2)] = bg
    lab, n = ndimage.label(np.abs(out - bg).max(-1) > 22)
    if n:
        size = np.bincount(lab.ravel())
        size[0] = 0
        out[(lab > 0) & (size[lab] < 0.05 * size.max())] = bg
    return out.astype(np.uint8)


def flaws(V: np.ndarray, F: np.ndarray) -> float:
    """How damaged a raw sculpt is: pinholes one can see through from eight sides, and loose crumbs."""
    from scipy import ndimage
    mid, seen = (V.min(0) + V.max(0)) / 2, 0
    size = float(np.ptp(V, axis=0).max()) * 1.05
    for yaw in range(0, 360, 45):
        _, pid, _ = fp.raster([{"pos": dh.turn(V - mid, yaw), "tri": F, "uv": np.zeros((len(V), 2))}], (-size / 2, -size / 2, size), 512)
        gaps, n = ndimage.label(ndimage.binary_fill_holes(pid >= 0) & (pid < 0))
        if n:
            area = np.bincount(gaps.ravel())[1:]
            seen += int(((area >= 3) & (area < 500)).sum())   # an armhole is a larger gap than that
    return seen + 200.0 * (1 - dh.pieces_of(F, len(V)).max() / len(F))


# --------------------------------------------------------------------------------------- the maker

def figure_rows(img: np.ndarray) -> np.ndarray:
    bg = np.median(img[:24].reshape(-1, 3).astype(float), 0)
    return np.nonzero((np.abs(img.astype(float) - bg).max(-1) > 40).sum(1) > 6)[0]


def zoomed_out(img: np.ndarray, guide: np.ndarray) -> bool:
    """Whether a figure that goes on past the lower edge of the guide ends well inside the drawing."""
    a, b = figure_rows(guide), figure_rows(img)
    return bool(len(a) and len(b) and a[-1] > len(guide) - 5 and b[-1] < len(img) * 0.996)


def to_guide(img: np.ndarray, guide: np.ndarray, cam) -> np.ndarray:
    """A drawing of the whole figure laid over the guide: its feet on the floor, the top of its head at the guide's."""
    a, b = figure_rows(guide), figure_rows(img)
    floor = (cam["cy"] + cam["size"] / 2) / cam["size"] * len(img)
    k = (b[-1] - b[0]) / (floor - a[0])                       # rows of the drawing for each row of the guide
    mid = img.shape[1] / 2
    page = tuple(int(v) for v in np.median(img[:24].reshape(-1, 3), 0))
    return np.asarray(Image.fromarray(img).transform(img.shape[1::-1], Image.AFFINE, (k, 0, mid * (1 - k), 0, k, b[0] - k * a[0]), Image.BICUBIC, fillcolor=page)).copy()


class Maker:
    def __init__(self, recipe: Dict[str, Any], out: Path, config: Dict[str, Any], lora: Optional[Dict[str, Any]], seeds: int, log):
        self.m, self.out, self.config, self.lora, self.seeds, self.log = recipe, out, config, lora, seeds, log
        self.body = dg.Body(recipe["character"], float(recipe.get("arm", 50)), stand_in=recipe.get("stand_in", ""))
        if any("CLOTH" in q["mat"] and "Glove" not in q["mat"] and not self.body.stands_in(q) for q in self.body.layers):
            raise ManifestError("draw-outfit: this character still wears clothes; compile it with hide_materials matching them")
        self.mesh = config.get("mesh") or {}
        self.tall = float(max(q["pos"][:, 1].max() for q in self.body.skin())) / 1.73   # the framing below suits a head this high
        self.comfy = None
        self.done: Dict[str, Any] = {}                        # name -> (V, F)
        self.pictures: Dict[str, Dict[str, np.ndarray]] = {}
        self.ropes: Dict[str, Dict[str, Any]] = {}            # their paint is made with them
        self.collars: Dict[str, np.ndarray] = {}
        self.wings: Dict[str, Any] = {}
        self.bells: Dict[str, Dict[str, np.ndarray]] = {}     # name -> per side, how far along the arm each point of a wide sleeve sits
        self.linings: Dict[str, np.ndarray] = {}              # name -> which points are lining, where that is known
        self.edges: Dict[str, Any] = {}
        self.was: Dict[str, np.ndarray] = {}                  # name -> where its points lay when it matched its drawing
        self.drawn: Dict[str, Dict[str, Any]] = {}            # sides whose first drawing is the paint
        self.notes: Dict[str, Any] = {}
        self.said: List[str] = []                             # what went wrong on the way, in words
        self.weights: Dict[str, np.ndarray] = {}              # pieces cut from the skin itself bend as it does
        self.sashes: Dict[str, Dict[str, Any]] = {}

    def view(self, size: float, middle: float) -> Dict[str, float]:
        return {"size": size * self.tall, "cy": middle * self.tall, "cz": 0.0, "chin": 1.5 * self.tall}

    # --- pictures
    def draw(self, name: str, first: np.ndarray, second: Optional[Path], prompt: str, never: str, lora=None, seed: int = 1) -> np.ndarray:
        f = self.out / (name + ".png")
        if not f.is_file():
            import io
            from .forge.comfy import Comfy, draw_clean
            from .forge.config import DEFAULTS
            from .forge.pose_normalize import workflow
            self.comfy = self.comfy or Comfy(self.config.get("comfy", ""), DEFAULTS["comfy"]["timeout_s"])
            buf = io.BytesIO()
            Image.fromarray(first).save(buf, "PNG")
            one = self.comfy.upload_image(buf.getvalue(), "lumina_%s_1.png" % name)
            two = self.comfy.upload_image(Path(second).read_bytes(), "lumina_%s_2.png" % name) if second else None

            def build(s):
                wf = workflow({"comfy": DEFAULTS["comfy"]}, one, s, prompt, never, lora)
                if two:
                    wf["9"] = {"class_type": "LoadImage", "inputs": {"image": two}}
                    wf["4"]["inputs"]["images.image_2"] = ["9", 0]
                return wf
            f.write_bytes(draw_clean(self.comfy, build, seed, name, self.out / "grainy", self.log))
            self.log("[lumina] outfit: drew %s" % name)
        return picture(f)

    def free(self):
        if self.comfy is not None:
            self.comfy.free()
            self.comfy = None

    def guide(self, cam, yaw, bare: bool = False, suit: bool = False) -> np.ndarray:
        under = [] if bare else [dict(self.layer(n), rgb=self.tone(n)) for n in self.done]
        return dh.shaded(self.body.mannequin(under, suit=PINK) if suit else self.body.mannequin(under), cam, yaw, dh.RES)[0]

    @staticmethod
    def suited(p) -> bool:
        """Whether a piece is drawn on the pink suit: a grey one on the bare body."""
        if p.get("colour") is None:
            return False
        if p["kind"] == "fitted" and p.get("shell"):          # grey trousers on a grey dummy: nothing says where they begin, and a model hands the dummy back
            return bool(np.ptp(p["colour"]) < 24 and np.abs(np.asarray(p["colour"], float) - (150, 152, 158)).max() < 60)
        return bool(p.get("bare")) and p["kind"] == "piece" and np.ptp(p["colour"]) < 24

    def bare(self, img: np.ndarray, cam, side: str, tint: Optional[float], own: Optional[np.ndarray]) -> np.ndarray:
        """Where a dressed mannequin was left undressed: still the grey it was handed in with, or skin. Grey cloth cannot be told from it."""
        from scipy import ndimage
        body = np.abs(self.guide(cam, dg.SIDES[side]).astype(float) - 238).max(-1) > 12
        a = img.astype(float)
        grey = (np.ptp(a, axis=-1) < 18) & (a.mean(-1) > 105) & (a.mean(-1) < 222) & (np.abs(a - np.median(a[:24].reshape(-1, 3), 0)).max(-1) > 9)
        if own is not None and np.ptp(own) < 25 and 105 < np.mean(own) < 222:
            grey[:] = False
        return ndimage.binary_opening(body & (grey | bare_skin(img, tint, True)), iterations=2)

    def cloth_edge(self, nude: np.ndarray, cam, side: str) -> np.ndarray:
        """Cloth or not, for the whole picture: past the body's outline, and on the line itself, it is what the body beside it is."""
        from scipy import ndimage
        body = np.abs(self.guide(cam, dg.SIDES[side]).astype(float) - 238).max(-1) > 12
        i = ndimage.distance_transform_edt(~ndimage.binary_erosion(body, iterations=4), return_distances=False, return_indices=True)
        return ~nude[i[0], i[1]]

    def own_cloth(self, p, img: np.ndarray, cam, side: str) -> np.ndarray:
        """Brown cloth is as warm as skin: what is nearer to the garment's own colour than to the skin of this very drawing is cloth."""
        body = np.abs(self.guide(cam, dg.SIDES[side]).astype(float) - 238).max(-1) > 12
        head = int((cam["cy"] + cam["size"] / 2 - self.body.at("neck")[1]) / cam["size"] * dh.RES)
        skin = img[:max(head, 0)][(body & bare_skin(img, None))[:max(head, 0)]]
        if p.get("colour") is None or len(skin) < 200:
            return np.zeros(body.shape, bool)
        far = lambda c: np.abs(img.astype(float) - np.asarray(c, float)).sum(-1)
        return bare_skin(img, None, True) & (far(p["colour"]) < far(np.median(skin, 0)))

    def left_grey(self, p, cam, img: np.ndarray, side: str) -> float:
        """The share of the legs a drawing forgot to dress."""
        top = float(p.get("top") or 9.0)
        hi, lo = min(self.body.at("leftUpperLeg")[1] - 0.08, top), max(float(p.get("hem", 0.0)), self.body.at("leftFoot")[1])
        row = lambda y: int((cam["cy"] + cam["size"] / 2 - y) / cam["size"] * dh.RES)
        body = np.abs(self.guide(cam, dg.SIDES[side]).astype(float) - 238).max(-1) > 12
        legs = body[max(row(hi), 0):row(lo)]
        if not legs.any() or hi - lo <= 0.2:
            return 0.0
        left = self.bare(img, cam, side, None, p.get("colour")) & ~self.own_cloth(p, img, cam, side)
        return float(left[max(row(hi), 0):row(lo)][legs].mean())

    def dressed(self, p, cam, side: str) -> np.ndarray:
        """`worn`, drawn again when the legs come back as the bare mannequin: a model asked for a vest and trousers at once often stops at the vest."""
        best, least = None, 9.0
        for attempt in range(1, 4):
            again = attempt > 1
            if again and not self.config.get("comfy") and not (self.out / ("%s_worn_%s_%d.png" % (p["name"], side, attempt))).is_file():
                break
            img = self.worn(p, cam, side, attempt)
            share = self.left_grey(p, cam, img, side)
            if share < least:
                best, least = img, share
            if share < 0.35:
                return best
            self.log("[lumina] outfit: %s: %.0f%% of the legs came back undressed from the %s%s" % (p["name"], share * 100, side, "" if attempt == 3 else "; drawing it again"))
        if least > 0.7 and p.get("shell") and p.get("top"):       # there is no such garment in any of the drawings, and nothing to cut out
            raise ManifestError("%s: the trousers were left out of every drawing from the %s (%s). A detail in `words`, such as a patch on one knee, is often all that gets drawn: say only the cloth"
                                % (p["name"], side, self.out / ("%s_worn_%s.png" % (p["name"], side))))
        self.said.append("%s: the drawing from the %s left the legs undressed, so they are painted grey. Make two pieces: the trousers first (`kind: fitted, shell: true, top: <waist>`), then the "
                         "top (`hem: <just below the waist>`), each with only its own words" % (p["name"], side))
        return best

    def worn(self, p, cam, side: str, attempt: int = 1) -> np.ndarray:
        """The piece drawn on the mannequin. Handed a figure cut off at the knees, a model sometimes draws all of it, smaller: then nothing lies where the body has it, and it is drawn again."""
        guide = self.guide(cam, dg.SIDES[side], bool(p.get("bare")), self.suited(p))
        if p.get("close"):                                    # one joint seen from near has no feet to look for
            return self._worn(p, cam, side, attempt, guide)
        for again in range(3):
            img = self._worn(p, cam, side, attempt + 10 * again, guide)
            small, bare = zoomed_out(img, guide), self.undressed(p, cam, img, guide)
            if not small and not bare:
                return img
            self.log("[lumina] outfit: %s, %s: %s; drawn again" % (p["name"], side, "the whole figure was drawn instead of the part asked for" if small else "the mannequin came back without it"))
        if bare:
            self.said.append("%s: no drawing of its %s shows it on the mannequin; look at %s_worn_%s*.png, and change its words" % (p["name"], side, p["name"], side))
        if not small:
            return img
        self.notes.setdefault(p["name"], {}).setdefault("zoomed_out", []).append(side)
        return to_guide(img, guide, cam)

    def undressed(self, p, cam, img: np.ndarray, guide: np.ndarray) -> bool:
        """Whether a shirt, a coat or trousers were left out: down the middle of the figure the drawing is still what was handed in."""
        if p["kind"] not in ("coat", "fitted") or p.get("bare") or p.get("colour") is None:
            return False
        hi, lo = float(p.get("top") or self.body.at("neck")[1] - 0.06), max(float(p.get("hem", self.body.at("hips")[1])), 0.1)
        row = lambda y: int(np.clip((cam["cy"] + cam["size"] / 2 - y) / cam["size"] * dh.RES, 0, dh.RES - 1))
        if row(lo) - row(hi) < 20:
            return False
        c = int(0.15 / cam["size"] * dh.RES)
        cut = np.s_[row(hi):row(lo), dh.RES // 2 - c:dh.RES // 2 + c]
        a, g = img[cut].astype(float), guide[cut].astype(float)
        on = np.abs(g - 238).max(-1) > 12
        if not on.any() or np.abs(np.median(g[on], 0) - p["colour"]).max() < 32:      # grey cloth on the grey mannequin cannot be told
            return False
        return bool((np.abs(a - g).max(-1)[on] < 30).mean() > 0.5)

    def _worn(self, p, cam, side: str, attempt: int, guide: np.ndarray) -> np.ndarray:
        own = p.get("art") or {}                              # a picture of this piece alone: shown the whole figure, a model asked for a knee guard draws the breastplate
        art = own.get(side) or own.get("front") or (self.m["art"].get(side) if side in ("front", "back") else None) or self.m["art"]["front"]
        see = {**dg.SEE, "front": "seen straight from the front", "back": "seen straight from behind"}[side]
        what = "Add only this piece" if p["kind"] in ("coat", "hat", "piece") else "No coat and nothing over it"
        if side == "back":
            what += ". From behind, buttons, clasps, zips, laces and openings at the front cannot be seen: draw the plain back as in picture 2"
        more = " Every part named is drawn, the legs too: trousers reach from the waist to the ankles on both legs." if attempt % 10 > 1 else ""
        if attempt > 10:
            more += " Picture 1 is cut off by its lower edge: keep that framing, and draw no more of the legs than picture 1 shows."
        if p["kind"] == "piece" and p["on"] in LIMBS and side in ("front", "back"):      # its own left is the picture's right, and a model does not work that out
            right = p["on"].startswith("left") == (side == "front")
            limb = "arm" if any(w in p["on"] for w in ("Arm", "Shoulder", "Elbow")) else "leg"
            what += ". It is worn on the %s at the %s side of the picture, and it is the only thing worn on that %s" % (limb, "RIGHT" if right else "LEFT", limb)
        if own or p.get("close"):
            what += ". Picture 2 shows this piece from close up, with bits of its neighbours at the edges: leave those out" if own else ""
            what += ". Picture 1 is a close view of one part of the body, cut off by the frame: keep the same framing and size, and draw no more of the body" if p.get("close") else ""
        return self.draw("%s_worn_%s%s" % (p["name"], side, "_%d" % attempt if attempt > 1 else ""), guide, Path(art),
                         "Edit picture 1: dress the mannequin in picture 1 in this from the character in picture 2, %s: %s. %s. Keep picture 1 exactly as it "
                         "is: the same pose, arm angle, head size, position, bald head, hands, legs and feet; what is not dressed stays a plain %s mannequin suit.%s %s" % (see, p.get("back_words", p["words"]) if side == "back" else p["words"], what, "pink" if self.suited(p) else "grey", more, STYLE),
                         NEVER + (", slit, vent, split, opening at the back" if side == "back" and p.get("vent") is False else ""), self.lora, attempt)

    # --- sculpts
    def sculpt(self, name: str, img: np.ndarray, mask: np.ndarray) -> List[Any]:
        cut = Image.fromarray(np.dstack([img, mask * np.uint8(255)]))
        ys, xs = np.nonzero(mask)
        r = int(0.62 * max(np.ptp(ys), np.ptp(xs)))
        if r < 0.3 * dh.RES:                                  # a small thing on a large page: closer, or the sculptor sees nothing
            x, y = (xs.min() + xs.max()) // 2, (ys.min() + ys.max()) // 2
            cut = cut.crop((x - r, y - r, x + r, y + r)).resize((dh.RES, dh.RES), Image.LANCZOS)
        cut.save(self.out / (name + "_cut.png"))
        files = ["%s_%d.npz" % (name, s) for s in range(1, self.seeds + 1)]
        todo = [f for f in files if not (self.out / f).is_file()]
        if todo:
            self.free()                                       # the sculptor needs the memory
            if self.config.get("comfy"):
                dh.release(self.config["comfy"])
            for k in ("python", "model_root", "weights"):
                if not self.mesh.get(k):
                    raise ManifestError("draw-outfit: mesh.%s is not set in the generators config" % k)
            host = self.mesh.get("host")
            work = (self.mesh.get("workdir") or "/tmp/lumina_hair").rstrip("/") + "/" + self.out.resolve().name if host else str(self.out.resolve())
            job = {"model_root": self.mesh["model_root"], "weights": self.mesh["weights"], "faces": 160000,
                   "items": [{"image": name + "_cut.png", "seed": files.index(f) + 1, "out": f} for f in todo]}
            (self.out / (name + "_job.json")).write_text(json.dumps(job, indent=1))
            worker = Path(__file__).parent / "forge/workers/triposg_worker.py"
            ssh = ["-F", "/dev/null", "-o", "BatchMode=yes"]

            def run(cmd, cwd=None):
                r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
                if r.returncode:
                    raise ManifestError("draw-outfit: %s failed: %s" % (cmd[0], (r.stderr.strip().splitlines() or ["no output"])[-1]))

            self.log("[lumina] outfit: sculpting %s" % name)
            if host:
                run(["ssh", *ssh, host, "mkdir -p " + shlex.quote(work)])
                run(["scp", "-q", *ssh, str(worker), str(self.out / (name + "_job.json")), str(self.out / (name + "_cut.png")), "%s:%s/" % (host, work)])
                run(["ssh", *ssh, host, "cd %s && %s triposg_worker.py %s_job.json" % (shlex.quote(work), shlex.quote(self.mesh["python"]), name)])
                run(["scp", "-q", *ssh, *("%s:%s/%s" % (host, work, f) for f in todo), str(self.out) + "/"])
            else:
                run([self.mesh["python"], str(worker), name + "_job.json"], cwd=self.out)
        found = []
        for f in files:
            z = np.load(self.out / f)
            V, F = z["v"].astype(float), z["f"].astype(int)
            n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
            if (n * V[F].mean(1)).sum() < 0:
                F = F[:, ::-1]
            found.append((flaws(V, F), f, V, F))
        best = min(found, key=lambda x: x[0])                 # the fewest pinholes and loose crumbs
        self.notes.setdefault(name, {}).update(sculpt=best[1], flaws={x[1]: round(x[0], 1) for x in found})
        return [best[2], best[3]]

    # --- layers
    def layer(self, name):
        V, F = self.done[name]
        return {"mat": name, "pos": V, "tri": F, "uv": np.zeros((len(V), 2))}

    def tone(self, name):
        p = next(q for q in self.m["pieces"] if name == q["name"] or name.startswith(q["name"] + "_"))
        if name.endswith(("_cord", "_peg")):
            return (104, 78, 50) if name.endswith("_cord") else (92, 58, 34)
        c = p.get("gem") if name.endswith("_gem") else p.get("buckle") if name.endswith("_buckle") else p.get("colour")
        return tuple(np.maximum(c if c is not None else np.array([66.0, 64, 70]), 28))

    def under(self):
        """Everything the next piece has to stay outside of."""
        P, N, _ = self.body.cloud(self.body.skin())
        if any(p.get("room") is not None for p in self.m["pieces"]):
            open_ = dg.open_skin(self.body, self.body.skin())
            P, N = P[open_], N[open_]
        more = [dg.outer(*self.done[n], P, N) for n in self.done if len(self.done[n][0]) > 400]
        if any(p["kind"] == "fitted" and p["name"] in self.done for p in self.m["pieces"]):
            real = [q for q in self.body.skin() if not self.body.stands_in(q)]   # the stand-in is gone from the finished character
            P, N, _ = self.body.cloud(real)
        return np.concatenate([P] + [m[0] for m in more]), np.concatenate([N] + [m[1] for m in more])

    def legs(self):
        """Where the legs part: the middle, and the height of the crotch."""
        P = np.concatenate([q["pos"] for q in self.body.skin()])
        mid = float((self.body.at("leftUpperLeg")[0] + self.body.at("rightUpperLeg")[0]) / 2)
        hip = self.body.at("hips")[1]
        seam = P[(np.abs(P[:, 0] - mid) < 0.008) & (P[:, 1] < hip) & (P[:, 1] > hip - 0.25)]   # not where the feet touch
        return (mid, float(seam[:, 1].min()) - 0.012) if len(seam) else None

    # --- kinds
    def make(self, p: Dict[str, Any]) -> None:
        getattr(self, "_" + p["kind"])(p)

    def _shoes(self, p):
        n = p["name"]
        img = self.draw(n + "_alone", picture(Path(self.m["art"]["front"])), None,
                        "Draw only one single shoe of the character in picture 1, the left one, by itself, large, in exact side profile with the toe pointing "
                        "to the left: %s. The top is open and empty. One shoe only. No leg, no trousers, no person. %s" % (p["words"], STYLE),
                        "two shoes, pair, leg, person, trousers, text")
        if p.get("grown"):
            from . import grown_coat
            V, F = grown_coat.boot(self.body, float(p["top"]))
            self.done[n + "_l"], self.done[n + "_r"] = (V, F), dg.mirror(V, F)
            self.pictures[n] = {"front": img}
            return
        V, F = self.sculpt(n, img, solid(img))
        V = dg.shoe(V, self.body, "left", top=p.get("top"))
        V, F = dg.tidy(V, F, self.mesh, int(p.get("triangles", 30000)), voxel=0.0016, close=0.009, smooth=0.0014)
        legs = [k for k in self.done if len(self.done[k][0]) > 400]
        if legs:                                              # boots over trousers; the foot itself is hidden, so skin does not push
            P, N, _ = self.body.cloud(self.body.skin())
            out = [dg.outer(*self.done[k], P, N) for k in legs]
            P, N = np.concatenate([o[0] for o in out]), np.concatenate([o[1] for o in out])
            low = (P[:, 1] < V[:, 1].max() + 0.05) & (P[:, 0] > 0)
            if low.any():
                V = dg.clear(V, F, P[low], N[low], margin=0.003, cloth=0.004, soft=20)
        self.done[n + "_l"], self.done[n + "_r"] = (V, F), dg.mirror(V, F)
        self.pictures[n] = {"front": img}

    def _hat(self, p):
        n = p["name"]
        img = self.draw(n + "_alone", picture(Path(self.m["art"]["front"])), None,
                        "Draw only the hat of the character in picture 1, by itself, large, seen straight from the front at eye level: %s. It stands level, as if "
                        "worn by an invisible head, and the opening for the head is empty. The whole hat is visible. No person, no face, no hair. %s" % (p["words"], STYLE),
                        "person, head, face, hair, ears, neck, body, clothes, two hats, cropped, text")
        P, _, W = self.body.cloud(self.body.skin())
        skull = P[W[:, self.body.joints.index("head")] > 0.8]
        lo, hi = skull.min(0), skull.max(0)
        if p.get("beret"):
            from . import hats
            k = p["beret"] if isinstance(p["beret"], dict) else {}
            V, F, c = hats.beret(skull, float(p.get("wide", 0.38)), float(p.get("height", hi[1] - 0.055)), **{x: float(v) for x, v in k.items() if x in ("hair", "tall", "tilt", "back", "aside")})
            self.done[n], self.pictures[n] = (V, F), {"front": img, **({"back": picture(Path(self.m["art"]["back"]))} if "back" in self.m["art"] else {})}
            if p.get("buckle") is not None:
                self.done[n + "_buckle"] = hats.boss(V, c, float(k.get("boss_at", 38)), float(k.get("boss_high", 0.05)), float(k.get("boss_size", 0.075)))
            return
        V, F = self.sculpt(n, img, solid(img))
        wide = float(p.get("wide", 3.0 * (hi[0] - lo[0])))    # brim to brim
        V = (V - (V.min(0) + V.max(0)) / 2) * wide / np.ptp(V[:, 0])
        rim = dg.rim(V)                                       # a brim may tilt and wave: its height is that of the whole rim
        rest = float(p.get("height", hi[1] - 0.24 * (hi[1] - lo[1])))
        V = V + [(lo[0] + hi[0]) / 2 - rim[:, 0].mean(), rest - rim[:, 1].mean(), (lo[2] + hi[2]) / 2 - rim[:, 2].mean()]
        self.done[n] = dg.tidy(V, F, self.mesh, int(p.get("triangles", 40000)), voxel=0.0022, close=0.004)
        self.pictures[n] = {"front": img, **({"back": picture(Path(self.m["art"]["back"]))} if "back" in self.m["art"] else {})}
        # it was sculpted from this very drawing: centre the drawing on it and it is the front's paint
        mask = solid(img)
        ys, xs = np.nonzero(mask)
        x, y, r = (xs.min() + xs.max()) // 2, (ys.min() + ys.max()) // 2, dh.RES // 2
        page = tuple(int(v) for v in np.median(img[:20].reshape(-1, 3), 0))
        square = Image.new("RGB", (2 * dh.RES, 2 * dh.RES), page)
        square.paste(Image.fromarray(img), (r, r))
        centred = np.asarray(square.crop((x, y, x + dh.RES, y + dh.RES)))
        lo, hi = V.min(0), V.max(0)
        cam = {"size": float((hi[0] - lo[0]) / np.ptp(xs) * dh.RES), "cy": float((lo[1] + hi[1]) / 2), "cz": float((lo[2] + hi[2]) / 2), "chin": 0.0}
        self.drawn[n] = {"front": (centred, solid(centred), cam)}

    def _fitted(self, p):
        from scipy import ndimage
        n, cam = p["name"], self.view(1.80, 0.86)
        if float(p.get("hem", 0.0)) > self.body.at("hips")[1] and not p.get("shell"):                 # a scarf, a bib: drawn from close by
            cam = self.view(0.70, (self.body.at("neck")[1] - 0.06) / self.tall)
        with_legs = p.get("shell") and float(p.get("hem", 0.0)) < self.body.at("leftLowerLeg")[1]
        img, back = (self.dressed(p, cam, s) if with_legs else self.worn(p, cam, s) for s in ("front", "back"))
        tint = face_tint(img, cam, self.body) or face_tint(self.guide(cam, 0), cam, self.body)   # a face drawn grey: the character's own
        if p.get("shell"):
            from . import grown_coat
            room = float(p.get("room", 0.006))
            V, F = dg.shell(self.body, float(p.get("hem", 0.0)), room, top=float(p["top"]) if p.get("top") is not None else None, sleeve=float(p.get("sleeve", 0.0)),
                            neck=float(p["neck"]) if p.get("neck") is not None else None)
            own = {s: self.own_cloth(p, im, cam, s) if with_legs else np.zeros(im.shape[:2], bool) for s, im in (("front", img), ("back", back))}
            nude = {s: ndimage.binary_dilation(self.bare(im, cam, s, tint, p.get("colour")) & ~own[s], iterations=2) for s, im in (("front", img), ("back", back))}
            if p.get("sleeve") is None and p.get("top") is None:          # a vest ends where the drawing shows the bare shoulder, not at the joint
                before = len(F)
                V, F, _ = tied.cut_to(V, F, [(self.cloth_edge(nude[s], cam, s), cam, dg.SIDES[s]) for s in nude])
                if len(F) < before:
                    V = grown_coat.even_rim(V, F, 12)
                self.notes.setdefault(n, {})["cut_back"] = round(1 - len(F) / before, 3)
            collar = None
            if p.get("stand"):                                # a stiff collar that stands up from the neckline
                collar = grown_coat.standing_collar(V, F, self.body, *(float(x) for x in p["stand"]))
                if collar is None:
                    self.said.append("%s: no neckline to stand a collar on" % n)
            self.was[n] = V
            P, N = self.under()
            if p.get("top") is not None:                      # trousers end level at the waist
                rim = np.unique(grown_coat.rims(F))
                V[rim[V[rim, 1] > float(p["top"]) - 0.03], 1] = float(p["top"])
            if V[:, 1].max() > self.body.at("chest")[1]:
                V = grown_coat.drape(V, F, self.body, self.body.at("hips")[1] + 0.12, 0.35)      # cloth does not dive between the breasts
            tops = [float(q["top"]) - 0.015 for q in self.m["pieces"] if q["kind"] == "shoes" and q.get("top") is not None]
            for sign in (1, -1):                              # trouser legs hang straight past the calves
                leg = (V[:, 0] * sign > 0) & (V[:, 1] < self.body.at("leftUpperLeg")[1] - 0.10)
                if leg.sum() > 100:
                    V = grown_coat.hang(V, F, leg, max([float(p.get("hem", 0.0)) + 0.02] + tops), self.body.at("leftUpperLeg")[1] - 0.14, 0.6, fade=0.05)
            if p.get("loose"):
                V = grown_coat.baggy(V, F, self.body, float(p["loose"]), max([float(p.get("hem", 0.0))] + [t + 0.03 for t in tops]))
            if collar is not None:
                W, G = grown_coat.two_walls(*collar, 0.003)
                self.collars[n] = np.r_[np.zeros(len(V), bool), np.ones(len(W), bool)]
                V, F, self.was[n] = np.concatenate([V, W]), np.concatenate([F, G + len(V)]), np.concatenate([self.was[n], W])
            self.done[n] = (V, F)
            self.pictures[n] = {"front": img, "back": back}
            shut = lambda im: solid(im, 40) & ~ndimage.binary_opening(bare_skin(im, tint, True), iterations=2)
            self.drawn[n] = {s: (im, (shut(im) | own[s] & solid(im, 40)) & ~nude[s], cam) for s, im in (("front", img), ("back", back))}
            return
        skin = ndimage.binary_opening(bare_skin(img, tint), iterations=2)
        bg = np.median(img[:24].reshape(-1, 3).astype(float), 0)
        m = (np.abs(img - bg).max(-1) > 48) & ~ndimage.binary_dilation(skin, iterations=2) & ~forearms(self.body, cam, 0, 14)
        row = lambda y: int((cam["cy"] + cam["size"] / 2 - y) / cam["size"] * dh.RES)
        # white cloth is as pale as the page, but the page cannot get to it past the outlines
        lab, _ = ndimage.label(np.abs(img - bg).max(-1) <= 48)
        edge = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
        shut = (lab > 0) & ~np.isin(lab, edge)
        shut[row(self.body.at("hips")[1]):] = False
        m |= shut
        # arms left bare are drawn in the mannequin's grey; sculpted along they would be a second pair of sleeves
        a = img.astype(int)
        small = float(p.get("hem", 0.0)) > self.body.at("hips")[1]
        grey = ndimage.binary_opening((np.ptp(a, axis=-1) < (12 if small else 16)) & (a.mean(-1) > 95) & (a.mean(-1) < (244 if small else 205)), iterations=2)
        out_ = np.abs(np.arange(dh.RES) - dh.RES // 2) > (abs(self.body.at("leftUpperArm")[0]) - 0.01) / cam["size"] * dh.RES
        throat = np.arange(dh.RES) < row(self.body.at("neck")[1] - 0.01)      # and a grey neck is not a collar
        m &= ~(ndimage.binary_dilation(grey, iterations=2) & throat[:, None])
        m &= ~(ndimage.binary_dilation(grey, iterations=2) & out_[None] & (np.arange(dh.RES)[:, None] < row(self.body.at("hips")[1])))
        m[:row(self.body.at("head")[1] + 0.02)] = False
        hem = float(p.get("hem", 0.0))
        m[row(hem - 0.01):] = False
        holes = ndimage.binary_fill_holes(m) & ~m             # a brown fold or button inside the cloth is cloth; the gap between the legs is not
        lab, k = ndimage.label(holes)
        page = np.abs(img - bg).max(-1) <= 48
        for j in range(1, k + 1):
            if page[lab == j].mean() < 0.3:
                m |= lab == j
        if hem > self.body.at("hips")[1]:                     # a scarf, a bib: round it the drawing shows only the bare mannequin
            m &= ~ndimage.binary_dilation(grey, iterations=2)
        m = ndimage.binary_opening(m, iterations=2 if hem > self.body.at("hips")[1] else 5)
        lab, _ = ndimage.label(m)
        size = np.bincount(lab.ravel())
        size[0] = 0
        m = lab == size.argmax()
        V, F = self.sculpt(n, img, m)
        if small:                                             # tied round the neck and lying on the chest
            self.done[n], self.was[n] = self.laid_on(V, F, m, cam)
            self.pictures[n] = {"front": img, "back": back}
            cloth = lambda im: solid(im, 40) & ~ndimage.binary_opening(bare_skin(im, tint, True), iterations=2) & ~ndimage.binary_opening(np.ptp(im.astype(int), axis=-1) < 12, iterations=2)
            self.drawn[n] = {s: (im, cloth(im), cam) for s, im in (("front", img), ("back", back))}
            return
        V = dg.place(V, m, cam, 0, self.body, room=0.004)
        V, F = dg.tidy(V, F, self.mesh, int(p.get("triangles", 80000)), voxel=0.002, close=0.0025, smooth=0.0018,
                       legs=self.legs())
        if hem > 0:
            V, F = dg.hemmed(V, F, hem)
        P, N = self.under()
        self.was[n] = V
        if p.get("room") is not None:
            V = dg.neaten(V, F, 12)
        V = dg.surround(V, F, self.body, P)
        if p.get("room") is not None:
            V = dg.tailor(V, F, P, self.body, float(p["room"]))
        self.done[n] = (dg.clear(V, F, P, N, margin=0.002, cloth=0.003, soft=12), F)
        self.pictures[n] = {"front": img, "back": back}
        def dark(im):                                         # the clothes: neither page nor skin, lit or in shadow
            warm = bare_skin(im, tint, True)
            page = np.abs(im - np.median(im[:24].reshape(-1, 3).astype(float), 0)).max(-1) <= 48
            return ~page & ~ndimage.binary_dilation(ndimage.binary_opening(warm, iterations=2), iterations=3)
        self.drawn[n] = {s: (im, dark(im), cam) for s, im in (("front", img), ("back", back))}

    def sleeveless(self, name):
        """A piece without its wide sleeves: they hang beside the waist and are not part of it. A tabard has none, and stays two panels."""
        V, F = self.done[name]
        far = np.maximum(*self.bells[name].values()) >= 0 if name in self.bells else np.zeros(len(V), bool)
        return dg.largest(V, F[~far[F].any(1)]) if far.any() else (V, F)

    def _band(self, p):
        n, y, tall = p["name"], float(p["height"]), float(p.get("tall", 0.036))
        big = max(self.done, key=lambda k: len(self.done[k][0])) if self.done else None
        coats = [q["name"] for q in self.m["pieces"] if q["kind"] == "coat" and q["name"] in self.done]
        if p.get("cinch", bool(p.get("rope"))) and coats and not next(q for q in self.m["pieces"] if q["name"] == coats[-1]).get("grown"):     # a tied belt draws the coat in
            low = np.concatenate([q["pos"] for q in self.body.skin()] + [self.done[q["name"]][0] for q in self.m["pieces"] if q["kind"] == "fitted" and q["name"] in self.done])
            low = low[dg.off_arms(low, self.body)]
            self.done[coats[-1]] = (dg.cinch(*self.done[coats[-1]], low, y, tall, bite=0.005 if p.get("rope") else 0.0), self.done[coats[-1]][1])
            big = coats[-1]
        V, F = self.done[big] if big else (np.concatenate([q["pos"] for q in self.body.skin()]), None)
        if big:
            V, F = self.sleeveless(big)
        V = dg.round_waist(V, F, y, tall) if F is not None else V[dg.off_arms(V, self.body)]    # sleeves hang beside the waist: they are not part of it
        shut = [q["name"] for q in self.m["pieces"] if q["kind"] == "coat" and q.get("closed") and q["name"] in self.done and q["name"] != big]
        for k in shut:                                        # a closed coat or tabard is outside whatever has the most points
            W, G = self.sleeveless(k)
            if (np.abs(W[:, 1] - y) < 0.02).sum() > 20:
                V = np.concatenate([V, dg.round_waist(W, G, y, tall)])
        near = V[np.abs(V[:, 1] - y) < 0.02]
        middle = np.array([0, y, near[:, 2].mean()])
        Vb, Fb, ring = dg.band(V, F, middle, y, 0.011 if p.get("rope") else tall, float(p.get("thick", 0.005)))
        if p.get("sash") is not None:
            k = p["sash"]
            made = tied.sash(ring, middle, y, tall, self.tone(n), k.get("side", "left"), float(k.get("at", 38)), float(k.get("tails", 0.40)), float(k.get("wide", 0.085)), int(k.get("ends", 2)))
            P, N = self.under()
            hangs = made["tail"] >= 0                         # the ends lie on what they hang over, trousers cut wide included
            free = dg.clear(made["V"], made["F"], P, N, margin=0.004, cloth=0.007, soft=30)
            moved = np.where(hangs[:, None], free - made["V"], 0.0)
            made["V"] = made["V"] + moved
            for i, node in enumerate(made["nodes"]):
                own = np.nonzero((made["tail"] == i // 5) & (np.abs(made["along"] * 4 - i % 5) < 0.6))[0]
                node["at"] = node["at"] + moved[own].mean(0)
            Vb, Fb, self.sashes[n], self.ropes[n] = made["V"], made["F"], made, made["baked"]
        elif p.get("rope"):                                     # a round rope lies in the waist's hollow, a flat strap spans it
            turns = int(p.get("turns", 1))
            Vb, Fb, self.ropes[n] = dg.rope(ring, middle, y, tall / turns, turns=turns, colour=self.tone(n))
        self.done[n] = (Vb, Fb)
        if p.get("buckle") is not None:
            z = Vb[np.abs(Vb[:, 0]) < 0.02][:, 2].max()
            self.done[n + "_buckle"] = dg.buckle(np.array([0, y, z + 0.003]), np.array([0, 0, 1.0]), tall * 1.5, tall * 1.28, 0.0032)

    def laid_on(self, V, F, m, cam):
        """A small thing worn on the chest: as drawn from the front, lying on what is under it, and a band round the neck to hold it."""
        from scipy import ndimage
        from . import grown_coat
        V = dg.place(V, m, cam, 0, self.body, surround=False)
        V, F = dg.tidy(V, F, self.mesh, 24000, voxel=0.0011, close=0.002, smooth=0.0008)
        top = self.body.at("neck")[1] + 0.028                 # a redrawn neck is never quite as long as hers: tied where her throat is
        drop = np.percentile(V[:, 1], 99) - top
        P = np.concatenate([q["pos"] for q in self.body.skin()] + [self.done[q["name"]][0] for q in self.m["pieces"] if q["kind"] == "fitted" and q["name"] in self.done])
        B, T = grown_coat.neckband(P, self.body, top - 0.35 * np.ptp(V[:, 1]))
        half = cam["size"] / 2
        parts = [{"pos": B, "tri": T, "uv": np.zeros((len(B), 2))}] + [{"pos": q["pos"], "tri": q["tri"], "uv": np.zeros((len(q["pos"]), 2))} for q in self.body.skin()]
        parts += [{"pos": self.done[q["name"]][0], "tri": self.done[q["name"]][1], "uv": np.zeros((len(self.done[q["name"]][0]), 2))} for q in self.m["pieces"] if q["kind"] == "fitted" and q["name"] in self.done]
        z, pid, _ = fp.raster(parts, (-half, cam["cy"] - half, 2 * half), dh.RES)
        i = ndimage.distance_transform_edt(pid < 0, return_distances=False, return_indices=True)
        ground = ndimage.gaussian_filter(z[i[0], i[1]], 5)
        px = np.clip(dh.pixels(V, cam, 0).astype(int), 0, dh.RES - 1)
        g = ground[px[:, 1], px[:, 0]]
        cell = np.round(V[:, :2] / 0.007).astype(int)         # its own thickness only: a sculptor leans a bow away from the page
        key = np.unique(cell, axis=0, return_inverse=True)[1].ravel()
        low = np.full(key.max() + 1, np.inf)
        np.minimum.at(low, key, V[:, 2])
        A, deg = dg.dh.neighbours(F, len(V))
        deep = np.clip(V[:, 2] - dg.spread(A, deg, low[key][:, None], 40)[:, 0], 0, None)
        k = min(1.0, 0.016 / max(float(np.percentile(deep, 98)), 1e-3))
        px = np.clip(dh.pixels(V - [0, drop, 0], cam, 0).astype(int), 0, dh.RES - 1)
        g = ground[px[:, 1], px[:, 0]]
        V = np.c_[V[:, 0], V[:, 1] - drop, g + 0.003 + deep * k]
        return (np.concatenate([V, B]), np.concatenate([F, T + len(V)])), np.concatenate([V + [0, drop, 0], B + [0, drop, 0]])

    def own(self, p, im) -> np.ndarray:
        """A coat's pixels in a drawing: its colour, and its trims where they touch it."""
        from scipy import ndimage
        m = same_colour(im, p["colour"])
        page = np.median(im[:24].reshape(-1, 3).astype(float), 0)
        if np.abs(page - p["colour"]).max() < 75:             # cream cloth on a light page: the page is of its colour as well
            m &= dg.enclosed(im)
        if np.ptp(p["colour"]) <= 40:                         # told by darkness alone: the shaded side of the grey trousers below is no part of a brown jacket
            off = lambda c: np.abs(im.astype(float) - c).max(-1)
            for q in getattr(self, "m", {}).get("pieces", []):
                if q["kind"] == "fitted" and q is not p and q.get("colour") is not None and np.abs(q["colour"] - p["colour"]).max() > 30:
                    m &= ~ndimage.binary_opening(off(q["colour"]) < 0.8 * off(p["colour"]), iterations=2)
        near = ndimage.binary_dilation(m, iterations=22)
        for c in p["trims"]:
            t = same_colour(im, c)
            m = m | (ndimage.binary_propagation(t & near, mask=t) if p.get("trim_width") == 0 else t & near)      # a painted border belongs to it in its whole width
        return m

    def to_hem(self, p, shown, alone, cam) -> Dict[str, Any]:
        """The drawings of a grown coat whose border is painted, not built (`trim_width: 0`): its hem brought to where the recipe has it, and nothing below it counted as the coat."""
        out, hip, hem = {}, self.body.at("hips")[1], float(p["hem"])
        drawn_in, top = cam, cam["cy"] + cam["size"] / 2
        if hem - 0.05 < cam["cy"] - cam["size"] / 2:          # drawn from the hips up or the knees up: the longer coat needs a taller page
            size = top - (hem - 0.05)
            cam = {**cam, "size": size, "cy": top - size / 2}
        for side, im in shown.items():
            rows = np.nonzero(solid(alone[side], 40).sum(1) > 0.02 * dh.RES)[0]
            low = drawn_in["cy"] + drawn_in["size"] * (0.5 - (rows[-1] + 0.5) / dh.RES) if len(rows) else hem
            if cam is not drawn_in:
                im = dg.reframed(im, drawn_in, cam)
            far = hem < hip - 0.12 and 0.008 < abs(low - hem) < 0.30 and low < hip - 0.08
            if far:
                im = dg.lengthen_picture(im, cam, low, hip, hem)
            own = self.own(p, im)
            if hem < hip:
                own[int((cam["cy"] + cam["size"] / 2 - hem) / cam["size"] * dh.RES) + 3:] = False
            out[side] = (im, own, cam)
            self.notes.setdefault(p["name"], {}).setdefault("hem_drawn_at", {})[side] = round(float(low), 3)
        return out

    def inside_rim(self, p, img, m, cam, side: str) -> np.ndarray:
        """A plate is what lies inside its drawn rim. Dark metal on a dark vest cannot be told from it by colour; the rim can. Without a coloured
        rim, what lies near the joint."""
        from scipy import ndimage
        from scipy.spatial import ConvexHull
        joint = next(b for k, (b, _) in around.JOINTS.items() if p["on"].endswith(k))
        c = dh.pixels(self.body.at(("left" if p["on"].startswith("left") else "right") + joint)[None], cam, dg.SIDES[side])[0]
        yy, xx = np.mgrid[0:dh.RES, 0:dh.RES]
        near = np.hypot(xx - c[0], yy - c[1]) < 0.19 / cam["size"] * dh.RES
        if self.suited(p):                                    # told from the suit already, dark or not
            lab, n = ndimage.label(m)
            off = np.hypot(xx - c[0], yy - c[1])
            return lab == 1 + int(np.argmin(ndimage.minimum(off, lab, range(1, n + 1)))) if n else m
        for t in p["trims"][:1]:
            a = img.astype(float)
            even = a / np.maximum(a.sum(-1, keepdims=True), 1)
            red = near & (np.abs(even - t / max(t.sum(), 1)).max(-1) < 0.13) & (a.max(-1) > 60) & (np.ptp(a, axis=-1) > 40)
            red = ndimage.binary_opening(red, iterations=1)
            lab, n = ndimage.label(ndimage.binary_dilation(red, iterations=5))
            if n:
                size = np.bincount(lab.ravel(), weights=red.ravel())
                size[0] = 0
                ys, xs = np.nonzero(red & (lab == size.argmax()))
                if len(ys) > 80:
                    h = ConvexHull(np.c_[xs, ys]).vertices
                    page = Image.new("1", (dh.RES, dh.RES))
                    ImageDraw.Draw(page).polygon([(int(xs[k]), int(ys[k])) for k in h], fill=1)
                    return np.asarray(page).astype(bool)
        return m & near

    def _wings(self, p):
        """Two wings of single feathers, out of the back between the shoulder blades."""
        from . import wings
        b, s = self.body, self.tall / 1.83
        pts = p.get("arm")                                    # shoulder, bow, hand, tip of the left wing, metres from the joint of the neck
        J = b.at("neck") + (np.asarray(pts, float) if pts is not None else np.array([[0.05, -0.12, -0.10], [0.19, 0.16, -0.17], [0.37, 0.06, -0.22], [0.47, -0.26, -0.23]]) * s)
        left = wings.wing(J, float(p.get("long", 0.56 * s)), float(p.get("ruffle", 0.09)))
        for side, w in (("l", left), ("r", wings.mirrored(left))):
            n = "%s_%s" % (p["name"], side)
            self.done[n], self.wings[n] = (w["V"], w["F"]), (w, p["colours"])

    def near(self, p) -> Dict[str, float]:
        """A view `close` metres high with the middle of the piece's limb, or its joint, half way up. It still shows both sides of the body."""
        on = p["on"]
        side = on[:4] if on.startswith("left") else on[:5]
        bone = next((b for k, (b, _) in around.JOINTS.items() if on.endswith(k)), None)
        ends = [side + bone] if bone else [on, side + {"UpperArm": "LowerArm", "LowerArm": "Hand", "UpperLeg": "LowerLeg", "LowerLeg": "Foot"}[on[len(side):]]]
        return {"size": float(p["close"]), "cy": float(np.mean([self.body.at(b)[1] for b in ends])), "cz": 0.0, "chin": 1.5 * self.tall}

    def _piece(self, p):
        """Anything that goes round a part of the body: its outline from the drawing of it on this body, its shape from what lies under it."""
        from scipy import ndimage
        from scipy.spatial import ConvexHull
        n, cam = p["name"], self.near(p) if p.get("close") else self.view(1.95, 0.93)
        falls = bool(p.get("falls"))
        sides = {}
        outer = [s for s in ("left", "right") if p["on"].startswith(s) and not falls]
        for side in [s for s in ["front", "back"] + outer if s in p.get("views", ("front", "back", "left", "right"))]:
            img = self.worn(p, cam, side)
            m = self.apart(p, img, cam, side)
            if around.is_cap(p["on"]):
                m = self.inside_rim(p, img, m, cam, side)
            elif p.get("bare") and side == "front" and p["on"] in LIMBS and m.any():      # a strap drawn along with a plate is not the plate
                thin = max(int(0.18 * np.sqrt(m.sum())), 1)
                m = m & ndimage.binary_dilation(ndimage.binary_opening(m, np.ones((3, 3), bool), iterations=thin), iterations=3)
            if m.sum() > 300:
                sides[side] = (img, m)
        whole = {}
        for s in outer if p.get("bare") else []:              # the dummy's own hand hangs in front of a hip plate: behind it the plate goes on
            if s in sides:
                img, m = sides[s]
                hull = Image.new("1", (dh.RES, dh.RES))
                ys, xs = np.nonzero(m)
                h = ConvexHull(np.c_[xs, ys]).vertices
                ImageDraw.Draw(hull).polygon([(int(xs[k]), int(ys[k])) for k in h], fill=1)
                hull = np.asarray(hull)
                if (ndimage.binary_opening(bare_skin(img, None), iterations=2) & hull).sum() > 0.01 * hull.sum():
                    whole[s] = hull
        for s in outer + (["back"] if p.get("bare") and p["on"] == "trunk" else []):      # as high as from the front: that one was checked against the art
            if s in sides and "front" in sides:
                if s in whole:
                    whole[s] = around.level(sides["front"][1], whole[s], sides[s][0])[1]
                sides[s] = around.level(sides["front"][1], sides[s][1], sides[s][0])
        if not sides:
            raise ManifestError("draw-outfit: %s: none of `colour` is in its drawing %s_worn_front.png; correct the colour, or delete the drawing and run again" % (n, n))
        if falls and len(sides) == 2:
            m, img = around.agree(sides["front"][1], sides["back"][1], sides["back"][0], cam)
            sides["back"] = (img, m)
        if falls and not p.get("wraps") and "front" in sides:  # beside the body one looks past its edge at the inside of the back
            img, m = sides["front"]
            body = np.abs(self.guide(cam, 0, bool(p.get("bare"))).astype(float) - 238).max(-1) > 12
            sides["front"] = (img, ndimage.binary_opening(m & ndimage.binary_erosion(body, iterations=2), iterations=5))
        parts = [(q["pos"], q["tri"]) for q in self.body.skin()] + [self.done[k] for k in self.done]
        nude = around.samples([(q["pos"], q["tri"]) for q in self.body.skin()]) if p.get("bare") else None
        try:
            made = around.cap(self.body, around.samples(parts), p["on"], {k: whole.get(k, v[1]) for k, v in sides.items()}, cam, room=float(p.get("room", 0.02)), thick=float(p.get("thick", 0.008)), nude=nude, size=float(p.get("size", 1.0))) \
                if around.is_cap(p["on"]) else around.wrap(self.body, around.samples(parts), p["on"], {k: whole.get(k, v[1]) for k, v in sides.items()}, cam, falls=falls,
                               closed=bool(p.get("wraps")), room=float(p.get("room", 0.012)), thick=float(p.get("thick", 0.004 if falls else 0.006)), nude=nude,
                               outward=float(p.get("outward", 0.0)), hem=p.get("hem"), top=p.get("top"))
        except ValueError as why:
            raise ManifestError("draw-outfit: %s: %s; look at %s_worn_front.png" % (n, why, n))
        self.done[n] = (made["V"], made["F"])
        self.linings[n] = made["lining"]
        self.edges[n] = made.get("edge")
        if "was" in made:
            self.was[n] = made["was"]
        self.pictures[n] = {k: v[0] for k, v in sides.items()}
        self.drawn[n] = {k: (img, m, cam) for k, (img, m) in sides.items()}
        if p.get("pair"):
            self.done[n + "_other"] = dg.mirror(*self.done[n])

    def apart(self, p, img, cam, side: str) -> np.ndarray:
        """The piece itself in the drawing of it on the body. The dummy is plain grey and the page is plain: what has stopped being either is the piece.
        Its own colours only decide where that cannot be seen: over the bare head and hands, and for grey things."""
        from scipy import ndimage
        was, a = self.guide(cam, dg.SIDES[side], bool(p.get("bare")), self.suited(p)).astype(float), img.astype(float)
        off = np.abs(a - was).max(-1)
        was_page = np.abs(was - 238).max(-1) < 3
        page = np.abs(a - np.median(a[was_page] if was_page.any() else a[:20].reshape(-1, 3), 0)).max(-1) < 14      # from close up the top of the picture is not the page
        grey = (np.ptp(was, axis=-1) < 16) & (was.mean(-1) > 60) & ~was_page
        skin = ndimage.binary_dilation(ndimage.binary_opening(~grey & ~was_page & (np.ptp(was, axis=-1) > 24), iterations=2), iterations=3)
        own = np.zeros(page.shape, bool)                      # lit or shaded it keeps its tint
        for c in [p["colour"], *p["trims"]]:
            shade = a / np.maximum(a.mean(-1, keepdims=True), 8)
            tint = np.abs(shade - c / max(c.mean(), 8)).max(-1)
            tint = (tint < 0.20) & ((np.ptp(c) < 24) | (tint < 0.7 * np.abs(shade - 1).max(-1)))      # a pale cream is not the dummy's grey
            own |= (tint & (a.mean(-1) > 0.35 * c.mean()) & (a.mean(-1) < 1.3 * c.mean() + 12)) | (np.abs(a - c).max(-1) < 45)
        if self.suited(p):                                    # nothing else in the picture is pink: whatever covers it is the piece
            pink = lambda x: (np.abs(x / np.maximum(x.mean(-1, keepdims=True), 8) - PINK / PINK.mean()).max(-1) < 0.36) & (np.ptp(x, axis=-1) > 30)
            skin = ndimage.binary_dilation(~was_page & ~ndimage.binary_closing(pink(was), iterations=2), iterations=2)
            m = ~(page & ndimage.binary_dilation(was_page, iterations=8)) & ~pink(a) & ~(skin & (off < 40))      # white in the middle of the body is a light on the steel
            yy, xx = np.mgrid[-5:6, -5:6]
            m = ndimage.binary_opening(ndimage.binary_closing(m, iterations=2), structure=yy ** 2 + xx ** 2 <= 25)      # not the ink lines of the dummy
            lab, k = ndimage.label(m)
            size = np.bincount(lab.ravel())
            size[0] = 0
            keep = size > 0.05 * size.max() if around.is_cap(p["on"]) else size == size.max()      # of a cap's plates the joint decides, in `inside_rim`
            return ndimage.binary_fill_holes(keep[lab] & (lab > 0)) if k else m
        dark = ndimage.binary_dilation(ndimage.binary_opening(np.abs(was - p["colour"]).max(-1) < 45, iterations=4), iterations=9)     # black gloves under a black cape
        m = ~page & (off > 25) & (np.ptp(a, axis=-1) > 24) & ~skin
        m = (m | (own & ~page & (off > np.where(skin, 34, 25)))) & ~dark
        m = ndimage.binary_opening(ndimage.binary_closing(m, iterations=3), iterations=3)
        near = ndimage.binary_dilation(m, iterations=4)        # its ink line belongs to it
        m = m | (near & ~page & (a.mean(-1) < 90) & (off > 25) & ~skin & ~dark)
        m = ndimage.binary_closing(m, iterations=3)
        if not p.get("falls"):                                # hard things have no threads: a strap end, a stray ink line
            yy, xx = np.mgrid[-9:10, -9:10]
            round_ = yy ** 2 + xx ** 2 <= 81
            m = ndimage.binary_opening(m, structure=round_)
            m = ndimage.binary_closing(np.pad(m, 20), structure=round_)[20:-20, 20:-20]
        lab, k = ndimage.label(m)
        if not k:
            return m
        size = np.bincount(lab.ravel())
        size[0] = 0
        m = np.isin(lab, np.nonzero(size > (0.08 if p.get("falls") else 0.3) * size.max())[0])
        holes, k = ndimage.label(~m)                          # a small gap inside it is a mark, a large one is an opening
        size = np.bincount(holes.ravel())
        size[0] = 0
        return m | np.isin(holes, np.nonzero((size > 0) & (size < 1500))[0])

    def _coat(self, p):
        n, cam = p["name"], self.view(1.40, 1.06)
        if p.get("colour") is None:
            raise ManifestError("draw-outfit: %s needs its `colour`, to tell its sleeves from the gloves" % n)
        shown, alone = {}, {}
        for side in ("front", "back"):
            shown[side] = self.worn(p, cam, side)
            bare = shown[side]
            if any(q["kind"] == "cuffs" for q in self.m["pieces"]):   # bare hands are not mistaken for sleeves
                bare = without_gloves(bare, forearms(self.body, cam, dg.SIDES[side]), p["colour"])
            alone[side] = self.draw("%s_alone_%s" % (n, side), bare, None,
                                    "Edit picture 1: remove the person and keep only this, empty, on an invisible mannequin: %s. It stays exactly the same: same place, "
                                    "size, pose, collar, sleeves, folds and hem. The sleeves end in open round cuffs; nothing continues below them. Where the person "
                                    "was, show its inside. No person, no skin, no head, no gloves, no other clothes. Plain light grey background." % p["words"],
                                    "person, head, hands, gloves, legs, trousers, boots, shirt, belt, text" + (", slit, vent, split" if side == "back" and p.get("vent") is False else ""))
        if p.get("vent") is False:                            # through an open front one sees the back panel: without it no back is sculpted
            alone["front"] = lined(alone["front"], p.get("lining") if p.get("lining") is not None else p["colour"],
                                   int((cam["cy"] + cam["size"] / 2 - self.body.at("chest")[1]) / cam["size"] * dh.RES))
        if p.get("grown"):
            from . import grown_coat
            m = same_colour(shown["front"], p["colour"])
            painted = p.get("trim_width") == 0 and not p.get("panels")
            P, _ = self.under()
            belt = next((float(q["height"]) for q in self.m["pieces"] if q["kind"] == "band"), self.body.at("hips")[1] + 0.12)
            if p.get("closed"):
                *whole, self.linings[n], self.bells[n], edge = grown_coat.gown(self.body, P, belt, float(p.get("hem", 0.1)), float(p.get("room", 0.010)), float(p.get("flare", 0.10)),
                                                                         float(p.get("sleeve", 0.45)), float(p.get("bell", 0.0)), panels=float(p.get("panels", 0.0)),
                                                                         stand=tuple(float(x) for x in p["stand"]) if p.get("stand") else None)
                self.collars[n] = np.zeros(len(whole[0]), bool)
                self.edges[n] = edge if p.get("trim_width") else None
                self.done[n], self.was[n] = tuple(whole), whole[0]
                self.pictures[n] = {"front": picture(Path(self.m["art"]["front"]))}
                if "side" in self.m["art"]:
                    self.pictures[n].update(left=picture(Path(self.m["art"]["side"])), right=picture(Path(self.m["art"]["side"])))
                self.drawn[n] = self.to_hem(p, shown, alone, cam) if painted else {s: (im, self.own(p, im), cam) for s, im in shown.items()}
                return
            *whole, self.linings[n], self.collars[n] = grown_coat.grow(self.body, P, m, cam, belt, float(p.get("hem", self.body.at("hips")[1] - 0.2)), float(p.get("room", 0.012)),
                                           float(p.get("flare", 0.05)), float(p.get("sleeve", 0.28)),
                                           tuple(float(x) for x in p["stand"]) if p.get("stand") else None, tuple(float(x) for x in p["split"]) if p.get("split") else None, float(p.get("points", 0.0)))
            self.done[n] = tuple(whole)
            self.was[n] = self.done[n][0]
            pins = [grown_coat.toggle(np.concatenate([self.done[n][0]] + [self.done[q["name"]][0] for q in self.m["pieces"] if q["kind"] == "fitted" and q.get("shell") and q["name"] in self.done]), float(y)) for y in p.get("toggles") or []]
            for k, what in enumerate(("cord", "peg")):
                if pins:
                    at = np.cumsum([0] + [len(q[k][0]) for q in pins])
                    self.done["%s_%s" % (n, what)] = (np.concatenate([q[k][0] for q in pins]), np.concatenate([q[k][1] + a for q, a in zip(pins, at)]))
            self.pictures[n] = {"front": picture(Path(self.m["art"]["front"]))}
            if "side" in self.m["art"]:
                self.pictures[n].update(left=picture(Path(self.m["art"]["side"])), right=picture(Path(self.m["art"]["side"])))
            self.drawn[n] = self.to_hem(p, shown, alone, cam) if painted and p.get("hem") else {s: (im, self.own(p, im), cam) for s, im in shown.items()}
            return
        mask = solid(alone["front"], 75)
        V, F = self.sculpt(n, alone["front"], mask)
        V = dg.place(V, mask, cam, 0, self.body, room=0.022)
        gap = dg.opening(same_colour(shown["back"], p["colour"]))
        gap[:int((cam["cy"] + cam["size"] / 2 - self.body.at("hips")[1]) / cam["size"] * dh.RES)] = False
        near = int(0.13 * self.tall / cam["size"] * dh.RES)    # the space between a hanging sleeve and the skirt is not a split
        gap[:, : dh.RES // 2 - near] = gap[:, dh.RES // 2 + near:] = False
        cuts = [dg.view_cut(gap, cam, 180, 0.05)] if gap.any() and p.get("vent") is not False else []
        # a slit in a closed front, with the drawing's straight edges; a coat worn open is already open
        slit = dg.opening(mask, 3)
        waist = int((cam["cy"] + cam["size"] / 2 - self.body.at("hips")[1]) / cam["size"] * dh.RES)
        if slit[waist:, dh.RES // 2 - near:dh.RES // 2 + near].any() and dg.closed(same_colour(shown["front"], p["colour"]), waist, near, 0.03 * self.tall / cam["size"] * dh.RES):
            slit[:waist] = slit[:, : dh.RES // 2 - near] = slit[:, dh.RES // 2 + near:] = False
            cuts.append(dg.view_cut(slit, cam, 0, 0.05))
        V, F = dg.tidy(V, F, self.mesh, int(p.get("triangles", 110000)), cuts, voxel=0.0022, close=0.011 if p.get("room") is not None else 0.0075,
                       shown={s: {"mask": m, "size": cam["size"], "x": 0.0, "y": cam["cy"]} for s, m in ((1, mask), (-1, solid(alone["back"], 75)))})
        if p.get("hem"):
            hip, low = self.body.at("hips")[1], V[:, 1].min()
            V = dg.lengthen(V, hip, float(p["hem"]))
            shown = {s: dg.lengthen_picture(im, cam, low, hip, float(p["hem"])) for s, im in shown.items()}
        self.was[n] = V
        if p.get("room") is not None:
            V = dg.neaten(V, F, 14)
        P, N = self.under()
        V = dg.rest_on(V, F, self.body, P)
        V = dg.onto_arms(V, F, self.body, room=dg.sleeve_room(self.body))
        if p.get("room") is not None:                         # taken in to the body; then only as much clearance as cloth needs
            V = dg.tailor(V, F, P, self.body, float(p["room"]), float(p.get("flare", 0.045)))
            V = dg.tailor_sleeves(V, F, self.body, float(p["room"]))
            seam = np.abs(np.abs(P[:, 0]) - dg.half_width(P, self.body)(P[:, 1])) < 0.045
            seam &= (P[:, 1] > self.body.at("leftLowerArm")[1] - 0.02) & (P[:, 1] < self.body.at("leftUpperArm")[1] - 0.01)
            seam &= np.abs(P[:, 0]) > 0.75 * dg.half_width(P, self.body)(P[:, 1])      # an armpit is a seam, not a surface to keep off
            self.done[n] = (dg.clear(V, F, P[~seam], N[~seam], margin=0.002, cloth=0.004, soft=45), F)
        else:
            self.done[n] = (dg.clear(V, F, P, N, margin=0.006, cloth=0.007, soft=45), F)
        self.pictures[n] = {"front": picture(Path(self.m["art"]["front"]))}
        if "side" in self.m["art"]:
            self.pictures[n].update(left=picture(Path(self.m["art"]["side"])), right=picture(Path(self.m["art"]["side"])))
        self.drawn[n] = {s: (im, self.own(p, im), cam) for s, im in shown.items()}
        self.notes.setdefault(n, {})["split"] = bool(cuts)

    def _cuffs(self, p):
        n, cam = p["name"], self.view(1.40, 1.06)
        worn = [q["name"] for q in self.m["pieces"] if q["kind"] == "coat"]
        src = picture(self.out / ("%s_worn_front.png" % worn[0])) if worn else self.worn(p, cam, "front")
        zone = forearms(self.body, cam, 0)
        colour = next((q["colour"] for q in self.m["pieces"] if q["kind"] == "coat"), None)
        bg = np.median(src[:24].reshape(-1, 3).astype(float), 0)
        glove = zone & (np.abs(src - bg).max(-1) > 40)
        if colour is not None:
            glove &= ~same_colour(src, colour)
        glove[:, :dh.RES // 2] = False                        # the character's left hand is on the right of the picture
        from scipy import ndimage
        glove = ndimage.binary_opening(glove, iterations=2)
        ys, xs = np.nonzero(glove)
        if not len(ys):
            raise ManifestError("draw-outfit: found no glove in %s_worn_front.png" % (worn[0] if worn else n))
        y, x, h = (ys.min() + ys.max()) // 2, (xs.min() + xs.max()) // 2, int(max(np.ptp(ys), np.ptp(xs)) * 0.62)
        only = np.where(glove[..., None], src, bg.astype(np.uint8))
        crop = np.asarray(Image.fromarray(only.astype(np.uint8)).crop((x - h, y - h, x + h, y + h)).resize((dh.RES, dh.RES), Image.LANCZOS))
        reach = tied.reach_of(p, n)
        img = self.draw(n + "_alone", crop, Path(self.m["art"]["front"]),
                        "Edit picture 1: redraw this single glove cleanly and in high detail, in the style of the gloves in picture 2: %s. One glove only, the same "
                        "angle and size as picture 1, a hand with five relaxed fingers and a cuff that ends in an open, empty round rim. No arm, no sleeve. %s"
                        % (p["words"], STYLE), "arm, skin, sleeve, two gloves, person, text")
        if p.get("grown"):                                    # cut from the arm's own skin, exactly as long as the recipe says
            for s in ("left", "right"):
                V, F, self.weights[n + "_" + s[0]] = tied.wrap(self.body, s, reach, float(p.get("room", 0.0035)))
                self.done[n + "_" + s[0]] = (V, F)
            V, F = self.done[n + "_l"]
            self.done[n + "_r"], self.weights[n + "_r"] = dg.mirror(V, F), self.weights[n + "_l"][:, [self.body.joints.index(swap(j)) for j in self.body.joints]]
            self.pictures[n] = {"front": img}
            return
        near = {"size": 2 * h / dh.RES * cam["size"], "cy": cam["cy"] + (0.5 - y / dh.RES) * cam["size"], "cz": 0.0, "chin": 0.0}
        V, F = self.sculpt(n, img, solid(img))
        V = dg.place(V, solid(img), near, 0, self.body, surround=False) + [(x / dh.RES - 0.5) * cam["size"], 0, 0]
        V, F = dg.tidy(V, F, self.mesh, int(p.get("triangles", 24000)), voxel=0.0016, close=0.008, smooth=0.0014)
        V, F = dg.onto_forearm(V, F, self.body, "left")
        if reach:
            V, F = tied.to_reach(V, F, self.body, "left", reach)
        P, N, _ = self.body.cloud(self.body.skin())
        V = dg.clear(V, F, P, N, margin=0.003, cloth=0.004, soft=10)
        self.done[n + "_l"], self.done[n + "_r"] = (V, F), dg.mirror(V, F)
        for c in worn:
            W, G = self.done[c]
            self.done[c] = (dg.tuck(dg.tuck(W, self.body, "left", V), self.body, "right", self.done[n + "_r"][0]), G)
        self.pictures[n] = {"front": img}

    def _ring(self, p):
        if p["bone"] == "neck":                               # a collar of metal, lying on what is worn
            from . import grown_coat
            worn = [q["pos"] for q in self.body.skin()] + [V for V, _ in self.done.values()]
            self.done[p["name"]] = grown_coat.neck_ring(np.concatenate(worn), self.body, float(p.get("inner", 0.068)), float(p.get("wide", 0.045)), thick=float(p.get("thick", 0.005)))
            return
        a = self.body.at(p["bone"])
        b = self.body.at(p["bone"].replace("Proximal", "Intermediate"))
        ax = (b - a) / np.linalg.norm(b - a)
        c = a + (b - a) * 0.45
        P = np.concatenate([q["pos"] for q in self.body.skin()])
        near = P[np.linalg.norm(P - c, axis=1) < 0.014] - c
        r = float(np.percentile(np.linalg.norm(near - (near @ ax)[:, None] * ax, axis=1), 55)) + 0.0008 if len(near) else 0.011
        u = np.cross(ax, [0, 0, 1.0])
        u /= np.linalg.norm(u)
        w, th = np.cross(ax, u), np.arange(24) * np.pi / 12
        self.done[p["name"]] = dg.rod(c + r * (np.cos(th)[:, None] * u + np.sin(th)[:, None] * w), 0.0018)
        if p.get("gem") is not None:
            side = np.array([1.0 if "left" in p["bone"] else -1.0, 0.45, 0.7])   # the back of a hanging hand
            side -= (side @ ax) * ax
            side /= np.linalg.norm(side)
            self.done[p["name"] + "_gem"] = dg.gem(c + side * (r + 0.001), side, 0.0062)

    def settle(self) -> None:
        """Last of all the fitting: in every coat that was taken in, the lining lies behind the outside again, and what is worn
        under it behind that."""
        P, N, _ = self.body.cloud(self.body.skin())
        for p in self.m["pieces"]:
            if p["kind"] != "coat" or p.get("room") is None:
                continue
            if p.get("grown"):                                # made in order; only a shirt that hangs looser than it goes back behind it
                V, F = self.done[p["name"]]
                face = dh.vertex_normals(V, F)
                out = ((face * (V - [0, 0, self.body.at("hips")[2]]))[:, [0, 2]].sum(1) > 0) | (face[:, 1] > 0.5)     # and the tops of the shoulders
                if p["name"] in self.linings:
                    out &= ~self.linings[p["name"]]
                belt = self.body.at("hips")[1] + 0.10
                for q in self.m["pieces"]:
                    if q["kind"] == "fitted" and q.get("shell"):
                        U, G = self.done[q["name"]]
                        self.done[q["name"]] = (dg.tuck_under(U, G, U[:, 1] > belt, V[out], face[out], 0.007), G)
                continue
            V, F = self.done[p["name"]]
            V, inside = dg.nested(V, F, P, N)
            self.done[p["name"]] = (V, F)
            A, deg = dg.dh.neighbours(F, len(V))
            face = dg.spread(A, deg, dh.vertex_normals(V, F), 4)
            face /= np.linalg.norm(face, axis=1, keepdims=True) + 1e-9
            for q in self.m["pieces"]:
                if q["kind"] == "fitted" and not q.get("shell"):          # a shell lies on the skin already: the coat was cleared off it
                    U, G = self.done[q["name"]]
                    self.done[q["name"]] = (dg.tuck_under(U, G, np.ones(len(U), bool), V[~inside], face[~inside], 0.005), G)

    def faults(self) -> List[str]:
        """What shows through what, and what floats, in words."""
        from . import outfit_check as oc
        arms = [k for k, j in enumerate(self.body.joints) if any(w in j for w in ("Arm", "Hand", "Shoulder", "head", "neck", "Thumb", "Index", "Middle", "Ring", "Little"))]
        layers = [("skin", 0, q["pos"], q["tri"][(q["W"][:, arms].sum(1) < 0.3)[q["tri"]].all(1)]) for q in [max(self.body.skin(), key=lambda q: len(q["tri"]))]]
        small = []
        for n, (V, F) in self.done.items():
            p = next(q for q in self.m["pieces"] if n == q["name"] or n.startswith(q["name"] + "_"))
            if p["kind"] == "wings":                          # they stand off the back, and are meant to
                continue
            if p["kind"] in ("ring", "band") or n != p["name"] and p["kind"] == "coat":
                small += [n] if p["kind"] == "coat" else []
            layers.append((n, oc.ORDER.get(p["kind"], 4) + (0.5 if p["kind"] == "fitted" and float(p.get("hem", 0)) > self.body.at("hips")[1] else 0) + (0.5 if n in small else 0), V, F))
        said = ["%s shows through %s: %.0f cm2 at %.2f m, seen from %d degrees" % (k["under"], k["over"], k["cm2"], k["at"], k["from"]) for k in oc.pokes(layers, 1.75 * self.tall) if k["cm2"] > 6]
        return said + ["%s stands %.0f mm off everything" % (k["part"], k["off_mm"]) for k in oc.floats(layers, small, 0.022)]

    def compared(self, baked: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The clothes beside the art, as `likeness` rows. Nothing is changed by it."""
        art = {k: np.asarray(Image.open(v).convert("RGB")) for k, v in self.m["art"].items() if k in ("front", "back")}
        points = fp.detect(art, whole=True)
        at = lambda b: float(self.body.at(b)[1])
        body = {"shoulder": at("leftUpperArm"), "hip": at("leftUpperLeg"), "knee": at("leftLowerLeg"), "ankle": at("leftFoot")}
        metre = (points["front"][[11, 12], 1].mean() - points["front"][[5, 6], 1].mean()) / (body["shoulder"] - body["hip"])
        im = Image.fromarray(art["front"])                    # both at 500 pixels a metre, or one would look finer drawn than the other
        art["front"] = np.asarray(im.resize((int(im.width * 500 / metre), int(im.height * 500 / metre)), Image.LANCZOS))
        points["front"][:, :2] *= 500 / metre
        parts, whose = [], []
        for n in self.done:
            k, q = baked.get(n), self.layer(n)
            parts.append(dict(q, pos=q["pos"][k["src"]], tri=k["tri"], uv=k["uv"], img=k["atlas"]) if k else dict(q, rgb=self.tone(n)))
            whose.append(n)
        cam = {"size": dh.RES / 500.0, "cy": 0.95 * self.tall, "cz": 0.0, "chin": 0.0}
        shown = [*parts, *[{"mat": "skin", "pos": q["pos"], "tri": q["tri"], "uv": np.zeros((len(q["pos"]), 2))} for q in self.body.skin()]]
        pid, flat = dh.unlit(shown, cam, 0, dh.RES)
        made: Dict[str, Dict[str, Any]] = {}
        for p in self.m["pieces"]:
            own = [n for n in whose if n == p["name"] or n in (p["name"] + "_l", p["name"] + "_r")]
            if not own:
                continue
            V = self.done[own[0]][0]
            m = made[p["name"]] = {"top": float(np.percentile(V[:, 1], 99.5))}
            if baked:
                m.update(img=flat, own=np.isin(pid, [whose.index(n) for n in own]))
                if p["kind"] == "fitted":                     # the trunk only: that is where the art is read
                    row = int((cam["cy"] + cam["size"] / 2 - body["hip"]) / cam["size"] * dh.RES)
                    m["own"][row:] = False
            if p["kind"] == "cuffs":
                t = tied.along(V, tied.arm_line(self.body, "left"))
                m["reach"] = tuple(float(x) for x in np.percentile(t, [0.5, 99.5]))
            if p["kind"] == "band":
                m.update(at=float(p["height"]), tall=float(p.get("tall", 0.036)), tails=float(p["sash"].get("tails", 0.40)) if p.get("sash") is not None else 0.0)
        return likeness.outfit(art, points, self.m["pieces"], made, body)

    # --- paint, bind
    def contact(self, name: str) -> Optional[np.ndarray]:
        """The shadow a belt throws on the cloth it is tied round. Without it the belt looks painted on."""
        from scipy.spatial import cKDTree
        order = [p["name"] for p in self.m["pieces"]]
        mine = order.index(name) if name in order else -1     # a belt put on before the coat lies under it and shades nothing of it
        belts = [self.done[p["name"]][0] for p in self.m["pieces"][mine + 1:] if p["kind"] == "band" and p["name"] in self.done]
        if not belts:
            return None
        V = self.done[name][0]
        B = np.concatenate(belts)
        d = cKDTree(B).query(V)[0]
        under = V[:, 1] < B[:, 1].mean()                      # light comes from above: the shadow falls lower
        return 1 - 0.55 * np.exp(-(d / np.where(under, 0.016, 0.009)) ** 2)

    def paint(self) -> Dict[str, Any]:
        from scipy import ndimage
        baked = dict(self.ropes)
        for p in self.m["pieces"]:
            if p["kind"] not in SCULPTED or p.get("beret"):          # a built hat is one even cloth; its ornament is a piece of its own, and a painter would paint it on once more
                continue
            pair = p["kind"] in ("shoes", "cuffs")
            n = p["name"] + ("_l" if pair else "")
            V, F = self.done[n]
            off = np.array([(V[:, 0].min() + V[:, 0].max()) / 2, 0, 0]) if pair or p["kind"] == "hat" else np.zeros(3)
            X = V - off
            if p["kind"] == "cuffs":                          # upright, so that every side is a plain view of a cuff
                a, b = self.body.at("leftLowerArm"), self.body.at("leftHand")
                t = np.arctan2((b - a)[0], -(b - a)[1])
                R = np.array([[np.cos(t), np.sin(t), 0], [-np.sin(t), np.cos(t), 0], [0, 0, 1]])
                X = (V - (a + b) / 2) @ R.T
            cam = dg.frame(X)
            drawn = self.drawn.get(n, {})
            shoe = dg.profile(self.pictures[p["name"]]["front"], X, F, cam) if p["kind"] == "shoes" and p.get("grown") else {}
            # a hat's sides are not painted: asked for them, the model draws its front again, whatever the shape says
            got = dg.paint(self.out, n, X, F, {"": p["words"], "back": p.get("back_words", p["words"]), "left": p.get("side_words", p["words"]), "right": p.get("side_words", p["words"])}, self.pictures[p["name"]], self.tone(n), cam, self.config.get("comfy", ""),
                           sides={} if p["kind"] == "piece" else {s: y for s, y in dg.SIDES.items() if s not in drawn and (p["kind"] != "hat" or s == "back") and (not shoe or s == "front")}, log=self.log)
            got.update(shoe)                                  # from behind the model puts the laces there too: the sides reach round
            taken_in = n in self.was and (p.get("room") is not None or bool(p.get("bare")))
            before = [q for q in self.body.skin()] + [self.layer(k) for k in self.done if k != n and not k.startswith(p["name"] + "_")]
            if p["kind"] == "fitted" or p.get("bare"):        # drawn on the body alone: nothing worn hid any of it
                before = self.body.skin()
            elif p["kind"] == "hat":
                before = []                                   # drawn by itself: nothing stands in front of it
            for side, (img, own, c) in drawn.items():
                got[side] = dg.drawn_side(img, own, self.was[n] if taken_in else X, F, before, c, dg.SIDES[side])
            if p["kind"] == "piece" and p.get("bare") and around.is_cap(p["on"]):      # two drawings of a dome show its shine and its rivets in two places:
                look = {s: dh.turn(np.array([around.looks(p["on"])]), dg.SIDES[s])[0, 2] for s in drawn}      # the one it faces paints it, the others only what that one cannot see
                for s in drawn:
                    if look[s] < max(look.values()) and max(look.values()) > 0.8:      # a shoulder looks at no side squarely: there both count
                        got[s]["gain"] = 0.06
            if p.get("bare") and self.edges.get(n) is not None:
                for s, g in got.items():                      # each drawing has the rim where it saw it; the real one is painted along the edge. And no finger of the dummy
                    off = ndimage.binary_dilation(ndimage.binary_opening(bare_skin(g["img"], None), iterations=2), iterations=7)
                    for c in p["trims"]:
                        off |= ndimage.binary_dilation(ndimage.binary_opening(trim_only(g["img"], c, p["colour"]), iterations=1), iterations=7)
                    if (g["ok"] & ~off).sum() > 0.25 * g["ok"].sum():
                        g["ok"] = g["ok"] & ~off
            if p.get("match"):                                # one cloth drawn from two sides is two greens
                for g in got.values():
                    seen = g["img"][g["ok"]]
                    if len(seen):
                        g["img"] = np.clip(g["img"] * np.clip(p["colour"] / np.maximum(np.median(seen, 0), 1), 0.4, 2.0), 0, 255).astype(np.uint8)
            if n in self.linings and p["kind"] == "coat" and p.get("trim_width") != 0:     # its cuffs are pieces of their own: drawn a finger higher, they must not land on the sleeve
                for g in got.values():
                    for c in p["trims"]:
                        g["ok"] = g["ok"] & ~ndimage.binary_dilation(trim_only(g["img"], c, p["colour"]), iterations=6)
            if p.get("detail") is not None:                   # the recipe's say over a painting that came out busier than the art
                for g in got.values():
                    g["img"] = dg.calm(g["img"], g["ok"], float(p["detail"]))
            if not any(g["ok"].any() for g in got.values()):
                self.said.append("%s: none of its paintings could be told from the page, so it has one plain colour; look at %s_paint_*.png" % (p["name"], n))
            lining = None
            if p.get("lining") is not None:
                P, N, _ = self.body.cloud(self.body.skin())
                lining = (self.linings[n] if p["kind"] == "piece" else self.linings[n] & ~self.collars[n] if n in self.linings else dg.lined_side(X, F, P, N), p["lining"])
            baked[n] = dg.bake(X, F, got, cam, {s: y for s, y in dg.SIDES.items() if s in got}, lining=lining, several=p["kind"] == "fitted",
                               was=self.was[n] if taken_in else None, dark=self.contact(n) if p["kind"] == "coat" and taken_in else None, plain=self.collars.get(n), tone=self.tone(n))
            if self.edges.get(n) is not None and len(p["trims"]):
                baked[n] = dg.rimmed(baked[n], self.edges[n], p["trims"][0], float(p.get("trim_width", 0.013)), own=p.get("colour"))
                if p["kind"] == "coat":
                    baked[n] = dg.off_the_rim(baked[n], X, self.edges[n], p["trims"][0], float(p.get("trim_width", 0.013)), own=p.get("colour"))
            if p.get("pair") and p["kind"] == "piece":
                other = dict(baked[n])
                other["tri"] = other["tri"][:, ::-1]
                baked[n + "_other"] = other
            if pair:
                other = dict(baked[n])
                other["tri"] = other["tri"][:, ::-1]
                baked[p["name"] + "_r"] = other
            self.notes.setdefault(p["name"], {})["paint_miss"] = {k: round(v["miss"], 3) for k, v in got.items()}
        return baked

    def unseen(self) -> Dict[str, np.ndarray]:
        """Points of a shirt well under a grown coat, and of a scarf where it would come out through the coat's collar. They are not worn at all: however well two layers lie on each other while
        they are fitted, a lowered arm folds the lower one out through the upper at the armpit."""
        out: Dict[str, np.ndarray] = {}
        coats = [p["name"] for p in self.m["pieces"] if p.get("grown") and p["kind"] == "coat" and p["name"] in self.linings]
        for n in coats:
            V, F = self.done[n]
            shown = ~self.linings[n]
            C, N = V[shown], dh.vertex_normals(V, F)[shown]
            for q in self.m["pieces"]:
                if q["kind"] == "fitted" and q["name"] in self.done:
                    U = self.done[q["name"]][0]
                    if q.get("shell"):
                        gone = dg.well_under(U, C, N, edge=0.060 if next(q for q in self.m["pieces"] if q["name"] == n).get("stand") else 0.024)      # worn wide open, it shows more
                    else:
                        gone = dg.outside_ring(U, V[self.collars[n]], self.body.at("neck"))
                    out[q["name"]] = out.get(q["name"], False) | gone
        return out

    def bind(self, baked: Dict[str, Any]) -> List[Dict[str, Any]]:
        J, hip, out, unseen = self.body.joints, self.body.at("hips"), [], self.unseen()
        for n, (V, F) in self.done.items():
            p = next(q for q in self.m["pieces"] if n == q["name"] or n.startswith(q["name"] + "_"))
            side = "left" if n.endswith("_l") else "right"
            k = baked.get(n)
            if n in unseen:
                lost = (lambda T: unseen[n][T].all(1)) if p.get("shell") else (lambda T: unseen[n][T].any(1))
                F, k = F[~lost(F)], dict(k, tri=k["tri"][~lost(k["src"][k["tri"]])]) if k else k
            q = {"name": n, "V": V, "F": F, "colour": self.tone(n), "baked": k}
            if p["kind"] == "coat" and n != p["name"]:        # toggles
                W = dg.weigh(V, F, self.body)
                q["soft_light"] = 0.0
            elif n in self.wings:
                from . import wings
                q["nodes"], own = wings.nodes(self.wings[n][0], n, "chest")
                W = np.hstack([np.zeros((len(V), len(J))), own])
                q["soft_light"], q["root"] = 0.10, "chest"
                q["leg_collision"] = False
                q["spring"] = p.get("spring") or {"stiffness": 2.4, "drag": 0.5, "gravity_power": 0.0}
            elif p["kind"] == "coat":
                W = dg.weigh(V, F, self.body, hangs_from=hip[1])
                q["nodes"], W = dg.hang(V, W, J, hip[1] - 0.09 * self.tall, hip)
                if n in self.bells:
                    from . import grown_coat
                    W = grown_coat.sleeve_weights(W, self.bells[n], self.body)
                    if p.get("bodice_hold"):
                        W = grown_coat.hold_bodice(V, W, self.bells[n], self.body, p["bodice_hold"])
                if p.get("room") is not None:                 # a fitted coat takes one clean shadow edge from the body's big shape
                    q["soft_light"] = 0.16
                q["spring"] = p.get("spring") or {"stiffness": 0.9, "drag": 0.4, "gravity_power": 0.15}
            elif n in self.weights:
                W = self.weights[n]
                q["soft_light"] = 0.03
            elif n in self.sashes:
                q["nodes"], W = self.sashes[n]["nodes"], tied.hold(self.sashes[n], J)
                q["soft_light"] = 0.02
                q["spring"] = p.get("spring") or {"stiffness": 0.55, "drag": 0.42, "gravity_power": 0.35}
            elif p["kind"] == "fitted":
                W = dg.bare_armed(dg.weigh(V, F, self.body), V, self.body)
            elif p["kind"] == "hat":
                W = dg.rigid(len(V), J, "head")
            elif p["kind"] == "piece":
                W = self.held(p, n, V, F, q)
            elif p["kind"] == "shoes":
                W = dg.weigh(V, F, self.body, only=[side + b for b in ("LowerLeg", "Foot", "Toes") if side + b in J])
            else:
                W = dg.rigid(len(V), J, {"band": "hips", "cuffs": side + "LowerArm"}.get(p["kind"]) or {"neck": "chest"}.get(p["bone"], p["bone"]))
                q["soft_light"] = 0.03 if p["kind"] == "cuffs" else 0.0   # a belt or a ring keeps its edges
            q["W"] = W
            out.append(q)
        return out

    def held(self, p, n: str, V: np.ndarray, F: np.ndarray, q: Dict[str, Any]) -> np.ndarray:
        """What a piece moves with: one bone, the body under it, or springs."""
        J = self.body.joints
        how = p.get("moves") or ("rides" if p["on"].endswith("Shoulder") else "hangs" if p.get("falls") else "stiff" if p["on"] != "trunk" else "bends")
        q["soft_light"] = 0.03
        if how == "stiff":
            on = {"trunk": "chest"}.get(p["on"], p["on"]).replace("Elbow", "LowerArm").replace("Knee", "LowerLeg")
            on = on.replace("right", "?").replace("left", "right").replace("?", "left") if n.endswith("_other") else on
            return dg.rigid(len(V), J, on)
        if how == "rides":
            s = "left" if (p["on"].startswith("left")) != n.endswith("_other") else "right"
            q["nodes"] = [{"name": "guard_0", "at": self.body.at(s + "UpperArm"), "parent": J.index(s + "Shoulder")}]
            q["follows"] = {"bone": s + "UpperArm", "parent": s + "Shoulder", "share": float(p.get("share", 0.5))}
            return np.hstack([np.zeros((len(V), len(J))), np.ones((len(V), 1))])
        W = dg.weigh(V, F, self.body)
        if how == "bends":
            return W
        for s in ("left", "right"):                           # what lies on the upper arm goes with it, all of it; nothing hangs from a hand
            low = [k for k, j in enumerate(J) if j.startswith(s) and any(w in j for w in ("LowerArm", "Hand", "Thumb", "Index", "Middle", "Ring", "Little"))]
            W[:, J.index(s + "UpperArm")] += W[:, low].sum(1)
            W[:, low] = 0
        root = {"head": "head", "trunk": "chest" if V[:, 1].max() > self.body.at("chest")[1] else "hips"}.get(p["on"], p["on"])
        start = min(V[:, 1].max() - 0.16 * self.tall, self.body.at("leftUpperArm")[1] - 0.10 * self.tall) if root != "hips" else V[:, 1].max() - 0.05 * self.tall
        arms = W[:, [J.index("leftUpperArm"), J.index("rightUpperArm")]].sum(1)
        on = ~dg.off_arms(V, self.body, 0.095) & (V[:, 1] > self.body.at("leftLowerArm")[1] - 0.05)
        on = np.clip(arms * 2 - 0.4, 0, 1) * on                # it lies on the arm: it stays there, and does not hang from the chest
        A, deg = dh.neighbours(F, len(V))
        on = dg.spread(A, deg, on[:, None].astype(float), 10)
        first = W
        q["nodes"], W = dg.hang(V, W, J, start, self.body.at("hips"), root=root)
        W = (1 - on) * W + on * np.hstack([first, np.zeros((len(V), W.shape[1] - first.shape[1]))])
        q["root"] = root
        for node in q["nodes"]:                               # two hanging things on one hero must not share their chains
            node["name"] = "%s_%s" % (n, node["name"])
        q["spring"] = p.get("spring") or {"stiffness": 0.7, "drag": 0.4, "gravity_power": 0.2}
        return W

    def covers(self) -> List[str]:
        """Skin that can no longer be seen: under fitted pieces and shoes, and inside sleeves."""
        kinds = {p["kind"]: p["name"] for p in self.m["pieces"]}
        out = [p["name"] for p in self.m["pieces"] if p["kind"] == "fitted" and (p.get("shell") or float(p.get("hem", 0.0)) <= self.body.at("hips")[1])]     # a scarf leaves the neck to be seen
        if "fitted" in kinds and "shoes" in kinds:
            out += [s + b for s in ("left", "right") for b in ("Foot", "Toes", "LowerLeg", "UpperLeg")] + ["hips", "spine", "chest"]
        if any(p["kind"] == "coat" and p.get("closed") and p.get("hem", 1.0) < 0.35 for p in self.m["pieces"]):   # nobody looks up a long closed robe: a thigh that is not there cannot come through it in a stride
            out += [s + "UpperLeg" for s in ("left", "right")] + ["hips", "spine", "chest"]
        if any(p["kind"] == "coat" and p.get("closed") and p.get("bell") for p in self.m["pieces"]):     # a gown's sleeves go down to the hands: a bent elbow would come through them
            out += ["leftUpperArm", "rightUpperArm"]
        if "coat" in kinds:
            if "cuffs" in kinds:
                for s in ("left", "right"):                   # hidden only as far as sleeve and glove meet: a short sleeve leaves the elbow bare
                    line, L = dg.along(self.body, s)
                    ax = (line[2] - line[0]) / np.linalg.norm(line[2] - line[0])

                    def on_arm(V):
                        d = V - line[0]
                        t = d @ ax
                        return t[(t > 0.05) & (np.linalg.norm(d - t[:, None] * ax, axis=1) < 0.13)]
                    sleeve = on_arm(self.done[kinds["coat"]][0])
                    glove = [on_arm(self.done[k][0]) for k in (kinds["cuffs"] + "_" + s[0],) if k in self.done]
                    ends = float(np.percentile(sleeve, 99)) if len(sleeve) else 0.0
                    begins = float(np.percentile(glove[0], 1)) if glove and len(glove[0]) else float(L[2])
                    if ends > L[1] - 0.02:
                        out.append(s + "UpperArm")
                    if ends > begins - 0.015:
                        out.append(s + "LowerArm")
            else:                                             # whole sleeves only: a short one must leave its arm
                P, N, W = self.body.cloud(self.body.skin())
                V, M = dg.outer(*self.done[kinds["coat"]], P, N)
                from scipy.spatial import cKDTree
                i = cKDTree(V).query(P)[1]
                under = ((P - V[i]) * M[i]).sum(1) < 0
                for bone in ("leftUpperArm", "rightUpperArm"):
                    own = W[:, self.body.joints.index(bone)] > 0.6
                    if bone not in out and own.any() and under[own].mean() > 0.93:
                        out.append(bone)
        return [c for c in out if c in kinds.values() or c in self.body.joints]


def draw_outfit(recipe: str, out_dir: str, config: Dict[str, Any], lora: Optional[Dict[str, Any]] = None, seeds: int = 2,
                shapes_only: bool = False, log: Callable[[str], None] = print) -> Dict[str, Any]:
    if fp.ndimage is None:
        raise ManifestError("draw-outfit needs scipy (install the `forge` extra)")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    mk = Maker(load(recipe), out, config, lora, seeds, log)
    for p in mk.m["pieces"]:
        mk.make(p)
        log("[lumina] outfit: fitted %s" % p["name"])
    mk.settle()
    faults = mk.faults()
    for f in faults:
        log("[lumina] warning: outfit: " + f)
    baked = {} if shapes_only else mk.paint()
    if mk.wings:
        from . import wings
        baked.update({n: wings.plumage(w, colours) for n, (w, colours) in mk.wings.items()})
    mk.free()
    # (see coat_repair) a strap at the collar, drawn, comes back as a smear and a loose loop
    straps = next(((p["name"], p) for p in mk.m["pieces"] if p.get("straps")), None)
    cuff = next((baked[p["name"] + "_l"]["atlas"] for p in mk.m["pieces"] if p["kind"] == "cuffs" and (not p.get("grown") or p.get("fingers")) and p["name"] + "_l" in baked), None)
    hands = np.percentile(cuff[cuff.any(-1)], 35, axis=0) if cuff is not None and cuff.any() else None
    made = dg.write(out / "outfit.glb", mk.bind(baked), mk.body, mk.covers(), hands, over=next((p["name"] for p in mk.m["pieces"] if p["kind"] == "coat" and not p.get("panels")), None),
                    leg_clearance=mk.m.get("leg_clearance", (0, 0)), whole_gloves=any(p["kind"] == "cuffs" and p.get("fingers") for p in mk.m["pieces"]))
    if straps and not shapes_only:
        from . import coat_repair
        n, p = straps
        s = dict(p["straps"])
        coat_repair.repair(str(out / "outfit.glb"), str(out / "outfit.glb"), "drawn_" + n, tuple(p["colour"]), tuple(rgb(s.pop("colour", "#1b1b1f"), "straps")), log=log, **s)
    # review: the artwork beside every side of the result
    shown = []
    for n in mk.done:
        k = baked.get(n)
        q = mk.layer(n)
        shown.append(dict(q, pos=q["pos"][k["src"]], tri=k["tri"], uv=k["uv"], img=k["atlas"]) if k else dict(q, rgb=mk.tone(n)))
    cam = mk.view(1.95, 0.93)
    sheet = Image.new("RGB", (6 * 600, 600), "white")
    for i, side in enumerate(("front", "back")):
        if side in mk.m["art"]:
            im = Image.open(mk.m["art"][side]).convert("RGB")
            im.thumbnail((600, 600))
            sheet.paste(im, (i * 600 + (600 - im.width) // 2, 0))
    for i, yaw in enumerate((0, 40, 90, 180)):
        sheet.paste(Image.fromarray(dh.shaded(mk.body.mannequin(shown, dressed=any(p["kind"] == "fitted" for p in mk.m["pieces"])), cam, yaw, 600)[0]), ((i + 2) * 600, 0))
    sheet.save(out / "review.png")
    problems = faults + mk.said + ["%s: the %s paint strays from the shape; delete that file and run again" % (n, s) for n, k in mk.notes.items()
                for s, v in k.get("paint_miss", {}).items() if v > 0.12]
    try:
        rows = mk.compared(baked)
    except ManifestError as why:                              # no pose reader on this machine: say so, and carry on
        rows, problems = [], problems + ["not compared with the art: %s" % why]
    likeness.warn(rows, log)
    report = {**made, "notes": mk.notes, "likeness": rows, "problems": problems, "needs_review": True, "painted": not shapes_only,
              "sculptor": "TripoSG (MIT)", "lora": lora, "use": "drawn_garments: [<path to outfit.glb>]"}
    (out / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    for p in problems:
        log("[lumina] warning: outfit: " + p)
    return report
