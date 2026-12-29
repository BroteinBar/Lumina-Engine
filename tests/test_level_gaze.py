# SPDX-License-Identifier: MPL-2.0
"""A hero who looks ahead does not stare at the sky."""
import json

import numpy as np
from scipy.spatial.transform import Rotation as R

from lumina_compiler.attack import level_gaze, limit_bend


def pitch(m):
    q = R.from_quat(m["bones"]["hips"]) * R.from_quat(m["bones"]["neck"]) * R.from_quat(m["bones"]["head"])
    d = q.apply([0, 0, 1])
    return np.degrees(np.arcsin(d[:, 1])), np.degrees(np.arctan2(d[:, 0], d[:, 2]))


def test_a_raised_chin_comes_down_and_the_direction_stays(tmp_path):
    raised = [0, 10, 25, 50, -10]
    hips = R.from_euler("y", [15] * 5, degrees=True)
    head = R.from_euler("x", [-a for a in raised], degrees=True)
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"bones": {"hips": hips.as_quat().tolist(), "neck": R.identity(5).as_quat().tolist(), "head": head.as_quat().tolist()}}))
    level_gaze(f)
    p, y = pitch(json.loads(f.read_text()))
    assert np.allclose(p[[0, 4]], [0, -10], atol=0.1)
    assert (p[1:4] < 11).all() and p[1] < p[2] < p[3]
    assert np.allclose(y, 15, atol=0.5)


def test_a_back_bends_no_farther_than_told_and_a_straight_one_is_left_alone(tmp_path):
    n = 40
    deep = np.linspace(0, 80, n)                              # it bows down to its feet
    x = lambda a: R.from_euler("x", a, degrees=True).as_quat().tolist()
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"bones": {"hips": x(np.zeros(n)), "spine": x(deep * 0.4), "chest": x(deep * 0.6), "neck": x(np.zeros(n)), "head": x(np.zeros(n))}}))
    limit_bend(f, 30)
    b = json.loads(f.read_text())["bones"]
    back = np.degrees((R.from_quat(b["spine"]) * R.from_quat(b["chest"])).magnitude())
    assert back.max() <= 30.1 and (np.diff(back) > -1e-3).all() and np.abs(np.diff(back)).max() < 2.2      # eased, never held with a jerk
    assert np.allclose(back[deep < 17], deep[deep < 17], atol=0.05)
    look = (R.from_quat(b["spine"]) * R.from_quat(b["chest"]) * R.from_quat(b["neck"]) * R.from_quat(b["head"])).apply([0, 0, 1])
    assert np.degrees(np.arcsin(look[:, 1])).min() > -14      # and its eyes are on the enemy
