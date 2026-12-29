# SPDX-License-Identifier: MPL-2.0
"""The agent-facing authoring commands use the same vocabulary as the compiler."""
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.qa.authoring import check, terms


def test_catalog():
    vocabulary = json.loads(json.dumps(terms()))
    assert vocabulary["character"]["proportions"]["height_m"] == [.5, 3]
    assert vocabulary["attachments"]["default_bones"]["left_hand_shield"] == "leftLowerArm"
    assert "eye_template" in vocabulary["character"]["face_art_choices"]
    assert "pursue" in vocabulary["choreography"]
    assert vocabulary["fx"]["layer_tracks"]["projectile"] == "projectiles"


@pytest.mark.parametrize("kind,pattern", [
    ("move", "moves/*.move.yaml"), ("character", "characters/*/character.yaml"),
    ("weapon", "weapons/*/weapon.yaml"), ("style", "styles/*.style.yaml"),
    ("fx", "fx/presets/*.fx.yaml"), ("choreography", "choreography/*.yaml"),
])
def test_examples(kind, pattern):
    paths = sorted((ROOT / "project/samples").glob(pattern))
    assert paths
    for path in paths:
        assert check(kind, path)["ok"], path


def test_batch_failure_does_not_hide_later_results(tmp_path):
    good, bad = tmp_path / "item.yaml", tmp_path / "bad.yaml"
    good.write_text(yaml.safe_dump([dict(bundle="shield", slot="back")]))
    bad.write_text(yaml.safe_dump([dict(bundle="shield", slot="missing")]))
    run = subprocess.run([sys.executable, str(ROOT / "scripts/qa/authoring.py"),
                          "attachments", str(bad), str(good)], capture_output=True, text=True)
    assert run.returncode == 1
    assert [json.loads(row)["ok"] for row in run.stdout.splitlines()] == [False, True]


@pytest.mark.parametrize("kind,data", [
    ("style", dict(id="test", traits={"weight": 2})),
    ("move", dict(id="test", phases=[{"name": "pose", "ease": "oops"}])),
    ("skin", dict(version=1, id="test", material_overrides={"cloth": {"typo": 1}})),
    ("fx", dict(version=1, id="test", layers="broken")),
])
def test_bad_inputs(tmp_path, kind, data):
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError):
        check(kind, path)


def test_pursuit_fields():
    from lumina_compiler.schemas import load_yaml, validate_choreography
    data = load_yaml(str(ROOT / "project/samples/choreography/marker_combo_4v4.yaml"))
    move = data["tracks"]["moves"][0]
    move.update(pursue="right_1", pursuit_gap_m=1.4)
    assert not validate_choreography(data)
    for bad in (True, -1, 0, float("nan"), "2"):
        move.update(pursuit_gap_m=bad)
        assert validate_choreography(data)
    move.update(pursuit_gap_m=1)
    del move["pursue"]
    assert validate_choreography(data)
