# SPDX-License-Identifier: MPL-2.0
"""Two beats that meet at different speeds: the body crosses without a jolt, the feet stay, the bones keep their length."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent / "compiler/lumina_compiler/forge/workers"))
from seam import jolt, mend, mend_all  # noqa: E402

NAMES = ["Hips", "Neck1", "LeftLeg", "LeftShin", "LeftFoot", "LeftToeBase", "RightLeg", "RightShin", "RightFoot", "RightToeBase"]
PARENTS = [-1, 0, 0, 2, 3, 4, 0, 6, 7, 8]


def body(z):
    """Hips at height 0.85 going along z, over two feet that stand still; knees where legs of 0.45 put them."""
    J = np.zeros((len(z), len(NAMES), 3))
    for f, at in enumerate(z):
        J[f, 0], J[f, 1] = (0, 0.85, at), (0, 1.35, at)
        for k, x in ((2, 0.1), (6, -0.1)):
            a, c = np.array([x, 0.8, at]), np.array([x, 0.08, 0.3])
            d = c - a
            far = np.linalg.norm(d)
            out = np.array([0, 0, 1.0]) - d / far * (d[2] / far)
            J[f, k], J[f, k + 2], J[f, k + 3] = a, c, c + [0, -0.06, 0.12]
            J[f, k + 1] = a + d / 2 + out / np.linalg.norm(out) * np.sqrt(0.45 ** 2 - (far / 2) ** 2)
    return J, np.tile(np.eye(3), (len(z), len(NAMES), 1, 1))


FAST_THEN_SLOW = np.cumsum(np.r_[np.full(20, 0.024), np.full(20, 0.008)]) - 0.1


def test_a_seam_loses_its_jolt_and_the_feet_stay():
    J, G = body(FAST_THEN_SLOW)
    K, Q = mend(J, G, NAMES, PARENTS, 20)
    assert jolt(J, NAMES, 20) > 0.015 and jolt(K, NAMES, 20) < 0.005
    for foot in (4, 5, 8, 9):
        assert np.abs(K[:, foot] - J[:, foot]).max() < 1e-6
    assert np.allclose(K[:9], J[:9]) and np.allclose(K[-9:], J[-9:])


def test_bones_keep_their_length_and_the_turns_agree_with_the_joints():
    J, G = body(FAST_THEN_SLOW)
    K, Q = mend(J, G, NAMES, PARENTS, 20)
    for q, p in enumerate(PARENTS):
        if p >= 0:
            bone = lambda P, R: np.einsum("fji,fj->fi", R[:, p], P[:, q] - P[:, p])
            assert np.abs(bone(K, Q) - bone(J, G)).max() < 1e-6


def test_a_quiet_seam_is_left_alone():
    J, G = body(np.linspace(0, 0.3, 40))
    K, Q = mend_all(J, G, NAMES, PARENTS, [20])
    assert K is J and Q is G
