# SPDX-License-Identifier: MPL-2.0
"""Character focus camera mode: headless Redot check for the slow orbit around any of 8 actors."""
from __future__ import annotations

import json
import os
import subprocess

import pytest
from scripts.engine import REDOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)



def test_character_camera_headless_check():
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available for the character camera check")
    home = os.path.join(HERE, "..", ".work", "character_camera", "home")
    os.makedirs(home, exist_ok=True)
    env = dict(os.environ, HOME=home)
    proc = subprocess.run(
        [REDOT, "--headless", "--path", "project", "--script", "res://tests/character_camera_check.gd"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    out = proc.stdout + proc.stderr
    assert "SCRIPT ERROR" not in out, out
    line = next((l for l in proc.stdout.splitlines() if l.startswith("CHARACTER_CAMERA_CHECK_JSON:")), None)
    assert line is not None, out
    summary = json.loads(line[len("CHARACTER_CAMERA_CHECK_JSON:"):])
    assert summary["failed"] == 0, out
    assert proc.returncode == 0, out
