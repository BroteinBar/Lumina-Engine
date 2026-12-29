# SPDX-License-Identifier: MPL-2.0
"""Inner Line Map (ILM) baking: inner ink lines drawn into UV space.

Screen-space edge detection flickers on stepped 12fps poses because its lines are re-derived every
frame from depth and normals. Lines baked into texture space move with the surface and never
shimmer, so the stable inner lines (collar edges, hems, hair clumps, panel seams) come from here:

* creases — welded edges whose two faces meet at more than CREASE_DEGREES;
* hems — welded edges with only one face (open borders: sleeve ends, skirt hems, collars);
* material seams — edges where the faces on either side use different materials.

ILM channels: R inner ink coverage, G specular / angel-ring mask, B cavity shadow bias, A rim mask.
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np

from .raster import dilate, raster_segments, raster_triangles

CREASE_DEGREES = 38.0
ILM_SIZE = 512
LINE_WIDTH_PX = 1.6


SMOOTH_OVERRIDE_DEGREES = 75.0
HARD_EDGE_DEGREES = 10.0


def feature_edges(positions: np.ndarray, tris: np.ndarray, groups: np.ndarray, face_material: np.ndarray,
                  crease_degrees: float = CREASE_DEGREES, normals: Optional[np.ndarray] = None,
                  face_crease_degrees: Optional[np.ndarray] = None,
                  no_crease: Optional[np.ndarray] = None) -> Dict[str, np.ndarray]:
    """Classify every face-edge occurrence.

    Returns arrays over the 3*F face-edge occurrences: `face`, `local` (0..2 edge index),
    `crease`, `hem`, `seam` booleans. An occurrence is inked when any flag is set.

    With `normals` (the authored shading normals), a fold is a crease only where the artist made it a
    hard edge — the split vertices on either side carry different normals — or where it is sharper
    than SMOOTH_OVERRIDE_DEGREES. A low-poly limb is a ring of faces meeting at ~45 degrees but is
    shaded smooth; inking those folds drew stray ticks down every shin. `face_crease_degrees` gives
    each face its own threshold (skin, cloth and hair want different ones); `no_crease` (per-face
    bool) zeroes every flag on the given faces — the face profile is ink-free by contract."""
    p = np.asarray(positions, dtype=np.float64)
    nf = len(tris)
    a, b, c = p[tris[:, 0]], p[tris[:, 1]], p[tris[:, 2]]
    fn = np.cross(b - a, c - a)
    ln = np.linalg.norm(fn, axis=1, keepdims=True)
    fn = fn / np.where(ln > 1e-14, ln, 1.0)
    corners = [(0, 1), (1, 2), (2, 0)]
    face = np.repeat(np.arange(nf), 3)
    local = np.tile(np.arange(3), nf)
    ga = np.stack([groups[tris[:, i]] for i, _ in corners], axis=1).reshape(-1)
    gb = np.stack([groups[tris[:, j]] for _, j in corners], axis=1).reshape(-1)
    key_lo = np.minimum(ga, gb).astype(np.int64)
    key_hi = np.maximum(ga, gb).astype(np.int64)
    degenerate = key_lo == key_hi
    keys = key_lo * (int(groups.max()) + 1 if len(groups) else 1) + key_hi
    order = np.lexsort((face, keys))
    sk = keys[order]
    starts = np.r_[0, np.nonzero(np.diff(sk))[0] + 1]
    ends = np.r_[starts[1:], len(sk)]
    crease = np.zeros(3 * nf, dtype=bool)
    hem = np.zeros(3 * nf, dtype=bool)
    seam = np.zeros(3 * nf, dtype=bool)
    thr = np.full(nf, crease_degrees) if face_crease_degrees is None else np.asarray(face_crease_degrees, dtype=np.float64)
    cos_override = np.cos(np.radians(SMOOTH_OVERRIDE_DEGREES))
    cos_hard = np.cos(np.radians(HARD_EDGE_DEGREES))
    nrm = None
    if normals is not None:
        nrm = np.asarray(normals, dtype=np.float64)
        nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    v0 = tris[face, local]
    v1 = tris[face, (local + 1) % 3]
    for s, e in zip(starts, ends):
        occ = order[s:e]
        if len(occ) == 1:
            hem[occ] = True
            continue
        faces = face[occ]
        mats = face_material[faces]
        if len(np.unique(mats)) > 1:
            seam[occ] = True
        n0 = fn[faces[0]]
        dots = fn[faces[1:]] @ n0
        dmin = float(dots.min())
        hard = True
        if nrm is not None:
            # same welded corner, different authored normal on each side => hard edge
            ga = groups[v0[occ[0]]]
            na = [nrm[v0[o]] if groups[v0[o]] == ga else nrm[v1[o]] for o in occ]
            nb = [nrm[v1[o]] if groups[v0[o]] == ga else nrm[v0[o]] for o in occ]
            hard = any(float(na[0] @ x) < cos_hard for x in na[1:]) or any(float(nb[0] @ x) < cos_hard for x in nb[1:])
        for o in occ:
            if dmin < np.cos(np.radians(thr[face[o]])) and (hard or dmin < cos_override):
                crease[o] = True
    crease[degenerate] = False
    hem[degenerate] = False
    seam[degenerate] = False
    if no_crease is not None:
        # hard zero: the flagged faces (e.g. the whole face profile) never ink any mesh edge.
        # `no_crease` is per-face; the flags are per edge occurrence (3 per face), so expand it.
        nc = np.asarray(no_crease, dtype=bool)
        nc_occ = nc if len(nc) == 3 * nf else nc[face]
        crease[nc_occ] = False
        hem[nc_occ] = False
        seam[nc_occ] = False
    return {"face": face, "local": local, "crease": crease, "hem": hem, "seam": seam}


def edge_segments(uvs: np.ndarray, tris: np.ndarray, edges: Dict[str, np.ndarray], face_mask: np.ndarray) -> np.ndarray:
    """UV segments (S,2,2) for inked edge occurrences whose face is in `face_mask`."""
    inked = edges["crease"] | edges["hem"] | edges["seam"]
    sel = inked & face_mask[edges["face"]]
    f = edges["face"][sel]
    l = edges["local"][sel]
    i0 = tris[f, l]
    i1 = tris[f, (l + 1) % 3]
    return np.stack([uvs[i0], uvs[i1]], axis=1)


def angel_ring_mask(positions: np.ndarray, head_center: np.ndarray, head_radius: float,
                    band_center: float = 0.5, band_half_width: float = 0.075) -> np.ndarray:
    """Per-vertex hair highlight band: a latitude ring around the upper skull."""
    p = np.asarray(positions, dtype=np.float64)
    h = (p[:, 1] - head_center[1]) / max(head_radius, 1e-6)
    d = np.abs(h - band_center) / band_half_width
    return np.clip(1.0 - d * d, 0.0, 1.0)


PROFILE_G = {"metal": 1.0, "eye": 1.0, "cloth": 0.15, "skin": 0.0, "face": 0.0, "eyebrow_lash": 0.0, "emissive": 0.0}
PROFILE_RIM = {"eye": 0.0, "eyebrow_lash": 0.0, "emissive": 0.0, "face": 0.6}
NO_INK = ("eye", "emissive")
# Zero-crease profiles: no mesh edge is ever baked into their inner-ink channel. The face is a
# smooth, painted surface (the canonical head's portrait projection): crease / hem / seam lines
# baked from its triangulation are exactly the jagged spiderweb cracks across eyes and cheeks
# that Forge v1 shipped. The face's linework lives in its texture, never in the ILM.
NO_CREASE_PROFILES = ("face",)


def bake_ilm(profile: str, positions: np.ndarray, uvs: np.ndarray, tris: np.ndarray, cavity_bias: np.ndarray,
             segments: np.ndarray, spec_mask: Optional[np.ndarray] = None, size: int = ILM_SIZE) -> np.ndarray:
    """(size,size,4) float ILM for one material's triangles."""
    n = len(positions)
    g = spec_mask if spec_mask is not None else np.full(n, PROFILE_G.get(profile, 0.0))
    rim = np.full(n, PROFILE_RIM.get(profile, 1.0))
    vals = np.stack([g, np.clip(cavity_bias, 0.0, 1.0), rim], axis=1)
    coverage = np.zeros((size, size), dtype=bool)
    gba = np.zeros((size, size, 3))
    if len(tris):
        gba = raster_triangles(size, uvs, tris, vals, coverage=coverage)
        gba = dilate(gba, coverage, iterations=6)
        gba[~coverage & (gba.sum(axis=2) == 0)] = [0.0, 0.0, 1.0]
    else:
        gba[...] = [0.0, 0.0, 1.0]
    r = np.zeros((size, size))
    # zero-crease enforcement: even if segments reach us for a NO_CREASE profile, none are drawn
    if profile not in NO_INK and profile not in NO_CREASE_PROFILES and len(segments):
        r = raster_segments(size, segments, LINE_WIDTH_PX)
    return np.concatenate([r[..., None], gba], axis=2)


INK_CROWDED = 0.3


def ink_crowding(ilm: np.ndarray, uvs: np.ndarray, tris: np.ndarray) -> float:
    """How much of the painted part of a picture its ink lines cover. A palette, where a whole sword is one patch of steel, goes black under them."""
    if not (ilm[..., 0] > 0.5).any():
        return 0.0
    on = np.zeros(ilm.shape[:2], dtype=bool)
    raster_triangles(ilm.shape[0], uvs, tris, np.zeros((len(uvs), 1)), coverage=on)
    return float((ilm[..., 0] > 0.5)[on].mean()) if on.any() else 0.0


def ilm_stats(ilm: np.ndarray) -> Dict[str, float]:
    return {"ink_coverage": float((ilm[..., 0] > 0.5).mean()), "spec_mean": float(ilm[..., 1].mean()),
            "cavity_mean": float(ilm[..., 2].mean()), "rim_mean": float(ilm[..., 3].mean())}


def segment_count(edges: Dict[str, np.ndarray]) -> Dict[str, int]:
    return {"crease": int(edges["crease"].sum()), "hem": int(edges["hem"].sum()), "seam": int(edges["seam"].sum())}


def face_hair_shadow(face_pos: np.ndarray, face_uvs: np.ndarray, face_tris: np.ndarray, hair_pos: np.ndarray,
                     hair_tris: np.ndarray, light_dir: np.ndarray, size: int = ILM_SIZE, map_res: int = 1024,
                     bias: float = 0.002, max_distance: float = 0.016, shift: Optional[np.ndarray] = None) -> np.ndarray:
    """Bangs shadow on the face, baked into the face material's UV space ((size,size) mask, 1 = shadow).

    A small orthographic shadow map: the front hair is rasterised on the plane perpendicular to
    `light_dir`, keeping each cell's highest extent toward the light; a face texel whose own extent is
    below the hair's at its cell is shaded. The light is a fixed front-above key (the anime
    convention: the bangs' shadow is drawn as a shape, not re-lit per frame), which places the shadow
    just below the bang tips. Only hair within `max_distance` of the skin (along the light) casts."""
    from .raster import dilate, raster_triangles
    d = np.asarray(light_dir, dtype=np.float64)
    d = d / np.linalg.norm(d)
    helper = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(d, helper)
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    allp = np.concatenate([face_pos, hair_pos])
    plane = np.stack([allp @ u, allp @ v], axis=1)
    lo = plane.min(axis=0) - 1e-3
    span = float((plane.max(axis=0) - lo).max()) + 2e-3

    def to_map(p):
        return (np.stack([p @ u, p @ v], axis=1) - lo) / span

    cov = np.zeros((map_res, map_res), dtype=bool)
    height = np.full((map_res, map_res, 1), -1e9)
    raster_triangles(map_res, to_map(hair_pos), hair_tris, hair_pos @ d, out=height, coverage=cov, mode="max")
    height = dilate(height, cov, iterations=1)[..., 0]
    # world position of every face texel in UV space
    tcov = np.zeros((size, size), dtype=bool)
    world = raster_triangles(size, face_uvs, face_tris, face_pos, coverage=tcov)
    mask = np.zeros((size, size))
    ys, xs = np.nonzero(tcov)
    if len(ys):
        p = world[ys, xs]
        if shift is not None:
            # test the point `shift` away (e.g. a little above): the hair's footprint lands offset
            # onto visible skin below the bang tips — the drawn bangs-shadow band
            p = p + np.asarray(shift, dtype=np.float64)
        m = np.clip((to_map(p) * map_res).astype(int), 0, map_res - 1)
        hair_top = height[m[:, 1], m[:, 0]]
        gap = hair_top - (p @ d)
        # only hair lying close over the skin casts: long bangs hanging well in front of the eyes
        # would otherwise shade half the face
        mask[ys, xs] = ((gap > bias) & (gap < max_distance)).astype(np.float64)
    return dilate(mask[..., None], tcov, iterations=4)[..., 0]
