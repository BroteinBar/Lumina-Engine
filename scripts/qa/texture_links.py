#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Validate compiled character bundle texture links, material references, and embedded images.

Read-only toward all inputs. Detects missing textures, unsafe relative paths, filename case
mismatches, and broken material/GLB texture references. Supports embedded GLB images and
reports unused PNG/image files as informational (non-failing).

Exit codes:
  0 — all texture and material links valid
  1 — one or more missing textures, case mismatches, unsafe paths, or broken material links
  2 — missing bundle/rig/model or malformed JSON/GLB
"""
from __future__ import annotations

import argparse
import io
import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

from PIL import Image, UnidentifiedImageError

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILER_DIR = REPO_ROOT / "compiler"
if str(COMPILER_DIR) not in sys.path:
    sys.path.insert(0, str(COMPILER_DIR))

from lumina_compiler.gltf_io import Gltf, GltfError  # noqa: E402

SCHEMA_VERSION = 1
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga"}


class TextureLinksError(ValueError):
    """Raised when a bundle is missing required files or unparseable."""


def _is_safe_rel_texture(rel: str) -> bool:
    if not isinstance(rel, str) or not rel.strip():
        return False
    if "\\" in rel or Path(rel).is_absolute():
        return False
    parts = Path(rel).parts
    if any(p in ("..", "") for p in parts):
        return False
    return True


def _check_texture_ref(
    rel: str,
    context: str,
    bundle_dir: Path,
    disk_files: Set[str],
    lower_map: Dict[str, str],
    referenced: Set[str],
    errors: List[str],
    case_mismatches: List[Dict[str, str]],
    missing: List[Dict[str, str]],
    unsafe: List[Dict[str, str]],
) -> None:
    if not _is_safe_rel_texture(rel):
        unsafe.append({"context": context, "path": str(rel)})
        errors.append(f"{context}: unsafe relative texture path {rel!r}")
        return

    norm = Path(rel).as_posix()
    root_res = bundle_dir.resolve()
    cand = (root_res / norm).resolve()
    try:
        cand.relative_to(root_res)
    except ValueError:
        unsafe.append({"context": context, "path": rel})
        errors.append(f"{context}: texture path escapes bundle directory {rel!r}")
        return

    if norm in disk_files:
        referenced.add(norm)
        return

    low = norm.lower()
    if low in lower_map:
        actual = lower_map[low]
        case_mismatches.append({"actual": actual, "context": context, "expected": norm})
        errors.append(f"{context}: filename case mismatch (expected {norm!r}, found {actual!r})")
        referenced.add(actual)
        return

    missing.append({"context": context, "path": norm})
    errors.append(f"{context}: missing texture file {norm!r}")


def check_texture_links(bundle_dir: Path, rel_root: Optional[Path] = None) -> Dict[str, Any]:
    """Audit texture and material links for one compiled character bundle."""
    if not bundle_dir.is_dir():
        raise TextureLinksError(f"bundle directory not found: {bundle_dir}")

    if rel_root is not None:
        try:
            bundle_id = bundle_dir.resolve().relative_to(rel_root.resolve()).as_posix()
        except ValueError as exc:
            raise TextureLinksError(f"{bundle_dir} is not under --root {rel_root}") from exc
    else:
        bundle_id = bundle_dir.name

    rig_path = bundle_dir / "lumina_rig.json"
    if not rig_path.is_file():
        raise TextureLinksError(f"{bundle_id}: missing lumina_rig.json")

    try:
        rig = json.loads(rig_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise TextureLinksError(f"{bundle_id}: malformed lumina_rig.json: {exc}") from exc
    if not isinstance(rig, dict):
        raise TextureLinksError(f"{bundle_id}: lumina_rig.json root must be an object")

    model_rel = rig.get("model_file")
    if not isinstance(model_rel, str) or not _is_safe_rel_texture(model_rel):
        raise TextureLinksError(f"{bundle_id}: invalid model_file {model_rel!r}")
    model_path = (bundle_dir / model_rel).resolve()
    try:
        model_path.relative_to(bundle_dir.resolve())
    except ValueError as exc:
        raise TextureLinksError(f"{bundle_id}: model_file escapes bundle directory: {model_rel!r}") from exc
    if not model_path.is_file():
        raise TextureLinksError(f"{bundle_id}: missing model file {model_rel!r}")

    try:
        g = Gltf.load(str(model_path))
    except (GltfError, OSError, json.JSONDecodeError, struct.error, KeyError, ValueError) as exc:
        raise TextureLinksError(f"{bundle_id}: malformed model {model_path.name!r}: {exc}") from exc

    # Index all files on disk in the bundle (read-only)
    disk_files: Set[str] = set()
    lower_map: Dict[str, str] = {}
    disk_images: Set[str] = set()
    for p in sorted(bundle_dir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(bundle_dir).as_posix()
            disk_files.add(rel)
            lower_map[rel.lower()] = rel
            if p.suffix.lower() in IMAGE_EXTS:
                disk_images.add(rel)

    errors: List[str] = []
    missing: List[Dict[str, str]] = []
    case_mismatches: List[Dict[str, str]] = []
    unsafe: List[Dict[str, str]] = []
    broken_materials: List[str] = []
    referenced: Set[str] = set()

    doc = g.doc
    glb_materials = doc.get("materials", [])
    glb_textures = doc.get("textures", [])
    glb_images = doc.get("images", [])
    glb_views = doc.get("bufferViews", [])
    glb_mat_names = {
        str(m.get("name")) for m in glb_materials if isinstance(m, dict) and isinstance(m.get("name"), str)
    }

    # 1. Validate GLB embedded images, external image URIs, textures, and material texture indices
    embedded_image_count = 0
    for ii, img_meta in enumerate(glb_images):
        if not isinstance(img_meta, dict):
            errors.append(f"glb images[{ii}]: must be an object")
            continue
        if "bufferView" in img_meta:
            bv = img_meta["bufferView"]
            if not isinstance(bv, int) or not (0 <= bv < len(glb_views)):
                errors.append(f"glb images[{ii}]: bufferView index out of range ({bv!r})")
            else:
                try:
                    raw, _mime = g.image_bytes(ii)
                    with Image.open(io.BytesIO(raw)) as pil_img:
                        pil_img.verify()
                    embedded_image_count += 1
                except (UnidentifiedImageError, OSError, ValueError, GltfError) as exc:
                    errors.append(f"glb images[{ii}]: invalid embedded image: {exc}")
        elif "uri" in img_meta:
            uri = img_meta["uri"]
            if isinstance(uri, str) and not uri.startswith("data:"):
                _check_texture_ref(
                    uri,
                    f"glb.images[{ii}].uri",
                    bundle_dir,
                    disk_files,
                    lower_map,
                    referenced,
                    errors,
                    case_mismatches,
                    missing,
                    unsafe,
                )

    for ti, tex in enumerate(glb_textures):
        if isinstance(tex, dict) and "source" in tex:
            src = tex["source"]
            if not isinstance(src, int) or not (0 <= src < len(glb_images)):
                errors.append(f"glb textures[{ti}]: source image index out of range ({src!r})")

    for mi, mat in enumerate(glb_materials):
        if not isinstance(mat, dict):
            continue
        mname = str(mat.get("name", f"mat_{mi}"))
        pbr = mat.get("pbrMetallicRoughness", {})
        tex_refs = []
        if isinstance(pbr, dict):
            for k in ("baseColorTexture", "metallicRoughnessTexture"):
                if isinstance(pbr.get(k), dict) and "index" in pbr[k]:
                    tex_refs.append((f"glb.materials[{mname}].{k}", pbr[k]["index"]))
        for k in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            if isinstance(mat.get(k), dict) and "index" in mat[k]:
                tex_refs.append((f"glb.materials[{mname}].{k}", mat[k]["index"]))
        for ctx, tidx in tex_refs:
            if not isinstance(tidx, int) or not (0 <= tidx < len(glb_textures)):
                msg = f"{ctx}: texture index out of range ({tidx!r}, textures={len(glb_textures)})"
                broken_materials.append(msg)
                errors.append(msg)

    # 2. Validate GLB mesh primitive material indices
    for mi, mesh in enumerate(doc.get("meshes", [])):
        if not isinstance(mesh, dict):
            continue
        for pi, prim in enumerate(mesh.get("primitives", [])):
            if isinstance(prim, dict) and "material" in prim and prim["material"] is not None:
                mat_idx = prim["material"]
                if not isinstance(mat_idx, int) or not (0 <= mat_idx < len(glb_materials)):
                    msg = f"glb.meshes[{mi}].primitives[{pi}]: material index out of range ({mat_idx!r})"
                    broken_materials.append(msg)
                    errors.append(msg)

    # 3. Validate lumina_rig.json materials -> GLB materials & texture paths
    rig_materials = rig.get("materials", [])
    if isinstance(rig_materials, list):
        for rmi, rmat in enumerate(rig_materials):
            if not isinstance(rmat, dict):
                errors.append(f"rig.materials[{rmi}]: must be an object")
                continue
            rname = str(rmat.get("name", f"rig_mat_{rmi}"))
            src_mat = rmat.get("source_material")
            # Check that rig material corresponds to a GLB material when GLB has named materials
            if glb_mat_names and (rname not in glb_mat_names) and (
                not isinstance(src_mat, str) or src_mat not in glb_mat_names
            ):
                msg = f"rig.materials[{rname!r}]: no matching GLB material (source_material={src_mat!r})"
                broken_materials.append(msg)
                errors.append(msg)

            for key, val in sorted(rmat.items()):
                if key.endswith("_texture") and val is not None:
                    _check_texture_ref(
                        val,
                        f"rig.materials[{rname}].{key}",
                        bundle_dir,
                        disk_files,
                        lower_map,
                        referenced,
                        errors,
                        case_mismatches,
                        missing,
                        unsafe,
                    )

    # 4. Unused image files (informational only)
    unused_textures = sorted(disk_images - referenced)

    return {
        "broken_materials": broken_materials,
        "case_mismatches": case_mismatches,
        "character_id": str(rig.get("character_id", bundle_id)),
        "embedded_image_count": embedded_image_count,
        "errors": errors,
        "id": bundle_id,
        "missing_textures": missing,
        "ok": len(errors) == 0,
        "referenced_texture_count": len(referenced),
        "unsafe_paths": unsafe,
        "unused_textures": unused_textures,
    }


def audit_texture_links(bundle_dirs: Sequence[Path], rel_root: Optional[Path] = None) -> Dict[str, Any]:
    if not bundle_dirs:
        raise TextureLinksError("at least one bundle directory is required")
    results = [check_texture_links(b, rel_root=rel_root) for b in bundle_dirs]
    results.sort(key=lambda r: r["id"])
    passed = sum(1 for r in results if r["ok"])
    failed = len(results) - passed
    return {
        "bundle_count": len(results),
        "bundles": results,
        "failed_count": failed,
        "ok": failed == 0,
        "passed_count": passed,
        "schema_version": SCHEMA_VERSION,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", type=Path, nargs="+", help="One or more compiled character bundle dirs")
    parser.add_argument("--root", type=Path, default=None, help="Optional root for relative bundle IDs")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    try:
        report = audit_texture_links(args.bundles, rel_root=args.root)
    except TextureLinksError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
