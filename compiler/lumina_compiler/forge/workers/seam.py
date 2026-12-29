# SPDX-License-Identifier: MPL-2.0
"""Where one generated beat takes over from the last. numpy only, so that it can be tested without the models."""
import numpy as np


def mend(J, G, names, parents, at, reach=10, sigma=3.0):
    """The body crosses the seam at frame `at` without a jolt. A new beat starts from the last one's poses but not at its pace, so the hips may
    lose half their speed in one frame. Their path is smoothed over `reach` frames to each side; the legs bend for it, and the feet stay."""
    J, G = np.array(J, float), np.array(G, float)
    n, i = len(J), {k: names.index(k) for k in names}
    k = np.arange(-int(4 * sigma), int(4 * sigma) + 1)
    g = np.exp(-0.5 * (k / sigma) ** 2)
    H = J[:, i["Hips"]]
    long = np.concatenate([2 * H[0] - H[len(k) // 2:0:-1], H, 2 * H[-1] - H[-2:-len(k) // 2 - 1:-1]])       # turned about its ends: a steady walk stays as it is
    even = np.stack([np.convolve(long[:, c], g / g.sum(), "valid") for c in range(3)], 1)
    w = np.where(np.abs(np.arange(n) - at) < reach, 0.5 + 0.5 * np.cos(np.pi * (np.arange(n) - at) / reach), 0.0)
    w = np.minimum(1.0, 1.6 * w)
    move = w[:, None] * (even - H)
    feet = {}
    for side in ("Left", "Right"):
        feet[side] = [q for q in range(len(names)) if under(q, i[side + "Foot"], parents)]
    legs = {q for s in feet for q in feet[s]} | {i[s + "Shin"] for s in feet}
    for f in np.nonzero(np.abs(move).max(1) > 1e-6)[0]:
        old = J[f].copy()
        for q in range(len(names)):
            if q not in legs:
                J[f, q] += move[f]
        for side in feet:
            a, b, c = (i[side + x] for x in ("Leg", "Shin", "Foot"))
            one, two = np.linalg.norm(old[b] - old[a]), np.linalg.norm(old[c] - old[b])
            hip, line = J[f, a], old[c] - J[f, a]
            far = np.linalg.norm(line)
            line /= far
            if far > one + two - 1e-4:                        # the leg is straight already: the hips may not go that far from the foot
                far = one + two - 1e-4
            u = (one ** 2 - two ** 2 + far ** 2) / (2 * far)
            bend = old[b] - hip - line * ((old[b] - hip) @ line)
            size = np.linalg.norm(bend)
            bend = bend / size if size > 1e-6 else np.cross(line, [1.0, 0, 0])
            knee = hip + line * u + bend * np.sqrt(max(one ** 2 - u ** 2, 0.0))
            foot = hip + line * far
            G[f, a] = turn(old[b] - old[a], knee - hip) @ G[f, a]
            G[f, b] = turn(old[c] - old[b], foot - knee) @ G[f, b]
            J[f, b] = knee
            for q in feet[side]:
                J[f, q] = old[q] + foot - old[c]
    return J, G


def jolt(J, names, at):
    """How hard the hips are thrown at a seam: metres a frame, gained or lost in one."""
    a = np.linalg.norm(np.diff(np.asarray(J, float)[max(0, at - 3):at + 4, names.index("Hips")], 2, axis=0), axis=1)
    return float(a.max()) if len(a) else 0.0


def mend_all(J, G, names, parents, seams, most=0.008):
    """Every seam that jolts, and only those: a seam in a landing is meant to be hard on one side of it, and a quiet one needs nothing."""
    for at in seams:
        if jolt(J, names, at) > most:
            J, G = mend(J, G, names, parents, at)
    return J, G


def under(q, top, parents):
    while q >= 0:
        if q == top:
            return True
        q = parents[q]
    return False


def turn(a, b):
    """The smallest rotation that brings direction a to b."""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(a @ b)
    x = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + x + x @ x / (1 + c)
