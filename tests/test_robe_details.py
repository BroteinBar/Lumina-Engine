# SPDX-License-Identifier: MPL-2.0
"""A closed robe with bell sleeves: what is sleeve is known on the screen, and the sleeve's gold does not run into the skirt."""
import json

import numpy as np
from lumina_compiler import drawn_garment as dg
from lumina_compiler import girth
from lumina_compiler.face_portrait import Bundle
from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder, Gltf

GOLD, BLUE = (216, 189, 120), (20, 28, 78)


def test_the_room_between_patches_takes_the_colour_beside_it():
    atlas = np.full((128, 128, 3), GOLD, np.uint8)
    atlas[32:64, 32:64] = BLUE
    uv = np.array([[.25, .25], [.5, .25], [.5, .5], [.25, .5]])
    got = dg.fill_gaps(atlas, uv, np.array([[0, 1, 2], [0, 2, 3]]))
    assert (np.abs(got.astype(int) - BLUE).max(-1) == 0)[70:, 70:].all()
    assert (got[32:64, 32:64] == atlas[32:64, 32:64]).all()
    lone = dg.fill_gaps(atlas, np.r_[uv, [[.8, .8]] * 3], np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]]))
    assert tuple(lone[102, 102]) == GOLD                      # a face of one plain colour still reads its own


def test_a_skirt_face_that_shares_paint_with_a_sleeves_rim_gets_the_cloths_colour():
    atlas = np.full((100, 100, 3), BLUE, np.uint8)
    atlas[:, 50:56] = GOLD
    V = np.array([[x, y, 0] for y in (0, 1) for x in range(6)], float) * 0.1
    uv = np.c_[V[:, 0] / 0.5 * 0.98 + 0.01, V[:, 1] / 0.1 * 0.9 + 0.05]
    tri = np.array([[i, i + 1, i + 6] for i in range(5)] + [[i + 1, i + 7, i + 6] for i in range(5)])
    baked = {"atlas": atlas, "uv": uv, "tri": tri, "src": np.arange(12)}
    far = dg.off_the_rim(baked, V, np.full(12, 1.0), GOLD, 0.016, own=BLUE)
    at = np.clip((far["uv"][far["tri"]].mean(1) * 100).astype(int), 0, 99)
    assert (atlas[at[:, 1], at[:, 0]] == BLUE).all()
    assert (V[far["src"]][far["tri"]] == V[tri]).all()         # only the paint moved
    assert dg.off_the_rim(baked, V, np.zeros(12), GOLD, 0.016, own=BLUE) is baked      # the rim itself keeps its gold


def test_a_robes_sleeves_are_marked_once(tmp_path):
    b = GlbBuilder()
    P = np.array([[0, .5, 0], [.1, .5, 0], [0, .6, 0], [.4, 1, 0], [.5, 1, 0], [.4, 1.1, 0], [-.4, 1, 0], [-.5, 1, 0], [-.4, 1.1, 0]], np.float32)
    J = np.zeros((9, 4), np.uint16)
    J[3:6, 0], J[6:, 0] = 1, 2
    W = np.tile(np.array([1, 0, 0, 0], np.float32), (9, 1))
    at = {"POSITION": b.add_accessor(P, ARRAY_BUFFER, with_bounds=True), "NORMAL": b.add_accessor(np.tile(np.array([0, 0, 1], np.float32), (9, 1)), ARRAY_BUFFER),
          "TEXCOORD_0": b.add_accessor(P[:, :2].copy(), ARRAY_BUFFER), "JOINTS_0": b.add_accessor(J, ARRAY_BUFFER), "WEIGHTS_0": b.add_accessor(W, ARRAY_BUFFER)}
    ibm = b.add_accessor(np.tile(np.eye(4, dtype=np.float32), (3, 1, 1)).reshape(-1, 16), type_override="MAT4")
    doc = {"asset": {"version": "2.0"}, "nodes": [{"name": "hips"}, {"name": "l"}, {"name": "r"}, {"mesh": 0, "skin": 0}], "skins": [{"joints": [0, 1, 2], "inverseBindMatrices": ibm}],
           "materials": [{"name": "drawn_robe_CLOTH"}], "meshes": [{"primitives": [{"attributes": at, "material": 0, "indices": b.add_accessor(np.arange(9, dtype=np.uint32), ELEMENT_ARRAY_BUFFER)}]}]}
    (tmp_path / "model.glb").write_bytes(b.finish(doc))
    (tmp_path / "lumina_rig.json").write_text(json.dumps({"model_file": "model.glb", "materials": [], "humanoid_bones": {"Hips": "hips", "LeftLowerArm": "l", "RightLowerArm": "r"}}))
    assert girth.mark_sleeves(Bundle(tmp_path))
    g = Gltf.load(str(tmp_path / "model.glb"))
    got = g.read_accessor(g.doc["meshes"][0]["primitives"][0]["attributes"]["TEXCOORD_2"])
    assert got[:, 0].tolist() == [0, 0, 0, 1, 1, 1, 1, 1, 1]
    assert got[3:, 1].tolist() == [1, 1, 1, -1, -1, -1]
    assert not girth.mark_sleeves(Bundle(tmp_path))            # done already
