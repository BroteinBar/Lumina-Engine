# SPDX-License-Identifier: MPL-2.0
"""Words -> the pictures every other step starts from, for whoever has no artwork of their character.

    lumina-compile draw-art art.yaml --out art --config generators.yaml          # front views to choose from
    lumina-compile draw-art art.yaml --out art --config generators.yaml --front 3   # the third one: back, side and face are drawn from it

    version: 1
    id: ilka
    who: "a lean young woman ..."            # build, hair, skin, eyes, bearing: goes into every picture
    wears: "..."                             # from the skin outwards, as seen from the front
    back: "..."                              # what only the back shows
    side: "..."
    face: "..."                              # expression
    body: "..."                              # a creature: how it stands. It is drawn in profile first, then in `quarter` view, `head_on`, `behind` and from `above`
    style: "..."                             # left out: STYLE
    never: "..."                             # added to what must not appear

Pictures that exist are kept: delete one to have it drawn again, or put your own there. `art.json` lists every prompt with its seed."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import yaml

from .schemas import ManifestError

STYLE = "polished modern Japanese anime mobile game character art, large expressive anime eyes with bright detailed irises, small nose and mouth, appealing youthful adult face, slightly large head, crisp thin ink outlines, two-tone cel shading with hard shadow edges, rich clear colours"
SHEET = ("Full body character reference picture of one person: %s. Wearing %s. Standing upright and relaxed, seen exactly from the front, looking at the viewer, feet a little apart, both arms straight and held "
         "away from the body so that they hang at about forty degrees, both hands empty, open and fully visible. The whole figure from the top of the head to the soles fits in the picture with some room around it. "
         "Plain light grey background, even light. %s.")
TURNED = {
    "back": "The same person in the same clothes and the same pose, seen exactly from behind: the back of the head, the back and the heels. The face is not visible. %s Full body from head to soles, arms held away from the body, hands empty. Plain light grey background, even light. %s.",
    "side": "The same person in the same clothes, standing upright, seen exactly from their left side in strict profile, facing the left edge of the picture. The arm hangs straight down at the side. %s Full body from head to soles, hands empty. Plain light grey background, even light. %s.",
    "face": "A close portrait of the same person: head and neck only, seen exactly from the front, head level, looking straight at the viewer, both eyes and both brows visible. %s Plain light grey background, even light. %s.",
}
# a creature is no person: asked for "the same person from the side" the model stood a beast on two legs and gave it trousers
ROUND = {
    # the one a sculptor needs: length, width and every leg in a single picture
    "quarter": "The same creature in the same colours, standing on all its feet, seen in three-quarter view from the front and a little from above, the head at the lower left, the body going back to the right. All feet are visible and apart from each other, the tail is stretched out. %s The whole body fits in the picture. Plain light grey background, even light. %s.",
    "head_on": "The same creature in the same colours, standing on all its feet, seen exactly from the front, its head towards the viewer, the body behind the head. %s The whole body fits in the picture. Plain light grey background, even light. %s.",
    "behind": "The same creature in the same colours, standing on all its feet, seen exactly from behind, the tail towards the viewer. %s The whole body fits in the picture. Plain light grey background, even light. %s.",
    "above": "The same creature in the same colours, seen exactly from straight above like on a map, the head at the top of the picture and the tail at the bottom, the feet showing on both sides of the body. %s The whole body fits in the picture. Plain light grey background, even light. %s.",
}
NEVER = "text, letters, watermark, logo, signature, several people, several views, weapon, object in the hands, cropped feet, cropped head, hands hidden, crossed arms, photo, 3d render, blurry"
KEYS = {"version", "id", "who", "wears", "style", "never", "body", *TURNED, *ROUND}


def load(path: str) -> Dict[str, Any]:
    m = yaml.safe_load(Path(path).read_text()) or {}
    if set(m) - KEYS:
        raise ManifestError("art: unknown %s; known are %s" % (", ".join(sorted(set(m) - KEYS)), ", ".join(sorted(KEYS))))
    for k in ("id", "who", "wears"):
        if not str(m.get(k) or "").strip():
            raise ManifestError("art: `%s` is missing" % k)
    return m


def prompts(m: Dict[str, Any]) -> Dict[str, str]:
    style = str(m.get("style") or STYLE).rstrip(". ")
    say = lambda k: (str(m[k]).rstrip(". ") + ".") if m.get(k) else ""
    out = {"front": SHEET % (str(m["who"]).rstrip(". "), str(m["wears"]).rstrip(". "), style)}
    if m.get("body"):                                         # not a person: its own words for how it stands
        out["front"] = "Full body reference picture of one creature: %s. %s. %s The whole body fits in the picture with some room around it. Plain light grey background, even light. %s." % (
            str(m["who"]).rstrip(". "), str(m["wears"]).rstrip(". "), say("body"), style)
    for k, words in (ROUND if m.get("body") else TURNED).items():
        out[k] = words % (say(k), style)
    return out


def workflow(words: str, never: str, seed: int, reference: Optional[str]) -> Dict[str, Any]:
    """The same graph as every other drawing, with or without a picture to start from."""
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow as base
    wf = base({"comfy": DEFAULTS["comfy"]}, reference or "", seed, words, never)
    if reference is None:
        del wf["8"]
        del wf["4"]["inputs"]["images.image_1"]
    return wf


def draw(recipe: str, out_dir: str, config: Dict[str, Any], seeds: int = 6, front: Optional[int] = None, log: Callable[[str], None] = print) -> Dict[str, Any]:
    from .forge.comfy import Comfy
    m, out = load(recipe), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    words = prompts(m)
    never = ", ".join(x for x in (NEVER, str(m.get("never") or "")) if x)
    comfy = Comfy(config.get("comfy", ""))
    made = {}

    def one(name: str, view: str, seed: int, ref: Optional[str]) -> None:
        made[name] = {"seed": seed, "from": ref and "front.png", "prompt": words[view]}
        if not (out / (name + ".png")).is_file():
            (out / (name + ".png")).write_bytes(comfy.run(workflow(words[view], never, seed, ref))[0])
            log("[lumina] art: drew %s" % name)
    if front is None:
        for s in range(1, seeds + 1):
            one("front_%d" % s, "front", s, None)
        after = "look at front_*.png and run again with --front N"
    else:
        chosen = out / ("front_%d.png" % front)
        if not chosen.is_file():
            raise ManifestError("there is no %s; draw the front views first" % chosen)
        (out / "front.png").write_bytes(chosen.read_bytes())
        ref = comfy.upload_image(chosen.read_bytes(), "lumina_art_%s.png" % m["id"])
        for view in (v for v in words if v != "front"):
            for s in range(1, seeds + 1):
                one("%s_%d" % (view, s), view, s, ref)
        after = "copy the best of each as %s" % ", ".join(v + ".png" for v in words if v != "front")
    note = out / "art.json"
    old = json.loads(note.read_text()) if note.is_file() else {}
    old.update(id=m["id"], never=never, **({"front": front} if front else {}))
    old.setdefault("pictures", {}).update(made)
    note.write_text(json.dumps(old, indent=1, sort_keys=True))
    return {"id": m["id"], "pictures": sorted(made), "next": after}
