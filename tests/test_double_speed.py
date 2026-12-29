# SPDX-License-Identifier: MPL-2.0
"""Double speed shows the same fight although bystanders sit out the tick nobody sees: headless Redot check."""
import os
import subprocess

import pytest
from scripts.engine import REDOT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_double_speed_shows_the_same_fight():
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available")
    home = os.path.join(ROOT, ".work", "double_speed", "home")
    os.makedirs(home, exist_ok=True)
    p = subprocess.run([REDOT, "--headless", "--path", "project", "--script", "res://tests/double_speed_check.gd"], cwd=ROOT,
                       env=dict(os.environ, HOME=home), capture_output=True, text=True, timeout=240)
    out = p.stdout + p.stderr
    assert "SCRIPT ERROR" not in out and "DOUBLE_SPEED_CHECK failed: 0" in out and p.returncode == 0, out
