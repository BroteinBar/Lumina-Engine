# SPDX-License-Identifier: MPL-2.0
"""2D character drawing + part library -> drafted character recipe (`lumina-compile match-parts`).

Generic: the drawing and the library are CLI inputs, nothing here knows any game or character.

Library layout (see docs/ASSET_LIBRARY_GUIDE.md)::

    <library>/
      library.yaml            optional: {attachments_dirs: [...], weapons_dirs: [...]} extra scan dirs
      bases/<id>/base_meta.json + base.yaml + thumb.png     (lumina-compile register-base)
      hair/<id>/hair_meta.json + hair.glb + thumb.png        (lumina-compile extract-hair)
      outfits/<id>/outfit_meta.json                          ({source, match?, tags, thumbnail?})
      attachments/<id>/attachment_bundle.json                (lumina-compile attachment)
      weapons/<id>/weapon_bundle.json                        (lumina-compile weapon)

Two modes:

* **offline** (default, deterministic): image heuristics on the drawing (figure segmentation, face
  box from warm skin, hair mask from the sampled hair colour -> how far the hair falls below the
  chin and how wide it is, in face widths; heads-tall and shoulder width) scored against the
  library's measured parts, plus explicit `--tag` matching (`male`/`female`, `long`, `weapon:<arch>`,
  attachment ids). Same inputs, same draft, byte for byte.
* **vlm** (`--vlm-url`): the drawing and a labelled catalog sheet go to an OpenAI-compatible
  chat endpoint, which answers JSON. Every id it names is validated against the catalog; anything
  missing or unknown falls back to the offline pick, and the report says which fields came from where.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import yaml
from PIL import Image, ImageDraw
from scipy import ndimage

from .schemas import ManifestError
from .skin_transfer import _load_rgba, _srgb_to_lab, _warm_skin, extract_palette, foreground_mask

SEXES = ("male", "female")


# ---------------------------------------------------------------------------- catalog

def _read_json(path: str) -> Dict[str, Any]:
    with open(path) as fh:
        return json.load(fh)


def load_catalog(library: str) -> Dict[str, List[Dict[str, Any]]]:
    """Every part the library holds, sorted by id (deterministic)."""
    if not os.path.isdir(library):
        raise ManifestError("library %s is not a directory" % library)
    cfg: Dict[str, Any] = {}
    if os.path.isfile(os.path.join(library, "library.yaml")):
        cfg = yaml.safe_load(open(os.path.join(library, "library.yaml"))) or {}
    cat: Dict[str, List[Dict[str, Any]]] = {"bases": [], "hair": [], "outfits": [], "attachments": [], "weapons": []}

    def scan(kind: str, dirs: Sequence[str], meta_name: str) -> None:
        for d in dirs:
            if not os.path.isdir(d):
                continue
            for e in sorted(os.listdir(d)):
                mp = os.path.join(d, e, meta_name)
                if os.path.isfile(mp):
                    meta = _read_json(mp)
                    meta.setdefault("id", meta.get("attachment_id") or meta.get("weapon_id") or e)
                    meta["_dir"] = os.path.join(d, e)
                    if any(x["id"] == meta["id"] for x in cat[kind]):
                        continue
                    profs = {str(m.get("profile")) for m in meta.get("materials", []) if isinstance(m, dict)}
                    if kind == "attachments" and profs and profs <= {"hair", "hair_front"}:
                        continue          # hair compiled as a head attachment is a hair cut, not gear
                    cat[kind].append(meta)

    rel = lambda xs: [os.path.normpath(os.path.join(library, x)) for x in xs or []]
    scan("bases", [os.path.join(library, "bases")], "base_meta.json")
    scan("hair", [os.path.join(library, "hair")], "hair_meta.json")
    scan("outfits", [os.path.join(library, "outfits")], "outfit_meta.json")
    scan("attachments", [os.path.join(library, "attachments")] + rel(cfg.get("attachments_dirs")), "attachment_bundle.json")
    scan("weapons", [os.path.join(library, "weapons")] + rel(cfg.get("weapons_dirs")), "weapon_bundle.json")
    for k in cat:
        cat[k].sort(key=lambda m: str(m["id"]))
    if not cat["bases"]:
        raise ManifestError("library %s has no bases/ (lumina-compile register-base)" % library)
    return cat


def catalog_sheet(cat: Dict[str, List[Dict[str, Any]]], reference: Optional[str] = None, cell: int = 160) -> Image.Image:
    """A labelled contact sheet (reference on the left, then bases and hair thumbnails)."""
    items = [("base", m) for m in cat["bases"]] + [("hair", m) for m in cat["hair"]]
    cols = 6
    rows = max(1, (len(items) + cols - 1) // cols)
    ref_w = cell * 2 if reference else 0
    sheet = Image.new("RGB", (ref_w + cols * cell, max(rows * (cell + 18), cell * 3)), (40, 40, 46))
    d = ImageDraw.Draw(sheet)
    if reference:
        r = Image.open(reference).convert("RGB")
        r.thumbnail((ref_w - 8, sheet.size[1] - 24))
        sheet.paste(r, (4, 20))
        d.text((4, 4), "REFERENCE", fill=(255, 255, 0))
    for i, (kind, m) in enumerate(items):
        x, y = ref_w + (i % cols) * cell, (i // cols) * (cell + 18)
        tp = os.path.join(m["_dir"], m.get("thumbnail", "thumb.png"))
        if os.path.isfile(tp):
            t = Image.open(tp).convert("RGBA")
            t.thumbnail((cell - 8, cell - 8))
            bg = Image.new("RGB", t.size, (90, 90, 100))
            bg.paste(t, (0, 0), t)
            sheet.paste(bg, (x + 4, y + 18))
        d.text((x + 4, y + 3), "%s:%s" % (kind, m["id"])[:26], fill=(255, 255, 255))
    return sheet


# ---------------------------------------------------------------------------- reference features

def reference_features(reference: str, face_reference: Optional[str] = None,
                       debug_png: Optional[str] = None) -> Dict[str, Any]:
    """Measured silhouette facts of the leftmost / largest figure in a drawing, in face widths."""
    rgb, alpha = _load_rgba(reference)
    fg = ndimage.binary_opening(foreground_mask(rgb, alpha), iterations=2)
    lab_fig, n = ndimage.label(fg)
    if not n:
        raise ManifestError("%s: no figure found" % reference)
    sizes = ndimage.sum(fg, lab_fig, range(1, n + 1))
    big = [i + 1 for i in range(n) if sizes[i] >= 0.25 * sizes.max()]
    # turnaround sheets: the front view is the leftmost large figure
    cx = {i: float(np.nonzero((lab_fig == i).any(axis=0))[0].mean()) for i in big}
    fig = lab_fig == min(big, key=lambda i: cx[i])
    rows = np.nonzero(fig.any(axis=1))[0]
    y0, y1 = int(rows[0]), int(rows[-1])
    H = max(1, y1 - y0)
    pal = extract_palette(reference, face_reference)
    warm = _warm_skin(rgb) & fig
    head_band = np.zeros_like(warm)
    head_band[y0: y0 + int(0.22 * H)] = True
    comp, nc = ndimage.label(warm & head_band)
    feats: Dict[str, Any] = {"figure_height_px": H, "hair_srgb": [round(float(v), 4) for v in pal["hair_primary"]],
                             "palette": {k: [round(float(x), 4) for x in v] for k, v in pal.items()}}
    if not nc:
        return feats
    fs = ndimage.sum(warm & head_band, comp, range(1, nc + 1))
    face = comp == (1 + int(np.argmax(fs)))
    fr = np.nonzero(face.any(axis=1))[0]
    fc = np.nonzero(face.any(axis=0))[0]
    chin_y = int(fr[-1])
    fw = max(1, int(fc[-1] - fc[0]))
    face_cx = float(fc.mean())
    lab = _srgb_to_lab(rgb)
    hl = _srgb_to_lab(np.asarray(pal["hair_primary"])[None, :])[0]
    hair = fig & (np.sqrt(((lab - hl) ** 2).sum(axis=-1)) < 20.0) & ~warm
    hair[y0 + int(0.55 * H):] = False                # below the waist nothing is hair
    # below the chin the middle of the figure is the body (a dark shirt can match dark hair): only
    # hair hanging beside the face column counts there
    fx0, fx1 = int(fc[0] - 0.1 * fw), int(fc[-1] + 0.1 * fw)
    hair[chin_y + 1:, max(0, fx0): fx1 + 1] = False
    # ink outlines are as dark as dark hair and run along every garment edge: opening the mask
    # by a few pixels cuts those thin lines so a coat's outline does not join the hair
    hair = ndimage.binary_opening(hair, iterations=max(2, fw // 25))
    hcomp, nh = ndimage.label(hair)
    if nh:
        # hair: the components touching the head box (a dark coat of the same colour is not hair)
        near = [i for i in range(1, nh + 1)
                if (np.nonzero(hcomp == i)[0].min() < chin_y)]
        hair = np.isin(hcomp, near)
    if hair.any():
        hr = np.nonzero(hair.any(axis=1))[0]
        hc = np.nonzero(hair.any(axis=0))[0]
        feats["hair_drop_face_widths"] = round(max(0.0, (hr[-1] - chin_y) / fw), 3)
        feats["hair_width_face_widths"] = round((hc[-1] - hc[0]) / fw, 3)
        feats["hair_area_face"] = round(float(hair.sum()) / float(face.sum()), 3)
    feats["heads_tall"] = round(H / max(1.0, (chin_y - y0) * 1.0), 3)
    shoulder_y = min(y1, chin_y + int(0.9 * fw))
    xs = np.nonzero(fig[shoulder_y])[0]
    if len(xs):
        # the run of the figure containing the face column at shoulder height
        runs = np.split(xs, np.nonzero(np.diff(xs) > 1)[0] + 1)
        run = min(runs, key=lambda r: 0 if r[0] <= face_cx <= r[-1] else abs(r.mean() - face_cx))
        feats["shoulder_face_widths"] = round((run[-1] - run[0]) / fw, 3)
    feats["face_width_px"] = fw
    if debug_png:
        ov = (rgb * 255).astype(np.uint8).copy()
        ov[hair] = (0.4 * ov[hair] + 0.6 * np.array([255, 0, 255])).astype(np.uint8)
        ov[face] = (0.4 * ov[face] + 0.6 * np.array([0, 255, 0])).astype(np.uint8)
        im = Image.fromarray(ov)
        d = ImageDraw.Draw(im)
        d.line([(0, chin_y), (im.size[0], chin_y)], fill=(255, 255, 0), width=2)
        d.line([(0, shoulder_y), (im.size[0], shoulder_y)], fill=(0, 200, 255), width=2)
        im.save(debug_png)
    return feats


# ---------------------------------------------------------------------------- offline scoring

def _tagset(tags: Sequence[str]) -> set:
    return {t.strip().lower() for t in tags if t and t.strip()}


def offline_match(cat: Dict[str, List[Dict[str, Any]]], feats: Dict[str, Any], tags: Sequence[str]) -> Dict[str, Any]:
    T = _tagset(tags)
    why: Dict[str, str] = {}
    # -- base: an explicit sex tag wins; otherwise long hair or a narrow build reads female
    sex = next((s for s in SEXES if s in T), None)
    if sex:
        why["base_body"] = "tag '%s'" % sex
    else:
        drop = feats.get("hair_drop_face_widths", 0.0)
        sh = feats.get("shoulder_face_widths", 2.4)
        sex = "female" if (drop > 1.0 or sh < 2.2) else "male"
        why["base_body"] = "heuristic (low confidence): hair drop %.2f, shoulders %.2f face widths" % (drop, sh)
    bases = [b for b in cat["bases"] if str(b.get("sex", "")).lower() == sex] or cat["bases"]
    base = max(bases, key=lambda b: (len(T & _tagset(b.get("tags", []))), -len(b["id"]), b["id"]))

    # -- hair: silhouette distance in face widths + length tag + a little colour
    hl = _srgb_to_lab(np.asarray(feats.get("hair_srgb", [0.5, 0.5, 0.5]))[None, :])[0]
    scored = []
    for h in cat["hair"]:
        s = 0.0
        if "hair_drop_face_widths" in feats:
            s -= 2.0 * abs(feats["hair_drop_face_widths"] - float(h.get("drop_face_widths", 0.0)))
        if "hair_width_face_widths" in feats and "width_face_widths" in h:
            s -= 1.0 * abs(feats["hair_width_face_widths"] - float(h["width_face_widths"]))
        ht = _tagset(h.get("tags", []))
        s += 1.5 * len(T & ht)
        if sex in ht:
            s += 0.5
        hc = _srgb_to_lab(np.asarray(h.get("color_srgb", [0.5, 0.5, 0.5]))[None, :])[0]
        s -= 0.004 * float(np.linalg.norm(hc - hl))           # colour is repainted anyway
        scored.append((round(s, 6), h["id"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    hair = scored[0][1] if scored else None
    if hair:
        why["hair_id"] = "silhouette score %.3f (next: %s)" % (scored[0][0], ", ".join("%s %.3f" % (i, v) for v, i in scored[1:3]))

    # -- proportions, measured against the base and clamped to subtle fits
    prop: Dict[str, float] = {}
    if "heads_tall" in feats and base.get("heads_tall"):
        r = float(np.clip(feats["heads_tall"] / float(base["heads_tall"]), 0.94, 1.06))
        prop["height_m"] = round(float(base.get("height_m", 1.7)) * r, 3)
        prop["head_scale"] = round(float(np.clip(1.0 / r ** 0.5, 0.96, 1.04)), 3)
    # a drawing's shoulder outline includes clothing and ink, the base's is a bare T-pose: the two
    # are not comparable, so offline shoulder width comes from tags only (the VLM may judge it)
    if "broad" in T:
        prop["shoulder_scale"] = 1.06
    elif "slim" in T or "slender" in T:
        prop["shoulder_scale"] = 0.95
    why["proportions"] = "heads-tall %s vs base %s (height, head); shoulders %s" % (
        feats.get("heads_tall"), base.get("heads_tall"), "tag" if "shoulder_scale" in prop else "base")

    weapon = next((t.split(":", 1)[1] for t in sorted(T) if t.startswith("weapon:")), None)
    atts = [a["id"] for a in cat["attachments"] if str(a["id"]).lower() in T]
    return {"base_body": base["id"], "hair_id": hair, "outfit_id": next((o["id"] for o in cat["outfits"]
                                                                         if str(o["id"]).lower() in T), None),
            "attachments": atts, "weapon_archetype": weapon, "proportions": prop, "rationale": why, "sex": sex,
            "hair_ranking": scored[:5]}


# ---------------------------------------------------------------------------- VLM

def _data_url(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


VLM_PROMPT = """You match a 2D anime character drawing to reusable 3D parts.
Image 1 is the character. Image 2 is the part catalog: every cell is labelled kind:id.
Bases: {bases}
Hair cuts: {hair}
Outfits: {outfits}
Attachments: {attachments}
Weapon archetypes seen in the library: {weapons}
Pick the base body whose sex and build fit the character, the hair cut whose silhouette (length,
fringe, volume, ponytails/twin tails) is closest - colour does not matter, it is repainted - and any
attachments/weapon the drawing clearly shows. Answer ONLY with JSON:
{{"base_body": id, "hair_id": id, "outfit_id": id|null, "attachments": [ids], "weapon_archetype": str|null,
  "proportions": {{"height_m": number, "shoulder_scale": number, "head_scale": number}},
  "rationale": {{"base_body": str, "hair_id": str, "attachments": str}}}}"""


def vlm_match(url: str, model: str, reference: str, cat: Dict[str, List[Dict[str, Any]]], timeout: float = 240.0,
              api_key: Optional[str] = None) -> Dict[str, Any]:
    ids = lambda k: ", ".join(str(m["id"]) for m in cat[k]) or "(none)"
    weapons = ", ".join(sorted({str(w.get("archetype", "")) for w in cat["weapons"] if w.get("archetype")})) or "(none)"
    ref = Image.open(reference).convert("RGB")
    ref.thumbnail((1024, 1024))
    body = {"model": model, "temperature": 0, "max_tokens": 900,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": VLM_PROMPT.format(bases=ids("bases"), hair=ids("hair"), outfits=ids("outfits"),
                                                           attachments=ids("attachments"), weapons=weapons)},
                {"type": "image_url", "image_url": {"url": _data_url(ref)}},
                {"type": "image_url", "image_url": {"url": _data_url(catalog_sheet(cat))}}]}]}
    endpoint = url.rstrip("/") + ("/chat/completions" if not url.rstrip("/").endswith("/chat/completions") else "")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        reply = json.loads(r.read().decode("utf-8"))
    text = reply["choices"][0]["message"].get("content") or ""
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    m = re.search(r"(?s)\{.*\}", text)
    if not m:
        raise ValueError("VLM reply has no JSON object")
    return json.loads(m.group(0))


def merge_choice(cat: Dict[str, List[Dict[str, Any]]], offline: Dict[str, Any], vlm: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """The VLM's picks where they name real catalog ids (and sane numbers), offline elsewhere."""
    out = dict(offline)
    origin = {k: "offline" for k in ("base_body", "hair_id", "outfit_id", "attachments", "weapon_archetype", "proportions")}
    if not vlm:
        return out, origin
    valid = {"base_body": {m["id"] for m in cat["bases"]}, "hair_id": {m["id"] for m in cat["hair"]},
             "outfit_id": {m["id"] for m in cat["outfits"]}}
    for k, ok in valid.items():
        v = vlm.get(k)
        if v is not None and str(v) in ok:
            out[k] = str(v)
            origin[k] = "vlm"
    att_ok = {m["id"] for m in cat["attachments"]}
    if isinstance(vlm.get("attachments"), list):
        out["attachments"] = sorted({str(a) for a in vlm["attachments"] if str(a) in att_ok})
        origin["attachments"] = "vlm"
    arch_ok = {str(w.get("archetype")) for w in cat["weapons"] if w.get("archetype")}
    if vlm.get("weapon_archetype") is None or str(vlm.get("weapon_archetype")) in arch_ok:
        out["weapon_archetype"] = vlm.get("weapon_archetype") or offline.get("weapon_archetype")
        origin["weapon_archetype"] = "vlm"
    pr = vlm.get("proportions") or {}
    lim = {"height_m": (1.3, 2.1), "shoulder_scale": (0.9, 1.12), "head_scale": (0.92, 1.08)}
    if isinstance(pr, dict) and pr:
        merged = dict(offline.get("proportions") or {})
        for k, (lo, hi) in lim.items():
            try:
                v = float(pr[k])
            except (KeyError, TypeError, ValueError):
                continue
            if lo <= v <= hi:
                merged[k] = round(v, 3)
        out["proportions"] = merged
        origin["proportions"] = "vlm"
    out["rationale"] = dict(offline.get("rationale") or {}, **{"vlm_" + k: str(v) for k, v in
                                                                 (vlm.get("rationale") or {}).items()})
    return out, origin


# ---------------------------------------------------------------------------- draft

def _rel(path: str, start: str) -> str:
    return os.path.relpath(path, start).replace(os.sep, "/")


def match_parts(reference: str, library: str, char_id: str, out_dir: str, tags: Sequence[str] = (),
                face_reference: Optional[str] = None, vlm_url: Optional[str] = None, vlm_model: str = "",
                vlm_timeout: float = 240.0, offline: bool = False, display_name: Optional[str] = None,
                log: Callable[[str], None] = print) -> Dict[str, Any]:
    if not re.match(r"^[A-Za-z0-9_]+$", char_id):
        raise ManifestError("character id must be letters, digits and underscores: %r" % char_id)
    cat = load_catalog(library)
    os.makedirs(out_dir, exist_ok=True)
    feats = reference_features(reference, face_reference, os.path.join(out_dir, "match_debug.png"))
    choice_off = offline_match(cat, feats, tags)
    vlm_raw, vlm_err = None, None
    if vlm_url and not offline:
        try:
            vlm_raw = vlm_match(vlm_url, vlm_model, reference, cat, timeout=vlm_timeout,
                                api_key=os.environ.get("LUMINA_VLM_API_KEY"))
        except Exception as e:  # noqa: BLE001 — any VLM failure falls back to the offline draft
            vlm_err = "%s: %s" % (type(e).__name__, e)
            log("[match-parts] VLM unavailable (%s) -> offline fallback" % vlm_err)
    choice, origin = merge_choice(cat, choice_off, vlm_raw)
    os.makedirs(out_dir, exist_ok=True)
    base = next(b for b in cat["bases"] if b["id"] == choice["base_body"])
    recipe = yaml.safe_load(open(os.path.join(base["_dir"], "base.yaml"))) or {}
    src_abs = os.path.normpath(os.path.join(base["_dir"], recipe.get("base_body") or recipe.get("source")))
    recipe.pop("source", None)
    draft: Dict[str, Any] = {"version": 1, "id": char_id, "display_name": display_name or char_id.replace("_", " ").title(),
                             "base_body": _rel(src_abs, out_dir), "license": recipe.get("license", "see base")}
    if choice.get("proportions"):
        draft["proportions"] = choice["proportions"]
    if choice.get("hair_id"):
        h = next(x for x in cat["hair"] if x["id"] == choice["hair_id"])
        draft["hair"] = {"source": _rel(h["_dir"], out_dir), "scale": 1.0, "offset": [0.0, 0.0, 0.0]}
    if choice.get("outfit_id"):
        o = next(x for x in cat["outfits"] if x["id"] == choice["outfit_id"])
        draft["outfit"] = {"source": _rel(os.path.normpath(os.path.join(o["_dir"], o["source"])), out_dir)}
        if o.get("match"):
            draft["outfit"]["match"] = o["match"]
    if choice.get("attachments"):
        draft["attachments"] = [{"bundle": _rel(a["_dir"], out_dir), "slot": a.get("slot", "chest")}
                                for a in cat["attachments"] if a["id"] in choice["attachments"]]
    for k in ("material_profiles", "bake", "scale"):
        if k in recipe:
            draft[k] = recipe[k]
    draft["output"] = "compiled/%s" % char_id
    header = ("# Drafted by lumina-compile match-parts (%s) from %s\n# base %s, hair %s. Review, then:\n"
              "#   lumina-compile character character.yaml   (paths below are relative to this file)\n" % (
                  "+".join(sorted(set(origin.values()))), os.path.basename(reference), choice["base_body"],
                  choice.get("hair_id")))
    with open(os.path.join(out_dir, "character.yaml"), "w") as fh:
        fh.write(header)
        yaml.safe_dump(draft, fh, sort_keys=False, default_flow_style=None)
    if choice.get("weapon_archetype"):
        weap = [w for w in cat["weapons"] if w.get("archetype") == choice["weapon_archetype"]]
        choice["weapon_bundle"] = _rel(weap[0]["_dir"], out_dir) if weap else None
    catalog_sheet(cat, reference).save(os.path.join(out_dir, "catalog_sheet.png"))
    report = {"id": char_id, "reference": os.path.basename(reference), "library": os.path.abspath(library),
              "mode": "vlm" if vlm_raw is not None else "offline", "origin": origin, "vlm_error": vlm_err,
              "vlm_model": vlm_model if vlm_url else None, "features": feats,
              "choice": {k: v for k, v in choice.items()}, "vlm_raw": vlm_raw}
    with open(os.path.join(out_dir, "match_report.json"), "w") as fh:
        json.dump(report, fh, indent=1, sort_keys=True, default=str)
    log("[match-parts] %s: base %s, hair %s, mode %s -> %s/character.yaml" % (
        char_id, choice["base_body"], choice.get("hair_id"), report["mode"], out_dir))
    return report


# ---------------------------------------------------------------------------- register-base

def register_base(vrm: str, base_id: str, out_dir: str, sex: str, tags: Sequence[str] = (),
                  license_name: Optional[str] = None, log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Catalog entry for a clean base body: measurements the matcher compares against, a
    thumbnail, and a base.yaml recipe fragment (profiles + bake) every drafted recipe starts from."""
    from .gltf_io import Gltf
    from .part_swap import _render_thumbnail, _sha256, face_metrics, merge_by_material, read_prims_world
    from .vrm_parser import parse_vrm
    if sex not in SEXES:
        raise ManifestError("sex must be one of %s" % ", ".join(SEXES))
    g = Gltf.load(vrm)
    parsed = parse_vrm(g)
    world = g.node_world_matrices()
    hum = {k: int(v) for k, v in parsed["humanoid"].items()}
    head = hum["head"]
    fm = face_metrics(g, head, world)
    from .part_swap import subtree
    arm_nodes = set()
    for side in ("left", "right"):
        r = hum.get(side + "Shoulder", hum.get(side + "UpperArm"))
        if r is not None:
            arm_nodes.update(subtree(g.doc, r))
    prims, ys, torso_x = [], [], []
    import io as _io
    tex: Dict[int, Image.Image] = {}
    for ni in [i for i, n in enumerate(g.doc["nodes"]) if "mesh" in n]:
        for pr in merge_by_material(read_prims_world(g, ni, world)):
            ys.append(pr["pos"][:, 1])
            dom = pr["joints"][np.arange(len(pr["joints"])), np.argmax(pr["weights"], axis=1)]
            for side in ("left", "right"):
                ua = hum.get(side + "UpperArm")
                if ua is None:
                    continue
                jx = world[ua][0, 3]
                near = (dom == ua) & (np.abs(pr["pos"][:, 0] - jx) < 0.05)
                if near.any():
                    torso_x.append(np.array([np.ptp(pr["pos"][near, 1])]))
            mi = pr["material"]
            if mi is not None and mi not in tex:
                t = g.doc["materials"][mi].get("pbrMetallicRoughness", {}).get("baseColorTexture")
                if t is not None:
                    data, _ = g.image_bytes(g.doc["textures"][t["index"]]["source"])
                    tex[mi] = Image.open(_io.BytesIO(data)).convert("RGBA")
            pos = pr["pos"].copy()
            if parsed["version"] == 0:
                pos[:, 0] *= -1
                pos[:, 2] *= -1
            prims.append({"pos": pos, "uv": pr["uv"], "tris": pr["tris"], "material": mi})
    y = np.concatenate(ys)
    height = float(y.max() - y.min())
    hp = world[head][:3, 3]
    chin_y = hp[1] - 0.02
    heads_tall = height / max(1e-6, (y.max() - chin_y))
    # silhouette width across the shoulders: joint to joint plus one upper-arm thickness (the
    # deltoids a drawing's outline includes), measured in the T/A rest pose
    sw = None
    if "leftUpperArm" in hum and "rightUpperArm" in hum:
        arm_d = float(np.max(np.concatenate(torso_x))) if torso_x else 0.0
        sw = abs(world[hum["leftUpperArm"]][0, 3] - world[hum["rightUpperArm"]][0, 3]) + arm_d
    os.makedirs(out_dir, exist_ok=True)
    _render_thumbnail(prims, tex, size=256).save(os.path.join(out_dir, "thumb.png"))
    meta = {"format": "lumina_base/1", "id": base_id, "sex": sex, "tags": sorted(_tagset(list(tags) + [sex])),
            "height_m": round(height, 4), "face_width": round(fm["face_width"], 5),
            "heads_tall": round(float(heads_tall), 3),
            "shoulder_face_widths": round(sw / fm["face_width"], 3) if sw else None,
            "source": {"file": os.path.basename(vrm), "sha256": _sha256(vrm),
                       "license": license_name or (parsed.get("meta") or {}).get("licenseName")},
            "thumbnail": "thumb.png", "expressions": sorted(parsed.get("expressions", {}))}
    with open(os.path.join(out_dir, "base_meta.json"), "w") as fh:
        json.dump(meta, fh, indent=1, sort_keys=True)
    base_yaml = os.path.join(out_dir, "base.yaml")
    if not os.path.isfile(base_yaml):           # an edited fragment is never overwritten
        frag = {"base_body": _rel(os.path.abspath(vrm), out_dir), "license": meta["source"]["license"],
                "material_profiles": DEFAULT_PROFILES,
                "bake": {"face_sdf": True, "inner_ink": True, "smooth_normals": True, "outline_width": 1.0}}
        with open(base_yaml, "w") as fh:
            fh.write("# Recipe fragment every character drafted on this base starts from (edit freely).\n")
            yaml.safe_dump(frag, fh, sort_keys=False, default_flow_style=None)
    log("[register-base] %s (%s): %.3f m, %.2f heads tall, face width %.4f m -> %s" % (
        base_id, sex, height, heads_tall, fm["face_width"], out_dir))
    return meta


# VRoid-style material names (first match wins): brows/lashes and eye parts before the face rule
DEFAULT_PROFILES = [
    {"match": "(?i)brow|lash|eyeline", "profile": "eyebrow_lash"},
    {"match": "(?i)eye(?!brow|lash|line)|iris|highlight", "profile": "eye"},
    {"match": "(?i)face|skin_face", "profile": "face"},
    {"match": "(?i)hair.*front|bang|fringe", "profile": "hair_front"},
    {"match": "(?i)hair", "profile": "hair"},
    {"match": "(?i)body|skin", "profile": "skin"},
    {"match": "(?i)cloth|dress|shirt|skirt|uniform|shoe|boot|tops|bottoms", "profile": "cloth"},
]
