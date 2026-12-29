# SPDX-License-Identifier: MPL-2.0
"""A lower level: the budget is kept, faces and hands are not touched, nothing disappears, and a picture cut into patches is painted again."""
import json
import io

import numpy as np
import pytest
from PIL import Image

from lumina_compiler import levels
from lumina_compiler.gltf_io import Gltf, GlbBuilder
from lumina_compiler.smooth_normals import decode_tangent_space, encode_tangent_space, generate_tangents


def ball(n, radius=0.5, lift=0.0, patches=False):
    """A ball with a picture round it; with patches, every triangle has its own scrap of the picture."""
    u, v = np.meshgrid(np.linspace(0, 1, n + 1), np.linspace(0.02, 0.98, n + 1))
    a, b = u * 2 * np.pi, v * np.pi
    pos = np.stack([np.sin(b) * np.cos(a), np.cos(b), np.sin(b) * np.sin(a)], -1).reshape(-1, 3)
    uv = np.stack([u, v], -1).reshape(-1, 2)
    pos[np.arange(n, len(pos), n + 1)] = pos[np.arange(0, len(pos), n + 1)]
    i = (np.arange(n)[:, None] * (n + 1) + np.arange(n)).reshape(-1)
    tris = np.concatenate([np.stack([i, i + 1, i + n + 1], 1), np.stack([i + 1, i + n + 2, i + n + 1], 1)])
    if patches:
        pos, uv, tris = pos[tris.reshape(-1)], uv[tris.reshape(-1)], np.arange(tris.size).reshape(-1, 3)
    return pos * radius + [0, lift, 0], pos.copy(), uv, tris


def model(parts):
    """parts: name -> (pos, nrm, uv, tris, with face shapes?)"""
    b = GlbBuilder()
    meshes, materials = [], []
    for name, (pos, nrm, uv, tris, shapes) in parts.items():
        t = generate_tangents(pos, nrm, uv, tris)
        joints = np.zeros((len(pos), 4), np.uint8)
        joints[:, 1] = 1
        w = np.clip(pos[:, 1:2] + 0.5, 0, 1)
        at = {"POSITION": b.add_accessor(pos.astype(np.float32)), "NORMAL": b.add_accessor(nrm.astype(np.float32)), "TEXCOORD_0": b.add_accessor(uv.astype(np.float32)),
              "TANGENT": b.add_accessor(t.astype(np.float32)), "TEXCOORD_1": b.add_accessor(encode_tangent_space(nrm, nrm, t).astype(np.float32)),
              "JOINTS_0": b.add_accessor(joints), "WEIGHTS_0": b.add_accessor(np.hstack([w, 1 - w, w * 0, w * 0]).astype(np.float32))}
        p = {"attributes": at, "indices": b.add_accessor(tris.astype(np.uint32).reshape(-1)), "material": len(materials), "mode": 4}
        if shapes:
            p["targets"] = [{"POSITION": b.add_accessor((nrm * 0.01).astype(np.float32))}]
        meshes.append({"name": name, "primitives": [p]})
        materials.append({"name": name})
    return b.finish({"asset": {"version": "2.0"}, "meshes": meshes, "materials": materials, "nodes": [{"mesh": i} for i in range(len(meshes))], "scenes": [{"nodes": list(range(len(meshes)))}], "scene": 0})


def halves(size=256):
    """A picture whose upper half is red and lower half blue."""
    a = np.zeros((size, size, 3), np.uint8)
    a[:size // 2] = (220, 30, 30)
    a[size // 2:] = (30, 30, 220)
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def hero(monkeypatch):
    monkeypatch.setitem(levels.BUDGET, "medium", 9000)
    monkeypatch.setitem(levels.PICTURE, "medium", 128)
    glb = model({"COAT_CLOTH": (*ball(100, patches=True), False), "HAIR": (*ball(70, 0.2, 1.0), False), "FACE_SKIN": (*ball(30, 0.1, 2.0), True), "BODY_SKIN": (*ball(30, 0.3, -1.0), False)})
    rig = {"model_file": "model.glb", "materials": [{"name": n, "slug": n.lower(), "albedo_texture": "textures/%s_albedo.png" % n.lower()} for n in ("COAT_CLOTH", "HAIR", "FACE_SKIN", "BODY_SKIN")]}
    return {"character/lumina_rig.json": json.dumps(rig).encode(), "character/model.glb": glb, **{"character/" + m["albedo_texture"]: halves() for m in rig["materials"]}}


def arrays(files, name):
    g = Gltf.from_bytes(files["character/model.glb"])
    p = next(m for m in g.doc["meshes"] if m["name"] == name)["primitives"][0]
    return {k: g.read_accessor(i) for k, i in p["attributes"].items()}, g.read_accessor(p["indices"]).reshape(-1, 3), p


def test_the_whole_hero_keeps_one_budget_and_the_face_and_hands_are_as_made(hero):
    was = {n: arrays(hero, n) for n in ("FACE_SKIN", "BODY_SKIN")}
    done = levels.reduce(hero, "medium")
    left = {n: len(arrays(hero, n)[1]) for n in ("COAT_CLOTH", "HAIR", "FACE_SKIN", "BODY_SKIN")}
    assert done["triangles"] == sum(left.values()) and 7000 < done["triangles"] <= 9000 and done["strayed_mm"] < 3
    assert left["COAT_CLOTH"] >= levels.WHOLE and left["HAIR"] >= levels.WHOLE
    for n, (at, tris, _) in was.items():
        now, t, p = arrays(hero, n)
        assert np.array_equal(t, tris) and all(np.array_equal(now[k], at[k]) for k in at) and ("targets" in p) == (n == "FACE_SKIN")


def test_what_is_left_has_its_bones_and_its_outline(hero):
    levels.reduce(hero, "medium")
    for n, middle in (("COAT_CLOTH", 0.0), ("HAIR", 1.0)):
        at, _, _ = arrays(hero, n)
        pos, nrm = at["POSITION"], at["NORMAL"]
        assert np.allclose(at["WEIGHTS_0"][:, 0], np.clip(pos[:, 1] + 0.5, 0, 1), atol=1e-6)
        out = decode_tangent_space(at["TEXCOORD_1"], nrm, at["TANGENT"])
        assert np.einsum("ij,ij->i", out, (pos - [0, middle, 0]) / np.linalg.norm(pos - [0, middle, 0], axis=1)[:, None]).min() > 0.999


def test_a_picture_in_scraps_is_laid_out_again_and_painted_the_same(hero):
    levels.reduce(hero, "medium")
    rig = json.loads(hero["character/lumina_rig.json"])
    coat, hair = rig["materials"][0]["albedo_texture"], rig["materials"][1]["albedo_texture"]
    assert coat != "textures/coat_cloth_albedo.png" and "character/textures/coat_cloth_albedo.png" not in hero     # the old one is not shipped
    assert hair == "textures/hair_albedo.png"                                                                      # a whole picture is left alone
    im = np.asarray(Image.open(io.BytesIO(hero["character/" + coat])))
    assert im.shape[:2] == (128, 128)
    at, tris, _ = arrays(hero, "COAT_CLOTH")
    y, uv = at["POSITION"][tris].mean(1)[:, 1], at["TEXCOORD_0"][tris].mean(1)
    seen = im[(uv[:, 1] * 128).astype(int), (uv[:, 0] * 128).astype(int)]
    sure = np.abs(y) > 0.06
    assert ((seen[:, 0] > seen[:, 2]) == (y > 0))[sure].mean() > 0.995


def test_the_same_hero_twice_is_the_same_to_the_byte(hero):
    a, b = dict(hero), dict(hero)
    levels.reduce(a, "medium")
    levels.reduce(b, "medium")
    assert a == b


def test_a_hero_already_light_enough_is_left_alone(hero, monkeypatch):
    monkeypatch.setitem(levels.BUDGET, "medium", 10 ** 6)
    was = dict(hero)
    assert levels.reduce(hero, "medium")["strayed_mm"] == 0 and hero == was


def test_a_thing_too_small_to_matter_is_still_there(hero, monkeypatch):
    monkeypatch.setitem(levels.BUDGET, "medium", 10)       # more than can be given
    levels.reduce(hero, "medium")
    assert all(len(arrays(hero, n)[1]) >= levels.WHOLE // 2 for n in ("COAT_CLOTH", "HAIR"))


def test_a_small_picture_is_not_painted_larger_than_it_was(hero):
    hero["character/textures/coat_cloth_albedo.png"] = halves(64)
    levels.reduce(hero, "medium")
    rig = json.loads(hero["character/lumina_rig.json"])
    coat = next(m for m in rig["materials"] if m["name"] == "COAT_CLOTH")["albedo_texture"]
    assert max(Image.open(io.BytesIO(hero["character/" + coat])).size) == 64


def with_picture():
    g = Gltf.from_bytes(model({"HIDE": (*ball(12), False)}))
    b = halves()
    at = len(g.bin) + (-len(g.bin) % 4)
    g.doc["bufferViews"].append({"buffer": 0, "byteOffset": at, "byteLength": len(b)})
    g.doc.update(images=[{"mimeType": "image/png", "bufferView": len(g.doc["bufferViews"]) - 1}], textures=[{"source": 0}])
    g.doc["materials"][0]["pbrMetallicRoughness"] = {"baseColorTexture": {"index": 0}, "roughnessFactor": 1.0}
    data = bytes(g.bin).ljust(at, b"\0") + b
    g.doc["buffers"] = [{"byteLength": len(data)}]
    return levels.encode_glb(g.doc, data), len(b)


def test_a_model_leaves_out_the_picture_that_lies_beside_it():
    glb, picture = with_picture()
    out = levels.without_pictures(glb, {"HIDE"})
    a, b = Gltf.from_bytes(glb), Gltf.from_bytes(out)
    assert "images" not in b.doc and b.doc["materials"][0]["pbrMetallicRoughness"] == {"roughnessFactor": 1.0} and len(glb) - len(out) >= picture
    for k, i in a.doc["meshes"][0]["primitives"][0]["attributes"].items():
        assert np.array_equal(a.read_accessor(i), b.read_accessor(b.doc["meshes"][0]["primitives"][0]["attributes"][k]))
    assert levels.without_pictures(glb, set()) == glb          # a picture that lies nowhere else stays in
