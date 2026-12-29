# SPDX-License-Identifier: MPL-2.0
"""Rest measurements, shape controls and binding invariants on both VRM conventions."""
import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from lumina_compiler.anatomy import BodyShape, cross_section, measure_body
from lumina_compiler.cli import main
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.part_swap import DocAppender, apply_proportions
from lumina_compiler.schemas import ManifestError, load_character_manifest
from lumina_compiler.vrm_parser import parse_vrm
from vrm_fixtures import build_vrm


def test_skin_sections_ignore_clothing():
    g = Gltf.from_bytes(build_vrm())
    m = measure_body(g)
    assert m["skin_materials"] == ["Body_00_SKIN"]
    assert m["sections"]["waist"]["skin"] == {"width_m": .24, "depth_m": .16}
    m = measure_body(g, [{"match": "Body", "profile": "cloth"}])
    assert m["sections"]["waist"]["skin"] is None
    assert cross_section(np.empty((0, 3, 3)), .4) is None


@pytest.mark.parametrize("version", [0, 1])
def test_shape_preserves_binds_and_ground(version):
    g = Gltf.from_bytes(build_vrm(version))
    app = DocAppender(g)
    before = measure_body(g)
    report = apply_proportions(app, parse_vrm(g), arm_length_scale=1.1, leg_length_scale=1.08,
                               hip_scale=1.05, waist_scale=.9, chest_scale=1.07)
    shaped = app.gltf()
    after = measure_body(shaped)
    assert after["floor_y_m"] == before["floor_y_m"]
    assert after["geometry_height_m"] == pytest.approx(report["height_after"], abs=1e-4)
    for key, values in after["segments_m"].items():
        expected = 1.1 if "Arm" in key else 1.08
        for side, value in values.items():
            assert value / before["segments_m"][key][side] == pytest.approx(expected, abs=.001)
    world = shaped.node_world_matrices()
    for skin in shaped.doc["skins"]:
        inv = shaped.read_accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4)
        for j, m in zip(skin["joints"], inv):
            np.testing.assert_allclose(world[j] @ m.T, np.eye(4), atol=1e-5)
    for mesh in shaped.doc["meshes"]:
        for prim in mesh["primitives"]:
            normals = shaped.read_accessor(prim["attributes"]["NORMAL"])
            np.testing.assert_allclose(np.linalg.norm(normals, axis=1), 1, atol=1e-5)


def test_measure_recipe(vrm1_tree, capsys):
    p = Path(vrm1_tree)
    recipe = yaml.safe_load(p.read_text())
    recipe["proportions"] = dict(height_m=1.76, shoulder_scale=1.03, head_scale=.98,
                                 arm_length_scale=.95, leg_length_scale=1.1)
    p.write_text(yaml.safe_dump(recipe))
    sheet = p.with_suffix(".png")
    assert main(["measure-body", str(p), "--sheet", str(sheet)]) == 0
    assert sheet.read_bytes().startswith(b"\x89PNG")
    m = json.loads(capsys.readouterr().out)
    assert m["assembled"]["geometry_height_m"] == pytest.approx(1.76, abs=1e-4)
    assert m["assembled"]["floor_y_m"] == m["base"]["floor_y_m"]


@pytest.mark.parametrize("invalid", [False, 1.5, .4, None, "auto", float("nan")])
def test_invalid_scales(vrm1_tree, invalid):
    p = Path(vrm1_tree)
    recipe = yaml.safe_load(p.read_text())
    recipe["proportions"] = {"waist_scale": invalid}
    p.write_text(yaml.safe_dump(recipe))
    with pytest.raises(ManifestError, match="waist_scale"):
        load_character_manifest(str(p))


def test_torso_anchors_and_arm_guard():
    g = Gltf.from_bytes(build_vrm())
    pos = np.array([w[:3, 3] for w in g.node_world_matrices()])
    hum = parse_vrm(g)["humanoid"]
    shape = BodyShape(pos, hum, dict(hip_scale=1.12, waist_scale=.9, chest_scale=1.04))
    points = np.array([[.1, .90 + t * .45, .05] for t in (.10, .39, .73)])
    np.testing.assert_allclose(shape.map(points)[:, 0], [.112, .09, .104])
    np.testing.assert_allclose(shape.map(points)[:, 2], [.056, .045, .052])
    pos[hum["leftHand"], 1] -= .5
    with pytest.raises(ManifestError, match="T-pose"):
        BodyShape(pos, hum, {"arm_length_scale": 1.1})


@pytest.mark.parametrize("base", ["HairSample_Male", "Sendagaya_Shino"])
def test_vroid_body_shape(samples_root, base):
    path = Path(samples_root) / "raw" / "vroid" / (base + ".vrm")
    if not path.is_file():
        pytest.skip("VRoid samples not fetched")
    g = Gltf.load(str(path))
    before = measure_body(g)
    app = DocAppender(g)
    apply_proportions(app, parse_vrm(g), hip_scale=1.06, waist_scale=.92, chest_scale=1.08,
                      arm_length_scale=1.08, leg_length_scale=1.05)
    after = measure_body(app.gltf())
    for key, factor in (("hip", 1.06), ("waist", .92), ("chest", 1.08)):
        for axis in ("width_m", "depth_m"):
            ratio = after["sections"][key]["skin"][axis] / before["sections"][key]["skin"][axis]
            assert ratio == pytest.approx(factor, abs=.01)
    assert after["floor_y_m"] == before["floor_y_m"]
    assert after["joint_spans_m"]["shoulder"] == before["joint_spans_m"]["shoulder"]


def test_body_template_defaults_and_overrides(vrm1_tree):
    path = Path(vrm1_tree)
    template = path.parent / "shape.yaml"
    template.write_text("version: 1\nproportions: {waist_scale: 0.9, leg_thickness_scale: 1.15}\n")
    recipe = yaml.safe_load(path.read_text())
    recipe.update(body_template=template.name, proportions={"waist_scale": 1.03})
    path.write_text(yaml.safe_dump(recipe))
    assert load_character_manifest(str(path))["proportions"] == {"waist_scale": 1.03, "leg_thickness_scale": 1.15}
    for data in [{"version": 2, "proportions": {}}, {"version": 1, "proportions": {"leg_thickness_scale": 9}},
                 {"version": 1, "proportions": {}, "id": "ignored"}]:
        template.write_text(yaml.safe_dump(data))
        with pytest.raises(ManifestError):
            load_character_manifest(str(path))


@pytest.mark.parametrize("version", [0, 1])
def test_thickness_around_limb_centres(version):
    g = Gltf.from_bytes(build_vrm(version))
    pos = np.array([w[:3, 3] for w in g.node_world_matrices()])
    hum = parse_vrm(g)["humanoid"]
    shape = BodyShape(pos, hum, {"arm_thickness_scale": 1.2, "leg_thickness_scale": .85})
    np.testing.assert_allclose(shape.map(pos), pos, atol=1e-8)
    for side in ["left", "right"]:
        for kind, expected in [("Arm", 1.2), ("Leg", .85)]:
            middle = (pos[hum[side+"Upper"+kind]] + pos[hum[side+"Lower"+kind]]) / 2
            pair = middle + np.array([[0, 0, -.03], [0, 0, .03]])
            assert np.ptp(shape.map(pair)[:, 2]) == pytest.approx(.06 * expected)
            assert np.all(np.linalg.det(shape.jacobian(pair)) > 0)


@pytest.mark.parametrize("group", ["male", "female"])
def test_template_range(group, samples_root, vrm1_tree):
    recipe = Path(vrm1_tree)
    data = yaml.safe_load(recipe.read_text())
    presets = {}
    for build in ("petite", "thin", "average", "bulky"):
        data["body_template"] = str(Path(samples_root) / "library" / "body_templates" / f"{group}_{build}.yaml")
        recipe.write_text(yaml.safe_dump(data))
        presets[build] = load_character_manifest(str(recipe))["proportions"]
    assert presets["petite"]["height_m"] < presets["average"]["height_m"]
    assert len({presets[b]["height_m"] for b in ("thin", "average", "bulky")}) == 1
    for key in ("shoulder_scale", "waist_scale", "chest_scale", "hip_scale",
                "arm_thickness_scale", "leg_thickness_scale"):
        assert presets["thin"][key] < presets["average"][key] == 1 < presets["bulky"][key]


def test_taper_changes_front_width_only():
    g = Gltf.from_bytes(build_vrm())
    pos = np.array([w[:3, 3] for w in g.node_world_matrices()])
    hum = parse_vrm(g)["humanoid"]
    shape = BodyShape(pos, hum, {"torso_taper_scale": 1.2})
    points = np.array([[.1, .90 + t * .45, .05] for t in (.10, .39, .73, 1.)])
    adjusted = shape.map(points)
    np.testing.assert_allclose(adjusted[:, 0], [.088, .1, .12, .1])
    np.testing.assert_allclose(adjusted[:, 1:], points[:, 1:])
    assert np.all(np.linalg.det(shape.jacobian(points)) > 0)


def test_male_bulky_taper(samples_root, tmp_path):
    root = Path(samples_root)
    base = root / "raw/vroid/HairSample_Male.vrm"
    if not base.is_file():
        pytest.skip("VRoid samples not fetched")
    template = root / "library/body_templates/male_bulky.yaml"
    recipe = tmp_path / "study.yaml"
    recipe.write_text(yaml.safe_dump(dict(version=1, id="study", base_body=str(base),
                                          body_template=str(template))))
    m = load_character_manifest(str(recipe))
    g = Gltf.load(str(base))
    app = DocAppender(g)
    apply_proportions(app, parse_vrm(g), **m["proportions"])
    body = measure_body(app.gltf())
    chest, waist, hip = [body["sections"][k]["skin"]["width_m"] for k in ("chest", "waist", "hip")]
    # Art direction for this sample only. A wider pelvis recreated the hourglass silhouette.
    assert chest > 1.35 * waist
    assert hip < 1.15 * waist
    assert body["joint_spans_m"]["shoulder"] > chest


@pytest.mark.parametrize("version", [0, 1])
def test_surface_controls_have_independent_regions(version):
    g = Gltf.from_bytes(build_vrm(version))
    pos = np.array([w[:3, 3] for w in g.node_world_matrices()])
    hum = parse_vrm(g)["humanoid"]
    front = 1 if version else -1
    # Points on the neck, shoulder slope, cap, chest front and seat, then
    # chest back, pelvis front and mid-abdomen as unchanged controls.
    points = np.array([[.04, 1.43, 0], [.078, 1.395, 0], [.18, 1.4, 0],
                       [.04, 1.23, .1], [.04, .92, -.1], [.04, 1.23, -.1],
                       [.04, .92, .1], [0., 1.075, .09]]) * [front, 1, front]
    for index, (name, axis, direction) in enumerate([
            ("neck", 0, front), ("trapezius", 1, 1), ("deltoid", 1, 1),
            ("bust", 2, front), ("seat", 2, -front)]):
        for factor in (.8, 1.2):
            shape = BodyShape(pos, hum, {name + "_scale": factor})
            delta = shape.map(points) - points
            assert delta[index, axis] * direction * (factor - 1) > 0
            np.testing.assert_allclose(delta[5:], 0, atol=1e-9)
            np.testing.assert_allclose(shape.map(pos, skeleton=True), pos)
            assert np.all(np.linalg.det(shape.jacobian(points)) > 0)


@pytest.mark.parametrize("version", [0, 1])
def test_contour_bake_preserves_skeleton_and_waist(version):
    g = Gltf.from_bytes(build_vrm(version))
    app = DocAppender(g)
    apply_proportions(app, parse_vrm(g), neck_scale=1.15, trapezius_scale=1.2, deltoid_scale=1.12,
                      bust_scale=1.18, seat_scale=1.16)
    shaped = app.gltf()
    np.testing.assert_allclose(shaped.node_world_matrices(), g.node_world_matrices(), atol=1e-6)
    before, after = measure_body(g), measure_body(shaped)
    assert before["segments_m"] == after["segments_m"]
    assert before["geometry_height_m"] == after["geometry_height_m"]


@pytest.mark.parametrize("version", [0, 1])
def test_independent_segments_and_whole_limb_defaults(version):
    g = Gltf.from_bytes(build_vrm(version))
    app = DocAppender(g)
    before = measure_body(g)
    report = apply_proportions(app, parse_vrm(g), arm_length_scale=.91, upper_arm_length_scale=1.13,
                               leg_length_scale=1.08, lower_leg_length_scale=.86, torso_length_scale=1.12,
                               neck_length_scale=.95, hand_scale=1.15, foot_scale=.84)
    after = measure_body(app.gltf())
    assert after["floor_y_m"] == before["floor_y_m"]
    assert after["geometry_height_m"] == pytest.approx(report["height_after"], abs=1e-4)
    for key, ratio in {"UpperArm": 1.13, "LowerArm": .91, "UpperLeg": 1.08, "LowerLeg": .86}.items():
        for side in ("left", "right"):
            assert after["segments_m"][key][side] == pytest.approx(before["segments_m"][key][side] * ratio)
    assert after["landmark_lengths_m"]["torso_vertical"] == pytest.approx(.45 * 1.12)
    assert after["landmark_lengths_m"]["neck_to_head"] == pytest.approx(.1 * .95)
    assert after["landmark_lengths_m"]["left_ankle_to_toes"] is None


@pytest.mark.parametrize("version", [0, 1])
def test_extremity_scaling_about_moving_pivots(version):
    g = Gltf.from_bytes(build_vrm(version))
    pos = np.array([w[:3, 3] for w in g.node_world_matrices()])
    hum = parse_vrm(g)["humanoid"]
    shape = BodyShape(pos, hum, dict(upper_arm_length_scale=.95, lower_arm_length_scale=1.12,
                                      upper_leg_length_scale=1.14, lower_leg_length_scale=.87,
                                      torso_length_scale=1.2, neck_length_scale=1.15,
                                      foot_scale=1.2, hand_scale=.8), floor=0.)
    for side in ("left", "right"):
        wrist, ankle = [pos[hum[side + k]] for k in ("Hand", "Foot")]
        finger = wrist + [.08 * np.sign(wrist[0]), -.02, .03]
        toe = ankle + [.005, -.08, .11]
        mapped = shape.map(np.array([wrist, finger, ankle, toe]))
        np.testing.assert_allclose(mapped[1] - mapped[0], (finger - wrist) * .8, atol=1e-7)
        np.testing.assert_allclose(mapped[3] - mapped[2], (toe - ankle) * 1.2, atol=1e-7)
        assert mapped[3, 1] == pytest.approx(0., abs=1e-7)


def test_length_controls_require_valid_landmarks():
    g = Gltf.from_bytes(build_vrm())
    pos = np.array([w[:3, 3] for w in g.node_world_matrices()])
    hum = parse_vrm(g)["humanoid"]
    del hum["neck"]
    with pytest.raises(ManifestError, match="neck and head"):
        BodyShape(pos, hum, {"neck_length_scale": 1.1})
    pos[hum["leftLowerArm"]] = pos[hum["leftHand"]]
    with pytest.raises(ManifestError, match="T-pose"):
        BodyShape(pos, hum, {"lower_arm_length_scale": 1.1})


@pytest.mark.parametrize("base", ["HairSample_Male", "Sendagaya_Shino"])
def test_vroid_length_adjustments_with_target_height(samples_root, base):
    path = Path(samples_root) / "raw" / "vroid" / (base + ".vrm")
    if not path.is_file():
        pytest.skip("VRoid samples not fetched")
    g = Gltf.load(str(path))
    before = measure_body(g)
    app = DocAppender(g)
    report = apply_proportions(app, parse_vrm(g), height_m=1.71, torso_length_scale=1.08,
                               neck_length_scale=1.12, upper_arm_length_scale=.90,
                               lower_arm_length_scale=1.06, upper_leg_length_scale=1.1,
                               lower_leg_length_scale=.94, hand_scale=1.14, foot_scale=.88)
    after = measure_body(app.gltf())
    assert after["floor_y_m"] == before["floor_y_m"]
    assert after["geometry_height_m"] == pytest.approx(1.71, abs=1e-4)
    assert report["height_after"] == 1.71
    overall = after["joint_spans_m"]["shoulder"] / before["joint_spans_m"]["shoulder"]
    for k, expected in (("torso_vertical", 1.08), ("neck_to_head", 1.12),
                        ("left_wrist_to_middle_distal", 1.14), ("right_ankle_to_toes", .88)):
        ratio = after["landmark_lengths_m"][k] / before["landmark_lengths_m"][k]
        assert ratio / overall == pytest.approx(expected, abs=.005)


def test_a_lower_crown_leaves_the_face_alone(samples_root):
    path = Path(samples_root) / "raw" / "vroid" / "HairSample_Male.vrm"
    if not path.is_file():
        pytest.skip("VRoid samples not fetched")
    g = Gltf.load(str(path))
    hum = parse_vrm(g)["humanoid"]
    eye = int(hum["leftEye"])
    top = lambda a: a["floor_y_m"] + a["geometry_height_m"]
    before, app = measure_body(g), DocAppender(g)
    apply_proportions(app, parse_vrm(g), crown_scale=0.7)
    after = app.gltf()
    was, now = g.node_world_matrices()[eye][1, 3], after.node_world_matrices()[eye][1, 3]
    assert now == pytest.approx(was, abs=1e-6)
    assert top(measure_body(after)) == pytest.approx(top(before) - 0.3 * 0.65 * (top(before) - was), abs=1e-4)


def test_a_thicker_neck_moves_neither_jaw_nor_shoulders():
    g = Gltf.from_bytes(build_vrm(1))
    pos = np.array([w[:3, 3] for w in g.node_world_matrices()])
    hum = {k: int(v) for k, v in parse_vrm(g)["humanoid"].items()}
    shape = BodyShape(pos, hum, {"neck_thickness_scale": 1.4})
    neck, head = pos[hum["neck"]], pos[hum["head"]]
    mid = (neck + head) / 2
    p = np.array([mid + [0.04, 0, 0], head + [0, 0.1, 0.05], neck + [0.3, 0, 0], mid])
    d = shape.map(p) - p
    assert d[0, 0] == pytest.approx(0.4 * 0.04, abs=1e-6)
    assert np.allclose(d[1:], 0, atol=1e-9)
