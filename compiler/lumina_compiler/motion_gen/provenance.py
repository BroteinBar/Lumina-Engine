# SPDX-License-Identifier: MPL-2.0
"""Where a motion clip came from.

`generate-moves` stamps each clip with its move, its style and a digest of the motion. A clip somebody wrote
or edited by hand has no stamp, or one that no longer matches. Such clips cannot be restyled, refitted to
another body or shared with a variant, so the authoring checks flag them. When a hand-made clip is a deliberate
choice, its `hand_authored` field gives the reason and the checks accept it.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict

TOOL = "lumina generate-moves"
MOTION = ("fps", "frame_count", "bones", "root", "contacts", "markers")


def digest(clip: Dict[str, Any]) -> str:
    body = json.dumps({k: clip.get(k) for k in MOTION}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def stamp(clip: Dict[str, Any], move: Dict[str, Any], style: str) -> None:
    clip["provenance"] = {"tool": TOOL, "move": str(move["id"]), "style": style, "digest": digest(clip)}


def origin(clip: Dict[str, Any]) -> str:
    """generated | edited (stamped, then changed) | unstamped (generated before stamps) | retargeted |
    declared (hand-made on purpose) | hand_made"""
    if str(clip.get("hand_authored") or "").strip():
        return "declared"
    mark = clip.get("provenance")
    if isinstance(mark, dict) and mark.get("tool") == TOOL:
        return "generated" if mark.get("digest") == digest(clip) else "edited"
    if clip.get("source") and "frames_used" in clip:
        return "retargeted"                     # a licensed recording, compiled by `lumina-compile motion`
    if clip.get("phases") and str(clip.get("license", "")).startswith("generated"):
        return "unstamped"
    return "hand_made"


ADVICE = {
    "hand_made": "hand-made clip: describe the motion as a move and a style and run `lumina-compile generate-moves`, "
                 "or give the clip a `hand_authored` reason",
    "edited": "clip was changed after generate-moves wrote it: change the move or style and generate it again, "
              "or give the clip a `hand_authored` reason",
}
