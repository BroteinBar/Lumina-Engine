# SPDX-License-Identifier: MPL-2.0
"""Stage 3c: material slots for a single-texture generated mesh, and the VRM 1.0 glTF writer.

Image-to-3D models paint one albedo atlas over one surface, but the Lumina compiler shades by
material profile (face SDF shadows, hair angel ring, cloth ramps). So the surface is split, by
geometry plus the painted colour, into three materials sharing that atlas:

* Face — head triangles facing forward inside the span of the face's skin colour (that span takes in
  the eyes, brows and mouth painted on it);
* Hair — the rest of the head above the chin;
* Body — everything else.

The writer emits a normalised VRM 1.0 humanoid: bones with translation-only rest transforms, one
skinned mesh, the three materials, a bone lookAt at the eye line, and expression morph targets —
the canonical head's real set (`blink`, `angry`, `happy`, `sad`, `surprised`, `aa`, `ih`, `ou`,
`ee`, `oh`, bound to their VRM presets), or, without a canonical head, the one expression a painted
face can honestly fake: `blink`, squashing each painted eye onto its lower lid. `lumina-compile
character` reads it like any VRM.
"""
from __future__ import annotations

import io
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from ..gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder
from .auto_rig import BONES, PARENT

FACE, HAIR, BODY = 0, 1, 2
MATERIAL_NAMES = ["Face", "Hair", "Body"]


def sample(img: np.ndarray, uv: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    x = np.clip((uv[:, 0] % 1.0) * w, 0, w - 1).astype(np.int64)
    y = np.clip((uv[:, 1] % 1.0) * h, 0, h - 1).astype(np.int64)
    return img[y, x, :3].astype(np.float64)


def split_materials(pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, albedo: np.ndarray,
                    joints: Dict[str, np.ndarray]) -> Dict[str, Any]:
    """Per-triangle FACE / HAIR / BODY labels plus the evidence used."""
    float(pos[:, 1].max())
    cen = pos[tris].mean(axis=1)
    p = pos[tris]
    nrm = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    col = sample(albedo, uv[tris].mean(axis=1))
    head_y, top_y, eye_y = float(joints["head"][1]), float(joints["headTop"][1]), float(joints["eye"][1])
    cx = float(joints["head"][0])
    head_h = top_y - head_y
    chin_y = head_y + 0.08 * head_h
    in_head = cen[:, 1] > chin_y
    front = in_head & (nrm[:, 2] > 0.25)
    # skin reference: the cheeks and nose, between the chin and the eyes, near the centre line
    cheek = front & (cen[:, 1] > chin_y + 0.05 * head_h) & (cen[:, 1] < eye_y - 0.05 * head_h) & (np.abs(cen[:, 0] - cx) < 0.25 * head_h)
    if cheek.sum() < 10:
        raise ValueError("could not find the face's skin on the head")
    skin = np.median(col[cheek], axis=0)
    skin_like = front & (np.linalg.norm(col - skin, axis=1) < 45.0)
    # face span per height band: from the skin-coloured triangles, so eyes/brows/mouth fall inside
    labels = np.full(len(tris), BODY, dtype=np.int64)
    labels[in_head] = HAIR
    bands = np.linspace(chin_y, top_y, 25)
    face = np.zeros(len(tris), dtype=bool)
    skin_top = float(np.percentile(cen[skin_like, 1], 98)) if skin_like.any() else eye_y
    for lo, hi in zip(bands[:-1], bands[1:]):
        if lo > skin_top:
            break
        b = (cen[:, 1] >= lo) & (cen[:, 1] < hi)
        s = b & skin_like
        if s.sum() < 3:
            continue
        x0, x1 = np.percentile(cen[s, 0], [2, 98])
        face |= b & front & (cen[:, 0] >= x0) & (cen[:, 0] <= x1)
    labels[face] = FACE
    return {"labels": labels, "skin_rgb": [round(float(v), 1) for v in skin],
            "counts": {n: int((labels == i).sum()) for i, n in enumerate(MATERIAL_NAMES)},
            "chin_y": round(chin_y, 4), "skin_top_y": round(skin_top, 4)}


def find_eyes(pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, labels: np.ndarray, albedo: np.ndarray,
              joints: Dict[str, np.ndarray], skin_rgb) -> Dict[str, Any]:
    """Painted eye boxes on the face: vertices in the upper face whose colour is far from the skin
    (iris, pupil, lashes), split left / right of the centre line. Returns {side: (x0, x1, y0, y1)}."""
    fv = np.unique(tris[labels == FACE].reshape(-1))
    if not len(fv):
        return {}
    col = sample(albedo, uv[fv])
    p = pos[fv]
    cx = float(joints["head"][0])
    y_lo, y_hi = float(p[:, 1].min()), float(p[:, 1].max())
    upper = p[:, 1] > y_lo + 0.35 * (y_hi - y_lo)
    far = np.linalg.norm(col - np.asarray(skin_rgb), axis=1) > 70.0
    out = {}
    for side, sgn in (("left", 1.0), ("right", -1.0)):
        sel = upper & far & (sgn * (p[:, 0] - cx) > 0.004)
        if sel.sum() < 2:
            continue
        q = p[sel]
        x0, x1 = np.percentile(q[:, 0], [5, 95])
        y0, y1 = np.percentile(q[:, 1], [5, 95])
        out[side] = (float(x0), float(x1), float(y0), float(y1))
    return out


def blink_deltas(pos: np.ndarray, eyes: Dict[str, Any], pad: float = 0.004, keep: float = 0.12) -> np.ndarray:
    """Per-vertex morph deltas closing each eye box onto its lower edge (vertical squash)."""
    d = np.zeros_like(pos)
    for (x0, x1, y0, y1) in eyes.values():
        inside = (pos[:, 0] > x0 - pad) & (pos[:, 0] < x1 + pad) & (pos[:, 1] > y0 - pad) & (pos[:, 1] < y1 + pad)
        bottom = y0 - pad
        d[inside, 1] = (bottom + (pos[inside, 1] - bottom) * keep) - pos[inside, 1]
    return d


def write_vrm(path: str, pos: np.ndarray, uv: np.ndarray, tris: np.ndarray, labels: np.ndarray,
              jidx: np.ndarray, wts: np.ndarray, joints: Dict[str, np.ndarray], albedo_png: bytes,
              meta: Dict[str, Any], blink: Optional[np.ndarray] = None, face_uv: Optional[np.ndarray] = None,
              face_png: Optional[bytes] = None, morphs: Optional[Dict[str, np.ndarray]] = None) -> Dict[str, Any]:
    """Morph targets. `morphs`: {expression: (V,3) deltas} for the whole mesh (the canonical head's
    real expressions — blink, angry, happy, sad, surprised, aa, ih, ou, ee, oh); every VRM preset
    name is bound. Without it, a single `blink` delta array keeps the v1 behaviour. Targets are
    written on every primitive (glTF needs the same target count on all of them).
    face_uv + face_png: the Face material's own texture and UVs (the canonical head's portrait
    projection, or the drawn face in v1)."""
    if morphs:
        target_names = list(morphs.keys())
        target_deltas = [morphs[k] for k in target_names]
    elif blink is not None:
        target_names, target_deltas = ["blink"], [blink]
    else:
        target_names, target_deltas = [], []
    b = GlbBuilder()
    nodes: List[Dict[str, Any]] = []
    node_of: Dict[str, int] = {}
    for bone in BONES:                       # parents come first
        p = PARENT[bone]
        t = joints[bone] - (joints[p] if p else np.zeros(3))
        node_of[bone] = len(nodes)
        nodes.append({"name": bone, "translation": [round(float(v), 6) for v in t]})
        if p:
            nodes[node_of[p]].setdefault("children", []).append(node_of[bone])
    ibm = np.zeros((len(BONES), 16), dtype=np.float32)
    for i, bone in enumerate(BONES):
        m = np.eye(4)
        m[:3, 3] = -joints[bone]
        ibm[i] = m.T.reshape(-1)             # glTF matrices are column-major
    prims = []
    for mi in range(len(MATERIAL_NAMES)):
        sel = tris[labels == mi]
        if not len(sel):
            continue
        # each primitive owns a compact vertex set, as in hand-made VRMs (the compiler measures a
        # primitive over all the vertices its accessors hold); material borders become split seams
        used, local = np.unique(sel.reshape(-1), return_inverse=True)
        prims.append({"attributes": {
            "POSITION": b.add_accessor(pos[used].astype(np.float32), ARRAY_BUFFER, with_bounds=True),
            "TEXCOORD_0": b.add_accessor((face_uv if (mi == FACE and face_uv is not None) else uv)[used].astype(np.float32), ARRAY_BUFFER),
            "JOINTS_0": b.add_accessor(jidx[used].astype(np.uint16), ARRAY_BUFFER),
            "WEIGHTS_0": b.add_accessor(wts[used].astype(np.float32), ARRAY_BUFFER)},
            "indices": b.add_accessor(local.reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER), "material": mi})
        if target_deltas:
            prims[-1]["targets"] = [{"POSITION": b.add_accessor(d[used].astype(np.float32), ARRAY_BUFFER, with_bounds=True)}
                                    for d in target_deltas]
    mesh_node = len(nodes)
    nodes.append({"name": "Body", "mesh": 0, "skin": 0})
    root = len(nodes)
    nodes.append({"name": "Root", "children": [node_of["hips"], mesh_node]})
    img_view = b.add_bytes(albedo_png)
    images = [{"name": "albedo", "mimeType": "image/png", "bufferView": img_view}]
    if face_png is not None:
        images.append({"name": "face", "mimeType": "image/png", "bufferView": b.add_bytes(face_png)})
    materials = [{"name": n, "pbrMetallicRoughness": {"baseColorTexture": {"index": 1 if (i == FACE and face_png is not None) else 0},
                                                      "metallicFactor": 0.0, "roughnessFactor": 1.0},
                  "doubleSided": False} for i, n in enumerate(MATERIAL_NAMES)]
    eye = joints["eye"] - joints["head"]
    doc = {
        "asset": {"version": "2.0", "generator": "lumina forge"},
        "scene": 0, "scenes": [{"nodes": [root]}], "nodes": nodes,
        "meshes": [{"name": "Body", "primitives": prims, **({"extras": {"targetNames": target_names}} if target_names else {})}],
        "skins": [{"joints": [node_of[x] for x in BONES], "skeleton": node_of["hips"],
                   "inverseBindMatrices": b.add_accessor(ibm, None, type_override="MAT4")}],
        "materials": materials, "textures": [{"source": i, "sampler": 0} for i in range(len(images))], "samplers": [{}],
        "images": images,
        "extensionsUsed": ["VRMC_vrm"],
        "extensions": {"VRMC_vrm": {
            "specVersion": "1.0",
            "meta": meta,
            "humanoid": {"humanBones": {x: {"node": node_of[x]} for x in BONES}},
            "lookAt": {"type": "bone", "offsetFromHeadBone": [round(float(v), 5) for v in eye]},
            "expressions": {"preset": {name: {"morphTargetBinds": [{"node": mesh_node, "index": i, "weight": 1.0}],
                                               "isBinary": False}
                                       for i, name in enumerate(target_names)},
                            "custom": {}},
        }},
    }
    data = b.finish(doc)
    with open(path, "wb") as fh:
        fh.write(data)
    return {"bytes": len(data), "bones": len(BONES), "primitives": len(prims),
            "expressions": list(target_names)}


def png_bytes(path_or_img) -> bytes:
    img = Image.open(path_or_img) if isinstance(path_or_img, str) else path_or_img
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=False)
    return buf.getvalue()
