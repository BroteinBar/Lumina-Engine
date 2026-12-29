# SPDX-License-Identifier: MPL-2.0
"""Stage 3c: the face, taken from the drawing itself.

An image-to-3D texture paints the face at a few dozen texels — eyes and mouth smear — and a
per-triangle face/hair split leaves a sawtooth seam that the compiler (rightly) inks. But the A-pose
reference *is* a crisp front drawing of that face, and the mesh was built to match its silhouette.
So:

1. register: find the scale and offset that lay the mesh's front silhouette over the drawing's alpha;
2. face mask: in the drawing, the face is the skin-coloured region around the cheeks, holes filled
   (eyes, brows, mouth are enclosed by skin), within the head;
3. cut: each vertex that is the front-most surface at its pixel (a front z-buffer — generated heads
   often hang bang strands over recessed eye sockets, and what the drawing shows there is what the
   front camera sees) takes the mask value there, lightly smoothed over the surface; the mesh is cut
   along the 0.5 iso-line (marching triangles), so the face border is a smooth curve following the
   drawn jaw and hairline, not triangle edges; the head is cut from the body the same way at the chin;
   the face's interior vertices are then relaxed into a smooth surface (sockets and strand tips
   flattened), boundary fixed;
4. face texture: the Face material gets its own image — the drawing's face, upscaled — and planar
   front-projected UVs (every face triangle is front-visible by construction). Besides the linework,
   this gives the face one compact UV chart, which the compiler's face-SDF bake needs: generated
   atlases scatter the face over many small islands;
5. front bake: the drawing is also baked into the (upscaled) atlas wherever the rest of the head is
   seen from the front, feathered by the surface's angle to the camera, so the front hair shows the
   drawn bangs rather than the generator's own idea of them (it often paints its eyes a little off
   the drawn ones, onto what is now hair).
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage

from .auto_rig import adjacency, weld
from .landmarks import silhouette

FACE, HAIR, BODY = 0, 1, 2


class Projection:
    """Front orthographic mesh -> drawing pixel mapping: px = cx + x * s, py = bottom - y * s."""

    def __init__(self, s: float, cx: float, bottom: float):
        self.s, self.cx, self.bottom = s, cx, bottom

    def __call__(self, p: np.ndarray) -> np.ndarray:
        return np.stack([self.cx + p[..., 0] * self.s, self.bottom - p[..., 1] * self.s], axis=-1)


def register(pos: np.ndarray, tris: np.ndarray, alpha: np.ndarray, head_y: float) -> Tuple[Projection, float]:
    """Best Projection (by silhouette IoU over the head and shoulders) and that IoU."""
    m = alpha > 128
    ys, xs = np.nonzero(m)
    top, bot = float(ys.min()), float(ys.max())
    H = float(pos[:, 1].max())
    base_s = (bot - top) / H
    band = (ys > top + 0.3 * (bot - top)) & (ys < top + 0.55 * (bot - top))
    base_cx = float(np.median(xs[band]))
    y_cut = int(round(bot - (head_y - 0.12 * H) * base_s))
    best = (Projection(base_s, base_cx, bot), -1.0)
    for ds in (0.98, 0.99, 1.0, 1.01, 1.02):
        s = base_s * ds
        sil, sc, xm = silhouette(pos, tris, grid=int(round(H * s)), h=H)
        for dx in range(-8, 9):
            for dy in range(-4, 5):
                proj = Projection(s, base_cx + dx, bot + dy)
                o = np.zeros_like(m)
                rr, cc = np.nonzero(sil)
                px = np.round(proj.cx + (xm + (cc + 0.5) / sc) * s).astype(int)
                py = np.round(proj.bottom - (H - (rr + 0.5) / sc) * s).astype(int)
                ok = (px >= 0) & (px < m.shape[1]) & (py >= 0) & (py < m.shape[0])
                o[py[ok], px[ok]] = True
                a, b = m[:y_cut], o[:y_cut]
                iou = float((a & b).sum()) / max(float((a | b).sum()), 1.0)
                if iou > best[1]:
                    best = (proj, iou)
    return best


def face_mask(rgb: np.ndarray, alpha: np.ndarray, proj: Projection, joints: Dict[str, np.ndarray]) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Bool image mask of the drawn face, plus evidence."""
    head_y, top_y, eye_y = float(joints["head"][1]), float(joints["headTop"][1]), float(joints["eye"][1])
    cx = float(joints["head"][0])
    hh = top_y - head_y
    # cheek window: below the eyes, above the chin, near the centre line
    c0 = proj(np.array([cx - 0.18 * hh, eye_y - 0.10 * hh]))
    c1 = proj(np.array([cx + 0.18 * hh, head_y + 0.18 * hh]))
    x0, x1 = sorted((int(c0[0]), int(c1[0])))
    y0, y1 = sorted((int(c0[1]), int(c1[1])))
    patch = rgb[y0:y1 + 1, x0:x1 + 1].reshape(-1, 3).astype(np.float64)
    skin = np.median(patch, axis=0)
    dist = np.linalg.norm(rgb.astype(np.float64) - skin, axis=2)
    head_top_px = int(proj(np.array([cx, top_y]))[1])
    neck_px = int(proj(np.array([cx, head_y - 0.05 * hh]))[1])
    region = np.zeros(dist.shape, dtype=bool)
    region[max(head_top_px, 0):max(neck_px, 0)] = True
    skin_m = (dist < 42.0) & region & (alpha > 128)
    lab, _n = ndimage.label(skin_m)
    seed = lab[(y0 + y1) // 2, (x0 + x1) // 2]
    if seed == 0:
        vals, counts = np.unique(lab[y0:y1 + 1, x0:x1 + 1], return_counts=True)
        counts[vals == 0] = 0
        seed = int(vals[np.argmax(counts)])
    face = ndimage.binary_fill_holes(lab == seed)
    # a closing bridges the eyes and brows where they break the skin's outline at the temples
    face = ndimage.binary_fill_holes(ndimage.binary_closing(face, iterations=4)) & region
    ys, xs = np.nonzero(face)
    return face, {"skin_rgb": [round(float(v), 1) for v in skin], "pixels": int(face.sum()),
                  "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None}


def vertex_normals(pos: np.ndarray, tris: np.ndarray) -> np.ndarray:
    n = np.zeros_like(pos)
    p = pos[tris]
    fn = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    for k in range(3):
        np.add.at(n, tris[:, k], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def cut_iso(pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, f: np.ndarray, iso: float):
    """Split every triangle the iso-line of per-vertex `f` crosses (marching triangles). New
    vertices sit on the crossed edges, shared by the triangles on both sides; returns
    (pos, uv, tris, f) with f set exactly to `iso` on the new vertices."""
    # a vertex exactly on the iso value would put a new vertex on top of it (zero-area slivers):
    # nudge such vertices off the line first
    f = np.where(np.abs(f - iso) < 1e-7, iso + 1e-7, f)
    side = f >= iso
    s = side[tris]
    cross = s.any(axis=1) & ~s.all(axis=1)
    new_pos, new_uv, new_f = [pos], [uv], [f]
    edge_vert: Dict[Tuple[int, int], int] = {}
    n = len(pos)

    def edge(a: int, b: int) -> int:
        nonlocal n
        key = (min(a, b), max(a, b))
        if key not in edge_vert:
            fa, fb = f[key[0]], f[key[1]]
            t = (iso - fa) / (fb - fa) if fb != fa else 0.5
            new_pos.append(pos[key[0]] + (pos[key[1]] - pos[key[0]]) * t)
            new_uv.append(uv[key[0]] + (uv[key[1]] - uv[key[0]]) * t)
            new_f.append(np.array([iso]))
            edge_vert[key] = n
            n += 1
        return edge_vert[key]

    out = [tris[~cross]]
    for tri in tris[cross]:
        sd = side[tri]
        # rotate so vertex 0 is the one alone on its side
        k = int(np.nonzero(sd != (sd.sum() >= 2))[0][0]) if sd.sum() in (1, 2) else 0
        a, b, c = tri[k], tri[(k + 1) % 3], tri[(k + 2) % 3]
        ab, ac = edge(a, b), edge(a, c)
        out.append(np.array([[a, ab, ac], [ab, b, c], [ab, c, ac]]))
    pos2 = np.vstack([new_pos[0]] + [np.asarray(v).reshape(1, 3) for v in new_pos[1:]]) if len(new_pos) > 1 else pos
    uv2 = np.vstack([new_uv[0]] + [np.asarray(v).reshape(1, 2) for v in new_uv[1:]]) if len(new_uv) > 1 else uv
    f2 = np.concatenate(new_f)
    return pos2, uv2, np.concatenate(out).astype(np.int64), f2


def front_depth(pos: np.ndarray, tris: np.ndarray, proj: Projection, shape: Tuple[int, int]) -> np.ndarray:
    """Max z (nearest to a +Z camera) per drawing pixel over the given triangles; -inf where empty."""
    zb = np.full(shape, -np.inf)
    p = proj(pos)
    for t in tris:
        q = p[t]
        x0, y0 = np.floor(q.min(axis=0)).astype(int)
        x1, y1 = np.ceil(q.max(axis=0)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, shape[1] - 1), min(y1, shape[0] - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = q
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
        w1 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        z = w0 * pos[t[0], 2] + w1 * pos[t[1], 2] + w2 * pos[t[2], 2]
        sub = zb[y0:y1 + 1, x0:x1 + 1]
        np.maximum(sub, np.where(inside, z, -np.inf), out=sub)
    return zb


def relax(pos: np.ndarray, tris: np.ndarray, region_tris: np.ndarray, iterations: int = 12) -> np.ndarray:
    """Laplacian-smooth the vertices interior to `region_tris` (welded), its border held fixed."""
    wpos, inv = weld(pos)
    wt = inv[tris]
    in_region = np.zeros(len(wpos), dtype=bool)
    in_region[wt[region_tris].reshape(-1)] = True
    outside = np.zeros(len(wpos), dtype=bool)
    outside[wt[~region_tris].reshape(-1)] = True
    movable = in_region & ~outside
    A = adjacency(wt, len(wpos))
    q = wpos.copy()
    for _ in range(iterations):
        q[movable] = 0.5 * q[movable] + 0.5 * (A @ q)[movable]
    return q[inv]


def bake_front(atlas: np.ndarray, pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, region: np.ndarray,
               drawing_rgb: np.ndarray, proj: Projection, zb: np.ndarray, scale: int = 2) -> Tuple[np.ndarray, int]:
    """Atlas upscaled by `scale` with the drawing baked over the triangles in `region` where they
    face the front camera and are visible to it; returns (atlas, texels written)."""
    big = np.asarray(Image.fromarray(atlas).resize((atlas.shape[1] * scale, atlas.shape[0] * scale), Image.LANCZOS)).astype(np.float64)
    h, w = big.shape[:2]
    nrm = vertex_normals(pos, tris)
    dr = drawing_rgb.astype(np.float64)
    written = 0
    for t in tris[region]:
        q = uv[t] * np.array([w, h])
        x0, y0 = np.floor(q.min(axis=0)).astype(int)
        x1, y1 = np.ceil(q.max(axis=0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w - 1), min(y1, h - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = q
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
        w1 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -0.02) & (w1 >= -0.02) & (w2 >= -0.02)
        if not inside.any():
            continue
        bw = np.stack([w0[inside], w1[inside], w2[inside]], axis=1)
        p3 = bw @ pos[t]
        n3 = bw @ nrm[t]
        n3 /= np.maximum(np.linalg.norm(n3, axis=1, keepdims=True), 1e-9)
        pp = proj(p3)
        xi = np.clip(np.round(pp[:, 0]).astype(int), 0, dr.shape[1] - 1)
        yi = np.clip(np.round(pp[:, 1]).astype(int), 0, dr.shape[0] - 1)
        vis = p3[:, 2] >= zb[yi, xi] - 0.006
        a = np.clip((n3[:, 2] - 0.15) / 0.35, 0.0, 1.0) * vis
        if not a.any():
            continue
        ty, tx = (ys[inside] - 0.5).astype(int), (xs[inside] - 0.5).astype(int)
        big[ty, tx] = big[ty, tx] * (1.0 - a[:, None]) + dr[yi, xi] * a[:, None]
        written += int((a > 0).sum())
    return np.clip(big, 0, 255).astype(np.uint8), written


def split_by_drawing(pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, drawing: Image.Image,
                     joints: Dict[str, np.ndarray], atlas: np.ndarray = None, face_size: int = 512) -> Dict[str, Any]:
    """Cut the mesh into Face / Hair / Body along smooth curves taken from the drawing, and bake
    the drawing over the front of the head. Returns new pos, uv, tris, per-triangle labels, the
    baked atlas and a report."""
    rgba = np.asarray(drawing.convert("RGBA"))
    rgb, alpha = rgba[..., :3], rgba[..., 3]
    proj, iou = register(pos, tris, alpha, float(joints["head"][1]))
    mask, ev = face_mask(rgb, alpha, proj, joints)
    if ev["bbox"] is None or ev["pixels"] < 200:
        raise ValueError("no face found in the drawing")
    soft = ndimage.gaussian_filter(mask.astype(np.float64), 1.5)
    # chin: the face mask's lowest row, back in mesh units; the head/body cut sits just below it
    chin_y = (proj.bottom - ev["bbox"][3]) / proj.s
    cut_y = chin_y - 0.01
    # 1) head / body at the chin
    pos, uv, tris, _f = cut_iso(pos, uv, tris, pos[:, 1] - cut_y, 0.0)
    # 2) face / rest of head along the drawing's face border
    head_tris = tris[pos[tris][:, :, 1].mean(axis=1) > cut_y]
    zb = front_depth(pos, head_tris, proj, soft.shape)
    px = proj(pos)
    xi = np.clip(np.round(px[:, 0]).astype(int), 0, soft.shape[1] - 1)
    yi = np.clip(np.round(px[:, 1]).astype(int), 0, soft.shape[0] - 1)
    visible = pos[:, 2] >= zb[yi, xi] - 0.006
    fv = np.where(visible & (pos[:, 1] >= cut_y - 1e-6), soft[yi, xi], 0.0)
    wpos, inv = weld(pos)
    A = adjacency(inv[tris], len(wpos))
    fw = np.zeros(len(wpos))
    np.maximum.at(fw, inv, fv)
    for _ in range(2):
        fw = 0.5 * fw + 0.5 * (A @ fw)
    pos, uv, tris, f = cut_iso(pos, uv, tris, fw[inv], 0.5)
    cen_f = f[tris].mean(axis=1)
    cen_y = pos[tris][:, :, 1].mean(axis=1)
    labels = np.full(len(tris), BODY, dtype=np.int64)
    labels[cen_y > cut_y] = HAIR
    labels[(cen_f > 0.5) & (cen_y > cut_y)] = FACE
    pos = relax(pos, tris, labels == FACE)
    baked, written = (None, 0)
    if atlas is not None:
        head = pos[tris][:, :, 1].mean(axis=1) > cut_y
        zb2 = front_depth(pos, tris[head], proj, soft.shape)
        baked, written = bake_front(atlas, pos, uv, tris, head & (labels != FACE), rgb, proj, zb2)
    # face texture: the drawing's face with a margin (outline, hairline), upscaled; planar UVs
    x0, y0, x1, y1 = ev["bbox"]
    pad = int(0.2 * max(x1 - x0, y1 - y0))
    x0, y0, x1, y1 = max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, rgb.shape[1] - 1), min(y1 + pad, rgb.shape[0] - 1)
    face_tex = Image.fromarray(rgb[y0:y1 + 1, x0:x1 + 1]).resize((face_size, face_size), Image.LANCZOS)
    pp = proj(pos)
    face_uv = np.clip(np.stack([(pp[:, 0] - x0) / (x1 + 1 - x0), (pp[:, 1] - y0) / (y1 + 1 - y0)], axis=1), 0.0, 1.0)
    rep = {"registration_iou": round(iou, 4), "projection": {"px_per_m": round(proj.s, 3), "cx": proj.cx, "bottom": proj.bottom},
           "face_mask": ev, "chin_y": round(float(chin_y), 4), "front_bake_texels": written, "face_crop": [x0, y0, x1, y1],
           "face_texture_upscale": round(face_size / (x1 + 1 - x0), 2),
           "counts": {n: int((labels == i).sum()) for i, n in enumerate(["Face", "Hair", "Body"])}}
    return {"pos": pos, "uv": uv, "tris": tris, "labels": labels, "atlas": baked, "face_mask": mask,
            "face_uv": face_uv, "face_texture": face_tex, "report": rep}
