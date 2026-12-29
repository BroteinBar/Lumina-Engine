# SPDX-License-Identifier: MPL-2.0
"""Validation and expansion tests for sample elemental/boss and built-in FX presets."""
from __future__ import annotations

import glob
import os

import pytest
import yaml

from lumina_compiler.fx import (
    expand_choreography,
    load_library,
    load_preset_file,
    validate_preset,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_FX_DIR = os.path.join(ROOT, "project", "samples", "fx", "presets")
BUILTIN_FX_DIR = os.path.join(ROOT, "project", "addons", "lumina", "fx", "presets")

EXPECTED_ELEMENTAL_BOSS_PRESETS = [
    "fire_breath",
    "frost_nova",
    "shadow_pulse",
    "stone_crush",
    "arcane_orb",
]


@pytest.mark.parametrize(
    "preset_path",
    sorted(glob.glob(os.path.join(SAMPLE_FX_DIR, "*.fx.yaml")))
    + sorted(glob.glob(os.path.join(BUILTIN_FX_DIR, "*.fx.yaml"))),
)
def test_every_fx_preset_file_validates_cleanly(preset_path: str):
    data = yaml.safe_load(open(preset_path, encoding="utf-8"))
    assert validate_preset(data, os.path.basename(preset_path)) == []
    loaded = load_preset_file(preset_path)
    assert loaded["id"] == os.path.basename(preset_path).replace(".fx.yaml", "")


@pytest.mark.parametrize("preset_id", EXPECTED_ELEMENTAL_BOSS_PRESETS)
def test_elemental_and_boss_presets_expand_deterministically(preset_id: str):
    lib = load_library([BUILTIN_FX_DIR, SAMPLE_FX_DIR])
    assert preset_id in lib

    choreo = {
        "version": 1,
        "id": f"fx_smoke_{preset_id}",
        "duration_ticks": 120,
        "caster": "left_0",
        "target": "right_0",
        "tracks": {
            "vfx": [
                {
                    "t": 20,
                    "type": "fx",
                    "fx": preset_id,
                    "caster": "caster",
                    "target": "target",
                    "targets": ["right_0", "right_1"],
                    "overrides": {"scale": 1.25},
                }
            ]
        },
    }
    exp_a, errs_a = expand_choreography(choreo, lib)
    exp_b, errs_b = expand_choreography(choreo, lib)
    assert errs_a == []
    assert exp_a == exp_b
    # Every preset must emit at least one visual or projectile/sigil layer and an sfx event.
    visual_count = (
        len(exp_a["tracks"].get("vfx") or [])
        + len(exp_a["tracks"].get("projectiles") or [])
        + len(exp_a["tracks"].get("aoe_sigils") or [])
    )
    assert visual_count >= 2
    assert any(e.get("type") == "sfx_cue" for e in (exp_a["tracks"].get("events") or []))
    # Presets must not require Effekseer to play (core-safe built-in layers).
    for entry in exp_a["tracks"].get("vfx") or []:
        assert entry.get("type") != "effekseer"
