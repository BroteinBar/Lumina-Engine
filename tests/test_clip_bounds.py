# SPDX-License-Identifier: MPL-2.0
"""Clip boundary diagnostics."""
from pathlib import Path
from lumina_compiler import schemas

REPO_ROOT = Path(__file__).resolve().parents[1]


def _choreo(clips: list[dict], dur: int = 100) -> dict:
    return {
        "version": 1,
        "id": "clip_bounds_test",
        "duration_ticks": dur,
        "default_pose_fps": 15,
        "caster": "left_0",
        "target": "right_0",
        "tracks": {"clips": clips},
    }


def test_exact_end_allowed_and_one_tick_over_flagged_opt_in() -> None:
    exact = _choreo([{"t": 88, "actor": "caster", "clip": "sword_ready", "duration": 12}], dur=100)
    assert schemas.validate_choreography(exact, strict_clip_bounds=True) == []

    over1 = _choreo([{"t": 88, "actor": "caster", "clip": "sword_ready", "duration": 13}], dur=100)
    # Non-strict (default) preserves backward compatibility
    assert schemas.validate_choreography(over1, strict_clip_bounds=False) == []
    # Opt-in strict catches 1 tick over
    errs = schemas.validate_choreography(over1, strict_clip_bounds=True)
    assert any("exceeds duration_ticks (100) by 1" in e for e in errs)


def test_negative_start_and_intentional_vs_inverted_trim() -> None:
    good_trim = _choreo([{"t": 10, "actor": "caster", "clip": "slash", "duration": 20, "from": 0.15, "to": 0.85}])
    assert schemas.validate_choreography(good_trim, strict_clip_bounds=True) == []

    bad_trim = _choreo([{"t": 10, "actor": "caster", "clip": "slash", "duration": 20, "from": 0.8, "to": 0.8}])
    assert any("invalid trim range" in e for e in schemas.check_clip_overflows(bad_trim))

    neg = _choreo([{"t": -2, "actor": "caster", "clip": "slash", "duration": 20}])
    assert any("negative start tick" in e for e in schemas.check_clip_overflows(neg))


def test_all_existing_samples_pass_strict_clip_bounds() -> None:
    for p in sorted((REPO_ROOT / "project" / "samples" / "choreography").glob("*.yaml")):
        d = schemas.load_yaml(str(p))
        errs = schemas.validate_choreography(d, name=p.name, path=str(p), strict_clip_bounds=True)
        assert errs == [], f"{p.name} failed strict_clip_bounds: {errs}"


def test_marker_combo():
    path = REPO_ROOT/"project/samples/choreography/marker_combo_4v4.yaml"
    d = schemas.load_choreography(str(path))
    moves = d["tracks"]["moves"]
    assert not schemas.validate_choreography(d)
    for change in ({"after":"missing"}, {"stage_id":"slash"}, {"t":42},
                   {"camera_cues":[{"space":"viewpoint","eye":[0,0,1]}]},
                   {"from":"invalid"}, {"to":0}, {"hits":"invalid"}):
        saved = moves[1]
        moves[1] = dict(saved,**change)
        assert schemas.validate_choreography(d)
        moves[1] = saved


def test_combo_contact_and_camera_controls():
    path = REPO_ROOT/"project/samples/choreography/marker_combo_4v4.yaml"
    d = schemas.load_choreography(str(path))
    finisher = d["tracks"]["moves"][-1]
    for key, value in [("jump_pose", True), ("jump_pose", -0.1), ("jump_pose", 1.1),
                       ("jump_pose", float("nan")), ("jump_height", True), ("jump_height", -0.2),
                       ("jump_height", float("nan")), ("aim_blade", "missing"),
                       ("aim_blade", 5), ("camera_cues", [{"frame_blade": 1}]), ("camera_cues", [{"isolate_duel": 1}]), ("camera_cues", [{"clear_foreground": 1}])]:
        original = finisher[key]
        finisher[key] = value
        assert schemas.validate_choreography(d), key
        finisher[key] = original
    assert not schemas.validate_choreography(d)
    d["return"]["reset_root"] = "no"
    assert schemas.validate_choreography(d)
