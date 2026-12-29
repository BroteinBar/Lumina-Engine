# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/addon_paths.py using synthetic addons and read-only local scan."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from addon_paths import main, scan_addon_closure  # noqa: E402

CORE_ADDON_DIR = REPO_ROOT / "project" / "addons" / "lumina"


def test_classifies_mandatory_optional_dynamic_and_comments(tmp_path: Path) -> None:
    addon = tmp_path / "lumina"
    addon.mkdir()
    (addon / "helper.gd").write_text("extends Node\n", encoding="utf-8")
    (addon / "shared.gdshaderinc").write_text("// ok\n", encoding="utf-8")
    (addon / "main.gd").write_text(
        "\n".join([
            '# See res://samples/fake_doc_ref.yaml',
            'extends "res://addons/lumina/helper.gd"',
            'const H = preload("res://addons/lumina/helper.gd")',
            'var default_root := "res://samples/compiled/motions"',
            'var prefix := "res://addons/lumina/fx/" + "burst.yaml"',
        ]) + "\n",
        encoding="utf-8",
    )
    (addon / "toon.gdshader").write_text(
        '// res://samples/comment_only.png\n#include "res://addons/lumina/shared.gdshaderinc"\n',
        encoding="utf-8",
    )

    rep = scan_addon_closure(addon)
    assert rep["ok"] is True
    assert rep["mandatory_count"] == 3
    assert rep["optional_default_count"] == 1
    assert rep["optional_defaults"][0]["scope"] == "sample"
    assert rep["dynamic_string_count"] == 1
    assert rep["comment_count"] == 2
    assert len(rep["warnings"]) == 1

    # With --strict-defaults, the external sample default becomes an error
    rep_strict = scan_addon_closure(addon, strict_defaults=True)
    assert rep_strict["ok"] is False


def test_fails_on_missing_or_external_mandatory_refs(tmp_path: Path) -> None:
    addon = tmp_path / "lumina"
    addon.mkdir()
    (addon / "broken.gd").write_text(
        'const A = preload("res://addons/lumina/does_not_exist.gd")\n'
        'const B = preload("res://samples/forbidden.gd")\n',
        encoding="utf-8",
    )
    out = tmp_path / "rep.json"
    rc = main([str(addon), "--out", str(out)])
    assert rc == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["ok"] is False
    assert len(rep["errors"]) == 2
    assert any("missing mandatory resource" in e for e in rep["errors"])
    assert any("escapes addon" in e for e in rep["errors"])


@pytest.mark.skipif(not CORE_ADDON_DIR.is_dir(), reason="core addon directory not present")
def test_read_only_local_core_addon_closure() -> None:
    rep = scan_addon_closure(CORE_ADDON_DIR, addon_prefix="res://addons/lumina/")
    assert rep["ok"] is True, f"Core addon mandatory closure errors: {rep['errors']}"
    assert rep["mandatory_count"] > 0
    # Known sample-only overridable defaults should be classified as optional_defaults, not mandatory
    sample_defaults = [d for d in rep["optional_defaults"] if d["scope"] == "sample"]
    assert len(sample_defaults) >= 2
