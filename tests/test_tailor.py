# SPDX-License-Identifier: MPL-2.0
"""Topology, seam and joint tests without private artwork."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/parts'))
from tailor import build, validate
from tailor_cape import cape
from lumina_compiler.gltf_io import Gltf


def mannequin(scale=1):
    points = dict(hips=(0, 1, 0), spine=(0, 1.1, 0), chest=(0, 1.21, 0),
                  upperChest=(0, 1.32, 0), neck=(0, 1.43, 0))
    for side, sign in (('left', 1), ('right', -1)):
        for joint, x, y in [('UpperLeg', .08, .96), ('LowerLeg', .064, .57),
                            ('Foot', .05, .12), ('UpperArm', .14, 1.4),
                            ('LowerArm', .36, 1.4), ('Hand', .59, 1.4)]:
            points[side+joint] = (sign*x, y, 0)
    world = np.repeat(np.eye(4)[None], len(points), axis=0)
    world[:, :3, 3] = scale*np.array(list(points.values()))
    return dict(joints=list(points), Wj=world)


@pytest.mark.parametrize('bad', [None, {}, {'foo': {}}, {'shirt': None}, {'belt': {'length': .9}},
                                {'trousers': {'ease': True}}, {'trousers': {'cuff': .4}},
                                {'sleeves': {'length': float('nan')}}])
def test_ranges(bad):
    with pytest.raises(ValueError):
        validate(bad)


def streams(g, i):
    p = g.doc['meshes'][i]['primitives'][0]
    a = {k:g.read_accessor(v) for k,v in p['attributes'].items()}
    f = g.read_accessor(p['indices']).reshape(-1, 3)
    assert f.max() < len(a['POSITION'])
    assert np.isfinite(a['POSITION']).all()
    np.testing.assert_allclose(np.linalg.norm(a['NORMAL'], axis=1), 1, atol=1e-6)
    assert a['WEIGHTS_0'].min() >= 0
    np.testing.assert_allclose(a['WEIGHTS_0'].sum(1), 1, atol=1e-6)
    assert a['JOINTS_0'].max() < len(g.doc['skins'][0]['joints'])
    assert a['TEXCOORD_0'].min() >= 0 and a['TEXCOORD_0'].max() <= 1
    return a, f


def test_shared_topology_and_rigid_layers():
    layers = dict(trousers={}, shirt={}, belt={}, sleeves={}, boots={}, plate={}, coat={})
    a = Gltf.from_bytes(build(mannequin(), layers))
    layers['trousers'].update(ease=1.2, cuff=.33)
    b = Gltf.from_bytes(build(mannequin(.85), layers))
    for i, kind in enumerate(layers):
        first, faces = streams(a, i)
        second, other = streams(b, i)
        np.testing.assert_array_equal(faces, other)
        np.testing.assert_array_equal(first['TEXCOORD_0'], second['TEXCOORD_0'])
        if kind in ('belt', 'plate'):
            assert len(np.unique(first['JOINTS_0'][first['WEIGHTS_0'] > 0])) == 1
        if kind == 'trousers':
            left, right = np.split(first['POSITION'], 2)
            for half in (left, right):
                np.testing.assert_allclose(half[51:68], half[68:85])
            np.testing.assert_allclose(left[84:93], right[84:93], atol=1e-6)
            for panel, side in enumerate(('left', 'right')):
                joints = np.split(first['JOINTS_0'], 2)[panel]
                weights = np.split(first['WEIGHTS_0'], 2)[panel]
                used = {a.doc['nodes'][j]['name'] for j in joints[weights > 0]}
                assert used == {'hips', side+'UpperLeg', side+'LowerLeg'}


def test_cape_bind_pose():
    data, chains = cape()
    g = Gltf.from_bytes(data)
    streams(g, 0)
    skin = g.doc['skins'][0]
    names = [g.doc['nodes'][j]['name'] for j in skin['joints']]
    assert names[1:] == chains[0]['joints']
    world = g.node_world_matrices()
    for node, ibm in zip(skin['joints'], g.read_accessor(skin['inverseBindMatrices'])):
        np.testing.assert_allclose(world[node] @ ibm.reshape(4, 4).T, np.eye(4), atol=1e-6)


def test_armour_and_panel_transfer(tmp_path):
    from PIL import Image
    from panel_paint import paint

    source = Image.new('RGB', (16, 16), 'red')
    panel = dict(rows=[[0, 0, 1, 14], [1, 15, 1, 14]])
    tex = paint(source, [panel], '#000000', 32)
    assert tex.getpixel((8, 8)) == (255, 0, 0)
    assert tex.getpixel((24, 8)) == (0, 0, 0)
    tex.save(tmp_path/'cloth.png')
    layers = dict(coat=dict(texture='cloth.png', collar=.19, opening=.33, length=1.32),
                  sleeves=dict(cuff=1.18), pauldrons={}, bracers={})
    g = Gltf.from_bytes(build(mannequin(), layers, tmp_path))
    assert g.image_bytes(0)[0] == (tmp_path/'cloth.png').read_bytes()
    for index, bone in [(2, 'UpperArm'), (3, 'LowerArm')]:
        a, _ = streams(g, index)
        for side, joints in zip(('left','right'), np.split(a['JOINTS_0'], 2)):
            assert {g.doc['nodes'][int(j)]['name'] for j in joints[:,0]} == {side+bone}


def test_mask_bounds():
    from PIL import Image
    from tailor_mask import shell

    image = Image.new('RGB', (32, 32), 'black')
    rows = [[.09,-.065,0,0,0,31],[.02,-.04,-.02,31,10,20]]
    g = Gltf.from_bytes(shell(image, rows, .11, .12))
    assert 'skins' not in g.doc
    with pytest.raises(ValueError):
        shell(image, rows, .11, .05)


def test_collar_flares_without_changing_panel_layout():
    def rim(flare):
        g = Gltf.from_bytes(build(mannequin(), dict(coat=dict(collar=.16, flare=flare))))
        return streams(g, 0)[0]['POSITION']
    straight, flared = rim(0), rim(1)
    np.testing.assert_array_equal(straight[33:], flared[33:])
    assert abs(flared[0, 0]) > abs(straight[0, 0])
    assert flared[0, 1] < straight[0, 1]
    with pytest.raises(ValueError):
        validate(dict(coat=dict(flare=1.01)))


def test_fold_and_mask_relief_preserve_edges():
    from PIL import Image
    from tailor_mask import shell

    def coat(folds):
        return streams(Gltf.from_bytes(build(mannequin(), dict(coat=dict(folds=folds)))), 0)
    flat, f = coat(0)
    folded, f2 = coat(1)
    np.testing.assert_array_equal(f, f2)
    np.testing.assert_array_equal(flat['TEXCOORD_0'], folded['TEXCOORD_0'])
    np.testing.assert_array_equal(flat['POSITION'][:132], folded['POSITION'][:132])
    assert not np.allclose(flat['POSITION'][-33:], folded['POSITION'][-33:])
    rows = [[.09,-.065,0,0,0,31],[.02,-.04,-.02,31,10,20]]
    def xyz(offsets):
        g = Gltf.from_bytes(shell(Image.new('RGB',(32,32)),rows,.11,.12,offsets))
        return g.read_accessor(g.doc['meshes'][0]['primitives'][0]['attributes']['POSITION'])
    diff = xyz([.009,0])-xyz(None)
    np.testing.assert_allclose(diff[[0,16]], 0)
    assert diff[8,2] == pytest.approx(.009, abs=1e-7)
    with pytest.raises(ValueError):
        xyz([.09,0])


def test_medial_boot_clearance():
    b = mannequin()
    # Narrow ankle spacing exercises the inside toe and shaft.
    for side, sign in [('left',1),('right',-1)]:
        b['Wj'][b['joints'].index(side+'Foot'),0,3] = .043*sign
    a, _ = streams(Gltf.from_bytes(build(b, dict(boots={}))),0)
    left, right = np.split(a['POSITION'],2)
    assert left[:,0].min() > .002 and right[:,0].max() < -.002


def test_body_fit_uses_skin_not_just_height():
    b = mannequin()
    theta = np.arange(48)*np.pi/24
    b['P'] = np.stack([.095*np.cos(theta), np.full_like(theta,1.172),
                       .07*np.sin(theta)+.014], axis=1)
    b['W'] = np.zeros((48,len(b['joints'])))
    b['W'][:,b['joints'].index('spine')] = 1

    def waist(fit):
        g = Gltf.from_bytes(build(b,dict(shirt=dict(fit=fit))))
        attrs, faces = streams(g,0)
        return attrs['POSITION'][132:165], attrs['TEXCOORD_0'], faces

    loose, uv, faces = waist(0)
    snug, uv2, faces2 = waist(1)
    assert .204 < np.ptp(snug[:,0]) < .215
    assert np.ptp(snug[:,2]) < np.ptp(loose[:,2])
    np.testing.assert_array_equal(uv,uv2)
    np.testing.assert_array_equal(faces,faces2)
    np.testing.assert_allclose(waist(.5)[0], (loose+snug)/2, atol=1e-6)
    b['P'][:,0] *= 1.25
    assert np.ptp(waist(1)[0][:,0]) > np.ptp(snug[:,0])
    with pytest.raises(ValueError):
        build(mannequin(), dict(shirt=dict(fit=1)))
    with pytest.raises(ValueError):
        validate(dict(shirt=dict(fit=1.1)))


@pytest.mark.parametrize("split", ["none", "left", "right", "both"])
def test_skirt_panels(split):
    base = mannequin()
    config = dict(split=split, length=1.04, flare=.8)
    a, f = streams(Gltf.from_bytes(build(base, {"skirt": config})), 0)
    panels = 2 if split == "both" else 1
    assert len(f) == panels * 48 * 20 * 2
    v = a["POSITION"].reshape(panels, 21, 49, 3)
    np.testing.assert_allclose(v[0, 0, 0], v[-1, 0, -1], atol=1e-6)
    assert (np.linalg.norm(v[0, -1, 0]-v[-1, -1, -1]) > .02) == (split != "none")
    with pytest.raises(ValueError, match="springs"):
        build(base, {"skirt": dict(config, flow=.6)})
    base["springs"] = {"spring:J_Sec_"+s+"_Skirt"+k: np.eye(4)
                       for s in "LR" for k in ("Front", "Side", "Back")}
    b, _ = streams(Gltf.from_bytes(build(base, {"skirt": dict(config, flow=.6)})), 0)
    np.testing.assert_array_equal(a["POSITION"], b["POSITION"])
    used = set(b["JOINTS_0"][b["WEIGHTS_0"] > 0])
    assert set(range(len(base["joints"]), len(base["joints"])+6)) <= used


@pytest.mark.parametrize("bad", [{"flow": 1.1}, {"split": "center"}, {"length": .1}])
def test_skirt_limits(bad):
    with pytest.raises(ValueError):
        validate({"skirt": bad})


def test_rear_transfer_and_enamel():
    from PIL import Image
    from panel_paint import paint
    from armor_paint import enamel

    rows = [[0, 0, 1, 14], [1, 15, 1, 14]]
    panel = dict(rows=rows, back_rows=rows)
    front = Image.new("RGB", (16, 16), "red")
    rear = Image.new("RGB", (16, 16), "blue")
    with pytest.raises(ValueError, match="back image"):
        paint(front, [panel], "#000000", 32)
    tex = paint(front, [panel], "#000000", 32, back=rear)
    assert tex.getpixel((8, 8)) == (255, 0, 0)
    assert tex.getpixel((24, 8)) == (0, 0, 255)
    assert 0 < tex.getpixel((0, 8))[0] < 255
    for kind in ("plate", "pauldrons", "bracers"):
        rgb = np.asarray(enamel(kind, size=128))
        assert rgb.shape == (128, 128, 3)
        assert (rgb == [216, 175, 98]).all(axis=2).any()
        np.testing.assert_array_equal(rgb[:,0], rgb[:,-1])


def test_short_boot_and_skirt_drive():
    base = mannequin()
    def mesh(kind, **kwargs):
        return streams(Gltf.from_bytes(build(base, {kind: kwargs})), 0)[0]
    tall = mesh("boots")["POSITION"]
    short = mesh("boots", shaft=.31, toe=.9)["POSITION"]
    assert short[:,1].max() < tall[:,1].max()
    assert short[:,2].max() < tall[:,2].max()
    assert short[:,1].min() == tall[:,1].min()
    static, driven = mesh("skirt"), mesh("skirt", follow=.54)
    np.testing.assert_array_equal(static["POSITION"], driven["POSITION"])
    assert driven["WEIGHTS_0"][:,1].sum() > static["WEIGHTS_0"][:,1].sum()
    for bad in ({"boots":{"shaft":0}}, {"boots":{"toe":1.2}}, {"skirt":{"follow":-1}}):
        with pytest.raises(ValueError):
            validate(bad)


@pytest.mark.parametrize("style", ["armored","heel","sandal"])
def test_footwear_styles(style):
    plain, _ = streams(Gltf.from_bytes(build(mannequin(), {"boots":{}})), 0)
    styled, _ = streams(Gltf.from_bytes(build(mannequin(), {"boots":{"style":style}})), 0)
    assert not np.array_equal(styled["POSITION"], plain["POSITION"])
    assert styled["POSITION"][:,1].min() == pytest.approx(plain["POSITION"][:,1].min())


def test_knee_weights_and_coverage_guards():
    for bad in [{"trousers":{"cover_legs":True}},
                {"trousers":{"cover_legs":True}, "boots":{"style":"sandal"}},
                {"boots":{"style":"unsupported"}}, {"skirt":{"knee":1.2}}]:
        with pytest.raises(ValueError):
            validate(bad)
    base = mannequin()
    base["springs"] = {"spring:J_Sec_"+s+"_Skirt"+k: np.eye(4)
                       for s in "LR" for k in ("Front", "Side", "Back")}
    mesh = Gltf.from_bytes(build(base, {"skirt":{"knee":.88,"follow":.85,"flow":.5}}))
    a, _ = streams(mesh, 0)
    for side in ("left","right"):
        assert base["joints"].index(side+"LowerLeg") in a["JOINTS_0"][a["WEIGHTS_0"]>0]


def test_assemble_covered_legs(tmp_path):
    from assemble import assemble
    from lumina_compiler.part_swap import compose_source
    from lumina_compiler.schemas import load_character_manifest
    import yaml
    base = Path(__file__).resolve().parents[1]/"project/samples/raw/vroid/Sendagaya_Shino.vrm"
    if not base.is_file():
        pytest.skip("local VRoid sample missing")
    actor = tmp_path/"base.yaml"
    actor.write_text(yaml.safe_dump(dict(version=1,id="study",base_body=str(base),
                                        hide_materials="Hair_02$",face_shape={"lid_opening":-.12})))
    pattern = tmp_path/"pattern.yaml"
    pattern.write_text("trousers: {cover_legs: true}\nboots: {}")
    out = tmp_path/"study"
    assemble(actor,pattern,out,draft=True)
    m = load_character_manifest(str(out/"actor.yaml"))
    assert "Hair_02$" in m["hide_materials"] and m["face_shape"]["lid_opening"] == -.12
    src = Gltf.load(str(base))
    fitted,_ = compose_source(src,m)
    def body_count(g):
        return sum(g.doc["accessors"][p["indices"]]["count"] for mesh in g.doc["meshes"]
                   for p in mesh["primitives"] if "Body_00_SKIN" in g.doc["materials"][p["material"]]["name"])
    assert 0 < body_count(fitted) < body_count(src)
