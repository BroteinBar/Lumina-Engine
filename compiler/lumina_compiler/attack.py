# SPDX-License-Identifier: MPL-2.0
"""A hero's own attack from a short recipe: key poses drawn from its artwork, movement between them, and a playable skill.

    poses   what the hero looks like at each moment, in words      -> pictures (image model, the hero's LoRA)
    moves   a gather and a strike, or one held pose                -> clips (pose reader + motion model, `rest: t_pose`)
    beats   vanish / cut / finish, in order                        -> choreography: placing, timing, hits, camera, effects

Placing is worked out from the movement itself: where the blade passes chest height decides how far off the hero stands
and on which tick the hit lands. Every number it chooses can be set in the beat instead."""
from __future__ import annotations

import io
import hashlib
import copy
import json
import re
import shlex
import signal
import subprocess
import threading
from pathlib import Path
from typing import Iterable, Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import yaml
from PIL import Image, ImageDraw

from .schemas import ManifestError, plain_name

FPS, CHEST = 30, 1.08
STANCE, GATHER, READY, STRIKE, REST, END = 0, 14, 18, 25, 38, 43            # source frames of a gather-and-strike move
SWINGS = {"up": [0, 0, 80], "down": [180, 0, 95], "across": [66, 0, 0], "thrust": [0, 80, 0]}
PROMPT = ("the same person as in picture 1 with the same face, hair, clothes, gloves and shoes, in a new, extremely dynamic action pose with a "
          "strong curved line of action, like a key frame from a high end fighting anime. Full body from head to feet, seen from the side, facing "
          "the right edge of the picture, both feet, both hands and both knees clearly visible. %s%s Anime game character art, clean line art, cel "
          "shading, plain flat light grey background, no effects, no text.")
AHEAD = "The face is in profile, eyes fixed straight ahead on an enemy beyond the right edge of the picture, never looking at the viewer. "
NEVER = "looking at viewer, face turned to the camera, cropped, extra arms, extra weapon, second person, stiff pose, front view"
MOVE_KEYS = {"stride", "pose_offsets", "told", "ends", "arms", "gather", "strike", "hold", "words", "gather_up", "strike_up", "forward", "sequence", "take", "plant", "blade", "two_hands", "back", "swings", "said", "join", "manner", "seed", "after", "faces", "grip_at", "hands_apart", "fists_turned", "leans", "breathes"}
BEAT_KEYS = {"rising", "together", "narrow", "hand_at", "stands", "air", "twist", "spread", "flip", "lean", "clear", "grip", "high", "stand", "bow", "hand", "name", "kind", "seconds", "say", "to", "facing", "keep", "takes", "loop", "into", "begins"}
MANNERS = {"heavy": 1.0, "light": -0.6}
STEP_KEYS = {"pose", "at", "hold", "up", "forward", "plant", "weight", "aside", "turn"}
CUT_KEYS = {"do", "move", "from", "through", "swing", "gather", "strike", "after", "gap", "depth", "hitstop", "strength", "knockback", "reaction", "turn", "wound", "hand"}
PERFORM_KEYS = {"do", "move", "cues", "watch", "heading"}
CUE_KEYS = {"at", "plus", "show", "throw", "to", "lands", "hops", "height", "hit", "face", "of", "weight", "where", "shake", "turn"}
FINISH_KEYS = {"do", "move", "turn", "wait", "free_hand", "fingers", "after", "strength", "knockback", "reaction"}


class _Plain(yaml.SafeDumper):
    """Every value written out: the runtime's own reader knows no `&this` / `*this` references."""
    def ignore_aliases(self, data):
        return True


def level_gaze(path: Path, up: float = 3.0, down: float = -22.0, give: float = 0.15) -> None:
    """Whoever looks ahead looks at an enemy of about their own height. Drawn heads are read with the chin 15 to 20 degrees too
    high, more when the back arches, and a calm killer then stares at the sky. What goes past the limits is mostly taken out,
    shared by neck and head."""
    from scipy.spatial.transform import Rotation as R
    m = json.loads(path.read_text())
    b, before = m["bones"], None
    if "head" not in b or "neck" not in b:
        return
    for k in ("hips", "spine", "chest", "upperChest"):
        if k in b:
            q = R.from_quat(np.array(b[k]))
            before = q if before is None else before * q
    neck, head = R.from_quat(np.array(b["neck"])), R.from_quat(np.array(b["head"]))
    before = before if before is not None else R.identity(len(b["neck"]))
    look = (before * neck * head).apply([0, 0, 1])
    pitch = np.degrees(np.arcsin(np.clip(look[:, 1], -1, 1)))
    held = np.clip(pitch, down, up)
    turn = np.radians((pitch - held) * (1 - give))
    side = np.cross([0, 1, 0], look)
    side /= np.linalg.norm(side, axis=1, keepdims=True) + 1e-9       # turning about it by a positive angle lowers the chin
    part = lambda share: R.from_rotvec(side * (turn * share)[:, None])
    neck2 = before.inv() * part(0.45) * before * neck
    base = before * neck2
    head2 = base.inv() * part(0.55) * base * head
    for k, q in (("neck", neck2), ("head", head2)):
        v = q.as_quat()
        for i in range(1, len(v)):                            # neighbours on the same side, or blending takes the long way round
            if v[i] @ v[i - 1] < 0:
                v[i] = -v[i]
        b[k] = [[round(float(x), 5) for x in r] for r in v]
    path.write_text(json.dumps(m))


def eased(q, limit: float):
    """Rotations held to `limit` degrees: free up to half of it, then ever stiffer, so there is no jolt where it stops."""
    from scipy.spatial.transform import Rotation as R
    v = q.as_rotvec(degrees=True)
    a = np.linalg.norm(v, axis=1, keepdims=True)
    half = limit / 2
    return R.from_rotvec(v / np.maximum(a, 1e-9) * np.where(a < half, a, half + half * np.tanh((a - half) / half)), degrees=True)


def written(q) -> List[List[float]]:
    v = q.as_quat()
    for i in range(1, len(v)):                                # neighbours on the same side, or blending takes the long way round
        if v[i] @ v[i - 1] < 0:
            v[i] = -v[i]
    return [[round(float(x), 5) for x in r] for r in v]


def stiff_shell(clip: Dict[str, Any], most: float, hinge: float = 0.6, back: float = 8.0) -> None:
    """A back in a breastplate does not curl: it bends `most` degrees, still turns freely, and `hinge` of what is left over is bent at the hips. The legs stay as they stand."""
    from scipy.spatial.transform import Rotation as R
    b = clip["bones"]
    if any(k not in b for k in ("hips", "spine", "chest")):
        return
    q = {k: R.from_quat(np.array(b[k])) for k in ("hips", "spine", "chest", "leftUpperLeg", "rightUpperLeg") if k in b}
    trunk = q["spine"] * q["chest"]
    v = trunk.as_quat() * [0, 1, 0, 1]
    v[np.linalg.norm(v, axis=1) < 1e-6] = [0, 0, 0, 1]
    twist = R.from_quat(v)
    bend = trunk * twist.inv()
    kept = eased(bend, most)
    over = R.from_rotvec((bend * kept.inv()).as_rotvec() * hinge)
    half = R.from_rotvec((kept * twist).as_rotvec() / 2)
    hips = q["hips"] * over
    # nor does he hang back on his heels from what he carries: past `back` degrees his hips come upright again
    tall, ahead = hips.apply([0, 1, 0]), hips.apply([0, 0, 1]) * [1, 0, 1]
    ahead /= np.linalg.norm(ahead, axis=1, keepdims=True) + 1e-9
    lean = np.degrees(np.arctan2(-(tall * ahead).sum(1), tall[:, 1]))      # above zero: backwards
    much = np.where(lean > back / 2, lean - back / 2 - back / 2 * np.tanh((lean - back / 2) / (back / 2)), 0.0)
    hips = R.from_rotvec(np.cross([0, 1, 0], ahead) * np.radians(much)[:, None]) * hips
    b["hips"], b["spine"], b["chest"] = written(hips), written(half), written(half)
    for k in ("leftUpperLeg", "rightUpperLeg"):
        if k in q:
            b[k] = written(hips.inv() * q["hips"] * q[k])


def lean_as_said(clip: Dict[str, Any], leans: Sequence[Sequence[float]]) -> None:
    """How far the hips tip forward, in degrees by the second (`leans` of a move), from its first entry to its last. A man who walks backward with a weight held out before him
    leans back against it, and so do the people a movement model learned from; it looks as if he fell. The legs stay as they stand."""
    from scipy.interpolate import PchipInterpolator
    from scipy.spatial.transform import Rotation as R
    b, t = clip["bones"], np.arange(int(clip["frame_count"])) / float(clip["fps"])
    hips = R.from_quat(np.array(b["hips"]))
    tall, ahead = hips.apply([0, 1, 0]), hips.apply([0, 0, 1]) * [1, 0, 1]
    ahead /= np.linalg.norm(ahead, axis=1, keepdims=True) + 1e-9
    now = np.degrees(np.arctan2((tall * ahead).sum(1), tall[:, 1]))
    e = np.array(leans, float)
    want = PchipInterpolator(e[:, 0], e[:, 1])(np.clip(t, e[0, 0], e[-1, 0])) if len(e) > 1 else np.full(len(t), e[0, 1])
    part = np.clip(np.minimum((t - e[0, 0]) / 0.4 + 1, (e[-1, 0] - t) / 0.4 + 1), 0, 1)
    part = part * part * (3 - 2 * part)
    turned = R.from_rotvec(np.cross([0, 1, 0], ahead) * np.radians((want - now) * part)[:, None]) * hips
    b["hips"] = written(turned)
    for k in ("leftUpperLeg", "rightUpperLeg"):
        if k in b:
            b[k] = written(turned.inv() * hips * R.from_quat(np.array(b[k])))


def breathe(clip: Dict[str, Any], degrees: float) -> None:
    """A wait in which he only breathes (`breathes` of a move): the clip's first frame held, the chest opening by `degrees` once in every 3.5 seconds or so.
    A movement model's idle shifts his weight and turns his trunk by 40 degrees; with both hands on something that stands still, he seems to wriggle about it."""
    from scipy.spatial.transform import Rotation as R
    n = int(clip["frame_count"])
    b = clip["bones"]
    for k in b:
        b[k] = [list(b[k][0]) for _ in range(n)]
    for k, rows in (clip.get("feet") or {}).items():
        clip["feet"][k] = [list(rows[0]) for _ in range(n)]
    breaths = max(1, round((n - 1) / float(clip["fps"]) / 3.5))
    u = np.arange(n) / max(n - 1, 1) * breaths % 1.0
    full = np.where(u < 0.42, 0.5 - 0.5 * np.cos(np.pi * u / 0.42), 0.5 + 0.5 * np.cos(np.pi * (u - 0.42) / 0.58))      # in quicker than out
    part = {"spine": ("x", -0.35), "chest": ("x", -0.65), "neck": ("x", 0.35), "head": ("x", 0.4), "leftShoulder": ("z", 0.8), "rightShoulder": ("z", -0.8)}
    for k, (axis, share) in part.items():                     # the head stays level, the shoulders rise
        if k in b:
            b[k] = written(R.from_quat(np.array(b[k])) * R.from_euler(axis, share * degrees * full, degrees=True))
    clip["root"] = [[clip["root"][0][0], round(clip["root"][0][1] + 0.0025 * degrees * s, 5), clip["root"][0][2]] for s in full]


def stiff_collar(clip: Dict[str, Any], most: float) -> None:
    """A neck in a steel collar bends `most` degrees and no more: a freely moving one leaves the collar gaping behind it, and the head sinks out of sight.
    The head makes up for it as far as it can (twice as much), so he still looks where he looked."""
    from scipy.spatial.transform import Rotation as R
    b = clip["bones"]
    if "neck" not in b or "head" not in b:
        return
    neck, head = R.from_quat(np.array(b["neck"])), R.from_quat(np.array(b["head"]))
    both, neck2 = eased(neck * head, 2.0 * most), eased(neck, most)
    b["neck"], b["head"] = written(neck2), written(neck2.inv() * both)


def limit_bend(path: Path, most: float) -> None:
    """No movement bends the back farther forward than `most` degrees, spine and chest together; what lies near the limit is eased into it. For a body with
    a long neck, which goes on with the curve and ends up looking at its own feet. Its eyes are then brought ahead."""
    from scipy.spatial.transform import Rotation as R
    m = json.loads(path.read_text())
    b = m["bones"]
    chain = [k for k in ("spine", "chest", "upperChest") if k in b]
    if not chain:
        return
    q = {k: np.array(b[k]) for k in chain}
    bent = {k: 2 * np.degrees(np.arctan2(v[:, 0] * np.sign(v[:, 3] + 1e-12), np.abs(v[:, 3]))) for k, v in q.items()}
    total = sum(bent.values())
    soft = 0.6 * most
    held = np.where(total > soft, soft + (most - soft) * np.tanh((total - soft) / (most - soft)), total)
    for k in chain:
        share = np.where(total > soft, bent[k] / np.where(np.abs(total) > 1e-6, total, 1.0), 0.0)
        v = (R.from_rotvec(np.radians((held - total) * share)[:, None] * np.array([[1.0, 0.0, 0.0]])) * R.from_quat(q[k])).as_quat()
        for i in range(1, len(v)):
            if v[i] @ v[i - 1] < 0:
                v[i] = -v[i]
        b[k] = [[round(float(x), 5) for x in r] for r in v]
    path.write_text(json.dumps(m))
    level_gaze(path, down=-8.0, give=0.1)


# ------------------------------------------------------------------------------------------- recipe

def read_look(path: Path, seen: Tuple[Path, ...] = ()) -> Dict[str, Any]:
    """A look file. `like: other.look.yaml` starts from another one: what this file says replaces that file's entry."""
    path = path.resolve()
    if path in seen:
        raise ManifestError("look: %s is `like` itself" % path.name)
    if not path.is_file():
        raise ManifestError("look: no file at %s" % path)
    own = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    base = own.pop("like", None)
    return {**(read_look(path.parent / base, seen + (path,)) if base else {}), **own}


def apply_pose_offsets(clip, offsets):
    """Parent-space rotation vectors in degrees, optionally released over source frames."""
    from scipy.spatial.transform import Rotation
    for bone, spec in offsets.items():
        if bone not in clip["bones"]:
            raise ManifestError(f"pose_offsets: missing bone {bone}")
        q = Rotation.from_quat(clip["bones"][bone])
        strength = np.ones(len(q))
        if "release" in spec:
            start, end = spec["release"]
            if end >= len(q):
                raise ManifestError(f"pose_offsets.{bone}.release ends outside the clip")
            t = np.clip((np.arange(len(q)) - start) / (end - start), 0, 1)
            strength = 1 - t * t * (3 - 2 * t)
        delta = Rotation.from_rotvec(strength[:, None] * np.radians(spec["degrees"]))
        clip["bones"][bone] = (delta * q).as_quat().round(6).tolist()


def load(path: str) -> Dict[str, Any]:
    where = Path(path)
    if not where.is_file():
        raise ManifestError("no attack recipe at %s" % path)
    m = yaml.safe_load(where.read_text(encoding="utf-8")) or {}
    name = where.name

    def bad(text):
        raise ManifestError("%s: %s" % (name, text))
    if m.get("version") != 1 or not m.get("id"):
        bad("needs version: 1 and an id")
    for k in (m["id"], *(m.get("moves") or {}), *(m.get("poses") or {})):
        plain_name(k, name)
    for k in set(m) - {"version", "id", "name", "hero", "weapon", "look", "poses", "moves", "beats", "distance", "fights_from"}:
        bad("unknown field '%s'" % k)
    hero = m.get("hero") or {}
    told = bool(m.get("moves")) and all(isinstance(v, dict) and isinstance(v.get("said"), list) for v in m["moves"].values())
    if not hero.get("stance") and not told:
        bad("hero.stance must name a full-body picture of the hero standing")
    hero["stance"] = str((where.parent / hero["stance"]).resolve()) if hero.get("stance") else ""     # told in words alone, a movement is nobody's in particular
    if "plate" in hero and not (isinstance(hero["plate"], (int, float)) and 5 <= hero["plate"] <= 60):
        bad("hero.plate: how many degrees the back can bend in it, 5 to 60")
    if "collar" in hero and not (isinstance(hero["collar"], (int, float)) and 3 <= hero["collar"] <= 60):
        bad("hero.collar: how many degrees the neck can bend in it, 3 to 60")
    if hero["stance"] and not Path(hero["stance"]).is_file():
        bad("hero.stance: no picture at %s" % hero["stance"])
    if "bends" in hero and not (isinstance(hero["bends"], (int, float)) and 10 <= hero["bends"] <= 90):
        bad("hero.bends: how many degrees the back may bend forward, 10 to 90")
    poses, moves, beats = m.get("poses") or {}, m.get("moves") or {}, m.get("beats") or []
    # a file of reactions has moves told in words alone: no poses, nothing staged
    m["poses"], m["beats"] = poses, beats
    m["only_moves"] = bool(moves) and not poses and not beats and all("told" in v or "said" in v for v in moves.values())
    if not m["only_moves"] and (not poses or not moves or not beats):
        bad("needs poses, moves and beats")
    for k, v in poses.items():                                # words, or {words, gaze}
        v = v if isinstance(v, dict) else {"words": v}
        if not v.get("words") or v.get("gaze", "ahead") not in ("ahead", "as_drawn") or set(v) - {"words", "gaze", "seen"}:
            bad("poses.%s: give it words, and gaze: ahead (the default) or as_drawn" % k)
        if "seen" in v and not (isinstance(v["seen"], (int, float)) and 0 <= v["seen"] <= 80):
            bad("poses.%s: seen is how far he is turned from facing us toward the picture's right, 0 to 80 degrees; leave it out for a side view" % k)
        poses[k] = {"gaze": "ahead", **v}
    if "stance" in poses:
        bad("poses: 'stance' is the hero's own picture (hero.stance); pick another name")
    for k, v in moves.items():
        offsets = v.get("pose_offsets", {})
        if not isinstance(offsets, dict):
            bad(f"moves.{k}.pose_offsets must map bones to rotations")
        for bone, entry in offsets.items():
            at = f"moves.{k}.pose_offsets.{bone}"
            if bone not in {side + part for side in ("left", "right") for part in ("Shoulder", "UpperArm", "LowerArm", "Hand")}:
                bad(f"{at}: use a shoulder, arm or hand bone")
            if not isinstance(entry, dict) or set(entry) - {"degrees", "release"}:
                bad(f"{at}: expected degrees and optional release")
            angles = entry.get("degrees")
            if not isinstance(angles, list) or len(angles) != 3 or not all(type(x) in (int, float) and -180 <= x <= 180 for x in angles):
                bad(f"{at}.degrees needs three finite numbers from -180 to 180")
            if "release" in entry:
                span = entry["release"]
                if not isinstance(span, list) or len(span) != 2 or not all(type(x) is int for x in span) or not 0 <= span[0] < span[1]:
                    bad(f"{at}.release needs two increasing source frame indices")
        for x in set(v) - MOVE_KEYS:
            bad("moves.%s: unknown field '%s'" % (k, x))
        if ("hold" in v) + ("gather" in v and "strike" in v) + ("sequence" in v) + ("told" in v) + ("said" in v) != 1:
            bad("moves.%s: give it a gather and a strike pose, one pose to hold, a sequence of poses, told: seconds for words alone, or said: a prompt for every beat" % k)
        if "said" in v:
            if "after" in v and not (isinstance(v["after"], dict) and set(v["after"]) in ({"move", "second"}, {"move"}) and v["after"]["move"] in list(moves)[:list(moves).index(k)]
                                     and isinstance(v["said"][0], dict)):
                bad("moves.%s: after is {move, second}: a move told beat by beat, written before this one, and where to branch off it (its end, without a second)" % k)
            if v.get("manner") not in (None, *MANNERS):
                bad("moves.%s: manner is heavy or light" % k)
            if isinstance(v["said"], list) and v["said"] and all(isinstance(b, dict) for b in v["said"]):       # beat by beat
                for j, b in enumerate(v["said"]):
                    for x in set(b) - BEAT_KEYS:
                        bad("moves.%s.said[%d]: unknown field '%s'" % (k, j, x))
                    if b.get("kind") not in ("blow", "load", "leap", "hold", "exit", "walk", "run") or "seconds" not in b or not b.get("say"):
                        bad("moves.%s.said[%d]: needs kind (blow, load, leap, hold, exit, walk or run), seconds and say" % (k, j))
                    for x in ("lean", "clear", "grip", "high", "stand", "bow"):
                        if x in b and not (isinstance(b[x], (int, float)) and 0 <= b[x] <= 1.5):
                            bad("moves.%s.said[%d]: %s is a length in metres" % (k, j, x))
                    for x, most in (("rising", 1.5), ("together", 1.0), ("narrow", 1.0), ("stands", 1.2), ("air", 2.0), ("twist", 1440), ("spread", 1.0)):
                        if x in b and not (isinstance(b[x], (int, float)) and (abs(b[x]) if x == "twist" else b[x]) <= most and (x == "twist" or b[x] >= 0)):
                            bad("moves.%s.said[%d]: %s is a number up to %g" % (k, j, x, most))
                    if "hand_at" in b and not (isinstance(b["hand_at"], list) and len(b["hand_at"]) == 2 and all(isinstance(x, (int, float)) and abs(x) <= 1.2 for x in b["hand_at"])):
                        bad("moves.%s.said[%d]: hand_at is [ahead, up] of the hips, in metres" % (k, j))
                    if "twist" in b and b["twist"] % 360:
                        bad("moves.%s.said[%d]: a twist is whole turns (360, -360, 720): she has to land as she took off" % (k, j))
                    if "flip" in b and not (isinstance(b["flip"], (int, float)) and abs(b["flip"]) <= 1080):
                        bad("moves.%s.said[%d]: flip is in degrees, forward positive, -360 is one back flip" % (k, j))
                    if b.get("hand", "right") not in ("left", "right", "both"):
                        bad("moves.%s.said[%d]: hand is left, right or both" % (k, j))
                    for x in ("into", "begins"):
                        if x in b and not (isinstance(b[x], dict) and set(b[x]) <= {"move", "turned"} and b[x].get("move") in list(moves)[:list(moves).index(k)]):
                            bad("moves.%s.said[%d]: %s is {move, turned}: a move written before this one, whose first frames it %s" % (k, j, x, "ends in" if x == "into" else "waits in"))
                    if "begins" in b and "to" not in b:
                        bad("moves.%s.said[%d]: say `to`, the place he waits" % (k, j))
                    b["say"] = [b["say"]] if isinstance(b["say"], str) else b["say"]
                    b.setdefault("name", "%s %d" % (b["kind"], j + 1))
                    said_well([[b["seconds"], q] for q in b["say"]], "moves.%s.said[%d]" % (k, j), bad)
                v.setdefault("words", " ".join(b["say"][0] for b in v["said"]))
            else:
                said_well(v["said"], "moves.%s.said" % k, bad)
                v.setdefault("words", " ".join(str(b[1]) for b in v["said"]))
        if "told" in v and not (isinstance(v["told"], (int, float)) and 1 <= v["told"] <= 9.5 and v.get("ends", "stance") in ("stance", "free")):
            bad("moves.%s: told is 1 to 9.5 seconds, ends is stance or free (lying down, say)" % k)
        if "sequence" in v:                                   # a step may be a list, or say each thing by name
            for j, step in enumerate(v["sequence"]):
                if isinstance(step, dict):
                    for x in set(step) - STEP_KEYS:
                        bad("moves.%s.sequence[%d]: unknown field '%s'" % (k, j, x))
                    if "pose" not in step or "at" not in step:
                        bad("moves.%s.sequence[%d]: needs a pose and at: the second it is reached" % (k, j))
                    if step.get("plant") not in (None, "left", "right"):
                        bad("moves.%s.sequence[%d]: plant is the foot that stays where the step before left it, left or right" % (k, j))
                    if "plant" in step and ("forward" in step or "aside" in step):
                        bad("moves.%s.sequence[%d]: a planted foot already says where the body is; give plant, or forward and aside" % (k, j))
                    v["sequence"][j] = [step["pose"], step["at"], step.get("hold", 0), step.get("up", 0), {x: step[x] for x in ("forward", "plant", "weight", "aside", "turn") if x in step}]
                    if "turn" in step and not (isinstance(step["turn"], list) and len(step["turn"]) == 2 and all(abs(x) <= 120 for x in step["turn"])):
                        bad("moves.%s.sequence[%d]: turn is [hips, chest] in degrees, plus with the right shoulder back" % (k, j))
                    if not 0 <= step.get("weight", 0.5) <= 1:
                        bad("moves.%s.sequence[%d]: weight is where the hips are, 0 over the back foot, 1 over the front one" % (k, j))
        check_blade(v, "moves.%s" % k, bad)
        last = 0.0
        for step in v.get("sequence") or []:                  # [pose, second it is reached, seconds it is held, metres off the ground]
            if not (isinstance(step, list) and len(step) in (2, 3, 4, 5) and step[0] in poses and float(step[1]) >= last + 0.1):
                bad("moves.%s.sequence: each step is [pose, second, held seconds], in order and at least 0.1 s apart (at %s)" % (k, step))
            last = float(step[1]) + float((step + [0, 0])[2])
        if v.get("arms", "swing") not in ("swing", "whole"):
            bad("moves.%s: arms is swing (where they point) or whole (also how they are turned: for hands that meet, cross or touch something)" % k)
        for x in ("gather", "strike", "hold"):
            if x in v and v[x] not in poses:
                bad("moves.%s: no pose called '%s'" % (k, v[x]))
        if v.get("plant") not in (None, "left", "right"):
            bad("moves.%s: plant is the foot that never leaves its spot, left or right" % k)
        if not v.get("words"):
            bad("moves.%s: describe the movement in words" % k)
    for i, b in enumerate(beats):
        kind = b.get("do")
        if kind not in ("cut", "finish", "perform"):
            bad("beats[%d]: do must be cut or finish, or perform" % i)
        for x in set(b) - {"cut": CUT_KEYS, "finish": FINISH_KEYS, "perform": PERFORM_KEYS}[kind]:
            bad("beats[%d]: unknown field '%s'" % (i, x))
        if b.get("move") not in moves:
            bad("beats[%d]: no move called '%s'" % (i, b.get("move")))
        if kind == "perform":
            steps = [s[0] for s in moves[b["move"]].get("sequence") or []]
            if len(beats) != 1 or not steps:
                bad("beats[%d]: perform is the only beat, and its move is a sequence of poses" % i)
            if not isinstance(b.get("watch", 0), (int, float)) or not 0 <= b.get("watch", 0) <= 1:
                bad("beats[%d]: watch is how far the head follows the target, 0 to 1" % i)
            if not isinstance(b.get("heading", 0), (int, float)) or not -180 <= b.get("heading", 0) <= 180:
                bad("beats[%d]: heading is where the movement was drawn to go, in degrees to the hero's left" % i)
            for j, c in enumerate(b.get("cues") or []):
                for x in set(c) - CUE_KEYS:
                    bad("beats[%d].cues[%d]: unknown field '%s'" % (i, j, x))
                if not (c.get("at") in steps or isinstance(c.get("at"), (int, float))):
                    bad("beats[%d].cues[%d]: at must be a pose of the sequence or a time in seconds" % (i, j))
            continue
        if "told" in moves[b["move"]]:
            bad("beats[%d]: a move told in words has no known moment of contact; use it as a reaction" % i)
        if "sequence" in moves[b["move"]]:
            bad("beats[%d]: a sequence is performed, not used for a cut or a finish" % i)
        if (kind == "cut") == ("hold" in moves[b["move"]]):
            bad("beats[%d]: a cut needs a move with a strike, a finish one that holds a pose" % i)
        if b.get("swing", "across") not in SWINGS:
            bad("beats[%d]: swing must be one of %s" % (i, ", ".join(SWINGS)))
        if b.get("hand", "right") not in ("right", "left", "both"):
            bad("beats[%d]: hand must be right, left or both" % i)
        if b.get("hand", "right") != "right" and not (m.get("weapon") or {}).get("pair"):
            bad("beats[%d]: hand: %s needs a weapon with pair: true" % (i, b["hand"]))
        if b.get("from", "front") not in ("front", "behind"):
            bad("beats[%d]: from must be front or behind" % i)
        if kind == "finish" and i != len(beats) - 1:
            bad("beats[%d]: the finish comes last" % i)
    look = where.parent / m["look"] if m.get("look") else None
    if look is not None and not look.is_file():
        bad("look: no file at %s" % look)
    m["look"] = read_look(look) if look else {}
    m["weapon"] = {"words": "", "length": 0.34, "hand": "right", "pair": False, **(m.get("weapon") or {})}
    m["distance"] = float(m.get("distance", 2.2))
    return m


def said_well(beats: Any, where: str, bad: Callable[[str], None]) -> None:
    """`said: [[seconds, "A person ..."], ...]`. The movement model learned from recorded people, each clip described in one plain sentence; it follows
    sentences like those, and everything else blurs."""
    if not isinstance(beats, list) or not beats or not all(isinstance(b, list) and len(b) == 2 and isinstance(b[0], (int, float)) and isinstance(b[1], str) for b in beats):
        bad("%s: a list of [seconds, sentence]" % where)
    for t, text in beats:
        if not 0.5 <= t <= 9.5:
            bad("%s: %.1f s: a beat is 0.5 to 9.5 seconds" % (where, t))
        if not re.match(r"(A|An) ", text):
            bad("%s: begin with who it is, 'A person ...', 'An angry person ...', 'A videogame warrior ...': every beat is read by itself (at '%s')" % (where, text))
        if len(text.split()) > 24:
            bad("%s: %d words. One or two actions to a sentence; give the rest a beat of its own (at '%s')" % (where, len(text.split()), text))


def swings_of(clip: Dict[str, Any], hand: str = "right", least: float = 420.0) -> List[Dict[str, float]]:
    """The blows in a finished movement, by how fast the forearm turns: when each winds up, lands and comes to rest."""
    from scipy.signal import find_peaks
    from scipy.spatial.transform import Rotation as R
    from .motion_retargeter import PARENT
    b, fps = clip["bones"], float(clip["fps"])

    def world(name):
        own = R.from_quat(np.array(b[name]))
        return own if name == "hips" else world(PARENT[name]) * own
    arm = world(hand + "LowerArm").apply([1.0 if hand == "left" else -1.0, 0.0, 0.0])
    v = np.degrees(np.arccos(np.clip((arm[1:] * arm[:-1]).sum(1), -1, 1))) * fps
    v = np.convolve(v, [0.25, 0.5, 0.25], "same")
    out: List[Dict[str, float]] = []
    for p in find_peaks(v, height=max(least, 0.45 * v.max()), distance=int(0.45 * fps))[0]:
        a = e = int(p)
        while a > 0 and v[a] > 0.25 * v[p]:
            a -= 1
        while e < len(v) - 1 and v[e] > 0.25 * v[p]:
            e += 1
        wind = max(a / fps, out[-1]["hit"] + 0.05 if out else 0.0)
        out.append({"wind": round(float(wind), 3), "hit": round((int(p) + 1) / fps, 3), "done": round(max(e, int(p) + 3) / fps, 3)})
    return out


def natural(J: np.ndarray, names: Sequence[str], fps: float = FPS) -> Dict[str, float]:
    """Whether a body moved as bodies do: how fast it already goes in the first tenth of a second, how far its flights stray from an arc (metres),
    how far standing feet travel, and how fast the hands and how far the chest go. The first three count against a take, the others for it."""
    g = lambda k: J[:, list(names).index(k)]
    H, toes = g("Hips"), (g("LeftToeBase"), g("RightToeBase"))
    speed = np.linalg.norm(np.diff(H[:, [0, 2]], axis=0), axis=1) * fps
    low = [np.percentile(t[:, 1], 3) for t in toes]
    up = (toes[0][:, 1] > low[0] + 0.06) & (toes[1][:, 1] > low[1] + 0.06)
    stray, i = 0.0, 0
    while i < len(up):
        j = i
        while up[i] and j + 1 < len(up) and up[j + 1]:
            j += 1
        if j - i >= 4:
            t = np.arange(j - i + 1) / fps
            stray = max(stray, float(np.abs(H[i:j + 1, 1] - np.polyval(np.polyfit(t, H[i:j + 1, 1], 2), t)).max()))
        i = j + 1
    skate = sum(float(np.linalg.norm(np.diff(t[:, [0, 2]], axis=0), axis=1)[t[1:, 1] < l + 0.03].sum()) for t, l in zip(toes, low))
    d = g("LeftArm") - g("RightArm")
    return {"start": round(float(speed[:3].mean()), 2), "stray": round(stray, 3), "skate": round(skate, 2), "air": round(float(up.mean() * len(up) / fps), 2),
            "hand": round(float((np.linalg.norm(np.diff(g("RightHand") - H, axis=0), axis=1) * fps)[3:].max()), 1),
            "chest": round(float(np.ptp(np.degrees(np.unwrap(np.arctan2(d[:, 2], d[:, 0]))))))}


def check_blade(v: Dict[str, Any], where: str, bad: Callable[[str], None]) -> None:
    """`blade: [[second, [to his left, up, ahead]], ...]` and `two_hands: [[second, 0 to 1], ...]`: how a long weapon is carried through the move."""
    if v.get("swings") == "auto" and "said" in v:
        return
    if ("blade" in v or "two_hands" in v or "swings" in v) and "sequence" not in v and "said" not in v:
        bad("%s: blade, swings and two_hands go with a sequence" % where)
    if "blade" in v and "swings" in v and "said" not in v:
        bad("%s: give swings (the arm leads the blade) or blade (you say where it points), not both" % where)
    for j, e in enumerate(v.get("swings") or []):
        if not isinstance(e, dict) or set(e) - {"wind", "hit", "done", "ready", "after", "cocked"} or not {"wind", "hit", "done"} <= set(e) or not e["wind"] < e["hit"] < e["done"]:
            bad("%s.swings[%d]: needs wind, hit and done, in seconds and in that order" % (where, j))
    for x, what in (("faces", "[to his left, up, ahead]"), ("grip_at", "[to his left, up, ahead], how sure")):
        for a, e in zip([None] + list(v.get(x) or []), v.get(x) or []):
            if not (isinstance(e, list) and len(e) in (2, 3) and isinstance(e[1], list) and len(e[1]) == 3 and (len(e) == 2 or 0 <= e[2] <= 1)) or (a is not None and e[0] <= a[0]):
                bad("%s.%s: each entry is [second, %s], the seconds rising (at %s)" % (where, x, what, e))
    if "breathes" in v and not (isinstance(v["breathes"], (int, float)) and 0 < v["breathes"] <= 6):
        bad("%s.breathes: how far the chest opens with each breath, 0 to 6 degrees" % where)
    for x, low, high in (("hands_apart", 0.08, 1.0), ("leans", -30, 60)):
        for a, e in zip([None] + list(v.get(x) or []), v.get(x) or []):
            if not (isinstance(e, list) and len(e) == 2 and low <= e[1] <= high) or (a is not None and e[0] <= a[0]):
                bad("%s.%s: each entry is [second, %g to %g], the seconds rising (at %s)" % (where, x, low, high, e))
    for a, e in zip([None] + list(v.get("fists_turned") or []), v.get("fists_turned") or []):
        if not (isinstance(e, list) and len(e) == 3 and all(0 <= q <= 1 for q in e[1:])) or (a is not None and e[0] <= a[0]):
            bad("%s.fists_turned: each entry is [second, right, left], 0 for thumbs toward the head and 1 for away from it (at %s)" % (where, e))
    if any(x in v for x in ("faces", "grip_at", "hands_apart", "fists_turned")) and not v.get("two_hands"):
        bad("%s: faces, grip_at, hands_apart and fists_turned are for a weapon in two hands: give two_hands" % where)
    before = None
    for e in v.get("blade") or []:
        if not (isinstance(e, list) and len(e) == 2 and isinstance(e[1], list) and len(e[1]) == 3 and np.linalg.norm(e[1]) > 0.1):
            bad("%s.blade: each entry is [second, [to his left, up, ahead]] (at %s)" % (where, e))
        way = np.array(e[1], float) / np.linalg.norm(e[1])
        if before is not None:
            if e[0] <= before[0]:
                bad("%s.blade: the seconds must rise (at %s)" % (where, e))
            if way @ before[1] < np.cos(np.radians(150)):
                bad("%s.blade: from %.2f s to %.2f s it turns right round, and nothing says by which side: add where it points in between" % (where, before[0], e[0]))
        before = (e[0], way)
    for a, b in zip(v.get("two_hands") or [], (v.get("two_hands") or [])[1:]):
        if b[0] <= a[0]:
            bad("%s.two_hands: the seconds must rise" % where)


def held(v: Dict[str, Any], frames: int, fps: float = FPS, feet: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The blade's direction and the second hand's part in it, frame by frame. A smooth curve through the directions given, so that a blade
    picks up speed and slows down instead of turning corners. Before the first and after the last it is carried as the weapon says."""
    if not v.get("blade") and not v.get("two_hands"):
        return None
    from scipy.interpolate import PchipInterpolator
    t, out = np.arange(frames) / fps, {}
    if v.get("blade"):
        at = np.array([float(e[0]) for e in v["blade"]])
        way = np.array([np.array(e[1], float) / np.linalg.norm(e[1]) for e in v["blade"]])
        turned = np.r_[0.0, np.cumsum([np.arccos(np.clip(a @ b, -1, 1)) + 1e-6 for a, b in zip(way, way[1:])])]
        far = PchipInterpolator(at, turned)(np.clip(t, at[0], at[-1])) if len(at) > 1 else np.zeros(frames)
        rows = []
        for s, now in zip(far, t):
            i = int(np.clip(np.searchsorted(turned, s, "right") - 1, 0, max(len(at) - 2, 0)))
            if len(at) > 1:
                whole = turned[i + 1] - turned[i]
                u = (s - turned[i]) / whole
                d = (np.sin((1 - u) * whole) * way[i] + np.sin(u * whole) * way[i + 1]) / max(np.sin(whole), 1e-6) if whole > 1e-3 else way[i]
            else:
                d = way[0]
            sure = float(np.clip(min((now - at[0]) / 0.2 + 1, (at[-1] - now) / 0.2 + 1), 0, 1))
            rows.append([round(float(x), 4) for x in d / np.linalg.norm(d)] + [round(sure, 3)])
        out["blade"] = rows
    ease = lambda at, rows: PchipInterpolator(at, np.array(rows, float))(np.clip(t, at[0], at[-1])) if len(at) > 1 else np.repeat(np.array(rows, float), frames, 0)
    for x, name in (("faces", "face"), ("grip_at", "grip")):
        if v.get(x):
            at = [float(e[0]) for e in v[x]]
            rows = ease(at, [list(e[1]) + [float(e[2]) if len(e) == 3 else 1.0] for e in v[x]])
            if x == "faces":                                  # it sets in over a fifth of a second, as the blade does
                rows[:, 3] *= np.clip((t - at[0]) / 0.3 + 1, 0, 1)
            out[name] = [[round(float(q), 4) for q in r] for r in rows]
            if x == "grip_at" and feet:                       # said from between his feet at that second; there it stays, whatever they do next
                mid = (np.array(feet["left"], float) + np.array(feet["right"], float))[:, [0, 2]] / 2
                then = mid[np.clip(np.round(np.array(at) * fps).astype(int), 0, len(mid) - 1)]
                out["stay"] = [[round(float(q), 4) for q in r] for r in ease(at, then) - mid[:frames]]
    if v.get("fists_turned"):
        e = np.array(v["fists_turned"], float)
        out["turned"] = [[round(float(np.interp(s, e[:, 0], e[:, k])), 3) for k in (1, 2)] for s in t]
    if v.get("hands_apart"):
        out["apart"] = [round(float(r[0]), 4) for r in ease([float(e[0]) for e in v["hands_apart"]], [[e[1]] for e in v["hands_apart"]])]
    if v.get("two_hands"):
        e = np.array(v["two_hands"], float)
        out["two"] = [round(float(x), 3) for x in np.interp(t, e[:, 0], e[:, 1])]
    return out


def plan(move: Dict[str, Any]) -> Dict[str, Any]:
    """The key poses of a move and the frames they fall on. Every clip starts in the hero's stance, so heights are true."""
    keys = [{"pose": "stance", "frame": STANCE}]
    if "said" in move and isinstance(move["said"][0], dict):  # beat by beat, each from the best take of the one before
        return {"words": move["words"], "frames": 0, "keys": [], "beats": move["said"], "heavy": MANNERS.get(move.get("manner"), 0.0), "seed": int(move.get("seed", 0)), **({"after": move["after"]} if "after" in move else {})}
    if "said" in move:                                        # nothing is pinned: pins are what makes it a puppet
        return {"words": [b[1] for b in move["said"]], "frames": [int(round(float(b[0]) * FPS)) for b in move["said"]], "keys": [], "join": int(move.get("join", 8))}
    if "told" in move:                                        # the words say it all; only where it starts, and may end, is given
        end = int(round(float(move["told"]) * FPS))
        if move.get("ends", "stance") == "stance":
            keys.append({"pose": "stance", "frame": end})
        return {"words": move["words"], "frames": end + 2, "keys": keys}
    if "hold" in move:
        keys += [{"pose": move["hold"], "frame": 20}, {"pose": move["hold"], "frame": 46}]
        return {"words": move["words"], "frames": 50, "keys": keys}
    if "sequence" in move:                                    # one unbroken movement through every pose, from the stance and back
        for step in move["sequence"]:
            pose, at, held, up = (list(step) + [0, 0])[:4]
            f, extra = int(round(float(at) * FPS)), step[4] if len(step) > 4 else {}
            keys.append({"pose": pose, "frame": f, "up": float(up), **extra})
            if float(held) >= 0.1:                            # held: the same feet in the same places
                keys.append({"pose": pose, "frame": f + int(round(float(held) * FPS)), "up": float(up), **extra})
        end = keys[-1]["frame"] + int(round(float(move.get("back", 0.6)) * FPS))
        keys.append({"pose": "stance", "frame": end})
        if move.get("plant"):
            for q in keys:
                q["plant"] = move["plant"]
        return {"words": move["words"], "frames": end + 2, "keys": keys}
    ahead, g, s = float(move.get("forward", 0.18)), float(move.get("gather_up", 0)), float(move.get("strike_up", 0))
    keys += [{"pose": move["gather"], "frame": GATHER, "up": g}, {"pose": move["gather"], "frame": READY, "up": g * 1.05, "forward": -0.03},
             {"pose": move["strike"], "frame": STRIKE, "up": s, "forward": ahead},
             {"pose": move["strike"], "frame": REST, "up": s * 1.5, "forward": ahead * 1.3}]
    return {"words": move["words"], "frames": END + 1, "keys": keys}


# ------------------------------------------------------------------------------------------- pictures, movement

def draw(m: Dict[str, Any], out: Path, comfy_url: str, lora: Optional[Dict[str, Any]], seeds: int, log: Callable[[str], None]) -> Dict[str, Path]:
    """Every pose as a picture. A picture that exists is kept: delete one to have it drawn again, or put your own there."""
    from .forge.comfy import Comfy
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    comfy, ref, made = None, None, {}
    for k, words in m["poses"].items():
        made[k] = out / ("pose_%s.png" % k)
        if made[k].is_file():
            continue
        if comfy is None:
            art = Image.open(m["hero"]["stance"]).convert("RGB")
            side = max(art.size)
            page = Image.new("RGB", (side, side), art.getpixel((4, 4)))
            page.paste(art, ((side - art.width) // 2, (side - art.height) // 2))
            buf = io.BytesIO()
            page.save(buf, "PNG")
            comfy = Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
            ref = comfy.upload_image(buf.getvalue(), "lumina_attack_%s.png" % m["id"])
        held = m["weapon"]["words"]
        prompt = PROMPT % ("%s. " % held.rstrip(". ") if held else "", str(words["words"]).strip() + " " + (AHEAD if words["gaze"] == "ahead" else ""))
        never = NEVER
        if "seen" in words:
            prompt = prompt.replace("seen from the side, facing the right edge of the picture", "seen from the front, facing the viewer" if words["seen"] < 20
                                    else "seen three-quarter from the front, his body turned halfway toward the right edge of the picture").replace(AHEAD, AHEAD if words["seen"] >= 20 else "")
            never = ", ".join(x for x in NEVER.split(", ") if x not in ("front view", "face turned to the camera", "looking at viewer"))
        for seed in range(1, seeds + 1):
            data = comfy.run(workflow({"comfy": DEFAULTS["comfy"]}, ref, seed, prompt, never, lora))[0]
            (out / ("pose_%s_try%d.png" % (k, seed))).write_bytes(data)
            if seed == 1:
                made[k].write_bytes(data)
        log("[lumina] attack: drew %s" % k)
    if comfy is not None:
        comfy.free()
    return made


def leaning(all_moves: Dict[str, Any], anew: Iterable[str]) -> List[str]:
    """What leaves a move (`after`), runs into one (`into`) or waits in one (`begins`) is made from its poses. Made anew, a move takes these along, or
    the wait stands as the old attack began and the feet snap where the two meet."""
    leans = {k: ([v["after"]["move"]] if "after" in v else []) + [b[x]["move"] for b in v.get("said") or [] for x in ("into", "begins") if isinstance(b.get(x), dict)] for k, v in all_moves.items()}
    known, more = set(anew), True
    while more:
        more = {k for k in leans if k not in known and known.intersection(leans[k])}
        known |= more
    return [k for k in leans if k in known and k not in set(anew)]


def move(m: Dict[str, Any], pictures: Dict[str, Path], out: Path, cfg: Dict[str, Any], takes: int, log: Callable[[str], None]) -> None:
    """Movement for every move whose poses or words changed, made where the models are."""
    need = {"python", "pose_code", "pose_weights", "text_encoders", "checkpoints"}
    if need - set(cfg):
        raise ManifestError("draw-attack needs a `motion:` section in the generators file with %s" % ", ".join(sorted(need - set(cfg))))
    moves, plans, stamps = {}, {}, {}
    for k, v in m["moves"].items():
        p = plan(v)
        for q in p["keys"]:                                   # these two are done to the finished movement: changing them moves nothing anew
            q.pop("turn", None)
            q.pop("weight", None)
        stamp = json.dumps([p, takes, [[q, m["poses"][q]["gaze"], *([m["poses"][q]["seen"]] if "seen" in m["poses"][q] else []), hashlib.sha256((out / ("pose_%s.png" % q)).read_bytes()).hexdigest()[:16]] for q in sorted({x["pose"] for x in p["keys"]} - {"stance"})]])
        plans[k], stamps[k] = p, stamp
        old = out / ("%s.plan.json" % k)
        if not (old.is_file() and old.read_text() == stamp and all((out / ("%s_%d.npz" % (k, t))).is_file() for t in range(1, (1 if p.get("beats") else takes) + 1))):
            moves[k] = p
            v["_stamp"] = stamp
    for k in leaning(m["moves"], moves):
        moves[k], m["moves"][k]["_stamp"] = plans[k], stamps[k]
    moves = {k: moves[k] for k in m["moves"] if k in moves}
    given: List[str] = []
    for k in list(moves):                                     # a branch needs the move it leaves, a wait the one it begins in: sent along if made, made if not
        v = m["moves"][k]
        for j in ([v["after"]["move"]] if "after" in v else []) + [b[x]["move"] for b in moves[k].get("beats") or [] for x in ("into", "begins") if x in b]:
            if j not in moves and j not in given:
                if "G" in np.load(out / ("%s_1.npz" % j)).files:
                    given.append(j)
                else:
                    moves = {j: plan(m["moves"][j]), **moves}
                    m["moves"][j]["_stamp"] = (out / ("%s.plan.json" % j)).read_text()
    if not moves:
        return
    used = sorted({q["pose"] for p in moves.values() for q in p["keys"]})
    files = {q: (Path(m["hero"]["stance"]) if q == "stance" else pictures[q]) for q in used}
    job = {"models": {k: v for k, v in cfg.items() if k not in ("host", "python", "workdir")}, "takes": takes, "given": given, "moves": moves,
           "poses": {q: {"file": "in_%s.png" % q, **({"turned": float(m["hero"].get("turned", 20))} if q == "stance" else {"gaze": m["poses"][q]["gaze"], **({"turned": float(m["poses"][q]["seen"])} if "seen" in m["poses"][q] else {})})} for q in used}}
    for q, f in files.items():
        Image.open(f).convert("RGB").save(out / ("in_%s.png" % q))
    (out / "motion_job.json").write_text(json.dumps(job, indent=1))
    worker = Path(__file__).parent / "forge/workers/motion_worker.py"
    sent = [str(worker), str(worker.with_name("aloft.py")), str(worker.with_name("seam.py")), str(out / "motion_job.json")] + [str(out / ("in_%s.png" % q)) for q in used] + [str(out / ("%s_1.npz" % j)) for j in given]
    back = ["motion_report.json"] + ["%s_%d.%s" % (k, t, e) for k in moves for t in range(1, (1 if moves[k].get("beats") else takes) + 1) for e in ("bvh", "npz")] + ["%s.beats.json" % k for k in moves if moves[k].get("beats")]

    def run(cmd, cwd=None):
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
        if r.returncode != 0:
            said = r.stdout + "\n" + r.stderr
            (out / "motion.log").write_text(said)
            why = said[said.rfind("Traceback"):] if "Traceback" in said else said
            if "Traceback" not in said and r.returncode in (137, -9, 255):      # killed without a word
                why = ("it was stopped without an error of its own, which nearly always means the machine ran out of memory. The movement models "
                       "need about 16 GB of main memory for themselves: stop the image service there first, then run this again.")
            raise ManifestError("draw-attack: %s failed (all of it is in %s):\n%s" % (Path(cmd[0]).name, out / "motion.log", why.strip()[-900:]))
    from .drawn_hair import release
    release()
    log("[lumina] attack: moving %s (%d takes each)" % (", ".join(moves), takes))
    if cfg.get("host"):
        ssh, work = ["-F", "/dev/null", "-o", "BatchMode=yes"], "%s/%s" % (str(cfg.get("workdir", "/tmp/lumina_motion")).rstrip("/"), m["id"])
        run(["ssh", *ssh, cfg["host"], "mkdir -p " + shlex.quote(work)])
        run(["scp", "-q", *ssh, *sent, "%s:%s/" % (cfg["host"], work)])
        # -tt: cancel this command and the other machine stops too, instead of holding its card
        run(["ssh", "-tt", *ssh, cfg["host"], "cd %s && %s motion_worker.py motion_job.json" % (shlex.quote(work), shlex.quote(cfg["python"]))])
        run(["scp", "-q", *ssh, *("%s:%s/%s" % (cfg["host"], work, f) for f in back), str(out) + "/"])
    else:
        run([cfg["python"], str(worker), "motion_job.json"], cwd=str(out))
    off = json.loads((out / "motion_report.json").read_text())["pose_error_deg"]
    for k, v in off.items():
        if v > 6:
            log("[lumina] warning: attack: pose '%s' was read %.0f degrees off; look at its picture" % (k, v))
    for k in moves:
        (out / ("%s.plan.json" % k)).write_text(m["moves"][k].pop("_stamp"))


def rate(J: np.ndarray, names: Sequence[str], travels: bool = False) -> float:
    """How clean a take is, lower is better: feet that slide while they stand, joints that shake, a body through the floor."""
    ix = {n: i for i, n in enumerate(names)}
    feet = J[:, [ix["LeftToeBase"], ix["RightToeBase"]]]
    speed = np.linalg.norm(np.diff(feet, axis=0), axis=-1)
    slide = float(speed[feet[1:, :, 1] < 0.05].sum())
    body = J[:, [ix[n] for n in ("Hips", "Chest", "Head", "LeftHand", "RightHand", "LeftFoot", "RightFoot")]]
    shake = float(np.linalg.norm(np.diff(body, 3, axis=0), axis=-1).mean())
    # a foot that swings up to the hips is a kick, and nobody asked for one
    high = float(np.clip(J[:, [ix["LeftFoot"], ix["RightFoot"]], 1] - J[:, [ix["Hips"]], 1] + 0.30, 0, None).max())
    return slide + 4 * shake + 10 * float(np.clip(-J[..., 1] - 0.03, 0, None).max()) + (8 * high if travels else 0)


def reach(J: np.ndarray, names: Sequence[str], weapon: Dict[str, Any]) -> Dict[str, float]:
    """The moment the blade passes chest height in front of the body: which frame, how far ahead, how far to the side."""
    ix = {n: i for i, n in enumerate(names)}
    side = "Right" if weapon["hand"] == "right" else "Left"
    t = np.arange(READY, STRIKE + 0.01, 0.25)
    lo = np.minimum(t.astype(int), len(J) - 2)
    P = J[lo] + (J[lo + 1] - J[lo]) * (t - lo)[:, None, None]
    hand, elbow = P[:, ix[side + "Hand"]], P[:, ix[side + "ForeArm"]]
    way = (hand - elbow) / (np.linalg.norm(hand - elbow, axis=1, keepdims=True) + 1e-9)
    blade = hand + way * (0.08 + 0.55 * float(weapon["length"]))
    score = blade[:, 2] - 1.6 * np.abs(blade[:, 1] - CHEST)
    k = int(np.argmax(score))
    return {"frame": float(t[k]), "ahead": float(blade[k, 2]), "left": float(blade[k, 0]), "high": float(blade[k, 1])}


# ------------------------------------------------------------------------------------------- choreography

def perform(m: Dict[str, Any]) -> Dict[str, Any]:
    """The hero stays in sight through one movement, and things happen on cue: effects, something thrown, hits, faces."""
    look, b = m["look"], m["beats"][0]
    mv = m["moves"][b["move"]]
    frames = plan(mv)["frames"] - 1
    long = int(frames * 60 / FPS)
    when = {s[0]: float(s[1]) for s in reversed(mv["sequence"])}
    vfx, events, n = [], [], 0
    turns = [{"t": 0, "actor": "caster", "root": [0, 0, 0], "open": 1.0, "turn": 0}]
    faces = [{"t": 0, "actor": a, "expression": "neutral", "look_at": o} for a, o in (("caster", "target"), ("target", "caster"))]
    camera = [{"t": 0, "space": "neutral_25d", "distance": 6.4, "height": 0.98, "pitch_deg": -2, "fov": 25, "z_flatten": 0.4},
              {"t": 10, "space": "neutral_25d", "distance": 5.6, "height": 0.98, "pitch_deg": -2, "fov": 25, "z_flatten": 0.4, "blend_ticks": 40, "ease": "ease_in_out"}]

    def show(name, t, **kw):
        entries = look.get(name)
        if not entries:
            raise ManifestError("cue shows '%s', but the look file has no such event (it has: %s)" % (name, ", ".join(k for k in look if isinstance(look[k], list))))
        for e in entries:
            e = {"type": "effekseer", "facing": "none", **e}
            vfx.append({**e, **{k: v for k, v in kw.items() if k not in e or k == "travel"}, "t": max(0, int(t) + int(e.pop("delay", 0)))})
            vfx[-1].pop("delay", None)
    for c in b.get("cues") or []:
        t = int(round((when[c["at"]] if c["at"] in when else float(c["at"])) * 60)) + int(c.get("plus", 0))
        if c.get("show"):
            show(c["show"], t, at=c.get("where", "target.chest"))
        if c.get("throw"):
            ticks = max(4, int(round((float(c["lands"]) * 60 if "lands" in c else t + 40) - t)))
            show(c["throw"], t, at=c.get("where", "socket:blade_tip"), follow=False, duration=ticks + 40, stop_at=ticks,
                 travel={"to": c.get("to", "target.chest"), "ticks": ticks, "hops": int(c.get("hops", 0)), "height": float(c.get("height", 0.25))})
        if c.get("hit"):
            n += 1
            h = c["hit"] if isinstance(c["hit"], dict) else {}
            events.append({"t": t, "type": "hit_frame", "id": "hit_%d" % n, "source": "caster", "target": "target", "hit_index": n, "strength": float(h.get("strength", 1.0)),
                           "hitstop_ticks": int(h.get("hitstop", 0)), "target_reaction": h.get("reaction", "hit_heavy"), "knockback": float(h.get("knockback", 0.6)), "tags": ["spell"]})
        if c.get("face"):
            faces.append({"t": t, "actor": c.get("of", "caster"), "expression": c["face"], "weight": float(c.get("weight", 0.8)), "blend_ticks": 4})
        if "turn" in c:                                       # further round toward us (90 = facing the viewer)
            turns += [{"t": max(1, t - 10), "actor": "caster", "turn": turns[-1]["turn"]}, {"t": t, "actor": "caster", "turn": float(c["turn"]), "ease": "ease_in_out"}]
        if c.get("shake"):
            camera.append({"t": t, "shake": {"amp": float(c["shake"]), "decay_ticks": 14, "freq": 30}})
    faces += [{"t": long - 20, "actor": a, "expression": "neutral", "blend_ticks": 12} for a in ("caster", "target")]
    if b.get("watch"):                                        # a pose that looks ahead looks along the body, and the body stands open to us
        faces += [{"t": t, "actor": "caster", "watch": w} for t, w in ((0, 0.0), (14, float(b["watch"])), (long - 26, float(b["watch"])), (long - 4, 0.0))]
    camera.append({"t": long - 24, "space": "neutral_25d", "distance": 6.4, "height": 0.98, "pitch_deg": -2, "fov": 25, "z_flatten": 0.4, "blend_ticks": 24, "ease": "ease_in_out"})
    dim = float(look.get("backdrop_dim", 0.0))
    tint = {"backdrop_tint": look["backdrop_tint"]} if look.get("backdrop_tint") else {}
    turns += [{"t": long - 26, "actor": "caster", "turn": turns[-1]["turn"]}, {"t": long - 4, "actor": "caster", "turn": 0, "ease": "ease_in_out"}]
    tracks = {"timing": [{"t": 0, "pose_fps": 60}] + [{"t": e["t"], "pose_fps": 60, "hitstop_ticks": e["hitstop_ticks"]} for e in events if e["hitstop_ticks"]],
              "clips": [{"t": 0, "actor": "caster", "clip": "%s_%s" % (m["id"], b["move"]), "duration": long, "from": 0.0, "to": 1.0, "root_from": "clip", "blend_ticks": 6}],
              "pose": turns,
              "weapon": [{"t": 0, "actor": "caster", "grip_mode": "one_handed", "blade_trail": False}],
              "face": sorted(faces, key=lambda e: e["t"]), "camera": sorted(camera, key=lambda e: e["t"]),
              "lighting": [{"t": 0, "backdrop_dim": 0.0}, {"t": 8, "backdrop_dim": dim, **tint, "blend_ticks": 20}, {"t": long - 30, "backdrop_dim": 0.0, "blend_ticks": 24}],
              "vfx": sorted(vfx, key=lambda e: e["t"]), "cutin": [], "events": sorted(events, key=lambda e: e["t"])}
    last = mv["sequence"][-1]                                 # once the last pose has been held, ease into the hero's own idle
    ease = int(round((float(last[1]) + (float(last[2]) if len(last) > 2 else 0.0)) * 60))
    if "heading" in b:                                        # the whole body goes at the enemy, wherever the two stand
        tracks["aim"] = [{"t": t, "actor": "caster", "share": s, "heading": float(b["heading"])} for t, s in ((0, 0.0), (14, 1.0), (long - 26, 1.0), (long - 4, 0.0))]
    return {"version": 1, "id": m["id"], "duration_ticks": long + 10, **({"recolor": look["recolor"]} if look.get("recolor") else {}), "settle_from": min(ease, long - 6), "default_pose_fps": 60, "caster": "left_0", "target": "right_0", "tracks": tracks}


def stage(m: Dict[str, Any], hits: Dict[str, Dict[str, float]]) -> Dict[str, Any]:
    """Beats into a timeline. The hero stands `distance` from the target, burns away, and is lit again for every beat."""
    if m["beats"][0]["do"] == "perform":
        return perform(m)
    D, look = m["distance"], m["look"]
    clips, pose, vfx, events, camera, timing = [], [], [], [], [], [{"t": 0, "pose_fps": 60}]
    weapon = [{"t": 0, "actor": "caster", "grip_mode": "one_handed", "blade_trail": False, "blade_follow": "forearm", "blade_tilt_deg": 14}]
    aim: List[Dict[str, Any]] = [{"t": 0, "actor": "caster", "clear": 0.0, "above": 0.0}]
    waiting = []                                              # wounds that glow until the finish
    first = m["beats"][0]["move"]

    def key(t, **kw):
        pose.append({"t": int(t), "actor": "caster", **kw})

    def room(t, clear, above):                                # at once, while nobody sees him: the engine goes evenly from one entry to the next
        if (aim[-1]["clear"], aim[-1]["above"]) != (clear, above):
            aim.append({**aim[-1], "t": int(t) - 1})
            aim.append({"t": int(t), "actor": "caster", "clear": clear, "above": above})

    def show(event, t, **kw):
        for e in look.get(event) or []:
            e = {"type": "effekseer", **e}
            if e["type"] == "effekseer":
                e.setdefault("facing", "none")
            e["t"] = max(0, int(t) + int(e.pop("delay", 0)))
            for k, v in kw.items():
                if e["type"] == "effekseer" or k in ("actor", "duration"):
                    e[k] = v
            vfx.append(e)

    def shot(t, x, eye, high, blend, on="target"):
        camera.append({"t": int(t), "space": "viewpoint", "eye_slot": on, "aim_slot": on, "eye": [x, high + 0.1, eye],
                       "aim": [x, high, 0.0], "fov": 25, "z_flatten": 0.4, "blend_ticks": int(blend), "ease": "ease_in_out"})

    def clip(t, name, ticks, a, b, last, curve=None):
        c = {"t": int(t), "actor": "caster", "clip": "%s_%s" % (m["id"], name), "duration": int(ticks), "from": round(a / last, 4), "to": round(b / last, 4),
             "root_from": "clip", "blend_ticks": 0}
        if curve:
            c["speed_curve"] = [[round(float(np.clip(u, 0, 1)), 4), round(float(np.clip((f - a) / (b - a), 0, 1)), 4)] for u, f in curve]
        clips.append(c)

    camera.append({"t": 0, "space": "neutral_25d", "distance": 6.7, "height": 0.98, "pitch_deg": -2, "fov": 25, "z_flatten": 0.4})
    clip(0, first, 14, 0, 1, plan(m["moves"][first])["frames"] - 1)
    key(0, root=[0, 0, 0], open=1.0, burn=0.0, turn=0)
    key(5, burn=0.0)
    key(13, burn=1.0)
    show("vanish", 4, at="caster.root")
    t, n = 15, 0
    for b in m["beats"]:
        mv, last = m["moves"][b["move"]], plan(m["moves"][b["move"]])["frames"] - 1
        if b["do"] == "cut":
            n += 1
            back, through = b.get("from", "front") == "behind", bool(b.get("through"))
            turn = float(b.get("turn", 180 if back else 0))
            way = -1.0 if back else 1.0                       # which way along the lane this beat goes
            g, s, after = int(b.get("gather", 8)), int(b.get("strike", 9 if through else 5)), int(b.get("after", 5 if through else 14))
            hand = b.get("hand", "right")
            h = dict(hits[b["move"]])
            if hand == "left":                                # drawn for the right hand; the left's cut is its mirror image
                h["left"] = -h["left"]
            ticks = g + s + after + 8
            # on whose side of her he goes by: the blade, not his chest, should meet her
            depth = float(b.get("depth", np.clip(h["left"], -0.45, 0.45) * way))
            falls = bool(mv.get("gather_up", 0)) and not through
            if falls:                                         # down from above: on the camera's side of the enemy, or he comes down where nobody sees him
                depth = float(b.get("depth", 0.3))
            if through:
                run = max(0.3, h["ahead"]) + 0.85             # far enough back that the blade, not his face, arrives first
                start, end = D - way * run, D + way * 1.0
                hit = t + g + max(2, int(round(s * 0.85 / (run + 1.0))))
            else:
                hit = t + g + int(round(s * (h["frame"] - READY) / (STRIKE - READY)))
                gap = float(b.get("gap", np.clip(h["ahead"] + 0.04, 0.42, 1.2) if not falls else max(0.95, h["ahead"] + 0.04)))     # a fall carries him on by a quarter of a metre
                start = end = D - way * gap
            # through: he leaves the gather at once and is already at full stretch as he meets her
            f_hit = STRIKE if through else h["frame"]
            curve = [(0, GATHER), (g / ticks, READY), ((hit - t) / ticks, f_hit), ((g + s) / ticks, STRIKE + (2 if through else 0)), (1, REST + 3)]
            clip(t, b["move"] + ("_left" if hand == "left" else ""), ticks, GATHER, REST + 3, last, curve)
            key(t, root=[round(start, 3), 0, round(depth, 3)], turn=turn, open=0.0 if through else 0.25, ease="step")
            key(t + 6, burn=0.0)
            room(t, 0.0 if through else 1.0, 1.0 if falls else 0.0)
            if falls:
                over = float(b.get("over", 0.4))              # his own movement lifts him by the height of a leap; the rest of the height is added here
                pose[-2]["root"][1] = over
                key(t + g, root=[round(start, 3), over, round(depth, 3)])
                key(hit, root=[round(start, 3), 0, round(depth, 3)], ease="ease_in")
                aim += [{"t": t + g, "actor": "caster", "clear": 1.0, "above": 1.0}, {"t": hit, "actor": "caster", "clear": 1.0, "above": 0.0}]
            if through:
                key(t + g, root=[round(start, 3), 0, round(depth, 3)])
                key(t + g + s, root=[round(end, 3), 0, round(depth, 3)], smear=0.6)
                key(t + g + s + after, root=[round(end + way * 0.10, 3), 0, round(depth, 3)], ease="ease_out")
                show("dash", t + g, actor="caster", duration=s + 2)
            else:
                key(t + g + s + after, burn=0.0)
            key(t + ticks - 1, burn=1.0)
            show("appear", t, at="caster.root")
            stop = g + s + after
            for e in look.get("blade") or []:
                if e.get("type") == "slash_ribbon":           # drawn by the engine itself: it follows a hand, not a place
                    for side in {"right": ("right",), "left": ("left",)}.get(hand, ("right", "left")):
                        vfx.append({**e, "actor": "caster", "hand": side, "t": t + 2, "duration": max(1, stop - 4)})
                    continue
                burning = {"type": "effekseer", "follow": True, "facing": "none", **e, "t": t + 2, "stop_at": stop - 2, "duration": stop + 38}
                if hand != "left":                            # fire on the blade that cuts, not on the one that waits
                    vfx.append(burning)
                if hand != "right":
                    vfx.append({**burning, "at": burning["at"].replace("socket:", "socket:other_")})
            spin = list(SWINGS[b.get("swing", "across")])
            low = round(float(np.clip(h["high"] - CHEST, -0.4, 0.25)), 3)            # the cut shows where the blade goes by
            show("cut", hit - 2, at="target.chest", rotation_deg=spin, offset=[0, low, 0.25])
            waiting.append((hit + 1, float(b.get("wound", (62, -8, -52, 20)[(n - 1) % 4])), low * 0.6))
            show("vanish", t + ticks - 9, at="caster.root")
            stop = int(b.get("hitstop", 3 if through else 6))
            timing.append({"t": hit, "pose_fps": 60, "hitstop_ticks": stop})
            events.append({"t": hit, "type": "hit_frame", "id": "cut_%d" % n, "source": "caster", "target": "target", "hit_index": n,
                           "strength": float(b.get("strength", 0.7)), "hitstop_ticks": stop, "target_reaction": b.get("reaction", "hit_light"),
                           "knockback": float(b.get("knockback", 0.12)), "tags": ["slash"]})
            shot(t, 0.0 if through else -0.35 * way, 6.3 if through else 9.0 if falls else 5.1, 1.6 if falls else 1.0, 8)
            if falls:
                shot(hit - 2, -0.35 * way, 5.8, 1.1, 12)      # down with him
            camera.append({"t": hit, "shake": {"amp": 0.014 if stop < 6 else 0.028, "decay_ticks": 7 if stop < 6 else 10, "freq": 36}})
            t += ticks + int(1)
        else:
            wait, after = int(b.get("wait", 21)), int(b.get("after", 30))
            ticks = wait + after
            clip(t, b["move"], ticks, 4, last, last, [(0, 4), (wait / ticks, 20), (1, last)])
            key(t, root=[0, 0, 0], turn=float(b.get("turn", 215)), open=0.0, ease="step")
            room(t, 0.0, 0.0)
            key(t + 8, burn=0.0)
            show("appear", t, at="caster.root")
            snap = t + wait
            if m["weapon"]["pair"] and b.get("free_hand", True):   # the second blade is away, so the hand can speak
                weapon.append({"t": t, "actor": "caster", "other_hand": False, "other_fingers": b.get("fingers", "snap")})
                weapon.append({"t": t + ticks + 8, "actor": "caster", "other_hand": True})
            for at, angle, low in waiting:
                for e in look.get("wound") or []:
                    e = dict(e)
                    life = float(e.pop("lasts", 56))
                    vfx.append({"type": "effekseer", "at": "target.chest", "follow": True, "facing": "none", "offset": [0, round(low, 3), 0.24], **e, "t": at,
                                "rotation_deg": [0, 0, angle], "speed": round(max(0.2, min(1.5, life / max(8, snap - at))), 3)})
            show("finish", snap, at="target.chest")
            events.append({"t": snap, "type": "hit_frame", "id": "finish", "source": "caster", "target": "target", "hit_index": n + 1,
                           "strength": float(b.get("strength", 1.6)), "hitstop_ticks": 0, "target_reaction": b.get("reaction", "hit_heavy"),
                           "knockback": float(b.get("knockback", 0.3)), "tags": ["finisher"]})
            # held on the hero, who stands still: on the target, its recoil would drag the picture and he would seem to jolt
            shot(t, D - 0.75, 7.0, 1.02, 14, on="caster")
            camera.append({"t": snap + 1, "shake": {"amp": 0.016, "decay_ticks": 10, "freq": 30}})
            key(t + ticks, burn=0.0)
            key(t + ticks + 7, burn=1.0)
            show("vanish", t + ticks, at="caster.root")
            t += ticks + 8
    clip(t, first, 16, 0, 1, plan(m["moves"][first])["frames"] - 1)
    key(t, root=[0, 0, 0], turn=0, open=1.0, burn=1.0, ease="step")
    key(t + 8, burn=0.0)
    if m["beats"][-1]["do"] == "cut":
        show("appear", t, at="caster.root")
    camera.append({"t": t - 4, "space": "neutral_25d", "distance": 6.7, "height": 0.98, "pitch_deg": -2, "fov": 25, "z_flatten": 0.4,
                   "blend_ticks": 16, "ease": "ease_in_out"})
    dim = float(look.get("backdrop_dim", 0.0))
    tint = {"backdrop_tint": look["backdrop_tint"]} if look.get("backdrop_tint") else {}
    faces = [{"t": 0, "actor": "caster", "expression": "neutral", "look_at": "target"},
             {"t": 15, "actor": "caster", "expression": "angry", "weight": 0.5, "blend_ticks": 2, "look_at": "forward"},
             {"t": events[0]["t"], "actor": "target", "expression": "surprised", "weight": 0.9, "blend_ticks": 1},
             {"t": t, "actor": "caster", "expression": "neutral", "blend_ticks": 8, "look_at": "target"},
             {"t": t, "actor": "target", "expression": "neutral", "blend_ticks": 12}]
    tracks = {"timing": timing, "clips": clips, "pose": pose, "aim": aim, "weapon": weapon, "face": sorted(faces, key=lambda e: e["t"]),
              "camera": sorted(camera, key=lambda e: e["t"]),
              "lighting": [{"t": 0, "backdrop_dim": 0.0}, {"t": 5, "backdrop_dim": dim, **tint, "blend_ticks": 10}, {"t": t - 8, "backdrop_dim": 0.0, "blend_ticks": 20}],
              "vfx": sorted(vfx, key=lambda e: e["t"]), "cutin": [], "events": sorted(events, key=lambda e: e["t"])}
    return {"version": 1, "id": m["id"], "duration_ticks": int(t + 16), **({"recolor": look["recolor"]} if look.get("recolor") else {}), "default_pose_fps": 60, "caster": "left_0", "target": "right_0", "tracks": tracks}


# ------------------------------------------------------------------------------------------- all of it

def sheet(m: Dict[str, Any], out: Path, best: Dict[str, int]) -> None:
    """One picture to judge by: each move's drawn poses, then the chosen take as a stick figure every third frame."""
    rows = []
    for k, v in m["moves"].items():
        z = np.load(out / ("%s_%d.npz" % (k, best[k])))
        J, par, names = z["J"], z["parents"], [str(n) for n in z["names"]]
        drawn = [] if "told" in v or "said" in v else [v["hold"]] if "hold" in v else [s[0] for s in v["sequence"]] if "sequence" in v else [v["gather"], v["strike"]]
        if len(drawn) > 2:                                    # the drawings get a row of their own
            im = Image.new("RGB", (1800, 220), "white")
            for i, p in enumerate(drawn[:8]):
                im.paste(Image.open(out / ("pose_%s.png" % p)).convert("RGB").resize((200, 200)), (i * 220, 16))
                ImageDraw.Draw(im).text((i * 220 + 4, 2), "%s at %.2f s" % (p, v["sequence"][i][1]), fill="black")
            rows.append(im)
            drawn = []
        im = Image.new("RGB", (1800, 220), "white")
        d = ImageDraw.Draw(im)
        for i, p in enumerate(drawn):
            im.paste(Image.open(out / ("pose_%s.png" % p)).convert("RGB").resize((200, 200)), (i * 205, 16))
        first, room = (470, 12) if drawn else (60, 16)
        begin = 0 if "gather" not in v else 9
        for c, f in enumerate(np.unique(np.linspace(begin, len(J) - 1, min(room, (len(J) - begin + 2) // 3)).astype(int))):
            x0 = first + c * 105
            for i, p in enumerate(par):
                n = names[i]
                if p < 0 or ("Hand" in n and n not in ("LeftHand", "RightHand")):
                    continue
                d.line([x0 + J[f, p, 2] * 62, 200 - J[f, p, 1] * 62, x0 + J[f, i, 2] * 62, 200 - J[f, i, 1] * 62], width=3,
                       fill=(200, 40, 40) if n.startswith("Right") else (40, 70, 200) if n.startswith("Left") else (40, 40, 40))
            d.text((x0 - 10, 204), str(f), fill="black")
        d.text((4, 2), "%s (take %d)" % (k, best[k]), fill="black")
        rows.append(im)
    whole = Image.new("RGB", (1800, 220 * len(rows)))
    for i, r in enumerate(rows):
        whole.paste(r, (0, 220 * i))
    whole.save(out / "review.png")


def draw_attack(recipe: str, out_dir: str, config: Dict[str, Any], lora: Optional[Dict[str, Any]] = None, seeds: int = 1, takes: int = 4,
                log: Callable[[str], None] = print, poses_only: bool = False) -> Dict[str, Any]:
    from .motion_retargeter import compile_motion
    from .schemas import validate_choreography
    if threading.current_thread() is threading.main_thread():
        # stopped from outside: leave through the normal way out, which takes the worker on the other machine along
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit(143)))
    m = load(recipe)
    out = Path(out_dir)
    (out / "motions").mkdir(parents=True, exist_ok=True)
    pictures = draw(m, out, config.get("comfy", ""), lora, seeds, log)
    if poses_only:                                            # one graphics card holds the picture model or the movement model, not both; and a person looks here
        return {"id": m["id"], "poses": {k: str(p) for k, p in pictures.items()}, "next": "look at the pictures, stop the image service, run again without --poses-only"}
    move(m, pictures, out, config.get("motion") or {}, takes, log)
    best, hits, report = {}, {}, {}
    for k, v in m["moves"].items():
        rated = {}
        for t in range(1, (1 if plan(v).get("beats") else takes) + 1):
            z = np.load(out / ("%s_%d.npz" % (k, t)))
            rated[t] = rate(z["J"], [str(n) for n in z["names"]], any(len(s) > 4 for s in v.get("sequence") or []))
        if "said" in v:                                       # nothing is pinned, so the takes differ widely: the liveliest that still moves like a body
            n_ = {t: natural(np.load(out / ("%s_%d.npz" % (k, t)))["J"], [str(q) for q in z["names"]]) for t in rated}
            rated = {t: 3 * max(0, q["start"] - 0.6) + 20 * max(0, q["stray"] - 0.03) + 0.4 * q["skate"] - min(q["hand"], 8) / 4 - min(q["chest"], 180) / 90 for t, q in n_.items()}
            (out / ("%s.takes.json" % k)).write_text(json.dumps({t: n_[t] for t in sorted(rated, key=rated.get)}, indent=1))
        best[k] = int(v.get("take") or min(rated, key=rated.get))
        z = np.load(out / ("%s_%d.npz" % (k, best[k])))
        if "gather" in v:
            hits[k] = reach(z["J"], [str(n) for n in z["names"]], m["weapon"])
        manifest = {"version": 1, "id": "%s_%s" % (m["id"], k), "display_name": "%s: %s" % (m.get("name", m["id"]), k), "source": "%s_%d.bvh" % (k, best[k]),
                    "unit_scale": 0.01, "rest": "t_pose", "license": "generated for this hero (Kimodo output: NVIDIA Open Model License)",
                    "attribution": "Kimodo from text prompts" if "said" in v else "Kimodo from key poses read by SAM 3D Body", **({"facing": "as_is"} if "said" in v else {}),
                    "joint_names": {"spine": "Spine1", "chest": "Chest", "neck": "Neck1", "leftToes": "LeftToeBase", "rightToes": "RightToeBase",
                                    **{s.lower() + a: s + b for s in ("Left", "Right") for a, b in
                                       (("UpperArm", "Arm"), ("LowerArm", "ForeArm"), ("UpperLeg", "Leg"), ("LowerLeg", "Shin"), ("Foot", "Foot"))}}}
        (out / ("%s.motion.yaml" % k)).write_text(yaml.safe_dump(manifest, sort_keys=False))
        compile_motion(str(out / ("%s.motion.yaml" % k)), str(out / "motions" / ("%s_%s.lumina_motion.json" % (m["id"], k))))
        if any(b.get("hand") == "left" and b["move"] == k for b in m["beats"]):
            manifest.update(id="%s_%s_left" % (m["id"], k), mirror=True)
            (out / ("%s_left.motion.yaml" % k)).write_text(yaml.safe_dump(manifest, sort_keys=False))
            compile_motion(str(out / ("%s_left.motion.yaml" % k)), str(out / "motions" / ("%s_%s_left.lumina_motion.json" % (m["id"], k))))
        if "told" not in v and "said" not in v and all(m["poses"][q["pose"]]["gaze"] == "ahead" for q in plan(v)["keys"] if q["pose"] != "stance"):
            for f in (out / "motions").glob("%s_%s*.lumina_motion.json" % (m["id"], k)):
                if f.name.split(".")[0] in ("%s_%s" % (m["id"], k), "%s_%s_left" % (m["id"], k)):
                    level_gaze(f)
        if "said" in v or any(len(s) > 4 for s in v.get("sequence") or []):  # it travels: every foot stands where it stands, and is lifted to go elsewhere
            from .footwork import from_standing, one_stride, stand, turn_body
            f = out / "motions" / ("%s_%s.lumina_motion.json" % (m["id"], k))
            clip = json.loads(f.read_text())
            w = [[q["frame"], q["weight"]] for q in plan(v)["keys"] if "weight" in q]
            got = stand(z["J"], [str(n) for n in z["names"]], float(clip["fps"]), w, natural="said" in v)
            clip["feet"] = got["feet"]
            wait = next((b["begins"] for b in v.get("said") or [] if isinstance(b, dict) and "begins" in b), None)
            if wait:
                clip["opened"] = float(wait.get("turned", 0))
            if "said" in v:                                   # nothing makes it begin in the stance
                from_standing(clip, z["J"], [str(n) for n in z["names"]])
            clip["root"] = [[round(a + b, 5) for a, b in zip(r, s)] for r, s in zip(clip["root"], got["shift"])]
            turns = [[q["frame"], *q["turn"]] for q in plan(v)["keys"] if "turn" in q]
            if turns:
                turn_body(clip, turns)
            if m.get("fights_from") == "right":
                clip = mirrored(clip)
            if v.get("stride"):
                clip = one_stride(clip)
            f.write_text(json.dumps(clip))
            (out / ("%s.steps.json" % k)).write_text(json.dumps(got["stands"]))
        if v.get("breathes"):
            f = out / "motions" / ("%s_%s.lumina_motion.json" % (m["id"], k))
            clip = json.loads(f.read_text())
            breathe(clip, float(v["breathes"]))
            f.write_text(json.dumps(clip))
        if v.get("swings"):
            from .footwork import swing_blade
            f = out / "motions" / ("%s_%s.lumina_motion.json" % (m["id"], k))
            clip = json.loads(f.read_text())
            try:
                blows = swings_of(clip, m["weapon"]["hand"]) if v["swings"] == "auto" else v["swings"]
                blade = swing_blade(clip, blows, m["weapon"]["hand"])
                (out / ("%s.swings.json" % k)).write_text(json.dumps(blows))
            except ValueError as e:
                raise ManifestError("moves.%s.swings: %s" % (k, e))
            said_ = held(v, int(clip["frame_count"]), float(clip["fps"]), clip.get("feet")) or {}
            for i, (way, own) in enumerate(zip(blade, said_.get("blade") or [])):      # `blade` beside `swings`: for that part of the move the recipe says where it points
                if own[3] > 0:
                    d = np.array(way[:3]) * (1 - own[3]) + np.array(own[:3]) * own[3]
                    blade[i] = [round(float(x), 4) for x in d / max(np.linalg.norm(d), 1e-6)] + [round(max(way[3], own[3]), 3)]
            clip["held"] = {**said_, "blade": blade}
            f.write_text(json.dumps(clip))
        elif held(v, 1):
            f = out / "motions" / ("%s_%s.lumina_motion.json" % (m["id"], k))
            clip = json.loads(f.read_text())
            clip["held"] = held(v, int(clip["frame_count"]), float(clip["fps"]), clip.get("feet"))
            f.write_text(json.dumps(clip))
        if v.get("arms") == "whole" or "told" in v or "said" in v:
            for f in (out / "motions").glob("%s_%s*.lumina_motion.json" % (m["id"], k)):
                if f.name.split(".")[0] in ("%s_%s" % (m["id"], k), "%s_%s_left" % (m["id"], k)):
                    clip = json.loads(f.read_text())
                    clip["full_rotation"] = True
                    f.write_text(json.dumps(clip))
        if v.get("leans") or "collar" in m["hero"] or "plate" in m["hero"]:
            for f in (out / "motions").glob("%s_%s*.lumina_motion.json" % (m["id"], k)):
                if f.name.split(".")[0] in ("%s_%s" % (m["id"], k), "%s_%s_left" % (m["id"], k)):
                    clip = json.loads(f.read_text())
                    if "plate" in m["hero"]:
                        stiff_shell(clip, float(m["hero"]["plate"]))
                        f.write_text(json.dumps(clip))
                    if v.get("leans"):
                        lean_as_said(clip, v["leans"])
                        f.write_text(json.dumps(clip))
                    if "collar" in m["hero"]:
                        level_gaze(f, 12.0, -25.0)            # his chin off the gorget first, or the collar stops him looking up
                        clip = json.loads(f.read_text())
                        stiff_collar(clip, float(m["hero"]["collar"]))
                        f.write_text(json.dumps(clip))
        if m["hero"].get("bends"):                            # every movement alike, so that they still join
            for f in (out / "motions").glob("%s_%s*.lumina_motion.json" % (m["id"], k)):
                if f.name.split(".")[0] in ("%s_%s" % (m["id"], k), "%s_%s_left" % (m["id"], k)):
                    limit_bend(f, float(m["hero"]["bends"]))
        if v.get("pose_offsets"):
            # Only touch freshly compiled clips. A left-hand variant reflects an axial vector across X.
            for mirror in ([False, True] if any(b.get("hand") == "left" and b["move"] == k for b in m["beats"]) else [False]):
                suffix = "_left" if mirror else ""
                f = out / "motions" / f"{m['id']}_{k}{suffix}.lumina_motion.json"
                clip = json.loads(f.read_text())
                offsets = v["pose_offsets"]
                if mirror:
                    offsets = {("right" + b[4:] if b.startswith("left") else "left" + b[5:]):
                               {**e, "degrees": [e["degrees"][0], -e["degrees"][1], -e["degrees"][2]]}
                               for b, e in offsets.items()}
                apply_pose_offsets(clip, offsets)
                f.write_text(json.dumps(clip))
        report[k] = {"take": best[k], **({"blade": {a: round(b, 3) for a, b in hits[k].items()}} if k in hits else {})}
    if m["only_moves"]:
        (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
        sheet(m, out, best)
        return {"moves": report, "motions": str(out / "motions"), "look_at": str(out / "review.png")}
    play = stage(m, hits)
    errors = validate_choreography(play)
    errors = errors[0] if isinstance(errors, tuple) else errors
    if errors:
        raise ManifestError("draw-attack wrote a skill the engine refuses:\n" + "\n".join(str(e) for e in errors))
    text = "# Written by `lumina-compile draw-attack` from %s. Edit the recipe, or copy this file and edit the copy.\n" % Path(recipe).name
    (out / "skill.yaml").write_text(text + yaml.dump(play, Dumper=_Plain, sort_keys=False, width=200, default_flow_style=None))
    sheet(m, out, best)
    result = {"id": m["id"], "seconds": round(play["duration_ticks"] / 60, 2), "moves": report, "play": str(out / "skill.yaml"), "motions": str(out / "motions"),
              "look_at": str(out / "review.png")}
    (out / "report.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def mirrored(clip: Dict[str, Any]) -> Dict[str, Any]:
    """The movement as its mirror image. A body turned a little to its right shows its chest from the left side of the field and its back from the
    right one: a monster that always stands on the right (`fights_from: right`) gets the image. Not for somebody with something in one hand."""
    other = lambda n: "right" + n[4:] if n.startswith("left") else "left" + n[5:] if n.startswith("right") else n
    out = copy.deepcopy(clip)
    out["bones"] = {other(n): [[q[0], -q[1], -q[2], q[3]] for q in v] for n, v in clip["bones"].items()}
    out["root"] = [[-r[0], *r[1:]] for r in clip["root"]]
    if clip.get("feet"):
        out["feet"] = {other(n): [[-p[0], *p[1:]] for p in v] for n, v in clip["feet"].items()}
    if clip.get("contacts"):
        out["contacts"] = {other(n): v for n, v in clip["contacts"].items()}
    out["mirrored"] = not clip.get("mirrored", False)
    return out


def restage(recipe: str, work: str, out: str, look: Optional[str] = None) -> Dict[str, Any]:
    """The play of an attack that is already made, written again from its recipe: another look, other beats, the same movements. Nothing is drawn."""
    from .schemas import validate_choreography
    m, report = load(recipe), json.loads((Path(work) / "report.json").read_text())
    if look:
        m["look"] = read_look(Path(look))
    made = report["moves"]
    lacking = sorted(set(m["moves"]) - set(made))
    if lacking:
        raise ManifestError("no such movement in %s: %s (make it with draw-attack first)" % (work, ", ".join(lacking)))
    play = stage(m, {k: v["blade"] for k, v in made.items() if "blade" in v})
    errors = validate_choreography(play)
    errors = errors[0] if isinstance(errors, tuple) else errors
    if errors:
        raise ManifestError("restage-attack wrote a skill the engine refuses:\n" + "\n".join(str(e) for e in errors))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text("# Written by `lumina-compile restage-attack` from %s.\n" % Path(recipe).name + yaml.dump(play, Dumper=_Plain, sort_keys=False, width=200, default_flow_style=None))
    return {"id": m["id"], "seconds": round(play["duration_ticks"] / 60, 2), "play": out, "motions": str(Path(work) / "motions")}
