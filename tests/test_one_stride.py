# SPDX-License-Identifier: MPL-2.0
"""A steady run cut to one stride that closes into a ring, and the shared jog made that way."""
import json
from pathlib import Path

import numpy as np

from lumina_compiler.footwork import one_stride

ROOT = Path(__file__).resolve().parents[1]


def closes(clip):
    root = np.array(clip["root"])
    assert abs(root[-1, 2] - root[0, 2] - clip["stride"]) < 1e-3
    assert np.abs((root[-1] - root[0])[:2]).max() < 1e-3
    for q in clip["bones"].values():
        assert abs(abs(float(np.dot(q[0], q[-1]))) - 1) < 1e-3
    for foot in clip["feet"].values():
        f = np.array(foot)
        assert np.abs(f[-1, :3] - f[0, :3] - [0, 0, clip["stride"]]).max() < 1e-3


def test_a_wobbly_run_closes_and_keeps_its_way():
    n, T = 120, 22
    t = np.arange(n)
    p = 2 * np.pi * t / T
    turn = 0.3 * np.sin(p) + 0.0004 * t                       # never quite the same twice
    feet = lambda o: [[0.1, float(max(0, 0.2 * np.sin(p[i] + o))), float(0.09 * i + 0.3 * np.cos(p[i] + o)), 0.0] for i in t]
    clip = {"root": [[0.0, float(0.03 * np.cos(2 * p[i])), 0.09 * i] for i in t], "feet": {"left": feet(0), "right": feet(np.pi)},
            "bones": {"hips": [[0.0, float(np.sin(a / 2)), 0.0, float(np.cos(a / 2))] for a in turn]}, "frame_count": n}
    ring = one_stride(clip)
    closes(ring)
    assert ring["frame_count"] == T + 1
    assert abs(ring["stride"] - 0.09 * T) < 0.02


def test_the_shared_jog():
    clip = json.loads((ROOT / "project/addons/lumina/motions/everyone_jog.lumina_motion.json").read_text())
    closes(clip)
    seconds = (clip["frame_count"] - 1) / clip["fps"]
    assert 2.3 < clip["stride"] / seconds < 3.3                # a brisk jog, metres a second
    high = np.minimum(*(np.array(clip["feet"][s])[:, 1] for s in ("left", "right")))
    assert high.max() > 0.02                                   # both feet leave the floor
