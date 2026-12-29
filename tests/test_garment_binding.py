# SPDX-License-Identifier: MPL-2.0
"""Fixture-only fitted garment tests. No external art or downloaded bases required."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

from lumina_compiler.gltf_io import Gltf, encode_glb
from lumina_compiler.part_swap import compose_source
from lumina_compiler.schemas import ManifestError, load_character_manifest
from lumina_compiler.vrm_parser import parse_vrm
from vrm_fixtures import build_vrm


def assemble(folder, mapping, version=1):
    base = Gltf.from_bytes(build_vrm(version))
    (folder / "base.vrm").write_bytes(encode_glb(base.doc, base.bin))
    donor = Gltf.from_bytes(build_vrm())
    # Reuse fixture primitives with the fitter's humanoid joint naming convention.
    for j in donor.doc["skins"][0]["joints"]:
        node = donor.doc["nodes"][j]
        node["name"] = node["name"][2:] if not node["name"].startswith("J_Sec_") else "head"
    (folder / "parts.glb").write_bytes(encode_glb(donor.doc, donor.bin))
    recipe = {"version": 1, "id": "test", "source": "base.vrm", "garments": ["parts.glb"]}
    if mapping is not None:
        recipe["rigid_garments"] = mapping
    path = folder / "character.yaml"
    path.write_text(yaml.safe_dump(recipe))
    return compose_source(base, load_character_manifest(str(path)))


@pytest.mark.parametrize("version", [0, 1])
def test_rigid_garment(tmp_path, version):
    old, _ = assemble(tmp_path, None, version)
    g, report = assemble(tmp_path, {"Body": "spine"}, version)
    assert report["garments"][0]["rigid_garments"] == {"Body": "spine"}
    skin = g.doc["skins"][-1]
    for before, after in zip(old.doc["meshes"][-3:], g.doc["meshes"][-3:]):
        for pa, pb in zip(before["primitives"], after["primitives"]):
            for key, accessor in pb["attributes"].items():
                data = g.read_accessor(accessor)
                if after["name"] == "graft_garment__Body" and key == "WEIGHTS_0":
                    assert np.all(data == [1, 0, 0, 0])
                elif after["name"] == "graft_garment__Body" and key == "JOINTS_0":
                    assert np.all(np.array(skin["joints"])[data[:, 0]] == parse_vrm(g)["humanoid"]["spine"])
                else:
                    np.testing.assert_array_equal(data, old.read_accessor(pa["attributes"][key]))


@pytest.mark.parametrize("mapping", [{"Body": "missing"}, {"missing": "hips"}, ["Body"], {"Body": 1}])
def test_binding_errors(tmp_path, mapping):
    with pytest.raises(ManifestError, match="rigid_garments"):
        assemble(tmp_path, mapping)


def test_probe_cli(tmp_path):
    g, _ = assemble(tmp_path, {"Body": "leftUpperLeg"})
    bones = {k[0].upper() + k[1:]: g.doc["nodes"][i]["name"] for k, i in parse_vrm(g)["humanoid"].items()}
    (tmp_path / "model.glb").write_bytes(encode_glb(g.doc, g.bin))
    (tmp_path / "lumina_rig.json").write_text(json.dumps(
        {"humanoid_bones": bones, "model_file": "model.glb", "character_id": "fixture"}))
    script = Path(__file__).resolve().parents[1] / "scripts/parts/audit_garments.py"
    report = json.loads(subprocess.check_output([sys.executable, str(script), str(tmp_path)]))
    probes = report["garments"][0]["probes"]
    assert probes["LeftUpperLeg"]["max_motion_mm"] > 1
    assert probes["LeftUpperLeg"]["edges_changed_over_20pct"] == 0
    assert probes["RightUpperLeg"]["max_motion_mm"] == 0


@pytest.mark.parametrize("side,sign", [("left", 1), ("right", -1)])
def test_paired_boot_keeps_its_own_ankle_at_midline(side, sign, monkeypatch):
    pytest.importorskip("scipy")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts/parts"))
    from fit_garment import bone_weights

    names = []
    transforms = []
    for prefix, x in [("left", 0.02), ("right", -0.02)]:
        for bone, y, z in [("LowerLeg", .5, 0), ("Foot", .1, 0), ("Toes", .1, .1)]:
            names.append(prefix + bone)
            t = np.eye(4)
            t[:3, 3] = [x, y, z]
            transforms.append(t)
    base = {"joints": names, "Wj": np.array(transforms)}
    transforms = np.tile(np.eye(4), (len(names), 1, 1))
    vertices = np.array([[0, .1, .01], [-sign * .005, .11, 0], [sign * .025, .1, .01]])
    faces = np.array([[0, 1, 2]])
    mixed, _, _ = bone_weights(vertices, faces, base, transforms, None)
    paired, _, _ = bone_weights(vertices, faces, base, transforms, None, pair_side=side)
    opposite = [not name.startswith(side) for name in names]
    assert mixed[:, opposite].sum() > 0
    assert paired[:, opposite].sum() == 0
    np.testing.assert_allclose(paired.sum(axis=1), 1)


def test_fit_template(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts/parts"))
    from fit_recipe import fit_arguments

    library = tmp_path / "library"
    library.mkdir()
    (library / "standard.glb").touch()
    (library / "shoe.yaml").write_text("version: 1\nmesh: standard.glb\nflags: [pair, over]\nclear: 0.01\n")
    for name in ("base", "figure", "mask", "names", "front", "custom.glb"):
        (tmp_path / name).touch()
    recipe = dict(version=1, base="base", figure="figure", mask="mask", names="names", layers=[
        dict(name="shoes", template="library/shoe.yaml", front="front"),
        dict(name="covers", template="library/shoe.yaml", front="front", mesh="custom.glb", clear=0.03)])
    path = tmp_path / "recipe.yaml"
    path.write_text(yaml.safe_dump(recipe))
    args = fit_arguments(path)
    assert f"shoes={library}/standard.glb:{tmp_path}/front" in args
    assert f"covers={tmp_path}/custom.glb:{tmp_path}/front" in args
    assert "shoes=0.01" in args and "covers=0.03" in args and args.count("--pair") == 2
    recipe["layers"][1]["flags"] = ["unrecognised"]
    path.write_text(yaml.safe_dump(recipe))
    with pytest.raises(ValueError, match="flags"):
        fit_arguments(path)


def test_recipe_and_sheet(tmp_path):
    assemble(tmp_path, {"Body": "hips"})
    script = Path(__file__).resolve().parents[1] / "scripts/parts/audit_garments.py"
    sheet = tmp_path / "probes.png"
    report = json.loads(subprocess.check_output([sys.executable, str(script), str(tmp_path / "character.yaml"),
                                                 "--sheet", str(sheet)]))
    assert sheet.read_bytes().startswith(b"\x89PNG")
    assert report["garments"][0]["probes"]["LeftUpperLeg"]["max_motion_mm"] == 0


def test_garment_metal_profile(tmp_path):
    from lumina_compiler.material_classifier import classify
    assemble(tmp_path, None)
    path = tmp_path / "parts.glb"
    donor = Gltf.load(str(path))
    for mat in donor.doc["materials"]:
        mat["extras"] = {"lumina_profile": "metal"}
    path.write_bytes(encode_glb(donor.doc, donor.bin))
    recipe = load_character_manifest(str(tmp_path / "character.yaml"))
    result, _ = compose_source(Gltf.load(str(tmp_path / "base.vrm")), recipe)
    parts = [m["name"] for m in result.doc["materials"] if m["name"].startswith("graft_garment__")]
    assert parts and all(classify(name, recipe["material_profiles"]) == "metal" for name in parts)
