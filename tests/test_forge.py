# SPDX-License-Identifier: MPL-2.0
"""The forge's deterministic stages, on synthetic fixtures (offline, no generative models):
cutout + A-pose scoring, OBJ load + clean-up, skeleton fitting, skinning + T-pose rebind, the
iso-line cut, the drawing projection, and the forged VRM going through the unmodified character
compiler."""
from __future__ import annotations

import json
import os

import numpy as np
import pytest
from PIL import Image, ImageDraw

from lumina_compiler.character_compiler import compile_character
from lumina_compiler.forge import auto_rig, face_projection, landmarks, mesh_cleanup, pose_normalize, vrm_export
from lumina_compiler.forge.config import DEFAULTS, load_config
from lumina_compiler.forge.cutout import cutout
from lumina_compiler.forge.mesh_gen import MeshGenError, generate
from lumina_compiler.forge.pipeline import write_manifest
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.vrm_parser import parse_vrm


# ------------------------------------------------------------------------------- fixtures

def box(center, half, n=4, rot_z=0.0):
    """Closed box subdivided n x n per face; optionally rotated about Z around its centre."""
    c, h = np.asarray(center, float), np.asarray(half, float)
    pos, tris = [], []
    g = np.linspace(-1, 1, n + 1)
    for axis in range(3):
        for sgn in (-1, 1):
            a, b = [k for k in range(3) if k != axis]
            base = len(pos)
            for i in g:
                for j in g:
                    p = np.zeros(3)
                    p[axis], p[a], p[b] = sgn, i, j
                    pos.append(p)
            for i in range(n):
                for j in range(n):
                    v = base + i * (n + 1) + j
                    q = [v, v + n + 1, v + n + 2, v + 1]
                    tris += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]] if sgn > 0 else [[q[0], q[2], q[1]], [q[0], q[3], q[2]]]
    p = np.array(pos) * h
    cz, sz = np.cos(rot_z), np.sin(rot_z)
    p = p @ np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]).T
    return p + c, np.array(tris)


def humanoid(tabard=False, arm_deg=50.0):
    """A-pose figure 1.65 m tall facing +Z: legs apart, arms `arm_deg` below horizontal, feet
    reaching forward. Returns (pos, tris)."""
    parts = []
    for sx in (1, -1):
        parts.append(box((0.1 * sx, 0.42, 0.0), (0.055, 0.38, 0.065), 4))               # leg
        parts.append(box((0.1 * sx, 0.03, 0.06), (0.05, 0.03, 0.11), 3))                # foot, toes forward
        a = np.radians(arm_deg)
        d = np.array([np.cos(a) * sx, -np.sin(a), 0.0])
        sh = np.array([0.19 * sx, 1.30, 0.0])
        parts.append(box(sh + d * 0.33, (0.33, 0.04, 0.045), 6, rot_z=-a * sx))         # arm
    parts.append(box((0.0, 1.05, 0.0), (0.17, 0.31, 0.1), 5))                          # torso
    parts.append(box((0.0, 1.39, 0.0), (0.045, 0.05, 0.045), 2))                        # neck
    parts.append(box((0.0, 1.545, 0.01), (0.1, 0.105, 0.11), 4))                       # head
    if tabard:
        parts.append(box((0.0, 0.55, 0.13), (0.1, 0.22, 0.008), 4))                    # cloth panel over the crotch
    pos, tris, off = [], [], 0
    for p, t in parts:
        pos.append(p)
        tris.append(t + off)
        off += len(p)
    return np.vstack(pos), np.vstack(tris)


@pytest.fixture(scope="module")
def figure():
    pos, tris = humanoid()
    return pos, tris, landmarks.fit(pos, tris)


# ------------------------------------------------------------------------------- stage 1

def test_cutout_removes_border_background_and_big_pockets_only():
    img = Image.new("RGB", (400, 600), (200, 200, 202))
    d = ImageDraw.Draw(img)
    d.rectangle([120, 100, 280, 500], fill=(40, 60, 160))         # body
    d.rectangle([170, 250, 230, 330], fill=(200, 200, 202))       # enclosed background pocket (arm loop)
    d.rectangle([140, 130, 146, 136], fill=(200, 200, 202))       # tiny highlight the colour of the background
    out, st = cutout(img, canvas=256, margin=0.05)
    a = np.asarray(out)[..., 3]
    assert out.size == (256, 256) and not st["touches_border"]
    full = np.asarray(cutout(img, canvas=600, margin=0.0)[0])[..., 3]
    # the 161 x 401 figure is scaled to the canvas height and centred: map source pixels across
    k = 600 / 401
    at = lambda x, y: full[int((y - 100) * k), int((600 - 161 * k) / 2 + (x - 120) * k)]
    assert at(130, 400) > 200                      # body opaque
    assert at(200, 290) < 20                       # enclosed background pocket cut out
    assert at(143, 133) > 200                      # tiny background-coloured highlight kept
    assert (a > 128).mean() > 0.2


def test_score_apose_measures_arm_angle_and_gaps():
    def figure_mask(arm_deg):
        im = Image.new("L", (600, 800), 0)
        d = ImageDraw.Draw(im)
        d.rectangle([250, 150, 350, 450], fill=255)              # torso
        d.ellipse([265, 60, 335, 150], fill=255)                 # head
        d.rectangle([255, 450, 290, 760], fill=255)              # legs with a gap
        d.rectangle([310, 450, 345, 760], fill=255)
        a = np.radians(arm_deg)
        for sx, x0 in ((-1, 250), (1, 350)):
            end = (x0 + sx * 260 * np.cos(a), 170 + 260 * np.sin(a))
            d.line([(x0, 170), end], fill=255, width=26)
        return np.asarray(im)
    for deg in (40, 60):
        sc = pose_normalize.score_apose(figure_mask(deg))
        assert abs(sc["arm_angle_deg"] - deg) < 6, sc
        assert sc["leg_gap"] == 1.0 and sc["arm_separation"] > 0.5
    assert pose_normalize.score_apose(figure_mask(40))["score"] > pose_normalize.score_apose(figure_mask(70))["score"]


def test_normalize_workflow_feeds_the_reference_image():
    wf = pose_normalize.workflow(DEFAULTS, "ref.png", 123)
    assert wf["8"]["inputs"]["image"] == "ref.png"
    assert wf["4"]["inputs"]["images.image_1"] == ["8", 0]
    assert wf["5"]["inputs"]["seed"] == 123
    assert "weapon" in wf["4"]["inputs"]["negative_prompt"]


def test_config_merges_over_defaults(tmp_path):
    p = tmp_path / "f.yaml"
    p.write_text("comfy: {url: http://x:1}\nmesh: {target_faces: 30000}\n")
    cfg = load_config(str(p))
    assert cfg["comfy"]["url"] == "http://x:1" and cfg["comfy"]["steps"] == DEFAULTS["comfy"]["steps"]
    assert cfg["mesh"]["target_faces"] == 30000 and cfg["cleanup"]["height"] == 1.65


def test_mesh_gen_refuses_an_unconfigured_model(tmp_path):
    with pytest.raises(MeshGenError, match="mesh.python"):
        generate(str(tmp_path / "apose.png"), str(tmp_path / "mesh"), load_config(None))


# ------------------------------------------------------------------------------- stage 2

def write_obj(path, pos, tris):
    with open(path, "w") as fh:
        fh.write("mtllib m.mtl\n")
        for p in pos:
            fh.write("v %f %f %f\n" % tuple(p))
        for p in pos:
            fh.write("vt %f %f\n" % ((p[0] + 1) / 3, (p[1] + 0.2) / 2))
        for t in tris:
            fh.write("f %d/%d %d/%d %d/%d\n" % (t[0] + 1, t[0] + 1, t[1] + 1, t[1] + 1, t[2] + 1, t[2] + 1))
    with open(os.path.join(os.path.dirname(path), "m.mtl"), "w") as fh:
        fh.write("newmtl a\nmap_Kd tex.png\n")


def test_load_obj_triangulates_and_flips_v(tmp_path):
    p = tmp_path / "q.obj"
    p.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\nf 1/1 2/2 3/3 4/4\nf -4/-4 -2/-2 -1/-1\n")
    m = mesh_cleanup.load_obj(str(p))
    assert m.tris.shape == (3, 3) and len(m.pos) == 4
    assert np.allclose(sorted(m.uv[:, 1]), [0, 0, 1, 1])          # v flipped, still 0/1


@pytest.mark.parametrize("facing", ["+x", "-z", "-x"])
def test_cleanup_orients_scales_and_grounds(tmp_path, facing):
    pos, tris = humanoid()
    # turn the figure to face `facing` and make it 3.3 m tall, floating
    R = mesh_cleanup.rotation_to_forward(facing).T
    src = (pos @ R.T) * 2.0 + np.array([0.4, 0.7, -0.2])
    tris = np.vstack([tris, [[0, 0, 1]]])                          # one degenerate triangle
    m = mesh_cleanup.Mesh(pos=src, uv=np.zeros((len(src), 2)), tris=tris)
    rep = mesh_cleanup.cleanup(m, height=1.65, source_forward="auto")
    assert rep["source_forward_detected"] == facing
    assert rep["degenerate_removed"] == 1
    assert rep["height"] == pytest.approx(1.65) and rep["min_y"] == pytest.approx(0.0, abs=1e-9)
    assert np.allclose(m.pos, pos, atol=1e-6)                       # back to the authored figure exactly


# ------------------------------------------------------------------------------- stage 3

def test_landmarks_fit_a_synthetic_a_pose(figure):
    pos, tris, j = figure
    H = 1.65
    assert landmarks.validate(j, H) == []
    assert j["_crotch_y"][0] == pytest.approx(0.74, abs=0.02)      # top of the leg gap: the torso's bottom
    assert j["leftUpperLeg"][0] > 0.05 and j["rightUpperLeg"][0] < -0.05
    assert j["head"][1] == pytest.approx(1.44, abs=0.04)           # narrowest row under the head
    assert j["leftHand"][0] > j["leftLowerArm"][0] > j["leftUpperArm"][0] > 0
    assert j["leftHand"][1] < j["leftUpperArm"][1]
    for side in ("left", "right"):
        assert j[side + "Toes"][2] > j[side + "Foot"][2]           # toes forward of the ankle


def test_landmarks_see_through_a_tabard():
    pos, tris = humanoid(tabard=True)
    j = landmarks.fit(pos, tris)
    assert j["_crotch_y"][0] == pytest.approx(0.74, abs=0.02)
    assert landmarks.validate(j, 1.65) == []


def test_landmark_validation_reports_problems(figure):
    _p, _t, j = figure
    bad = {k: v.copy() for k, v in j.items()}
    bad["hips"][1] = bad["head"][1] + 0.1
    bad["leftHand"][0] = -0.3
    errs = landmarks.validate(bad, 1.65)
    assert any("hips" in e for e in errs) and any("leftHand is on the wrong side" in e for e in errs)


def test_weights_are_normalised_limited_and_sided(figure):
    pos, tris, j = figure
    jidx, w = auto_rig.solve_weights(pos, tris, j, max_influences=4, iterations=10)
    assert jidx.shape == (len(pos), 4) and np.allclose(w.sum(axis=1), 1.0, atol=1e-6)
    dom = np.array(auto_rig.BONES)[jidx[np.arange(len(pos)), np.argmax(w, axis=1)]]
    hand = pos[:, 0] > j["leftHand"][0] + 0.02
    assert set(dom[hand]) <= {"leftHand", "leftLowerArm"}
    # no left-side bone ever influences a vertex on the right half
    right = pos[:, 0] < -0.05
    left_bones = [i for i, b in enumerate(auto_rig.BONES) if b.startswith("left")]
    assert not np.any(np.isin(jidx[right], left_bones) & (w[right] > 1e-6))


def test_tpose_rebind_lifts_the_arms_and_keeps_skin_together(figure):
    pos, tris, j = figure
    jidx, w = auto_rig.solve_weights(pos, tris, j, iterations=10)
    new, nj, _rot = auto_rig.repose(pos, j, jidx, w, auto_rig.tpose_targets())
    for side, sx in (("left", 1), ("right", -1)):
        arm = nj[side + "Hand"] - nj[side + "UpperArm"]
        assert abs(arm[1]) < 0.01 and np.sign(arm[0]) == sx      # horizontal, outward
        assert np.linalg.norm(arm) == pytest.approx(np.linalg.norm(j[side + "Hand"] - j[side + "UpperArm"]), rel=0.02)
    q = auto_rig.deform_quality(pos, new, tris)
    assert q["edges_over_3x"] == 0
    assert new[:, 1].min() > -0.01                                 # feet stay on the floor


def test_cut_iso_splits_along_the_line():
    xs, ys = np.meshgrid(np.linspace(0, 1, 5), np.linspace(0, 1, 5))
    pos = np.stack([xs.ravel(), ys.ravel(), np.zeros(25)], axis=1)
    tris = []
    for i in range(4):
        for k in range(4):
            v = i * 5 + k
            tris += [[v, v + 1, v + 6], [v, v + 6, v + 5]]
    tris = np.array(tris)
    uv = pos[:, :2].copy()
    f = pos[:, 0] + 0.3 * pos[:, 1]
    p2, uv2, t2, f2 = face_projection.cut_iso(pos, uv, tris, f, 0.55)
    area = lambda P, T: 0.5 * np.abs(np.cross(P[T][:, 1] - P[T][:, 0], P[T][:, 2] - P[T][:, 0])[:, 2]).sum()
    assert area(p2, t2) == pytest.approx(1.0)
    side = (f2[t2] >= 0.55 - 1e-9)
    on = np.abs(f2[t2] - 0.55) < 1e-9
    # every triangle lies on one side (vertices on the line count for both)
    assert np.all((side | on).all(axis=1) | ((~side) | on).all(axis=1))
    assert np.allclose(uv2, p2[:, :2])                              # attributes interpolated
    # winding preserved (all normals still +Z)
    n = np.cross(p2[t2][:, 1] - p2[t2][:, 0], p2[t2][:, 2] - p2[t2][:, 0])[:, 2]
    assert np.all(n > 0)


def test_projection_registers_a_drawing_of_the_mesh(figure):
    pos, tris, j = figure
    # draw the mesh silhouette into a "drawing" at a known scale and offset
    s, cx, bottom = 500.0, 400.0, 900.0
    img = Image.new("L", (800, 960), 0)
    d = ImageDraw.Draw(img)
    for t in tris:
        d.polygon([(cx + pos[k, 0] * s, bottom - pos[k, 1] * s) for k in t], fill=255)
    proj, iou = face_projection.register(pos, tris, np.asarray(img), float(j["head"][1]))
    assert iou > 0.9
    assert proj.s == pytest.approx(s, rel=0.025) and abs(proj.cx - cx) <= 3 and abs(proj.bottom - bottom) <= 6


# ------------------------------------------------------------------------------- rig -> compiler contract

def test_forged_vrm_compiles_with_the_unmodified_character_compiler(tmp_path, figure):
    pos, tris, j = figure
    jidx, w = auto_rig.solve_weights(pos, tris, j, iterations=8)
    new, nj, _r = auto_rig.repose(pos, j, jidx, w, auto_rig.tpose_targets())
    cen = new[tris].mean(axis=1)
    labels = np.full(len(tris), vrm_export.BODY)
    head = cen[:, 1] > nj["head"][1]
    labels[head] = vrm_export.HAIR
    labels[head & (cen[:, 2] > 0.1) & (cen[:, 1] < nj["head"][1] + 0.12)] = vrm_export.FACE
    uv = np.stack([(new[:, 0] + 1) / 2, 1 - new[:, 1] / 1.65], axis=1)
    face_uv = np.stack([(new[:, 0] + 0.1) / 0.2, (1.66 - new[:, 1]) / 0.25], axis=1).clip(0, 1)
    tex = Image.new("RGB", (64, 64), (200, 170, 150))
    eyes = {"left": (0.02, 0.06, nj["head"][1] + 0.06, nj["head"][1] + 0.08),
            "right": (-0.06, -0.02, nj["head"][1] + 0.06, nj["head"][1] + 0.08)}
    blink = vrm_export.blink_deltas(new, eyes)
    blink[labels.repeat(3)[: len(new)] == -1] = 0.0
    out = tmp_path / "forged"
    (out / "rig").mkdir(parents=True)
    meta = {"name": "synthetic", "authors": ["tests"], "licenseUrl": ""}
    rep = vrm_export.write_vrm(str(out / "rig" / "syn.vrm"), new, uv, tris, labels, jidx, w, nj,
                               vrm_export.png_bytes(tex), meta, blink, face_uv, vrm_export.png_bytes(tex))
    assert rep["expressions"] == ["blink"] and rep["primitives"] == 3
    parsed = parse_vrm(Gltf.load(str(out / "rig" / "syn.vrm")))
    assert {"hips", "head", "leftHand", "rightFoot"} <= set(parsed["humanoid"])
    assert parsed["expressions"]["blink"]
    # every primitive owns its vertices (the compiler measures a primitive over its whole buffer)
    doc = Gltf.load(str(out / "rig" / "syn.vrm")).doc
    accs = [p["attributes"]["POSITION"] for p in doc["meshes"][0]["primitives"]]
    assert len(set(accs)) == 3
    manifest = write_manifest(str(out), "syn", "Synthetic", "test", {"Face": [0.8, 0.6, 0.5], "Hair": [0.05, 0.05, 0.2],
                                                                     "Body": [0.4, 0.5, 0.7]})
    stats = compile_character(manifest, log=lambda *_: None)
    assert stats["profiles"]["Face"] == "face" and stats["profiles"]["Body"] == "cloth"
    bundle = out / "compiled" / "syn"
    rig = json.loads((bundle / "lumina_rig.json").read_text())
    face = [m for m in rig["materials"] if m["profile"] == "face"][0]
    assert face["face_sdf_texture"] and os.path.isfile(bundle / face["face_sdf_texture"])
    assert "default" in rig["skins"]
    # the forged default skin carries each material's own palette
    assert rig["skins"]["default"]["material_overrides"]["face"]["shadow_color"][0] > \
        rig["skins"]["default"]["material_overrides"]["face"]["shadow_color"][2]


def test_rest_pose_is_normalised(tmp_path, figure):
    """Bones carry translation only, so identity pose = T-pose rest (what the motion clips expect)."""
    pos, tris, j = figure
    jidx, w = auto_rig.solve_weights(pos, tris, j, iterations=4)
    new, nj, _r = auto_rig.repose(pos, j, jidx, w, auto_rig.tpose_targets())
    path = tmp_path / "n.vrm"
    vrm_export.write_vrm(str(path), new, np.zeros((len(new), 2)), tris, np.full(len(tris), 2), jidx, w, nj,
                         vrm_export.png_bytes(Image.new("RGB", (4, 4))), {"name": "n", "authors": ["t"], "licenseUrl": ""})
    doc = Gltf.load(str(path)).doc
    bones = [n for n in doc["nodes"] if n["name"] in auto_rig.BONES]
    assert len(bones) == len(auto_rig.BONES)
    assert all("rotation" not in n and "scale" not in n for n in bones)
