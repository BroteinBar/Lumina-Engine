# SPDX-License-Identifier: MPL-2.0
"""Brown cloth is as warm as skin. Three good drawings of a smith's ochre trousers were once thrown away as bare legs."""
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("scipy")
from lumina_compiler import outfit

dh = outfit.dh

CAM = {"size": 2.0, "cy": 1.0, "cz": 0.0, "chin": 0.0}
SKIN, OCHRE = (232, 146, 74), (160, 108, 44)


def drawing(legs):
    """A person of boxes: a head of skin, and legs of whatever is asked for."""
    row = lambda y: int((2.0 - y) / 2.0 * dh.RES)
    c, img = dh.RES // 2, np.full((dh.RES, dh.RES, 3), 238, np.uint8)
    img[row(1.7):row(1.5), c - 40:c + 40] = SKIN
    img[row(1.4):row(0.95), c - 80:c + 80] = (150, 152, 158)
    img[row(0.95):row(0.1), c - 80:c + 80] = legs
    return img


@pytest.mark.parametrize("legs, bare", [(OCHRE, False), (SKIN, True), (tuple(int(v * 0.8) for v in SKIN), True), ((150, 152, 158), True)])
def test_only_what_was_left_out_counts_as_left_out(legs, bare):
    at = {"neck": 1.45, "leftUpperLeg": 0.9, "leftFoot": 0.08}
    mk = SimpleNamespace(guide=lambda cam, yaw: drawing((150, 152, 158)), body=SimpleNamespace(at=lambda b: np.array([0.0, at[b], 0.0])))
    for n in ("bare", "own_cloth"):
        setattr(mk, n, getattr(outfit.Maker, n).__get__(mk))
    share = outfit.Maker.left_grey(mk, {"name": "trousers", "top": 1.0, "hem": 0.2, "colour": np.array((122, 90, 48))}, CAM, drawing(legs), "front")
    assert (share > 0.7) if bare else (share < 0.1), share
