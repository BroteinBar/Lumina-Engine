# SPDX-License-Identifier: MPL-2.0
"""Skinned attachments (hair, capes) keep their skin: joints, weights and inverse bind matrices.
Without the inverse bind matrices every joint binds at the origin and the mesh collapses toward the
bones' rest positions (hair strands pulled into spikes)."""
from __future__ import annotations

import glob
import os

import numpy as np
import pytest

from lumina_compiler.attachment_compiler import compile_attachment
from lumina_compiler.gltf_io import Gltf

HERE = os.path.dirname(os.path.abspath(__file__))
HAIR = sorted(glob.glob(os.path.join(os.path.dirname(HERE), "project", "samples", "raw", "hair", "*.glb")))


@pytest.mark.skipif(not HAIR, reason="no extracted hair sources (scripts/hair/extract_vrm_hair.py)")
def test_skinned_attachment_keeps_inverse_bind_matrices(tmp_path):
    src = HAIR[0]
    compile_attachment(src, attachment_id="skin_check", slot="head", bone="head", out_dir=str(tmp_path / "a"),
                       log=lambda *_: None)
    a, b = Gltf.load(src), Gltf.load(str(tmp_path / "a" / "attachment.glb"))
    assert len(a.doc["skins"]) == len(b.doc["skins"])
    for sa, sb in zip(a.doc["skins"], b.doc["skins"]):
        assert "inverseBindMatrices" in sb
        assert sa["joints"] == sb["joints"]
        assert np.allclose(a.read_accessor(sa["inverseBindMatrices"]), b.read_accessor(sb["inverseBindMatrices"]), atol=1e-6)
    pa = a.doc["meshes"][0]["primitives"][0]["attributes"]
    pb = b.doc["meshes"][0]["primitives"][0]["attributes"]
    assert "JOINTS_0" in pb and "WEIGHTS_0" in pb
    assert np.array_equal(a.read_accessor(pa["JOINTS_0"]).astype(int), b.read_accessor(pb["JOINTS_0"]).astype(int))
