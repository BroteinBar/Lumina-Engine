# SPDX-License-Identifier: MPL-2.0
"""Does he stand on the ground? `lumina-compile check-footwork steps.json`, from `attack.gd --steps`.

Clothes and blades can be right while the body skates. Six things are measured on the finished play, as the player sees it:

    jump     a foot is somewhere else on the next tick: two clips joined without a step between them
    snap     the whole body does the same, unburnt and without a dash
    slide    a foot that stands on the floor travels over it: the body was moved, the legs were not
    weight   where the hips are between the feet, 0 over the back foot, 1 over the front one. A blow that starts
             and ends in the same place has no force in it
    turn     how far hips and chest turn into the blow. Measured on 11 recorded sword blows without a spin: hips 35 to 130 degrees, chest 60 to 190
    wrist    the angle between forearm and blade. Past about 120 degrees a hand cannot hold it

A hero who is burnt away or smeared into a dash may be anywhere, and so may everyone when the
camera cuts: those ticks are left out, with the ones beside them."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np

JUMP, SLIDE, SHIFT, LOW, WRIST, TURN = 0.20, 0.15, 0.20, 0.03, 125.0, 60.0


def check(d: Dict[str, Any]) -> Dict[str, Any]:
    R = d["rows"]
    tick = np.array([r[0] for r in R])
    hips, left, right = (np.array([r[i] for r in R], float) for i in (1, 2, 3))
    burn, smear, bend = (np.array([r[i] for r in R], float) for i in (5, 6, 7))
    away = (burn > 0.02) | (smear > 0.1)
    for c in d.get("cuts") or []:                             # nobody sees a jump on a camera cut
        away |= np.abs(tick - c) <= 1
    away = away | np.r_[away[1:], False] | np.r_[False, away[:-1]]
    warn, num = [], {}
    whole = np.linalg.norm(np.diff(hips[:, [0, 2]], axis=0), axis=1)
    whole[away[1:] | away[:-1]] = 0
    whole = whole - np.maximum(np.r_[0, whole[:-1]], np.r_[whole[1:], 0])     # a fast dive is as fast on the ticks beside it; a snap is not
    k = int(whole.argmax())
    num["body, sudden step in one tick (m)"] = round(float(whole[k]), 3)
    if whole[k] > JUMP:
        warn.append("the whole body snaps %.2f m in one tick at tick %d: the next movement starts somewhere else than the last one ended" % (whole[k], tick[k + 1]))
    for name, F in (("left", left), ("right", right)):
        # against the hips: a body that dashes takes both along
        step = np.linalg.norm(np.diff((F - hips)[:, [0, 2]], axis=0), axis=1)
        step[away[1:] | away[:-1]] = 0
        k = int(step.argmax())
        num["%s foot, farthest in one tick (m)" % name] = round(float(step[k]), 3)
        if step[k] > JUMP:
            warn.append("the %s foot jumps %.2f m in one tick at tick %d: two movements are joined there with their feet in different places" % (name, step[k], tick[k + 1]))
        low = (F[:, 1] < d["ankle"] + LOW) & ~away
        worst, at, i = 0.0, 0, 0
        while i < len(R):
            if not low[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(R) and low[j + 1]:
                j += 1
            far = float(np.linalg.norm(np.diff(F[i:j + 1][:, [0, 2]], axis=0), axis=1).sum()) if j > i else 0.0
            if far > worst:
                worst, at = far, i
            i = j + 1
        num["%s foot, farthest slid while it stands (m)" % name] = round(worst, 3)
        if worst > SLIDE:
            warn.append("the %s foot slides %.2f m over the floor without being lifted, from tick %d: the body travels and the legs do not walk" % (name, worst, tick[at]))
    gap = left[:, [0, 2]] - right[:, [0, 2]]
    wide = np.linalg.norm(gap, axis=1)
    on_left = ((hips - right)[:, [0, 2]] * gap).sum(1) / np.maximum(wide, 1e-6) ** 2
    ahead = np.where(left[:, 0] > right[:, 0], on_left, 1 - on_left)
    for h in d["hits"]:
        k = int(np.searchsorted(tick, h))
        span = np.arange(max(0, k - 36), min(len(R), k + 8))
        span = span[(~away[span]) & (wide[span] > 0.3)]
        if len(span) < 24:                                    # he appears just before the blow: there is no wind-up to judge
            continue
        moved = float(np.ptp(ahead[span]))
        num["weight moves before the blow at tick %d (of the stance)" % h] = round(moved, 2)
        if moved < SHIFT:
            warn.append("the weight hardly moves before the blow at tick %d (%.0f%% of the stance): wind up over the back foot and land over the front one" % (h, 100 * moved))
        if len(R[0]) > 9:
            turned = [np.degrees(np.unwrap(np.radians([r[i] for r in R]))) for i in (8, 9)]
            h_, c_ = (float(np.ptp(q[span])) for q in turned)
            num["turn into the blow at tick %d, hips and chest (degrees)" % h] = [round(h_), round(c_)]
            if c_ < TURN:
                warn.append("the chest turns only %.0f degrees into the blow at tick %d; recorded sword blows turn it 60 to 190: give the poses `turn`" % (c_, h))
    seen = bend[~away]
    if len(seen) and seen.max() > 0:
        num["forearm to blade, widest (degrees)"] = round(float(seen.max()), 0)
        if seen.max() > WRIST:
            warn.append("the blade is bent %.0f degrees from the forearm at tick %d: no wrist does that" % (seen.max(), tick[~away][int(seen.argmax())]))
    return {"numbers": num, "warnings": warn}


# ------------------------------------------------------------------------------------------- feet that stand

def _smooth(x: np.ndarray, n: int = 2) -> np.ndarray:
    k = np.array([1, 2, 3, 2, 1], float) if n == 2 else np.array([1, 2, 1], float)
    pad = len(k) // 2
    return np.apply_along_axis(lambda c: np.convolve(np.pad(c, pad, mode="edge"), k / k.sum(), "valid"), 0, x)


def pins(toe: np.ndarray, fps: float, floor: float = 0.05, slow: float = 0.45, least: int = 3) -> List[List[Any]]:
    """Where a foot stands: [[first frame, last frame, [x, z]], ...]. Low and slow is standing; places nearer than 7 cm are one place."""
    speed = np.r_[0.0, np.linalg.norm(np.diff(_smooth(toe[:, [0, 2]], 1), axis=0), axis=1) * fps]
    still = (toe[:, 1] < floor) & (speed < slow)
    out: List[List[Any]] = []
    i = 0
    while i < len(toe):
        if not still[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(toe) and still[j + 1]:
            j += 1
        if j - i + 1 >= least or i == 0 or j == len(toe) - 1:
            at = np.median(toe[i:j + 1][:, [0, 2]], axis=0)
            low_between = bool(out) and (toe[out[-1][1]:i + 1, 1] < floor + 0.02).all()
            if out and low_between and np.linalg.norm(at - out[-1][2]) < 0.07:
                out[-1][1] = j
            else:
                out.append([i, j, at])
        i = j + 1
    return out


def unskipped(spots: List[List[Any]], toe: np.ndarray, quick: int = 4, floor: float = 0.05) -> List[List[Any]]:
    """Where a foot stands, without the places it only skipped to: a movement model sometimes moves a foot flat over the floor in two frames, in
    the middle of standing. The place it stood at longer is kept for the whole time, and the next real step leaves from there."""
    out = [list(s) for s in spots]
    i = 0
    while i + 1 < len(out):
        (a0, a1, p), (b0, b1, q) = out[i], out[i + 1]
        if b0 - a1 <= quick and toe[a1:b0 + 1, 1].max() < floor and np.linalg.norm(q - p) >= 0.07:
            out[i:i + 2] = [[a0, b1, p if a1 - a0 >= b1 - b0 else q]]
        else:
            i += 1
    return out


def stand(J: np.ndarray, names: Sequence[str], fps: float, weights: Optional[Sequence[Sequence[float]]] = None, natural: bool = False) -> Dict[str, Any]:
    """A movement model drags feet from one place to the next. Here every foot is held where it stands and lifted when it travels, and the
    hips go where the recipe wants the weight. `weights`: [[frame, 0 over the back foot .. 1 over the front one], ...].

    `natural`: a movement told in prompts already steps like a person. Then a planted foot is only kept from drifting, and every step
    stays exactly as it was performed.

    Returns, frame by frame and in the clip's own metres from where the hips began: `feet` (the ankles; height counted from where an ankle is when the foot stands; then how high the toes are) and `shift`
    (what is added to the hips). The runtime solves the legs onto them, so that feet stand still on a hero of any proportions."""
    ix = {n: i for i, n in enumerate(names)}
    n, hip = len(J), J[:, ix["Hips"]].copy()
    ankle, steps, rests, tips = {}, {}, {}, {}
    for side in ("Left", "Right"):
        toe, ank = J[:, ix[side + "ToeBase"]].copy(), J[:, ix[side + "Foot"]]
        low = float(np.percentile(toe[:, 1], 5))
        toe[:, 1] -= low
        spots = pins(toe, fps)
        if natural:
            spots = unskipped(spots, toe)
        path, over = toe.copy(), np.zeros(n)
        for a, b, at in spots:
            path[a:b + 1, 0], path[a:b + 1, 2] = at
        for (_, a, p), (b, _, q) in zip(spots, spots[1:]):
            if b - a < 2:
                continue
            u = np.linspace(0, 1, b - a + 1)
            far = float(np.linalg.norm(q - p))
            flown = toe[a:b + 1, 1].max() > 0.09
            if flown or natural:                              # a real step: its own path, bent to begin and end on the spots
                off = (p - toe[a, [0, 2]])[None] * (1 - u)[:, None] + (q - toe[b, [0, 2]])[None] * u[:, None]
                path[a:b + 1][:, [0, 2]] = toe[a:b + 1][:, [0, 2]] + off
                for c, d in ((0, 0), (2, 1)):
                    path[a:b + 1, c] = toe[a:b + 1, c] + off[:, d]
                if not natural:
                    lo_, hi_ = min(p[1], q[1]) - 0.06, max(p[1], q[1]) + 0.06
                    path[a:b + 1, 2] = np.clip(path[a:b + 1, 2], lo_, hi_)       # on its way from one spot to the next it does not kick out behind either
            else:
                e = u * u * (3 - 2 * u)
                for c, d in ((0, 0), (2, 1)):
                    path[a:b + 1, c] = p[d] + (q[d] - p[d]) * e
            if natural:                                       # stepped as people do. Only where it already travels and is still flat on the floor is it raised a little
                if far >= 0.12:
                    gone = np.clip(((path[a:b + 1][:, [0, 2]] - p) @ (q - p)) / far ** 2, 0, 1)
                    over[a:b + 1] = 0.06 * np.sqrt(np.maximum(0.0, np.sin(np.pi * gone)))  # float32 sin(pi) rounds below zero
                continue
            over[a:b + 1] = np.sin(np.pi * u) * np.clip(0.28 * far, 0.05, 0.15)
            path[a:b + 1, 1] = np.maximum(path[a:b + 1, 1], over[a:b + 1])
        lift = ank - J[:, ix[side + "ToeBase"]]               # heel and ankle keep turning over the toes as they did
        both = path + lift
        rest_ = float(np.percentile(ank[:, 1] - low, 5))
        rests[side.lower()] = rest_
        both[:, 1] = np.maximum(both[:, 1], np.where(over > 0, rest_ + over, -9.0) if natural else rest_ + over)       # landing on the heel the toes are up and the ankle is not
        ankle[side.lower()] = both
        tips[side.lower()] = np.maximum(path[:, 1], 0.0)
        steps[side.lower()] = [[int(a), int(b), [round(float(v), 3) for v in at]] for a, b, at in spots]
    shift = np.zeros((n, 3))
    if weights:
        from scipy.interpolate import PchipInterpolator
        w = np.array(sorted(weights), float)
        L, R = ankle["left"], ankle["right"]
        front = np.where((L[:, 2] > R[:, 2])[:, None], L, R)
        back = np.where((L[:, 2] > R[:, 2])[:, None], R, L)
        wide = front[:, 2] - back[:, 2]
        now = (hip[:, 2] - back[:, 2]) / np.maximum(wide, 0.3)
        # only what is missing at the frames named is added, and it fades out before and after them
        need = np.array([(v - now[int(f)]) * wide[int(f)] for f, v in w])
        at = np.r_[max(0, w[0, 0] - 0.35 * fps), w[:, 0], min(n - 1, w[-1, 0] + 0.5 * fps)]
        val = np.r_[0.0, need, 0.0]
        keep = np.r_[True, np.diff(at) > 0]
        shift[:, 2] = PchipInterpolator(at[keep], val[keep])(np.clip(np.arange(n), at[0], at[-1]))
    # a leg is only so long. The weight goes as far as both feet allow with the hips a hand's breadth lower, and what is still
    # missing the hips come down for
    lengths = {}
    for side in ("Left", "Right"):
        lengths[side] = float(np.median(np.linalg.norm(J[:, ix[side + "Leg"]] - J[:, ix[side + "Shin"]], axis=1) + np.linalg.norm(J[:, ix[side + "Shin"]] - J[:, ix[side + "Foot"]], axis=1)))
    if weights:
        lo, hi = np.full(n, -9.0), np.full(n, 9.0)
        for side, long in lengths.items():
            socket, foot = J[:, ix[side + "Leg"]], ankle[side.lower()]
            tall = np.maximum(socket[:, 1] - 0.10 - foot[:, 1], 0.1)
            r = np.sqrt(np.maximum((0.985 * long) ** 2 - tall ** 2 - (socket[:, 0] - foot[:, 0]) ** 2, 0.0))
            lo, hi = np.maximum(lo, foot[:, 2] - r - socket[:, 2]), np.minimum(hi, foot[:, 2] + r - socket[:, 2])
        middle = (lo + hi) / 2
        lo, hi = np.minimum(lo, middle), np.maximum(hi, middle)
        shift[:, 2] = np.where(np.abs(shift[:, 2]) > 1e-6, np.clip(shift[:, 2], np.minimum(lo, 0), np.maximum(hi, 0)), 0)
    for side, long in lengths.items():
        socket = J[:, ix[side + "Leg"]] + shift
        d = ankle[side.lower()] - socket
        flat = np.minimum(np.linalg.norm(d[:, [0, 2]], axis=1), 0.985 * long)
        reach = np.sqrt((0.985 * long) ** 2 - flat ** 2)
        shift[:, 1] = np.minimum(shift[:, 1], shift[:, 1] + np.minimum(0, reach + d[:, 1]))
    shift = _smooth(shift)
    begin = hip[0]
    rows = lambda P: [[round(float(v), 4) for v in r] for r in P]
    return {"feet": {k: rows(np.c_[v[:, 0] - begin[0], v[:, 1] - rests[k], v[:, 2] - begin[2], np.where(tips[k] < 0.04, 0.0, tips[k])]) for k, v in ankle.items()}, "shift": rows(shift), "stands": steps}


def upright(J: np.ndarray, names: Sequence[str]) -> float:
    """How high the hips are when this skeleton stands: its legs' length, whatever it is doing in the first frame."""
    g = lambda k: J[:, list(names).index(k)]
    legs = [np.median(np.linalg.norm(g(s + "Leg") - g(s + "Shin"), axis=1) + np.linalg.norm(g(s + "Shin") - g(s + "Foot"), axis=1)) for s in ("Left", "Right")]
    ankle = min(np.percentile(g(s + "Foot")[:, 1], 5) for s in ("Left", "Right"))
    over = np.median(np.linalg.norm(g("Hips") - (g("LeftLeg") + g("RightLeg")) / 2, axis=1))
    return float(np.mean(legs) + ankle + over)


def from_standing(clip: Dict[str, Any], J: np.ndarray, names: Sequence[str]) -> None:
    """A clip is scaled to a hero by its hip height, taken from the first frame. One that begins in a crouch would be blown up by the difference
    and hang in the air: count its height, and its way down, from standing instead."""
    tall, first = upright(J, names), float(J[0, list(names).index("Hips"), 1])
    clip["hip_height"] = round(tall, 5)
    clip["root"] = [[r[0], round(r[1] + first - tall, 5), r[2]] for r in clip["root"]]


def one_stride(clip: Dict[str, Any], least: int = 16, most: int = 40) -> Dict[str, Any]:
    """One stride, left and right, out of a steady walk or run, closed into a ring: after the last frame comes the first again, `stride` metres
    farther on (the clip's own metres, as `root`). What is left between the two ends is spread over the whole stride, where nobody sees it. It begins as the left foot comes down.
    The last frame is the first one again, so that a player may blend up to it."""
    root = np.array(clip["root"], float)
    bones = {k: np.array(v, float) for k, v in clip["bones"].items()}
    feet = {k: np.array(v, float) for k, v in clip["feet"].items()}
    n = len(root)
    near = lambda i, j: float(sum(1 - abs(float(q[i] @ q[j])) for q in bones.values())) + 4 * abs(root[i, 1] - root[j, 1]) + 2 * sum(
        float(np.abs((F[i, :3] - root[i] * [1, 0, 1]) - (F[j, :3] - root[j] * [1, 0, 1])).sum()) for F in feet.values())
    lands = [i for i in range(n // 5, n - least) if feet["left"][i, 1] <= 0.02 < feet["left"][i - 1, 1]] or list(range(n // 5, n - least))
    _, a, b = min((near(i, j), i, j) for i in lands for j in range(i + least, min(n, i + most + 1)))
    u = np.linspace(0, 1, b - a + 1)[:, None]
    go = (root[b] - root[a]) * [1, 0, 1]
    turn = np.arctan2(go[0], go[2])                           # it goes straight ahead, whatever way it was performed
    c, s = np.cos(-turn), np.sin(-turn)
    ahead = lambda P: np.c_[P[:, 0] * c + P[:, 2] * s, P[:, 1], -P[:, 0] * s + P[:, 2] * c]
    far = float(np.hypot(go[0], go[2]))
    close = lambda P, step: P - u * (P[-1] - P[0] - step)
    out = {**clip, "frame_count": b - a + 1, "frames_used": [int(a), int(b + 1)], "stride": round(far, 5)}
    rows = lambda P: [[round(float(x), 5) for x in r] for r in P]
    from_ = root[a] * [1, 0, 1]
    out["root"] = rows(close(ahead(root[a:b + 1] - from_), np.array([0, 0, far])))
    out["feet"] = {k: rows(np.c_[close(ahead(F[a:b + 1, :3] - from_), np.array([0, 0, far])), close(F[a:b + 1, 3:], 0.0)]) for k, F in feet.items()}
    ring = {}
    for k, q in bones.items():
        q = q[a:b + 1].copy()
        for i in range(1, len(q)):
            if q[i] @ q[i - 1] < 0:
                q[i] = -q[i]
        q = q - u * (q[-1] - q[0])
        ring[k] = rows(q / np.linalg.norm(q, axis=1, keepdims=True))
    out["bones"] = ring
    if clip.get("contacts"):
        out["contacts"] = {k: [*v[a:b], v[a]] for k, v in clip["contacts"].items()}
    return out


# ------------------------------------------------------------------------------------------- a trunk that turns

def turn_body(clip: Dict[str, Any], turns: Sequence[Sequence[float]], lead: float = 2.0) -> None:
    """Turn hips and chest as far as the recipe says: [[frame, hips, chest], ...] in degrees, plus with the right shoulder back, minus with it
    in front, 0 square to the enemy. A pose read from a side view keeps about half the turn a real blow has. The hips arrive `lead` frames
    before the chest, legs keep their places, arms go with the chest, and the head goes on looking where it looked."""
    from scipy.interpolate import PchipInterpolator
    from scipy.spatial.transform import Rotation as R
    from .motion_retargeter import PARENT
    b, n = clip["bones"], int(clip["frame_count"])
    world: Dict[str, Any] = {}

    def of(name):
        if name not in world:
            own = R.from_quat(np.array(b[name]))
            world[name] = own if name == "hips" else of(PARENT[name]) * own
        return world[name]
    for name in b:
        of(name)

    def yaw(name):                                            # which way his left points, seen from above
        d = world[name].apply([1.0, 0.0, 0.0])
        return np.degrees(np.unwrap(np.arctan2(d[:, 2], d[:, 0])))
    t = np.array(sorted(turns), float)

    def missing(name, column, early):
        now = yaw(name)
        at = np.clip(t[:, 0] - early, 0, n - 1)
        need = t[:, column] - np.interp(t[:, 0], np.arange(n), now)
        at, need = np.r_[max(0.0, at[0] - 10), at, min(n - 1.0, at[-1] + 15)], np.r_[0.0, need, 0.0]
        keep = np.r_[True, np.diff(at) > 0]
        return PchipInterpolator(at[keep], need[keep])(np.clip(np.arange(n), at[0], at[-1]))
    dh, dc = missing("hips", 1, lead), missing("chest", 2, 0.0)
    about = lambda deg: R.from_rotvec(np.radians(-deg)[:, None] * np.array([[0.0, 1.0, 0.0]]))
    share = {"hips": dh, "spine": (dh + dc) / 2, "chest": dc, "upperChest": dc, "neck": dc * 0.4}
    new = {}
    for name in b:
        root = name
        while root not in ("chest", "upperChest", "neck", "head", "hips") and "Leg" not in root and "Foot" not in root and "Toes" not in root and root != "spine":
            root = PARENT[root]                               # an arm belongs to the chest
        if root in share:
            new[name] = about(share[root]) * world[name]
        else:
            new[name] = world[name]
    for name in b:
        q = (new[name] if name == "hips" else new[PARENT[name]].inv() * new[name]).as_quat()
        for i in range(1, n):
            if q[i] @ q[i - 1] < 0:
                q[i] = -q[i]
        b[name] = [[round(float(v), 5) for v in r] for r in q]


# ------------------------------------------------------------------------------------------- an arm that swings a weapon

COCKED, LET_GO, PAST = 100.0, 12.0, -30.0          # degrees between forearm and blade: held back, at the blow, carried past it


def swing_blade(clip: Dict[str, Any], swings: Sequence[Dict[str, float]], hand: str = "right") -> List[List[float]]:
    """Where a long blade points, frame by frame, when the arm swings it: [to his left, up, ahead, how sure].

    The arm leads and the blade is pulled along. In the wind-up the wrist is cocked and the blade lies back along the way the arm came;
    it stays back while the arm is already on its way down, is let go shortly before the blow, passes through the arm's line there and is
    carried on past it. All of it happens in the plane the forearm itself sweeps, so the blade can never go where the arm did not send it.
    `swings`: [{wind, hit, done}, ...] in seconds: the arm is furthest back, the blow lands, the blade has come to rest."""
    from scipy.interpolate import PchipInterpolator
    from scipy.spatial.transform import Rotation as R
    from .motion_retargeter import PARENT
    b, n, fps = clip["bones"], int(clip["frame_count"]), float(clip["fps"])

    def world(name):
        own = R.from_quat(np.array(b[name]))
        return own if name == "hips" else world(PARENT[name]) * own
    arm = world(hand + "LowerArm").apply([1.0 if hand == "left" else -1.0, 0.0, 0.0])
    arm = _smooth(arm, 1)
    arm /= np.linalg.norm(arm, axis=1, keepdims=True)
    out, sure, t = arm.copy(), np.zeros(n), np.arange(n) / fps
    for k, s in enumerate(swings):
        w, h, d = float(s["wind"]), float(s["hit"]), float(s["done"])
        i, j = int(round(w * fps)), min(n - 1, int(round(h * fps)) + 1)
        sweep = np.cross(arm[i:j], arm[i + 1:j + 1]).sum(0)
        if np.linalg.norm(sweep) < 0.15:
            raise ValueError("between %.2f s and %.2f s the forearm hardly turns, so there is no swing to hang a blade on" % (w, h))
        axis = sweep / np.linalg.norm(sweep)
        begin, end = w - float(s.get("ready", 0.30)), d + float(s.get("after", 0.35))
        # cocked as far as it takes to lie behind him: an arm that is folded back already needs little, and more would bring the blade round the front
        want = np.arange(25.0, COCKED + 1, 5.0)
        lies = R.from_rotvec(-np.radians(want)[:, None] * axis[None]).apply(arm[i])
        back = float(s.get("cocked", want[int((0.35 * lies[:, 1] - lies[:, 2]).argmax())]))
        at = [begin, w - 0.06, w + 0.35 * (h - w), h - 0.12 * (h - w), h + 0.03, d, end]
        angle = [min(35.0, back), back, back * 0.95, back * 0.42, LET_GO, PAST, 20.0]
        c = PchipInterpolator(at, angle)(np.clip(t, begin, end))
        blade = R.from_rotvec(-np.radians(c)[:, None] * axis[None]).apply(arm)
        part = np.clip(np.minimum((t - begin) / 0.2, (end - t) / 0.2), 0, 1)
        part = part * part * (3 - 2 * part)
        far = part > sure                                     # two swings that overlap: the nearer one has the say, gliding over
        mix = np.where((sure + part) > 0, part / np.maximum(sure + part, 1e-6), 0)[:, None]
        both = out * (1 - mix) + blade * mix
        out = np.where((part > 0)[:, None], both / np.maximum(np.linalg.norm(both, axis=1, keepdims=True), 1e-6), out)
        sure = np.where(far, part, sure)
    return [[round(float(v), 4) for v in q] + [round(float(u), 3)] for q, u in zip(out, sure)]
