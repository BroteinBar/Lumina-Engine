# SPDX-License-Identifier: MPL-2.0
"""A maul rests on the floor from the first tick, not only after its owner's first skill: headless Redot check."""
import os
import subprocess

import pytest
from scripts.engine import REDOT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_an_idles_hold_counts_before_the_first_skill(tmp_path):
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available")
    p = subprocess.run([REDOT, "--headless", "--audio-driver", "Dummy", "--path", "project", "--script", "res://tests/first_hold_check.gd"], cwd=ROOT,
                       env=dict(os.environ, HOME=str(tmp_path)), capture_output=True, text=True, timeout=240)
    out = p.stdout + p.stderr
    assert "SCRIPT ERROR" not in out and "HOLD ok=true" in out, out
