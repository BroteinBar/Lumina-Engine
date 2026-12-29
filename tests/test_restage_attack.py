# SPDX-License-Identifier: MPL-2.0
"""An attack that is already made, written again in another look: same movements, nothing drawn."""
import json
from pathlib import Path

import pytest
import yaml

from lumina_compiler.attack import restage
from lumina_compiler.schemas import ManifestError

SKILLS = Path(__file__).resolve().parents[1] / "project/samples/skills"
BLADE = {"frame": 25.0, "ahead": 0.9, "left": -0.4, "high": 0.8}


def work(tmp_path, moves):
    (tmp_path / "my_hero_standing.png").write_bytes(b"")
    text = (SKILLS / "three_cuts.attack.yaml").read_text().replace("looks/fire", str(SKILLS / "looks/fire"))
    (tmp_path / "three_cuts.attack.yaml").write_text(text)
    (tmp_path / "report.json").write_text(json.dumps({"moves": moves}))
    return str(tmp_path)


def test_another_look_changes_the_look_and_not_the_moves(tmp_path):
    made = work(tmp_path, {**{k: {"take": 1, "blade": BLADE} for k in ("dash", "back", "drop")}, "snap": {"take": 1}})
    plays = {}
    for look in ("fire", "dusk"):
        restage(str(tmp_path / "three_cuts.attack.yaml"), made, str(tmp_path / (look + ".yaml")), str(SKILLS / "looks" / (look + ".look.yaml")))
        plays[look] = yaml.safe_load((tmp_path / (look + ".yaml")).read_text())
    assert plays["fire"]["tracks"]["clips"] == plays["dusk"]["tracks"]["clips"]
    assert "recolor" in plays["dusk"] and "recolor" not in plays["fire"]
    assert any(e.get("backdrop_tint") for e in plays["dusk"]["tracks"]["lighting"])


def test_a_movement_that_was_never_made_is_named(tmp_path):
    made = work(tmp_path, {"dash": {"take": 1, "blade": BLADE}})
    with pytest.raises(ManifestError, match="back"):
        restage(str(tmp_path / "three_cuts.attack.yaml"), made, str(tmp_path / "x.yaml"))
