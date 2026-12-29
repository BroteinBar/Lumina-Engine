# SPDX-License-Identifier: MPL-2.0
"""Which hit a target dies of: headless Redot check, and what a pack tells the game about a skill's hits."""
import os
import subprocess

import pytest
from scripts.engine import REDOT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_death_takes_the_place_of_the_last_hits_knockback():
    if not os.path.isfile(REDOT):
        pytest.skip("Redot binary not available")
    home = os.path.join(ROOT, ".work", "fatal_hit", "home")
    os.makedirs(home, exist_ok=True)
    p = subprocess.run([REDOT, "--headless", "--path", "project", "--script", "res://tests/fatal_hit_check.gd"], cwd=ROOT,
                       env=dict(os.environ, HOME=home), capture_output=True, text=True, timeout=240)
    out = p.stdout + p.stderr
    assert "SCRIPT ERROR" not in out and "FATAL_HIT_CHECK failed: 0" in out and p.returncode == 0, out


def test_a_pack_lists_the_hits_and_which_one_is_fatal():
    from lumina_compiler.hero_pack import hits
    hit = lambda t, **k: {"t": t, "type": "hit_frame", "id": "h%d" % t, "source": "caster", "target": "target", "hit_index": 1, **k}
    found = hits({"tracks": {"events": [hit(40, target_reaction="knockdown", knockback=0.8, share=0.5, attack=1), {"t": 5, "type": "sfx_cue", "cue": "x"}, hit(10)]}})
    assert [h["tick"] for h in found] == [10, 40] and [h["fatal"] for h in found] == [False, True]
    assert found[1] == {"tick": 40, "id": "h40", "share": 0.5, "attack": 1, "reaction": "knockdown", "knockback": 0.8, "fatal": True}
    assert [h["fatal"] for h in hits({"tracks": {"events": [hit(10, fatal=True), hit(40)]}})] == [True, False]
    assert hits({}) == []
