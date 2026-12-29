#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Deterministic JSON inventory for one or more compiled Lumina character bundles.

Read-only toward all inputs. Reports relative file sizes, texture dimensions, and
GLB mesh/primitive/vertex/triangle counts. Rejects missing rigs/models and malformed
JSON, GLB, or image files with clear diagnostics and exit code 2.
"""
from __future__ import annotations

import argparse
import io
import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, UnidentifiedImageError

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILER_DIR = REPO_ROOT / "compiler"
if str(COMPILER_DIR) not in sys.path:
    sys.path.insert(0, str(COMPILER_DIR))

from lumina_compiler.gltf_io import Gltf, GltfError  # noqa: E402

SCHEMA_VERSION = 1
TEXTURE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga"}


class BundleInventoryError(ValueError):
    """Raised when a compiled character bundle is missing required files or malformed."""


def _safe_rel_path(base: Path, target: Path) -> str:
    return target.relative_to(base).as_posix()


def _resolve_within(bundle_dir: Path, rel_name: str) -> Path:
    if not isinstance(rel_name, str) or not rel_name.strip():
        raise BundleInventoryError(f"{bundle_dir.name}: lumina_rig.json 'model_file' must be a non-empty string")
    if Path(rel_name).is_absolute():
        raise BundleInventoryError(f"{bundle_dir.name}: model_file must be relative, got {rel_name!r}")
    resolved = (bundle_dir / rel_name).resolve()
    root_resolved = bundle_dir.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise BundleInventoryError(
            f"{bundle_dir.name}: model_file escapes bundle directory: {rel_name!r}"
        ) from exc
    return resolved


def _inspect_image_file(path: Path, bundle_name: str, rel: str) -> Dict[str, Any]:
    try:
        with Image.open(path) as img:
            w, h = img.size
            fmt = img.format or path.suffix.lstrip(".").upper()
            mode = img.mode
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise BundleInventoryError(f"{bundle_name}: malformed image {rel!r}: {exc}") from exc
    if w <= 0 or h <= 0:
        raise BundleInventoryError(f"{bundle_name}: invalid image dimensions {w}x{h} for {rel!r}")
    return {
        "bytes": int(path.stat().st_size),
        "format": str(fmt),
        "height": int(h),
        "mode": str(mode),
        "pixels": int(w * h),
        "width": int(w),
    }


def _inspect_glb(model_path: Path, bundle_name: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    try:
        g = Gltf.load(str(model_path))
    except (GltfError, OSError, json.JSONDecodeError, struct.error, KeyError, ValueError) as exc:
        raise BundleInventoryError(
            f"{bundle_name}: malformed model {model_path.name!r}: {exc}"
        ) from exc

    doc = g.doc
    if not isinstance(doc, dict):
        raise BundleInventoryError(f"{bundle_name}: glTF root JSON is not an object")

    accessors = doc.get("accessors", [])
    meshes_raw = doc.get("meshes", [])
    if not isinstance(meshes_raw, list):
        raise BundleInventoryError(f"{bundle_name}: glTF 'meshes' must be a list")

    mesh_entries: List[Dict[str, Any]] = []
    total_prims = 0
    total_verts = 0
    total_tris = 0

    for mi, mesh in enumerate(meshes_raw):
        if not isinstance(mesh, dict):
            raise BundleInventoryError(f"{bundle_name}: mesh[{mi}] is not an object")
        prims = mesh.get("primitives", [])
        if not isinstance(prims, list):
            raise BundleInventoryError(f"{bundle_name}: mesh[{mi}].primitives is not a list")
        m_verts = 0
        m_tris = 0
        for pi, prim in enumerate(prims):
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs:
                raise BundleInventoryError(
                    f"{bundle_name}: mesh[{mi}].primitives[{pi}] missing POSITION attribute"
                )
            pos_idx = attrs["POSITION"]
            if not isinstance(pos_idx, int) or not (0 <= pos_idx < len(accessors)):
                raise BundleInventoryError(
                    f"{bundle_name}: mesh[{mi}].primitives[{pi}] invalid POSITION accessor {pos_idx}"
                )
            v_count = int(accessors[pos_idx]["count"])
            m_verts += v_count
            mode = prim.get("mode", 4)
            if mode == 4:
                if "indices" in prim:
                    idx_acc = prim["indices"]
                    if not isinstance(idx_acc, int) or not (0 <= idx_acc < len(accessors)):
                        raise BundleInventoryError(
                            f"{bundle_name}: mesh[{mi}].primitives[{pi}] invalid indices accessor {idx_acc}"
                        )
                    i_count = int(accessors[idx_acc]["count"])
                else:
                    i_count = v_count
                m_tris += i_count // 3

        total_prims += len(prims)
        total_verts += m_verts
        total_tris += m_tris
        mesh_entries.append({
            "index": mi,
            "name": str(mesh.get("name", f"mesh_{mi}")),
            "primitives": len(prims),
            "triangles": m_tris,
            "vertices": m_verts,
        })

    embedded_textures: List[Dict[str, Any]] = []
    for ii, img_meta in enumerate(doc.get("images", [])):
        if "bufferView" in img_meta:
            try:
                raw, mime = g.image_bytes(ii)
                with Image.open(io.BytesIO(raw)) as pil_img:
                    w, h = pil_img.size
                    fmt = pil_img.format or mime
                    mode = pil_img.mode
            except Exception as exc:
                raise BundleInventoryError(
                    f"{bundle_name}: malformed embedded image[{ii}] in {model_path.name!r}: {exc}"
                ) from exc
            embedded_textures.append({
                "bytes": len(raw),
                "format": str(fmt),
                "height": int(h),
                "index": ii,
                "mode": str(mode),
                "name": str(img_meta.get("name", f"embedded_{ii}")),
                "pixels": int(w * h),
                "width": int(w),
            })

    stats = {
        "mesh_count": len(mesh_entries),
        "meshes": mesh_entries,
        "primitive_count": total_prims,
        "triangle_count": total_tris,
        "vertex_count": total_verts,
    }
    return stats, embedded_textures


def inventory_bundle(bundle_dir: Path, rel_root: Optional[Path] = None) -> Dict[str, Any]:
    """Build a deterministic inventory dictionary for one compiled character folder."""
    if not bundle_dir.exists():
        raise BundleInventoryError(f"bundle directory does not exist: {bundle_dir}")
    if not bundle_dir.is_dir():
        raise BundleInventoryError(f"bundle path is not a directory: {bundle_dir}")

    if rel_root is not None:
        try:
            bundle_id = bundle_dir.resolve().relative_to(rel_root.resolve()).as_posix()
        except ValueError as exc:
            raise BundleInventoryError(
                f"bundle {bundle_dir} is not under --root {rel_root}"
            ) from exc
    else:
        bundle_id = bundle_dir.name

    rig_path = bundle_dir / "lumina_rig.json"
    if not rig_path.is_file():
        raise BundleInventoryError(f"{bundle_id}: missing required rig file 'lumina_rig.json'")

    try:
        rig = json.loads(rig_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BundleInventoryError(f"{bundle_id}: malformed lumina_rig.json: {exc}") from exc
    if not isinstance(rig, dict):
        raise BundleInventoryError(f"{bundle_id}: lumina_rig.json root must be a JSON object")

    model_rel = rig.get("model_file")
    if model_rel is None:
        raise BundleInventoryError(f"{bundle_id}: lumina_rig.json missing 'model_file'")
    model_path = _resolve_within(bundle_dir, model_rel)
    if not model_path.is_file():
        raise BundleInventoryError(f"{bundle_id}: missing model file {model_rel!r}")

    # Walk all regular files in deterministic relative order
    files_map: Dict[str, int] = {}
    textures_map: Dict[str, Dict[str, Any]] = {}
    all_files = sorted(
        (p for p in bundle_dir.rglob("*") if p.is_file()),
        key=lambda p: _safe_rel_path(bundle_dir, p),
    )
    for fpath in all_files:
        rel = _safe_rel_path(bundle_dir, fpath)
        size = int(fpath.stat().st_size)
        files_map[rel] = size
        if fpath.suffix.lower() in TEXTURE_EXTS:
            textures_map[rel] = _inspect_image_file(fpath, bundle_id, rel)

    mesh_stats, embedded_textures = _inspect_glb(model_path, bundle_id)
    ext_pixels = sum(t["pixels"] for t in textures_map.values())
    emb_pixels = sum(t["pixels"] for t in embedded_textures)

    return {
        "character_id": str(rig.get("character_id", bundle_id)),
        "embedded_textures": embedded_textures,
        "file_count": len(files_map),
        "files": files_map,
        "id": bundle_id,
        "mesh_count": mesh_stats["mesh_count"],
        "meshes": mesh_stats["meshes"],
        "model_bytes": int(model_path.stat().st_size),
        "model_file": Path(model_rel).as_posix(),
        "primitive_count": mesh_stats["primitive_count"],
        "rig_schema_version": rig.get("schema_version"),
        "texture_count": len(textures_map),
        "textures": textures_map,
        "total_bytes": sum(files_map.values()),
        "total_texture_pixels": ext_pixels + emb_pixels,
        "triangle_count": mesh_stats["triangle_count"],
        "vertex_count": mesh_stats["vertex_count"],
    }


def build_inventory(bundle_dirs: Sequence[Path], rel_root: Optional[Path] = None) -> Dict[str, Any]:
    """Inventory one or more compiled character folders in deterministic sorted order."""
    if not bundle_dirs:
        raise BundleInventoryError("at least one bundle directory is required")

    entries: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for bdir in bundle_dirs:
        entry = inventory_bundle(bdir, rel_root=rel_root)
        bid = entry["id"]
        if bid in seen_ids:
            raise BundleInventoryError(f"duplicate bundle identity {bid!r}; pass --root to disambiguate")
        seen_ids.add(bid)
        entries.append(entry)

    entries.sort(key=lambda e: e["id"])
    return {
        "bundle_count": len(entries),
        "bundles": entries,
        "schema_version": SCHEMA_VERSION,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "bundles",
        type=Path,
        nargs="+",
        help="One or more compiled character bundle directories",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Optional root directory used to compute relative bundle identities",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output path for deterministic JSON inventory",
    )
    args = parser.parse_args(argv)

    try:
        payload = build_inventory(args.bundles, rel_root=args.root)
    except BundleInventoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
