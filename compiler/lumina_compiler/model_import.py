# SPDX-License-Identifier: MPL-2.0
"""lumina-compile import-model: somebody's finished 3D person -> a hero that every other command can use.

    lumina-compile import-model knight.glb --out knight [--height 1.7] [--drop 'Shield|2H_'] [--license "CC0, KayKit"]

What comes out in the folder:

    body.vrm         the model as an ordinary VRM: metres, looking along +z, arms straight out, one skeleton
    character.yaml   the recipe that compiles it, with one line for each material to change its look
    bones.yaml       which of its bones is which. Wrong or missing one? Write its name in and run the command again
    bundle/          the compiled hero, with an idle, hits, a fall and a death made for it
    motions/         its own clips, for a skill to use
    report.json      what was found, what was changed, what is missing

Why it goes through a VRM: movements count every angle from a T-pose looking along +z, and everything after this step (clothes, hair, attacks, packing) already
reads VRM. So the work is done once, here: the skin is carried from its own pose into that T by its own weights, and every bone gets a plain rest.

Bones are found by name (Mixamo, Unreal, Unity, Blender, Biped, Daz, KayKit, Quaternius, VRM), and by shape when the names say nothing.
A model without bones gets them from the rig model (`rig:` in the generators file); that part is a try.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .gltf_io import ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, Gltf, GltfError, GlbBuilder
from .schemas import ManifestError, load_yaml
from .vrm_parser import REQUIRED_BONES

# what a bone is called, best word first. Side, digits and prefixes are gone by then ("mixamorig:LeftUpLeg" -> "upleg")
WORDS = {
    "hips": ["hips", "pelvis", "hip"],
    "neck": ["neck", "necklower", "necktwist"],
    "head": ["head"],
    "jaw": ["jaw", "jawroot"],
}
SIDED = {
    "Shoulder": ["clavicle", "collar", "shoulder"],
    "UpperArm": ["upperarm", "uparm", "shldrbend", "shldr", "arm", "bicep"],
    "LowerArm": ["lowerarm", "forearm", "forearmbend", "loarm", "elbow"],
    "Hand": ["hand", "palm", "wrist", "fist"],
    "UpperLeg": ["upperleg", "upleg", "thigh", "thighbend", "hip"],
    "LowerLeg": ["lowerleg", "loleg", "calf", "shin", "knee", "leg"],
    "Foot": ["foot", "ankle"],
    "Toes": ["toebase", "toes", "toe", "ball"],
    "Eye": ["eye", "eyeball"],
}
FINGERS = {"Thumb": ["thumb"], "Index": ["index", "indexfinger"], "Middle": ["middle", "mid", "middlefinger"], "Ring": ["ring", "ringfinger"],
           "Little": ["pinky", "little", "pinkie", "small", "pinkyfinger"]}
JOINTS = {"Thumb": ["Metacarpal", "Proximal", "Distal"]}
NOT_A_BONE = re.compile(r"(?i)twist|roll(?!er)|\bik\b|ik[-_. ]|[-_. ]?ik$|pole|target|(^|[-_. ])pt[-_. ]|control|ctrl|helper|slot|socket|weapon|nub|leaf|[-_ ]end$|_end|end_|\bmch\b|^org-|share|dummy|volume|corrective")
SWINGS = re.compile(r"(?i)hair|tail|cape|cloak|skirt|ribbon|scarf|ponytail|braid|bang|robe|coat|cloth|ear(?!th)|breast|bust")
FACES = {"blink": ["blink", "eyesclosed", "eyeblink"], "blinkLeft": ["eyeblinkleft", "blinkl", "blinkleft"], "blinkRight": ["eyeblinkright", "blinkr", "blinkright"],
         "aa": ["visemeaa", "jawopen", "mouthopen", "aa", "a"], "oh": ["visemeo", "oh", "o"], "ou": ["visemeu", "ou", "u"], "ee": ["visemee", "ee", "e"], "ih": ["visemei", "ih", "i"],
         "happy": ["happy", "joy", "smile", "mouthsmile"], "angry": ["angry"], "sad": ["sad", "sorrow"], "surprised": ["surprised", "surprise"]}
T_WAY = {"UpperArm": "LowerArm", "LowerArm": "Hand"}
LEG_WAY = {"UpperLeg": "LowerLeg", "LowerLeg": "Foot"}


def tell(name: str) -> Tuple[str, str, str]:
    """A bone's name taken apart: side ("left", "right" or ""), the plain word, and its number."""
    n = re.split(r"[:|]", name)[-1]
    n = re.sub(r"(?i)^(cc_base_|def[-_]|j_bip_|j_sec_|bip0*\d*[-_ ]+|bone[-_ ](?=[a-z])|b[-_](?=[a-z])|sk_|skeleton_|jnt_|rig_|valvebiped[._]bip01_)", "", n)
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", n)).replace("_", " ").replace(".", " ").replace("-", " ").split()
    side = ""
    kept = []
    for p in parts:
        low = p.lower()
        if not side and low in ("l", "left", "lf", "lft"):
            side = "left"
        elif not side and low in ("r", "right", "rt", "rgt"):
            side = "right"
        elif low not in ("c", "m", "joint", "jnt", "bone", "bind", "def"):
            kept.append(low)
    word = "".join(kept)
    if not side:
        m = re.match(r"(left|right)(?=[a-z])", word) or re.search(r"(?<=[a-z])(left|right)$", word)
        if m:
            side, word = m.group(1), word.replace(m.group(1), "", 1)
    digits = "".join(re.findall(r"\d+", word))
    return side, re.sub(r"\d+", "", word), digits


def by_name(names: Sequence[str], parent: Sequence[int], bones: Sequence[int]) -> Dict[str, int]:
    """Which joint is which, as far as the names say. Of several with one name the one nearest the root counts."""
    def deep(j):
        n = 0
        while parent[j] >= 0:
            j, n = parent[j], n + 1
        return n

    def up(j):
        out = [j]
        while parent[out[-1]] >= 0:
            out.append(parent[out[-1]])
        return out
    told = {j: tell(names[j]) for j in bones if not NOT_A_BONE.search(re.split(r"[:|]", names[j])[-1])}
    out: Dict[str, int] = {}

    def pick(side, words, taken=()):
        for w in words:
            hits = [j for j, (s, word, _d) in told.items() if s == side and word == w and j not in taken]
            if hits:
                return min(hits, key=lambda j: (deep(j), told[j][2], j))
        return None
    for bone, words in WORDS.items():
        j = pick("", words)
        if j is not None:
            out[bone] = j
    for side in ("left", "right"):
        for part, words in SIDED.items():
            j = pick(side, words, out.values())
            if j is not None:
                out[side + part] = j
        if side + "UpperArm" not in out and side + "Shoulder" in out:                        # "shoulder, elbow, wrist": the shoulder is the arm
            out[side + "UpperArm"] = out.pop(side + "Shoulder")
        for f, words in FINGERS.items():
            chain = sorted((j for j, (s, w, _d) in told.items() if s == side and (w in words or w in [side[0] + x for x in words] or w in ["hand" + x for x in words])),
                           key=lambda j: (deep(j), told[j][2], j))
            _fingers(out, side, f, chain)
        for j, (s, w, d) in told.items():                                                       # Biped: Finger0 is the thumb, Finger01 its second joint
            if s == side and w == "finger" and d and int(d[0]) < 5:
                f, k = list(FINGERS)[int(d[0])], int(d[1:] or 0)
                if k < 3:
                    out[side + f + JOINTS.get(f, ["Proximal", "Intermediate", "Distal"])[k]] = j
    # the back: whatever lies between the hips and where the arms begin
    top = out.get("neck", out.get("head"))
    if "hips" in out and top is not None and out["hips"] in up(top):
        way = up(top)
        back = [j for j in way[1:way.index(out["hips"])] if j not in out.values()][::-1]
        if back:
            for b, j in zip({1: ["spine"], 2: ["spine", "chest"]}.get(len(back), ["spine", "chest", "upperChest"]), back if len(back) < 4 else [back[0], back[len(back) // 2], back[-1]]):
                out[b] = j
    return out


def _fingers(out: Dict[str, int], side: str, finger: str, chain: List[int]) -> None:
    for part, j in zip(JOINTS.get(finger, ["Proximal", "Intermediate", "Distal"]), chain):
        out[side + finger + part] = j


def _unit(v):
    return np.asarray(v, float) / max(np.linalg.norm(v), 1e-12)


def _roll(a: float) -> np.ndarray:
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _onto(a, b) -> np.ndarray:
    """The shortest turn that takes one direction to another."""
    a, b = _unit(a), _unit(b)
    c, v = float(a @ b), np.cross(a, b)
    if c < -0.99999:
        side = _unit(np.cross(a, [0.0, 0.0, 1.0] if abs(a[2]) < 0.9 else [0.0, 1.0, 0.0]))
        return 2 * np.outer(side, side) - np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def _square(v) -> np.ndarray:
    """A direction, or the axis it nearly is: a head held forward does not make the whole model lean."""
    v = _unit(v)
    k = int(np.abs(v).argmax())
    return np.sign(v[k]) * np.eye(3)[k] if abs(v[k]) > 0.9 else v


def stance(at: np.ndarray, who: Dict[str, int]) -> np.ndarray:
    """The turn that stands the model up, looking along +z."""
    top = who.get("neck", who.get("head"))
    feet = (at[who["leftFoot"]] + at[who["rightFoot"]]) / 2
    up = _square(at[top] - feet)
    left = at[who["leftUpperLeg"]] - at[who["rightUpperLeg"]] + at[who["leftUpperArm"]] - at[who["rightUpperArm"]]
    left = _square(left - up * (left @ up))
    left = _unit(left - up * (left @ up))
    return np.stack([left, up, np.cross(left, up)])


def in_a_t(at: np.ndarray, parent: Sequence[int], who: Dict[str, int]) -> Tuple[np.ndarray, np.ndarray]:
    """New places for the joints and how far each turned: arms and fingers straight out, palms down, legs straight down, toes ahead."""
    n = len(at)
    turn: List[Optional[np.ndarray]] = [None] * n
    for side, x in (("left", 1.0), ("right", -1.0)):
        g = lambda b: who.get(side + b)
        for table, way in ((T_WAY, (x, 0, 0)), (LEG_WAY, (0, -1, 0))):
            for a, b in table.items():
                turn[g(a)] = _onto(at[g(b)] - at[g(a)], way)
        hand = turn[g("LowerArm")]
        knuckles = [g(f + "Proximal") for f in ("Index", "Middle", "Ring", "Little")]
        knuckles = [k for k in knuckles if k is not None and np.linalg.norm(at[k] - at[g("Hand")]) > 1e-6]
        if knuckles:
            hand = _onto(hand @ (at[knuckles].mean(0) - at[g("Hand")]), (x, 0, 0)) @ hand
            if len(knuckles) > 1:                                                         # the forefinger in front, or the grips turn the wrong way
                across = hand @ (at[knuckles[0]] - at[knuckles[-1]])
                a = np.arctan2(-across[1], across[2])
                hand = _roll(-a) @ hand
                for b, part in (("UpperArm", 1 / 3), ("LowerArm", 2 / 3)):                # all of it at the wrist would wring the sleeve like a cloth
                    turn[g(b)] = _roll(-a * part) @ turn[g(b)]
        turn[g("Hand")] = hand
        for f in ("Index", "Middle", "Ring", "Little"):
            js = [g(f + p) for p in ("Proximal", "Intermediate", "Distal")]
            for a, b in zip(js, js[1:]):
                if a is not None and b is not None:
                    turn[a] = _onto(hand @ (at[b] - at[a]), (x, 0, 0)) @ hand
        foot = np.eye(3)
        if g("Toes") is not None:
            ahead = at[g("Toes")] - at[g("Foot")]
            if np.hypot(ahead[0], ahead[2]) > 1e-6 and ahead[2] > 0:
                foot = _onto((ahead[0], 0, ahead[2]), (0, 0, 1))
        turn[g("Foot")] = foot
    new = at.copy()
    for j in _order(parent):
        p = parent[j]
        if turn[j] is None:
            turn[j] = turn[p] if p >= 0 and j not in (who["hips"], who.get("spine")) else np.eye(3)
        if p >= 0:
            new[j] = new[p] + turn[p] @ (at[j] - at[p])
    return new, np.stack(turn)


def _order(parent: Sequence[int]) -> List[int]:
    out, seen = [], set()

    def add(j):
        if j not in seen:
            if parent[j] >= 0:
                add(parent[j])
            seen.add(j)
            out.append(j)
    for j in range(len(parent)):
        add(j)
    return out


def _triangles(g: Gltf, prim: Dict[str, Any], count: int) -> Optional[np.ndarray]:
    mode = prim.get("mode", 4)
    idx = g.read_accessor(prim["indices"]).astype(np.int64) if "indices" in prim else np.arange(count)
    if mode == 4:
        return idx[:len(idx) // 3 * 3].reshape(-1, 3)
    if mode == 5:
        t = np.stack([idx[:-2], idx[1:-1], idx[2:]], 1)
        t[1::2] = t[1::2][:, [1, 0, 2]]
        return t
    if mode == 6:
        return np.stack([np.full(len(idx) - 2, idx[0]), idx[1:-1], idx[2:]], 1)
    return None                                                                        # points and lines


def read(g: Gltf, drop: str = "", log: Callable[[str], None] = print) -> Dict[str, Any]:
    """The model as plain arrays in the pose it was bound in: joints (names, parent, place) and pieces (skin, weights, triangles, material)."""
    doc = g.doc
    need = set(doc.get("extensionsRequired", [])) & {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_mesh_quantization"}
    if need - {"KHR_mesh_quantization"}:
        raise ManifestError("import-model: the file is packed with %s; save it again without compression (Blender: export with Compression off)" % ", ".join(sorted(need)))
    nodes, parents = doc.get("nodes", []), g.node_parents()
    names = [str(n.get("name") or "node_%d" % i) for i, n in enumerate(nodes)]
    world = g.node_world_matrices()
    skins = doc.get("skins", [])
    joints = {j for s in skins for j in s["joints"]}
    inverse: List[np.ndarray] = []
    for s in skins:
        inverse.append(g.read_accessor(s["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1).astype(float) if "inverseBindMatrices" in s else np.tile(np.eye(4), (len(s["joints"]), 1, 1)))
    bind: Dict[int, np.ndarray] = {}
    agreed = bool(skins)
    for s, inv in zip(skins, inverse):
        for j, m in zip(s["joints"], inv):
            if abs(np.linalg.det(m)) < 1e-12:
                agreed = False
                continue
            b = np.linalg.inv(m)
            if j in bind and np.abs(b - bind[j]).max() > 1e-3 * max(1.0, np.abs(bind[j]).max()):
                agreed = False                                                          # two skins, two spaces: only the pose of the nodes joins them
            bind[j] = b
    if agreed:                                                                         # the pose it was bound in; the nodes may hold a frame of some clip
        done: Dict[int, np.ndarray] = {}

        def solve(i):
            if i not in done:
                p = parents.get(i)
                done[i] = bind[i] if i in bind else (solve(p) @ g.node_local_matrix(i) if p is not None and _under(p, bind, parents) else None)
            return done[i]
        placed = {i: solve(i) for i in range(len(nodes))}
        top = [j for j in joints if not _under(parents.get(j), bind, parents)]
        for i in range(len(nodes)):                                                    # what hangs on no joint: moved as the root joint was
            if placed[i] is None:
                t = top[0]
                placed[i] = bind[t] @ np.linalg.inv(world[t]) @ world[i]
        world = [placed[i] for i in range(len(nodes))]
    pieces, dropped, rigid = [], [], []
    for i, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        mesh = doc["meshes"][node["mesh"]]
        if drop and (re.search(drop, names[i]) or re.search(drop, str(mesh.get("name", "")))):
            dropped.append(names[i])
            continue
        skin = node.get("skin")
        for prim in mesh["primitives"]:
            a = prim["attributes"]
            pos = g.read_accessor(a["POSITION"]).astype(float)
            tri = _triangles(g, prim, len(pos))
            if tri is None or not len(tri):
                continue
            nrm = g.read_accessor(a["NORMAL"]).astype(float) if "NORMAL" in a else None
            shapes = [{k: g.read_accessor(t[k]).astype(float) for k in ("POSITION", "NORMAL") if k in t} for t in prim.get("targets", [])]
            if skin is None:
                p: Optional[int] = i
                while p is not None and p not in joints:
                    p = parents.get(p)
                ids, w = np.full((len(pos), 1), -1 if p is None else p), np.ones((len(pos), 1))
                M = np.tile(world[i], (len(pos), 1, 1))
                rigid.append(names[i])
            else:
                js, ws = [], []
                for k in range(4):
                    if "JOINTS_%d" % k in a:
                        js.append(np.asarray(skins[skin]["joints"])[g.read_accessor(a["JOINTS_%d" % k]).astype(int)])
                        ws.append(g.read_accessor(a["WEIGHTS_%d" % k]).astype(float))
                slot = [g.read_accessor(a["JOINTS_%d" % k]).astype(int) for k in range(len(js))]
                ids, w, slot = np.concatenate(js, 1), np.concatenate(ws, 1), np.concatenate(slot, 1)
                w = w / np.maximum(w.sum(1, keepdims=True), 1e-9)
                S = np.stack([world[j] @ m for j, m in zip(skins[skin]["joints"], inverse[skin])])
                M = np.einsum("vk,vkij->vij", w, S[slot])
            piece = {"node": names[i], "mesh": str(mesh.get("name") or names[i]), "material": prim.get("material", -1), "tri": tri, "ids": ids, "w": w,
                     "uv": g.read_accessor(a["TEXCOORD_0"]).astype(float) if "TEXCOORD_0" in a else None,
                     "uv1": g.read_accessor(a["TEXCOORD_1"]).astype(float) if "TEXCOORD_1" in a else None,
                     "color": g.read_accessor(a["COLOR_0"]).astype(float) if "COLOR_0" in a else None,
                     "shape_names": list(mesh.get("extras", {}).get("targetNames", [])) if isinstance(mesh.get("extras"), dict) else []}
            piece["pos"] = np.einsum("vij,vj->vi", M[:, :3, :3], pos) + M[:, :3, 3]
            piece["nrm"] = _units(np.einsum("vij,vj->vi", M[:, :3, :3], nrm)) if nrm is not None else None
            piece["shapes"] = [{k: np.einsum("vij,vj->vi", M[:, :3, :3], v) for k, v in s.items()} for s in shapes]
            if np.linalg.det(M[0, :3, :3]) < 0:                                        # mirrored halves are drawn inside out otherwise
                piece["tri"] = tri[:, [0, 2, 1]]
            pieces.append(piece)
    if not pieces:
        raise ManifestError("import-model: no mesh left in the model" + (" after --drop %s" % drop if dropped else ""))
    return {"names": names, "parents": parents, "world": world, "seen": g.node_world_matrices(), "joints": joints, "pieces": pieces, "dropped": dropped, "rigid": sorted(set(rigid)), "bound": agreed}


def _under(p: Optional[int], bind: Dict[int, Any], parents: Dict[int, int]) -> bool:
    while p is not None:
        if p in bind:
            return True
        p = parents.get(p)
    return False


def _units(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


def skeleton(m: Dict[str, Any]) -> Dict[str, Any]:
    """The joints that carry skin or a piece, and what lies between them, renumbered. Control bones that move nothing are left out."""
    used = set()
    for p in m["pieces"]:
        used |= set(np.unique(p["ids"][p["w"] > 1e-4]).tolist())
    used.discard(-1)
    keep = set()
    for j in used:
        k: Optional[int] = j
        while k is not None:
            if k in m["joints"]:
                keep.add(k)
            k = m["parents"].get(k)
    keep |= {j for j in m["joints"] if tell(m["names"][j])[1] in ("head", "eye", "toebase", "toes", "ball", "hand", "foot")}
    order = sorted(keep)
    at = {j: i for i, j in enumerate(order)}

    def above(j):
        p = m["parents"].get(j)
        while p is not None and p not in at:
            p = m["parents"].get(p)
        return at[p] if p is not None else -1
    return {"index": at, "names": [m["names"][j] for j in order], "parent": [above(j) for j in order], "at": np.array([m["world"][j][:3, 3] for j in order]), "seen": np.array([m["seen"][j][:3, 3] for j in order]), "used": {at[j] for j in used}}


def find_bones(sk: Dict[str, Any], given: Optional[Dict[str, str]], log: Callable[[str], None] = print) -> Tuple[Dict[str, int], str]:
    """Which joint is which part of a person: what the owner wrote, then names, then the shape of the skeleton."""
    from .drawn_creature import person_joints
    names, parent = sk["names"], sk["parent"]
    who = by_name(names, parent, range(len(names)))
    how = "names"
    missing = [b for b in REQUIRED_BONES if b not in who and not (given or {}).get(b)]
    if missing:
        try:
            low = sorted(sk["used"] | {j for u in sk["used"] for j in _above(u, parent)})      # only what carries skin has a say
            renum = {j: i for i, j in enumerate(low)}
            up = [next((renum[a] for a in _above(j, parent) if a in renum), -1) for j in low]
            sat = sk["seen"][low]                                                         # as a viewer shows it: there up is up, whatever space it was bound in
            shape = None
            for lay in (sat, sat[:, [0, 2, 1]] * [1, 1, -1], sat[:, [0, 2, 1]] * [1, -1, 1]):          # standing; or lying down, as raw files of some programs do
                try:
                    root = _trunk(up, lay)
                    shape = {b: low[root["keep"][j]] for b, j in person_joints(*_from(root, up, lay)).items()}
                    break
                except ManifestError as e:
                    said = e
            if shape is None:
                raise said
            if "leftToes" in shape and "rightToes" in shape:                              # its toes say which way it looks, and so which hand is the left one
                R = stance(sk["seen"], shape)
                if sum(float((R @ (sk["seen"][shape[s + "Toes"]] - sk["seen"][shape[s + "Foot"]]))[2]) for s in ("left", "right")) < 0:
                    shape = {(("right" + b[4:]) if b.startswith("left") else ("left" + b[5:]) if b.startswith("right") else b): j for b, j in shape.items()}
            shape.update(_find_fingers(parent, sk["seen"], shape))
            for b in shape:
                who.setdefault(b, shape[b])
            how = "shape" if len(missing) > len(REQUIRED_BONES) // 2 else "names and shape"
            if how == "shape":
                who = {**shape}
        except (ManifestError, StopIteration, ValueError, IndexError, KeyError) as e:
            log("[lumina] import: the skeleton's shape does not say it either: %s" % str(e).replace("draw-creature: `upright` needs", "it needs"))
    for b, n in (given or {}).items():
        if not n:
            who.pop(b, None)
        elif n in names:
            who[b] = names.index(n)
        else:
            raise ManifestError("import-model: bones.yaml: %s: the model has no bone called %s" % (b, n))
    return who, how


def _find_fingers(parent: Sequence[int], at: np.ndarray, who: Dict[str, int]) -> Dict[str, int]:
    """Fingers of a hand whose bones have no names: the thumb starts nearest the wrist, the others follow in their distance from it."""
    out: Dict[str, int] = {}
    kids = lambda j: [k for k, p in enumerate(parent) if p == j]
    for side in ("left", "right"):
        hand = who[side + "Hand"]
        ahead = _unit(at[hand] - at[who[side + "LowerArm"]])
        rows = []
        for k in kids(hand):
            row = [k]
            while len(kids(row[-1])) == 1:
                row.append(kids(row[-1])[0])
            if len(row) > 1:
                rows.append(row)
        if not 4 <= len(rows) <= 5:
            continue
        thumb = min(rows, key=lambda r: float((at[r[0]] - at[hand]) @ ahead))
        rest = sorted((r for r in rows if r is not thumb), key=lambda r: float(np.linalg.norm(at[r[0]] - at[thumb[0]])))
        for f, row in zip(["Thumb", "Index", "Middle", "Ring", "Little"], [thumb] + rest):
            _fingers(out, side, f, row)
    return out


def _above(j: int, parent: Sequence[int]) -> List[int]:
    out = []
    while parent[j] >= 0:
        j = parent[j]
        out.append(j)
    return out


def _trunk(parent: List[int], at: np.ndarray) -> Dict[str, Any]:
    """Where the person begins: the joint both legs hang on, whatever roots lie above it."""
    kids = lambda j: [k for k, p in enumerate(parent) if p == j]
    below = lambda j: [j] + [x for k in kids(j) for x in below(k)]
    h = float(np.ptp(at[:, 1]))
    best = None
    for j in range(len(parent)):
        legs = [k for k in kids(j) if at[below(k), 1].min() < at[:, 1].min() + 0.15 * h and at[below(k), 1].max() < at[j, 1] + 0.1 * h]
        if len(legs) >= 2 and any(at[below(k), 1].max() > at[:, 1].max() - 0.25 * h for k in kids(j)):
            best = j
    if best is None:
        raise ManifestError("no joint has two legs under it and a head above it")
    return {"root": best, "keep": below(best)}


def _from(root: Dict[str, Any], parent: List[int], at: np.ndarray) -> Tuple[np.ndarray, List[int]]:
    at_ = {j: i for i, j in enumerate(root["keep"])}
    return at[root["keep"]], [-1 if j == root["root"] else at_[parent[j]] for j in root["keep"]]


def bring(m: Dict[str, Any], sk: Dict[str, Any], who: Dict[str, int], height: Optional[float], log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Joints and skin upright, in metres and in a T, standing on the floor."""
    names, parent = sk["names"], list(sk["parent"])
    for side in ("left", "right"):                                                    # feet that hang on a control bone go back on their legs
        for chain in (("UpperLeg", "LowerLeg", "Foot", "Toes"), ("UpperArm", "LowerArm", "Hand")):
            js = [who[side + b] for b in chain if side + b in who]
            for a, b in zip(js, js[1:]):
                if a not in _above(b, parent):
                    log("[lumina] import: %s did not hang on %s; it does now" % (names[b], names[a]))
                    if b in _above(a, parent):
                        raise ManifestError("import-model: %s hangs on %s: is bones.yaml the right way round?" % (names[a], names[b]))
                    parent[b] = a
        for a, b in (("spine", "hips"), (side + "UpperLeg", "hips")):
            if a in who and who[b] not in _above(who[a], parent):
                if who[a] in _above(who[b], parent):
                    raise ManifestError("import-model: %s hangs on %s: is bones.yaml the right way round?" % (names[who[b]], names[who[a]]))
                parent[who[a]] = who[b]
    R = stance(sk["at"], who)
    at = sk["at"] @ R.T
    skin = [p["pos"] @ R.T for p in m["pieces"]]
    tall = float(max(s[:, 1].max() for s in skin) - min(s[:, 1].min() for s in skin))
    if height:
        k, why = height / tall, "as asked"
    elif 0.8 <= tall <= 2.2:
        k, why = 1.0, "as made"
    elif 80 <= tall <= 220:
        k, why = 0.01, "it was in centimetres"
    else:
        k, why = 1.7 / tall, "no person is %.3g units tall: made 1.70 m, or say --height" % tall
    ahead = np.mean([at[who[s + "Toes"]][2] - at[who[s + "Foot"]][2] for s in ("left", "right") if s + "Toes" in who] or [1.0])
    if ahead < 0:
        raise ManifestError("import-model: its toes point backwards once its left hand is on the left: left and right are swapped in bones.yaml, or the names lie")
    new, turn = in_a_t(at * k, parent, who)
    low = np.inf
    for p, s in zip(m["pieces"], skin):
        ids = np.array([[sk["index"].get(int(j), who["hips"]) for j in row] for row in p["ids"]]) if len(p["ids"]) < 64 else _look(sk["index"], p["ids"], who["hips"])
        T = turn[ids]                                                                  # v, k, 3, 3
        there = np.einsum("vkij,vkj->vki", T, (s * k)[:, None, :] - (at * k)[ids]) + new[ids]
        L = np.einsum("vk,vkij->vij", p["w"], T)
        turned = np.einsum("vij,jl->vil", L, R)
        p.update(ids=ids, pos=np.einsum("vk,vki->vi", p["w"], there), nrm=_units(np.einsum("vij,vj->vi", turned, p["nrm"])) if p["nrm"] is not None else None,
                 shapes=[{n: np.einsum("vij,vj->vi", turned, v) * (k if n == "POSITION" else 1.0) for n, v in sh.items()} for sh in p["shapes"]])
        low = min(low, p["pos"][:, 1].min())
    shift = np.array([-new[who["hips"]][0], -low, -new[who["hips"]][2]])
    for p in m["pieces"]:
        p["pos"] = p["pos"] + shift
    bend = {b: round(float(np.degrees(np.arccos(np.clip((np.trace(turn[who[b]]) - 1) / 2, -1, 1)))), 1) for b in ("leftUpperArm", "rightUpperArm", "leftUpperLeg", "rightUpperLeg", "leftHand", "rightHand")}
    return {"names": names, "parent": parent, "at": new + shift, "scale": k, "why": why, "height": tall * k, "turned": bend}


def _look(index: Dict[int, int], ids: np.ndarray, default: int) -> np.ndarray:
    table = np.full(int(max(ids.max(), max(index))) + 2, default)
    for a, b in index.items():
        table[a] = b
    return table[ids]                                                                  # -1, on no joint, is the last entry: the hips


def _picture(g: Gltf, info: Optional[Dict[str, Any]]) -> Optional[Tuple[int, bytes]]:
    if info is None:
        return None
    t = g.doc["textures"][info["index"]]
    src = t.get("source", t.get("extensions", {}).get("EXT_texture_webp", {}).get("source"))
    if src is None:
        raise ManifestError("import-model: a texture is stored as %s; save the model again with PNG or JPEG pictures" % ", ".join(t.get("extensions", {})))
    data, mime = g.image_bytes(src)
    if data[:8] != b"\x89PNG\r\n\x1a\n" and data[:2] != b"\xff\xd8":
        from PIL import Image
        b = io.BytesIO()
        Image.open(io.BytesIO(data)).save(b, "PNG")
        data = b.getvalue()
    return src, data


def write(path: Path, name: str, g: Gltf, m: Dict[str, Any], body: Dict[str, Any], who: Dict[str, int], license_: str) -> Dict[str, Any]:
    """One VRM 1.0 file. Returns the materials with what they were taken for, the face shapes and what swings."""
    from PIL import Image
    b = GlbBuilder()
    at, parent = body["at"], body["parent"]
    nodes = []
    for j, n in enumerate(body["names"]):
        node: Dict[str, Any] = {"name": n, "translation": [float(v) for v in (at[j] - at[parent[j]] if parent[j] >= 0 else at[j])]}
        kids = [k for k, p in enumerate(parent) if p == j]
        if kids:
            node["children"] = kids
        nodes.append(node)
    inv = np.tile(np.eye(4), (len(at), 1, 1))
    inv[:, :3, 3] = -at
    skin = {"joints": list(range(len(at))), "inverseBindMatrices": b.add_accessor(inv.transpose(0, 2, 1).reshape(-1, 16).astype(np.float32), type_override="MAT4")}
    images: List[Dict[str, Any]] = []
    textures: List[Dict[str, Any]] = []
    where: Dict[int, int] = {}

    def picture(key, data, label):
        if key not in where:
            images.append({"name": label, "bufferView": b.add_bytes(data), "mimeType": "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"})
            textures.append({"source": len(images) - 1})
            where[key] = len(textures) - 1
        return where[key]
    materials: List[Dict[str, Any]] = []
    made: Dict[Any, int] = {}
    lost = set()

    def material(p, k):
        src = g.doc["materials"][p["material"]] if p["material"] >= 0 else {"name": "plain"}
        pbr = src.get("pbrMetallicRoughness", {})
        info, factor = pbr.get("baseColorTexture"), list(pbr.get("baseColorFactor", [1, 1, 1, 1]))
        sg = src.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness")
        if sg:
            info, factor = sg.get("diffuseTexture", info), list(sg.get("diffuseFactor", factor))
        for what, on in (("normal map", src.get("normalTexture")), ("roughness and metal map", pbr.get("metallicRoughnessTexture"))):
            if on:
                lost.add(what)
        painted = info is None and p["color"] is not None and np.ptp(p["color"][:, :3], axis=0).max() > 0.004
        key = (p["material"], k if painted else -1)
        if key in made:
            return made[key], painted
        out: Dict[str, Any] = {"name": str(src.get("name") or "material_%d" % len(materials)) + ("_%d" % k if painted and (p["material"], "seen") in made else ""), "pbrMetallicRoughness": {"baseColorFactor": factor, "metallicFactor": float(pbr.get("metallicFactor", 0.0 if "metallicFactor" not in pbr else 1.0)), "roughnessFactor": float(pbr.get("roughnessFactor", 1.0))}}
        made[(p["material"], "seen")] = -1
        for f in ("emissiveFactor", "alphaMode", "alphaCutoff", "doubleSided"):
            if f in src:
                out[f] = src[f]
        got = _picture(g, info)
        if got:
            tex = {"index": picture(got[0], got[1], str(g.doc["images"][got[0]].get("name") or "picture_%d" % got[0]))}
            if "KHR_texture_transform" in info.get("extensions", {}):
                tex["extensions"] = {"KHR_texture_transform": info["extensions"]["KHR_texture_transform"]}
            out["pbrMetallicRoughness"]["baseColorTexture"] = tex
        elif painted:                                                                 # colours kept in the points: a small picture of them
            c = np.clip(p["color"][:, :3], 0, 1)
            srgb = np.round(np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055) * 63).astype(int)
            tones, which = np.unique(srgb, axis=0, return_inverse=True)
            n = int(np.ceil(np.sqrt(len(tones))))
            page = np.zeros((n * n, 3), np.uint8)
            page[:len(tones)] = np.round(tones / 63 * 255)
            f = io.BytesIO()
            Image.fromarray(page.reshape(n, n, 3)).resize((n * 4, n * 4), Image.NEAREST).save(f, "PNG")
            which = which.reshape(-1)
            p["uv"] = np.stack([(which % n + 0.5) / n, (which // n + 0.5) / n], 1)
            out["pbrMetallicRoughness"]["baseColorTexture"] = {"index": picture("points_%d" % k, f.getvalue(), "colours_%d" % k)}
        materials.append(out)
        made[key] = len(materials) - 1
        return made[key], painted
    meshes: List[Dict[str, Any]] = []
    slot: Dict[Tuple[str, int], int] = {}
    faces: Dict[str, List[Dict[str, Any]]] = {}
    for k, p in enumerate(m["pieces"]):
        mat, _ = material(p, k)
        info = (g.doc["materials"][p["material"]].get("pbrMetallicRoughness", {}).get("baseColorTexture") or {}) if p["material"] >= 0 else {}
        uv = p["uv1"] if info.get("texCoord") == 1 and p["uv1"] is not None else p["uv"]
        first = np.argsort(-p["w"], axis=1)[:, :4]
        w, ids = np.take_along_axis(p["w"], first, 1), np.take_along_axis(p["ids"], first, 1)
        w = np.pad(w / np.maximum(w.sum(1, keepdims=True), 1e-9), ((0, 0), (0, 4 - w.shape[1])))
        ids = np.where(w > 0, np.pad(ids, ((0, 0), (0, 4 - ids.shape[1]))), 0)
        attr = {"POSITION": b.add_accessor(p["pos"].astype(np.float32), ARRAY_BUFFER, with_bounds=True), "JOINTS_0": b.add_accessor(ids.astype(np.uint16), ARRAY_BUFFER),
                "WEIGHTS_0": b.add_accessor(w.astype(np.float32), ARRAY_BUFFER)}
        if p["nrm"] is not None:
            attr["NORMAL"] = b.add_accessor(p["nrm"].astype(np.float32), ARRAY_BUFFER)
        attr["TEXCOORD_0"] = b.add_accessor((uv if uv is not None else np.zeros((len(p["pos"]), 2))).astype(np.float32), ARRAY_BUFFER)
        prim: Dict[str, Any] = {"attributes": attr, "indices": b.add_accessor(p["tri"].reshape(-1).astype(np.uint32), ELEMENT_ARRAY_BUFFER), "material": mat}
        if p["shapes"]:
            prim["targets"] = [{n: b.add_accessor(v.astype(np.float32), ARRAY_BUFFER, with_bounds=n == "POSITION") for n, v in s.items()} for s in p["shapes"]]
        key = (p["node"], len(p["shapes"]))
        if key not in slot:
            slot[key] = len(meshes)
            meshes.append({"name": p["mesh"], "primitives": []})
            if p["shape_names"]:
                meshes[-1]["extras"] = {"targetNames": p["shape_names"]}
            nodes.append({"name": p["node"] if p["node"] not in body["names"] else p["node"] + "_mesh", "mesh": slot[key], "skin": 0})
            for e, words in FACES.items():
                plain = [re.sub(r"[^a-z]", "", re.split(r"[.:]", s)[-1].lower()) for s in p["shape_names"]]
                hit = next((plain.index(x) for x in words if x in plain), None)
                if hit is not None:
                    faces.setdefault(e, []).append({"node": len(nodes) - 1, "index": hit, "weight": 1.0})
        meshes[slot[key]]["primitives"].append(prim)
    if "blink" not in faces and "blinkLeft" in faces and "blinkRight" in faces:
        faces["blink"] = faces["blinkLeft"] + faces["blinkRight"]
    swings = []
    named = set(who.values())
    for j, n in enumerate(body["names"]):
        if j in named or not SWINGS.search(n) or (parent[j] >= 0 and parent[j] not in named and SWINGS.search(body["names"][parent[j]])):
            continue
        chain = [j]
        while True:
            kids = [k for k, p in enumerate(parent) if p == chain[-1] and k not in named]
            if len(kids) != 1:
                break
            chain.append(kids[0])
        if len(chain) > 1:
            swings.append(chain)
    roots = [j for j, p in enumerate(parent) if p < 0]
    doc: Dict[str, Any] = {"asset": {"version": "2.0", "generator": "lumina import-model"}, "scene": 0, "scenes": [{"nodes": roots + list(range(len(at), len(nodes)))}], "nodes": nodes,
           "meshes": meshes, "skins": [skin], "materials": materials, "extensionsUsed": ["VRMC_vrm"] + (["VRMC_springBone"] if swings else []),
           "extensions": {"VRMC_vrm": {"specVersion": "1.0", "meta": {"name": name, "version": "1", "authors": [license_ or "not stated"], "licenseUrl": "https://vrm.dev/licenses/1.0/"},
                                       "humanoid": {"humanBones": {h: {"node": j} for h, j in sorted(who.items())}},
                                       "expressions": {"preset": {e: {"morphTargetBinds": v} for e, v in faces.items()}}, "lookAt": {"offsetFromHeadBone": [0, 0.06, 0.08], "type": "bone"}}}}
    if images:
        doc.update(images=images, textures=textures)
    if swings:
        doc["extensions"]["VRMC_springBone"] = {"specVersion": "1.0", "springs": [{"name": body["names"][c[0]], "joints": [{"node": j, "stiffness": 1.2, "dragForce": 0.45, "gravityPower": 0.12, "gravityDir": [0, -1, 0], "hitRadius": 0.02} for j in c]} for c in swings]}
    path.write_bytes(b.finish(doc))
    from .material_classifier import classify
    return {"materials": {x["name"]: classify(x["name"], (), x) for x in materials}, "faces": sorted(faces), "swings": [body["names"][c[0]] for c in swings], "not_used": sorted(lost)}


def clips(path: Path, g: Gltf, sk: Dict[str, Any], who: Dict[str, int], body: Dict[str, Any], out: Path, ident: str, license_: str, log: Callable[[str], None]) -> List[str]:
    """Its own animations as Lumina clips: they play on it, and on every other hero."""
    from .motion_retargeter import MotionError, retarget_pos_rot, sample_gltf_animation
    names = [str(a.get("name") or "clip_%d" % i) for i, a in enumerate(g.doc.get("animations", []))]
    if not names:
        return []
    if "chest" not in who:
        log("[lumina] warning: import: its %d clips were left out: they need two joints in the back, and it has one" % len(names))
        return []
    where = {n: i for i, n in reversed(list(enumerate(str(x.get("name", "node_%d" % i)) for i, x in enumerate(g.doc["nodes"]))))}
    idx = {b: where[sk["names"][j]] for b, j in who.items()}
    done = []
    out.mkdir(parents=True, exist_ok=True)
    for n in names:
        try:
            pos, rot, ft, _ = sample_gltf_animation(str(path), n, 60.0)
            bone = lambda P, a, b: float(np.linalg.norm(P[idx[a]] - P[idx[b]]))
            there = float(np.linalg.norm(body["at"][who["leftUpperLeg"]] - body["at"][who["leftLowerLeg"]]))
            clip = retarget_pos_rot(pos, rot, ft, there / max(bone(pos[0], "leftUpperLeg", "leftLowerLeg"), 1e-9), False, idx, False, False)
        except (MotionError, GltfError, IndexError, KeyError) as e:
            log("[lumina] warning: import: clip %s was left out: %s" % (n, e))
            continue
        c = "%s_%s" % (ident, re.sub(r"[^a-z0-9]+", "_", re.split(r"[|]", n)[-1].lower()).strip("_") or "clip")
        head = {"schema_version": 1, "id": c, "display_name": n, "source": path.name, "license": license_ or "not stated", "attribution": license_, "frames_used": [0, len(pos)], "mirrored": False, "animation": n}
        (out / (c + ".lumina_motion.json")).write_text(json.dumps({**head, **clip}, sort_keys=True, separators=(",", ":")) + "\n")
        done.append(c)
    return done


def rigged(g: Gltf, out: Path, config: Dict[str, Any], log: Callable[[str], None]) -> Gltf:
    """A model without bones: the rig model finds them. The mesh and its paint stay the owner's."""
    import shlex
    from .drawn_creature import bare, far_run, fit_rig, read_rig
    cfg = config.get("rig") or {}
    if not (cfg.get("python") and cfg.get("code")):
        raise ManifestError("import-model: the model has no bones. Give it some in Blender or Mixamo, or set up the rig model (`rig:` in the generators file, docs/SETUP.md) and run this again")
    m = read(g)
    V, F, n = [], [], 0
    for p in m["pieces"]:
        V.append(p["pos"])
        F.append(p["tri"] + n)
        n += len(p["pos"])
    V, F = np.concatenate(V), np.concatenate(F)
    _, first, back = np.unique(np.round(V / np.ptp(V, axis=0).max(), 6), axis=0, return_index=True, return_inverse=True)      # one skin again: seams of the paint are no gaps
    back = back.reshape(-1)
    v, f = V[first], back[F]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    rig_file = out / "rig.glb"
    if not rig_file.is_file():
        bare(out / "bare.glb", v, f)
        q = shlex.quote
        log("[lumina] import: no bones in it; the rig model looks for them")
        far_run(cfg, [out / "bare.glb"], 'W="$PWD" && cd %s && %s demo.py --input "$W/bare.glb" --output "$W/rig.glb"' % (q(cfg["code"]), q(cfg["python"])), [rig_file], "finding its bones")
    rig = read_rig(rig_file)
    rest, W = fit_rig(rig, v, f)
    W = W[back]
    doc = json.loads(json.dumps(g.doc))
    for node in doc["nodes"]:
        node.pop("skin", None)
    return _with_rig(g, doc, m, rest, W, rig)


def _with_rig(g: Gltf, doc: Dict[str, Any], m: Dict[str, Any], rest: np.ndarray, W: np.ndarray, rig: Dict[str, Any]) -> Gltf:
    out = Gltf(doc, g.bin)
    out._external_images = g._external_images
    k = len(doc["nodes"])
    out.found = {"names": ["bone_%d" % i for i in range(len(rest))], "parent": list(rig["parent"]), "rest": rest, "W": W, "first": k, "pieces": m}
    return out


def _moves(bundle: Path, style: str, log: Callable[[str], None]) -> List[str]:
    """An idle, hits, a fall and a death for its own body."""
    from .motion_gen.body_plan import humanoid_plan
    from .motion_gen.moves import generate, load_move, load_profile
    from .motion_gen.skeleton import humanoid_from_bundle
    samples = Path(__file__).resolve().parents[2] / "project/samples"
    if not (samples / "styles" / (style + ".style.yaml")).is_file():
        raise ManifestError("import-model: no style %s; there are: %s" % (style, ", ".join(sorted(p.name[:-11] for p in (samples / "styles").glob("*.style.yaml")))))
    sk = humanoid_from_bundle(str(bundle))
    plan, prof, done = humanoid_plan(sk), load_profile(str(samples / "styles" / (style + ".style.yaml"))), []
    (bundle / "moves").mkdir(exist_ok=True)
    for name in ("idle_commanding", "react_hit_light", "react_hit_heavy", "knockdown", "death"):
        clip = generate(sk, plan, load_move(str(samples / "moves" / (name + ".move.yaml"))), prof, None)
        (bundle / "moves" / (clip["id"] + ".lumina_motion.json")).write_text(json.dumps(clip, separators=(",", ":")))
        done.append(clip["id"])
    return done


def import_model(model: str, out_dir: str, ident: Optional[str] = None, height: Optional[float] = None, drop: str = "", license_: str = "", bones: Optional[str] = None,
                 style: str = "light_quick", compile_: bool = True, config: Optional[str] = None, log: Callable[[str], None] = print) -> Dict[str, Any]:
    import yaml
    path, out = Path(model), Path(out_dir)
    if path.suffix.lower() not in (".glb", ".gltf"):
        raise ManifestError("import-model: %s: only .glb and .gltf are read. %s" % (path.name, "A .vrm needs no import: name it as `source:` in a character recipe" if path.suffix.lower() == ".vrm" else "Open it in Blender and export it as glTF binary (.glb)"))
    try:
        g = Gltf.load(str(path))
    except (GltfError, OSError, ValueError) as e:
        raise ManifestError("import-model: %s: %s" % (path.name, e))
    if "VRM" in g.doc.get("extensions", {}) or "VRMC_vrm" in g.doc.get("extensions", {}):
        raise ManifestError("import-model: %s is a VRM already: name it as `source:` in a character recipe" % path.name)
    ident = ident or re.sub(r"[^a-z0-9]+", "_", path.stem.lower()).strip("_") or "hero"
    out.mkdir(parents=True, exist_ok=True)
    had = bool(g.doc.get("skins"))
    if had:
        m = read(g, drop, log)
        sk = skeleton(m)
    else:
        from .drawn_hair import load_config
        g = rigged(g, out, load_config(config), log)
        m, f = g.found["pieces"], g.found
        n = 0
        for p in m["pieces"]:
            w = f["W"][n:n + len(p["pos"])]
            n += len(p["pos"])
            ids = np.argsort(-w, axis=1)[:, :4]
            p.update(ids=ids, w=np.take_along_axis(w, ids, 1))
            p["w"] = p["w"] / np.maximum(p["w"].sum(1, keepdims=True), 1e-9)
        sk = {"index": {i: i for i in range(len(f["rest"]))}, "names": f["names"], "parent": f["parent"], "at": f["rest"], "seen": f["rest"], "used": set(range(len(f["rest"])))}
    table = Path(bones) if bones else out / "bones.yaml"
    given = None
    if table.is_file():
        t = load_yaml(str(table))
        given = {str(k): (str(v) if v else "") for k, v in ((t or {}).get("bones") or {}).items() if v or k not in REQUIRED_BONES}
    who, how = find_bones(sk, given, log)
    missing = [b for b in REQUIRED_BONES if b not in who]
    lines = ["# Which bone of %s is which part of a person. Change a name and run import-model again; leave it empty for \"has none\"." % path.name, "version: 1", "bones:"]
    order = ["hips", "spine", "chest", "upperChest", "neck", "head", "jaw"] + [s + p for s in ("left", "right") for p in SIDED] + sorted(b for b in who if any(b[4 if b.startswith("left") else 5:].startswith(f) for f in FINGERS))
    lines += ["  %s: %s" % (b, json.dumps(sk["names"][who[b]], ensure_ascii=False)) if b in who else "  %s:%s" % (b, "      # NEEDED" if b in REQUIRED_BONES else "") for b in order]
    lines += ["# all its bones: " + ", ".join(sk["names"])]
    table.write_text("\n".join(lines) + "\n")
    if missing:
        raise ManifestError("import-model: no bone found for: %s.\nWrite their names into %s (all its bones are listed at the end of that file) and run this again" % (", ".join(missing), table))
    body = bring(m, sk, who, height, log)
    wrote = write(out / "body.vrm", ident, g, m, body, who, license_)
    recipe = {"version": 1, "id": ident, "source": "body.vrm", "license": license_ or "not stated",
              "material_profiles": [{"match": "^%s$" % re.escape(n), "profile": p} for n, p in wrote["materials"].items()]}
    if not (out / "character.yaml").is_file():                                           # the owner may have changed it
        (out / "character.yaml").write_text("# profile: face, eye, eyebrow_lash, hair, hair_front, skin, cloth, metal, emissive. Then: lumina-compile character character.yaml --out bundle\n" + yaml.safe_dump(recipe, sort_keys=False, allow_unicode=True))
    own = clips(path, g, sk, who, body, out / "motions", ident, license_, log) if had else []
    rep: Dict[str, Any] = {"id": ident, "bones": "%d of %d found by %s" % (len(who), len(sk["names"]), how if had else "the rig model"), "height_m": round(body["height"], 3), "scale": "%.4g (%s)" % (body["scale"], body["why"]),
           "turned_to_a_t": body["turned"], "materials": wrote["materials"], "not_used": wrote["not_used"], "faces": wrote["faces"], "swings": wrote["swings"], "clips": own, "pieces": sorted({p["node"] for p in m["pieces"]}),
           "dropped": m["dropped"], "triangles": int(sum(len(p["tri"]) for p in m["pieces"])), "missing": [b for b in ("chest", "neck", "leftShoulder", "leftToes", "leftIndexProximal", "leftThumbProximal", "leftEye") if b not in who]}
    if compile_:
        from .character_compiler import compile_character
        compile_character(str(out / "character.yaml"), str(out / "bundle"), log)
        rep["bundle"], rep["moves"] = str(out / "bundle"), _moves(out / "bundle", style, log)
    if not license_:
        log("[lumina] warning: import: whose model is it, and what may you do with it? --license writes it down")
    (out / "report.json").write_text(json.dumps(rep, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    return rep
