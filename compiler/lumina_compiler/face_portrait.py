# SPDX-License-Identifier: MPL-2.0
"""Fit a compiled character's face to one portrait drawing (recipe field `face_portrait`).

Runs last in the character compile, on the written bundle:

1. Draw the head front-on (orthographic, unlit) and find the 68 iBUG landmarks on it and on the portrait.
2. Level the drawing's landmarks, make their shape symmetric, and pull the head mesh onto them in the front
   plane. The field fades out over the back of the skull and the neck. Morph targets pass through the same
   field, so blinks and mouth shapes land on the new features.
3. Match the eye opening to the drawn one, and size, place and paint the iris from the drawn iris.
4. Paint the skin, brows, lashes and lid lines from the drawing on their own meshes.

Works on heads with the VRoid face layout. The detector is a local model in its own environment; the points
it finds are saved in the bundle as `face_portrait.json`, and a recipe that names a copy of that file under
`landmarks` rebuilds without a detector.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Tuple

import numpy as np
from PIL import Image

from .gltf_io import Gltf, encode_glb
from .schemas import ManifestError

RES = 1000
# landmark i's partner on the other side of the face
MIRROR = np.r_[
    16:-1:-1,
    26:16:-1,
    27:31,
    35:30:-1,
    45,
    44,
    43,
    42,
    47,
    46,
    39,
    38,
    37,
    36,
    41,
    40,
    54:47:-1,
    59:54:-1,
    64:59:-1,
    67,
    66,
    65,
]
try:  # scipy comes with the `forge` extra
    from scipy import ndimage
    from scipy.interpolate import RBFInterpolator
except ImportError:  # reported by fit_portrait, when a recipe needs it
    ndimage = RBFInterpolator = None


def _digest(img: np.ndarray) -> str:
    return hashlib.sha256(repr(img.shape).encode() + np.ascontiguousarray(img).tobytes()).hexdigest()


READER: Dict[str, Any] = {}                                    # the `face:` section of the generators file a command was given


def reader() -> Tuple[str, Path]:
    """The interpreter and model folder that read a face: the environment first, then the generators file."""
    said = dict(READER)
    named = os.environ.get("LUMINA_GENERATORS")
    if not said and named and os.path.isfile(named):
        import yaml
        with open(named, encoding="utf-8") as fh:
            said = (yaml.safe_load(fh) or {}).get("face") or {}
    return (os.environ.get("LUMINA_POSE_PYTHON") or said.get("python") or sys.executable,
            Path(os.environ.get("LUMINA_FACE_MODELS") or said.get("models") or Path.home() / ".cache/rtmlib/hub/checkpoints"))


def detect(images: Dict[str, np.ndarray], whole: bool = False) -> Dict[str, np.ndarray]:
    """68 points per image, from the local detector. LUMINA_POSE_PYTHON names an interpreter with rtmlib,
    LUMINA_FACE_MODELS the folder with its YOLOX and RTMW 384x288 models. `whole`: all 133 points of the figure, each [x, y, trust]."""
    python, folder = reader()
    models = [next(iter(sorted(folder.glob(p))), None) for p in ("yolox_m*.onnx", "rtmw*384x288*.onnx")]
    if None in models:
        raise ManifestError(
            "face_portrait: no face detector models in %s; set LUMINA_FACE_MODELS or `face: {models: ...}` in the generators file, or give the "
            "recipe a `landmarks` file saved by an earlier build" % folder
        )
    worker = Path(__file__).with_name("face_landmarks_worker.py")
    with tempfile.TemporaryDirectory() as tmp:
        paths = {k: Path(tmp, k + ".png").resolve() for k in images}
        for k, p in paths.items():
            Image.fromarray(images[k]).save(p)
        out = Path(tmp, "points.json")
        run = subprocess.run(
            [
                python,
                "-B",
                str(worker),
                "--models",
                *map(str, models),
                "--out",
                str(out),
                *map(str, paths.values()),
            ],
            capture_output=True,
            text=True,
        )
        if run.returncode:
            raise ManifestError(
                "face_portrait: landmark detection failed (LUMINA_POSE_PYTHON, or `face: {python: ...}` in the generators file, must have rtmlib): %s"
                % (run.stderr.strip().splitlines() or ["no output"])[-1]
            )
        found = json.loads(out.read_text())
        if whole:
            return {k: np.c_[np.array(found[str(p)]["body"]), np.array(found[str(p)]["body_scores"])] for k, p in paths.items()}
        return {k: np.array(found[str(p)]["points"]) for k, p in paths.items()}


class Bundle:
    def __init__(self, path):
        self.path = Path(path)
        self.rig = json.loads((self.path / "lumina_rig.json").read_text())
        self.g = Gltf.load(str(self.path / self.rig["model_file"]))
        self.bin = bytearray(self.g.bin)
        self.mats = {m["name"]: m for m in self.rig["materials"]}
        d = self.g.doc
        self.prims = []
        for n in d["nodes"]:
            if "mesh" not in n:
                continue
            for p in d["meshes"][n["mesh"]]["primitives"]:
                self.prims.append(
                    dict(
                        mat=d["materials"][p["material"]]["name"],
                        p=p,
                        pos=self.g.read_accessor(p["attributes"]["POSITION"]).astype(float),
                        uv=self.g.read_accessor(p["attributes"]["TEXCOORD_0"]).astype(float),
                        normal=self.g.read_accessor(p["attributes"]["NORMAL"]).astype(float) if "NORMAL" in p["attributes"] else None,
                        tri=self.g.read_accessor(p["indices"]).reshape(-1, 3).astype(int),
                    )
                )

    def tex(self, mat):
        t = self.mats.get(mat, {}).get("albedo_texture")
        return np.asarray(Image.open(self.path / t).convert("RGBA")) if t else None

    def write(self, acc, arr):
        a = self.g.doc["accessors"][acc]
        bv = self.g.doc["bufferViews"][a["bufferView"]]
        assert bv.get("byteStride", 12) == 12 and a["componentType"] == 5126
        o = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        self.bin[o : o + 12 * len(arr)] = arr.astype("<f4").tobytes()
        if "min" in a:
            a["min"], a["max"] = [[float(v) for v in f(arr.astype("<f4"), axis=0)] for f in (np.min, np.max)]

    def added(self, arr, like, index=False):
        """A new accessor of the same kind as `like`."""
        old, d = self.g.doc["accessors"][like], self.g.doc
        kind = np.uint32 if index else {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}[old["componentType"]]
        if old.get("normalized") and np.issubdtype(np.asarray(arr).dtype, np.floating):
            arr = np.round(np.asarray(arr) * np.iinfo(kind).max)
        arr = np.ascontiguousarray(np.asarray(arr).astype(kind))
        self.bin.extend(bytes(-len(self.bin) % 4))
        d["bufferViews"].append({"buffer": 0, "byteOffset": len(self.bin), "byteLength": arr.nbytes, "target": 34963 if index else 34962})
        self.bin.extend(arr.tobytes())
        d["accessors"].append({"bufferView": len(d["bufferViews"]) - 1, "componentType": 5125 if index else old["componentType"], "count": len(arr), "type": old["type"],
                               **({"normalized": True} if old.get("normalized") else {}), **({"min": arr.min(0).tolist(), "max": arr.max(0).tolist()} if "min" in old and arr.ndim > 1 else {})})
        d["buffers"][0]["byteLength"] = len(self.bin)
        self.g.bin = bytes(self.bin)
        return len(d["accessors"]) - 1

    def moved(self, prim, pos):
        """New places for a piece's points; what its expressions add to them stays."""
        self.write(prim["p"]["attributes"]["POSITION"], pos)
        prim["pos"] = np.asarray(pos, float)

    def joint(self, name):
        bones = self.rig["humanoid_bones"]
        k = bones[name[0].upper() + name[1:]]
        k = k.get("node", k.get("index")) if isinstance(k, dict) else k
        if isinstance(k, str):
            k = next(i for i, n in enumerate(self.g.doc["nodes"]) if n.get("name") == k)
        return np.asarray(self.g.node_world_matrices()[int(k)])[:3, 3]

    def save(self):
        self.rig["face_portrait"] = self.report
        (self.path / "lumina_rig.json").write_text(json.dumps(self.rig, indent=1, sort_keys=True) + "\n")
        (self.path / self.rig["model_file"]).write_bytes(encode_glb(self.g.doc, bytes(self.bin)))


def raster(prims, box, res):
    """Front view from +Z. Returns z, prim id, uv, per pixel. box = (x0, y0, size). `uv` may carry any per-point values."""
    z = np.full((res, res), -1e9)
    pid = np.full((res, res), -1)
    uvb = np.zeros((res, res, max([2, *(np.shape(p["uv"])[1] for p in prims)])))
    x0, y0, s = box
    for k, pr in enumerate(prims):
        T = np.asarray(pr["tri"]).reshape(-1, 3)
        if not len(T):
            continue
        P = pr["pos"]
        x, y = ((P[:, 0] - x0) / s * res)[T], ((y0 + s - P[:, 1]) / s * res)[T]
        a = np.maximum(np.floor(x.min(1)).astype(int), 0)
        c = np.maximum(np.floor(y.min(1)).astype(int), 0)
        wide = np.minimum(np.ceil(x.max(1)).astype(int) + 1, res) - a
        tall = np.minimum(np.ceil(y.max(1)).astype(int) + 1, res) - c
        det = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
        live = np.nonzero((wide > 0) & (tall > 0) & (np.abs(det) >= 1e-9))[0]
        count = wide[live] * tall[live]
        # every triangle's pixels at once, in chunks that fit in memory
        chunk = (np.cumsum(count) - 1) // 2_000_000
        for n in np.unique(chunk):
            t = live[chunk == n]
            m = count[chunk == n]
            own = np.repeat(t, m)
            step = np.arange(m.sum()) - np.repeat(np.cumsum(m) - m, m)
            col, row = a[own] + step % wide[own], c[own] + step // wide[own]
            gx, gy = col + 0.5, row + 0.5
            X, Y, d = x[own], y[own], det[own]
            w0 = ((Y[:, 1] - Y[:, 2]) * (gx - X[:, 2]) + (X[:, 2] - X[:, 1]) * (gy - Y[:, 2])) / d
            w1 = ((Y[:, 2] - Y[:, 0]) * (gx - X[:, 2]) + (X[:, 0] - X[:, 2]) * (gy - Y[:, 2])) / d
            w = np.stack([w0, w1, 1 - w0 - w1], -1)
            hit = (w > -1e-6).all(-1)
            own, col, row, w = own[hit], col[hit], row[hit], w[hit]
            zz = (w * P[T[own], 2]).sum(1)
            uv = (w[..., None] * pr["uv"][T[own]]).sum(1)
            keep = zz > z[row, col]
            if pr.get("alpha") is not None:
                A = pr["alpha"]
                h, wd = A.shape
                keep &= A[np.clip((uv[:, 1] * h).astype(int), 0, h - 1), np.clip((uv[:, 0] * wd).astype(int), 0, wd - 1)] > 100
            own, col, row, zz, uv = own[keep], col[keep], row[keep], zz[keep], uv[keep]
            at = row * res + col
            order = np.lexsort((own, -zz, at))                # nearest first; the earlier triangle wins a tie
            first = order[np.r_[True, at[order][1:] != at[order][:-1]]] if len(order) else order
            z[row[first], col[first]] = zz[first]
            pid[row[first], col[first]] = k
            uvb[row[first], col[first], : uv.shape[1]] = uv[first]
    return z, pid, uvb


def shade(b, prims, box, res=RES):
    for pr in prims:
        t = b.tex(pr["mat"])
        pr["img"] = t
        pr["alpha"] = t[..., 3] if t is not None and b.mats[pr["mat"]].get("alpha_mode") != "OPAQUE" else None
    z, pid, uv = raster(prims, box, res)
    out = np.full((res, res, 3), 236, np.uint8)
    for k, pr in enumerate(prims):
        m = pid == k
        if pr["img"] is None:
            out[m] = 90
            continue
        h, w = pr["img"].shape[:2]
        q = uv[m]
        out[m] = pr["img"][
            np.clip((q[:, 1] * h).astype(int), 0, h - 1), np.clip((q[:, 0] * w).astype(int), 0, w - 1), :3
        ]
    return out


def is_iris(m):
    return "EyeIris" in m or "EyeHighlight" in m


def is_face(m):
    return "Face" in m or "Eye" in m


def is_skin(m):
    return "_Face_" in m and "SKIN" in m


def validate_portrait(m: Dict[str, Any], where: str, base: str) -> None:
    """Check the recipe's `face_portrait` and resolve its paths."""
    if "face_portrait" not in m:
        return
    p = m["face_portrait"]
    if isinstance(p, str):
        p = {"image": p}
    if not isinstance(p, dict) or not isinstance(p.get("image"), str):
        raise ManifestError("%s: face_portrait needs an `image` path" % where)
    unknown = set(p) - {"image", "landmarks", "strength", "paint", "beard", "jaw", "head", "creases", "neck"}
    if unknown:
        raise ManifestError("%s: unknown face_portrait field %r" % (where, sorted(unknown)[0]))
    p = dict({"strength": 1.0, "paint": True, "beard": False, "jaw": False, "creases": 1.0}, **p)
    if type(p["strength"]) not in (int, float) or not 0 <= p["strength"] <= 1:
        raise ManifestError("%s: face_portrait.strength must be within 0..1" % where)
    if type(p["creases"]) not in (int, float) or not 1 <= p["creases"] <= 4:
        raise ManifestError("%s: face_portrait.creases must be within 1..4" % where)
    for key in ("paint", "beard", "jaw"):
        if type(p[key]) is not bool:
            raise ManifestError("%s: face_portrait.%s must be true or false" % (where, key))
    for key in ("image", "landmarks", "head"):
        if key in p:
            path = os.path.abspath(os.path.join(base, str(p[key])))
            if not os.path.isfile(path):
                raise ManifestError("%s: missing face_portrait.%s %s" % (where, key, p[key]))
            p[key] = path
    if "neck" in p:
        n = p["neck"]
        if not isinstance(n, dict) or set(n) - {"cloth"} != {"front", "side"}:
            raise ManifestError("%s: face_portrait.neck needs `front` and `side`, two drawings of the bare neck" % where)
        if "cloth" in n and not (isinstance(n["cloth"], list) and len(n["cloth"]) == 3 and all(isinstance(c, int) and 0 <= c <= 255 for c in n["cloth"])):
            raise ManifestError("%s: face_portrait.neck.cloth is a colour, [red, green, blue] from 0 to 255: what is worn under a stiff collar" % where)
        for k in ("front", "side"):
            n[k] = os.path.abspath(os.path.join(base, str(n[k])))
            if not os.path.isfile(n[k]):
                raise ManifestError("%s: missing face_portrait.neck.%s %s" % (where, k, n[k]))
    m["face_portrait"] = p


def fit_portrait(bundle_dir: str, spec: Dict[str, Any], log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Fit the compiled bundle in place. `spec` is a validated `face_portrait` mapping."""
    if ndimage is None:
        raise ManifestError("face_portrait needs scipy (install the `forge` extra)")
    b = Bundle(bundle_dir)
    b.report = {}
    names = [p["mat"] for p in b.prims]
    missing = [
        k for k in ("_Face_", "EyeWhite", "EyeIris", "FaceBrow", "FaceEyeline") if not any(k in n for n in names)
    ]
    if missing:
        raise ManifestError("face_portrait: this head lacks the VRoid face layout (no %s material)" % missing[0])
    skin = next(p for p in b.prims if is_skin(p["mat"]))
    lo, hi = skin["pos"].min(0), skin["pos"].max(0)
    size = (hi[1] - lo[1]) * 1.45
    box = (-(size / 2), (lo[1] + hi[1]) / 2 - size * 0.47, size)
    head = shade(b, [p for p in b.prims if is_face(p["mat"]) or "Body" in p["mat"] or "HAIR" in p["mat"]], box)
    art_im = Image.open(spec["image"]).convert("RGBA")
    bg = Image.new("RGBA", art_im.size, "white")
    bg.alpha_composite(art_im)
    art = np.asarray(bg.convert("RGB"))
    images = {"head": head, "portrait": art}
    saved = json.loads(Path(spec["landmarks"]).read_text()) if spec.get("landmarks") else {}
    points = {
        k: np.array(saved[k]["points"], float) for k in images if saved.get(k, {}).get("sha256") == _digest(images[k])
    }
    # the picture of the head also shows the neck, so new clothes change it; the same face has the same landmarks
    face = hashlib.sha256(b"".join(np.round(p["pos"], 5).astype("<f4").tobytes() for p in b.prims if is_face(p["mat"]))).hexdigest()
    if "head" not in points and saved.get("head", {}).get("face") == face:
        points["head"] = np.array(saved["head"]["points"], float)
    todo = {k: v for k, v in images.items() if k not in points}
    if todo:
        if saved:
            log("[lumina] face_portrait: %s changed since the saved landmarks, detecting again" % " and ".join(todo))
        points.update(detect(todo))
    Path(bundle_dir, "face_portrait.json").write_text(
        json.dumps(
            {k: {"sha256": _digest(images[k]), "points": np.round(points[k], 3).tolist(), **({"face": face} if k == "head" else {})}
             for k in images},
            indent=1,
            sort_keys=True,
        )
        + "\n"
    )
    from .portrait import measure

    quality = measure(points["portrait"], art)
    b.report["portrait"] = {k: quality[k] for k in ("tilt_deg", "turn", "brow_covered", "problems")}
    for problem in quality["problems"]:
        log("[lumina] warning: face_portrait: %s; `lumina-compile draw-portrait` can redraw it level" % problem)
    L3, LA = (np.round(points[k], 3) for k in ("head", "portrait"))
    if spec.get("jaw"):
        L3 = on_the_jaw(L3, raster([dict(skin, uv=np.zeros((len(skin["pos"]), 2)))], box, RES)[1] >= 0)
    M = np.c_[L3[:, 0] / RES * size + box[0], box[1] + size - L3[:, 1] / RES * size]  # head, metres
    A = LA * [1, -1]
    # level the drawing by its eye line and midline, then scale / place it on the head
    eye = lambda P, s: P[slice(36, 42) if s else slice(42, 48)].mean(0)
    v = eye(A, 0) - eye(A, 1)
    r = -np.arctan2(v[1], v[0])
    R = np.array([[np.cos(r), -np.sin(r)], [np.sin(r), np.cos(r)]])
    A = A @ R.T
    mid = np.array([A[[27, 28, 29, 30, 33, 51, 57, 8], 0].mean(), (eye(A, 0)[1] + eye(A, 1)[1]) / 2])
    A = A - mid
    S = (A + A[MIRROR] * [-1, 1]) / 2  # symmetric shape
    M0 = M - [0, (eye(M, 0)[1] + eye(M, 1)[1]) / 2]
    MS = (M0 + M0[MIRROR] * [-1, 1]) / 2
    cheek = lambda P: np.linalg.norm(P[2] - P[14])
    fh = lambda P: abs(P[8, 1])
    k = 0.5 * cheek(MS) / cheek(S) + 0.5 * fh(MS) / fh(S)
    T = S * k
    eye_y = M[36:48, 1].mean()
    D = (T - MS) * spec["strength"]
    use = np.r_[0:17, 17:27, 27:36, 36:48, 48:60]
    move = 1e3 * np.linalg.norm(D[use], axis=1)
    b.report.update(mean_shift_mm=round(float(move.mean()), 2), max_shift_mm=round(float(move.max()), 2))
    src = MS + [0, eye_y]
    ring = np.array(
        [
            [np.cos(t) * (hi[0]) * 1.5, (lo[1] + hi[1]) / 2 + np.sin(t) * (hi[1] - lo[1]) * 0.85]
            for t in np.linspace(0, 2 * np.pi, 20, endpoint=False)
        ]
    )
    f = RBFInterpolator(
        np.r_[src[use], ring], np.r_[D[use], np.zeros_like(ring)], kernel="thin_plate_spline", smoothing=2e-6
    )
    zc = lo[2] + (hi[2] - lo[2]) * 0.30

    def field(P):
        q = f(P[:, :2])
        w = np.clip((P[:, 2] - (zc - 0.05)) / 0.07, 0, 1)
        w = w * w * (3 - 2 * w)  # back of the skull stays
        n = np.clip((P[:, 1] - (lo[1] - 0.035)) / 0.035, 0, 1)
        w *= n * n * (3 - 2 * n)  # neck stays
        return np.c_[q * w[:, None], np.zeros(len(P))]

    final = src
    if spec["strength"] > 0:
        apply(b, field, lambda m: is_face(m) and not is_iris(m) or "Body" in m or "HAIR" in m, lo[1] - 0.035)
        final = src + D
        ears(b, art, LA, final, log)
    if spec["strength"] == 1:  # a partial fit keeps the base's eyes
        eyes(b, art, LA, final, box, log)
    if spec.get("head"):  # the depth no front view tells
        from .head_fit import fit

        with np.load(spec["head"]) as z:
            b.report["head"] = fit(b, final, {k: z[k] for k in ("v", "f", "landmarks")}, log)
    if spec["paint"]:
        if spec.get("creases", 1) > 1:
            art = creased(art, LA, spec["creases"])
        paint(b, art, LA, final, box, log, spec.get("beard", False), spec.get("neck"))
    if spec.get("neck") or spec.get("beard"):
        for m in b.rig["materials"]:                              # the warm edge of living skin is one flat colour: across a painted beard or neck it is a bald stripe
            if m.get("profile") in ("skin", "face"):
                m["terminator_scale"] = 0.0
    b.save()
    log("[lumina] face_portrait: mean shift %(mean_shift_mm).1f mm, largest %(max_shift_mm).1f mm" % b.report)
    return b.report


def creased(art, LA, gain):
    """The furrows and hollows drawn on bare skin, `gain` times as dark: thin lines lose most of their weight on the way through a texture seen from two metres."""
    from .portrait import skin_tone

    a = art.astype(float)
    wide = np.linalg.norm(LA[2] - LA[14])
    k = max(int(wide * 0.035) | 1, 5)
    calm = np.stack([ndimage.median_filter(a[..., c], k) for c in range(3)], -1)
    line = ndimage.gaussian_filter((calm - a).mean(-1), wide * 0.0012).clip(0, None)
    bare = np.abs(calm - skin_tone(LA, art)).mean(-1) < 22
    out = np.zeros(bare.shape, bool)
    for ring, grow in ((LA[36:42], 1.25), (LA[42:48], 1.25), (LA[48:60], 1.15), (LA[17:22], 1.1), (LA[22:27], 1.1)):  # eyes, lips and brows have lines of their own
        c = ring.mean(0)
        out |= hull_mask(bare.shape, np.r_[c + (ring - c) * grow, c + (ring - c) * grow + [0, wide * 0.012]]) > 0
    w = ndimage.gaussian_filter((bare & ~out).astype(float), wide * 0.004)
    dark = np.clip(line * (gain - 1) * (line > 2), 0, 70) * w
    return np.clip(a - dark[..., None] * np.array([0.75, 1.0, 1.1]), 0, 255).round().astype(np.uint8)


def on_the_jaw(L, face):
    """The jaw's landmarks moved out onto the outline of the face itself. A detector rounds a narrow base chin off; fitted by that, a square drawn jaw keeps the base's point below it."""
    L, mouth = L.copy(), L[48:60].mean(0)
    for i in range(4, 13):
        way = (L[i] - mouth) / np.linalg.norm(L[i] - mouth)
        r = np.arange(0, 1.4 * np.linalg.norm(L[i] - mouth))
        x, y = (np.clip(np.round(mouth[k] + way[k] * r).astype(int), 0, face.shape[1 - k] - 1) for k in (0, 1))
        on = np.nonzero(face[y, x])[0]
        if len(on):
            L[i] = mouth + way * r[on[-1]]
    return L


def ear_reach(art, LA):
    """How far the drawn ears stand out: half the width between them over half the width between the cheeks.
    None when hair or a hood covers one of them."""
    tone = np.median([art[int(p[1]), int(p[0])] for p in ((LA[31] + LA[3]) / 2, (LA[35] + LA[13]) / 2)], 0).astype(float)
    ch = art.astype(float) / (art.sum(-1, keepdims=True) + 1.0)
    skin = (np.abs(ch - tone / (tone.sum() + 1)).max(-1) < 0.06) & (art.sum(-1) > tone.sum() * 0.35)
    skin = ndimage.binary_closing(skin, iterations=max(2, int(np.linalg.norm(LA[2] - LA[14]) * 0.02)))
    face = np.linalg.norm(LA[2] - LA[14]) / 2
    mid = (LA[2, 0] + LA[14, 0]) / 2
    top, low = int(LA[36:48, 1].mean()), int(LA[33, 1])       # between the eyes and the nose
    out = []
    for sign, edge in ((-1, LA[1, 0]), (1, LA[15, 0])):
        far = []
        for y in range(top, low, 2):
            row = skin[y]
            x, last, gap = int(edge) - sign * 4, None, 0
            while 0 <= x < len(row) and gap < face * 0.10:    # drawn lines may cross the ear
                if row[x]:
                    last, gap = x, 0
                else:
                    gap += 1
                x += sign
            if last is not None:
                far.append(abs(last - mid) / face)
        out.append(np.percentile(far, 85) if len(far) > 4 else 0)
    return float(np.mean(out)) if min(out) > 1.10 and max(out) < 1.8 and abs(out[0] - out[1]) < 0.25 else None


def ears(b, art, LA, final, log):
    """Ears that stand out as far as the drawn ones. They move straight towards the head, root still."""
    want = ear_reach(art, LA)
    if want is None:
        return
    skin = next(p for p in b.prims if is_skin(p["mat"]))["pos"]
    mid, cheek = (final[2, 0] + final[14, 0]) / 2, np.abs(final[14, 0] - final[2, 0]) / 2
    eye, nose = final[36:48, 1].mean(), final[33, 1]
    tall = eye - nose
    band = (skin[:, 1] < eye + tall) & (skin[:, 1] > nose - 0.5 * tall)
    skull = skin[(skin[:, 1] > eye + 1.6 * tall) & (skin[:, 1] < eye + 3 * tall)]
    if not band.any() or not len(skull):
        return
    root = min(np.abs(skull[:, 0] - mid).max(), cheek * 1.12) * 0.97
    now = np.abs(skin[band, 0] - mid).max()
    if now - root < 0.004:
        return
    k = float(np.clip((want * cheek - root) / (now - root), 0.4, 1.3))

    def field(P):
        out = np.zeros_like(P)
        x = P[:, 0] - mid
        ear = np.clip((eye + 2.2 * tall - P[:, 1]) / tall, 0, 1) * np.clip((P[:, 1] - nose + 1.4 * tall) / tall, 0, 1)
        out[:, 0] = np.sign(x) * np.clip(np.abs(x) - root, 0, None) * (k - 1) * ear
        return out

    apply(b, field, is_skin, -1e9)
    b.report["ear_scale"] = round(k, 3)
    log("[lumina] face_portrait: ears stand out %.2f of the cheeks in the drawing, %.2f on the head: scaled %.2f" % (want, now / cheek, k))


def apply(b, field, which, floor):
    for pr in b.prims:
        if not which(pr["mat"]):
            continue
        P = pr["pos"]
        near = P[:, 1] > floor
        if not near.any():
            continue
        N = P.copy()
        N[near] += field(P[near])
        for t in pr["p"].get("targets", []):
            d = b.g.read_accessor(t["POSITION"]).astype(float)
            q = P + d
            q2 = q.copy()
            q2[near] += field(q[near])
            b.write(t["POSITION"], q2 - N)
        b.write(pr["p"]["attributes"]["POSITION"], N)
        pr["pos"] = N
    b.g.bin = bytes(b.bin)


def hull_mask(shape, pts):
    from scipy.spatial import ConvexHull

    return poly_mask(shape, pts[ConvexHull(pts).vertices], 0)


def to_view(b, art, LA, final, box):
    x0, y0, s = box
    F = np.c_[(final[:, 0] - x0) / s * RES, (y0 + s - final[:, 1]) / s * RES]
    warp = RBFInterpolator(F[:60], LA[:60], kernel="thin_plate_spline", smoothing=1.0)
    yy, xx = np.mgrid[0:RES, 0:RES]
    pts = np.c_[xx.ravel(), yy.ravel()].astype(float)
    q = np.concatenate([warp(c) for c in np.array_split(pts, 6)])
    return (
        F,
        q,
        np.stack(
            [
                ndimage.map_coordinates(art[..., c].astype(float), [q[:, 1], q[:, 0]], order=1, mode="nearest").reshape(
                    RES, RES
                )
                for c in range(3)
            ],
            -1,
        ),
    )


def read_eyes(raw, F, tone):
    """The drawn eye opening and iris on each side, as masks in the head's front view."""
    # only when strength of colour does not find both: the wider rule also takes in some lid and shadow
    # nor when what it finds is a speck, or lies up under the brow: a dark crease in a tanned lid is stronger in colour than a pale blue eye
    def whole(E, strict):
        if None in E:
            return False
        wide = []
        for x, e in zip(E, (slice(36, 42), slice(42, 48))):
            (y, u), lids = np.nonzero(x["iris"]), F[e]
            wide.append(np.ptp(u))
            if np.ptp(u) <= 0.22 * np.ptp(lids[:, 0]) or abs(y.mean() - lids[:, 1].mean()) > 0.45 * np.ptp(lids[:, 1]):
                return False
            if strict and len(u) < 0.6 * (np.ptp(u) + 1) * (np.ptp(y) + 1):      # a disc cut off by a lid fills 0.7 to 0.9 of its box, a wedge between two glints half
                return False
        return max(wide) < (1.35 if strict else 1.7) * min(wide)                    # a pair

    rules = (
        lambda: _find_eyes(raw, F, tone, False),
        lambda: _find_eyes(raw, F, tone, True),
        lambda: _find_eyes(raw, F, tone, True, True),                               # a pale grey eye has no colour to go by: it is what stands between the whites
        lambda: _find_eyes(raw, F, tone, True, True, max(0.14, 0.45 * (tone.max() - tone.min()) / tone.max())),      # brown irises in cream whites on a tanned face: pale is what is pale beside this skin
    )
    tried = []
    for strict in (True, False):
        for k, rule in enumerate(rules):
            if len(tried) <= k:
                tried.append(rule())
            if whole(tried[k], strict):
                return tried[k]
    return tried[1] if None in tried[0] else tried[0]


def _find_eyes(raw, F, tone, by_hue, by_white=False, pale_to=0.14):
    yy, xx = np.mgrid[0:RES, 0:RES]
    sm = raw.sum(-1)
    ch = raw / (sm[..., None] + 1)
    tc = tone / (tone.sum() + 1)
    sat = (raw.max(-1) - raw.min(-1)) / (raw.max(-1) + 1)
    tsat = (tone.max() - tone.min()) / tone.max()
    out = []
    for e in (slice(36, 42), slice(42, 48)):
        c = F[e].mean(0)
        hw = np.ptp(F[e][:, 0]) * 0.62
        hh = max(np.ptp(F[e][:, 1]) * 0.95, hw * 0.42)
        zone = ((xx - c[0]) / hw) ** 2 + ((yy - c[1]) / hh) ** 2 < 1
        colour = zone & (sat > max(0.55, tsat + 0.22)) & (raw.max(-1) > 95) & (np.abs(ch - tc).max(-1) > 0.07)
        if by_hue:
            # Red and gold stand out from skin by strength. Green, blue and violet may be no stronger than a tanned
            # skin, but lie in another direction from grey than it does; the white of the eye lies in none.
            d, s = ch - 1 / 3, tc - 1 / 3
            s = s / (np.linalg.norm(s) + 1e-6)
            along = d @ s
            aside = np.linalg.norm(d - along[..., None] * s, axis=-1)
            colour |= zone & (sat > 0.20) & (raw.max(-1) > 60) & ((aside > 0.045) | (along < -0.03))
        if by_white:
            pale = ndimage.binary_opening(zone & (sat < pale_to) & (raw.min(-1) > (190 if pale_to <= 0.14 else 165)))
            lab, n = ndimage.label(pale)
            size = np.bincount(lab.ravel(), minlength=n + 1)
            pale &= size[lab] > max(12, 0.004 * hw * hh)      # not the glint
            ys, xs = np.nonzero(pale)
            if len(xs) < 20 or not (xs < c[0]).any() or not (xs > c[0]).any():
                out.append(None)
                continue
            colour = ndimage.binary_opening(hull_mask(sm.shape, np.c_[xs, ys].astype(float)) & ~pale, iterations=2)
        lab, n = ndimage.label(ndimage.binary_closing(colour, iterations=1 if by_white else 3))
        if not n:
            out.append(None)
            continue
        k = 1 + int(np.argmax(ndimage.sum(np.ones_like(sm), lab, range(1, n + 1))))
        ys, xs = np.nonzero(lab == k)
        # Specks and collinear highlights have no area. Retry using hue.
        if len(xs) < 3 or np.linalg.matrix_rank(np.c_[xs - xs[0], ys - ys[0]]) < 2:
            out.append(None)
            continue
        iris = hull_mask(sm.shape, np.c_[xs, ys].astype(float))
        white = zone & (sat < tsat * 0.62) & (sm > tone.sum() * 0.85) & ~iris
        lab, n = ndimage.label(white | ndimage.binary_dilation(iris, iterations=5))
        w = (lab == lab[iris][0]) & white
        ys, xs = np.nonzero(w | iris)
        out.append(dict(iris=iris, white=w, open=hull_mask(sm.shape, np.c_[xs, ys].astype(float))))
    return out


def span(m, fr):
    xs = np.nonzero(m.any(0))[0]
    if not len(xs):
        raise ManifestError(
            "face_portrait: an eye closed up during the fit; the landmarks do not match this head "
            "or portrait (check face_portrait.json, or try a level front view)"
        )
    a, b = xs[0], xs[-1]
    r = []
    for f in fr:
        x = int(round(a + (b - a) * f))
        col = np.nonzero(m[:, max(x - 1, 0) : x + 2].any(1))[0]
        if not len(col):
            col = np.array([np.nonzero(m)[0].mean()])
        r += [(x, col[0]), (x, col[-1])]
    return np.array(r, float)


def eyes(b, art, LA, final, box, log):
    """Match the eye opening to the drawn one, then size and place the iris on it."""
    x0, y0, s = box
    px = s / RES
    W = lambda q: np.c_[q[:, 0] * px + x0, y0 + s - q[:, 1] * px]
    tone = np.median(
        [art[int(p[1]), int(p[0])] for p in ((LA[31] + LA[3]) / 2, (LA[35] + LA[13]) / 2, (LA[33] + LA[51]) / 2)], 0
    ).astype(float)
    F, _, raw = to_view(b, art, LA, final, box)
    E = read_eyes(raw, F, tone)
    b.eyes = E
    if None in E:
        log("[lumina] face_portrait: the drawn irises could not be read; the base's eyes stay")
        b.report["eyes"] = "base"
        return
    fr = np.linspace(0.04, 0.96, 9)
    flip = lambda q: q * [-1, 1]
    for step in range(3):  # closed loop: the lid edge is measured, not assumed
        for p in b.prims:
            p["alpha"] = None
        prims = [p for p in b.prims if is_skin(p["mat"]) or "EyeWhite" in p["mat"]]
        _, pid, _ = raster(prims, box, RES)
        wi = [k for k, p in enumerate(prims) if "EyeWhite" in p["mat"]]
        op = np.isin(pid, wi)
        half = np.arange(RES) < RES / 2
        side = [op & half, op & ~half]
        cur = [W(span(m, fr)) for m in side]
        want = [W(span(e["open"], fr)) for e in E]
        # both sides agree on one symmetric shape
        idx = np.arange(18).reshape(9, 2)[::-1].ravel()
        w0 = (want[0] + flip(want[1][idx])) / 2
        c0 = (cur[0] + flip(cur[1][idx])) / 2
        d = w0 - c0
        b.report["eye_opening_error_mm"] = round(float(1e3 * np.linalg.norm(d, axis=1).mean()), 3)
        src = np.r_[c0, flip(c0)]
        dd = np.r_[d, flip(d)]
        ctr = c0.mean(0)
        r = np.ptp(c0[:, 0])
        th = np.linspace(0, 2 * np.pi, 16, endpoint=False)
        ring = ctr + np.c_[np.cos(th) * r * 0.85, np.sin(th) * r * 0.62]
        ring = np.r_[ring, flip(ring)]
        f = RBFInterpolator(
            np.r_[src, ring], np.r_[dd, np.zeros_like(ring)], kernel="thin_plate_spline", smoothing=1e-7
        )

        def field(P):
            q = f(P[:, :2])
            best = np.minimum(
                np.linalg.norm((P[:, :2] - ctr) / [r * 0.85, r * 0.62], axis=1),
                np.linalg.norm((P[:, :2] - flip(ctr)) / [r * 0.85, r * 0.62], axis=1),
            )
            w = np.clip((1.05 - best) / 0.25, 0, 1)
            return np.c_[q * w[:, None], np.zeros(len(P))]

        apply(b, field, lambda m: is_face(m) and not is_iris(m) and "Mouth" not in m and "Brow" not in m, box[1])
    # iris: an ellipse as wide as the drawn one, standing on its drawn lower edge
    white = next(p for p in b.prims if "EyeWhite" in p["mat"])
    from scipy.interpolate import NearestNDInterpolator, LinearNDInterpolator

    from .head_fit import above

    m = [W(np.c_[np.nonzero(e["iris"])[1], np.nonzero(e["iris"])[0]].astype(float)) for e in E]
    wid = np.mean([np.ptp(q[:, 0]) for q in m])
    low = np.mean([q[:, 1].min() for q in m])
    vis = np.mean([np.ptp(q[:, 1]) for q in m])
    cx = np.mean([-(m[0][:, 0].min() + m[0][:, 0].max()) / 2, (m[1][:, 0].min() + m[1][:, 0].max()) / 2])
    rx = wid * 0.51
    ry = max(rx * 1.08, vis * 0.5)
    cy = low + ry
    b.report.update(eyes="drawn", iris_width_mm=round(2e3 * float(rx), 2))
    for pr in b.prims:
        if not is_iris(pr["mat"]):
            continue
        P = pr["pos"].copy()
        for sgn in (-1, 1):
            v = np.sign(P[:, 0]) == sgn
            q = P[v]
            lo, hi = q[:, :2].min(0), q[:, :2].max(0)
            mid = (lo + hi) / 2
            wv = white["pos"][np.sign(white["pos"][:, 0]) == sgn]
            Z = LinearNDInterpolator(wv[:, :2], wv[:, 2])
            Zn = NearestNDInterpolator(wv[:, :2], wv[:, 2])
            n = (q[:, :2] - mid) / ((hi - lo) / 2)
            q[:, :2] = np.array([sgn * cx, cy]) + n * [rx * 1.12, ry * 1.12]
            z = Z(q[:, :2])
            known = ~np.isnan(z)
            c = q[:, :2] - [sgn * cx, cy]
            if known.sum() >= 12:  # one smooth bowl: with every bend of the white in it, an iris seen from the side looks crumpled
                u = c / rx
                T = np.c_[np.ones(len(c)), u, u ** 2, u[:, 0] * u[:, 1]]
                z = T @ np.linalg.lstsq(T[known], z[known], rcond=None)[0]
            else:
                z = np.where(known, z, Zn(q[:, :2]))
            q[:, 2] = z + (0.0004 if "Iris" in pr["mat"] else 0.0009)
            P[v] = q
            on = v[pr["tri"]].all(1)
            seat = np.cumsum(v) - 1  # the white is coarser than the iris: seen from the side its flats came through
            P[v] += above(q, seat[pr["tri"][on]], white, 0.0004 if "Iris" in pr["mat"] else 0.0009).max() * np.array([0, 0, 1])
        b.write(pr["p"]["attributes"]["POSITION"], P)
        pr["pos"] = P
    b.ell = (cx, cy, rx, ry)
    b.g.bin = bytes(b.bin)


def paint_eyes(b, raw, box):
    if getattr(b, "ell", None) is None:
        return
    cx, cy, rx, ry = b.ell
    x0, y0, s = box
    E = b.eyes
    whites = np.concatenate([raw[e["white"]] for e in E])
    wt = np.percentile(whites, 60, axis=0) if len(whites) > 40 else np.array([236, 228, 224.0])
    for pr in b.prims:
        m = pr["mat"]
        if "EyeHighlight" in m:
            save(b, m, np.zeros((64, 64, 4), np.uint8) + np.array([255, 255, 255, 0], np.uint8), "portrait_glint")
            continue
        if "EyeWhite" in m:
            t = b.tex(m).copy().astype(float)
            v = t[..., :3].mean(-1, keepdims=True)
            hi = np.percentile(v[t[..., 3] > 200], 90)
            t[..., :3] = np.clip(wt * np.clip(v / max(hi, 1), 0.55, 1.0), 0, 255)
            save(b, m, t.astype(np.uint8), "portrait_white")
            continue
        if "EyeIris" not in m:
            continue
        n = 1024
        P = pr["pos"]
        _, pid, xy = raster(
            [dict(pos=np.c_[pr["uv"][:, 0], 1 - pr["uv"][:, 1], P[:, 2]], tri=pr["tri"], uv=P[:, :2])], (0, 0, 1), n
        )
        on = pid >= 0
        q = xy[on]
        sgn = np.sign(q[:, 0])
        out = np.zeros((n, n, 4))
        e = np.hypot((q[:, 0] - sgn * cx) / rx, (q[:, 1] - cy) / ry)
        X = (q[:, 0] - x0) / s * RES
        Y = (y0 + s - q[:, 1]) / s * RES
        col = np.zeros((len(q), 3))
        for k, sg in enumerate((-1, 1)):
            M = ndimage.binary_erosion(E[k]["iris"], iterations=2)
            I = sgn == sg
            # beyond what the drawing shows (under the lid) carry the nearest drawn iris colour on
            _, ind = ndimage.distance_transform_edt(~M, return_indices=True)
            yi = np.clip(Y[I].astype(int), 0, RES - 1)
            xi = np.clip(X[I].astype(int), 0, RES - 1)
            r, c = ind[0][yi, xi], ind[1][yi, xi]
            inside = M[yi, xi]
            samp = np.stack(
                [
                    ndimage.map_coordinates(
                        raw[..., ch], [np.where(inside, Y[I], r), np.where(inside, X[I], c)], order=1
                    )
                    for ch in range(3)
                ],
                -1,
            )
            col[I] = samp
        rim = np.clip((e - 0.90) / 0.10, 0, 1)[:, None]
        col = col * (1 - 0.75 * rim)
        out[..., :3][on] = col
        out[..., 3][on] = np.where(e < 1, 255, 0)
        bgc = np.median(col[e < 0.9], 0)
        out[..., :3][out[..., 3] == 0] = bgc * 0.3
        save(b, m, np.clip(out, 0, 255).astype(np.uint8), "portrait_iris")
        b.mats[m]["alpha_mode"] = "MASK"


def poly_mask(shape, pts, grow):
    from PIL import ImageDraw

    m = Image.new("L", (shape[1], shape[0]))
    ImageDraw.Draw(m).polygon([tuple(p) for p in pts], fill=255)
    m = np.asarray(m) > 0
    return ndimage.binary_dilation(m, iterations=grow) if grow > 0 else m  # scipy: 0 = until stable


def inpaint(img, bad):
    """Fill bad pixels by diffusing the good ones inward."""
    w = (~bad).astype(float)
    acc = img * w[..., None]
    out = img.astype(float).copy()
    done = ~bad
    for s in (2, 4, 8, 16, 32, 64, 128):
        ww = ndimage.gaussian_filter(w, s)
        aa = np.stack([ndimage.gaussian_filter(acc[..., c], s) for c in range(3)], -1)
        m = ~done & (ww > 0.02)
        out[m] = aa[m] / ww[m][:, None]
        done |= m
    return out


def paint(b, art, LA, final, box, log, beard=False, neck=None):
    x0, y0, s = box
    F, q, _ = to_view(b, art, LA, final, box)

    def sample(im):
        return np.stack(
            [
                ndimage.map_coordinates(im[..., c].astype(float), [q[:, 1], q[:, 0]], order=1, mode="nearest").reshape(
                    RES, RES
                )
                for c in range(3)
            ],
            -1,
        )

    face_w = np.linalg.norm(LA[2] - LA[14])
    raw = sample(art)
    # skin plate: remove eyes, brows, hair and background from the drawing first
    cheeks = np.r_[
        [
            art[int(p[1]), int(p[0])]
            for p in ((LA[31] * 0.5 + LA[3] * 0.5), (LA[35] * 0.5 + LA[13] * 0.5), LA[33] * 0.5 + LA[51] * 0.5)
        ]
    ]
    tone = np.median(cheeks, 0).astype(float)
    g = max(2, int(face_w * 0.035))
    bad = np.zeros(art.shape[:2], bool)
    for e in (slice(36, 42), slice(42, 48)):
        c = LA[e].mean(0)
        bad |= poly_mask(art.shape, c + (LA[e] - c) * 1.25, g * 2)
    for br in (slice(17, 22), slice(22, 27)):
        up = LA[br]
        bad |= poly_mask(art.shape, np.r_[up - [0, g * 1.2], up[::-1] + [0, g * 1.8]], g)
    np.abs(art.astype(float) - tone).max(-1)
    chroma = art.astype(float) / (art.sum(-1, keepdims=True) + 1)
    ct = tone / (tone.sum() + 1)
    notskin = (np.abs(chroma - ct).max(-1) > 0.06) | (art.astype(float).sum(-1) < tone.sum() * 0.42)
    np.arange(art.shape[0])[:, None]
    inner = poly_mask(art.shape, np.r_[LA[[48, 50, 52, 54, 56, 58]],], g) | poly_mask(
        art.shape, LA[[27, 31, 33, 35]], g
    )
    # small marks inside the face (freckles, moles, scars, creases) are the character's: keep them
    brows = np.zeros_like(bad)                                # a scar that runs into a brow is still a scar above it
    for br in (slice(17, 22), slice(22, 27)):
        brows |= poly_mask(art.shape, np.r_[LA[br] - [0, g * 0.4], LA[br][::-1] + [0, g * 1.8]], int(g * 0.6))
    lab, n = ndimage.label(notskin & ~brows)
    area = np.bincount(lab.ravel())
    small = area < (face_w * 0.06) ** 2
    small[0] = False
    tall = np.array([0] + [o[0].stop - o[0].start for o in ndimage.find_objects(lab)])
    near = np.unique(lab[ndimage.binary_dilation(brows, iterations=2)])
    small[near[tall[near] < g * 1.5]] = False                 # hairs of the brow that stick out of it
    scar = small[lab] & poly_mask(art.shape, np.r_[LA[17:27], LA[26:16:-1] - [0, g * 8]], 0) & np.isin(lab, near)
    face = poly_mask(art.shape, np.r_[LA[0:17], LA[26:16:-1]], 0)
    notskin &= ~(small[lab] & face)
    from .keepsakes import marks, skin_of                      # and so is a broad scar or war paint, however large
    broad, found = marks(art, LA, skin_of(art, LA))
    if found:
        notskin &= ~ndimage.binary_dilation(broad, iterations=max(1, int(face_w * 0.008)))
        b.report["marks"] = found
        log("[lumina] face_portrait: %d marks on the skin kept" % len(found))
    if beard:                                                 # hair on the skin of the jaw is the face's own; hair that hangs over a face is not, so the recipe says which it is
        low = poly_mask(art.shape, np.r_[LA[2:15], LA[[33]]], 0)
        notskin &= ~ndimage.binary_erosion(low, iterations=max(2, g // 3))      # no more than the drawn outline: the beard goes right to the edge
        inner = inner & ~low
    bad |= ndimage.binary_dilation(notskin & ~inner, iterations=max(2, g // 2))
    scar = ndimage.binary_dilation(scar, iterations=2)        # filled in under it as well, and laid back on: its dark edge would run into the filling
    clean = inpaint(art.astype(float), bad | scar)
    clean[scar] = art[scar]
    if beard:
        clean = past_the_edge(clean, poly_mask(art.shape, LA[1:16], 0), LA, max(2, g // 3))
    plate = sample(clean)
    prims = [p for p in b.prims if is_skin(p["mat"])]
    for p in b.prims:
        p["alpha"] = None
    skin = prims[0]
    T = b.tex(skin["mat"]).copy()
    h, w = T.shape[:2]
    old_tone = np.median(T[..., :3][T[..., 3] > 200], 0)
    # uv -> front view, by rasterising the skin in its own atlas
    N = np.zeros_like(skin["pos"])
    tr = skin["tri"]
    P = skin["pos"]
    fn = np.cross(P[tr[:, 1]] - P[tr[:, 0]], P[tr[:, 2]] - P[tr[:, 0]])
    for c in range(3):
        np.add.at(N, tr[:, c], fn)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
    flat = dict(
        pos=np.c_[skin["uv"][:, 0], 1 - skin["uv"][:, 1], P[:, 2]],
        tri=tr,
        uv=np.c_[(P[:, 0] - x0) / s * RES, (y0 + s - P[:, 1]) / s * RES],
    )
    _, pid, xy = raster([flat], (0, 0, 1), w)
    fl2 = dict(flat, uv=np.c_[N[:, 2], np.zeros(len(P))])
    _, _, nz = raster([fl2], (0, 0, 1), w)
    m = pid >= 0
    col = np.zeros((h, w, 3))
    for c in range(3):
        col[..., c][m] = ndimage.map_coordinates(plate[..., c], [xy[m][:, 1], xy[m][:, 0]], order=1, mode="nearest")
    k = np.clip((nz[..., 0] - 0.25) / 0.35, 0, 1)
    # ears keep the base's own drawing: the portrait's ear never lands on this one
    side = np.abs(xy[..., 0] - RES / 2) / (np.abs(F[[1, 15], 0] - RES / 2).mean() + 1e-6)
    k = k * np.clip((1.06 - side) / 0.08, 0, 1)
    k = (k * k * (3 - 2 * k))[..., None]
    base = np.clip(T[..., :3].astype(float) * (tone / np.maximum(old_tone, 1)), 0, 255)
    if beard:
        depth = raster([dict(flat, uv=np.c_[P[:, 2], np.zeros(len(P))])], (0, 0, 1), w)[2][..., 0]
        unit = s / RES                                        # metres to a pixel of the view
        at = np.dstack([xy * unit, -depth])
        base = under_the_jaw(base, plate, at, nz[..., 0], m, F * unit, unit)
        base = up_to_the_hair(base, plate, at, m, F * unit, unit)
        torso = next((p for p in b.prims if "Body" in p["mat"] and "SKIN" in p["mat"]), None)
        if torso is not None:
            Q = torso["pos"]
            tri = torso["tri"][(np.abs(Q - [0, final[8, 1], P[:, 2].mean()]).max(1) < 0.14)[torso["tri"]].all(1)]
            if len(tri):
                skin_below = spread(Q, tri)
                base = beard_edge(base, at, m, np.c_[skin_below[:, 0] - x0, y0 + s - skin_below[:, 1], -skin_below[:, 2]], F * unit)
    new = base * (1 - k) + col * k
    fill = ~m
    new = np.where(fill[..., None], tone, new)
    T[..., :3] = np.clip(new, 0, 255).astype(np.uint8)
    T[..., 3] = 255
    save(b, skin["mat"], T, "portrait_skin")
    body = next((p["mat"] for p in b.prims if "Body" in p["mat"] and "SKIN" in p["mat"]), None)
    if body:
        t = b.tex(body).copy()
        o = np.median(t[..., :3][t[..., 3] > 200], 0)
        t[..., :3] = np.clip(t[..., :3] * (tone / np.maximum(o, 1)), 0, 255).astype(np.uint8)
        if neck:
            from .neck_paint import lay, tucked

            f, d = (np.asarray(Image.open(neck[k]).convert("RGB")) for k in ("front", "side"))
            t = lay(t, next(p for p in b.prims if p["mat"] == body), final, tone, f, d, detect({"neck": f})["neck"])
        if beard:
            t = shade_the_neck(t, next(p for p in b.prims if p["mat"] == body), skin, final, 0.007 if neck else 0.030)
        if neck and "cloth" in neck:
            worn = [p["pos"] for p in b.prims if "garment" in p["mat"]]
            if worn:
                t = tucked(t, next(p for p in b.prims if p["mat"] == body), np.concatenate(worn), neck["cloth"], final[8, 1])
                b.mats[body]["ink_color"] = [round(float(c), 5) for c in lin(neck["cloth"]) * 0.4] + [1.0]      # its outline is seen from inside where the neck ends
        save(b, body, t, "portrait_body")
    paint_eyes(b, raw, box)
    lines(b, raw, final, F, tone, box, notskin, LA)


def tiled(d, band):
    """A strip `band` wide laid on again and again: two depths into it for every distance d, and how much of the first. Laid on forwards, not mirrored:
    hair that meets its own mirror image makes a herringbone."""
    u, v = np.mod(d / band, 1), np.mod(d / band + 0.5, 1)
    return (1 - u) * band, (1 - v) * band, 1 - np.abs(2 * u - 1)


def past_the_edge(img, inside, LA, trim):
    """The drawn beard carried on past the drawn jaw: the head's own chin may reach a little further than the drawing's, and there the drawing shows the neck."""
    inside = ndimage.binary_erosion(inside, iterations=trim)
    d, near = ndimage.distance_transform_edt(~inside, return_indices=True)
    yy, xx = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    face = np.linalg.norm(LA[2] - LA[14])
    zone = ~inside & (d < 0.30 * face) & (yy > LA[[2, 14], 1].mean())
    n = np.stack([near[0] - yy, near[1] - xx], -1).astype(float)[zone]
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9
    p, a, b, w = np.stack([near[0], near[1]], -1)[zone], *(x[zone] for x in tiled(d, 0.10 * face))
    out = img.copy()
    for c in range(3):
        one, two = (ndimage.map_coordinates(img[..., c], (p + n * k[:, None]).T, order=1, mode="nearest") for k in (a, b))
        out[..., c][zone] = one * w + two * (1 - w)
    return out


def under_the_jaw(base, plate, at, nz, on, F, unit, short=0.05, bare=0.07):
    """A drawn beard carried on round the jaw and under the chin, where a picture from the front shows nothing: the last of it before the edge is laid on
    again beyond the edge, then strokes in its colours as far as the jaw goes. Without this it ends in a line along the jaw, like a strap; thinned out before the
    jaw ends it leaves a bare strip that reads as neck.
    `at` is where each texel lies (across, down, back) and `F` the landmarks, in metres of the view."""
    mouth = F[48:60].mean(0)
    ang = np.arctan2(at[..., 0] - mouth[0], at[..., 1] - mouth[1])               # 0 straight down, a quarter turn at the corners of the jaw
    edge = on & (nz > 0.22) & (nz < 0.42) & (np.abs(ang) < 2.0) & (at[..., 1] > F[36:48, 1].mean())
    if edge.sum() < 50:
        return base
    bins = np.linspace(-2.0, 2.0, 81)
    k = np.digitize(ang[edge], bins)
    have = [i for i in range(1, 81) if (k == i).sum() >= 3]
    mid = (bins[np.array(have) - 1] + bins[np.array(have)]) / 2
    line = np.array([np.median(at[edge][k == i], 0) for i in have])
    line = ndimage.gaussian_filter1d(line, 1.5, axis=0, mode="nearest")
    c = np.stack([np.interp(ang, mid, line[:, j]) for j in range(3)], -1)
    d = np.linalg.norm(at - c, axis=-1)                       # how far beyond the edge
    inward = mouth - c[..., :2]
    size = np.linalg.norm(inward, axis=-1, keepdims=True)
    one, two, part = tiled(d, 0.013)                          # the last centimetre: it has nothing but beard in it
    hair = 0
    for back, w in ((one, part), (two, 1 - part)):
        q = (c[..., :2] + inward / np.maximum(size, 1e-6) * back[..., None]) / unit
        hair = hair + w[..., None] * np.stack([ndimage.map_coordinates(plate[..., j], [q[..., 1], q[..., 0]], order=1, mode="nearest") for j in range(3)], -1)
    far = np.clip((d - 0.004) / 0.006, 0, 1)[..., None]
    corner = F[4] + (F[48:60].mean(0) - F[4]) * 0.16
    hair = hair * (1 - far) + strokes(at, colours(plate, corner / unit, unit)) * far
    f = np.clip((bare - d) / (bare - short), 0, 1) * np.clip((1.9 - np.abs(ang)) / 0.3, 0, 1) * on
    f = (f * f * (3 - 2 * f))[..., None]
    return base * (1 - f) + hair * f


def colours(plate, c, unit):
    """The darker and the lighter quarter of a drawn beard around the pixel `c`."""
    n = max(int(0.004 / unit), 3)
    seen = plate[int(c[1]) - n:int(c[1]) + n + 1, int(c[0]) - n:int(c[0]) + n + 1].reshape(-1, 3).astype(float)
    order = np.argsort(seen.sum(1))
    return seen[order[:len(seen) // 4]].mean(0), seen[order[-(len(seen) // 4):]].mean(0)


def strokes(at, tones):
    """Short strokes in a beard's own colours, leaning back. A patch of the drawing laid again and again makes a carpet of it."""
    one = ndimage.gaussian_filter(np.random.default_rng(7).normal(size=(1000, 1000)), (9, 1.6), mode="wrap")
    one = np.clip(0.5 + 0.32 * one / one.std(), 0, 1)
    q = np.stack([(at[..., 2] + 0.45 * at[..., 1]) / 0.0001, at[..., 1] / 0.0001]) % 1000        # tenths of a millimetre
    return tones[0] + (tones[1] - tones[0]) * ndimage.map_coordinates(one, [q[1], q[0]], order=1, mode="grid-wrap")[..., None]


def up_to_the_hair(base, plate, at, on, F, unit, wide=0.024):
    """A beard joined to the hair in front of the ear, and filled in below the ear back to where the jaw ends. From the front all of that is seen on edge, so the drawing's few pixels of it are lost."""
    face, eye, nose = np.linalg.norm(F[2] - F[14]), F[36:48, 1].mean(), F[33, 1]
    mid = F[27:31, 0].mean()
    soft = lambda t: np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))
    for sgn, corner in ((-1, F[4]), (1, F[12])):
        side = on & (np.sign(at[..., 0] - mid) == sgn)
        out = np.abs(at[..., 0] - mid)
        ear = side & (out > 0.53 * face) & (at[..., 1] > eye) & (at[..., 1] < nose)
        if ear.sum() < 20:
            continue
        front = np.percentile(at[..., 2][ear], 1)                # how far back the ear begins
        ahead = front - at[..., 2]
        down = (at[..., 1] - eye) / (corner[1] - eye)            # 0 beside the eye, 1 at the corner of the jaw
        broad = wide * (1 + 0.9 * np.clip(down, 0, 1) ** 2)      # it widens into the beard
        lobe = np.percentile(at[..., 1][side & (out > 0.53 * face)], 99) if (side & (out > 0.53 * face)).any() else nose
        below = soft((at[..., 1] - lobe) / 0.004)
        back = np.maximum(soft((ahead - 0.003) / 0.003) * np.maximum(soft((0.52 * face - out) / 0.003), below), below)      # not on the ear itself
        f = side * soft((broad - ahead) / 0.008) * back * soft((down + 0.35) / 0.1) * np.maximum(soft((1.35 - down) / 0.3), ahead < 0) * (out > 0.30 * face)
        hair = strokes(at, colours(plate, (corner + (F[48:60].mean(0) - corner) * 0.16) / unit, unit))
        base = base * (1 - f[..., None]) + hair * f[..., None]
    return base


def spread(P, tri, step=0.0015):
    """Points all over a surface, no further apart than about `step`."""
    T = P[tri]
    n = int(np.clip(np.ceil(np.linalg.norm(T - np.roll(T, 1, 1), axis=2).max() / step), 1, 14))
    w = np.array([(a, c, n - a - c) for a in range(n + 1) for c in range(n + 1 - a)]) / n
    return np.einsum("kv,nvc->nkc", w, T).reshape(-1, 3)


def beard_edge(base, at, on, neck, F):
    """The dark line a drawn beard ends in, where the jaw meets the neck."""
    from scipy.spatial import cKDTree

    zone = on & (at[..., 1] > F[33, 1])
    d = np.full(on.shape, 1.0)
    d[zone] = cKDTree(neck).query(at[zone])[0]
    k = np.clip((0.0045 - d) / 0.003, 0, 1)[..., None] * 0.6
    return base * (1 - k * np.array([0.75, 0.9, 1.0]))


def shade_the_neck(tex, body, skin, F, reach=0.030):
    """The shadow a drawn jaw always throws on the neck, whatever the light: a crisp shape one step darker, as deep as `reach`."""
    from scipy.spatial import cKDTree

    h, w = tex.shape[:2]
    P = body["pos"]
    near = (np.abs(P[:, 1] - F[8, 1]) < 0.16) & (np.abs(P[:, 0]) < 0.16)
    tri = body["tri"][near[body["tri"]].all(1)]
    if not len(tri):
        return tex
    flat = lambda q: dict(pos=np.c_[body["uv"][:, 0], 1 - body["uv"][:, 1], np.zeros(len(P))], tri=tri, uv=q)
    _, pid, xy = raster([flat(P[:, :2])], (0, 0, 1), w)
    z = raster([flat(np.c_[P[:, 2], np.zeros(len(P))])], (0, 0, 1), w)[2][..., 0]
    on = pid >= 0
    S = skin["pos"]
    jaw = S[skin["tri"][((S[:, 1] < F[33, 1]) & (S[:, 1] > F[8, 1] - 0.02))[skin["tri"]].all(1)].ravel()]
    ear = S[(np.abs(S[:, 0]) > 0.53 * np.linalg.norm(F[2] - F[14])) & (S[:, 1] > F[33, 1]), 2].min()
    jaw = jaw[jaw[:, 2] > ear - 0.03]
    q = np.dstack([xy, z])
    d = np.full(on.shape, 1.0)
    d[on] = cKDTree(jaw).query(q[on])[0]
    k = np.clip((reach - d) / 0.0015, 0, 1) * np.clip((z - ear + 0.03) / 0.004, 0, 1) * on
    out = tex.astype(float)
    plain = np.median(out[on][:, :3].sum(-1)[out[on][:, :3].sum(-1) > np.percentile(out[on][:, :3].sum(-1), 40)])
    k = k * np.clip((out[..., :3].sum(-1) / plain - 0.78) / 0.12, 0, 1)      # what is drawn dark already is dark enough
    k = ndimage.gaussian_filter(k, 0.6)[: h, : w, None]
    out[..., :3] *= 1 - k * (1 - np.array([0.76, 0.66, 0.60]))
    grown = ndimage.distance_transform_edt(~on, return_distances=True, return_indices=True)
    rim = ~on & (grown[0] < 4)                                   # past the seam, or a light thread shows along it
    out[rim, :3] = out[grown[1][0][rim], grown[1][1][rim], :3]
    return np.clip(out, 0, 255).astype(np.uint8)


def longer(x: np.ndarray, end: float) -> np.ndarray:
    """The outer half of a brow's strip drawn out to where the drawn brow ends, or its tail is cut off square."""
    far, half = x.max(), (x.min() + x.max()) / 2
    return x + np.clip((x - half) / (far - half), 0, None) * max(end - far, 0.0)


def lines(b, raw, final, F, tone, box, notskin, LA):
    """Brows, lashes and lid lines from the drawing, on their own meshes (so they still animate)."""
    x0, y0, s = box
    dark = np.clip((tone.sum() / 3 - raw.mean(-1)) / (tone.sum() / 3), 0, 1)
    # a brow under hair cannot be read: take the clearer side for both
    # skin just above each drawn brow, measured in the head's own view
    view_skin = (np.abs(raw / (raw.sum(-1, keepdims=True) + 1) - tone / (tone.sum() + 1)).max(-1) < 0.05) & (
        raw.sum(-1) > tone.sum() * 0.6
    )
    eh = abs(F[37:42, 1].max() - F[37:42, 1].min())
    cover = []
    for br in (slice(17, 22), slice(22, 27)):
        c = F[br]
        m = poly_mask(view_skin.shape, np.r_[c - [0, eh * 1.3], c[::-1] - [0, eh * 0.45]], 0)
        cover.append(1 - view_skin[m].mean() if m.any() else 1)
    side = int(np.argmin(cover))
    other_bad = max(cover) > 0.4 and max(cover) > 1.6 * min(cover)
    b.report["brow"] = "mirrored" if other_bad else "both sides"
    # only what is brow- or lid-dark near the drawn feature counts; irises and stray hair do not
    keep_brow = np.zeros((RES, RES), bool)
    keep_lid = np.zeros((RES, RES), bool)
    yy, xx = np.mgrid[0:RES, 0:RES]
    for br, e, up in (
        (slice(17, 22), slice(36, 42), [36, 37, 38, 39]),
        (slice(22, 27), slice(42, 48), [42, 43, 44, 45]),
    ):
        c = F[e].mean(0)
        hw = np.ptp(F[e][:, 0])
        gap = (
            np.interp(xx, F[br][:, 0], F[br][:, 1]) * 0.5 + np.interp(xx, F[up][:, 0], F[up][:, 1]) * 0.5
        )  # between brow and lid
        near = np.abs(xx - c[0]) < hw * 0.95
        keep_brow |= near & (yy < gap) & (yy > np.interp(xx, F[br][:, 0], F[br][:, 1]) - eh * 0.5)
        keep_lid |= near & (yy >= gap) & (yy < c[1] + eh * 1.0)
    iris = np.zeros((RES, RES), bool)
    for e in getattr(b, "eyes", None) or []:
        if e is not None:
            iris |= ndimage.binary_erosion(e["iris"], iterations=1)
    lid = dark * keep_lid * ~iris
    browd = dark * keep_brow
    for pr in b.prims:
        m = pr["mat"]
        if not any(k in m for k in ("FaceBrow", "FaceEyeline", "FaceEyelash")):
            continue
        brow = "Brow" in m
        P = pr["pos"].copy()
        if brow:  # widen the thin strip so a heavy drawn brow fits on it
            for sgn in (-1, 1):
                v = np.sign(P[:, 0]) == sgn
                bx = final[17:27][np.sign(final[17:27, 0]) == sgn]
                o = np.argsort(bx[:, 0])
                line = np.interp(P[v, 0], bx[o, 0], bx[o, 1])
                c = np.poly1d(np.polyfit(P[v, 0], P[v, 1], 2))(P[v, 0])
                P[v, 1] = line + (P[v, 1] - c) * 3.0 - 0.001
                P[v, 0] = sgn * longer(np.abs(P[v, 0]), np.abs(bx[:, 0]).max() + 0.004)
                P[v, 1] += np.interp(P[v, 0], bx[o, 0], bx[o, 1]) - line
            P[:, 2] += 0.0012
            pr["pos"] = P
            b.write(pr["p"]["attributes"]["POSITION"], P)
        h = w = 1024
        flat = dict(
            pos=np.c_[pr["uv"][:, 0], 1 - pr["uv"][:, 1], P[:, 2]],
            tri=pr["tri"],
            uv=np.c_[(P[:, 0] - x0) / s * RES, (y0 + s - P[:, 1]) / s * RES],
        )
        _, pid, xy = raster([flat], (0, 0, 1), w)
        on = pid >= 0
        q = xy[on].copy()
        if brow and other_bad:
            left = q[:, 0] < RES / 2
            flip = left != (side == 0)
            q[flip, 0] = RES - q[flip, 0]
        out = np.zeros((h, w, 4))
        for c in range(3):
            out[..., c][on] = ndimage.map_coordinates(raw[..., c], [q[:, 1], q[:, 0]], order=1)
        a = ndimage.map_coordinates(browd if brow else lid, [q[:, 1], q[:, 0]], order=1)
        lo, hi = (0.22, 0.42) if brow else (0.45, 0.65)
        out[..., 3][on] = np.clip((a - lo) / (hi - lo), 0, 1) * 255
        solid = out[..., 3] > 200
        if solid.any():
            med = np.median(out[..., :3][solid], 0)
            soft = out[..., 3] < 250
            out[..., :3][soft] = med  # no skin-coloured fringe
        save(
            b,
            m,
            np.clip(out, 0, 255).astype(np.uint8),
            "portrait_" + ("brow" if brow else "lid" if "line" in m else "lash"),
        )


def lin(c):
    c = np.asarray(c, float) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def save(b, mat, arr, stem):
    m = b.mats[mat]
    rel = "textures/%s_albedo.png" % stem
    Image.fromarray(arr).save(b.path / rel)
    old = np.array(m["albedo_mean"][:3])
    vis = arr[..., :3][arr[..., 3] > 200]
    new = lin(vis).mean(0) if len(vis) else old
    m["albedo_texture"] = rel
    ratio = new / np.maximum(old, 1e-4)
    for key in ("shadow_color",):
        m[key] = [float(np.clip(v * r, 0, 1)) for v, r in zip(m[key][:3], ratio)] + [1.0]
    if "Brow" in mat:                                         # or a blonde keeps the dark edge and shade of the base's own brows
        from .material_classifier import palette
        m.update(palette(new, "eyebrow_lash"))
        m["albedo_color"] = [1.0, 1.0, 1.0, 1.0]              # the paint is the colour; no tint over it
    m["albedo_mean"] = [float(v) for v in new] + [1.0]
    m["albedo_luma"] = float(new @ [0.2126, 0.7152, 0.0722])
