# SPDX-License-Identifier: MPL-2.0
"""Offline unit tests for the generic modular-equipment attachment architecture.

Synthetic fixtures only: tiny rigid gear pieces built in memory and compiled through the real
`lumina-compile attachment` pipeline. Per the project's critical rules, procedural bmesh-style
geometry is never used for visual renders — genuine open-license glTFs (KayKit CC0) carry the
visual verification, and these fixtures exist purely to test the compiler/schema contracts.
"""
from __future__ import annotations

import hashlib
import json
import os

import numpy as np
import pytest

from lumina_compiler.attachment_compiler import compile_attachment
from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, Gltf, GlbBuilder
from lumina_compiler.schemas import (ATTACHMENT_BONES, ATTACHMENT_SLOT_DEFAULT_BONE, ATTACHMENT_SLOTS,
                                     ManifestError, load_character_manifest, load_skin)


# --------------------------------------------------------------------------- fixture builders

def _box(center, half):
    """Hard-edged box: 24 split vertices, per-face normals (same layout as the VRM fixtures)."""
    c = np.asarray(center, dtype=np.float64)
    h = np.asarray(half, dtype=np.float64)
    pos, nrm, uv, tris = [], [], [], []
    for (a, b, n_axis), sgn in [((0, 1, 2), 1), ((0, 1, 2), -1), ((1, 2, 0), 1),
                                ((1, 2, 0), -1), ((2, 0, 1), 1), ((2, 0, 1), -1)]:
        base = len(pos)
        for du, dv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            p = np.zeros(3)
            p[n_axis] = sgn
            p[a] = du
            p[b] = dv
            pos.append(c + p * h)
            n = np.zeros(3)
            n[n_axis] = sgn
            nrm.append(n)
            uv.append([0.25 + 0.2 * (du + 1), 0.25 + 0.2 * (dv + 1)])
        q = [base, base + 1, base + 2, base + 3]
        if sgn > 0:
            tris += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
        else:
            tris += [[q[0], q[2], q[1]], [q[0], q[3], q[2]]]
    return np.array(pos), np.array(nrm), np.array(uv), np.array(tris)


def _gear_glb() -> bytes:
    """A tiny rigid gear piece: a metal plate prim + a cloth strap prim on one mesh node."""
    b = GlbBuilder()
    plate = _box((0.0, 0.0, 0.0), (0.05, 0.05, 0.01))
    strap = _box((0.0, -0.07, 0.0), (0.012, 0.03, 0.006))

    def prim(part, material):
        pos, nrm, uv, tris = part
        return {"attributes": {
                    "POSITION": b.add_accessor(pos.astype(np.float32), ARRAY_BUFFER, with_bounds=True),
                    "NORMAL": b.add_accessor(nrm.astype(np.float32), ARRAY_BUFFER),
                    "TEXCOORD_0": b.add_accessor(uv.astype(np.float32), ARRAY_BUFFER)},
                "indices": b.add_accessor(tris.reshape(-1).astype(np.uint16), ELEMENT_ARRAY_BUFFER),
                "material": material, "mode": 4}

    doc = {"asset": {"version": "2.0", "generator": "lumina attachment test fixture"},
           "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"name": "Gear", "mesh": 0}],
           "meshes": [{"name": "Gear", "primitives": [prim(plate, 0), prim(strap, 1)]}],
           "materials": [
               {"name": "plate_metal",
                "pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.72, 0.75, 1.0],
                                          "metallicFactor": 1.0, "roughnessFactor": 0.3}},
               {"name": "strap_cloth",
                "pbrMetallicRoughness": {"baseColorFactor": [0.35, 0.2, 0.12, 1.0],
                                          "metallicFactor": 0.0, "roughnessFactor": 0.9}}]}
    return b.finish(doc)


def _write_glb(tmp_path, data: bytes = None, name: str = "gear.glb") -> str:
    p = tmp_path / "raw" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if data is not None else _gear_glb())
    return str(p)


def _compile(tmp_path, **kw) -> dict:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    src = kw.pop("source", None) or _write_glb(tmp_path)
    compile_attachment(src, out_dir=str(out), log=lambda _m: None, **kw)
    with open(out / "attachment_bundle.json") as fh:
        bundle = json.load(fh)
    bundle["_dir"] = str(out)
    return bundle


# --------------------------------------------------------------------------- bundle contract

def test_compile_rigid_attachment_bundle(tmp_path):
    bundle = _compile(tmp_path, attachment_id="test_plate", slot="chest",
                      offset_pos=(0.0, 0.05, 0.1), offset_rot_deg=(0.0, 0.0, -30.0), scale=0.75)
    assert bundle["schema_version"] == 1
    assert bundle["attachment_id"] == "test_plate"
    assert bundle["slot"] == "chest"
    assert bundle["bone"] == "chest"                      # slot default
    assert bundle["offset_pos"] == [0.0, 0.05, 0.1]
    assert bundle["offset_rot_deg"] == [0.0, 0.0, -30.0]
    assert bundle["scale"] == 0.75
    assert bundle["model_file"] == "attachment.glb"
    assert os.path.isfile(os.path.join(bundle["_dir"], "attachment.glb"))
    # every material carries a Lumina profile + ramp keys the runtime factory consumes
    names = {m["name"]: m for m in bundle["materials"]}
    assert names["plate_metal"]["profile"] == "metal"     # name classifier: "metal"
    assert names["strap_cloth"]["profile"] == "cloth"     # name classifier: "cloth"
    for m in bundle["materials"]:
        assert "shadow_color" in m and "ink_color" in m and "albedo_color" in m
    # the compiled GLB round-trips through the loader and carries the outline/Z-push COLOR_0
    g = Gltf.load(os.path.join(bundle["_dir"], "attachment.glb"))
    assert g.doc["meshes"], "compiled attachment has no meshes"
    prim0 = g.doc["meshes"][0]["primitives"][0]
    assert "COLOR_0" in prim0["attributes"]
    # source provenance recorded
    src_sha = hashlib.sha256(open(_write_glb(tmp_path), "rb").read()).hexdigest()
    assert bundle["source"]["sha256"] == src_sha


def test_all_slots_get_canonical_default_bone(tmp_path):
    assert set(ATTACHMENT_SLOT_DEFAULT_BONE) == set(ATTACHMENT_SLOTS)
    for slot in ATTACHMENT_SLOTS:
        bundle = _compile(tmp_path, slot=slot, attachment_id="slot_" + slot)
        assert bundle["bone"] == ATTACHMENT_SLOT_DEFAULT_BONE[slot]
        assert bundle["bone"] in ATTACHMENT_BONES


def test_explicit_bone_and_spring_chains(tmp_path):
    chains = [{"joints": ["strap_a", "strap_b"], "stiffness": 1.2, "drag": 0.35}]
    bundle = _compile(tmp_path, slot="back", bone="chest", spring_chains=chains)
    assert bundle["bone"] == "chest"
    assert bundle["spring_chains"] == chains


def test_unknown_slot_or_bone_rejected(tmp_path):
    with pytest.raises(ManifestError):
        _compile(tmp_path, slot="wrist")
    with pytest.raises(ManifestError):
        _compile(tmp_path, slot="chest", bone="tail_1")


def test_profile_overrides_win_over_classifier(tmp_path):
    bundle = _compile(tmp_path, profile_overrides={"plate_metal": "cloth", "strap_cloth": "metal"})
    names = {m["name"]: m["profile"] for m in bundle["materials"]}
    assert names["plate_metal"] == "cloth"
    assert names["strap_cloth"] == "metal"


# --------------------------------------------------------------------------- text .gltf input

def test_gltf_json_with_external_bin(tmp_path):
    """A text .gltf referencing an external .bin compiles through the same pipeline."""
    pos, nrm, uv, tris = _box((0.0, 0.0, 0.0), (0.04, 0.06, 0.012))
    views, accessors, bin_parts, off = [], [], [], 0

    def pad(n):
        return (4 - (n % 4)) % 4

    def add_view(data: bytes, target):
        nonlocal off
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(data), "target": target})
        bin_parts.append(data)
        bin_parts.append(b"\x00" * pad(len(data)))
        off += len(data) + pad(len(data))
        return len(views) - 1

    v_pos = add_view(pos.astype("<f4").tobytes(), ARRAY_BUFFER)
    v_nrm = add_view(nrm.astype("<f4").tobytes(), ARRAY_BUFFER)
    v_uv = add_view(uv.astype("<f4").tobytes(), ARRAY_BUFFER)
    v_idx = add_view(tris.reshape(-1).astype("<u2").tobytes(), ELEMENT_ARRAY_BUFFER)
    accessors = [
        {"bufferView": v_pos, "componentType": 5126, "count": len(pos), "type": "VEC3",
         "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()},
        {"bufferView": v_nrm, "componentType": 5126, "count": len(nrm), "type": "VEC3"},
        {"bufferView": v_uv, "componentType": 5126, "count": len(uv), "type": "VEC2"},
        {"bufferView": v_idx, "componentType": 5123, "count": len(tris) * 3, "type": "SCALAR"},
    ]
    doc = {"asset": {"version": "2.0", "generator": "lumina attachment test fixture"},
           "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"name": "Gear", "mesh": 0}],
           "meshes": [{"name": "Gear", "primitives": [
               {"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3,
                "material": 0, "mode": 4}]}],
           "materials": [{"name": "plate_metal",
                          "pbrMetallicRoughness": {"baseColorFactor": [0.6, 0.62, 0.66, 1.0]}}],
           "buffers": [{"byteLength": off, "uri": "gear.bin"}],
           "bufferViews": views, "accessors": accessors}
    raw = tmp_path / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "gear.gltf").write_text(json.dumps(doc))
    (raw / "gear.bin").write_bytes(b"".join(bin_parts))
    bundle = _compile(tmp_path, source=str(raw / "gear.gltf"), attachment_id="json_gear")
    assert bundle["schema_version"] == 1
    assert os.path.isfile(os.path.join(bundle["_dir"], "attachment.glb"))
    # the external buffer's geometry survived the merge
    g = Gltf.load(os.path.join(bundle["_dir"], "attachment.glb"))
    assert g.doc["meshes"][0]["primitives"], "merged .gltf lost its primitives"


# --------------------------------------------------------------------------- manifest + skin

_CHARACTER_YAML = """version: 1
id: fixture
display_name: Fixture
source: ../../raw/fixture.vrm
license: CC0-1.0
output: ../compiled/characters/fixture
scale: 1.0
default_skin: default
attachments:
  - bundle: {bundle}
    slot: left_hand_shield
    offset_pos: [0.1, 0.0, 0.05]
    scale: 0.9
  - bundle: {bundle}
    slot: head
    bone: head
    hidden: true
"""


def _bundle_dir_for_manifest(tmp_path) -> str:
    d = tmp_path / "attachments" / "test_plate"
    d.mkdir(parents=True, exist_ok=True)
    compile_attachment(_write_glb(tmp_path), out_dir=str(d), log=lambda _m: None)
    return str(d)


def test_manifest_attachments_validated_and_resolved(tmp_path):
    bundle_dir = _bundle_dir_for_manifest(tmp_path)
    char_dir = tmp_path / "characters" / "fixture"
    char_dir.mkdir(parents=True)
    yaml_path = char_dir / "character.yaml"
    yaml_path.write_text(_CHARACTER_YAML.format(bundle=bundle_dir))
    m = load_character_manifest(str(yaml_path))
    atts = m["attachments"]
    assert len(atts) == 2
    assert atts[0]["slot"] == "left_hand_shield"
    assert atts[0]["bone"] == "leftLowerArm"              # slot default bone
    assert atts[0]["offset_pos"] == [0.1, 0.0, 0.05]
    assert atts[0]["scale"] == 0.9
    assert os.path.isabs(atts[0]["_bundle_abs"]) and atts[0]["_bundle_abs"] == bundle_dir
    assert atts[1]["slot"] == "head" and atts[1]["bone"] == "head" and atts[1]["hidden"] is True


def test_manifest_rejects_bad_attachment_slot_or_bone(tmp_path):
    bundle_dir = _bundle_dir_for_manifest(tmp_path)
    char_dir = tmp_path / "characters" / "fixture"
    char_dir.mkdir(parents=True)
    for bad in (_CHARACTER_YAML.format(bundle=bundle_dir).replace("slot: left_hand_shield", "slot: wrist"),
                _CHARACTER_YAML.format(bundle=bundle_dir).replace("bone: head", "bone: neck")):
        yaml_path = char_dir / "character.yaml"
        yaml_path.write_text(bad)
        with pytest.raises(ManifestError):
            load_character_manifest(str(yaml_path))


def test_skin_slot_overrides(tmp_path):
    skin_path = tmp_path / "skin.yaml"
    skin_path.write_text("""version: 1
id: fitted
type: palette
display_name: Fitted
material_overrides: {}
attachments:
  left_hand_shield:
    offset_pos: [0.0, -0.02, 0.14]
    scale: 1.1
""")
    s = load_skin(str(skin_path))
    assert s["attachments"]["left_hand_shield"]["offset_pos"] == [0.0, -0.02, 0.14]
    assert s["attachments"]["left_hand_shield"]["scale"] == 1.1