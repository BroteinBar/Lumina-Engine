# SPDX-License-Identifier: MPL-2.0
"""Wings built feather by feather."""
import numpy as np

from lumina_compiler import grown_coat as gc
from lumina_compiler import wings

ARM = np.array([[.05, 1.38, -.13], [.19, 1.66, -.20], [.37, 1.56, -.25], [.47, 1.24, -.26]])


def test_every_point_belongs_to_the_wings_own_bones():
    w = wings.wing(ARM)
    nodes, W = wings.nodes(w, "wings_l", "chest")
    assert [n["parent"] for n in nodes] == ["chest", 0, 1, 2]
    assert np.allclose(W.sum(1), 1) and (W >= 0).all()
    assert len(gc.rims(w["F"][w["F"].max(1) < len(w["V"]) - 480])) == 0       # each vane is closed; the last 480 points are the open roll of the arm


def test_no_feather_grows_through_the_back_it_hangs_behind():
    w = wings.wing(ARM)
    inner = np.abs(w["V"][:, 0]) < 0.14
    assert w["V"][inner, 2].max() < -0.05


def test_only_long_feathers_have_pale_ends():
    w = wings.wing(ARM)
    pale = w["tone"][:, 0] > 0.6
    assert 0.05 < pale.mean() < 0.4 and w["V"][pale, 1].mean() < w["V"][~pale, 1].mean() - 0.2


def test_the_other_wing_is_its_mirror_and_faces_outward():
    w = wings.wing(ARM)
    m = wings.mirrored(w)
    assert np.allclose(m["V"] * [-1, 1, 1], w["V"]) and (m["F"][:, ::-1] == w["F"]).all()
