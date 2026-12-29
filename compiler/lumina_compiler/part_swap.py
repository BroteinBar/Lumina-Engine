# SPDX-License-Identifier: MPL-2.0
"""Modular part swaps for character recipes: artist hair extraction, head-aligned hair grafting,
outfit grafting and rest-pose proportion scaling. Generic: works on any VRM 0.x / 1.0 base and any
VRM (or extracted hair bundle) donor; nothing here generates geometry.

Hair bundles (`lumina-compile extract-hair`)
    hair.glb        the donor's own hair meshes, textures and spring joints, re-rooted so the head
                    bone sits at the origin, in Lumina's +Z-facing frame, metres, skinned (the root
                    joint is the head; every weight the donor put on bones above the head moves onto
                    it). Hair colours VRoid keeps in MToon `_Color` are baked into the textures.
    hair_meta.json  provenance (file, SHA-256, licence), the head frame it was cut from (face width,
                    skull top), the spring chains by joint name with their settings, the materials,
                    a few tags (length, colour) and the thumbnail name.
    chains.json     the spring chains in the shape `lumina-compile attachment --spring-chains` takes,
                    so the same bundle also compiles to a runtime head attachment.
    thumb.png       a flat front preview, for catalogs and the part matcher.

Grafting (`hair:` in character.yaml) happens on the source document before the character compiler
reads it, so everything downstream (profiles, the hair_front fringe split, smooth normals, outlines,
spring chains in lumina_rig.json) treats the grafted hair exactly like hair the base came with:
the base's own hair meshes and the spring groups that moved them are removed, the bundle is placed
on the base's head bone (scaled by the ratio of the two face widths, then by the recipe's `scale`,
then moved by its `offset`), its joints become children of the base head, and its springs are
re-declared in the base's own VRM extension with the colliders the base's hair used.

Proportions (`proportions:`) re-pose the rest skeleton and bake
the change into every skinned vertex, normal and morph-target delta with the same blend weights the
mesh is skinned with, then rebuild the inverse bind matrices. Joints never carry scale, the soles stay
where they were (y = 0 for a grounded base), and expressions and eye bones keep working because they
are carried through the same transform.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import re
import tempfile
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, DTYPE_COMPONENTS, SIZE_TYPES, GlbBuilder, Gltf
from .mesh_pipeline import sanitize_names
from .schemas import BODY_SCALES, ManifestError
from .anatomy import BodyShape
from .vrm_parser import parse_vrm

HAIR_FORMAT = "lumina_hair/1"
GRAFT_HAIR_PREFIX = "graft_hair__"
GRAFT_OUTFIT_PREFIX = "graft_outfit__"
DEFAULT_HAIR_MATCH = r"(?i)hair"
DEFAULT_FACE_MATCH = r"(?i)face"
_F = np.diag([-1.0, 1.0, -1.0, 1.0])          # VRM 0.x faces -Z: 180 degrees about Y to Lumina's +Z


# ---------------------------------------------------------------------------- small helpers

def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _translate(t) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = t
    return m


def _scale(s: float) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] *= s
    return m


def _strip_scale(m: np.ndarray) -> np.ndarray:
    """The rigid part of a joint's world matrix (joints never carry scale here)."""
    out = np.eye(4)
    u, _s, vt = np.linalg.svd(m[:3, :3])
    r = u @ vt
    if np.linalg.det(r) < 0:
        u[:, -1] *= -1
        r = u @ vt
    out[:3, :3] = r
    out[:3, 3] = m[:3, 3]
    return out


def _quat(r: np.ndarray) -> List[float]:
    """Rotation matrix -> glTF quaternion [x, y, z, w] (w >= 0)."""
    t = np.trace(r)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2
        q = [(r[2, 1] - r[1, 2]) / s, (r[0, 2] - r[2, 0]) / s, (r[1, 0] - r[0, 1]) / s, 0.25 * s]
    elif r[0, 0] > r[1, 1] and r[0, 0] > r[2, 2]:
        s = np.sqrt(1.0 + r[0, 0] - r[1, 1] - r[2, 2]) * 2
        q = [0.25 * s, (r[0, 1] + r[1, 0]) / s, (r[0, 2] + r[2, 0]) / s, (r[2, 1] - r[1, 2]) / s]
    elif r[1, 1] > r[2, 2]:
        s = np.sqrt(1.0 + r[1, 1] - r[0, 0] - r[2, 2]) * 2
        q = [(r[0, 1] + r[1, 0]) / s, 0.25 * s, (r[1, 2] + r[2, 1]) / s, (r[0, 2] - r[2, 0]) / s]
    else:
        s = np.sqrt(1.0 + r[2, 2] - r[0, 0] - r[1, 1]) * 2
        q = [(r[0, 2] + r[2, 0]) / s, (r[1, 2] + r[2, 1]) / s, 0.25 * s, (r[1, 0] - r[0, 1]) / s]
    q = np.array(q, dtype=np.float64)
    q /= np.linalg.norm(q)
    if q[3] < 0:
        q = -q
    return [float(round(v, 9)) + 0.0 for v in q]


def _set_local(node: Dict[str, Any], local: np.ndarray) -> None:
    node.pop("matrix", None)
    node.pop("scale", None)
    node["translation"] = [float(round(v, 9)) + 0.0 for v in local[:3, 3]]
    q = _quat(_strip_scale(local)[:3, :3])
    if np.allclose(q, [0, 0, 0, 1], atol=1e-9):
        node.pop("rotation", None)
    else:
        node["rotation"] = q


def _parents(doc: Dict[str, Any]) -> Dict[int, int]:
    out: Dict[int, int] = {}
    for i, n in enumerate(doc.get("nodes", [])):
        for c in n.get("children", []):
            out[int(c)] = i
    return out


def subtree(doc: Dict[str, Any], root: int) -> List[int]:
    """`root` and every node under it, depth-first in child order (deterministic)."""
    out, stack = [], [root]
    while stack:
        n = stack.pop()
        out.append(n)
        stack.extend(reversed([int(c) for c in doc["nodes"][n].get("children", [])]))
    return out


def _srgb_to_lin(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lin_to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


class DocAppender:
    """A deep copy of a glTF document whose BIN chunk can grow: new accessors, views and images are
    appended, nothing already there moves (so every existing index stays valid)."""

    def __init__(self, g: Gltf):
        self.doc = copy.deepcopy(g.doc)
        self.bin = bytearray(g.bin)
        self.doc.setdefault("bufferViews", [])
        self.doc.setdefault("accessors", [])
        self._src = g

    def view(self, payload: bytes, target: Optional[int] = None) -> int:
        self.bin += b"\x00" * ((-len(self.bin)) % 4)
        v: Dict[str, Any] = {"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(payload)}
        if target is not None:
            v["target"] = target
        self.bin += payload
        self.doc["bufferViews"].append(v)
        if not self.doc.get("buffers"):
            self.doc["buffers"] = [{"byteLength": 0}]
        self.doc["buffers"][0]["byteLength"] = len(self.bin)
        self.doc["buffers"][0].pop("uri", None)
        return len(self.doc["bufferViews"]) - 1

    def accessor(self, arr: np.ndarray, target: Optional[int] = ARRAY_BUFFER, bounds: bool = False,
                 type_override: Optional[str] = None) -> int:
        a = np.ascontiguousarray(arr)
        if a.dtype == np.float64:
            a = a.astype(np.float32)
        if a.dtype in (np.int64, np.int32):
            a = a.astype(np.uint32)
        ncomp = 1 if a.ndim == 1 else a.shape[1]
        acc: Dict[str, Any] = {"componentType": DTYPE_COMPONENTS[a.dtype], "count": int(a.shape[0]),
                               "type": type_override or SIZE_TYPES[ncomp]}
        if a.shape[0]:
            acc["bufferView"] = self.view(a.tobytes(), target)
            acc["byteOffset"] = 0
        if bounds and a.shape[0]:
            flat = a.reshape(a.shape[0], -1).astype(np.float64)
            acc["min"] = [float(v) for v in flat.min(axis=0)]
            acc["max"] = [float(v) for v in flat.max(axis=0)]
        self.doc["accessors"].append(acc)
        return len(self.doc["accessors"]) - 1

    def image(self, png: bytes, name: str) -> int:
        self.doc.setdefault("images", []).append({"name": name, "mimeType": "image/png",
                                                  "bufferView": self.view(png)})
        return len(self.doc["images"]) - 1

    def gltf(self) -> Gltf:
        self.bin += b"\x00" * ((-len(self.bin)) % 4)
        if self.doc.get("buffers"):
            self.doc["buffers"][0]["byteLength"] = len(self.bin)
        return Gltf(self.doc, bytes(self.bin))


# ---------------------------------------------------------------------------- reading a VRM

def _mesh_nodes(doc: Dict[str, Any]) -> List[int]:
    return [i for i, n in enumerate(doc.get("nodes", [])) if "mesh" in n]


def _material_names(doc: Dict[str, Any], mesh_index: int) -> List[str]:
    mats = doc.get("materials", [])
    return [mats[p["material"]].get("name") or "" for p in doc["meshes"][mesh_index]["primitives"]
            if p.get("material") is not None and p["material"] < len(mats)]


def is_part_mesh(doc: Dict[str, Any], node_index: int, pattern: str) -> bool:
    """A mesh node belongs to a part (hair, face, ...) when its node or mesh name matches, or when
    every one of its materials does."""
    node = doc["nodes"][node_index]
    rx = re.compile(pattern)
    if rx.search(node.get("name") or "") or rx.search(doc["meshes"][node["mesh"]].get("name") or ""):
        return True
    names = _material_names(doc, node["mesh"])
    return bool(names) and all(rx.search(n) for n in names)


def _bind_matrices(g: Gltf, node_index: int, world: List[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """(joint node ids, per-joint bind->world matrices W_j @ IBM_j) of a skinned mesh node."""
    skin = g.doc["skins"][g.doc["nodes"][node_index]["skin"]]
    joints = np.array([int(j) for j in skin["joints"]], dtype=np.int64)
    if "inverseBindMatrices" in skin:
        ibm = g.read_accessor(skin["inverseBindMatrices"]).astype(np.float64).reshape(-1, 4, 4).transpose(0, 2, 1)
    else:
        ibm = np.repeat(np.eye(4)[None], len(joints), axis=0)
    return joints, np.stack([world[j] for j in joints]) @ ibm


def read_prims_world(g: Gltf, node_index: int, world: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Every triangle primitive of a mesh node with rest-pose world positions/normals and its
    weights as (node ids, weights) — skinned or rigid alike."""
    node = g.doc["nodes"][node_index]
    out = []
    skinned = "skin" in node
    if skinned:
        joints, bind = _bind_matrices(g, node_index, world)
    for p in g.doc["meshes"][node["mesh"]]["primitives"]:
        if p.get("mode", 4) != 4:
            continue
        a = p["attributes"]
        pos = g.read_accessor(a["POSITION"]).astype(np.float64)
        nrm = g.read_accessor(a["NORMAL"]).astype(np.float64) if "NORMAL" in a else np.zeros_like(pos)
        uv = g.read_accessor(a["TEXCOORD_0"]).astype(np.float64) if "TEXCOORD_0" in a else np.zeros((len(pos), 2))
        idx = (g.read_accessor(p["indices"]).astype(np.int64).reshape(-1, 3) if "indices" in p
               else np.arange(len(pos)).reshape(-1, 3))
        if skinned:
            j = g.read_accessor(a["JOINTS_0"]).astype(np.int64)
            w = g.read_accessor(a["WEIGHTS_0"]).astype(np.float64)
            w = w / np.maximum(w.sum(axis=1, keepdims=True), 1e-12)
            m = np.einsum("vk,vkab->vab", w, bind[j])
            jn = joints[j]
        else:
            m = np.repeat(world[node_index][None], len(pos), axis=0)
            jn = np.full((len(pos), 1), node_index)
            w = np.ones((len(pos), 1))
        wp = np.einsum("vab,vb->va", m[:, :3, :3], pos) + m[:, :3, 3]
        wn = np.einsum("vab,vb->va", m[:, :3, :3], nrm)
        wn /= np.maximum(np.linalg.norm(wn, axis=1, keepdims=True), 1e-12)
        out.append({"pos": wp, "nrm": wn, "uv": uv, "tris": idx, "joints": jn, "weights": w,
                    "material": p.get("material")})
    return out


def merge_by_material(prims: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One primitive per material, holding only the vertices its triangles use. Exporters such as
    UniVRM give every primitive of a mesh the whole shared vertex buffer; copied naively that is
    the full buffer once per primitive."""
    groups: Dict[Any, List[Dict[str, Any]]] = {}
    for p in prims:
        groups.setdefault(p["material"], []).append(p)
    out = []
    for mat in sorted(groups, key=lambda x: (-1 if x is None else x)):
        parts = groups[mat]
        offs = np.cumsum([0] + [len(p["pos"]) for p in parts])
        tris = np.vstack([p["tris"] + o for p, o in zip(parts, offs[:-1])])
        used, inv = np.unique(tris.reshape(-1), return_inverse=True)
        cat = {k: np.concatenate([p[k] for p in parts])[used] for k in ("pos", "nrm", "uv")}
        width = max(p["joints"].shape[1] for p in parts)
        pad = lambda a: np.pad(a, ((0, 0), (0, width - a.shape[1])))
        cat["joints"] = np.concatenate([pad(p["joints"]) for p in parts])[used]
        cat["weights"] = np.concatenate([pad(p["weights"]) for p in parts])[used]
        cat["tris"] = inv.reshape(-1, 3)
        cat["material"] = mat
        out.append(cat)
    return out


def face_metrics(g: Gltf, head: int, world: List[np.ndarray], face_match: str = DEFAULT_FACE_MATCH,
                 exclude: Sequence[int] = ()) -> Dict[str, float]:
    """The head frame hair is fitted by: the face mesh's width just above the head bone and the
    skull top above it (both in metres, frame-invariant). Falls back to every head-weighted vertex
    that is not part of `exclude` when no mesh is named like a face."""
    hp = world[head][:3, 3]
    head_set = set(subtree(g.doc, head))
    pts = []
    for ni in _mesh_nodes(g.doc):
        if ni in exclude or not is_part_mesh(g.doc, ni, face_match):
            continue
        for pr in read_prims_world(g, ni, world):
            pts.append(pr["pos"])
    if not pts:
        for ni in _mesh_nodes(g.doc):
            if ni in exclude:
                continue
            for pr in read_prims_world(g, ni, world):
                dom = pr["joints"][np.arange(len(pr["joints"])), np.argmax(pr["weights"], axis=1)]
                pts.append(pr["pos"][np.isin(dom, list(head_set))])
    P = np.vstack(pts) if pts else np.zeros((0, 3))
    if not len(P):
        raise ManifestError("no face or head-weighted geometry to measure the head frame by")
    band = P[np.abs(P[:, 1] - (hp[1] + 0.06)) < 0.02]
    if not len(band):
        band = P
    return {"face_width": float(band[:, 0].max() - band[:, 0].min()), "skull_top": float(P[:, 1].max() - hp[1])}


# ---------------------------------------------------------------------------- textures

def _baked_texture(g: Gltf, tex_index: int, tint_srgb: Optional[Sequence[float]]) -> bytes:
    img_idx = g.doc["textures"][tex_index]["source"]
    data, _mime = g.image_bytes(img_idx)
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    if tint_srgb is not None and not np.allclose(tint_srgb[:3], 1.0):
        px = np.asarray(im).astype(np.float64) / 255.0
        lin = _srgb_to_lin(px[..., :3]) * _srgb_to_lin(np.asarray(tint_srgb[:3], dtype=np.float64))
        px[..., :3] = _lin_to_srgb(lin)
        im = Image.fromarray(np.round(px * 255).astype(np.uint8))
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def _mtoon_colors(doc: Dict[str, Any]) -> Dict[str, List[float]]:
    """VRM 0.x MToon `_Color` per material name (VRoid keeps the hair colour there)."""
    out = {}
    for mp in doc.get("extensions", {}).get("VRM", {}).get("materialProperties", []):
        c = mp.get("vectorProperties", {}).get("_Color")
        if c:
            out[mp.get("name") or ""] = [float(v) for v in c]
    return out


def _copy_material(g: Gltf, mi: int, name: str, tint: Optional[Sequence[float]],
                   add_texture: Callable[[bytes, str], int]) -> Dict[str, Any]:
    src = g.doc["materials"][mi]
    mat: Dict[str, Any] = {"name": name}
    for k in ("alphaMode", "alphaCutoff", "doubleSided"):
        if k in src:
            mat[k] = src[k]
    pbr = dict(src.get("pbrMetallicRoughness", {}))
    out_pbr: Dict[str, Any] = {"metallicFactor": float(pbr.get("metallicFactor", 0.0)),
                               "roughnessFactor": float(pbr.get("roughnessFactor", 1.0))}
    factor = list(pbr.get("baseColorFactor", [1, 1, 1, 1]))
    if "baseColorTexture" in pbr:
        out_pbr["baseColorTexture"] = {"index": add_texture(_baked_texture(g, pbr["baseColorTexture"]["index"], tint),
                                                            name)}
        if tint is not None:
            factor = [1.0, 1.0, 1.0, factor[3] if len(factor) > 3 else 1.0]
    elif tint is not None:
        factor = [float(v) for v in _srgb_to_lin(np.asarray(tint[:3], dtype=np.float64))] + [1.0]
    out_pbr["baseColorFactor"] = [float(v) for v in factor]
    mat["pbrMetallicRoughness"] = out_pbr
    return mat


# ---------------------------------------------------------------------------- extract-hair

def _remap_weights(jn: np.ndarray, w: np.ndarray, keep_index: Dict[int, int], fallback: int) -> Tuple[np.ndarray, np.ndarray]:
    """Per-vertex (node ids, weights) -> 4 influences over the kept joints (others fold into
    `fallback`), renormalised."""
    n = len(jn)
    k = max(keep_index.values()) + 1
    dense = np.zeros((n, k))
    cols = np.vectorize(lambda x: keep_index.get(int(x), fallback))(jn) if jn.size else jn
    np.add.at(dense, (np.repeat(np.arange(n), jn.shape[1]), cols.reshape(-1)), w.reshape(-1))
    top = np.argsort(-dense, axis=1, kind="stable")[:, :4]
    tw = np.take_along_axis(dense, top, axis=1)
    tw /= np.maximum(tw.sum(axis=1, keepdims=True), 1e-12)
    if top.shape[1] < 4:
        pad = 4 - top.shape[1]
        top = np.pad(top, ((0, 0), (0, pad)))
        tw = np.pad(tw, ((0, 0), (0, pad)))
    tw[tw < 1e-6] = 0.0
    top[tw == 0.0] = 0
    return top.astype(np.uint16), tw.astype(np.float32)


def _render_thumbnail(prims: List[Dict[str, Any]], textures: Dict[int, Image.Image], size: int = 256) -> Image.Image:
    """Flat front orthographic preview: triangles painter-sorted by depth, coloured from the texture
    at each triangle's UV centroid, lit from the front-left."""
    allp = np.vstack([p["pos"] for p in prims])
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    span = max(hi[0] - lo[0], hi[1] - lo[1]) * 1.08 + 1e-6
    cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    light = np.array([-0.35, 0.45, 0.82])
    light /= np.linalg.norm(light)
    polys = []
    for p in prims:
        tex = textures.get(p["material"])
        tri = p["tris"]
        P = p["pos"][tri]
        cen = P.mean(axis=1)
        nrm = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
        shade = 0.55 + 0.45 * np.abs(nrm @ light)
        if tex is not None:
            uvc = p["uv"][tri].mean(axis=1)
            tw, th = tex.size
            px = np.asarray(tex)
            u = np.clip((uvc[:, 0] % 1.0) * tw, 0, tw - 1).astype(int)
            v = np.clip((uvc[:, 1] % 1.0) * th, 0, th - 1).astype(int)
            col = px[v, u].astype(np.float64)
        else:
            col = np.tile([200.0, 200.0, 200.0, 255.0], (len(tri), 1))
        for t in range(len(tri)):
            if col[t, 3] < 64:
                continue
            xy = [((P[t, k, 0] - cx) / span + 0.5) * size for k in range(3)]
            yy = [(0.5 - (P[t, k, 1] - cy) / span) * size for k in range(3)]
            c = tuple(int(min(255, x * shade[t])) for x in col[t, :3]) + (255,)
            polys.append((float(cen[t, 2]), list(zip(xy, yy)), c))
    for _z, pts, c in sorted(polys, key=lambda x: x[0]):
        d.polygon(pts, fill=c)
    return im


def _length_tag(drop: float) -> str:
    """Hair length from how far below the head bone the hair reaches, in face widths."""
    if drop < 0.25:
        return "short"
    if drop < 1.0:
        return "medium"
    return "long"


def extract_hair(source: str, hair_id: str, out_dir: str, match: str = DEFAULT_HAIR_MATCH,
                 face_match: str = DEFAULT_FACE_MATCH, tags: Sequence[str] = (),
                 log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Cut a VRM's artist-made hair into a portable hair bundle (see module doc)."""
    if not re.match(r"^[A-Za-z0-9_]+$", hair_id):
        raise ManifestError("hair id must be letters, digits and underscores: %r" % hair_id)
    g = Gltf.load(source)
    parsed = parse_vrm(g)
    doc = g.doc
    names = sanitize_names([n.get("name") for n in doc["nodes"]])
    world = g.node_world_matrices()
    head = int(parsed["humanoid"]["head"])
    hair_nodes = [ni for ni in _mesh_nodes(doc) if is_part_mesh(doc, ni, match)]
    if not hair_nodes:
        raise ManifestError("%s: no mesh matches the hair pattern %r" % (source, match))
    mesh_node_set = set(_mesh_nodes(doc))
    joints = [n for n in subtree(doc, head) if n not in mesh_node_set]
    keep_index = {n: i for i, n in enumerate(joints)}
    conj = _F if parsed["version"] == 0 else np.eye(4)
    to_local = conj @ _translate(-world[head][:3, 3])
    metrics = face_metrics(g, head, world, face_match, exclude=hair_nodes)

    # joints: world' = C (W - h) C, i.e. re-rooted at the head and turned to +Z; no scale
    new_world = [_strip_scale(to_local @ world[j] @ conj) for j in joints]
    b = GlbBuilder()
    nodes: List[Dict[str, Any]] = []
    parents = _parents(doc)
    for i, j in enumerate(joints):
        node: Dict[str, Any] = {"name": names[j] if i else "head"}
        p = parents.get(j)
        local = new_world[i] if i == 0 else np.linalg.inv(new_world[keep_index[p]]) @ new_world[i]
        _set_local(node, local)
        kids = [keep_index[int(c)] for c in doc["nodes"][j].get("children", []) if int(c) in keep_index]
        if kids:
            node["children"] = kids
        nodes.append(node)

    images: List[Dict[str, Any]] = []
    textures: List[Dict[str, Any]] = []
    tex_imgs: Dict[int, Image.Image] = {}

    pngs: List[bytes] = []

    def add_texture(png: bytes, name: str) -> int:
        images.append({"name": name, "mimeType": "image/png", "bufferView": b.add_bytes(png)})
        textures.append({"source": len(images) - 1, "sampler": 0})
        pngs.append(png)
        return len(textures) - 1

    tints = _mtoon_colors(doc) if parsed["version"] == 0 else {}
    materials: List[Dict[str, Any]] = []
    mat_map: Dict[int, int] = {}
    primitives = []
    thumb_prims = []
    min_y = 0.0
    xs: List[np.ndarray] = []
    for ni in hair_nodes:
        for pr in merge_by_material(read_prims_world(g, ni, world)):
            mi = pr["material"]
            if mi is not None and mi not in mat_map:
                mname = doc["materials"][mi].get("name") or "hair_%d" % mi
                mat_map[mi] = len(materials)
                materials.append(_copy_material(g, mi, mname, tints.get(mname), add_texture))
            pos = pr["pos"] @ to_local[:3, :3].T + to_local[:3, 3]
            nrm = pr["nrm"] @ conj[:3, :3].T
            jw, ww = _remap_weights(pr["joints"], pr["weights"], keep_index, 0)
            min_y = min(min_y, float(pos[:, 1].min()))
            xs.append(pos[:, 0])
            attrs = {"POSITION": b.add_accessor(pos.astype(np.float32), ARRAY_BUFFER, with_bounds=True),
                     "NORMAL": b.add_accessor(nrm.astype(np.float32), ARRAY_BUFFER),
                     "TEXCOORD_0": b.add_accessor(pr["uv"].astype(np.float32), ARRAY_BUFFER),
                     "JOINTS_0": b.add_accessor(jw, ARRAY_BUFFER),
                     "WEIGHTS_0": b.add_accessor(ww, ARRAY_BUFFER)}
            prim = {"attributes": attrs, "indices": b.add_accessor(pr["tris"].reshape(-1).astype(np.uint32),
                                                                   ELEMENT_ARRAY_BUFFER), "mode": 4}
            if mi is not None:
                prim["material"] = mat_map[mi]
            primitives.append(prim)
            thumb_prims.append({"pos": pos, "uv": pr["uv"], "tris": pr["tris"],
                                "material": mat_map.get(mi) if mi is not None else None})
    if not primitives:
        raise ManifestError("%s: the hair meshes have no triangles" % source)
    for mi_out, mat in enumerate(materials):
        t = mat["pbrMetallicRoughness"].get("baseColorTexture")
        if t is not None:
            tex_imgs[mi_out] = Image.open(io.BytesIO(pngs[t["index"]])).convert("RGBA")

    ibm = np.stack([np.linalg.inv(w).T.reshape(16) for w in new_world])
    mesh_node = len(nodes)
    nodes.append({"name": "hair", "mesh": 0, "skin": 0})
    out_doc = {
        "asset": {"version": "2.0", "generator": "lumina-compile extract-hair"},
        "scene": 0, "scenes": [{"nodes": [0, mesh_node]}],
        "nodes": nodes,
        "meshes": [{"name": "hair", "primitives": primitives}],
        "skins": [{"joints": list(range(len(joints))), "skeleton": 0,
                   "inverseBindMatrices": b.add_accessor(ibm.astype(np.float32), None, type_override="MAT4")}],
        "materials": materials,
    }
    if textures:
        out_doc["textures"] = textures
        out_doc["images"] = images
        out_doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "hair.glb"), "wb") as fh:
        fh.write(b.finish(out_doc))

    # spring chains whose joints all hang under the head, by the names the bundle gives them
    chains = []
    under = set(keep_index)
    for sp in parsed["springs"]:
        if not sp["joints"] or not all(j in under for j in sp["joints"]):
            continue
        settings = []
        for js in sp["joint_settings"]:
            js = dict(js)
            gd = np.asarray(js.get("gravity_dir", [0, -1, 0]), dtype=np.float64)
            js["gravity_dir"] = [float(v) + 0.0 for v in conj[:3, :3] @ gd]
            settings.append(js)
        chains.append({"name": sp["name"], "joints": [nodes[keep_index[j]]["name"] for j in sp["joints"]],
                       "joint_settings": settings})
    colors = []
    for mi_out, mat in enumerate(materials):
        if mi_out in tex_imgs:
            px = np.asarray(tex_imgs[mi_out]).reshape(-1, 4).astype(np.float64)
            px = px[px[:, 3] > 128]
            if len(px):
                colors.append(px[:, :3].mean(axis=0) / 255.0)
    color = [float(round(v, 4)) for v in (np.mean(colors, axis=0) if colors else [0.5, 0.5, 0.5])]
    drop = -min_y / max(metrics["face_width"], 1e-6)
    thumb = _render_thumbnail(thumb_prims, tex_imgs)
    thumb.save(os.path.join(out_dir, "thumb.png"))
    meta = {
        "format": HAIR_FORMAT, "id": hair_id,
        "source": {"file": os.path.basename(source), "sha256": _sha256(source),
                   "license": (parsed.get("meta") or {}).get("licenseName") or (parsed.get("meta") or {}).get("license"),
                   "author": (parsed.get("meta") or {}).get("author") or (parsed.get("meta") or {}).get("authors"),
                   "vrm_version": "0.x" if parsed["version"] == 0 else "1.0"},
        "frame": {"face_width": round(metrics["face_width"], 6), "skull_top": round(metrics["skull_top"], 6),
                  "note": "head bone at the origin, +Z facing, metres"},
        "joints": len(joints), "springs": chains,
        "materials": [m["name"] for m in materials],
        "length": _length_tag(drop), "drop_face_widths": round(drop, 3),
        "width_face_widths": round(float(np.ptp(np.concatenate(xs))) / max(metrics["face_width"], 1e-6), 3),
        "color_srgb": color, "tags": sorted(set(list(tags) + [_length_tag(drop)])),
        "thumbnail": "thumb.png",
    }
    with open(os.path.join(out_dir, "hair_meta.json"), "w") as fh:
        json.dump(meta, fh, indent=1, sort_keys=True)
    with open(os.path.join(out_dir, "chains.json"), "w") as fh:
        json.dump([{"name": c["name"], "joints": c["joints"]} for c in chains], fh, indent=1)
    log("[lumina] extract-hair %s: %d meshes, %d joints, %d spring chains, %s (%.2f face widths), face width %.4f m"
        % (hair_id, len(hair_nodes), len(joints), len(chains), meta["length"], drop, metrics["face_width"]))
    return meta


def load_hair_bundle(path: str, cache_dir: Optional[str] = None, log: Callable[[str], None] = print) -> str:
    """A hair bundle dir for `path`: the dir itself, the dir of a hair.glb, or a VRM extracted on
    the fly into `cache_dir`."""
    if os.path.isdir(path) and os.path.isfile(os.path.join(path, "hair_meta.json")):
        return path
    if os.path.basename(path) == "hair.glb" and os.path.isfile(os.path.join(os.path.dirname(path), "hair_meta.json")):
        return os.path.dirname(path)
    if os.path.isfile(path) and path.lower().endswith((".vrm", ".glb", ".gltf")):
        hid = re.sub(r"[^A-Za-z0-9_]", "_", os.path.splitext(os.path.basename(path))[0]).lower()
        out = os.path.join(cache_dir or tempfile.mkdtemp(prefix="lumina_hair_"), hid)
        if not (os.path.isfile(os.path.join(out, "hair_meta.json"))
                and json.load(open(os.path.join(out, "hair_meta.json")))["source"]["sha256"] == _sha256(path)):
            extract_hair(path, hid, out, log=log)
        return out
    raise ManifestError("hair source %s is neither a hair bundle nor a VRM" % path)


# ---------------------------------------------------------------------------- grafting

def _drop_spring_groups(doc: Dict[str, Any], version: int, touched: Set[int]) -> List[int]:
    """Remove the base's spring groups that move any of `touched` joints; return the collider
    group indices they used (the swapped-in hair inherits them)."""
    cols: List[int] = []
    if version == 0:
        sa = doc.get("extensions", {}).get("VRM", {}).get("secondaryAnimation", {})
        keep = []
        for grp in sa.get("boneGroups", []):
            roots = []
            for r in grp.get("bones", []):
                chain = subtree(doc, int(r))
                if touched.intersection(chain):
                    cols += [c for c in grp.get("colliderGroups", []) if c not in cols]
                else:
                    roots.append(r)
            if roots:
                g2 = dict(grp)
                g2["bones"] = roots
                keep.append(g2)
        if sa:
            sa["boneGroups"] = keep
    else:
        sb = doc.get("extensions", {}).get("VRMC_springBone", {})
        keep = []
        for sp in sb.get("springs", []):
            if touched.intersection(int(j["node"]) for j in sp.get("joints", [])):
                cols += [c for c in sp.get("colliderGroups", []) if c not in cols]
            else:
                keep.append(sp)
        if sb:
            sb["springs"] = keep
    return cols


def _head_collider_groups(doc: Dict[str, Any], version: int, head_set: Set[int]) -> List[int]:
    if version == 0:
        groups = doc.get("extensions", {}).get("VRM", {}).get("secondaryAnimation", {}).get("colliderGroups", [])
        return [i for i, cg in enumerate(groups) if int(cg.get("node", -1)) in head_set]
    sb = doc.get("extensions", {}).get("VRMC_springBone", {})
    cols = sb.get("colliders", [])
    out = []
    for i, cg in enumerate(sb.get("colliderGroups", [])):
        if any(int(cols[c]["node"]) in head_set for c in cg.get("colliders", []) if c < len(cols)):
            out.append(i)
    return out


def graft_hair(app: DocAppender, parsed: Dict[str, Any], bundle_dir: str, scale: float = 1.0,
               offset: Sequence[float] = (0.0, 0.0, 0.0), hair_match: str = DEFAULT_HAIR_MATCH,
               face_match: str = DEFAULT_FACE_MATCH, log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Replace the base's hair with a hair bundle, in place on `app` (see module doc)."""
    doc = app.doc
    g = app.gltf()
    version = parsed["version"]
    world = g.node_world_matrices()
    head = int(parsed["humanoid"]["head"])
    meta = json.load(open(os.path.join(bundle_dir, "hair_meta.json")))
    hg = Gltf.load(os.path.join(bundle_dir, "hair.glb"))

    # 1. the base's own hair goes, with the spring groups that moved it
    old_hair = [ni for ni in _mesh_nodes(doc) if is_part_mesh(doc, ni, hair_match)]
    metrics = face_metrics(g, head, world, face_match, exclude=old_hair)
    touched: Set[int] = set()
    for ni in old_hair:
        for pr in read_prims_world(g, ni, world):
            touched.update(int(x) for x in np.unique(pr["joints"][pr["weights"] > 0]))
    touched.discard(head)
    for ni in old_hair:
        doc["nodes"][ni].pop("mesh", None)
        doc["nodes"][ni].pop("skin", None)
    col_groups = _drop_spring_groups(doc, version, touched)
    if not col_groups:
        col_groups = _head_collider_groups(doc, version, set(subtree(doc, head)))

    # 2. placement: hair frame (+Z, head at origin) -> base source frame at the head bone
    conj = _F if version == 0 else np.eye(4)
    s = metrics["face_width"] / max(float(meta["frame"]["face_width"]), 1e-6) * float(scale)
    off = conj[:3, :3] @ np.asarray(offset, dtype=np.float64)
    place = _translate(world[head][:3, 3] + off) @ conj @ _scale(s)

    hw = hg.node_world_matrices()
    hjoints = [int(j) for j in hg.doc["skins"][0]["joints"]]
    root = hjoints[0]
    new_index: Dict[int, int] = {root: head}
    new_world: Dict[int, np.ndarray] = {root: world[head]}
    base_names = {n.get("name") for n in doc["nodes"]}
    for hj in subtree(hg.doc, root):
        if hj == root or hj not in hjoints:
            continue
        w = _strip_scale(place @ hw[hj] @ conj)
        name = hg.doc["nodes"][hj].get("name") or "hair_joint_%d" % hj
        while name in base_names:
            name = "graft_" + name
        base_names.add(name)
        new_index[hj] = len(doc["nodes"])
        new_world[hj] = w
        doc["nodes"].append({"name": name})
    hparents = _parents(hg.doc)
    for hj, ni in new_index.items():
        if hj == root:
            continue
        p = hparents[hj]
        _set_local(doc["nodes"][ni], np.linalg.inv(new_world[p]) @ new_world[hj])
        doc["nodes"][new_index[p]].setdefault("children", []).append(ni)

    # 3. materials and textures
    doc.setdefault("materials", [])
    doc.setdefault("textures", [])
    doc.setdefault("samplers", []).append({"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497})
    sampler = len(doc["samplers"]) - 1
    hid = meta["id"]

    def add_texture(png: bytes, name: str) -> int:
        doc["textures"].append({"source": app.image(png, name), "sampler": sampler})
        return len(doc["textures"]) - 1

    mat_map = {}
    for mi, m in enumerate(hg.doc.get("materials", [])):
        mat_map[mi] = len(doc["materials"])
        doc["materials"].append(_copy_material(hg, mi, "%s%s__%s" % (GRAFT_HAIR_PREFIX, hid, m.get("name") or mi),
                                               None, add_texture))
        if version == 0 and doc.get("extensions", {}).get("VRM", {}).get("materialProperties") is not None:
            doc["extensions"]["VRM"]["materialProperties"].append(
                {"name": doc["materials"][-1]["name"], "shader": "VRM_USE_GLTFSHADER"})

    # 4. the hair mesh, skinned to the base head + the grafted joints
    joint_order = [new_index[j] for j in hjoints]
    skin_ibm = np.stack([np.linalg.inv(new_world[j]).T.reshape(16) for j in hjoints])
    doc.setdefault("skins", []).append({"joints": joint_order, "skeleton": head,
                                        "inverseBindMatrices": app.accessor(skin_ibm.astype(np.float32), None,
                                                                            type_override="MAT4")})
    prims = []
    for p in hg.doc["meshes"][0]["primitives"]:
        a = p["attributes"]
        pos = hg.read_accessor(a["POSITION"]).astype(np.float64)        # bind == hair frame
        pos = pos @ place[:3, :3].T + place[:3, 3]
        nrm = hg.read_accessor(a["NORMAL"]).astype(np.float64) @ conj[:3, :3].T
        attrs = {"POSITION": app.accessor(pos, bounds=True), "NORMAL": app.accessor(nrm),
                 "TEXCOORD_0": app.accessor(hg.read_accessor(a["TEXCOORD_0"]).astype(np.float32)),
                 "JOINTS_0": app.accessor(hg.read_accessor(a["JOINTS_0"]).astype(np.uint16)),
                 "WEIGHTS_0": app.accessor(hg.read_accessor(a["WEIGHTS_0"]).astype(np.float32))}
        prim = {"attributes": attrs, "mode": 4,
                "indices": app.accessor(hg.read_accessor(p["indices"]).astype(np.uint32), ELEMENT_ARRAY_BUFFER)}
        if "material" in p:
            prim["material"] = mat_map[p["material"]]
        prims.append(prim)
    doc.setdefault("meshes", []).append({"name": "%s%s" % (GRAFT_HAIR_PREFIX, hid), "primitives": prims})
    doc["nodes"].append({"name": "%s%s" % (GRAFT_HAIR_PREFIX, hid), "mesh": len(doc["meshes"]) - 1,
                         "skin": len(doc["skins"]) - 1})
    doc["scenes"][doc.get("scene", 0)]["nodes"].append(len(doc["nodes"]) - 1)

    # 5. the hair's springs, re-declared in the base's own VRM extension
    by_name = {hg.doc["nodes"][j].get("name"): j for j in hjoints}
    added = 0
    for ch in meta.get("springs", []):
        js = [new_index[by_name[n]] for n in ch["joints"] if n in by_name and by_name[n] in new_index]
        if not js:
            continue
        st = ch["joint_settings"]
        gdir = [conj[:3, :3] @ np.asarray(x.get("gravity_dir", [0, -1, 0]), dtype=np.float64) for x in st]
        if version == 0:
            sa = doc.setdefault("extensions", {}).setdefault("VRM", {}).setdefault("secondaryAnimation", {})
            sa.setdefault("boneGroups", []).append({
                "comment": "%s%s_%s" % (GRAFT_HAIR_PREFIX, hid, ch["name"]), "bones": [js[0]],
                "stiffiness": float(st[0]["stiffness"]), "gravityPower": float(st[0]["gravity_power"]),
                "gravityDir": {"x": float(gdir[0][0]), "y": float(gdir[0][1]), "z": float(gdir[0][2])},
                "dragForce": float(st[0]["drag"]), "hitRadius": float(st[0]["hit_radius"]) * s,
                "colliderGroups": list(col_groups), "center": -1})
        else:
            sb = doc.setdefault("extensions", {}).setdefault("VRMC_springBone", {"specVersion": "1.0"})
            sb.setdefault("springs", []).append({
                "name": "%s%s_%s" % (GRAFT_HAIR_PREFIX, hid, ch["name"]),
                "joints": [{"node": j, "stiffness": float(x["stiffness"]), "gravityPower": float(x["gravity_power"]),
                            "gravityDir": [float(v) for v in d], "dragForce": float(x["drag"]),
                            "hitRadius": float(x["hit_radius"]) * s} for j, x, d in zip(js, st, gdir)],
                "colliderGroups": list(col_groups)})
        added += 1
    log("[lumina] hair %s grafted onto the head: scale %.3f (face widths %.4f / %.4f x %.2f), %d joints, "
        "%d spring chains, base hair removed from %d meshes" % (hid, s, metrics["face_width"],
                                                                meta["frame"]["face_width"], scale, len(new_index) - 1,
                                                                added, len(old_hair)))
    return {"hair_id": hid, "scale": round(s, 6), "springs": added, "removed_meshes": len(old_hair),
            "source": meta["source"]}


def graft_outfit(app: DocAppender, parsed: Dict[str, Any], donor_path: str, match: str,
                 log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Swap the base's outfit for a donor VRM's: the base meshes matching `match` go, the donor's
    meshes matching it come in, rebound bone by bone onto the base skeleton through the shared
    humanoid names (v' = sum_j w_j W_base(j) W_donor(j)^-1 v, the donor's non-humanoid joints folding
    into their nearest humanoid ancestor). Works between bases of similar build; secondary cloth
    springs of the donor are not carried (the garment follows the body rigidly)."""
    doc = app.doc
    g = app.gltf()
    world = g.node_world_matrices()
    dg = Gltf.load(donor_path)
    dparsed = parse_vrm(dg)
    dworld = dg.node_world_matrices()
    conj = (_F if dparsed["version"] == 0 else np.eye(4)) @ (_F if parsed["version"] == 0 else np.eye(4))
    bh, dh = parsed["humanoid"], dparsed["humanoid"]
    bone_of_donor = {int(n): k for k, n in dh.items()}
    dpar = _parents(dg.doc)

    def humanoid_ancestor(n: int) -> Optional[str]:
        while n is not None:
            if n in bone_of_donor and bone_of_donor[n] in bh:
                return bone_of_donor[n]
            n = dpar.get(n)
        return None

    old = [ni for ni in _mesh_nodes(doc) if is_part_mesh(doc, ni, match)]
    for ni in old:
        doc["nodes"][ni].pop("mesh", None)
        doc["nodes"][ni].pop("skin", None)
    bones = sorted({k for k in bh})
    jidx = {k: i for i, k in enumerate(bones)}
    retarget = {}
    for k in bones:
        if k in dh:
            retarget[k] = world[int(bh[k])] @ np.linalg.inv(conj @ dworld[int(dh[k])] @ conj) @ conj
    rstack = np.stack([retarget.get(k, np.eye(4)) for k in bones])
    ibm = np.stack([np.linalg.inv(world[int(bh[k])]).T.reshape(16) for k in bones])
    doc.setdefault("skins", []).append({"joints": [int(bh[k]) for k in bones],
                                        "inverseBindMatrices": app.accessor(ibm.astype(np.float32), None,
                                                                            type_override="MAT4")})
    skin = len(doc["skins"]) - 1
    doc.setdefault("materials", [])
    doc.setdefault("textures", [])
    doc.setdefault("samplers", []).append({"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497})
    sampler = len(doc["samplers"]) - 1
    tints = _mtoon_colors(dg.doc) if dparsed["version"] == 0 else {}
    stem = re.sub(r"[^A-Za-z0-9_]", "_", os.path.splitext(os.path.basename(donor_path))[0])

    def add_texture(png: bytes, name: str) -> int:
        doc["textures"].append({"source": app.image(png, name), "sampler": sampler})
        return len(doc["textures"]) - 1

    mat_map: Dict[int, int] = {}
    count = 0
    for ni in [n for n in _mesh_nodes(dg.doc) if is_part_mesh(dg.doc, n, match)]:
        prims = []
        for pr in merge_by_material(read_prims_world(dg, ni, dworld)):
            uniq = {int(x): jidx.get(humanoid_ancestor(int(x)) or "hips", jidx.get("hips", 0))
                    for x in np.unique(pr["joints"])}
            hb = np.vectorize(uniq.get)(pr["joints"]).astype(np.int64)
            m = np.einsum("vk,vkab->vab", pr["weights"], rstack[hb])
            pos = np.einsum("vab,vb->va", m[:, :3, :3], pr["pos"]) + m[:, :3, 3]
            nrm = np.einsum("vab,vb->va", m[:, :3, :3], pr["nrm"])
            nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
            keep = {i: i for i in range(len(bones))}
            jw, ww = _remap_weights(hb, pr["weights"], keep, jidx.get("hips", 0))
            mi = pr["material"]
            if mi is not None and mi not in mat_map:
                mname = dg.doc["materials"][mi].get("name") or "outfit_%d" % mi
                mat_map[mi] = len(doc["materials"])
                doc["materials"].append(_copy_material(dg, mi, "%s%s__%s" % (GRAFT_OUTFIT_PREFIX, stem, mname),
                                                       tints.get(mname), add_texture))
            prim = {"attributes": {"POSITION": app.accessor(pos, bounds=True), "NORMAL": app.accessor(nrm),
                                   "TEXCOORD_0": app.accessor(pr["uv"].astype(np.float32)),
                                   "JOINTS_0": app.accessor(jw), "WEIGHTS_0": app.accessor(ww)},
                    "indices": app.accessor(pr["tris"].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER), "mode": 4}
            if mi is not None:
                prim["material"] = mat_map[mi]
            prims.append(prim)
        doc.setdefault("meshes", []).append({"name": "%s%s" % (GRAFT_OUTFIT_PREFIX, stem), "primitives": prims})
        doc["nodes"].append({"name": "%s%s_%d" % (GRAFT_OUTFIT_PREFIX, stem, count), "mesh": len(doc["meshes"]) - 1,
                             "skin": skin})
        doc["scenes"][doc.get("scene", 0)]["nodes"].append(len(doc["nodes"]) - 1)
        count += 1
    log("[lumina] outfit from %s: %d meshes in, %d base meshes out" % (os.path.basename(donor_path), count, len(old)))
    return {"source": os.path.basename(donor_path), "sha256": _sha256(donor_path), "meshes": count,
            "removed_meshes": len(old)}


# ---------------------------------------------------------------------------- fitted garments

GRAFT_GARMENT_PREFIX = "graft_garment__"


def hide_materials(app: DocAppender, pattern: str, log: Callable[[str], None] = print) -> int:
    """Remove every primitive whose material name matches `pattern` (the base's own clothes when a
    fitted outfit replaces them); meshes keep their other primitives (skin, face)."""
    rx = re.compile(pattern)
    mats = app.doc.get("materials", [])
    removed = 0
    for mesh in app.doc.get("meshes", []):
        keep = [p for p in mesh["primitives"]
                if p.get("material") is None or not rx.search(mats[p["material"]].get("name") or "")]
        removed += len(mesh["primitives"]) - len(keep)
        mesh["primitives"] = keep
    for node in app.doc.get("nodes", []):
        if "mesh" in node and not app.doc["meshes"][node["mesh"]]["primitives"]:
            node.pop("mesh")
            node.pop("skin", None)
    log("[lumina] hid %d base primitives matching %r" % (removed, pattern))
    return removed


def _cover_leg_skin(app, hum):
    """Exclude underlying leg triangles from a compiled full-length outfit."""
    g = app.gltf()
    legs = {hum[side+part] for side in ("left", "right") for part in ("UpperLeg","LowerLeg")}
    for node in app.doc["nodes"]:
        if "mesh" not in node or "skin" not in node:
            continue
        joints = np.array(app.doc["skins"][node["skin"]]["joints"])
        for prim in app.doc["meshes"][node["mesh"]]["primitives"]:
            attr = prim["attributes"]
            if ("indices" not in prim or "JOINTS_0" not in attr or "material" not in prim
                    or prim.get("mode",4) != 4):
                continue
            name = app.doc["materials"][prim["material"]].get("name","")
            if not re.search(r"body.*skin|skin.*body", name, re.I):
                continue
            bones = joints[g.read_accessor(attr["JOINTS_0"]).astype(int)]
            weights = g.read_accessor(attr["WEIGHTS_0"]).astype(float)
            share = (weights*np.isin(bones,list(legs))).sum(1)/np.maximum(weights.sum(1),1e-8)
            triangles = g.read_accessor(prim["indices"]).reshape(-1,3)
            keep = share[triangles].mean(1) < .15
            if keep.all():
                continue
            if not keep.any():
                raise ManifestError("leg coverage requires a shared torso and leg skin primitive")
            prim["indices"] = app.accessor(triangles[keep].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER)


def _never_seen(gg: Gltf, conj: np.ndarray, shoulder: float):
    """For a character whose garments name the one worn over the rest (`lumina_over`): which points of an inner layer lie well under
    it, up to the shoulders. Both layers bend when an arm crosses the chest, and the inner one comes out behind the shoulder."""
    over = gg.doc.get("extras", {}).get("lumina_over")
    mesh = next((m for m in gg.doc["meshes"] if m["name"] == "drawn_%s" % over), None) if over else None
    if mesh is None:
        return lambda V, F, edge=0.0: np.zeros(len(V), bool)
    from .outfit_check import Pair
    p = mesh["primitives"][0]
    C, T = gg.read_accessor(p["attributes"]["POSITION"]).astype(float) @ conj[:3, :3].T, gg.read_accessor(p["indices"]).reshape(-1, 3)
    waist = shoulder - 0.36                                   # below it the coat swings free and may show what it covers

    # how far to the side the open front reaches above the waist: a coat worn wide open shows more of what is under it
    rim = _openings(C, T)
    front = rim[(rim[:, 1] > waist) & (rim[:, 1] < shoulder + 0.06) & (np.abs(rim[:, 0]) < 0.14) & (rim[:, 2] > np.median(C[:, 2]))]
    wide = float(np.percentile(np.abs(front[:, 0]), 95)) if len(front) > 20 else 0.0
    beside, armpit = max(0.085, wide + 0.035), max(0.115, min(wide + 0.060, 0.150))

    reach = float(np.abs(C[C[:, 1] > waist, 0]).max()) - 0.05

    def unseen(V, F, edge=0.045):
        aside = np.abs(V[:, 0])
        # at the armpits, all of it; but past the end of a short sleeve the arm is bare
        under = Pair(V, F, C, T, edge=edge).under | (Pair(V, F, C, T, edge=0.0).under & (aside > armpit) & (aside < reach))
        return under & (aside > beside) & (V[:, 1] > waist)      # behind an open collar it is seen
    return unseen


def _openings(P: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Points on the edges where a garment ends: neck, armholes, hems. A closed, two-walled piece has none."""
    _, weld = np.unique(np.round(P * 1e4).astype(np.int64), axis=0, return_inverse=True)
    weld = np.asarray(weld).reshape(-1)
    F = weld[T]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
    e, count = np.unique(np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1), axis=0, return_counts=True)
    at = np.zeros((weld.max() + 1, 3))
    at[weld] = P
    return at[np.unique(e[count == 1])]


def _glove_hands(app: DocAppender, hum: Dict[str, int], colour) -> int:
    """Whole gloves for a base whose hands are one mesh with its skin: the triangles of hands and fingers get a cloth material of their own in the leather's colour."""
    doc, g, made = app.doc, app.gltf(), 0
    if any(re.search(r"(?i)glove", m.get("name", "")) and not m["name"].startswith(GRAFT_GARMENT_PREFIX) for m in doc.get("materials", [])):
        return 0                                              # this base has gloves already, and they have been coloured
    own = {k for s in ("leftHand", "rightHand") if s in hum for k in subtree(doc, hum[s])}
    leather = None
    for node in doc["nodes"]:
        if "mesh" not in node or "skin" not in node:
            continue
        joints, more = np.array(doc["skins"][node["skin"]]["joints"]), []
        for prim in doc["meshes"][node["mesh"]]["primitives"]:
            name = doc["materials"][prim["material"]].get("name", "") if "material" in prim else ""
            if not re.search(r"body.*skin|skin.*body", name, re.I) or "JOINTS_0" not in prim["attributes"]:
                continue
            tri = g.read_accessor(prim["indices"]).reshape(-1, 3)
            owner = joints[g.read_accessor(prim["attributes"]["JOINTS_0"]).astype(int)]
            hand = (g.read_accessor(prim["attributes"]["WEIGHTS_0"]) * np.isin(owner, list(own))).sum(1) > 0.5
            on = hand[tri].all(1)
            if not on.any() or on.all():
                continue
            if leather is None:
                leather = len(doc["materials"])
                doc["materials"].append({"name": "hands_glove_CLOTH", "pbrMetallicRoughness": {
                    "baseColorFactor": [float(v) for v in _srgb_to_lin(np.asarray(colour, float) / 255)] + [1.0], "metallicFactor": 0.0, "roughnessFactor": 0.9}})
                props = doc.get("extensions", {}).get("VRM", {}).get("materialProperties")
                if props is not None:
                    props.append({"name": "hands_glove_CLOTH", "shader": "VRM_USE_GLTFSHADER"})
            prim["indices"] = app.accessor(tri[~on].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER)
            more.append({**prim, "indices": app.accessor(tri[on].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER), "material": leather})
            made += int(on.sum())
        doc["meshes"][node["mesh"]]["primitives"].extend(more)
    return made


def _above_collar(skin: np.ndarray, cloth: np.ndarray, neck: np.ndarray) -> np.ndarray:
    """Skin of the neck higher than the cloth that stands round it, looked at direction by direction."""
    def around(P):
        d = P - neck
        return np.arctan2(d[:, 0], d[:, 2]), np.hypot(d[:, 0], d[:, 2])
    out = np.zeros(len(skin), bool)
    a, r = around(cloth)
    near = (r < 0.13) & (np.abs(cloth[:, 1] - neck[1]) < 0.16)
    sa, sr = around(skin)
    look = (sr < 0.10) & (skin[:, 1] > neck[1] - 0.05)
    if not near.any() or not look.any():
        return out
    a, y = a[near], cloth[near, 1]
    way = np.linspace(-np.pi, np.pi, 37)
    top = np.array([max(y[np.abs((a - w + np.pi) % (2 * np.pi) - np.pi) < 0.17], default=-np.inf) for w in way])
    out[look] = skin[look, 1] > np.interp(sa[look], way, np.where(np.isfinite(top), top, neck[1] - 0.05)) - 0.006
    return out


def _hide_covered_skin(app: DocAppender, hum: Dict[str, int], gg: Gltf, conj: np.ndarray) -> int:
    """Drop the character's skin under a drawn garment: triangles well inside a piece named in `lumina_covers`, or
    moved by a bone named there. Skin that is not there cannot poke through in a move."""
    from scipy.spatial import cKDTree
    covers = gg.doc.get("extras", {}).get("lumina_covers", [])
    pieces, bones = [c for c in covers if c not in hum], {hum[c] for c in covers if c in hum}
    for n in list(bones):                                     # and the unnamed joints past them, such as a toe's end
        bones |= {k for k in subtree(app.doc, n) if k not in hum.values()}
    P, N, ends = [], [], []
    for node in gg.doc["nodes"]:
        if "mesh" in node and gg.doc["meshes"][node["mesh"]]["name"] in {"drawn_" + c for c in pieces}:
            a = gg.doc["meshes"][node["mesh"]]["primitives"][0]["attributes"]
            ends.append(_openings(gg.read_accessor(a["POSITION"]).astype(float), gg.read_accessor(gg.doc["meshes"][node["mesh"]]["primitives"][0]["indices"]).reshape(-1, 3)) @ conj[:3, :3].T)
            P.append(gg.read_accessor(a["POSITION"]).astype(float) @ conj[:3, :3].T)
            N.append(gg.read_accessor(a["NORMAL"]).astype(float) @ conj[:3, :3].T)
    tree = cKDTree(np.concatenate(P)) if P else None
    normals = np.concatenate(N) if N else None
    # an arm that comes out of a sleeveless vest, a neck out of its collar: past the cloth's own edge nothing is covered.
    # Under a coat with sleeves those edges are covered themselves, all but the one round the neck.
    ends = np.concatenate(ends) if ends else np.zeros((0, 3))
    if gg.doc["extras"].get("lumina_over") and len(ends):
        ends = ends[(np.abs(ends[:, 0]) < 0.085) & (ends[:, 1] > np.percentile(ends[:, 1], 99) - 0.06)]
    edge = cKDTree(ends) if len(ends) else None
    g = app.gltf()
    world = g.node_world_matrices()
    unseen = _never_seen(gg, conj, float(world[hum["leftUpperArm"]][1, 3])) if "leftUpperArm" in hum else None
    # a robe that hides the thighs hides the shins too, all but what shows below its hem in a step
    hem, over = None, gg.doc["extras"].get("lumina_over")
    if over and {"leftUpperLeg", "rightUpperLeg"} <= set(covers) and "leftLowerLeg" not in covers and {"leftLowerLeg", "rightLowerLeg"} <= set(hum):
        for mesh in gg.doc["meshes"]:
            if mesh["name"] == "drawn_" + over:
                hem = float(np.percentile(gg.read_accessor(mesh["primitives"][0]["attributes"]["POSITION"])[:, 1], 0.5))
    gone, empty = 0, []
    for ni, node in enumerate(app.doc["nodes"]):
        if "mesh" not in node or "skin" not in node:
            continue
        joints = np.array(app.doc["skins"][node["skin"]]["joints"])
        for prim, src in zip(app.doc["meshes"][node["mesh"]]["primitives"], read_prims_world(g, ni, world)):
            name = app.doc["materials"][prim["material"]].get("name", "") if "material" in prim else ""
            if not re.search(r"body.*skin|skin.*body", name, re.I):
                continue
            tri = src["tris"].reshape(-1, 3)
            under = np.zeros(len(src["pos"]), bool)
            if tree is not None:
                d, i = tree.query(src["pos"], k=6)
                depth = ((src["pos"][:, None] - tree.data[i]) * normals[i]).sum(-1)
                # skin that all but touches the cloth from below comes through it in a move: under a garment whose edges are known it goes too
                inside = (np.median(depth, 1) < (0.004 if edge is not None else -0.002)) & (d[:, 0] < 0.09)
                if edge is not None:
                    # a vest alone is looked into at the armhole and the neck; under a coat the coat closes that view
                    past = edge.query(tree.data[i[:, 0]])[0] <= (0.045 if gg.doc["extras"].get("lumina_coatless") else 0.022)
                    if gg.doc["extras"].get("lumina_over"):   # a collar stands round the neck: skin shows above it, never below
                        past &= src["pos"][:, 1] > np.median(edge.data[:, 1]) - 0.012
                    inside &= ~past
                if "neck" in hum:                             # a standing collar has two walls and so no open edge: what rises out of it is seen all the same
                    inside &= ~_above_collar(src["pos"], tree.data, world[hum["neck"]][:3, 3])
                # a collar that stands behind the head is near it and covers none of it. (Outfits without
                # this mark, and those with a coat, keep the plain rule.)
                if "head" in hum and gg.doc["extras"].get("lumina_coatless"):
                    skull = joints[g.read_accessor(prim["attributes"]["JOINTS_0"]).astype(int)] == hum["head"]
                    inside &= (g.read_accessor(prim["attributes"]["WEIGHTS_0"]) * skull).sum(1) < 0.5
                under |= inside
            if bones:
                owner = joints[g.read_accessor(prim["attributes"]["JOINTS_0"]).astype(int)]
                under |= (g.read_accessor(prim["attributes"]["WEIGHTS_0"]) * np.isin(owner, list(bones))).sum(1) > 0.6
                if gg.doc["extras"].get("lumina_over") and {hum.get("leftUpperArm"), hum.get("rightUpperArm")} <= bones:
                    # under a coat with sleeves the shoulders and armpits go too; the neck beside them stays
                    more = bones | {hum[b] for b in ("upperChest", "leftShoulder", "rightShoulder") if b in hum}
                    under |= ((g.read_accessor(prim["attributes"]["WEIGHTS_0"]) * np.isin(owner, list(more))).sum(1) > 0.6) & (np.abs(src["pos"][:, 0]) > 0.085)
            if hem is not None:
                owner = joints[g.read_accessor(prim["attributes"]["JOINTS_0"]).astype(int)]
                shin = (g.read_accessor(prim["attributes"]["WEIGHTS_0"]) * np.isin(owner, [hum[b] for b in ("leftLowerLeg", "rightLowerLeg")])).sum(1) > 0.6
                under |= shin & (src["pos"][:, 1] > hem + 0.2)
            keep = ~under[tri].all(1)
            if unseen is not None:                            # a body's triangles are large: two corners of three will do
                keep &= (under | unseen(src["pos"], tri, 0.02))[tri].sum(1) < 2
            if keep.all():
                continue
            gone += int((~keep).sum())
            if not keep.any():                                # all of it, such as a base whose feet are a part of their own
                empty.append((node["mesh"], prim))
                continue
            prim["indices"] = app.accessor(tri[keep].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER)
    for mesh, prim in empty:
        left = [p for p in app.doc["meshes"][mesh]["primitives"] if p is not prim]
        if left:
            app.doc["meshes"][mesh]["primitives"] = left
    return gone


def _garment_springs(app: DocAppender, parsed: Dict[str, Any], gg: Gltf, world: List[np.ndarray], conj: np.ndarray,
                     hum: Dict[str, int]) -> int:
    """Add a drawn garment's own spring joints under the bones they hang from, and declare them to the VRM extension."""
    extras = gg.doc.get("extras", {})
    doc = app.doc
    at = {n["name"]: np.asarray(n.get("translation", [0, 0, 0]), float) for n in gg.doc["nodes"]}

    def child(parent: int, name: str, spot: np.ndarray) -> int:
        m = np.eye(4)
        m[:3, 3] = conj[:3, :3] @ spot
        doc["nodes"].append({"name": name.replace(":", "_")})
        n = len(doc["nodes"]) - 1
        doc["nodes"][parent].setdefault("children", []).append(n)
        world.append(m)
        _set_local(doc["nodes"][n], np.linalg.inv(world[parent]) @ m)
        return n

    old = parsed["version"] == 0
    ext = doc.setdefault("extensions", {})
    legs: Dict[int, List[Dict[str, Any]]] = {}
    for c in extras.get("lumina_colliders", []):
        node = hum[c["bone"]]
        spot = np.linalg.inv(world[node]) @ np.r_[conj[:3, :3] @ np.asarray(c["at"], float), 1]
        legs.setdefault(node, []).append({"offset": [float(v) for v in spot[:3]], "radius": float(c["radius"])})
    if old:
        sa = ext.setdefault("VRM", {}).setdefault("secondaryAnimation", {})
        groups = sa.setdefault("colliderGroups", [])
        ids = []
        for node, cs in legs.items():
            groups.append({"node": node, "colliders": [{"offset": dict(zip("xyz", c["offset"])), "radius": c["radius"]} for c in cs]})
            ids.append(len(groups) - 1)
    else:
        sb = ext.setdefault("VRMC_springBone", {"specVersion": "1.0"})
        cols, groups = sb.setdefault("colliders", []), sb.setdefault("colliderGroups", [])
        ids = []
        for node, cs in legs.items():
            first = len(cols)
            cols += [{"node": node, "shape": {"sphere": {"offset": c["offset"], "radius": c["radius"]}}} for c in cs]
            groups.append({"colliders": list(range(first, len(cols)))})
            ids.append(len(groups) - 1)
    for chain in extras["lumina_chains"]:
        chain_ids = ids if chain.get("leg_collision", True) else []
        parent, line = hum[chain["parent"]], []
        for name in chain["joints"]:
            parent = child(parent, name, at[name])
            hum[name] = parent
            line.append(parent)
        if old:
            sa.setdefault("boneGroups", []).append({
                "comment": chain["name"], "stiffiness": chain["stiffness"], "gravityPower": chain["gravity_power"],
                "gravityDir": {"x": 0, "y": -1, "z": 0}, "dragForce": chain["drag"], "center": -1, "hitRadius": chain["hit_radius"],
                "bones": [line[0]], "colliderGroups": chain_ids})
        else:
            sb.setdefault("springs", []).append({"name": chain["name"], "colliderGroups": chain_ids, "joints": [
                {"node": n, "stiffness": chain["stiffness"], "gravityPower": chain["gravity_power"], "gravityDir": [0, -1, 0],
                 "dragForce": chain["drag"], "hitRadius": chain["hit_radius"]} for n in line]})
    for f in extras.get("lumina_follows", []):                # declared in the document itself: older avatars know no constraints
        hum[f["joint"]] = child(hum[f["parent"]], f["joint"], at[f["joint"]])
        doc.setdefault("extras", {}).setdefault("lumina_follows", []).append(
            {"bone": doc["nodes"][hum[f["joint"]]]["name"], "source": doc["nodes"][hum[f["source"]]]["name"], "type": "swing" if f.get("strapped") else "rotation", "weight": float(f["share"]), "axis": "X",
             "fitted": f.get("fitted", [0, 0, 0, 1])})
    return len(extras["lumina_chains"])


def graft_garments(app: DocAppender, parsed: Dict[str, Any], path: str, log: Callable[[str], None] = print,
                   rigid: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Add fitted garments (scripts/parts/fit_garment.py output: skinned meshes in Lumina's frame and
    the base's rest pose, joints named by humanoid bone) to the base, bound to its own skeleton."""
    doc = app.doc
    gg = Gltf.load(path)
    world = app.gltf().node_world_matrices()
    conj = _F if parsed["version"] == 0 else np.eye(4)
    hum = {k: int(v) for k, v in parsed["humanoid"].items()}
    if gg.doc.get("extras",{}).get("lumina_covered_legs") is True:
        _cover_leg_skin(app, hum)
    hands = gg.doc.get("extras", {}).get("lumina_hands")
    if hands:                                                 # the character's own gloved hands, in the drawn cuffs' leather
        for i, mat in enumerate(doc.get("materials", [])):
            if re.search(r"(?i)glove", mat.get("name", "")) and not mat["name"].startswith(GRAFT_GARMENT_PREFIX):
                pbr = mat.setdefault("pbrMetallicRoughness", {})
                pbr["baseColorFactor"] = [float(v) for v in _srgb_to_lin(np.asarray(hands, float) / 255)] + [1.0]
                pbr.pop("baseColorTexture", None)
                props = doc.get("extensions", {}).get("VRM", {}).get("materialProperties") or []
                if i < len(props):
                    props[i].setdefault("vectorProperties", {})["_Color"] = [float(v) / 255 for v in hands] + [1.0]
                    props[i].get("textureProperties", {}).pop("_MainTex", None)
    if gg.doc.get("extras", {}).get("lumina_covers"):
        log("[lumina] hid %d skin triangles under %s" % (_hide_covered_skin(app, hum, gg, conj), os.path.basename(path)))
    if hands and gg.doc["extras"].get("lumina_whole_gloves"):
        log("[lumina] gloved the character's own hands: %d triangles" % _glove_hands(app, hum, hands))
    if gg.doc.get("extras", {}).get("lumina_chains") or gg.doc.get("extras", {}).get("lumina_follows"):
        _garment_springs(app, parsed, gg, world, conj, hum)
    gskin = gg.doc["skins"][0]
    names = [gg.doc["nodes"][j].get("name") for j in gskin["joints"]]
    # Explicit secondary bindings can only target a declared spring driver.
    for chain in parsed.get("springs", []):
        for idx in chain["joints"][:-1]:
            label = doc["nodes"][idx].get("name")
            if label and "spring:"+label in names:
                key = "spring:"+label
                if key in hum and hum[key] != idx:
                    raise ManifestError("ambiguous garment spring %s" % label)
                hum[key] = idx
    missing = [n for n in names if n not in hum]
    if missing:
        raise ManifestError("%s: joints %s are not humanoid bones or declared spring drivers of the base" % (path, ", ".join(missing[:5])))
    joints = [hum[n] for n in names]
    ibm = np.stack([np.linalg.inv(world[j]).T.reshape(16) for j in joints])
    doc.setdefault("skins", []).append({"joints": joints, "inverseBindMatrices": app.accessor(ibm.astype(np.float32), None,
                                                                                          type_override="MAT4")})
    skin = len(doc["skins"]) - 1
    doc.setdefault("materials", [])
    doc.setdefault("textures", [])
    doc.setdefault("samplers", []).append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})
    sampler = len(doc["samplers"]) - 1

    def add_texture(png: bytes, name: str) -> int:
        doc["textures"].append({"source": app.image(png, name), "sampler": sampler})
        return len(doc["textures"]) - 1

    stem = re.sub(r"[^A-Za-z0-9_]", "_", os.path.splitext(os.path.basename(path))[0])
    out = []
    bindings = {}
    for ni, node in enumerate(gg.doc["nodes"]):
        if "mesh" not in node:
            continue
        mesh = gg.doc["meshes"][node["mesh"]]
        bone = (rigid or {}).get(mesh.get("name"))
        if bone is not None:
            if bone not in names:
                raise ManifestError("%s: rigid_garments bone %r is absent from the garment skin" % (path, bone))
            bindings[mesh["name"]] = bone
        prims = []
        inner = mesh["name"] in {"drawn_" + c for c in gg.doc.get("extras", {}).get("lumina_covers", [])} and "leftUpperArm" in hum
        for p in mesh["primitives"]:
            a = p["attributes"]
            pos = gg.read_accessor(a["POSITION"]).astype(np.float64) @ conj[:3, :3].T     # Lumina -> base source frame
            nrm = gg.read_accessor(a["NORMAL"]).astype(np.float64) @ conj[:3, :3].T
            mi = p.get("material")
            mat_idx = None
            if mi is not None:
                gname = gg.doc["materials"][mi].get("name") or "garment_%d" % mi
                if (gg.doc["materials"][mi].get("extras") or {}).get("lumina_profile") == "metal":
                    gname = gname.removesuffix("_CLOTH") + "_METAL"
                mat = _copy_material(gg, mi, GRAFT_GARMENT_PREFIX + gname, None, add_texture)
                mat["doubleSided"] = True
                worn = (gg.doc["materials"][mi].get("extras") or {}).get("lumina_tone")
                if worn:                                      # its main colour, for the shade
                    mat["extras"] = {**(mat.get("extras") or {}), "lumina_tone": worn}
                doc["materials"].append(mat)
                mat_idx = len(doc["materials"]) - 1
                if doc.get("extensions", {}).get("VRM", {}).get("materialProperties") is not None:
                    doc["extensions"]["VRM"]["materialProperties"].append({"name": mat["name"], "shader": "VRM_USE_GLTFSHADER"})
            if bone is None:
                joint_ids = gg.read_accessor(a["JOINTS_0"]).astype(np.uint16)
                weights = gg.read_accessor(a["WEIGHTS_0"]).astype(np.float32)
            else:
                # World-space rest vertices already include the offset from the bone.
                joint_ids = np.zeros((len(pos), 4), dtype=np.uint16)
                weights = np.zeros((len(pos), 4), dtype=np.float32)
                joint_ids[:, 0] = names.index(bone)
                weights[:, 0] = 1.0
            tris = gg.read_accessor(p["indices"]).reshape(-1, 3)
            if inner:
                tris = tris[~_never_seen(gg, conj, float(world[hum["leftUpperArm"]][1, 3]))(pos, tris)[tris].all(1)]
            prim = {"attributes": {"POSITION": app.accessor(pos, bounds=True), "NORMAL": app.accessor(nrm),
                                   "TEXCOORD_0": app.accessor(gg.read_accessor(a["TEXCOORD_0"]).astype(np.float32)),
                                   "JOINTS_0": app.accessor(joint_ids),
                                   "WEIGHTS_0": app.accessor(weights)},
                    "indices": app.accessor(tris.reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER),
                    "mode": 4}
            if mat_idx is not None:
                prim["material"] = mat_idx
            prims.append(prim)
        doc.setdefault("meshes", []).append({"name": GRAFT_GARMENT_PREFIX + (mesh.get("name") or stem), "primitives": prims})
        doc["nodes"].append({"name": GRAFT_GARMENT_PREFIX + (node.get("name") or "%s_%d" % (stem, ni)),
                             "mesh": len(doc["meshes"]) - 1, "skin": skin})
        doc["scenes"][doc.get("scene", 0)]["nodes"].append(len(doc["nodes"]) - 1)
        out.append(mesh.get("name"))
    log("[lumina] garments from %s: %s" % (os.path.basename(path), ", ".join(str(x) for x in out)))
    result = {"source": os.path.basename(path), "sha256": _sha256(path), "meshes": out}
    if bindings:
        result["rigid_garments"] = bindings
    return result


# ---------------------------------------------------------------------------- proportions

def apply_proportions(app: DocAppender, parsed: Dict[str, Any], height_m: Optional[float] = None,
                      shoulder_scale: float = 1.0, head_scale: float = 1.0,
                      log: Callable[[str], None] = print, **scales: float) -> Dict[str, Any]:
    """Re-pose the rest skeleton and bake it into the meshes (see module doc)."""
    doc = app.doc
    app.gltf()
    g = Gltf(copy.deepcopy(app.doc), bytes(app.bin))         # reads never see the rewritten indices
    world = g.node_world_matrices()
    hum = {k: int(v) for k, v in parsed["humanoid"].items()}
    n_nodes = len(doc["nodes"])
    pos = np.array([w[:3, 3] for w in world])
    k = np.ones(n_nodes)
    mesh_nodes = _mesh_nodes(doc)
    all_y = []
    for ni in mesh_nodes:
        for pr in read_prims_world(g, ni, world):
            all_y.append(pr["pos"][:, 1])
    ys = np.concatenate(all_y) if all_y else np.array([0.0, 1.0])
    y0, y1 = float(ys.min()), float(ys.max())
    hips_x = pos[hum["hips"], 0] if "hips" in hum else 0.0
    new = pos.copy()
    if shoulder_scale != 1.0:
        for side in ("left", "right"):
            root = hum.get(side + "Shoulder", hum.get(side + "UpperArm"))
            arm = hum.get(side + "UpperArm")
            if root is None or arm is None:
                continue
            dx = (shoulder_scale - 1.0) * (pos[arm, 0] - hips_x)
            for n in subtree(doc, root):
                new[n, 0] += dx
    top = y1
    if head_scale != 1.0 and "head" in hum:
        hp = new[hum["head"]].copy()
        for n in subtree(doc, hum["head"]):
            new[n] = hp + (new[n] - hp) * head_scale
            k[n] *= head_scale
        top = hp[1] + (y1 - hp[1]) * head_scale
    if set(scales) - set(BODY_SCALES):
        raise ManifestError("Unknown anatomical scale")
    shaping = any(v != 1.0 for v in scales.values())
    if shaping:
        crown = top
        top += BodyShape(new, hum, scales, y0, crown).extra_height
    hscale = 1.0
    if height_m:
        hscale = float(height_m) / max(top - y0, 1e-6)
        ground = np.array([0.0, y0, 0.0])
        new = (new - ground) * hscale + ground
        k *= hscale
    rigid = [_strip_scale(w) for w in world]
    new_rigid = []
    for n in range(n_nodes):
        r = rigid[n].copy()
        r[:3, 3] = new[n]
        new_rigid.append(r)
    deform = [new_rigid[n] @ _scale(k[n]) @ np.linalg.inv(rigid[n]) for n in range(n_nodes)]

    if shaping:
        shape = BodyShape(new, hum, scales, y0, y0 + (crown - y0) * hscale)
        shaped = shape.map(new, skeleton=True)
        for n, matrix in enumerate(new_rigid):
            matrix[:3, 3] = shaped[n]

    # meshes: skinned vertices follow their joints' deformation, blended by their own weights
    # (exporters such as UniVRM share one vertex buffer between a mesh's primitives, so every
    # rewritten accessor is memoised by its source index and the source is read from the snapshot)
    seen_mesh: Set[int] = set()
    memo: Dict[tuple, int] = {}
    for ni in mesh_nodes:
        node = doc["nodes"][ni]
        if node["mesh"] in seen_mesh:
            continue
        seen_mesh.add(node["mesh"])
        skinned = "skin" in node
        if skinned:
            joints, bind = _bind_matrices(g, ni, world)
            jd = np.stack([deform[j] for j in joints])
        previous_context = None
        for pi, p in enumerate(doc["meshes"][node["mesh"]]["primitives"]):
            src_p = g.doc["meshes"][node["mesh"]]["primitives"][pi]
            a, sa_ = p["attributes"], src_p["attributes"]
            key0 = ("POSITION", int(sa_["POSITION"]))
            v = g.read_accessor(sa_["POSITION"]).astype(np.float64)
            if skinned:
                jj = g.read_accessor(sa_["JOINTS_0"]).astype(np.int64)
                ww = g.read_accessor(sa_["WEIGHTS_0"]).astype(np.float64)
                ww = ww / np.maximum(ww.sum(axis=1, keepdims=True), 1e-12)
                m = np.einsum("vk,vkab->vab", ww, jd[jj] @ bind[jj])      # bind space -> new world
            else:
                local = (deform[ni] @ world[ni] if shaping else
                         np.linalg.inv(new_rigid[ni]) @ deform[ni] @ world[ni])
                m = np.repeat(local[None], len(v), axis=0)
            lin = m[:, :3, :3]
            points = np.einsum("vab,vb->va", lin, v) + m[:, :3, 3]
            context = ()
            if shaping:
                # Warp in world space. Rigid meshes are stored relative to their new node.
                context = (ni, sa_["POSITION"], sa_.get("JOINTS_0"), sa_.get("WEIGHTS_0"))
                key0 += context
                # Consecutive VRM materials often share the entire vertex buffer.
                if context != previous_context:
                    previous_jacobian = shape.jacobian(points)
                    previous_context = context
                lin = previous_jacobian @ lin
                points = shape.map(points)
                if not skinned:
                    inv = np.linalg.inv(new_rigid[ni])
                    points = points @ inv[:3, :3].T + inv[:3, 3]
                    lin = inv[:3, :3] @ lin
            if key0 not in memo:
                memo[key0] = app.accessor(points, bounds=True)
            a["POSITION"] = memo[key0]
            normal_map = np.linalg.inv(lin).transpose(0, 2, 1) if shaping else lin
            if "NORMAL" in sa_:
                kn = ("NORMAL", int(sa_["NORMAL"])) + context
                if kn not in memo:
                    nn = np.einsum("vab,vb->va", normal_map, g.read_accessor(sa_["NORMAL"]).astype(np.float64))
                    memo[kn] = app.accessor(nn / np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-12))
                a["NORMAL"] = memo[kn]
            for t, st in zip(p.get("targets", []), src_p.get("targets", [])):
                for key in ("POSITION", "NORMAL"):
                    if key in st:
                        kt = ("T" + key, int(st[key])) + context
                        if kt not in memo:
                            transform = normal_map if key == "NORMAL" else lin
                            d = np.einsum("vab,vb->va", transform, g.read_accessor(st[key]).astype(np.float64))
                            if key == "NORMAL":
                                vs = np.cbrt(np.abs(np.linalg.det(transform)))[:, None]
                                d /= np.maximum(vs, 1e-9)
                            memo[kt] = app.accessor(d, bounds=(key == "POSITION"))
                        t[key] = memo[kt]
    for skin in doc.get("skins", []):
        ibm = np.stack([np.linalg.inv(new_rigid[int(j)]).T.reshape(16) for j in skin["joints"]])
        skin["inverseBindMatrices"] = app.accessor(ibm.astype(np.float32), None, type_override="MAT4")
    parents = _parents(doc)
    for n in range(n_nodes):
        p = parents.get(n)
        _set_local(doc["nodes"][n], new_rigid[n] if p is None else np.linalg.inv(new_rigid[p]) @ new_rigid[n])

    # VRM extras that live in joint space scale with their joint
    ext = doc.get("extensions", {})
    if parsed["version"] == 0:
        sa = ext.get("VRM", {}).get("secondaryAnimation", {})
        for cg in sa.get("colliderGroups", []):
            kk = k[int(cg["node"])]
            for c in cg.get("colliders", []):
                o = c.get("offset", {})
                c["offset"] = {a_: float(o.get(a_, 0.0)) * kk for a_ in ("x", "y", "z")}
                c["radius"] = float(c.get("radius", 0.0)) * kk
        for grp in sa.get("boneGroups", []):
            grp["hitRadius"] = float(grp.get("hitRadius", 0.02)) * hscale
        fp = ext.get("VRM", {}).get("firstPerson", {})
        if "firstPersonBoneOffset" in fp and "head" in hum:
            fp["firstPersonBoneOffset"] = {a_: float(fp["firstPersonBoneOffset"].get(a_, 0.0)) * k[hum["head"]]
                                           for a_ in ("x", "y", "z")}
    else:
        sb = ext.get("VRMC_springBone", {})
        for c in sb.get("colliders", []):
            kk = k[int(c["node"])]
            for shape in c.get("shape", {}).values():
                if "offset" in shape:
                    shape["offset"] = [float(v) * kk for v in shape["offset"]]
                if "tail" in shape:
                    shape["tail"] = [float(v) * kk for v in shape["tail"]]
                shape["radius"] = float(shape.get("radius", 0.0)) * kk
        la = ext.get("VRMC_vrm", {}).get("lookAt", {})
        if "offsetFromHeadBone" in la and "head" in hum:
            la["offsetFromHeadBone"] = [float(v) * k[hum["head"]] for v in la["offsetFromHeadBone"]]
    new_top = y0 + (top - y0) * hscale
    log("[lumina] proportions: height %.3f -> %.3f m, shoulders x%.3f, head x%.3f, soles at y=%.4f"
        % (y1 - y0, new_top - y0, shoulder_scale, head_scale, y0))
    return {"height_before": round(y1 - y0, 4), "height_after": round(new_top - y0, 4),
            "shoulder_scale": shoulder_scale, "head_scale": head_scale, "soles_y": round(y0, 4), **scales}


# ---------------------------------------------------------------------------- recipe entry

def compose_source(src: Gltf, m: Dict[str, Any], log: Callable[[str], None] = print) -> Tuple[Gltf, Dict[str, Any]]:
    """Apply a character recipe's `outfit:`, `hair:` and `proportions:` to the base source. Returns
    the composed document and a report for lumina_rig.json; adds the profile rules the grafted
    materials need at the front of `m["material_profiles"]`."""
    report: Dict[str, Any] = {}
    face = m.get("face_shape", {})
    if not ("scalp_style" in m or "scalp_sections" in m or "facial_hair" in m or any(face.values()) or m.get("face_art") or m.get("hair") or m.get("outfit") or m.get("proportions") or m.get("garments") or m.get("drawn_garments") or m.get("hide_materials")):
        return src, report
    app = DocAppender(src)
    parsed = parse_vrm(src)
    if m.get("hide_materials"):
        report["hidden_primitives"] = hide_materials(app, m["hide_materials"], log)
    if m.get("garments"):
        rigid = m.get("rigid_garments", {})
        report["garments"] = [graft_garments(app, parsed, g, log, rigid) for g in m["_garments_abs"]]
        for name in rigid:
            if sum(item["meshes"].count(name) for item in report["garments"]) != 1:
                raise ManifestError("rigid_garments: expected exactly one mesh named %r" % name)
        m["material_profiles"].insert(0, {"match": "^" + re.escape(GRAFT_GARMENT_PREFIX), "profile": "cloth"})
        m["material_profiles"].insert(0, {"match": "^" + re.escape(GRAFT_GARMENT_PREFIX) + ".*_METAL$", "profile": "metal"})
        m["material_profiles"].insert(0, {"match": "^" + re.escape(GRAFT_GARMENT_PREFIX) + ".*_EMISSIVE$", "profile": "emissive"})      # what gives its own light
    if m.get("outfit"):
        o = m["outfit"]
        report["outfit"] = graft_outfit(app, parsed, o["_source_abs"], o.get("match", r"(?i)body|cloth|outfit"), log)
        parsed = parse_vrm(app.gltf())
    if m.get("hair"):
        h = m["hair"]
        cache = os.path.join(m["_output_path"] + ".parts")
        bundle = load_hair_bundle(h["_source_abs"], cache, log)
        report["hair"] = graft_hair(app, parsed, bundle, scale=h.get("scale", 1.0), offset=h.get("offset", (0, 0, 0)),
                                    hair_match=h.get("match", DEFAULT_HAIR_MATCH), log=log)
        m["material_profiles"].insert(0, {"match": "^" + re.escape(GRAFT_HAIR_PREFIX), "profile": "hair"})
        parsed = parse_vrm(app.gltf())
    if "scalp_sections" in m or "scalp_style" in m:
        from .scalp_sections import SECTIONS, select
        report["scalp_sections"] = select(app, m.get("scalp_sections", list(SECTIONS)), m.get("scalp_style"))
    if "hair_locks" in m:
        from .hair_locks import graft as graft_locks
        report["hair_locks"] = graft_locks(app, m["hair_locks"], m["scalp_style"])
    if m.get("face_art") or any(face.get(k) for k in ("pupil_scale", "iris_scale", "brow_thickness", "brow_taper", "lash_length", "lash_extension", "lash_thickness", "liner_weight")):
        from .face_art import bake_art
        report["face_art"] = bake_art(app, m.get("face_art", {}), face)
    if any(face.values()):
        from .face_shape import apply_face_shape
        report["face_shape"] = apply_face_shape(app, face)
    if "facial_hair" in m:
        from .facial_hair import graft
        report["facial_hair"] = graft(app, m["facial_hair"])
    if m.get("proportions"):
        pr = m["proportions"]
        report["proportions"] = apply_proportions(app, parsed, pr.get("height_m"), pr.get("shoulder_scale", 1.0),
                                                  pr.get("head_scale", 1.0), log,
                                                  **{k: pr[k] for k in BODY_SCALES if k in pr})
    if m.get("drawn_garments"):
        # fitted on the finished body, so they go on after the body has its final shape
        parsed = parse_vrm(app.gltf())
        report["drawn_garments"] = [graft_garments(app, parsed, g, log) for g in m["_drawn_garments_abs"]]
        m["material_profiles"].insert(0, {"match": "^" + re.escape(GRAFT_GARMENT_PREFIX), "profile": "cloth"})
        m["material_profiles"].insert(0, {"match": "^" + re.escape(GRAFT_GARMENT_PREFIX) + ".*_METAL$", "profile": "metal"})
        m["material_profiles"].insert(0, {"match": "^" + re.escape(GRAFT_GARMENT_PREFIX) + ".*_EMISSIVE$", "profile": "emissive"})      # what gives its own light
    return app.gltf(), report
