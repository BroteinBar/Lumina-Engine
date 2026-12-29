# SPDX-License-Identifier: MPL-2.0
"""Isolated clean-host Redot headless integration tests for packaged Lumina SDK archives."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from scripts.sdk.package_sdk import build_sdk
from scripts.sdk.smoke_host import DEFAULT_REDOT_BIN, run_isolated_smoke

REPO_ROOT = Path(__file__).resolve().parents[1]
HOST_TEMPLATE = REPO_ROOT / "tests" / "sdk_host"
SAMPLE_CHAR = REPO_ROOT / "project" / "samples" / "compiled" / "characters" / "seed_san"
SAMPLE_WEAPON = REPO_ROOT / "project" / "samples" / "compiled" / "weapons" / "anime_sword_1h"
SAMPLE_MOTIONS = REPO_ROOT / "project" / "samples" / "compiled" / "motions"
SAMPLE_CHOREO = REPO_ROOT / "project" / "samples" / "choreography" / "combo_3hit_1h.yaml"


def test_smoke_distinguishes_missing_binary(tmp_path: Path) -> None:
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="core")
    res = run_isolated_smoke(
        archive_path=built.archive_path,
        host_template_dir=HOST_TEMPLATE,
        redot_bin=tmp_path / "does_not_exist_redot",
        work_dir=tmp_path / "work",
    )
    assert res.status == "missing_binary"
    assert res.errors


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_core_sdk_isolated_headless_smoke(tmp_path: Path) -> None:
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="core")
    res = run_isolated_smoke(
        archive_path=built.archive_path,
        host_template_dir=HOST_TEMPLATE,
        redot_bin=DEFAULT_REDOT_BIN,
        work_dir=tmp_path / "work_core",
    )
    assert res.status == "ok", f"Core smoke failed: {res.errors} (log: {res.run_log_path})"
    assert res.import_rc == 0
    assert res.run_rc == 0
    assert res.report["ok"] is True
    assert res.report["samples_dir_present"] is False
    assert res.report["effekseer_available"] is False
    assert res.report["ticks_seen"] == [1, 2, 3, 4, 5]
    assert res.report["teardown_clean"] is True


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_core_sdk_caller_supplied_scenario_events_in_order(tmp_path: Path) -> None:
    if not (SAMPLE_CHAR.is_dir() and SAMPLE_CHOREO.is_file()):
        pytest.skip("Caller-supplied sample bundle/choreography not compiled on host")

    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="core")
    res = run_isolated_smoke(
        archive_path=built.archive_path,
        host_template_dir=HOST_TEMPLATE,
        redot_bin=DEFAULT_REDOT_BIN,
        work_dir=tmp_path / "work_scenario",
        bundle_dir=SAMPLE_CHAR,
        weapon_dir=SAMPLE_WEAPON,
        motions_root=SAMPLE_MOTIONS,
        choreography_path=SAMPLE_CHOREO,
    )
    assert res.status == "ok", f"Scenario failed: {res.errors} (log: {res.run_log_path})"
    assert res.report["scenario_ran"] is True
    assert res.report["missing_clip_rejected"]
    assert res.report["samples_dir_present"] is False
    assert res.report["effekseer_available"] is False
    assert res.report["teardown_clean"] is True

    hits = res.report["hit_frames"]
    done = res.report["action_completed"]
    assert len(hits) == 3
    assert [h["tick"] for h in hits] == [36, 54, 70]
    assert len(done) == 1
    assert done[0]["tick"] == 100
    assert done[0]["action_id"] == "combo_3hit_1h"


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_smoke_distinguishes_script_error_from_missing_binary(tmp_path: Path) -> None:
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="core")
    bad_host = tmp_path / "bad_host_template"
    shutil.copytree(HOST_TEMPLATE, bad_host)
    (bad_host / "smoke_core.gd").write_text("extends SceneTree\nfunc _initialize():\n\t@@@ broken syntax\n", encoding="utf-8")

    res = run_isolated_smoke(
        archive_path=built.archive_path,
        host_template_dir=bad_host,
        redot_bin=DEFAULT_REDOT_BIN,
        work_dir=tmp_path / "work_bad_script",
    )
    assert res.status == "script_error"


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_effekseer_variant_headless_import_classification(tmp_path: Path) -> None:
    """Verify Effekseer variant is never misclassified as a GDScript error during headless import."""
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="effekseer")
    res = run_isolated_smoke(
        archive_path=built.archive_path,
        host_template_dir=HOST_TEMPLATE,
        redot_bin=DEFAULT_REDOT_BIN,
        work_dir=tmp_path / "work_eff",
    )
    assert res.status == "ok", res.errors
    assert res.report["effekseer_available"]
    assert res.report["teardown_clean"]


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_native_scenario(tmp_path):
    effects = REPO_ROOT / "project/samples/fx/effekseer/02_Tktk03"
    if not (SAMPLE_CHAR.is_dir() and (effects / "ToonHit.efkefc").is_file()):
        pytest.skip("External host fixture unavailable")
    template = tmp_path / "template"
    shutil.copytree(HOST_TEMPLATE, template)
    shutil.copytree(effects, template / "effects", ignore=shutil.ignore_patterns("*.fbx", "*.import"))
    with (template / "project.godot").open("a") as f:
        f.write('\n[editor_plugins]\nenabled=PackedStringArray("res://addons/effekseer/plugin.cfg")\n')
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="effekseer")
    res = run_isolated_smoke(
        archive_path=built.archive_path, host_template_dir=template, redot_bin=DEFAULT_REDOT_BIN,
        work_dir=tmp_path / "work", bundle_dir=SAMPLE_CHAR, weapon_dir=SAMPLE_WEAPON,
        motions_root=SAMPLE_MOTIONS, choreography_path=SAMPLE_CHOREO)
    assert res.status == "ok", res.errors
    assert res.report["missing_clip_rejected"]
    assert res.report["native_playing"] and res.report["seek_tick"] == 36
    assert res.report["native_finished"] and res.report["teardown_clean"]
    assert [h["tick"] for h in res.report["hit_frames"]] == [36, 54, 70]


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_battle_host(tmp_path: Path) -> None:
    import json

    if not SAMPLE_CHAR.is_dir() or not SAMPLE_WEAPON.is_dir():
        pytest.skip("Local character and weapon bundles required")
    from lumina_compiler.creature_compiler import compile_creature
    from tests.test_creature_forms import _build_floating_glb

    source = tmp_path / "floating.glb"
    _build_floating_glb(source)
    creature = tmp_path / "creature"
    compile_creature(str(source), str(creature), hip_height=0.8)
    host = tmp_path / "host_template"
    shutil.copytree(REPO_ROOT / "examples/battle_host", host)
    (host / "battle.json").write_text(json.dumps({
        "actors": [{"slot": "left_0", "bundle": str(SAMPLE_CHAR), "weapon": str(SAMPLE_WEAPON),
                    "idle": {"phase_ticks": 8, "after_action": True}},
                   {"slot": "right_0", "bundle": str(creature), "rig_kind": "generic", "scale": 1.2}],
        "motions_root": str(SAMPLE_MOTIONS), "choreography": str(SAMPLE_CHOREO),
    }))
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="core")
    res = run_isolated_smoke(archive_path=built.archive_path, host_template_dir=host,
                             redot_bin=DEFAULT_REDOT_BIN, work_dir=tmp_path / "work")
    assert res.status == "ok", (res.errors, res.run_log_path)
    assert res.report["hits"] == [[t, "left_0", "right_0"] for t in (36, 54, 70)] * 3
    assert len(set(res.report["nodes"])) == 1
    assert res.report["rigs"] == {"left_0": "humanoid", "right_0": "generic"}


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_ambient_host(tmp_path: Path) -> None:
    if not SAMPLE_CHAR.is_dir():
        pytest.skip("Compiled sample character required")
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="core")
    res = run_isolated_smoke(archive_path=built.archive_path,
                             host_template_dir=REPO_ROOT / "examples/ambient_host",
                             redot_bin=DEFAULT_REDOT_BIN, work_dir=tmp_path / "ambient",
                             bundle_dir=SAMPLE_CHAR)
    assert res.status == "ok", (res.errors, res.run_log_path)
    assert res.report["teardown_clean"] and not res.report["samples_dir_present"]
    scene = res.report["ambient"]
    assert scene["speech"] == ["oh", "right_0"]
    assert scene["restored"] == "forward"
    assert scene["lift"] > .1
    assert scene["failures"] == ["right_0"]
    assert scene["grip_error"] <= .035
    assert scene["contact_error"] < .001
    assert scene["recipe_ticks"] == 6


@pytest.mark.skipif(not DEFAULT_REDOT_BIN.is_file(), reason="Redot binary not installed on host")
def test_navigation_host(tmp_path: Path) -> None:
    import json

    paths = [SAMPLE_CHAR.parent / name for name in ("vroid_male", "vroid_female")]
    if not all(path.is_dir() for path in [*paths, SAMPLE_WEAPON, SAMPLE_MOTIONS]):
        pytest.skip("Compiled sample humanoids, sword and motions required")
    template = tmp_path / "navigation"
    shutil.copytree(REPO_ROOT / "examples/navigation_host", template)
    shutil.copy2(REPO_ROOT / "project/samples/status_ring.tscn", template)
    (template / "navigation.json").write_text(json.dumps({
        "paths": [str(path) for path in paths],
        "combo": str(SAMPLE_CHOREO),
        "opts": {"motions_root": str(SAMPLE_MOTIONS), "weapon_bundle_dir": str(SAMPLE_WEAPON)},
    }))
    built = build_sdk(out_dir=tmp_path / "dist", repo_root=REPO_ROOT, variant="core")
    result = run_isolated_smoke(archive_path=built.archive_path, host_template_dir=template,
                                redot_bin=DEFAULT_REDOT_BIN, work_dir=tmp_path / "work")
    assert result.status == "ok", (result.errors, result.run_log_path)
    assert result.report["phase"] == "cleanup"
    assert result.report["hits"] == [36, 54, 70]
    assert result.report["audio"] == [18, 34, 36, 50, 54, 58, 66, 70, 82]
    assert len(result.report["nodes"]) == 3 and len(set(result.report["nodes"])) == 1
