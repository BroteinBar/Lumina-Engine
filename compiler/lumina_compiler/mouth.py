# SPDX-License-Identifier: MPL-2.0
"""A mouth that opens, for a body sculpted with its mouth shut.

The recipe gives the line of the lips as points in the painting of its left side (`paint_left_*.png`, 1024 pixels), from the tip of the snout back to the corner:

    mouth: {line: [[62, 496], [100, 492], [135, 480], [165, 478], [196, 472]], teeth: 7}

The skin is cut along that line, right through the head. What is below follows a new bone called `jaw`, hinged at the corner; both halves get an inside, with a
tongue and teeth. Behind the corner the skin stays whole and stretches."""
from __future__ import annotations

from typing import Any, Dict, Sequence

import numpy as np

COLOURS = {"gum": (104, 34, 44), "tongue": (188, 86, 92), "tooth": (236, 226, 200), "deep": (46, 14, 22)}


def lips(line: Sequence[Sequence[float]], cam: Dict[str, float], res: int = 1024) -> np.ndarray:
    """Picture points as (ahead, up) in metres, from the corner to the tip."""
    p = np.asarray(line, float)
    s = cam["size"]
    q = np.c_[cam["cz"] - (p[:, 0] / res - 0.5) * s, cam["cy"] + (0.5 - p[:, 1] / res) * s]
    return q[np.argsort(q[:, 0])]


def smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def open_mouth(V: np.ndarray, uv: np.ndarray, W: np.ndarray, F: np.ndarray, line: np.ndarray, head: int, teeth: int = 7) -> Dict[str, Any]:
    """The cut body, its weights with one column more (the jaw), and the inside as a second mesh with a colour name per point."""
    zc, tip = float(line[0, 0]), float(line[-1, 0])
    long = tip - zc
    over = lambda P: P[:, 1] - np.interp(P[:, 2], line[:, 0], line[:, 1])
    s, front = over(V), V[:, 2] > zc
    cut = front[F].all(1) & (np.sign(s[F]).min(1) < 0) & (np.sign(s[F]).max(1) > 0)
    newV, newU, newW, tris, rim = [V], [uv], [W], [F[~cut]], []
    base = len(V)
    side = np.where(s >= 0, 1, -1)
    for t in F[cut]:
        lone = next(i for i in range(3) if side[t[i]] != side[t[(i + 1) % 3]] and side[t[i]] != side[t[(i + 2) % 3]])
        a, b, c = t[lone], t[(lone + 1) % 3], t[(lone + 2) % 3]
        for mine in (0, 1):                                   # each half gets points of its own on the cut
            for x, y in ((a, b), (a, c)):
                k = s[x] / (s[x] - s[y])
                newV.append((V[x] + (V[y] - V[x]) * k)[None])
                newU.append((uv[x] + (uv[y] - uv[x]) * k)[None])
                newW.append((W[x] + (W[y] - W[x]) * k)[None])
        p, q, r, u = base, base + 1, base + 2, base + 3
        base += 4
        tris += [np.array([[a, p, q]]), np.array([[r, b, c]]), np.array([[r, c, u]])]
        side = np.append(side, [side[a], side[a], side[b], side[b]])
        rim += [p, q]
    V, uv, W, F = np.concatenate(newV), np.concatenate(newU), np.concatenate(newW), np.concatenate(tris)
    s = over(V)
    below = side < 0
    ahead = V[:, 2] - zc
    give = smooth((ahead + 0.10 * long) / (0.34 * long)) * below
    soft = ahead < 0.10 * long                                # at the corner the skin passes from one to the other without a step
    give = np.where(soft, give * smooth(-s / (0.10 * long)), give)
    W = np.c_[W * (1 - give)[:, None], give]
    jaw = W.shape[1] - 1
    # the inside: a palate above, a floor below, as wide as the lips
    R = V[rim]
    n, m = 14, 9
    z = np.linspace(zc + 0.02 * long, tip - 0.05 * long, n)
    mid, half = np.zeros(n), np.zeros(n)
    for i, zi in enumerate(z):
        near = R[(R[:, 2] > zi) & (R[:, 2] < zi + 0.09 * long)]      # a snout narrows forward: measured ahead, the inside never sticks out
        if len(near) < 2:
            near = R[np.argsort(np.abs(R[:, 2] - zi))[:6]]
        mid[i], half[i] = (near[:, 0].max() + near[:, 0].min()) / 2, (near[:, 0].max() - near[:, 0].min()) / 2
    y = np.interp(z, line[:, 0], line[:, 1])
    skin = V[(V[:, 2] > zc) & below[: len(V)]]
    chin = np.array([skin[np.abs(skin[:, 2] - zi) < 0.06 * long][:, 1].min() if (np.abs(skin[:, 2] - zi) < 0.06 * long).any() else yi - 0.02 for zi, yi in zip(z, y)])
    deep = 0.55 * np.maximum(y - chin, 0.004)
    P, T, C, B = [], [], [], []

    def add(points, faces, colour, bone):
        T.append(np.asarray(faces) + sum(len(x) for x in P))
        P.append(np.asarray(points, float))
        C.extend([colour] * len(points))
        B.extend([bone] * len(points))
    a = np.linspace(-1, 1, m)
    grid = np.array([[i * m + j, i * m + j + 1, (i + 1) * m + j] for i in range(n - 1) for j in range(m - 1)] + [[i * m + j + 1, (i + 1) * m + j + 1, (i + 1) * m + j] for i in range(n - 1) for j in range(m - 1)])
    X = mid[:, None] + half[:, None] * 0.955 * a[None]
    bow = 1 - a[None] ** 2
    Z = np.repeat(z[:, None], m, 1)
    add(np.stack([X, y[:, None] + bow * deep[:, None] * 0.8, Z], -1).reshape(-1, 3), grid, "gum", head)
    add(np.stack([X, y[:, None] - bow * deep[:, None], Z], -1).reshape(-1, 3), grid[:, ::-1], "gum", jaw)
    back = np.concatenate([np.stack([X[0], y[0] + bow[0] * deep[0] * 0.8, Z[0]], -1), np.stack([X[0], y[0] - bow[0] * deep[0], Z[0]], -1)])
    add(back, [[j, j + 1, m + j] for j in range(m - 1)] + [[j + 1, m + j + 1, m + j] for j in range(m - 1)], "deep", head)      # nobody looks through to the other side
    k = 6                                                     # the tongue lies in the floor
    tz = np.linspace(z[0], z[0] + 0.80 * (z[-1] - z[0]), n)
    wide = 0.52 * np.interp(tz, z, half) * np.sqrt(np.clip(1 - np.linspace(0, 1, n) ** 6, 0.02, 1))
    ty, tm = np.interp(tz, z, y) - 0.62 * np.interp(tz, z, deep), np.interp(tz, z, mid)
    b = np.linspace(-1, 1, k)
    g2 = [[i * k + j, i * k + j + 1, (i + 1) * k + j] for i in range(n - 1) for j in range(k - 1)] + [[i * k + j + 1, (i + 1) * k + j + 1, (i + 1) * k + j] for i in range(n - 1) for j in range(k - 1)]
    add(np.stack([tm[:, None] + wide[:, None] * b[None], ty[:, None] + (1 - b[None] ** 2) * 0.35 * np.interp(tz, z, deep)[:, None] - 0.10 * np.interp(tz, z, deep)[:, None] * (np.abs(b[None]) < 0.25), np.repeat(tz[:, None], k, 1)], -1).reshape(-1, 3), np.array(g2)[:, ::-1], "tongue", jaw)
    for up in (1, -1):                                        # teeth stand just inside the lips; shut, they are hidden in the other half
        for i in range(teeth):
            u = 0.16 + 0.80 * (i + (0.5 if up < 0 else 0.0)) / teeth
            zi = z[0] + u * (z[-1] - z[0])
            tall = long * (0.085 if i in (teeth - 2,) else 0.052) * (1.0 if up > 0 else 0.85)
            tall = min(tall, 0.8 * float(np.interp(zi, z, y - chin)))
            r = 0.33 * tall
            for sx in (-1, 1):
                c = np.array([np.interp(zi, z, mid) + sx * 0.86 * np.interp(zi, z, half), np.interp(zi, z, y) + up * 0.25 * tall, zi])
                ring = [c + [r * np.cos(q), 0, r * 1.2 * np.sin(q)] for q in np.linspace(0, 2 * np.pi, 6, endpoint=False)]
                point = c + [-sx * 0.15 * tall, -up * 1.25 * tall, -0.12 * tall]
                f = [[j, (j + 1) % 6, 6] if up < 0 else [(j + 1) % 6, j, 6] for j in range(6)]
                add(ring + [point], f, "tooth", head if up > 0 else jaw)
    names = list(COLOURS)
    inside = {"V": np.concatenate(P), "F": np.concatenate(T), "bone": np.array(B), "uv": np.array([[(names.index(c) + 0.5) / len(names), 0.5] for c in C]),
              "picture": np.array([[COLOURS[c] for c in names for _ in range(4)]] * 4, np.uint8)}
    hinge = np.array([float(np.median(R[:, 0])), float(line[0, 1]) - 0.02 * long, zc])
    return {"V": V, "uv": uv, "W": W, "F": F, "inside": inside, "hinge": hinge, "lower": below, "rim": np.array(rim)}
