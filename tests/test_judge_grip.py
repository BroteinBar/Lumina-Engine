# SPDX-License-Identifier: MPL-2.0
"""Two hands on one shaft: the movement judge must see it when they drift apart, when the weapon was never raised, and when he does not get up."""
import importlib
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest

import lumina_compiler.forge as forge

NAMES = ["Hips", "Neck1", "Head", "LeftArm", "RightArm", "LeftHand", "RightHand", "LeftLeg", "RightLeg", "LeftFoot", "RightFoot", "LeftToeBase", "RightToeBase"]


@pytest.fixture
def judge(monkeypatch, tmp_path):
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"models": {"text_encoders": "", "checkpoints": ""}}))
    monkeypatch.setattr(sys, "argv", ["motion_worker.py", str(job)])
    for k in ("TEXT_ENCODER_MODE", "TEXT_ENCODERS_DIR", "CHECKPOINT_DIR", "HF_HUB_OFFLINE"):      # the worker sets them for itself
        monkeypatch.setenv(k, "")
    monkeypatch.syspath_prepend(str(Path(list(forge.__path__)[0]) / "workers"))
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False)))
    monkeypatch.delitem(sys.modules, "motion_worker", raising=False)
    yield importlib.import_module("motion_worker").judge
    sys.modules.pop("motion_worker", None)


def body(apart=0.3, top=1.0, hips=0.95, neck=(0.5, 0.0), n=40):
    """Someone who stands still, hands `apart` in front of him, raised to `top`."""
    at = {"Hips": (0, hips, 0), "Neck1": (0, hips + neck[0], neck[1]), "Head": (0, hips + 0.6, 0), "LeftArm": (0.2, hips + 0.45, 0), "RightArm": (-0.2, hips + 0.45, 0), "LeftHand": (apart / 2, top, 0.4), "RightHand": (-apart / 2, top, 0.4),
          "LeftLeg": (0.12, 0.5, 0), "RightLeg": (-0.12, 0.5, 0), "LeftFoot": (0.12, 0.08, 0), "RightFoot": (-0.12, 0.08, 0), "LeftToeBase": (0.12, 0.02, 0.12), "RightToeBase": (-0.12, 0.02, 0.12)}
    return np.tile(np.array([at[k] for k in NAMES], float), (n, 1, 1))


def test_each_wish_costs_only_whoever_misses_it(judge):
    score = lambda J, **b: judge(J, NAMES, {"kind": "hold", **b}, 0.0, 0.0)[0]
    for wish, good, poor in (({"grip": 0.35}, body(apart=0.3), body(apart=0.9)), ({"high": 0.1}, body(top=1.75), body(top=1.0)), ({"stand": 0.93}, body(hips=0.93), body(hips=0.60)),
                             ({"bow": 0.33}, body(neck=(0.4, 0.3)), body(neck=(0.05, 0.5)))):
        assert score(good, **wish) == pytest.approx(score(good))
        assert score(poor, **wish) < score(poor) - 2


def test_the_report_says_how_far_apart_and_how_high(judge):
    told = judge(body(apart=0.42, top=1.75), NAMES, {"kind": "hold"}, 0.0, 0.0)[1]
    assert told["apart"] == 0.42 and told["hands_up"] == pytest.approx(0.2, abs=0.01)


def test_a_neck_in_a_steel_collar_bends_no_further_and_moves_evenly():
    from scipy.spatial.transform import Rotation as R
    from lumina_compiler.attack import stiff_collar
    a = np.linspace(0, 50, 60)
    clip = {"bones": {"neck": R.from_euler("x", a[:, None], degrees=True).as_quat().tolist(), "head": R.from_euler("x", -0.5 * a[:, None], degrees=True).as_quat().tolist()}}
    stiff_collar(clip, 12)
    neck, head = (R.from_quat(clip["bones"][k]) for k in ("neck", "head"))
    bend = np.degrees(neck.magnitude())
    assert bend.max() < 12.01 and np.allclose(bend[:6], a[:6], atol=0.1)
    assert np.abs(np.diff(bend)).max() < 1.0
    assert np.degrees((neck * head).magnitude()).max() < 24.01


def test_a_back_in_a_breastplate_bends_at_the_hips_and_the_legs_stay():
    from scipy.spatial.transform import Rotation as R
    from lumina_compiler.attack import stiff_shell
    a = np.linspace(0, 25, 40)[:, None]
    turned = R.from_euler("y", a, degrees=True)
    b = {"hips": R.from_euler("x", a * 0.2, degrees=True), "spine": R.from_euler("x", a, degrees=True), "chest": R.from_euler("x", a, degrees=True) * turned,
         "leftUpperLeg": R.from_euler("x", -a, degrees=True), "rightUpperLeg": R.from_euler("x", a, degrees=True)}
    clip = {"bones": {k: v.as_quat().tolist() for k, v in b.items()}}
    stiff_shell(clip, 18)
    q = {k: R.from_quat(v) for k, v in clip["bones"].items()}
    trunk = (q["spine"] * q["chest"])
    assert np.degrees(np.arccos(trunk.apply([0, 1, 0])[:, 1])).max() < 18.1                 # the back
    assert trunk[-1].as_euler("YXZ", degrees=True)[0] == pytest.approx(25, abs=3)           # still turns
    for k in ("leftUpperLeg", "rightUpperLeg"):
        assert ((b["hips"] * b[k]).inv() * (q["hips"] * q[k])).magnitude().max() < 1e-3
    assert (b["hips"].inv() * q["hips"]).magnitude().max() > np.radians(12)                 # the hips took over


def test_a_strong_man_does_not_hang_back_from_what_he_carries():
    from scipy.spatial.transform import Rotation as R
    from lumina_compiler.attack import stiff_shell
    a = np.linspace(-28, 20, 60)[:, None]                                                   # from leaning far back to bowing forward
    hips, leg = R.from_euler("YX", np.c_[np.full(60, 40.0), a[:, 0]], degrees=True), R.from_euler("x", a, degrees=True)
    clip = {"bones": {"hips": hips.as_quat().tolist(), **{k: R.identity(60).as_quat().tolist() for k in ("spine", "chest")}, "leftUpperLeg": leg.as_quat().tolist()}}
    stiff_shell(clip, 18)
    got = R.from_quat(clip["bones"]["hips"])
    pitch = got.as_euler("YXZ", degrees=True)
    assert pitch[:, 1].min() > -8.1 and np.allclose(pitch[a[:, 0] > -4, 1], a[a[:, 0] > -4, 0], atol=0.2)
    assert np.allclose(pitch[:, 0], 40, atol=0.5)                                           # he still faces where he faced
    assert ((hips * leg).inv() * (got * R.from_quat(clip["bones"]["leftUpperLeg"]))).magnitude().max() < 1e-3
