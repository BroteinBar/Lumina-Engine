# SPDX-License-Identifier: MPL-2.0
"""Unit and fixture tests for Lumina SDK inventory, reproducibility, and policy enforcement."""

from __future__ import annotations

import os
import stat
import zipfile
from pathlib import Path

import pytest

from scripts.sdk import FIXED_ZIP_DATE
from scripts.sdk.inventory import (
    REQUIRED_CORE_FILES,
    REQUIRED_EFFEKSEER_FILES,
    scan_runtime,
)
from scripts.sdk.package_sdk import (
    PackagingError,
    build_sdk,
    extract_archive,
    verify_archive,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_minimal_fixture_repo(root: Path, include_effekseer: bool = True, include_core_license: bool = False) -> Path:
    """Create a self-contained synthetic Lumina repo fixture for negative and policy tests."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text('[project]\nname = "lumina-compiler"\nversion = "0.1.0"\n', encoding="utf-8")
    if include_core_license:
        (root / "LICENSE").write_text("MIT License\n\nCopyright (c) 2026 Lumina\n", encoding="utf-8")

    proj = root / "project"
    for rel in REQUIRED_CORE_FILES:
        dest = proj / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith("plugin.cfg"):
            dest.write_text('[plugin]\nname="Lumina"\nversion="0.9.0"\nscript="plugin.gd"\n', encoding="utf-8")
        elif rel.endswith(".tscn"):
            dest.write_text(
                '[gd_scene load_steps=2 format=3]\n'
                '[ext_resource type="Script" path="res://addons/lumina/stage/lumina_stage.gd" id="1"]\n'
                '[node name="LuminaStage" type="Node3D"]\nscript = ExtResource("1")\n',
                encoding="utf-8",
            )
        elif rel.endswith(".gd"):
            dest.write_text("# fixture script\nextends Node\n", encoding="utf-8")
            (proj / (rel + ".uid")).write_text("uid://fixture123456\n", encoding="utf-8")
        elif rel.endswith(".gdshader"):
            dest.write_text(
                'shader_type spatial;\n#include "res://addons/lumina/rendering/shaders/lumina_common.gdshaderinc"\n',
                encoding="utf-8",
            )
            (proj / (rel + ".uid")).write_text("uid://shader123456\n", encoding="utf-8")
        elif rel.endswith(".gdignore"):
            dest.write_text("", encoding="utf-8")
        else:
            dest.write_text("// fixture\n", encoding="utf-8")

    # Add a generated .import artifact that MUST be excluded from archives.
    (proj / "addons/lumina/rendering/shaders/lumina_contour.glsl.import").write_text(
        '[remap]\npath="res://.godot/imported/lumina_contour.glsl-fake.res"\n',
        encoding="utf-8",
    )

    if include_effekseer:
        for rel in REQUIRED_EFFEKSEER_FILES:
            dest = proj / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if rel.endswith("plugin.cfg"):
                dest.write_text('[plugin]\nname="Effekseer"\nversion="1.70e.10"\nscript="plugin.gd"\n', encoding="utf-8")
            elif rel.endswith("LICENSE"):
                dest.write_text(
                    "MIT License\n\nCopyright (c) 2020 Effekseer\n\n"
                    "Permission is hereby granted, free of charge, to any person obtaining a copy.\n",
                    encoding="utf-8",
                )
            elif rel.endswith("effekseer.gdextension"):
                dest.write_text(
                    '[configuration]\nentry_symbol = "effekseer_library_init"\n\n'
                    '[libraries]\nlinux.x86_64 = "res://addons/effekseer/bin/linux/libeffekseer.x86_64.so"\n',
                    encoding="utf-8",
                )
            else:
                dest.write_text('extends EditorPlugin\nconst p = "res://addons/effekseer"\n', encoding="utf-8")
        so_path = proj / "addons/effekseer/bin/linux/libeffekseer.x86_64.so"
        so_path.parent.mkdir(parents=True, exist_ok=True)
        so_path.write_bytes(b"\x7fELFfake")
        (proj / "addons/effekseer/icon16.png.import").write_text("[remap]\n", encoding="utf-8")

    return root


# ---------------------------------------------------------------------------
# Real repository tests (both variants, reproducibility, isolation)
# ---------------------------------------------------------------------------


def test_real_repo_inventory_core_and_effekseer() -> None:
    core = scan_runtime(REPO_ROOT, variant="core")
    assert core.blockers == []
    assert core.addon_version == "0.9.0"
    assert core.compiler_version == "0.1.0"
    assert core.addon_version != core.compiler_version
    assert core.autoloads_required == []
    assert core.input_actions_required == []
    assert any(p.endswith("lumina_contour.glsl.import") for p in core.excluded_generated_imports)
    assert all(not f.path.startswith("addons/effekseer/") for f in core.files)
    assert any(f.path == "addons/lumina/fx/textures/.gdignore" for f in core.files)
    assert any(f.path.endswith(".gd.uid") for f in core.files)

    eff = scan_runtime(REPO_ROOT, variant="effekseer")
    assert eff.blockers == []
    assert eff.effekseer_version == "1.80.7"
    assert len(eff.effekseer_binaries) == 3
    platforms = {b["platform"] for b in eff.effekseer_binaries}
    assert platforms == {"linux.x86_64", "windows.x86_64", "android.arm64"}


@pytest.mark.parametrize("variant", ["core", "effekseer"])
def test_real_repo_deterministic_rebuilds_and_extraction(tmp_path: Path, variant: str) -> None:
    out_a = tmp_path / "build_a"
    out_b = tmp_path / "build_b"
    res_a = build_sdk(out_dir=out_a, repo_root=REPO_ROOT, variant=variant, strict_licenses=True)
    res_b = build_sdk(out_dir=out_b, repo_root=REPO_ROOT, variant=variant, strict_licenses=True)

    assert res_a.redistribution_cleared is True
    assert res_a.warnings == []
    assert res_a.archive_sha256 == res_b.archive_sha256
    assert res_a.archive_path.read_bytes() == res_b.archive_path.read_bytes()
    assert res_a.manifest_path.read_bytes() == res_b.manifest_path.read_bytes()

    manifest = verify_archive(res_a.archive_path)
    assert manifest["variant"] == variant
    assert manifest["addon_version"] == "0.9.0"
    assert manifest["compiler_version"] == "0.1.0"
    assert manifest["redistribution_cleared"] is True
    assert manifest["file_count"] == len(manifest["files"])

    # Extract into an isolated host directory with zero dev-project content.
    isolated_host = tmp_path / f"isolated_{variant}"
    extract_archive(res_a.archive_path, isolated_host)
    assert (isolated_host / "addons/lumina/plugin.cfg").is_file()
    assert (isolated_host / "addons/lumina/stage/lumina_stage.tscn").is_file()
    assert (isolated_host / "addons/lumina/fx/textures/.gdignore").is_file()
    assert (isolated_host / "lumina_sdk/sdk_manifest.json").is_file()
    assert (isolated_host / "lumina_sdk/THIRD_PARTY_NOTICES.txt").is_file()
    assert (isolated_host / "lumina_sdk/LICENSE_LUMINA.txt").is_file()
    guide = isolated_host / "lumina_sdk/AGENT_GUIDE.md"
    assert guide.read_text(encoding="utf-8") == (REPO_ROOT / "docs/sdk/AGENT_GUIDE.md").read_text(encoding="utf-8")
    assert not (isolated_host / "samples").exists()
    assert not (isolated_host / "director").exists()
    assert not (isolated_host / ".work").exists()
    assert list(isolated_host.rglob("*.import")) == []

    if variant == "core":
        assert not (isolated_host / "addons/effekseer").exists()
    else:
        assert (isolated_host / "addons/effekseer/LICENSE").is_file()
        assert (isolated_host / "addons/effekseer/bin/linux/libeffekseer.x86_64.so").is_file()


# ---------------------------------------------------------------------------
# Policy, negative, and tamper tests (synthetic fixtures)
# ---------------------------------------------------------------------------


def test_missing_required_core_file_rejected(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo")
    (repo / "project/addons/lumina/stage/lumina_stage.tscn").unlink()
    with pytest.raises(PackagingError, match="lumina_stage.tscn"):
        build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="core")


def test_external_hard_dependency_rejected(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo")
    (repo / "project/addons/lumina/core/lumina_types.gd").write_text(
        'extends RefCounted\nconst BAD = preload("res://director/director_app.gd")\n',
        encoding="utf-8",
    )
    with pytest.raises(PackagingError, match="Hard external resource reference"):
        build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="core")


def test_symlink_escape_rejected(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo")
    secret = tmp_path / "outside.txt"
    secret.write_text("do not ship", encoding="utf-8")
    os.symlink(secret, repo / "project/addons/lumina/escaped.gd")
    with pytest.raises(PackagingError, match="Symlink file rejected"):
        build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="core")


def test_symlink_directory_rejected(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo")
    ext_dir = tmp_path / "ext_dir"
    ext_dir.mkdir()
    (ext_dir / "leak.gd").write_text("extends Node\n", encoding="utf-8")
    os.symlink(ext_dir, repo / "project/addons/lumina/ext_link")
    with pytest.raises(PackagingError, match="Symlink directory rejected"):
        build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="core")


def test_local_path_and_credentials_rejected(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo")
    (repo / "project/addons/lumina/core/lumina_types.gd").write_text(
        'extends RefCounted\nconst P := "/srv/lumina/private/foo"\n',
        encoding="utf-8",
    )
    with pytest.raises(PackagingError, match="Local filesystem path leak"):
        build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="core")

    repo2 = _make_minimal_fixture_repo(tmp_path / "repo2")
    (repo2 / "project/addons/lumina/.env").write_text("TOKEN=123\n", encoding="utf-8")
    with pytest.raises(PackagingError, match="Forbidden/sensitive file"):
        build_sdk(out_dir=tmp_path / "out2", repo_root=repo2, variant="core")


def test_missing_effekseer_license_rejected(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo", include_effekseer=True)
    (repo / "project/addons/effekseer/LICENSE").unlink()
    with pytest.raises(PackagingError, match="LICENSE"):
        build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="effekseer")


def test_strict_licenses_rejects_missing_core_license_and_passes_when_present(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo", include_core_license=False)
    res_lenient = build_sdk(out_dir=tmp_path / "out_lenient", repo_root=repo, variant="core", strict_licenses=False)
    assert res_lenient.redistribution_cleared is False
    assert any("No root LICENSE" in w for w in res_lenient.warnings)

    with pytest.raises(PackagingError, match="Missing required license notice"):
        build_sdk(out_dir=tmp_path / "out_strict", repo_root=repo, variant="core", strict_licenses=True)

    lic = tmp_path / "CORE_LICENSE.txt"
    lic.write_text("MIT License\n\nCopyright (c) 2026 Lumina\n", encoding="utf-8")
    res_ok = build_sdk(
        out_dir=tmp_path / "out_licensed",
        repo_root=repo,
        variant="core",
        core_license_override=lic,
        strict_licenses=True,
    )
    assert res_ok.redistribution_cleared is True
    manifest = verify_archive(res_ok.archive_path)
    assert any(f["path"] == "lumina_sdk/LICENSE_LUMINA.txt" for f in manifest["files"])


def test_non_commercial_marker_rejected(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo")
    (repo / "project/addons/lumina/core/lumina_types.gd").write_text(
        "# CC-BY-NC sample content\nextends RefCounted\n",
        encoding="utf-8",
    )
    with pytest.raises(PackagingError, match="Non-commercial license marker"):
        build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="core")


def test_verify_archive_catches_tampering_and_zipslip(tmp_path: Path) -> None:
    repo = _make_minimal_fixture_repo(tmp_path / "repo", include_core_license=True)
    res = build_sdk(out_dir=tmp_path / "out", repo_root=repo, variant="core")

    # 1. Corrupt a file's contents without updating the manifest.
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(res.archive_path, "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "addons/lumina/plugin.gd":
                data = data + b"# tampered\n"
            zout.writestr(info, data)
    with pytest.raises(PackagingError, match="(Size mismatch|SHA-256 mismatch)"):
        verify_archive(tampered)

    # 2. ZipSlip member path rejected.
    zipslip = tmp_path / "zipslip.zip"
    with zipfile.ZipFile(zipslip, "w") as zout:
        zi = zipfile.ZipInfo(filename="../escape.txt", date_time=FIXED_ZIP_DATE)
        zi.external_attr = (stat.S_IFREG | 0o644) << 16
        zout.writestr(zi, b"pwn")
    with pytest.raises(PackagingError, match="Unsafe archive member path"):
        extract_archive(zipslip, tmp_path / "dest_zipslip")

    # 3. Symlink entry inside archive rejected.
    symzip = tmp_path / "sym.zip"
    with zipfile.ZipFile(symzip, "w") as zout:
        zi = zipfile.ZipInfo(filename="addons/lumina/link.gd", date_time=FIXED_ZIP_DATE)
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zout.writestr(zi, b"/etc/passwd")
    with pytest.raises(PackagingError, match="Symlink entry rejected"):
        verify_archive(symzip)
