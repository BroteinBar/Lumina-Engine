# SPDX-License-Identifier: MPL-2.0
"""A strike the game stops while it runs: what lands, what does not, and the answer."""
import os
import subprocess

import pytest
from scripts.engine import REDOT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.skipif(not REDOT, reason="Redot binary not available")
def test_the_host_can_stop_a_strike_before_it_lands(tmp_path):
    p = subprocess.run([REDOT, "--headless", "--audio-driver", "Dummy", "--path", "project", "--script", "res://tests/interrupt_check.gd"], cwd=ROOT,
                       env=dict(os.environ, HOME=str(tmp_path)), capture_output=True, text=True, timeout=240)
    out = p.stdout + p.stderr
    assert "SCRIPT ERROR" not in out and "INTERRUPT_CHECK failed: 0" in out and p.returncode == 0, out
