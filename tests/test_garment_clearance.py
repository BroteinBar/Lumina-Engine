# SPDX-License-Identifier: MPL-2.0
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from lumina_compiler import grown_coat, outfit
from lumina_compiler.schemas import ManifestError


def test_bodice_keeps_its_own_weights_without_taking_the_sleeve():
    body = SimpleNamespace(joints=["chest", "leftUpperArm", "rightUpperArm"], at=lambda _: [0, 1.34, 0])
    V = np.array([[.12, 1.14, 0], [-.12, 1.14, 0], [.12, 1.14, 0], [.12, 1.34, 0]])
    W = np.array([[.7, .3, 0], [.7, 0, .3], [.7, .3, 0], [.6, .4, 0]])
    reach = {"left": np.array([-1, -1, .2, -1])}
    got = grown_coat.hold_bodice(V, W, reach, body, 1)
    np.testing.assert_allclose(got[:2], [[1, 0, 0], [1, 0, 0]])
    np.testing.assert_array_equal(got[2:], W[2:])
    np.testing.assert_allclose(got.sum(1), 1)
    np.testing.assert_allclose(grown_coat.hold_bodice(V, W, reach, body, 0), W)


@pytest.mark.parametrize("value", [[True, 0], [0], [0, -.1], [0, .07], "wide", [float("nan"), 0]])
def test_bad_clearance(tmp_path, value):
    p = tmp_path / "outfit.yaml"
    p.write_text(yaml.safe_dump(dict(version=1, leg_clearance=value)))
    with pytest.raises(ManifestError, match="leg_clearance"):
        outfit.load(str(p))


@pytest.mark.parametrize("version", [0, 1])
def test_leg_colliders_stay_off_wings_in_a_mixed_outfit(version):
    from lumina_compiler.part_swap import _garment_springs

    app = SimpleNamespace(doc={"nodes": [{}, {}]})
    chains = [dict(name=name, joints=[name], parent="hips", drag=.4,
                   gravity_power=.2, stiffness=1., hit_radius=.01) for name in ("tail", "wing")]
    chains[1]["leg_collision"] = False
    garment = SimpleNamespace(doc={
        "nodes": [{"name": "tail"}, {"name": "wing"}],
        "extras": {"lumina_chains": chains, "lumina_colliders": [
            dict(bone="leftUpperLeg", at=[0, 0, 0], radius=.1)]}})
    _garment_springs(app, {"version": version}, garment, [np.eye(4), np.eye(4)],
                     np.eye(4), {"hips": 0, "leftUpperLeg": 1})
    ext = app.doc["extensions"]
    groups = (ext["VRMC_springBone"]["springs"] if version else
              ext["VRM"]["secondaryAnimation"]["boneGroups"])
    assert [g["colliderGroups"] for g in groups] == [[0], []]


def test_hold_requires_a_closed_gown(tmp_path):
    art = tmp_path / "front.png"
    art.touch()
    p = tmp_path / "outfit.yaml"
    coat = dict(kind="coat", name="robe", words="blue robe", grown=True, closed=True, bodice_hold=.85)
    recipe = dict(version=1, character="base", art={"front": art.name}, pieces=[coat], leg_clearance=[-.02, .01])
    p.write_text(yaml.safe_dump(recipe))
    assert outfit.load(str(p))["pieces"][0]["bodice_hold"] == .85
    for invalid in [dict(bodice_hold=True), dict(bodice_hold=1.1), dict(closed=False), dict(panels=.35)]:
        recipe["pieces"] = [{**coat, **invalid}]
        p.write_text(yaml.safe_dump(recipe))
        with pytest.raises(ManifestError, match="bodice_hold"):
            outfit.load(str(p))


def test_clearance_tapers_to_knee_then_stays_constant(tmp_path):
    from lumina_compiler import drawn_garment as dg
    from lumina_compiler.gltf_io import Gltf
    from test_drawn_garment import FakeBody, tube

    body = FakeBody()
    for bone, y in [("leftLowerLeg", .5), ("leftFoot", .1)]:
        body.joints.append(bone)
        body.rest[bone] = np.array([.1, y, 0])
    body.D = np.tile(np.eye(4), (len(body.joints), 1, 1))
    v, f = tube((0, 1.2, 0), (0, .5, 0), .2, 40, 40)
    weights = np.zeros((len(v), len(body.joints)))
    weights[:, 0] = 1
    nodes, weights = dg.hang(v, weights, body.joints, .98, np.zeros(3))
    piece = dict(name="coat", V=v, F=f, W=weights, nodes=nodes, colour=(50, 20, 20))
    out = tmp_path / "coat.glb"
    dg.write(out, [piece], body, leg_clearance=(.01, .02))
    colliders = Gltf.load(str(out)).doc["extras"]["lumina_colliders"]
    radii = [c["radius"] for c in colliders]
    assert len(radii) == 12
    assert radii[0] == pytest.approx(.108 - .008 * .12, abs=.00005)
    assert radii[6] == pytest.approx(.098 - .018 * .12, abs=.00005)
