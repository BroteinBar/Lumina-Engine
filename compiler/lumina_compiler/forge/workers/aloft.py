# SPDX-License-Identifier: MPL-2.0
"""What the motion model leaves out of a leap: time in the air, a twist, arms held out. Plain numpy and scipy, used by motion_worker.py."""
import numpy as np


def aloft(J, G, names, parents, b, floor, fps=30.0):
    """The time a body spends in the air, made longer and richer than a person's: `air` seconds from the last foot off to the first one down, `twist` degrees round the body's
    own length, `spread` 0 to 1 for arms held out like wings. It leaves and lands at real speed and hangs at the top; the feet touch down where and as they did."""
    from scipy.spatial.transform import Rotation as Ro
    from scipy.spatial.transform import Slerp
    at = {n: i for i, n in enumerate(names)}
    up = (J[:, at["LeftToeBase"], 1] > floor + 0.07) & (J[:, at["RightToeBase"], 1] > floor + 0.07)
    runs, i = [], 0
    while i < len(up):
        j = i
        while up[i] and j + 1 < len(up) and up[j + 1]:
            j += 1
        if up[i]:
            runs.append((j - i, i, j))
        i = j + 1
    if not runs or max(runs)[0] < 5:
        return J, G, None
    _, i, j = max(runs)
    root = at["Hips"]
    bone = np.array([G[0, p].T @ (J[0, k] - J[0, p]) if p >= 0 else np.zeros(3) for k, p in enumerate(parents)])
    old = (j - i) / fps
    new = max(float(b.get("air", old)), old)
    n = int(round(new * fps))
    u = np.arange(n + 1) / n
    slow = np.clip((3 * (j - i) / n - 1) / 2, 0.12, 1.0)      # the pace at the top; 1 at both ends
    pace = slow + (1 - slow) * (2 * u - 1) ** 2
    s = np.r_[0, np.cumsum((pace[1:] + pace[:-1]) / 2)]
    s = i + s / s[-1] * (j - i)
    H = np.stack([np.interp(s, np.arange(len(J)), J[:, root, k]) for k in range(3)], 1)
    R = np.stack([Slerp(np.arange(i, j + 1), Ro.from_matrix(G[i:j + 1, k]))(np.clip(s, i, j)).as_matrix() for k in range(len(names))], 1)
    H[:, 1] += 4 * u * (1 - u) * 0.5 * max(9.81 * (new ** 2 - old ** 2) / 8, 0)          # half the height such a time would need: lighter than life, not a balloon

    def pose(h, r):
        P = np.zeros((len(names), 3))
        P[root] = h
        for k, p in enumerate(parents):
            if p >= 0:
                P[k] = P[p] + r[p] @ bone[k]
        return P
    under = [[] for _ in names]
    for k in range(len(names)):
        p = k
        while p >= 0:
            under[p].append(k)
            p = parents[p]
    ease = lambda x: x * x * (3 - 2 * x)
    out = []
    for f in range(n + 1):
        r, h = R[f].copy(), H[f]
        P = pose(h, r)
        if b.get("twist"):
            a = P[at["Neck1"]] - P[root]
            q = Ro.from_rotvec(np.radians(b["twist"]) * ease(np.clip((u[f] - 0.06) / 0.86, 0, 1)) * a / np.linalg.norm(a)).as_matrix()
            r = q @ r
            P = pose(h, r)
        w = float(b.get("spread", 0)) * ease(np.clip(u[f] / 0.25, 0, 1)) * ease(np.clip((1 - u[f]) / 0.25, 0, 1))
        if w > 0:
            across = P[at["LeftArm"]] - P[at["RightArm"]]
            across /= np.linalg.norm(across)
            for side, sign in (("Left", 1), ("Right", -1)):
                for a, c in (("Arm", "ForeArm"), ("ForeArm", "Hand")):
                    d = P[at[side + c]] - P[at[side + a]]
                    d /= np.linalg.norm(d)
                    axis = np.cross(d, sign * across)
                    size = np.linalg.norm(axis)
                    if size > 1e-6:
                        q = Ro.from_rotvec(w * np.arctan2(size, d @ (sign * across)) * axis / size).as_matrix()
                        for k in under[at[side + a]]:
                            r[k] = q @ r[k]
                        P = pose(h, r)
        out.append((P, r))
    A, B = np.stack([x for x, _ in out]), np.stack([x for _, x in out])
    return np.concatenate([J[:i], A, J[j + 1:]]), np.concatenate([G[:i], B, G[j + 1:]]), {"off": round(i / fps, 2), "air": round(new, 2), "was": round(old, 2)}
