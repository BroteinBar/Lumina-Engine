# SPDX-License-Identifier: MPL-2.0
"""Validation tests for explicit camera space 'viewpoint' in lumina_compiler.schemas."""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "compiler"))

from lumina_compiler.schemas import CAMERA_SPACES, validate_choreography  # noqa: E402


def _choreo(camera_entries: list[dict]) -> dict:
    return {
        "version": 1,
        "id": "viewpoint_test",
        "duration_ticks": 60,
        "default_pose_fps": 15,
        "caster": "left_0",
        "target": "right_0",
        "tracks": {"camera": camera_entries},
    }


def test_viewpoint_world_and_slot_anchored_valid() -> None:
    assert "viewpoint" in CAMERA_SPACES
    errs = validate_choreography(
        _choreo([
            {"t": 0, "space": "neutral_25d", "distance": 8.0, "height": 1.1},
            {"t": 10, "space": "viewpoint", "eye": [0.0, 2.0, 5.0], "aim": [0.0, 1.0, 0.0], "blend_ticks": 8, "ease": "ease_in_out"},
            {"t": 24, "space": "viewpoint", "eye_slot": "caster", "eye": [-1.2, 1.6, 2.0], "aim_slot": "target", "aim": [0.0, 1.2, 0.0], "cut": True},
            {"t": 40, "space": "viewpoint", "eye_slot": "left_0", "eye": [0.0, 1.5, 1.5], "aim_slot": "right_0", "aim": [0.0, 1.5, 1.5]},
            {"t": 50, "space": "world", "pos": [0.0, 1.5, 7.0], "look_at": [0.0, 1.0, 0.0]},
        ])
    )
    assert errs == []


def test_viewpoint_rejects_missing_eye_or_aim() -> None:
    errs = validate_choreography(
        _choreo([
            {"t": 0, "space": "viewpoint", "eye": [0.0, 2.0, 5.0]},
            {"t": 10, "space": "viewpoint", "aim": [0.0, 1.0, 0.0]},
        ])
    )
    assert any("requires 'aim'" in e for e in errs)
    assert any("requires 'eye'" in e for e in errs)


def test_viewpoint_rejects_degenerate_and_nonfinite_vectors() -> None:
    errs_same_world = validate_choreography(
        _choreo([{"t": 0, "space": "viewpoint", "eye": [1.0, 2.0, 3.0], "aim": [1.0, 2.0, 3.0]}])
    )
    assert any("degenerate viewpoint" in e for e in errs_same_world)

    errs_same_slot = validate_choreography(
        _choreo([{"t": 0, "space": "viewpoint", "eye_slot": "caster", "eye": [0.0, 1.0, 0.0], "aim_slot": "caster", "aim": [0.0, 1.0, 0.0]}])
    )
    assert any("degenerate viewpoint" in e for e in errs_same_slot)

    # Identical offsets on DIFFERENT slots are NOT statically degenerate
    errs_diff_slot = validate_choreography(
        _choreo([{"t": 0, "space": "viewpoint", "eye_slot": "caster", "eye": [0.0, 1.0, 0.0], "aim_slot": "target", "aim": [0.0, 1.0, 0.0]}])
    )
    assert errs_diff_slot == []

    errs_nan = validate_choreography(
        _choreo([{"t": 0, "space": "viewpoint", "eye": [float("nan"), 1.0, 2.0], "aim": [0.0, 1.0, 0.0]}])
    )
    assert any("eye must be finite" in e for e in errs_nan)

    errs_inf = validate_choreography(
        _choreo([{"t": 0, "space": "viewpoint", "eye": [0.0, 1.0, 2.0], "aim": [0.0, float("inf"), 0.0]}])
    )
    assert any("aim must be finite" in e for e in errs_inf)


def test_viewpoint_rejects_invalid_slot_names_and_bad_cut() -> None:
    errs = validate_choreography(
        _choreo([
            {"t": 0, "space": "viewpoint", "eye_slot": "bad_slot", "eye": [0, 1, 2], "aim_slot": "also_bad", "aim": [0, 1, 0], "cut": "yes"},
        ])
    )
    assert any("eye_slot" in e for e in errs)
    assert any("aim_slot" in e for e in errs)
    assert any("cut must be a boolean" in e for e in errs)


def test_existing_camera_spaces_preserved() -> None:
    errs = validate_choreography(
        _choreo([
            {"t": 0, "space": "neutral_25d", "distance": 8.0, "height": 1.1, "pitch_deg": -7},
            {"t": 10, "space": "midpoint", "orbit": {"yaw_deg": 20, "pitch_deg": 5, "distance": 6, "height": 1.1}},
            {"t": 20, "space": "caster_relative", "pos": [1.0, 1.4, 3.0], "look_at": [0.0, 1.2, 0.0]},
            {"t": 30, "space": "world", "pos": [0.0, 2.0, 6.0], "look_at": [0.0, 1.0, 0.0]},
        ])
    )
    assert errs == []
