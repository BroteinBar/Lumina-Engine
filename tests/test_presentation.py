# SPDX-License-Identifier: MPL-2.0
import json
from pathlib import Path

import pytest

from scripts.qa.authoring import check


def test_example():
    path = Path(__file__).resolve().parents[1] / "project/samples/ambient/presentation.json"
    assert check("presentation", path)["ticks"] == 320


@pytest.mark.parametrize("bad", [
    {"ticks": True}, {"mode": "bad"}, {"unknown": 1}, {"gaze": "camera"},
    {"drink": "cup", "ticks": 3}, {"handoff": "cup"}, {"receiver": "b"},
    {"drink": "cup", "handoff": "cup", "receiver": "b"},
    {"handoff": "cup", "receiver": "a"}, {"speech": []},
    {"speech": [{"tick": 10, "mix": {"aa": 1}}]},
    {"speech": [{"tick": 0, "mix": {"aa": True}}]},
    {"speech": [{"tick": 0, "mix": {"aa": .7}}] * 2},
])
def test_invalid(tmp_path, bad):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"actor": "a", "beats": [{"mode": "offer", "ticks": 10, **bad}]}))
    with pytest.raises(ValueError):
        check("presentation", path)
