# SPDX-License-Identifier: MPL-2.0
"""Modular roster customisation — hair extraction and grafting, proportions,
paint-skin v2 (hair gradient, decals, UV-paint hook) and the part matcher (offline + mocked VLM)."""
from __future__ import annotations

import base64
import io
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest
import yaml
from PIL import Image, ImageDraw

from lumina_compiler.gltf_io import Gltf
from lumina_compiler.part_swap import (DocAppender, GRAFT_HAIR_PREFIX, apply_proportions, extract_hair, graft_hair, is_part_mesh, subtree)
from lumina_compiler.schemas import ManifestError, load_character_manifest
from lumina_compiler.vrm_parser import parse_vrm

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "project", "samples")
VROID = os.path.join(SAMPLES, "raw", "vroid")
MALE = os.path.join(VROID, "HairSample_Male.vrm")
DONOR = os.path.join(VROID, "Sendagaya_Shibu.vrm")
LIBRARY = os.path.join(SAMPLES, "library")
need_vroid = pytest.mark.skipif(not (os.path.isfile(MALE) and os.path.isfile(DONOR)),
                                reason="VRoid sample VRMs not fetched (scripts/fetch_sample_assets.py)")


def _bind_ok(g: Gltf, skin: dict) -> float:
    """Largest |W_j @ IBM_j - I| over a skin's joints (0 when the rest pose matches the binds)."""
    W = g.node_world_matrices()
    ibm = g.read_accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    return max(float(np.abs(W[j] @ m - np.eye(4)).max()) for j, m in zip(skin["joints"], ibm))


# ------------------------------------------------------------------------------- extract-hair

@pytest.fixture(scope="module")
def hair_bundle(tmp_path_factory):
    if not os.path.isfile(DONOR):
        pytest.skip("VRoid samples not fetched")
    out = str(tmp_path_factory.mktemp("hair") / "shibu")
    extract_hair(DONOR, "shibu", out, log=lambda *_: None)
    return out


@need_vroid
def test_extract_hair_bundle_is_head_rooted_skinned_and_springy(hair_bundle):
    meta = json.load(open(os.path.join(hair_bundle, "hair_meta.json")))
    assert meta["format"] == "lumina_hair/1" and meta["source"]["license"] == "CC0"
    assert len(meta["source"]["sha256"]) == 64 and meta["springs"]
    for f in ("hair.glb", "chains.json", "thumb.png"):
        assert os.path.isfile(os.path.join(hair_bundle, f))
    g = Gltf.load(os.path.join(hair_bundle, "hair.glb"))
    root = g.doc["skins"][0]["joints"][0]
    assert g.doc["nodes"][root]["name"] == "head"
    assert np.allclose(g.node_world_matrices()[root][:3, 3], 0.0, atol=1e-6)        # head at the origin
    assert _bind_ok(g, g.doc["skins"][0]) < 1e-4
    names = {n["name"] for n in g.doc["nodes"]}
    assert all(j in names for c in meta["springs"] for j in c["joints"])
    # one primitive per material holding only its own vertices (no shared-buffer duplication)
    prims = g.doc["meshes"][0]["primitives"]
    assert len(prims) == len(meta["materials"])
    for p in prims:
        used = np.unique(g.read_accessor(p["indices"]))
        assert len(used) == g.doc["accessors"][p["attributes"]["POSITION"]]["count"]
    # +Z facing: the fringe hangs in front of the head bone
    P = np.vstack([g.read_accessor(p["attributes"]["POSITION"]) for p in prims])
    assert P[:, 2].max() > -P[:, 2].min() * 0.5


@need_vroid
def test_extract_hair_is_deterministic(hair_bundle, tmp_path):
    extract_hair(DONOR, "shibu", str(tmp_path / "b"), log=lambda *_: None)
    for f in ("hair.glb", "hair_meta.json", "chains.json"):
        assert open(os.path.join(hair_bundle, f), "rb").read() == open(str(tmp_path / "b" / f), "rb").read()


# ------------------------------------------------------------------------------- grafting

@need_vroid
def test_graft_hair_replaces_base_hair_and_remaps_springs(hair_bundle):
    src = Gltf.load(MALE)
    parsed = parse_vrm(src)
    app = DocAppender(src)
    rep = graft_hair(app, parsed, hair_bundle, log=lambda *_: None)
    g = app.gltf()
    doc = g.doc
    assert rep["removed_meshes"] == 1 and rep["springs"] == len(json.load(open(os.path.join(hair_bundle, "hair_meta.json")))["springs"])
    assert not [n for n in doc["nodes"] if "mesh" in n and is_part_mesh(doc, doc["nodes"].index(n), r"(?i)^hair0")]
    graft = [i for i, n in enumerate(doc["nodes"]) if n.get("name", "").startswith(GRAFT_HAIR_PREFIX) and "mesh" in n]
    assert len(graft) == 1
    skin = doc["skins"][doc["nodes"][graft[0]]["skin"]]
    head = int(parsed["humanoid"]["head"])
    assert skin["joints"][0] == head and set(skin["joints"]) <= set(subtree(doc, head))
    assert _bind_ok(g, skin) < 1e-4
    p2 = parse_vrm(g)
    grafted = [s for s in p2["springs"] if s["name"].startswith(GRAFT_HAIR_PREFIX)]
    assert len(grafted) == rep["springs"]
    assert all(j in subtree(doc, head) for s in grafted for j in s["joints"])
    assert all(s["colliders"] for s in grafted)                 # inherits the base hair's colliders
    # base hair springs are gone, others (hood strings) survive
    assert not any("hair" in s["name"].lower() and not s["name"].startswith(GRAFT_HAIR_PREFIX) for s in p2["springs"])


@need_vroid
def test_proportions_bake_height_head_and_keep_soles_and_binds():
    src = Gltf.load(MALE)
    parsed = parse_vrm(src)
    app = DocAppender(src)
    rep = apply_proportions(app, parsed, height_m=1.70, shoulder_scale=1.05, head_scale=0.95, log=lambda *_: None)
    g = app.gltf()
    assert abs(rep["height_after"] - 1.70) < 1e-3
    _W0, W1 = src.node_world_matrices(), g.node_world_matrices()
    hum = {k: int(v) for k, v in parsed["humanoid"].items()}
    ys = []
    for i, n in enumerate(g.doc["nodes"]):
        if "mesh" in n:
            for p in g.doc["meshes"][n["mesh"]]["primitives"]:
                ys.append(g.read_accessor(p["attributes"]["POSITION"])[:, 1])
    assert abs(float(np.concatenate(ys).min()) - rep["soles_y"]) < 2e-3            # soles stay put
    for skin in g.doc["skins"]:
        assert _bind_ok(g, skin) < 1e-4
    for n in g.doc["nodes"]:
        assert "scale" not in n                                                       # joints carry no scale
    # against the same height with neutral shoulders/head: shoulders x1.05, head features x0.95
    ref_app = DocAppender(src)
    apply_proportions(ref_app, parsed, height_m=1.70, log=lambda *_: None)
    Wr = ref_app.gltf().node_world_matrices()
    span = lambda W, a, b: float(np.linalg.norm(W[hum[a]][:3, 3] - W[hum[b]][:3, 3]))
    ratio_sh = span(W1, "leftUpperArm", "rightUpperArm") / span(Wr, "leftUpperArm", "rightUpperArm")
    assert abs(ratio_sh - 1.05) < 0.02
    if "leftEye" in hum and "rightEye" in hum:
        hs_ratio = span(W1, "leftEye", "rightEye") / span(Wr, "leftEye", "rightEye")
        H_ratio = rep["height_after"] / 1.70
        assert abs(hs_ratio - 0.95 * (W1[hum["hips"]][1, 3] / Wr[hum["hips"]][1, 3])) < 0.02 and H_ratio == 1.0
    # morph targets survive (expressions)
    assert sum(len(p.get("targets", [])) for m in g.doc["meshes"] for p in m["primitives"]) == \
        sum(len(p.get("targets", [])) for m in src.doc["meshes"] for p in m["primitives"])


def test_recipe_parts_validate(tmp_path):
    (tmp_path / "base.vrm").write_bytes(b"")
    good = {"version": 1, "id": "x", "base_body": "base.vrm", "hair": {"source": "h", "scale": 1.1},
            "proportions": {"height_m": 1.7, "head_scale": 0.98}}
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(good))
    m = load_character_manifest(str(tmp_path / "c.yaml"))
    assert m["source"] == "base.vrm" and m["hair"]["offset"] == [0.0, 0.0, 0.0]
    assert m["hair"]["_source_abs"] == str(tmp_path / "h")
    for bad in ({"hair": {"source": "h", "scale": 3.0}}, {"proportions": {"head_scale": 2.0}},
                {"proportions": {"neck": 1.0}}, {"hair": {"scale": 1.0}}):
        (tmp_path / "b.yaml").write_text(yaml.safe_dump(dict(good, **bad)))
        with pytest.raises(ManifestError):
            load_character_manifest(str(tmp_path / "b.yaml"))


@need_vroid
def test_character_compile_with_swapped_hair(tmp_path, hair_bundle):
    from lumina_compiler.character_compiler import compile_character
    from lumina_compiler.match_parts import DEFAULT_PROFILES
    rec = {"version": 1, "id": "swap_check", "base_body": MALE, "license": "CC0-1.0",
           "hair": {"source": hair_bundle}, "proportions": {"height_m": 1.75},
           "material_profiles": DEFAULT_PROFILES}
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(rec))
    out = str(tmp_path / "out")
    compile_character(str(tmp_path / "c.yaml"), out, log=lambda *_: None)
    rig = json.load(open(os.path.join(out, "lumina_rig.json")))
    assert rig["parts"]["hair"]["hair_id"] == "shibu" and rig["parts"]["proportions"]["height_after"] == 1.75
    assert any(c["name"].startswith(GRAFT_HAIR_PREFIX) for c in rig["spring_chains"])
    profs = {m["profile"] for m in rig["materials"] if m["name"].startswith(GRAFT_HAIR_PREFIX)}
    assert profs == {"hair", "hair_front"}                     # the fringe split runs on grafted hair
    g = Gltf.load(os.path.join(out, "model.glb"))
    for n in g.doc["nodes"]:                                   # mesh indices stay valid when a mesh is dropped
        if "mesh" in n:
            assert n["mesh"] < len(g.doc["meshes"])


# ------------------------------------------------------------------------------- paint-skin v2

def test_hair_gradient_keeps_strands_and_runs_root_to_tip():
    from lumina_compiler.skin_transfer import _srgb_to_lab, recolor_hair_gradient
    rng = np.random.default_rng(3)
    h, w = 64, 32
    strands = (np.sin(np.arange(w) * 1.7)[None, :] * 8.0).repeat(h, axis=0) + rng.normal(0, 0.5, (h, w))
    lab = np.zeros((h, w, 3))
    lab[..., 0] = 50 + strands
    field = np.linspace(0, 1, h)[:, None].repeat(w, axis=1)
    P = _srgb_to_lab(np.array([[0.3, 0.4, 0.8]]))[0]
    S = _srgb_to_lab(np.array([[0.1, 0.15, 0.4]]))[0]
    H = _srgb_to_lab(np.array([[0.6, 0.7, 1.0]]))[0]
    out = recolor_hair_gradient(lab, np.ones((h, w)), field, P, S, H)
    assert out[:4, :, 0].mean() < out[-4:, :, 0].mean()                       # dark roots, lighter tips
    assert np.corrcoef(out[30, :, 0], lab[30, :, 0])[0, 1] > 0.99             # strand lines kept
    assert np.abs(out[-1, :, 2].mean() - P[2]) < 25                            # hue follows the palette


def test_composite_decal_only_inside_rect_and_alpha(tmp_path):
    from lumina_compiler.skin_transfer import composite_decal
    atlas = np.zeros((40, 40, 4), np.uint8)
    atlas[..., :3] = 100
    atlas[:, :20, 3] = 255                                   # left half opaque
    Image.fromarray(atlas, "RGBA").save(tmp_path / "a.png")
    Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(tmp_path / "d.png")
    composite_decal(str(tmp_path / "a.png"), str(tmp_path / "d.png"), (0.25, 0.25, 0.5, 0.5))
    out = np.asarray(Image.open(tmp_path / "a.png"))
    assert tuple(out[15, 15, :3]) == (255, 0, 0)            # inside rect, opaque
    assert tuple(out[15, 25, :3]) == (100, 100, 100)        # inside rect, transparent texel untouched
    assert tuple(out[2, 2, :3]) == (100, 100, 100)          # outside rect
    assert (out[..., 3] == atlas[..., 3]).all()


class _PainterHandler(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _PainterHandler.seen.append(body)
        im = Image.open(io.BytesIO(base64.b64decode(body["image"]))).convert("RGBA")
        out = Image.new("RGBA", im.size, (0, 200, 0, 0))       # paints green, alpha zero on purpose
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"image": base64.b64encode(buf.getvalue()).decode()}).encode())

    def log_message(self, *a):
        pass


def _serve(handler):
    srv = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_uv_paint_hook_contract_http_and_file(tmp_path):
    from lumina_compiler.uv_paint import composite_inside_alpha, request_paint
    atlas = Image.new("RGBA", (16, 8), (50, 50, 50, 0))
    atlas.paste((50, 50, 50, 255), (0, 0, 8, 8))
    srv = _serve(_PainterHandler)
    try:
        out = request_paint("http://127.0.0.1:%d/paint" % srv.server_port, atlas, "Armor Plate", "gold filigree",
                            lora="armor_lora", seed=7)
    finally:
        srv.shutdown()
    body = _PainterHandler.seen[-1]
    assert body["version"] == 1 and body["prompt"] == "gold filigree" and body["lora"] == "armor_lora"
    assert body["width"] == 16 and body["height"] == 8 and body["seed"] == 7
    mask = np.asarray(Image.open(io.BytesIO(base64.b64decode(body["mask"]))))
    assert mask[:, :8].min() == 255 and mask[:, 8:].max() == 0
    merged = np.asarray(composite_inside_alpha(atlas, out))
    assert tuple(merged[2, 2]) == (0, 200, 0, 255) and tuple(merged[2, 12]) == (50, 50, 50, 0)
    Image.new("RGBA", (16, 8), (9, 9, 9, 255)).save(tmp_path / "armor_plate.png")
    assert np.asarray(request_paint("file://" + str(tmp_path), atlas, "Armor Plate", "")).max() == 255


# ------------------------------------------------------------------------------- match-parts

def _drawing(path, hair_len_px=10, hair=(30, 30, 40)):
    """A flat 'turnaround' front view: grey background, a body column, a warm face and dark hair."""
    im = Image.new("RGB", (300, 600), (225, 225, 228))
    d = ImageDraw.Draw(im)
    d.rectangle((110, 110, 190, 560), fill=(120, 20, 25))            # body (coat)
    d.rectangle((90, 130, 210, 170), fill=(120, 20, 25))             # shoulders
    d.ellipse((115, 30, 185, 110), fill=(240, 200, 175))             # face
    d.pieslice((105, 15, 195, 95), 180, 360, fill=hair)              # hair cap
    d.rectangle((105, 55, 115, 100 + hair_len_px), fill=hair)        # side locks
    d.rectangle((185, 55, 195, 100 + hair_len_px), fill=hair)
    im.save(path)


need_library = pytest.mark.skipif(not os.path.isdir(os.path.join(LIBRARY, "bases")),
                                  reason="sample part library not built")


VROID = os.path.join(os.path.dirname(LIBRARY), "raw", "vroid", "HairSample_Male.vrm")


@need_library
@pytest.mark.skipif(not os.path.isfile(VROID), reason="needs scripts/fetch_sample_assets.py --only vroid")
def test_match_parts_offline_is_deterministic_and_drafts_a_recipe(tmp_path):
    from lumina_compiler.match_parts import match_parts
    _drawing(str(tmp_path / "ref.png"))
    r1 = match_parts(str(tmp_path / "ref.png"), LIBRARY, "hero_a", str(tmp_path / "a"), tags=["male"],
                     offline=True, log=lambda *_: None)
    match_parts(str(tmp_path / "ref.png"), LIBRARY, "hero_a", str(tmp_path / "b"), tags=["male"],
                     offline=True, log=lambda *_: None)
    assert r1["mode"] == "offline" and r1["choice"]["base_body"] == "vroid_male"
    ya = open(tmp_path / "a" / "character.yaml").read()
    assert ya == open(tmp_path / "b" / "character.yaml").read()
    rec = yaml.safe_load(ya)
    assert rec["id"] == "hero_a" and rec["hair"]["source"].endswith(r1["choice"]["hair_id"])
    assert os.path.isfile(os.path.join(tmp_path / "a", rec["base_body"]))
    assert os.path.isdir(os.path.join(tmp_path / "a", rec["hair"]["source"]))
    for f in ("match_report.json", "catalog_sheet.png", "match_debug.png"):
        assert os.path.isfile(tmp_path / "a" / f)
    # the female tag flips the base
    r3 = match_parts(str(tmp_path / "ref.png"), LIBRARY, "hero_b", str(tmp_path / "c"), tags=["female"],
                     offline=True, log=lambda *_: None)
    assert r3["choice"]["base_body"] == "vroid_female"


class _VlmHandler(BaseHTTPRequestHandler):
    reply = {}
    seen = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _VlmHandler.seen.append(body)
        msg = {"choices": [{"message": {"content": "<think>x</think>Sure: " + json.dumps(_VlmHandler.reply)}}]}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(msg).encode())

    def log_message(self, *a):
        pass


@need_library
def test_match_parts_vlm_mode_validates_ids_and_falls_back(tmp_path):
    from lumina_compiler.match_parts import match_parts
    _drawing(str(tmp_path / "ref.png"))
    _VlmHandler.reply = {"base_body": "vroid_female", "hair_id": "vita", "attachments": ["kaykit_shield_round", "nope"],
                         "weapon_archetype": None, "proportions": {"height_m": 1.62, "head_scale": 9.0},
                         "rationale": {"hair_id": "short cut"}}
    srv = _serve(_VlmHandler)
    try:
        url = "http://127.0.0.1:%d/v1" % srv.server_port
        r = match_parts(str(tmp_path / "ref.png"), LIBRARY, "hero_v", str(tmp_path / "v"), vlm_url=url,
                        vlm_model="mock-vl", log=lambda *_: None)
        _VlmHandler.reply = {"base_body": "no_such_base", "hair_id": "no_such_hair"}
        r2 = match_parts(str(tmp_path / "ref.png"), LIBRARY, "hero_w", str(tmp_path / "w"), tags=["male"],
                         vlm_url=url, vlm_model="mock-vl", log=lambda *_: None)
    finally:
        srv.shutdown()
    sent = _VlmHandler.seen[0]
    assert sent["model"] == "mock-vl" and sum(1 for c in sent["messages"][0]["content"] if c["type"] == "image_url") == 2
    c = r["choice"]
    assert r["mode"] == "vlm" and c["base_body"] == "vroid_female" and c["hair_id"] == "vita"
    assert r["origin"]["hair_id"] == "vlm"
    assert c["attachments"] == (["kaykit_shield_round"] if any(
        os.path.isdir(os.path.join(SAMPLES, "attachments", "kaykit_shield_round")) for _ in [0]) else [])
    assert c["proportions"]["height_m"] == 1.62 and c["proportions"].get("head_scale", 1.0) != 9.0
    assert r2["origin"]["base_body"] == "offline" and r2["choice"]["base_body"] == "vroid_male"
    # an unreachable VLM falls back to the offline draft
    r3 = match_parts(str(tmp_path / "ref.png"), LIBRARY, "hero_x", str(tmp_path / "x"), tags=["male"],
                     vlm_url="http://127.0.0.1:9/v1", vlm_model="m", vlm_timeout=2, log=lambda *_: None)
    assert r3["mode"] == "offline" and r3["vlm_error"]


@pytest.mark.skipif(not (os.path.isfile(os.path.join(VROID, "Sendagaya_Shino.vrm")) and
                         os.path.isfile(os.path.join(VROID, "Vita.vrm"))), reason="VRoid samples not fetched")
def test_outfit_graft_rebinds_donor_body_onto_base_skeleton():
    from lumina_compiler.part_swap import GRAFT_OUTFIT_PREFIX, graft_outfit
    src = Gltf.load(os.path.join(VROID, "Sendagaya_Shino.vrm"))
    parsed = parse_vrm(src)
    app = DocAppender(src)
    rep = graft_outfit(app, parsed, os.path.join(VROID, "Vita.vrm"), r"(?i)^body", log=lambda *_: None)
    g = app.gltf()
    assert rep["meshes"] == 1 and rep["removed_meshes"] == 1
    nodes = [n for n in g.doc["nodes"] if n.get("name", "").startswith(GRAFT_OUTFIT_PREFIX)]
    assert len(nodes) == 1
    skin = g.doc["skins"][nodes[0]["skin"]]
    hum = {int(v) for v in parsed["humanoid"].values()}
    assert set(skin["joints"]) <= hum and _bind_ok(g, skin) < 1e-4
    ys = np.concatenate([g.read_accessor(p["attributes"]["POSITION"])[:, 1]
                         for p in g.doc["meshes"][nodes[0]["mesh"]]["primitives"]])
    # the donor's clothes sit on the base body; a heeled shoe rebound onto a flat-footed base sinks a
    # few cm (known limitation of linear rebinding, measured 0.037 m for this pair)
    assert -0.05 < ys.min() < 0.05 and 1.2 < ys.max() < 1.7
