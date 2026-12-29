# SPDX-License-Identifier: MPL-2.0
"""Portable pytest regression for scripts.qa.authoring.terms() host_idle defaults."""
from __future__ import annotations

import json
import sys
from pathlib import Path


from scripts.qa import authoring


def test_authoring_terms_host_idle_defaults_and_types() -> None:
    all_terms = authoring.terms()
    assert "choreography" in all_terms
    host_idle = all_terms["choreography"]["host_idle"]

    # Exact default values matching LuminaActorFSM.configure_idle
    assert type(host_idle["phase_ticks"]) is int and host_idle["phase_ticks"] == 0
    assert type(host_idle["blend_in_ticks"]) is int and host_idle["blend_in_ticks"] == 2
    assert type(host_idle["recovery_ticks"]) is int and host_idle["recovery_ticks"] == 6
    assert host_idle["after_action"] is False

    # Documented range & scope metadata
    assert "0..3600" in str(host_idle["ticks"])
    assert "60 Hz" in str(host_idle["ticks"])
    assert "configure_idle" in str(host_idle["scope"])


def test_authoring_cli_terms_host_idle_json_round_trip(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["authoring.py", "terms"])
    assert authoring.main() == 0
    cli_terms = json.loads(capsys.readouterr().out)
    assert cli_terms["choreography"]["host_idle"] == authoring.terms()["choreography"]["host_idle"]

    # Temporary local fixture round-trip simulating a host battle.json idle block
    idle_defaults = {
        "phase_ticks": cli_terms["choreography"]["host_idle"]["phase_ticks"],
        "blend_in_ticks": cli_terms["choreography"]["host_idle"]["blend_in_ticks"],
        "recovery_ticks": cli_terms["choreography"]["host_idle"]["recovery_ticks"],
        "after_action": cli_terms["choreography"]["host_idle"]["after_action"],
    }
    battle_cfg = tmp_path / "battle.json"
    battle_cfg.write_text(json.dumps({"actors": [{"slot": "left_0", "idle": idle_defaults}]}), encoding="utf-8")
    loaded = json.loads(battle_cfg.read_text(encoding="utf-8"))
    assert loaded["actors"][0]["idle"] == {
        "phase_ticks": 0,
        "blend_in_ticks": 2,
        "recovery_ticks": 6,
        "after_action": False,
    }
