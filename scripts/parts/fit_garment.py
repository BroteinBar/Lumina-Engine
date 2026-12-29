#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Fit a generated garment mesh onto a Lumina base body and colour it from its drawing (generic, CLI).

    fit_garment.py --base base.vrm --figure front_figure.png --mask masks.npy --names names.json \
        --garment coat=coat.glb:coat_front.png[:coat_back.png] [--garment ...] --out garments.glb \
        [--loose coat] [--arm-deg auto] [--tex 2048]

The drawing is an A-pose and the base a T-pose, so:
  1. the base is posed into the drawing's arm angle (measured from the hands' masks);
  2. each garment is placed where it sits in the drawing: the drawing's landmarks (figure top, chin,
     waist, soles) map piecewise onto the base's, and the mesh's front silhouette is stretched over
     its mask's box; depth is centred on the body at that height;
  3. it is pushed out of the posed skin (nearest-skin normal test, a few mm of clearance);
  4. skin weights are copied from the nearest skin (a `--loose` garment such as a long coat takes no
     leg weights, so its skirt follows the hips instead of tearing between the legs);
  5. it is unposed back to the base's T-pose with the same weights (inverse skinning);
  6. it is UV-unwrapped (xatlas) and the isolated front / back drawings are projected onto it,
     visibility-tested against depth maps, so inner surfaces take the garment's shadow colour.

Output: one glb in Lumina's frame (+Z facing, metres, base rest pose), one skinned mesh per garment,
joints named by humanoid bone, ready for a `garments:` recipe entry."""
import argparse
import io
import json
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "compiler"))
from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder, Gltf  # noqa: E402
from lumina_compiler.part_swap import read_prims_world, subtree  # noqa: E402
from lumina_compiler.vrm_parser import parse_vrm  # noqa: E402

F = np.diag([-1.0, 1.0, -1.0, 1.0])
SKIN_RX = r"(?i)skin|body_00|face_00"
MEDIAN = int(os.environ.get("FIT_MEDIAN", "5"))
LEG_BONES = ("leftUpperLeg", "rightUpperLeg")


# ------------------------------------------------------------------------------------------ base

def load_base(path):
    g = Gltf.load(path)
    parsed = parse_vrm(g)
    W = g.node_world_matrices()
    conj = F if parsed["version"] == 0 else np.eye(4)
    hum = {k: int(v) for k, v in parsed["humanoid"].items()}
    joints = sorted(hum, key=lambda k: hum[k])
    jidx = {hum[k]: i for i, k in enumerate(joints)}
    for k in joints:                                   # nearest humanoid ancestor for non-humanoid joints
        pass
    par = {}
    for i, n in enumerate(g.doc["nodes"]):
        for c in n.get("children", []):
            par[int(c)] = i

    def to_humanoid(n):
        while n is not None and n not in jidx:
            n = par.get(n)
        return jidx.get(n, jidx[hum["hips"]])

    Wj = np.stack([conj @ W[hum[k]] @ conj for k in joints])
    pos, nrm, wts = [], [], []
    for ni in [i for i, n in enumerate(g.doc["nodes"]) if "mesh" in n]:
        for pr in read_prims_world(g, ni, W):
            mi = pr["material"]
            name = g.doc["materials"][mi].get("name", "") if mi is not None else ""
            if not __import__("re").search(SKIN_RX, name):
                continue
            P = pr["pos"] @ conj[:3, :3].T
            N = pr["nrm"] @ conj[:3, :3].T
            dense = np.zeros((len(P), len(joints)))
            cols = np.vectorize(to_humanoid)(pr["joints"])
            np.add.at(dense, (np.repeat(np.arange(len(P)), cols.shape[1]), cols.reshape(-1)), pr["weights"].reshape(-1))
            used = np.unique(pr["tris"])
            pos.append(P[used]); nrm.append(N[used]); wts.append(dense[used])
    P, N, Wt = np.vstack(pos), np.vstack(nrm), np.vstack(wts)
    Wt /= np.maximum(Wt.sum(1, keepdims=True), 1e-9)
    springs = {"spring:"+g.doc["nodes"][i]["name"]: conj @ W[i] @ conj
               for chain in parsed.get("springs", []) for i in chain["joints"][:-1]
               if g.doc["nodes"][i].get("name")}
    return {"springs": springs, "joints": joints, "hum": hum, "Wj": Wj, "P": P, "N": N, "W": Wt,
            "subtree": {k: [jidx[n] for n in subtree(g.doc, hum[k]) if n in jidx] for k in joints}}


def rot_z(deg):
    a = np.radians(deg)
    R = np.eye(4)
    R[:2, :2] = [[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]
    return R


def pose_arms(base, arm_deg):
    """Joint deltas D_j (posed = D_j @ rest) for arms lowered by arm_deg about each shoulder."""
    D = np.repeat(np.eye(4)[None], len(base["joints"]), axis=0)
    for side, sgn in (("left", -1.0), ("right", 1.0)):     # +X is the character's left (facing +Z)
        b = side + "UpperArm"
        if b not in base["joints"]:
            continue
        piv = base["Wj"][base["joints"].index(b)][:3, 3]
        T = np.eye(4); T[:3, 3] = piv
        Ti = np.eye(4); Ti[:3, 3] = -piv
        M = T @ rot_z(sgn * arm_deg) @ Ti
        for j in base["subtree"][b]:
            D[j] = M
    return D


def skin(P, Wt, D):
    M = np.einsum("vj,jab->vab", Wt, D)
    return np.einsum("vab,vb->va", M[:, :3, :3], P) + M[:, :3, 3], M


# ------------------------------------------------------------------------------------------ drawing

def figure_landmarks(fig_rgb, masks, names):
    bgc = np.median(np.concatenate([fig_rgb[:6, :6], fig_rgb[:6, -6:]]).reshape(-1, 3), 0)
    fg = np.abs(fig_rgb - bgc).max(-1) > 0.08
    fg = ndimage.binary_opening(fg, iterations=2)
    rows = np.nonzero(fg.any(1))[0]
    top, sole = int(rows[0]), int(rows[-1])
    cx = float(np.nonzero(fg.any(0))[0].mean())
    r, g, b = fig_rgb[..., 0], fig_rgb[..., 1], fig_rgb[..., 2]
    warm = fg & (r > g) & (g > b) & (r > 0.55) & (r - b > 0.12)
    band = np.zeros_like(warm); band[top: top + int(0.2 * (sole - top))] = True
    lab, n = ndimage.label(warm & band)
    chin = top + int(0.13 * (sole - top))
    if n:
        k = 1 + int(np.argmax(ndimage.sum(warm & band, lab, range(1, n + 1))))
        chin = int(np.nonzero((lab == k).any(1))[0][-1])
        cx = float(np.nonzero((lab == k).any(0))[0].mean())
    waist = None
    for key in ("trousers", "skirt", "bottoms"):
        if key in names and masks[names.index(key)].any():
            waist = int(np.nonzero(masks[names.index(key)].any(1))[0][0])
    if waist is None:
        waist = top + int(0.47 * (sole - top))
    return {"top": top, "chin": chin, "waist": waist, "sole": sole, "cx": cx}


def base_landmarks(base):
    J = {k: base["Wj"][i][:3, 3] for i, k in enumerate(base["joints"])}
    return {"top": float(base["P"][:, 1].max() + 0.06), "chin": float(J["head"][1] - 0.02),
            "waist": float(J["hips"][1] + 0.04), "sole": float(base["P"][:, 1].min())}


def px_to_world_y(y_px, fl, bl):
    xs = [fl["top"], fl["chin"], fl["waist"], fl["sole"]]
    ys = [bl["top"], bl["chin"], bl["waist"], bl["sole"]]
    return np.interp(y_px, xs, ys)


def world_scale(fl, bl):
    return (bl["chin"] - bl["sole"]) / max(1.0, fl["sole"] - fl["chin"])


def measure_arm_deg(masks, names, fl, bl, base):
    if "gloves" not in names:
        return 65.0
    m = masks[names.index("gloves")]
    s = world_scale(fl, bl)
    angs = []
    for side, half in (("left", m[:, int(fl["cx"]):]), ("right", m[:, :int(fl["cx"])])):
        ys, xs = np.nonzero(half)
        if not len(ys):
            continue
        hx = (xs.mean() + (int(fl["cx"]) if side == "left" else 0) - fl["cx"]) * s     # +X = character's left (image right)
        hy = px_to_world_y(ys.mean(), fl, bl)
        sh = base["Wj"][base["joints"].index(side + "UpperArm")][:3, 3]
        dx, dy = abs(hx) - abs(sh[0]), sh[1] - hy
        angs.append(np.degrees(np.arctan2(dy, max(dx, 1e-3))))
    return float(np.clip(np.mean(angs), 20.0, 85.0)) if angs else 65.0


# ------------------------------------------------------------------------------------------ garment

def place(mesh, mask, fl, bl, base_posed, hung_to=None, span=None, top_cap=None):
    ys, xs = np.nonzero(mask)
    s = world_scale(fl, bl)
    y_top, y_bot = px_to_world_y(ys.min(), fl, bl), px_to_world_y(ys.max(), fl, bl)
    if top_cap is not None and y_top > top_cap:
        y_top = top_cap               # a collar may frame the face but never rise over it
    x_l, x_r = (xs.min() - fl["cx"]) * s, (xs.max() - fl["cx"]) * s
    if span is not None and span != "keep":
        # a garment drawn in T-pose: its height comes from the drawing, its sleeve span from the
        # base's own hands (sleeves end at the wrists)
        x_l, x_r = -span, span
    V = mesh.vertices.copy()
    lo, hi = V.min(0), V.max(0)
    sx = (x_r - x_l) / max(hi[0] - lo[0], 1e-6)
    sy = (y_top - y_bot) / max(hi[1] - lo[1], 1e-6)
    if hung_to is not None:
        # the drawing hides the lower part (trousers inside knee boots): hang the whole garment from
        # its visible top edge down to the base's ankles
        y_bot = hung_to
        sy = (y_top - y_bot) / max(hi[1] - lo[1], 1e-6)
    sz = 0.5 * (sx + sy)
    out = np.empty_like(V)
    out[:, 0] = x_l + (V[:, 0] - lo[0]) * sx
    out[:, 1] = y_bot + (V[:, 1] - lo[1]) * sy
    out[:, 2] = (V[:, 2] - 0.5 * (lo[2] + hi[2])) * sz
    band = (base_posed[:, 1] > y_bot) & (base_posed[:, 1] < y_top)
    zc = 0.5 * (base_posed[band, 2].min() + base_posed[band, 2].max()) if band.any() else 0.0
    out[:, 2] += zc
    return out, (sx, sy, sz)


def align_legs(V, base, D):
    """Move each trouser leg onto the base's own leg. Below the crotch, each side's sideways offset
    is measured at three heights (top of the thigh, knee, ankle) between the mesh's leg centre and
    the base's joint line, and blended linearly between them; it fades in over the first 15 cm
    below the crotch so the seat keeps its shape (no step at the knee)."""
    J = base["joints"]
    Wp = np.einsum("jab,jbc->jac", D, base["Wj"])
    P = lambda k: Wp[J.index(k)][:3, 3]
    if "leftUpperLeg" not in J:
        return V
    crotch = P("leftUpperLeg")[1] - 0.06
    out = V.copy()
    for side, sgn in (("left", 1.0), ("right", -1.0)):
        sel = (V[:, 1] < crotch) & (np.sign(V[:, 0]) == sgn)
        if sel.sum() < 30:
            continue
        hip, knee, ankle = P(side + "UpperLeg"), P(side + "LowerLeg"), P(side + "Foot")
        heights, offsets = [], []
        for y_, tx in ((crotch - 0.08, hip[0]), (knee[1], knee[0]), (ankle[1] + 0.04, ankle[0])):
            slab = sel & (np.abs(V[:, 1] - y_) < 0.03)
            if slab.sum() < 10:
                continue
            centre = 0.5 * (V[slab, 0].min() + V[slab, 0].max())
            heights.append(y_); offsets.append(tx - centre)
        if not heights:
            continue
        order = np.argsort(heights)
        off = np.interp(V[sel, 1], np.array(heights)[order], np.array(offsets)[order])
        ramp = np.clip((crotch - V[sel, 1]) / 0.15, 0, 1)
        out[sel, 0] += off * ramp
    return out


def shrink_wrap(V, body_P, body_N, faces, max_gap=0.02, iters=8, crotch=None):
    """Pull a fitted garment (trousers, a shirt) in toward the body wherever it stands off by more
    than `max_gap`, along the nearest skin normal, smoothed over the mesh so it keeps its folds.
    Below `crotch`, each side only ever looks at its own leg, so nothing is pulled into the gap
    between the legs."""
    trees = {0: (cKDTree(body_P), np.arange(len(body_P)))}
    if crotch is not None:
        for sgn in (1, -1):
            idx = np.nonzero((np.sign(body_P[:, 0]) == sgn) | (body_P[:, 1] >= crotch))[0]
            trees[sgn] = (cKDTree(body_P[idx]), idx)
    E = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]); E = np.vstack([E, E[:, ::-1]])
    deg = np.maximum(np.bincount(E[:, 0], minlength=len(V)), 1).astype(float)
    for _ in range(iters):
        i = np.zeros(len(V), int); d = np.zeros(len(V))
        groups = {0: np.ones(len(V), bool)}
        if crotch is not None:
            low = V[:, 1] < crotch
            groups = {0: ~low, 1: low & (V[:, 0] >= 0), -1: low & (V[:, 0] < 0)}
        for key, sel in groups.items():
            if not sel.any():
                continue
            tree, idx = trees[key]
            dd, ii = tree.query(V[sel], k=1)
            d[sel] = dd; i[sel] = idx[ii]
        gap = np.einsum("ij,ij->i", V - body_P[i], body_N[i])
        move = np.where((gap > max_gap) & (d < 0.25), gap - max_gap, 0.0)[:, None] * -body_N[i]
        acc = np.zeros_like(move); np.add.at(acc, E[:, 0], move[E[:, 1]])
        V = V + 0.5 * (0.5 * move + 0.5 * acc / deg[:, None])
    return V


def _nearest(V, body_P, trees, crotch):
    """Nearest body point per vertex; below `crotch` each side only looks at its own leg."""
    if crotch is None:
        return trees[0][0].query(V, k=1)
    d = np.zeros(len(V)); i = np.zeros(len(V), int)
    low = V[:, 1] < crotch
    for key, sel in ((0, ~low), (1, low & (V[:, 0] >= 0)), (-1, low & (V[:, 0] < 0))):
        if sel.any():
            tree, idx = trees[key]
            dd, ii = tree.query(V[sel], k=1)
            d[sel] = dd; i[sel] = idx[ii]
    return d, i


def _side_trees(body_P, crotch):
    trees = {0: (cKDTree(body_P), np.arange(len(body_P)))}
    if crotch is not None:
        for sgn in (1, -1):
            idx = np.nonzero((np.sign(body_P[:, 0]) == sgn) | (body_P[:, 1] >= crotch))[0]
            trees[sgn] = (cKDTree(body_P[idx]), idx)
    return trees


def push_out(V, body_P, body_N, margin=0.006, iters=3, faces=None, smooth=6, crotch=None):
    """Move a garment out of the skin (and any layer under it) to `margin` of clearance. The push is
    a displacement field smoothed over the mesh, so the surface moves out as a whole instead of
    vertex by vertex: per-vertex pushes along noisy under-layer normals crumple the cloth, and cel
    shading turns every crumple into a shard."""
    trees = _side_trees(body_P, crotch)
    if faces is not None:
        E = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]); E = np.vstack([E, E[:, ::-1]])
        deg = np.maximum(np.bincount(E[:, 0], minlength=len(V)), 1).astype(float)
    for _ in range(iters * (2 if faces is not None else 1)):
        d, i = _nearest(V, body_P, trees, crotch)
        near = d < 0.12
        depth = np.einsum("ij,ij->i", V - body_P[i], body_N[i])
        need = np.where(near & (depth < margin), margin - depth, 0.0)
        disp = need[:, None] * body_N[i]
        if faces is not None:
            for _s in range(smooth):
                acc = np.zeros_like(disp); np.add.at(acc, E[:, 0], disp[E[:, 1]])
                sm = acc / deg[:, None]
                # never push less than this vertex needs on its own, only spread the push around it
                disp = np.where((np.linalg.norm(sm, axis=1) > np.linalg.norm(disp, axis=1))[:, None], sm, disp)
        V = V + disp
    return V


BONES = [("hips", "spine"), ("spine", "chest"), ("chest", "upperChest"), ("chest", "neck"), ("upperChest", "neck"),
         ("neck", "head"), ("head", None),
         ("leftShoulder", "leftUpperArm"), ("leftUpperArm", "leftLowerArm"), ("leftLowerArm", "leftHand"), ("leftHand", None),
         ("rightShoulder", "rightUpperArm"), ("rightUpperArm", "rightLowerArm"), ("rightLowerArm", "rightHand"), ("rightHand", None),
         ("leftUpperLeg", "leftLowerLeg"), ("leftLowerLeg", "leftFoot"), ("leftFoot", "leftToes"),
         ("rightUpperLeg", "rightLowerLeg"), ("rightLowerLeg", "rightFoot"), ("rightFoot", "rightToes")]


def bone_weights(V, faces, base, D, loose_leg_cols, smooth=4, pair_side=None):
    """Weights by distance to the posed skeleton's bone segments (each segment owned by its parent
    joint), so a sleeve hugging the torso still follows the arm; then smoothed over the mesh."""
    J = base["joints"]
    Wp = np.einsum("jab,jbc->jac", D, base["Wj"])
    pos = {k: Wp[i][:3, 3] for i, k in enumerate(J)}
    segs, owner = [], []
    for a_, b_ in BONES:
        # A mirrored item belongs to one limb even where the two boots touch.
        # Exclude the other side before nearest-segment selection and smoothing.
        if pair_side and a_.startswith(("left", "right")) and not a_.startswith(pair_side):
            continue
        if a_ not in pos:
            continue
        if b_ is None:          # end bones point on along their parent's direction
            par = {"head": "neck", "leftHand": "leftLowerArm", "rightHand": "rightLowerArm"}[a_]
            if par not in pos:
                continue
            d = pos[a_] - pos[par]
            end = pos[a_] + d / max(np.linalg.norm(d), 1e-6) * (0.18 if a_ == "head" else 0.09)
        elif b_ in pos:
            end = pos[b_]
        else:
            continue
        segs.append((pos[a_], end)); owner.append(J.index(a_))
    A = np.array([s_[0] for s_ in segs]); B = np.array([s_[1] for s_ in segs])
    AB = B - A
    t = np.clip(np.einsum("vsk,sk->vs", V[:, None, :] - A[None], AB) / np.maximum((AB * AB).sum(1), 1e-9), 0, 1)
    C = A[None] + t[..., None] * AB[None]
    dist = np.linalg.norm(V[:, None, :] - C, axis=-1)
    dmin = dist.min(1, keepdims=True)
    w = np.where(dist <= dmin + 0.05, 1.0 / np.maximum(dist, 0.01) ** 4, 0.0)
    dense = np.zeros((len(V), len(J)))
    for si, j in enumerate(owner):
        dense[:, j] += w[:, si]
    if loose_leg_cols is not None:
        hips = J.index("hips")
        dense[:, hips] += dense[:, loose_leg_cols].sum(1)
        dense[:, loose_leg_cols] = 0.0
    dense /= np.maximum(dense.sum(1, keepdims=True), 1e-12)
    if smooth:
        E = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
        E = np.vstack([E, E[:, ::-1]])
        deg = np.bincount(E[:, 0], minlength=len(V)).astype(float)
        for _ in range(smooth):
            acc = np.zeros_like(dense)
            np.add.at(acc, E[:, 0], dense[E[:, 1]])
            dense = 0.5 * dense + 0.5 * acc / np.maximum(deg, 1)[:, None]
    top = np.argsort(-dense, axis=1)[:, :4]
    tw = np.take_along_axis(dense, top, 1)
    tw /= np.maximum(tw.sum(1, keepdims=True), 1e-9)
    full = np.zeros_like(dense)
    np.put_along_axis(full, top, tw, 1)
    return full, top.astype(np.uint16), tw.astype(np.float32)


def copy_weights(V, body_P, body_W, joints, loose_leg_cols, k=6):
    tree = cKDTree(body_P)
    d, i = tree.query(V, k=k)
    w = 1.0 / np.maximum(d, 1e-4) ** 2
    w /= w.sum(1, keepdims=True)
    dense = np.einsum("vk,vkj->vj", w, body_W[i])
    if loose_leg_cols is not None:                       # a coat skirt hangs from the hips
        hips = joints.index("hips")
        dense[:, hips] += dense[:, loose_leg_cols].sum(1)
        dense[:, loose_leg_cols] = 0.0
    top = np.argsort(-dense, axis=1)[:, :4]
    tw = np.take_along_axis(dense, top, 1)
    tw /= np.maximum(tw.sum(1, keepdims=True), 1e-9)
    full = np.zeros_like(dense)
    np.put_along_axis(full, top, tw, 1)
    return full, top.astype(np.uint16), tw.astype(np.float32)


def snap_pair(V, gname, base, D, side, along_arm=False):
    """Centre one item of a pair on its posed hand or foot."""
    J = base["joints"]
    Wp = np.einsum("jab,jbc->jac", D, base["Wj"])
    P = lambda k: Wp[J.index(k)][:3, 3]
    c = 0.5 * (V.min(0) + V.max(0))
    if along_arm or "glove" in gname or "hand" in gname:
        if side + "Hand" not in J:
            return V
        d = P(side + "Hand") - P(side + "LowerArm")
        target = P(side + "Hand") + d / max(np.linalg.norm(d), 1e-6) * 0.02
        return V + (target - c)
    foot = side + "Foot"
    if foot not in J:
        return V
    toes = P(side + "Toes") if side + "Toes" in J else P(foot) + np.array([0, 0, 0.1])
    target = 0.5 * (P(foot) + toes)
    out = V.copy()
    out[:, 0] += target[0] - c[0]
    out[:, 2] += target[2] - c[2]
    return out


# ------------------------------------------------------------------------------------------ texture

def depth_map(mesh, axis_sign, lo, hi, res=768):
    """Nearest-surface depth seen from +Z (axis_sign=1) or -Z (-1): triangles rasterised in screen
    space with a max test (vertex splats leave holes, and holes flip the visibility test)."""
    from lumina_compiler.raster import raster_triangles
    V = mesh.vertices
    scr = np.stack([(V[:, 0] - lo[0]) / (hi[0] - lo[0]) * 0.998 + 0.001,
                    (hi[1] - V[:, 1]) / (hi[1] - lo[1]) * 0.998 + 0.001], axis=1)
    out = np.full((res, res, 1), -1e9)
    raster_triangles(res, scr, mesh.faces, V[:, 2] * axis_sign, out=out, mode="max")
    return out[..., 0]


def flatten_texture(out, cov, k=6, median=5):
    """Anime cel albedo: the projected drawing reduced to its few real tones (k-means in Lab over
    the covered texels), then median-filtered, so speckle and the drawing's painted shading do not
    double up with the engine's own cel shading. Lines and trims survive as their own tone."""
    from lumina_compiler.skin_transfer import _lab_to_srgb, _srgb_to_lab, kmeans
    lab = _srgb_to_lab(np.clip(out, 0, 1))
    pts = lab[cov]
    if len(pts) < 100:
        return out
    sample = pts[np.linspace(0, len(pts) - 1, min(len(pts), 60000)).astype(int)]
    centres, _ = kmeans(sample, k)
    d = ((lab.reshape(-1, 1, 3) - centres[None]) ** 2).sum(-1)
    flat = centres[np.argmin(d, axis=1)].reshape(lab.shape)
    srgb = np.clip(_lab_to_srgb(flat.reshape(-1, 3)).reshape(lab.shape), 0, 1)
    for c in range(3):
        srgb[..., c] = ndimage.median_filter(srgb[..., c], size=median)
    return srgb


def bake(mesh, front_png, back_png, tex, flat_k=6):
    import xatlas
    vmap, faces, uvs = xatlas.parametrize(mesh.vertices, mesh.faces)
    V, N = mesh.vertices[vmap], mesh.vertex_normals[vmap]
    lo, hi = mesh.vertices.min(0), mesh.vertices.max(0)
    imgs = []
    back_png = back_png or front_png          # no back drawing: the garment's back is its front fabric, mirrored
    for p, mirror in ((front_png, False), (back_png, True)):
        if not p:
            imgs.append(None); continue
        im = np.asarray(Image.open(p).convert("RGBA")).astype(np.float64) / 255.0
        a = im[..., 3] > 0.5
        im[..., 3] = ndimage.binary_erosion(a, iterations=3)     # no anti-aliased background at the rim
        ys, xs = np.nonzero(a)
        imgs.append((im, ys.min(), ys.max(), xs.min(), xs.max(), mirror))
    # texel -> surface point
    from lumina_compiler.raster import raster_triangles
    cov = np.zeros((tex, tex), bool)
    attrs = np.hstack([V, N])
    TX = raster_triangles(tex, uvs, faces, attrs, coverage=cov)
    Pp, Nn = TX[..., :3], TX[..., 3:]
    Dfront, Dback = depth_map(mesh, 1, lo, hi), depth_map(mesh, -1, lo, hi)
    res = Dfront.shape[0]
    pu = np.clip(((Pp[..., 0] - lo[0]) / (hi[0] - lo[0]) * (res - 1)).astype(int), 0, res - 1)
    pv = np.clip(((hi[1] - Pp[..., 1]) / (hi[1] - lo[1]) * (res - 1)).astype(int), 0, res - 1)
    eps = 0.01 * (hi[2] - lo[2]) + 0.002
    vis_f = Pp[..., 2] >= Dfront[pv, pu] - eps
    vis_b = -Pp[..., 2] >= Dback[pv, pu] - eps

    def sample(entry, mirror_x):
        im, y0, y1, x0, x1, mirror = entry
        fx = (Pp[..., 0] - lo[0]) / (hi[0] - lo[0])
        if mirror:
            fx = 1.0 - fx
        fy = (hi[1] - Pp[..., 1]) / (hi[1] - lo[1])
        px = np.clip((x0 + fx * (x1 - x0)).astype(int), 0, im.shape[1] - 1)
        py = np.clip((y0 + fy * (y1 - y0)).astype(int), 0, im.shape[0] - 1)
        c = im[py, px]
        return c[..., :3], c[..., 3]

    out = np.zeros((tex, tex, 3)); wsum = np.zeros((tex, tex))
    cf, af = sample(imgs[0], False)
    wf = np.clip(Nn[..., 2], 0, 1) ** 0.5 * vis_f * (af > 0.5)
    out += cf * wf[..., None]; wsum += wf
    if imgs[1] is not None:
        cb, ab = sample(imgs[1], True)
        # a back-facing outer surface the depth test misses (folds self-occlude from straight
        # behind) still takes the back drawing rather than the interior fill
        wb = np.clip(-Nn[..., 2], 0, 1) ** 0.5 * (vis_b | (-Nn[..., 2] > 0.35)) * (ab > 0.5)
        out += cb * wb[..., None]; wsum += wb
    # side faces: whichever view sees them, lightly
    side = (wsum < 1e-3) & cov
    if side.any():
        ws = (vis_f | ~vis_b).astype(float) * (af > 0.5)
        out[side] += (cf * ws[..., None])[side]; wsum[side] += ws[side]
    # hidden / inner surfaces: the garment's own deep tone (darkest decile of the front drawing)
    im0, y0, y1, x0, x1, _ = imgs[0]
    garment_px = im0[y0:y1, x0:x1][im0[y0:y1, x0:x1, 3] > 0.5][:, :3]
    garment_px @ [0.3, 0.59, 0.11]
    # the lining of a double-walled generated shell: the fabric itself, a shade down (a darker
    # lining speckles through wherever the two walls cross)
    deep = np.median(garment_px, axis=0) * 0.88
    filled = wsum > 1e-3
    out[filled] /= wsum[filled][:, None]
    out[~filled & cov] = deep
    if flat_k:
        out = flatten_texture(out, cov, flat_k)
    elif MEDIAN > 1:
        # the drawing's fine ink and crease flecks, projected onto a 3D fold they do not match,
        # read as speckle under cel shading: a light median keeps the colours and real seams
        for c in range(3):
            out[..., c] = ndimage.median_filter(out[..., c], size=MEDIAN)
    # dilate into gutters so mip/bilinear never samples black
    _d, (iy, ix) = ndimage.distance_transform_edt(~cov, return_indices=True)
    out = out[iy, ix]
    img = Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8))
    return vmap, faces, uvs, img, float(filled.sum()) / max(1, cov.sum())


# ------------------------------------------------------------------------------------------ main

def main():
    import trimesh
    ap = argparse.ArgumentParser(epilog="Alternatively: fit_garment.py --recipe fit.yaml --out parts.glb")
    ap.add_argument("--base", required=True)
    ap.add_argument("--figure", required=True)
    ap.add_argument("--mask", required=True)
    ap.add_argument("--names", required=True)
    ap.add_argument("--garment", action="append", required=True, help="name=mesh.glb:front.png[:back.png]")
    ap.add_argument("--loose", action="append", default=[], help="garments whose hem must not follow the legs")
    ap.add_argument("--tpose", action="append", default=[], help="garments drawn on a T-posed mannequin (run with --arm-deg 0)")
    ap.add_argument("--under", action="append", default=[],
                    help="fitted-garment .glb worn beneath these garments (also pushed out over; same arm pose)")
    ap.add_argument("--along-arm", dest="along_arm", action="append", default=[],
                    help="pair items drawn hanging that point along the arm in T-pose (gloves)")
    ap.add_argument("--legs", action="append", default=[], help="trousers whose legs move onto the base's legs")
    ap.add_argument("--fit-gap", dest="fit_gap_raw", action="append", default=[],
                    help="name=metres: how close a --fitted garment is pulled to the skin (default 0.02)")
    ap.add_argument("--fitted", action="append", default=[], help="garments shrink-wrapped onto the body")
    ap.add_argument("--clear", action="append", default=[], help="name=metres of clearance over the skin (layering)")
    ap.add_argument("--hung", action="append", default=[], help="garments the drawing hides below (hang to the ankles)")
    ap.add_argument("--pair", action="append", default=["gloves", "boots", "shoes", "socks"],
                    help="garments worn as a pair (one per hand/foot)")
    ap.add_argument("--arm-deg", default="auto")
    ap.add_argument("--tex", type=int, default=2048)
    ap.add_argument("--glove-len", dest="glove_len", type=float, default=0.7, help="along-arm length factor")
    ap.add_argument("--over", action="append", default=[],
                    help="garments pushed out over the layers listed before them (belts, boots over trousers)")
    ap.add_argument("--no-cull", dest="no_cull", action="store_true", help="skip covered-layer culling (quick previews)")
    ap.add_argument("--cover-dist", dest="cover_dist", type=float, default=0.04,
                    help="an inner face is culled when an outer garment lies within this distance along its normal")
    ap.add_argument("--keep-layer", dest="keep_layer", action="append", default=[],
                    help="inner garments never culled by the ones over them")
    ap.add_argument("--smooth", type=int, default=0, help="Taubin smoothing iterations on the generated mesh (0 = off)")
    ap.add_argument("--flat", type=int, default=0, help="flatten the projected texture to this many tones (0 = off)")
    ap.add_argument("--faces", type=int, default=40000)
    ap.add_argument("--out", required=True)
    argv = sys.argv[1:]
    if argv[:1] == ["--recipe"]:
        from fit_recipe import fit_arguments
        if len(argv) < 2:
            ap.error("--recipe needs a YAML file")
        try:
            argv = fit_arguments(argv[1]) + argv[2:]
        except (OSError, ValueError) as exc:
            ap.error(str(exc))
    a = ap.parse_args(argv)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    a.clearance = {k: float(v) for k, v in (c.split("=", 1) for c in a.clear)}
    a.fit_gap = {k: float(v) for k, v in (c.split("=", 1) for c in a.fit_gap_raw)}
    base = load_base(a.base)
    fig = np.asarray(Image.open(a.figure).convert("RGB")).astype(np.float64) / 255.0
    masks = np.load(a.mask) > 0
    names = json.load(open(a.names))
    fl, bl = figure_landmarks(fig, masks, names), base_landmarks(base)
    arm = measure_arm_deg(masks, names, fl, bl, base) if a.arm_deg == "auto" else float(a.arm_deg)
    D = pose_arms(base, arm)
    Pp, _M = skin(base["P"], base["W"], D)
    Np = np.einsum("vab,vb->va", _M[:, :3, :3], base["N"])
    Np /= np.maximum(np.linalg.norm(Np, axis=1, keepdims=True), 1e-9)
    # layering: garments already fitted beneath these count as skin for the push-out
    Pc, Nc = Pp, Np
    for u in a.under:
        um = trimesh.load(u, force="mesh")
        if a.arm_deg not in ("0", "0.0"):
            raise SystemExit("--under needs --arm-deg 0 (garments are stored in rest pose)")
        Pc = np.vstack([Pc, um.vertices]); Nc = np.vstack([Nc, um.vertex_normals])
    hand_span = float(abs(base["Wj"][base["joints"].index("leftHand")][0, 3])) if "leftHand" in base["joints"] else 0.7
    ankle = float(base["Wj"][base["joints"].index("leftFoot")][1, 3]) if "leftFoot" in base["joints"] else 0.08
    leg_cols = sorted({j for b in LEG_BONES if b in base["subtree"] for j in base["subtree"][b]})
    report = {"arm_deg": round(arm, 1), "figure": fl, "base": bl, "garments": {}}
    b = GlbBuilder()
    nodes = [{"name": k, "translation": [float(x) for x in base["Wj"][i][:3, 3]]} for i, k in enumerate(base["joints"])]
    meshes, materials, textures, images = [], [], [], []
    recs = []
    for spec in a.garment:
        gname, rest = spec.split("=", 1)
        parts = rest.split(":")
        mesh_p, front_p, back_p = parts[0], parts[1], parts[2] if len(parts) > 2 else None
        if gname not in names:
            raise SystemExit("no mask named %s (have %s)" % (gname, names))
        m = trimesh.load(mesh_p, force="mesh")
        if len(m.faces) > a.faces:
            m = m.simplify_quadric_decimation(face_count=a.faces)
        if a.smooth:
            # generated surfaces are lumpy; every bump becomes a cel-shading fleck and an inner-ink
            # crease. Taubin smoothing removes them without shrinking the garment.
            trimesh.smoothing.filter_taubin(m, lamb=0.5, nu=-0.53, iterations=a.smooth)
        m.update_faces(m.nondegenerate_faces(height=1e-7))     # decimation slivers break outline normals
        m.update_faces(m.unique_faces())
        m.remove_unreferenced_vertices()
        # drop specks (keep pieces with >= 2% of the faces)
        comps = m.split(only_watertight=False)
        if len(comps) > 1:
            big = max(len(c.faces) for c in comps)
            m = trimesh.util.concatenate([c for c in comps if len(c.faces) >= 0.02 * big])
        gmask = masks[names.index(gname)]
        lab, nb = ndimage.label(ndimage.binary_opening(gmask, iterations=2))
        sizes = ndimage.sum(gmask, lab, range(1, nb + 1)) if nb else []
        blobs = [lab == (i + 1) for i in range(nb) if sizes[i] >= 0.25 * max(sizes)]
        # a pair drawn as one piece (one glove) but worn on two hands: one copy per blob, the
        # second mirrored; a mesh that already holds both pieces is placed over the whole mask
        copies = [(gmask, False)]
        if gname in a.pair and len(blobs) == 2:
            # one item per hand / foot: the mesh's largest piece, the second copy mirrored
            pieces = sorted(m.split(only_watertight=False), key=lambda c: -len(c.faces))
            # one item (the largest piece, which also takes the texture) placed on each side, the
            # second mirrored; snap_pair then centres each on its own hand or foot
            m = pieces[0]
            # a generated pair often comes out as one connected piece: two items side by side
            # with a sliver between them. Cut down the middle and keep the larger half.
            xs_ = m.vertices[:, 0]
            hist, edges = np.histogram(xs_, bins=40)
            mid = len(hist) // 2
            gap = int(np.argmin(hist[mid - 8: mid + 8])) + mid - 8
            if hist[gap] < 0.25 * np.median(hist[hist > 0]):
                cut = 0.5 * (edges[gap] + edges[gap + 1])
                fc = m.vertices[m.faces][:, :, 0].mean(1)
                left, right = fc < cut, fc >= cut
                keep = left if left.sum() >= right.sum() else right
                m = trimesh.Trimesh(m.vertices, m.faces[keep], process=False)
                m.remove_unreferenced_vertices()
            blobs.sort(key=lambda b_: np.nonzero(b_.any(0))[0].mean())
            copies = [(blobs[0], False), (blobs[1], True)]
        vmap, faces, uvs, img, coverage = bake(m, front_p, back_p, a.tex, a.flat)
        parts_out = []
        for sub, mirror in copies:
            mm = m.copy()
            if gname in a.along_arm:
                # drawn hanging (fingers down); in the T-pose the hand points along the arm, out to
                # the side: turn the item so fingers point to -X (it is mirrored for the other hand)
                c0 = mm.vertices.mean(0)
                R = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])   # -Y -> -X
                mm.vertices = (mm.vertices - c0) @ R.T + c0
            if mirror:
                mm.vertices[:, 0] *= -1.0
                mm.faces = mm.faces[:, ::-1]
            Vplaced, scale = place(mm, sub, fl, bl, Pp, ankle if gname in a.hung else None,
                                   hand_span if gname in a.tpose else None, bl["chin"] - 0.015)
            if gname in a.along_arm:
                # after the turn the item's length runs along X: size it by the drawing's blob
                # (its height is the glove's length, its width the glove's thickness)
                ys_, xs_ = np.nonzero(sub)
                sw = world_scale(fl, bl)
                # the drawing's blob runs from fingertips up the forearm; the mesh's own length
                # includes the hand, so the gauntlet reaches about two thirds of that
                L, Wd = (np.ptp(ys_) + 1) * sw * a.glove_len, (np.ptp(xs_) + 1) * sw
                ext = np.ptp(mm.vertices, axis=0)
                k = np.array([L / max(ext[0], 1e-6), Wd / max(ext[1], 1e-6), 0.0])
                k[2] = 0.5 * (k[0] + k[1])
                c0 = mm.vertices.mean(0)
                Vplaced = (mm.vertices - c0) * k + c0
            pair_side = None
            if gname in a.pair and len(copies) == 2:
                pair_side = "left" if Vplaced[:, 0].mean() > 0 else "right"
                Vplaced = snap_pair(Vplaced, gname, base, D, pair_side, gname in a.along_arm)
            if gname in a.legs:
                Vplaced = align_legs(Vplaced, base, D)
            if gname in a.fitted:
                crotch_y = (float(np.einsum("ab,b->a", D[base["joints"].index("leftUpperLeg")],
                                            base["Wj"][base["joints"].index("leftUpperLeg")][:, 3])[1]) - 0.06
                            if "leftUpperLeg" in base["joints"] else None)
                Vplaced = shrink_wrap(Vplaced, Pp, Np, mm.faces, max_gap=a.fit_gap.get(gname, 0.02), crotch=crotch_y)
            # only a garment that sits over another (a belt over the shirt, boots over trousers)
            # is pushed out over the layers fitted before it; a loose shell like a coat clears the
            # skin only (pushing a double-walled shell over a shirt turns it inside out), and the
            # layers it covers are culled instead
            crotch_y = (float(np.einsum("ab,b->a", D[base["joints"].index("leftUpperLeg")],
                                        base["Wj"][base["joints"].index("leftUpperLeg")][:, 3])[1]) - 0.06
                        if "leftUpperLeg" in base["joints"] else None)
            if gname in a.over:
                Vplaced = push_out(Vplaced, Pc, Nc, margin=a.clearance.get(gname, 0.006), faces=mm.faces, crotch=crotch_y)
            else:
                Vplaced = push_out(Vplaced, Pp, Np, margin=a.clearance.get(gname, 0.006), faces=mm.faces, crotch=crotch_y)
            full, J, Wt = bone_weights(Vplaced, mm.faces, base, D, leg_cols if gname in a.loose else None,
                                       pair_side=pair_side)
            # a generated pair of trouser legs (or boots) is often joined by thin webbing between
            # the legs; any triangle whose corners follow opposite legs would tear into a sheet
            # when the legs part, so it goes
            side_of = np.zeros(len(base["joints"]), int)
            for b_, sv in (("leftUpperLeg", 1), ("rightUpperLeg", 2)):
                if b_ in base["subtree"]:
                    side_of[base["subtree"][b_]] = sv
            dom = J[np.arange(len(J)), np.argmax(Wt, axis=1)]
            sides = side_of[dom][mm.faces]
            web = (sides == 1).any(1) & (sides == 2).any(1)
            if "leftUpperLeg" in base["joints"]:
                # the crotch seam is legitimately weighted to both thighs: only well below it does
                # a triangle joining the two legs have to be webbing
                knee_y = float(np.einsum("ab,b->a", D[base["joints"].index("leftLowerLeg")],
                                         base["Wj"][base["joints"].index("leftLowerLeg")][:, 3])[1])
                web &= (Vplaced[mm.faces][..., 1] < knee_y + 0.08).all(1)
            if web.any():
                print("%s: webbing cut removes %d faces" % (gname, int(web.sum())), flush=True)
                keep_f = ~web
                mm.faces = mm.faces[keep_f]
                fmask = np.isin(np.arange(len(faces)), np.nonzero(keep_f)[0]) if len(faces) == len(keep_f) else None
                if fmask is not None:
                    faces = faces[fmask]
            if os.environ.get("FIT_DEBUG"):
                tr = cKDTree(Pp); dd, ii = tr.query(Vplaced, k=1)
                dep = np.einsum("ij,ij->i", Vplaced - Pp[ii], Np[ii])
                print("%s: %d of %d vertices inside the skin (depth<0), %d within 4 mm" % (
                    gname, int((dep < 0).sum()), len(dep), int((dep < 0.004).sum())), flush=True)
            Minv = np.linalg.inv(D)                               # unpose: posed -> rest
            Mv = np.einsum("vj,jab->vab", full, Minv)
            Vrest = np.einsum("vab,vb->va", Mv[:, :3, :3], Vplaced) + Mv[:, :3, 3]
            tm = trimesh.Trimesh(Vrest, mm.faces, process=False)
            area = tm.area_faces
            if (area < 1e-10).any():                      # pushed / wrapped into slivers
                if len(faces) == len(area):
                    faces = faces[area >= 1e-10]          # the UV-atlas triangles go with them
                mm.faces = mm.faces[area >= 1e-10]
                tm = trimesh.Trimesh(Vrest, mm.faces, process=False)
            Nrest = np.array(tm.vertex_normals)
            bad_n = ~np.isfinite(Nrest).all(1) | (np.linalg.norm(Nrest, axis=1) < 0.5)
            if bad_n.any():
                Nrest[bad_n] = [0.0, 0.0, 1.0]
            f2 = faces[:, ::-1] if mirror else faces
            parts_out.append((Vrest[vmap], Nrest[vmap], J[vmap], Wt[vmap], f2))
        # drop vertices no triangle uses any more (a cut leaves them without a normal)
        compact = []
        for V_, N_, J_, W_, f_ in parts_out:
            used = np.unique(f_)
            remap = np.full(len(V_), -1); remap[used] = np.arange(len(used))
            compact.append((V_[used], N_[used], J_[used], W_[used], remap[f_], used))
        uvs_parts = [uvs[c[5]] for c in compact]
        parts_out = [c[:5] for c in compact]
        if a.arm_deg in ("0", "0.0"):
            # layering inside one run: garments listed later sit over the ones already fitted
            # (list them inner first: shirt, then coat)
            for p_ in parts_out:
                Pc = np.vstack([Pc, p_[0]]); Nc = np.vstack([Nc, p_[1]])
        off = np.cumsum([0] + [len(p_[0]) for p_ in parts_out])
        V2 = np.vstack([p_[0] for p_ in parts_out]); N2 = np.vstack([p_[1] for p_ in parts_out])
        J2 = np.vstack([p_[2] for p_ in parts_out]); W2 = np.vstack([p_[3] for p_ in parts_out])
        uvs = np.vstack(uvs_parts)
        faces = np.vstack([p_[4] + o for p_, o in zip(parts_out, off[:-1])])
        Vrest = V2
        recs.append({"gname": gname, "V": V2, "N": N2, "J": J2, "W": W2, "uvs": uvs, "faces": faces,
                     "img": img, "coverage": coverage, "scale": scale})
    # covered layers: a face of an inner garment whose outward ray meets an outer garment within
    # --cover-dist can never be seen, and is exactly where it would poke through (a shirt inside a coat)
    if a.arm_deg in ("0", "0.0") and len(recs) > 1 and not a.no_cull:
        for i, inner in enumerate(recs[:-1]):
            outer = [trimesh.Trimesh(r["V"], r["faces"], process=False) for r in recs[i + 1:]]
            outer = trimesh.util.concatenate(outer) if len(outer) > 1 else outer[0]
            if inner["gname"] in a.keep_layer:
                continue
            fv = inner["V"][inner["faces"]]
            cen = fv.mean(1)
            fn = np.cross(fv[:, 1] - fv[:, 0], fv[:, 2] - fv[:, 0])
            fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
            covered = np.zeros(len(cen), bool)
            for sgn in (1.0, -1.0):               # faces of a double-walled shell point both ways
                loc, ri, _ = outer.ray.intersects_location(cen + sgn * fn * 0.002, sgn * fn, multiple_hits=False)
                np.zeros(len(cen), bool)
                d = np.full(len(cen), np.inf)
                d[ri] = np.linalg.norm(loc - cen[ri], axis=1)
                covered |= d < a.cover_dist
            # only faces covered both ways (or covered outward) go: what faces the body is the lining
            keep = ~covered
            before = len(inner["faces"])
            inner["faces"] = inner["faces"][keep]
            used = np.unique(inner["faces"])
            remap = np.full(len(inner["V"]), -1); remap[used] = np.arange(len(used))
            for k in ("V", "N", "J", "W", "uvs"):
                inner[k] = inner[k][used]
            inner["faces"] = remap[inner["faces"]]
            print("%s: %d of %d faces covered by outer layers, removed" % (inner["gname"], before - len(inner["faces"]), before), flush=True)
    for r in recs:
        gname, V2, N2, J2, W2, uvs, faces, img = r["gname"], r["V"], r["N"], r["J"], r["W"], r["uvs"], r["faces"], r["img"]
        Vrest = V2
        buf = io.BytesIO(); img.save(buf, format="PNG")
        images.append({"name": gname, "mimeType": "image/png", "bufferView": b.add_bytes(buf.getvalue())})
        textures.append({"source": len(images) - 1, "sampler": 0})
        materials.append({"name": "garment_%s_CLOTH" % gname, "doubleSided": True,
                          "pbrMetallicRoughness": {"baseColorTexture": {"index": len(textures) - 1},
                                                   "metallicFactor": 0.0, "roughnessFactor": 1.0}})
        prim = {"attributes": {"POSITION": b.add_accessor(V2.astype(np.float32), ARRAY_BUFFER, with_bounds=True),
                               "NORMAL": b.add_accessor(N2.astype(np.float32), ARRAY_BUFFER),
                               "TEXCOORD_0": b.add_accessor(uvs.astype(np.float32), ARRAY_BUFFER),
                               "JOINTS_0": b.add_accessor(J2, ARRAY_BUFFER),
                               "WEIGHTS_0": b.add_accessor(W2, ARRAY_BUFFER)},
                "indices": b.add_accessor(faces.reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER),
                "material": len(materials) - 1, "mode": 4}
        meshes.append({"name": "garment_%s" % gname, "primitives": [prim]})
        img.save(os.path.splitext(a.out)[0] + "_%s_albedo.png" % gname)
        report["garments"][gname] = {"faces": int(len(faces)), "scale": [round(x, 4) for x in r["scale"]],
                                     "texture_coverage": round(r["coverage"], 3),
                                     "bbox_rest": [np.round(Vrest.min(0), 3).tolist(), np.round(Vrest.max(0), 3).tolist()]}
        print(gname, report["garments"][gname], flush=True)
    ibm = np.stack([np.linalg.inv(np.array([[1, 0, 0, t[0]], [0, 1, 0, t[1]], [0, 0, 1, t[2]], [0, 0, 0, 1]],
                                           float)).T.reshape(16) for t in (n["translation"] for n in nodes)])
    root = len(nodes)
    mesh_nodes = []
    for i in range(len(meshes)):
        mesh_nodes.append(len(nodes) + 1 + i)
    doc = {"asset": {"version": "2.0", "generator": "lumina fit_garment"}, "scene": 0,
           "scenes": [{"nodes": [root] + mesh_nodes}],
           "nodes": nodes + [{"name": "garment_joints", "children": list(range(len(base["joints"])))}] +
                    [{"name": m["name"], "mesh": i, "skin": 0} for i, m in enumerate(meshes)],
           "meshes": meshes, "materials": materials, "textures": textures, "images": images,
           "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
           "skins": [{"joints": list(range(len(base["joints"]))),
                      "inverseBindMatrices": b.add_accessor(ibm.astype(np.float32), None, type_override="MAT4")}],
           "extras": {"lumina_garments": {"frame": "lumina +Z facing, base rest pose (T), metres",
                                          "joint_names": "humanoid bone names", "report": report}}}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    open(a.out, "wb").write(b.finish(doc))
    json.dump(report, open(os.path.splitext(a.out)[0] + "_report.json", "w"), indent=1, default=float)
    print("arm %.1f deg -> %s" % (arm, a.out))


if __name__ == "__main__":
    main()
