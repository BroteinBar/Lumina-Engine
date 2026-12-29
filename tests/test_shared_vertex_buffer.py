# SPDX-License-Identifier: MPL-2.0
"""Primitives that share one vertex buffer (UniVRM / VRoid exports) are compacted on read: each keeps
only the vertices its own triangles use, with morph targets remapped alike. Without this every
primitive carried (and the compiled model wrote) the whole mesh: a VRoid base came out at ~30x its
real vertex count."""
from __future__ import annotations

import numpy as np

from lumina_compiler.gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, GlbBuilder, Gltf
from lumina_compiler.mesh_pipeline import read_mesh


def _shared_buffer_mesh(tmp_path, distinct_materials=True):
    b = GlbBuilder()
    pos = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [5, 0, 0], [6, 0, 0], [5, 1, 0], [9, 9, 9]], np.float32)
    nrm = np.tile([0, 0, 1], (len(pos), 1)).astype(np.float32)
    delta = (np.arange(len(pos) * 3, dtype=np.float32).reshape(-1, 3)) * 0.01     # a distinct morph per vertex
    a_pos = b.add_accessor(pos, ARRAY_BUFFER, with_bounds=True)
    a_nrm = b.add_accessor(nrm, ARRAY_BUFFER)
    a_dt = b.add_accessor(delta, ARRAY_BUFFER, with_bounds=True)
    prims = []
    for k, tri in enumerate(([0, 1, 2], [3, 4, 5])):        # vertex 6 is used by neither
        prims.append({"attributes": {"POSITION": a_pos, "NORMAL": a_nrm}, "mode": 4,
                      "indices": b.add_accessor(np.array(tri, np.uint32), ELEMENT_ARRAY_BUFFER),
                      "targets": [{"POSITION": a_dt}], "material": k if distinct_materials else 0})
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": prims}], "materials": [{"name": "m0"}, {"name": "m1"}]}
    p = tmp_path / "shared.glb"
    p.write_bytes(b.finish(doc))
    return Gltf.load(str(p)), pos, delta


def test_primitives_sharing_a_buffer_keep_only_their_own_vertices(tmp_path):
    g, pos, delta = _shared_buffer_mesh(tmp_path, distinct_materials=True)
    prims = read_mesh(g, 0)
    assert [len(p.attrs["POSITION"]) for p in prims] == [3, 3]
    for p, used in zip(prims, ([0, 1, 2], [3, 4, 5])):
        assert p.tris.max() < 3
        # same triangle positions as the source, and each morph delta still belongs to its vertex
        assert np.allclose(p.attrs["POSITION"][p.tris[0]], pos[used])
        assert np.allclose(p.targets[0]["POSITION"][p.tris[0]], delta[used])


def test_primitives_with_one_material_merge_into_one_surface(tmp_path):
    """UniVRM splits a hair mesh into ~100 primitives of one material; they become one surface
    (one draw call plus its outline instead of a hundred), with every triangle and morph kept."""
    g, pos, delta = _shared_buffer_mesh(tmp_path, distinct_materials=False)
    prims = read_mesh(g, 0)
    assert len(prims) == 1
    p = prims[0]
    assert len(p.tris) == 2 and len(p.attrs["POSITION"]) == 6           # 6 used vertices, 2 triangles
    for tri, used in zip(p.tris, ([0, 1, 2], [3, 4, 5])):
        assert np.allclose(p.attrs["POSITION"][tri], pos[used])
        assert np.allclose(p.targets[0]["POSITION"][tri], delta[used])
