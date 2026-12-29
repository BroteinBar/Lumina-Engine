# SPDX-License-Identifier: MPL-2.0
"""Painted stage backdrop under elevated formation cameras: schema rule and headless Redot check."""
from __future__ import annotations

import json
import math
import os
import subprocess

import pytest

from lumina_compiler.schemas import load_yaml, validate_choreography
from scripts.engine import REDOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SAMPLES = os.path.join(ROOT, "project", "samples")
CHOREO = os.path.join(SAMPLES, "choreography")



def _choreography_with_formation(formation):
    data = load_yaml(os.path.join(CHOREO, "combo_3hit_1h.yaml"))
    data["formation"] = formation
    return data


def _backdrop_geometry(cam, frac):
    p = math.radians(cam["pitch_deg"])
    a = math.radians(cam["pitch_deg"] + (0.5 - frac) * cam["fov"])
    cam_y = cam["height"] - math.sin(p) * cam["distance"]
    return p, a, cam_y


def _horizon_y(cam, frac, distance):
    p, a, cam_y = _backdrop_geometry(cam, frac)
    return cam_y + (distance + math.cos(p) * cam["distance"]) * math.tan(a)


def _far_z(cam, frac):
    p, a, cam_y = _backdrop_geometry(cam, frac)
    return cam_y / math.tan(-a) - math.cos(p) * cam["distance"]


def test_backdrop_placement_math_for_diamond_and_boss():
    diamond = {"pitch_deg": -19.0, "distance": 10.9, "height": 1.0, "fov": 23.0}
    boss = {"pitch_deg": -16.0, "distance": 10.8, "height": 1.05, "fov": 23.0}
    assert _far_z(diamond, 0.24) == pytest.approx(9.365070910403592, abs=1e-9)
    assert _horizon_y(diamond, 0.24, 95.0) == pytest.approx(-19.80186920373118, abs=1e-9)
    assert _horizon_y(diamond, 0.24, 30.0) == pytest.approx(-4.771536231821285, abs=1e-9)
    assert _far_z(boss, 0.24) == pytest.approx(12.409440539498886, abs=1e-9)
    assert _horizon_y(boss, 0.24, 95.0) == pytest.approx(-14.592671704739994, abs=1e-9)
    assert _horizon_y(boss, 0.24, 30.0) == pytest.approx(-3.108021800391901, abs=1e-9)


@pytest.mark.parametrize("frac", [0.24, 0.5, 0.01])
def test_formation_backdrop_accepts_valid_horizon_frame_frac(frac):
    data = _choreography_with_formation({"backdrop": {"horizon_frame_frac": frac}})
    assert validate_choreography(data, "backdrop") == []


@pytest.mark.parametrize("backdrop, message", [
    (0.24, "backdrop must be a mapping"),
    ([], "backdrop must be a mapping"),
    ({}, "horizon_frame_frac"),
    ({"horizon_frame_frac": 0.0}, "horizon_frame_frac"),
    ({"horizon_frame_frac": -0.1}, "horizon_frame_frac"),
    ({"horizon_frame_frac": 0.51}, "horizon_frame_frac"),
    ({"horizon_frame_frac": "0.24"}, "horizon_frame_frac"),
    ({"horizon_frame_frac": True}, "horizon_frame_frac"),
    ({"horizon_frame_frac": 0.24, "extra": 1}, "unknown keys"),
])
def test_formation_backdrop_rejects_invalid_shapes(backdrop, message):
    data = _choreography_with_formation({"backdrop": backdrop})
    errs = validate_choreography(data, "backdrop")
    assert errs and any(message in e for e in errs), errs


def test_formation_mapping_without_backdrop_still_validates():
    data = _choreography_with_formation({"slots": {"left_0": {"x": 0.0, "z": 0.0}}})
    assert validate_choreography(data, "formation") == []


def test_backdrop_headless_check():
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available for the backdrop check")
    home = os.path.join(HERE, "..", ".work", "stage_backdrop", "home")
    os.makedirs(home, exist_ok=True)
    env = dict(os.environ, HOME=home)
    proc = subprocess.run(
        [REDOT, "--headless", "--path", "project", "--script", "res://tests/backdrop_check.gd"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    out = proc.stdout + proc.stderr
    assert "SCRIPT ERROR" not in out, out
    line = next((l for l in proc.stdout.splitlines() if l.startswith("BACKDROP_CHECK_JSON:")), None)
    assert line is not None, out
    summary = json.loads(line[len("BACKDROP_CHECK_JSON:"):])
    assert summary["failed"] == 0, out
    assert proc.returncode == 0, out
