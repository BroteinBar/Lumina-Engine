# SPDX-License-Identifier: MPL-2.0
"""Portable pytest regression building the real core SDK and verifying battle dependencies.

Run from repo root with:

    PYTHONPATH=compiler:. .venv/bin/python -m pytest -q \
        tests/test_battle_sdk_core.py
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path


from lumina_compiler import schemas
from scripts.sdk.package_sdk import build_sdk, extract_archive, verify_archive

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_BATTLE_MODULES = (
    "addons/lumina/plugin.cfg",
    "addons/lumina/plugin.gd",
    "addons/lumina/stage/lumina_stage.tscn",
    "addons/lumina/stage/lumina_stage.gd",
    "addons/lumina/stage/lumina_formation_preset.gd",
    "addons/lumina/stage/lumina_ambient_director.gd",
    "addons/lumina/rigging/lumina_actor.gd",
    "addons/lumina/rigging/lumina_actor_fsm.gd",
    "addons/lumina/rigging/lumina_spring_bones.gd",
    "addons/lumina/rigging/lumina_limb_ik.gd",
    "addons/lumina/rigging/lumina_face_controller.gd",
    "addons/lumina/choreography/lumina_choreography_spec.gd",
    "addons/lumina/choreography/lumina_timeline_player.gd",
    "addons/lumina/choreography/lumina_motion_clip.gd",
    "addons/lumina/choreography/lumina_camera_rig.gd",
    "addons/lumina/vfx/lumina_aoe_sigil.gd",
    "addons/lumina/vfx/lumina_projectile.gd",
    "addons/lumina/vfx/lumina_hit_impact.gd",
    "addons/lumina/vfx/lumina_hit_spark.gd",
    "addons/lumina/vfx/lumina_screen_fx.gd",
    "addons/lumina/vfx/lumina_vfx_types.gd",
    "addons/lumina/fx/lumina_fx_library.gd",
    "addons/lumina/core/lumina_bundle_loader.gd",
    "addons/lumina/core/lumina_types.gd",
    "addons/lumina/core/lumina_yaml_parser.gd",
    "lumina_sdk/sdk_manifest.json",
    "lumina_sdk/LICENSE_LUMINA.txt",
    "lumina_sdk/THIRD_PARTY_NOTICES.txt",
    "lumina_sdk/.gdignore",
)

RES_INTERNAL_RE = re.compile(r"res://addons/lumina/[A-Za-z0-9_./\-]+")


def test_real_core_sdk_build_verify_extract_and_battle_dependencies(tmp_path: Path) -> None:
    out_a = tmp_path / "dist_a"
    out_b = tmp_path / "dist_b"

    # Build real core SDK twice from current repo sources and verify determinism
    res_a = build_sdk(out_a, repo_root=REPO_ROOT, variant="core", strict_licenses=True)
    res_b = build_sdk(out_b, repo_root=REPO_ROOT, variant="core", strict_licenses=True)
    assert res_a.archive_sha256 == res_b.archive_sha256
    assert res_a.archive_path.read_bytes() == res_b.archive_path.read_bytes()
    assert res_a.redistribution_cleared is True
    assert res_a.warnings == []

    manifest = verify_archive(res_a.archive_path)
    assert manifest["variant"] == "core"
    assert manifest["optional_dependencies"]["effekseer_included"] is False

    # Verify archive exclusions
    with zipfile.ZipFile(res_a.archive_path) as zf:
        names = set(zf.namelist())
        assert not any(n.startswith("addons/effekseer/") for n in names)
        assert not any(n.endswith((".so", ".dll", ".dylib", ".import")) for n in names)
        assert not any("samples/" in n or ".work/" in n for n in names)

    # Extract to an isolated clean host directory and verify all battle modules + internal res:// links
    host_dir = tmp_path / "clean_host"
    extract_archive(res_a.archive_path, host_dir)
    for rel in REQUIRED_BATTLE_MODULES:
        assert (host_dir / rel).is_file(), f"missing battle dependency in core SDK: {rel}"

    # Every res://addons/lumina/... reference inside extracted scripts/scenes/shaders must resolve
    missing_refs: list[str] = []
    for fp in sorted((host_dir / "addons/lumina").rglob("*")):
        if not fp.is_file() or fp.suffix not in {".gd", ".tscn", ".tres", ".gdshader", ".gdshaderinc", ".glsl", ".cfg"}:
            continue
        txt = fp.read_text(encoding="utf-8", errors="ignore")
        for ref in RES_INTERNAL_RE.findall(txt):
            rel_target = ref[len("res://"):]
            if not (host_dir / rel_target).exists():
                missing_refs.append(f"{fp.relative_to(host_dir)} -> {ref}")
    assert missing_refs == [], f"broken internal res:// references in core SDK: {missing_refs}"


def test_battle_stage_exposes_aoe_and_ambient_apis_in_extracted_core(tmp_path: Path) -> None:
    res = build_sdk(tmp_path / "dist", repo_root=REPO_ROOT, variant="core", strict_licenses=True)
    host_dir = tmp_path / "host"
    extract_archive(res.archive_path, host_dir)

    stage_gd = (host_dir / "addons/lumina/stage/lumina_stage.gd").read_text(encoding="utf-8")
    for required_symbol in (
        "signal hit_frame",
        "signal action_completed",
        "func play_choreography(",
        "func stop_choreography(",
        "func step_tick(",
        "func seek_tick(",
        "func configure_idle(",
        "LuminaAoeSigil",
    ):
        assert required_symbol in stage_gd, f"missing expected battle API in lumina_stage.gd: {required_symbol}"


def test_aoe_ultimate_4v4_choreography_schema_and_targets() -> None:
    aoe_path = REPO_ROOT / "project/samples/choreography/aoe_ultimate_4v4.yaml"
    assert aoe_path.is_file()
    spec = schemas.load_choreography(str(aoe_path))
    assert spec["id"] == "aoe_ultimate_4v4"
    assert spec["duration_ticks"] == 210
    sigils = spec["tracks"]["aoe_sigils"]
    assert len(sigils) == 1
    sig = sigils[0]
    assert sig["t"] == 78 and sig["hit_tick"] == 16
    assert sig["target_slots"] == ["right_0", "right_1", "right_2", "right_3"]
    assert sig["ko_slots"] == ["right_2", "right_3"]
