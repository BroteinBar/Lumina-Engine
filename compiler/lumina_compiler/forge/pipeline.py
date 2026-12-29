# SPDX-License-Identifier: MPL-2.0
"""The forge pipeline: drawing -> A-pose -> textured mesh -> rigged VRM -> compiled Lumina bundle.

    lumina-compile forge --input drawing.png --id my_hero --out build/my_hero [--config forge.yaml]

Layout of --out:
    apose/        stage 1: candidates, scores, the picked apose.png
    portrait/     stage 1b (v2): the 1024px face portrait (adopted via --face-input, cached, or
                  synthesized from the sheet with Qwen-Image 2.1 + optional character LoRA)
    views/        stage 1b (v2): side + back turnaround sheets (cached or generated)
    mesh/         stage 2: the image-to-3D worker's raw and textured output
    rig/          stage 3: cleaned mesh report, landmarks, weights report, previews, <id>.vrm
                  (v2 adds the 2K projected body texture, the grafted canonical head with its
                  expression morphs, and the portrait-projected face texture)
    character.yaml, compiled/<id>/   stage 4: manifest and the bundle from `lumina-compile character`
    forge_report.json   everything measured along the way, including the input fidelity audit

Stages whose outputs exist are reused, so a run can be resumed or re-run from any stage
(`--from-stage`). Stages 1, 1b (portrait / turnaround views) and 2 need the generative models;
3 and 4 are deterministic. Every generative stage accepts cached inputs (a portrait adopted with
--face-input, side/back sheets pre-placed in views/) so a run can proceed fully offline.
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict
from typing import Any, Dict, Optional, Tuple

import numpy as np
import yaml
from PIL import Image

from ..character_compiler import compile_character
from ..material_classifier import palette
from . import (auto_rig, canonical_head, face_landmarks, face_portrait, face_projection, input_validator,
               landmarks, mesh_cleanup, mesh_gen, pose_normalize, preview, texture_project, vrm_export)

STAGES = ["normalize", "mesh", "rig", "compile"]
BONE_LINES = [(b, t) for b, _p, t in auto_rig.SKELETON]
MANIFEST_PROFILES = [{"match": "^Face$", "profile": "face"}, {"match": "^Hair$", "profile": "hair"},
                     {"match": "^Body$", "profile": "cloth"}]


def _json(path: str, data: Any) -> None:
    with open(path, "w") as fh:
        json.dump(data, fh, indent=1, sort_keys=True, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))


def rig_stage(mesh_dir: str, rig_dir: str, char_id: str, cfg: Dict[str, Any], meta: Dict[str, Any], log=print,
              drawing: Optional[str] = None, portrait: Optional[str] = None,
              side_view: Optional[str] = None, back_view: Optional[str] = None,
              bangs_mm: float = 6.0) -> Dict[str, Any]:
    os.makedirs(rig_dir, exist_ok=True)
    mesh = mesh_cleanup.load_obj(os.path.join(mesh_dir, "textured.obj"))
    c = cfg["cleanup"]
    rep: Dict[str, Any] = {"cleanup": mesh_cleanup.cleanup(mesh, c["height"], c["source_forward"], c["min_tris"], c["max_tris"])}
    log("[forge] cleanup: %(triangles)d tris, height %(height).3f, forward %(source_forward)s" % rep["cleanup"])
    albedo = np.asarray(Image.open(mesh.texture).convert("RGB")) if mesh.texture else np.full((4, 4, 3), 200, np.uint8)
    H = float(mesh.pos[:, 1].max())
    j = landmarks.fit(mesh.pos, mesh.tris)
    problems = landmarks.validate(j, H)
    rep["landmarks"] = {k: [round(float(x), 4) for x in v] for k, v in j.items()}
    rep["landmark_problems"] = problems
    if problems:
        raise ValueError("skeleton fit failed: " + "; ".join(problems))
    face_uv = face_png = face_tex = None
    morphs = None
    head_vertex: Optional[Tuple[int, int]] = None
    if drawing and os.path.isfile(drawing):
        fp = face_projection.split_by_drawing(mesh.pos, mesh.uv, mesh.tris, Image.open(drawing), j, albedo)
        face_uv, face_tex = fp["face_uv"], fp["face_texture"]
        face_png = vrm_export.png_bytes(face_tex)
        mesh.pos, mesh.uv, mesh.tris = fp["pos"], fp["uv"], fp["tris"]
        split = {"labels": fp["labels"], "skin_rgb": fp["report"]["face_mask"]["skin_rgb"], **fp["report"]}
        albedo = fp["atlas"]
        Image.fromarray(albedo).save(os.path.join(rig_dir, "albedo_front_baked.png"))
        Image.fromarray((fp["face_mask"] * 255).astype(np.uint8)).save(os.path.join(rig_dir, "face_mask.png"))
        # Forge v2: re-project the body texture from the crisp multi-view sheets (2K,
        # silhouette-aligned, registration IoU targeted above the v1 0.8256), then refine the
        # mesh's depth profile against the side sheet so single-view puffiness comes out
        tc = cfg.get("texture", {})
        albedo, tp = texture_project.project_body(mesh.pos, mesh.tris, mesh.uv, albedo,
                                                  front_png=drawing, side_png=side_view, back_png=back_view,
                                                  size=int(tc.get("size", 2048)),
                                                  min_iou=float(tc.get("min_iou", 0.94)), log=log)
        rep["texture_project"] = tp
        Image.fromarray(albedo).save(os.path.join(rig_dir, "body_texture_2k.png"))
        # Forge v2: graft the canonical anime head in place of the fused face soup
        if portrait and os.path.isfile(portrait):
            gp = _graft_head(mesh, split, j, portrait, albedo, rig_dir, bangs_mm, log)
            mesh.pos, mesh.uv, mesh.tris = gp["pos"], gp["uv"], gp["tris"]
            split = {"labels": gp["labels"], "skin_rgb": split["skin_rgb"],
                     "counts": {n: int((gp["labels"] == i).sum()) for i, n in enumerate(["Face", "Hair", "Body"])}}
            face_uv, face_tex, face_png = gp["face_uv"], gp["face_tex"], gp["face_png"]
            morphs, head_vertex = gp["morphs"], gp["head_vertex"]
            rep["canonical_head"] = gp["report"]
    else:
        split = vrm_export.split_materials(mesh.pos, mesh.uv, mesh.tris, albedo, j)
    rep["materials"] = {k: v for k, v in split.items() if k != "labels"}
    log("[forge] materials: %s" % split["counts"])
    r = cfg["rig"]
    jidx, wts = auto_rig.solve_weights(mesh.pos, mesh.tris, j, r["max_influences"], r["smooth_iterations"])
    rep["weights"] = {"max_influences": int((wts > 0).sum(axis=1).max()), "unweighted_vertices": int((wts.sum(axis=1) < 0.99).sum())}
    if head_vertex is not None:
        # the grafted canonical head rides the head bone as one piece (expressions + head motion)
        sel = np.arange(head_vertex[0], head_vertex[1])
        rep["head_pin"] = auto_rig.pin_head(sel, mesh.pos, j, jidx, wts)
    pos, joints = mesh.pos, j
    if r["tpose"]:
        pos, joints, _rot = auto_rig.repose(mesh.pos, j, jidx, wts, auto_rig.tpose_targets())
        rep["tpose_deformation"] = auto_rig.deform_quality(mesh.pos, pos, mesh.tris)
        pos[:, 1] -= min(0.0, float(pos[:, 1].min()))          # never below the floor after re-posing
    rep["rest_min_y"] = round(float(pos[:, 1].min()), 5)
    # previews: A-pose with joints, material split, T-pose bind
    tri_col = vrm_export.sample(albedo, mesh.uv[mesh.tris].mean(axis=1))
    split_col = np.array([[235, 160, 140], [70, 90, 210], [150, 150, 150]], dtype=np.float64)[split["labels"]]
    views = [preview.render(mesh.pos, mesh.tris, tri_col, yaw) for yaw in (0, 90, 180)]
    views.append(preview.render(mesh.pos, mesh.tris, tri_col * 0.6, 0, joints=j, bones=BONE_LINES))
    views.append(preview.render(mesh.pos, mesh.tris, split_col, 0))
    views.append(preview.render(pos, mesh.tris, tri_col, 0, joints=joints, bones=BONE_LINES))
    preview.sheet(views, ["mesh front", "mesh side", "mesh back", "skeleton fit", "face/hair/body", "T-pose bind"]).save(
        os.path.join(rig_dir, "rig_preview.png"))
    # each material's own average colour (linear, area-weighted): the compiler derives a material's
    # shadow / terminator / rim palette from the mean of its whole texture, and these three share
    # one atlas, so the face would otherwise be shaded from the armour's colour
    cen_col = vrm_export.sample(albedo, mesh.uv[mesh.tris].mean(axis=1)) / 255.0
    if face_uv is not None:
        fsel = split["labels"] == vrm_export.FACE
        cen_col[fsel] = vrm_export.sample(np.asarray(face_tex), face_uv[mesh.tris[fsel]].mean(axis=1)) / 255.0
    lin = np.where(cen_col <= 0.04045, cen_col / 12.92, ((cen_col + 0.055) / 1.055) ** 2.4)
    tp = mesh.pos[mesh.tris]
    area = 0.5 * np.linalg.norm(np.cross(tp[:, 1] - tp[:, 0], tp[:, 2] - tp[:, 0]), axis=1)
    rep["material_means_linear"] = {}
    for mi, name in enumerate(vrm_export.MATERIAL_NAMES):
        sel = split["labels"] == mi
        if sel.any():
            rep["material_means_linear"][name] = [round(float(v), 5) for v in (lin[sel] * area[sel, None]).sum(axis=0) / area[sel].sum()]
    if face_uv is not None:
        eyes = vrm_export.find_eyes(pos, face_uv, mesh.tris, split["labels"], np.asarray(face_tex), joints, split["skin_rgb"])
    else:
        eyes = vrm_export.find_eyes(pos, mesh.uv, mesh.tris, split["labels"], albedo, joints, split["skin_rgb"])
    rep["eyes"] = {k: [round(x, 4) for x in v] for k, v in eyes.items()}
    if morphs is not None:
        # Forge v2: the canonical head carries real expression morphs; the v1 painted-eye blink
        # hack is superseded by the morph targets
        rep["expression_morphs"] = list(morphs.keys())
        blink = None
    else:
        blink = vrm_export.blink_deltas(pos, eyes) if len(eyes) == 2 else None
        if blink is not None:
            # only the face's own vertices close; a box reaching into hair or collar would drag it along
            face_v = np.zeros(len(pos), dtype=bool)
            face_v[np.unique(mesh.tris[split["labels"] == vrm_export.FACE])] = True
            blink[~face_v] = 0.0
            rep["blink_vertices"] = int((np.abs(blink).sum(axis=1) > 0).sum())
    if face_tex is not None:
        face_tex.save(os.path.join(rig_dir, "face_texture.png"))
    vrm_path = os.path.join(rig_dir, char_id + ".vrm")
    rep["vrm"] = vrm_export.write_vrm(vrm_path, pos, mesh.uv, mesh.tris, split["labels"], jidx, wts, joints,
                                      vrm_export.png_bytes(Image.fromarray(albedo)), meta, blink, face_uv, face_png,
                                      morphs=morphs)
    _json(os.path.join(rig_dir, "rig_report.json"), rep)
    return rep


SKIN_SLUGS = {"Face": [("face", "face")], "Hair": [("hair", "hair"), ("hair_hair_front", "hair_front")],
              "Body": [("body", "cloth")]}


def _graft_head(mesh: Any, split: Dict[str, Any], joints: Dict[str, np.ndarray], portrait: str,
                albedo: np.ndarray, rig_dir: str, bangs_mm: float, log=print) -> Dict[str, Any]:
    """Forge v2: fit the canonical anime head to the forged character's own landmarks and graft it
    in place of the fused face soup.

    The portrait's landmarks set the proportions (scale from chin-to-hair-top, measured identically
    on portrait and mesh); the mesh sets the world anchors (chin height from the drawing cut, hair
    top, face front, neck line). The lumpy face triangles are removed, the character's hair stays
    (bangs floated `bangs_mm` millimetres forward along +Z so they cast a crisp shadow on smooth
    skin without intersecting), the 1024px portrait is TPS-warped through its landmarks onto the
    canonical face's UV chart (bangs-free forehead — hair lives on the 3D hair geometry only), the
    skin fill is matched to the body's own neck tone across the seam, and every expression morph
    rides the head vertices."""
    prgb = np.asarray(Image.open(portrait).convert("RGB"))
    lm = face_landmarks.detect(prgb)
    anchors = canonical_head.world_anchors(mesh.pos, mesh.tris, split["labels"], joints, split)
    p = canonical_head.fit_params(lm, np.array([anchors["cx"], anchors["chin_y"], 0.0]),
                                  anchors["hair_top_world"], anchors["cx"], anchors["face_front_z"],
                                  anchors["neck_y"])
    # measure the forged body's collar front so the canonical neck base recesses strictly inside
    # high collars instead of clipping pale skin through their front (see canonical_head._profiles)
    collar_z = canonical_head.collar_front_z(mesh.pos, mesh.tris, split["labels"], anchors["cx"],
                                             anchors["neck_y"], anchors["chin_y"], p.neck_r)
    if collar_z is not None:
        p.collar_z = collar_z
    # neck seam: pull the face texture's skin fill halfway toward the body mesh's own neck tone
    skin = canonical_head.chin_skin(prgb, lm)
    neck = canonical_head.atlas_neck_colour(albedo, mesh.uv, mesh.pos, mesh.tris, split["labels"],
                                            anchors["neck_y"], anchors["chin_y"])
    matched = False
    neck_skin = None
    if neck is not None:
        # the matched tone belongs to the jaw/neck seam fill only; the forehead fill above the
        # brows keeps the portrait's own skin tone (see face_texture)
        neck_skin = canonical_head.match_neck_tone(skin, neck)
        matched = True
    ftx, frep = canonical_head.face_texture(prgb, lm, p, size=1024, neck_skin=neck_skin)
    g = canonical_head.graft(mesh.pos, mesh.uv, mesh.tris, split["labels"], p, bangs_mm=bangs_mm,
                             albedo=albedo)
    off, end = g["head_vertex"]
    face_uv = np.zeros((len(g["pos"]), 2))
    face_uv[off:end] = canonical_head.head_uv(p, {"pos": g["pos"][off:end]})
    face_tex = Image.fromarray(ftx)
    log("[forge] canonical head: %d verts grafted over %d fused-face tris removed (chin %.3f m, "
        "crown %.3f m, bangs +%.1f mm), %d expression morphs" % (
            end - off, g["report"]["face_triangles_removed"], p.chin_y, p.crown_y, bangs_mm,
            len(g["morphs"])))
    return {"pos": g["pos"], "uv": g["uv"], "tris": g["tris"], "labels": g["labels"],
            "head_vertex": g["head_vertex"], "face_uv": face_uv, "face_tex": face_tex,
            "face_png": vrm_export.png_bytes(face_tex), "morphs": g["morphs"],
            "report": {**g["report"], **frep, "neck_skin_matched": matched,
                       "collar_front_z": collar_z, "neck_recessed": collar_z is not None,
                       "params": {k: round(float(v), 4) for k, v in asdict(p).items()}}}


def write_default_skin(out_dir: str, means: Dict[str, Any]) -> str:
    """skins/default.yaml: per-material palettes from each material's own measured colour."""
    over: Dict[str, Any] = {}
    for name, targets in SKIN_SLUGS.items():
        if name not in means:
            continue
        for slug, profile in targets:
            pal = palette(np.asarray(means[name], dtype=np.float64), profile)
            over[slug] = {k: pal[k] for k in ("shadow_color", "terminator_color", "ink_color", "rim_color") if k in pal}
    os.makedirs(os.path.join(out_dir, "skins"), exist_ok=True)
    path = os.path.join(out_dir, "skins", "default.yaml")
    with open(path, "w") as fh:
        fh.write("# Written by `lumina-compile forge`: palettes from each material's own colour (the materials\n"
                 "# share one texture atlas, whose overall mean would give every material the same palette).\n")
        yaml.safe_dump({"version": 1, "id": "default", "type": "palette", "display_name": "Default",
                        "material_overrides": over}, fh, sort_keys=True)
    return path


def write_manifest(out_dir: str, char_id: str, display_name: str, license_text: str,
                   means: Optional[Dict[str, Any]] = None) -> str:
    manifest = {
        "version": 1, "id": char_id, "display_name": display_name,
        "source": "rig/%s.vrm" % char_id, "source_format": "vrm", "license": license_text,
        # `output:` resolves against the manifest folder's parent (the samples' category layout), so
        # name this folder explicitly: the bundle lands in <out>/compiled/<id> either way
        "output": "%s/compiled/%s" % (os.path.basename(os.path.abspath(out_dir)), char_id), "scale": 1.0,
        "default_skin": "default",
        "material_profiles": MANIFEST_PROFILES,
        "bake": {"face_sdf": True, "inner_ink": True, "smooth_normals": True, "outline_width": 1.0},
    }
    if means:
        write_default_skin(out_dir, means)
        manifest["skins"] = {"default": "skins/default.yaml"}
    path = os.path.join(out_dir, "character.yaml")
    with open(path, "w") as fh:
        fh.write("# Written by `lumina-compile forge`: the forged VRM goes through the ordinary character compiler.\n")
        yaml.safe_dump(manifest, fh, sort_keys=False)
    return path


def run(input_png: str, char_id: str, out_dir: str, cfg: Dict[str, Any], skip_normalize: bool = False,
        from_stage: Optional[str] = None, pick_seed: Optional[int] = None, display_name: Optional[str] = None,
        license_text: str = "unspecified: follows the rights of the input artwork", log=print,
        face_input: Optional[str] = None, lora: Optional[str] = None, lora_strength: float = 0.9,
        lora_trigger: Optional[str] = None, strict_inputs: bool = False) -> Dict[str, Any]:
    if not char_id.replace("_", "").isalnum():
        raise ValueError("--id must be letters, digits and underscores")
    os.makedirs(out_dir, exist_ok=True)
    first = STAGES.index(from_stage) if from_stage else 0
    report_path = os.path.join(out_dir, "forge_report.json")
    report: Dict[str, Any] = json.load(open(report_path)) if os.path.isfile(report_path) else {}
    report.update({"id": char_id, "input": os.path.abspath(input_png),
                   "face_input": os.path.abspath(face_input) if face_input else None,
                   "lora": {"name": lora, "strength": float(lora_strength), "trigger": lora_trigger} if lora else None,
                   "strict_inputs": bool(strict_inputs)})
    a_dir, m_dir, r_dir = (os.path.join(out_dir, d) for d in ("apose", "mesh", "rig"))
    p_dir, v_dir = os.path.join(out_dir, "portrait"), os.path.join(out_dir, "views")
    apose = os.path.join(a_dir, "apose.png")
    portrait_png = os.path.join(p_dir, "portrait.png")

    # Forge v2, deliverable 1: the input fidelity contract — every supplied image is measured and
    # warned about before any stage touches its pixels; --strict-inputs turns warnings into errors
    inputs: Dict[str, str] = {"sheet": input_png}
    if face_input:
        inputs["face_input"] = face_input
    for name in ("side", "back"):
        vp = os.path.join(v_dir, name + ".png")
        if os.path.isfile(vp):
            inputs["view_" + name] = vp
    has_portrait = bool(face_input) or os.path.isfile(portrait_png)
    report["input_audit"] = input_validator.audit(inputs, has_portrait, strict=strict_inputs)
    for name, a in report["input_audit"].items():
        if isinstance(a, dict):
            fb = a.get("face_box") or {}
            log("[forge] input audit %s: %dx%d px, face %dx%d px, sharpness %.0f, %d warning(s)" % (
                name, a.get("width", 0), a.get("height", 0), fb.get("width", 0), fb.get("height", 0),
                a.get("sharpness_laplacian_var", 0.0), len(a.get("warnings", []))))
    lora_spec: Optional[Dict[str, Any]] = None
    if lora:
        lora_spec = {"name": lora, "strength": float(lora_strength), "trigger": lora_trigger}
        if os.path.isfile(lora):                       # a local file: stage it on the ComfyUI host
            lora_spec["name"] = face_portrait.ensure_lora(cfg, lora, log)

    def due(stage: str, product: str) -> bool:
        return STAGES.index(stage) >= first or not os.path.isfile(product)

    if due("normalize", apose):
        report["normalize"] = (pose_normalize.adopt(input_png, a_dir, cfg) if skip_normalize
                               else pose_normalize.normalize(input_png, a_dir, cfg, log, lora=lora_spec))
    elif pick_seed is not None:
        report["normalize"] = pose_normalize.choose(json.load(open(os.path.join(a_dir, "apose.json")))["candidates"], a_dir, pick_seed)
    # Forge v2: the 1024px face portrait — adopted from --face-input, cached in the out dir, or
    # synthesized from the A-pose sheet with Qwen-Image 2.1 (+ the character LoRA when given)
    if face_input:
        report["portrait"] = face_portrait.adopt(face_input, p_dir)
        log("[forge] portrait: adopted %s" % face_input)
    elif os.path.isfile(portrait_png):
        pj = os.path.join(p_dir, "portrait.json")
        report["portrait"] = json.load(open(pj)) if os.path.isfile(pj) else {"source": portrait_png}
        log("[forge] portrait: cached %s" % portrait_png)
    elif due("normalize", portrait_png) and not skip_normalize:
        report["portrait"] = face_portrait.pick(
            face_portrait.synthesize(apose, p_dir, cfg, lora=lora_spec, log=log), p_dir, lora_spec)
    # Forge v2: the side / back turnaround sheets — cached in the out dir, or generated
    side_png, back_png = os.path.join(v_dir, "side.png"), os.path.join(v_dir, "back.png")
    if not (os.path.isfile(side_png) and os.path.isfile(back_png)):
        if due("normalize", side_png) and not skip_normalize:
            report["views"] = pose_normalize.views(apose, v_dir, cfg, log, lora=lora_spec)
        else:
            log("[forge] WARNING: no side/back views; body texture projects from the front sheet only")
    report["views_used"] = {n: p for n, p in (("side", side_png), ("back", back_png)) if os.path.isfile(p)}
    if due("mesh", os.path.join(m_dir, "textured.obj")):
        report["mesh"] = mesh_gen.generate(apose, m_dir, cfg, log)
    meta = {"name": display_name or char_id, "authors": ["lumina forge"], "licenseUrl": "",
            "otherLicenseUrl": "", "copyrightInformation": license_text}
    if due("rig", os.path.join(r_dir, char_id + ".vrm")):
        report["rig"] = rig_stage(m_dir, r_dir, char_id, cfg, meta, log, drawing=apose,
                                  portrait=portrait_png if os.path.isfile(portrait_png) else None,
                                  side_view=side_png if os.path.isfile(side_png) else None,
                                  back_view=back_png if os.path.isfile(back_png) else None,
                                  bangs_mm=float(cfg.get("head", {}).get("bangs_mm", 6.0)))
    rig_report = report.get("rig") or (json.load(open(os.path.join(r_dir, "rig_report.json")))
                                        if os.path.isfile(os.path.join(r_dir, "rig_report.json")) else None)
    manifest = write_manifest(out_dir, char_id, display_name or char_id, license_text,
                              rig_report.get("material_means_linear") if rig_report else None)
    comp = os.path.join(out_dir, "compiled", char_id)
    if os.path.isdir(comp) and first <= STAGES.index("compile"):
        shutil.rmtree(comp)
    stats = compile_character(manifest, comp, log=log)
    report["compile"] = {k: v for k, v in stats.items() if k != "materials"}
    report["compile"]["materials"] = {k: {kk: vv for kk, vv in v.items() if kk in ("profile", "triangles", "face_sdf_mean")}
                                      for k, v in stats.get("materials", {}).items()}
    _json(report_path, report)
    return report
