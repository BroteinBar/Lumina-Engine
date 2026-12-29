# SPDX-License-Identifier: MPL-2.0
"""Motion retargeting (synthetic BVH in, normalised humanoid clip out) and stage theme manifests."""
from __future__ import annotations

import json
import os

import numpy as np
import pytest
import yaml

from lumina_compiler import motion_retargeter as mr
from lumina_compiler.schemas import ManifestError, validate_stage_theme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "project", "samples")

# A T-pose performer in centimetres, facing +X (so its left side is -Z): limbs along the canonical
# directions once the retargeter has turned it to face +Z.
SKELETON = [  # name, parent, offset
    ("Hips", None, (0, 90, 0)),
    ("Spine", "Hips", (0, 10, 0)), ("Spine1", "Spine", (0, 15, 0)), ("Neck", "Spine1", (0, 20, 0)),
    ("Head", "Neck", (0, 10, 0)),
    ("LeftArm", "Spine1", (0, 15, -18)), ("LeftForeArm", "LeftArm", (0, 0, -28)), ("LeftHand", "LeftForeArm", (0, 0, -25)),
    ("RightArm", "Spine1", (0, 15, 18)), ("RightForeArm", "RightArm", (0, 0, 28)), ("RightHand", "RightForeArm", (0, 0, 25)),
    ("LeftUpLeg", "Hips", (0, -5, -10)), ("LeftLeg", "LeftUpLeg", (0, -40, 0)), ("LeftFoot", "LeftLeg", (0, -40, 0)),
    ("RightUpLeg", "Hips", (0, -5, 10)), ("RightLeg", "RightUpLeg", (0, -40, 0)), ("RightFoot", "RightLeg", (0, -40, 0)),
]


def write_bvh(path, frames):
    """frames: list of {joint: (zrot, xrot, yrot)} plus optional "_root": (x, y, z)."""
    kids = {}
    for n, p, _ in SKELETON:
        kids.setdefault(p, []).append(n)
    off = {n: o for n, _, o in SKELETON}
    order = []
    lines = ["HIERARCHY"]

    def emit(n, depth):
        pad = "  " * depth
        order.append(n)
        lines.append("%s%s %s" % (pad, "ROOT" if depth == 0 else "JOINT", n))
        lines.append(pad + "{")
        lines.append("%s  OFFSET %g %g %g" % ((pad,) + tuple(off[n] if depth else (0, 0, 0))))
        ch = "6 Xposition Yposition Zposition Zrotation Xrotation Yrotation" if depth == 0 else "3 Zrotation Xrotation Yrotation"
        lines.append("%s  CHANNELS %s" % (pad, ch))
        for k in kids.get(n, []):
            emit(k, depth + 1)
        if n not in kids:
            lines.extend([pad + "  End Site", pad + "  {", pad + "    OFFSET 0 -5 0", pad + "  }"])
        lines.append(pad + "}")

    emit("Hips", 0)
    lines += ["MOTION", "Frames: %d" % len(frames), "Frame Time: 0.0333333"]
    for f in frames:
        row = list(f.get("_root", (0, 90, 0)))
        for n in order:
            row += list(f.get(n, (0, 0, 0)))
        lines.append(" ".join("%g" % v for v in row))
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def retarget(tmp_path, frames, **kw):
    joints, data, ft = mr.parse_bvh(write_bvh(str(tmp_path / "t.bvh"), frames))
    return mr.retarget(joints, data, ft, **kw)


def is_identity(q, tol=1e-3):
    return abs(abs(q[3]) - 1.0) < tol


def test_rest_pose_retargets_to_identity_and_faces_forward(tmp_path):
    out = retarget(tmp_path, [{}, {}])
    for bone in ("hips", "spine", "chest", "neck", "head", "leftUpperArm", "rightUpperArm", "leftLowerArm",
                 "leftUpperLeg", "rightUpperLeg", "leftLowerLeg"):
        assert is_identity(out["bones"][bone][0]), (bone, out["bones"][bone][0])
    assert out["hip_height"] == pytest.approx(0.9, abs=0.06)      # metres: 90 cm hips, feet ~5 cm


def test_root_motion_is_in_the_actor_frame(tmp_path):
    # the performer walks along its own forward axis (+X in the source) -> +Z after alignment
    out = retarget(tmp_path, [{"_root": (x, 90, 0)} for x in (0, 10, 20)])
    assert out["root"][0] == [0.0, 0.0, 0.0]
    assert out["root"][2] == pytest.approx([0.0, 0.0, 0.2], abs=1e-4)


def test_contacts_follow_planted_and_moving_feet(tmp_path):
    still = retarget(tmp_path, [{}, {}, {}])
    assert still["contacts"]["left"] == [1, 1, 1] and still["contacts"]["right"] == [1, 1, 1]
    sliding = retarget(tmp_path, [{"_root": (x, 90, 0)} for x in (0, 20, 40)])
    assert sliding["contacts"]["left"][1:] == [0, 0]


def test_mirror_swaps_sides(tmp_path):
    raise_left = [{}, {"LeftArm": (0, 60, 0)}]        # swing the source's left arm about its X axis
    plain = retarget(tmp_path, raise_left)
    mirrored = retarget(tmp_path, raise_left, mirror=True)
    assert not is_identity(plain["bones"]["leftUpperArm"][1]) and is_identity(plain["bones"]["rightUpperArm"][1])
    assert not is_identity(mirrored["bones"]["rightUpperArm"][1]) and is_identity(mirrored["bones"]["leftUpperArm"][1])


def test_missing_joints_are_reported(tmp_path):
    joints, data, ft = mr.parse_bvh(write_bvh(str(tmp_path / "t.bvh"), [{}]))
    for j in joints:
        if j["name"] == "LeftFoot":
            j["name"] = "Something"
    with pytest.raises(mr.MotionError, match="leftFoot"):
        mr.retarget(joints, data, ft)


def write_manifest(tmp_path, **extra):
    write_bvh(str(tmp_path / "clip.bvh"), [{"_root": (x, 90, 0)} for x in (0, 5, 10, 15)])
    m = {"version": 1, "id": "walk", "source": "clip.bvh", "unit_scale": 0.01}
    m.update(extra)
    p = tmp_path / "motion.yaml"
    p.write_text(yaml.safe_dump(m))
    return str(p)


def test_motion_manifest_requires_a_licence(tmp_path):
    with pytest.raises(ManifestError, match="licen"):
        mr.compile_motion(write_manifest(tmp_path), str(tmp_path / "o.json"))


def test_compile_motion_is_deterministic(tmp_path):
    p = write_manifest(tmp_path, license="CC0-1.0", attribution="test")
    mr.compile_motion(p, str(tmp_path / "a.json"))
    mr.compile_motion(p, str(tmp_path / "b.json"))
    a = (tmp_path / "a.json").read_bytes()
    assert a == (tmp_path / "b.json").read_bytes()
    d = json.loads(a)
    assert d["schema_version"] == 1 and d["license"] == "CC0-1.0" and d["frame_count"] == 4


def test_sample_motions_record_licence_and_source():
    mdir = os.path.join(SAMPLES, "motions")
    ids = sorted(os.listdir(mdir))
    assert {"sword_ready", "sword_cleave_a", "sword_rising", "sword_cleave_b", "sword_finisher", "dash_in"} <= set(ids)
    for i in ids:
        m = yaml.safe_load(open(os.path.join(mdir, i, "motion.yaml")))
        assert m["license"] and m["attribution"], i
        assert mr.license_is_commercial_safe(m["license"]), i       # what ships with Lumina may be used in any game
        compiled = json.load(open(os.path.join(SAMPLES, "compiled", "motions", i + ".lumina_motion.json")))
        assert compiled["license"] == m["license"]


def test_sample_choreographies_use_clips_that_exist():
    for f in ("combo_3hit_1h.yaml", "ultimate_s3_2h.yaml"):
        c = yaml.safe_load(open(os.path.join(SAMPLES, "choreography", f)))
        clips = c["tracks"]["clips"]
        assert clips
        for e in clips:
            assert os.path.isfile(os.path.join(SAMPLES, "compiled", "motions", e["clip"] + ".lumina_motion.json"))


def sample_theme():
    d = os.path.join(SAMPLES, "stages", "twilight_ruins")
    return yaml.safe_load(open(os.path.join(d, "stage_theme.yaml"))), d


def test_sample_stage_theme_is_valid():
    data, d = sample_theme()
    assert validate_stage_theme(data, d) == []


@pytest.mark.parametrize("mutate, message", [
    (lambda t: t.update(version=2), "version"),
    (lambda t: t["layers"][0].update(texture="missing.png"), "not found"),
    (lambda t: t["layers"][0].update(horizon=1.5), "horizon"),
    (lambda t: t["layers"].reverse(), "far to near"),
    (lambda t: t["floor"].update(fog_end=1.0), "fog_end"),
    (lambda t: t["foreground"].update(alpha=2), "alpha"),
])
def test_stage_theme_errors(mutate, message):
    data, d = sample_theme()
    mutate(data)
    assert any(message in e for e in validate_stage_theme(data, d))


def test_sample_stage_layers_have_real_alpha():
    from PIL import Image
    _, d = sample_theme()
    for f, want_alpha in (("sky_far.png", False), ("ruins_mid.png", True), ("foreground.png", True)):
        a = np.asarray(Image.open(os.path.join(d, f)).convert("RGBA"))[..., 3]
        transparent = float((a < 10).mean())
        assert (transparent > 0.2) == want_alpha, (f, transparent)
