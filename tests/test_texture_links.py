# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/texture_links.py using synthetic bundles and sample audit."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "compiler"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder  # noqa: E402
from texture_links import audit_texture_links, main  # noqa: E402

SAMPLE_CHARS_DIR = REPO_ROOT / "project" / "samples" / "compiled" / "characters"


def _png_bytes(w: int = 8, h: int = 8) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), (200, 100, 50, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _make_tex_bundle(
    base: Path,
    name: str,
    *,
    rig_materials: list[dict],
    disk_pngs: list[str] = (),
    embed_image: bool = False,
    glb_mat_name: str = "body_mat",
    bad_prim_mat: bool = False,
) -> Path:
    bdir = base / name
    bdir.mkdir(parents=True, exist_ok=True)
    builder = GlbBuilder()
    pos = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    idx = np.array([0, 1, 2], dtype=np.uint16)
    p_acc = builder.add_accessor(pos, target=ARRAY_BUFFER)
    i_acc = builder.add_accessor(idx, target=ELEMENT_ARRAY_BUFFER)

    doc: dict = {
        "asset": {"version": "2.0"},
        "materials": [{"name": glb_mat_name}],
        "meshes": [
            {
                "name": "body",
                "primitives": [
                    {
                        "attributes": {"POSITION": p_acc},
                        "indices": i_acc,
                        "mode": 4,
                        "material": 99 if bad_prim_mat else 0,
                    }
                ],
            }
        ],
        "nodes": [{"name": "body", "mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    if embed_image:
        bv = builder.add_bytes(_png_bytes())
        doc["images"] = [{"bufferView": bv, "mimeType": "image/png"}]
        doc["textures"] = [{"source": 0}]
        doc["materials"][0]["pbrMetallicRoughness"] = {"baseColorTexture": {"index": 0}}

    (bdir / "model.glb").write_bytes(builder.finish(doc))
    for rel in disk_pngs:
        p = bdir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_png_bytes())

    rig = {
        "schema_version": 1,
        "character_id": name,
        "model_file": "model.glb",
        "materials": rig_materials,
    }
    (bdir / "lumina_rig.json").write_text(json.dumps(rig, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return bdir


def test_valid_textures_embedded_glb_and_unused_png_informational(tmp_path: Path) -> None:
    bdir = _make_tex_bundle(
        tmp_path,
        "clean_tex",
        rig_materials=[{"name": "body_mat", "albedo_texture": "textures/body.png", "ilm_texture": None}],
        disk_pngs=["textures/body.png", "textures/extra_unused.png"],
        embed_image=True,
    )
    rep = audit_texture_links([bdir])
    assert rep["ok"] is True
    b = rep["bundles"][0]
    assert b["embedded_image_count"] == 1
    assert b["referenced_texture_count"] == 1
    assert b["unused_textures"] == ["textures/extra_unused.png"]


def test_detects_missing_case_mismatch_unsafe_and_broken_material(tmp_path: Path) -> None:
    bdir = _make_tex_bundle(
        tmp_path,
        "broken_tex",
        rig_materials=[
            {
                "name": "wrong_mat_name",
                "albedo_texture": "textures/Body.PNG",  # case mismatch vs textures/body.png
                "ilm_texture": "textures/missing_ilm.png",  # missing
                "face_sdf_texture": "../escape.png",  # unsafe path
            }
        ],
        disk_pngs=["textures/body.png"],
        bad_prim_mat=True,
    )
    out = tmp_path / "tex_rep.json"
    rc = main([str(bdir), "--out", str(out)])
    assert rc == 1
    b = json.loads(out.read_text(encoding="utf-8"))["bundles"][0]
    assert b["ok"] is False
    assert len(b["case_mismatches"]) == 1
    assert b["case_mismatches"][0]["expected"] == "textures/Body.PNG"
    assert b["case_mismatches"][0]["actual"] == "textures/body.png"
    assert len(b["missing_textures"]) == 1
    assert b["missing_textures"][0]["path"] == "textures/missing_ilm.png"
    assert len(b["unsafe_paths"]) == 1
    assert len(b["broken_materials"]) == 2  # wrong_mat_name + bad prim material index


@pytest.mark.skipif(not SAMPLE_CHARS_DIR.is_dir(), reason="compiled sample characters not present")
def test_real_sample_characters_texture_links() -> None:
    bundles = sorted(p for p in SAMPLE_CHARS_DIR.iterdir() if p.is_dir())
    rep = audit_texture_links(bundles, rel_root=SAMPLE_CHARS_DIR)
    assert rep["ok"] is True, f"Sample texture link errors: {[b for b in rep['bundles'] if not b['ok']]}"
