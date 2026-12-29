# SPDX-License-Identifier: MPL-2.0
"""Hair from drawings: masks, fitting, the scalp, spring chains and the separate hair slot."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from lumina_compiler import drawn_hair as dh
from lumina_compiler import schemas
from lumina_compiler.attachment_compiler import compile_attachment
from lumina_compiler.gltf_io import Gltf

ROOT = Path(__file__).resolve().parents[1]
CAM = {"size": 0.45, "cy": 1.45, "cz": 0.0, "chin": 1.38}


def ball(centre, r, n=24):
    """A closed sphere as (V, F), faces outward."""
    t, p = np.meshgrid(np.linspace(0, np.pi, n), np.linspace(0, 2 * np.pi, 2 * n, endpoint=False), indexing="ij")
    V = np.c_[(np.sin(t) * np.sin(p)).ravel(), np.cos(t).ravel(), (np.sin(t) * np.cos(p)).ravel()] * r + centre
    F = []
    for i in range(n - 1):
        for j in range(2 * n):
            a, b = i * 2 * n + j, i * 2 * n + (j + 1) % (2 * n)
            F += [[a, a + 2 * n, b], [b, a + 2 * n, b + 2 * n]]
    return V, np.array(F)


def picture(hair, skin=(236, 190, 155), long=False):
    guide = Image.new("RGB", (1024, 1024), (238, 238, 238))
    d = ImageDraw.Draw(guide)
    d.ellipse((380, 250, 640, 580), fill=skin)
    d.rectangle((450, 560, 570, 760), fill=skin)
    d.rectangle((150, 740, 870, 1023), fill=skin)
    art = guide.copy()
    d = ImageDraw.Draw(art)
    d.pieslice((360, 225, 660, 600), 180, 360, fill=hair)
    if long:                                                  # locks lying over the shoulders
        d.rectangle((360, 410, 430, 900), fill=hair)
        d.rectangle((590, 410, 660, 900), fill=hair)
    return np.asarray(art), np.asarray(guide)


@pytest.mark.parametrize("hair", [(24, 22, 26), (228, 110, 30), (240, 225, 150), (120, 70, 40), (150, 160, 220)])
@pytest.mark.parametrize("long", [False, True])
def test_masks_for_dark_bright_and_long_hair(hair, long):
    art, guide = picture(hair, long=long)
    got = dh.cut(art, guide)
    truth = (np.abs(art.astype(int) - hair).max(-1) < 3)
    overlap = (got["hair"] & truth).sum() / (got["hair"] | truth).sum()
    assert overlap > 0.93, overlap
    assert got["drift"] < 0.02
    assert not (got["hair"] & got["skin"]).any()


def test_a_bust_is_placed_by_its_outline():
    V, F = ball([0, 1.45, 0], 0.12, 90)
    V = V * [0.8, 1, 0.9]
    picked = {}
    for view, yaw in dh.VIEWS.items():
        rgb, on = dh.shaded([{"pos": V, "tri": F, "uv": np.zeros((len(V), 2)), "mat": "x", "rgb": (90, 60, 30)}], CAM, yaw, dh.RES)
        picked[view] = {"figure": on, "hair": on, "skin": ~on & on, "img": rgb}
    moved = (V - V.mean(0)) * 7.0                             # a sculptor returns its own size and position
    miss, back = dh.place(moved, picked, CAM, "front")
    assert miss < 0.04
    assert np.abs(back.mean(0) - V.mean(0)).max() < 0.012


def views_of(parts):
    """What each view's drawing would show of (V, F, is_hair) parts."""
    out = {}
    for view, yaw in dh.VIEWS.items():
        prims = [{"pos": V, "tri": F, "uv": np.zeros((len(V), 2))} for V, F, _ in parts]
        half = CAM["size"] / 2
        _, pid, _ = dh.fp.raster([dict(p, pos=dh.toward(p["pos"], CAM, yaw)) for p in prims], (-half, CAM["cy"] - half, 2 * half), dh.RES)
        hair = np.isin(pid, [i for i, p in enumerate(parts) if p[2]])
        out[view] = {"hair": hair, "skin": (pid >= 0) & ~hair, "figure": pid >= 0}
    return out


class Bald:
    """Just enough of a character: one bald head."""
    def __init__(self, V, F):
        self.prims = [{"mat": "Head_Face_00_SKIN", "pos": V, "tri": F}]


def test_a_lock_the_other_drawings_put_elsewhere_is_kept_whole():
    """The side drawings disagree about loose locks; voting among all of them shredded good hair."""
    head, hf = ball([0, 1.45, 0], 0.08)
    lock, lf = ball([0.12, 1.43, 0.02], 0.025)
    picked = views_of([(head, hf, False), (lock, lf, True)])
    for view in ("left", "right", "left34"):
        picked[view] = dict(picked[view], hair=np.zeros((dh.RES, dh.RES), bool), skin=picked[view]["figure"])
    got = dh.split_hair(np.r_[head, lock], np.r_[hf, lf + len(head)], picked, CAM, "front", Bald(head, hf))
    assert got[len(hf):].all()
    assert got[: len(hf)].mean() < 0.02


def test_a_lock_inside_the_coat_goes_over_it_in_one_piece():
    coat, cf = ball([0, 1.28, 0], 0.09, 40)
    lock, lf = ball([0, 1.29, 0.075], 0.012, 12)              # sunk into the front
    out = dh.drape(lock, np.arange(len(lock)), [(coat, cf)], CAM)
    assert (np.linalg.norm(out - [0, 1.28, 0], axis=1) > 0.089).all()
    assert np.allclose(out[:, :2], lock[:, :2])
    assert np.ptp(out[:, 2]) > 0.7 * np.ptp(lock[:, 2])       # not squashed flat
    above = lock + [0, 0.3, 0]
    assert np.allclose(dh.drape(above, np.arange(len(lock)), [(coat, cf)], CAM), above)


def test_hidden_surfaces_get_no_vote():
    """A lock drawn in front of a cheek says nothing about the cheek: that view's vote does not count there."""
    cheek, cf = ball([0, 1.45, 0], 0.08)
    lock, lf = ball([0.13, 1.45, 0], 0.04)
    picked = {}
    for view, yaw in dh.VIEWS.items():
        _, on = dh.shaded([{"pos": lock, "tri": lf, "uv": np.zeros((len(lock), 2)), "mat": "x"}], CAM, yaw, dh.RES)
        picked[view] = {"hair": on}
    share, weight = dh.hair_share(np.r_[cheek, lock], np.r_[cf, lf + len(cheek)], np.r_[dh.vertex_normals(cheek, cf), dh.vertex_normals(lock, lf)], picked, CAM)
    side = np.argmax(cheek[:, 0])
    assert weight[side].max() < 0.02                          # unseen: carve() decides by its distance to the head
    front = np.argmax(cheek[:, 2])
    assert share[front] < 0.05 and share[len(cheek):].mean() > 0.7


def test_hair_never_covers_a_drawn_face():
    patch, pf = ball([0, 1.47, 0.10], 0.02, 40)               # in front of the face
    lock, lf = ball([0, 1.33, 0.10], 0.02, 40)                # below the chin, over the collar
    skin = np.ones((dh.RES, dh.RES), bool)
    picked = {v: {"skin": skin if v == "front" else ~skin} for v in dh.VIEWS}
    bad = dh.over_skin(np.r_[patch, lock], np.r_[pf, lf + len(patch)], [], picked, CAM)
    assert bad[: len(pf)].sum() > 0.3 * len(pf) and not bad[len(pf):].any()


def test_inner_surfaces_are_dropped():
    outer, of = ball([0, 1.45, 0], 0.10, 40)
    inner, nf = ball([0, 1.45, 0], 0.06, 40)
    keep = dh.seen_faces(np.r_[outer, inner], np.r_[of, nf + len(outer)], [])
    assert keep[: len(of)].mean() > 0.97 and keep[len(of):].sum() == 0


def test_long_hair_hangs_on_spring_chains_and_short_hair_does_not(tmp_path):
    V, F = ball([0, 1.45, 0], 0.11)
    assert dh.chains_for(V[V[:, 1] > CAM["chin"]], CAM, np.zeros(3)) is None
    V = V.copy()
    V[:, 1] = np.where(V[:, 1] < 1.45, 1.45 - (1.45 - V[:, 1]) * 3, V[:, 1])
    img = np.full((dh.RES, dh.RES, 3), (200, 90, 30), np.uint8)
    on = np.ones((dh.RES, dh.RES), bool)
    paint = {v: {"ok": on, "img": img, "miss": 0.0} for v in dh.PAINT}
    origin = np.array([0, 1.4, 0])
    made = dh.write_hair(tmp_path / "hair.glb", {"V": V, "F": F}, paint, CAM, origin)
    assert len(made["chains"]) >= 6
    compile_attachment(str(tmp_path / "hair.glb"), slot="hair", bone="head", spring_chains=made["chains"], painted=True,
                       profile_overrides={"hair": "hair"}, out_dir=str(tmp_path / "b"), log=lambda *_: None)
    g = Gltf.load(str(tmp_path / "b/attachment.glb"))
    p = g.doc["meshes"][0]["primitives"][0]["attributes"]
    weights = g.read_accessor(p["WEIGHTS_0"])
    assert np.allclose(weights.sum(1), 1, atol=1e-4)
    top = g.read_accessor(p["POSITION"])[:, 1] > 1.5 - origin[1]
    assert (g.read_accessor(p["JOINTS_0"])[top][:, 0] == 0).all() and (weights[top][:, 0] == 1).all()
    names = {n.get("name") for n in g.doc["nodes"]}
    assert all(j in names for c in made["chains"] for j in c["joints"])
    # painted hair gets no baked ink over its drawn lines
    entry = json.loads((tmp_path / "b/attachment_bundle.json").read_text())
    ilm = np.asarray(Image.open(tmp_path / "b" / entry["materials"][0]["ilm_texture"]))
    assert ilm[..., 0].max() == 0 and entry["slot"] == "hair"


def test_hair_has_its_own_slot_beside_a_hat():
    assert schemas.ATTACHMENT_SLOT_DEFAULT_BONE["hair"] == "head"
    gd = (ROOT / "project/addons/lumina/core/lumina_types.gd").read_text()
    for slot in schemas.ATTACHMENT_SLOTS:
        assert '"%s"' % slot in gd, slot


def test_missing_config_explains_itself(monkeypatch):
    monkeypatch.delenv("LUMINA_GENERATORS", raising=False)
    with pytest.raises(schemas.ManifestError, match="generators file"):
        dh.load_config(None)


def test_hair_down_the_back_follows_its_drawing_over_the_clothes():
    cam = {"size": 0.66, "cy": 1.26, "cz": 0.0, "chin": 1.23}
    px = lambda y: int((0.5 - (y - cam["cy"]) / cam["size"]) * dh.RES)
    mask = np.zeros((dh.RES, dh.RES), bool)
    c, w = dh.RES // 2, int(0.09 / cam["size"] * dh.RES)
    mask[px(1.45):px(1.10), c - w:c + w] = True
    mask[px(1.10):px(1.04), c - w // 3:c + w // 3] = True      # one loose tip
    img = np.full((dh.RES, dh.RES, 3), 200, np.uint8)
    def sheet(z, y0, y1, wide):
        x, y = np.meshgrid(np.linspace(-wide, wide, 30), np.linspace(y1, y0, 60))
        i = np.arange(x.size).reshape(x.shape)
        a, b, d, e = (q.ravel() for q in (i[:-1, :-1], i[1:, :-1], i[:-1, 1:], i[1:, 1:]))
        return np.c_[x.ravel(), y.ravel(), np.full(x.size, z)], np.r_[np.c_[a, d, b], np.c_[d, e, b]]
    V, K = sheet(-0.08, 1.17, 1.45, 0.09)                      # the stump ends at the shoulders
    hood = sheet(-0.12, 0.8, 1.21, 0.2)                        # and the hood stands out further than the hair
    P, F = dh.fall(V, K, {"back": {"hair": mask, "img": img}}, cam, [hood])
    new = P[np.unique(F[(F >= len(V)).all(1)])]
    assert new[:, 1].min() == pytest.approx(1.04, abs=0.008)
    assert np.abs(new[new[:, 1] < 1.09, 0]).max() < 0.036
    assert (new[new[:, 1] < 1.18, 2] < -0.12).all()            # outside the hood, everywhere
    old = V[np.unique(F[(F < len(V)).all(1)])]
    assert old[:, 1].min() > 1.23                              # the stump is gone
    f = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])[(F >= len(V)).all(1)]
    assert (f[:, 2] < 0).sum() > 0.4 * len(f)


def test_a_second_cheek_is_not_hair():
    from lumina_compiler import drawn_hair as dh
    RES, cam = dh.RES, {"size": 0.6, "cy": 0.0, "cz": 0.0, "chin": -0.12}
    y, z = [g.ravel() for g in np.meshgrid(np.linspace(-0.1, 0.1, 21), np.linspace(-0.1, 0.1, 21))]
    V = np.c_[np.full(len(y), 0.1), y, z]                     # a wall on the wearer's left, seen by the side drawings only
    a = np.array([i * 21 + j for i in range(20) for j in range(20)])
    F = np.concatenate([np.c_[a, a + 1, a + 21], np.c_[a + 1, a + 22, a + 21]])
    side = next(v for v, yaw in dh.VIEWS.items() if dh.turn(np.array([[1.0, 0, 0]]), yaw)[0, 2] > 0.9)
    n = np.cross(V[F[0, 1]] - V[F[0, 0]], V[F[0, 2]] - V[F[0, 0]])
    F = F if n[0] > 0 else F[:, ::-1]
    q = dh.pixels(V, cam, dh.VIEWS[side])
    half = float(np.median(q[:, 0]))
    skin = np.zeros((RES, RES), bool)
    skin[:, :int(half)] = True
    picked = {side: {"skin": skin, "hair": ~skin}}
    made, gone = dh.without_face({"V": V, "F": F, "hair_faces": len(F)}, picked, cam)
    assert 0.35 * len(F) < gone < 0.55 * len(F) and made["hair_faces"] == len(F) - gone
    assert (dh.pixels(V[made["F"]].mean(1), cam, dh.VIEWS[side])[:, 0] > half - 20).all()


def test_an_eye_hanging_from_the_fringe_is_not_hair_and_a_lock_across_it_is():
    from lumina_compiler import drawn_hair as dh
    y, x = np.mgrid[0:400, 0:400]
    eye = np.hypot(x - 200, y - 200) < 40
    guide = np.full((400, 400, 3), (230, 190, 150), np.uint8)
    guide[eye] = (30, 60, 50)
    img = guide.copy()
    fringe, lock = y < 165, (np.abs(x - 215) < 9) & (y < 230)
    img[fringe | lock] = (190, 175, 150)
    c = {"img": img, "hair": fringe | lock | eye, "skin": ~(fringe | lock | eye)}
    assert dh.without_eyes(c, guide, eye) > 2500
    assert c["hair"][:155].all() and c["hair"][170:220, 212:218].all() and not c["hair"][180:220, 170:190].any() and c["skin"][200, 180]
    hidden = {"img": np.full_like(img, (190, 175, 150)), "hair": np.ones_like(eye), "skin": np.zeros_like(eye)}
    assert dh.without_eyes(hidden, guide, eye) == 0 and hidden["hair"].all()


def test_a_black_lock_over_a_black_brow_is_not_cut_in_two():
    y, x = np.mgrid[0:600, 0:600]
    brow = (np.abs(y - 200) < 8) & (np.abs(x - 300) < 90)
    guide = np.full((600, 600, 3), (230, 190, 150), np.uint8)
    guide[brow] = 20
    fringe, lock = y < 192, (np.abs(x - 360) < 12) & (y < 330)
    img = guide.copy()
    img[fringe | lock] = 22
    c = {"img": img, "hair": fringe | lock | brow, "skin": ~(fringe | lock | brow)}
    dh.without_eyes(c, guide, brow)
    assert c["hair"][185:320, 352:368].all() and not c["hair"][196:204, 230:330].any()


def test_skin_framed_by_locks_is_skin_and_thin_tips_stay():
    art, guide = (a.copy() for a in picture((40, 36, 40)))
    ys, xs = np.nonzero(np.abs(art.astype(int) - (40, 36, 40)).max(-1) < 3)
    low, mid = ys.max(), int(np.median(xs))
    hair, skin = (40, 36, 40), guide[low + 60, mid].copy()
    art[low - 10:low + 80, mid - 70:mid + 70] = hair          # a fringe, a brow under it, and skin between
    art[low + 20:low + 60, mid - 40:mid + 40] = skin
    art[low + 80:low + 92, mid - 2:mid + 1] = hair            # a tip three pixels wide
    found = dh.cut(art, guide)["hair"]
    assert not found[low + 26:low + 54, mid - 34:mid + 34].any() and found[low + 5, mid] and found[low + 70, mid]
    assert found[low + 88, mid - 1]


def test_a_light_on_white_hair_is_no_gap_in_it():
    art, guide = (a.copy() for a in picture((205, 205, 212), skin=(200, 140, 95)))
    art[300:380, 450:570] = 238                               # as bright as the page, where the head is
    assert dh.cut(art, guide)["hair"][310:370, 460:560].all()


def test_hair_that_lies_close_to_the_head_reaches_down_to_the_nape_behind():
    """Below the brow what lies on the head counts as skin, but not where the drawing from behind shows hair: it ended in a straight step there."""
    head, hf = ball([0, 1.45, 0], 0.08)
    bust, bf = ball([0, 1.45, 0], 0.083, 40)                  # sculpted hair, three millimetres deep
    picked = views_of([(bust, bf, False)])
    for view, yaw in dh.VIEWS.items():
        P = dh.toward(bust, CAM, yaw)
        behind = bust[bf].mean(1)[:, 2] < 0.0
        size = CAM["size"]
        _, pid, _ = dh.fp.raster([{"pos": P, "tri": bf[behind], "uv": np.zeros((len(bust), 2))}, {"pos": P, "tri": bf[~behind], "uv": np.zeros((len(bust), 2))}],
                                 (-size / 2, CAM["cy"] - size / 2, size), dh.RES)
        picked[view] = {"hair": pid == 0, "skin": pid == 1, "figure": pid >= 0}
    got = dh.split_hair(bust, bf, picked, CAM, "front", Bald(head, hf))
    mid = bust[bf].mean(1)
    assert got[(mid[:, 2] < -0.045) & (mid[:, 1] < 1.44)].mean() > 0.95
    assert got[(mid[:, 2] > 0.045) & (mid[:, 1] < 1.44)].mean() < 0.05
