# SPDX-License-Identifier: MPL-2.0
"""Ambient scene schedule vocabulary for local authors."""
import json

RANGES = {"first_ticks": [150, 360], "gap_ticks": [150, 480], "rest_ticks": [360, 840]}
ACTIONS = ("look_left", "look_right", "shift_weight", "adjust_grip", "stretch", "nod",
           "raise_hand", "present_palm")
ACTION_ENTRY_TERMS = {
    "action": "required action name from actions",
    "weight": [1, 1000],
    "cooldown_ticks": [0, 36000],
    "defaults": {"weight": 1, "cooldown_ticks": 0},
}
TERMS = {"seed": [0, 2147483647], "max_active": [1, 32], "defaults": {**RANGES, "seed": 0, "max_active": 2},
         "range_ticks": [1, 36000], "actions": ACTIONS, "activities": ["sit", "stand", "walk"],
         "actors": "actor ID to 1..32 action names or {action, weight?, cooldown_ticks?} objects",
         "action_entry": ACTION_ENTRY_TERMS, "action_ticks": 270}


def _integer(x, lo, hi):
    return type(x) in (int, float) and lo <= x <= hi and x == int(x)


def _valid_action_entry(entry):
    if isinstance(entry, str):
        return entry in ACTIONS
    if not isinstance(entry, dict):
        return False
    if set(entry) - {"action", "weight", "cooldown_ticks"}:
        return False
    action = entry.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        return False
    if "weight" in entry and not _integer(entry["weight"], *ACTION_ENTRY_TERMS["weight"]):
        return False
    if "cooldown_ticks" in entry and not _integer(entry["cooldown_ticks"], *ACTION_ENTRY_TERMS["cooldown_ticks"]):
        return False
    return True


def check(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("actors"), dict) or not data["actors"]:
        raise ValueError("actors must be a nonempty map")
    unknown = set(data) - set(RANGES) - {"seed", "max_active", "actors"}
    if unknown:
        raise ValueError(f"unknown ambient fields {sorted(unknown)}")
    for key in ("seed", "max_active"):
        if key in data and not _integer(data[key], *TERMS[key]):
            raise ValueError(f"invalid {key}")
    for key in RANGES:
        if key in data:
            pair = data[key]
            if not (isinstance(pair, list) and len(pair) == 2 and
                    all(_integer(x, *TERMS["range_ticks"]) for x in pair) and pair[0] <= pair[1]):
                raise ValueError(f"{key} requires an ordered pair in 1..36000")
    for actor, actions in data["actors"].items():
        if not actor.strip() or not isinstance(actions, list) or not 1 <= len(actions) <= 32:
            raise ValueError(f"invalid actor or action count for {actor!r}")
        if any(not _valid_action_entry(action) for action in actions):
            raise ValueError(f"invalid action for {actor!r}")
    return {"ok": True}


ROUTE_TERMS = {"poses": TERMS["activities"], "actions": ACTIONS, "ticks": [1, 36000],
               "action_ticks": 270, "cue": "optional host event name at step start",
               "anchor": "named transform supplied by the host for each pose"}


def check_route(path):
    steps = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(steps, list) or not steps:
        raise ValueError("route requires a nonempty list")
    anchors = set()
    for i, step in enumerate(steps):
        if not isinstance(step, dict) or set(step) - {"pose", "anchor", "action", "ticks", "cue"}:
            raise ValueError(f"invalid route step {i}")
        if not _integer(step.get("ticks"), 1, 36000) or not isinstance(step.get("cue", ""), str):
            raise ValueError(f"invalid ticks or cue at step {i}")
        if "action" in step:
            if ("pose" in step or "anchor" in step or step["action"] not in ACTIONS
                    or step["ticks"] != ROUTE_TERMS["action_ticks"]):
                raise ValueError(f"invalid action at step {i}")
        else:
            if (step.get("pose") not in TERMS["activities"] or not isinstance(step.get("anchor"), str)
                    or not step["anchor"].strip()):
                raise ValueError(f"invalid pose or anchor at step {i}")
            anchors.add(step["anchor"])
    return {"ok": True, "anchors": sorted(anchors)}

PRESENTATION_TERMS = {
    "actor": "configured humanoid slot",
    "beats": "ordered nonempty list of mode, ticks and optional speech, gaze, drink or handoff",
    "mode": ["inspect", "reveal", "offer"],
    "ticks": [1, 36000],
    "speech": "ordered cues with relative tick and mix of expression names to weights in [0,1]",
    "gaze": "camera or another configured slot, requires speech",
    "drink": "held prop ID, minimum four ticks",
    "handoff": "held prop ID, requires receiver slot and four ticks, excludes drink",
}


def check_presentation(path):
    def name(value):
        return isinstance(value, str) and bool(value.strip())

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"actor", "beats"} or not name(data["actor"]):
        raise ValueError("expected actor and beats")
    if not isinstance(data["beats"], list) or not data["beats"]:
        raise ValueError("expected a nonempty beat list")
    total = 0
    for i, beat in enumerate(data["beats"]):
        if not isinstance(beat, dict) or set(beat) - {"mode", "ticks", "speech", "gaze", "drink", "handoff", "receiver"}:
            raise ValueError(f"invalid beat {i}")
        ticks = beat.get("ticks")
        if beat.get("mode") not in PRESENTATION_TERMS["mode"] or not _integer(ticks, 1, 36000):
            raise ValueError(f"invalid mode or duration at beat {i}")
        total += int(ticks)
        if "gaze" in beat and ("speech" not in beat or not name(beat["gaze"]) or beat["gaze"] == data["actor"]):
            raise ValueError(f"invalid gaze at beat {i}")
        if "speech" in beat:
            if not isinstance(beat["speech"], list) or not beat["speech"]:
                raise ValueError(f"empty speech at beat {i}")
            last = -1
            for cue in beat["speech"]:
                if (not isinstance(cue, dict) or set(cue) != {"tick", "mix"}
                        or not _integer(cue["tick"], last+1, ticks-1)):
                    raise ValueError(f"invalid speech timing at beat {i}")
                last = cue["tick"]
                mix = cue["mix"]
                if not isinstance(mix, dict) or not mix or not all(
                        name(k) and type(v) in (float, int) and 0 <= v <= 1 for k, v in mix.items()):
                    raise ValueError(f"invalid expression mix at beat {i}")
        if ("handoff" in beat) != ("receiver" in beat) or ("handoff" in beat and "drink" in beat):
            raise ValueError(f"invalid handoff at beat {i}")
        if "receiver" in beat and (not name(beat["receiver"]) or beat["receiver"] == data["actor"]):
            raise ValueError(f"invalid receiver at beat {i}")
        for key in ("drink", "handoff"):
            if key in beat and (ticks < 4 or not name(beat[key])):
                raise ValueError(f"invalid {key} at beat {i}")
    return {"ok": True, "ticks": total, "actor": data["actor"]}
