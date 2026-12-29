# SPDX-License-Identifier: MPL-2.0
from pathlib import Path

import numpy as np
import pytest

from lumina_compiler.gltf_io import Gltf
from lumina_compiler.hair_locks import sweep, validate
from lumina_compiler.part_swap import compose_source
from lumina_compiler.schemas import ManifestError

STYLE = dict(color="#465789", highlight="#ccddee")
LOCK = dict(section="sides", points=[[.5, 2, .5], [1.3, .5, 0], [1, -1, 0]],
            mirror=True, twist=35)


@pytest.mark.parametrize("bad", [dict(points=[]), dict(taper=True), dict(section="hair"),
                                 dict(radius=float("nan")), dict(foo=0), dict(mirror=1),
                                 dict(points=[[0, 1, 0]]*3)])
def test_bad_lock(bad):
    with pytest.raises(ManifestError, match="hair_locks"):
        validate([{**LOCK, **bad}], STYLE)


def test_sweep():
    path, pos, normals, uv, faces = sweep(LOCK, 31, 1)
    np.testing.assert_allclose(path[::5], LOCK["points"], atol=1e-7)
    np.testing.assert_allclose(pos[:, 0], pos[:, -1], atol=1e-7)
    np.testing.assert_allclose(np.linalg.norm(normals, axis=2), 1)
    assert uv.min() > 0 and uv.max() < 1
    tris = faces.reshape(-1, 3)
    a, b, c = pos.reshape(-1, 3)[tris].transpose(1, 0, 2)
    outward = normals.reshape(-1, 3)[tris].mean(1)
    assert (np.sum(np.cross(b-a, c-a)*outward, axis=1) > 0).all()


@pytest.mark.parametrize("name", ["Sendagaya_Shino", "HairSample_Male"])
def test_bound_lock(name):
    path = Path("project/samples/raw/vroid") / (name+".vrm")
    if not path.exists():
        pytest.skip("local VRoid sample unavailable")
    g, report = compose_source(Gltf.load(str(path)), dict(
        scalp_style=STYLE, scalp_sections=["sides", "back", "crown"], hair_locks=[LOCK]))
    assert report["hair_locks"] == {"sides": 2}
    locks = [p for m in g.doc["meshes"] for p in m["primitives"]
             if p.get("extras", {}).get("lumina_lock")]
    assert len(locks) == 2
    for p in locks:
        attrs = {k: g.read_accessor(v) for k, v in p["attributes"].items()}
        np.testing.assert_allclose(attrs["WEIGHTS_0"].sum(1), 1, atol=1e-6)
        assert np.isfinite(attrs["POSITION"]).all()
        assert attrs["JOINTS_0"].shape == attrs["WEIGHTS_0"].shape


def test_curl_keeps_weights_at_same_height():
    from lumina_compiler.hair_locks import bind

    pos = np.array([[0, 1, 0], [0, 0, 0], [0, -1, 0]])
    path = np.array([[1, .3, 0], [-1, .3, 1], [0, -1, 0]])
    joints = np.array([[1, 0, 0, 0], [2, 0, 0, 0], [3, 0, 0, 0]])
    j, w = bind(path, pos, joints, np.tile([1., 0, 0, 0], (3, 1)))
    np.testing.assert_array_equal(j[0], j[1])
    np.testing.assert_allclose(w[0], w[1])
    assert j[2, 0] == 3


@pytest.mark.parametrize("options", [dict(motion="bad"), dict(drag=.2),
                                     dict(motion="spring", collision=1),
                                     dict(motion="spring", stiffness=-1)])
def test_invalid_motion(options):
    with pytest.raises(ManifestError):
        validate([{**LOCK, **options}], STYLE)


def test_independent_springs_and_fixed_fringe():
    path = Path("project/samples/raw/vroid/Sendagaya_Shino.vrm")
    if not path.exists():
        pytest.skip("local VRoid sample unavailable")
    src = Gltf.load(str(path))
    g, _ = compose_source(src, dict(scalp_style=STYLE, hair_locks=[
        dict(LOCK, motion="spring", drag=.72, collision=False),
        dict(LOCK, mirror=False, section="fringe", motion="fixed")]))
    groups = g.doc["extensions"]["VRM"]["secondaryAnimation"]["boneGroups"][-2:]
    assert groups[0]["bones"] != groups[1]["bones"]
    assert all(b["dragForce"] == .72 and not b["colliderGroups"] for b in groups)
    world = g.node_world_matrices()
    for node in g.doc["nodes"]:
        if "skin" not in node:
            continue
        skin = g.doc["skins"][node["skin"]]
        for p in g.doc["meshes"][node["mesh"]]["primitives"]:
            section = p.get("extras", {}).get("lumina_lock")
            if not section:
                continue
            a = p["attributes"]
            j, w = (g.read_accessor(a[key]) for key in ("JOINTS_0", "WEIGHTS_0"))
            np.testing.assert_allclose(w.sum(1), 1, atol=1e-6)
            used = np.unique(j[w > 0])
            assert len(used) == (1 if section == "fringe" else 4)
            matrices = g.read_accessor(skin["inverseBindMatrices"])
            assert len(matrices) == len(skin["joints"])
            for k in used:
                np.testing.assert_allclose(world[skin["joints"][k]] @ matrices[k].reshape(4,4).T,
                                           np.eye(4), atol=1e-5)
