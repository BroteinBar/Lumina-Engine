# SPDX-License-Identifier: MPL-2.0
"""Unit and integration tests for scripts/parts/check_arm_fit.py."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "parts"))

from check_arm_fit import check_arm_fit, measure_rigidity  # noqa: E402

ARMOR_RECIPE = REPO_ROOT / ".work" / "clothing" / "shaped" / "armor" / "actor.yaml"


def test_measure_rigidity_rigid_vs_stretched() -> None:
    rest = np.array(
        [[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.0, 0.1, 0.0]],
        dtype=np.float64,
    )
    tris = np.array([[0, 1, 2]], dtype=np.int64)

    # Pure 90-degree rigid rotation about Z + translation
    theta = np.deg2rad(90.0)
    rot = np.array(
        [[np.cos(theta), -np.sin(theta), 0.0], [np.sin(theta), np.cos(theta), 0.0], [0.0, 0.0, 1.0]]
    )
    rigid_posed = (rest @ rot.T) + np.array([0.2, -0.1, 0.5])
    r_rigid = measure_rigidity(rest, rigid_posed, tris)
    assert r_rigid["is_rigid_within_1pct"] is True
    assert r_rigid["max_edge_strain_pct"] == pytest.approx(0.0, abs=1e-6)
    assert r_rigid["max_area_change_pct"] == pytest.approx(0.0, abs=1e-6)

    # 15% stretch along X
    stretched = rest.copy()
    stretched[:, 0] *= 1.15
    r_stretch = measure_rigidity(rest, stretched, tris)
    assert r_stretch["is_rigid_within_1pct"] is False
    assert r_stretch["max_edge_strain_pct"] == pytest.approx(15.0, abs=1e-3)
    assert r_stretch["edges_over_5pct"] >= 1


@pytest.mark.skipif(not ARMOR_RECIPE.is_file(), reason="shaped armor recipe not present")
def test_check_arm_fit_armor() -> None:
    rep = check_arm_fit(ARMOR_RECIPE)
    assert rep["character"] == "armor"
    assert set(rep["poses"].keys()) == {
        "rest",
        "left_arm_raise",
        "right_arm_raise",
        "left_elbow_bend",
        "right_elbow_bend",
    }
    assert rep["limitations"]
    # Bilateral arm/guard garments should have 2 topological shells and zero opposite-side leakage
    for name in ("garment_sleeves", "garment_pauldrons", "garment_bracers"):
        assert name in rep["bilateral_topology_components"]
        assert len(rep["bilateral_topology_components"][name]) == 2
        assert rep["opposite_side_leakage_summary"][name]["leaked"] is False
        assert rep["opposite_side_leakage_summary"][name]["max_opposite_motion_mm"] == 0.0
    # Rigidity summary should cover pauldrons, bracers, and plate
    for armor_name in ("garment_pauldrons", "garment_bracers", "garment_plate"):
        assert armor_name in rep["armor_rigidity_summary"]
        assert rep["armor_rigidity_summary"][armor_name]["is_rigid_within_1pct"] is True
    # Raw crossing keys must be present (no suppression)
    assert "shirt_vs_sleeves" in rep["poses"]["rest"]["crossings"]
    assert "sleeves_vs_garment_pauldrons" in rep["poses"]["rest"]["crossings"]
    assert "sleeves_vs_garment_bracers" in rep["poses"]["rest"]["crossings"]
