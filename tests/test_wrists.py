# SPDX-License-Identifier: MPL-2.0
"""A hand on a weapon must be one a person could make (headless Redot check)."""
import os
import re
import subprocess

import pytest
from scripts.engine import REDOT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "project", "samples")
PLAY = """version: 1
id: wrists
duration_ticks: 40
default_pose_fps: 60
caster: left_0
target: right_0
tracks:
  timing: []
  pose:
  - {t: 0, actor: caster, root: [0, 0, 0], bones: {rightUpperArm: [0, 0, 60], rightLowerArm: [0, 20, 0]}}
  - {t: 20, actor: caster, root: [0, 0, 0], bones: {rightUpperArm: [-60, 40, 10], rightLowerArm: [0, 70, 0]}}
  weapon:
  - {t: 0, actor: caster, grip_mode: one_handed, blade_follow: forearm, blade_tilt_deg: 14, blade_trail: false}
  face: []
  camera: []
  lighting: []
  vfx: []
  cutin: []
  events: []
"""


@pytest.mark.skipif(not os.path.exists(REDOT), reason="Redot is not installed")
def test_a_blade_along_the_arm_does_not_break_the_wrist(tmp_path):
    play = tmp_path / "wrists.yaml"
    play.write_text(PLAY)
    bundle = os.path.join(SAMPLES, "compiled", "characters", "vroid_male")
    r = subprocess.run([REDOT, "--headless", "--audio-driver", "Dummy", "--path", os.path.join(ROOT, "project"), "--script", "res://tests/wrist_check.gd", "--",
                        "--bundle", bundle, "--target", bundle, "--weapon", os.path.join(SAMPLES, "compiled", "weapons", "anime_sword_1h"),
                        "--play", str(play), "--motions", str(tmp_path)], capture_output=True, text=True, timeout=240)
    bends = [float(x) for line in r.stdout.splitlines() if line.startswith("hero") and not line.startswith("hero    0") for x in re.findall(r"right bend +(\d+)", line)[:1]]
    assert len(bends) >= 5, r.stdout + r.stderr
    assert max(bends) < 40, bends
