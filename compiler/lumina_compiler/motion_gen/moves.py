# SPDX-License-Identifier: MPL-2.0
"""Moves and style profiles -> per-frame goals -> a motion clip.

A move (YAML, see project/samples/moves/) is a list of phases. Each phase has a duration range and
the values its *channels* reach by the phase's end; channels not named keep their previous value.

Channels (all optional):
  body     lunge, crouch, rise, shift (leg lengths); yaw, pitch (pelvis, degrees);
           coil, lean, tilt (spine twist / bend / side bend, degrees)
  striker  swing (degrees along an arc), extend (0..1 along the path), cock (blade lag behind the
           arc, degrees), roll (degrees about the strike direction)
  supports step_<limb> (0..1 progress of that support's step)
  other    guard (0..1, the free hand from hanging to guarding the chin), curl (tail / free chains,
           degrees per joint)

Any value may be a number or a range [lo, hi]; a range is resolved by the style profile, either by
a named trait (`{range: [lo, hi], by: weight}`) or by the profile's seed. Every distance is in body
units, so one move fits any body.

Body commitment: how much of the body a fighter puts behind a move is its own axis, separate from
speed. Body and torso channels are scaled by the profile's commitment (its `weight` trait unless
`commitment` is given): a light fighter moves the weapon with arms and wrist and barely turns or
steps, a heavy one twists, braces low and wide and steps in. Moves write those channels at full
commitment; a phase may scale other channels too (`commit: {swing: [0.6, 1.0]}` = 60% for the
lightest fighter, 100% for the heaviest). Steps shrink the same way and vanish when tiny.

Strikers and paths are registered primitives (STRIKERS, PATHS): a move names one (`striker:
weapon` with `path: arc`, `striker: hand`, a limb, ...) and a host can add its own with
`register_striker` / `register_path`, from a plugin file `generate-moves --plugin` loads, without
editing the engine. A move may put a channel of its own into a drive-order group
(`channel_groups: {spin: body}`).

Overlapping action: channel groups reach their keys at different times — the body leads, the torso
follows, the striker after it and the wrist (cock, roll) last — by `lead` seconds per group, which
the profile sets. A phase's `ease` shapes its interpolation; the strike is a few frames.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import yaml

from .body_plan import BodyPlan
from .provenance import stamp
from .skeleton import Skeleton, axis_angle, mat_to_quat, norm, rot_x, rot_y, rot_z
from .solver import Goals, LimbGoal, solve

FPS = 60.0
GROUPS = {"body": ("lunge", "crouch", "rise", "shift", "yaw", "pitch"),
          "torso": ("coil", "lean", "tilt", "look_lift", "wave"),
          "striker": ("swing", "extend", "draw", "flap", "orbit", "guard", "curl", "lift"),
          "wrist": ("cock", "roll")}
GROUP_ORDER = {"body": 2.0, "torso": 1.0, "striker": 0.0, "wrist": -1.0}   # multiples of the lead
TRAITS = ("tempo", "weight", "flourish", "aggression", "precision")


# ------------------------------------------------------------------------------------- profiles

@dataclass
class Profile:
    id: str
    seed: int
    traits: Dict[str, float]
    lead_side: str = "right"           # the striking hand / foot side
    stance: float = 0.5                 # 0 narrow .. 1 wide
    elbow_flare: float = 0.4
    lead_s: float = 0.045               # overlapping-action delay per drive-order step (seconds)
    commitment: Optional[float] = None  # 0 light .. 1 heavy; defaults to the weight trait
    overrides: Dict[str, Any] = field(default_factory=dict)   # move_id -> {path: value}

    def trait(self, name: str) -> float:
        return float(self.traits.get(name, 0.5))

    def commit(self) -> float:
        return float(np.clip(self.commitment if self.commitment is not None else self.trait("weight"), 0.0, 1.0))

    def noise(self, key: str) -> float:
        """Deterministic value in [-1, 1] for this profile and key."""
        h = hashlib.sha256(("%s|%d|%s" % (self.id, self.seed, key)).encode()).digest()
        return int.from_bytes(h[:8], "little") / float(2 ** 64) * 2.0 - 1.0


MOVE_VERSION = 1      # the newest move / style format this generator reads (a missing version is 1)


def _check_version(d: Dict[str, Any], what: str) -> None:
    v = d.get("version", 1)
    if not isinstance(v, int) or v < 1 or v > MOVE_VERSION:
        raise ValueError("%s '%s' is format version %s; this generator reads up to %d" % (what, d.get("id"), v, MOVE_VERSION))


def load_profile(path_or_dict, profiles_dir: Optional[str] = None) -> Profile:
    d = yaml.safe_load(open(path_or_dict)) if isinstance(path_or_dict, str) else dict(path_or_dict)
    _check_version(d, "style")
    if "base" in d:                                     # a variant: the base profile, overridden
        base_path = os.path.join(profiles_dir or os.path.dirname(path_or_dict), d["base"] + ".style.yaml")
        base = yaml.safe_load(open(base_path))
        merged = dict(base)
        merged.update({k: v for k, v in d.items() if k not in ("base", "traits")})
        merged["traits"] = dict(base.get("traits", {}), **d.get("traits", {}))
        d = merged
    return Profile(id=str(d["id"]), seed=int(d.get("seed", 0)), traits={k: float(v) for k, v in d.get("traits", {}).items()},
                   lead_side=str(d.get("lead_side", "right")), stance=float(d.get("stance", 0.5)),
                   elbow_flare=float(d.get("elbow_flare", 0.4)), lead_s=float(d.get("lead_s", 0.045)),
                   commitment=float(d["commitment"]) if "commitment" in d else None,
                   overrides=d.get("overrides", {}) or {})


def resolve(v: Any, prof: Profile, key: str) -> Any:
    """A number, a [lo, hi] range or {range, by, jitter}: one value for this profile."""
    if isinstance(v, dict) and "range" in v:
        lo, hi = float(v["range"][0]), float(v["range"][1])
        by = v.get("by")
        jitter = float(v.get("jitter", 0.15))
        if by:
            x = prof.trait(by.lstrip("-"))
            x = 1.0 - x if by.startswith("-") else x
        else:
            x = 0.5
            jitter = float(v.get("jitter", 0.5))
        x = float(np.clip(x + jitter * prof.noise(key), 0.0, 1.0))
        return lo + (hi - lo) * x
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(e, (int, float)) for e in v):
        x = float(np.clip(0.5 + 0.5 * prof.noise(key), 0.0, 1.0))
        return float(v[0]) + (float(v[1]) - float(v[0])) * x
    return v


# ---------------------------------------------------------------------------------------- moves

@dataclass
class Phase:
    name: str
    duration: float
    ease: str
    keys: Dict[str, float]


EASES = {
    "linear": lambda x: x,
    "in": lambda x: x * x * x,
    "out": lambda x: 1 - (1 - x) ** 3,
    "in_out": lambda x: 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2,
    "snap": lambda x: 1 - (1 - x) ** 5,           # strikes: nearly there on the first frame
    "hold": lambda x: 0.0,
}


def load_move(path: str) -> Dict[str, Any]:
    m = yaml.safe_load(open(path))
    _check_version(m, "move")
    from ..fields import unknown_fields
    from ..schemas import plain_name
    problems = unknown_fields("move", m, os.path.basename(str(path)))
    if problems:
        raise ValueError("\n".join(problems))
    plain_name(m.get("id"), os.path.basename(str(path)))
    return m


def resolve_move(move: Dict[str, Any], prof: Profile) -> Tuple[List[Phase], Dict[str, Any]]:
    """The move's phases and parameters with every range picked for this profile."""
    over = prof.overrides.get(move["id"], {})
    prof.trait("tempo")
    params = {k: resolve(over.get(k, v), prof, move["id"] + "/" + k) for k, v in (move.get("params") or {}).items()}
    phases = []
    for ph in move["phases"]:
        name = ph["name"]
        dur = ph.get("duration", 0.1)
        if isinstance(dur, (list, tuple)):        # a duration range: faster profiles take the short end
            dur = {"range": dur, "by": "-tempo", "jitter": 0.15}
        dur = float(resolve(over.get(name + ".duration", dur), prof, "%s/%s/duration" % (move["id"], name)))
        keys = {}
        scales = ph.get("commit") or {}
        for ch, v in (ph.get("keys") or {}).items():
            val = float(resolve(over.get(name + "." + ch, v), prof, "%s/%s/%s" % (move["id"], name, ch)))
            keys[ch] = val * commit_scale(ch, prof, scales)
        phases.append(Phase(name, max(dur, 1.0 / FPS), str(ph.get("ease", "in_out")), keys))
    if isinstance(params.get("steps"), dict):
        k = body_involvement(prof)
        steps = {}
        for limb, to in params["steps"].items():
            to = [float(v) * k for v in to]
            if np.hypot(*to) >= 0.06:          # a step this small is just weight shifting: stay planted
                steps[limb] = to
        params["steps"] = steps
    params["stance_scale"] = 0.55 + 0.6 * prof.commit()
    return phases, params


BODY_CHANNELS = (set(GROUPS["body"]) | set(GROUPS["torso"])) - {"look_lift"}


def body_involvement(prof: Profile) -> float:
    """How much of the full-commitment body motion a profile uses: ~0.12 light .. ~1.12 heavy."""
    return 0.12 + 1.0 * prof.commit()


def commit_scale(ch: str, prof: Profile, scales: Dict[str, Any]) -> float:
    if ch in scales:
        lo, hi = (float(v) for v in scales[ch])
        return lo + (hi - lo) * prof.commit()
    return body_involvement(prof) if ch in BODY_CHANNELS else 1.0


class Timeline:
    """Channel values over time from the phases' keys, each group shifted by its lead."""

    def __init__(self, phases: List[Phase], lead_s: float, initial: Dict[str, float], loop: bool = False,
                 groups: Optional[Dict[str, str]] = None):
        self.groups = dict(groups or {})
        self.phases = phases
        self.lead = lead_s
        self.loop = loop
        self.starts = np.cumsum([0.0] + [p.duration for p in phases])
        self.total = float(self.starts[-1])
        self.values = [dict(initial)]
        cur = dict(initial)
        for p in phases:
            cur = dict(cur)
            cur.update(p.keys)
            self.values.append(cur)

    def value(self, ch: str, t: float) -> float:
        # steps move with the body: a lunge that ran ahead of its own feet would leave them behind
        g = self.groups.get(ch) or ("body" if ch.startswith("step_") else next((g for g, chs in GROUPS.items() if ch in chs), "striker"))
        t = t + GROUP_ORDER[g] * self.lead
        # a loop (an idle) wraps the drive-order shifts round, so its last frame meets its first
        t = float(t % self.total) if self.loop and self.total > 0 else float(np.clip(t, 0.0, self.total))
        k = int(np.searchsorted(self.starts, t, side="right")) - 1
        k = min(max(k, 0), len(self.phases) - 1)
        p = self.phases[k]
        x = (t - self.starts[k]) / p.duration
        a = self.values[k].get(ch, 0.0)
        b = self.values[k + 1].get(ch, a)
        return a + (b - a) * EASES.get(p.ease, EASES["in_out"])(float(np.clip(x, 0.0, 1.0)))

    def phase_start(self, name: str) -> float:
        for k, p in enumerate(self.phases):
            if p.name == name:
                return float(self.starts[k])
        return 0.0


# ------------------------------------------------------------------------------------ generation

@dataclass
class Weapon:
    length: float = 1.2               # primary grip to tip (metres)
    second_grip: float = 0.0          # offset of the off-hand grip along the blade (negative = below)
    two_handed: bool = False
    primary_hand: str = "right"       # which hand holds primary_grip ("right" or "left")
    draw_length: float = 0.55         # string/draw travel (metres) for `path: draw` weapons


def weapon_from_bundle(path: str) -> Weapon:
    d = json.load(open(os.path.join(path, "weapon_bundle.json")))
    s = d.get("sockets", {})
    at = lambda k, d0: s.get(k, {}).get("rest_pos", s.get(k, {}).get("pos", d0))   # a bone socket: its rest place
    tip = at("blade_tip", [0, 1.2, 0])[1] - at("primary_grip", [0, 0, 0])[1]
    sec = at("secondary_grip", [0, 0, 0])[1] if "secondary_grip" in s else 0.0
    draw_len = 0.55
    for part in d.get("parts") or []:
        if isinstance(part, dict) and part.get("role") == "string" and "draw_length" in part:
            draw_len = float(part["draw_length"])
            break
    return Weapon(float(tip), float(sec), d.get("default_grip_mode") == "two_handed",
                  str(d.get("primary_hand", "right")), draw_len)


def generate(sk: Skeleton, plan: BodyPlan, move: Dict[str, Any], prof: Profile,
             weapon: Optional[Weapon] = None) -> Dict[str, Any]:
    """A `.lumina_motion.json` dictionary for one move on one body in one style."""
    phases, params = resolve_move(move, prof)
    initial = {k: float(resolve(v, prof, move["id"] + "/init/" + k)) * commit_scale(k, prof, {})
               for k, v in (move.get("initial") or {}).items()}
    tl = Timeline(phases, prof.lead_s * (1.4 - 0.8 * prof.trait("tempo")), initial, bool(move.get("loop", False)),
                  move.get("channel_groups"))
    n = int(round(tl.total * FPS)) + 1
    ctx = _Context(sk, plan, move, params, prof, weapon)
    frames, roots, contacts, strikes = [], [], {"left": [], "right": []}, []
    orbit_angle = 0.0
    for f in range(n):
        t = f / FPS
        ch = {c: tl.value(c, t) for c in _channels(tl)}
        ctx.strike_point = None
        g, planted = ctx.goals(ch, t, tl)
        W = solve(sk, plan, g)
        if plan.orbit_bones:
            speed = float(ch.get("orbit", 0.0))
            if tl.loop and tl.total > 0 and abs(speed) > 1e-6:
                turns = max(1, int(round(abs(speed))))
                angle = (360.0 * turns * (f / max(n - 1, 1))) * (1.0 if speed >= 0 else -1.0)
            else:
                if f > 0:
                    orbit_angle += speed * (360.0 / FPS)
                angle = orbit_angle
            _apply_orbit(sk, plan, W, angle)
        frames.append(W)
        if ctx.strike_point is None:
            P = sk.fk(W, plan.pelvis, g.pelvis_pos)
            j = plan.strikers.get(ctx.striker) or (plan.limbs[ctx.striker].effector if ctx.striker in plan.limbs else plan.head)
            if ctx.striker.startswith("foot"):
                j = plan.limbs[ctx._striker_leg()].effector
            elif ctx.striker.startswith("hand"):
                j = plan.limbs["arm_r" if ctx.side < 0 else "arm_l"].effector if ctx.striker == "hand" else plan.strikers[ctx.striker]
            ctx.strike_point = P[j]
        strikes.append(ctx.strike_point)
        roots.append(g.pelvis_pos - sk.rest[plan.pelvis])
        for side in ("left", "right"):
            contacts[side].append(1 if planted.get(side, True) else 0)
    out = _to_clip(sk, plan, frames, roots, move, prof)
    out["contacts"] = contacts
    out["kind"] = str(move.get("kind", "attack"))
    # effects the move itself carries, keyed to its own moments ({at: contact | strike | <phase> |
    # <ticks>, fx: <preset id> | type: <vfx type>, ...}); the stage places them for this fighter
    if move.get("fx"):
        out["fx"] = list(move["fx"])
    if move.get("loop"):
        out["loop"] = True
    contact_t = tl.phase_start((move.get("contact") or {}).get("phase", "strike")) + \
        float((move.get("contact") or {}).get("at", 0.7)) * next((p.duration for p in phases if p.name == (move.get("contact") or {}).get("phase", "strike")), 0.0)
    out["markers"] = {p.name: round(tl.phase_start(p.name) / max(tl.total, 1e-9), 4) for p in phases}
    out["markers"]["contact"] = round(contact_t / max(tl.total, 1e-9), 4)
    # where the striker is at contact, in leg lengths ahead of the start: the choreography stands
    # the attacker this far from its target (a light fighter that does not lunge stands closer)
    cf = int(round(out["markers"]["contact"] * (n - 1)))
    start = sk.rest[plan.pelvis]
    out["reach_at_contact"] = round(float((strikes[cf][2] - start[2]) / plan.units["leg"]), 4)
    out["params"] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in params.items()}
    out["phases"] = [{"name": p.name, "duration": round(p.duration, 4), "keys": {k: round(v, 3) for k, v in p.keys.items()}} for p in phases]
    stamp(out, move, prof.id)
    return out


def _apply_orbit(sk: Skeleton, plan: BodyPlan, W: np.ndarray, angle_deg: float) -> None:
    """Spin each declared orbit bone (and its descendants) around the body's up axis."""
    if abs(angle_deg) < 1e-6:
        return
    R = rot_y(angle_deg)
    for root_j in plan.orbit_bones:
        stack = [root_j]
        while stack:
            j = stack.pop()
            W[j] = R @ W[j]
            stack.extend(sk.children(j))


def _channels(tl: Timeline) -> List[str]:
    out = set()
    for v in tl.values:
        out |= set(v)
    return sorted(out)


def _to_clip(sk: Skeleton, plan: BodyPlan, frames: List[np.ndarray], roots: List[np.ndarray],
             move: Dict[str, Any], prof: Profile, still: float = 0.99999) -> Dict[str, Any]:
    bones: Dict[str, List[List[float]]] = {}
    for j, name in enumerate(sk.names):
        p = sk.parent[j]
        qs = []
        for W in frames:
            local = W[j] if p < 0 or j == plan.pelvis else W[p].T @ W[j]
            qs.append([round(v, 5) for v in mat_to_quat(local)])
        if any(abs(q[3]) < still for q in qs):   # a bone that hardly moves is left out; half a degree of breath in a spine is not nothing
            bones[name] = qs
    legs = [l for l in plan.limbs.values() if l.role == "leg"]
    hip_h = float(sk.rest[plan.pelvis, 1] - min(sk.rest[l.effector, 1] for l in legs)) if legs else float(plan.units["leg"])
    return {"schema_version": 1, "id": "%s__%s" % (move["id"], prof.id), "fps": FPS, "frame_count": len(frames),
            "hip_height": round(hip_h, 5), "full_rotation": True, "rig": sk.kind,
            "license": "generated (Lumina motion_gen)", "bones": bones,
            "root": [[round(float(v), 5) for v in r] for r in roots]}


class _Context:
    """Everything a move needs to turn channel values into goals for one body."""

    def __init__(self, sk: Skeleton, plan: BodyPlan, move, params, prof: Profile, weapon: Optional[Weapon]):
        self.sk, self.plan, self.move, self.p, self.prof, self.weapon = sk, plan, move, params, prof, weapon
        self.u = plan.units
        self.side = -1 if prof.lead_side == "right" else 1          # body +X is the left
        self.striker = move.get("striker", "weapon")
        pel = sk.rest[plan.pelvis]
        legs_list = [l for l in plan.limbs.values() if l.role == "leg"]
        self.floor = min(sk.rest[l.effector, 1] for l in legs_list) if legs_list else float(sk.rest[:, 1].min())
        self.target = np.array([pel[0], pel[1], pel[2] + float(params.get("target_distance", 1.0)) * self.u["leg"]])
        self.stance = self._stance()
        legs = [n for n, l in plan.limbs.items() if l.role == "leg"]
        self.alias = {}
        if plan.kind == "humanoid":
            lead = next((n for n in legs if plan.limbs[n].side != self.side), None)
            rear = next((n for n in legs if plan.limbs[n].side == self.side), None)
            self.alias = {lead: "lead", rear: "rear"}

    # -- supports
    def _stance(self) -> Dict[str, np.ndarray]:
        """Where each support stands at the start: humanoids in a fighting stance (lead foot
        forward on the side opposite the striking hand), other bodies at rest."""
        out = {}
        for name, l in self.plan.limbs.items():
            if l.role != "leg":
                continue
            pos = self.sk.rest[l.effector].copy()
            if self.plan.kind == "humanoid":
                # heavier commitment braces wider and deeper (stance_scale), the profile's own
                # stance preference on top
                k = float(self.p.get("stance_scale", 1.0))
                width = (0.14 + 0.22 * self.prof.stance) * k * self.u["leg"]
                depth = float(self.p.get("stance_depth", 0.3 + 0.25 * self.prof.stance)) * k * self.u["leg"]
                if "stance_width" in self.p:                  # a pose drawn just so: leg lengths between the ankles
                    width = float(self.p["stance_width"]) * self.u["leg"]
                lead = l.side != self.side                    # the foot opposite the striking hand leads
                pos[0] = self.sk.rest[self.plan.pelvis, 0] + l.side * width * 0.5
                pos[2] = self.sk.rest[self.plan.pelvis, 2] + (0.5 if lead else -0.5) * depth
            out[name] = pos
        return out

    def _foot_goal(self, name: str, ch: Dict[str, float]) -> Tuple[LimbGoal, bool]:
        base = self.stance[name]
        steps = self.p.get("steps") if isinstance(self.p.get("steps"), dict) else {}
        key = name if name in steps else self.alias.get(name, name)
        step = steps.get(key)
        k = ch.get("step_" + key, 0.0)
        pos = base.copy()
        planted = True
        yaw = ch.get("yaw", 0.0) * float(self.p.get("foot_pivot", 0.35))
        if step is not None:
            to = np.array([step[1] if len(step) > 1 else 0.0, 0.0, step[0]]) * self.u["leg"]
            pos = base + to * k
            if 0.02 < k < 0.98:
                pos[1] += np.sin(np.pi * k) * float(self.p.get("step_lift", 0.12)) * self.u["leg"]
                planted = False
        yaw += float(self.p.get("toe_out", 0.0)) * self.plan.limbs[name].side
        return LimbGoal(target=pos, end_rot=rot_y(yaw)), planted

    # -- body
    def goals(self, ch: Dict[str, float], t: float, tl: Timeline) -> Tuple[Goals, Dict[str, bool]]:
        sk, plan, u = self.sk, self.plan, self.u
        pel = sk.rest[plan.pelvis].copy()
        yaw = ch.get("yaw", 0.0)
        R_pel = rot_y(yaw) @ rot_x(ch.get("pitch", 0.0))
        pos = pel + np.array([ch.get("shift", 0.0) * self.side, -ch.get("crouch", 0.0) + ch.get("rise", 0.0),
                              ch.get("lunge", 0.0)]) * u["leg"]
        # a turn pivots about the middle of the supports, not the pelvis: under the hips for a
        # biped, mid-body for a quadruped (whose front would otherwise swing round its hips)
        if abs(yaw) > 1e-6 and self.stance:
            c = np.mean(list(self.stance.values()), axis=0)
            c[1] = 0.0
            off = pos - np.array([c[0], 0.0, c[2]])
            pos = np.array([c[0], 0.0, c[2]]) + rot_y(yaw) @ off
        wave = ch.get("wave", 0.0)
        wave_freq = float(self.p.get("wave_freq", 1.5))
        wave_phase = 2.0 * np.pi * wave_freq * t
        g = Goals(pelvis_pos=pos, pelvis_rot=R_pel,
                  twist=ch.get("coil", 0.0) + (wave * np.sin(wave_phase) if abs(wave) > 1e-6 else 0.0),
                  bend=ch.get("lean", 0.0),
                  side=ch.get("tilt", 0.0) + (0.65 * wave * np.cos(wave_phase) if abs(wave) > 1e-6 else 0.0))
        planted = {}
        self._kick_rest = None
        kicking = self._striker_leg() if self._limb_striker() else None
        for name in self.stance:
            lg, ok = self._foot_goal(name, ch)
            if name == kicking:
                self._kick_rest = lg
                if ch.get("lift", 0.0) > 0.02:
                    ok = False                  # in the air: the kick path poses it
                else:
                    g.limbs[name] = lg          # still planted: it bears weight until the kick lifts
            else:
                g.limbs[name] = lg
            planted["left" if plan.limbs[name].side > 0 else "right"] = ok
        g.pelvis_pos = self._reachable_pelvis(g)
        if self.plan.kind == "humanoid":
            g.look = np.array([self.target[0], sk.rest[plan.head, 1] * 0.92, self.target[2]])
        else:                                       # a long body has its head far in front of its hips: what it looks at is ahead of the head, not under its nose
            nose = sk.rest[plan.head] + g.pelvis_pos - sk.rest[plan.pelvis]
            g.look = np.array([self.target[0], self.target[1], max(self.target[2], nose[2] + 1.6 * self.u["leg"])])
        g.look_weight = float(self.p.get("look", 0.7))
        if abs(ch.get("look_lift", 0.0)) > 1e-6:
            head = sk.rest[plan.head]
            dist = max(float(np.linalg.norm((g.look - head)[[0, 2]])), 1e-3)
            g.look = g.look + np.array([0.0, np.tan(np.radians(np.clip(ch["look_lift"], -80, 80))) * dist, 0.0])
        g.jaw = ch.get("jaw", 0.0)
        W = solve(sk, plan, g)
        P = sk.fk(W, plan.pelvis, g.pelvis_pos)
        self._strike(g, W, P, ch)
        if abs(wave) > 1e-6:
            self._wave_tails(g, wave, wave_phase)
        return g, planted

    def _limb_striker(self) -> bool:
        """A leg strikes: `foot`, `foot_l` / `foot_r`, or any leg limb by name (a claw: `leg_fl`)."""
        l = self.plan.limbs.get(self.striker)
        return self.striker.startswith("foot") or (l is not None and l.role == "leg")

    def _striker_leg(self) -> str:
        """The striking leg: a named limb, `foot_l` / `foot_r`, or `foot` (the rear foot, on the
        striking side)."""
        if self.striker in self.plan.limbs:
            return self.striker
        side = "l" if (self.striker.endswith("_l") or (self.striker == "foot" and self.side > 0)) else "r"
        return "leg_" + side

    def _reachable_pelvis(self, g: Goals) -> np.ndarray:
        """Lower the pelvis until every planted support is in reach."""
        pos = g.pelvis_pos.copy()
        for _ in range(3):
            W = solve(self.sk, self.plan, Goals(pelvis_pos=pos, pelvis_rot=g.pelvis_rot))
            P = self.sk.fk(W, self.plan.pelvis, pos)
            worst = 0.0
            for name, lg in g.limbs.items():
                l = self.plan.limbs[name]
                if lg.target is None or len(l.ik) < 2:
                    continue
                L = np.linalg.norm(self.sk.rest[l.ik[1]] - self.sk.rest[l.ik[0]]) + \
                    np.linalg.norm(self.sk.rest[l.effector] - self.sk.rest[l.ik[1]])
                d = np.linalg.norm(lg.target - P[l.ik[0]])
                worst = max(worst, d - 0.985 * L)
            if worst <= 1e-4:
                break
            pos[1] -= worst
        # Only so far: a long body that turns on planted feet would lie down on the floor to keep them. Past that the feet come along
        lowest = g.pelvis_pos[1] - 0.45 * self.u["leg"]
        if self.plan.kind != "humanoid" and pos[1] < lowest:
            pos[1] = lowest
            W = solve(self.sk, self.plan, Goals(pelvis_pos=pos, pelvis_rot=g.pelvis_rot))
            P = self.sk.fk(W, self.plan.pelvis, pos)
            for name, lg in g.limbs.items():
                l = self.plan.limbs[name]
                if lg.target is None or len(l.ik) < 2:
                    continue
                hip = P[l.ik[0]]
                L = 0.985 * (np.linalg.norm(self.sk.rest[l.ik[1]] - self.sk.rest[l.ik[0]]) + np.linalg.norm(self.sk.rest[l.effector] - self.sk.rest[l.ik[1]]))
                away = np.asarray(lg.target, float) - hip
                flat = np.hypot(away[0], away[2])
                may = np.sqrt(max(L * L - away[1] * away[1], 0.0))
                if flat > may > 0:
                    lg.target = hip + np.array([away[0] * may / flat, away[1], away[2] * may / flat])
        return pos

    # -- striker
    def striker_kind(self) -> str:
        """The registered striker this move uses: its own name when one is registered under it,
        else weapon / hand / limb / head / tail / none from what the name points at."""
        if self.striker in STRIKERS:
            return self.striker
        if self.striker.startswith("hand"):
            return "hand"
        if self._limb_striker():
            return "limb"
        l = self.plan.limbs.get(self.striker)
        if l is not None and l.role == "arm":
            return "hand"
        if l is not None and l.role == "tail":
            return "tail"
        if l is not None and l.role == "wing":
            return "wing"
        raise ValueError("move '%s': no striker registered for '%s' (registered: %s)" % (
            self.move.get("id"), self.striker, ", ".join(sorted(STRIKERS))))

    def _strike(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        STRIKERS[self.striker_kind()](self, g, W, P, ch)
        if self.plan.kind == "humanoid" and self.striker != "weapon":
            self._free_arms(g, W, P, ch)
        if self.plan.kind == "generic" and self.plan.archetype == "biped":
            self._relax_lateral_arms(g)
        if any(l.role == "wing" for l in self.plan.limbs.values()):
            self._wings(g, W, P, ch)

    def _relax_lateral_arms(self, g: Goals) -> None:
        """Lower unposed T-pose arms in body space, preserving bent and authored limbs."""
        for name, limb in self.plan.limbs.items():
            if limb.role != "arm" or name in g.limbs or len(limb.ik) != 2:
                continue
            shoulder, elbow = limb.ik
            upper = norm(self.sk.rest[elbow] - self.sk.rest[shoulder])
            lower = norm(self.sk.rest[limb.effector] - self.sk.rest[elbow])
            if upper[0] * limb.side < 0.9 or lower[0] * limb.side < 0.9:
                continue
            arm = _aim(upper, norm(np.array([0.38 * limb.side, -1.0, -0.15])))
            forearm = _aim(lower, norm(np.array([0.16 * limb.side, -0.66, 0.76])))
            g.limbs[name] = LimbGoal(local={shoulder: arm, elbow: arm.T @ forearm})

    def _wings(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        """Beat/spread any `role == "wing"` limbs by `flap` (degrees, + = upstroke, - = downstroke)
        and optional `curl` (degrees of outer-wing fold)."""
        flap = float(ch.get("flap", 0.0))
        fold = float(ch.get("curl", 0.0))
        if abs(flap) < 1e-6 and abs(fold) < 1e-6:
            return
        for name, l in self.plan.limbs.items():
            if l.role != "wing" or name in g.limbs:
                continue
            local: Dict[int, np.ndarray] = {}
            joints = l.ik + [l.effector]
            for idx, j in enumerate(joints):
                ang = flap * (1.0 if idx == 0 else 0.45 / idx)
                sweep = fold * (0.4 if idx == 0 else 0.6)
                local[j] = rot_z(-l.side * ang) @ rot_y(l.side * sweep)
            g.limbs[name] = LimbGoal(local=local)

    def _wave_tails(self, g: Goals, wave: float, phase: float) -> None:
        """Travelling sinusoidal undulation along unposed tail chains (serpentine / aquatic / floating)."""
        for name in self.plan.tails:
            if name in g.limbs or name not in self.plan.limbs:
                continue
            l = self.plan.limbs[name]
            joints = l.ik + [l.effector] + l.end
            local: Dict[int, np.ndarray] = {}
            for idx, j in enumerate(joints):
                ang = wave * 0.45 * np.sin(phase - 0.8 * (idx + 1))
                local[j] = rot_y(ang)
            g.limbs[name] = LimbGoal(local=local)

    def _weapon(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        path = str(self.move.get("path", "arc"))
        if path not in PATHS:
            raise ValueError("move '%s': no weapon path registered for '%s' (registered: %s)" % (
                self.move.get("id"), path, ", ".join(sorted(PATHS))))
        PATHS[path](self, g, W, P, ch)

    def _head(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        """The neck carries the head toward the target by `extend`; the body's lunge does the rest.
        The aim stays ahead of the head, never behind it: a committed lunge carries the head past
        a fixed point, and reaching back for it would fold the neck down under the chest."""
        ahead = max(self.target[2], P[self.plan.head, 2] + 0.35 * self.u["leg"])
        g.reach = np.array([self.target[0], self.sk.rest[self.plan.head, 1] * float(self.p.get("bite_height", 0.85)), ahead])
        g.reach_weight = float(np.clip(ch.get("extend", 0.0), 0.0, 1.0))
        g.look = g.reach

    def _chest(self) -> int:
        return self.plan.spine[-1] if self.plan.spine else self.plan.pelvis

    def _plane(self, W: np.ndarray, tilt: float, yaw: float) -> Tuple[np.ndarray, np.ndarray]:
        """The swing plane's in-plane axes in world: a = forward, b = up tipped toward the
        striking side by (90 - tilt) degrees, both turned by `yaw` and carried by the chest."""
        a = np.array([0.0, 0.0, 1.0])
        phi = np.radians(90.0 - tilt)
        b = np.array([self.side * np.sin(phi), np.cos(phi), 0.0])
        Ry = rot_y(yaw)
        C = W[self._chest()]
        return C @ Ry @ a, C @ Ry @ b

    def _weapon_arc(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        sk = self.sk
        ix = sk.index
        sh_mid = 0.5 * (sk.rest[ix["leftUpperArm"]] + sk.rest[ix["rightUpperArm"]])
        chest = self._chest()
        piv_rest = sh_mid - sk.rest[chest] + np.array([self.side * 0.06, -0.05, 0.12])
        pivot = P[chest] + W[chest] @ piv_rest
        a, b = self._plane(W, float(self.p.get("plane_tilt", 80.0)), float(self.p.get("plane_yaw", 0.0)))
        th = np.radians(ch.get("swing", 0.0))
        d_hand = np.cos(th) * a + np.sin(th) * b
        r = (0.35 + 0.6 * ch.get("extend", 0.6)) * self.u["reach"]
        grip = pivot + d_hand * r
        thb = th + np.radians(ch.get("cock", 0.0))
        blade = norm(np.cos(thb) * a + np.sin(thb) * b)
        swing_dir = float(self.p.get("strike_direction", -1.0))       # the strike's sense along the arc
        edge = norm((-np.sin(thb) * a + np.cos(thb) * b) * swing_dir)
        self._hold_weapon(g, W, P, ch, grip, blade, edge)

    def _weapon_line(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        """A thrust: the grip drives from a chambered point at the hip to full reach toward the
        target along a straight line, the point leading; `cock` tips the point up (+) or down."""
        sk, plan = self.sk, self.plan
        arm = "arm_r" if self.side < 0 else "arm_l"
        chest = self._chest()
        scale = self.u["leg"] / 0.9
        chamber = P[chest] + W[chest] @ (np.array([self.side * 0.2, -0.28, -0.05]) * scale)
        shoulder = P[plan.limbs[arm].ik[0]]
        aim = np.array([self.target[0], sk.rest[chest, 1] * float(self.p.get("thrust_height", 1.0)), self.target[2]])
        to_t = norm(aim - shoulder)
        ext = shoulder + to_t * self.u["reach"] * 0.92
        grip = chamber + (ext - chamber) * ch.get("extend", 0.0)
        left = W[chest] @ np.array([1.0, 0.0, 0.0])
        blade = norm(axis_angle(left, -np.radians(ch.get("cock", 0.0))) @ to_t)
        self._hold_weapon(g, W, P, ch, grip, blade, np.array([0.0, 1.0, 0.0]))

    def _weapon_draw(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        """Two-hand opposing draw (bows, slings): the brace hand extends along the aim line (`extend`,
        pitched by `swing`), while the draw hand pulls back along `-aim` (`draw`, scaled by the
        weapon's `draw_length`) and follows through on release (`cock` offsets draw-hand recoil)."""
        sk, plan, w = self.sk, self.plan, self.weapon or Weapon(primary_hand="left")
        bow_arm = "arm_l" if w.primary_hand == "left" else "arm_r"
        draw_arm = "arm_r" if bow_arm == "arm_l" else "arm_l"
        bow_side = plan.limbs[bow_arm].side
        draw_side = plan.limbs[draw_arm].side
        chest = self._chest()
        shoulder = P[plan.limbs[bow_arm].ik[0]]
        aim_h = sk.rest[chest, 1] * float(self.p.get("aim_height", 1.06))
        base_aim = norm(np.array([self.target[0], aim_h, self.target[2]]) - shoulder)
        left_axis = norm(np.cross(np.array([0.0, 1.0, 0.0]), base_aim))
        aim = norm(axis_angle(left_axis, -np.radians(ch.get("swing", 0.0))) @ base_aim)
        up = norm(np.cross(aim, left_axis))
        ext = float(np.clip(ch.get("extend", 0.0), 0.0, 1.0))
        reach = self.u["reach"]
        scale = self.u["leg"] / 0.9
        rest_bow = P[chest] + W[chest] @ (np.array([bow_side * 0.16, -0.22, 0.24]) * scale)
        full_bow = shoulder + aim * (reach * 0.9)
        grip = rest_bow + (full_bow - rest_bow) * ext
        # Hold the bow riser vertically along `up`, facing `aim`, with optional `roll` cant.
        Rb = np.stack([np.cross(up, aim), up, aim], axis=1)
        if abs(ch.get("roll", 0.0)) > 1e-6:
            Rb = axis_angle(aim, np.radians(ch["roll"])) @ Rb
        bow_palm = np.asarray(sk.extra.get("palm_" + ("left" if bow_arm == "arm_l" else "right"),
                                           np.array([bow_side * 0.06, 0.0, 0.0])))
        bow_pole = W[chest] @ norm(np.array([bow_side * (0.4 + self.prof.elbow_flare), -1.0, -0.2]))
        g.limbs[bow_arm] = LimbGoal(target=grip - Rb @ bow_palm, end_rot=Rb, pole=bow_pole)
        # Draw hand tracks from the nock back toward the cheek/shoulder along `-aim`.
        draw_k = float(ch.get("draw", 0.0))
        draw_len = min(float(self.p.get("draw_length", w.draw_length)), reach * 0.85)
        recoil = float(ch.get("cock", 0.0)) * 0.01 * scale
        nock = grip - aim * (0.08 * scale) + up * (0.02 * scale)
        draw_pos = nock - aim * (draw_k * draw_len + recoil) + left_axis * (draw_side * 0.04 * scale * draw_k)
        hand_axis = norm(sk.rest[plan.limbs[draw_arm].effector] - sk.rest[plan.limbs[draw_arm].ik[1]])
        Rd = _aim(hand_axis, aim)
        draw_pole = W[chest] @ norm(np.array([draw_side * (0.85 + 0.3 * self.prof.elbow_flare), 0.15, -0.6]))
        g.limbs[draw_arm] = LimbGoal(target=draw_pos, end_rot=Rd, pole=draw_pole)
        self.strike_point = grip

    def _hold_weapon(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float],
                     grip: np.ndarray, blade: np.ndarray, edge: np.ndarray) -> None:
        """Both hands on the weapon (or the free hand guarding): the primary grip at `grip` with the
        blade along `blade` and its edge leading along `edge`."""
        sk, _plan, w = self.sk, self.plan, self.weapon or Weapon()
        arm = "arm_r" if self.side < 0 else "arm_l"
        off = "arm_l" if arm == "arm_r" else "arm_r"
        chest = self._chest()
        edge = norm(edge - blade * np.dot(edge, blade))
        Rh = np.stack([np.cross(edge, blade), edge, blade], axis=1)
        # a cut lands along the blade, not at its tip: reach is measured to the sweet spot
        self.strike_point = grip + blade * w.length * 0.7
        if abs(ch.get("roll", 0.0)) > 1e-6:
            Rh = axis_angle(blade, np.radians(ch["roll"])) @ Rh
        palm = np.asarray(sk.extra.get("palm_" + ("right" if arm == "arm_r" else "left"), np.array([self.side * 0.06, 0.0, 0.0])))
        hand_pos = grip - Rh @ palm
        pole = W[chest] @ norm(np.array([self.side * (0.3 + self.prof.elbow_flare), -1.0, -0.3]))
        g.limbs[arm] = LimbGoal(target=hand_pos, end_rot=Rh, pole=pole)
        if w.two_handed:
            grip2 = grip + blade * w.second_grip
            g.limbs[off] = LimbGoal(target=grip2 - Rh @ palm * np.array([-1.0, 1.0, 1.0]), pole=W[chest] @ norm(np.array([-self.side * 0.6, -1.0, -0.2])))
        else:
            self._free_arm(g, W, P, ch, off)

    def _fist(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        sk, plan = self.sk, self.plan
        arm = "arm_r" if self.striker == "hand_r" or (self.striker == "hand" and self.side < 0) else "arm_l"
        if self.striker in plan.limbs:
            arm = self.striker
        l = plan.limbs[arm]
        if len(l.ik) != 2:
            raise ValueError("fist strike needs a two-bone arm")
        chest = self._chest()
        s = l.side
        guard = P[chest] + W[chest] @ np.array([s * 0.1, 0.28, 0.2]) * (self.u["leg"] / 0.9)
        shoulder = P[l.ik[0]]
        hook = float(self.p.get("hook", 0.0))          # 0 straight .. 1 a hook arriving from the side
        aim_y = self.sk.rest[chest, 1] + 0.1
        if "fist_height" in self.p:
            aim_y = float(self.p["fist_height"]) * self.u["leg"]
        to_t = norm(np.array([self.target[0], aim_y, self.target[2]]) - shoulder)
        reach = self.u["reach"] * 0.97
        if plan.kind == "generic":
            elbow = sk.rest[l.ik[1]]
            reach = 0.97 * (np.linalg.norm(elbow - sk.rest[l.ik[0]]) +
                            np.linalg.norm(sk.rest[l.effector] - elbow))
            guard = shoulder + W[chest] @ np.array([s * 0.24, -0.78, 0.32]) * reach
        end = shoulder + to_t * reach
        k = ch.get("extend", 0.0)
        side_out = W[chest] @ np.array([s * 1.0, 0.0, 0.0]) * reach * 0.55 * hook
        fist = guard + (end - guard) * k + side_out * np.sin(np.pi * k)
        hand_axis = norm(sk.rest[l.effector] - sk.rest[l.ik[1]])
        punch_dir = norm(fist - shoulder)
        R = _aim(hand_axis, punch_dir)
        R = axis_angle(punch_dir, np.radians(ch.get("roll", 0.0)) * -s) @ R
        pole = W[chest] @ norm(np.array([s * (0.4 + self.prof.elbow_flare + 0.8 * hook), -1.0, -0.4]))
        g.limbs[arm] = LimbGoal(target=fist, end_rot=R, pole=pole)

    def _free_arms(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        for arm in ("arm_l", "arm_r"):
            if arm not in g.limbs and arm in self.plan.limbs:
                self._free_arm(g, W, P, ch, arm)

    def _free_arm(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float], arm: str) -> None:
        """The hand that is not striking: from hanging low to guarding the chin (`guard`)."""
        l = self.plan.limbs[arm]
        chest = self._chest()
        s = l.side
        k = float(np.clip(ch.get("guard", 0.6), 0.0, 1.0))
        scale = self.u["leg"] / 0.9
        low = P[chest] + W[chest] @ np.array([s * 0.28, -0.32, 0.12]) * scale
        high = P[chest] + W[chest] @ np.array([s * 0.12, 0.26, 0.24]) * scale
        point = np.array([-s * 0.3, 0.7, 0.6])
        if "hands_rest" in self.p:                            # [out, up, forward] of the shoulder, in arm lengths: arms at ease
            rest = self.p["hands_rest"]                       # or one for each side: {left: [...], right: [...]}
            rest = np.array(rest["left" if s > 0 else "right"] if isinstance(rest, dict) else rest, float) * [s, 1, 1]
            low = P[l.ik[0]] + W[chest] @ rest * self.u["reach"]
            ease = np.array([s * 0.25, -1.0, 0.15]) if rest[1] < 0 else np.array([-s * 0.55, 0.8, 0.1])   # a raised hand points up and in
            point = ease * (1 - k) + point * k
        # where the elbows of resting arms point, [out, up, forward]: straight back, and shoulder plates sit as they were drawn
        bend, ease_ = np.zeros(3), 0.0
        if "elbows_rest" in self.p:
            bend, ease_ = norm(np.array(self.p["elbows_rest"], float)) * [s, 1, 1], 1 - k
        hand = low + (high - low) * k
        hand_axis = norm(self.sk.rest[l.effector] - self.sk.rest[l.ik[1]])
        aim = norm(W[chest] @ point)
        R = _aim(hand_axis, aim)
        faces = (self.p.get("palms") or {}).get("left" if s > 0 else "right")
        if faces is not None:                                 # which way an open hand faces, [out, up, forward]; without it the hand keeps its rest roll
            palm = norm(R @ np.array([0, -1.0, 0]) - aim * (aim @ (R @ np.array([0, -1.0, 0]))))
            want = W[chest] @ (np.array(faces, float) * [s, 1, 1])
            want = norm(want - aim * (aim @ want))
            a = np.arctan2(np.cross(palm, want) @ aim, palm @ want) * (1 - k)
            c, d = np.cos(a), np.sin(a)
            K = np.array([[0, -aim[2], aim[1]], [aim[2], 0, -aim[0]], [-aim[1], aim[0], 0]])
            R = (np.eye(3) + d * K + (1 - c) * K @ K) @ R
        g.limbs[arm] = LimbGoal(target=hand, end_rot=R,
                                pole=W[chest] @ norm(np.array([s * (0.3 + self.prof.elbow_flare), -1.0, -0.5]) * (1 - ease_) + bend * ease_), pre=0.25 * (1 - ease_))

    def _kick(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        """A leg strikes along an arc in a plane carried by the limb's parent (the hips for a
        biped's leg, the chest for a quadruped's front leg): from a chambered point near its root
        (`extend` 0) out to full reach (`extend` 1). `lift` takes it off the floor and back."""
        sk, plan = self.sk, self.plan
        leg = self._striker_leg()
        l = plan.limbs[leg]
        root = P[l.ik[0]]
        bones = l.ik + [l.effector]
        L = 0.97 * sum(np.linalg.norm(sk.rest[bones[k + 1]] - sk.rest[bones[k]]) for k in range(len(bones) - 1))
        parent = sk.parent[l.ik[0]]
        Wf = W[parent] if parent >= 0 else W[plan.pelvis]
        a, b = self._plane_frame(Wf, float(self.p.get("plane_tilt", 20.0)), float(self.p.get("plane_yaw", 0.0)), l.side)
        th = np.radians(ch.get("swing", 0.0))
        d = np.cos(th) * a + np.sin(th) * b
        k = ch.get("extend", 0.0)
        chamber = root + Wf @ np.array([l.side * 0.05, -0.28, 0.32]) * L
        foot = chamber + (root + d * L - chamber) * k
        toes = norm(d if k > 0.5 else Wf @ np.array([0, -0.6, 0.8]))
        kids = sk.children(l.effector)
        rest_dir = np.array([0.0, -0.37, 0.93]) if plan.kind == "humanoid" else \
            (norm(sk.rest[kids[0]] - sk.rest[l.effector]) if kids else norm(sk.rest[l.effector] - sk.rest[l.ik[-1]]))
        R = _aim(rest_dir, toes)
        lift = float(np.clip(ch.get("lift", 1.0), 0.0, 1.0))
        rest = self._kick_rest
        if rest is not None and lift < 1.0:
            foot = rest.target + (foot - rest.target) * lift
            from .skeleton import slerp_mat
            R = slerp_mat(rest.end_rot, R, lift)
        if rest is not None and lift <= 0.02:
            return                                      # planted: the support goal already holds it
        knee = Wf @ norm(np.array([l.side * 0.3, 0.4, 1.0])) if plan.kind == "humanoid" else None
        g.limbs[leg] = LimbGoal(target=foot, end_rot=R, pole=knee)
        self.strike_point = foot

    def _plane_frame(self, Wf, tilt, yaw, side):
        a = np.array([0.0, 0.0, 1.0])
        phi = np.radians(90.0 - tilt)
        b = np.array([side * np.sin(phi), np.cos(phi), 0.0])
        R = Wf @ rot_y(yaw)
        return R @ a, R @ norm(b)

    def _tail(self, g: Goals, W: np.ndarray, P: np.ndarray, ch: Dict[str, float]) -> None:
        l = self.plan.limbs[self.striker]
        root = P[l.ik[0]]
        length = sum(np.linalg.norm(self.sk.rest[c] - self.sk.rest[self.sk.parent[c]]) for c in l.ik[1:] + [l.effector])
        th = np.radians(ch.get("swing", 0.0))
        back = W[self.plan.pelvis] @ np.array([0.0, 0.0, -1.0])
        left = W[self.plan.pelvis] @ np.array([1.0, 0.0, 0.0])
        up = np.array([0.0, 1.0, 0.0])
        lift = np.radians(float(self.p.get("tail_lift", 15.0)))
        d = norm(np.cos(th) * back + np.sin(th) * left) * np.cos(lift) + up * np.sin(lift)
        g.limbs[self.striker] = LimbGoal(target=root + d * length * (0.75 + 0.2 * ch.get("extend", 0.5)),
                                         pole=up if abs(ch.get("curl", 0.0)) < 1e-6 else np.cross(d, up) * np.sign(ch["curl"]))


def _aim(axis_rest: np.ndarray, want: np.ndarray) -> np.ndarray:
    from .skeleton import arc
    return arc(axis_rest, want)


# --------------------------------------------------------------------------- registries

Primitive = Any   # (ctx: _Context, goals: Goals, W, P, channels: Dict[str, float]) -> None

STRIKERS: Dict[str, Primitive] = {
    "weapon": _Context._weapon,     # a held weapon along a registered path
    "hand": _Context._fist,         # a fist (hand_l / hand_r / hand = the striking side)
    "limb": _Context._kick,         # any leg: foot_l / foot_r / foot, or a limb by name (a claw)
    "head": _Context._head,         # the head, carried by the neck and the body (a bite)
    "tail": _Context._tail,         # a tail sweeping round the body
    "wing": _Context._wings,        # wing-beat / wing-buffet across any `role == "wing"` limbs
    "none": lambda ctx, g, W, P, ch: None,    # the body alone (idles, reactions, roars)
}
PATHS: Dict[str, Primitive] = {
    "arc": _Context._weapon_arc,    # the hands round a pivot in a swing plane (slashes, cleaves, sweeps)
    "line": _Context._weapon_line,  # the grip driven straight at the target (thrusts)
    "draw": _Context._weapon_draw,  # opposing brace + draw hands along an aim line (bows, slings)
}


def register_striker(name: str, fn: Primitive) -> None:
    """Add a striker kind: a move with `striker: <name>` calls fn(ctx, goals, W, P, channels) each
    frame to set the striking limb's goals (see _Context for the helpers it can use)."""
    STRIKERS[name] = fn


def register_path(name: str, fn: Primitive) -> None:
    """Add a weapon path: a move with `striker: weapon, path: <name>` calls fn(...) each frame and
    places the weapon with ctx._hold_weapon(goals, W, P, channels, grip, blade_dir, edge_dir)."""
    PATHS[name] = fn
