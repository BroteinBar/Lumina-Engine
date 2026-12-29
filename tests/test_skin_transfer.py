# SPDX-License-Identifier: MPL-2.0
"""Unit tests for the generic 2D -> VRM UV skin transfer.

Covers deterministic palette extraction, detail-preserving UV repainting, iris transfer, and the
runtime skin entry emission (skins/<id>.yaml + lumina_rig.json override).
"""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image

from lumina_compiler import schemas
from lumina_compiler.skin_transfer import (extract_palette, paint_skin, recolor_eye,
                                           recolor_roles, _srgb_to_lab)


# ------------------------------------------------------------------ synthetic references


def _write(path, arr):
    Image.fromarray(arr.astype(np.uint8), "RGB").save(path)


def _body_sheet(path):
    """256x256 sheet: white bg, navy hair cap, warm face band, light-blue torso with white trim.
    Head keeps realistic proportions so the torso band never sees hair."""
    a = np.full((256, 256, 3), 247, dtype=np.uint8)
    a[10:52, 92:168] = (34, 40, 72)          # hair cap (navy)
    a[42:88, 100:160] = (248, 203, 166)      # face (warm skin)
    a[80:240, 80:180] = (130, 143, 178)      # torso (light blue steel)
    a[150:230, 118:142] = (238, 238, 242)    # white tabard trim
    a[52:62, 110:122] = (20, 40, 90)         # left eye (bright blue)
    a[52:62, 138:150] = (20, 40, 90)         # right eye
    _write(path, a)


def _portrait(path):
    """128x128 face: warm face, navy hair fringe, bright blue irises."""
    a = np.full((128, 128, 3), 247, dtype=np.uint8)
    a[10:60, 20:110] = (34, 40, 72)          # hair
    a[45:115, 30:100] = (248, 203, 166)      # face
    a[62:72, 42:58] = (40, 140, 225)         # iris L
    a[62:72, 72:88] = (40, 140, 225)         # iris R
    _write(path, a)


# ------------------------------------------------------------------ palette extraction


def test_palette_extraction_is_deterministic(tmp_path):
    body = str(tmp_path / "body.png")
    face = str(tmp_path / "face.png")
    _body_sheet(body)
    _portrait(face)
    p1 = extract_palette(body, face)
    p2 = extract_palette(body, face)
    for k in p1:
        assert np.allclose(p1[k], p2[k]), k


def test_palette_regions_are_semantic(tmp_path):
    body = str(tmp_path / "body.png")
    face = str(tmp_path / "face.png")
    _body_sheet(body)
    _portrait(face)
    p = extract_palette(body, face)
    # skin is a light warm tone; hair is a dark cool tone
    assert p["skin_lit"][0] > p["skin_lit"][2] and p["skin_lit"].mean() > 0.7
    assert p["hair_primary"].mean() < 0.35 and p["hair_primary"][2] > p["hair_primary"][0]
    assert p["hair_shadow"].mean() < p["hair_primary"].mean()
    assert p["hair_highlight"].mean() > p["hair_primary"].mean()
    # the portrait's bright blue irises are found (not the navy hair)
    assert p["iris_primary"][2] > 0.6 and p["iris_primary"][0] < 0.5
    # torso: chromatic blue primary, white secondary
    assert p["outfit_primary"][2] > p["outfit_primary"][0]
    assert p["outfit_secondary"].mean() > 0.85
    # warm shadow tone is darker and more saturated than the lit tone
    assert p["skin_shadow"].mean() < p["skin_lit"].mean()


def test_palette_without_face_reference_still_works(tmp_path):
    body = str(tmp_path / "body.png")
    _body_sheet(body)
    p = extract_palette(body)
    assert p["skin_lit"][0] > p["skin_lit"][2]
    assert p["hair_primary"].mean() < 0.4


# ------------------------------------------------------------------ UV repainting


def test_recolor_roles_preserves_authored_detail():
    rng = np.random.default_rng(7)
    h = w = 64
    L = np.full((h, w), 62.0)
    L[:, ::7] -= 22.0                       # crisp hair strand lines
    L += rng.normal(0, 1.5, (h, w))
    lab = np.stack([L, np.full((h, w), 4.0), np.full((h, w), -6.0)], axis=-1)
    alpha = np.ones((h, w))
    target = _srgb_to_lab(np.array([[0.15, 0.35, 0.75]]))[0]
    out = recolor_roles(lab, alpha, [target, target * 0.6, target * 1.5])
    # hue/chroma moved toward the target
    mean_before, mean_after = lab.mean(axis=(0, 1)), out.mean(axis=(0, 1))
    assert abs(mean_after[1] - target[1]) < abs(mean_before[1] - target[1])
    assert abs(mean_after[2] - target[2]) < abs(mean_before[2] - target[2])
    # the strand-line detail survives: luminance deviations correlate ~1:1
    db = L - L.mean()
    da = out[..., 0] - out[..., 0].mean()
    corr = float((db * da).sum() / np.sqrt((db * db).sum() * (da * da).sum()))
    assert corr > 0.9


def test_recolor_eye_protects_pupil_and_glint():
    h = w = 32
    lab = np.zeros((h, w, 3))
    lab[..., 0] = 55.0
    lab[..., 1] = 18.0                      # bluish mid-tone iris
    lab[..., 2] = -42.0
    lab[12:20, 12:20, 0] = 8.0              # pupil (very dark)
    lab[4:8, 20:24, 0] = 97.0               # glint (very bright)
    alpha = np.ones((h, w))
    iris = np.array([0.2, 0.8, 0.3])        # green target
    glint_c = np.array([0.9, 1.0, 0.95])
    out = recolor_eye(lab, alpha, iris, glint_c)
    assert np.allclose(out[12:20, 12:20], lab[12:20, 12:20])       # pupil untouched
    assert out[4:8, 20:24, 0].mean() > 90                           # glint stays bright
    mid = np.zeros((h, w), dtype=bool)
    mid[8:24, 4:28] = True
    mid[12:20, 12:20] = False
    mid[4:8, 20:24] = False
    # mid-tone iris chroma rotated toward the target hue (green: a down, b up)
    assert out[mid, 1].mean() < lab[mid, 1].mean()
    assert out[mid, 2].mean() > lab[mid, 2].mean()
    # and the authored luminance detail of the mid tones is kept (not flattened)
    assert out[mid, 0].std() < 6.0


def _iris_atlas(h=48, w=48):
    """Flat mid-tone atlas with one centred iris blob, a dark pupil and a bright glint."""
    lab = np.zeros((h, w, 3))
    lab[..., 0] = 55.0
    lab[..., 1] = 18.0
    lab[..., 2] = -42.0
    yy, xx = np.mgrid[0:h, 0:w]
    blob = ((yy - h / 2) ** 2 + (xx - w / 2) ** 2) < (h * 0.32) ** 2
    lab[~blob] = 0.0                       # transparent margin
    alpha = blob.astype(float)
    # pupil: dark core slightly above centre; glint: bright spot upper-left of the pupil
    pc = (int(h / 2) - 2, int(w / 2))
    lab[pc[0] - 3:pc[0] + 3, pc[1] - 3:pc[1] + 3, 0] = 8.0
    lab[pc[0] - 6:pc[0] - 3, pc[1] - 6:pc[1] - 3, 0] = 97.0
    return lab, alpha


def test_recolor_eye_lower_iris_glow_and_limbal_ring():
    """crisp anime iris — bright saturated lower-iris glow, dark limbal ring at the
    outer edge, protected pupil and glint."""
    lab, alpha = _iris_atlas()
    iris = np.array([0.2, 0.55, 0.95])        # azure target
    glint_c = np.array([0.95, 0.97, 1.0])
    out = recolor_eye(lab, alpha, iris, glint_c)
    h = lab.shape[0]
    yy, xx = np.mgrid[0:h, 0:h]
    cy = cx = h / 2
    t = np.sqrt(((yy - cy) / (h * 0.32)) ** 2 + ((xx - cx) / (h * 0.32)) ** 2)
    op = alpha > 0.5
    # pupil + glint untouched
    assert np.allclose(out[op & (lab[..., 0] < 10)], lab[op & (lab[..., 0] < 10)])
    assert out[op & (lab[..., 0] > 90), 0].mean() > 90
    mid = op & (lab[..., 0] >= 10) & (lab[..., 0] <= 90)
    lower = mid & (yy > cy)
    upper = mid & (yy < cy - 2)
    # lower-iris glow: brighter and more saturated than the upper band
    assert out[lower, 0].mean() > out[upper, 0].mean() + 1.0
    # limbal ring: the outer edge (t -> 1) is pulled toward the dark iris tone — lower chroma
    # magnitude in a/b than the iris centre
    edge = mid & (t > 0.8)
    centre = mid & (t < 0.4)
    c_edge = np.sqrt(out[edge, 1] ** 2 + out[edge, 2] ** 2)
    c_centre = np.sqrt(out[centre, 1] ** 2 + out[centre, 2] ** 2)
    assert c_edge.mean() < c_centre.mean()
    # the whole iris rotated toward the azure target (blue: b negative)
    assert out[mid, 2].mean() < lab[mid, 2].mean()


def test_recolor_eye_multi_blob_atlas_does_not_crash():
    """Regression: two separate mid-tone blobs (both eyes on one atlas) must all receive the
    radial structure — the field is evaluated over the whole mid band, not just the largest
    blob (a shape mismatch here used to abort paint-skin)."""
    h, w = 64, 128
    lab = np.zeros((h, w, 3))
    alpha = np.zeros((h, w))
    yy, xx = np.mgrid[0:h, 0:w]
    for cx in (w // 4, 3 * w // 4):
        blob = ((yy - h / 2) ** 2 + (xx - cx) ** 2) < (h * 0.22) ** 2
        alpha[blob] = 1.0
        lab[blob] = [55.0, 18.0, -42.0]
        pc = (int(h / 2) - 2, cx)                      # dark pupil core
        lab[pc[0] - 2:pc[0] + 2, pc[1] - 2:pc[1] + 2, 0] = 8.0
        lab[pc[0] - 5:pc[0] - 2, pc[1] - 5:pc[1] - 2, 0] = 97.0   # bright glint
    out = recolor_eye(lab, alpha, np.array([0.2, 0.55, 0.95]), np.array([0.95, 0.97, 1.0]))
    assert out.shape == lab.shape
    changed = np.abs(out[..., 1] - lab[..., 1]) > 1e-6
    # both blobs were recoloured, not just the largest one
    assert changed[:, : w // 2].any() and changed[:, w // 2 :].any()


# ------------------------------------------------------------------ skin entry emission


def _mini_bundle(tmp_path):
    b = tmp_path / "bundle"
    (b / "textures").mkdir(parents=True)
    rng = np.random.default_rng(3)
    tex = np.full((16, 16, 4), 255, dtype=np.uint8)
    tex[..., :3] = rng.integers(120, 200, (16, 16, 3))
    mats = []
    for name, slug, prof in [("hair_mat", "hair_mat", "hair"),
                             ("cloth_mat", "cloth_mat", "cloth"),
                             ("iris_mat", "iris_mat", "eye")]:
        p = "textures/%s_albedo.png" % name
        Image.fromarray(tex, "RGBA").save(b / p)
        mats.append({"name": name, "slug": slug, "profile": prof, "albedo_texture": p,
                     "source_material": name})
    rig = {"character_id": "mini", "skins": {"default": {"display_name": "Default",
                                                         "type": "palette",
                                                         "material_overrides": {}}},
           "materials": mats}
    (b / "lumina_rig.json").write_text(json.dumps(rig, indent=1))
    return str(b)


def test_paint_skin_emits_runtime_entry(tmp_path):
    b = _mini_bundle(tmp_path)
    body = str(tmp_path / "body.png")
    _body_sheet(body)
    res = paint_skin(b, body, "test_skin", log=lambda _m: None)
    # repainted textures shipped under textures/skins/<id>/
    assert res["materials"], "expected per-material repaint stats"
    for m in res["materials"]:
        assert os.path.exists(os.path.join(b, m["texture"]))
    # skin yaml passes the compiler's own skin schema
    skin = schemas.load_skin(os.path.join(b, "skins", "test_skin.yaml"))
    assert skin["id"] == "test_skin" and skin["type"] == "texture"
    # rig json skin override: texture paths exist, neutral albedo, full texture mix
    rig = json.load(open(os.path.join(b, "lumina_rig.json")))
    entry = rig["skins"]["test_skin"]
    assert entry["type"] == "texture"
    for key, val in entry["material_overrides"].items():
        if key.startswith("profile:"):
            continue
        assert os.path.exists(os.path.join(b, val["albedo_texture"]))
        assert val["albedo_color"] == [1.0, 1.0, 1.0, 1.0]
        assert val["albedo_texture_mix"] == 1.0
    assert "profile:hair" in entry["material_overrides"]
    assert entry["material_overrides"]["profile:hair"]["albedo_color"] != [1.0, 1.0, 1.0, 1.0]


def test_paint_skin_is_deterministic(tmp_path):
    body = str(tmp_path / "body.png")
    _body_sheet(body)
    outs = []
    for i in (0, 1):
        b = _mini_bundle(tmp_path / ("r%d" % i))
        paint_skin(b, body, "test_skin", log=lambda _m: None)
        rig = json.load(open(os.path.join(b, "lumina_rig.json")))
        outs.append(json.dumps(rig["skins"]["test_skin"], sort_keys=True))
    assert outs[0] == outs[1]