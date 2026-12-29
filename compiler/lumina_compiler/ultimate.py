# SPDX-License-Identifier: MPL-2.0
"""An ultimate from a recipe of scenes: `lumina-compile stage-ultimate ultimate.yaml --motions DIR --out DIR`

`draw-attack` makes one hero's movement and places a simple attack by itself. An ultimate is directed: every scene says who does
what, where they stand, and where the camera is. The movements are clips `draw-attack` made, for the hero and for the one it is done to.

    scenes:
      - name: pierce
        ticks: 18                                   # 60 to the second
        caster: {clip: ilka_pierce, frames: [18, 27], at: -1.5, to: 1.3, over: [2, 10]}
        target: {clip: struck_open, frames: [38, 38]}
        shot: {follow: target, eye: [-0.4, 1.1, 4.6], aim: [0, 1.05, 0], fov: 26, drift: [0.2, 0, -0.3]}
        dim: 1.0
        show: [{what: cut, t: 6, at: target.chest, turned: [0, 80, 0]}]
        hit: {t: 6, strength: 1.4, reaction: hit_light, hitstop: 8}
        ink: {t: 5, ticks: 5}
    endings:
      survives: [ ...scenes... ]
      falls: [ ...scenes... ]

`at` and `to` are metres in front of (-) or beyond (+) the target, `[along, toward the camera]` for a place beside it, `home` for the
caster's own place, or `star.0` to `star.4`: the points of a five-pointed star round the target (`star: 1.8` is its radius), in the order
one stroke draws it. `star.0` is in front of the target. `each: true` in a `show` repeats it on everybody the skill reaches (`each: together` draws one over them all; the host names
them: `reaches`), and `takes_effect: 40` in a scene without a hit tells the host when a heal or a shield is there. `turn: along` faces him the way he moves.
`travel: out` (or `home`) in a scene with a leap covers the way to the enemy, or back, while both feet are off the floor: a battlefield puts
people at many distances, a skill is written for one, and this way it takes the same time from everywhere. One file per ending is written, with
the same body: the host already knows how the fight went, and plays the one that tells it.

`short: true` writes one ending more, `short`: the same attack for a counter or a follow-up, without its opening. It is cut from the shortest
ending, with every hit and the way home. `short: {of: single, skip: [grin]}` picks the ending by name and leaves out scenes without a hit."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any, Callable, Dict, List

import yaml

from .attack import _Plain, read_look
from .schemas import ManifestError, validate_choreography

SCENE = {"name", "ticks", "caster", "target", "shot", "dim", "dim_over", "dim_tint", "fighters_dim", "fighters_tint", "fighters_rim", "show", "hit", "hits", "ink", "cut", "flash", "shake", "lines", "face", "blades", "takes_effect"}
WHO = {"clip", "frames", "curve", "at", "to", "over", "depth", "turn", "open", "appear", "vanish", "hidden", "smear", "ghosts", "idle", "puff", "ease", "blend", "heat", "heat_reach", "line", "blades_point", "travel", "hands_at", "feet_at", "lift", "tilt", "way"}
SHOT = {"follow", "eye", "aim", "aim_follow", "fov", "roll", "drift", "drift_aim", "zoom", "ease", "blend", "lasts", "orbit", "closer"}
SHORT_LEAD, SHORT_REST = 8, 30


OFF_THE_FLOOR = 0.12                                           # of the hip height: both feet higher than this, and the body flies
SHORTEST_FLIGHT = 8                                            # ticks: in less than that nobody crosses a battlefield


def in_the_air(clip, w, ticks, name=""):
    """The ticks of a scene in which its clip leaves the floor and comes down again. That is when a fighter covers the way to the enemy, however
    long it is: a foot on the floor has to stay where it stands, and in the air nobody can tell how far is too far."""
    feet = clip.get("feet") or {}
    if set(feet) != {"left", "right"}:
        raise ManifestError("scene %s: travel needs a movement that knows its feet" % name)
    last = clip["frame_count"] - 1
    a, b = w.get("frames", [0, last])
    keys = w.get("curve") or [[0, a], [ticks, b]]

    def frame(t):
        for (t0, f0), (t1, f1) in zip(keys, keys[1:]):
            if t <= t1:
                return f0 + (f1 - f0) * max(0.0, t - t0) / max(t1 - t0, 1e-6)
        return keys[-1][1]
    flies = [min(feet[side][min(last, round(frame(t)))][1] for side in feet) > OFF_THE_FLOOR for t in range(ticks + 1)]
    best, start = (0, 0), None
    for t, up in enumerate(flies + [False]):
        if up and start is None:
            start = t
        elif not up and start is not None:
            best, start = max(best, (start, t), key=lambda q: q[1] - q[0]), None
    if best[1] - best[0] < SHORTEST_FLIGHT:
        raise ManifestError("scene %s: travel needs a leap, and here both feet are off the floor for %d ticks at most" % (name, best[1] - best[0]))
    return best


def glide(keys: List, ticks: int) -> List:
    """`[[tick, [right], [left]], ...]` written out for every tick from the first key to the end of the scene, easing in and out of each."""
    out = []
    for t in range(int(keys[0][0]), ticks):
        i = max(j for j, q in enumerate(keys) if q[0] <= t)
        a, b = keys[i], keys[min(i + 1, len(keys) - 1)]
        u = (t - a[0]) / max(b[0] - a[0], 1)
        u = min(1.0, u * u * (3 - 2 * u))
        out.append((t, [[round(p + (q - p) * u, 3) for p, q in zip(a[s], b[s])] for s in (1, 2)]))
    return out


def load(path: str) -> Dict[str, Any]:
    p = Path(path)
    m = yaml.safe_load(p.read_text(encoding="utf-8")) or {}

    def bad(text):
        raise ManifestError("%s: %s" % (p.name, text))
    if m.get("version") != 1 or not m.get("id") or not m.get("scenes"):
        bad("needs version: 1, an id and scenes")
    for k in set(m) - {"version", "id", "name", "look", "distance", "scenes", "endings", "star", "faces", "short"}:
        bad("unknown field '%s'" % k)
    m["endings"] = m.get("endings") or {"end": []}
    for part, scenes in [("scenes", m["scenes"])] + [("endings.%s" % k, v) for k, v in m["endings"].items()]:
        for i, s in enumerate(scenes):
            at = "%s[%d]%s" % (part, i, " (%s)" % s["name"] if s.get("name") else "")
            for k in set(s) - SCENE:
                bad("%s: unknown field '%s'" % (at, k))
            if type(s.get("ticks")) is not int or s["ticks"] < 1:
                bad("%s: ticks is how long it lasts, 60 to the second" % at)
            for who in ("caster", "target"):
                for k in set(s.get(who) or {}) - WHO:
                    bad("%s.%s: unknown field '%s'" % (at, who, k))
            for k in set(s.get("shot") or {}) - SHOT:
                bad("%s.shot: unknown field '%s'" % (at, k))
    if m.get("short"):
        if "short" in m["endings"]:
            bad("short: there is already an ending of that name")
        try:
            m["short_scenes"] = short(m)
        except ManifestError as e:
            bad(e)
    if m.get("look"):
        look = p.parent / m["look"]
        if not look.is_file():
            bad("look: no file at %s" % look)
        m["look"] = read_look(look)
    m["look"] = m.get("look") or {}
    m["distance"] = float(m.get("distance", 2.2))
    m["star"] = float(m.get("star", 1.8))
    return m


def short(m: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The scenes of a skill's short form. It opens on the scene of the first hit (or the one before, if that hit lands within SHORT_LEAD ticks:
    a blow needs to be seen coming) and keeps the way home, or the fighter would jump there. `skip` names scenes it can do without."""
    ask = m["short"] if isinstance(m["short"], dict) else {}
    if set(ask) - {"of", "skip"}:
        raise ManifestError("short: true, or any of of, skip")
    ways = {k: m["scenes"] + v for k, v in m["endings"].items()}
    if ask.get("of") is not None and ask["of"] not in ways:
        raise ManifestError("short.of: no ending '%s' (there are: %s)" % (ask["of"], ", ".join(ways)))
    scenes = ways[ask["of"]] if ask.get("of") else min(ways.values(), key=lambda v: sum(s["ticks"] for s in v))
    hit = lambda s: ([s["hit"]] if s.get("hit") else []) + (s.get("hits") or [])
    lands = [(i, h["t"]) for i, s in enumerate(scenes) for h in hit(s)]
    if not lands:
        raise ManifestError("short: this skill has no hit to cut it to")
    skip = set(ask.get("skip") or [])
    for k in skip:
        if k not in [s.get("name") for s in scenes]:
            raise ManifestError("short.skip: no scene '%s'" % k)
        if any(hit(s) for s in scenes if s.get("name") == k):
            raise ManifestError("short.skip: '%s' has a hit, and with it a part of the damage" % k)
    a = min(lands)
    out, shot, heat = [], None, None
    for i, s in enumerate(scenes):
        if i < a[0] - (1 if a[0] and a[1] < SHORT_LEAD else 0):
            continue
        cast = s.get("caster") or {}
        if s.get("name") in skip:                             # what it left behind, the next scene still counts on
            shot, heat = s.get("shot") or shot, cast.get("heat") or heat
            continue
        s = copy.deepcopy(s)
        if i == len(scenes) - 1:
            s["ticks"] = min(s["ticks"], SHORT_REST)
            if shot and "shot" not in s:
                s["shot"] = {**{k: copy.deepcopy(v) for k, v in shot.items() if k not in ("drift", "drift_aim", "lasts", "ease", "orbit", "closer")}, "blend": SHORT_REST - 6}
            if heat and "heat" not in cast:
                s.setdefault("caster", {})["heat"] = [[0, heat[0][1]], [SHORT_REST - 6, heat[-1][1]]]
        shot, heat = (None if s.get("shot") else shot), (None if cast.get("heat") else heat)
        out.append(s)
    return out


def stage(m: Dict[str, Any], scenes: List[Dict[str, Any]], length: Callable[[str], int], name: str, movement: Callable[[str], Dict[str, Any]] | None = None) -> Dict[str, Any]:
    D, look = m["distance"], m["look"]
    tr: Dict[str, List[Dict[str, Any]]] = {k: [] for k in ("timing", "clips", "pose", "weapon", "face", "camera", "lighting", "vfx", "cutin", "events")}
    tr["timing"].append({"t": 0, "pose_fps": 60})
    tr["weapon"].append({"t": 0, "actor": "caster", "grip_mode": "one_handed", "blade_trail": False, "blade_follow": "forearm", "blade_tilt_deg": 14})
    tr["face"] += [{"t": 0, "actor": a, "expression": "neutral", "look_at": b} for a, b in (("caster", "target"), ("target", "caster"))]
    state = {"caster": {"root": [0, 0, 0], "turn": 0, "burn": 0.0}, "target": {"root": [0, 0, 0], "turn": 0, "burn": 0.0}}
    for who in state:
        tr["pose"].append({"t": 0, "actor": who, "root": [0, 0, 0], "turn": 0, "open": 0.0, "burn": 0.0})
    T, hits, dim, settle, settle_mode = 0, 0, None, 0, None

    starts, at = {}, 0
    for s in scenes:
        starts[s.get("name")] = at
        at += s["ticks"]

    def show(e, base, size=1.0):
        what = e.pop("what")
        entries = look.get(what) if isinstance(look.get(what), list) else None
        if entries is None:
            raise ManifestError("scene shows '%s', but the look file has no such event (it has: %s)" % (what, ", ".join(k for k in look if isinstance(look[k], list))))
        t = base + int(e.pop("t", 0))
        if "turned" in e:
            e["rotation_deg"] = e.pop("turned")
        for q in entries:
            q = {"type": "effekseer", "facing": "none", **q, **e}
            q["t"] = max(0, t + int(q.pop("delay", 0)))
            if size != 1.0:
                q["scale"] = round(float(q.get("scale", 1.0)) * size, 3)
            q.pop("lasts", None)
            if q["type"] != "effekseer":
                q.pop("facing", None)
            tr["vfx"].append(q)

    leaning = set()

    def lean(who, knots, n):
        """Tip a fighter forward over the scene at T: [[tick, degrees], ...]. It goes into the keys the scene already has: a key of its own
        would hold the way still for a tick, and of two keys on one tick the player shows the first."""
        def at(t):
            for (t0, a), (t1, b) in zip(knots, knots[1:]):
                if t <= t1:
                    return a + (b - a) * max(0.0, t - t0) / max(t1 - t0, 1e-6)
            return knots[-1][1]
        have = {k["t"] for k in tr["pose"] if k["actor"] == who}
        if not any(T < t < T + n and "root" in k for k in tr["pose"] for t in [k["t"]] if k["actor"] == who):
            tr["pose"] += [{"t": T + int(t), "actor": who, "ease": "linear"} for t, _ in knots if T + int(t) not in have]
        for k in tr["pose"]:
            if k["actor"] == who and T <= k["t"] < T + n:
                k["tilt"] = round(float(at(k["t"] - T)), 2)

    for s in copy.deepcopy(scenes):
        n = s["ticks"]
        for who in ("caster", "target"):
            w = s.get(who)
            if not w:
                continue
            st = state[who]
            if w.get("idle") and who == "caster" and not settle:      # from here to the end he eases into his own idle
                settle = max(T, 1)
                if w["idle"] is not True:
                    if w["idle"] not in ("exact", "planted"):
                        raise ManifestError("caster.idle must be true, exact or planted")
                    settle_mode = w["idle"]
            if w.get("way"):                                  # [[tick, 0..1], ...]: how much of the way from his place to the enemy lies behind him
                tr.setdefault("aim", []).extend({"t": T + int(k), "actor": who, "way": float(v)} for k, v in w["way"])
            if w.get("travel"):
                goes = {"out": (0.0, 1.0), "home": (1.0, 0.0)}.get(w["travel"])
                if goes is None or not w.get("clip") or w.get("way"):
                    raise ManifestError("scene %s: travel is out or home, needs a clip, and says what `way` would say" % s.get("name", ""))
                up, down = in_the_air(movement(w["clip"]), w, n, s.get("name", ""))
                tr.setdefault("aim", []).extend({"t": T + t, "actor": who, "way": v} for t, v in ((0, goes[0]), (up, goes[0]), (down, goes[1])) if t or up)
                w.setdefault("over", [up, down])                # what the recipe itself moves him by goes by in the same flight
            if w.get("clip"):
                last = length(w["clip"]) - 1
                a, b = w.get("frames", [0, last])
                c = {"t": T, "actor": who, "clip": w["clip"], "duration": n, "from": round(a / last, 4), "to": round(max(b, a + 0.02) / last, 4), "root_from": "clip", "blend_ticks": int(w.get("blend", 0))}
                if w.get("curve"):                            # [[tick, frame], ...]
                    c["speed_curve"] = [[round(min(1.0, k / n), 4), round(min(1.0, max(0.0, (f - a) / max(b - a, 0.02))), 4)] for k, f in w["curve"]]
                tr["clips"].append(c)
            for k, key in (("blades_point", "blade_point"), ("hands_at", "hands_at"), ("feet_at", "feet_at")):
                if w.get(k) and isinstance(w[k][0][0], (int, float)) and len(w[k][0]) == 3 and isinstance(w[k][0][1], list):
                    tr["weapon"] += [{"t": T + t, "actor": who, key: v} for t, v in glide(w.pop(k), n)] + [{"t": T + n, "actor": who, key: []}]
            if w.get("blades_point"):                         # for this scene only: [right hand, left hand], each [to his left, up, ahead]
                tr["weapon"] += [{"t": T, "actor": who, "blade_point": w["blades_point"]}, {"t": T + n, "actor": who, "blade_point": []}]
            for k in ("hands_at", "feet_at"):                 # for this scene only: [right, left], as the grip counts them
                if w.get(k):
                    tr["weapon"] += [{"t": T, "actor": who, k: w[k]}, {"t": T + n, "actor": who, k: []}]
            for k in ("heat", "heat_reach"):                  # [[tick, value], ...]; a value is for both blades, or [right, left]
                before = [e for e in tr["weapon"] if e["actor"] == who and k in e]
                if w.get(k) and before and before[-1]["t"] < T + int(w[k][0][0]) - 1:       # it glides within a scene, and holds between them
                    tr["weapon"].append({"t": T + int(w[k][0][0]) - 1, "actor": who, k: before[-1][k]})
                for at, v in w.get(k) or []:
                    tr["weapon"].append({"t": T + int(at), "actor": who, k: v})

            def place(x, last=0):                             # -> [forward, 0, depth], as the pose track wants it; `last`: 1 for the end of a `depth: [from, to]`
                if isinstance(x, str) and x.startswith("star."):
                    q = math.radians(180 + 144 * int(x[5:]))
                    x = [m["star"] * math.cos(q), m["star"] * math.sin(q)]
                deep = w.get("depth", 0.0)
                if isinstance(deep, list):
                    deep = 0.0 if isinstance(deep[0], list) else deep[last]
                x, z = x if isinstance(x, list) else (x, deep)
                return [0.0 if x == "home" else round(float(x) + (D if who == "caster" else 0.0), 3), 0, round(float(z), 3)]
            root = list(st["root"])
            if w.get("lift"):                                 # metres off the ground over the scene: [[tick, metres], ...]
                a, b = w.get("over", [0, n])
                start = place(w["at"]) if "at" in w else [root[0], 0, root[2]]
                end = place(w["to"], 1) if "to" in w else start
                if isinstance(w.get("depth"), list) and not isinstance(w["depth"][0], list):      # from here to there toward the viewer
                    start, end = [start[0], 0, float(w["depth"][0])], [end[0], 0, float(w["depth"][1])]
                if w.get("ease") == "ease_in":
                    curve = lambda u: u * u
                elif w.get("ease", "ease_out") == "ease_out":
                    curve = lambda u: 1 - (1 - u) ** 2
                else:
                    curve = lambda u: u
                knots = [(float(t), float(y)) for t, y in w["lift"]]
                far = [(float(t), float(z)) for t, z in w["depth"]] if isinstance(w.get("depth"), list) and isinstance(w["depth"][0], list) else None

                def high(t, knots=knots):
                    if t <= knots[0][0]:
                        return knots[0][1]
                    for (t0, y0), (t1, y1) in zip(knots, knots[1:]):
                        if t <= t1:
                            return y0 + (y1 - y0) * (t - t0) / max(t1 - t0, 1e-6)
                    return knots[-1][1]
                burn = 1.0 if w.get("hidden") or w.get("appear") else 0.0
                for t in sorted({0, n - 1, *range(0, n, 2), *(int(k[0]) for k in knots if k[0] < n)}):
                    u = min(1.0, max(0.0, (t - a) / max(b - a, 1)))
                    u = curve(u)
                    key = {"t": T + t, "actor": who, "root": [round(p + (q - p) * u, 3) for p, q in zip(start, end)], "ease": "linear"}
                    key["root"][1] = round(high(t), 3)
                    if far:                                   # or by the tick, like the height
                        key["root"][2] = round(high(t, far), 3)
                    if t == 0:
                        key.update({"turn": float(w.get("turn", st["turn"])), "open": float(w.get("open", 0.0)), "burn": burn, "ease": "step"})
                    tr["pose"].append(key)
                if w.get("appear"):
                    tr["pose"].append({"t": T + int(w["appear"]), "actor": who, "burn": 0.0})
                    if w.get("puff", 1):
                        show({"what": "appear", "at": who + ".root"}, T, float(w.get("puff", 1)))
                if w.get("vanish"):
                    tr["pose"] += [{"t": T + n - int(w["vanish"]), "actor": who, "burn": 0.0}, {"t": T + n - 1, "actor": who, "burn": 1.0}]
                st["root"], st["turn"] = [end[0], round(high(n), 3), end[2]], float(w.get("turn", st["turn"]))
                continue
            if "at" in w:
                root = place(w["at"])
            if w.get("turn") == "along":
                if "to" not in w:
                    raise ManifestError("scene %s: turn: along needs a `to`" % s.get("name", ""))
                end = place(w["to"], 1)
                w["turn"] = round(math.degrees(math.atan2(end[2] - root[2], end[0] - root[0])), 1)
            burn = 1.0 if w.get("hidden") or w.get("appear") else 0.0
            tr["pose"].append({"t": T, "actor": who, "root": root, "turn": float(w.get("turn", st["turn"])), "open": float(w.get("open", 0.0)), "burn": burn, "ease": "step"})
            if w.get("appear"):
                k = int(w["appear"]) if w["appear"] is not True else 4
                tr["pose"].append({"t": T + k, "actor": who, "burn": 0.0})
                if w.get("puff", 1):
                    show({"what": "appear", "at": who + ".root"}, T, float(w.get("puff", 1)))
                burn = 0.0
            if "to" in w:
                a, b = w.get("over", [0, n])
                end = place(w["to"], 1)
                tr["pose"] += [{"t": T + a, "actor": who, "root": root}, {"t": T + b, "actor": who, "root": end, "smear": float(w.get("smear", 0.0)), "ease": "ease_out"}]
                if w.get("line"):                             # the path stays on the floor: {what, until: the scene in which it blazes up}
                    blaze = starts[w["line"]["until"]] - T - a
                    show({"what": w["line"]["what"], "at": "target.root", "offset": [round(root[0] - D, 3), 0, root[2]], "reach": [round(end[0] - root[0], 3), round(end[2] - root[2], 3)],
                          "grow_ticks": b - a + 2, "flare_at": blaze, "duration": blaze + 26, "fade_ticks": 16}, T + a)
                root = end
                if w.get("ghosts"):
                    for q in look.get("dash" if w["ghosts"] is True else w["ghosts"]) or []:
                        tr["vfx"].append({**q, "t": T + a, "actor": who, "duration": b - a + 2})
            if w.get("vanish"):
                k = int(w["vanish"]) if w["vanish"] is not True else 6
                tr["pose"] += [{"t": T + n - k, "actor": who, "burn": burn}, {"t": T + n - 1, "actor": who, "burn": 1.0}]
                if w.get("puff", 1):                          # puff: 0 fades without any fire
                    show({"what": "vanish", "at": who + ".root"}, T + n - k, float(w.get("puff", 1)))
                burn = 1.0
            st.update(root=root, turn=float(w.get("turn", st["turn"])), burn=burn)
        for who in ("caster", "target"):
            knots = (s.get(who) or {}).get("tilt")
            if knots:
                lean(who, knots, n)
            elif who in leaning:                              # upright again, on the key the new scene starts with
                fresh = [k for k in tr["pose"] if k["actor"] == who and k["t"] == T]
                for k in fresh:
                    k["tilt"] = 0.0
                if not fresh:
                    tr["pose"].append({"t": T, "actor": who, "tilt": 0.0, "ease": "step"})
            leaning = (leaning | {who}) if knots else (leaning - {who})
        sh = s.get("shot")
        if sh:
            on, eye, aim = sh.get("follow", "target"), [float(x) for x in sh["eye"]], [float(x) for x in sh.get("aim", [0, 1.1, 0])]
            cam = {"space": "viewpoint", "aim_slot": sh.get("aim_follow", on), "eye_slot": on, "z_flatten": 0.15, "roll_deg": float(sh.get("roll", 0))}
            if on == "world":
                cam.pop("aim_slot")
                cam.pop("eye_slot")
            first = {"t": T, **cam, "eye": eye, "aim": aim, "fov": float(sh.get("fov", 26))}
            first.update({"blend_ticks": int(sh["blend"]), "ease": "ease_in_out"} if sh.get("blend") else {"cut": True})
            tr["camera"].append(first)
            if sh.get("orbit"):                               # round what it looks at, in degrees; a key every few ticks keeps the arc round
                until, turns = T + int(sh.get("lasts", n)), float(sh["orbit"])
                keys = max(2, int(math.ceil(abs(turns) / 9.0)))
                d = sh.get("drift", [0, 0, 0])
                for k in range(1, keys + 1):
                    u = k / keys
                    e_ = u * u * (3 - 2 * u) if sh.get("ease", "ease_in_out") != "linear" else u
                    q, x, z = math.radians(turns * e_), eye[0] - aim[0], eye[2] - aim[2]
                    far = 1 + float(sh.get("closer", 0.0)) * -e_
                    a_, b_ = T + round((until - 1 - T) * (k - 1) / keys) + (1 if k == 1 else 0), T + round((until - 1 - T) * k / keys)
                    tr["camera"].append({"t": a_, **cam, "z_flatten": 0.0, "eye": [round(aim[0] + (x * math.cos(q) + z * math.sin(q)) * far + 0 * d[0], 3), round(eye[1] + d[1] * e_, 3), round(aim[2] + (z * math.cos(q) - x * math.sin(q)) * far, 3)],
                                         "aim": aim, "fov": float(sh.get("fov", 26)), "blend_ticks": max(1, b_ - a_), "ease": "linear"})
            elif (sh.get("drift") or sh.get("drift_aim") or sh.get("zoom")) and n > 3:
                d, da = sh.get("drift", [0, 0, 0]), sh.get("drift_aim", [0, 0, 0])
                t1 = T + int(sh.get("blend", 0)) + 1
                until = T + int(sh.get("lasts", n))           # a camera that keeps moving through the scenes after this one
                if t1 < until - 1:
                    tr["camera"].append({"t": t1, **cam, "eye": [round(a + b, 3) for a, b in zip(eye, d)], "aim": [round(a + b, 3) for a, b in zip(aim, da)],
                                         "fov": float(sh.get("zoom", sh.get("fov", 26))), "blend_ticks": until - t1 - 1, "ease": sh.get("ease", "linear")})
        if "dim" in s and s["dim"] != dim:
            tr["lighting"].append({"t": T, **({"backdrop_tint": s["dim_tint"]} if s.get("dim_tint") else {}), "backdrop_dim": float(s["dim"]), "blend_ticks": int(s.get("dim_over", 0 if dim is None and T else 8))})
            dim = s["dim"]
        own = {k: s[k] for k in ("fighters_dim", "fighters_tint", "fighters_rim") if k in s}
        if own:
            tr["lighting"].append({"t": T, **own, "blend_ticks": int(s.get("dim_over", 8))})
        for e in s.get("show") or []:
            show(dict(e), T)
        if s.get("blades"):                                   # fire on the blades: [from, to] in this scene's ticks, `hand` right, left or both
            b = s["blades"] if isinstance(s["blades"], dict) else {"over": s["blades"]}
            a, z = b["over"]
            kind = b.get("as", "blade")
            if kind not in look:
                raise ManifestError("blades: the look file has no '%s'" % kind)
            for q in look[kind]:
                for sock in {"right": ("socket:",), "left": ("socket:other_",)}.get(b.get("hand", "both"), ("socket:", "socket:other_")):
                    if q.get("type", "effekseer") == "slash_ribbon":
                        tr["vfx"].append({**q, "actor": "caster", "hand": "right" if sock == "socket:" else "left", "t": T + a, "duration": z - a})
                        continue
                    tr["vfx"].append({"type": "effekseer", "follow": True, "facing": "none", **q, "at": q["at"].replace("socket:", sock), "t": T + a, "stop_at": z - a, "duration": z - a + 36})
        if isinstance(s.get("hit"), list):
            raise ManifestError("scene %s: `hit` is one hit; several go under `hits`" % s.get("name", "?"))
        for h in ([s["hit"]] if s.get("hit") else []) + list(s.get("hits") or []):
            hits += 1
            t = T + int(h["t"])
            tr["events"].append({"t": t, "type": "hit_frame", "id": h.get("id", "hit_%d" % hits), "source": "caster", "target": "target", "hit_index": hits, **({"share": round(float(h["share"]), 4), "attack": int(h.get("attack", 1))} if "share" in h else {}), "strength": float(h.get("strength", 0.6)),
                                 "hitstop_ticks": int(h.get("hitstop", 0)), **({} if h.get("reaction") == "none" else {"target_reaction": h.get("reaction", "hit_light")}), "knockback": float(h.get("knockback", 0.05)), **({"fatal": bool(h["fatal"])} if "fatal" in h else {}), "tags": h.get("tags", ["slash"])})
            if h.get("hitstop"):
                tr["timing"].append({"t": t, "pose_fps": 60, "hitstop_ticks": int(h["hitstop"])})
        if "takes_effect" in s:                               # a skill without a blow: the tick at which what it does is told (a heal, a shield)
            tr["events"].append({"t": T + int(s["takes_effect"]), "type": "vfx_event", "name": "takes_effect", "actor": "caster"})
        if s.get("ink"):
            tr["vfx"].append({"type": "impact_frame", "mode": s["ink"].get("mode", "bw_ink"), "t": T + int(s["ink"]["t"]), "duration": int(s["ink"].get("ticks", 4))})
        if s.get("cut"):                                      # the picture itself is sliced
            c = s["cut"]
            tr["vfx"].append({"type": "screen_cut", **{k: v for k, v in c.items() if k not in ("t", "ticks")}, "t": T + int(c.get("t", 0)), "duration": int(c.get("ticks", 40))})
        if s.get("flash"):
            tr["vfx"].append({"type": "flash", "color": s["flash"].get("color", [1.0, 0.86, 0.66, 1.0]), "alpha": float(s["flash"].get("alpha", 0.8)), "t": T + int(s["flash"]["t"]), "duration": int(s["flash"].get("ticks", 8))})
        if s.get("lines"):
            tr["vfx"].append({"type": "speedlines", "style": s["lines"].get("style", "radial"), "color": s["lines"].get("color", [1.0, 0.75, 0.45, 1.0]), "intensity": float(s["lines"].get("intensity", 0.5)), "t": T + int(s["lines"].get("t", 0)), "duration": int(s["lines"].get("ticks", n))})
        if s.get("shake"):
            k = s["shake"]
            tr["camera"].append({"t": T + int(k["t"]), "shake": {"amp": float(k.get("amp", 0.02)), "decay_ticks": int(k.get("decay", 12)), "freq": int(k.get("freq", 32))}})
        for f in s.get("face") or []:
            tr["face"].append({"blend_ticks": 4, "weight": 0.9, **f, "actor": f.get("actor", "caster"), "t": T + int(f.get("t", 0))})
        T += n
    for k in tr:
        tr[k].sort(key=lambda e: e["t"])
    return {"version": 1, "id": name, "duration_ticks": T, **({"faces": {**(look.get("faces") or {}), **(m.get("faces") or {})}} if look.get("faces") or m.get("faces") else {}), **({"recolor": look["recolor"]} if look.get("recolor") else {}), **({"settle_from": settle} if settle else {}), **({"settle": settle_mode} if settle_mode else {}), "default_pose_fps": 60, "caster": "left_0", "target": "right_0", "tracks": tr}


def shares(play: Dict[str, Any]) -> List[str]:
    """What is wrong with how a skill's damage is spread over its hits. `share` is a hit's part of one attack, `attack` which attack it belongs to: a
    second attack that only sometimes comes has its own whole."""
    hits = [e for e in play["tracks"]["events"] if e["type"] == "hit_frame"]
    if not any("share" in e for e in hits):
        return []
    if not all("share" in e for e in hits):
        return ["either every hit has a share of the damage or none has (missing: %s)" % ", ".join(e["id"] for e in hits if "share" not in e)]
    whole: Dict[int, float] = {}
    for e in hits:
        whole[e["attack"]] = whole.get(e["attack"], 0.0) + e["share"]
    return ["the shares of attack %d add up to %.2f instead of 1" % (k, v) for k, v in whole.items() if abs(v - 1) > 0.01]


def written(play: Dict[str, Any]) -> str:
    """One event to a line: what the runtime's small reader takes, and what a person can scan."""
    line = lambda v: yaml.dump(v, Dumper=_Plain, sort_keys=False, width=10 ** 6, default_flow_style=True).strip().removesuffix("...").strip()
    out = ["%s: %s" % (k, line(v)) for k, v in play.items() if k != "tracks"] + ["tracks:"]
    for k, events in play["tracks"].items():
        if events:
            out += ["  %s:" % k] + ["    - " + line(e) for e in events]
    return "\n".join(out) + "\n"


def make(recipe: str, motions: str, out_dir: str, log: Callable[[str], None] = print) -> Dict[str, Any]:
    m, folder, out = load(recipe), Path(motions), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    clips: Dict[str, Dict[str, Any]] = {}

    def movement(clip: str) -> Dict[str, Any]:
        if clip not in clips:
            f = folder / (clip + ".lumina_motion.json")
            if not f.is_file():
                raise ManifestError("no clip '%s' in %s (there are: %s)" % (clip, folder, ", ".join(sorted(x.name.split(".")[0] for x in folder.glob("*.lumina_motion.json")))))
            clips[clip] = json.loads(f.read_text())
        return clips[clip]
    made = {}
    ways = {k: m["scenes"] + v for k, v in m["endings"].items()}
    if m.get("short"):
        ways["short"] = m["short_scenes"]
    for ending, scenes in ways.items():
        play = stage(m, scenes, lambda clip: int(movement(clip)["frame_count"]), "%s_%s" % (m["id"], ending), movement)
        faults = validate_choreography(play)
        faults = list(faults[0] if isinstance(faults, tuple) else faults) + shares(play)
        if faults:
            raise ManifestError("%s, ending %s: %s" % (Path(recipe).name, ending, "; ".join(str(e) for e in faults[:6])))
        f = out / ("%s.yaml" % ending)
        f.write_text("# Written by `lumina-compile stage-ultimate` from %s. Edit the recipe.\n" % Path(recipe).name + written(play))
        made[ending] = {"play": str(f), "seconds": round(play["duration_ticks"] / 60, 2)}
        log("[lumina] ultimate: %s, %.1f s" % (ending, play["duration_ticks"] / 60))
    return made
