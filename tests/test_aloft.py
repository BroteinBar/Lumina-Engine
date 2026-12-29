# SPDX-License-Identifier: MPL-2.0
"""Air time, twist and arms laid over a leap: the ground must not notice."""
import importlib.util
from pathlib import Path

import numpy as np

import lumina_compiler

spec = importlib.util.spec_from_file_location("aloft", Path(lumina_compiler.__file__).parent / "forge/workers/aloft.py")
al = importlib.util.module_from_spec(spec)
spec.loader.exec_module(al)
NAMES = ["Hips", "Neck1", "LeftArm", "LeftForeArm", "LeftHand", "RightArm", "RightForeArm", "RightHand", "LeftToeBase", "RightToeBase"]
PARENTS = [-1, 0, 1, 2, 3, 1, 5, 6, 0, 0]
REST = np.array([[0, .9, 0], [0, 1.4, 0], [.15, 1.35, 0], [.15, 1.1, 0], [.15, .85, 0], [-.15, 1.35, 0], [-.15, 1.1, 0], [-.15, .85, 0], [.1, .02, .1], [-.1, .02, .1]])


def leap(frames=40, off=12, land=27):
    J = np.repeat(REST[None], frames, 0).copy()
    u = np.clip((np.arange(frames) - off) / (land - off), 0, 1)
    J[:, :, 1] += (1.3 * u * (1 - u))[:, None]
    J[:, :, 2] -= 0.02 * np.arange(frames)[:, None]
    return J, np.tile(np.eye(3), (frames, len(NAMES), 1, 1))


def test_longer_in_the_air_and_the_ground_does_not_notice():
    J, G = leap()
    K, H, info = al.aloft(J, G, NAMES, PARENTS, {"air": 0.9, "twist": 360, "spread": 1.0}, 0.02)
    assert info["air"] == 0.9 and len(K) > len(J)
    assert np.allclose(K[-10:], J[-10:]) and np.allclose(K[:10], J[:10])
    assert K[:, 0, 1].max() > J[:, 0, 1].max() + 0.05
    limbs = np.linalg.norm(K[:, 3] - K[:, 2], axis=1)
    assert np.allclose(limbs, 0.25, atol=1e-6)


def test_the_arms_open_and_the_body_turns_once():
    J, G = leap()
    K, _, _ = al.aloft(J, G, NAMES, PARENTS, {"air": 0.9, "twist": 360, "spread": 1.0}, 0.02)
    top = K[:, 0, 1].argmax()
    assert np.linalg.norm(K[top, 4] - K[top, 7]) > 1.2             # hand to hand across the chest
    across = K[:, 2] - K[:, 5]
    turned = np.degrees(np.unwrap(np.arctan2(across[:, 2], across[:, 0])))
    assert abs(abs(turned[-1] - turned[0]) - 360) < 1


def test_feet_on_the_floor_are_left_alone():
    J, G = np.repeat(REST[None], 30, 0), np.tile(np.eye(3), (30, len(NAMES), 1, 1))
    K, H, info = al.aloft(J, G, NAMES, PARENTS, {"air": 0.9, "twist": 360}, 0.02)
    assert info is None and K is J
