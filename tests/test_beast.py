# SPDX-License-Identifier: MPL-2.0
"""animate-creature: paws that stand, leaps that fall, a tail that is never still, loops without a seam."""
import numpy as np
import pytest

from lumina_compiler.motion_gen import beast
from lumina_compiler.motion_gen.body_plan import generic_plan
from lumina_compiler.motion_gen.review import positions
from test_creature_forms import _sculpted_beast, _serpent


@pytest.fixture(scope="module")
def body():
    return generic_plan(_sculpted_beast(long=1.4))


def make(body, *acts, **more):
    plan, sk = body
    return beast.perform(sk, plan, {"version": 1, "id": "x", "acts": list(acts), **more})


def test_he_walks_the_way_he_is_told_and_no_standing_paw_slides(body):
    plan, sk = body
    clip = make(body, {"do": "stand", "seconds": 0.3}, {"do": "walk", "by": 1.2, "speed": 0.8}, {"do": "stand", "seconds": 0.5})
    q = beast.quality(sk, plan, clip)
    assert clip["travels"] == pytest.approx(1.2, abs=0.01) and q["paw_slides_mm_per_frame"] < 15 and q["sharpest_deg_per_frame"] < 30
    P = positions(sk, plan, clip)
    for l in (plan.limbs[n] for n in ("leg_fl", "leg_br")):   # every paw has really been lifted and has come along
        paw = P[:, (l.end or [l.effector])[-1]]
        assert paw[:, 1].max() > paw[0, 1] + 0.04 and paw[-1, 2] - paw[0, 2] == pytest.approx(1.2, abs=0.08)


def test_in_the_air_only_gravity_acts(body):
    clip = make(body, {"do": "pounce", "by": 1.0, "high": 0.4})
    plan, sk = body
    y = beast.Score(sk, plan, lambda k: 0.0, 0.7)
    y.pounce(by=1.0, high=0.4)
    a, b = y.marks["leap"], y.marks["land"]
    t = np.linspace(a + 0.02, b - 0.02, 40)
    z, h = y.path(t)
    assert np.allclose(np.diff(h, 2) / np.diff(t)[0] ** 2, -y.g, atol=0.05) and y.g > 1.5 * beast.G and np.allclose(np.diff(z, 2), 0, atol=1e-6)
    assert h.max() == pytest.approx(0.4, abs=0.02) and clip["markers"]["leap"] < clip["markers"]["land"]


def test_a_loop_ends_as_it_begins_and_the_tail_is_never_still(body):
    plan, sk = body
    clip = make(body, {"do": "stand", "seconds": 5.2, "glance": 12}, loop=True)
    for q in clip["bones"].values():
        q = np.array(q)
        step = 2 * np.degrees(np.arccos(np.clip(np.abs((q[0] * q[-1]).sum()), 0, 1)))
        assert step < 1.5
    assert beast.quality(sk, plan, clip)["tail_deg_per_s"] > 10 and clip["opened"] == 10


def test_what_cannot_be_is_said(body):
    with pytest.raises(ValueError, match="fly"):
        make(body, {"do": "fly"})
    with pytest.raises(ValueError, match="hight"):
        make(body, {"do": "pounce", "hight": 2})
    with pytest.raises(ValueError, match="loop"):
        make(body, {"do": "walk", "by": 1}, loop=True)
    plan, sk = generic_plan(_serpent())
    with pytest.raises(ValueError, match="four legs"):
        beast.perform(sk, plan, {"version": 1, "id": "x", "acts": [{"do": "stand"}]})


def test_a_spin_ends_where_it_began_and_the_tail_strikes_in_front(body):
    plan, sk = body
    clip = make(body, {"do": "spin", "side": "right"}, {"do": "stand", "seconds": 0.4})
    P = positions(sk, plan, clip)
    tail, head = plan.limbs["tail"], plan.head
    tip = P[:, (tail.end or [tail.effector])[-1]]
    hit = int(round(clip["markers"]["lash"] * clip["frame_count"]))
    assert tip[0, 2] < P[0, plan.pelvis, 2] - 0.3 and tip[hit, 2] > P[hit, plan.pelvis, 2] + 0.5      # behind him, then before him
    assert np.linalg.norm(P[-1, head] - P[0, head]) < 0.12
    turned = np.unwrap(np.arctan2(*(P[:, plan.spine[-1]] - P[:, plan.pelvis])[:, [0, 2]].T))
    assert np.degrees(turned[-1] - turned[0]) == pytest.approx(-360, abs=6)
    for l in (l for l in plan.limbs.values() if l.role == "leg"):      # no paw is left behind
        paw = P[:, (l.end or [l.effector])[-1]]
        assert np.linalg.norm(paw[-1] - paw[0]) < 0.03
