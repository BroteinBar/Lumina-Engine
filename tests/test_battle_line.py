# SPDX-License-Identifier: MPL-2.0
"""A skill written for the front pair plays the same from all eight places: headless Redot check."""
import os
import subprocess

import pytest
from scripts.engine import REDOT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_a_skill_plays_the_same_from_every_place():
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available")
    home = os.path.join(ROOT, ".work", "battle_line", "home")
    os.makedirs(home, exist_ok=True)
    p = subprocess.run([REDOT, "--headless", "--path", "project", "--script", "res://tests/battle_line_check.gd"], cwd=ROOT,
                       env=dict(os.environ, HOME=home), capture_output=True, text=True, timeout=240)
    out = p.stdout + p.stderr
    assert "SCRIPT ERROR" not in out and "BATTLE_LINE_CHECK failed: 0" in out and p.returncode == 0, out
