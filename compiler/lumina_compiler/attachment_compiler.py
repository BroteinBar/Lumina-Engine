# SPDX-License-Identifier: MPL-2.0
"""Modular gear piece -> Lumina attachment bundle (attachment.glb + textures/ + attachment_bundle.json).

Any rigid or spring-bone .glb/.gltf armor/accessory piece goes through the *exact same* Lumina anime
NPR pipeline as characters and weapons:

* position-welded smoothed normals encoded as tangent-space octahedral UV2 (crisp outline hulls,
  no vertex cracks at hard edges),
* COLOR_0 outline / Z-push / AO weights per profile,
* UV-space inner-ink (`_ilm.png`) baked from feature edges per semantic material,
* semantic material classification (metal / cloth / emissive / ...) with chromatic shadow + ink
  ramps from `material_classifier.palette`,
* deterministic GLB rewrite (sorted keys, packed buffer).

The emitted `attachment_bundle.json` declares everything the runtime needs to snap the piece onto
a canonical humanoid bone with a BoneAttachment3D: slot, bone, local offset_pos / offset_rot_deg /
scale, optional spring_chains (capes / tabards / dangling straps) and the materials list.
"""
from __future__ import annotations

import hashlib
import os
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np

from . import GENERATOR
from .gltf_io import Gltf
from .inner_ink import bake_ilm, edge_segments, ilm_stats
from .material_classifier import PROFILES, classify, image_mean_linear, material_entry, slugify
from .mesh_pipeline import (Prim, default_colors, ensure_normals, mesh_feature_edges, process_mesh,
                            read_mesh, sanitize_names, save_png_rgba, save_texture_bytes, write_glb,
                            write_json)
from .schemas import (ATTACHMENT_BONES, ATTACHMENT_SLOTS, ATTACHMENT_SLOT_DEFAULT_BONE, ManifestError)

# Crease angles per profile (same conventions as the character compiler).
CREASE_BY_PROFILE = {"skin": 50.0, "face": 50.0, "hair": 65.0, "hair_front": 65.0, "eye": 89.0,
                     "eyebrow_lash": 60.0, "cloth": 38.0, "metal": 38.0, "emissive": 38.0}
OUTLINE_BY_PROFILE = {"eye": 0.0, "eyebrow_lash": 0.3, "face": 0.75, "hair": 1.0, "hair_front": 0.85,
                      "skin": 1.0, "cloth": 1.0, "metal": 1.0, "emissive": 0.6}
ZPUSH_BY_PROFILE = {"eye": 1.0, "eyebrow_lash": 0.8}


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _parse_vec3(value: Any, where: str, key: str) -> List[float]:
    if value is None:
        return [0.0, 0.0, 0.0]
    if not (isinstance(value, Sequence) and len(value) == 3
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value)):
        raise ManifestError("%s: %s must be [x, y, z]" % (where, key))
    return [float(x) for x in value]


def compile_attachment(source: str,
                       attachment_id: Optional[str] = None,
                       slot: str = "chest",
                       bone: Optional[str] = None,
                       offset_pos: Sequence[float] = (0.0, 0.0, 0.0),
                       offset_rot_deg: Sequence[float] = (0.0, 0.0, 0.0),
                       scale: float = 1.0,
                       profile_overrides: Optional[Dict[str, str]] = None,
                       spring_chains: Optional[List[Dict[str, Any]]] = None,
                       display_name: Optional[str] = None,
                       out_dir: Optional[str] = None,
                       painted: bool = False,
                       log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Compile one gear piece into an attachment bundle directory.

    `profile_overrides` maps a source material name (exact) to a Lumina profile; anything not
    overridden goes through the generic name classifier. `spring_chains` (capes/tabards) is
    validated loosely (a list of {joints: [...]} dicts) and passed through to the bundle.
    `painted` is for a texture that already carries its drawn lines and shine: no ink or rim light is added.
    """
    if slot not in ATTACHMENT_SLOTS:
        raise ManifestError("unknown attachment slot '%s' (valid: %s)" % (slot, ", ".join(ATTACHMENT_SLOTS)))
    bone = bone or ATTACHMENT_SLOT_DEFAULT_BONE[slot]
    if bone not in ATTACHMENT_BONES:
        raise ManifestError("unknown attachment bone '%s' (valid: %s)" % (bone, ", ".join(ATTACHMENT_BONES)))
    if not os.path.isfile(source):
        raise ManifestError("attachment source not found: %s" % source)
    attachment_id = attachment_id or os.path.splitext(os.path.basename(source))[0]
    attachment_id = attachment_id.strip() or "attachment"
    if out_dir is None:
        out_dir = os.path.join("attachments", attachment_id)
    scale = float(scale)
    if scale <= 0:
        raise ManifestError("attachment scale must be > 0")
    offset_pos = _parse_vec3(offset_pos, "attachment", "offset_pos")
    offset_rot_deg = _parse_vec3(offset_rot_deg, "attachment", "offset_rot_deg")
    profile_overrides = dict(profile_overrides or {})
    for name, prof in profile_overrides.items():
        if prof not in PROFILES:
            raise ManifestError("profile override '%s' for material '%s' is not a known profile" % (prof, name))
    if spring_chains is None:
        spring_chains = []
    if not isinstance(spring_chains, list) or any(not isinstance(c, dict) or "joints" not in c for c in spring_chains):
        raise ManifestError("spring_chains must be a list of {joints: [...]} chain dicts")

    src = Gltf.load(source)
    doc = src.doc
    import copy
    doc = copy.deepcopy(doc)
    for n, name in zip(doc["nodes"], sanitize_names([n.get("name") for n in doc["nodes"]])):
        n["name"] = name
    world = Gltf(doc, src.bin).node_world_matrices()
    skinned = any("skin" in n for n in doc["nodes"])
    if skinned and not spring_chains:
        log("[lumina] %s: skinned gear without spring_chains — skeleton kept, strands static" % attachment_id)

    # ------------------------------------------------------------------ read primitives
    mesh_prims: Dict[int, List[Prim]] = {}
    for ni, node in enumerate(doc["nodes"]):
        if "mesh" not in node or node["mesh"] in mesh_prims:
            continue
        prims = read_mesh(src, node["mesh"])
        ensure_normals(prims)
        for p in prims:
            w = world[ni]
            p.world = p.attrs["POSITION"] @ w[:3, :3].T + w[:3, 3]
            p.dominant = np.full(len(p.world), ni)
        mesh_prims[node["mesh"]] = prims
    if not mesh_prims:
        raise ManifestError("%s: source has no meshes" % source)

    # ------------------------------------------------------------------ materials
    src_mats = doc.get("materials", [])
    out_materials: List[Dict[str, Any]] = []
    taken: Dict[str, int] = {}
    image_files: Dict[int, str] = {}
    for i, mat in enumerate(src_mats):
        name = mat.get("name") or "material_%d" % i
        prof = profile_overrides.get(name) or classify(name, [], mat)
        mean = np.array(mat.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])[:3], dtype=np.float64)
        luma = float(mean @ np.array([0.2126, 0.7152, 0.0722]))
        tex_info = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        albedo_rel = None
        if tex_info is not None:
            img_idx = doc["textures"][tex_info["index"]]["source"]
            data, _mime = src.image_bytes(img_idx)
            if img_idx not in image_files:
                image_files[img_idx] = "textures/%s_albedo.png" % slugify(
                    doc["images"][img_idx].get("name") or os.path.splitext(
                        str(doc["images"][img_idx].get("uri", "image_%d" % img_idx)))[0] or "image_%d" % img_idx, {})
                save_texture_bytes(os.path.join(out_dir, image_files[img_idx]), data)
            albedo_rel = image_files[img_idx]
            tm, _ = image_mean_linear(data)
            mean = mean * tm
            luma = float(mean @ np.array([0.2126, 0.7152, 0.0722]))
        entry = material_entry(name, slugify(name, taken), prof, mat, mean, luma, 1.0)
        if albedo_rel:
            entry["albedo_texture"] = albedo_rel
        out_materials.append(entry)
    if not out_materials:
        out_materials.append(material_entry("attachment", "attachment", "metal", {},
                                            np.array([0.8, 0.8, 0.85]), 0.8, 1.0))

    # ------------------------------------------------------------------ pipeline (as weapons)
    stats: Dict[str, Any] = {"materials": {}}
    combined = {}
    for mi, prims in sorted(mesh_prims.items()):
        for p in prims:
            if p.material < 0:
                p.material = 0
            p.profile = out_materials[p.material]["profile"]
            p.parts = [(np.arange(len(p.tris)), p.profile)]
        combined[mi] = process_mesh(prims, smooth_normals=True)
        for p in prims:
            outline = np.full(len(p.world), OUTLINE_BY_PROFILE.get(p.profile, 1.0))
            zpush = np.full(len(p.world), max(ZPUSH_BY_PROFILE.get(p.profile, 0.0), 0.4 if painted else 0.0))
            p.colors = default_colors(p, outline, zpush)

    for oi, entry in enumerate(out_materials):
        segs, tri_sets = [], []
        for mi, prims in sorted(mesh_prims.items()):
            fm = np.concatenate([np.full(len(p.tris), p.material) for p in prims])
            mask = fm == oi
            if not mask.any():
                continue
            crease = np.full(len(fm), CREASE_BY_PROFILE.get(entry["profile"], 38.0))
            edges = mesh_feature_edges(combined[mi], fm, face_crease_degrees=crease)
            uv_all = np.concatenate([p.attrs["TEXCOORD_0"] for p in prims])
            segs.append(edge_segments(uv_all, combined[mi]["tris"], edges, mask))
            for p in prims:
                if p.material == oi:
                    tri_sets.append((p, p.tris))
        if not tri_sets:
            continue
        segments = np.concatenate(segs) if segs else np.zeros((0, 2, 2))
        pos = np.concatenate([p.world for p, _ in tri_sets])
        uvs = np.concatenate([p.attrs["TEXCOORD_0"] for p, _ in tri_sets])
        cav = np.concatenate([p.colors[:, 2] for p, _ in tri_sets])
        offs = np.cumsum([0] + [len(p.world) for p, _ in tri_sets])
        tris = np.concatenate([t + offs[k] for k, (_p, t) in enumerate(tri_sets)])
        if painted:
            segments, cav = segments[:0], np.zeros_like(cav)
        ilm = bake_ilm(entry["profile"], pos, uvs, tris, cav, segments)
        if painted:
            ilm[..., 3] = 0                                   # and no rim light: every small bump would catch it
        rel = "textures/%s_ilm.png" % entry["slug"]
        save_png_rgba(os.path.join(out_dir, rel), ilm)
        entry["ilm_texture"] = rel
        s = {"profile": entry["profile"], "triangles": int(len(tris)), "ink_segments": int(len(segments))}
        s.update(ilm_stats(ilm))
        stats["materials"][entry["name"]] = s

    # ------------------------------------------------------------------ bundle
    bundle = {
        "schema_version": 1,
        "generator": GENERATOR,
        "attachment_id": attachment_id,
        "display_name": display_name or attachment_id,
        "slot": slot,
        "bone": bone,
        "offset_pos": offset_pos,
        "offset_rot_deg": offset_rot_deg,
        "scale": scale,
        "model_file": "attachment.glb",
        "materials": out_materials,
        "spring_chains": spring_chains,
        "source": {"file": os.path.basename(source), "sha256": _sha256(source)},
    }
    # skinned gear keeps its inverse bind matrices (without them every joint binds at the origin
    # and the mesh collapses toward the bones' rest positions)
    inverse_binds = {si: src.read_accessor(s["inverseBindMatrices"]) for si, s in enumerate(src.doc.get("skins", []))
                     if "inverseBindMatrices" in s}
    write_glb(os.path.join(out_dir, "attachment.glb"), doc, mesh_prims, out_materials,
              lambda p, prof: p.material, inverse_binds, {})
    write_json(os.path.join(out_dir, "attachment_bundle.json"), bundle)
    stats["attachment_id"] = attachment_id
    stats["slot"] = slot
    stats["bone"] = bone
    stats["skinned"] = skinned
    stats["vertices"] = int(sum(len(p.world) for prims in mesh_prims.values() for p in prims))
    stats["out_dir"] = out_dir
    log("[lumina] attachment %s: slot=%s bone=%s, %d verts, %d materials%s -> %s" % (
        attachment_id, slot, bone, stats["vertices"], len(out_materials),
        " (skinned)" if skinned else "", out_dir))
    return stats


__all__ = ["compile_attachment"]