# SPDX-License-Identifier: MPL-2.0
"""VRM character -> Lumina character bundle (model.glb + textures/ + lumina_rig.json)."""
from __future__ import annotations

import copy
import io
import json
import os
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import numpy as np
from PIL import Image

from . import GENERATOR
from .face_sdf import FaceFrame, bake_face_sdf, face_uv_rect, fit_face_frame, transfer_head_normals
from .part_swap import compose_source
from .gltf_io import Gltf
from .inner_ink import INK_CROWDED, ink_crowding, NO_CREASE_PROFILES, angel_ring_mask, bake_ilm, edge_segments, face_hair_shadow, ilm_stats, segment_count
from .material_classifier import classify, image_mean_linear, is_emissive, material_entry, slugify
from .raster import raster_triangles
from .mesh_pipeline import (Prim, default_colors, ensure_normals, mesh_feature_edges, process_mesh, read_mesh,
                            sanitize_names, save_png_gray, save_png_rgba, save_texture_bytes, write_glb, write_json)
from .schemas import ManifestError, load_character_manifest
from .smooth_normals import oct_decode
from .vrm_parser import FINGER_JOINTS, humanoid_to_rig, normalize_vrm0_nodes, parse_vrm

# Dihedral angle (degrees) above which a *hard* edge is inked, per profile. Skin stays clean (only
# real folds), cloth and armour keep their seams and pleats, low-poly hair keeps only sharp folds.
CREASE_BY_PROFILE = {"skin": 50.0, "face": 50.0, "hair": 65.0, "hair_front": 65.0, "eye": 89.0,
                     "eyebrow_lash": 60.0, "cloth": 38.0, "metal": 38.0, "emissive": 38.0}
# The bangs shadow is the front hair's footprint seen head-on (a slightly raised view), shifted
# down by BANGS_DROP so it shows as a band on the visible forehead just below each bang tip.
BANGS_VIEW = np.array([0.0, 0.25, 1.0])
BANGS_DROP = np.array([0.0, 0.025, 0.0])

OUTLINE_BY_PROFILE = {"eye": 0.0, "eyebrow_lash": 0.3, "face": 0.75, "hair": 1.0, "hair_front": 0.85, "skin": 1.0,
                      "cloth": 1.0, "metal": 1.0, "emissive": 0.6}
ZPUSH_BY_PROFILE = {"eye": 1.0, "eyebrow_lash": 0.8}


def _descendants(doc: Dict[str, Any], root: int) -> Set[int]:
    out = {root}
    stack = [root]
    nodes = doc["nodes"]
    while stack:
        n = stack.pop()
        for c in nodes[n].get("children", []):
            if c not in out:
                out.add(c)
                stack.append(c)
    return out


def compile_character(manifest_path: str, out_dir: Optional[str] = None, log: Callable[[str], None] = print) -> Dict[str, Any]:
    m = load_character_manifest(manifest_path)
    out_dir = out_dir or m["_output_path"]
    if not os.path.isfile(m["_source_path"]):
        raise ManifestError("no base body at %s. Base bodies are not kept in the repository: run `python scripts/fetch_sample_assets.py --only vroid` once, "
                            "or copy project/samples/raw/vroid from another checkout" % m["_source_path"])
    src = Gltf.load(m["_source_path"])
    # recipe parts (swapped artist hair, outfit, proportions) compose onto the base before anything
    # reads it, so the rest of the pipeline sees one ordinary VRM
    src, parts_report = compose_source(src, m, log)
    parsed = parse_vrm(src)
    flip = parsed["version"] == 0
    doc = copy.deepcopy(src.doc)
    if flip:
        normalize_vrm0_nodes(doc, parsed)
    names = sanitize_names([n.get("name") for n in doc["nodes"]])
    for n, name in zip(doc["nodes"], names):
        n["name"] = name
    world = Gltf(doc, src.bin).node_world_matrices()
    bake = m["bake"]
    log("[lumina] %s: VRM %s, %d nodes, %d meshes, %d materials" % (
        m["id"], "1.0" if parsed["version"] == 1 else "0.x", len(doc["nodes"]), len(doc.get("meshes", [])), len(doc.get("materials", []))))

    humanoid = parsed["humanoid"]
    head = humanoid["head"]
    head_pos = world[head][:3, 3]
    head_set = _descendants(doc, head)
    finger_nodes = {humanoid[side + j] for side in ("left", "right") for j in FINGER_JOINTS if side + j in humanoid}

    # ------------------------------------------------------------------ read primitives
    mesh_prims: Dict[int, List[Prim]] = {}
    mesh_node: Dict[int, int] = {}
    for ni, node in enumerate(doc["nodes"]):
        if "mesh" not in node or node["mesh"] in mesh_prims:
            continue
        mi = node["mesh"]
        prims = read_mesh(src, mi, flip=flip)
        ensure_normals(prims)
        skin = doc["skins"][node["skin"]] if "skin" in node else None
        for p in prims:
            pos = p.attrs["POSITION"]
            if skin is None:
                w = world[ni]
                p.world = pos @ w[:3, :3].T + w[:3, 3]
                p.dominant = np.full(len(pos), ni)
            else:
                p.world = pos
                joints = np.asarray(skin["joints"])
                j = p.attrs["JOINTS_0"].astype(np.int64)
                wts = p.attrs["WEIGHTS_0"]
                p.dominant = joints[j[np.arange(len(j)), np.argmax(wts, axis=1)]]
        mesh_prims[mi] = prims
        mesh_node[mi] = ni

    # ------------------------------------------------------------------ classify profiles
    src_mats = doc.get("materials", [])
    rules = m["material_profiles"]
    src_profile = [classify(mat.get("name", "material_%d" % i), rules, mat) for i, mat in enumerate(src_mats)]
    head_frac: Dict[Tuple[int, int], float] = {}
    for mi, prims in mesh_prims.items():
        for p in prims:
            frac = float(np.isin(p.dominant, list(head_set)).mean())
            head_frac[(mi, p.index)] = frac
            prof = src_profile[p.material] if p.material >= 0 else "cloth"
            mat = src_mats[p.material] if p.material >= 0 else {}
            if prof in ("skin", "face") and frac >= 0.6:
                prof = "face"
            elif prof == "face" and frac < 0.3:
                prof = "emissive" if is_emissive(mat) else "skin"
            p.profile = prof
            p.parts = [(np.arange(len(p.tris)), prof)]

    face_prims = [p for prims in mesh_prims.values() for p in prims if p.profile == "face"]
    frame: Optional[FaceFrame] = None
    if face_prims:
        frame = fit_face_frame(np.concatenate([p.world for p in face_prims]), head_pos, parsed["look_at"]["offset_from_head"])

    # ------------------------------------------------------------------ hair_front split
    has_front = any(p.profile == "hair_front" for prims in mesh_prims.values() for p in prims)
    if frame is not None and not has_front:
        for mi, prims in mesh_prims.items():
            for p in prims:
                if p.profile != "hair" or head_frac[(mi, p.index)] < 0.5:
                    continue
                cen = p.world[p.tris].mean(axis=1)
                front = ((cen[:, 2] > frame.center[2] + 0.35 * (frame.front_z - frame.center[2]))
                         & (cen[:, 1] > frame.eye_y - 0.25 * frame.half_height)
                         & (np.abs(cen[:, 0] - frame.center[0]) < 1.05 * frame.half_width))
                if front.sum() >= 4 and (~front).sum() > 0:
                    p.parts = [(np.nonzero(~front)[0], "hair"), (np.nonzero(front)[0], "hair_front")]

    # ------------------------------------------------------------------ output materials
    out_key: Dict[Tuple[int, str], int] = {}
    order: List[Tuple[int, str]] = []
    for mi in sorted(mesh_prims):
        for p in mesh_prims[mi]:
            for _sub, prof in p.parts:
                key = (p.material, prof)
                if key not in out_key:
                    out_key[key] = len(order)
                    order.append(key)
    profiles_per_src: Dict[int, Set[str]] = {}
    for mat_idx, prof in order:
        profiles_per_src.setdefault(mat_idx, set()).add(prof)

    os.path.join(out_dir, "textures")
    slugs_taken: Dict[str, int] = {}
    image_files: Dict[int, str] = {}
    pictures_taken: Dict[str, int] = {}                       # four pictures may all be called "baseColor"
    out_materials: List[Dict[str, Any]] = []
    for mat_idx, prof in order:
        mat = src_mats[mat_idx] if mat_idx >= 0 else {"name": "default"}
        base_name = mat.get("name") or "material_%d" % mat_idx
        name = base_name
        if len(profiles_per_src[mat_idx]) > 1 and prof != src_profile[mat_idx]:
            name = "%s_%s" % (base_name, prof)
        slug = slugify(name, slugs_taken)
        tex_info = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        albedo_rel = None
        mean = np.array(mat.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])[:3], dtype=np.float64)
        luma = float(mean @ np.array([0.2126, 0.7152, 0.0722]))
        if tex_info is not None:
            img_idx = src.doc["textures"][tex_info["index"]]["source"]
            data, _mime = src.image_bytes(img_idx)
            if img_idx not in image_files:
                img_name = slugify(src.doc["images"][img_idx].get("name") or "image_%d" % img_idx, pictures_taken)
                image_files[img_idx] = "textures/%s_albedo.png" % img_name
                save_texture_bytes(os.path.join(out_dir, image_files[img_idx]), data)
            albedo_rel = image_files[img_idx]
            tex_mean, _l = image_mean_linear(data)
            mean = tex_mean * mean
            luma = float(mean @ np.array([0.2126, 0.7152, 0.0722]))
        entry = material_entry(name, slug, prof, mat, mean, luma, float(bake["outline_width"]))
        if albedo_rel:
            entry["albedo_texture"] = albedo_rel
            tt = tex_info.get("extensions", {}).get("KHR_texture_transform")
            if tt:
                entry["albedo_uv_offset"] = list(tt.get("offset", [0, 0]))
                entry["albedo_uv_scale"] = list(tt.get("scale", [1, 1]))
        entry["source_material"] = base_name
        out_materials.append(entry)

    # ------------------------------------------------------------------ neck band
    neck_band = None
    if frame is not None and "neck" in humanoid:
        neck_y = float(world[humanoid["neck"]][1, 3])
        chin_y = float(frame.center[1] - 0.95 * frame.half_height)
        neck_band = (neck_y - 0.04, chin_y + 0.01) if chin_y > neck_y - 0.04 else None
    neck_axis = np.array([frame.center[0], frame.center[2]]) if frame is not None else None
    neck_radius = float(frame.half_width * 1.3) if frame is not None else 0.0

    def in_neck_band(world_pts: np.ndarray) -> np.ndarray:
        """Throat region: between the neck bone and the chin AND within the neck's radius (a height
        slice alone would also catch shoulders and T-posed arms)."""
        y_ok = (world_pts[:, 1] > neck_band[0]) & (world_pts[:, 1] < neck_band[1])
        r = np.hypot(world_pts[:, 0] - neck_axis[0], world_pts[:, 2] - neck_axis[1])
        return y_ok & (r < neck_radius)
    skin_mats = [oi for oi, (_m, prof) in enumerate(order) if prof in ("skin", "face")]

    # ------------------------------------------------------------------ geometry
    combined_by_mesh = {}
    for mi in sorted(mesh_prims):
        prims = mesh_prims[mi]
        if frame is not None and bake["face_sdf"]:
            for p in prims:
                if p.profile == "face":
                    p.attrs["NORMAL"] = transfer_head_normals(frame, p.world, p.attrs["NORMAL"])
        combined_by_mesh[mi] = process_mesh(prims, smooth_normals=bool(bake["smooth_normals"]))
        combined_by_mesh[mi]["world"] = np.concatenate([p.world for p in prims])
        for p in prims:
            n = len(p.attrs["POSITION"])
            vert_profile = np.array([p.profile] * n, dtype=object)
            for sub, prof in p.parts:
                vert_profile[np.unique(p.tris[sub].reshape(-1))] = prof
            outline = np.array([OUTLINE_BY_PROFILE[v] for v in vert_profile])
            zpush = np.array([ZPUSH_BY_PROFILE.get(v, 0.0) for v in vert_profile])
            if p.material >= 0 and "graft_garment__drawn_" in (src_mats[p.material].get("name") or ""):
                zpush[:] = 0.5                                # finely sculpted cloth: its outline shell would peek through every fold
                p.cavity = np.zeros_like(p.cavity)            # its folds are in the paint; shading them again makes blotches
            outline = outline * np.where(np.isin(p.dominant, list(finger_nodes)), 0.55, 1.0)
            if frame is not None:
                is_face = vert_profile == "face"
                if is_face.any():
                    f = frame.frontal(p.world[is_face])
                    ax = np.clip(np.abs(f[:, 0]), 0.0, 1.0)
                    front = frame.frontness(p.world[is_face])
                    taper = 0.3 + 0.7 * np.clip((ax - 0.4) / 0.55, 0.0, 1.0)
                    outline[is_face] = OUTLINE_BY_PROFILE["face"] * np.maximum(taper, 1.0 - front)
                    zpush[is_face] = np.clip((0.25 + 0.75 * (1.0 - ax)) * front, 0.0, 1.0)
            if neck_band is not None:
                # taper the hull to a hairline across the throat (collar / neck seam), never a ring
                in_neck = in_neck_band(p.world) & np.isin(vert_profile, ["skin", "face"])
                outline = np.where(in_neck, outline * 0.3, outline)
            p.colors = default_colors(p, outline, zpush)

    # ------------------------------------------------------------------ bakes
    face_tri_material: Dict[int, np.ndarray] = {}
    edges_by_mesh = {}
    for mi in sorted(mesh_prims):
        prims = mesh_prims[mi]
        fm = []
        for p in prims:
            per = np.zeros(len(p.tris), dtype=np.int64)
            for sub, prof in p.parts:
                per[sub] = out_key[(p.material, prof)]
            fm.append(per)
        face_tri_material[mi] = np.concatenate(fm)
        # Seams are inked between *source* materials only: parts the compiler split off one material
        # (hair -> hair_front, skin -> face) are the same painted surface, and their split runs along
        # triangle edges, which would ink a sawtooth across it.
        src_of_out = np.array([m for m, _p in order], dtype=np.int64)
        face_thr = np.array([CREASE_BY_PROFILE.get(order[oi][1], 38.0) for oi in face_tri_material[mi]])
        # zero face creases: no mesh edge is ever inked onto a face-profile material
        face_out_mats = np.array([oi for oi, (_m, prof) in enumerate(order) if prof in NO_CREASE_PROFILES], dtype=np.int64)
        no_crease = np.isin(face_tri_material[mi], face_out_mats) if len(face_out_mats) else None
        edges_by_mesh[mi] = mesh_feature_edges(combined_by_mesh[mi], src_of_out[face_tri_material[mi]], face_thr,
                                               no_crease=no_crease)
        hair_mats = [oi for oi, (_m, prof) in enumerate(order) if prof in ("hair", "hair_front")]
        if hair_mats:
            # hair cards are open sheets: their borders are "hems" everywhere, and where cards overlap
            # at the crown those hem lines cross into a web; the hull outline already draws the strands
            on_hair = np.isin(face_tri_material[mi][edges_by_mesh[mi]["face"]], hair_mats)
            edges_by_mesh[mi]["hem"] = edges_by_mesh[mi]["hem"] & ~on_hair
        if neck_band is not None:
            # the head mesh's neck cut and the body's collar meet at the throat: both are open hems,
            # and inking both drew a heavy ring around the neck
            comb = combined_by_mesh[mi]
            e = edges_by_mesh[mi]
            in_band = in_neck_band(comb["world"][comb["tris"][e["face"], e["local"]]])
            on_skin = np.isin(face_tri_material[mi][e["face"]], skin_mats)
            e["hem"] = e["hem"] & ~(in_band & on_skin)
            # The VRoid scalp meets the face on a separate open border.
            # Do not paint a seam across the skull when the cut is exposed.
            if m.get("scalp_sections") == []:
                high = comb["world"][comb["tris"][e["face"],e["local"]],1] > frame.eye_y
                e["hem"] &= ~(high & on_skin)

    head_radius = float(frame.half_height * 1.25) if frame is not None else 0.12
    head_center = frame.center if frame is not None else head_pos
    stats: Dict[str, Any] = {"materials": {}}
    for oi, (mat_idx, prof) in enumerate(order):
        entry = out_materials[oi]
        segs, tri_sets = [], []
        for mi in sorted(mesh_prims):
            comb = combined_by_mesh[mi]
            mask = face_tri_material[mi] == oi
            if not mask.any():
                continue
            if bake["inner_ink"] and "graft_garment__drawn_" not in entry["name"]:   # painted from drawings: the lines are there
                uv_all = np.concatenate([p.attrs["TEXCOORD_0"] for p in mesh_prims[mi]])
                segs.append(edge_segments(uv_all, comb["tris"], edges_by_mesh[mi], mask))
            off = 0
            for p in mesh_prims[mi]:
                local_mask = mask[off: off + len(p.tris)]
                off += len(p.tris)
                if local_mask.any():
                    tri_sets.append((p, p.tris[local_mask]))
        segments = np.concatenate(segs) if segs else np.zeros((0, 2, 2))
        pos = np.concatenate([p.world for p, _ in tri_sets])
        uvs = np.concatenate([p.attrs["TEXCOORD_0"] for p, _ in tri_sets])
        cav = np.concatenate([p.colors[:, 2] for p, _ in tri_sets])
        offs = np.cumsum([0] + [len(p.world) for p, _ in tri_sets])
        tris = np.concatenate([t + offs[k] for k, (_p, t) in enumerate(tri_sets)])
        spec = angel_ring_mask(pos, head_center, head_radius) if prof in ("hair", "hair_front") else None
        ilm = bake_ilm(prof, pos, uvs, tris, cav, segments, spec)
        crowd = ink_crowding(ilm, uvs, tris)
        if crowd > INK_CROWDED:
            log("[lumina] %s: %s: ink lines would cover %d%% of its picture (many pieces share one patch of it), so it gets none inside; its outline stays" % (m["id"], entry["name"], round(100 * crowd)))
            ilm[..., 0] = 0.0
        if prof == "face" and frame is not None and bake["face_sdf"]:
            hair_sets = [(p, p.tris[sub]) for prims in mesh_prims.values() for p in prims for sub, hp in p.parts if hp == "hair_front"]
            if hair_sets:
                hpos = np.concatenate([p.world for p, _ in hair_sets])
                hoffs = np.cumsum([0] + [len(p.world) for p, _ in hair_sets])
                htris = np.concatenate([t + hoffs[k] for k, (_p, t) in enumerate(hair_sets)])
                bangs = face_hair_shadow(pos, uvs, tris, hpos, htris, BANGS_VIEW, max_distance=0.05, shift=BANGS_DROP)
                # the bangs shadow is a band across the forehead: it stops at brow level, eyes stay lit
                tcov = np.zeros(bangs.shape, dtype=bool)
                fy = raster_triangles(bangs.shape[0], uvs, tris, frame.frontal(pos)[:, 1], coverage=tcov)[..., 0]
                bangs = bangs * (fy > 0.3) * tcov
                # ILM B carries forced shadow: cavity bias stays <= 0.5, the bangs shadow is 1.0
                ilm[..., 2] = np.maximum(ilm[..., 2], bangs)
                float(bangs.mean())
                entry["bangs_shadow"] = True
        ilm_rel = "textures/%s_ilm.png" % entry["slug"]
        save_png_rgba(os.path.join(out_dir, ilm_rel), ilm)
        entry["ilm_texture"] = ilm_rel
        mstats = {"profile": prof, "triangles": int(len(tris)), "ink_segments": int(len(segments))}
        mstats.update(ilm_stats(ilm))
        if prof == "face" and frame is not None and bake["face_sdf"]:
            rect = face_uv_rect(uvs[np.unique(tris.reshape(-1))])
            sdf = bake_face_sdf(frame, pos, uvs, tris, rect)
            sdf_rel = "textures/%s_face_sdf.png" % entry["slug"]
            save_png_gray(os.path.join(out_dir, sdf_rel), sdf)
            entry["face_sdf_texture"] = sdf_rel
            if rect is not None:
                entry["face_uv_rect"] = rect
            mstats["face_sdf_mean"] = float(sdf.mean())
        stats["materials"][entry["name"]] = mstats

    # ------------------------------------------------------------------ rig json
    node_name = [n["name"] for n in doc["nodes"]]
    target_names: Dict[int, List[str]] = {}
    for mi, mesh in enumerate(doc.get("meshes", [])):
        tn = (mesh.get("extras") or {}).get("targetNames")
        if not tn:
            tn = (mesh["primitives"][0].get("extras") or {}).get("targetNames") if mesh.get("primitives") else None
        count = len(mesh["primitives"][0].get("targets", [])) if mesh.get("primitives") else 0
        if count:
            target_names[mi] = [str(x) for x in (tn or [])][:count] + ["morph_%d" % i for i in range(len(tn or []), count)]

    from .face_parts import bared_grin, painted_white, split_sides, wide_stare

    def white_of(p):
        info = (src_mats[p.material] if p.material >= 0 else {}).get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if info is None or "TEXCOORD_0" not in p.attrs:
            return np.zeros(len(p.attrs["POSITION"]), dtype=bool)
        data, _ = src.image_bytes(src.doc["textures"][info["index"]]["source"])
        return painted_white(p.attrs["TEXCOORD_0"], np.asarray(Image.open(io.BytesIO(data)).convert("RGB")))
    for mi, names_ in target_names.items():
        if mi in mesh_prims and bake.get("face_grin"):        # `bake: {face_grin: true}`: a grin through shut teeth, `mouth.grin`
            bared_grin(mesh_prims[mi], names_, [white_of(p) for p in mesh_prims[mi]])
            wide_stare(mesh_prims[mi], names_)
        if mi in mesh_prims and bake.get("face_sides"):       # `bake: {face_sides: true}`: every face part also by halves
            split_sides(mesh_prims[mi], names_)

    def bind_list(binds):
        out = []
        for bnd in binds:
            node = doc["nodes"][bnd["node"]]
            names_ = target_names.get(node.get("mesh", -1), [])
            morph = names_[bnd["index"]] if bnd["index"] < len(names_) else "morph_%d" % bnd["index"]
            out.append({"mesh": node_name[bnd["node"]], "morph": morph, "weight": round(bnd["weight"], 5)})
        return out

    expressions = {k: bind_list(v) for k, v in parsed["expressions"].items()}
    uv_binds = {}
    for k, binds in parsed["expression_uv_binds"].items():
        lst = []
        for bnd in binds:
            for oi, (mat_idx, _prof) in enumerate(order):
                if mat_idx == bnd["material"]:
                    lst.append({"material": out_materials[oi]["name"], "offset": bnd["offset"], "scale": bnd["scale"]})
        if lst:
            uv_binds[k] = lst

    springs = []
    for s in parsed["springs"]:
        first = s["joint_settings"][0]
        springs.append({
            "name": s["name"],
            "joints": [node_name[j] for j in s["joints"]],
            "stiffness": first["stiffness"], "drag": first["drag"], "gravity_power": first["gravity_power"],
            "gravity_dir": first["gravity_dir"], "hit_radius": first["hit_radius"],
            "joint_settings": s["joint_settings"],
            "colliders": [{"bone": node_name[parsed["colliders"][ci]["node"]], "shape": parsed["colliders"][ci]["shape"],
                           "offset": parsed["colliders"][ci]["offset"], "radius": parsed["colliders"][ci]["radius"],
                           "tail": parsed["colliders"][ci]["tail"]} for ci in s["colliders"]],
        })

    meta = parsed["meta"]
    rig = {
        "schema_version": 1,
        "generator": GENERATOR,
        "character_id": m["id"],
        "display_name": m.get("display_name", m["id"]),
        "model_file": "model.glb",
        "scale": float(m["scale"]),
        "source": {"format": "vrm", "vrm_version": "1.0" if parsed["version"] == 1 else "0.x",
                   "file": os.path.basename(m["_source_path"]), "license": m.get("license"),
                   "license_url": meta.get("licenseUrl") or meta.get("otherLicenseUrl"),
                   "authors": meta.get("authors") or ([meta["author"]] if meta.get("author") else []),
                   "credit_notation": meta.get("creditNotation"), "model_name": meta.get("name") or meta.get("title")},
        "humanoid_bones": humanoid_to_rig({k: node_name[v] for k, v in humanoid.items()}),
        "expressions": expressions,
        "expression_flags": parsed["expression_flags"],
        "expression_uv_binds": uv_binds,
        "look_at": parsed["look_at"],
        "spring_chains": springs,
        "node_constraints": [{"bone": node_name[c["node"]], "source": node_name[c["source"]], "type": c["type"],
                              "weight": c["weight"], "axis": c["axis"]} for c in parsed["constraints"]] + list((src.doc.get("extras") or {}).get("lumina_follows") or []),
        "materials": out_materials,
        "default_skin": m["default_skin"],
        "hidden_nodes": [n for n in (m.get("hide_nodes") or []) if n in node_name],
        "skins": {sid: {"display_name": s.get("display_name", sid), "type": s.get("type", "palette"),
                        "material_overrides": s.get("material_overrides") or {},
                        "attachment_overrides": s.get("attachment_overrides") or {},
                        "attachments": s.get("attachments") or {}} for sid, s in sorted(m["_skins"].items())},
    }
    # Rig-declared modular equipment: each entry points at a compiled attachment bundle (path
    # relative to this bundle directory) plus per-character slot placement overrides.
    if m.get("attachments"):
        rig_attachments = []
        for a in m["attachments"]:
            bundle_abs = a["_bundle_abs"]
            bundle_json = os.path.join(bundle_abs, "attachment_bundle.json")
            att_id = a.get("attachment_id", "")
            if not att_id and os.path.isfile(bundle_json):
                with open(bundle_json) as fh:
                    att_id = json.load(fh).get("attachment_id", "")
            entry = {"attachment_id": att_id, "slot": a["slot"], "bone": a["bone"],
                     "bundle": os.path.relpath(bundle_abs, out_dir).replace(os.sep, "/")}
            for key in ("offset_pos", "offset_rot_deg", "scale", "reach_extension_m"):
                if key in a:
                    entry[key] = a[key]
            if a.get("hidden"):
                entry["hidden"] = True
            rig_attachments.append(entry)
        rig["attachments"] = rig_attachments
    if parts_report:
        rig["parts"] = parts_report
    if frame is not None:
        rig["face"] = {"head_bone": node_name[head], "frame": frame.to_json(),
                       "center_offset_from_head": [round(float(v), 5) for v in (frame.center - head_pos)]}

    inverse_binds = {si: src.read_accessor(s["inverseBindMatrices"]) for si, s in enumerate(src.doc.get("skins", []))
                     if "inverseBindMatrices" in s}
    write_glb(os.path.join(out_dir, "model.glb"), doc, mesh_prims, out_materials,
              lambda p, prof: out_key[(p.material, prof)], inverse_binds, target_names, flip=flip)
    write_json(os.path.join(out_dir, "lumina_rig.json"), rig)
    if m.get("drawn_garments"):
        from .face_portrait import Bundle
        from .girth import mark_sleeves, measure
        measure(out_dir)
        dressed = Bundle(out_dir)
        if dressed.rig.get("skirt"):
            mark_sleeves(dressed)
    if m.get("face_portrait"):
        from .face_portrait import fit_portrait
        stats["face_portrait"] = fit_portrait(out_dir, m["face_portrait"], log)
    if m.get("bare_legs"):                                    # first, for shadows are laid over it
        from .bare_skin import bare_legs
        bare_legs(out_dir, log)
    if m.get("skin_shade"):
        from .bare_skin import lay_on
        lay_on(out_dir, m["_skin_shade_abs"], float(m.get("skin_shade_strength", 1.4)), log)

    stats["vertices"] = int(sum(len(p.attrs["POSITION"]) for prims in mesh_prims.values() for p in prims))
    stats["triangles"] = int(sum(len(p.tris) for prims in mesh_prims.values() for p in prims))
    stats["edges"] = {k: sum(segment_count(e)[k] for e in edges_by_mesh.values()) for k in ("crease", "hem", "seam")}
    stats["profiles"] = {e["name"]: e["profile"] for e in out_materials}
    stats["out_dir"] = out_dir
    log("[lumina] %s: %d verts, %d tris, %d materials -> %s" % (m["id"], stats["vertices"], stats["triangles"], len(out_materials), out_dir))
    return stats


def decode_check(p: Prim) -> float:
    """Max angular error (radians) between stored smooth normals and their UV2 round trip."""
    from .smooth_normals import decode_tangent_space
    dec = decode_tangent_space(p.uv2, p.attrs["NORMAL"], p.tangents)
    dots = np.clip(np.einsum("ij,ij->i", dec, p.smooth), -1.0, 1.0)
    return float(np.arccos(dots).max()) if len(dots) else 0.0


__all__ = ["compile_character", "decode_check", "oct_decode"]
