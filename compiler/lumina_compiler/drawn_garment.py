# SPDX-License-Identifier: MPL-2.0
"""Clothes from a character's drawing, fitted to that character's own finished body.

Each piece that overlaps another (a coat, a glove cuff, a boot) is drawn, sculpted and attached by itself. The
functions here take a sculpt from the generator to a skinned garment:

  Body        the compiled character, posed with its arms lowered the way the artwork stands
  place       size and position from the drawing the piece was sculpted from; depth from the body inside it
  tidy        close pinholes and cut drawn openings while the piece is a solid, so every edge stays closed
  clear       move cloth out of the body and the layers under it, both sides of the cloth together
  weigh       follow the skin it lies on; what hangs below the hips follows the hips and its spring chains
  hang        spring chains for coat tails and skirts, split where the drawing is split
  paint       the image model paints pictures of the finished piece (as draw-hair does)
  write       a .glb for the recipe field `drawn_garments`

The hands stay the character's own: a sculpted hand has no joints that match the skeleton's.
"""
from __future__ import annotations

import io
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import drawn_hair as dh
from . import face_portrait as fp
from .gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
from .schemas import ManifestError


# -------------------------------------------------------------------------------------------- body

class Body:
    """A compiled character as posed layers: positions, normals and dense weights over humanoid bones."""

    def __init__(self, bundle: str, arm: float = 50.0, without: Sequence[str] = (), stand_in: str = "", legs: float = 0.0):
        self.b = fp.Bundle(bundle)
        self.stand_in = re.compile(stand_in) if stand_in else None   # clothes that take the place of a body the base left out
        doc = self.b.g.doc
        self.names = [n.get("name") for n in doc["nodes"]]
        self.world = [np.asarray(w) for w in self.b.g.node_world_matrices()]
        self.bones = {k: self.names.index(v) for k, v in vrm_bones(self.b.rig).items() if v in self.names}
        self.joints = sorted(self.bones, key=lambda k: self.bones[k])
        self.rest = {k: self.world[n][:3, 3].copy() for k, n in self.bones.items()}
        parent = {c: i for i, n in enumerate(doc["nodes"]) for c in n.get("children", [])}
        column = {self.bones[k]: i for i, k in enumerate(self.joints)}

        def owner(n):
            while n is not None and n not in column:
                n = parent.get(n)
            return column.get(n, self.joints.index("hips"))

        self.under = {}
        for k in self.joints:
            n, line = self.bones[k], []
            while n is not None:
                line.append(n)
                n = parent.get(n)
            self.under[k] = set(line)
        self.D = self.pose(arm, legs)
        guards = self.guards(arm)
        self.layers: List[Dict[str, Any]] = []
        for node in doc["nodes"]:
            if "mesh" not in node:
                continue
            slots = [owner(j) for j in doc["skins"][node["skin"]]["joints"]] if "skin" in node else None
            for prim in doc["meshes"][node["mesh"]]["primitives"]:
                q = next(x for x in self.b.prims if x["p"] is prim)
                if any(w in q["mat"] for w in without):
                    continue
                W = np.zeros((len(q["pos"]), len(self.joints)))
                if slots:
                    J = np.asarray(slots)[self.b.g.read_accessor(prim["attributes"]["JOINTS_0"]).astype(int)]
                    np.add.at(W, (np.arange(len(W))[:, None], J), self.b.g.read_accessor(prim["attributes"]["WEIGHTS_0"]).astype(float))
                else:
                    W[:, self.joints.index("head")] = 1
                W /= np.maximum(W.sum(1, keepdims=True), 1e-9)
                P = self.move(q["pos"], W)
                if slots and guards:                          # a guard goes part of the way with the arm, as it does in the game
                    first = np.asarray(doc["skins"][node["skin"]]["joints"])[self.b.g.read_accessor(prim["attributes"]["JOINTS_0"])[:, 0].astype(int)]
                    for n, M in guards.items():
                        on = first == n
                        P[on] = q["pos"][on] @ M[:3, :3].T + M[:3, 3]
                self.layers.append(dict(q, pos=P, W=W))

    def guards(self, arm: float) -> Dict[int, np.ndarray]:
        """Where the joints of shoulder guards go when the arms come down: {node: how it moves}. The runtime's `_apply_constraints`, for the one pose used here."""
        from scipy.spatial.transform import Rotation as R
        out, names = {}, {v: k for k, v in vrm_bones(self.b.rig).items()}
        for c in self.b.rig.get("node_constraints") or []:
            limb = names.get(c.get("source"))
            if limb not in ("leftUpperArm", "rightUpperArm") or limb not in self.joints or c.get("bone") not in self.names or c.get("type") not in ("rotation", "swing"):
                continue
            turn, w = R.from_matrix(self.D[self.joints.index(limb)][:3, :3]), float(c.get("weight", 1.0))
            if c["type"] == "rotation":
                turned = R.from_rotvec(turn.as_rotvec() * w)
            else:                                             # strapped: counted from the pose it was fitted in
                along, fitted = np.array([1.0 if limb.startswith("left") else -1.0, 0, 0]), R.from_quat(c.get("fitted") or [0, 0, 0, 1])
                turned = R.from_matrix(strapped(along, turn.apply(along)) @ strapped(along, fitted.apply(along)).T) * R.from_rotvec(fitted.as_rotvec() * w)
            n = self.names.index(c["bone"])
            at, M = self.world[n][:3, 3], np.eye(4)
            M[:3, :3] = turned.as_matrix()
            M[:3, 3] = at - M[:3, :3] @ at
            out[n] = M
        return out

    def pose(self, arm: float, legs: float = 0.0) -> np.ndarray:
        """Arms lowered by `arm` degrees, each leg out to its side by `legs`, the feet flat on the floor."""
        D = np.tile(np.eye(4), (len(self.joints), 1, 1))
        for bone, a in (("leftUpperArm", -arm), ("rightUpperArm", arm), ("leftUpperLeg", legs), ("rightUpperLeg", -legs)):
            if bone not in self.bones or not a:
                continue
            a = np.radians(a)
            R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
            at = self.rest[bone]
            for i, k in enumerate(self.joints):
                if self.bones[bone] in self.under[k]:
                    D[i, :3, :3], D[i, :3, 3] = R, at - R @ at
            foot = bone.replace("UpperLeg", "Foot")
            if foot != bone and foot in self.bones:
                for i, k in enumerate(self.joints):
                    if self.bones[foot] in self.under[k]:
                        D[i, :3, :3], D[i, :3, 3] = np.eye(3), at + R @ (self.rest[foot] - at) - self.rest[foot]
        if legs and "leftFoot" in self.bones:                 # legs apart reach less far down: the whole figure stands lower
            i = self.joints.index("leftFoot")
            D[:, 1, 3] -= D[i, 1, 3]
        return D

    def at(self, bone: str) -> np.ndarray:
        """Where a bone starts, in the lowered-arm pose."""
        i = self.joints.index(bone)
        return self.D[i, :3, :3] @ self.rest[bone] + self.D[i, :3, 3]

    def move(self, P: np.ndarray, W: np.ndarray, back: bool = False) -> np.ndarray:
        M = np.einsum("vj,jab->vab", W, self.D)
        if back:
            return np.einsum("vab,vb->va", np.linalg.inv(M[:, :3, :3]), P - M[:, :3, 3])
        return np.einsum("vab,vb->va", M[:, :3, :3], P) + M[:, :3, 3]

    def skin(self) -> List[Dict[str, Any]]:
        return [q for q in self.layers if "SKIN" in q["mat"] or "Glove" in q["mat"] or self.stands_in(q)]

    def stands_in(self, q) -> bool:
        return bool(self.stand_in and self.stand_in.search(q["mat"]))

    def mannequin(self, extra: Sequence[Dict[str, Any]] = (), dressed: bool = False, suit: Sequence[float] = (150.0, 152, 158)) -> List[Dict[str, Any]]:
        """The body as a dressmaker's dummy: head and hands as they are, a plain suit from the neck down, grey unless told otherwise."""
        J, out = self.joints, []
        bare = [k for k, j in enumerate(J) if any(w in j for w in ("head", "neck", "Eye", "Hand", "Thumb", "Index", "Middle", "Ring", "Little"))]
        for q in self.drawable():
            if dressed and self.stands_in(q):                 # gone from the finished character
                continue
            if not ("Body" in q["mat"] and "SKIN" in q["mat"]) and not self.stands_in(q):
                out.append(q)
                continue
            own = (q["W"][:, bare].sum(1) > 0.5)[q["tri"]].all(1) if not self.stands_in(q) else np.zeros(len(q["tri"]), bool)
            if own.any():
                out.append(dict(q, tri=q["tri"][own]))
            if (~own).any():
                out.append(dict(q, tri=q["tri"][~own], img=None, alpha=None, rgb=np.array(suit, float)))
        return out + list(extra)

    def cloud(self, layers=None) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        layers = self.layers if layers is None else layers
        layers = [q for q in layers if not any(w in q["mat"] for w in ("Eye", "Mouth", "Brow"))]
        trunk = [k for k, j in enumerate(self.joints) if j in ("spine", "chest", "upperChest", "leftShoulder", "rightShoulder", "neck")]
        out = []
        for q in layers:
            # of a top that stands in for a torso only the torso counts, not its loose sleeves and hem
            use = q["W"][:, trunk].sum(1) > 0.6 if self.stands_in(q) else np.ones(len(q["pos"]), bool)
            out.append((q["pos"][use], dh.vertex_normals(q["pos"], q["tri"])[use], q["W"][use]))
        return tuple(np.concatenate([o[k] for o in out]) for k in range(3))

    def drawable(self, extra: Sequence[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
        out = []
        for q in self.layers:
            img, entry = self.b.tex(q["mat"]), self.b.mats[q["mat"]]
            rgb = np.array(entry["albedo_mean"][:3])
            rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.maximum(rgb, 1e-9) ** (1 / 2.4) - 0.055) * 255
            out.append(dict(q, img=img, rgb=rgb, alpha=img[..., 3] if img is not None and entry.get("alpha_mode") != "OPAQUE" else None))
        return out + list(extra)


def strapped(out: np.ndarray, limb: np.ndarray) -> np.ndarray:
    """How a guard sits on a limb: along it, its outside away from the body (LuminaActor._strapped)."""
    t = np.clip((limb @ out - 0.7) / 0.28, 0, 1)
    t = t * t * (3 - 2 * t)
    side = out + (np.array([0.0, 1, 0]) - out) * t
    side = side - limb * (side @ limb)
    side /= np.linalg.norm(side)
    return np.stack([side, limb, np.cross(side, limb)], 1)


def vrm_bones(rig: Dict[str, Any]) -> Dict[str, str]:
    """lumina_rig.json's bone map keyed by VRM's names: leftUpperArm, rightIndexProximal, ..."""
    bones = rig["humanoid_bones"]
    out = {k[0].lower() + k[1:]: v for k, v in bones.items() if k != "fingers"}
    for side, fingers in (bones.get("fingers") or {}).items():
        out.update({side + k: v for k, v in fingers.items()})
    return out


# ------------------------------------------------------------------------------------------- place

def place(V: np.ndarray, mask: np.ndarray, cam: Dict[str, float], yaw: float, body: Body, room: float = 0.012,
          surround: bool = True) -> np.ndarray:
    """A sculpt in the character's own space: size and place from its drawing's outline, depth from the body."""
    from scipy.optimize import minimize
    from scipy.ndimage import binary_closing
    R, s = 256, cam["size"]
    want = np.asarray(Image.fromarray(mask).resize((R, R)))
    ys, xs = np.nonzero(mask)
    lo, hi = V.min(0), V.max(0)
    mid = (lo + hi) / 2
    k = np.array([np.ptp(xs) / (hi - lo)[0], np.ptp(ys) / (hi - lo)[1]]) / dh.RES * s
    c = np.array([(xs.min() + xs.max()) / 2 / dh.RES * s - s / 2, cam["cy"] + s / 2 - (ys.min() + ys.max()) / 2 / dh.RES * s])

    def at(p, dz=0.0, deep=1.0):
        Q = (V - mid) * [k[0] * p[0], k[1] * p[1], np.sqrt(k[0] * p[0] * k[1] * p[1]) * deep]
        return Q + [c[0] + p[2] * 0.01, c[1] + p[3] * 0.01, dz]

    def miss(p):
        q = at(p)
        x = np.clip((q[:, 0] + s / 2) / s * R, 0, R - 1).astype(int)
        y = np.clip((cam["cy"] + s / 2 - q[:, 1]) / s * R, 0, R - 1).astype(int)
        m = np.zeros((R, R), bool)
        m[y, x] = True
        m = binary_closing(m, iterations=2)
        return 1 - (m & want).sum() / max((m | want).sum(), 1)

    x = np.array([1.0, 1, 0, 0])
    p = minimize(miss, x, method="Nelder-Mead", options={"maxiter": 160, "initial_simplex": np.array([x] + [x + np.eye(4)[i] * [0.05, 0.05, 1, 1][i] for i in range(4)])}).x
    Q = at(p)
    if not surround:
        return dh.turn(Q, -yaw) + [0, 0, cam["cz"]]
    # depth: the same room in front of the body as behind it, and never less than `room`
    P, _, W = body.cloud()
    trunk = W[:, [body.joints.index(j) for j in body.joints if j in ("spine", "chest", "upperChest", "hips", "neck", "leftShoulder", "rightShoulder")]].sum(1) > 0.6
    T = dh.toward(P[trunk], cam, yaw)
    cell = 0.012
    _gaps_f, _gaps_b = [], []
    key = lambda A: (np.floor(A[:, 0] / cell).astype(int) * 4096 + np.floor(A[:, 1] / cell).astype(int))
    kq, kt = key(Q), key(T)
    order_q, order_t = np.argsort(kq), np.argsort(kt)
    uq, sq = np.unique(kq[order_q], return_index=True)
    ut, st = np.unique(kt[order_t], return_index=True)
    fq, bq = np.maximum.reduceat(Q[order_q, 2], sq), np.minimum.reduceat(Q[order_q, 2], sq)
    ft, bt = np.maximum.reduceat(T[order_t, 2], st), np.minimum.reduceat(T[order_t, 2], st)
    _, a, b = np.intersect1d(uq, ut, return_indices=True)
    span = fq[a] - bq[a]
    both = span > 0.5 * (ft[b] - bt[b])                       # places where the cloth goes round, not just behind
    if both.sum() < 10:
        both = np.ones(len(a), bool)
    front, back, bf, bb = fq[a][both], bq[a][both], ft[b][both], bt[b][both]
    deep = float(np.clip(np.percentile((bf - bb + 2 * room) / np.maximum(front - back, 1e-3), 78), 0.95, 1.05))   # rest_on and surround see to the rest
    dz = float(np.median((bf + bb) / 2 - deep * (front + back) / 2))
    return dh.turn(at(p, dz, deep), -yaw) + [0, 0, cam["cz"]]


# -------------------------------------------------------------------------------------------- tidy

def opening(garment: np.ndarray, least: int = 5) -> np.ndarray:
    """Where a drawing shows a gap in a garment: not garment, with garment to the left and the right of it."""
    from scipy import ndimage
    left = np.maximum.accumulate(garment, 1)
    right = np.maximum.accumulate(garment[:, ::-1], 1)[:, ::-1]
    gap = left & right & ~garment
    gap = ndimage.binary_opening(gap, iterations=least)       # drawn lines and seams are not gaps
    out = np.zeros_like(gap)
    lab, n = ndimage.label(ndimage.binary_dilation(gap, iterations=6))
    for i in range(1, n + 1):
        part = gap & (lab == i)
        if part.sum() >= 400:
            out |= hull(part)                                 # a slit has straight sides, whatever shows through it
    return out


def closed(garment: np.ndarray, waist: int, near: int, wide: float) -> bool:
    """Whether a coat, drawn on its wearer, is done up: above the waist its two sides meet, but for a row of clasps."""
    mid = garment.shape[1] // 2
    rows = garment[waist - 60:waist, mid - near:mid + near]
    gaps = []
    for row in rows:
        on = np.nonzero(row)[0]
        gaps.append(np.diff(np.r_[-1, on, len(row)]).max() - 1)
    return float(np.median(gaps)) < wide


def hull(mask: np.ndarray) -> np.ndarray:
    from PIL import ImageDraw
    from scipy.spatial import ConvexHull
    q = np.argwhere(mask)[:, ::-1]
    img = Image.new("L", mask.shape[::-1])
    ImageDraw.Draw(img).polygon([tuple(int(v) for v in q[i]) for i in ConvexHull(q).vertices], fill=1)
    return np.asarray(img) > 0


def view_cut(mask: np.ndarray, cam: Dict[str, float], yaw: float, depth: float) -> Dict[str, Any]:
    a = np.radians(yaw)
    return {"right": [np.cos(a), 0, -np.sin(a)], "up": [0, 1, 0], "toward": [np.sin(a), 0, np.cos(a)],
            "origin": [0, cam["cy"], cam["cz"]], "size": cam["size"], "mask": mask, "depth": depth}


def tidy(V: np.ndarray, F: np.ndarray, mesh_cfg: Dict[str, Any], faces: int, cuts: Sequence[Dict[str, Any]] = (),
         voxel: float = 0.0025, close: float = 0.005, smooth: float = 0.0022,
         legs: Optional[Tuple[float, float]] = None, shown: Optional[Dict[int, Dict[str, Any]]] = None) -> Tuple[np.ndarray, np.ndarray]:
    worker = Path(__file__).parent / "forge/workers/solid_worker.py"
    host = mesh_cfg.get("host")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        np.savez(t / "solid_job.npz", v=V, f=F, voxel=voxel, close=close, smooth=smooth, faces=faces,
                 patch=0.05 if shown else 0.0, shown=np.array(shown or {}, dtype=object),
                 apart=0.008 if legs else 0.0, between=np.array(legs or (0.0, 0.0)), cuts=np.array(list(cuts), dtype=object))

        def run(cmd):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                raise ManifestError("draw-garment: %s failed: %s" % (cmd[0], (r.stderr.strip().splitlines() or ["no output"])[-1]))

        if host:
            ssh = ["-F", "/dev/null", "-o", "BatchMode=yes"]
            work = (mesh_cfg.get("workdir") or "/tmp/lumina_hair").rstrip("/") + "/" + t.name     # its own folder: two characters may be dressed at once
            run(["ssh", *ssh, host, "mkdir -p " + shlex.quote(work)])
            run(["scp", "-q", *ssh, str(worker), str(t / "solid_job.npz"), "%s:%s/" % (host, work)])
            run(["ssh", *ssh, host, "cd %s && %s solid_worker.py solid_job.npz solid_out.npz" % (shlex.quote(work), shlex.quote(mesh_cfg["python"]))])
            run(["scp", "-q", *ssh, "%s:%s/solid_out.npz" % (host, work), str(t / "solid_out.npz")])
            run(["ssh", *ssh, host, "rm -r " + shlex.quote(work)])
        else:
            run([mesh_cfg["python"], str(worker), str(t / "solid_job.npz"), str(t / "solid_out.npz")])
        z = np.load(t / "solid_out.npz")
        return z["v"].astype(float), z["f"].astype(int)


# ------------------------------------------------------------------------------------- clear, weigh

def along(body: Body, side: str) -> Tuple[np.ndarray, np.ndarray]:
    """An arm as a line: its three joints and the running length at each."""
    P = np.stack([body.at(side + b) for b in ("UpperArm", "LowerArm", "Hand")])
    return P, np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]


def off_arms(P: np.ndarray, body: Body, room: float = 0.10) -> np.ndarray:
    """Which points are not part of a hanging arm. A long arm's fingertips reach the thighs and are not legs."""
    keep = np.ones(len(P), bool)
    for side in ("left", "right"):
        line, _ = along(body, side)
        ax = (line[2] - line[0]) / np.linalg.norm(line[2] - line[0])
        t = np.clip((P - line[0]) @ ax, 0.08, None)
        hand = np.clip((t - (line[2] - line[0]) @ ax) / 0.04 + 1, 0, 1)    # past the wrist a thumb stands far out
        keep &= np.linalg.norm(P - line[0] - t[:, None] * ax, axis=1) > room + 0.09 * hand
    return keep


def open_skin(body: Body, layers=None) -> np.ndarray:
    """Which points of `body.cloud(layers)` cloth can touch at all. Where a lowered arm meets the ribs the two run through each
    other; cloth asked to stay outside both is crushed between them."""
    from scipy.spatial import ConvexHull
    P, _, W = body.cloud(layers)
    J = body.joints
    keep = np.ones(len(P), bool)
    arms = {s: W[:, [J.index(s + b) for b in ("UpperArm", "LowerArm") if s + b in J]].sum(1) for s in ("left", "right")}
    on_arm = np.maximum(*arms.values()) > 0.5
    waist, top = body.at("hips")[1] + 0.05, min(body.at(s + "UpperArm")[1] for s in ("left", "right"))
    for y in np.arange(waist, top + 0.04, 0.012):             # arm inside the trunk
        near = np.abs(P[:, 1] - y) < 0.012
        t = near & ~on_arm
        a = near & on_arm
        if t.sum() < 8 or not a.any():
            continue
        h = ConvexHull(P[t][:, [0, 2]])
        keep[np.nonzero(a)[0][(P[a][:, [0, 2]] @ h.equations[:, :2].T + h.equations[:, 2] < -0.004).all(1)]] = False
    for s in ("left", "right"):                               # trunk inside the arm
        line, _ = along(body, s)
        ax = (line[1] - line[0]) / np.linalg.norm(line[1] - line[0])
        far = lambda Q: ((Q - line[0]) @ ax, np.linalg.norm(Q - line[0] - ((Q - line[0]) @ ax)[:, None] * ax, axis=1))
        own = arms[s] > 0.9
        if own.sum() < 8:
            continue
        ta, ra = far(P[own])
        t, r = far(P)
        order = np.argsort(ta)
        keep &= ~(~on_arm & (t > 0.03) & (t < ta.max()) & (r < np.interp(t, ta[order], ra[order]) - 0.006))
    return keep


def fine_skin(body: Body, fine: int = 2) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The body as one closed surface, fine enough to cut cloth from: (points, weights, triangles)."""
    skin = max((q for q in body.skin() if "Face" not in q["mat"]), key=lambda q: len(q["tri"]))
    P, W, T = skin["pos"], skin["W"], skin["tri"]
    _, first, weld = np.unique(np.round(P, 5), axis=0, return_index=True, return_inverse=True)   # one surface: texture seams closed
    weld = np.asarray(weld).ravel()
    V, W, F = P[first], W[first], weld[T]
    e, count = np.unique(np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1), axis=0, return_counts=True)
    ends = np.unique(e[count == 1])                           # a foot that only touches its leg: ends a hair apart are one seam
    if len(ends):
        from scipy.spatial import cKDTree
        same = np.arange(len(V))
        for i, j in sorted(map(tuple, np.sort(cKDTree(V[ends]).query_pairs(2e-4, output_type="ndarray"), 1).tolist())):
            same[same == same[ends[j]]] = same[ends[i]]
        F = same[F]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
    for _ in range(fine):                                     # a base body is coarse: halve every edge, then ease the corners
        e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
        u, i = np.unique(e, axis=0, return_inverse=True)
        i = np.asarray(i).ravel()
        m = len(V) + i.reshape(3, -1).T
        V, W = np.concatenate([V, V[u].mean(1)]), np.concatenate([W, W[u].mean(1)])
        F = np.concatenate([np.c_[F[:, 0], m[:, 0], m[:, 2]], np.c_[m[:, 0], F[:, 1], m[:, 1]], np.c_[m[:, 2], m[:, 1], F[:, 2]], m])
        V = neaten(V, F, 12)
    return V, W, F


def shell(body: Body, hem: float, room: float, top: Optional[float] = None, sleeve: float = 0.0, fine: int = 2,
          throat: float = 0.0, neck: Optional[float] = None) -> Tuple[np.ndarray, np.ndarray]:
    """A close-fitting suit grown from the body itself, `room` metres off the skin: from the neck to `hem`, sleeves cut `sleeve`
    metres past the shoulder. Legs that touch in the drawing are one lump to a sculptor; here they are two by birth, and the
    cloth bends exactly as the body does. Folds, seams and buttons are the paint's work."""
    V, W, F = fine_skin(body, fine)
    J = body.joints
    away = np.zeros(len(V), bool)                             # hands, forearms, feet's far end, throat
    for s in ("left", "right"):
        line, _ = along(body, s)
        ax = (line[1] - line[0]) / np.linalg.norm(line[1] - line[0])
        arm = W[:, [k for k, j in enumerate(J) if j.startswith(s) and any(w in j for w in ("UpperArm", "LowerArm", "Hand", "Thumb", "Index", "Middle", "Ring", "Little"))]].sum(1)
        away |= (arm > 0.5) & ((V - line[0]) @ ax > sleeve)
    high = body.at("neck")[1] + (0.012 if neck is None else neck) if top is None else top
    away |= V[:, 1] > high
    if throat:                                                # an opening round the neck rather than a level cut across the shoulders
        neck = body.at("neck")
        away |= (np.hypot(V[:, 0] - neck[0], V[:, 2] - neck[2]) < throat) & (V[:, 1] > neck[1] - 0.035)
    away |= V[:, 1] < hem - 0.01
    keep = ~away[F].any(1)
    used = np.unique(F[keep])
    index = np.full(len(V), -1)
    index[used] = np.arange(len(used))
    V, F = V[used], index[F[keep]]
    e, count = np.unique(np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1), axis=0, return_counts=True)
    rim = np.unique(e[count == 1])
    rim = rim[V[rim, 1] < hem + 0.02]
    V[rim, 1] = hem                                           # a level edge
    if neck is not None:                                      # and one round the neck
        up = np.unique(e[count == 1])
        up = up[V[up, 1] > high - 0.02]
        V[up, 1] = high
    A, deg = dh.neighbours(F, len(V))
    N = spread(A, deg, dh.vertex_normals(V, F), 6)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
    return V + N * room, F


def largest(V: np.ndarray, F: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The biggest connected part, without the points nobody uses."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]]])
    _, lab = connected_components(sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(V), len(V))), directed=False)
    F = F[lab[F[:, 0]] == np.bincount(lab[F[:, 0]]).argmax()]
    used = np.unique(F)
    index = np.full(len(V), -1)
    index[used] = np.arange(len(used))
    return V[used], index[F]


def half_width(P: np.ndarray, body: Body, step: float = 0.012) -> Callable[[np.ndarray], np.ndarray]:
    """How far the trunk reaches to the side at each height."""
    Q = P[off_arms(P, body)]
    ys = np.arange(Q[:, 1].min(), Q[:, 1].max(), step)
    w = np.array([np.abs(Q[np.abs(Q[:, 1] - y) < step, 0]).max(initial=0.0) for y in ys])
    return lambda y: np.interp(y, ys, w)


def sleeve_room(body: Body) -> float:
    """How far from the arm's bone its sleeve may reach: more for a strong arm."""
    P, _, W = body.cloud(body.skin())
    far = []
    for side in ("left", "right"):
        line, _ = along(body, side)
        ax = (line[1] - line[0]) / np.linalg.norm(line[1] - line[0])
        own = W[:, body.joints.index(side + "UpperArm")] > 0.9
        if own.any():
            d = P[own] - line[0]
            far.append(np.percentile(np.linalg.norm(d - (d @ ax)[:, None] * ax, axis=1), 90))
    return float(np.clip(2.3 * max(far, default=0.05), 0.12, 0.17))


def onto_arms(V: np.ndarray, F: np.ndarray, body: Body, bins: int = 14, room: float = 0.12) -> np.ndarray:
    """Bring each sleeve onto the arm inside it. A sculpt bends its sleeves as it likes in depth, which its one
    picture cannot show; the outline is already right, so sleeves only move towards or away from the viewer."""
    A, deg = dh.neighbours(F, len(V))
    out = V.copy()
    for side, sign in (("left", 1), ("right", -1)):
        P, L = along(body, side)
        axis = P[2] - P[0]
        axis /= np.linalg.norm(axis)
        shoulder = P[0]
        t = (V - shoulder) @ axis                             # from the shoulder joint towards the hand
        flat = V[:, :2] - shoulder[:2] - t[:, None] * axis[:2]
        sleeve = (t > 0.02) & (np.linalg.norm(flat, axis=1) < room) & (sign * (V[:, 0] - shoulder[0]) > 0.02)
        if sleeve.sum() < 100:
            continue
        edges = np.linspace(0.02, t[sleeve].max(), bins + 1)
        mid, off = [], []
        for a, b in zip(edges, edges[1:]):
            m = sleeve & (t >= a) & (t < b)
            if m.sum() < 30:
                continue
            z = V[m, 2]
            c = (a + b) / 2
            arm_z = np.interp(c, [(q - shoulder) @ axis for q in P], P[:, 2])
            mid.append(c)
            off.append(arm_z - (np.percentile(z, 3) + np.percentile(z, 97)) / 2)
        move = np.interp(t, mid, np.convolve(np.r_[off[0], off, off[-1]], [0.25, 0.5, 0.25], "valid"))
        share = (sleeve * np.clip((t - 0.02) / 0.09, 0, 1))[:, None]
        share = spread(A, deg, share.astype(float), 20)
        out[:, 2] += move * share[:, 0]
    return out


def surround(V: np.ndarray, F: np.ndarray, body: Body, P: np.ndarray, room: float = 0.011, step: float = 0.02) -> np.ndarray:
    """Put a fitted piece round the body inside it, slice by slice: the trunk as one, each leg by itself. One picture
    fixes a sculpt's outline but not its depth, so a calf can stand behind the trouser leg drawn for it. Pushing cloth
    out point by point would crumple it; moving and widening whole slices keeps its folds."""
    A, deg = dh.neighbours(F, len(V))
    P = P[off_arms(P, body)]
    crotch = body.at("leftUpperLeg")[1] - 0.10
    arms = np.concatenate([along(body, s)[0][:1] for s in ("left", "right")])
    wide = np.abs(arms[:, 0]).min()
    hips = body.at("hips")[1] + 0.06                           # below here nothing but hips and thighs, which may be wider than the shoulders
    out = np.zeros((len(V), 3))
    weight = np.zeros(len(V))
    for part in ("trunk", "left", "right"):
        if part == "trunk":
            top = arms[:, 1].min() - 0.08                     # a collar and shoulders are drawn as they should be
            v, p = (V[:, 1] >= crotch) & (V[:, 1] < top), (P[:, 1] >= crotch - step) & (P[:, 1] < top + step) & ((np.abs(P[:, 0]) < wide) | (P[:, 1] < hips))
        else:
            sign = 1 if part == "left" else -1
            v, p = (V[:, 1] < crotch) & (V[:, 0] * sign > 0), (P[:, 1] < crotch + step) & (P[:, 0] * sign > 0)
        if v.sum() < 50 or p.sum() < 50:
            continue
        ys, rows = np.arange(V[v, 1].min(), V[v, 1].max() + step, step), []
        for y in ys:
            c, s = v & (np.abs(V[:, 1] - y) < step), p & (np.abs(P[:, 1] - y) < step)
            if c.sum() < 20 or s.sum() < 8:
                rows.append(rows[-1] if rows else [0, 1, 0, 0, 1, 0])
                continue
            row = []
            for k in (0, 2):
                a, b = V[c, k].min(), V[c, k].max()
                lo, hi = P[s, k].min() - room, P[s, k].max() + room
                if k == 2:                                    # depth: centred on the body
                    mid, half = (lo + hi) / 2, max((b - a) / 2, (hi - lo) / 2)
                else:                                         # width: the drawing's, widened only where the body needs it
                    lo, hi = (a, b) if part == "trunk" and y > hips else (min(a, lo), max(b, hi))
                    mid, half = (lo + hi) / 2, (hi - lo) / 2
                row += [(a + b) / 2, half / max((b - a) / 2, 1e-4), mid]
            rows.append(row)
        rows = np.array(rows)
        for _ in range(3):
            rows = np.concatenate([rows[:1], (rows[:-2] + 2 * rows[1:-1] + rows[2:]) / 4, rows[-1:]]) if len(rows) > 2 else rows
        r = np.stack([np.interp(V[v, 1], ys, rows[:, k]) for k in range(6)], 1)
        out[v, 0] = r[:, 2] + (V[v, 0] - r[:, 0]) * r[:, 1] - V[v, 0]
        out[v, 2] = r[:, 5] + (V[v, 2] - r[:, 3]) * r[:, 4] - V[v, 2]
        weight[v] = 1
    return V + spread(A, deg, out, 30)


def rest_on(V: np.ndarray, F: np.ndarray, body: Body, P: np.ndarray, front: float = 0.022, back: float = 0.018, step: float = 0.02,
            flare: float = 0.35) -> np.ndarray:
    """Let a coat lie on the chest, back and waist. Its one picture says nothing about depth, and a sculptor leaves a
    coat standing far off the chest. From the shoulders to the hips each slice is brought to the body, `front` and
    `back` metres off it, cloth included; below them the drawn flare returns over `flare` metres. Only depth changes."""
    A, deg = dh.neighbours(F, len(V))
    hip, shoulder = body.at("hips")[1], min(body.at(s + "UpperArm")[1] for s in ("left", "right"))
    wide = min(abs(body.at(s + "UpperArm")[0]) for s in ("left", "right"))
    trunk = np.abs(V[:, 0]) < wide * 0.95
    skin = np.abs(P[:, 0]) < wide * 0.95
    def slice_of(y):
        c, s = trunk & (np.abs(V[:, 1] - y) < step), skin & (np.abs(P[:, 1] - y) < step)
        return (np.percentile(V[c, 2], [0.5, 99.5]) if c.sum() >= 20 else None,
                (P[s, 2].min() - back, P[s, 2].max() + front) if s.sum() >= 8 else None)

    ys, rows = np.arange(hip, shoulder - 0.02 + step, step), []
    for y in ys:
        cloth, body_ = slice_of(y)
        if cloth is None or body_ is None:
            if rows:
                rows.append(rows[-1])
            continue
        rows.append([(cloth[0] + cloth[1]) / 2, (body_[1] - body_[0]) / max(cloth[1] - cloth[0], 1e-3), (body_[0] + body_[1]) / 2])
    if len(rows) < 3:
        return V
    ys = ys[-len(rows):]
    # the skirt: from there it widens again as drawn, and wherever that is too narrow for the legs, it makes room
    at_hip, low = rows[0], []
    for y in np.arange(hip - step, V[trunk, 1].min(), -step):
        cloth, body_ = slice_of(y)
        if cloth is None:
            break
        drawn = min((hip - y) / flare, 1.0)
        k = at_hip[1] + (max(at_hip[1], 1.0) - at_hip[1]) * drawn
        half, middle = k * (cloth[1] - cloth[0]) / 2, at_hip[2] + (cloth[0] + cloth[1]) / 2 - at_hip[0]
        lo, hi = middle - half, middle + half
        # only cloth that goes round the legs has to make room for them; an open coat's tails hang behind
        if body_ is not None and cloth[1] - cloth[0] > 0.6 * (body_[1] - body_[0]):
            lo, hi = min(lo, body_[0]), max(hi, body_[1])
        low.append([y, (cloth[0] + cloth[1]) / 2, (hi - lo) / max(cloth[1] - cloth[0], 1e-3), (lo + hi) / 2])
    if low:
        ys, rows = np.r_[[r[0] for r in low[::-1]], ys], [r[1:] for r in low[::-1]] + rows
    rows = np.array(rows)
    for _ in range(3):
        rows = np.concatenate([rows[:1], (rows[:-2] + 2 * rows[1:-1] + rows[2:]) / 4, rows[-1:]])
    mid, k, to = (np.interp(V[:, 1], ys, rows[:, j]) for j in range(3))
    # above the shoulders a collar keeps its shape and only comes along
    k = k + (1 - k) * np.clip((V[:, 1] - shoulder + 0.02) / 0.06, 0, 1)
    move = (to + (V[:, 2] - mid) * k - V[:, 2])[:, None]
    return V + np.c_[np.zeros((len(V), 2)), spread(A, deg, move, 30)]


def outer(V: np.ndarray, F: np.ndarray, P: np.ndarray, PN: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The points and normals of a piece's outside: what the next layer has to clear. Cloth has two sides, and the
    inner one, facing the body, would push the next layer the wrong way."""
    out = outside(V, F, P, PN)
    return V[out], dh.vertex_normals(V, F)[out]


def outside(V: np.ndarray, F: np.ndarray, P: np.ndarray, PN: np.ndarray) -> np.ndarray:
    """Per point: is it on the side of the cloth that faces away from the body?"""
    from scipy.spatial import cKDTree
    N = dh.vertex_normals(V, F)
    n = PN[cKDTree(P).query(V, k=6)[1]].mean(1)
    return (N * n).sum(1) > 0.15 * np.linalg.norm(n, axis=1)


def neaten(V: np.ndarray, F: np.ndarray, times: int = 25) -> np.ndarray:
    """Iron out a sculpt's crumbs and frayed edges, smaller than about a centimetre, without shrinking it."""
    A, deg = dh.neighbours(F, len(V))
    for _ in range(times):
        for k in (0.5, -0.53):
            V = V + k * ((A @ V) / deg[:, None] - V)
    return V


def lined_side(V: np.ndarray, F: np.ndarray, P: np.ndarray, PN: np.ndarray, least: float = 0.006) -> np.ndarray:
    """Per point: is it lining? In a crumpled sleeve single folds face the arm and are still the outside, so the cloth's
    even direction decides, and an island of lining smaller than `least` square metres is none."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    A, deg = dh.neighbours(F, len(V))
    N = spread(A, deg, dh.vertex_normals(V, F), 40)
    n = PN[cKDTree(P).query(V, k=12)[1]].mean(1)
    inside = (N * n).sum(1) < 0.10 * np.linalg.norm(n, axis=1) * np.linalg.norm(N, axis=1)
    size = np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) / 6
    size = np.bincount(F.ravel(), np.repeat(size, 3), len(V))
    for side in (True, False):                                # first no lining islands outside, then no outside islands in the lining
        A2 = A.tocoo()
        same = (inside[A2.row] == side) & (inside[A2.col] == side)
        _, lab = connected_components(sp.coo_matrix((np.ones(same.sum()), (A2.row[same], A2.col[same])), shape=A2.shape), directed=False)
        area = np.bincount(lab, size)
        inside = np.where((inside == side) & (area[lab] < least), not side, inside)
    return inside


def tuck_under(V: np.ndarray, F: np.ndarray, which: np.ndarray, C: np.ndarray, CN: np.ndarray, deep: Any, reach: float = 0.03, rounds: int = 5) -> np.ndarray:
    """Points of a piece back behind the cloth that covers them, `deep` metres below its outer face. Taking clothes in
    brings layers so close that folds of one come through the other. `C`, `CN` are the cover's outside."""
    from scipy.spatial import cKDTree
    tree = cKDTree(C)
    A, deg = dh.neighbours(F, len(V))
    V = V.copy()
    for _ in range(rounds):
        d, i = tree.query(V, k=5)
        w = 1 / np.maximum(d, 1e-4) ** 2
        w /= w.sum(1, keepdims=True)
        n = (CN[i] * w[..., None]).sum(1)
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
        off = V - (C[i] * w[..., None]).sum(1)
        above = (off * n).sum(1)
        beside = np.linalg.norm(off - above[:, None] * n, axis=1)       # past an edge there is no cover: a shirt in an open front stays
        need = np.where(which & (d[:, 0] < reach) & (beside < 0.012), np.clip(above + deep, 0, None), 0.0)
        if need.max() < 2e-4:
            break
        V = V - spread(A, deg, need[:, None] * n, 5, keep=True) * which[:, None]
    return V


def against(V: np.ndarray, C: np.ndarray, CN: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """How far each point is from the cover `C` (outside, with normals `CN`), how high it stands above it, and how far past its edge."""
    from scipy.spatial import cKDTree
    d, i = cKDTree(C).query(V, k=5)
    w = 1 / np.maximum(d, 1e-4) ** 2
    w /= w.sum(1, keepdims=True)
    n = (CN[i] * w[..., None]).sum(1)
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
    off = V - (C[i] * w[..., None]).sum(1)
    above = (off * n).sum(1)
    return d[:, 0], above, np.linalg.norm(off - above[:, None] * n, axis=1)


def outside_ring(V: np.ndarray, ring: np.ndarray, mid: np.ndarray, room: float = 0.003, bins: int = 72) -> np.ndarray:
    """Which points lie further out than a collar standing round `mid`. Where the collar is open, nothing does."""
    if not len(ring):
        return np.zeros(len(V), bool)
    at = lambda P: (np.floor((np.arctan2(P[:, 0] - mid[0], P[:, 2] - mid[2]) / (2 * np.pi) + 0.5) * bins).astype(int) % bins, np.hypot(P[:, 0] - mid[0], P[:, 2] - mid[2]))
    k, r = at(ring)
    near = np.full(bins, np.inf)
    np.minimum.at(near, k, r)
    k, r = at(V)
    return r > near[k] + room


def well_under(V: np.ndarray, C: np.ndarray, CN: np.ndarray, near: float = 0.028, edge: float = 0.024, past: float = 0.012) -> np.ndarray:
    """Which points lie under the cover and further than `edge` from anything it leaves open. A narrow gap between two edges is
    open, however close both of them are."""
    from scipy.spatial import cKDTree
    d, _, beside = against(V, C, CN)
    under = (d < near) & (beside < past)
    if under.all() or not under.any():
        return under
    return under & (cKDTree(V[~under]).query(V)[0] > edge)


def nested(V: np.ndarray, F: np.ndarray, P: np.ndarray, PN: np.ndarray, thick: float = 0.003) -> Tuple[np.ndarray, np.ndarray]:
    """A two-walled piece with its lining behind its outside again, and which points are lining. At the edges, where one
    turns into the other, nothing moves."""
    from scipy.spatial import cKDTree
    inside = lined_side(V, F, P, PN)
    if not inside.any() or inside.all():
        return V, inside
    mixed = inside[F].any(1) & ~inside[F].all(1)
    border = np.unique(F[mixed])
    far = cKDTree(V[border]).query(V)[0]
    A, deg = dh.neighbours(F, len(V))
    N = spread(A, deg, dh.vertex_normals(V, F), 4)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
    return tuck_under(V, F, inside, V[~inside], N[~inside], thick * np.clip(far / 0.012, 0, 1)), inside


def spread(A, deg, X: np.ndarray, times: int, keep: bool = False) -> np.ndarray:
    """Average a per-vertex value over the mesh; with `keep`, nobody ends up with less than they started with."""
    first = np.linalg.norm(X, axis=1) if keep else None
    for _ in range(times):
        S = 0.5 * X + 0.5 * (A @ X) / deg[:, None]
        if keep:
            n = np.linalg.norm(S, axis=1)
            S = np.where((n < first)[:, None], X, S)
        X = S
    return X


SOFT = 0.08                                                   # metres of cloth the light is evened out over


def even(V: np.ndarray, F: np.ndarray, X: np.ndarray, reach: float) -> np.ndarray:
    """Per-point values evened out over `reach` metres along the cloth, the same on a fine mesh and a coarse one, but
    not round a hem or a cuff, where the inside would answer for the outside."""
    import scipy.sparse as sp
    from scipy.sparse.linalg import cg
    A, deg = dh.neighbours(F, len(V))
    N = spread(A, deg, dh.vertex_normals(V, F), 3)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
    A = A.tocoo()
    alike = np.clip((N[A.row] * N[A.col]).sum(1), 0, 1) ** 4
    G = sp.coo_matrix((alike * np.sqrt(3) / 6, (A.row, A.col)), shape=A.shape).tocsr()
    size = np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) / 6
    size = np.maximum(np.bincount(F.ravel(), np.repeat(size, 3), len(V)), 1e-9)
    M = sp.diags(size)
    S = (M + reach ** 2 / 4 * (sp.diags(np.asarray(G.sum(1)).ravel()) - G)).tocsr()
    pre = sp.diags(1 / S.diagonal())
    return np.stack([cg(S, M @ X[:, k], x0=X[:, k], M=pre, maxiter=600)[0] for k in range(X.shape[1])], 1)


def light_normals(V: np.ndarray, F: np.ndarray, reach: float = SOFT) -> np.ndarray:
    """Normals for the light only. Cel shading has one hard edge between light and dark, so on a sculpt every small
    bump near that edge becomes an island of the wrong tone. Folds are already drawn in the paint; the light should
    only say which way the sleeve or the skirt faces."""
    N = dh.vertex_normals(V, F)
    if reach <= 0:
        return N
    S = even(V, F, even(V, F, N, reach), reach)               # twice, so that no sharp spike is left at a bump
    n = np.linalg.norm(S, axis=1, keepdims=True)
    return np.where(n > 1e-6, S / np.maximum(n, 1e-9), N)


def clear(V: np.ndarray, F: np.ndarray, P: np.ndarray, PN: np.ndarray, margin: float = 0.005, cloth: float = 0.006,
          reach: float = 0.06, rounds: int = 4, soft: int = 25) -> np.ndarray:
    """Cloth out of what it covers. The side of the cloth that faces away needs its own thickness more, so the two
    sides move together and never swap over."""
    from scipy.spatial import cKDTree
    tree = cKDTree(P)
    A, deg = dh.neighbours(F, len(V))
    for _ in range(rounds):
        N = dh.vertex_normals(V, F)
        d, i = tree.query(V, k=4)
        n = PN[i].mean(1)
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
        out = ((V - P[i].mean(1)) * n).sum(1)
        want = margin + np.where((N * n).sum(1) > 0, cloth, 0.0)
        need = np.where((d[:, 0] < reach) & (out < want), want - out, 0.0)
        if need.max() < 1e-4:
            break
        V = V + spread(A, deg, need[:, None] * n, soft, keep=True)
    return V


def fitted_turn(body: Body, f: Dict[str, Any]) -> np.ndarray:
    """How far a limb was turned from rest, seen from the bone above it, when the plate was fitted over it: a quaternion."""
    from scipy.spatial.transform import Rotation as R
    P, B = (body.D[body.joints.index(f[k])][:3, :3] for k in ("parent", "bone"))
    return R.from_matrix(P.T @ B).as_quat()


def weigh(V: np.ndarray, F: np.ndarray, body: Body, hangs_from: Optional[float] = None, near: int = 8, soft: int = 12,
          only: Optional[Sequence[str]] = None) -> np.ndarray:
    """Dense weights over the humanoid bones, copied from the nearest skin and evened out over the cloth."""
    from scipy.spatial import cKDTree
    P, _, W = body.cloud(body.skin())
    if only:
        keep = W[:, [body.joints.index(j) for j in only]].sum(1) > 0.5
        P, W = P[keep], W[keep]
    # fingers and toes do not pull on clothes
    J = body.joints

    def nearest(V, P, W):
        d, i = cKDTree(P).query(V, k=near)
        w = 1 / np.maximum(d, 1e-3) ** 2
        return np.einsum("vk,vkj->vj", w / w.sum(1, keepdims=True), W[i])

    out = nearest(V, P, W)
    crotch = body.at("leftUpperLeg")[1] - 0.10
    # a trouser leg listens to its own leg only, and all of it does: cloth may reach across the middle
    low = V[:, 1] < crotch
    part = (V[:, 1] < crotch - 0.05)[F].all(1)                # well below the seat, where the legs are two
    of = np.sign(V[:, 0])
    if part.any():
        import scipy.sparse as sp
        K = F[part]
        link = sp.coo_matrix((np.ones(K.size), (K.ravel(), K[:, [1, 2, 0]].ravel())), shape=(len(V), len(V)))
        _, lab = sp.csgraph.connected_components(link, directed=False)
        total = np.bincount(lab, weights=V[:, 0] * low, minlength=lab.max() + 1)
        whole = np.zeros(len(V), bool)
        whole[np.unique(K)] = True
        middle = total / np.maximum(np.bincount(lab, weights=low.astype(float), minlength=lab.max() + 1), 1)
        clear_side = np.abs(middle[lab]) > 0.25 * abs(body.at("leftUpperLeg")[0])   # legs still joined are no one's: point by point
        of = np.where(whole & clear_side, np.sign(middle[lab]), of)
    for sign in (1, -1):
        here, skin = low & (of == sign), (P[:, 0] * sign > 0) & (P[:, 1] < crotch + 0.1)
        if here.any() and skin.sum() > near:
            out[here] = nearest(V[here], P[skin], W[skin])
    if only:
        drop = [k for k in range(len(J)) if J[k] not in only]
        out[:, drop] = 0
    out /= np.maximum(out.sum(1, keepdims=True), 1e-9)
    if hangs_from is not None:
        legs = [k for k, j in enumerate(J) if any(w_ in j for w_ in ("Leg", "Foot", "Toe"))]
        arms = [k for k, j in enumerate(J) if any(w_ in j for w_ in ("Hand", "LowerArm", "Thumb", "Index", "Middle", "Ring", "Little"))]
        # over the hip bones a skirt gives way to the thighs; what hangs lower is the springs' business
        give = 0.6 * np.clip((hangs_from + 0.02 - V[:, 1]) / 0.06, 0, 1)
        out[:, J.index("hips")] += out[:, legs].sum(1) * (1 - give)
        out[:, legs] *= give[:, None]
        low = V[:, 1] < hangs_from
        out[np.ix_(low, arms)] = 0
        empty = out.sum(1) < 1e-6
        out[empty, J.index("hips")] = 1
    A, deg = dh.neighbours(F, len(V))
    out = spread(A, deg, out, soft)
    return out / np.maximum(out.sum(1, keepdims=True), 1e-9)


# -------------------------------------------------------------------------------------------- hang

def hang(V: np.ndarray, W: np.ndarray, joints: List[str], start: float, centre: np.ndarray, per_side: int = 8, links: int = 5,
         root: str = "hips", split_front: bool = True, split_back: bool = True) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    """Spring chains round what hangs below `start`. Returns the new joints and weights over old and new joints.
    A chain never holds cloth from across a split, so tails part instead of stretching."""
    ang = np.arctan2(V[:, 0] - centre[0], V[:, 2] - centre[2])    # 0 ahead, +/-pi behind
    K = per_side * 2
    mids = -np.pi + (np.arange(K) + 0.5) * 2 * np.pi / K
    low = V[:, 1] < start
    nodes: List[Dict[str, Any]] = []
    chains = []
    for k in range(K):
        m = low & (np.abs((ang - mids[k] + np.pi) % (2 * np.pi) - np.pi) < np.pi / K * 1.3)
        if m.sum() < 40:
            chains.append(None)
            continue
        bottom = float(np.percentile(V[m, 1], 2))
        if start - bottom < 0.08:
            chains.append(None)
            continue
        ids, last = [], None
        for j in range(links + 1):
            y = start + (bottom - start) * j / links
            near = m & (np.abs(V[:, 1] - y) < (start - bottom) / links * 0.6)
            at = V[near].mean(0) if near.sum() > 5 else (nodes[last]["at"] if last is not None else V[m].mean(0))
            nodes.append({"name": "tail_%d_%d" % (k, j), "at": np.array([at[0], y, at[2]]), "parent": last if last is not None else root})
            last = len(nodes) - 1
            ids.append(last)
        chains.append((ids, bottom))
    live = [k for k in range(K) if chains[k]]
    big = np.hstack([W, np.zeros((len(V), len(nodes)))])
    if not live:
        return [], W
    n0 = len(joints)
    gap = np.abs((ang[:, None] - mids[None, live] + np.pi) % (2 * np.pi) - np.pi)
    side = np.sign(ang)[:, None] != np.sign(mids[live])[None]
    behind = np.abs(ang) > np.pi / 2
    if split_back:
        gap = np.where(side & behind[:, None], 99.0, gap)
    if split_front:
        gap = np.where(side & ~behind[:, None], 99.0, gap)
    two = np.argsort(gap, 1)[:, :2]
    fade = np.clip((start - V[:, 1]) / 0.08, 0, 1)
    for v in np.nonzero(fade > 0)[0]:
        g = gap[v, two[v]]
        share = np.array([1.0, 0.0]) if g[1] > 50 else np.array([g[1], g[0]]) / max(g.sum(), 1e-9)
        big[v] *= 1 - fade[v]
        for q, part in zip(two[v], share):
            ids, bottom = chains[live[q]]
            t = np.clip((start - V[v, 1]) / (start - bottom), 0, 1) * links
            j = min(int(t), links - 1)
            big[v, n0 + ids[j]] += fade[v] * part * (1 - (t - j))
            big[v, n0 + ids[j + 1]] += fade[v] * part * (t - j)
    return nodes, big


# ------------------------------------------------------------------------------------------- paint

SIDES = {"front": 0, "back": 180, "left": 90, "right": -90}
WRONG = 0.35                                                 # a painting that strays this far from its shape is not used
CELL = 1024                                                  # atlas pixels per side; two by two, plus a strip of plain cloth
SEE = {"front": "seen straight from the front", "back": "seen straight from behind", "left": "in side view facing left",
       "right": "in side view facing right"}


def frame(V: np.ndarray, room: float = 1.10) -> Dict[str, float]:
    """The tightest square view that holds a piece from every side."""
    lo, hi = V.min(0), V.max(0)
    cz = float((lo[2] + hi[2]) / 2)
    wide = 2 * max(np.abs(V[:, 0]).max(), (hi[2] - lo[2]) / 2)
    return {"size": float(max(hi[1] - lo[1], wide) * room), "cy": float((lo[1] + hi[1]) / 2), "cz": cz, "chin": float(hi[1])}


def enclosed(img: np.ndarray, near: float = 30) -> np.ndarray:
    """What is drawn, however pale: the page is only what can be reached from the picture's edge without crossing a line."""
    from scipy import ndimage
    bg = np.median(img[:24].reshape(-1, 3).astype(float), 0)
    line = ndimage.binary_closing(np.abs(img - bg).max(-1) > near, iterations=2)
    lab, _ = ndimage.label(~line)
    edge = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    m = ndimage.binary_opening(~np.isin(lab, edge[edge > 0]), iterations=3)
    lab, n = ndimage.label(m)
    if n > 1:
        size = np.bincount(lab.ravel())
        size[0] = 0
        m = size[lab] > 0.05 * size.max()
    return m


def pale(img: np.ndarray) -> bool:
    """White or light cloth on a light page: most of what the outline encloses is hardly darker than the page."""
    m = enclosed(img)
    if m.mean() < 0.01:
        return False
    bg = np.median(img[:24].reshape(-1, 3).astype(float), 0)
    off = np.abs(img[m] - bg).max(-1)
    # cream cloth is darker than the page, but its lit folds are not. A gap in dark cloth shows the page itself, so what is all but the page's colour does not count
    return bool((off < 45).mean() > 0.45 or ((off > 16) & (off < 34)).mean() > 0.04)


def line_up(img: np.ndarray, on: np.ndarray, soft: float = 4) -> Tuple[np.ndarray, np.ndarray, float]:
    """A painting stretched onto the shape it was made for: image models keep the look and drift in size. Tries it as it
    is, fitted by its frame, and fitted row by row (`soft`: over how many rows the fit is evened); keeps the best. Returns (picture, where it is painted, miss)."""
    from scipy import ndimage

    def painted(im):
        bg = np.median(im[:24].reshape(-1, 3).astype(float), 0)
        m = ndimage.binary_opening(np.abs(im - bg).max(-1) > 34, iterations=2)
        if pale(im):                                          # white cloth: all its outline encloses
            m = enclosed(im)
        lab, n = ndimage.label(m)
        if n > 1:
            size = np.bincount(lab.ravel())
            size[0] = 0
            m = size[lab] > 0.02 * size.max()
        return m

    def off(m):
        return 1 - (m & on).sum() / max((m | on).sum(), 1)

    def warp(im, rows, cols):
        return np.stack([ndimage.map_coordinates(im[..., k].astype(float), [rows, cols], order=1, mode="nearest") for k in range(3)], -1).astype(np.uint8)

    m = painted(img)
    best = (img, m, off(m))
    if not m.any() or not on.any():
        return best[0], best[1], float(best[2])
    yy, xx = np.mgrid[0:len(on), 0:on.shape[1]].astype(float)
    (a, b), (c, d) = np.nonzero(m.any(1))[0][[0, -1]], np.nonzero(m.any(0))[0][[0, -1]]
    (e, f), (g, h) = np.nonzero(on.any(1))[0][[0, -1]], np.nonzero(on.any(0))[0][[0, -1]]
    whole = warp(img, a + (yy - e) * (b - a) / max(f - e, 1), c + (xx - g) * (d - c) / max(h - g, 1))
    mw = painted(whole)
    for im, mask in ((whole, mw),):
        if off(mask) < best[2]:
            best = (im, mask, off(mask))
    # then each row from edge to edge
    ends = []
    for q in (mw, on):
        r = np.array([[np.nonzero(row)[0][0], np.nonzero(row)[0][-1]] if row.any() else [np.nan, np.nan] for row in q], float)
        ok = np.nonzero(~np.isnan(r[:, 0]))[0]
        if not len(ok):
            return best[0], best[1], float(best[2])
        r = np.stack([np.interp(np.arange(len(q)), ok, r[ok, k]) for k in (0, 1)], 1)
        ends.append(ndimage.gaussian_filter1d(r, soft, axis=0))
    p, o = ends
    scale = np.clip((p[:, 1] - p[:, 0]) / np.maximum(o[:, 1] - o[:, 0], 2), 0.4, 2.5)
    rows = warp(whole, yy, p[:, :1] + (xx - o[:, :1]) * scale[:, None])
    mr = painted(rows)
    if off(mr) < best[2] - 0.01:
        best = (rows, mr, off(mr))
    return best[0], best[1], float(best[2])


FITS = 0.56          # over every piece made so far, paintings of the right thing cover 0.59 of their shape or more, paintings of something else 0.53 or less


def covers(img: np.ndarray, on: np.ndarray) -> float:
    """How far a painting, before it is moved or stretched, is the shape it was asked for: overlap over union. Asked for a trouser leg the model
    may draw a whole person in trousers, and stretched to fit that puts a hand on the thigh."""
    a = img.astype(float)
    m = np.abs(a - np.median(a[:20].reshape(-1, 3), 0)).max(-1) > 26
    return float((m & on).sum() / max((m | on).sum(), 1))


def paint(out: Path, name: str, V: np.ndarray, F: np.ndarray, words: Any, like: Dict[str, np.ndarray], tone: Sequence[float], cam,
          comfy_url: str, seeds: int = 1, sides: Dict[str, Any] = SIDES, log: Callable[[str], None] = print) -> Dict[str, Dict[str, Any]]:
    """Every side of a finished piece, painted over a picture of the piece itself. `like` maps a side to the drawing that
    shows its colours and details ("front" stands in for a side nobody drew). `words`: one text, or one per side with "" for the rest."""
    from scipy import ndimage
    from .forge.comfy import Comfy, draw_clean
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    comfy, made = None, {}
    clay = {"mat": name, "pos": V, "tri": F, "uv": np.zeros((len(V), 2)), "rgb": tuple(tone)}
    for side, yaw in sides.items():
        guide, on = dh.shaded([clay], cam, yaw, dh.RES)
        at = out / ("%s_shape_%s.png" % (name, side))
        fresh = not at.is_file() or not np.array_equal(np.asarray(Image.open(at).convert("RGB")), guide)
        Image.fromarray(guide).save(at)
        for seed in range(1, max(seeds, 5) + 1):
            if seed > seeds and made[side]["fits"] >= FITS and made[side]["miss"] <= 0.15:
                break                                         # more attempts only while what came is not the piece, or strays far from its outline
            f = out / ("%s_paint_%s_s%d.png" % (name, side, seed))
            if fresh or not f.is_file():
                comfy = comfy or Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
                buf = io.BytesIO()
                Image.fromarray(like.get(side, like["front"])).save(buf, "PNG")
                ref = comfy.upload_image(buf.getvalue(), "lumina_%s_like_%s.png" % (name, side))
                g = comfy.upload_image(at.read_bytes(), "lumina_%s_shape_%s.png" % (name, side))
                prompt = ("Edit picture 1: it is an unpainted 3D model of %s, %s, with nobody inside. Paint it as finished clothing with the colours, "
                          "material, seams, stitching and details of the same piece in picture 2. Keep the outline, size, position and every fold and "
                          "edge exactly as in picture 1. Paint soft shadows in the folds and clean highlights on the ridges. Anime game character "
                          "texture, crisp detail, flat even light, plain light grey background. No person, no other clothes.%s" % (
                              words.get(side, words[""]) if isinstance(words, dict) else words, SEE.get(side, ""),
                              " From behind, laces, buckles, buttons and openings at the front cannot be seen: leave them out." if side == "back" else ""))

                def build(s):
                    wf = workflow({"comfy": DEFAULTS["comfy"]}, g, s, prompt, "person, body, skin, head, hands, changed shape, text, cropped")
                    wf["9"] = {"class_type": "LoadImage", "inputs": {"image": ref}}
                    wf["4"]["inputs"]["images.image_2"] = ["9", 0]
                    return wf
                f.write_bytes(draw_clean(comfy, build, seed, f.stem, out / "grainy", log))
                log("[lumina] %s: painted %s, attempt %d" % (name, side, seed))
            raw = np.asarray(Image.open(f).convert("RGB").resize((dh.RES, dh.RES), Image.LANCZOS))
            fits = covers(raw, on)
            img, drawn, miss = line_up(raw, on)
            if side not in made or (fits >= FITS, -miss) > (made[side]["fits"] >= FITS, -made[side]["miss"]):
                stray = ndimage.binary_opening(on & ~drawn, iterations=3)
                made[side] = {"img": img, "ok": on & ~ndimage.binary_dilation(stray, iterations=4) & ~(~drawn if pale(img) else paper(img, on & drawn)), "miss": float(miss), "seed": seed, "fits": fits, "on": on}
    for side, across in (("left", "right"), ("right", "left")):
        if side in made and made[side]["fits"] < FITS:
            if across in made and made[across]["fits"] >= FITS:       # the other side, mirrored, is nearer to the truth than a painting of something else
                on = made[side]["on"]
                img, drawn, miss = line_up(made[across]["img"][:, ::-1].copy(), on)
                made[side].update(img=img, ok=on & ~(~drawn if pale(img) else paper(img, on & drawn)), miss=float(miss))
                log("[lumina] warning: %s: no painting of its %s side shows the piece; the %s side is used, mirrored" % (name, side, across))
            else:
                log("[lumina] warning: %s: no painting of its %s side shows the piece (%s_paint_%s_*.png): delete them and change side_words" % (name, side, name, side))
    if comfy is not None:
        comfy.free()
    return made


def profile(img: np.ndarray, V: np.ndarray, F: np.ndarray, cam, sides: Dict[str, Any] = SIDES) -> Dict[str, Dict[str, Any]]:
    """Both sides of a shoe from its one drawing in profile, toe to the left: the first drawing is cleaner than any repainting of it.
    The inner side is its mirror image."""
    from scipy import ndimage
    out = {}
    for side, picture in (("left", img), ("right", img[:, ::-1])):
        on = dh.shaded([{"mat": "shoe", "pos": V, "tri": F, "uv": np.zeros((len(V), 2)), "rgb": (60, 60, 60)}], cam, sides[side], dh.RES)[1]
        got, drawn, miss = line_up(picture, on, 22)
        i = ndimage.distance_transform_edt(~ndimage.binary_erosion(drawn, iterations=5), return_distances=False, return_indices=True)
        out[side] = {"img": got[i[0], i[1]], "ok": on, "miss": float(miss), "seed": 0}        # its rim carried on under the arch of the sole
    return out


def paper(img: np.ndarray, own: np.ndarray) -> np.ndarray:
    """The page a piece is drawn on, with the blurred pixel or two where they meet: whatever is nearer to the page's
    colour than to the piece's `own`."""
    from scipy import ndimage
    bg = np.median(img[:24].reshape(-1, 3).astype(float), 0)
    tone = np.median(img[own], 0).astype(float) if own.any() else bg * 0
    page = np.linalg.norm(img - bg, axis=-1) < min(60.0, 0.5 * np.linalg.norm(tone - bg)) * 1.5
    lab, n = ndimage.label(page, np.ones((3, 3)))
    if not n:
        return page
    core = np.unique(lab[ndimage.binary_erosion(page, iterations=2)])   # a real gap, right into its narrow tip; not a white button
    edge = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    far = ndimage.median(np.linalg.norm(img - bg, axis=-1), lab, np.arange(n + 1))
    core = core[np.isin(core, edge) | (far[core] < 16)]       # nor a cream toe cap: a gap shows the page's very colour
    return ndimage.binary_dilation(np.isin(lab, core[core > 0]), iterations=4)


def drawn_side(img: np.ndarray, own: np.ndarray, V: np.ndarray, F: np.ndarray, others: Sequence[Dict[str, Any]], cam, yaw) -> Dict[str, Any]:
    """The first drawing of a piece on this very body, used as its paint: it is already lined up, and it is the artwork's
    own hand. `own` marks the piece's colours in it; whatever stands in front of the piece is left out."""
    from scipy import ndimage
    half = cam["size"] / 2
    parts = [{"pos": dh.toward(q["pos"], cam, yaw), "tri": q["tri"], "uv": np.zeros((len(q["pos"]), 2))} for q in [{"pos": V, "tri": F}, *others]]
    _, pid, _ = fp.raster(parts, (-half, cam["cy"] - half, 2 * half), dh.RES)
    # its own colours, and whatever small things sit on it: straps, buttons, drawn lines
    whole = ndimage.binary_closing(own, iterations=3)
    specks, n = ndimage.label(~whole)
    if n:
        size = np.bincount(specks.ravel())
        size[0] = 0
        whole |= (specks > 0) & (size[specks] < 2500)
    ok = ndimage.binary_dilation(pid == 0, iterations=6) & whole & ~paper(img, own)
    return {"img": img, "ok": ok, "cam": cam, "miss": 0.0, "drawn": True}


def layers_of(V: np.ndarray, F: np.ndarray, sides: Dict[str, Any], cam, most: int = 9) -> List[Tuple[Optional[str], np.ndarray]]:
    """Every triangle into a flat picture where nothing overlaps: what each side sees, then what it would see with that
    peeled off, and so on. Returns (side, triangle numbers); side None holds the crumbs no picture has room for."""
    from scipy import ndimage
    half, res, out = cam["size"] / 2, 1024, []
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True) + 1e-12
    left, mid = np.arange(len(F)), V[F].mean(1)
    for _ in range(most):
        best, pick = np.zeros(len(left)), np.full(len(left), -1)
        for k, (side, yaw) in enumerate(sides.items()):
            Q = dh.toward(V, cam, yaw)
            depth, _, _ = fp.raster([{"pos": Q, "tri": F[left], "uv": np.zeros((len(V), 2))}], (-half, cam["cy"] - half, 2 * half), res)
            c = np.clip(dh.pixels(mid[left], cam, yaw, res).astype(int), 0, res - 1)
            z = dh.toward(mid[left], cam, yaw)[:, 2]
            face = np.clip(dh.turn(fn[left], yaw)[:, 2], 0, 1)   # never both sides of the cloth in one picture: they are too close
            see = np.where(z > ndimage.minimum_filter(depth, 3)[c[:, 1], c[:, 0]] - 0.004, face, 0)
            better = see > best
            best[better], pick[better] = see[better], k
        names = list(sides)
        for k in range(len(names)):
            t = left[(pick == k) & (best > 0.12)]
            if len(t):
                out.append((names[k], t))
        left = left[~((pick >= 0) & (best > 0.12))]
        if len(left) < 0.004 * len(F):
            break
    if len(left):
        out.append((None, left))
    return out


def bake(V: np.ndarray, F: np.ndarray, painted: Dict[str, Dict[str, Any]], cam, sides: Dict[str, Any] = SIDES,
         lining: Optional[Tuple[np.ndarray, Sequence[float]]] = None, several: bool = False,
         was: Optional[np.ndarray] = None, dark: Optional[np.ndarray] = None, plain: Optional[np.ndarray] = None,
         tone: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """Paint onto the mesh, point by point: every pixel of the texture is a blend of the pictures that see that spot
    well, so no edge follows the triangles. Where none does, the colour of the nearest seen cloth that faces the same
    way is carried on. `lining` marks the points on the inside of the cloth and gives their colour. `several`: a piece of more
    than one garment, whose main colour is a different one at the chest and at the legs. `was`: where each point lay when the drawings were made on it.
    Cloth that has been taken in since still gets the paint that belongs to it, not its neighbour's. `dark`: how much of the
    light reaches each point, 1 for all of it. `plain`: points that take the piece's main colour, because no drawing has them in the same place. `tone`: its colour when no picture can be used."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    N = dh.vertex_normals(V, F)
    cams = {s: painted[s].get("cam", cam) for s in sides}
    use = [s for s in sides if painted[s]["ok"].any() and (painted[s].get("drawn") or painted[s]["miss"] < WRONG)]
    truth = [painted[s]["img"][painted[s]["ok"]] for s in use if painted[s].get("drawn")]
    want = np.median(np.concatenate(truth), 0) if truth else None
    look = {}
    for s in use:                                             # each picture: colours, trust, depth
        p, c = painted[s], cams[s]
        img = p["img"].astype(float)
        if want is not None and not p.get("drawn"):           # the drawings set the colour; painted sides follow it
            img = np.clip(img * np.clip(want / np.maximum(np.median(img[p["ok"]], 0), 1), 0.6, 1.6), 0, 255)
        inner = ndimage.distance_transform_edt(p["ok"])
        ind = ndimage.distance_transform_edt(inner < 3, return_distances=False, return_indices=True) if (inner >= 3).any() else None
        img = img[ind[0], ind[1]] if ind is not None else img
        half, own = c["size"] / 2, V if was is None or not p.get("drawn") else was
        depth, _, _ = fp.raster([{"pos": dh.toward(own, c, sides[s]), "tri": F, "uv": np.zeros((len(V), 2))}], (-half, c["cy"] - half, 2 * half), dh.RES)
        look[s] = {"img": img, "trust": np.clip((inner - 2) / 6, 0, 1), "depth": ndimage.minimum_filter(depth, 3), "cam": c, "yaw": sides[s],
                   "gain": p.get("gain", 3.0 if p.get("drawn") else 1.0), "drawn": bool(p.get("drawn"))}
    inside = np.zeros(len(V))
    if lining is not None:
        A, deg = dh.neighbours(F, len(V))
        inside = spread(A, deg, lining[0].astype(float)[:, None], 6)[:, 0]
        mixed = lining[0][F].any(1) & ~lining[0][F].all(1)
        if mixed.any():                                       # the edge itself is the coat's: lining that starts right on it looks frayed
            inside = inside * np.clip((cKDTree(V[np.unique(F[mixed])]).query(V)[0] - 0.004) / 0.003, 0, 1)
    then = V if was is None else was
    lit = np.ones(len(V)) if dark is None else dark
    flatly = np.zeros(len(V)) if plain is None else plain.astype(float)

    def colours(now, M, before):
        """Blended colour and confidence at points `now`, which lay at `before` when they were drawn, with normals M."""
        total, conf = np.zeros((len(now), 3)), np.zeros(len(now))
        for s in look.values():
            X = before if s["drawn"] else now
            face = np.clip(dh.turn(M, s["yaw"])[:, 2], 0, 1) ** 3
            q = dh.pixels(X, s["cam"], s["yaw"]) - 0.5
            at = [q[:, 1], q[:, 0]]
            i = np.clip(np.round(q).astype(int), 0, dh.RES - 1)
            seen = np.clip((dh.toward(X, s["cam"], s["yaw"])[:, 2] - s["depth"][i[:, 1], i[:, 0]] + 0.010) / 0.005, 0, 1)
            w = face * seen * ndimage.map_coordinates(s["trust"], at, order=1, mode="nearest") * s["gain"]
            total += w[:, None] * np.stack([ndimage.map_coordinates(s["img"][..., k], at, order=1, mode="nearest") for k in range(3)], 1)
            conf += w
        return total / np.maximum(conf, 1e-6)[:, None], conf

    vc, vw = colours(V, N, then)
    good = (vw > 0.015) & (inside < 0.5) & (flatly < 0.5)                      # seen at a slant still counts, for less
    if not good.any():
        good = vw >= np.percentile(vw, 90)
    if not np.isfinite(vc[good]).all() or not use or vw[good].max() < 1e-4:            # no picture could be used at all: one plain colour, and the report says so
        vc, vw, good = np.tile(np.asarray(tone if tone is not None else (128, 124, 120), float), (len(V), 1)), np.ones(len(V)), np.ones(len(V), bool)
    d, i = cKDTree(np.c_[V[good], N[good] * 0.06]).query(np.c_[V, N * 0.06], k=min(24, max(2, int(good.sum()))))
    g = np.minimum(vw[good][i], 0.25) / (d + 0.004)
    carried = (vc[good][i] * g[..., None]).sum(1) / g.sum(1, keepdims=True)
    # further than a centimetre or two it is the piece's main colour, not the buckle that happened to be nearest
    gap = np.linalg.norm(V[good][i[:, 0]] - V, axis=1)
    far = np.clip((gap - 0.006) / 0.014, 0, 1)[:, None]
    around = np.median(vc[good], 0)
    if several and good.sum() > 300:
        some = np.nonzero(good)[0][:: max(1, int(good.sum()) // 8000)]
        around = np.median(vc[some][cKDTree(V[some]).query(V, k=min(150, len(some)))[1]], 1)
    carried = carried * (1 - far) + far * around
    A, deg = dh.neighbours(F, len(V))
    carried = spread(A, deg, carried, 8)
    charts = layers_of(V, F, sides, cam)
    crumbs = np.concatenate([t for side, t in charts if side is None] or [np.zeros(0, int)])
    charts = [(side, t) for side, t in charts if side is not None]
    n = int(np.ceil(np.sqrt(len(charts))))
    rows = int(np.ceil(len(charts) / n))
    atlas = np.zeros((rows * CELL, n * CELL, 3), np.uint8)
    U, I, src, base, bare = [], [], [], 0, 0.0
    for k, (side, t) in enumerate(charts):
        u, inv = np.unique(F[t], return_inverse=True)
        tri = inv.reshape(-1, 3)
        q = dh.toward(V[u], cam, sides[side])
        lo, span = q[:, :2].min(0), np.maximum(np.ptp(q[:, :2], axis=0), 1e-3)
        flat = (q[:, :2] - lo) / span * 0.985 + 0.0075          # 0..1 across this picture
        _, pid, a = fp.raster([{"pos": np.c_[flat, q[:, 2] / span.max()], "tri": tri, "uv": np.c_[V[u], N[u], inside[u], carried[u], then[u], lit[u], flatly[u]]}], (0, 0, 1), CELL)
        on = pid >= 0
        X, M, z = a[on][:, :3], a[on][:, 3:6], a[on][:, 6]
        M = M / (np.linalg.norm(M, axis=1, keepdims=True) + 1e-9)
        c, w = colours(X, M, a[on][:, 10:13])
        sure = np.clip((w - 0.003) / 0.04, 0, 1)               # a toe cap faces up, away from every side, and is still seen
        c = a[on][:, 7:10] + sure[:, None] * (c - a[on][:, 7:10])
        if plain is not None:
            c = c + np.clip(a[on][:, 14:15], 0, 1) * (np.median(vc[good], 0) - c)
        if lining is not None:
            m = np.clip((z - 0.42) / 0.16, 0, 1)[:, None]
            c = c * (1 - m) + m * np.asarray(lining[1], float) * (0.85 + 0.15 * np.clip(M[:, 1:2] + 0.6, 0, 1))
        c = c * a[on][:, 13:14]
        bare += float((sure < 0.5).mean()) * len(t) / len(F)
        page = np.zeros((CELL, CELL, 3))
        page[on] = c
        ind = ndimage.distance_transform_edt(~on, return_distances=False, return_indices=True)
        x0, y0 = (k % n) * CELL, (k // n) * CELL
        atlas[y0:y0 + CELL, x0:x0 + CELL] = np.clip(page[ind[0], ind[1]], 0, 255)
        U.append(np.c_[(flat[:, 0] + k % n) / n, (1 - flat[:, 1] + k // n) / rows])
        I.append(tri + base)
        src.append(u)
        base += len(u)
    src, U, I = np.concatenate(src), np.concatenate(U), np.concatenate(I)
    if len(crumbs):                                           # one plain colour each: that of a corner already painted
        place = np.full(len(V), -1)
        place[src] = np.arange(len(src))
        known = np.nonzero(place >= 0)[0]
        _, j = cKDTree(np.c_[V[known], N[known] * 0.06]).query(np.c_[V[F[crumbs]].mean(1), N[F[crumbs]].mean(1) * 0.06])
        spot = U[place[known[j]]]
        I = np.r_[I, np.arange(3 * len(crumbs)).reshape(-1, 3) + len(src)]
        src, U = np.r_[src, F[crumbs].ravel()], np.r_[U, np.repeat(spot, 3, 0)]
    return {"src": src, "uv": U, "tri": I, "atlas": atlas, "N": N, "hidden": bare}


# ------------------------------------------------------------------------------------------- write

def fill_gaps(atlas: np.ndarray, uv: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """The room between the patches of a picture in the colour of the nearest patch. From a distance the renderer reads small copies of the
    picture, in which that room runs into the patches: the gold of a lining came out as a dotted line along the seams of a blue skirt."""
    from scipy import ndimage
    h, w = atlas.shape[:2]
    size = max(h, w)
    flat = {"pos": np.c_[uv[:, 0] * w / size, 1 - uv[:, 1] * h / size, np.zeros(len(uv))], "tri": tri, "uv": np.zeros((len(uv), 2))}
    on = fp.raster([flat], (0.0, 0.0, 1.0), size)[1][:h, :w] >= 0
    x, y = np.clip((uv[np.unique(tri)] * [w, h]).astype(int), 0, [w - 1, h - 1]).T
    read = np.zeros_like(on)                                  # a face of one plain colour reads a single point, and covers none
    read[y, x] = True
    read = ndimage.binary_dilation(read, np.ones((3, 3), bool))
    if not on.any() or on.all():
        return atlas
    inner = ndimage.binary_erosion(on)                       # the outermost ring of a patch may already be mixed with what was beside it
    inner = inner | (on & ~ndimage.binary_dilation(inner, iterations=2))
    i = ndimage.distance_transform_edt(~inner, return_distances=False, return_indices=True)
    return np.where((on | read)[:, :, None], atlas, atlas[i[0], i[1]])


def write(path: Path, pieces: Sequence[Dict[str, Any]], body: Body, covers: Sequence[str] = (),
          hands: Optional[Sequence[float]] = None, over: Optional[str] = None, whole_gloves: bool = False,
          leg_clearance: Tuple[float, float] = (0, 0)) -> Dict[str, Any]:
    """Pieces as skinned meshes in the character's rest pose. A piece: name, V, F, W, optional nodes (spring joints from
    `hang`), and either baked paint or a plain colour. For the recipe field `drawn_garments`."""
    b = GlbBuilder()
    joints = list(body.joints)
    nodes = [{"name": j, "translation": [float(x) for x in body.rest[j]]} for j in joints]
    chains, offsets, follows = [], [], []
    n_body = len(joints)
    for piece in pieces:
        offsets.append(len(joints) - n_body)
        new = piece.get("nodes") or []
        for node in new:
            joints.append("%s:%s" % (piece["name"], node["name"]))
            at = np.asarray(node["at"], float)
            if piece.get("follows"):                          # its hinge, too, belongs where it is at rest
                P = body.D[body.joints.index(piece["follows"]["parent"])]
                at = P[:3, :3].T @ (at - P[:3, 3])
            nodes.append({"name": joints[-1], "translation": [float(x) for x in at]})
        lines: Dict[str, List[str]] = {}
        if piece.get("follows"):                              # a bone of its own that goes part of the way with another: no spring
            follows.append({"joint": joints[-1], "parent": piece["follows"]["parent"], "source": piece["follows"]["bone"], "share": piece["follows"]["share"],
                            "fitted": [round(float(x), 6) for x in fitted_turn(body, piece["follows"])],
                            **({"strapped": True} if piece["follows"].get("strapped") else {})})
            continue
        for node in new:
            lines.setdefault(node["name"].rsplit("_", 1)[0], []).append("%s:%s" % (piece["name"], node["name"]))
        chains += [{"name": "%s_%s" % (piece["name"], k), "joints": v, "parent": piece.get("root", "hips"),
                    "leg_collision": piece.get("leg_collision", True),
                    **{"stiffness": 1.1, "drag": 0.45, "gravity_power": 0.12, "hit_radius": 0.012, **piece.get("spring", {})}} for k, v in lines.items()]
    materials, textures, images, meshes = [], [], [], []
    for piece, off in zip(pieces, offsets):
        V, F, W = piece["V"], piece["F"], piece["W"]
        extra = W[:, n_body:]
        body_w = W[:, :n_body]
        # new joints hang still in the lowered-arm pose, so only the body's share is unposed
        share = body_w.sum(1, keepdims=True)
        whose = np.where(share > 1e-6, body_w / np.maximum(share, 1e-9), np.eye(n_body)[body.joints.index("hips")])
        if piece.get("root"):                                 # hung from a shoulder, partly arm and partly cape: each share undone by its own
            whose = body_w.copy()
            whose[:, body.joints.index(piece["root"])] += 1 - share[:, 0]
        unpose = lambda X: body.move(X, whose, back=True)
        if piece.get("follows"):                              # fitted over a lowered arm: at rest, with the arms out, it has come up its share of the way
            from scipy.spatial.transform import Rotation as R
            f, at = piece["follows"], np.asarray(piece["nodes"][0]["at"], float)
            P = body.D[joints.index(f["parent"])]              # a knee guard goes all the way with the thigh, and part of the way with the shin
            turned = R.from_matrix(P[:3, :3].T @ body.D[joints.index(f["bone"])][:3, :3]).as_rotvec() * f["share"]
            home = P[:3, :3].T @ (at - P[:3, 3])
            unpose = lambda X, P=P, turned=turned, home=home: home + R.from_rotvec(turned).inv().apply((X - P[:3, 3]) @ P[:3, :3] - home)
        rest = unpose(V)
        # the light is worked out on the cloth as it was fitted: with the arms out, a shoulder is squashed and its own
        # normals would come back wrong the moment the arms are lowered
        N = (unpose(V + 1e-3 * light_normals(V, F, piece.get("soft_light", SOFT))) - rest) / 1e-3
        N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
        baked = piece.get("baked")
        src = baked["src"] if baked else np.arange(len(V))
        tri = baked["tri"] if baked else F
        uv = baked["uv"] if baked else np.full((len(V), 2), 0.5)
        top = np.argsort(-W[src], 1)[:, :4]
        w = np.take_along_axis(W[src], top, 1)
        w /= np.maximum(w.sum(1, keepdims=True), 1e-9)
        ids = np.where(top >= n_body, top + off, top)
        attrs = {"POSITION": b.add_accessor(rest[src].astype(np.float32), ARRAY_BUFFER, with_bounds=True),
                 "NORMAL": b.add_accessor(N[src].astype(np.float32), ARRAY_BUFFER),
                 "TEXCOORD_0": b.add_accessor(uv.astype(np.float32), ARRAY_BUFFER),
                 "JOINTS_0": b.add_accessor(ids.astype(np.uint16), ARRAY_BUFFER),
                 "WEIGHTS_0": b.add_accessor(w.astype(np.float32), ARRAY_BUFFER)}
        assert extra.shape[1] == len(piece.get("nodes") or [])
        buf = io.BytesIO()
        Image.fromarray(fill_gaps(baked["atlas"], uv, tri) if baked else np.full((8, 8, 3), piece["colour"], np.uint8)).save(buf, "PNG")
        images.append({"name": piece["name"], "bufferView": b.add_bytes(buf.getvalue()), "mimeType": "image/png"})
        textures.append({"source": len(images) - 1, "sampler": 0})
        materials.append({"name": "drawn_%s_CLOTH" % piece["name"], "pbrMetallicRoughness": {
            "baseColorTexture": {"index": len(textures) - 1}, "metallicFactor": 0}, "extras": {"lumina_profile": piece.get("profile", "cloth"), "lumina_tone": [int(x) for x in piece["colour"]]}})
        meshes.append({"name": "drawn_" + piece["name"], "primitives": [{"attributes": attrs, "material": len(materials) - 1,
                       "indices": b.add_accessor(tri.reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER)}]})
    ibm = np.tile(np.eye(4), (len(joints), 1, 1))
    ibm[:, 3, :3] = -np.array([n["translation"] for n in nodes])
    skin = b.add_accessor(ibm.reshape(-1, 16).astype(np.float32), type_override="MAT4")
    for k, mesh in enumerate(meshes):
        nodes.append({"name": mesh["name"], "mesh": k, "skin": 0})
    legs = []
    for side in ("left", "right"):
        for a, c, r, end in (("UpperLeg", "LowerLeg", 0.098, 0.080), ("LowerLeg", "Foot", 0.078, 0.060)):   # trousers included
            if side + a in body.rest and side + c in body.rest:
                A, C = body.rest[side + a], body.rest[side + c]
                hip_pad, knee_pad = leg_clearance
                r += hip_pad if a == "UpperLeg" else knee_pad
                end += knee_pad
                legs += [{"bone": side + a, "at": [float(x) for x in A + (C - A) * t], "radius": round(r + (end - r) * t, 4)}
                         for t in (0.12, 0.28, 0.44, 0.60, 0.76, 0.92)]
    doc = {"asset": {"version": "2.0", "generator": "lumina draw-garment"}, "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
           "nodes": nodes, "meshes": meshes, "materials": materials, "textures": textures, "images": images, "samplers": [{}],
           "skins": [{"joints": list(range(len(joints))), "inverseBindMatrices": skin}],
           "extras": {"lumina_drawn": True, "lumina_chains": chains, "lumina_colliders": legs if chains else [], "lumina_covers": list(covers), "lumina_follows": follows, **({"lumina_over": over} if over else {"lumina_coatless": True}),
                      **({"lumina_hands": [float(x) for x in hands], **({"lumina_whole_gloves": True} if whole_gloves else {})} if hands is not None else {})}}
    path.write_bytes(b.finish(doc))
    return {"pieces": [p["name"] for p in pieces], "triangles": int(sum(len(p["F"]) for p in pieces)), "spring_chains": len(chains)}


def calm(img: np.ndarray, own: np.ndarray, detail: float) -> np.ndarray:
    """A painting with its fine drawing turned down (`detail` below 1) or up; big folds, colours and the outline stay."""
    from scipy import ndimage
    im, w = img.astype(float), ndimage.gaussian_filter(own.astype(float), 4)
    base = np.stack([ndimage.gaussian_filter(np.where(own, im[..., k], 0), 4) for k in range(3)], -1) / np.maximum(w, 1e-3)[..., None]
    return np.where(own[..., None], np.clip(base + (im - base) * detail, 0, 255), im).astype(np.uint8)


def lengthen(V: np.ndarray, top: float, hem: float) -> np.ndarray:
    """A skirt or coat to its proper length: what hangs below `top` is drawn out, or taken up, to end at `hem`."""
    low = V[:, 1].min()
    out = V.copy()
    t = np.clip((top - V[:, 1]) / max(top - low, 1e-6), 0, 1)
    out[:, 1] -= (low - hem) * t * t * (3 - 2 * t)
    return out


def reframed(img: np.ndarray, cam, to) -> np.ndarray:
    """The same drawing on another page, seen by the camera `to`; what the old page did not reach is empty."""
    k, half = to["size"] / cam["size"], dh.RES / 2
    page = tuple(int(v) for v in np.median(img[:24].reshape(-1, 3), 0))
    down = (cam["cy"] - to["cy"]) / cam["size"] * dh.RES
    return np.asarray(Image.fromarray(img[..., :3].astype(np.uint8)).transform((dh.RES, dh.RES), Image.AFFINE, (k, 0, half * (1 - k), 0, k, half * (1 - k) + down), Image.BICUBIC, fillcolor=page)).copy()


def lengthen_picture(img: np.ndarray, cam, low: float, top: float, hem: float) -> np.ndarray:
    """The drawing of a piece after `lengthen`, so that its border ends up at the new hem again."""
    y = cam["cy"] + cam["size"] * (0.5 - (np.arange(dh.RES) + 0.5) / dh.RES)
    old = np.linspace(top, low - 0.10, 800)
    t = np.clip((top - old) / max(top - low, 1e-6), 0, None)
    new = old - (low - hem) * np.where(t < 1, t * t * (3 - 2 * t), 1.0)
    from_y = np.where(y >= top, y, np.interp(-y, -new, old))
    row = np.clip(((0.5 - (from_y - cam["cy"]) / cam["size"]) * dh.RES).astype(int), 0, dh.RES - 1)
    return img[row]


def tuck(V: np.ndarray, body: Body, side: str, cuff: np.ndarray, room: float = 0.9, ease: float = 0.03,
         deeper: float = 0.035) -> np.ndarray:
    """Narrow a sleeve so its end goes inside a glove's cuff instead of round it, and lengthen it by `deeper` so a
    bent elbow shows no gap."""
    P, L = along(body, side)
    ax = P[2] - P[1]
    ax /= np.linalg.norm(ax)

    def polar(X):
        t = (X - P[1]) @ ax
        return t, np.linalg.norm(X - P[1] - t[:, None] * ax, axis=1)

    tc, rc = polar(cuff)
    start = tc.min()
    t, r = polar(V)
    arm = (r < 0.13) & (np.sign(V[:, 0]) == np.sign(P[1][0]))
    pull = np.clip((t - (start - 0.10)) / max(t[arm & (r < 0.09)].max() - (start - 0.10), 1e-3), 0, 1) if arm.any() else 0 * t
    V = V + (arm * pull * deeper)[:, None] * ax
    t, r = polar(V)
    on = (t > start - ease) & arm
    out = V.copy()
    if on.sum() < 20:
        return out
    knots = np.arange(start - ease, t[on].max() + 0.01, 0.01)
    scale = []
    for k in knots:
        ring = on & (np.abs(t - k) < 0.01)
        inside = (np.abs(tc - max(k, start + 0.005)) < 0.01)
        if ring.sum() < 8 or inside.sum() < 8:
            scale.append(scale[-1] if scale else 1.0)
            continue
        scale.append(min(1.0, room * np.percentile(rc[inside], 10) / np.percentile(r[ring], 97)))
    f = np.interp(t, knots, np.convolve(np.r_[scale[0], scale, scale[-1]], [0.25, 0.5, 0.25], "valid"))
    f = 1 + (f - 1) * np.clip((t - (start - ease)) / ease, 0, 1)
    line = P[1] + t[:, None] * ax
    out[on] = line[on] + (V[on] - line[on]) * f[on, None]
    return out


def shoe(V: np.ndarray, body: Body, side: str, room: float = 0.045, top: Optional[float] = None) -> np.ndarray:
    """A sculpted shoe, drawn in profile with its toe to the left, onto a foot: sole on the floor, length of the foot.
    `top` stretches the shaft, not the foot, to that height."""
    P, _, W = body.cloud(body.skin())
    foot = W[:, [body.joints.index(j) for j in body.joints if j in (side + "Foot", side + "Toes")]].sum(1) > 0.6
    q = P[foot]
    a, b = body.at(side + "Foot"), q[np.argsort(-q[:, 2])[:20]].mean(0)
    turn = np.arctan2(b[0] - a[0], b[2] - a[2])
    # drawn a little from the front, a shoe is sculpted at that angle: straighten it along its sole
    sole = V[V[:, 1] < V[:, 1].min() + 0.10 * np.ptp(V[:, 1])][:, [0, 2]]
    way = np.linalg.eigh(np.cov((sole - sole.mean(0)).T))[1][:, -1]
    shaft = V[V[:, 1] > V[:, 1].min() + 0.75 * np.ptp(V[:, 1])][:, [0, 2]].mean(0)
    span = (sole - shaft) @ way
    way = way * (1 if span.max() > -span.min() else -1)       # the toe is the end further from the shaft
    V = np.c_[-(V[:, 0] * way[0] + V[:, 2] * way[1]), V[:, 1], V[:, 0] * way[1] - V[:, 2] * way[0]]   # that way becomes -x
    lo, hi = V.min(0), V.max(0)
    k = (np.ptp(q[:, 2]) + room) / (hi - lo)[0]
    X = (V - (lo + hi) / 2) * k                               # toe towards -x, the outer side towards the viewer
    X[:, 1] = (V[:, 1] - lo[1]) * k
    ankle = body.at(side + "Foot")[1]
    if top and X[:, 1].max() > ankle:
        X[:, 1] = np.where(X[:, 1] > ankle, ankle + (X[:, 1] - ankle) * (top - ankle) / (X[:, 1].max() - ankle), X[:, 1])
    Y = np.c_[X[:, 2], X[:, 1], -X[:, 0]]                      # now the toe points ahead
    c, s = np.cos(turn), np.sin(turn)
    mid = (q.min(0) + q.max(0)) / 2
    return np.c_[Y[:, 0] * c + Y[:, 2] * s + mid[0], Y[:, 1] + min(q[:, 1].min(), 0.0), -Y[:, 0] * s + Y[:, 2] * c + mid[2]]


def rim(V: np.ndarray, parts: int = 36) -> np.ndarray:
    """The outermost points of a hat, one per direction seen from above."""
    q = V[:, [0, 2]] - (V[:, [0, 2]].min(0) + V[:, [0, 2]].max(0)) / 2
    way = (np.floor((np.arctan2(q[:, 0], q[:, 1]) + np.pi) / (2 * np.pi) * parts).astype(int)) % parts
    far = np.linalg.norm(q, axis=1)
    return np.array([V[np.nonzero(way == k)[0][np.argmax(far[way == k])]] for k in range(parts) if (way == k).any()])


def trim(V: np.ndarray, F: np.ndarray, keep: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Only the triangles whose corners are all kept."""
    F = F[keep[F].all(1)]
    u, i = np.unique(F, return_inverse=True)
    return V[u], i.reshape(-1, 3)


def onto_forearm(V: np.ndarray, F: np.ndarray, body: Body, side: str, step: float = 0.02) -> Tuple[np.ndarray, np.ndarray]:
    """A sculpted glove's cuff, centred on the forearm slice by slice and cut at the wrist: below it the character's
    own hand, whose fingers have joints, takes over."""
    P, _ = along(body, side)
    ax = P[2] - P[1]
    n = np.linalg.norm(ax)
    ax /= n
    t = (V - P[1]) @ ax
    mid, off = [], []
    for a in np.arange(max(t.min(), -0.12), n + 0.02, step):
        m = (t >= a) & (t < a + step)
        if m.sum() >= 40:
            mid.append(a + step / 2)
            off.append(P[1] + mid[-1] * ax - (V[m].min(0) + V[m].max(0)) / 2)
    if not mid:
        raise ManifestError("draw-garment: the cuff does not reach the %s forearm" % side)
    off = np.array(off)
    off -= (off @ ax)[:, None] * ax
    V = V + np.stack([np.interp(t, mid, np.convolve(np.r_[off[0, k], off[:, k], off[-1, k]], [0.25, 0.5, 0.25], "valid")) for k in range(3)], 1)
    return trim(V, F, (V - P[1]) @ ax < n + 0.012)


def hemmed(V: np.ndarray, F: np.ndarray, hem: float, spare: float = 0.045, ease: float = 0.08) -> Tuple[np.ndarray, np.ndarray]:
    """Trouser legs that end in a clean level edge at `hem`. Sculptors start a shoe where the leg stops, so the last bit
    is cut off and the sound cloth above it lowered to take its place."""
    cut = hem + spare
    V, F = trim(V, F, V[:, 1] > cut)
    V = V.copy()
    low = V[:, 1] < cut + ease
    V[low, 1] = cut + ease - (cut + ease - V[low, 1]) * (ease + spare) / ease
    e, count = np.unique(np.sort(np.r_[F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]], 1), axis=0, return_counts=True)
    rim = np.unique(e[count == 1])
    rim = rim[V[rim, 1] < hem + 0.02]
    V[rim, 1] = hem
    return V, F


def mirror(V: np.ndarray, F: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    return V * [-1, 1, 1], F[:, ::-1]


# -------------------------------------------------------------------------------- exact small parts

def band(V: np.ndarray, F: np.ndarray, centre: np.ndarray, height: float, tall: float, thick: float, gap: float = 0.002,
         around: int = 96) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A belt round whatever is at this height: an even ring with rounded edges. Returns (V, F, outline radii)."""
    near = np.abs(V[:, 1] - height) < tall * 0.7
    q = V[near][:, [0, 2]] - centre[[0, 2]]
    ang, r = np.arctan2(q[:, 0], q[:, 1]), np.linalg.norm(q, axis=1)
    th = np.arange(around) * 2 * np.pi / around
    d = np.abs((th[:, None] - ang[None] + np.pi) % (2 * np.pi) - np.pi)
    ring = np.array([r[row < 0.09].max() if (row < 0.09).any() else np.nan for row in d])
    ring = np.interp(np.arange(around), np.nonzero(~np.isnan(ring))[0], ring[~np.isnan(ring)])
    for _ in range(4):                                        # leather spans the hollows
        ring = np.maximum(ring, (np.roll(ring, 1) + np.roll(ring, -1)) / 2)
    ring = ring + gap
    h, b = tall / 2, min(thick, tall) * 0.35
    shape = np.array([[0, -h], [thick - b, -h], [thick, -h + b], [thick, h - b], [thick - b, h], [0, h]])
    P = np.concatenate([np.c_[np.sin(t) * (ring[i] + shape[:, 0]) + centre[0], height + shape[:, 1], np.cos(t) * (ring[i] + shape[:, 0]) + centre[2]]
                        for i, t in enumerate(th)])
    n, T = len(shape), []
    for i in range(around):
        for j in range(n):
            a, b_, c, e = i * n + j, i * n + (j + 1) % n, ((i + 1) % around) * n + j, ((i + 1) % around) * n + (j + 1) % n
            T += [[a, c, b_], [b_, c, e]]
    return P, np.array(T), ring


def rod(path: np.ndarray, r: float, sides: int = 8, closed: bool = True) -> Tuple[np.ndarray, np.ndarray]:
    """A round bar along a path: buckle frames, rings, prongs."""
    n = len(path)
    ahead = np.roll(path, -1, 0) - np.roll(path, 1, 0) if closed else np.gradient(path, axis=0)
    ahead /= np.linalg.norm(ahead, axis=1, keepdims=True)
    normal = np.linalg.svd(path - path.mean(0))[2][-1]
    a = np.cross(ahead, normal)
    a /= np.linalg.norm(a, axis=1, keepdims=True) + 1e-9
    b = np.cross(ahead, a)
    th = np.arange(sides) * 2 * np.pi / sides
    P = (path[:, None] + r * (np.cos(th)[None, :, None] * a[:, None] + np.sin(th)[None, :, None] * b[:, None])).reshape(-1, 3)
    T = []
    for i in range(n if closed else n - 1):
        for j in range(sides):
            p, q = i * sides + j, i * sides + (j + 1) % sides
            u, v = ((i + 1) % n) * sides + j, ((i + 1) % n) * sides + (j + 1) % sides
            T += [[p, q, u], [q, v, u]]
    T = np.array(T)
    f = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    out = (f * (P[T].mean(1) - np.repeat(path, sides, 0)[T[:, 0]])).sum()
    return P, T if out > 0 else T[:, ::-1]


def tailor(V: np.ndarray, F: np.ndarray, under: np.ndarray, body: Body, room: float, flare: Optional[float] = None, step: float = 0.015) -> np.ndarray:
    """Take a piece in until it stands `room` metres off what is under it, from the chest to the hips. Below the waist the room
    grows to `flare` at the hem. Sculpts and safety margins only ever add bulk, and bulk makes a person look heavier than
    they are. Each height is scaled from its middle, so folds and lapels get flatter and never cross. Cloth spans the
    hollows of the body: it is fitted to the outline a tape measure would follow, and brought *out* to it where a sculpt
    dips between the breasts. Sleeves are left alone."""
    from scipy.ndimage import gaussian_filter, gaussian_filter1d
    from scipy.spatial import ConvexHull
    shoulder, waist = min(body.at(s + "UpperArm")[1] for s in ("left", "right")), body.at("hips")[1] + 0.12
    wide = min(abs(body.at(s + "UpperArm")[0]) for s in ("left", "right"))
    under = under[off_arms(under, body) | ((np.abs(under[:, 0]) < wide * 1.45) & (under[:, 1] > waist))]
    top, low = shoulder - 0.05, V[:, 1].min()
    ys, bins = np.arange(low, top + step, step), 72
    th = np.arange(bins) * 2 * np.pi / bins
    rays = np.c_[np.sin(th), np.cos(th)]

    def side(P, y):                                           # sleeves hang beside the trunk only above the wrist
        return np.abs(P[:, 0]) < (2.0 * wide if y > body.at("hips")[1] + 0.03 else 9.0)
    hulls, mids = [], []
    for y in ys:
        q = under[(np.abs(under[:, 1] - y) < step) & side(under, y)][:, [0, 2]]
        hulls.append(q[ConvexHull(q).vertices] if len(q) >= 8 else None)
        mids.append((q.min(0) + q.max(0)) / 2 if len(q) >= 8 else np.array([np.nan, np.nan]))
    good = np.array([h is not None for h in hulls])
    if good.sum() < 4:
        return V
    mids = np.array(mids)
    mids = np.stack([gaussian_filter1d(np.interp(ys, ys[good], mids[good, k]), 2) for k in (0, 1)], 1)
    inner, outer = np.full((len(ys), bins), np.nan), np.full((len(ys), bins), np.nan)
    for i, y in enumerate(ys):
        if hulls[i] is not None:                              # how far the taut outline is along each ray
            a = hulls[i] - mids[i]
            e = np.roll(a, -1, 0) - a
            n = np.c_[e[:, 1], -e[:, 0]]
            n *= np.sign((n * a).sum(1))[:, None]
            along_ = rays @ n.T
            inner[i] = np.where(along_ > 1e-9, (n * a).sum(1)[None] / np.maximum(along_, 1e-9), np.inf).min(1)
        c = V[(np.abs(V[:, 1] - y) < step) & side(V, y)][:, [0, 2]] - mids[i]
        r = np.linalg.norm(c, axis=1)
        k = (np.arctan2(c[:, 0], c[:, 1]) / (2 * np.pi) * bins).round().astype(int) % bins
        for j in np.unique(k):
            outer[i, j] = np.percentile(r[k == j], 92)
    for A in (inner, outer):
        for j in range(bins):
            ok = ~np.isnan(A[:, j])
            A[:, j] = np.interp(ys, ys[ok], A[ok, j]) if ok.any() else np.nanmean(A)
    space = np.full(len(ys), room)
    if flare is not None:
        space = room + (flare - room) * np.clip((waist - ys) / max(waist - low, 1e-3), 0, 1)
    hold = min(0.004, room)                                   # above the waist it also never lies deeper than the taut outline
    least = np.where(ys[:, None] > waist - 0.05, inner + hold, 0.0)
    k = np.clip(np.clip(outer, least, inner + space[:, None]) / np.maximum(outer, 1e-3), 0.6, 1.5)
    # where sleeves join, what lies farthest to the side is a sleeve and says nothing about the trunk: the front and back decide
    sides = np.abs(np.sin(th)) > 0.62
    pit = body.at("leftUpperArm")[1] - 0.24
    for i in np.nonzero(ys > pit)[0]:
        k[i, sides] = np.interp(np.nonzero(sides)[0], np.nonzero(~sides)[0], k[i, ~sides], period=bins)
    k = gaussian_filter(k, (1.6, 1.6), mode=("nearest", "wrap"))
    fy = np.clip((V[:, 1] - ys[0]) / step, 0, len(ys) - 1.001)
    i = fy.astype(int)
    u = fy - i
    mid = mids[i] * (1 - u)[:, None] + mids[i + 1] * u[:, None]
    d = V[:, [0, 2]] - mid
    at = (np.arctan2(d[:, 0], d[:, 1]) / (2 * np.pi) * bins) % bins
    j = at.astype(int) % bins
    v = at - np.floor(at)
    pick = lambda a: k[a, j] * (1 - v) + k[a, (j + 1) % bins] * v
    pull = pick(i) * (1 - u) + pick(i + 1) * u
    w = np.clip((shoulder + 0.02 - V[:, 1]) / 0.07, 0, 1)
    w = np.where(V[:, 1] > body.at("hips")[1] + 0.03, w * np.clip((2.0 * wide - np.abs(V[:, 0])) / (0.45 * wide), 0, 1), w)
    A, deg = dh.neighbours(F, len(V))
    move = spread(A, deg, d * ((pull - 1) * w)[:, None], 8)
    return V + np.c_[move[:, 0], np.zeros(len(V)), move[:, 1]]


def tailor_sleeves(V: np.ndarray, F: np.ndarray, body: Body, room: float, bins: int = 16) -> np.ndarray:
    """Take sleeves in the same way: each slice toward the arm's bone until it stands `room` off the arm. A turned-back
    cuff keeps twice that."""
    P, _, W = body.cloud(body.skin())
    A, deg = dh.neighbours(F, len(V))
    out, reach, trunk = V.copy(), sleeve_room(body), half_width(P, body)
    for side, sign in (("left", 1), ("right", -1)):
        line, L = along(body, side)
        own = W[:, [body.joints.index(side + b) for b in ("UpperArm", "LowerArm")]].sum(1) > 0.8

        def place(Q):                                         # along the bent bone line, and the vector from it
            best = None
            for a, b, at in ((line[0], line[1], 0.0), (line[1], line[2], L[1])):
                ax = (b - a) / np.linalg.norm(b - a)
                t = np.clip((Q - a) @ ax, 0 if at else -0.05, np.linalg.norm(b - a))
                d = Q - a - t[:, None] * ax
                r = np.linalg.norm(d, axis=1)
                best = (at + t, d, r) if best is None else tuple(np.where((r < best[2])[:, None] if x.ndim == 2 else r < best[2], x, y) for x, y in zip((at + t, d, r), best))
            return best
        ta, _, ra = place(P[own])
        t, d, r = place(V)
        sleeve = (t > 0.09) & (r < reach) & (sign * (V[:, 0] - line[0, 0]) > 0.04)
        if sleeve.sum() < 100:
            continue
        end = np.percentile(t[sleeve], 99)
        edges = np.linspace(0.09, end, bins + 1)
        mid, k = (edges[:-1] + edges[1:]) / 2, []
        for a, b in zip(edges, edges[1:]):
            c, s = sleeve & (t >= a) & (t < b), (ta >= a - 0.01) & (ta < b + 0.01)
            if c.sum() < 20 or s.sum() < 4:
                k.append(k[-1] if k else 1.0)
                continue
            cuff = np.clip((a - (end - 0.09)) / 0.03, 0, 1)
            k.append(float(np.clip((np.percentile(ra[s], 90) + room * (1 + cuff)) / np.percentile(r[c], 92), 0.65, 1.0)))
        k = np.convolve(np.r_[k[0], k, k[-1]], [0.25, 0.5, 0.25], "valid")
        beside = np.abs(V[:, 0]) - trunk(V[:, 1])             # the armpit seam belongs to both and moves with neither
        share = sleeve * np.clip((t - 0.09) / 0.07, 0, 1) * np.clip((reach - r) / 0.02, 0, 1) * np.clip((beside - 0.025) / 0.05, 0, 1)
        out += spread(A, deg, d * ((np.interp(t, mid, k) - 1) * share)[:, None], 8)
    return out


def cinch(V: np.ndarray, F: np.ndarray, under: np.ndarray, height: float, tall: float, room: float = 0.008, reach: float = 0.09, bite: float = 0.0) -> np.ndarray:
    """Draw a coat in at the waist as a tied belt does: at the belt it lies on what is under it, and eases out above and below."""
    ring = round_waist(V, F, height, tall)
    q = under[np.abs(under[:, 1] - height) < 0.012]
    if len(q) < 8 or len(ring) == len(V):
        return V
    c = np.array([(q[:, 0].min() + q[:, 0].max()) / 2, (q[:, 2].min() + q[:, 2].max()) / 2])
    bins = 48

    def outline(P):
        d = P[:, [0, 2]] - c
        a, r = np.arctan2(d[:, 0], d[:, 1]), np.linalg.norm(d, axis=1)
        k = ((a / (2 * np.pi) * bins).round().astype(int)) % bins
        out = np.full(bins, np.nan)
        for i in np.unique(k):
            out[i] = r[k == i].max()
        good = ~np.isnan(out)
        out = np.interp(np.arange(bins), np.nonzero(good)[0], out[good], period=bins)
        return (np.roll(out, 1) + 2 * out + np.roll(out, -1)) / 4, a, r
    body, _, _ = outline(q)
    slab = ring[np.abs(ring[:, 1] - height) < 0.008]
    if len(slab) < 20:
        return V
    coat, _, _ = outline(slab)
    k = np.clip((body + room) / np.maximum(coat, 1e-3), 0.55, 1.0)
    d = V[:, [0, 2]] - c
    a, r = np.arctan2(d[:, 0], d[:, 1]), np.linalg.norm(d, axis=1)
    at = (a / (2 * np.pi) * bins) % bins
    pull = np.interp(at, np.arange(bins + 1), np.r_[k, k[0]])
    edge = np.interp(at, np.arange(bins + 1), np.r_[coat, coat[0]])
    dy = np.abs(V[:, 1] - height)
    w = np.clip(1 - np.clip(dy - tall / 2, 0, None) / reach, 0, 1)
    w = w * w * (3 - 2 * w) * np.clip((edge * 1.9 + dy * 0.6 - r) / (0.3 * edge), 0, 1)     # never a sleeve beside it
    A, deg = dh.neighbours(F, len(V))
    move = d * ((pull - 1) * w)[:, None]
    out = V.copy()
    if bite:                                                  # cloth swells over and under a tight belt, which lies in the groove
        s = (V[:, 1] - height) / tall
        swell = bite * (1.5 * np.exp(-((np.abs(s) - 1.25) / 0.45) ** 2) - np.exp(-(s / 0.6) ** 2))
        move = move + d / np.maximum(r, 1e-3)[:, None] * (swell * np.clip((edge * 1.9 + dy * 0.6 - r) / (0.3 * edge), 0, 1))[:, None]
    move = spread(A, deg, move, 6)
    out[:, 0] += move[:, 0]
    out[:, 2] += move[:, 1]
    return out


def round_waist(V: np.ndarray, F: np.ndarray, height: float, tall: float) -> np.ndarray:
    """The part of a piece that goes round the body at this height. A sleeve hanging beside it is a ring of its own."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    near = np.abs(V[:, 1] - height) < max(tall, 0.012)
    f = F[near[F].all(1)]
    if not len(f):
        return V
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]]])
    _, lab = connected_components(sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(V), len(V))), directed=False)
    used = np.zeros(len(V), bool)
    used[f] = True
    keep = np.zeros(len(V), bool)
    for k in np.unique(lab[used]):
        own = used & (lab == k)
        x = V[own, 0]
        if x.min() < 0.05 and x.max() > -0.05:                # it reaches the middle from its own side
            keep |= own
    return V[keep] if keep.sum() > 50 else V


def rope(ring: np.ndarray, centre: np.ndarray, height: float, thick: float, ends: float = 0.12, turns: int = 1,
         colour: Sequence[float] = (111, 86, 56)) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """A laid rope tied round the waist: three strands, wound `turns` times, a knot in front and two ends hanging from it.
    `ring` is the outline `band` measured, starting at the front. Also returns its paint: dark in the grooves, with fibres."""
    V, F, U, at = [], [], [], 0

    def add(P, T, shade, along):
        nonlocal at
        V.append(P)
        F.append(T + at)
        U.append(np.c_[np.clip(shade, 0.02, 0.98), np.clip(along / 1.6, 0.002, 0.998)])
        at += len(P)

    def laid(path, across, up, wind, closed):
        """Three strands wound round a line, given the two directions square to it."""
        n = len(path)
        a = np.linspace(0, 2 * np.pi * wind, n, endpoint=not closed)
        run = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
        for k in range(3):
            P, T = rod(path + thick * 0.24 * (np.cos(a + k * 2 * np.pi / 3)[:, None] * across + np.sin(a + k * 2 * np.pi / 3)[:, None] * up), thick * 0.29, 7, closed)
            out = np.linalg.norm(P - np.repeat(path, 7, 0), axis=1) / thick
            add(P, T, (out - 0.22) / 0.28, np.repeat(run, 7) + k * 0.013)
    n = 288
    th = np.arange(n) * 2 * np.pi / n
    out = np.c_[np.sin(th), np.zeros(n), np.cos(th)]
    r = np.interp(th, np.arange(len(ring) + 1) * 2 * np.pi / len(ring), np.r_[ring, ring[0]]) + thick * 0.40
    for k in range(turns):
        y = height + (k - (turns - 1) / 2) * thick * 0.98
        line = centre * [1, 0, 1] + [0, 1, 0] * np.array([0, y, 0]) + out * r[:, None]
        length = np.linalg.norm(np.roll(line, -1, 0) - line, axis=1).sum()
        laid(line, out, np.array([0, 1.0, 0]), max(3, round(length / (thick * 3.2))), True)
    front = centre * [1, 0, 1] + [0, height, 0] + out[0] * r[0]
    big = thick * (1.0 + 0.25 * (turns - 1))
    knot = front + [0, 0, thick * 0.55]
    a = np.linspace(0, 2 * np.pi, 40, endpoint=False)         # two turns of rope pulled tight, crossing
    for lean in (-0.5, 0.5):
        loop = np.c_[np.cos(a) * big * 0.75, np.sin(a) * big * 0.60, np.sin(a * 2) * big * 0.18]
        c, s = np.cos(lean), np.sin(lean)
        path = knot + loop @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]])
        P, T = rod(path, thick * 0.36, 8, True)
        add(P, T, 0.35 + 0.55 * np.linalg.norm(P - knot, axis=1) / (big * 1.1), np.repeat(a * big * 0.7, 8))
    for side, share in ((-1, 1.0), (1, 0.8)):
        t = np.linspace(0, 1, 40)
        drop = ends * share
        path = knot + np.c_[side * (0.35 * thick + 0.022 * np.sin(t * 1.9)), -drop * t, 0.10 * drop * np.sin(t * np.pi)]
        laid(path, np.array([1.0, 0, 0]), np.array([0, 0, 1.0]), max(1, round(drop / (thick * 3.2))), False)
        cap = path[-1] + np.c_[np.zeros(6), np.linspace(0.004, -0.010, 6), np.zeros(6)]     # whipped tip
        cap[:, 0] += np.linspace(0, 1e-4, 6)
        P, T = rod(cap, thick * 0.56, 8, False)
        add(P, T, np.full(len(P), 0.75), np.repeat(np.arange(6) * 0.003, 8))
    x, y = np.meshgrid(np.linspace(0, 1, 128), np.linspace(0, 1.6, 2048))
    fibre = np.sin(2 * np.pi * (y / 0.006 + x * 1.3)) * 0.5 + np.sin(2 * np.pi * (y / 0.0037 - x * 0.7 + 0.3)) * 0.5
    light = (0.30 + 0.80 * x ** 0.7) * (1 + 0.09 * fibre)
    atlas = np.clip(np.asarray(colour, float)[None, None] * light[..., None], 0, 255).astype(np.uint8)
    tri = np.concatenate(F)
    V = np.concatenate(V)
    return V, tri, {"src": np.arange(len(V)), "tri": tri, "uv": np.concatenate(U), "atlas": atlas}


def buckle(centre: np.ndarray, out: np.ndarray, wide: float, tall: float, r: float) -> Tuple[np.ndarray, np.ndarray]:
    """A rounded square frame with a prong, standing just off a belt."""
    out = out / np.linalg.norm(out)
    across = np.cross([0, 1, 0], out)
    across /= np.linalg.norm(across)
    t = np.linspace(0, 2 * np.pi, 33)[:-1]
    e = 0.22                                                  # squareness
    x = np.sign(np.cos(t)) * np.abs(np.cos(t)) ** e * wide / 2
    y = np.sign(np.sin(t)) * np.abs(np.sin(t)) ** e * tall / 2
    V1, F1 = rod(centre + x[:, None] * across + y[:, None] * [0, 1, 0], r)
    line = np.linspace(-0.5, 0.42, 6)[:, None] * wide * across + centre + out * r * 0.7
    V2, F2 = rod(line, r * 0.6, 6, closed=False)
    return np.r_[V1, V2], np.r_[F1, F2 + len(V1)]


def gem(centre: np.ndarray, out: np.ndarray, r: float) -> Tuple[np.ndarray, np.ndarray]:
    out = out / np.linalg.norm(out)
    a = np.cross(out, [0.3, 1, 0.2])
    a /= np.linalg.norm(a)
    b = np.cross(out, a)
    t = np.arange(8) * np.pi / 4
    ring = lambda k, z: centre + k * r * (np.cos(t)[:, None] * a + np.sin(t)[:, None] * b) + z * r * out
    P = np.r_[ring(1.0, 0), ring(0.62, 0.55), [centre + 0.6 * r * out]]
    T = []
    for i in range(8):
        j = (i + 1) % 8
        T += [[i, j, 8 + i], [j, 8 + j, 8 + i], [8 + i, 8 + j, 16]]
    T = np.array(T)
    f = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    return P, T if (f @ out).sum() > 0 else T[:, ::-1]


def rimmed(baked: Dict[str, Any], edge: np.ndarray, colour: Sequence[float], wide: float = 0.013, own: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """The coloured rim of a plate, painted along its real edge. In the drawings it runs where each of them saw it, and pasted together it comes out double:
    what is of its colour further in becomes plate again. `own`: the plate's colour; beside a dull rim plain steel would pass for rim."""
    from scipy import ndimage
    atlas = baked["atlas"].astype(float).copy()
    h, w = atlas.shape[:2]
    uv = baked["uv"]
    size = max(h, w)
    flat = {"pos": np.c_[uv[:, 0] * w / size, 1 - uv[:, 1] * h / size, np.zeros(len(uv))], "tri": baked["tri"], "uv": np.c_[edge[baked["src"]], edge[baked["src"]]]}
    _, pid, at = fp.raster([flat], (0.0, 0.0, 1.0), size)
    on, d = pid[:h, :w] >= 0, at[:h, :w, 0]
    c = np.asarray(colour, float)
    even = atlas / np.maximum(atlas.sum(-1, keepdims=True), 1)
    off = np.abs(even - c / c.sum()).max(-1)
    red = on & (off < 0.17)
    if own is not None:
        red &= off < np.abs(even - np.asarray(own, float) / max(float(np.sum(own)), 1.0)).max(-1)
    red = ndimage.binary_dilation(red, iterations=5) & on & (d > wide)
    plate = on & ~red & (d > wide)
    if red.any() and plate.any():
        i = ndimage.distance_transform_edt(~plate, return_distances=False, return_indices=True)
        fill = atlas[i[0], i[1]]
        for k in range(3):
            fill[..., k] = ndimage.gaussian_filter(fill[..., k], 3)
        atlas[red] = fill[red]
    x = np.clip(d / wide, 0, 1)                               # rounded: light along its middle, an ink line where it meets the plate
    tone = 0.72 + 0.42 * np.sin(np.pi * np.clip(x * 1.05, 0, 1))
    band = on & (d <= wide)
    atlas[band] = (c[None] * tone[band][:, None])
    line = on & (np.abs(d - wide) < 0.0014)
    atlas[line] = c * 0.18
    i = ndimage.distance_transform_edt(~on, return_distances=False, return_indices=True)
    near = ndimage.binary_dilation(on, iterations=6) & ~on
    atlas[near] = atlas[i[0], i[1]][near]
    return dict(baked, atlas=np.clip(atlas, 0, 255).astype(np.uint8))


def off_the_rim(baked: Dict[str, Any], V: np.ndarray, edge: np.ndarray, colour: Sequence[float], wide: float, own: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """Where a sleeve hangs before a skirt, the outermost faces of the skirt share points of the picture with the sleeve's rim, and the rim's gold
    ran down the skirt as a dotted line. A face that is nowhere near an edge and yet touches the rim's colour gets the one colour of the cloth beside it."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    atlas, uv, tri, src = baked["atlas"], np.asarray(baked["uv"], float), np.asarray(baked["tri"]), np.asarray(baked["src"])
    h, w = atlas.shape[:2]
    even = atlas / np.maximum(atlas.sum(-1, keepdims=True, dtype=float), 1)
    c, o = np.asarray(colour, float) / np.sum(colour), None if own is None else np.asarray(own, float) / max(float(np.sum(own)), 1.0)
    rim = np.abs(even - c).max(-1)
    rim = (rim < 0.17) & (o is None or rim < np.abs(even - o).max(-1)) & (atlas.max(-1) > 40)      # nearly black has no colour of its own
    rim = ndimage.binary_dilation(rim, iterations=3)         # a renderer smooths over the points beside the one it reads
    mix = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [.5, .5, 0], [0, .5, .5], [.5, 0, .5], [1 / 3, 1 / 3, 1 / 3]])
    at = np.einsum("sk,tkc->tsc", mix, uv[tri])
    gold = rim[np.clip((at[..., 1] * h).astype(int), 0, h - 1), np.clip((at[..., 0] * w).astype(int), 0, w - 1)]
    inland = (edge[src][tri] > 1.5 * wide).all(1)
    bad = inland & gold.any(1)
    good = inland & ~gold.any(1)
    if not bad.any() or not good.any():
        return baked
    mid = V[src][tri].mean(1)
    spot = uv[tri[good]].mean(1)[cKDTree(mid[good]).query(mid[bad])[1]]
    k = int(bad.sum())
    tri = tri.copy()
    old = tri[bad].reshape(-1)
    tri[bad] = np.arange(3 * k).reshape(-1, 3) + len(src)
    return dict(baked, src=np.r_[src, src[old]], uv=np.r_[uv, np.repeat(spot, 3, 0)], tri=tri)


def bare_armed(W: np.ndarray, V: np.ndarray, body: "Body") -> np.ndarray:
    """A garment without sleeves does not go with the arms. Weighed like the skin under it, the edge of its armhole is half the arm's,
    and a raised arm tears it out into a flap. Anything that reaches a third of the way down an upper arm has sleeves and stays as it is."""
    J, out = body.joints, W.copy()
    for s in ("left", "right"):
        a, b = body.at(s + "UpperArm"), body.at(s + "LowerArm")
        on = W[:, J.index(s + "UpperArm")] > 0.5
        along = ((V - a) @ (b - a)) / float((b - a) @ (b - a))
        if (on & (along > 0.33)).sum() > 20:
            return W
    trunk = J.index("upperChest" if "upperChest" in J else "chest")
    for k, j in enumerate(J):
        if any(w in j for w in ("UpperArm", "LowerArm", "Hand", "Thumb", "Index", "Middle", "Ring", "Little")):
            out[:, trunk] += out[:, k]
            out[:, k] = 0
    return out


def rigid(n: int, joints: List[str], bone: str) -> np.ndarray:
    W = np.zeros((n, len(joints)))
    W[:, joints.index(bone)] = 1
    return W
