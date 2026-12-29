# SPDX-License-Identifier: MPL-2.0
"""Unit and integration tests for scripts/parts/check_clearance.py."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "parts"))

from check_clearance import (  # noqa: E402
    check_recipe_clearance,
    connected_triangle_components,
    separate_sides_by_topology,
    triangle_mesh_intersections,
)

def _make_quad_mesh(x0: float, x1: float, y0: float, y1: float, z: float) -> tuple[np.ndarray, np.ndarray]:
    pos = np.array(
        [
            [x0, y0, z],
            [x1, y0, z],
            [x1, y1, z],
            [x0, y1, z],
        ],
        dtype=np.float64,
    )
    tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    return pos, tris


def test_separate_sides_by_topology_handles_x_crossover() -> None:
    """Two connected shells overlapping across X=0 must remain intact by topology."""
    # Left shell spans x in [-0.03, +0.12] (crosses x=0); right shell spans x in [-0.12, +0.03]
    p_left, t_left = _make_quad_mesh(-0.03, 0.12, 0.0, 0.2, 0.0)
    p_right, t_right = _make_quad_mesh(-0.12, 0.03, 0.0, 0.2, 0.02)
    pos = np.vstack([p_left, p_right])
    tris = np.vstack([t_left, t_right + len(p_left)])

    comps = connected_triangle_components(pos, tris)
    assert [len(c) for c in comps] == [2, 2]

    l_idx, r_idx, sizes = separate_sides_by_topology(
        pos,
        tris,
        left_anchor=np.array([0.08, 0.1, 0.0]),
        right_anchor=np.array([-0.08, 0.1, 0.0]),
    )
    assert sizes == [2, 2]
    assert l_idx.tolist() == [0, 1]
    assert r_idx.tolist() == [2, 3]


def test_triangle_mesh_intersections_crossing_vs_separated() -> None:
    # Two orthogonal quads piercing each other
    pos_a = np.array(
        [[-0.1, 0.0, 0.0], [0.1, 0.0, 0.0], [0.1, 0.2, 0.0], [-0.1, 0.2, 0.0]],
        dtype=np.float64,
    )
    tris_a = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)

    pos_b = np.array(
        [[0.0, 0.05, -0.1], [0.0, 0.05, 0.1], [0.0, 0.15, 0.1], [0.0, 0.15, -0.1]],
        dtype=np.float64,
    )
    tris_b = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)

    hit = triangle_mesh_intersections(pos_a, tris_a, pos_b, tris_b)
    assert hit["intersecting_pairs"] > 0
    assert hit["intersecting_tris_a"] > 0
    assert hit["intersecting_tris_b"] > 0
    assert hit["intersection_y_range_m"] is not None

    # Shifted away in Z -> zero intersections
    miss = triangle_mesh_intersections(pos_a, tris_a, pos_b + np.array([0.0, 0.0, 0.5]), tris_b)
    assert miss["intersecting_pairs"] == 0
    assert miss["intersection_y_range_m"] is None


@pytest.mark.parametrize("sex,filename,ease,cuff", [
    ("male", "HairSample_Male.vrm", 1.13, .32),
    ("female", "Sendagaya_Shino.vrm", 1., .15),
])
def test_fitted_clearance(tmp_path, sex, filename, ease, cuff):
    import yaml
    from tailor import build, load_base

    samples = REPO_ROOT / "project/samples"
    base = samples / "raw/vroid" / filename
    if not base.exists():
        pytest.skip("local VRoid samples unavailable")
    pattern = dict(boots={}, trousers=dict(ease=ease, cuff=cuff))
    (tmp_path/"fit.glb").write_bytes(build(load_base(str(base)), pattern))
    recipe = tmp_path/"actor.yaml"
    recipe.write_text(yaml.safe_dump(dict(version=1, id=sex, base_body=str(base),
        body_template=str(samples/"library/body_templates"/(sex+"_average.yaml")),
        garments=["fit.glb"])))
    report = check_recipe_clearance(recipe, ("rest", "stride", "knee", "crouch"))
    assert report["boot_topology_components"] == [360, 360]
    for pose in report["poses"].values():
        assert pose["left_vs_right_boot"]["intersecting_pairs"] == 0
        assert pose["total_boot_vs_trouser_intersecting_pairs"] == 0
