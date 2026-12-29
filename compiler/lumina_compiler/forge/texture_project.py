# SPDX-License-Identifier: MPL-2.0
"""Stage 3a (Forge v2): silhouette-aligned 2K body texture projection from the multi-view sheets.

Why: the image-to-3D model's own paint is 1024², blotchy, and bakes its own lighting in; the
single-view registration that decides where the drawing lands on the mesh was coarse (v1 reached
IoU 0.8256). The crisp 2D sheets — the front A-pose plus the side and back views — *are* the
character's texture, drawn clean. So the body texture is re-projected from them:

1. register: each sheet is registered to the mesh's silhouette in its own view frame (a fine
   scale/offset search over the whole body, not just the head band);
2. silhouette alignment: the front sheet is then warped row by row (a smooth lateral shift field
   from the two silhouettes' per-row centres) so crisp armour filigree and ink trims land exactly
   on the mesh's own outline — targeting registration IoU > 0.94;
3. project: every front-facing, front-visible mesh texel samples the (warped) front sheet;
   back-facing texels sample the back sheet; side-facing texels sample the side sheet. Weights
   feather by the normal along the view axis, so the seams blend. The upscaled generator atlas is
   the base, so uncovered texels never hole;
4. multi-view silhouette refinement: the side sheet's depth profile and the front/back sheets'
   width profile are compared with the mesh's own, band by band, and each band's silhouette edges
   are pinched onto the drawn ones (smoothed, clamped; band interiors untouched) — the mesh is
   squeezed into the drawn envelope in depth and width, and the single-view jaw/shoulder/hip
   puffiness the image-to-3D model adds comes out.

Everything is deterministic numpy/PIL: no learned segmentation, no extra models.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage

from .landmarks import silhouette


# ------------------------------------------------------------------------------------- view frames

@dataclass
class View:
    """One 2D sheet registered to the mesh.

    A pixel is `cx + (p . axis) * s` horizontally and `bottom - p_y * s` vertically; `depth` is
    the unit vector pointing from the subject towards the camera, so a surface point is visible
    when its depth extent is the nearest along `depth` at its pixel."""
    name: str
    rgb: np.ndarray                 # (h, w, 3) uint8
    alpha: np.ndarray               # (h, w) uint8
    s: float
    cx: float
    bottom: float
    axis: np.ndarray                # horizontal image axis in world space
    depth: np.ndarray               # towards the camera
    iou: float = 0.0

    def project(self, p: np.ndarray) -> np.ndarray:
        ax = p @ self.axis
        return np.stack([self.cx + ax * self.s, self.bottom - p[..., 1] * self.s], axis=-1)

    def depth_val(self, p: np.ndarray) -> np.ndarray:
        return p @ self.depth


def _search(pos2: np.ndarray, tris: np.ndarray, m: np.ndarray,
            scales: Tuple[float, ...], dx_range: int, dy_range: int):
    """Fine full-body silhouette search: (best s, cx, bottom, IoU) over scale/offset candidates."""
    ys, xs = np.nonzero(m)
    top, bot = float(ys.min()), float(ys.max())
    H = float(pos2[:, 1].max())
    base_s = (bot - top) / H
    base_cx = float(np.median(xs))
    best = (base_s, base_cx, bot, -1.0)
    for ds in scales:
        s = base_s * ds
        sil, sc, xm = silhouette(pos2, tris, grid=max(int(round(H * s)), 16), h=H)
        rr, cc = np.nonzero(sil)
        ax = xm + (cc + 0.5) / sc
        for dx in range(-dx_range, dx_range + 1):
            for dy in range(-dy_range, dy_range + 1):
                px = np.round(base_cx + dx + ax * s).astype(int)
                py = np.round(bot + dy - (H - (rr + 0.5) / sc) * s).astype(int)
                ok = (px >= 0) & (px < m.shape[1]) & (py >= 0) & (py < m.shape[0])
                o = np.zeros_like(m)
                o[py[ok], px[ok]] = True
                iou = float((m & o).sum()) / max(float((m | o).sum()), 1.0)
                if iou > best[3]:
                    best = (s, base_cx + dx, bot + dy, iou)
    return best


def register_view(pos: np.ndarray, tris: np.ndarray, alpha: np.ndarray, axis: np.ndarray,
                  scales: Tuple[float, ...] = (0.97, 0.98, 0.99, 1.0, 1.01, 1.02, 1.03),
                  dx_range: int = 14, dy_range: int = 8) -> Tuple[float, float, float, float]:
    """Register one sheet to the mesh in the frame whose horizontal axis is `axis`.

    The candidate search runs on the fast coarse silhouette (holes and all — they are a roughly
    constant factor across candidates, so the argmax is stable); the returned IoU is re-measured
    on the full-resolution silhouette so reported registrations are honest."""
    axis = np.asarray(axis, dtype=np.float64)
    pos2 = np.stack([pos @ axis, pos[:, 1], np.zeros(len(pos))], axis=1)
    s, cx, bottom, iou = _search(pos2, tris, alpha > 128, scales, dx_range, dy_range)
    view = View("reg", np.zeros(alpha.shape + (3,), np.uint8), alpha, s, cx, bottom, axis,
                np.zeros(3), iou)
    mesh_sil = view_silhouette(pos, tris, view, alpha.shape)
    drawn = alpha > 128
    union = int((mesh_sil | drawn).sum())
    iou = float((mesh_sil & drawn).sum()) / float(union) if union else 0.0
    return s, cx, bottom, iou


def view_silhouette(pos: np.ndarray, tris: np.ndarray, view: View, shape: Tuple[int, int]) -> np.ndarray:
    """The mesh silhouette rasterised into the view's image frame at full resolution.

    Every triangle is filled by a barycentric test over its bounding box: a coarse-grid splat
    would leave empty rows/columns (the grid is coarser than the image), and those holes silently
    cost silhouette IoU and corrupt per-band span measurements."""
    m = np.zeros(shape, dtype=bool)
    pp = view.project(pos)
    for t in tris:
        q = pp[t]
        x0, y0 = np.floor(q.min(axis=0)).astype(int)
        x1, y1 = np.ceil(q.max(axis=0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, shape[1] - 1), min(y1, shape[0] - 1)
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
        m[y0:y1 + 1, x0:x1 + 1] |= (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
    return m


def align_sheet(rgb: np.ndarray, alpha: np.ndarray, mesh_sil: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float]:
    """Warp the sheet onto the mesh silhouette row by row.

    Per image row, the horizontal offset between the two silhouettes' centre columns is measured
    where both exist, interpolated and smoothed over rows (a lateral shift field, like a sparse
    optical flow along y), and the sheet is resampled through it. Returns (warped rgb, warped
    alpha, IoU after the warp)."""
    h, w = alpha.shape
    rows = np.arange(h)
    dx = np.zeros(h)
    have = np.zeros(h, bool)
    a_col = mesh_sil.any(axis=1)
    b_col = (alpha > 128).any(axis=1)
    both = a_col & b_col
    for y in np.nonzero(both)[0]:
        a = np.nonzero(mesh_sil[y])[0]
        b = np.nonzero(alpha[y] > 128)[0]
        dx[y] = (a.min() + a.max()) * 0.5 - (b.min() + b.max()) * 0.5
        have[y] = True
    iou0 = float((mesh_sil & (alpha > 128)).sum()) / max(float((mesh_sil | (alpha > 128)).sum()), 1.0)
    if have.sum() < 8:
        return rgb, alpha, iou0
    dx[~have] = np.interp(rows[~have], rows[have], dx[have])
    dx = ndimage.gaussian_filter1d(dx, max(h / 40.0, 2.0))
    dx = np.clip(dx, -w * 0.15, w * 0.15)
    gy, gx = np.mgrid[0:h, 0:w].astype(np.float64)
    sx = np.clip(gx + dx[:, None], 0, w - 1)
    out = np.stack([ndimage.map_coordinates(rgb[..., k].astype(np.float64), [gy, sx], order=1,
                                             mode="nearest") for k in range(3)], axis=-1)
    out_a = ndimage.map_coordinates(alpha.astype(np.float64), [gy, sx], order=1, mode="nearest")
    iou = float((mesh_sil & (out_a > 128)).sum()) / max(float((mesh_sil | (out_a > 128)).sum()), 1.0)
    return np.clip(out, 0, 255).astype(np.uint8), out_a, iou


def _zbuffer(pos: np.ndarray, tris: np.ndarray, view: View, shape: Tuple[int, int]) -> np.ndarray:
    """Nearest-to-camera depth extent per pixel (-inf where no triangle covers the pixel)."""
    zb = np.full(shape, -np.inf)
    pp = view.project(pos)
    dv = view.depth_val(pos)
    for t in tris:
        q = pp[t]
        x0, y0 = np.floor(q.min(axis=0)).astype(int)
        x1, y1 = np.ceil(q.max(axis=0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, shape[1] - 1), min(y1, shape[0] - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = q
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
        w1 = ((cy - ay) * (xs - cx) + (ax - cy) * (ys - cy)) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        z = w0 * dv[t[0]] + w1 * dv[t[1]] + w2 * dv[t[2]]
        sub = zb[y0:y1 + 1, x0:x1 + 1]
        np.maximum(sub, np.where(inside, z, -np.inf), out=sub)
    return zb


def project_view(out: np.ndarray, pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, nrm: np.ndarray,
                 view: View, size: int) -> Tuple[np.ndarray, int]:
    """Blend the sheet into atlas texels under triangles that face the view and are visible to
    it; the weight feathers by the normal along the view's depth axis. Returns (atlas, texels)."""
    h, w = view.rgb.shape[:2]
    dr = view.rgb.astype(np.float64)
    nd = nrm @ view.depth
    written = 0
    for ti in range(len(tris)):
        t = tris[ti]
        wgt = float(np.clip((nd[ti] - 0.15) / 0.4, 0.0, 1.0))
        if wgt <= 0.01:
            continue
        q3 = pos[t]
        p3 = q3.mean(axis=0)
        pp = view.project(p3[None])[0]
        xi = int(np.clip(round(pp[0]), 0, w - 1))
        yi = int(np.clip(round(pp[1]), 0, h - 1))
        zb = view._zb if hasattr(view, "_zb") else None
        if zb is not None and view.depth_val(p3[None])[0] < zb[yi, xi] - 0.008:
            continue
        quad = uv[t] * size
        x0, y0 = np.floor(quad.min(axis=0)).astype(int)
        x1, y1 = np.ceil(quad.max(axis=0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, size - 1), min(y1, size - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = quad
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        b0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
        b1 = ((cy - ay) * (xs - cx) + (ax - cy) * (ys - cy)) / den
        b2 = 1.0 - b0 - b1
        inside = (b0 >= -0.02) & (b1 >= -0.02) & (b2 >= -0.02)
        if not inside.any():
            continue
        bw = np.stack([b0[inside], b1[inside], b2[inside]], axis=1)
        p3d = bw @ q3
        pp3 = view.project(p3d)
        sx = np.clip(np.round(pp3[:, 0]).astype(int), 0, w - 1)
        sy = np.clip(np.round(pp3[:, 1]).astype(int), 0, h - 1)
        vis = np.ones(len(sx), bool)
        if zb is not None:
            vis = view.depth_val(p3d) >= zb[sy, sx] - 0.008
        a = (wgt * vis).astype(np.float64)
        if not a.any():
            continue
        ty, tx = (ys[inside] - 0.5).astype(int), (xs[inside] - 0.5).astype(int)
        sub = out[ty, tx]
        col = dr[sy, sx]
        out[ty, tx] = sub * (1.0 - a[:, None]) + col * a[:, None]
        written += int((a > 0).sum())
    return out, written


# ------------------------------------------------------------------------------------- silhouette refinement

def _band_spans(pos: np.ndarray, tris: np.ndarray, view: View, alpha: np.ndarray, bands: int = 24
                ) -> Tuple[np.ndarray, np.ndarray]:
    """Per-height-band horizontal silhouette spans of the drawn sheet and of the mesh.

    Returns (d, rows): d[bi] = (drawn_lo, drawn_hi, mesh_lo, mesh_hi) in metres of the view's
    horizontal axis, NaN where a band is empty or thinner than rasterisation noise; rows are the
    sheet-image row boundaries the spans were measured on. Both sides come from the same frame and
    the same scale, so the comparison is like-for-like."""
    m = alpha > 128
    ys, xs = np.nonzero(m)
    top, bot = float(ys.min()), float(ys.max())
    rows = np.linspace(top, bot, bands + 1)
    mesh_sil = view_silhouette(pos, tris, view, alpha.shape)
    d = np.full((bands, 4), np.nan)
    s = view.s
    for bi in range(bands):
        r0, r1 = int(rows[bi]), int(rows[bi + 1])
        hi = min(r1, m.shape[0] - 1) + 1
        cols = np.nonzero(m[max(r0, 0):hi].any(axis=0))[0]
        mcols = np.nonzero(mesh_sil[max(r0, 0):hi].any(axis=0))[0]
        if not len(cols) or not len(mcols):
            continue
        d_span = (cols.max() - cols.min()) / s
        m_span = (mcols.max() - mcols.min()) / s
        if m_span <= 0.015 or d_span <= 0.015:
            continue                                 # thinner bands are rasterisation noise
        d[bi] = ((cols.min() - view.cx) / s, (cols.max() - view.cx) / s,
                 (mcols.min() - view.cx) / s, (mcols.max() - view.cx) / s)
    return d, rows


def _global_h_scale(d: np.ndarray) -> Tuple[float, float]:
    """One robust horizontal scale (and centre) mapping the mesh's envelope onto the drawn one.

    The image-to-3D model inflates its reconstruction roughly uniformly (the whole silhouette sits
    a few percent outside the drawing), and a uniform inflation is a shape-preserving error: a
    single global scale removes it without distorting the surface, the way per-band scaling would.
    The scale is the median of the per-band span ratios (robust to a few outlier bands), clipped
    to a sane window; the centre is the median drawn band centre."""
    ok = ~np.isnan(d[:, 0])
    if int(ok.sum()) < 4:
        return 1.0, 0.0
    ratios = (d[ok, 1] - d[ok, 0]) / np.maximum(d[ok, 3] - d[ok, 2], 1e-6)
    k = float(np.clip(float(np.median(ratios)), 0.85, 1.15))
    return k, float(np.median(0.5 * (d[ok, 0] + d[ok, 1])))


def _apply_global_h_scale(pos: np.ndarray, view: View, k: float, c: float) -> np.ndarray:
    h = pos @ view.axis
    h_new = c + (h - c) * k
    ai = int(np.nonzero(view.axis)[0][0])
    out = pos.copy()
    out[:, ai] = float(np.sign(view.axis[ai])) * h_new
    return out


def _row_edges(mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorised per-row silhouette edges: left and right edge column per row (-1 where the row
    is empty), plus the row-occupancy flag."""
    any_row = mask.any(axis=1)
    left = np.where(any_row, np.argmax(mask, axis=1), -1)
    right = np.where(any_row, mask.shape[1] - 1 - np.argmax(mask[:, ::-1], axis=1), -1)
    return left, right, any_row


def _row_edge_offsets(pos: np.ndarray, tris: np.ndarray, view: View, alpha: np.ndarray,
                      smooth: float = 4.0, shift_max: float = 0.045
                      ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Per-row silhouette edge offsets (left/right, metres, signed): the optical-flow-style
    correspondence between the drawn sheet's outline and the mesh's own, row by row.

    Where the band-level view sees only a band's outermost edges, the row level sees the whole
    outline: the A-pose's arm/torso and leg gaps, the hair silhouette row by row, the skirt flare
    — every row's left and right edge is matched to the drawing's. Offsets are interpolated over
    empty rows and smoothed vertically so single-row raster noise cannot dent the surface."""
    dmask = alpha > 128
    mesh_sil = view_silhouette(pos, tris, view, alpha.shape)
    dl_d, dr_d, dany = _row_edges(dmask)
    dl_m, dr_m, many = _row_edges(mesh_sil)
    H = alpha.shape[0]
    rows = np.arange(H)
    valid = dany & many
    dl = np.zeros(H)
    dr = np.zeros(H)
    if valid.sum() >= 8:
        dl[valid] = np.clip((dl_d[valid] - dl_m[valid]) / view.s, -shift_max, shift_max)
        dr[valid] = np.clip((dr_d[valid] - dr_m[valid]) / view.s, -shift_max, shift_max)
        idx = rows[valid]
        dl = np.interp(rows, idx, dl[valid])           # empty rows take the neighbour's offset
        dr = np.interp(rows, idx, dr[valid])
    dl = ndimage.gaussian_filter1d(dl, smooth, mode="nearest")
    dr = ndimage.gaussian_filter1d(dr, smooth, mode="nearest")
    return dl, dr, mesh_sil, dmask


def _apply_row_pinch(pos: np.ndarray, tris: np.ndarray, view: View, dl: np.ndarray, dr: np.ndarray,
                     mesh_sil: np.ndarray, margin: float = 0.30) -> np.ndarray:
    """Move each vertex along the view's horizontal axis by its row's edge offsets, weighted by
    how close the vertex sits to that row's silhouette edge: full offset at the edge, zero past
    `margin` of the row span inside it. Interiors stay untouched, so already-congruent rows are
    never distorted by a puffy edge."""
    H = dl.shape[0]
    row = np.clip(np.round(view.bottom - pos[:, 1] * view.s).astype(int), 0, H - 1)
    dl_v = dl[row]
    dr_v = dr[row]
    lm, rm, many = _row_edges(mesh_sil)
    lo = np.zeros(H)
    span = np.ones(H)
    idx = np.nonzero(many)[0]
    if len(idx):
        lo_all = (lm[idx] - view.cx) / view.s
        span_all = np.maximum((rm[idx] - lm[idx]) / view.s, 1e-4)
        allr = np.arange(H)
        lo = np.interp(allr, idx, lo_all)
        span = np.interp(allr, idx, span_all)
    h = pos @ view.axis
    t = np.clip((h - lo[row]) / span[row], 0.0, 1.0)   # 0 at the row's left mesh edge
    def _ss(u):
        u = np.clip(u, 0.0, 1.0)
        return u * u * (3.0 - 2.0 * u)
    wl = _ss(1.0 - t / margin)
    wr = _ss(1.0 - (1.0 - t) / margin)
    h_new = h + dl_v * wl + dr_v * wr
    ai = int(np.nonzero(view.axis)[0][0])
    out = pos.copy()
    out[:, ai] = float(np.sign(view.axis[ai])) * h_new
    return out


def refine_depth(pos: np.ndarray, tris: np.ndarray, side_img: Optional[Tuple[np.ndarray, np.ndarray]],
                 bands: int = 24, log=print) -> Tuple[np.ndarray, Dict[str, Any], Optional[View]]:
    """Match the mesh's depth profile to the side sheet's: one global scale for the uniform
    reconstruction inflation, then a row-level edge pinch (optical-flow-style silhouette
    correspondence) for what is left.

    The side sheet's horizontal axis is depth; its facing sign (+x or -x towards the camera) is
    detected by silhouette IoU. Single-view jaw/shoulder puffiness comes out, drawn proportions go
    in. Returns (pos, report, side view)."""
    if side_img is None:
        return pos, {"applied": False, "reason": "no side view"}, None
    rgb, alpha = side_img
    if not (alpha > 128).any():
        return pos, {"applied": False, "reason": "empty side view"}, None
    # A true 90-degree profile is drawn from the character's side: its horizontal axis is the
    # character's depth axis (the nose points to the image's left edge — the pose_normalize
    # contract) and the camera looks in along ±x. Register both mirrors; mirrored silhouettes
    # score near-equally, so a tie breaks towards the nose-left convention (axis -z, camera +x).
    best = None
    for hz in (-1.0, 1.0):
        s, cx, bottom, iou = register_view(pos, tris, alpha, np.array([0.0, 0.0, hz]))
        if best is None or iou > best[3] + 1e-3 or (abs(iou - best[3]) <= 1e-3 and hz < best[4]):
            best = (s, cx, bottom, iou, hz)
    s, cx, bottom, iou, hz = best
    axis = np.array([0.0, 0.0, hz])
    depth = np.array([-hz, 0.0, 0.0])          # the camera sits on the drawn-from side
    view = View("side", rgb, alpha, s, cx, bottom, axis, depth, iou)
    d, _ = _band_spans(pos, tris, view, alpha, bands=bands)
    k, c = _global_h_scale(d)
    pos = _apply_global_h_scale(pos, view, k, c)
    # re-measure on the scaled mesh: the row pinch must close what is *left*, not re-apply offsets
    # measured against the pre-scale silhouette (that would double-correct every row)
    dl, dr, mesh_sil, _ = _row_edge_offsets(pos, tris, view, alpha)
    before = pos.copy()
    pos = _apply_row_pinch(pos, tris, view, dl, dr, mesh_sil)
    report: Dict[str, Any] = {"applied": True, "side_iou": round(iou, 4),
                              "side_facing": "+x" if depth[0] > 0 else "-x",
                              "global_scale": round(k, 4),
                              "edge_pull_min_m": round(float(np.nanmin(dl)), 4),
                              "edge_pull_max_m": round(float(np.nanmax(dr)), 4),
                              "moved_vertices": int((np.abs(pos - before).sum(axis=1) > 1e-4).sum())}
    log("[forge] depth refinement: side IoU %.3f (%s), global scale %.3f, edge pull %.3f..%.3f m" % (
        iou, report["side_facing"], k, report["edge_pull_min_m"], report["edge_pull_max_m"]))
    return pos, report, view


def refine_width(pos: np.ndarray, tris: np.ndarray, front_img: Optional[Tuple[np.ndarray, np.ndarray]],
                 bands: int = 24, log=print) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Constrain the mesh's width to the drawn front silhouette: one global scale for the uniform
    inflation, then a row-level edge pinch (optical-flow-style silhouette correspondence) for
    what is left.

    Only the front sheet constrains width. The back sheet looks like the same world axis (x) from
    the other side, but at any given height it shows *different body features* (hair volume, cape
    back, arm angle as drawn there), so its edge offsets do not describe the same silhouette —
    composing them measured to drag the front registration down (IoU 0.894 -> 0.824 on the hero
    mesh), so the back sheet is used for back-texel projection only, never as a width constraint."""
    rep: Dict[str, Any] = {"applied": False}
    if front_img is None or not (front_img[1] > 128).any():
        rep["reason"] = "no front view"
        return pos, rep
    s, cx, bottom, iou = register_view(pos, tris, front_img[1], np.array([1.0, 0.0, 0.0]))
    view = View("front_reg", front_img[0], front_img[1], s, cx, bottom,
                np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]), iou)
    d, _ = _band_spans(pos, tris, view, front_img[1], bands=bands)
    k, c = _global_h_scale(d)
    pos = _apply_global_h_scale(pos, view, k, c)
    dl, dr, mesh_sil, _ = _row_edge_offsets(pos, tris, view, front_img[1])
    pos = _apply_row_pinch(pos, tris, view, dl, dr, mesh_sil)
    rep.update({"applied": True, "front_iou": round(iou, 4), "global_scale": round(k, 4),
                "front_pull_min_m": round(float(np.nanmin(dl)), 4),
                "front_pull_max_m": round(float(np.nanmax(dr)), 4)})
    log("[forge] width refinement (front): IoU %.3f, global scale %.3f, edge pull %.3f..%.3f m" % (
        iou, k, rep["front_pull_min_m"], rep["front_pull_max_m"]))
    return pos, rep


# ------------------------------------------------------------------------------------- entry point

def _load(path: Optional[str]) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    if not path:
        return None
    a = np.asarray(Image.open(path).convert("RGBA"))
    return a[..., :3], a[..., 3]


def project_body(pos: np.ndarray, tris: np.ndarray, uv: np.ndarray, atlas: np.ndarray,
                 front_png: Optional[str] = None, side_png: Optional[str] = None,
                 back_png: Optional[str] = None, size: int = 2048, min_iou: float = 0.94,
                 log=print) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The full stage: depth refinement (side sheet), registration and silhouette alignment of the
    front sheet, front/back/side projection into a `size`² atlas. Returns (atlas, report); the
    report carries `registration_iou` (and `aligned_iou` after the row warp)."""
    side = _load(side_png)
    back = _load(back_png)
    front = _load(front_png)
    if front is None:
        raise ValueError("texture_project needs the front A-pose sheet")
    pos, depth_rep, side_view = refine_depth(pos, tris, side, log=log)
    rep: Dict[str, Any] = {"target_size": size, "min_iou": min_iou, "depth_refinement": depth_rep}
    # multi-view silhouette constraint in width: squeeze the mesh's x silhouette onto the drawn
    # front envelope (global scale + edge pinch) before anything registers against it
    pos, width_rep = refine_width(pos, tris, front, log=log)
    rep["width_refinement"] = width_rep
    # front: register, then warp the sheet onto the mesh silhouette
    s, cx, bottom, iou = register_view(pos, tris, front[1], np.array([1.0, 0.0, 0.0]))
    front_view = View("front", front[0], front[1], s, cx, bottom, np.array([1.0, 0.0, 0.0]),
                      np.array([0.0, 0.0, 1.0]), iou)
    mesh_sil = view_silhouette(pos, tris, front_view, (front[1].shape[0], front[1].shape[1]))
    frgb, falpha, aligned_iou = align_sheet(front[0], front[1], mesh_sil)
    front_view.rgb, front_view.alpha = frgb, falpha
    front_view.iou = aligned_iou
    rep["registration_iou"] = round(iou, 4)
    rep["aligned_iou"] = round(float(aligned_iou), 4)
    rep["sheet_warped"] = bool(abs(aligned_iou - iou) > 1e-4)
    if max(iou, aligned_iou) < min_iou:
        log("[forge] WARNING: registration IoU %.3f / aligned %.3f below the %.2f target" % (
            iou, aligned_iou, min_iou))
    views = [front_view]
    if back is not None and (back[1] > 128).any():
        # the back sheet's horizontal axis is -x: a viewer behind sees the character's left hand
        # (+x) on the image's left
        s, cx, bottom, iou = register_view(pos, tris, back[1], np.array([-1.0, 0.0, 0.0]))
        views.append(View("back", back[0], back[1], s, cx, bottom, np.array([-1.0, 0.0, 0.0]),
                          np.array([0.0, 0.0, -1.0]), iou))
        rep["back_iou"] = round(iou, 4)
    if side_view is not None:
        views.append(side_view)
    # project: base = the upscaled generator atlas (never holes), sheets blended over it
    out = np.asarray(Image.fromarray(atlas).resize((size, size), Image.LANCZOS)).astype(np.float64)
    nrm = np.cross(pos[tris][:, 1] - pos[tris][:, 0], pos[tris][:, 2] - pos[tris][:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    written: Dict[str, int] = {}
    for view in views:
        view._zb = _zbuffer(pos, tris, view, (view.rgb.shape[0], view.rgb.shape[1]))
        out, n = project_view(out, pos, uv, tris, nrm, view, size)
        written[view.name] = n
        del view._zb
    rep["texels_written"] = written
    log("[forge] body projection: registration IoU %.3f (aligned %.3f), texels %s -> %d² atlas" % (
        rep["registration_iou"], aligned_iou, written, size))
    return np.clip(out, 0, 255).astype(np.uint8), rep