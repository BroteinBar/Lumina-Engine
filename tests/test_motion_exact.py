# SPDX-License-Identifier: MPL-2.0
"""A motion file that rests in a plain T-pose keeps its own turns: wrists, forearm twist and head."""
import json

import numpy as np

from lumina_compiler import motion_retargeter as mr

TREE = ("Hips", 0, 95, 0, [("Spine1", 0, 10, 0, [("Chest", 0, 20, 0, [
    ("Neck1", 0, 20, 4, [("Head", 0, 6, 3, [])]),
    ("LeftShoulder", 3, 15, 0, [("LeftArm", 14, 0, 0, [("LeftForeArm", 26, 0, 0, [("LeftHand", 25, 0, 0, [])])])]),
    ("RightShoulder", -3, 15, 0, [("RightArm", -14, 0, 0, [("RightForeArm", -26, 0, 0, [("RightHand", -25, 0, 0, [])])])])])]),
    ("LeftLeg", 9, -5, 0, [("LeftShin", 0, -42, 0, [("LeftFoot", 0, -42, 0, [("LeftToeBase", 0, -5, 13, [])])])]),
    ("RightLeg", -9, -5, 0, [("RightShin", 0, -42, 0, [("RightFoot", 0, -42, 0, [("RightToeBase", 0, -5, 13, [])])])])])
NAMES = {"spine": "Spine1", "chest": "Chest", "neck": "Neck1", "leftUpperArm": "LeftArm", "leftLowerArm": "LeftForeArm",
         "rightUpperArm": "RightArm", "rightLowerArm": "RightForeArm", "leftUpperLeg": "LeftLeg", "leftLowerLeg": "LeftShin",
         "leftToes": "LeftToeBase", "rightUpperLeg": "RightLeg", "rightLowerLeg": "RightShin", "rightToes": "RightToeBase"}


def write(path, turns):
    order, out = [], ["HIERARCHY"]

    def go(node, depth):
        name, x, y, z, kids = node
        order.append(name)
        out.extend(["%s %s" % ("JOINT" if depth else "ROOT", name), "{", "OFFSET %g %g %g" % (x, y, z),
                    "CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation" if not depth else "CHANNELS 3 Zrotation Yrotation Xrotation"])
        for k in kids:
            go(k, depth + 1)
        if not kids:
            out.extend(["End Site", "{", "OFFSET 0 1 0", "}"])
        out.append("}")
    go(TREE, 0)
    out += ["MOTION", "Frames: %d" % len(turns), "Frame Time: 0.0333333"]
    for t in turns:
        row = [0, 95, 0]
        for n in order:
            row += list(t.get(n, (0, 0, 0)))
        out.append(" ".join("%g" % v for v in row))
    path.write_text("\n".join(out) + "\n")


def clip(tmp_path, rest):
    write(tmp_path / "a.bvh", [{"RightForeArm": (0, 0, 70), "RightHand": (0, 30, 0)}] * 3)
    m = {"version": 1, "id": "a", "source": "a.bvh", "license": "CC0-1.0", "joint_names": NAMES}
    if rest:
        m["rest"] = "t_pose"
    (tmp_path / "a.yaml").write_text(json.dumps(m))
    mr.compile_motion(str(tmp_path / "a.yaml"), str(tmp_path / "a.json"))
    return json.loads((tmp_path / "a.json").read_text())["bones"]


def test_a_t_pose_source_keeps_its_twist_its_wrist_and_a_level_head(tmp_path):
    b = clip(tmp_path, True)
    x = np.sin(np.radians(35))
    assert np.allclose(np.abs(b["rightLowerArm"][0]), [x, 0, 0, np.cos(np.radians(35))], atol=1e-3)
    assert np.allclose(np.abs(b["rightHand"][0]), [0, np.sin(np.radians(15)), 0, np.cos(np.radians(15))], atol=1e-3)
    assert np.allclose(np.abs(b["neck"][0]), [0, 0, 0, 1], atol=1e-3)      # this skeleton's neck leans forward at rest


def test_other_sources_are_still_read_from_where_their_joints_are(tmp_path):
    b = clip(tmp_path, False)
    assert np.abs(b["rightLowerArm"][0][0]) < 1e-3 and np.abs(b["neck"][0][0]) > 0.05


def test_a_mirrored_cut_is_made_by_the_other_hand(tmp_path):
    right = clip(tmp_path, True)
    m = json.loads((tmp_path / "a.yaml").read_text())
    (tmp_path / "a.yaml").write_text(json.dumps({**m, "mirror": True}))
    mr.compile_motion(str(tmp_path / "a.yaml"), str(tmp_path / "a.json"))
    left = json.loads((tmp_path / "a.json").read_text())["bones"]
    a, b = np.array(right["rightHand"][0]), np.array(left["leftHand"][0])
    b = b * np.sign(b[3])
    assert np.allclose(a * [1, -1, -1, 1], b, atol=1e-3)       # the same turn seen in a mirror across the body
    assert np.allclose(np.abs(left["rightHand"][0]), [0, 0, 0, 1], atol=1e-3)


def test_a_standing_foot_is_flat_and_a_raised_heel_stays_raised():
    tilt = mr._axis_rot("X", np.array([-16.0, -16.0, 40.0]))    # toes up, toes up, on the ball of the foot
    ankle = np.array([[0, 0.07, 0], [0, 0.40, 0], [0, 0.17, 0]], float)
    toes = np.array([[0, 0.02, 0.13], [0, 0.40, 0.13], [0, 0.02, 0.10]], float)
    out = mr._flat_soles(tilt, ankle, toes)
    assert np.allclose(out[0], np.eye(3), atol=1e-6)            # standing: the sole is on the floor
    assert np.allclose(out[1:], tilt[1:], atol=1e-6)            # in the air, and pushing off: as it was
