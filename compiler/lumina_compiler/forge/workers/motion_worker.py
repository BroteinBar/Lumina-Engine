# SPDX-License-Identifier: MPL-2.0
"""Key poses -> movement, on the machine with the models. Run by `lumina-compile draw-attack`; needs nothing of Lumina.

    motion_worker.py job.json      (in a folder with the pose pictures it names)

Reads each drawn pose in 3D (SAM 3D Body), bends the motion model's own skeleton into it, and lets the motion model
(Kimodo) move between the poses at the frames asked for. Writes <move>_<take>.bvh and .npz (joint positions)."""
import json
import os
import sys

import numpy as np
from aloft import aloft
from seam import mend_all

job = json.load(open(sys.argv[1]))
cfg = job["models"]
os.environ.update(TEXT_ENCODER_MODE="local", TEXT_ENCODERS_DIR=cfg["text_encoders"], CHECKPOINT_DIR=cfg["checkpoints"], HF_HUB_OFFLINE="1")
if cfg.get("text_device"):                                 # "cpu": the model that reads the sentences is by far the largest, and a small card has no room for it
    os.environ["TEXT_ENCODER_DEVICE"] = cfg["text_device"]
import torch  # noqa: E402

DEV = "cuda:0" if torch.cuda.is_available() else "cpu"
# joints of the pose reader (MHR70 order)
K = dict(leye=1, reye=2, lear=3, rear=4, LeftArm=5, RightArm=6, LeftForeArm=7, RightForeArm=8, LeftLeg=9, RightLeg=10, LeftShin=11, RightShin=12,
         LeftFoot=13, RightFoot=14, ltoe=15, ltoe2=16, lheel=17, rtoe=18, rtoe2=19, rheel=20, RightHand=41, LeftHand=62, lmid=51, rmid=30)


def read_poses(files):
    import cv2
    sys.path.insert(0, cfg["pose_code"])
    from sam_3d_body import SAM3DBodyEstimator, load_sam_3d_body
    w = cfg["pose_weights"]
    model, mc = load_sam_3d_body(os.path.join(w, "model.ckpt"), device=DEV, mhr_path=os.path.join(w, "assets", "mhr_model.pt"))
    est = SAM3DBodyEstimator(sam_3d_body_model=model, model_cfg=mc, human_detector=None, human_segmentor=None, fov_estimator=None)
    out = {}
    for name, f in files.items():
        im = cv2.cvtColor(cv2.imread(f), cv2.COLOR_BGR2RGB)
        page = np.median(im[:20].reshape(-1, 3), 0)
        ys, xs = np.nonzero(np.linalg.norm(im - page, axis=-1) > 40)
        r = est.process_one_image(im, bboxes=np.array([[xs.min(), ys.min(), xs.max(), ys.max()]], float), inference_type="full")
        if not r:
            raise SystemExit("no body found in the picture of pose '%s'" % name)
        v = r[0]["pred_keypoints_3d"]
        out[name] = v.cpu().numpy() if torch.is_tensor(v) else np.asarray(v)
    del est, model
    torch.cuda.empty_cache()
    return out


def world(P, turned=None):
    """Camera to world: +Y up, +Z the way the hero faces. `turned`: drawn facing us, that many degrees to the picture's
    right; otherwise drawn from the side, facing right. The floor is levelled by the legs alone: arms stay as drawn."""
    P = P * [1, -1, -1]
    if turned is not None:
        t = np.radians(turned)
        c, s = np.cos(t), np.sin(t)
        return P @ np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]]).T
    P = np.stack([-P[:, 2], P[:, 1], P[:, 0]], 1)
    low = [P[[K[a], K[b], K[c]]] for a, b, c in (("ltoe", "ltoe2", "lheel"), ("rtoe", "rtoe2", "rheel"))]
    d = low[0][low[0][:, 1].argmin()] - low[1][low[1][:, 1].argmin()]
    d = d if d[2] > 0 else -d
    t = np.clip(np.arctan2(d[1], d[2]), -0.4, 0.4)
    c, s = np.cos(t), np.sin(t)
    L = P @ np.array([[1, 0, 0], [0, c, -s], [0, s, c]]).T
    legs = np.arange(9, 21)
    P = P.copy()
    P[legs] = L[legs] - (L[9] + L[10]) / 2 + (P[9] + P[10]) / 2
    return P


def fit(sk, P, ahead=False):
    """Turn the skeleton's joints until its limbs point where the drawn ones do. `ahead`: the head faces where the hero is
    going, whatever the drawing says (drawn faces drift toward the viewer); only how far it is raised or lowered is kept."""
    from kimodo.geometry import axis_angle_to_matrix
    unit = torch.nn.functional.normalize
    T = torch.tensor(P, dtype=torch.float32, device=DEV)
    ix = sk.bone_index
    a = (1e-3 * torch.ones(sk.nbjoints, 3, device=DEV)).requires_grad_()      # not zero: a turn has no slope there
    root = torch.zeros(1, 3, device=DEV)

    def mid(x, y):
        return (T[K[x]] + T[K[y]]) / 2
    limbs = [("LeftArm", "LeftForeArm"), ("LeftForeArm", "LeftHand"), ("RightArm", "RightForeArm"), ("RightForeArm", "RightHand"),
             ("LeftLeg", "LeftShin"), ("LeftShin", "LeftFoot"), ("RightLeg", "RightShin"), ("RightShin", "RightFoot"),
             ("LeftLeg", "RightLeg"), ("LeftArm", "RightArm")]
    want = [(x, y, T[K[y]] - T[K[x]], 2.0) for x, y in limbs]
    want += [("LeftFoot", "LeftToeBase", mid("ltoe", "ltoe2") - T[K["lheel"]], 1.0), ("RightFoot", "RightToeBase", mid("rtoe", "rtoe2") - T[K["rheel"]], 1.0),
             ("LeftHand", "LeftHandMiddleEnd", T[K["lmid"]] - T[K["LeftHand"]], 0.7), ("RightHand", "RightHandMiddleEnd", T[K["rmid"]] - T[K["RightHand"]], 0.7),
             ("RightEye", "LeftEye", T[K["lear"]] - T[K["rear"]], 0.7)]
    trunk = mid("LeftArm", "RightArm") - mid("LeftLeg", "RightLeg")
    look = mid("leye", "reye") - mid("lear", "rear")                          # level; ears to nose would point at the floor
    if ahead:
        up = float(np.clip(float(look[1] / (look.norm() + 1e-9)), -0.45, 0.35))
        look = torch.tensor([0.0, up, 1.0], device=DEV)
        want = [w for w in want if w[0] != "RightEye"] + [("RightEye", "LeftEye", torch.tensor([1.0, 0.0, 0.0], device=DEV), 2.0)]
    opt = torch.optim.Adam([a], lr=0.04)
    for _ in range(900):
        opt.zero_grad()
        J = sk.fk(axis_angle_to_matrix(a)[None], root)[1][0]

        def way(x, y):
            return unit(J[ix[y]] - J[ix[x]], dim=0)
        loss = sum(w * ((way(x, y) - unit(d, dim=0)) ** 2).sum() for x, y, d, w in want)
        up = (J[ix["LeftArm"]] + J[ix["RightArm"]]) / 2 - (J[ix["LeftLeg"]] + J[ix["RightLeg"]]) / 2
        loss = loss + 3 * ((unit(up, dim=0) - unit(trunk, dim=0)) ** 2).sum()
        eyes, neck = (J[ix["LeftEye"]] + J[ix["RightEye"]]) / 2 - J[ix["Head"]], way("Neck2", "Head")
        loss = loss + (2.5 if ahead else 0.7) * ((unit(eyes - neck * (eyes @ neck), dim=0) - unit(look, dim=0)) ** 2).sum()
        loss = loss + 0.012 * (a[1:] ** 2).sum() + 0.03 * sum((a[ix[k]] ** 2).sum() for k in
                                                              ("Neck1", "Neck2", "Head", "Spine1", "Spine2", "Chest", "LeftShoulder", "RightShoulder"))
        loss.backward()
        opt.step()
    with torch.no_grad():
        G, J, _ = sk.fk(axis_angle_to_matrix(a)[None], root)
        J = J[0]
        cos = [float(unit(J[ix[y]] - J[ix[x]], dim=0) @ unit(d, dim=0)) for x, y, d, _ in want[:12]]
    return G[0].detach(), J.detach(), float(np.degrees(np.arccos(np.clip(cos, -1, 1))).max())


def judge(J, names, b, floor, heavy):
    """How good a take of one beat is. Clean first: flights on an arc, still feet, the place and the way it should end. Then what the beat is for.
    `heavy` 1 asks for a wide, low body that stays on its soles, 0 for none of it, -1 for a light one."""
    at = lambda k: J[:, names.index(k)]
    H, T, U, hand = at("Hips"), at("LeftToeBase"), at("RightToeBase"), at("RightHand")
    fps, kind = 30.0, b["kind"]
    turn = np.unwrap(np.arctan2(-(at("LeftLeg") - at("RightLeg"))[:, 2], (at("LeftLeg") - at("RightLeg"))[:, 0]))
    up = (T[:, 1] > floor + 0.07) & (U[:, 1] > floor + 0.07)
    air = stray = went = 0.0
    i = 0
    while i < len(up):
        j = i
        while up[i] and j + 1 < len(up) and up[j + 1]:
            j += 1
        if j - i >= 3:
            t = np.arange(j - i + 1) / fps
            stray = max(stray, float(np.abs(H[i:j + 1, 1] - np.polyval(np.polyfit(t, H[i:j + 1, 1], 2), t)).max()))
            if t[-1] > air:
                air, went = float(t[-1]), float(H[j, 2] - H[i, 2])
        i = j + 1
    skate = sum(float(np.linalg.norm(np.diff(F[:, [0, 2]], axis=0), axis=1)[F[1:, 1] < floor + 0.03].sum()) for F in (T, U))
    d = at("LeftArm") - at("RightArm")
    chest = float(np.ptp(np.degrees(np.unwrap(np.arctan2(d[:, 2], d[:, 0])))))
    speed = lambda h: np.linalg.norm(np.diff(h - H, axis=0), axis=1) * fps
    if b.get("hand", "right") != "right":                     # the blow is the other hand's, or the better one of the two
        other = at("LeftHand")
        hand = other if b["hand"] == "left" or speed(other).max() > speed(hand).max() else hand
    fast = speed(hand)
    k = int(np.convolve(fast, [0.25, 0.5, 0.25], "same").argmax())
    ahead = float((hand - H)[max(0, k - 3):k + 5, 2].max())
    face = float(np.degrees((turn[-1] + np.pi) % (2 * np.pi) - np.pi))
    want = b["facing"][-1][1] if "facing" in b else 0         # the way it should end up facing
    amiss = abs((face - want + 180) % 360 - 180)
    off = float(np.linalg.norm(H[-1, [0, 2]] - np.array(b["to"]))) if "to" in b else 0.0
    jerk = float(np.linalg.norm(np.diff(J[:8], 2, axis=0), axis=-1).mean() * 1000)
    low, still = float(H[:, 1].min()), float(fast[len(fast) // 3:].mean())
    s = -20 * max(0, stray - 0.03) - 0.7 * skate - off - 0.05 * max(0, jerk - 10) - (amiss / 60 if kind != "load" else amiss / 45 * ("facing" in b))
    up_ = at("Neck1") - H                                     # head over heels: how far the trunk goes round in the plane she started in
    ahead_ = np.array([np.sin(turn[0]), 0, np.cos(turn[0])])
    over = np.degrees(np.unwrap(np.arctan2(up_ @ ahead_, up_[:, 1])))
    flipped = float(over[-1] - over[0])
    if "flip" in b:
        s -= abs(flipped - b["flip"]) / 40
        s += 2 * min(air, 0.7) + min(chest, 540) / 180        # room to turn in, and a twist
    trunk = np.linalg.norm((at("Neck1") - H)[:, [0, 2]], axis=1)
    if "lean" in b and kind != "hold":                        # how far the neck may stand ahead of the hips; a hold always has a limit
        s -= 8 * max(0.0, float(trunk.mean()) - b["lean"])
    bow = float(np.percentile(trunk, 95))
    if "bow" in b:                                            # the same at the deepest moment: a blow ends low, and its mean hides a trunk that folds flat
        s -= 20 * max(0.0, bow - b["bow"])
    near = min(float(np.percentile(np.linalg.norm(at(h) - at("Head"), axis=1), 10)) for h in ("LeftHand", "RightHand"))
    if "clear" in b:                                          # hands this far from the face, or a blade in them passes behind the head
        s -= 12 * max(0.0, b["clear"] - near)
    both = (at("LeftHand") + at("RightHand")) / 2
    spread = float(np.linalg.norm(at("LeftHand") - at("RightHand"), axis=1).mean())
    raised = float((both - at("Head"))[:, 1].max())
    if "grip" in b:                                           # two hands on one shaft: no further apart than this, on the whole. Told only in words they drift half a metre and more
        s -= 10 * max(0.0, spread - b["grip"])
    if "high" in b:                                           # the hands get this far above the head; a hammer nobody raised cannot fall
        s -= 8 * max(0.0, b["high"] - raised)
    if "stand" in b:                                          # the height of the hips it ends with: a heavy manner likes them low, also where he should get up again
        s -= 12 * max(0.0, abs(float(H[-6:, 1].mean()) - b["stand"]) - 0.02)
    if "hand_at" in b:                                        # where the hand belongs once he is there, [ahead, up] of the hips: aloft, on the floor before him
        there = np.array(b["hand_at"], float)
        s -= 6 * float(np.linalg.norm((hand - H)[len(hand) // 2:][:, [2, 1]] - there, axis=1).mean())
    if "stands" in b:                                         # how high the hips are at the end: up from a knee, or still down on it
        s -= 8 * abs(float(H[-5:, 1].mean()) - b["stands"])
    if "together" in b:                                       # both hands on one handle: arms flung apart are a blow with one hand
        s -= 8 * max(0.0, float(np.percentile(np.linalg.norm(at("LeftHand") - at("RightHand"), axis=1), 80)) - b["together"])
    if "narrow" in b:                                         # how far apart sideways the feet may land, seen along the way he faces: wider than this is a waddle
        side = np.stack([np.cos(turn), -np.sin(turn)], 1)
        s -= 12 * max(0.0, float(np.abs(((at("LeftFoot") - at("RightFoot"))[:, [0, 2]] * side).sum(1))[len(turn) // 4:].mean()) - b["narrow"])
    if kind == "blow":
        s += min(fast.max(), 9) / 3 + min(chest, 170) / 80 + 1.5 * min(ahead, 0.6)
        if "rising" in b:                                     # from below the hips to over the head, or it is another blow
            low_ = float((hand - H)[max(0, k - 12):k + 1, 1].min())
            top_ = float((hand - H)[k:k + 13, 1].max())
            s += 5 * min(max(top_ - low_, 0.0), b["rising"]) - 3 * max(0.0, low_)
    if kind == "leap":
        top = int(H[:-2, 1].argmax())
        v = np.diff(hand[:, 1])[top:top + 16] * fps
        m = top + int(v.argmin())
        s += 0.6 * min(-v.min(), 8) + 3 * min(float((hand - H)[m:m + 6, 2].max()), 0.6) + 2 * min(float((hand - H)[max(0, top - 6):top + 4, 1].max()), 0.8)
        s += 4 * min(air, 0.45) + min(fast.max(), 9) / 4
    if kind == "load":
        s -= abs(np.degrees(turn[-1] - turn[0]) - want) / 90 if want else 0
        s += (1 - min(low, 1.0)) * 3
    if kind == "hold":
        bow = float(np.linalg.norm((at("Neck1") - H)[:, [0, 2]], axis=1).mean())
        s -= 8 * max(0.0, bow - b.get("lean", 0.35))          # bent double is worn out, not ready
        if "wait" in b:                                       # the stance he stands in between his turns
            w = b["wait"]
            to_foe = np.stack([np.sin(turn), np.cos(turn)], 1)
            lead = float((((at("LeftFoot") - at("RightFoot"))[:, [0, 2]]) * to_foe).sum(1).mean()) * (1 if w.get("lead", "left") == "left" else -1)
            low_hand = float((hand[:, 1] - H[:, 1]).mean())
            s += 1.5 * still                                  # the hold above wants him frozen; he is alive
            s += 3 * min(lead, 0.35) - 6 * abs(float(H[:, 1].mean()) - w.get("hips", 0.86)) - 4 * max(0, low_hand - 0.12) - 5 * max(0, 0.08 - bow)
            s += 14 * min(float(np.ptp(at("Neck1"), axis=0).max()), 0.09)
        s += (1 - low) * 2 - 1.5 * still
        s -= 25 * air + 12 * max(0.0, float(H[:, 1].max()) - 1.02)     # nobody rests off the ground, or stands on air
    if kind == "exit":
        s += 5 * min(air, 0.4) * (went < -0.15) - 2 * went
    walk = {}
    if kind == "run":                                         # both feet leave the floor between two steps, and one stride is like the next
        t_, n_ = len(H) // 4, len(H)
        P = J - H[:, None] * [1, 0, 1]
        again, long = min((float(np.linalg.norm(P[t_:n_ - q] - P[t_ + q:], axis=-1).mean()), q) for q in range(16, 28))
        v = np.convolve(np.linalg.norm(np.diff(H[:, [0, 2]], axis=0), axis=1) * fps, np.ones(long) / long, "valid")[t_:]
        _, slide, jolt = pace(H, T, U, floor)
        lean_ = float(trunk[t_:].mean())
        drift = float(np.abs(H[t_:, 0] - np.linspace(H[t_, 0], H[-1, 0], n_ - t_)).max())
        s -= 25 * again + 3 * float(v.std()) + 2 * slide + 8 * max(0.0, lean_ - b.get("lean", 0.16)) + 10 * max(0.0, drift - 0.03) + 15 * max(0.0, 0.05 - air) + 8 * max(0.0, air - 0.2)
        s += 0.7 * skate                                      # already in `slide`, and a rolling foot is no fault
        walk = {"again_mm": round(again * 1000), "stride_frames": long, "speed": round(float(v.mean()), 2), "slide": round(slide, 2), "lean": round(lean_, 2), "drift": round(drift, 2)}
        heavy = 0.0
    if kind == "walk":
        uneven, slide, jolt = pace(H, T, U, floor)
        s -= 8 * max(0.0, uneven - 0.08) + 4 * slide + 60 * max(0.0, jolt - 0.006) + 25 * air
        s -= 6 * max(0.0, float(np.percentile(np.linalg.norm((at("Neck1") - H)[:, [0, 2]], axis=1), 80)) - b.get("lean", 0.12))
        walk = {"uneven": round(uneven, 2), "slide": round(slide, 2), "jolt_mm": round(jolt * 1000, 1)}
        ahead_of = np.stack([np.sin(turn), np.cos(turn)], 1)  # a stride: how far apart the feet come along the way he goes. Less than 0.45 is a shuffle
        stride = float(np.percentile(np.abs(((at("LeftFoot") - at("RightFoot"))[:, [0, 2]] * ahead_of).sum(1))[len(turn) // 3:], 90))
        s -= 8 * max(0.0, 0.45 - stride)
        walk["stride"] = round(stride, 2)
        heavy = 0.0                                           # wide and low is a fighter's weight, and a walker's waddle
    # weight
    ground = ~up
    lean = float(np.linalg.norm((at("Neck1") - H)[:, [0, 2]], axis=1)[ground].mean()) if ground.any() else 0.0
    apart = (at("LeftFoot") - at("RightFoot"))[:, [0, 2]]     # along the way he faces: a straddle looks narrow from the side, and stands in nobody's way
    line = turn if kind == "load" else np.zeros(len(H))       # in a turn there is no line to the enemy, only where he faces
    front, across = np.stack([np.sin(line), np.cos(line)], 1), np.stack([np.cos(line), -np.sin(line)], 1)
    wide = float(np.abs((apart * front).sum(1))[ground].mean()) if ground.any() else 0.0
    straddle = float(np.abs((apart * across).sum(1))[ground].mean()) if ground.any() else 0.0
    hips = float(H[ground, 1].mean()) if ground.any() else 1.0
    rise = np.stack([at("LeftFoot")[:, 1] - T[:, 1], at("RightFoot")[:, 1] - U[:, 1]], 1)
    tiptoe = float((rise[ground] > np.percentile(rise, 20) + 0.07).mean()) if ground.any() else 0.0
    s -= 3 * max(0, straddle - 0.45)
    if kind == "hold":
        s -= 2.5 * tiptoe                                     # who stands or crouches still has his heels down
    s += heavy * (3 * min(wide, 0.8) + 3 * (0.9 - max(hips, 0.62)) + 3 * min(lean, 0.35) - 1.5 * tiptoe - (4 * air if kind in ("load", "blow", "hold") else 2 * max(0, air - 0.40)))
    return s, {"score": round(float(s), 2), "hand": round(float(fast.max()), 1), "ahead": round(ahead, 2), "chest": round(chest), "turned": round(float(np.degrees(turn[-1] - turn[0]))),
               "face": round(face), "air": round(air, 2), "stray_mm": round(stray * 1000), "skate": round(skate, 2), "wide": round(wide, 2), "straddle": round(straddle, 2), "hips": round(hips, 2), "tiptoe": round(tiptoe, 2), "lean": round(lean, 2), "face_to_hand": round(near, 2), "apart": round(spread, 2), "hands_up": round(raised, 2), "bow": round(bow, 2), "flipped": round(flipped),
               **walk, "end": [round(float(x), 2) for x in H[-1, [0, 2]]], "hit": round(k / fps, 2)}


def pace(H, T, U, floor, fps=30.0):
    """How a walk goes: (how uneven the hips' speed is, 0 even; how far feet slide while they stand, metres; how far the hips jolt, metres).
    The first third may be a turn or a start, so only the rest counts for the speed. A person walks with about 0.1 of unevenness."""
    v = np.linalg.norm(np.diff(H[:, [0, 2]], axis=0), axis=1) * fps
    v = np.convolve(np.pad(v, 2, "edge"), np.ones(5) / 5, "valid")[len(v) // 3:]
    uneven = float(v.std() / max(v.mean(), 0.15))
    slide = sum(float(np.linalg.norm(np.diff(F[:, [0, 2]], axis=0), axis=1)[(F[1:, 1] < floor + 0.03) & (F[:-1, 1] < floor + 0.03)].sum()) for F in (T, U))
    return uneven, slide, float(np.linalg.norm(np.diff(H, 2, axis=0), axis=1).max())


CARRY = 4                                                     # frames of the beat before that the next one starts from


def turned(J, G, names, degrees, to=None):
    """A stretch of movement turned about the hips of its first frame, `degrees` to his left, and carried `to` [aside, ahead]."""
    q = np.radians(degrees)
    R = np.array([[np.cos(q), 0, np.sin(q)], [0, 1, 0], [-np.sin(q), 0, np.cos(q)]])
    hip = J[0, names.index("Hips")] * [1, 0, 1]
    at = np.array([to[0], 0, to[1]], float) if to is not None else hip
    return (J - hip) @ R.T + at, np.einsum("ab,fjbc->fjac", R, G)


def by_beats(model, name, m, takes, full, done):
    """One beat at a time: many takes of it, the best is kept, and the next beat starts from its last frames. `after` branches off another move."""
    from kimodo.constraints import FullBodyConstraintSet, Root2DConstraintSet
    from kimodo.tools import seed_everything
    sk = model.skeleton
    names = list(full.bone_index)
    small = [full.bone_index[k] for k in sk.bone_index]
    ten = lambda x: torch.tensor(np.asarray(x), dtype=torch.float32, device=DEV)
    J0 = G0 = floor = None
    log, seams = [], []
    if m.get("after"):
        J0, G0 = (x[:int(round(m["after"]["second"] * 30)) + 1] if "second" in m["after"] else x for x in done[m["after"]["move"]])
        floor = float(min(J0[:, names.index(q), 1].min() for q in ("LeftToeBase", "RightToeBase")))
    for n, b in enumerate(m["beats"]):
        frames, hold, off, head = int(round(b["seconds"] * 30)), [], np.zeros(3), 0.0
        first = 0
        if J0 is not None:
            first = CARRY
            frames += CARRY
            off = J0[-CARRY, names.index("Hips")] * [1, 0, 1]
            d = J0[-CARRY, names.index("LeftLeg")] - J0[-CARRY, names.index("RightLeg")]
            head = float(np.arctan2(-d[2], d[0]))
            hold.append(FullBodyConstraintSet(sk, torch.arange(CARRY, device=DEV), ten(J0[-CARRY:][:, small] - off), ten(G0[-CARRY:][:, small])))
        if "to" in b:
            hold.append(Root2DConstraintSet(sk, torch.tensor([frames - 1], device=DEV), ten([[b["to"][0] - off[0], b["to"][1] - off[2]]])))
        if J0 is None and b.get("facing") and b["facing"][0][0] == 0:
            head = float(np.radians(b["facing"][0][1]))       # he may stand side-on from the start
        goal = None
        if "into" in b:                                       # ends in the first frames of another move: the stance he waits in, turned as the stage turns it
            Ji, Gi = done[b["into"]["move"]]
            goal = turned(Ji[:CARRY], Gi[:CARRY], names, b["into"].get("turned", 0), b.get("to"))
            hold = [h for h in hold if not isinstance(h, Root2DConstraintSet)]
            hold.append(FullBodyConstraintSet(sk, torch.arange(frames - CARRY, frames, device=DEV), ten(goal[0][:, small] - off), ten(goal[1][:, small])))
        begin = J0[-1, names.index("Hips")][[0, 2]] if J0 is not None else np.zeros(2)
        for sec, deg in b.get("facing", []):
            f = min(frames - 1, int(sec * 30) + first)
            u = f / max(frames - 1, 1)
            if b["kind"] == "walk":                           # from standing: the first third of a second goes into setting off
                u = max(0.0, (f - 10) / max(frames - 11, 1))
            spot = begin * (1 - u) + np.asarray(b.get("to", begin), float) * u - off[[0, 2]]
            hold.append(Root2DConstraintSet(sk, torch.tensor([f], device=DEV), ten(spot[None]), global_root_heading=ten([[np.cos(np.radians(deg)), np.sin(np.radians(deg))]])))
        best, scores = None, []
        for t in range(0 if "begins" in b else int(b.get("takes", takes))):
            seed_everything(1000 * (n + 10 * bool(m.get("after"))) + t + 1 + int(m.get("seed", 0)))
            say = b["say"][t % len(b["say"])]
            o = model([say], [frames], constraint_lst=hold, num_denoising_steps=100, num_samples=1, multi_prompt=True, post_processing=True, return_numpy=True,
                      cfg_type="separated", cfg_weight=[2.5, 2.0], first_heading_angle=torch.tensor([head], device=DEV))
            J, G = o["posed_joints"][0] + off, o["global_rot_mats"][0]
            low = floor if floor is not None else float(min(J[:, names.index(q), 1].min() for q in ("LeftToeBase", "RightToeBase")))
            s, r = judge(J, names, b, low, float(m.get("heavy", 0)))
            scores.append([r["score"], say])
            if best is None or s > best[0]:
                best = (s, J, G, r, low, say)
        if "begins" in b:                                     # a wait that starts, and ends, in the first frames of another move: the stance he strikes from
            Ji, Gi = done[b["begins"]["move"]]
            J, G = turned(Ji[:CARRY], Gi[:CARRY], names, b["begins"].get("turned", 0), b.get("to", [0, 0]))
            best = (0.0, J, G, {"hit": 0}, float(min(J[:, names.index(q), 1].min() for q in ("LeftToeBase", "RightToeBase"))), "")
        s, J, G, r, floor, say = best
        if b.get("loop"):                                     # once more between its own first frames, so that the end is the beginning
            P, Q = J[:CARRY] - off, G[:CARRY]
            ends = [FullBodyConstraintSet(sk, torch.arange(CARRY, device=DEV), ten(P[:, small]), ten(Q[:, small])),
                    FullBodyConstraintSet(sk, torch.arange(frames - 1, frames - 1 + CARRY, device=DEV), ten(P[:, small]), ten(Q[:, small]))]
            best = None
            for t in range(int(b.get("takes", takes))):
                seed_everything(5000 + t)
                o = model([b["say"][t % len(b["say"])]], [frames - 1 + CARRY], constraint_lst=ends, num_denoising_steps=100, num_samples=1, multi_prompt=True, post_processing=True,
                          return_numpy=True, cfg_type="separated", cfg_weight=[2.5, 2.0], first_heading_angle=torch.tensor([float(np.arctan2(-(P[0, names.index("LeftLeg")] - P[0, names.index("RightLeg")])[2], (P[0, names.index("LeftLeg")] - P[0, names.index("RightLeg")])[0]))], device=DEV))
                Jt, Gt = o["posed_joints"][0][:frames] + off, o["global_rot_mats"][0][:frames]
                gap = float(np.abs(Jt[-1] - Jt[0]).max())
                sway = float(np.ptp(Jt[:, names.index("Hips")], axis=0).max())
                far = float(np.linalg.norm(np.diff(Jt[:, [names.index("LeftToeBase"), names.index("RightToeBase")]][:, :, [0, 2]], axis=0), axis=-1).sum())
                alive = float(np.ptp(Jt[:, names.index("Neck1")], axis=0).max())
                sc = -20 * gap - 2.5 * far + 14 * min(alive, 0.10)
                if best is None or sc > best[0]:
                    best = (sc, Jt, Gt, gap, sway, far)
            sc, J, G, gap, sway, far = best
            J, G = J.copy(), G.copy()
            r.update(gap_mm=round(1000 * gap, 1), sway=round(sway, 3), feet=round(far, 3))
        if "keep" in b:                                       # cut off so long after the blow: the next beat catches the body while it still turns
            e = min(len(J), int(round((r["hit"] + b["keep"]) * 30)) + 1)
            J, G = J[:e], G[:e]
        if any(k in b for k in ("air", "twist", "spread")):
            J, G, flown = aloft(J, G, names, [int(x) for x in full.joint_parents.cpu()], b, floor)
            r["flown"] = flown or "never off the ground"
        if n:
            seams.append(len(J0) - CARRY + 1)
        J0, G0 = (J, G) if J0 is None else (np.concatenate([J0[:-CARRY], J]), np.concatenate([G0[:-CARRY], G]))
        log.append({"beat": b["name"], "ends": len(J0), "said": say, **r, "others": sorted(scores, reverse=True)[:5]})
        print("BEAT", name, json.dumps(log[-1]), flush=True)
    json.dump(log, open(name + ".beats.json", "w"), indent=1)
    return mend_all(J0, G0, names, [int(x) for x in full.joint_parents.cpu()], seams)


def main():
    from kimodo.constraints import FullBodyConstraintSet
    from kimodo.exports.bvh import save_motion_bvh
    from kimodo.model.load_model import load_model
    from kimodo.skeleton import global_rots_to_local_rots
    from kimodo.tools import seed_everything
    read = read_poses({k: v["file"] for k, v in job["poses"].items()}) if job["poses"] else {}
    model = load_model(cfg.get("motion_model", "Kimodo-SOMA-RP-v1.2"), device=DEV, default_family="Kimodo")
    sk = model.skeleton
    full = sk.somaskel77.to(DEV)
    toes = [sk.bone_index[k] for k in ("LeftToeBase", "RightToeBase")]
    fitted, report = {}, {"pose_error_deg": {}}
    for k, v in job["poses"].items():
        G, J, off = fit(sk, world(read[k], v.get("turned")), v.get("gaze") == "ahead")
        fitted[k] = (G, J)
        report["pose_error_deg"][k] = round(off, 2)
    done = {}
    for k in job.get("given") or []:                          # moves made before, to branch off or to end in
        z = np.load("%s_1.npz" % k)
        done[k] = (z["J"], z["G"])
    for name, m in job["moves"].items():
        if m.get("beats"):
            done[name] = by_beats(model, name, m, job["takes"], full, done)
            J, G = (torch.tensor(x, dtype=torch.float32, device=DEV) for x in done[name])
            save_motion_bvh("%s_1.bvh" % name, global_rots_to_local_rots(G, full), J[:, full.root_idx], skeleton=full, fps=model.fps, standard_tpose=True)
            np.savez("%s_1.npz" % name, J=J.cpu().numpy(), G=G.cpu().numpy(), names=np.array(list(full.bone_index)), parents=np.asarray(full.joint_parents.cpu()))
            continue
        many = isinstance(m["words"], list)                   # a prompt for every beat, joined by the model itself
        P, R, before = [], [], None
        for key in m["keys"]:
            G, J = fitted[key["pose"]]
            J = J.clone()
            J[:, 1] -= J[toes, 1].min() - 0.02 - key.get("up", 0.0)           # the lower foot on the floor, or that far above it
            hips = J[sk.bone_index["Hips"]].clone()
            J[:, 0] += key.get("aside", 0.0) - hips[0]            # to his left
            J[:, 2] += key.get("forward", 0.0) - hips[2]
            if key.get("plant") and before is not None:        # that foot stays where the key before left it; the body moves over it
                toe = sk.bone_index[key["plant"].capitalize() + "ToeBase"]
                J[:, [0, 2]] += (before[toe] - J[toe])[[0, 2]]
            before = J
            P.append(J)
            R.append(G)
        keys = P and FullBodyConstraintSet(sk, torch.tensor([k["frame"] for k in m["keys"]], device=DEV), torch.stack(P), torch.stack(R))
        for take in range(1, job["takes"] + 1):
            seed_everything(take)
            o = model(m["words"] if many else [m["words"]], m["frames"] if many else [m["frames"]], constraint_lst=[keys] if P else [], num_transition_frames=int(m.get("join", 5)), num_denoising_steps=100, num_samples=1, multi_prompt=True,
                      post_processing=True, return_numpy=True, cfg_type="separated", cfg_weight=[2.0, 2.0])
            J = torch.from_numpy(o["posed_joints"][0]).to(DEV)
            G = torch.from_numpy(o["global_rot_mats"][0]).to(DEV)
            save_motion_bvh("%s_%d.bvh" % (name, take), global_rots_to_local_rots(G, full), J[:, full.root_idx], skeleton=full, fps=model.fps, standard_tpose=True)
            np.savez("%s_%d.npz" % (name, take), J=J.cpu().numpy(), names=np.array(list(full.bone_index)), parents=np.asarray(full.joint_parents.cpu()))
    json.dump(report, open("motion_report.json", "w"))
    print("DONE")


if __name__ == "__main__":
    main()
