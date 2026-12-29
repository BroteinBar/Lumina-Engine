# SPDX-License-Identifier: MPL-2.0
"""A walk is scored as a walk: an even pace and feet that stay where they stand. A body made of numbers, no model needed."""
import ast
from pathlib import Path

import numpy as np

WORKER = Path(__file__).parent.parent / "compiler/lumina_compiler/forge/workers/motion_worker.py"


def pace(*a):                                                 # the worker itself imports the model's machine
    f = next(n for n in ast.parse(WORKER.read_text()).body if getattr(n, "name", "") == "pace")
    ns = {"np": np}
    exec(compile(ast.Module([f], []), str(WORKER), "exec"), ns)
    return ns["pace"](*a)


def walker(speed):
    z = np.cumsum(speed) / 30
    still = np.zeros((len(z), 3))
    return np.stack([0 * z, 0 * z + 0.95, z], 1), still


def test_an_even_walk_beats_one_that_stops_and_starts():
    t = np.arange(90) / 30
    even, foot = walker(0.7 + 0.05 * np.sin(t * 11))
    jerky, _ = walker(0.7 + 0.35 * np.sin(t * 5))
    assert pace(even, foot, foot, 0.0)[0] < 0.1 < 0.25 < pace(jerky, foot, foot, 0.0)[0]
    assert pace(even, foot, foot, 0.0)[2] < pace(jerky, foot, foot, 0.0)[2]


def test_a_standing_foot_that_slides_counts_and_a_lifted_one_does_not():
    body, foot = walker(np.full(60, 0.7))
    assert abs(pace(body, body * [1, 0, 1], foot, 0.0)[1] - 0.7 * 59 / 30) < 1e-6
    assert pace(body, body, foot, 0.0)[1] == 0
