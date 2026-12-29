# SPDX-License-Identifier: MPL-2.0
"""Think first: `lumina-compile check-plan plan.yaml`, before a pose is drawn or a clip is made.

A plan is the skill told beat by beat, with the one thing words like "leaps back" leave out: what pushes him. Each check
catches a fault that otherwise shows only after drawing, moving and staging.

    version: 1
    id: leap_and_slam
    intent: what the player sees, in one sentence
    only_him: why nobody else in the roster would do it this way
    studied: {skill: the accepted skill watched first, teaches: what it does that this one must also do}
    replaces: old/double.yaml                     # the version before, if there is one: camera and effects may not get poorer
    dropped: [{what: ..., because: the reason ...}]
    hand: right
    beats:
      - name: load
        kind: load                                # load, travel, blow, leap, land, hold, exit
        seconds: 0.3
        sees: he sinks onto his back leg, the tip scrapes sparks from the floor
        push: right foot                          # what moves the body: a foot, gravity, or the momentum of the beat before
        weight: [0.5, 0.15]                       # over the back foot 0, over the front foot 1, from and to
        chest: [30, 80]                           # degrees, plus with the right shoulder back, minus with it in front
        blade: [low right, back right]            # high, level or low, and right, front or left; back when it lies behind him
        movement: {said: "A person ..."}            # a prompt for the movement model, or {drawn: [pose, ...]}
        camera: low and close, drifting in
        effects: [sparks on the floor]            # or: none, with `because`
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import yaml

from .schemas import ManifestError, plain_name

KINDS = ("load", "travel", "blow", "leap", "land", "hold", "exit")
NEEDS = ("name", "kind", "seconds", "sees", "push", "weight", "chest", "blade", "movement", "camera", "effects")
OPTIONAL = {"because", "hits", "ground"}
TOP = {"version", "id", "name", "intent", "only_him", "studied", "replaces", "dropped", "hand", "beats", "endings"}


def counts(play: Dict[str, Any]) -> Dict[str, int]:
    """How rich a finished play is: camera set-ups and effects."""
    t = play["tracks"]
    return {"camera set-ups": sum("eye" in e or "distance" in e for e in t.get("camera") or []), "effects": len(t.get("vfx") or [])}


def poorer(new: Dict[str, Any], old: Dict[str, Any]) -> List[str]:
    a, b = counts(new), counts(old)
    return ["%s: %d, and the version before had %d. What nobody complained about stays" % (k, a[k], b[k]) for k in a if a[k] < 0.7 * b[k]]


def check(m: Dict[str, Any], hand: str = "right") -> List[str]:
    """What is wrong with a plan, beat by beat."""
    out: List[str] = []
    for k in ("intent", "only_him", "studied", "beats"):
        if not m.get(k):
            out.append("%s is missing" % k)
    side = 1 if m.get("hand", hand) == "right" else -1
    beats = m.get("beats") or []
    for i, b in enumerate(beats):
        at = "beat %d (%s)" % (i + 1, b.get("name", "no name"))
        lacking = [k for k in NEEDS if k not in b or b[k] in (None, "", [])]
        if lacking:
            out.append("%s: say %s" % (at, ", ".join(lacking)))
            continue
        if b["kind"] not in KINDS:
            out.append("%s: kind is one of %s" % (at, ", ".join(KINDS)))
            continue
        before = beats[i - 1] if i and all(k in beats[i - 1] for k in NEEDS) else None
        after = beats[i + 1] if i + 1 < len(beats) else None
        push, w, c = str(b["push"]).lower(), b["weight"], [side * float(x) for x in b["chest"]]
        blade = [str(x).lower() for x in b["blade"]]
        if b["effects"] == "none" and not b.get("because"):
            out.append("%s: no effects needs a because" % at)
        if not any(x in push for x in ("foot", "feet", "gravity", "momentum")):
            out.append("%s: push names what moves the body: a foot, gravity, or the momentum of the beat before" % at)
        if before:
            if abs(side * float(before["chest"][1]) - c[0]) > 15:
                out.append("%s: the chest starts at %d degrees and the beat before left it at %d. A body does not jump there" % (at, b["chest"][0], before["chest"][1]))
            if str(before["blade"][1]).lower() != blade[0]:
                out.append("%s: the blade starts '%s' and the beat before left it '%s'" % (at, b["blade"][0], before["blade"][1]))
            if abs(float(before["weight"][1]) - float(w[0])) > 0.2 and before["kind"] != "leap":
                out.append("%s: the weight starts at %.2f and the beat before left it at %.2f" % (at, w[0], before["weight"][1]))
        for word, turned in zip(blade, c):                    # the arm hangs on the chest
            # Keep cumulative yaw for travel, but compare anatomical sides modulo a turn.
            turned = (turned + 180) % 360 - 180
            if ("right" in word and turned * side < -30) or ("left" in word and turned * side > 30):
                out.append("%s: the blade is %s while the chest is turned the other way (%d): the sword arm would be behind his own back" % (at, word, turned))
        if b["kind"] == "blow":
            if abs(c[1] - c[0]) < 60:
                out.append("%s: the chest turns %d degrees in a blow; recorded blows turn it 60 to 190" % (at, abs(c[1] - c[0])))
            if not before or before["kind"] not in ("load", "leap", "blow"):
                out.append("%s: a blow comes out of a load, a leap or the blow before it" % at)
            if abs(float(w[1]) - float(w[0])) < 0.2 and "gravity" not in push:
                out.append("%s: the weight does not move, so nothing is behind the blow" % at)
        if b["kind"] in ("leap", "travel", "exit") and not (before and before["kind"] in ("load", "land", "blow", "hold")):
            out.append("%s: nobody sets off from standing at full speed: put a load before it" % at)
        if b["kind"] in ("leap", "exit") and "foot" not in push and "feet" not in push:
            out.append("%s: which foot pushes off?" % at)
        if b["kind"] == "leap" and not (after and after.get("kind") in ("land", "blow")):
            out.append("%s: what goes up comes down: a land, or a blow that lands, follows a leap" % at)
    kinds = [b.get("kind") for b in beats]
    if beats and "hold" not in kinds:
        out.append("nothing ever stops: give the moment after the last blow a hold, or it feels rushed")
    if beats and len({str(b.get("camera")) for b in beats}) < min(3, len(beats)):
        out.append("one camera for the whole skill looks cheap: plan at least three")
    return out


def load(path: str) -> Dict[str, Any]:
    m = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if m.get("version") != 1 or not m.get("id"):
        raise ManifestError("%s: needs version: 1 and an id" % Path(path).name)
    plain_name(m["id"], Path(path).name)
    for k in set(m) - TOP:
        raise ManifestError("%s: unknown field '%s'" % (Path(path).name, k))
    for i, b in enumerate(m.get("beats") or []):
        for k in set(b) - set(NEEDS) - OPTIONAL:
            raise ManifestError("%s: beat %d: unknown field '%s'" % (Path(path).name, i + 1, k))
    return m


def told(m: Dict[str, Any]) -> str:
    """The plan as one reads it to someone."""
    t, out = 0.0, [m.get("intent", ""), ""]
    for i, b in enumerate(m["beats"]):
        fx = b["effects"] if isinstance(b["effects"], str) else ", ".join(b["effects"])
        out.append("%d. %s, %.2f to %.2f s: %s\n     pushed by %s; camera: %s; effects: %s" % (i + 1, b["name"], t, t + b["seconds"], b["sees"], b["push"], b["camera"], fx))
        t += float(b["seconds"])
    return "\n".join(out + ["", "%.1f seconds" % t])
