# SPDX-License-Identifier: MPL-2.0
"""Movement for a four-legged body, made of what moves an animal and not of poses.

    lumina-compile animate-creature --character <bundle> skarn.beast.yaml [--out <bundle>/moves]

    version: 1
    id: skarn_pounce
    acts:                                   # one after the other, without a seam; lengths in metres, times in seconds
      - {do: stand, seconds: 1.0}
      - {do: walk, by: 1.4, speed: 0.9}     # by: how far; minus walks backwards
      - {do: roar, seconds: 1.8}
      - {do: pounce, by: 1.5, high: 0.35}
      - {do: claw, side: right}
      - {do: spin, side: right}           # once round on stepping paws; the tail comes last and hits
      - {do: stand, seconds: 0.6}
    loop: true                              # only of `stand`: breathing, a look round, the tail; it ends as it begins
    opened: 10                              # degrees a waiting animal is turned toward the camera

**Feet.** Every paw stands in one place until it is lifted, travels in an arc and lands where the body will be when it carries weight again. A walk is
the walk of heavy animals: hind left, fore left, hind right, fore right, three feet on the ground most of the time.
**Body.** Hips and shoulders have a height each. The spine bends sideways with the steps, hips one way and shoulders the other, and arches and stretches in a leap.
A leap is thrown: from the last push to the first paw on the ground nothing but gravity acts.
**Heavy** (0 to 1, 0.8 if left out). Real gravity looks weightless from where a battle is filmed: a heavy animal falls up to twice as fast here, leaps low and short, drops onto each front paw as it walks, and sinks deep into a landing before it moves again.
**Weight.** Head and tail are not posed. They are pulled toward where they should be by springs, so they start late and swing on."""
from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import yaml

from .body_plan import BodyPlan
from .provenance import stamp
from .skeleton import Skeleton, arc, norm, rot_x, rot_y, rot_z
from .solver import Goals, LimbGoal, solve

FPS = 60.0
G = 9.81
KEYS = {"version", "id", "acts", "loop", "opened", "seed", "heavy"}
ACTS = {"stand": {"seconds", "glance"}, "walk": {"by", "speed", "stride"}, "roar": {"seconds", "high"}, "pounce": {"by", "high", "gather"}, "claw": {"side", "reach", "high"},
        "bite": {"by"}, "spin": {"side", "seconds"}, "stagger": {"by"}}
# channels, all zero at rest. Heights and shifts in leg lengths, angles in degrees; + pitch and + bend are downward, + sideways is to its left
CHANNELS = ("rear", "front", "shift", "sway", "arch", "side", "roll", "yaw", "nod", "turn", "crane", "tail_up", "tail_side", "stiff_tail", "jaw")


def smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * x * (x * (6 * x - 15) + 10)


class Track:
    """Values at moments, with a curve through them that never overshoots and has no corners (monotone cubic)."""

    def __init__(self):
        self.t: List[float] = [0.0]
        self.v: List[float] = [0.0]

    def key(self, t: float, v: float) -> None:
        if t <= self.t[-1] + 1e-4:
            self.v[-1] = v
        else:
            self.t.append(t)
            self.v.append(v)

    def hold(self, t: float) -> None:
        self.key(t, self.v[-1])

    def __call__(self, t: np.ndarray) -> np.ndarray:
        T, V = np.array(self.t), np.array(self.v)
        if len(T) == 1:
            return np.full(len(t), V[0])
        h, d = np.diff(T), np.diff(V) / np.diff(T)
        m = np.zeros(len(T))
        same = d[1:] * d[:-1] > 0
        w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            mid = (w1 + w2) / (w1 / d[:-1] + w2 / d[1:])
        m[1:-1] = np.where(same, mid, 0.0)
        k = np.clip(np.searchsorted(T, t, side="right") - 1, 0, len(h) - 1)
        x = np.clip((t - T[k]) / h[k], 0, 1)
        return V[k] * (1 + 2 * x) * (1 - x) ** 2 + h[k] * m[k] * x * (1 - x) ** 2 + V[k + 1] * x * x * (3 - 2 * x) + h[k] * m[k + 1] * x * x * (x - 1)


HANG = Track()                                                # a paw peels off heel first, hangs, and reaches toes up for the ground
for _x, _v in ((0.28, 38.0), (0.76, -10.0), (1.0, 0.0)):
    HANG.key(_x, _v)


class Score:
    """Everything that will happen, written down act by act before a single frame is posed."""

    def __init__(self, sk: Skeleton, plan: BodyPlan, noise: Callable[[str], float], heavy: float):
        self.sk, self.plan, self.noise, self.heavy = sk, plan, noise, heavy
        self.g = G * (1 + heavy)
        self.leg = float(plan.units["leg"])
        self.t = 0.0
        self.z = 0.0                                          # how far the body has come
        self.ch = {c: Track() for c in CHANNELS}
        # a leg turns over its paw: the lowest bone of it is what stands, the ankle above it moves
        self.low = {n: [j for j in dict.fromkeys(l.end or [l.effector])] for n, l in plan.limbs.items() if l.role == "leg"}
        self.feet = {n: sk.rest[js[-1]].copy() for n, js in self.low.items()}
        if sorted(self.feet) != ["leg_bl", "leg_br", "leg_fl", "leg_fr"]:
            raise ValueError("this body does not walk on four legs (%s)" % ", ".join(sorted(self.feet) or ["none"]))
        self.steps: Dict[str, List[Dict[str, Any]]] = {n: [] for n in self.feet}
        self.at = {n: 0.0 for n in self.feet}                 # each paw's way ahead of its place at the start
        self.round = {n: 0.0 for n in self.feet}              # and how far it has gone round the middle of the body, degrees to its left
        self.turns: List[Tuple[float, float, Callable]] = []  # stretches in which the body turns: (from, to, degrees(t))
        self.lash: Optional[Tuple[float, float, str]] = None
        self.way: List[Tuple[float, float, Callable]] = []    # stretches (from, to, z(t), y(t)) of the body's path
        self.walks: List[Tuple[float, float, Callable, float]] = []
        self.swipes: List[Dict[str, Any]] = []
        self.marks: Dict[str, float] = {}
        self.hit: Optional[float] = None
        self.floor = min(p[1] for p in self.feet.values())
        self.middle = np.mean(list(self.feet.values()), axis=0) * [1, 0, 1]
        self.trunk = float(np.mean([self.feet[n][2] for n in ("leg_fl", "leg_fr")]) - np.mean([self.feet[n][2] for n in ("leg_bl", "leg_br")]))

    def keys(self, at: float, **values: float) -> None:
        for c, v in values.items():
            self.ch[c].key(self.t + at, v)

    def rest(self, seconds: float, but: Sequence[str] = ()) -> None:
        """Every channel holds where it is and is back at rest `seconds` from now."""
        for c in CHANNELS:
            if c not in but:
                self.ch[c].hold(self.t)
                self.ch[c].key(self.t + seconds, 0.0)

    def hold(self) -> None:
        for c in CHANNELS:
            self.ch[c].hold(self.t)

    def step(self, leg: str, a: float, b: float, to: float, lift: float, how: str = "step", round_: Optional[float] = None) -> None:
        r0, r1 = self.round[leg], self.round[leg] if round_ is None else round_
        self.steps[leg].append({"a": self.t + a, "b": self.t + b, "from": self.at[leg], "to": to, "lift": lift * self.leg, "how": how, "r0": r0, "r1": r1})
        self.at[leg], self.round[leg] = to, r1

    def heading(self, t: float) -> float:
        h = 0.0
        for a, b, f in self.turns:
            if t >= a:
                h = f(min(t, b) - a)
        return h

    def go(self, seconds: float, z: Callable, y: Callable = lambda t: np.zeros_like(t)) -> None:
        self.way.append((self.t, self.t + seconds, z, y))
        self.z = float(z(np.array([seconds]))[0])

    # ------------------------------------------------------------------------------------ acts
    def stand(self, seconds: float = 1.0, glance: float = 0.0) -> None:
        self.hold()
        if glance:
            self.keys(seconds * 0.25, turn=0)
            self.keys(seconds * 0.45, turn=glance, nod=-3)
            self.keys(seconds * 0.70, turn=glance * 0.9, nod=-2)
            self.keys(seconds * 0.95, turn=0, nod=0)
        z = self.z
        self.go(seconds, lambda t: np.full_like(t, z))
        self.t += seconds

    def walk(self, by: float, speed: float = 1.2, stride: float = 0.0) -> None:
        """One stride: every paw once. It gets going and comes to rest over a third of a stride's time, and stops with its paws under it."""
        stride = stride or 1.55 * self.leg
        way = abs(by)
        n = max(1, int(round(way / stride)))
        stride, sign = way / n, float(np.sign(by))
        ramp = 0.45 * stride / speed
        T = way / speed + ramp                                # a ramp at each end costs half its length
        z0 = self.z

        def phase(t):                                         # strides done
            t = np.asarray(t, float)
            v = lambda x: x * x / (2 * ramp)
            s = np.where(t < ramp, v(np.clip(t, 0, ramp)), np.where(t < T - ramp, ramp / 2 + (t - ramp), (T - ramp) - v(np.clip(T - t, 0, ramp))))
            return s * speed / stride
        grid = np.linspace(0, T, 2400)
        P = phase(grid)
        when = lambda p: float(np.interp(p, P, grid))
        self.hold()
        duty = 0.66
        order = {"leg_bl": 0.0, "leg_fl": 0.25, "leg_br": 0.5, "leg_fr": 0.75}
        if sign < 0:
            order = {"leg_fl": 0.0, "leg_bl": 0.25, "leg_fr": 0.5, "leg_br": 0.75}
        for leg, o in order.items():
            for k in range(n + 1):
                a, b = k + o, k + o + (1 - duty)
                if a >= n - 1e-6:
                    break
                b = min(b, n)
                carried = min(b + duty / 2, n)                # it lands under where the body will be half way through its next stand
                self.step(leg, when(a), max(when(b), when(a) + 0.13), z0 + sign * stride * carried, 0.17)
        after = 0.0
        for leg in order:                                     # whoever stands too far off takes one last small step
            if abs(self.at[leg] - (z0 + by)) > 0.02 * self.leg:
                a = max(T - 0.24 + after, self.steps[leg][-1]["b"] - self.t + 0.02)
                self.step(leg, a, a + 0.24, z0 + by, 0.10)
                after += 0.12
        tail = max(s[-1]["b"] for s in self.steps.values() if s) - self.t
        total = max(T, tail)
        self.go(total, lambda t: z0 + sign * stride * phase(np.minimum(t, T)))
        self.walks.append((self.t, self.t + T, phase, sign))
        self.keys(0.35, rear=0.03, front=0.03, nod=4 if sign > 0 else 0, crane=0.1)
        self.keys(T - 0.3, rear=0.03, front=0.03, nod=4 if sign > 0 else 0, crane=0.1)
        self.keys(total + 0.15, rear=0, front=0, nod=0, crane=0)
        self.t += total

    def roar(self, seconds: float = 1.9, high: float = 1.0) -> None:
        self.hold()
        z = self.z
        a, b, c = 0.50, 0.68, seconds - 0.55                  # draws breath, throws the head up, holds, comes down
        self.keys(a, front=0.24, rear=0.03, shift=-0.12, nod=18, arch=6, crane=-0.4, tail_up=-6, jaw=4)
        self.keys(b, front=-0.13 * high, rear=0.05, shift=0.06, nod=-30 * high, arch=-9, crane=0.8, tail_up=22, stiff_tail=1, jaw=40)
        self.keys(b + 0.16, front=-0.08 * high, nod=-24 * high, shift=0.02, jaw=34)
        for k in range(int((c - b - 0.2) / 0.11)):            # the breath shakes the head
            s = 1 - k * 0.11 / (c - b)
            self.keys(b + 0.2 + k * 0.11, turn=(4.5 if k % 2 else -4.5) * s, nod=-25 * high + 2 * (k % 2), front=-0.08 * high + 0.012 * (k % 2), jaw=36 + 4 * (k % 2))
        self.keys(c, front=-0.07 * high, nod=-22 * high, turn=0, arch=-7, tail_up=16, stiff_tail=0.6, jaw=30)
        self.t += seconds - 0.55
        self.marks["roar"] = self.t - (c - b)
        self.rest(0.75)
        self.go_still(seconds, z)

    def go_still(self, seconds: float, z: float) -> None:
        start = self.t - (seconds - 0.55)
        self.way.append((start, start + seconds + 0.2, lambda t: np.full_like(t, z), lambda t: np.zeros_like(t)))
        self.t = start + seconds + 0.2

    def pounce(self, by: float = 1.4, high: float = 0.28, gather: float = 0.42) -> None:
        self.hold()
        L, z0 = self.leg, self.z
        vy = np.sqrt(2 * self.g * high)
        air = 2 * vy / self.g                                      # thrown up and caught at the same height
        push = 0.11
        off = gather + push
        run = by / (air + 0.5 * push + 0.10)                  # how fast it flies
        back = 0.20 * L
        land = off + air

        def z(t):
            t = np.asarray(t, float)
            g = z0 - back * smooth(t / gather)
            p = z0 - back + run * np.clip(t - gather, 0, push) ** 2 / (2 * push)
            f = z0 - back + run * push / 2 + run * np.clip(t - off, 0, air)
            end = z0 - back + run * push / 2 + run * air
            slide = z0 + by - end                             # what is left is braked away with bent legs
            s = end + slide * (1 - np.exp(-np.clip(t - land, 0, None) * run / max(slide, 1e-3)))
            return np.where(t < gather, g, np.where(t < off, p, np.where(t < land, f, s)))

        def y(t):
            u = np.clip(np.asarray(t, float) - off, 0, air)
            return vy * u - self.g * u * u / 2
        self.keys(gather * 0.75, rear=0.36, front=0.36, arch=11, nod=-6, crane=-0.5, tail_up=-8, tail_side=10)
        self.keys(gather, rear=0.42, front=0.34, arch=14, nod=-8, crane=-0.6, tail_side=-8, jaw=6)
        self.keys(off, rear=-0.10, front=-0.12, arch=-12, nod=2, crane=0.9, tail_up=-10, tail_side=0, stiff_tail=0.6)
        self.keys(off + air * 0.5, rear=0.06, front=0.05, arch=-3, nod=4, crane=1.0, tail_up=18, jaw=34)
        self.keys(land, rear=-0.02, front=0.06, arch=4, nod=-6, crane=0.8, tail_up=26, jaw=38)
        w = self.heavy                                        # shoulders first, then the hips crash down behind them; it stays down a moment before it rises
        self.keys(land + 0.08, front=0.30 + 0.24 * w, rear=0.10, arch=13, nod=2 + 10 * w, crane=0.1, tail_up=10, stiff_tail=0, jaw=3)
        self.keys(land + 0.17, front=0.28 + 0.20 * w, rear=0.30 + 0.18 * w, arch=10, nod=0, tail_up=-10)
        self.keys(land + 0.30, front=0.26 + 0.16 * w, rear=0.24 + 0.14 * w, arch=8, nod=-8, tail_up=-6)
        self.keys(land + 0.58, front=0.05, rear=0.06, arch=1, nod=-3, crane=0, jaw=0)
        self.marks["leap"] = self.t + off
        self.hit = self.hit if self.hit is not None else self.t + land - 0.02
        self.marks["land"] = self.t + land
        goal = z0 + by
        for leg, a, b in (("leg_fl", gather + 0.03, land + 0.01), ("leg_fr", gather + 0.05, land - 0.015), ("leg_bl", off - 0.01, land + 0.07), ("leg_br", off, land + 0.10)):
            self.step(leg, a, b, goal, 0.30 if leg[4] == "f" else 0.24, "leap")
        total = land + 0.70
        self.go(total, z, y)
        self.t += land + 0.58
        self.rest(0.40)
        self.t += total - (land + 0.58)

    def claw(self, side: str = "right", reach: float = 1.0, high: float = 0.55) -> None:
        self.hold()
        L, z0 = self.leg, self.z
        s = -1.0 if side == "right" else 1.0                  # + is its left
        leg = "leg_fr" if side == "right" else "leg_fl"
        self.keys(0.40, sway=-0.16 * s, side=-9 * s, roll=5 * s, front=0.03, rear=0.12, shift=-0.12, turn=10 * s, nod=-4, tail_side=16 * s, arch=-3)
        self.keys(0.56, sway=-0.18 * s, side=-13 * s, roll=7 * s, front=-0.04, rear=0.15, shift=-0.14, turn=12 * s, tail_side=22 * s)
        self.keys(0.68, sway=-0.06 * s, side=11 * s, roll=-6 * s, front=0.14, rear=0.05, shift=0.20, turn=-8 * s, nod=8, tail_side=-24 * s, arch=5)
        self.keys(0.80, sway=0.00, side=16 * s, roll=-7 * s, front=0.20, rear=0.04, shift=0.20, turn=-12 * s, nod=8, tail_side=-20 * s)
        self.swipes.append({"leg": leg, "s": s, "a": self.t + 0.16, "wind": self.t + 0.54, "hit": self.t + 0.665, "through": self.t + 0.78, "b": self.t + 1.12, "reach": reach * L, "high": high * L, "z": z0})
        self.hit = self.hit if self.hit is not None else self.t + 0.665
        self.marks["claw"] = self.t + 0.665
        self.t += 0.92
        self.rest(0.60)
        self.go_held(1.45, 0.92, z0)

    def go_held(self, seconds: float, passed: float, z: float) -> None:
        start = self.t - passed
        self.way.append((start, start + seconds, lambda t: np.full_like(t, z), lambda t: np.zeros_like(t)))
        self.t = start + seconds

    def bite(self, by: float = 0.35) -> None:
        """A lunge from standing: the body is thrown forward over the front paws, the neck shoots out, the head shakes once, and it is back."""
        self.hold()
        z0, _L = self.z, self.leg
        self.keys(0.34, shift=-0.18, front=0.18, rear=0.18, arch=10, crane=-0.9, nod=-8, tail_up=-6, jaw=8)
        self.keys(0.42, jaw=38)
        self.keys(0.45, shift=0.30, front=0.10, rear=-0.02, arch=-8, crane=1.3, nod=6, tail_up=14, stiff_tail=0.5)
        self.keys(0.49, jaw=5)
        self.keys(0.54, shift=0.34, front=0.18, crane=1.3, nod=12, turn=0)
        self.keys(0.63, turn=15, nod=14)
        self.keys(0.73, turn=-13, nod=12)
        self.keys(0.82, turn=5, shift=0.26, crane=1.0, jaw=5)
        self.hit = self.hit if self.hit is not None else self.t + 0.47
        self.marks["bite"] = self.t + 0.47
        self.t += 0.90
        self.rest(0.60)
        self.go_held(1.45, 0.90, z0)

    def spin(self, side: str = "right", seconds: float = 0.95) -> None:
        """Once round. It coils the other way, throws the shoulders in, the hips follow, and the tail, held back until then, comes round last and lashes through.
        Every paw takes four short steps on the way."""
        self.hold()
        s = -1.0 if side == "right" else 1.0
        wind, z0, before = 0.42, self.z, self.heading(self.t)
        coil = -22.0 * s

        def turn(t):
            if t < wind:
                return before + coil * float(smooth(t / wind))
            x = np.clip((t - wind) / (seconds + 0.22), 0, 1)
            k = float(1 - (1 - x) ** 2.2) * (1 - 0.0) if x > 0.12 else float((1 - (1 - 0.12) ** 2.2) * (x / 0.12) ** 2 * (2 - x / 0.12) if x > 0 else 0)
            return before + coil + (360.0 * s - coil) * k
        total = wind + seconds + 0.22
        self.turns.append((self.t, self.t + total, turn))
        self.keys(wind * 0.6, rear=0.16, front=0.16, side=-12 * s, roll=3 * s, tail_side=24 * s, turn=-6 * s, nod=4, arch=3)
        self.keys(wind, rear=0.22, front=0.20, side=-17 * s, roll=5 * s, tail_side=34 * s, turn=10 * s, nod=2, jaw=6)
        self.keys(wind + 0.14, side=24 * s, roll=-9 * s, rear=0.12, front=0.18, turn=38 * s, tail_side=-20 * s, tail_up=6, jaw=22)
        self.keys(wind + 0.42 * seconds, side=20 * s, roll=-10 * s, rear=0.10, front=0.14, turn=42 * s, tail_side=-14 * s, tail_up=14, stiff_tail=0.7, jaw=26)
        self.keys(wind + 0.72 * seconds, side=6 * s, roll=-5 * s, turn=24 * s, tail_side=40 * s, tail_up=10, stiff_tail=1, jaw=20)
        self.keys(total, side=-6 * s, roll=2 * s, rear=0.24, front=0.26, turn=0, tail_side=20 * s, tail_up=-4, stiff_tail=0.2, nod=2, jaw=4)
        self.keys(total + 0.18, side=0, roll=0, rear=0.20, front=0.18, tail_side=0, stiff_tail=0)
        # when the body is where, so that paws land under it
        grid = np.linspace(wind, total, 600)
        done = np.array([turn(g) for g in grid]) - before
        when = lambda deg: float(np.interp(deg * s, done * s, grid))
        for leg, first in (("leg_fr" if s < 0 else "leg_fl", 3.0), ("leg_bl" if s < 0 else "leg_br", 14.0), ("leg_fl" if s < 0 else "leg_fr", 26.0), ("leg_br" if s < 0 else "leg_bl", 38.0)):
            a = when(first)
            for k in range(4):                                # it lands about 25 degrees ahead of the body and leaves about 25 behind it
                last = k == 3
                goal = 360.0 if last else first + 88.0 * (k + 1)
                b = max(when(354.0 if last else min(goal - 27.0, 350.0)), a + 0.09)
                self.step(leg, a, b, self.at[leg], 0.17, "turn", before + s * goal)
                a = max(when(min(goal + 25.0, 352.0)), b + 0.02)
        self.lash = (self.t + wind, self.t + total, "lash")
        end = max(q["b"] for qs in self.steps.values() for q in qs) - self.t
        self.t += max(total + 0.18, end)
        self.rest(0.50)
        self.go_held(max(total + 0.18, end) + 0.55, max(total + 0.18, end), z0)

    def stagger(self, by: float = -0.25) -> None:
        self.hold()
        z0 = self.z
        self.keys(0.07, front=-0.10, rear=0.12, shift=-0.18, nod=-20, crane=-0.8, arch=7, turn=14, tail_up=12)
        self.keys(0.22, front=0.14, rear=0.10, shift=-0.12, nod=12, arch=4, turn=-7)
        order = ("leg_br", "leg_fl", "leg_bl", "leg_fr")
        for k, leg in enumerate(order):
            self.step(leg, 0.08 + 0.10 * k, 0.28 + 0.10 * k, z0 + by, 0.11)
        self.go(1.1, lambda t: z0 + by * smooth(np.asarray(t, float) / 0.55))
        self.t += 0.45
        self.rest(0.60)
        self.t += 0.65

    # ------------------------------------------------------------------------------------ reading it
    def path(self, t: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        z, y = np.zeros(len(t)), np.zeros(len(t))
        for a, b, fz, fy in self.way:
            m = t >= a - 1e-9
            z[m], y[m] = fz(t[m] - a), fy(t[m] - a)
        return z, y

    def paw(self, leg: str, t: float) -> Tuple[np.ndarray, float, bool, float]:
        """Where a paw is, how far it hangs (degrees, + toes down), whether it stands, and which way it points."""
        home, ahead, lift, hang, about = self.feet[leg].copy(), 0.0, 0.0, 0.0, 0.0
        stands = True
        for s in self.steps[leg]:
            if t >= s["b"]:
                ahead, about = s["to"], s["r1"]
            elif t > s["a"]:
                x = (t - s["a"]) / (s["b"] - s["a"])
                k = float(smooth(x))
                ahead = s["from"] + (s["to"] - s["from"]) * k
                # in the air a paw turns with the body it hangs from, from as far behind it as it left to as far ahead as it will land
                about = s["r0"] if s["r0"] == s["r1"] else self.heading(t) + (s["r0"] - self.heading(s["a"])) * (1 - k) + (s["r1"] - self.heading(s["b"])) * k
                lift = s["lift"] * float(np.sin(np.pi * x) ** 1.0) * (1.25 - 0.5 * x)
                hang = float(HANG(np.array([x]))[0])
                stands = False
        p = (home if about % 360 == 0 else self.middle + rot_y(about) @ (home - self.middle)) + [0.0, lift, ahead]
        for q in self.swipes:
            if q["leg"] == leg and q["a"] < t < q["b"]:
                s, L, stands = q["s"], self.leg, False
                P = np.array([p, p + [s * 0.30 * L, 0.75 * q["high"] + 0.35 * L, 0.02 * L], p + [-s * 0.10 * L, q["high"], 0.95 * q["reach"]], p + [-s * 0.62 * L, 0.42 * q["high"], 0.62 * q["reach"]], p])
                T = [q["a"], q["wind"], q["hit"], q["through"], q["b"]]
                out = np.zeros(3)
                for k in range(3):
                    tr = Track()
                    tr.t, tr.v = T, [float(v) for v in P[:, k]]
                    out[k] = tr(np.array([t]))[0]
                hang = 40.0 * float(np.interp(t, T, [0, 0.8, -0.7, 0.5, 0]))
                p = out
        return p, hang, stands, about


class Spring:
    """Something with weight, pulled toward where it should be. `quick` radians per second, `loose` 0 swings long, 1 not at all."""

    def __init__(self, quick: float, loose: float, at: np.ndarray):
        self.w, self.c, self.x, self.v = quick, loose, np.array(at, float), np.zeros(len(at))

    def to(self, goal: np.ndarray, dt: float, push: Any = 0.0) -> np.ndarray:
        for _ in range(4):
            self.v += (self.w ** 2 * (goal - self.x) - 2 * self.c * self.w * self.v + push) * dt / 4
            self.x += self.v * dt / 4
        return self.x


def perform(sk: Skeleton, plan: BodyPlan, m: Dict[str, Any], name: str = "beast") -> Dict[str, Any]:
    if set(m) - KEYS:
        raise ValueError("beast: unknown %s; known are %s" % (", ".join(sorted(set(m) - KEYS)), ", ".join(sorted(KEYS))))
    if plan.kind == "humanoid":
        raise ValueError("beast: this is a person; use draw-attack or generate-moves")
    import hashlib
    seed = int(m.get("seed", 1))
    noise = lambda key: int.from_bytes(hashlib.sha256(("%d|%s" % (seed, key)).encode()).digest()[:8], "little") / 2.0 ** 63 - 1.0
    sc = Score(sk, plan, noise, float(m.get("heavy", 0.8)))
    for n, act in enumerate(m.get("acts") or []):
        act = dict(act)
        do = act.pop("do", None)
        if do not in ACTS or not hasattr(sc, do):
            raise ValueError("beast: act %d: no `do: %s`; known are %s" % (n + 1, do, ", ".join(a for a in ACTS if hasattr(sc, a))))
        if set(act) - ACTS[do]:
            raise ValueError("beast: act %d (%s): unknown %s" % (n + 1, do, ", ".join(sorted(set(act) - ACTS[do]))))
        getattr(sc, do)(**act)
    loop = bool(m.get("loop"))
    if loop and any(a.get("do") != "stand" for a in m["acts"]):
        raise ValueError("beast: only standing can be a loop")
    total = sc.t
    nf = int(round(total * FPS)) + (0 if loop else 1)
    T = np.arange(nf) / FPS
    C = {c: sc.ch[c](T) for c in CHANNELS}
    z, y = sc.path(T)
    L = sc.leg
    # breathing and small shifts of weight never stop; in a loop they fit into it a whole number of times
    beats = lambda every: 2 * np.pi * (max(1, round(total / every)) / total if loop else 1 / every)
    busy = np.zeros(nf)
    for a, b, _, _ in sc.walks:
        busy = np.maximum(busy, smooth((T - a) / 0.3) * smooth((b - T) / 0.3))
    calm = 1 - 0.7 * busy
    breath, weight, tail_a, tail_b = beats(2.6), beats(5.2), beats(3.5), beats(2.1)
    C["front"] = C["front"] + calm * 0.030 * np.sin(breath * T)
    C["rear"] = C["rear"] + calm * 0.010 * np.sin(breath * T - 0.7)
    C["arch"] = C["arch"] + calm * 2.4 * np.sin(breath * T + 0.4)
    C["sway"] = C["sway"] + calm * 0.045 * np.sin(weight * T)
    C["roll"] = C["roll"] + calm * 0.8 * np.sin(weight * T)
    C["nod"] = C["nod"] + calm * 1.6 * np.sin(breath * T - 1.1)
    C["jaw"] = C["jaw"] + calm * 1.6 * (1 + np.sin(breath * T + 2.2))      # it pants a little
    C["turn"] = C["turn"] + calm * 2.2 * np.sin(weight * T + 0.9)
    C["tail_side"] = C["tail_side"] + (1 - C["stiff_tail"]) * (9 * np.sin(tail_a * T) + 3 * np.sin(tail_b * T + 1.0))
    for a, b, phase, sign in sc.walks:                        # the walk itself: hips and shoulders against each other, the head steady between them
        on = smooth((T - a) / 0.35) * smooth((b - T) / 0.35)
        p = 2 * np.pi * phase(np.clip(T - a, 0, b - a))
        C["yaw"] = C["yaw"] + on * 6.0 * np.sin(p - 0.6)
        C["side"] = C["side"] - on * 13.0 * np.sin(p - 0.6)
        C["roll"] = C["roll"] + on * 3.2 * np.sin(p + 0.9)
        C["sway"] = C["sway"] + on * 0.055 * np.sin(p + 0.9)
        # it falls onto each paw and is pushed up again: down fast, up slowly
        beat = phase(np.clip(T - a, 0, b - a))
        thud = lambda lands: (lambda x: (1 - np.exp(-16 * x)) * np.exp(-4.2 * x) * 1.55 - 0.32)(np.mod((beat - lands) * 2, 1.0))
        first, second = (0.59, 0.34) if sign > 0 else (0.34, 0.59)
        w = 0.4 + 0.75 * sc.heavy
        C["front"] = C["front"] + on * 0.085 * w * thud(first)
        C["rear"] = C["rear"] + on * 0.065 * w * thud(second)
        C["nod"] = C["nod"] + on * 6.0 * w * thud(first)
        C["jaw"] = C["jaw"] + on * 1.5 * (1 + np.sin(p))
        C["turn"] = C["turn"] + on * 6.0 * np.sin(p - 0.6)
        C["tail_side"] = C["tail_side"] + on * 12.0 * np.sin(p - 1.8)
    # head and tail follow with weight
    dt = 1 / FPS
    laps = 2 if loop else 1
    look = Spring(15.0, 0.62, [C["nod"][0], C["turn"][0], C["crane"][0]])
    tails = [l for l in plan.limbs.values() if l.role == "tail"]
    chain = [j for l in tails[:1] for j in dict.fromkeys(l.ik + [l.effector] + l.end)]
    swing: List[Spring] = []
    frames, roots, stands = [], [], {n: [] for n in sc.feet}
    pel = sk.rest[plan.pelvis]
    hip_mid, sh_mid = (np.mean([sc.feet[a][2], sc.feet[b][2]]) for a, b in (("leg_bl", "leg_br"), ("leg_fl", "leg_fr")))
    was = None
    tips = np.zeros((nf, 3))
    for lap in range(laps):
        frames, roots, stands = [], [], {n: [] for n in sc.feet}
        for f in range(nf):
            t = T[f]
            c = {k: float(v[f]) for k, v in C.items()}
            # hips and shoulders at their own heights: the pelvis lies between them somewhere
            hy, sy = -c["rear"] * L, -c["front"] * L
            k = (pel[2] - hip_mid) / max(sh_mid - hip_mid, 1e-6)
            pitch = np.degrees(np.arctan2(hy - sy, sh_mid - hip_mid))
            pos = pel + np.array([c["sway"] * L, hy + (sy - hy) * k + y[f], c["shift"] * L + z[f]])
            h = sc.heading(t)
            H = rot_y(h)
            if h % 360:                                       # turned about the middle between the paws, not about the hips
                off = pos - (sc.middle + [0, 0, z[f]])
                pos = sc.middle + [0, 0, z[f]] + H @ off
            R = H @ rot_y(c["yaw"]) @ rot_x(pitch - 0.35 * c["arch"]) @ rot_z(-c["roll"])
            nod, turn, crane = look.to(np.array([c["nod"], c["turn"], c["crane"]]), dt)
            g = Goals(pelvis_pos=pos, pelvis_rot=R, twist=c["side"], bend=c["arch"], side=-0.5 * c["roll"], jaw=max(c["jaw"], 0.0))
            W = solve(sk, plan, g)
            P = sk.fk(W, plan.pelvis, pos)
            head = P[plan.head]
            aim = H @ rot_y(turn) @ rot_x(nod) @ np.array([0.0, 0.0, 1.0])      # eyes on what is ahead, whatever the shoulders do
            g.look, g.look_weight = head + aim * 4 * L, 1.0
            if len(plan.neck) > 1:                            # `crane`: the neck stretched forward (+) or drawn in (-)
                base = P[plan.neck[0]]
                g.reach = base + H @ norm(np.array([0, 0.10 - 0.30 * nod / 45.0, 1.0])) * np.linalg.norm(head - base) * (1.0 + 0.1 * crane) + np.array([0, 0.28 * L * max(-crane, 0), 0])
                g.reach_weight = float(np.clip(0.25 + 0.5 * abs(crane), 0, 0.9))
            leans, flat = {}, {}
            for n in sc.feet:
                paw, hang, on, about = sc.paw(n, t)
                foot = rot_y(about)
                l, low = plan.limbs[n], sc.low[n]
                hip = P[l.ik[0]]
                was_, now_ = sk.rest[low[-1]] - sk.rest[l.ik[0]], foot.T @ (paw - hip)
                lean = np.degrees(np.arctan2(now_[2], -now_[1]) - np.arctan2(was_[2], -was_[1]))     # + the paw is further ahead of the hip than at rest
                at = paw.copy()
                for a_, b_ in zip(low[-2::-1], low[:0:-1]):   # up from the paw: every bone of the lower leg leans, the higher the more
                    leans[a_] = foot @ rot_x(-0.8 * lean + 0.55 * hang)
                    at = at - leans[a_] @ (sk.rest[b_] - sk.rest[a_])
                flat[low[-1]] = foot @ rot_x(hang)
                # near full stretch a knee snaps straight: the last bit is taken softly
                reach = np.linalg.norm(sk.rest[l.ik[1]] - sk.rest[l.ik[0]]) + np.linalg.norm(sk.rest[l.effector] - sk.rest[l.ik[1]])
                d = np.linalg.norm(at - hip)
                soft, most = 0.90 * reach, 0.985 * reach
                if d > soft:
                    at = hip + (at - hip) / d * (soft + (most - soft) * (1 - np.exp(-(d - soft) / (most - soft))))
                g.limbs[n] = LimbGoal(target=at, end_rot=leans.get(low[0], flat[low[-1]]))
                stands[n].append(1 if on else 0)
            W = solve(sk, plan, g)
            for j, R_ in {**leans, **flat}.items():
                W[j] = R_
            for n, low in sc.low.items():
                stack = [q for q in sk.children(low[-1])]
                while stack:
                    q = stack.pop()
                    W[q] = W[sk.parent[q]].copy()
                    stack.extend(sk.children(q))
            P = sk.fk(W, plan.pelvis, pos)
            if chain:
                base = P[chain[0]]
                acc = np.zeros(3)
                if was is not None and len(was) > 1:
                    acc = (base - 2 * was[-1] + was[-2]) / dt ** 2
                acc = np.clip(acc, -45, 45)
                was = ([] if was is None else was[-1:]) + [base.copy()]
                parent = W[sk.parent[chain[0]]]
                n_ = len(chain)
                for i, j in enumerate(chain):
                    kid = chain[i + 1] if i + 1 < n_ else next(iter(sk.children(j)), None)
                    d0 = norm(sk.rest[kid] - sk.rest[j]) if kid is not None else norm(sk.rest[j] - sk.rest[sk.parent[j]])
                    want = parent @ rot_y(c["tail_side"] * (0.5 + i / n_)) @ rot_x(c["tail_up"] / n_ * 1.6) @ d0
                    if len(swing) <= i:                       # thick at the root and quick to obey, thin at the tip and late
                        swing.append(Spring((13.0 - 6.5 * i / n_), 0.38, want))
                    s = swing[i]
                    s.w = (13.0 - 6.5 * i / n_) * (1 + 0.5 * c["stiff_tail"])
                    now = norm(s.to(want, dt, -acc * (0.25 + 0.5 * i / n_)))
                    s.x = now.copy()
                    W[j] = arc(parent @ d0, now) @ parent
                    parent = W[j]
                    stack = [q for q in sk.children(j) if q not in chain]
                    while stack:
                        q = stack.pop()
                        W[q] = W[sk.parent[q]].copy()
                        stack.extend(sk.children(q))
            frames.append(W)
            roots.append(pos - pel)
            if chain and sc.lash:
                tips[f] = sk.fk(W, plan.pelvis, pos)[chain[-1]]
    if loop:                                                  # what the springs still carry over the seam is shared out over the last third
        frames = _closed(frames)
    from .moves import _to_clip, load_profile
    prof = load_profile({"id": name, "seed": seed, "traits": {}})
    clip = _to_clip(sk, plan, frames, roots, {"id": m["id"]}, prof, 0.9999999)
    clip["id"] = str(m["id"])
    clip["contacts"] = {side: [1 if a and b else 0 for a, b in zip(stands["leg_f" + side[0]], stands["leg_b" + side[0]])] for side in ("left", "right")}
    clip["kind"] = "idle" if loop else "attack"
    if loop:
        clip["loop"] = True
    if "opened" in m or loop:
        clip["opened"] = float(m.get("opened", 10))           # a long body turned to the camera looks away from its enemy
    if sc.lash and chain:                                     # the tail hits when its tip is furthest ahead, and springs decide when that is
        a, b, k_ = sc.lash
        m_ = (T >= a) & (T <= b)
        sc.marks[k_] = float(T[m_][tips[m_, 2].argmax()])
        if sc.hit is None:
            sc.hit = sc.marks[k_]
    clip["markers"] = {k: round(v / total, 4) for k, v in sc.marks.items()}
    clip["markers"]["contact"] = round((sc.hit if sc.hit is not None else total) / total, 4)
    clip["steps"] = sorted({round((q["b"]) / total, 4) for qs in sc.steps.values() for q in qs})          # when paws land: dust, sound, a shake
    clip["travels"] = round(sc.z, 4)
    clip["reach_at_contact"] = round(float(np.interp(sc.hit if sc.hit is not None else total, T, z) + sk.rest[plan.head][2] - pel[2]) / L, 4)
    clip["params"], clip["phases"] = {}, []
    stamp(clip, {"id": m["id"], "version": 1, "acts": m["acts"]}, name)
    return clip


def _closed(frames: List[np.ndarray]) -> List[np.ndarray]:
    from .solver import _partial
    n = len(frames)
    gap = [_partial(frames[0][j] @ frames[-1][j].T, 1.0) for j in range(len(frames[0]))]
    out = []
    for f, W in enumerate(frames):
        k = float(smooth((f - 0.66 * n) / (0.34 * n)))
        out.append(W if k <= 0 else np.stack([_partial(g, k) @ W[j] for j, g in enumerate(gap)]))
    return out


def quality(sk: Skeleton, plan: BodyPlan, clip: Dict[str, Any]) -> Dict[str, float]:
    """How good a creature's move is, as numbers: the sharpest turn of a bone in one frame, how much tail and spine move, how far paws slide."""
    from .review import positions
    P = positions(sk, plan, clip)
    out = {"sharpest_deg_per_frame": 0.0}
    turn = {}
    for k, q in clip["bones"].items():
        q = np.array(q, float)
        q /= np.linalg.norm(q, axis=1, keepdims=True)
        turn[k] = 2 * np.degrees(np.arccos(np.clip(np.abs((q[1:] * q[:-1]).sum(1)), 0, 1)))
        out["sharpest_deg_per_frame"] = max(out["sharpest_deg_per_frame"], float(turn[k].max()))
    tail = next((l for l in plan.limbs.values() if l.role == "tail"), None)
    per = lambda js: float(sum(turn[sk.names[j]].sum() for j in js if sk.names[j] in turn) * FPS / max(clip["frame_count"], 1))
    out["tail_deg_per_s"] = per(list(dict.fromkeys(tail.ik + [tail.effector] + tail.end))) if tail else 0.0
    out["spine_deg_per_s"] = per(plan.spine)
    slide = 0.0
    for l in plan.limbs.values():
        if l.role == "leg":
            j = (l.end or [l.effector])[-1]
            Q, floor = P[:, j], sk.rest[j, 1]
            low = (Q[1:, 1] < floor + 0.004) & (Q[:-1, 1] < floor + 0.004)
            slide = max(slide, float((np.linalg.norm(np.diff(Q[:, [0, 2]], axis=0), axis=1) * low).max()))
    out["paw_slides_mm_per_frame"] = 1000 * slide
    root = np.array(clip["root"])
    out["body_jerk_m_s2"] = float(np.linalg.norm(np.diff(root, 2, axis=0), axis=1).max() * FPS ** 2) if len(root) > 2 else 0.0
    return {k: round(v, 1) for k, v in out.items()}


def animate(character: str, recipes: Sequence[str], out: Optional[str] = None, log: Callable[[str], None] = print) -> List[str]:
    from ..schemas import plain_name
    from .body_plan import generic_plan
    from .skeleton import generic_from_gltf
    rig = json.load(open(os.path.join(character, "lumina_rig.json")))
    plan, sk = generic_plan(generic_from_gltf(os.path.join(character, rig.get("model_file", "model.glb"))), rig.get("source", {}).get("hints") if isinstance(rig.get("source"), dict) else None)
    folder, made = out or os.path.join(character, "moves"), []
    os.makedirs(folder, exist_ok=True)
    for path in recipes:
        for m in yaml.safe_load_all(open(path)):
            plain_name(m.get("id"), os.path.basename(path))
            clip = perform(sk, plan, m, str(rig.get("character_id", "beast")))
            q = quality(sk, plan, clip)
            clip["quality"] = q
            f = os.path.join(folder, clip["id"] + ".lumina_motion.json")
            json.dump(clip, open(f, "w"), separators=(",", ":"))
            made.append(f)
            log("[lumina] %s: %.1f s, travels %.2f m, contact at %.2f s; sharpest %.0f degrees a frame, tail %.0f and spine %.0f degrees a second, paws slide %.0f mm a frame at most" % (
                clip["id"], clip["frame_count"] / FPS, clip["travels"], clip["markers"]["contact"] * clip["frame_count"] / FPS, q["sharpest_deg_per_frame"], q["tail_deg_per_s"], q["spine_deg_per_s"], q["paw_slides_mm_per_frame"]))
    return made
