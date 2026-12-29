# SPDX-License-Identifier: MPL-2.0
"""Shared per-mesh processing for characters and weapons: read primitives, weld, derive tangents,
smoothed outline normals, cavity, COLOR_0 weights, feature edges, and write the output GLB."""
from __future__ import annotations

import io
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from . import GENERATOR
from .gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder, Gltf
from .inner_ink import feature_edges
from .smooth_normals import (angle_weighted_normals, ao_from_cavity, cavity, encode_tangent_space,
                             generate_tangents, weld_groups)
from .vrm_parser import flip_matrix, flip_vectors

KEEP_ATTRS = ("POSITION", "NORMAL", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0")


@dataclass
class Prim:
    mesh: int
    index: int
    material: int
    attrs: Dict[str, np.ndarray]
    tris: np.ndarray
    targets: List[Dict[str, np.ndarray]]
    profile: str = "cloth"
    # (triangle subset, profile) pairs after splitting; filled by the compiler
    parts: List[Tuple[np.ndarray, str]] = field(default_factory=list)
    world: Optional[np.ndarray] = None    # positions in bind/world space for analysis
    dominant: Optional[np.ndarray] = None  # dominant joint node per vertex (or the mesh node)
    # outputs
    tangents: Optional[np.ndarray] = None
    uv2: Optional[np.ndarray] = None
    colors: Optional[np.ndarray] = None
    cavity: Optional[np.ndarray] = None
    groups: Optional[np.ndarray] = None
    smooth: Optional[np.ndarray] = None


def read_mesh(g: Gltf, mesh_index: int, flip: bool = False) -> List[Prim]:
    mesh = g.doc["meshes"][mesh_index]
    prims: List[Prim] = []
    for pi, p in enumerate(mesh["primitives"]):
        if p.get("mode", 4) != 4:
            raise ValueError("mesh %d primitive %d: only triangle lists are supported" % (mesh_index, pi))
        attrs = {}
        for name in KEEP_ATTRS:
            if name in p["attributes"]:
                attrs[name] = g.read_accessor(p["attributes"][name])
        pos = attrs["POSITION"].astype(np.float64)
        if "indices" in p:
            idx = g.read_accessor(p["indices"]).astype(np.int64).reshape(-1, 3)
        else:
            idx = np.arange(len(pos), dtype=np.int64).reshape(-1, 3)
        targets = []
        for t in p.get("targets", []):
            td = {}
            for name in ("POSITION", "NORMAL"):
                if name in t:
                    td[name] = g.read_accessor(t[name]).astype(np.float64)
            targets.append(td)
        if flip:
            for name in ("POSITION", "NORMAL"):
                if name in attrs:
                    attrs[name] = flip_vectors(attrs[name])
            for td in targets:
                for name in list(td):
                    td[name] = flip_vectors(td[name])
        if "TEXCOORD_0" not in attrs:
            attrs["TEXCOORD_0"] = np.zeros((len(pos), 2))
        attrs["POSITION"] = attrs["POSITION"].astype(np.float64)
        # Exporters such as UniVRM give every primitive of a mesh the whole shared vertex buffer.
        # Kept as is, each primitive carries (and the compiled model writes) every vertex of the
        # mesh: a VRoid base came out at ~30x its real vertex count. Keep only the vertices this
        # primitive's triangles use, with its morph targets remapped alike.
        used = np.unique(idx)
        if len(used) < len(pos):
            remap = np.full(len(pos), -1, dtype=np.int64)
            remap[used] = np.arange(len(used))
            idx = remap[idx]
            attrs = {k: v[used] for k, v in attrs.items()}
            targets = [{k: v[used] for k, v in td.items()} for td in targets]
        prims.append(Prim(mesh=mesh_index, index=pi, material=int(p.get("material", -1)), attrs=attrs,
                          tris=idx, targets=targets))
    return merge_same_material(prims)


def merge_same_material(prims: List[Prim]) -> List[Prim]:
    """One primitive per material within a mesh. Exporters such as UniVRM split a hair mesh into
    ~100 primitives that all use one material; each became its own surface (and, with the ink
    outline pass, two draw calls) for every character on stage. Primitives merge only when they
    carry the same attribute set and morph-target layout, so nothing is lost."""
    groups: Dict[int, List[Prim]] = {}
    order: List[int] = []
    for p in prims:
        if p.material not in groups:
            groups[p.material] = []
            order.append(p.material)
        groups[p.material].append(p)
    out: List[Prim] = []
    for mat in order:
        group = groups[mat]
        sig = lambda p: (tuple(sorted(p.attrs)), tuple(tuple(sorted(t)) for t in p.targets))
        if len(group) == 1 or any(sig(p) != sig(group[0]) for p in group[1:]):
            out.extend(group)
            continue
        offs = np.cumsum([0] + [len(p.attrs["POSITION"]) for p in group])
        attrs = {k: np.concatenate([p.attrs[k] for p in group]) for k in group[0].attrs}
        tris = np.concatenate([p.tris + o for p, o in zip(group, offs[:-1])])
        targets = [{k: np.concatenate([p.targets[ti][k] for p in group]) for k in group[0].targets[ti]}
                   for ti in range(len(group[0].targets))]
        out.append(Prim(mesh=group[0].mesh, index=group[0].index, material=mat, attrs=attrs, tris=tris, targets=targets))
    return out


def ensure_normals(prims: List[Prim]) -> None:
    for p in prims:
        if "NORMAL" not in p.attrs:
            p.attrs["NORMAL"] = angle_weighted_normals(p.attrs["POSITION"], p.tris)
        n = p.attrs["NORMAL"].astype(np.float64)
        ln = np.linalg.norm(n, axis=1, keepdims=True)
        p.attrs["NORMAL"] = n / np.where(ln > 1e-12, ln, 1.0)


def process_mesh(prims: List[Prim], smooth_normals: bool = True) -> Dict[str, np.ndarray]:
    """Weld every primitive of one mesh together, then derive per-primitive tangents, TEXCOORD_1
    and cavity. Returns the combined arrays the edge detector needs."""
    offsets = np.cumsum([0] + [len(p.attrs["POSITION"]) for p in prims])
    pos = np.concatenate([p.attrs["POSITION"] for p in prims])
    nrm = np.concatenate([p.attrs["NORMAL"] for p in prims])
    tris = np.concatenate([p.tris + offsets[i] for i, p in enumerate(prims)])
    groups, _n = weld_groups(pos)
    if smooth_normals:
        smooth = angle_weighted_normals(pos, tris, groups, reference=nrm)
    else:
        smooth = nrm.copy()
    cav = cavity(pos, tris, smooth, groups)
    for i, p in enumerate(prims):
        s, e = offsets[i], offsets[i + 1]
        p.tangents = generate_tangents(p.attrs["POSITION"], p.attrs["NORMAL"], p.attrs["TEXCOORD_0"], p.tris)
        p.smooth = smooth[s:e]
        p.uv2 = encode_tangent_space(p.smooth, p.attrs["NORMAL"], p.tangents)
        p.cavity = cav[s:e]
        p.groups = groups[s:e]
    return {"positions": pos, "tris": tris, "groups": groups, "offsets": offsets, "normals": nrm}


def mesh_feature_edges(combined: Dict[str, np.ndarray], face_out_material: np.ndarray,
                       face_crease_degrees: Optional[np.ndarray] = None,
                       no_crease: Optional[np.ndarray] = None) -> Dict[str, np.ndarray]:
    return feature_edges(combined["positions"], combined["tris"], combined["groups"], face_out_material,
                         normals=combined.get("normals"), face_crease_degrees=face_crease_degrees,
                         no_crease=no_crease)


def default_colors(p: Prim, outline: np.ndarray, zpush: np.ndarray) -> np.ndarray:
    ao, bias = ao_from_cavity(p.cavity)
    c = np.stack([outline, zpush, bias, ao], axis=1)
    return np.clip(c, 0.0, 1.0).astype(np.float32)


# ------------------------------------------------------------------------------ images

def save_png_gray(path: str, img: np.ndarray) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    arr = np.clip(np.round(img * 255.0), 0, 255).astype(np.uint8)
    Image.fromarray(arr).save(path, format="PNG", optimize=False, compress_level=9)


def save_png_rgba(path: str, img: np.ndarray) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    arr = np.clip(np.round(img * 255.0), 0, 255).astype(np.uint8)
    Image.fromarray(arr).save(path, format="PNG", optimize=False, compress_level=9)


def save_texture_bytes(path: str, data: bytes) -> None:
    """Re-encode a source texture as a plain PNG (drops ancillary chunks, so output is stable)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img = Image.open(io.BytesIO(data))
    img = img.convert("RGBA") if img.mode not in ("RGB", "RGBA") else img
    img.save(path, format="PNG", optimize=False, compress_level=6)


def write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=True)
        fh.write("\n")


def sanitize_names(names: List[Optional[str]], prefix: str = "node") -> List[str]:
    """Node names safe for Godot (no . : @ / \" % and unique), deterministic."""
    out: List[str] = []
    used = set()
    for i, n in enumerate(names):
        base = re.sub(r"[^A-Za-z0-9_\-]", "_", n or "") or "%s_%d" % (prefix, i)
        name = base
        k = 1
        while name in used:
            k += 1
            name = "%s_%d" % (base, k)
        used.add(name)
        out.append(name)
    return out


# ------------------------------------------------------------------------------ GLB output

def write_glb(path: str, doc_in: Dict[str, Any], mesh_prims: Dict[int, List[Prim]], out_materials: List[Dict[str, Any]],
              material_of_part, inverse_binds: Dict[int, np.ndarray], target_names: Dict[int, List[str]],
              flip: bool = False) -> None:
    """Serialise the compiled scene. `material_of_part(prim, profile) -> output material index`."""
    b = GlbBuilder()
    doc: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": GENERATOR},
        "scene": doc_in.get("scene", 0),
        "scenes": [{"nodes": list(s.get("nodes", [])), **({"name": s["name"]} if "name" in s else {})} for s in doc_in.get("scenes", [])],
        "nodes": [],
        "extras": {"lumina": {"schema_version": 1}},
    }
    # meshes are written densely in source order; a source mesh no node draws is left out, so every
    # node's mesh index is remapped (a stale index points Godot at the wrong mesh or past the end)
    mesh_out = {mi: k for k, mi in enumerate(sorted(mesh_prims))}
    for n in doc_in["nodes"]:
        node = {k: v for k, v in n.items() if k in ("name", "children", "translation", "rotation", "scale", "matrix", "mesh", "skin")}
        if "mesh" in node:
            if node["mesh"] in mesh_out:
                node["mesh"] = mesh_out[node["mesh"]]
            else:
                node.pop("mesh")
                node.pop("skin", None)
        doc["nodes"].append(node)
    meshes = []
    for mi in sorted(mesh_prims):
        prims_out = []
        for p in mesh_prims[mi]:
            attrs = {
                "POSITION": b.add_accessor(p.attrs["POSITION"].astype(np.float32), ARRAY_BUFFER, with_bounds=True),
                "NORMAL": b.add_accessor(p.attrs["NORMAL"].astype(np.float32), ARRAY_BUFFER),
                "TANGENT": b.add_accessor(p.tangents.astype(np.float32), ARRAY_BUFFER),
                "TEXCOORD_0": b.add_accessor(p.attrs["TEXCOORD_0"].astype(np.float32), ARRAY_BUFFER),
                "TEXCOORD_1": b.add_accessor(p.uv2.astype(np.float32), ARRAY_BUFFER),
                "COLOR_0": b.add_accessor(p.colors.astype(np.float32), ARRAY_BUFFER),
            }
            if "JOINTS_0" in p.attrs:
                attrs["JOINTS_0"] = b.add_accessor(p.attrs["JOINTS_0"].astype(np.uint16), ARRAY_BUFFER)
                attrs["WEIGHTS_0"] = b.add_accessor(p.attrs["WEIGHTS_0"].astype(np.float32), ARRAY_BUFFER)
            targets = []
            for td in p.targets:
                t = {}
                for name in ("POSITION", "NORMAL"):
                    if name in td:
                        t[name] = b.add_accessor(td[name].astype(np.float32), ARRAY_BUFFER, with_bounds=(name == "POSITION"))
                targets.append(t)
            for tri_subset, profile in p.parts:
                idx = p.tris[tri_subset].reshape(-1)
                dtype = np.uint16 if len(p.attrs["POSITION"]) < 65535 else np.uint32
                prim = {"attributes": attrs, "indices": b.add_accessor(idx.astype(dtype), ELEMENT_ARRAY_BUFFER),
                        "material": material_of_part(p, profile), "mode": 4}
                if targets:
                    prim["targets"] = targets
                prims_out.append(prim)
        src = doc_in["meshes"][mi]
        mesh = {"name": src.get("name", "mesh_%d" % mi), "primitives": prims_out}
        if target_names.get(mi):
            mesh["extras"] = {"targetNames": target_names[mi]}
            mesh["weights"] = [float(w) for w in src.get("weights", [0.0] * len(target_names[mi]))]
        meshes.append(mesh)
    if meshes:
        doc["meshes"] = meshes
    skins = []
    for si, s in enumerate(doc_in.get("skins", [])):
        skin = {"joints": list(s["joints"])}
        if "skeleton" in s:
            skin["skeleton"] = s["skeleton"]
        if si in inverse_binds:
            ibm = inverse_binds[si]
            if flip:
                ibm = np.stack([flip_matrix(m.reshape(4, 4).T).T.reshape(16) for m in ibm])
            skin["inverseBindMatrices"] = b.add_accessor(ibm.astype(np.float32), None, type_override="MAT4")
        skins.append(skin)
    if skins:
        doc["skins"] = skins
    doc["materials"] = [{
        "name": m["name"],
        "pbrMetallicRoughness": {"baseColorFactor": m["albedo_color"], "metallicFactor": 0.0, "roughnessFactor": 1.0},
        "alphaMode": m.get("alpha_mode", "OPAQUE"),
        **({"alphaCutoff": m["alpha_cutoff"]} if m.get("alpha_mode") == "MASK" else {}),
        "doubleSided": bool(m.get("double_sided", False)),
        "extras": {"lumina_profile": m["profile"], "lumina_slug": m["slug"]},
    } for m in out_materials]
    data = b.finish(doc)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
