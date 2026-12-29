# SPDX-License-Identifier: MPL-2.0
"""Portable pytest regression suite for scripts/sdk/package_sdk.py contents and exclusions.

Uses only synthetic temporary fixtures (tmp_path); zero dependencies on repo sample assets.
Run from repo root with:

    PYTHONPATH=compiler:. .venv/bin/python -m pytest -q \
        tests/test_package_sdk_regression.py
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import zipfile
from pathlib import Path

import pytest

from scripts.sdk import FIXED_ZIP_DATE
from scripts.sdk.inventory import REQUIRED_CORE_FILES, REQUIRED_EFFEKSEER_FILES
from scripts.sdk.package_sdk import (
    PackagingError,
    build_sdk,
    extract_archive,
    main as package_main,
    verify_archive,
)


def _make_synthetic_repo(
    tmp_path: Path,
    *,
    include_license: bool = True,
    include_effekseer: bool = True,
    include_samples_and_imports: bool = True,
) -> Path:
    """Create a minimal synthetic repo tree in tmp_path matching package_sdk.py expectations."""
    repo = tmp_path / "repo"
    proj = repo / "project"
    proj.mkdir(parents=True)

    (repo / "pyproject.toml").write_text(
        '[project]\nname = "lumina-compiler"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    if include_license:
        (repo / "LICENSE").write_text("MIT License\n\nCopyright (c) 2026 Synth\n", encoding="utf-8")

    # Populate all required core addon files
    for rel in REQUIRED_CORE_FILES:
        fp = proj / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith("plugin.cfg"):
            fp.write_text('[plugin]\nname="Lumina"\nversion="0.9.0"\nscript="plugin.gd"\n', encoding="utf-8")
        elif rel.endswith(".gdignore"):
            fp.write_bytes(b"")
        elif rel.endswith("lumina_stage.gd"):
            # Safe overridable sample default (must be allowed, not blocked)
            fp.write_text('extends Node3D\nvar _weapons_root := "res://samples/compiled/weapons"\n', encoding="utf-8")
        else:
            fp.write_text(f"# synthetic {rel}\n", encoding="utf-8")

    # Extra first-party FX texture inside addons/lumina
    fx_png = proj / "addons/lumina/fx/textures/spark.png"
    fx_png.parent.mkdir(parents=True, exist_ok=True)
    fx_png.write_bytes(b"\x89PNG\r\n\x1a\nSYNTH")

    if include_effekseer:
        for rel in REQUIRED_EFFEKSEER_FILES:
            fp = proj / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            if rel.endswith("plugin.cfg"):
                fp.write_text('[plugin]\nname="Effekseer"\nversion="1.70e.10"\nscript="plugin.gd"\n', encoding="utf-8")
            elif rel.endswith("LICENSE"):
                fp.write_text(
                    "MIT License\n\nCopyright (c) 2020 Effekseer\n\n"
                    "Permission is hereby granted, free of charge, to any person obtaining a copy\n",
                    encoding="utf-8",
                )
            else:
                fp.write_text(f"# synthetic {rel}\n", encoding="utf-8")
        so_path = proj / "addons/effekseer/bin/linux/libeffekseer.x86_64.so"
        so_path.parent.mkdir(parents=True, exist_ok=True)
        so_path.write_bytes(b"\x7fELFSYNTH")
        os.chmod(so_path, 0o755)

    if include_samples_and_imports:
        # Unrelated project/samples & dev directories that MUST NEVER enter the SDK archive
        sample_file = proj / "samples/characters/hero.vrm"
        sample_file.parent.mkdir(parents=True, exist_ok=True)
        sample_file.write_bytes(b"SAMPLE_VRM")
        director_file = proj / "director/capture.gd"
        director_file.parent.mkdir(parents=True, exist_ok=True)
        director_file.write_text("# dev director\n", encoding="utf-8")
        # Generated .import files inside addons/ that MUST be excluded & recorded
        (proj / "addons/lumina/rendering/shaders/lumina_contour.glsl.import").write_text("[remap]\n", encoding="utf-8")
        if include_effekseer:
            (proj / "addons/effekseer/icon16.png.import").write_text("[remap]\n", encoding="utf-8")

    return repo


# --------------------------------------------------------------------------- 1. Contents & Determinism

def test_core_and_effekseer_contents_exclusions_and_determinism(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path, include_license=True, include_effekseer=True, include_samples_and_imports=True)

    # Double-build core into two independent dirs -> byte-identical archive, sha256, manifest
    res_a = build_sdk(tmp_path / "dist_a", repo_root=repo, variant="core", strict_licenses=True)
    res_b = build_sdk(tmp_path / "dist_b", repo_root=repo, variant="core", strict_licenses=True)
    assert res_a.archive_sha256 == res_b.archive_sha256
    assert res_a.archive_path.read_bytes() == res_b.archive_path.read_bytes()
    assert res_a.manifest_path.read_bytes() == res_b.manifest_path.read_bytes()
    assert res_a.redistribution_cleared is True

    manifest = verify_archive(res_a.archive_path)
    assert manifest["variant"] == "core"
    assert manifest["optional_dependencies"]["effekseer_included"] is False
    assert "addons/lumina/rendering/shaders/lumina_contour.glsl.import" in manifest["excluded_generated_imports"]

    with zipfile.ZipFile(res_a.archive_path) as zf:
        names = zf.namelist()
        assert names == sorted(names)
        for req in REQUIRED_CORE_FILES:
            assert req in names
        assert "lumina_sdk/sdk_manifest.json" in names
        assert "lumina_sdk/LICENSE_LUMINA.txt" in names
        assert "lumina_sdk/THIRD_PARTY_NOTICES.txt" in names
        assert "lumina_sdk/.gdignore" in names
        # Exclusions: no effekseer, no samples, no director, no .import
        assert not any(n.startswith("addons/effekseer/") for n in names)
        assert not any("samples/" in n for n in names)
        assert not any("director/" in n for n in names)
        assert not any(n.endswith(".import") for n in names)
        # Deterministic timestamps & Unix permissions
        for info in zf.infolist():
            assert info.date_time == FIXED_ZIP_DATE

    # Effekseer variant includes addons/effekseer + executable bit on .so + Effekseer notice
    res_e = build_sdk(tmp_path / "dist_e", repo_root=repo, variant="effekseer", strict_licenses=True)
    e_manifest = verify_archive(res_e.archive_path)
    assert e_manifest["variant"] == "effekseer"
    assert e_manifest["optional_dependencies"]["effekseer_included"] is True
    with zipfile.ZipFile(res_e.archive_path) as zf:
        enames = zf.namelist()
        for req in REQUIRED_EFFEKSEER_FILES:
            assert req in enames
        assert "addons/effekseer/bin/linux/libeffekseer.x86_64.so" in enames
        so_info = zf.getinfo("addons/effekseer/bin/linux/libeffekseer.x86_64.so")
        assert (so_info.external_attr >> 16) & 0o111 != 0
        assert not any(n.endswith(".import") for n in enames)
        notices = zf.read("lumina_sdk/THIRD_PARTY_NOTICES.txt").decode("utf-8")
        assert "EffekseerForGodot4" in notices

    # Safe extraction preserves files & executable bit
    extracted = tmp_path / "host"
    extract_archive(res_e.archive_path, extracted)
    so_out = extracted / "addons/effekseer/bin/linux/libeffekseer.x86_64.so"
    assert so_out.is_file()
    assert (so_out.stat().st_mode & 0o111) != 0


# --------------------------------------------------------------------------- 2. License Policies

def test_license_strict_vs_non_strict_and_override(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path, include_license=False)

    # strict_licenses=True refuses to package without first-party LICENSE
    with pytest.raises(PackagingError, match="license|LICENSE"):
        build_sdk(tmp_path / "strict_out", repo_root=repo, variant="core", strict_licenses=True)

    # strict_licenses=False packages with redistribution_cleared=False and omits LICENSE_LUMINA.txt
    res = build_sdk(tmp_path / "lenient_out", repo_root=repo, variant="core", strict_licenses=False)
    assert res.redistribution_cleared is False
    with zipfile.ZipFile(res.archive_path) as zf:
        assert "lumina_sdk/LICENSE_LUMINA.txt" not in zf.namelist()
        assert "UNSPECIFIED" in zf.read("lumina_sdk/THIRD_PARTY_NOTICES.txt").decode("utf-8")

    # Explicit --core-license override clears redistribution & bundles LICENSE_LUMINA.txt
    override_lic = tmp_path / "CUSTOM_LICENSE.txt"
    override_lic.write_text("Apache-2.0 Custom License\n", encoding="utf-8")
    res_ov = build_sdk(
        tmp_path / "override_out", repo_root=repo, variant="core",
        core_license_override=override_lic, strict_licenses=True,
    )
    assert res_ov.redistribution_cleared is True
    with zipfile.ZipFile(res_ov.archive_path) as zf:
        assert zf.read("lumina_sdk/LICENSE_LUMINA.txt").decode("utf-8") == "Apache-2.0 Custom License\n"


# --------------------------------------------------------------------------- 3. Build-Time Exclusion & Blocker Enforcement

@pytest.mark.parametrize(
    ("rel_path", "content", "expected_msg"),
    [
        ("addons/lumina/.env", "API_KEY=123\n", "forbidden"),
        ("addons/lumina/private.key", "secret\n", "forbidden"),
        ("addons/lumina/.DS_Store", "mac\n", "forbidden"),
        ("addons/lumina/core/leak.gd", 'var p := "/home/dev/secret"\n', "local filesystem path"),
        ("addons/lumina/core/bad_res.gd", 'var x = preload("res://samples/hero.tscn")\n', "external resource reference"),
        ("addons/lumina/core/nc_note.txt", "Licensed under CC-BY-NC 4.0\n", "non-commercial"),
    ],
)
def test_forbidden_files_leaks_and_external_refs_block_packaging(
    rel_path: str, content: str, expected_msg: str, tmp_path: Path
) -> None:
    repo = _make_synthetic_repo(tmp_path)
    bad = repo / "project" / rel_path
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text(content, encoding="utf-8")
    with pytest.raises(PackagingError) as exc_info:
        build_sdk(tmp_path / "out", repo_root=repo, variant="core")
    assert expected_msg.lower() in str(exc_info.value).lower()


def test_forbidden_directories_are_excluded_from_archive(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path)
    for rel in (
        "addons/lumina/nested/.work/scratch.txt",
        "addons/lumina/nested/__pycache__/mod.pyc",
        "addons/lumina/.godot/cache.bin",
    ):
        fp = repo / "project" / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("junk\n", encoding="utf-8")
    res = build_sdk(tmp_path / "out", repo_root=repo, variant="core", strict_licenses=True)
    verify_archive(res.archive_path)
    with zipfile.ZipFile(res.archive_path) as zf:
        names = zf.namelist()
        assert not any(".work/" in n or "__pycache__/" in n or ".godot/" in n for n in names)


def test_symlink_escape_inside_addon_blocks_packaging(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path)
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("top_secret\n", encoding="utf-8")
    os.symlink(outside, repo / "project/addons/lumina/escape_link.txt")
    with pytest.raises(PackagingError, match="symlink|Symlink"):
        build_sdk(tmp_path / "out", repo_root=repo, variant="core")


def test_missing_required_core_file_blocks_packaging(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path)
    (repo / "project/addons/lumina/stage/lumina_stage.gd").unlink()
    with pytest.raises(PackagingError, match="lumina_stage.gd"):
        build_sdk(tmp_path / "out", repo_root=repo, variant="core")


# --------------------------------------------------------------------------- 4. Archive Verification & Tamper Tests

def _clone_zip_with_edit(src: Path, dst: Path, mutate) -> Path:
    with zipfile.ZipFile(src, "r") as zin:
        items = [(info, zin.read(info.filename)) for info in zin.infolist()]
    items = mutate(items)
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info, data in items:
            zout.writestr(info, data)
    return dst


def test_verify_archive_rejects_tampering_and_policy_violations(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path)
    res = build_sdk(tmp_path / "dist", repo_root=repo, variant="core", strict_licenses=True)
    good = res.archive_path

    # 1. Payload SHA-256 tamper (same length)
    tampered = _clone_zip_with_edit(
        good, tmp_path / "tampered.zip",
        lambda items: [
            (i, (b"X" * len(d)) if i.filename == "addons/lumina/plugin.gd" else d)
            for i, d in items
        ],
    )
    with pytest.raises(PackagingError, match="SHA-256 mismatch"):
        verify_archive(tampered)

    # 2. Unsorted entries
    unsorted = _clone_zip_with_edit(good, tmp_path / "unsorted.zip", lambda items: list(reversed(items)))
    with pytest.raises(PackagingError, match="sorted"):
        verify_archive(unsorted)

    # 3. Non-deterministic timestamp
    def _bad_time(items):
        out = []
        for idx, (i, d) in enumerate(items):
            ni = zipfile.ZipInfo(i.filename, date_time=(2026, 5, 1, 0, 0, 0) if idx == 0 else i.date_time)
            ni.external_attr = i.external_attr
            out.append((ni, d))
        return out
    bad_ts = _clone_zip_with_edit(good, tmp_path / "bad_ts.zip", _bad_time)
    with pytest.raises(PackagingError, match="timestamp"):
        verify_archive(bad_ts)

    # 4. Leaked .import file
    def _add_import(items):
        ni = zipfile.ZipInfo("addons/lumina/leaked.import", date_time=FIXED_ZIP_DATE)
        ni.external_attr = (stat.S_IFREG | 0o644) << 16
        return sorted(items + [(ni, b"[remap]\n")], key=lambda x: x[0].filename)
    leaked_imp = _clone_zip_with_edit(good, tmp_path / "leaked_imp.zip", _add_import)
    with pytest.raises(PackagingError, match=r"\.import"):
        verify_archive(leaked_imp)

    # 5. ZipSlip traversal entry
    def _add_zipslip(items):
        ni = zipfile.ZipInfo("../evil.txt", date_time=FIXED_ZIP_DATE)
        ni.external_attr = (stat.S_IFREG | 0o644) << 16
        return sorted(items + [(ni, b"pwn")], key=lambda x: x[0].filename)
    zipslip = _clone_zip_with_edit(good, tmp_path / "zipslip.zip", _add_zipslip)
    with pytest.raises(PackagingError, match="Unsafe archive member path"):
        extract_archive(zipslip, tmp_path / "extract_slip")

    # 6. Symlink entry inside zip
    def _add_symlink(items):
        ni = zipfile.ZipInfo("addons/lumina/sym", date_time=FIXED_ZIP_DATE)
        ni.external_attr = (stat.S_IFLNK | 0o777) << 16
        return sorted(items + [(ni, b"/etc/passwd")], key=lambda x: x[0].filename)
    sym_zip = _clone_zip_with_edit(good, tmp_path / "sym.zip", _add_symlink)
    with pytest.raises(PackagingError, match="Symlink"):
        verify_archive(sym_zip)

    # 7. Core archive carrying addons/effekseer/ entry (even if manifest is rewritten to match!)
    def _inject_eff_in_core(items):
        m = json.loads(dict((i.filename, d) for i, d in items)["lumina_sdk/sdk_manifest.json"])
        payload = b"# fake eff\n"
        m["files"].append({
            "path": "addons/effekseer/plugin.gd",
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "category": "script",
        })
        m["files"].sort(key=lambda e: e["path"])
        m["file_count"] = len(m["files"])
        m_bytes = (json.dumps(m, indent=2, sort_keys=True) + "\n").encode("utf-8")
        ni = zipfile.ZipInfo("addons/effekseer/plugin.gd", date_time=FIXED_ZIP_DATE)
        ni.external_attr = (stat.S_IFREG | 0o644) << 16
        updated = [(i, m_bytes if i.filename == "lumina_sdk/sdk_manifest.json" else d) for i, d in items]
        return sorted(updated + [(ni, payload)], key=lambda x: x[0].filename)
    eff_in_core = _clone_zip_with_edit(good, tmp_path / "eff_in_core.zip", _inject_eff_in_core)
    with pytest.raises(PackagingError, match="Effekseer"):
        verify_archive(eff_in_core)


def test_cli_main_success_and_error_exit_codes(tmp_path: Path, capsys) -> None:
    repo = _make_synthetic_repo(tmp_path, include_license=True)
    rc = package_main(["--repo-root", str(repo), "--out", str(tmp_path / "cli_out"), "--strict-licenses"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["variant"] == "core"
    assert payload["redistribution_cleared"] is True

    # Missing license with --strict-licenses returns exit code 1 cleanly
    repo_nolic = _make_synthetic_repo(tmp_path / "nolic", include_license=False)
    rc_bad = package_main(["--repo-root", str(repo_nolic), "--out", str(tmp_path / "cli_bad"), "--strict-licenses"])
    assert rc_bad == 1
    assert "ERROR:" in capsys.readouterr().err


# --------------------------------------------------------------------------- 5. Archive member validation

def test_defect_backslash_traversal_not_rejected_on_posix(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path)
    res = build_sdk(tmp_path / "dist", repo_root=repo, variant="core")
    def _add_bslash(items):
        ni = zipfile.ZipInfo("addons\\..\\evil.txt", date_time=FIXED_ZIP_DATE)
        ni.external_attr = (stat.S_IFREG | 0o644) << 16
        return sorted(items + [(ni, b"pwn")], key=lambda x: x[0].filename)
    bs_zip = _clone_zip_with_edit(res.archive_path, tmp_path / "bs.zip", _add_bslash)
    with pytest.raises(PackagingError, match="Unsafe archive member path"):
        verify_archive(bs_zip)


def test_defect_empty_member_name_raises_index_error(tmp_path: Path) -> None:
    repo = _make_synthetic_repo(tmp_path)
    res = build_sdk(tmp_path / "dist", repo_root=repo, variant="core")
    def _add_empty(items):
        ni = zipfile.ZipInfo("", date_time=FIXED_ZIP_DATE)
        ni.external_attr = (stat.S_IFREG | 0o644) << 16
        return sorted(items + [(ni, b"")], key=lambda x: x[0].filename)
    empty_zip = _clone_zip_with_edit(res.archive_path, tmp_path / "empty.zip", _add_empty)
    with pytest.raises(PackagingError):
        verify_archive(empty_zip)
