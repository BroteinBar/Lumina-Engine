# SPDX-License-Identifier: MPL-2.0
"""`draw-head`: a character's art -> the shape of his head and neck, for the `head:` key of `face_portrait`.

A bust is drawn from the art without what hides the neck, sculpted, and the face's landmarks are read off the sculpt itself (carried over from the picture they lie
two centimetres low, for a sculpt is never quite as tall as its picture). Several sculpts are made; the one whose features stand most like the drawn ones is kept.
"""
from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import numpy as np
from PIL import Image

FRONT = ("Edit image 1: a portrait bust of exactly this person seen exactly from the front, head level, looking straight ahead. Take off whatever covers the neck and shoulders: %s bare neck and bare shoulders down to the "
         "collarbones. Same face, same eyes, same build and neck, same hair, same beard or stubble, same crisp ink lines and cel shading. Plain light grey background.")
NEVER = "armour, collar, scarf, clothes on the neck, three quarter view, helmet, tilted head"
SEEDS = (1, 2, 3)


def landmarks(V: np.ndarray, F: np.ndarray, picture: str = "") -> np.ndarray:
    """68 x 3 on a sculpt that faces +z, from its own shaded picture."""
    from .drawn_hair import shaded
    from .face_portrait import detect, raster
    size, mid = np.ptp(V[:, 1]) * 0.62, V[:, 0].mean()
    cy, S = V[:, 1].max() - size / 2, V - [mid, 0, 0]
    uv = np.zeros((len(S), 2))
    img = np.asarray(shaded([{"mat": "clay", "pos": S, "tri": F, "uv": uv, "rgb": (205, 170, 150)}], {"size": size, "cy": cy, "cz": 0.0}, 0, 1200)[0]).astype(np.uint8)
    if picture:
        Image.fromarray(img).save(picture)
    P = detect({"sculpt": img})["sculpt"]
    z = raster([{"pos": S, "tri": F, "uv": uv}], (-size / 2, cy - size / 2, size), 1200)[0]
    out = []
    for x, y in P[:, :2]:
        near = z[max(int(y) - 3, 0):int(y) + 4, max(int(x) - 3, 0):int(x) + 4]
        out.append([(x / 1200 - 0.5) * size + mid, cy + (0.5 - y / 1200) * size, near.max() if near.size and near.max() > -1e8 else 0.0])
    return np.array(out)


def unlike(drawn: np.ndarray, made: np.ndarray) -> float:
    """How far the sculpt's features stand from the drawn ones, in face widths, size and place aside."""
    use = np.r_[2:15, 17:60]
    a, b = drawn[use, :2] * [1, -1], made[use, :2]
    a, b = a - a.mean(0), b - b.mean(0)
    k = (a * b).sum() / (a * a).sum()
    return float(np.linalg.norm(k * a - b, axis=1).mean() / np.linalg.norm(made[2, :2] - made[14, :2]))


def draw(art: str, out_dir: str, cfg: Dict[str, Any], words: str = "", drawing: str = "", pick: int = 0, log: Callable[[str], None] = print) -> Dict[str, Any]:
    from . import drawn_creature as dc
    from .face_portrait import detect
    from .forge.comfy import Comfy
    from .sculpted_suit import edit, png
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bust = Path(drawing) if drawing else out / "bust.png"
    if not bust.is_file():
        comfy = Comfy(cfg["comfy"], 900)
        bust.write_bytes(edit(comfy, png(np.asarray(Image.open(art).convert("RGB"))), None, FRONT % (words.strip().rstrip(".") + "," if words.strip() else ""), NEVER, 1, "bust"))
    log("[lumina] head: the bust is %s; look at it, for the sculpt follows it" % bust)
    dc.cut_out(Image.open(bust)).save(out / "bust_cut.png")
    items = [{"image": "bust_cut.png", "seed": s, "out": "sculpt_%d.npz" % s} for s in SEEDS]
    todo = [i for i in items if not (out / i["out"]).is_file() or (out / i["out"]).stat().st_mtime < bust.stat().st_mtime]
    if todo:
        mesh = cfg["mesh"]
        job = out / "job.json"
        job.write_text(json.dumps({"model_root": mesh["model_root"], "weights": mesh["weights"], "faces": 200000, "items": todo}))
        worker = Path(dc.__file__).parent / "forge" / "workers" / "triposg_worker.py"
        dc.far_run(mesh, [out / "bust_cut.png", job, worker], "%s triposg_worker.py job.json" % shlex.quote(mesh["python"]), [out / i["out"] for i in todo], "the sculptor")
    drawn = detect({"bust": np.asarray(Image.open(bust).convert("RGB"))})["bust"]
    found: List[Tuple[float, int]] = []
    kept = {}
    for i in items:
        z = np.load(out / i["out"])
        V, F = dc.outer_skin(z["v"].astype(float), z["f"].astype(int), 0)
        L = landmarks(V, F, str(out / ("sculpt_%d.png" % i["seed"])))
        found.append((unlike(drawn, L), i["seed"]))
        kept[i["seed"]] = V, F, L
    off, seed = next((o, s) for o, s in found if s == pick) if pick else min(found)
    V, F, L = kept[seed]
    np.savez_compressed(out / "head.npz", v=V.astype(np.float32), f=F.astype(np.int32), landmarks=L)
    report = {"kept": seed, "unlike": {str(s): round(o, 4) for o, s in found}}
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    log("[lumina] head: sculpt %d kept, features %.1f%% of the face's width off -> %s; look at all of them (sculpt_*.png), a blob or a dent does not show in this number: --pick chooses" % (seed, 100 * off, out / "head.npz"))
    return report
