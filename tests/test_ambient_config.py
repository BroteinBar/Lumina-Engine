# SPDX-License-Identifier: MPL-2.0
"""Portable pytest regression tests for scripts.qa.authoring.check('ambient', path).

Uses temporary local fixtures (tmp_path) only; zero project-specific paths.
Run after implementing ambient authoring validation:

    PYTHONPATH=compiler:. .venv/bin/python -m pytest -q \
        tests/test_ambient_config.py
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.qa import authoring

VALID_ACTIONS = (
    "look_left",
    "look_right",
    "shift_weight",
    "adjust_grip",
    "stretch",
    "nod",
)


def _write_json(tmp_path: Path, name: str, payload: object) -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(payload), encoding="utf-8")
    return p


# --------------------------------------------------------------------------- 1. Positive & Boundary Cases

def test_minimal_valid_ambient_config(tmp_path: Path) -> None:
    p = _write_json(tmp_path, "min.json", {
        "actors": {"left_0": ["nod"]},
    })
    assert authoring.check("ambient", p) == {"ok": True}


def test_full_valid_ambient_config_all_actions_and_arbitrary_actor_names(tmp_path: Path) -> None:
    p = _write_json(tmp_path, "full.json", {
        "seed": 42,
        "first_ticks": [60, 180],
        "gap_ticks": [120, 300],
        "rest_ticks": [30, 90],
        "max_active": 4,
        "actors": {
            "left_0": list(VALID_ACTIONS),
            "boss-alpha_99": ["look_left", "nod"],
            "unit.center": ["stretch", "shift_weight", "adjust_grip"],
        },
    })
    assert authoring.check("ambient", p) == {"ok": True}


def test_boundary_values_accepted(tmp_path: Path) -> None:
    # Lower bounds: seed=0, ranges=[1,1], max_active=1, 1 action
    p_low = _write_json(tmp_path, "low.json", {
        "seed": 0,
        "first_ticks": [1, 1],
        "gap_ticks": [1, 1],
        "rest_ticks": [1, 1],
        "max_active": 1,
        "actors": {"a": ["look_left"]},
    })
    assert authoring.check("ambient", p_low) == {"ok": True}

    # Upper bounds: seed=2147483647, ranges=[36000,36000], max_active=32, 32 actions per actor
    p_high = _write_json(tmp_path, "high.json", {
        "seed": 2147483647,
        "first_ticks": [1, 36000],
        "gap_ticks": [36000, 36000],
        "rest_ticks": [100, 36000],
        "max_active": 32,
        "actors": {"actor_max": [VALID_ACTIONS[i % len(VALID_ACTIONS)] for i in range(32)]},
    })
    assert authoring.check("ambient", p_high) == {"ok": True}


# --------------------------------------------------------------------------- 2. Negative & Validation Cases

@pytest.mark.parametrize(
    ("case_id", "payload"),
    [
        # Missing or invalid actors container
        ("missing_actors", {"seed": 1}),
        ("actors_not_dict_list", {"actors": ["nod"]}),
        ("actors_not_dict_null", {"actors": None}),
        ("actor_empty_name", {"actors": {"": ["nod"]}}),
        ("actor_empty_actions", {"actors": {"left_0": []}}),
        ("actor_actions_not_list", {"actors": {"left_0": "nod"}}),
        ("actor_too_many_actions_33", {"actors": {"left_0": ["nod"] * 33}}),
        ("actor_unknown_action", {"actors": {"left_0": ["jump"]}}),
        ("actor_non_string_action_int", {"actors": {"left_0": [1]}}),
        ("actor_non_string_action_bool", {"actors": {"left_0": [True]}}),
        ("actor_non_string_action_null", {"actors": {"left_0": [None]}}),
        # Seed bounds & types (including booleans)
        ("seed_negative", {"seed": -1, "actors": {"a": ["nod"]}}),
        ("seed_above_max", {"seed": 2147483648, "actors": {"a": ["nod"]}}),
        ("seed_bool_true", {"seed": True, "actors": {"a": ["nod"]}}),
        ("seed_bool_false", {"seed": False, "actors": {"a": ["nod"]}}),
        ("seed_float_frac", {"seed": 1.5, "actors": {"a": ["nod"]}}),
        ("seed_string", {"seed": "42", "actors": {"a": ["nod"]}}),
        ("seed_null", {"seed": None, "actors": {"a": ["nod"]}}),
        # Range fields: first_ticks, gap_ticks, rest_ticks
        ("first_ticks_zero", {"first_ticks": [0, 10], "actors": {"a": ["nod"]}}),
        ("gap_ticks_negative", {"gap_ticks": [-5, 10], "actors": {"a": ["nod"]}}),
        ("rest_ticks_above_max", {"rest_ticks": [1, 36001], "actors": {"a": ["nod"]}}),
        ("first_ticks_min_gt_max", {"first_ticks": [20, 10], "actors": {"a": ["nod"]}}),
        ("gap_ticks_len_1", {"gap_ticks": [10], "actors": {"a": ["nod"]}}),
        ("rest_ticks_len_3", {"rest_ticks": [1, 2, 3], "actors": {"a": ["nod"]}}),
        ("first_ticks_not_list", {"first_ticks": 10, "actors": {"a": ["nod"]}}),
        ("first_ticks_bool_min", {"first_ticks": [True, 10], "actors": {"a": ["nod"]}}),
        ("gap_ticks_bool_max", {"gap_ticks": [1, False], "actors": {"a": ["nod"]}}),
        ("rest_ticks_float_frac", {"rest_ticks": [1.5, 10], "actors": {"a": ["nod"]}}),
        ("gap_ticks_string_elem", {"gap_ticks": ["1", 10], "actors": {"a": ["nod"]}}),
        # max_active bounds & types (including booleans)
        ("max_active_zero", {"max_active": 0, "actors": {"a": ["nod"]}}),
        ("max_active_negative", {"max_active": -1, "actors": {"a": ["nod"]}}),
        ("max_active_33", {"max_active": 33, "actors": {"a": ["nod"]}}),
        ("max_active_bool_true", {"max_active": True, "actors": {"a": ["nod"]}}),
        ("max_active_bool_false", {"max_active": False, "actors": {"a": ["nod"]}}),
        ("max_active_float_frac", {"max_active": 2.5, "actors": {"a": ["nod"]}}),
        ("max_active_string", {"max_active": "2", "actors": {"a": ["nod"]}}),
        # Unknown top-level fields
        ("unknown_top_field", {"unknown_key": 1, "actors": {"a": ["nod"]}}),
        ("typo_seeds", {"seeds": 1, "actors": {"a": ["nod"]}}),
        ("typo_max_actors", {"max_actors": 2, "actors": {"a": ["nod"]}}),
    ],
)
def test_invalid_ambient_configs_raise_value_error(case_id: str, payload: dict, tmp_path: Path) -> None:
    p = _write_json(tmp_path, f"{case_id}.json", payload)
    with pytest.raises(ValueError):
        authoring.check("ambient", p)


# --------------------------------------------------------------------------- 3. Malformed Inputs

@pytest.mark.parametrize(
    ("case_id", "raw_text"),
    [
        ("empty_file", ""),
        ("scalar_root", '"just_a_string"\n'),
        ("list_root", '["left_0"]\n'),
        ("null_root", "null\n"),
    ],
)
def test_malformed_ambient_inputs_raise_value_error(case_id: str, raw_text: str, tmp_path: Path) -> None:
    p = tmp_path / f"{case_id}.json"
    p.write_text(raw_text, encoding="utf-8")
    with pytest.raises(ValueError):
        authoring.check("ambient", p)


def test_missing_ambient_file_raises(tmp_path: Path) -> None:
    with pytest.raises((OSError, ValueError)):
        authoring.check("ambient", tmp_path / "does_not_exist.json")


# --------------------------------------------------------------------------- 4. Weighted / Cooldown Action Objects & Terms

def test_mixed_string_and_object_actor_pools_accepted(tmp_path: Path) -> None:
    p = _write_json(tmp_path, "mixed_pool.json", {
        "seed": 7,
        "actors": {
            "left_0": [
                "look_left",
                {"action": "nod", "weight": 3, "cooldown_ticks": 420},
                {"action": "stretch"},
                {"action": "shift_weight", "weight": 1},
                {"action": "adjust_grip", "cooldown_ticks": 0},
                {"action": "look_right", "weight": 1000, "cooldown_ticks": 36000},
                {"action": "raise_hand", "weight": 2.0, "cooldown_ticks": 120.0},
            ],
            "right_0": [
                {"action": VALID_ACTIONS[i % len(VALID_ACTIONS)], "weight": 1 + (i % 5)}
                if i % 2 == 0 else VALID_ACTIONS[i % len(VALID_ACTIONS)]
                for i in range(32)
            ],
        },
    })
    assert authoring.check("ambient", p) == {"ok": True}


@pytest.mark.parametrize(
    ("case_id", "entry"),
    [
        ("empty_object", {}),
        ("missing_action", {"weight": 3, "cooldown_ticks": 100}),
        ("unknown_action", {"action": "jump"}),
        ("non_string_action_int", {"action": 1}),
        ("non_string_action_bool", {"action": True}),
        ("non_string_action_none", {"action": None}),
        ("weight_zero", {"action": "nod", "weight": 0}),
        ("weight_negative", {"action": "nod", "weight": -2}),
        ("weight_above_max", {"action": "nod", "weight": 1001}),
        ("weight_bool_true", {"action": "nod", "weight": True}),
        ("weight_bool_false", {"action": "nod", "weight": False}),
        ("weight_float_frac", {"action": "nod", "weight": 1.5}),
        ("weight_string", {"action": "nod", "weight": "3"}),
        ("weight_none", {"action": "nod", "weight": None}),
        ("cooldown_negative", {"action": "nod", "cooldown_ticks": -1}),
        ("cooldown_above_max", {"action": "nod", "cooldown_ticks": 36001}),
        ("cooldown_bool_true", {"action": "nod", "cooldown_ticks": True}),
        ("cooldown_bool_false", {"action": "nod", "cooldown_ticks": False}),
        ("cooldown_float_frac", {"action": "nod", "cooldown_ticks": 0.5}),
        ("cooldown_string", {"action": "nod", "cooldown_ticks": "420"}),
        ("cooldown_none", {"action": "nod", "cooldown_ticks": None}),
        ("unknown_field", {"action": "nod", "weight": 2, "extra": 1}),
        ("typo_cooldown", {"action": "nod", "cooldown": 420}),
    ],
)
def test_invalid_action_objects_rejected(case_id: str, entry: dict, tmp_path: Path) -> None:
    p = _write_json(tmp_path, f"bad_obj_{case_id}.json", {
        "actors": {"left_0": ["look_left", entry]},
    })
    with pytest.raises(ValueError):
        authoring.check("ambient", p)


def test_mixed_pool_exceeding_32_entries_rejected(tmp_path: Path) -> None:
    pool = [{"action": "nod", "weight": 2}] * 33
    p = _write_json(tmp_path, "too_many_mixed.json", {"actors": {"left_0": pool}})
    with pytest.raises(ValueError):
        authoring.check("ambient", p)


def test_ambient_terms_expose_action_entry_schema() -> None:
    amb = authoring.terms()["ambient"]
    entry = amb["action_entry"]
    assert entry["weight"] == [1, 1000]
    assert entry["cooldown_ticks"] == [0, 36000]
    assert entry["defaults"] == {"weight": 1, "cooldown_ticks": 0}
    assert "action" in entry
    assert "weight" in amb["actors"] and "cooldown_ticks" in amb["actors"]
