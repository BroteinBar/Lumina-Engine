# SPDX-License-Identifier: MPL-2.0
"""A face as parts that mix: brows, eyes, mouth and teeth, each side by itself.

A head comes with whole faces (happy, angry) and, usually, with the parts they are made of. The parts are what makes an expression
of one's own: here every one of them that moves the brows, the eyes or the mouth also gets a left and a right half, so that a
corner of a mouth can lift alone. The runtime names them `brow.angry`, `mouth.joy.left` (LuminaFaceController)."""
from __future__ import annotations

import re
from typing import List

import numpy as np

PART = re.compile(r"Fcl_(BRW|EYE|MTH)_(\w+)$")
SOFT = 0.012                                                  # metres over which one half fades into the other


def split_sides(prims: List, names: List[str]) -> int:
    """Append a `_L` and an `_R` half of every face part that has none yet. -> how many parts were split."""
    todo = [i for i, n in enumerate(names) if PART.search(n) and not re.search(r"_[LR]$", n) and n + "_L" not in names]
    if not todo:
        return 0
    middle = [np.average(p.attrs["POSITION"][:, 0]) for p in prims if len(p.attrs["POSITION"])]
    for p in prims:
        if len(p.targets) != len(names):
            return 0
    centre = 0.0 if abs(float(np.mean(middle))) < 0.02 else float(np.mean(middle))
    for p in prims:
        x = (p.attrs["POSITION"][:, 0] - centre) / SOFT
        left = np.clip(0.5 + 0.5 * x, 0, 1)
        left = (left * left * (3 - 2 * left))[:, None]        # the character's left is +x
        for i in todo:
            for w in (left, 1.0 - left):
                p.targets.append({k: v * w for k, v in p.targets[i].items()})
    for i in todo:
        names += [names[i] + "_L", names[i] + "_R"]
    return len(todo)


def bared_grin(prims: List, names: List[str], white: List[np.ndarray]) -> bool:
    """Append `Fcl_MTH_Grin`: lips drawn wide with the corners up, and both rows of teeth shut behind them.

    The shapes a head comes with open the jaw as soon as the lips part, so a grin through clenched teeth cannot be mixed from them.
    Here the lips follow joy and fun, and each row of teeth is drawn out until its edge meets the other's. `white` says for every
    primitive which of its vertices are painted white, and a row is known by where joy takes it: the upper one up, the lower one down."""
    at = {n.rsplit("Fcl_", 1)[-1]: i for i, n in enumerate(names)}
    if "MTH_Joy" not in at or "MTH_Fun" not in at or "MTH_Grin" in at:
        return False
    if any(len(p.targets) != len(names) for p in prims):
        return False
    made = []
    moved = [w & (np.linalg.norm(p.targets[at["MTH_Joy"]]["POSITION"], axis=1) > 1e-5) for p, w in zip(prims, white)]
    mouth = int(np.argmax([m.sum() for m in moved]))          # the teeth are where most of the white moves; a highlight on the chin is none
    side = float(np.abs(prims[mouth].attrs["POSITION"][:, 0]).max())
    for n, (p, teeth) in enumerate(zip(prims, moved)):
        joy, fun = p.targets[at["MTH_Joy"]], p.targets[at["MTH_Fun"]]
        d = {k: 0.8 * joy[k] + 0.6 * fun[k] for k in joy}
        lips = np.linalg.norm(joy["POSITION"], axis=1) > 1e-5
        far = np.clip(np.abs(p.attrs["POSITION"][:, 0]) / side, 0, 1.0) ** 2 * np.clip(np.linalg.norm(joy["POSITION"], axis=1) / 0.008, 0, 1)
        d["POSITION"] = d["POSITION"] + np.stack([0.30 * joy["POSITION"][:, 0], 0.0065 * far, 0 * lips], 1)       # wider than either, and the corners up hard
        made.append(d)
        if n != mouth:
            continue
        up = teeth & (joy["POSITION"][:, 1] > 0)
        low = teeth & ~up
        if up.sum() < 8 or low.sum() < 8:
            continue
        q = p.attrs["POSITION"] + d["POSITION"]
        x = np.abs(q[:, 0] - np.median(q[teeth, 0]))
        bins = np.linspace(0, float(x[teeth].max()) + 1e-6, 9)
        mids = (bins[1:] + bins[:-1]) / 2

        def edge(row, best, worst):
            out = np.array([best(q[row & (x >= a) & (x < b), 1]) if (row & (x >= a) & (x < b)).any() else np.nan for a, b in zip(bins, bins[1:])])
            ok = ~np.isnan(out)
            return np.interp(x, mids[ok], out[ok])
        bite_up, gum_up = edge(up, np.min, np.max), edge(up, np.max, np.min)
        bite_low, gum_low = edge(low, np.max, np.min), edge(low, np.min, np.max)
        meet = (bite_up + bite_low) / 2
        d["POSITION"][teeth, 0] += 0.10 * q[teeth, 0]         # into the corners
        for row, bite, gum, over in ((up, bite_up, gum_up, -0.0008), (low, bite_low, gum_low, 0.0008)):
            u = np.clip((q[row, 1] - gum[row]) / np.where(np.abs(bite - gum) < 1e-5, 1e-5, bite - gum)[row], 0, 1)
            d["POSITION"][row, 1] += u * ((meet - bite)[row] + over)
    for p, d in zip(prims, made):
        p.targets.append({k: v.astype(p.targets[0][k].dtype) for k, v in d.items()})
    names.append(re.sub(r"MTH_Joy$", "MTH_Grin", names[at["MTH_Joy"]]))
    return True


def wide_stare(prims: List, names: List[str], larger: float = 1.12, lower: float = 0.10) -> bool:
    """Append `Fcl_EYE_Stare`: the lids of the surprised eye round an iris that is whole, large and in the middle.

    Surprise shrinks the iris, which reads as shock; a threat has it big and all of it seen. The iris is known by exactly that: it is
    what surprise draws together. `lower` is how far it comes down from under the upper lid, in its own heights."""
    at = {n.rsplit("Fcl_", 1)[-1]: i for i, n in enumerate(names)}
    if "EYE_Surprised" not in at or "EYE_Stare" in at or any(len(p.targets) != len(names) for p in prims):
        return False
    made, found = [], False
    for p in prims:
        d = {k: v.copy() for k, v in p.targets[at["EYE_Surprised"]].items()}
        pos = p.attrs["POSITION"]
        for side in (pos[:, 0] > 0, pos[:, 0] <= 0):
            if side.sum() < 8:
                continue
            q, m = pos[side][:, :2], d["POSITION"][side][:, :2]
            c = (q.max(0) + q.min(0)) / 2
            pull = float((m * (q - c)).sum() / max(((q - c) ** 2).sum(), 1e-12))
            rest = float(np.linalg.norm(m - pull * (q - c), axis=1).max())
            if pull < -0.05 and rest < 0.002:                 # drawn together evenly from all sides
                found = True
                h = float(np.ptp(q[:, 1]))
                new = np.zeros((int(side.sum()), 3))
                new[:, :2] = (larger - 1) * (q - c) - np.array([0, lower * h])
                d["POSITION"][side] = new
        made.append(d)
    if not found:
        return False
    for p, d in zip(prims, made):
        p.targets.append(d)
    names.append(re.sub(r"EYE_Surprised$", "EYE_Stare", names[at["EYE_Surprised"]]))
    return True


def painted_white(uvs: np.ndarray, picture: np.ndarray) -> np.ndarray:
    """Which vertices sit on white paint, as teeth do (`picture`: height x width x RGB, 0 to 255)."""
    h, w = picture.shape[:2]
    c = picture[(uvs[:, 1] % 1.0 * (h - 1)).astype(int), (uvs[:, 0] % 1.0 * (w - 1)).astype(int), :3].astype(float)
    return (c.min(axis=1) > 190) & (np.ptp(c, axis=1) < 40)
