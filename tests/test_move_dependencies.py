# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/qa/move_dependencies.py using synthetic bundles and sample choreographies."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "qa"))

from move_dependencies import audit_move_dependencies, main  # noqa: E402

SAMPLE_VROID_MALE = REPO_ROOT / "project" / "samples" / "compiled" / "characters" / "vroid_male"
SAMPLE_MOVE_CLEAVE = REPO_ROOT / "project" / "samples" / "choreography" / "move_cleave_4v4.yaml"
SAMPLE_MOVE_WHIP = REPO_ROOT / "project" / "samples" / "choreography" / "move_whip_4v4.yaml"


def _make_move_bundle(
    base: Path,
    name: str,
    moves: dict[tuple[str, str], tuple[int, float, float]],
    rig_style: str = "light_quick",
) -> Path:
    bdir = base / name
    mdir = bdir / "moves"
    mdir.mkdir(parents=True, exist_ok=True)
    (bdir / "lumina_rig.json").write_text(
        json.dumps({"schema_version": 1, "character_id": name, "model_file": "model.glb", "style": rig_style}),
        encoding="utf-8",
    )
    for (mid, style), (frames, fps, contact) in moves.items():
        clip = {
            "schema_version": 1,
            "id": f"{mid}__{style}",
            "fps": fps,
            "frame_count": frames,
            "markers": {"windup": 0.0, "strike": 0.3, "contact": contact, "recovery": 0.7},
            "bones": {"hips": [[0.0, 0.0, 0.0, 1.0]] * frames},
            "root": [[0.0, 0.0, 0.0]] * frames,
        }
        (mdir / f"{mid}__{style}.lumina_motion.json").write_text(json.dumps(clip), encoding="utf-8")
    return bdir


def _write_choreo(path: Path, moves: list[dict], duration_ticks: int = 100) -> Path:
    doc = {
        "version": 1,
        "id": path.stem,
        "duration_ticks": duration_ticks,
        "default_pose_fps": 24,
        "caster": "left_1",
        "target": "right_0",
        "tracks": {"moves": moves},
    }
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def test_per_slot_style_resolution_and_clean_pass(tmp_path: Path) -> None:
    b_light = _make_move_bundle(tmp_path, "char_a", {("slash", "light_quick"): (25, 60.0, 0.5)}, rig_style="light_quick")
    b_heavy = _make_move_bundle(tmp_path, "char_b", {("cleave", "heavy_deliberate"): (41, 60.0, 0.5)}, rig_style="heavy_deliberate")
    c = _write_choreo(
        tmp_path / "clean.yaml",
        [
            {"t": 10, "actor": "caster", "move": "slash"},
            {"t": 40, "actor": "right_0", "move": "cleave"},
        ],
        duration_ticks=100,
    )
    rep = audit_move_dependencies(
        [c],
        slot_bundles={"left_1": b_light, "right_0": b_heavy},
    )
    assert rep["ok"] is True
    rm = rep["choreographies"][0]["resolved_moves"]
    assert len(rm) == 2
    assert rm[0]["style"] == "light_quick" and rm[0]["duration_ticks"] == 24
    assert rm[1]["style"] == "heavy_deliberate" and rm[1]["duration_ticks"] == 40


def test_detects_missing_overlap_overflow_and_negative_start(tmp_path: Path) -> None:
    b = _make_move_bundle(
        tmp_path,
        "char_a",
        {
            ("slash", "light_quick"): (31, 60.0, 0.5),
            ("cleave", "heavy_deliberate"): (41, 60.0, 0.5),
        },
    )
    c = _write_choreo(
        tmp_path / "problems.yaml",
        [
            {"t": 5, "actor": "caster", "move": "slash", "align": "contact"},
            {"t": 10, "actor": "caster", "move": "slash"},
            {"t": 70, "actor": "caster", "move": "cleave", "style": "heavy_deliberate"},
            {"t": 50, "actor": "right_0", "move": "missing_move"},
        ],
        duration_ticks=100,
    )
    out = tmp_path / "out.json"
    rc = main([str(c), "--default-bundle", str(b), "--out", str(out)])
    assert rc == 1
    ch = json.loads(out.read_text(encoding="utf-8"))["choreographies"][0]
    assert ch["ok"] is False
    assert len(ch["negative_starts"]) == 1 and ch["negative_starts"][0]["start_tick"] == -10
    assert len(ch["overlaps"]) == 1 and ch["overlaps"][0]["overlap_ticks"] == 10
    assert len(ch["duration_overflows"]) == 1 and ch["duration_overflows"][0]["overflow_ticks"] == 10
    assert len(ch["missing_moves"]) == 1 and ch["missing_moves"][0]["move"] == "missing_move"


def test_multistage_after_chaining_and_camera_cues_valid_and_invalid(tmp_path: Path) -> None:
    b = _make_move_bundle(
        tmp_path,
        "char_a",
        {
            ("slash", "light_quick"): (21, 60.0, 0.5),   # 20 ticks
            ("thrust", "light_quick"): (31, 60.0, 0.5),  # 30 ticks
        },
    )
    # Valid chained sequence with camera_cues
    c_ok = _write_choreo(
        tmp_path / "chained_ok.yaml",
        [
            {
                "stage_id": "s1",
                "t": 10,
                "actor": "caster",
                "move": "slash",
                "to": 0.8,  # 16 ticks -> [10..26), contact at 20
                "hits": [{"at": "contact", "id": "h1", "target": "target"}],
                "camera_cues": [
                    {"at": "contact", "offset_ticks": -4, "space": "viewpoint", "eye_slot": "caster", "eye": [-1, 1.5, 2], "aim_slot": "target", "aim": [0, 1.1, 0]},
                ],
            },
            {
                "stage_id": "s2",
                "after": "s1",
                "anchor_marker": "end",
                "gap_ticks": 2,  # starts at 28 -> [28..58)
                "actor": "caster",
                "move": "thrust",
                "hits": [{"at": "contact", "id": "h2", "target": "target"}],
                "camera_cues": [
                    {"at": "contact", "space": "viewpoint", "eye": [0, 2, 5], "aim": [0, 1, 0]},
                ],
            },
        ],
        duration_ticks=80,
    )
    rep_ok = audit_move_dependencies([c_ok], default_bundle=b)
    assert rep_ok["ok"] is True
    rm = rep_ok["choreographies"][0]["resolved_moves"]
    assert rm[0]["start_tick"] == 10 and rm[0]["end_tick"] == 26
    assert rm[1]["start_tick"] == 28 and rm[1]["end_tick"] == 58
    assert rm[0]["resolved_camera_cues"][0]["tick"] == 16
    assert rm[1]["resolved_camera_cues"][0]["tick"] == 43

    # Invalid: out-of-order after, missing anchor_marker, degenerate viewpoint camera_cue, bad eye_slot
    c_bad = _write_choreo(
        tmp_path / "chained_bad.yaml",
        [
            {
                "stage_id": "s1",
                "t": 10,
                "actor": "caster",
                "move": "slash",
                "camera_cues": [
                    {"at": "contact", "space": "viewpoint", "eye": [1, 1, 1], "aim": [1, 1, 1]},  # degenerate
                    {"at": "contact", "space": "viewpoint", "eye_slot": "bad_slot", "eye": [0, 1, 2], "aim": [0, 1, 0]},
                    {"at": "no_such_marker", "space": "neutral_25d"},
                ],
            },
            {"after": "future_stage", "actor": "caster", "move": "thrust"},
            {"after": "s1", "anchor_marker": "missing_anchor", "actor": "caster", "move": "thrust"},
        ],
        duration_ticks=80,
    )
    rep_bad = audit_move_dependencies([c_bad], default_bundle=b)
    assert rep_bad["ok"] is False
    ch = rep_bad["choreographies"][0]
    assert len(ch["ordering_errors"]) == 1
    assert len(ch["missing_markers"]) == 2
    assert len(ch["camera_cue_errors"]) == 2


def test_rejects_path_escape_move_id(tmp_path: Path) -> None:
    b = _make_move_bundle(tmp_path, "char_a", {})
    c = _write_choreo(tmp_path / "esc.yaml", [{"t": 0, "actor": "caster", "move": "../secret"}])
    rep = audit_move_dependencies([c], default_bundle=b, default_style="light_quick")
    assert rep["ok"] is False
    assert len(rep["choreographies"][0]["unsafe_refs"]) == 1


@pytest.mark.skipif(
    not (SAMPLE_VROID_MALE.is_dir() and SAMPLE_MOVE_CLEAVE.is_file() and SAMPLE_MOVE_WHIP.is_file()),
    reason="compiled sample character or move choreographies not present",
)
def test_real_sample_move_choreographies_both_styles() -> None:
    for style in ("light_quick", "heavy_deliberate"):
        rep = audit_move_dependencies(
            [SAMPLE_MOVE_CLEAVE, SAMPLE_MOVE_WHIP],
            slot_bundles={"left_1": SAMPLE_VROID_MALE},
            slot_styles={"left_1": style},
        )
        assert rep["ok"] is True, f"Sample move check failed for style={style}: {rep}"
