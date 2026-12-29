# SPDX-License-Identifier: MPL-2.0
"""Forge v2's deterministic stages, on synthetic fixtures (offline, no generative models):
the input fidelity contract, the canonical anime head (build, UV landmarks, expression morphs,
landmark fitting, the face-soup graft with floated bangs, the shipped template GLB), zero face
ILM creases, head-bone pinning, and the silhouette-aligned multi-view body texture projection."""
from __future__ import annotations

import os

import numpy as np
import pytest
from conftest import quiet
from PIL import Image

from lumina_compiler.forge import auto_rig, canonical_head, input_validator, landmarks, texture_project
from lumina_compiler.forge.canonical_head import EXPRESSIONS, TEXTURE_BORDER, HeadParams
from lumina_compiler.forge.input_validator import InputContractError
from lumina_compiler.forge.pipeline import _graft_head
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.inner_ink import NO_CREASE_PROFILES, feature_edges
from lumina_compiler.smooth_normals import weld_groups
from test_forge import humanoid


# ------------------------------------------------------------------------------------- fixtures

def _noisy(rgb_base, size, rng):
    """A flat-coloured patch with per-pixel noise: sharp (Laplacian variance) and wide in
    tonal range (p2..p98 contrast), like clean cel artwork rather than a flat vector fill."""
    base = np.asarray(rgb_base, dtype=np.float64).reshape(1, 1, 3)
    return np.clip(base + rng.uniform(-45, 45, size + (3,)), 0, 255).astype(np.uint8)


def _sheet(tmp_path):
    """A contract-clean character sheet: 1024x1536 RGBA, flat transparent background, a noisy
    figure with a skin-toned head in the top fifth, clear of every edge."""
    rng = np.random.default_rng(7)
    w, h = 1024, 1536
    img = np.zeros((h, w, 4), dtype=np.uint8)
    body = _noisy((55, 60, 95), (h - 160, 500), rng)                 # dark clothed body, narrow
    img[80:h - 80, 262:762, :3] = body
    img[80:h - 80, 262:762, 3] = 255
    head = _noisy((235, 195, 175), (280, 280), rng)                 # skin-toned head, top fifth
    yy, xx = np.mgrid[0:280, 0:280]
    circle = (yy - 140) ** 2 + (xx - 140) ** 2 <= 133 ** 2
    patch = img[80:360, 372:652]
    patch[circle, :3] = head[circle]
    patch[circle, 3] = 255
    path = str(tmp_path / "sheet.png")
    Image.fromarray(img).save(path)
    return path


def _portrait(tmp_path, seed=3, path=None):
    """A drawn synthetic anime portrait the landmark detector can read: flat skin ellipse, saturated
    iris eyes, dark brows and mouth, a hair cap on a flat background, all lightly noisy."""
    rng = np.random.default_rng(seed)
    img = np.full((1024, 1024, 3), (232, 232, 234), np.uint8)
    yy, xx = np.mgrid[0:1024, 0:1024]
    skin = ((xx - 512) / 205.0) ** 2 + ((yy - 500) / 265.0) ** 2 <= 1.0
    img[skin] = np.clip(np.array([235, 195, 175]) + rng.uniform(-8, 8, (int(skin.sum()), 3)), 0, 255).astype(np.uint8)
    hair = (((xx - 512) / 225.0) ** 2 + ((yy - 430) / 300.0) ** 2 <= 1.0) & (yy < 468) & ~skin
    img[hair] = np.clip(np.array([40, 45, 90]) + rng.uniform(-6, 6, (int(hair.sum()), 3)), 0, 255).astype(np.uint8)
    for cx in (420, 604):                                              # irises: saturated, bright
        e = ((xx - cx) / 34.0) ** 2 + ((yy - 470) / 17.0) ** 2 <= 1.0
        img[e] = (45, 70, 150)
        p = ((xx - cx) / 12.0) ** 2 + ((yy - 470) / 12.0) ** 2 <= 1.0
        img[p] = (20, 25, 60)
        b = (np.abs(xx - cx) < 34) & (np.abs(yy - 415) < 6)            # brows
        img[b] = (60, 50, 50)
    m = ((xx - 512) / 30.0) ** 2 + ((yy - 660) / 9.0) ** 2 <= 1.0      # mouth
    img[m] = (150, 60, 60)
    n = (np.abs(xx - 512) < 5) & (np.abs(yy - 570) < 8)                # nose hint
    img[n] = (205, 160, 140)
    path = path or str(tmp_path / "portrait.png")
    Image.fromarray(img, "RGB").save(path)
    return path


PORTRAIT_LM = {
    "size": [1024, 1024], "skin_rgb": [235.0, 195.0, 175.0], "center_x": 512.0,
    "face_top": 300.0, "chin": [512.0, 780.0],
    "eyes": {"left": {"center": [420.0, 470.0], "box": [385.0, 452.0, 455.0, 488.0]},
             "right": {"center": [604.0, 470.0], "box": [569.0, 452.0, 639.0, 488.0]}},
    "brows": {"left": [420.0, 415.0], "right": [604.0, 415.0]},
    "mouth": {"center": [512.0, 660.0], "left": 470.0, "right": 554.0},
    "nose": [512.0, 570.0], "jaw": [400.0, 624.0], "cheek": [390.0, 634.0],
    "hair_top": 120.0, "eye_distance": 184.0, "symmetry": 0.92,
}


# ------------------------------------------------------------------------------------- deliverable 1: the input contract

def test_input_contract_accepts_clean_inputs(tmp_path):
    sheet, portrait = _sheet(tmp_path), _portrait(tmp_path)
    out = input_validator.audit({"sheet": sheet, "face_input": portrait, "view_side": sheet}, has_portrait=True)
    assert out["ok"], out
    for name in ("sheet", "face_input", "view_side"):
        assert out[name]["warnings"] == [], (name, out[name]["warnings"])
    assert out["sheet"]["role"] == "sheet" and out["face_input"]["role"] == "portrait"
    fb = out["sheet"]["face_box"]
    assert fb["method"] == "skin" and min(fb["width"], fb["height"]) >= 256
    assert out["sheet"]["has_alpha"] and not out["sheet"]["figure_cropped"]


def test_input_contract_warns_on_small_sheets_and_strict_raises(tmp_path):
    rng = np.random.default_rng(11)
    small = str(tmp_path / "small.png")
    img = np.zeros((512, 512, 4), dtype=np.uint8)
    img[40:472, 150:362] = np.dstack([_noisy((60, 70, 110), (432, 212), rng),
                                      np.full((432, 212), 255, np.uint8)])
    Image.fromarray(img, "RGBA").save(small)
    out = input_validator.audit({"sheet": small}, has_portrait=False)
    assert not out["ok"] and any("px tall" in w for w in out["sheet"]["warnings"])
    with pytest.raises(InputContractError, match="strict-inputs"):
        input_validator.audit({"sheet": small}, has_portrait=False, strict=True)


def test_input_contract_warns_on_a_cropped_figure(tmp_path):
    rng = np.random.default_rng(13)
    path = str(tmp_path / "crop.png")
    img = np.zeros((1200, 800, 4), dtype=np.uint8)
    img[0:, 200:600] = np.dstack([_noisy((70, 80, 120), (1200, 400), rng),
                                  np.full((1200, 400), 255, np.uint8)])   # touches top and bottom
    Image.fromarray(img, "RGBA").save(path)
    out = input_validator.audit({"sheet": path}, has_portrait=True)
    assert out["sheet"]["figure_cropped"]
    assert any("touches" in w for w in out["sheet"]["warnings"])


# ------------------------------------------------------------------------------------- deliverable 3: the canonical head

def test_canonical_head_builds_with_uv_landmarks_in_the_texture():
    p = HeadParams()
    head = canonical_head.build(p, n_rows=64, n_cols=72)
    pos, tris = head["pos"], head["tris"]
    assert tris.min() >= 0 and tris.max() < len(pos)
    uv = canonical_head.head_uv(p, head)
    assert uv.min() >= 0.0 and uv.max() <= 1.0
    front = pos[:, 2] >= p.cz
    back = ~front
    assert np.allclose(uv[back], canonical_head.SKIN_PATCH_UV)     # the back rides the skin patch
    x0, x1, yt, yb = canonical_head.uv_frame(p)
    inside = front & (pos[:, 1] >= yb) & (pos[:, 1] <= yt) & (pos[:, 0] >= x0) & (pos[:, 0] <= x1)
    assert inside.sum() > 1000
    assert np.all(uv[inside] >= TEXTURE_BORDER - 1e-9)              # the face chart sits inside the border
    assert np.all(uv[inside] <= 1.0 - TEXTURE_BORDER + 1e-9)
    lm = canonical_head.canonical_uv_landmarks(p)
    assert set(lm) == {"eye_l", "eye_r", "brow_l", "brow_r", "nose", "mouth", "mouth_l", "mouth_r",
                       "chin", "jaw_l", "jaw_r"}
    for k, v in lm.items():
        assert 0.0 < v[0] < 1.0 and 0.0 < v[1] < 1.0, k


def test_canonical_head_morphs_are_real_expressions():
    p = HeadParams()
    pos = canonical_head.build(p, n_rows=64, n_cols=72)["pos"]
    mo = canonical_head.morphs(p, pos)
    assert set(mo) == set(EXPRESSIONS) and len(EXPRESSIONS) == 10
    for k, d in mo.items():
        assert d.shape == pos.shape and np.isfinite(d).all(), k
    x, y, z = pos[:, 0] - p.cx, pos[:, 1], pos[:, 2] - p.cz
    front = z > 0.4 * p.front
    # nothing on the back of the skull ever moves
    for k, d in mo.items():
        assert np.abs(d[z < 0.0]).max() == 0.0, k
    eye = front & (y > p.eye_y - p.eye_hh) & (y < p.eye_y + 2.0 * p.eye_hh)
    assert (mo["blink"][eye, 1] < 0).any()                        # the lids squash down onto the lid line
    brow = front & (np.abs(y - p.brow_y) < 0.006)
    assert (mo["surprised"][brow, 1] > 0).any()                   # brows raise
    assert (mo["angry"][brow, 1] < 0).any()                       # ... and lower when angry
    lower = front & (y < p.mouth_y - 0.004) & (np.abs(x) < p.jaw_hw)
    assert (mo["aa"][lower, 1] < 0).any()                         # the jaw drops on "aa"
    corner = front & (np.abs(np.abs(x) - p.mouth_hw) < 0.004) & (np.abs(y - p.mouth_y) < 0.004)
    assert (mo["happy"][corner, 1] > 0).any()                     # smile corners lift


def test_fit_params_scale_from_the_portrait_and_the_mesh():
    pos, tris = humanoid()
    j = landmarks.fit(pos, tris)
    anchors = canonical_head.world_anchors(pos, tris, np.full(len(tris), 2), j, {"chin_y": 1.445})
    assert anchors["chin_y"] == pytest.approx(1.445)
    assert anchors["hair_top_world"] == pytest.approx(float(pos[:, 1].max()), rel=1e-6)
    p = canonical_head.fit_params(PORTRAIT_LM, np.array([0.0, 1.445, 0.0]), anchors["hair_top_world"],
                                  0.0, 0.12, 1.38)
    assert p.chin_y == pytest.approx(1.445)
    assert p.neck_y == pytest.approx(1.38)
    assert 1.50 < p.eye_y < 1.58                                  # eyes between mouth and crown
    assert p.crown_y < anchors["hair_top_world"]                  # the crown stays under the hair
    assert p.cheek_hw > 0.03 and p.eye_dx > 0.02
    # the chin-to-hair span of the portrait and of the mesh agree by construction
    span_px = PORTRAIT_LM["chin"][1] - PORTRAIT_LM["hair_top"]
    s = (anchors["hair_top_world"] - 1.445) / span_px
    assert (p.eye_y - p.chin_y) == pytest.approx((PORTRAIT_LM["chin"][1] - 470.0) * s, rel=1e-6)


def test_graft_replaces_the_face_soup_and_floats_the_bangs(tmp_path):
    pos, tris = humanoid()
    j = landmarks.fit(pos, tris)
    cen = pos[tris].mean(axis=1)
    labels = np.full(len(tris), 2, dtype=np.int64)                       # body
    face = (cen[:, 1] > 1.44) & (cen[:, 2] > 0.0) & (cen[:, 1] <= 1.52)
    labels[face] = canonical_head.FACE_LABEL
    bangs = (cen[:, 1] > 1.52) & (cen[:, 2] > 0.0)
    labels[bangs] = canonical_head.HAIR_LABEL
    assert face.any() and bangs.any()
    uv = np.stack([(pos[:, 0] + 1) / 2, 1 - pos[:, 1] / 1.65], axis=1)
    portrait = _portrait(tmp_path)
    albedo = np.full((64, 64, 3), 200, np.uint8)

    class _Mesh:
        pass

    mesh = _Mesh()
    mesh.pos, mesh.uv, mesh.tris = pos, uv, tris
    out = tmp_path / "rig"
    out.mkdir()
    rep = _graft_head(mesh, {"labels": labels, "chin_y": 1.445}, j, portrait, albedo, str(out), 4.0, quiet)
    r = rep["report"]
    assert r["expressions"] == EXPRESSIONS
    assert r["face_triangles_removed"] == int(face.sum())
    assert r["head_vertices"] == len(rep["pos"]) - len(pos)
    assert r["bangs_offset_mm"] == 4.0 and r["neck_skin_matched"]
    # the face soup is gone, the canonical head is in, hair and body kept
    assert int((rep["labels"] == canonical_head.FACE_LABEL).sum()) == r["head_triangles"]
    kept = (labels != canonical_head.FACE_LABEL).sum()
    assert len(rep["tris"]) == kept + r["head_triangles"]
    # every morph rides the head vertices only (the head is the appended block at the end)
    off, end = rep["head_vertex"]
    assert end == len(rep["pos"])
    for k in EXPRESSIONS:
        assert np.abs(rep["morphs"][k][:off]).max() == 0.0
    # the bangs floated at most +4 mm along +Z, only on hair; the cheek/eye carve may only pull
    # intruding hair *back* (toward / behind the canonical surface), never further out. The exact
    # +4 mm interior invariant lives in test_offset_bangs_floats_a_dense_bangs_shell_exactly.
    dz = rep["pos"][: len(pos), 2] - pos[:, 2]                   # the head block is appended after
    body_v = np.unique(tris[labels == 2].reshape(-1))
    assert np.abs(dz[body_v]).max() == 0.0                       # body never moves
    hair_v = np.unique(tris[bangs].reshape(-1))
    moved = hair_v[dz[hair_v] > 1e-9]
    assert len(moved) >= 3                                       # the boxy fixture has few bang verts
    assert dz[moved].max() <= 0.004 + 1e-9
    inner = moved[dz[moved] > 1e-3]                              # zone interior, not the edge fade
    assert len(inner) >= 3
    assert dz[inner].min() >= 0.0035                             # full float, minus the shallow carve pull
    assert dz[hair_v].min() >= -0.04                             # cheek-window tuck may run deep on the boxy fixture
    # the face texture is a 1024px portrait projection with skin borders
    ft = np.asarray(rep["face_tex"])
    assert ft.shape == (1024, 1024, 3) and ft.dtype == np.uint8
    border = int(TEXTURE_BORDER * 1024 // 2)
    mid = int(0.55 * 1024)                       # safely below the brow tone ramp
    # clean skin borders: flat fill, no texture bleed. The top border carries the portrait's
    # forehead tone, the bottom the neck-matched seam tone; the sides only matter at the seam,
    # so they are checked flat below the brow ramp where the fill meets the neck.
    assert np.all(ft[:border] == ft[0, 0])
    assert np.all(ft[-border:] == ft[-border, 0])
    assert np.all(ft[mid:border, :border] == ft[mid, 0])
    assert np.all(ft[mid:border, -border:] == ft[mid, -1])


def test_face_texture_warps_the_portrait_onto_the_canonical_layout(tmp_path):
    from lumina_compiler.forge import face_landmarks
    p = HeadParams()
    img = np.asarray(Image.open(_portrait(tmp_path)))
    lm = face_landmarks.detect(img)                                  # the drawn portrait must be readable
    assert lm["eyes"]["left"]["center"][1] < lm["chin"][1]
    ftx, frep = canonical_head.face_texture(img, lm, p, size=1024)
    assert ftx.shape == (1024, 1024, 3) and ftx.dtype == np.uint8
    assert frep["landmark_residual_px"] < 60.0
    assert frep["face_texels"] > 100_000 and frep["bangs_removed_texels"] >= 0
    # outside the face polygon the texture is pure skin fill (the portrait's chin tone)
    skin = np.asarray(lm["skin_rgb"])
    corner = ftx[:40, :40].reshape(-1, 3)
    assert np.abs(corner - skin).max() <= 1.0


def test_offset_bangs_floats_a_dense_bangs_shell_exactly():
    """A dense grid on the canonical head's bangs zone: every interior vertex shifts exactly
    +4 mm along +Z, and the shell fades to zero outside the zone."""
    from lumina_compiler.forge.canonical_head import front_depth
    p = HeadParams()
    xs, ys = np.meshgrid(np.linspace(-0.04, 0.04, 9), np.linspace(p.eye_y + 0.005, p.crown_y - 0.01, 9))
    zs = front_depth(p, ys.ravel(), xs.ravel())
    pos = np.stack([xs.ravel(), ys.ravel(), zs + p.cz], axis=1)
    n = 9
    tris = []
    for r in range(n - 1):
        for c in range(n - 1):
            a, b = r * n + c, r * n + c + 1
            tris += [[a, a + n, b], [b, a + n, b + n]]
    tris = np.array(tris, dtype=np.int64)
    labels = np.full(len(tris), canonical_head.HAIR_LABEL)
    new = canonical_head.offset_bangs(pos, tris, labels, p, mm=4.0)
    dz = new[:, 2] - pos[:, 2]
    assert np.allclose(dz, 0.004, atol=1e-9)                     # every bang vertex: the full shift
    assert np.allclose(new[:, :2], pos[:, :2])                   # only depth moves
    # outside the zone (wide side hair) nothing moves
    far = np.stack([np.full(6, 0.12), np.linspace(1.5, 1.6, 6), np.full(6, 0.05)], axis=1)
    far_tris = np.array([[0, 1, 2], [3, 4, 5]])
    far_lab = np.full(2, canonical_head.HAIR_LABEL)
    far_new = canonical_head.offset_bangs(far, far_tris, far_lab, p, mm=4.0)
    assert np.allclose(far_new[:, 2], far[:, 2])


def test_carve_pushes_cheek_intruders_behind_the_surface():
    """Hunyuan3D cheek/sideburn vertices in front of the canonical cheek are pushed behind its
    surface (inside the closed head, where the smooth cheek covers them); side hair outside the
    silhouette never moves and nothing is culled (holes would expose the shell interior)."""
    p = HeadParams()
    x0, y0 = 0.03, p.eye_y - 0.02
    surf = float(canonical_head.canonical_surface_z(p, np.array([x0]), np.array([y0]))[0])
    pos = np.array([[x0, y0, surf + 0.020], [x0 + 0.01, y0, surf + 0.020], [x0, y0 - 0.01, surf + 0.020],
                    [0.12, y0, 0.05], [0.13, y0, 0.05], [0.12, y0 - 0.01, 0.05]])
    tris = np.array([[0, 1, 2], [3, 4, 5]])
    labels = np.full(2, canonical_head.HAIR_LABEL, dtype=np.int64)
    new, keep, stats = canonical_head.carve_intruders(pos, tris, labels, p)
    assert stats["intruders_pushed"] == 3 and keep.all()          # push-only: no culled triangles
    surf_new = canonical_head.canonical_surface_z(p, new[:, 0], new[:, 1])
    assert new[0, 2] < surf_new[0]                                # behind the canonical cheek surface
    assert np.allclose(new[:3, :2], pos[:3, :2])                  # only depth moves
    assert np.allclose(new[3:], pos[3:])                          # outside the silhouette: untouched


def test_carve_tucks_skin_coloured_neck_shell_behind_the_collar():
    """The fused under-chin / neck skin shell stands in front of the armour collar's front face;
    skin-coloured body vertices in the neck band tuck to just behind the measured collar front,
    while armour-blue body vertices in the same band never move."""
    p = HeadParams()
    p.collar_z, p.collar_margin = 0.0822, 0.006
    skin_px = np.array([[[245, 205, 170], [90, 105, 130]]], dtype=np.uint8)   # 2x1: skin | armour
    uv = np.array([[0.0, 0.5]] * 3 + [[0.9, 0.5]] * 3)          # per vertex: 3 skin, 3 armour
    pos = np.array([[0.0, p.neck_y + 0.05, 0.10], [0.0, p.neck_y + 0.05, 0.10], [0.0, p.neck_y + 0.05, 0.10],
                    [0.02, p.neck_y + 0.05, 0.10], [0.02, p.neck_y + 0.05, 0.10], [0.02, p.neck_y + 0.05, 0.10]])
    tris = np.array([[0, 1, 2], [3, 4, 5]])
    labels = np.full(2, canonical_head.BODY_LABEL, dtype=np.int64)
    new, keep, stats = canonical_head.carve_intruders(pos, tris, labels, p, albedo=skin_px, uv=uv)
    assert keep.all() and stats["body_skin_pushed"] == 3
    tgt = p.collar_z - p.collar_margin - 0.002
    assert np.all(new[:3, 2] <= tgt + 1e-9)                       # skin tucked inside the collar tube
    assert np.allclose(new[3:, 2], 0.10)                          # armour blue stays proud


def test_neck_base_recesses_inside_a_measured_collar():
    """The canonical neck stub is clamped strictly behind the measured collar front and narrowed,
    so pale neck skin never clips through the front of a high collar; the chin keeps its drawn
    depth. `collar_front_z` reads the forward-most body geometry of the neck band."""
    p = HeadParams()
    p.cz = 0.12 - p.front
    p.collar_z = p.cz + p.front * 0.85
    ys, f = canonical_head._profiles(p)
    assert p.cz + float(f["df"](np.array([p.neck_y]))) <= p.collar_z - p.collar_margin + 1e-9
    assert float(f["df"](np.array([p.chin_y]))) > p.collar_z - p.cz - p.collar_margin
    assert float(f["wf"](np.array([p.neck_y]))) < p.neck_r        # narrower than the un-recessed stub
    # measurement: a collar front standing proud of the body's own neck skin inside the band
    pos = np.array([[0.0, 1.40, 0.10], [0.02, 1.41, 0.10], [-0.02, 1.41, 0.10],
                    [0.0, 1.40, 0.06], [0.02, 1.41, 0.06], [-0.02, 1.41, 0.06],
                    [0.0, 1.37, 0.10], [0.0, 1.37, -0.10],
                    [0.02, 1.39, 0.10], [-0.02, 1.39, 0.10], [0.0, 1.43, 0.10]])
    tris = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 0], [7, 6, 2], [0, 2, 4], [3, 5, 1],
                     [8, 9, 10], [6, 8, 10], [10, 8, 0], [9, 10, 1]])
    labels = np.full(10, canonical_head.BODY_LABEL, dtype=np.int64)
    got = canonical_head.collar_front_z(pos, tris, labels, 0.0, 1.38, 1.445, 0.034)
    assert got is not None and got >= 0.09                       # the collar front, not the neck skin
    assert canonical_head.collar_front_z(pos, tris, np.zeros(10, dtype=np.int64),
                                         0.0, 1.38, 1.445, 0.034) is None


def test_chin_skin_and_neck_tone_matching():
    rng = np.random.default_rng(9)
    img = _noisy((235, 195, 175), (1024, 1024), rng)
    skin = canonical_head.chin_skin(img, PORTRAIT_LM)
    assert skin.shape == (3,) and skin[0] > skin[2]                   # warm skin tone
    neck = np.array([180.0, 150.0, 135.0])
    matched = canonical_head.match_neck_tone(skin, neck)
    assert np.allclose(matched, 0.5 * skin + 0.5 * neck)
    atlas = np.full((32, 32, 3), 120, np.uint8)
    pos = np.array([[0.0, 1.40, 0.05], [0.02, 1.41, 0.05], [-0.02, 1.41, 0.05],
                    [0.0, 1.40, -0.05], [0.02, 1.41, -0.05], [-0.02, 1.41, -0.05],
                    [0.0, 1.37, 0.05], [0.0, 1.37, -0.05]])
    tris = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 0], [7, 6, 2], [0, 2, 4], [3, 5, 1]])
    uv = np.zeros((8, 2))
    labels = np.full(6, 2)
    neck_rgb = canonical_head.atlas_neck_colour(atlas, uv, pos, tris, labels, 1.38, 1.445)
    assert neck_rgb is not None and np.allclose(neck_rgb, 120.0)
    assert canonical_head.atlas_neck_colour(atlas, uv, pos, tris, np.zeros(6), 1.38, 1.445) is None


def test_template_glb_ships_every_expression_morph(tmp_path):
    path = canonical_head.write_template(str(tmp_path / "head.glb"))
    g = Gltf.load(path)
    mesh = g.doc["meshes"][0]
    assert mesh["extras"]["targetNames"] == EXPRESSIONS
    prim = mesh["primitives"][0]
    assert len(prim["targets"]) == len(EXPRESSIONS)
    pos = g.read_accessor(prim["attributes"]["POSITION"])
    assert pos.shape[1] == 3 and len(pos) > 5000                      # a smooth, dense head
    for t in prim["targets"]:
        d = g.read_accessor(t["POSITION"])
        assert d.shape == pos.shape and np.abs(d).max() > 0.0
    assert os.path.isfile(canonical_head.template_path())              # the shipped asset exists


# ------------------------------------------------------------------------------------- deliverable 4: zero face creases

def test_face_profile_inks_zero_mesh_edges():
    assert NO_CREASE_PROFILES == ("face",)
    # two quads sharing the x axis at 90 degrees: a crease along the hinge, hems on the open border
    pos = np.array([[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1],
                    [0, 0, 0], [1, 0, 0], [1, -1, -1], [0, -1, -1]], dtype=float)
    tris = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7]])
    groups, _ = weld_groups(pos)
    mats = np.array([0, 0, 1, 1])
    plain = feature_edges(pos, tris, groups, mats)
    assert plain["crease"].any() and plain["hem"].any() and plain["seam"].any()
    nc = feature_edges(pos, tris, groups, mats, no_crease=np.ones(len(tris), dtype=bool))
    assert not nc["crease"].any() and not nc["hem"].any() and not nc["seam"].any()
    # per-face no_crease: only the flagged faces' occurrences lose their inked edges
    half = np.array([True, True, False, False])
    part = feature_edges(pos, tris, groups, mats, no_crease=half)
    flagged = np.isin(plain["face"], np.nonzero(half)[0])
    assert flagged.any() and (~flagged).any()
    assert not part["crease"][flagged].any() and not part["hem"][flagged].any()
    assert not part["seam"][flagged].any()
    assert part["crease"][~flagged].any() and part["hem"][~flagged].any()


def test_pin_head_rides_the_head_bone():
    pos, tris = humanoid()
    j = landmarks.fit(pos, tris)
    jidx, wts = auto_rig.solve_weights(pos, tris, j, iterations=6)
    sel = np.nonzero(pos[:, 1] > 1.44)[0]
    assert len(sel) > 50
    rep = auto_rig.pin_head(sel, pos, j, jidx, wts, blend=0.03)
    assert rep["pinned_vertices"] == len(sel)
    head_i, neck_i = auto_rig.BONES.index("head"), auto_rig.BONES.index("neck")
    # the sparse (V,k) influence sets were rewritten as head + neck only
    assert (jidx[sel, 0] == head_i).all() and (jidx[sel, 1] == neck_i).all()
    assert (jidx[sel, 2:] == head_i).all()                            # spare slots stay on the head bone
    above = pos[sel, 1] >= j["neck"][1] + 0.03
    assert np.allclose(wts[sel, 0][above], 1.0)                       # slot 0: head bone, full weight
    assert np.allclose(wts[sel, 1][above], 0.0)                       # slot 1: neck bone, no weight
    assert (wts[sel, 2:] == 0.0).all()                                # spare slots carry nothing
    assert np.allclose(wts[sel].sum(axis=1), 1.0)                     # weights still normalise
    other = np.setdiff1d(np.arange(len(pos)), sel)
    assert (wts[other] > 0).any()                                     # the rest of the body untouched


# ------------------------------------------------------------------------------------- deliverable 4: 2K multi-view projection

def _sheet_from_mesh(pos, tris, axis, depth, s=250.0, cx=256.0, bottom=440.0, shape=(512, 512), seed=17):
    """Rasterise the mesh's own silhouette in a view frame into an RGBA 'sheet': the perfect
    registration case (IoU 1.0) with coloured, noisy texels to project."""
    rng = np.random.default_rng(seed)
    view = texture_project.View("v", np.zeros(shape + (3,), np.uint8), np.zeros(shape, np.uint8),
                                s, cx, bottom, np.asarray(axis, float), np.asarray(depth, float))
    sil = texture_project.view_silhouette(pos, tris, view, shape)
    rgb = _noisy((190, 90, 70), shape, rng)
    out = np.zeros(shape + (4,), np.uint8)
    out[..., :3] = rgb
    out[..., 3] = np.where(sil, 255, 0).astype(np.uint8)
    return out


def _cyl_uv(pos):
    """A non-degenerate UV chart from every view: u wraps x+z (so side faces are not a constant-u
    line like a pure planar x projection would be), v is height."""
    return np.stack([0.5 + (pos[:, 0] + 0.6 * pos[:, 2]) / 2.6, 1.0 - pos[:, 1] / 1.65], axis=1)


def test_texture_project_registers_and_projects_all_views(tmp_path):
    pos, tris = humanoid()
    uv = _cyl_uv(pos)
    front = _sheet_from_mesh(pos, tris, (1, 0, 0), (0, 0, 1), seed=21)
    side = _sheet_from_mesh(pos, tris, (0, 0, -1), (1, 0, 0), seed=22)
    back = _sheet_from_mesh(pos, tris, (-1, 0, 0), (0, 0, -1), seed=23)
    f = str(tmp_path / "front.png"), Image.fromarray(front); f[1].save(f[0])
    s = str(tmp_path / "side.png"); Image.fromarray(side).save(s)
    b = str(tmp_path / "back.png"); Image.fromarray(back).save(b)
    atlas = np.full((64, 64, 3), 128, np.uint8)
    out, rep = texture_project.project_body(pos, tris, uv, atlas, front_png=f[0], side_png=s, back_png=b,
                                            size=256, min_iou=0.94, log=quiet)
    # registration beats the v1 0.8256: an exact sheet registers essentially perfectly
    assert rep["registration_iou"] > 0.94
    assert rep["aligned_iou"] > 0.94                             # the row warp keeps it there
    assert rep["back_iou"] > 0.94
    assert rep["depth_refinement"]["applied"] and rep["depth_refinement"]["side_iou"] > 0.94
    pulls = (rep["depth_refinement"]["edge_pull_min_m"], rep["depth_refinement"]["edge_pull_max_m"])
    assert max(abs(pulls[0]), abs(pulls[1])) < 0.02                        # exact sheets: no depth correction needed
    assert rep["width_refinement"]["applied"]                              # front/back width constraint runs
    assert set(rep["texels_written"]) == {"front", "back", "side"}
    assert rep["texels_written"]["front"] > 500 and rep["texels_written"]["back"] > 500
    assert rep["texels_written"]["side"] > 200                        # the boxy fixture has few side faces
    assert out.shape == (256, 256, 3) and out.dtype == np.uint8
    # the sheet's warm colour bled over the neutral atlas where the body faces the views
    warm = out[..., 0].astype(int) - out[..., 2].astype(int) > 20     # sheet texels are red-dominant
    assert warm.sum() > 500 and out[..., 0][warm].mean() > 160.0


def test_refine_depth_pulls_a_puffed_mesh_toward_the_drawn_profile():
    pos, tris = humanoid()
    # fatten the mesh's depth (the single-view jaw/shoulder puffiness) and keep the drawn side sheet
    puffed = pos.copy()
    puffed[:, 2] *= 1.15
    sheet = _sheet_from_mesh(pos, tris, (0, 0, -1), (1, 0, 0), seed=24)
    rgb, alpha = sheet[..., :3], sheet[..., 3]
    new, rep, view = texture_project.refine_depth(puffed, tris, (rgb, alpha), log=quiet)
    assert rep["applied"]
    assert rep["global_scale"] < 0.95                               # the uniform puff is spotted and squeezed
    assert -0.045 <= rep["edge_pull_min_m"]                         # within the pinch clamp ...
    assert rep["edge_pull_max_m"] <= 0.045                          # ... on both signed sides
    assert np.abs(new[:, 2]).max() < np.abs(puffed[:, 2]).max()
    assert view.axis[2] != 0.0 and view.depth[0] != 0.0                # horizontal = depth axis, camera on the side
    # convergence: the refined mesh now registers cleanly against the same drawn sheet
    _again, rep2, _v2 = texture_project.refine_depth(new, tris, (rgb, alpha), log=quiet)
    assert rep2["side_iou"] > 0.93
    assert 0.95 < rep2["global_scale"] < 1.05                        # converged: no further squeeze needed
    pulls2 = (rep2["edge_pull_min_m"], rep2["edge_pull_max_m"])
    assert max(abs(pulls2[0]), abs(pulls2[1])) < 0.01                    # converged to the drawn edges