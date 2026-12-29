# SPDX-License-Identifier: MPL-2.0
"""Detail levels: the same finished hero with fewer triangles and smaller pictures, for a phone.

A hero is made once, as fine as it can be. Nearly all of its triangles are clothes and hair (the face has three thousand, the body four),
and those come out of the makers at round numbers nobody chose for a phone. So a level is a budget for the whole hero:

    high     as made
    medium   60,000 triangles, pictures 1024
    low      25,000 triangles, pictures 512

One tolerance is looked for, in metres, that brings everything worn down to the budget together. A flat coat back gives up most of its
triangles, a curl keeps its own, and no recipe says anything about it. Points are only taken away, never moved: what is left keeps its
bones, colours and outline widths exactly. A mesh with face shapes is not touched, and neither is a small body, whose triangles are its
hands.

A generated garment's picture is cut into patches, up to twenty thousand of them, and a point on a patch's edge cannot go without tearing
the picture. Such a piece is joined up first, reduced, laid out again in a few large patches, and painted from the picture it had.
"""
from __future__ import annotations

import ctypes
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

from .gltf_io import COMPONENT_DTYPES, TYPE_SIZES, Gltf, encode_glb
from .schemas import ManifestError
from .smooth_normals import decode_tangent_space, encode_tangent_space, generate_tangents

BUDGET: Dict[str, int] = {"medium": 60000, "low": 25000}
PICTURE = {"medium": 1024, "low": 512}                    # the longest side of a painted picture
SMALL_BODY = 8000                                         # skin below this is a human's, mostly hands
FEW = 200                                                 # a buckle: nothing to gain
WHOLE = 60                                                # fewer triangles than this and a thing is no longer there
CUT_UP = 0.1                                              # this share of points doubled along patch edges, and the picture is laid out again
FINER = 3                                                 # a new picture is painted this much larger, then brought down
# What a change is worth beside a point moving away, in metres: a normal turned right round, a picture moved by its whole width, a bone's
# whole hold on a point. The normal draws the shadow's edge on a cel-shaded coat, so it counts.
NORMAL, PICTURE_MOVE, HOLD = 0.012, 0.25, 0.03

_SOURCE = Path(__file__).resolve().parent / "native"
_lib = None


def _library():
    global _lib
    if _lib is None:
        files = [_SOURCE / f for f in ("levels.cpp", "xatlas/xatlas.cpp", "meshoptimizer/simplifier.cpp", "meshoptimizer/allocator.cpp", "meshoptimizer/vcacheoptimizer.cpp")]
        key = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()[:12]
        so = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lumina" / ("levels_%s.so" % key)
        if not so.is_file():
            cxx = shutil.which("g++") or shutil.which("clang++")
            if cxx is None:
                raise ManifestError("levels: a C++ compiler (g++ or clang++) is needed once, to build %s" % _SOURCE)
            so.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=so.parent) as t:
                subprocess.run([cxx, "-std=c++11", "-O2", "-ffp-contract=off", "-shared", "-fPIC", "-pthread", "-o", t + "/m.so"] + [str(f) for f in files], check=True)
                Path(t, "m.so").replace(so)
        _lib = ctypes.CDLL(str(so))
        _lib.meshopt_simplifyWithAttributes.restype = ctypes.c_size_t
        _lib.meshopt_simplifyScale.restype = ctypes.c_float
        _lib.lumina_flat_new.restype = ctypes.c_void_p
    return _lib


def _p(a: np.ndarray):
    return a.ctypes.data_as(ctypes.c_void_p)


class Piece:
    """One mesh with one material: what of it may go."""

    def __init__(self, g: Gltf, prim: Dict[str, Any], name: str, picture: str):
        self.g, self.prim, self.name, self.picture = g, prim, name, picture
        at = prim["attributes"]
        self.fine = np.ascontiguousarray(g.read_accessor(prim["indices"]).reshape(-1), dtype=np.uint32)
        self.pos = np.ascontiguousarray(g.read_accessor(at["POSITION"]), dtype=np.float32)
        self.nrm = np.ascontiguousarray(g.read_accessor(at["NORMAL"]), dtype=np.float32) if "NORMAL" in at else None
        self.index, self.cut_up = self.fine, False
        if picture and self.nrm is not None and "TEXCOORD_0" in at:
            _, first, place = np.unique(self.pos.round(6), axis=0, return_index=True, return_inverse=True)
            one = first[place.reshape(-1)]                                # the point that stands for all at its place
            hard = np.einsum("ij,ij->i", self.nrm[one], self.nrm) < 0.99  # but the edge of a sole is hard on purpose, and stays two points
            one[hard] = np.flatnonzero(hard)
            if (one != np.arange(len(one))).sum() > CUT_UP * len(first):
                self.cut_up = True
                tris = one[self.fine].reshape(-1, 3)
                tris = tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])]
                self.index = np.ascontiguousarray(tris.reshape(-1), dtype=np.uint32)
        self.used, inner = np.unique(self.index, return_inverse=True)     # a point nobody uses would still count as one half of a seam
        self.inner, self.at_used = np.ascontiguousarray(inner.reshape(-1), dtype=np.uint32), np.ascontiguousarray(self.pos[self.used])
        self.scale = max(float(_library().meshopt_simplifyScale(_p(self.at_used), ctypes.c_size_t(len(self.used)), ctypes.c_size_t(12))), 1e-6)
        cols, weights = [], []

        def add(values, metres):
            cols.append(np.asarray(values, dtype=np.float32))
            weights.extend([metres / self.scale] * cols[-1].shape[1])     # the library measures in parts of the mesh's own size
        if self.nrm is not None:
            add(self.nrm, NORMAL)
        if "TEXCOORD_0" in at and not self.cut_up:
            add(g.read_accessor(at["TEXCOORD_0"]), PICTURE_MOVE)
        if "JOINTS_0" in at:
            j, w = g.read_accessor(at["JOINTS_0"]).astype(np.int64), g.read_accessor(at["WEIGHTS_0"]).astype(np.float32)
            most = np.argsort(-np.bincount(j.ravel(), w.ravel()), kind="stable")[:24]
            add(np.stack([np.where(j == b, w, 0).sum(1) for b in most], axis=1), HOLD)
        self.attr = np.ascontiguousarray(np.hstack(cols)[self.used]) if cols else np.zeros((len(self.used), 1), np.float32)
        self.weight = np.asarray(weights or [0.0], np.float32)

    def at(self, metres: float) -> np.ndarray:
        """The triangles left when nothing may stray further than this."""
        for how in (4 | 8, 4):                                            # in metres; loose crumbs may go altogether, a whole piece never
            out = np.empty_like(self.inner)
            n = _library().meshopt_simplifyWithAttributes(
                _p(out), _p(self.inner), ctypes.c_size_t(len(self.inner)), _p(self.at_used), ctypes.c_size_t(len(self.used)), ctypes.c_size_t(12),
                _p(self.attr), ctypes.c_size_t(self.attr.shape[1] * 4), _p(self.weight), ctypes.c_size_t(len(self.weight)), None,
                ctypes.c_size_t(3 * WHOLE), ctypes.c_float(metres), ctypes.c_uint(how), None)
            if n >= 3 * WHOLE // 2:
                return self.used[out[:n]].astype(np.uint32)
        return self.index

    def as_it_was(self) -> Dict[str, Any]:
        """Which old point each new one is, and the triangles between them, in the order that draws quickest."""
        order = np.empty_like(self.left)
        _library().meshopt_optimizeVertexCache(_p(order), _p(self.left), ctypes.c_size_t(order.size), ctypes.c_size_t(len(self.pos)))
        used, first = np.unique(order, return_index=True)
        used = used[np.argsort(first)]
        new = np.zeros(len(self.pos), np.uint32)
        new[used] = np.arange(len(used))
        return {"from": used, "index": new[order], "uv": None}


def pieces(g: Gltf, pictures: Dict[str, str]) -> Tuple[List[Piece], int]:
    """What may be reduced, and how many triangles are not up for it."""
    out, kept = [], 0
    for m in g.doc.get("meshes", []):
        for p in m["primitives"]:
            if "indices" not in p or p.get("mode", 4) != 4:
                continue
            n = g.doc["accessors"][p["indices"]]["count"] // 3
            mat = g.doc["materials"][p["material"]].get("name", "") if "material" in p else ""
            if p.get("targets") or n < FEW or (mat.upper().endswith("_SKIN") or "_BODY_" in mat.upper()) and n < SMALL_BODY:
                kept += n
            else:
                out.append(Piece(g, p, mat, pictures.get(mat, "")))
    return out, kept


def _flat(group: List[Piece], size: int) -> List[Dict[str, Any]]:
    """The reduced pieces that share a picture, laid out on one new sheet."""
    lib = _library()
    atlas = ctypes.c_void_p(lib.lumina_flat_new())
    try:
        for q in group:
            used, index = np.unique(q.left, return_inverse=True)
            q.kept, index = used, np.ascontiguousarray(index.reshape(-1), dtype=np.uint32)
            pos, nrm = np.ascontiguousarray(q.pos[used]), np.ascontiguousarray(q.nrm[used])
            if lib.lumina_flat_add(atlas, _p(pos), _p(nrm), ctypes.c_uint32(len(pos)), _p(index), ctypes.c_uint32(len(index))):
                raise ManifestError("levels: %s cannot be laid out" % q.name)
        lib.lumina_flat_run(atlas, ctypes.c_uint32(size), ctypes.c_uint32(max(2, size // 256)), ctypes.c_float(3.0))
        out = []
        for i, q in enumerate(group):
            s = np.zeros(6, np.uint32)
            lib.lumina_flat_size(atlas, ctypes.c_uint32(i), _p(s))
            if s[5] != 1:
                raise ManifestError("levels: %s does not fit on one sheet" % q.name)
            old, uv, index = np.empty(s[0], np.uint32), np.empty((s[0], 2), np.float32), np.empty(s[1], np.uint32)
            lib.lumina_flat_get(atlas, ctypes.c_uint32(i), _p(old), _p(uv), _p(index))
            out.append({"from": q.kept[old], "index": index, "uv": np.ascontiguousarray(uv / np.float32(max(s[3], s[4]))), "patches": int(s[2])})
        return out
    finally:
        lib.lumina_flat_free(atlas)


def _painted(group: List[Piece], laid: List[Dict[str, Any]], pictures: List[Tuple[bytes, int]]) -> List[bytes]:
    """The same paint on the new sheet: each dot looks up the place on the fine hero it lies over. One search for all pictures of a material."""
    from PIL import Image
    big = max(s for _, s in pictures) * FINER
    where, seen = np.zeros((big * big, 2), np.float32), np.zeros(big * big, np.uint8)
    for q, l in zip(group, laid):
        uv = np.ascontiguousarray(q.g.read_accessor(q.prim["attributes"]["TEXCOORD_0"]), dtype=np.float32)
        pos, nrm = np.ascontiguousarray(q.pos[l["from"]]), np.ascontiguousarray(q.nrm[l["from"]])
        _library().lumina_find(_p(pos), _p(nrm), _p(l["uv"]), _p(l["index"]), ctypes.c_uint32(len(l["index"])), _p(q.pos), _p(q.nrm), _p(uv), ctypes.c_uint32(len(q.pos)),
                               _p(q.fine), ctypes.c_uint32(len(q.fine)), ctypes.c_uint32(big), _p(where), _p(seen), ctypes.c_uint32(min(8, os.cpu_count() or 1)))
    dots = np.flatnonzero(seen)
    out = []
    for data, size in pictures:
        im = Image.open(io.BytesIO(data))
        im = im if im.mode in ("L", "RGB", "RGBA") else im.convert("RGBA")
        a = np.asarray(im).reshape(im.height, im.width, -1)
        x, y = where[dots, 0] % 1.0 * im.width - 0.5, where[dots, 1] % 1.0 * im.height - 0.5
        x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
        fx, fy = (x - x0)[:, None], (y - y0)[:, None]
        x1, y1, x0, y0 = np.clip(x0 + 1, 0, im.width - 1), np.clip(y0 + 1, 0, im.height - 1), np.clip(x0, 0, im.width - 1), np.clip(y0, 0, im.height - 1)
        c = (a[y0, x0] * (1 - fx) + a[y0, x1] * fx) * (1 - fy) + (a[y1, x0] * (1 - fx) + a[y1, x1] * fx) * fy
        step = big // size
        cell = dots // big // step * size + dots % big // step
        total = np.bincount(cell, minlength=size * size).astype(np.float32)
        sheet = np.stack([np.bincount(cell, c[:, k], minlength=size * size) for k in range(a.shape[2])], axis=1).astype(np.float32)
        sheet = _filled(sheet.reshape(size, size, -1), total.reshape(size, size))
        buf = io.BytesIO()
        flat = np.clip(sheet + 0.5, 0, 255).astype(np.uint8)
        Image.fromarray(flat[:, :, 0] if flat.shape[2] == 1 else flat).save(buf, "PNG")
        out.append(buf.getvalue())
    return out


def _filled(total: np.ndarray, count: np.ndarray) -> np.ndarray:
    """Averages where there is paint; the gaps between patches take the colour next to them, so a smaller copy of the picture never mixes in black."""
    here = count > 0
    mean = total / np.maximum(count, 1)[:, :, None]
    n = len(count)
    if here.all() or n == 1:
        return mean
    if n % 2:
        return np.where(here[:, :, None], mean, mean[here].mean(0) if here.any() else 0)
    small = _filled((mean * here[:, :, None]).reshape(n // 2, 2, n // 2, 2, -1).sum((1, 3)), here.reshape(n // 2, 2, n // 2, 2).sum((1, 3)).astype(np.float32))
    return np.where(here[:, :, None], mean, small.repeat(2, 0).repeat(2, 1))


def _raw(g: Gltf, index: int) -> np.ndarray:
    """An accessor's elements as they lie in the file, one row each."""
    a = g.doc["accessors"][index]
    if "sparse" in a or "bufferView" not in a:
        raise ManifestError("levels: a sparse accessor cannot be reduced")
    size = np.dtype(COMPONENT_DTYPES[a["componentType"]]).itemsize * TYPE_SIZES[a["type"]]
    v = g.doc["bufferViews"][a["bufferView"]]
    b = np.frombuffer(g.buffer_view_bytes(a["bufferView"]), np.uint8)[a.get("byteOffset", 0):]
    step = v.get("byteStride", size)
    return np.lib.stride_tricks.as_strided(b, (a["count"], size), (step, 1)).copy()


def _write(g: Gltf, done: List[Tuple[Piece, Dict[str, Any]]]) -> bytes:
    """The model again, with the points nobody uses any more left out."""
    doc = g.doc
    fresh: List[Tuple[Dict[str, Any], bytes]] = []

    def accessor(like: Dict[str, Any], rows: np.ndarray, **more) -> int:
        a = {k: v for k, v in like.items() if k not in ("bufferView", "byteOffset", "min", "max", "count")}
        a.update(more, count=len(rows))
        fresh.append((a, rows.tobytes()))
        doc["accessors"].append(a)
        return len(doc["accessors"]) - 1
    for piece, new in done:
        at, old = piece.prim["attributes"], new["from"]
        rows = {k: _raw(g, i)[old] for k, i in at.items()}
        like = {k: dict(doc["accessors"][i]) for k, i in at.items()}
        if new["uv"] is not None:
            nrm, tris = piece.nrm[old], new["index"].reshape(-1, 3)
            tangents = generate_tangents(piece.pos[old], nrm, new["uv"], tris)
            made = {"TEXCOORD_0": new["uv"], "TANGENT": tangents}
            if "TANGENT" in at and "TEXCOORD_1" in at:                    # the outline's direction is written down relative to the picture's
                out = decode_tangent_space(g.read_accessor(at["TEXCOORD_1"])[old], nrm, g.read_accessor(at["TANGENT"])[old])
                made["TEXCOORD_1"] = encode_tangent_space(out, nrm, tangents)
            for k, v in made.items():
                if k in at:
                    rows[k], like[k] = np.ascontiguousarray(v, dtype=np.float32), {"type": "VEC%d" % v.shape[1], "componentType": 5126}
        for k in rows:
            more = {"min": piece.pos[old].min(0).tolist(), "max": piece.pos[old].max(0).tolist()} if k == "POSITION" else {}
            at[k] = accessor(like[k], rows[k], **more)
        short = len(old) < 65535
        piece.prim["indices"] = accessor({"type": "SCALAR"}, new["index"].astype(np.uint16 if short else np.uint32), componentType=5123 if short else 5125)
    # leave out what nothing refers to: accessors first, then the stretches of the file behind them
    live = set()
    for m in doc.get("meshes", []):
        for p in m["primitives"]:
            live |= set(p["attributes"].values()) | {p.get("indices")} | {v for t in p.get("targets", []) for v in t.values()}
    live |= {s.get("inverseBindMatrices") for s in doc.get("skins", [])}
    live |= {v for a in doc.get("animations", []) for s in a["samplers"] for v in (s["input"], s["output"])}
    live = sorted(x for x in live if x is not None)
    number = {old: new for new, old in enumerate(live)}
    data = {id(a): b for a, b in fresh}
    blob, views, moved = bytearray(), [], {}

    def lay(b: bytes, view: Dict[str, Any]) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append(dict(view, buffer=0, byteOffset=len(blob), byteLength=len(b)))
        blob.extend(b)
        return len(views) - 1

    def old_view(v: int) -> int:
        if v not in moved:
            moved[v] = lay(g.buffer_view_bytes(v), {k: x for k, x in doc["bufferViews"][v].items() if k not in ("buffer", "byteOffset", "byteLength")})
        return moved[v]
    accessors = []
    for i in live:
        a = doc["accessors"][i]
        if id(a) in data:
            a["bufferView"] = lay(data[id(a)], {"target": 34963 if a["type"] == "SCALAR" and a["componentType"] in (5123, 5125) else 34962})
        elif "bufferView" in a:
            a["bufferView"] = old_view(a["bufferView"])
            if "sparse" in a:
                for part in ("indices", "values"):
                    a["sparse"][part]["bufferView"] = old_view(a["sparse"][part]["bufferView"])
        accessors.append(a)
    for im in doc.get("images", []):
        if "bufferView" in im:
            im["bufferView"] = old_view(im["bufferView"])
    for m in doc.get("meshes", []):
        for p in m["primitives"]:
            p["attributes"] = {k: number[v] for k, v in p["attributes"].items()}
            if "indices" in p:
                p["indices"] = number[p["indices"]]
            if "targets" in p:
                p["targets"] = [{k: number[v] for k, v in t.items()} for t in p["targets"]]
    for s in doc.get("skins", []):
        if "inverseBindMatrices" in s:
            s["inverseBindMatrices"] = number[s["inverseBindMatrices"]]
    for a in doc.get("animations", []):
        for s in a["samplers"]:
            s["input"], s["output"] = number[s["input"]], number[s["output"]]
    doc["accessors"], doc["bufferViews"], doc["buffers"] = accessors, views, [{"byteLength": len(blob) + (-len(blob) % 4)}]
    return encode_glb(doc, bytes(blob))


def without_pictures(glb: bytes, painted: set) -> bytes:
    """The model without the pictures it carries for those materials that have theirs beside it: the engine reads only the ones beside it,
    and a drawn creature's painting is megabytes. The file as it was if there is nothing to leave out."""
    if glb[:4] != b"glTF" or len(glb) < 20:
        return glb
    g = Gltf.from_bytes(glb)
    doc = g.doc
    if not doc.get("images") or any(m.get("name") not in painted for m in doc.get("materials", [])):
        return glb

    def bare(v):
        return {k: bare(x) for k, x in v.items() if not k.endswith("Texture")} if isinstance(v, dict) else [bare(x) for x in v] if isinstance(v, list) else v
    doc["materials"] = [bare(m) for m in doc["materials"]]
    for k in ("images", "textures", "samplers"):
        doc.pop(k, None)
    return _write(g, [])


def _side(picture: bytes, most: int) -> int:
    """How large to paint it again: never larger than it was, which would only add weight."""
    from PIL import Image
    longest, side = max(Image.open(io.BytesIO(picture)).size), most
    while side // 2 >= longest and side > 64:
        side //= 2
    return side


def reduce(files: Dict[str, bytes], level: str) -> Dict[str, Any]:
    """Bring the files of one hero down to a level, in place. Returns what was done."""
    budget, size = BUDGET[level], PICTURE[level]
    models, everything, fixed = [], [], 0
    for name in sorted(files):
        d = json.loads(files[name]) if name.count("/") == 1 and name.endswith(".json") else None
        if not isinstance(d, dict) or not isinstance(d.get("materials"), list) or not d.get("model_file"):
            continue
        folder = name.rsplit("/", 1)[0] + "/"
        g = Gltf.from_bytes(files[folder + d["model_file"]])
        found, kept = pieces(g, {m["name"]: m.get("albedo_texture") or "" for m in d["materials"]})
        fixed += kept
        models.append((name, folder, d, g, found))
        everything += found
    before = fixed + sum(len(p.fine) // 3 for p in everything)

    def bring(metres: float) -> int:
        for p in everything:
            p.left = p.at(metres)
        return fixed + sum(len(p.left) // 3 for p in everything)
    low, high = 0.0, 0.08
    if before > budget:
        for _ in range(12):
            mid = (low + high) / 2
            low, high = (mid, high) if bring(mid) > budget else (low, mid)
        after = bring(high)
    else:
        return {"triangles_before": before, "triangles": before, "untouched": fixed, "strayed_mm": 0.0, "pieces": []}
    rows = []
    for name, folder, d, g, found in models:
        if not found:
            continue
        new = {id(p): p.as_it_was() for p in found if not p.cut_up}
        by_name = {m["name"]: m for m in d["materials"]}
        groups: Dict[str, List[Piece]] = {}
        for p in found:
            if p.cut_up:
                groups.setdefault(p.picture, []).append(p)
        stale = set()
        for picture, group in sorted(groups.items()):
            laid = _flat(group, size)
            mats = [by_name[p.name] for p in group]
            jobs: Dict[str, List[Tuple[Dict[str, Any], str]]] = {}
            for m in mats:
                for key in ("albedo_texture", "ilm_texture"):
                    if m.get(key):
                        jobs.setdefault(m[key], []).append((m, key))
            sizes = [_side(files[folder + f], size if any(k == "albedo_texture" for _, k in jobs[f]) else min(size, 512)) for f in jobs]
            for (f, users), data in zip(list(jobs.items()), _painted(group, laid, [(files[folder + f], s) for f, s in zip(jobs, sizes)])):
                fresh = "textures/%s_%s.png" % (mats[0].get("slug") or "sheet", users[0][1][:-len("_texture")] + "_" + level)
                files[folder + fresh] = data
                stale.add(f)
                for m, key in users:
                    m[key] = fresh
            new.update({id(p): l for p, l in zip(group, laid)})
        files[folder + d["model_file"]] = _write(g, [(p, new[id(p)]) for p in found])
        files[name] = (json.dumps(d, indent=1, sort_keys=True) + "\n").encode()
        text = files[name].decode()
        for f in stale:
            if json.dumps(f) not in text:
                files.pop(folder + f, None)
        rows += [{"piece": p.name, "from": len(p.fine) // 3, "to": len(p.left) // 3, "patches": new[id(p)].get("patches", 0)} for p in found]
    return {"triangles_before": before, "triangles": after, "untouched": fixed, "strayed_mm": round(high * 1000, 2), "pieces": rows}
