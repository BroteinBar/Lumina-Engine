# SPDX-License-Identifier: MPL-2.0
"""Stage 3d: the canonical parametric anime head — smooth geometry, a 1024x1024 frontal face UV
layout and real expression morph targets — fitted to a forged character and grafted in place of the
image-to-3D model's fused face.

Why: generated meshes fuse bangs into the forehead, sink the eye sockets and leave a few hundred
lumpy triangles for the face; their textures give it a few dozen pixels; and they have no facial
rig. The face is where an anime battle camera and a cut-in look hardest, so it is rebuilt from a
template that is the same for every character and only *parameterised* by the character's
proportions (measured on its own portrait and mesh).

Geometry. One continuous surface from crown to the base of the neck, built row by row: each row is
a superellipse cross-section (flat-fronted, as anime faces are drawn) whose half-width and front /
back depth follow anime profiles — a broad skull, cheeks at eye level, a jaw tapering to a pointed
chin, a small nose ridge, then the neck. The grid is warped so rows and columns are densest over the
face front (about a millimetre around the eyes and mouth), which is what lets the morphs move a
painted eyelid or mouth line crisply.

UVs. The front hemisphere is projected planarly into the face texture frame (eyes, brows, nose,
mouth land on fixed canonical texture positions, `canonical_uv_landmarks`); the back of the head
maps to a skin patch inside the texture's skin-coloured border. `face_texture` warps a portrait onto
this layout so its landmarks land 1:1 on the canonical ones.

Morphs. Displacement fields over the face front, keyed on the head's landmarks: blink, angry, happy,
sad, surprised, and the mouth shapes aa / ih / ou / ee / oh. Mouth shapes move the lower face away
from the mouth line across a ~1.5 mm band, so the painted mouth stretches into an open mouth.

Graft. `graft` removes the image-to-3D model's fused face triangles from a drawing-cut mesh,
floats the bangs `bangs_mm` forward along +Z so they never intersect or scar the smooth forehead,
and appends the canonical head (its own 1024 px portrait-projected UV chart and all morph targets)
as the new Face material. `world_anchors` measures the world-space span the fit needs (chin to top
of hair) off the forged mesh and its drawing registration; `chin_skin` / `match_neck_tone` match
the neck's skin tone across the head/neck seam. The shipped template asset is
`compiler/lumina_compiler/assets/canonical_anime_head.glb` (`write_template`).
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage

EXPRESSIONS = ["blink", "angry", "happy", "sad", "surprised", "aa", "ih", "ou", "ee", "oh"]
SKIN_PATCH_UV = (0.03, 0.97)          # the back of the head samples this texel (inside the skin border)
TEXTURE_BORDER = 0.08                 # outer band of the face texture that is plain skin


@dataclass
class HeadParams:
    """World-space proportions (metres). y up, the face looks along +z."""
    cx: float = 0.0                   # centre line x
    cz: float = 0.0                   # head centre plane z
    chin_y: float = 1.445
    mouth_y: float = 1.468
    nose_y: float = 1.487
    eye_y: float = 1.510
    brow_y: float = 1.530
    crown_y: float = 1.600
    neck_y: float = 1.380             # bottom of the neck stub
    cheek_hw: float = 0.062           # half-width at eye level
    jaw_hw: float = 0.050             # half-width at mouth level
    chin_hw: float = 0.012            # half-width of the chin point
    front: float = 0.075              # face front depth from the centre plane at eye level
    back: float = 0.085               # skull depth behind the centre plane
    neck_r: float = 0.034
    eye_dx: float = 0.030             # eye centre offset from the centre line
    eye_hw: float = 0.016             # eye half-width / half-height (the painted eye)
    eye_hh: float = 0.009
    mouth_hw: float = 0.012
    nose_h: float = 0.006             # nose ridge height
    collar_z: float = 0.0             # world +Z of the forged body's collar front (0 = not measured)
    collar_margin: float = 0.006      # the neck base stays this far behind the collar front
    neck_taper: float = 0.85          # neck half-width scale below the jaw-neck crease

    def landmarks(self) -> Dict[str, np.ndarray]:
        """World positions of the canonical landmarks (on the face surface)."""
        def at(x, y):
            return np.array([self.cx + x, y, self.cz + front_depth(self, np.array([y]), np.array([x]))[0]])
        return {"eye_l": at(self.eye_dx, self.eye_y), "eye_r": at(-self.eye_dx, self.eye_y),
                "brow_l": at(self.eye_dx, self.brow_y), "brow_r": at(-self.eye_dx, self.brow_y),
                "nose": at(0.0, self.nose_y), "mouth": at(0.0, self.mouth_y),
                "mouth_l": at(self.mouth_hw, self.mouth_y), "mouth_r": at(-self.mouth_hw, self.mouth_y),
                "chin": at(0.0, self.chin_y), "jaw_l": at(self.jaw_hw, self.mouth_y), "jaw_r": at(-self.jaw_hw, self.mouth_y)}


def _smooth(a: np.ndarray) -> np.ndarray:
    a = np.clip(a, 0.0, 1.0)
    return a * a * (3.0 - 2.0 * a)


def _profiles(p: HeadParams):
    """Smooth anatomical profiles below the brow: monotone cubic splines (PCHIP) through keys at the
    neck base, under the jaw, the chin, mouth, nose, eyes and brow. Above the brow the skull is an
    ellipsoid cap whose slope is zero at the brow, so the surface has no kinks anywhere."""
    from scipy.interpolate import PchipInterpolator
    under = p.chin_y - 0.35 * (p.chin_y - p.neck_y)
    ys = np.array([p.neck_y, under, p.chin_y, p.mouth_y, p.nose_y, p.eye_y, p.brow_y])
    keys = {
        "wf": [p.neck_r, p.neck_r * 0.92, p.chin_hw, p.jaw_hw, (p.jaw_hw + p.cheek_hw) * 0.5, p.cheek_hw, p.cheek_hw * 1.03],
        "wb": [p.neck_r, p.neck_r * 1.0, p.neck_r * 1.05, p.jaw_hw * 0.95, p.cheek_hw * 0.96, p.cheek_hw, p.cheek_hw * 1.03],
        "df": [p.neck_r * 0.75, p.neck_r * 0.8, p.front * 0.8, p.front * 0.9, p.front * 0.97, p.front, p.front],
        "db": [p.neck_r * 0.9, p.neck_r * 1.1, p.neck_r * 1.35, p.back * 0.78, p.back * 0.92, p.back, p.back],
    }
    # Neck-base recess: the forged body's high collar stands in front of the neck stub, so the
    # canonical neck (below the jaw-neck crease, ~1.2 cm under the chin) is clamped strictly behind
    # the measured collar front and narrowed by `neck_taper`, keeping pale neck skin from clipping
    # through the front of high collars. The jaw/chin above the crease keeps its drawn profile.
    if p.collar_z > 0.0:
        cap = max((p.collar_z - p.cz) - p.collar_margin, 1e-4)
        rw = _smooth(((p.chin_y - 0.012) - ys) / 0.012)          # 0 at the crease line, 1 below it
        keys["df"] = [d * (1.0 - w) + min(d, cap) * w for d, w in zip(keys["df"], rw)]
        taper = 1.0 - rw * (1.0 - p.neck_taper)
        keys["wf"] = [v * t for v, t in zip(keys["wf"], taper)]
        keys["wb"] = [v * t for v, t in zip(keys["wb"], taper)]
    return ys, {k: PchipInterpolator(ys, np.array(v)) for k, v in keys.items()}


def _profile(p: HeadParams, y: np.ndarray, key: str) -> np.ndarray:
    ys, f = _profiles(p)
    low = f[key](np.clip(y, ys[0], ys[-1]))
    # the skull: ellipsoidal falloff from the brow to the crown (widths and depths shrink to 0)
    t = np.clip((y - p.brow_y) / max(p.crown_y - p.brow_y, 1e-6), 0.0, 1.0)
    bulge = {"wf": 1.06, "wb": 1.08, "df": 0.96, "db": 1.0}[key]
    shape = (1.0 + (bulge - 1.0) * np.sin(np.pi * np.clip(t / 0.6, 0, 1)) * (t < 0.6)) * np.sqrt(np.clip(1.0 - t ** 2.4, 0.0, 1.0))
    top = f[key](ys[-1]) * shape
    return np.maximum(np.where(y > p.brow_y, top, low), 1e-4)


def half_width(p: HeadParams, y: np.ndarray) -> np.ndarray:
    """Face (front) half-width: neck, a pointed chin, the jaw at the mouth, cheeks at the eyes."""
    return _profile(p, y, "wf")


def back_width(p: HeadParams, y: np.ndarray) -> np.ndarray:
    """Half-width of the sides and back: skull, narrowing behind the jaw into the neck — seen from
    the front the neck shows beside a pointed chin."""
    return _profile(p, y, "wb")


def front_depth(p: HeadParams, y: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Depth of the face front from the centre plane, with a small nose ridge."""
    d = _profile(p, y, "df")
    nose = p.nose_h * np.exp(-((x / 0.0045) ** 2)) * np.exp(-(((y - (p.nose_y + p.eye_y) * 0.5) / ((p.eye_y - p.nose_y) * 0.6)) ** 2))
    return d + np.where(y >= p.chin_y, nose, 0.0)


def back_depth(p: HeadParams, y: np.ndarray) -> np.ndarray:
    return _profile(p, y, "db")


def build(p: HeadParams, n_rows: int = 120, n_cols: int = 144) -> Dict[str, Any]:
    """Head mesh: pos (V,3), tris (F,3), rows/cols grid indices, plus the crown cap."""
    # rows: crown -> neck base, warped dense over the face (brow .. chin)
    s = np.linspace(0.0, 1.0, n_rows)
    span = p.crown_y - p.neck_y
    f0, f1 = (p.crown_y - p.brow_y - 0.01) / span, (p.crown_y - p.chin_y + 0.004) / span
    dens = 0.35 + np.where((s > f0) & (s < f1), 2.2, 0.0)
    # rows are spaced by the inverse CDF of the density: dense where dens is high
    cdf = np.cumsum(np.r_[0.0, 0.5 * (dens[1:] + dens[:-1])])
    cdf /= cdf[-1]
    ys = p.crown_y - np.interp(s, cdf, s) * span
    # columns: azimuth, dense near the front (theta = 0)
    c = np.linspace(-1.0, 1.0, n_cols, endpoint=False)
    theta = np.pi * np.sign(c) * np.abs(c) ** 1.7
    Y = np.repeat(ys[:, None], n_cols, axis=1)
    T = np.repeat(theta[None, :], n_rows, axis=0)
    sn, cs = np.sin(T), np.cos(T)
    # the face width governs the front, the skull / neck width the sides and back
    wf = _smooth((cs - 0.15) / 0.65)
    W = back_width(p, Y) + (half_width(p, Y) - back_width(p, Y)) * wf
    n_exp = N_EXP                                                           # superellipse: flat-ish face front
    sx = np.sign(sn) * np.abs(sn) ** (2.0 / n_exp)
    sz = np.sign(cs) * np.abs(cs) ** (2.0 / n_exp)
    X = W * sx
    Df = front_depth(p, Y, X)
    Db = back_depth(p, Y)
    Z = np.where(cs >= 0, Df, Db) * sz
    pos = np.stack([X + p.cx, Y, Z + p.cz], axis=-1).reshape(-1, 3)
    tris = []
    for r in range(n_rows - 1):
        for k in range(n_cols):
            a, b = r * n_cols + k, r * n_cols + (k + 1) % n_cols
            c_, d = a + n_cols, b + n_cols
            tris += [[a, c_, b], [b, c_, d]]
    # crown cap
    top = len(pos)
    pos = np.vstack([pos, [[p.cx, p.crown_y + 0.002, p.cz]]])
    for k in range(n_cols):
        tris.append([top, k, (k + 1) % n_cols])
    return {"pos": pos, "tris": np.array(tris, dtype=np.int64), "rows": n_rows, "cols": n_cols, "theta": theta, "ys": ys}


# ------------------------------------------------------------------------------------- UVs

def uv_frame(p: HeadParams) -> Tuple[float, float, float, float]:
    """World rectangle (x0, x1, y_top, y_bottom) mapped onto the face texture's inner square."""
    half = max(p.cheek_hw, (p.crown_y - p.chin_y) * 0.5) * 1.12
    yc = (p.crown_y + p.chin_y) * 0.5 - 0.06 * (p.crown_y - p.chin_y)
    return p.cx - half, p.cx + half, yc + half, yc - half


def planar_uv(p: HeadParams, pos: np.ndarray) -> np.ndarray:
    x0, x1, yt, yb = uv_frame(p)
    inner = 1.0 - 2.0 * TEXTURE_BORDER
    u = TEXTURE_BORDER + inner * (pos[:, 0] - x0) / (x1 - x0)
    v = TEXTURE_BORDER + inner * (yt - pos[:, 1]) / (yt - yb)
    return np.stack([u, v], axis=1)


def head_uv(p: HeadParams, head: Dict[str, Any]) -> np.ndarray:
    """Frontal planar UVs on the front hemisphere; the back maps to the skin patch."""
    pos = head["pos"]
    uv = planar_uv(p, pos)
    back = (pos[:, 2] - p.cz) < 0.0
    uv[back] = SKIN_PATCH_UV
    return np.clip(uv, 0.0, 1.0)


def canonical_uv_landmarks(p: HeadParams) -> Dict[str, np.ndarray]:
    lm = p.landmarks()
    return {k: planar_uv(p, v[None])[0] for k, v in lm.items()}


# ------------------------------------------------------------------------------------- morphs

def _bump(d: np.ndarray, r: float) -> np.ndarray:
    return _smooth(1.0 - np.abs(d) / max(r, 1e-9))


def morphs(p: HeadParams, pos: np.ndarray) -> Dict[str, np.ndarray]:
    """{expression: (V,3) displacement} for the front of the face."""
    x, y, z = pos[:, 0] - p.cx, pos[:, 1], pos[:, 2] - p.cz
    front = _smooth((z / max(p.front, 1e-6) - 0.25) / 0.35)                # 1 on the face front, 0 on the sides
    out: Dict[str, np.ndarray] = {}

    def eye_region(side: float, grow: float = 1.35) -> np.ndarray:
        dx = x - side * p.eye_dx
        return _bump(dx, p.eye_hw * grow) * front

    lid = p.eye_y - 1.0 * p.eye_hh                                          # the lower lid: bottom of the drawn eye

    def close_eyes(amount: float, bottom_up: float = 0.0, crisp: bool = False) -> np.ndarray:
        d = np.zeros_like(pos)
        for side in (1.0, -1.0):
            if crisp:
                # full closure: the whole painted eye window (lash line to lash line) crushes onto
                # the lid line, so the upper lid meets the lower lash line with no open sliver
                wx = _smooth((1.45 * p.eye_hw - np.abs(x - side * p.eye_dx)) / (0.45 * p.eye_hw)) * front
            else:
                wx = eye_region(side)
            above = (y > lid) & (y < p.eye_y + 2.2 * p.eye_hh)
            # squash the eye onto the lid line: everything above the lid moves down toward it
            fall = np.where(above, (lid + (y - lid) * (1.0 - amount)) - y, 0.0)
            fade = _smooth((p.eye_y + 2.5 * p.eye_hh - y) / (0.5 * p.eye_hh))  # brows above stay put
            d[:, 1] += wx * fall * fade
            if bottom_up:
                below = (y <= lid) & (y > lid - 1.2 * p.eye_hh)
                rise = np.where(below, bottom_up * p.eye_hh * _bump(y - lid, 1.2 * p.eye_hh), 0.0)
                d[:, 1] += wx * rise
        return d

    def brows(inner: float, outer: float) -> np.ndarray:
        d = np.zeros_like(pos)
        for side in (1.0, -1.0):
            t = np.clip((side * x - (p.eye_dx - p.eye_hw)) / (2.0 * p.eye_hw), 0.0, 1.0)   # 0 inner end .. 1 outer
            wx = _bump(x - side * p.eye_dx, p.eye_hw * 1.6) * front
            wy = _bump(y - p.brow_y, 0.9 * p.eye_hh + 0.004)
            d[:, 1] += wx * wy * (inner + (outer - inner) * t) * p.eye_hh
        return d

    def mouth(open_: float, widen: float, corners: float) -> np.ndarray:
        d = np.zeros_like(pos)
        mw = p.mouth_hw * (1.0 + widen)
        wx = _bump(x, mw * 1.35) * front
        band = 0.0015
        below = _smooth((p.mouth_y - y) / band)                             # 1 below the mouth line
        jaw_fall = open_ * p.eye_hh * 2.6
        # lower face drops (whole chin region, fading toward the jaw corners), the mouth opens
        lower = _bump(x, p.jaw_hw * 1.1) * front * below * _smooth((y - p.neck_y) / (p.chin_y - p.neck_y))
        d[:, 1] -= jaw_fall * (0.35 * lower + 0.65 * wx * below)
        d[:, 1] += open_ * 0.15 * p.eye_hh * wx * (1.0 - below) * _bump(y - p.mouth_y, 0.008)
        # width: stretch x around the centre line near the mouth
        d[:, 0] += widen * x * _bump(x, mw * 1.6) * _bump(y - p.mouth_y, 0.009) * front
        # corners up (+) / down (-)
        cw = _bump(np.abs(x) - p.mouth_hw, p.mouth_hw * 0.8) * _bump(y - p.mouth_y, 0.008) * front
        d[:, 1] += corners * 0.5 * p.eye_hh * cw
        return d

    out["blink"] = close_eyes(1.0, bottom_up=0.3, crisp=True)
    out["angry"] = brows(-0.9, 0.15) + close_eyes(0.28) + mouth(0.0, -0.05, -0.6)
    out["happy"] = close_eyes(0.25, bottom_up=0.75) + mouth(0.12, 0.15, 1.0) + brows(0.25, 0.25)
    out["sad"] = brows(0.8, -0.35) + close_eyes(0.2) + mouth(0.0, -0.1, -0.8)
    surprised = brows(0.9, 0.9) + mouth(0.55, -0.2, 0.0)
    for side in (1.0, -1.0):                                                # widen the eyes vertically
        wx = eye_region(side, 1.2)
        wy = _bump(y - p.eye_y, 1.8 * p.eye_hh)
        surprised[:, 1] += wx * wy * (y - p.eye_y) * 0.25
    out["surprised"] = surprised
    out["aa"] = mouth(1.0, 0.0, 0.1)
    out["ih"] = mouth(0.3, 0.18, 0.2)
    out["ou"] = mouth(0.45, -0.35, 0.0)
    out["ee"] = mouth(0.25, 0.3, 0.3)
    out["oh"] = mouth(0.7, -0.2, 0.0)
    return out


# ------------------------------------------------------------------------------------- fitting

def fit_params(portrait_lm: Dict[str, Any], chin_world: np.ndarray, hair_top_world: float, head_cx: float,
               face_front_z: float, neck_y: float) -> HeadParams:
    """Canonical head proportions for a character. Scale: chin to top of hair, measured on its
    portrait (pixels) and on its mesh / drawing (metres) — the one span both show the same way
    (bangs and side hair hide different amounts of skin in each). Feature heights and widths are
    then the portrait's own, and the skull's crown sits by anime proportion (eyes ~47% of the way
    from the chin), kept 1 cm under the hair."""
    e, b, m = portrait_lm["eyes"], portrait_lm["brows"], portrait_lm["mouth"]
    chin_px = portrait_lm["chin"][1]
    s = (hair_top_world - float(chin_world[1])) / max(chin_px - portrait_lm["hair_top"], 1e-6)   # metres per pixel
    jaw_px = (portrait_lm["jaw"][1] - portrait_lm["jaw"][0]) * 0.5
    cheek_px = (portrait_lm["cheek"][1] - portrait_lm["cheek"][0]) * 0.5
    eye_px = (e["left"]["center"][1] + e["right"]["center"][1]) * 0.5
    brow_px = (b["left"][1] + b["right"][1]) * 0.5
    up = lambda px: float(chin_world[1] + (chin_px - px) * s)
    eye_dx = abs(e["right"]["center"][0] - e["left"]["center"][0]) * 0.5 * s
    eb = [e[k]["box"] for k in ("left", "right")]
    eye_hw = np.mean([(bx[2] - bx[0]) * 0.5 for bx in eb]) * s
    eye_hh = np.mean([(bx[3] - bx[1]) * 0.5 for bx in eb]) * s
    cheek_hw = max(cheek_px * s, eye_dx + eye_hw * 1.4)
    jaw_hw = min(jaw_px * s, cheek_hw)
    eye_y = up(eye_px)
    crown = min(float(chin_world[1]) + (eye_y - float(chin_world[1])) / 0.47, hair_top_world - 0.01)
    p = HeadParams(cx=head_cx, chin_y=float(chin_world[1]), mouth_y=up(m["center"][1]), nose_y=up(portrait_lm["nose"][1]),
                   eye_y=eye_y, brow_y=up(brow_px), crown_y=crown, neck_y=float(neck_y),
                   cheek_hw=float(cheek_hw), jaw_hw=float(jaw_hw), chin_hw=float(jaw_hw * 0.24),
                   eye_dx=float(eye_dx), eye_hw=float(eye_hw), eye_hh=float(max(eye_hh, eye_hw * 0.45)),
                   mouth_hw=float(max((m["right"] - m["left"]) * 0.5 * s, jaw_hw * 0.18)),
                   nose_h=float(cheek_hw * 0.07))
    p.front = float(cheek_hw * 1.15)
    p.back = float(cheek_hw * 1.35)
    p.neck_r = float(cheek_hw * 0.6)
    p.cz = float(face_front_z - p.front)
    return p


# ------------------------------------------------------------------------------------- texture

def tps_fit(src: np.ndarray, dst: np.ndarray, reg: float = 1e-6):
    """Thin-plate spline mapping src points (N,2) -> dst points (N,2); returns a callable."""
    n = len(src)
    d = np.linalg.norm(src[:, None] - src[None], axis=2)
    K = np.where(d > 0, d ** 2 * np.log(d + 1e-12), 0.0) + reg * np.eye(n)
    P = np.hstack([np.ones((n, 1)), src])
    A = np.zeros((n + 3, n + 3))
    A[:n, :n], A[:n, n:], A[n:, :n] = K, P, P.T
    sol = np.linalg.solve(A, np.vstack([dst, np.zeros((3, 2))]))
    w, a = sol[:n], sol[n:]

    def f(q: np.ndarray) -> np.ndarray:
        dq = np.linalg.norm(q[:, None] - src[None], axis=2)
        U = np.where(dq > 0, dq ** 2 * np.log(dq + 1e-12), 0.0)
        return a[0] + q @ a[1:] + U @ w
    return f


def _canon_points(p: HeadParams, size: int) -> np.ndarray:
    c = canonical_uv_landmarks(p)
    # same order as face_landmarks.anchor_points (image-left eye = the character's right eye)
    order = ["eye_r", "eye_l", "brow_r", "brow_l", "nose", "mouth_r", "mouth_l", "mouth", "chin", "jaw_r", "jaw_l"]
    return np.array([c[k] for k in order]) * size


def face_texture(portrait: np.ndarray, lm: Dict[str, Any], p: HeadParams, size: int = 1024,
                 bangs_free: bool = True, neck_skin: Optional[np.ndarray] = None
                 ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The portrait warped (TPS through the landmarks) onto the canonical face layout. Outside the
    face — and over the forehead above the brows, where the 3D bangs hang — it is replaced by skin,
    so hair is never printed onto the skin under the real hair geometry."""
    from .face_landmarks import anchor_points
    src = _canon_points(p, size)
    dst = anchor_points(lm)[:11]
    # pin the texture border to a similarity transform of the face so the warp stays tame outside
    sc = np.linalg.norm(dst[0] - dst[1]) / max(np.linalg.norm(src[0] - src[1]), 1e-6)
    cs, cd = src.mean(axis=0), dst.mean(axis=0)
    ring = np.array([[0, 0], [size, 0], [0, size], [size, size], [size / 2, 0], [size / 2, size], [0, size / 2], [size, size / 2]], float)
    src_all = np.vstack([src, ring])
    dst_all = np.vstack([dst, cd + (ring - cs) * sc])
    f = tps_fit(src_all, dst_all)
    gy, gx = np.mgrid[0:size, 0:size].astype(np.float64) + 0.5
    q = f(np.stack([gx.ravel(), gy.ravel()], axis=1))
    coords = [q[:, 1].reshape(size, size), q[:, 0].reshape(size, size)]
    tex = np.stack([ndimage.map_coordinates(portrait[..., k].astype(np.float64), coords, order=1, mode="nearest")
                    for k in range(3)], axis=-1)
    skin = np.asarray(lm["skin_rgb"], dtype=np.float64)
    # the face region, in canonical texture space: the jawline (jaw ends -> chin) up past the brows
    # at cheek width. Everything drawn inside it — eyes, brows, nose, mouth, stray strands — is kept;
    # eyes that touch the bangs are not "holes" in the skin, so a skin-mask test would lose them.
    face = face_polygon_mask(p, size)
    keep = face.copy()
    brow_top = min(src[2][1], src[3][1]) - 0.25 * np.linalg.norm(src[0] - src[2])
    if bangs_free:
        # above the brows the 3D bangs carry the hair: the skin under them is skin
        hairish = np.linalg.norm(tex - skin, axis=2) > 60.0
        keep &= ~((gy < brow_top) & hairish)
    fm = face
    keep = ndimage.binary_erosion(keep, iterations=1)
    low = np.asarray(neck_skin, dtype=np.float64) if neck_skin is not None else skin
    out = _fill(tex, keep, low)
    b = int(TEXTURE_BORDER * size * 0.6)
    out[:b], out[-b:], out[:, :b], out[:, -b:] = low, low, low, low
    # forehead: the 3D bangs do not cover the part line, so the fill above the brows is what the
    # camera sees between the strands — give it the portrait's own skin tone (the matched tone
    # belongs to the jaw/neck seam), on a soft ramp so no line shows at brow_top
    w = np.clip((brow_top - gy) / (0.06 * size), 0.0, 1.0)[..., None]
    out = out * (1.0 - w) + np.asarray(skin, dtype=np.float64)[None, None, :] * w
    rep = {"warp_scale": round(float(sc), 4), "face_texels": int(fm.sum()),
           "bangs_removed_texels": int((fm & ~keep).sum()) if bangs_free else 0,
           "landmark_residual_px": float(np.abs(f(src) - dst).max())}
    return np.clip(out, 0, 255).astype(np.uint8), rep


def face_polygon_mask(p: HeadParams, size: int) -> np.ndarray:
    """Texture-space mask of the face: below, the jawline from each jaw end through the chin; above,
    a line just over the brows; at the sides, the cheeks."""
    c = canonical_uv_landmarks(p)
    pts = []
    jl, jr, ch_ = c["jaw_l"] * size, c["jaw_r"] * size, c["chin"] * size
    for t in np.linspace(0, 1, 12):                                   # right jaw -> chin -> left jaw
        pts.append(jr + (ch_ - jr) * t + np.array([0.0, 0.0]) * t)
    for t in np.linspace(0, 1, 12)[1:]:
        pts.append(ch_ + (jl - ch_) * t)
    brow_v = min(c["brow_l"][1], c["brow_r"][1]) * size
    eye_h = abs(c["brow_l"][1] - c["eye_l"][1]) * size
    top_v = brow_v - 1.6 * eye_h
    cheek_u = planar_uv(p, np.array([[p.cx + p.cheek_hw, p.eye_y, 0.0]]))[0][0] * size
    cheek_l = 2 * (c["nose"][0] * size) - cheek_u
    pts += [np.array([cheek_u, c["eye_l"][1] * size]), np.array([cheek_u, top_v]),
            np.array([cheek_l, top_v]), np.array([cheek_l, c["eye_r"][1] * size])]
    from PIL import ImageDraw
    im = Image.new("L", (size, size), 0)
    ImageDraw.Draw(im).polygon([tuple(q) for q in pts], fill=255)
    return np.asarray(im) > 127


def _fill(img: np.ndarray, keep: np.ndarray, skin: np.ndarray) -> np.ndarray:
    """Replace pixels outside `keep` by skin, blended across a two-pixel soft edge."""
    soft = ndimage.gaussian_filter(keep.astype(np.float64), 2.0)
    blend = np.clip(soft * 1.6, 0.0, 1.0)[..., None]
    return img * blend + skin * (1.0 - blend)


# ------------------------------------------------------------------------------------- template asset

def template_glb(p: HeadParams = HeadParams()) -> bytes:
    """The canonical head as a glTF with its morph targets (the shipped template asset)."""
    from ..gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
    head = build(p)
    uv = head_uv(p, head)
    mo = morphs(p, head["pos"])
    b = GlbBuilder()
    prim = {"attributes": {"POSITION": b.add_accessor(head["pos"].astype(np.float32), ARRAY_BUFFER, with_bounds=True),
                           "TEXCOORD_0": b.add_accessor(uv.astype(np.float32), ARRAY_BUFFER)},
            "indices": b.add_accessor(head["tris"].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER),
            "targets": [{"POSITION": b.add_accessor(mo[k].astype(np.float32), ARRAY_BUFFER, with_bounds=True)} for k in EXPRESSIONS],
            "material": 0}
    doc = {"asset": {"version": "2.0", "generator": "lumina forge canonical head"}, "scene": 0,
           "scenes": [{"nodes": [0]}], "nodes": [{"name": "canonical_anime_head", "mesh": 0}],
           "meshes": [{"name": "canonical_anime_head", "primitives": [prim], "extras": {"targetNames": EXPRESSIONS},
                       "weights": [0.0] * len(EXPRESSIONS)}],
           "materials": [{"name": "Face", "pbrMetallicRoughness": {"baseColorFactor": [0.96, 0.82, 0.72, 1.0]}}],
           "extras": {"canonical_head_params": asdict(p), "uv_landmarks": {k: v.tolist() for k, v in canonical_uv_landmarks(p).items()}}}
    return b.finish(doc)


# ------------------------------------------------------------------------------------- graft

FACE_LABEL, HAIR_LABEL, BODY_LABEL = 0, 1, 2   # vrm_export material labels the drawing cut assigns
N_EXP = 2.6                                   # the superellipse exponent of the head cross-section


def world_anchors(pos: np.ndarray, tris: np.ndarray, labels: np.ndarray,
                  joints: Dict[str, np.ndarray], cut_report: Dict[str, Any]) -> Dict[str, float]:
    """The world-space measurements `fit_params` needs, taken off the forged mesh itself:
    * chin height from the drawing registration's head/body cut;
    * the top of the hair is the mesh's own highest point (the character is head-to-toe);
    * the face front is the forward-most extent of the face triangles at eye level, so the
      canonical face front lands where the drawing's face sits (the hair hangs around it);
    * the neck stub bottom is the skeleton's neck joint (the collar line)."""
    cx = float(joints["head"][0])
    chin_y = float(cut_report["chin_y"])
    hair_top_world = float(pos[:, 1].max())
    eye_y = float(joints["eye"][1])
    face_v = np.unique(tris[labels == FACE_LABEL].reshape(-1))
    face_front_z = float(pos[:, 2].max())
    if len(face_v):
        fp = pos[face_v]
        near = np.abs(fp[:, 1] - eye_y) < 0.035
        if int(near.sum()) > 8:
            face_front_z = float(np.percentile(fp[near, 2], 98))
    return {"cx": cx, "chin_y": chin_y, "hair_top_world": hair_top_world,
            "face_front_z": face_front_z, "neck_y": float(joints["neck"][1])}


def offset_bangs(pos: np.ndarray, tris: np.ndarray, labels: np.ndarray, p: HeadParams,
                 mm: float = 6.0) -> np.ndarray:
    """Float the front hair `mm` millimetres forward along +Z.

    Only hair-region vertices in the bangs zone (front half of the head, above the eye line,
    within the face's width) move, and each vertex's shift fades smoothly to zero at the zone's
    borders, so the surface cannot tear where bangs meet side hair or the face cut's rim. The
    bangs then hang clearly in front of the smooth forehead: the compiler's bangs-shadow bake
    sees real skin between them, and nothing intersects or scars the face."""
    x, y, z = pos[:, 0] - p.cx, pos[:, 1], pos[:, 2] - p.cz
    wy = _smooth((y - (p.eye_y - 2.6 * p.eye_hh)) / (1.6 * p.eye_hh))       # below the eyes: none
    wx = _smooth((1.3 * p.cheek_hw - np.abs(x)) / (0.5 * p.cheek_hw))       # temples: none
    wz = _smooth((z - 0.25 * p.front) / (0.3 * p.front))                    # back half: none
    hair_v = np.zeros(len(pos), dtype=bool)
    hair_tris = tris[labels == HAIR_LABEL]
    if len(hair_tris):
        hair_v[np.unique(hair_tris.reshape(-1))] = True
    d = np.zeros_like(pos)
    d[:, 2] = (mm / 1000.0) * wy * wx * wz * hair_v
    return pos + d


def canonical_surface_z(p: HeadParams, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """World +Z of the canonical head's own front surface at (x, y): the superellipse of the
    cross-section (`build`'s parametrisation), so lateral points sit on the rounded cheek, not on
    the centre-plane depth."""
    w = np.maximum(half_width(p, y), 1e-6)
    t = np.clip(np.abs(x - p.cx) / w, 0.0, 1.0)
    z = front_depth(p, y, x) * np.maximum(1.0 - t ** N_EXP, 0.0) ** (1.0 / N_EXP)
    return p.cz + z


def collar_front_z(pos: np.ndarray, tris: np.ndarray, labels: np.ndarray, cx: float, neck_y: float,
                   chin_y: float, neck_r: float) -> Optional[float]:
    """World +Z of the forged body's collar front: the forward-most body geometry in the neck band
    between the collar line and the chin (the high collar stands in front of the body's own neck).
    `None` when the band is too sparse to measure."""
    cen = pos[tris].mean(axis=1)
    sel = ((labels == BODY_LABEL) & (cen[:, 1] > neck_y + 0.004) & (cen[:, 1] < chin_y - 0.004)
           & (np.abs(cen[:, 0] - cx) <= 1.5 * neck_r))
    if int(sel.sum()) < 8:
        return None
    v = np.unique(tris[sel].reshape(-1))
    return float(np.percentile(pos[v, 2], 92))


def _skin_mask(albedo: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """Per-vertex true where the atlas texel under `uv` reads as warm anime skin (not armour blue,
    not hair navy): red clearly ahead of blue and of green, and bright enough to be lit skin."""
    from .vrm_export import sample                      # same texel convention as the rest of forge
    rgb = sample(albedo, uv) / 255.0
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    return (r - b > 0.08) & (r - g > 0.03) & (r > 0.40)


def carve_intruders(pos: np.ndarray, tris: np.ndarray, labels: np.ndarray, p: HeadParams,
                    margin: float = 0.003, expand: float = 1.0,
                    albedo: Optional[np.ndarray] = None, uv: Optional[np.ndarray] = None,
                    ) -> Tuple[np.ndarray, np.ndarray, Dict[str, int]]:
    """Keep the image-to-3D mesh from poking through the grafted head's cheeks, eye windows and collar.

    Three push-only tucks, all *without* culling: deleting triangles would open holes in the hollow
    hair / body shells whose interior then shows through as black notches.

    * hair, cheek-jaw window: the generator's sideburn volume sits up to ~2.7 cm *in front of* the
      canonical cheek inside the silhouette (the black ovals on the lower cheeks). Every hair vertex
      inside the silhouette whose +Z is proud of the canonical surface is slid back to `margin`
      behind it, hidden inside the closed canonical head where the smooth cheek covers it. The
      lateral support is one-sided (it dies at the silhouette edge) so no pushed sheet ever sticks
      out beside the face; the depth ramp is wide (1 -> 13 mm of penetration) so the shell folds
      smoothly instead of tearing.
    * hair, front eye windows: lumpy bang overhangs directly over the painted eyes get the same
      push, tucked under the painted brow / eye texture.
    * body, collar band: the fused under-chin / neck skin shell stands in front of the armour
      collar's front face (the pale tab over the chest). Skin-coloured body vertices in the neck
      band are tucked to just behind the measured collar front, inside the collar tube.

    Vertices outside their window (the sideburn locks that frame the face, the collar armour) never
    move. `keep` is all-true: nothing is culled."""
    x, y, z = pos[:, 0] - p.cx, pos[:, 1], pos[:, 2]
    surf = canonical_surface_z(p, pos[:, 0], y)
    pen = z - surf                                          # > 0: in front of the canonical surface
    hair_v = np.zeros(len(pos), dtype=bool)
    body_v = np.zeros(len(pos), dtype=bool)
    hair_v[np.unique(tris[labels == HAIR_LABEL].reshape(-1))] = True
    body_v[np.unique(tris[labels == BODY_LABEL].reshape(-1))] = True
    # cheek / jaw window: strictly inside the silhouette, from under the chin up past the eye line
    hw = half_width(p, y) * expand
    wx = _smooth((hw - np.abs(x)) / (0.10 * p.cheek_hw + 1e-9))
    wy = _smooth((y - (p.chin_y - 0.025)) / 0.012) * _smooth(((p.eye_y + 0.9 * p.eye_hh) - y) / 0.012)
    wz = _smooth((pen - 0.001) / 0.012)                     # at the surface: no move; 13 mm proud: full
    w_cheek = np.clip(wx * wy * wz, 0.0, 1.0) * hair_v
    # front eye windows: lumpy overhang triangles directly over the painted eyes
    w_eye = np.zeros(len(pos))
    for side in (1.0, -1.0):
        ex = _smooth((1.5 * p.eye_hw - np.abs(x - side * p.eye_dx)) / (0.5 * p.eye_hw))
        ey = _smooth((p.eye_y + 1.6 * p.eye_hh - y) / (0.5 * p.eye_hh)) * \
            _smooth((y - (p.eye_y - 1.8 * p.eye_hh)) / (0.5 * p.eye_hh))
        w_eye = np.maximum(w_eye, ex * ey * wz * hair_v)
    w = np.maximum(w_cheek, w_eye)
    new = pos.copy()
    new[:, 2] = z + (surf - margin - z) * w
    pushed = int((w > 0.05).sum())
    # body neck / under-chin skin shell standing proud of the measured collar front
    body_pushed = 0
    if albedo is not None and uv is not None and p.collar_z > 0.0:
        tgt = p.collar_z - p.collar_margin - 0.002
        skin = _skin_mask(albedo, uv)
        band = (y > p.neck_y - 0.060) & (y < p.chin_y + 0.035) & (z > tgt + 0.001)
        wxs = _smooth((1.6 * p.neck_r + 0.010 - np.abs(x)) / (0.006 + 1e-9))
        wys = _smooth((y - (p.neck_y - 0.060)) / 0.006)
        wzs = _smooth((z - (tgt + 0.001)) / 0.010)
        w_body = np.clip(wxs * wys * wzs, 0.0, 1.0) * body_v * skin * band
        new[:, 2] += (tgt - z) * w_body * (1.0 - w)
        body_pushed = int((w_body > 0.05).sum())
    # cull the sideburn cup's backward-facing shell wall: with a two-sided cel shader its
    # flipped normal shades near-black, which is what read as the black ovals on the lower
    # cheeks; behind it the pushed sheet / canonical cheek / bang locks take over.
    cen = pos[tris].mean(axis=1)
    n = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])
    zone = ((cen[:, 1] > p.chin_y - 0.030) & (cen[:, 1] < p.eye_y + 0.020) &
            (np.abs(cen[:, 0] - p.cx) < 1.9 * p.cheek_hw) &
            (cen[:, 2] > canonical_surface_z(p, cen[:, 0], cen[:, 1]) - 0.005))
    cull = (labels == HAIR_LABEL) & zone & (n[:, 2] < -0.2)
    keep = ~cull
    culled = int(cull.sum())
    return new, keep, {"intruders_pushed": pushed, "body_skin_pushed": body_pushed,
                       "shell_walls_culled": culled}


def graft(pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, labels: np.ndarray, p: HeadParams,
          bangs_mm: float = 6.0, n_rows: int = 120, n_cols: int = 144,
          albedo: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Replace the fused face soup with the canonical head.

    `pos/uv/tris/labels` come from the drawing cut (face_projection.split_by_drawing). The
    FACE-labelled triangles — the lumpy fused face core — are removed; the character's hair and
    body stay; the canonical head is appended as the new Face material with its own UV chart and
    every expression morph as a per-vertex delta (zero outside the head). Returns the merged mesh
    plus `head_vertex` (the appended vertex slice, (start, end)), `morphs` ({name: (V,3)}) and a
    report."""
    pos = offset_bangs(pos, tris, labels, p, bangs_mm)
    pos, tri_keep, carve = carve_intruders(pos, tris, labels, p, albedo=albedo, uv=uv)
    tris = tris[tri_keep]
    labels = labels[tri_keep]
    head = build(p, n_rows, n_cols)
    head_uvs = head_uv(p, head)
    off = len(pos)
    keep = labels != FACE_LABEL
    pos_m = np.vstack([pos, head["pos"]])
    uv_m = np.vstack([uv, head_uvs])
    tris_m = np.vstack([tris[keep], head["tris"] + off]).astype(np.int64)
    labels_m = np.concatenate([labels[keep], np.full(len(head["tris"]), FACE_LABEL, dtype=np.int64)])
    mo = morphs(p, head["pos"])
    morphs_full: Dict[str, np.ndarray] = {}
    for k in EXPRESSIONS:
        d = np.zeros((len(pos_m), 3))
        d[off:] = mo[k]
        morphs_full[k] = d
    moved = int((np.abs(np.concatenate([mo[k] for k in EXPRESSIONS], axis=1)).sum(axis=1) > 0).sum())
    return {"pos": pos_m, "uv": uv_m, "tris": tris_m, "labels": labels_m,
            "head_vertex": (off, off + len(head["pos"])), "morphs": morphs_full,
            "report": {"head_vertices": len(head["pos"]), "head_triangles": int(len(head["tris"])),
                       "face_triangles_removed": int((~keep).sum()), "bangs_offset_mm": bangs_mm,
                       "morph_vertices": moved, "expressions": list(EXPRESSIONS), **carve}}


def chin_skin(rgb: np.ndarray, lm: Dict[str, Any]) -> np.ndarray:
    """Skin tone at the portrait's chin/jaw edge: the median skin pixel in the band between the
    mouth and the chin — the tone the neck must match under the grafted head."""
    from .face_landmarks import skin_mask
    skin = np.asarray(lm["skin_rgb"], dtype=np.float64)
    sm = skin_mask(np.asarray(rgb, dtype=np.float64), skin)
    my = int(round(float(lm["mouth"]["center"][1])))
    chy = int(round(float(lm["chin"][1])))
    cx = int(round(float(lm["center_x"])))
    half = max(int(0.6 * float(lm["eye_distance"])), 4)
    band = rgb[max(my, 0):chy + 1, max(cx - half, 0):cx + half + 1]
    sel = sm[max(my, 0):chy + 1, max(cx - half, 0):cx + half + 1]
    px = band[sel]
    return np.median(px.astype(np.float64), axis=0) if len(px) else skin


def match_neck_tone(face_skin: np.ndarray, neck_rgb: np.ndarray, weight: float = 0.5) -> np.ndarray:
    """The face texture's skin fill, pulled halfway toward the body mesh's own neck colour, so the
    grafted head's neck stub and the body's neck read as one continuous tone (no visible seam)."""
    a = np.asarray(face_skin, dtype=np.float64)
    b = np.asarray(neck_rgb, dtype=np.float64)
    return a * (1.0 - weight) + b * weight


def atlas_neck_colour(atlas: np.ndarray, uv: np.ndarray, pos: np.ndarray, tris: np.ndarray,
                      labels: np.ndarray, neck_y: float, chin_y: float) -> Optional[np.ndarray]:
    """Median colour of the body atlas over the neck band (between the collar and the chin cut)."""
    from .vrm_export import sample
    cen = pos[tris].mean(axis=1)
    sel = (labels == 2) & (cen[:, 1] > neck_y - 0.02) & (cen[:, 1] < chin_y)
    if int(sel.sum()) < 4:
        return None
    v = np.unique(tris[sel].reshape(-1))
    return np.median(sample(atlas, uv[v]), axis=0)


def template_path() -> str:
    """Where the shipped canonical head template asset lives (inside the compiler package)."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "assets", "canonical_anime_head.glb")


def write_template(path: Optional[str] = None, p: Optional[HeadParams] = None) -> str:
    """Write the canonical anime head template (geometry + all morph targets) to the assets
    folder; the pipeline grafts from code, and this asset is the shipped, inspectable template."""
    path = path or template_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(template_glb(p if p is not None else HeadParams()))
    return path
