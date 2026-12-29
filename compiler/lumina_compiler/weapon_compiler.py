# SPDX-License-Identifier: MPL-2.0
"""Weapon prop -> Lumina weapon bundle (weapon.glb + textures/ + weapon_bundle.json).

Weapons go through the same pipeline as characters (welded outline normals in TEXCOORD_1, COLOR_0
weights, ILM inner ink) so a blade's bevels get crisp baked ink and its hull never cracks at the
hard edges. Sockets come from weapon.yaml, in weapon-local metres with +Y along the blade.

A weapon may be skinned (a whip blade's segments, a flail's chain): its skeleton is kept with its
inverse bind matrices, its `parts` say what each piece does by role (`chain`, `string`, or any role
a host registers at runtime), and a socket may ride one of its bones (a chain's tip)."""
from __future__ import annotations

import copy
import os
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from . import GENERATOR
from .gltf_io import Gltf
from .inner_ink import bake_ilm, edge_segments, ilm_stats
from .material_classifier import classify, image_mean_linear, material_entry, slugify
from .mesh_pipeline import (Prim, default_colors, ensure_normals, mesh_feature_edges, process_mesh, read_mesh,
                            sanitize_names, save_png_rgba, save_texture_bytes, write_glb, write_json)
from .schemas import load_weapon_manifest


def _apply_source_transform(doc: Dict[str, Any], tr: Dict[str, Any]) -> None:
    """Parent the source scene under one node carrying the manifest's scale / rotation, so the
    model is baked at its in-game size and sockets stay in the weapon's root frame."""
    if float(tr["scale"]) == 1.0 and not any(tr["rot_deg"]):
        return
    import math
    rx, ry, rz = (math.radians(float(v)) for v in tr["rot_deg"])
    # YXZ Euler (matching the runtime's socket convention) -> quaternion
    q = _quat_mul(_quat_mul(_axis_quat((0, 1, 0), ry), _axis_quat((1, 0, 0), rx)), _axis_quat((0, 0, 1), rz))
    scene = doc["scenes"][doc.get("scene", 0)]
    root = {"name": "lumina_source_transform", "children": list(scene.get("nodes", [])),
            "scale": [float(tr["scale"])] * 3, "rotation": [q[1], q[2], q[3], q[0]]}
    doc["nodes"].append(root)
    scene["nodes"] = [len(doc["nodes"]) - 1]


def _axis_quat(axis, ang):
    import math
    s = math.sin(ang * 0.5)
    return (math.cos(ang * 0.5), axis[0] * s, axis[1] * s, axis[2] * s)


def _quat_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def _rest(socket: Dict[str, Any]) -> List[float]:
    """A socket's position in weapon space at rest (a bone socket's own pos is relative to its bone)."""
    return socket.get("rest_pos", socket["pos"])


def compile_weapon(manifest_path: str, out_dir: Optional[str] = None, log: Callable[[str], None] = print) -> Dict[str, Any]:
    m = load_weapon_manifest(manifest_path)
    out_dir = out_dir or m["_output_path"]
    src = Gltf.load(m["_source_path"])
    doc = copy.deepcopy(src.doc)
    for n, name in zip(doc["nodes"], sanitize_names([n.get("name") for n in doc["nodes"]])):
        n["name"] = name
    _apply_source_transform(doc, m["source_transform"])
    world = Gltf(doc, src.bin).node_world_matrices()
    node_names = {n.get("name") for n in doc["nodes"]}
    for part in m["parts"]:
        for j in part.get("joints", []):
            if j not in node_names:
                raise ValueError("%s: part '%s' names bone '%s', which the model does not have" % (m["id"], part["name"], j))
    for name, sk in m["sockets"].items():
        if "bone" in sk and sk["bone"] not in node_names:
            raise ValueError("%s: socket '%s' rides bone '%s', which the model does not have" % (m["id"], name, sk["bone"]))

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

    src_mats = doc.get("materials", [])
    out_materials: List[Dict[str, Any]] = []
    taken: Dict[str, int] = {}
    image_files: Dict[int, str] = {}
    for i, mat in enumerate(src_mats):
        name = mat.get("name") or "material_%d" % i
        prof = classify(name, [], mat)
        mean = np.array(mat.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])[:3], dtype=np.float64)
        luma = float(mean @ np.array([0.2126, 0.7152, 0.0722]))
        tex_info = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        albedo_rel = None
        if tex_info is not None:
            img_idx = src.doc["textures"][tex_info["index"]]["source"]
            data, _ = src.image_bytes(img_idx)
            if img_idx not in image_files:
                image_files[img_idx] = "textures/%s_albedo.png" % slugify(src.doc["images"][img_idx].get("name") or "image_%d" % img_idx, {})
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
        out_materials.append(material_entry("weapon", "weapon", "metal", {}, np.array([0.8, 0.8, 0.85]), 0.8, 1.0))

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
            p.colors = default_colors(p, np.ones(len(p.world)), np.zeros(len(p.world)))

    for oi, entry in enumerate(out_materials):
        segs, tri_sets = [], []
        for mi, prims in sorted(mesh_prims.items()):
            fm = np.concatenate([np.full(len(p.tris), p.material) for p in prims])
            mask = fm == oi
            if not mask.any():
                continue
            edges = mesh_feature_edges(combined[mi], fm)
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
        ilm = bake_ilm(entry["profile"], pos, uvs, tris, cav, segments)
        rel = "textures/%s_ilm.png" % entry["slug"]
        save_png_rgba(os.path.join(out_dir, rel), ilm)
        entry["ilm_texture"] = rel
        s = {"profile": entry["profile"], "triangles": int(len(tris)), "ink_segments": int(len(segments))}
        s.update(ilm_stats(ilm))
        stats["materials"][entry["name"]] = s

    sockets = {}
    for name in sorted(m["sockets"]):
        sk = m["sockets"][name]
        sockets[name] = {"pos": [float(v) for v in sk["pos"]], "rot_deg": [float(v) for v in sk.get("rot_deg", [0, 0, 0])]}
        if "bone" in sk:
            # pos / rot are then relative to that bone; rest_pos is where it sits in weapon space at rest
            sockets[name]["bone"] = sk["bone"]
            bi = next(i for i, n in enumerate(doc["nodes"]) if n.get("name") == sk["bone"])
            sockets[name]["rest_pos"] = [round(float(v), 5) for v in (world[bi] @ np.r_[sk["pos"], 1.0])[:3]]
    bundle = {
        "schema_version": 2,
        "generator": GENERATOR,
        "weapon_id": m["id"],
        "display_name": m.get("display_name", m["id"]),
        "archetype": m["archetype"],
        "model_file": "weapon.glb",
        "materials": out_materials,
        "sockets": sockets,
        "finger_preset": m["finger_preset"],
        "default_grip_mode": m["default_grip_mode"],
        "primary_hand": m["primary_hand"],
        "trail": m.get("trail") or {"color": [1, 1, 1, 1], "width": 0.3},
        "blade_length": round(float(np.linalg.norm(np.array(_rest(sockets["blade_tip"])) - np.array(_rest(sockets["blade_base"])))), 5),
    }
    bundle["parts"] = m["parts"]
    for k, plain in (("pair", False), ("blade_follow", "hand"), ("blade_tilt_deg", 12.0)):      # only what differs: old bundles stay as they are
        if m[k] != plain:
            bundle[k] = m[k]
    if m.get("heavy_head"):
        bundle["heavy_head"] = [[float(y) for y in x] if isinstance(x, list) else float(x) for x in m["heavy_head"]]
    if m.get("fingers"):
        bundle["finger_curls"] = {k: [float(x) for x in v] for k, v in m["fingers"].items()}
    # skinned weapons keep their inverse bind matrices, as skinned gear does
    inverse_binds = {si: src.read_accessor(sk["inverseBindMatrices"]) for si, sk in enumerate(src.doc.get("skins", []))
                     if "inverseBindMatrices" in sk}
    write_glb(os.path.join(out_dir, "weapon.glb"), doc, mesh_prims, out_materials, lambda p, prof: p.material, inverse_binds, {})
    write_json(os.path.join(out_dir, "weapon_bundle.json"), bundle)
    stats["vertices"] = int(sum(len(p.world) for prims in mesh_prims.values() for p in prims))
    stats["out_dir"] = out_dir
    log("[lumina] %s: %d verts, %d materials, sockets %s -> %s" % (m["id"], stats["vertices"], len(out_materials), ",".join(sockets), out_dir))
    return stats
