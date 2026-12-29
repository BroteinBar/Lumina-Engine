# SPDX-License-Identifier: MPL-2.0
"""How stout a dressed body is, for what has to stay outside it: a shaft held in two hands."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .gltf_io import encode_glb

STIFF = ("cuirass", "breastplate", "backplate", "padding", "coat", "jacket", "tunic", "robe", "vest")


def around(P: np.ndarray, chest: np.ndarray, hips: np.ndarray) -> Optional[Dict[str, float]]:
    """Half the width, and how far the trunk stands out ahead of and behind the line from the hips to the chest."""
    t = np.clip((P[:, 1] - hips[1]) / max(chest[1] - hips[1], 1e-3), 0, 1)
    line = hips + t[:, None] * (chest - hips)
    on = (P[:, 1] > hips[1]) & (P[:, 1] < chest[1] + 0.12)
    if on.sum() < 50:
        return None
    d = P[on] - line[on]
    return {"side": round(float(np.percentile(np.abs(d[:, 0]), 97)), 3), "front": round(float(np.percentile(d[:, 2], 97)), 3), "back": round(float(-np.percentile(d[:, 2], 3)), 3)}


LONG = ("robe", "gown", "dress", "skirt", "coat")
SWING = 7.0                                                  # degrees a closed skirt bends at each joint of its chains, at most: in a turn or a hop the hem would fly up to the hips


def skirt(P: np.ndarray, hips: np.ndarray, least: float = 0.9) -> Optional[List[List[float]]]:
    """A closed skirt from the belt down to where hands hang: rows of [below the hips, half its width, how far it stands out ahead, and behind].
    None for a coat that hangs open: a hand may go in there."""
    rows = []
    for down in np.arange(-0.10, 0.36, 0.05):
        on = P[(np.abs(hips[1] - down - P[:, 1]) < 0.03) & (np.abs(P[:, 0]) < 0.45)] - hips
        if len(on) < 40:
            break
        way = np.arctan2(on[:, 0], on[:, 2])
        if len(np.unique(np.floor((way + np.pi) / (2 * np.pi) * 24).astype(int) % 24)) < least * 24:
            break
        rows.append([round(float(down), 3), round(float(np.percentile(np.abs(on[:, 0]), 97)), 3), round(float(np.percentile(on[:, 2], 97)), 3), round(float(-np.percentile(on[:, 2], 3)), 3)])
    return rows if len(rows) >= 7 else None


def arm_share(joints: np.ndarray, weights: np.ndarray, arms: np.ndarray) -> np.ndarray:
    """How much of each point an arm carries. `arms`: per joint of the skin, whether it belongs to one."""
    return (np.asarray(weights, float) * arms[np.asarray(joints, int)]).sum(1)


def mark_sleeves(b) -> bool:
    """For a character whose skirt is closed all round (`skirt` in the rig, from `measure`). Writes into the mesh which points of a long closed garment are sleeve (TEXCOORD_2: how much of one, and 1 for the left arm, -1 for the right). A sleeve hangs outside the skirt it is cut in one
    piece with, and once on the screen nothing else tells the two apart."""
    doc, marked = b.g.doc, False
    names = {side: [b.rig["humanoid_bones"].get(side + part) for part in ("UpperArm", "LowerArm", "Hand")] for side in ("Left", "Right")}
    for node in doc["nodes"]:
        if "mesh" not in node or "skin" not in node:
            continue
        joints = [doc["nodes"][j].get("name") for j in doc["skins"][node["skin"]]["joints"]]
        arms = {way: np.array([x in names[side] for x in joints]) for side, way in (("Left", 1), ("Right", -1))}
        for p in doc["meshes"][node["mesh"]]["primitives"]:
            at = p["attributes"]
            if "TEXCOORD_2" in at or "WEIGHTS_0" not in at or not any(k in doc["materials"][p["material"]]["name"].lower() for k in LONG):
                continue
            w = b.g.read_accessor(at["WEIGHTS_0"])
            w = w / np.iinfo(w.dtype).max if np.issubdtype(w.dtype, np.integer) else w
            share = {way: arm_share(b.g.read_accessor(at["JOINTS_0"]), w, a) for way, a in arms.items()}
            both = share[1] + share[-1]
            if both.max() > 0.5:
                at["TEXCOORD_2"] = b.added(np.c_[both, np.where(share[1] >= share[-1], 1.0, -1.0)].astype(np.float32), at["TEXCOORD_0"])
                marked = True
    if marked:
        (b.path / b.rig["model_file"]).write_bytes(encode_glb(doc, bytes(b.bin)))
    return marked


def measure(bundle: str) -> None:
    from .face_portrait import Bundle
    b = Bundle(bundle)
    worn = [p["pos"] for p in b.prims if any(k in p["mat"].lower() for k in STIFF)]
    got = around(np.concatenate(worn), np.array(b.joint("chest")), np.array(b.joint("hips"))) if worn else None
    long = [p["pos"] for p in b.prims if any(k in p["mat"].lower() for k in LONG)]
    hangs = skirt(np.concatenate(long), np.array(b.joint("hips"))) if long else None
    if hangs:
        b.rig["skirt"] = hangs
        for c in b.rig.get("spring_chains") or []:
            if "_tail_" in c["name"] and any(k in c["name"].lower() for k in LONG):
                c["swing"] = SWING
    if got or hangs:
        if got:
            b.rig["girth"] = got
        (Path(bundle) / "lumina_rig.json").write_text(json.dumps(b.rig, indent=1, sort_keys=True) + "\n")
