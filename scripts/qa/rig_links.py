#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Validate compiled character rig metadata against GLB node/skin indices, humanoid mappings,
and spring chains.

Read-only toward all inputs. Distinguishes optional absent humanoid bones (informational)
from broken node/skin/bone/spring/constraint references (errors).

Exit codes:
  0 — all rig links valid
  1 — one or more broken references or missing required humanoid bones
  2 — missing bundle/rig/model or malformed JSON/GLB
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILER_DIR = REPO_ROOT / "compiler"
if str(COMPILER_DIR) not in sys.path:
    sys.path.insert(0, str(COMPILER_DIR))

from lumina_compiler.gltf_io import Gltf, GltfError  # noqa: E402

SCHEMA_VERSION = 1

REQUIRED_HUMANOID_BONES = (
    "Hips",
    "Spine",
    "Head",
    "LeftUpperLeg",
    "LeftLowerLeg",
    "LeftFoot",
    "RightUpperLeg",
    "RightLowerLeg",
    "RightFoot",
    "LeftUpperArm",
    "LeftLowerArm",
    "LeftHand",
    "RightUpperArm",
    "RightLowerArm",
    "RightHand",
)

OPTIONAL_HUMANOID_BONES = (
    "Chest",
    "UpperChest",
    "Neck",
    "LeftShoulder",
    "RightShoulder",
    "LeftToes",
    "RightToes",
    "LeftEye",
    "RightEye",
    "Jaw",
)


class RigLinksError(ValueError):
    """Raised when a bundle is missing required files or contains unparseable JSON/GLB."""


def _resolve_model(bundle_dir: Path, model_rel: Any) -> Path:
    if not isinstance(model_rel, str) or not model_rel.strip():
        raise RigLinksError(f"{bundle_dir.name}: lumina_rig.json missing valid 'model_file'")
    if Path(model_rel).is_absolute():
        raise RigLinksError(f"{bundle_dir.name}: model_file must be relative: {model_rel!r}")
    root_res = bundle_dir.resolve()
    resolved = (root_res / model_rel).resolve()
    try:
        resolved.relative_to(root_res)
    except ValueError as exc:
        raise RigLinksError(f"{bundle_dir.name}: model_file escapes bundle dir: {model_rel!r}") from exc
    if not resolved.is_file():
        raise RigLinksError(f"{bundle_dir.name}: missing model file {model_rel!r}")
    return resolved


def check_rig_links(bundle_dir: Path, rel_root: Optional[Path] = None) -> Dict[str, Any]:
    """Validate one compiled character bundle's rig metadata against its GLB."""
    if not bundle_dir.is_dir():
        raise RigLinksError(f"bundle directory not found: {bundle_dir}")

    if rel_root is not None:
        try:
            bundle_id = bundle_dir.resolve().relative_to(rel_root.resolve()).as_posix()
        except ValueError as exc:
            raise RigLinksError(f"{bundle_dir} is not under --root {rel_root}") from exc
    else:
        bundle_id = bundle_dir.name

    rig_path = bundle_dir / "lumina_rig.json"
    if not rig_path.is_file():
        raise RigLinksError(f"{bundle_id}: missing lumina_rig.json")

    try:
        rig = json.loads(rig_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RigLinksError(f"{bundle_id}: malformed lumina_rig.json: {exc}") from exc
    if not isinstance(rig, dict):
        raise RigLinksError(f"{bundle_id}: lumina_rig.json root must be an object")

    model_path = _resolve_model(bundle_dir, rig.get("model_file"))
    try:
        g = Gltf.load(str(model_path))
    except (GltfError, OSError, json.JSONDecodeError, struct.error, KeyError, ValueError) as exc:
        raise RigLinksError(f"{bundle_id}: malformed model {model_path.name!r}: {exc}") from exc

    doc = g.doc
    nodes = doc.get("nodes", [])
    skins = doc.get("skins", [])
    meshes = doc.get("meshes", [])
    accessors = doc.get("accessors", [])

    errors: List[str] = []
    warnings: List[str] = []

    # 1. GLB node & skin index integrity
    n_nodes = len(nodes)
    n_skins = len(skins)
    n_meshes = len(meshes)
    node_names: Set[str] = set()

    for ni, node in enumerate(nodes):
        name = node.get("name")
        if isinstance(name, str) and name:
            node_names.add(name)
        for child in node.get("children", []):
            if not isinstance(child, int) or not (0 <= child < n_nodes):
                errors.append(f"glb node[{ni}] child index out of range: {child!r} (nodes={n_nodes})")
        if "mesh" in node:
            mi = node["mesh"]
            if not isinstance(mi, int) or not (0 <= mi < n_meshes):
                errors.append(f"glb node[{ni}] mesh index out of range: {mi!r} (meshes={n_meshes})")
        if "skin" in node:
            si = node["skin"]
            if not isinstance(si, int) or not (0 <= si < n_skins):
                errors.append(f"glb node[{ni}] skin index out of range: {si!r} (skins={n_skins})")

    skin_joint_names: Set[str] = set()
    for si, skin in enumerate(skins):
        joints = skin.get("joints", [])
        if not isinstance(joints, list):
            errors.append(f"glb skin[{si}].joints must be a list")
            continue
        for ji, j_idx in enumerate(joints):
            if not isinstance(j_idx, int) or not (0 <= j_idx < n_nodes):
                errors.append(f"glb skin[{si}].joints[{ji}] index out of range: {j_idx!r} (nodes={n_nodes})")
            else:
                jname = nodes[j_idx].get("name")
                if isinstance(jname, str) and jname:
                    skin_joint_names.add(jname)
        if "skeleton" in skin:
            skel = skin["skeleton"]
            if not isinstance(skel, int) or not (0 <= skel < n_nodes):
                errors.append(f"glb skin[{si}].skeleton index out of range: {skel!r} (nodes={n_nodes})")
        if "inverseBindMatrices" in skin:
            ibm = skin["inverseBindMatrices"]
            if not isinstance(ibm, int) or not (0 <= ibm < len(accessors)):
                errors.append(f"glb skin[{si}].inverseBindMatrices accessor out of range: {ibm!r}")
            else:
                acc_count = accessors[ibm].get("count")
                if acc_count != len(joints):
                    errors.append(
                        f"glb skin[{si}].inverseBindMatrices count {acc_count} != joints count {len(joints)}"
                    )

    # 2. Bone mappings (humanoid_bones for humanoids, body_plan for rig_kind == "generic")
    rig_kind = str(rig.get("rig_kind", "humanoid"))
    humanoid = rig.get("humanoid_bones")
    optional_bones_missing: List[str] = []
    mapped_humanoid_count = 0

    if rig_kind == "generic":
        bp = rig.get("body_plan")
        if not isinstance(bp, dict):
            errors.append("generic rig missing 'body_plan' object")
        else:
            for req in ("pelvis", "head"):
                target = bp.get(req)
                if not isinstance(target, str) or not target.strip():
                    errors.append(f"body_plan missing required bone {req!r}")
                elif target not in node_names:
                    errors.append(f"body_plan[{req!r}] references missing GLB node {target!r}")
                else:
                    mapped_humanoid_count += 1
            jaw = bp.get("jaw")
            if jaw is not None:
                if not isinstance(jaw, str) or jaw not in node_names:
                    errors.append(f"body_plan['jaw'] references missing GLB node {jaw!r}")
                else:
                    mapped_humanoid_count += 1
            for list_key in ("spine", "neck", "orbit_bones"):
                items = bp.get(list_key) or []
                if not isinstance(items, list):
                    errors.append(f"body_plan[{list_key!r}] must be a list")
                    continue
                for bname in items:
                    if not isinstance(bname, str) or bname not in node_names:
                        errors.append(f"body_plan[{list_key!r}] references missing GLB node {bname!r}")
                    else:
                        mapped_humanoid_count += 1
            limbs = bp.get("limbs") or {}
            if not isinstance(limbs, dict):
                errors.append("body_plan['limbs'] must be an object")
            else:
                for lname, lspec in sorted(limbs.items()):
                    if not isinstance(lspec, dict):
                        errors.append(f"body_plan.limbs[{lname!r}] must be an object")
                        continue
                    eff = lspec.get("effector")
                    if isinstance(eff, str) and eff:
                        if eff not in node_names:
                            errors.append(f"body_plan.limbs[{lname!r}].effector references missing GLB node {eff!r}")
                        else:
                            mapped_humanoid_count += 1
                    for sub in ("ik", "end"):
                        for bname in lspec.get(sub) or []:
                            if not isinstance(bname, str) or bname not in node_names:
                                errors.append(f"body_plan.limbs[{lname!r}].{sub} references missing GLB node {bname!r}")
                            else:
                                mapped_humanoid_count += 1
    elif not isinstance(humanoid, dict):
        errors.append("lumina_rig.json missing 'humanoid_bones' object")
    else:
        for req in REQUIRED_HUMANOID_BONES:
            target = humanoid.get(req)
            if not isinstance(target, str) or not target.strip():
                errors.append(f"humanoid_bones missing required bone {req!r}")
            elif target not in node_names:
                errors.append(f"humanoid_bones[{req!r}] references missing GLB node {target!r}")
            else:
                mapped_humanoid_count += 1

        for opt in OPTIONAL_HUMANOID_BONES:
            target = humanoid.get(opt)
            if target is None or target == "":
                optional_bones_missing.append(opt)
            elif not isinstance(target, str):
                errors.append(f"humanoid_bones[{opt!r}] has non-string target {target!r}")
            elif target not in node_names:
                errors.append(f"humanoid_bones[{opt!r}] references missing GLB node {target!r}")
            else:
                mapped_humanoid_count += 1

        # Check any extra top-level humanoid entries (including fingers dict)
        known = set(REQUIRED_HUMANOID_BONES) | set(OPTIONAL_HUMANOID_BONES)
        for key, val in sorted(humanoid.items()):
            if key in known:
                continue
            if key == "fingers" and isinstance(val, dict):
                for side, finger_map in sorted(val.items()):
                    if isinstance(finger_map, dict):
                        for fname, target in sorted(finger_map.items()):
                            if isinstance(target, str) and target:
                                if target not in node_names:
                                    errors.append(
                                        f"humanoid_bones.fingers[{side!r}][{fname!r}] references missing GLB node {target!r}"
                                    )
                                else:
                                    mapped_humanoid_count += 1
                    elif isinstance(finger_map, str) and finger_map:
                        if finger_map not in node_names:
                            errors.append(
                                f"humanoid_bones.fingers[{side!r}] references missing GLB node {finger_map!r}"
                            )
                        else:
                            mapped_humanoid_count += 1
            elif isinstance(val, str) and val:
                if val not in node_names:
                    errors.append(f"humanoid_bones[{key!r}] references missing GLB node {val!r}")
                else:
                    mapped_humanoid_count += 1

    # 3. Spring chains
    spring_chains = rig.get("spring_chains", [])
    spring_joint_count = 0
    spring_collider_count = 0
    if isinstance(spring_chains, list):
        for ci, chain in enumerate(spring_chains):
            if not isinstance(chain, dict):
                errors.append(f"spring_chains[{ci}] must be an object")
                continue
            cname = str(chain.get("name", f"chain_{ci}"))
            joints = chain.get("joints", [])
            if isinstance(joints, list):
                for ji, jname in enumerate(joints):
                    spring_joint_count += 1
                    if not isinstance(jname, str) or jname not in node_names:
                        errors.append(f"spring_chains[{cname!r}].joints[{ji}] missing GLB node {jname!r}")
            colliders = chain.get("colliders", [])
            if isinstance(colliders, list):
                for ki, col in enumerate(colliders):
                    spring_collider_count += 1
                    bone = col.get("bone") if isinstance(col, dict) else None
                    if not isinstance(bone, str) or bone not in node_names:
                        errors.append(f"spring_chains[{cname!r}].colliders[{ki}].bone missing GLB node {bone!r}")

    # 4. Node constraints & hidden nodes
    constraints = rig.get("node_constraints", [])
    if isinstance(constraints, list):
        for ci, con in enumerate(constraints):
            if not isinstance(con, dict):
                errors.append(f"node_constraints[{ci}] must be an object")
                continue
            for field in ("bone", "source"):
                ref = con.get(field)
                if not isinstance(ref, str) or ref not in node_names:
                    errors.append(f"node_constraints[{ci}].{field} missing GLB node {ref!r}")

    hidden_nodes = rig.get("hidden_nodes", [])
    if isinstance(hidden_nodes, list):
        for hname in hidden_nodes:
            if not isinstance(hname, str) or hname not in node_names:
                warnings.append(f"hidden_nodes references absent GLB node {hname!r}")

    return {
        "character_id": str(rig.get("character_id", bundle_id)),
        "errors": errors,
        "glb_node_count": n_nodes,
        "glb_skin_count": n_skins,
        "id": bundle_id,
        "mapped_humanoid_bones": mapped_humanoid_count,
        "ok": len(errors) == 0,
        "optional_bones_missing": sorted(optional_bones_missing),
        "spring_chain_count": len(spring_chains) if isinstance(spring_chains, list) else 0,
        "spring_collider_count": spring_collider_count,
        "spring_joint_count": spring_joint_count,
        "warnings": warnings,
    }


def audit_rig_links(bundle_dirs: Sequence[Path], rel_root: Optional[Path] = None) -> Dict[str, Any]:
    if not bundle_dirs:
        raise RigLinksError("at least one bundle directory is required")
    results = [check_rig_links(b, rel_root=rel_root) for b in bundle_dirs]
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
        report = audit_rig_links(args.bundles, rel_root=args.root)
    except RigLinksError as exc:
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
