# SPDX-License-Identifier: MPL-2.0
"""A hero's build, read from their artwork and given to a base body.

Clothes hide a build, so the hero is first drawn in a plain fitted training suit. The drawing and a picture of the 3D body are
then measured in the same way (joints from the pose reader, widths from the outline) and the body's proportions are moved
until the two agree. A drawn limb is wider than the body in it by its cloth and its ink: `INK` takes that off; it was measured
on two reference bodies."""
from __future__ import annotations

import io
import json
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np
from PIL import Image

from .schemas import ManifestError

JOINTS = dict(leye=1, reye=2, lear=3, rear=4, lsh=5, rsh=6, lel=7, rel=8, lhip=9, rhip=10, lkn=11, rkn=12, lan=13, ran=14, rwr=41, lwr=62)
# what each proportion answers to, and how strongly to step it (a surface control moves only part of the width it is read by)
ANSWERS = {"shoulder_scale": ("shoulders", 0.85), "chest_scale": ("chest", 0.85), "waist_scale": ("waist", 0.85), "hip_scale": ("hips", 0.7),
           "upper_arm_thickness_scale": ("upperarm", 0.9), "lower_arm_thickness_scale": ("forearm", 0.9), "upper_leg_thickness_scale": ("thigh", 0.8),
           "lower_leg_thickness_scale": ("calf", 0.9), "leg_length_scale": ("leg", 0.85), "arm_length_scale": ("arm", 0.85), "head_scale": ("head", 0.85),
           "bust_volume_scale": ("side_chest", 0.9), "seat_scale": ("side_seat", 1.5)}
# A suit has some thickness of its own. Keep this honest: a larger allowance makes every hero thinner than their art.
CLOTH = {**{k: 1.04 for k in ("chest", "waist", "hips", "thigh", "calf", "upperarm", "forearm", "side_seat")}}
NARROWER = {"head_scale": (0.88, 1.13), "leg_length_scale": (0.90, 1.10), "arm_length_scale": (0.92, 1.10), "shoulder_scale": (0.8, 1.25), "chest_scale": (0.7, 1.25), "bust_volume_scale": (0.75, 1.45)}
SUIT = ("the same person as in picture 1 with the same face, hair colour, age, height, build and body proportions, now in a plain fitted long-sleeved athletic training suit: "
        "matte mid grey, high neck, covering everything from neck to wrists and ankles, no pattern, no logo, simple flat grey canvas shoes, bare hands. No coat, no skirt, no "
        "belt, no hat, no armour, no bag, no wings, no tail. All hair is combed back flat over the skull into a small low knot at the nape, so that neck, shoulders, arms and back are free. Neutral standing reference pose for a character model sheet: seen straight from the front, upright, feet shoulder width apart, arms "
        "straight and held away from the body at about 35 degrees, palms facing the thighs. Full body from head to feet. Anime game character art, clean line art, soft cel "
        "shading, plain flat light grey background, no text.")
SIDE = SUIT.replace("seen straight from the front, upright, feet shoulder width apart, arms straight and held away from the body at about 35 degrees, palms facing the thighs",
                    "seen exactly from the side in strict profile, facing right, upright, feet together, arms hanging straight down along the side of the body")
NEVER = "wings, feathers, loose hair, hair over the shoulders, high bun, cropped, extra arms, loose clothes, skirt, coat, cape, hat, weapon, bare skin on body, second person"


def _page(a: np.ndarray):
    """The colour of the page and how far its own edge strays from it."""
    w = max(8, len(a) // 50)
    edge = np.concatenate([a[:w].reshape(-1, 3), a[:, :w].reshape(-1, 3), a[:, -w:].reshape(-1, 3)])
    page = np.median(edge, 0)
    return page, float(np.percentile(np.linalg.norm(edge - page, axis=-1), 99.5))


def figure(picture: np.ndarray) -> np.ndarray:
    """What is drawn, without the page. The image model sometimes gives the page a grain, which would widen the figure:
    what counts as different from the page is measured on the page's own edge."""
    from scipy import ndimage
    a = np.asarray(picture).astype(float)
    page, grain = _page(a)
    on = ndimage.binary_opening(np.linalg.norm(a - page, axis=-1) > max(28.0, 1.25 * grain), iterations=1 if grain < 28 else 3)
    if grain >= 28:                                           # pale cloth or skin may have dropped below that: closed again, and only the figure kept
        on = ndimage.binary_closing(on, iterations=6)
        lab, n = ndimage.label(on)
        if n:
            on = lab == np.bincount(lab.ravel())[1:].argmax() + 1
    return ndimage.binary_fill_holes(on)


def measure(picture: np.ndarray, joints: np.ndarray) -> Dict[str, float]:
    """The build of one standing figure on a plain page: widths and lengths over the distance from shoulders to ankles."""
    on = figure(picture)
    P = {n: np.asarray(joints[i], float) for n, i in JOINTS.items()}

    def mid(x, y):
        return (P[x] + P[y]) / 2

    def span(x, y):
        return float(np.linalg.norm(P[x] - P[y]))
    sh, hip, ankle = mid("lsh", "rsh"), mid("lhip", "rhip"), mid("lan", "ran")
    N = ankle[1] - sh[1]
    if N < 50:
        raise ManifestError("no standing figure in the picture")

    def across(x, y, t):
        d = (P[y] - P[x]) / (np.linalg.norm(P[y] - P[x]) + 1e-9)
        n, c, w = np.array([-d[1], d[0]]), P[x] + (P[y] - P[x]) * t, 0.0
        for s in (1, -1):
            r = np.arange(0, N * 0.25, 0.5)
            q = np.clip((c + n * r[:, None] * s).astype(int), 0, [on.shape[1] - 1, on.shape[0] - 1])
            off = np.nonzero(~on[q[:, 1], q[:, 0]])[0]
            w += r[off[0]] if len(off) else r[-1]
        return w

    def limb(a, b, ts):                                       # the narrowest honest cut: armpits and long hair only ever add
        return float(np.mean([min(across(s + a, s + b, t) for t in ts) for s in "lr"]))

    def trunk(y):
        row, x = on[int(y)], int(sh[0] + (hip[0] - sh[0]) * (y - sh[1]) / (hip[1] - sh[1]))
        gaps = np.nonzero(~row)[0]
        left, right = gaps[gaps < x], gaps[gaps > x]
        return float((right[0] if len(right) else len(row)) - (left[-1] if len(left) else 0))
    T = hip[1] - sh[1]
    rows = {t: trunk(sh[1] + T * t) for t in np.arange(0.30, 1.26, 0.02)}
    m = {"upperarm": limb("sh", "el", (0.70, 0.76, 0.82)), "forearm": limb("el", "wr", (0.25, 0.32, 0.40)), "thigh": limb("hip", "kn", (0.42, 0.50, 0.58)),
         "calf": limb("kn", "an", (0.28, 0.34, 0.40)), "waist": min(v for t, v in rows.items() if 0.45 < t < 0.85),
         "hips": max(v for t, v in rows.items() if t > 1.0), "chest": float(np.percentile([v for t, v in rows.items() if 0.36 < t < 0.52], 30)),
         "shoulders": span("lsh", "rsh"), "leg": np.mean([span(s + "hip", s + "kn") + span(s + "kn", s + "an") for s in "lr"]),
         "arm": np.mean([span(s + "sh", s + "el") + span(s + "el", s + "wr") for s in "lr"]), "head": mid("lear", "rear")[1] - np.nonzero(on.any(1))[0][0]}          # ears to crown
    return {k: float(v / N) for k, v in m.items()}


def measure_side(picture: np.ndarray, joints: np.ndarray) -> Dict[str, float]:
    """Depth of chest and seat of one figure in profile, over the distance from shoulders to ankles."""
    on = figure(picture)
    P = {n: np.asarray(joints[i], float) for n, i in JOINTS.items()}
    sh, hip, ankle = ((P["l" + k] + P["r" + k]) / 2 for k in ("sh", "hip", "an"))
    N, T = ankle[1] - sh[1], hip[1] - sh[1]
    if N < 50 or T <= 0:
        raise ManifestError("no standing figure in the side picture")

    def depth(t):
        row, x = on[int(sh[1] + T * t)], int(sh[0] + (hip[0] - sh[0]) * t)
        gaps = np.nonzero(~row)[0]
        left, right = gaps[gaps < x], gaps[gaps > x]
        return float((right[0] if len(right) else len(row)) - (left[-1] if len(left) else 0))
    if depth(0.4) < 0.03 * N:
        raise ManifestError("no figure stands out from the page in the side picture")
    return {"side_chest": max(depth(t) for t in np.arange(0.25, 0.60, 0.02)) / N, "side_seat": max(depth(t) for t in np.arange(1.0, 1.24, 0.02)) / N}


def agree(seen: List[Dict[str, float]], log: Callable[[str], None] = print) -> Dict[str, float]:
    """One set of numbers from several drawings of the same build. Close ones are averaged. Where they differ by more than 15 % the smallest counts:
    hair, wings and folds left in a drawing only ever add, and an average with a wrong number is wrong too."""
    out = {}
    for k in sorted({k for d in seen for k in d}):
        v = [d[k] for d in seen if k in d]
        apart = max(v) / max(min(v), 1e-6)
        out[k] = float(np.mean(v) if apart < 1.15 else min(v))
        if apart >= 1.15:
            log("[lumina] hero: the drawings disagree about %s (%s); the smallest is taken" % (k, ", ".join("%.3f" % x for x in v)))
    return out


def read(pictures: Dict[str, Path], cfg: Dict[str, Any]) -> Dict[str, np.ndarray]:
    """Joints of the figure in each picture (the `motion:` section of the generators file names the reader)."""
    from .drawn_hair import release
    worker = Path(__file__).parent / "forge/workers/body_worker.py"
    release()
    with tempfile.TemporaryDirectory(prefix="lumina_body_") as tmp:
        t = Path(tmp)
        for k, f in pictures.items():
            Image.open(f).convert("RGB").save(t / ("%s.png" % k))
        (t / "job.json").write_text(json.dumps({"models": {k: cfg[k] for k in ("pose_code", "pose_weights")}, "pictures": {k: "%s.png" % k for k in pictures}}))

        def run(cmd, cwd=None):
            r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
            if r.returncode:
                raise ManifestError("reading the body failed:\n" + (r.stderr or r.stdout)[-1200:])
        if cfg.get("host"):
            ssh, work = ["-F", "/dev/null", "-o", "BatchMode=yes"], "%s/%s" % (str(cfg.get("workdir", "/tmp/lumina_motion")).rstrip("/"), t.name)
            run(["ssh", *ssh, cfg["host"], "mkdir -p " + shlex.quote(work)])
            run(["scp", "-q", *ssh, str(worker), *(str(p) for p in t.iterdir()), "%s:%s/" % (cfg["host"], work)])
            run(["ssh", *ssh, cfg["host"], "cd %s && %s body_worker.py job.json out.npz" % (shlex.quote(work), shlex.quote(cfg["python"]))])
            run(["scp", "-q", *ssh, "%s:%s/out.npz" % (cfg["host"], work), str(t)])
            run(["ssh", *ssh, cfg["host"], "rm -r " + shlex.quote(work)])
        else:
            run([cfg["python"], str(worker), "job.json", "out.npz"], cwd=tmp)
        z = np.load(t / "out.npz")
        return {k: z[k] for k in z.files}


def suit(art: Path, out: Path, comfy_url: str, lora: Optional[Dict[str, Any]], seeds: int = 2, log: Callable[[str], None] = print) -> List[Path]:
    """The hero in a plain fitted suit, once per seed. Pictures that exist are kept. A drawing whose page came out grainy is drawn again with another seed,
    three times at most, and the cleanest is taken; the others stay in `grainy/` to look at."""
    from .forge.comfy import Comfy, draw_clean
    from .forge.config import DEFAULTS
    from .forge.pose_normalize import workflow
    made = [out / ("%s_%d.png" % (view, s)) for view in ("suit", "side") for s in range(1, seeds + 1)]
    if all(f.is_file() for f in made):
        return made
    im = Image.open(art).convert("RGB")
    side = max(im.size)
    page = Image.new("RGB", (side, side), im.getpixel((4, 4)))
    page.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    buf = io.BytesIO()
    page.save(buf, "PNG")
    comfy = Comfy(comfy_url, DEFAULTS["comfy"]["timeout_s"])
    ref = comfy.upload_image(buf.getvalue(), "lumina_suit.png")
    for f in made:
        if not f.is_file():
            view, s = f.stem.split("_")
            if view == "side":                                # from the front view, so both show the same build
                ref = comfy.upload_image((out / ("suit_%s.png" % s)).read_bytes(), "lumina_suit_front.png")
            f.write_bytes(draw_clean(comfy, lambda seed: workflow({"comfy": DEFAULTS["comfy"]}, ref, seed, SIDE if view == "side" else SUIT, NEVER, lora), int(s), f.stem, out / "grainy", log))
            log("[lumina] hero: drew the training suit, %s" % f.stem)
    comfy.free()
    return made


def photograph(bundle: str, stand_in: str = "", yaw: float = 0, arm: float = 58) -> np.ndarray:
    """A compiled body as the drawing shows it: a mannequin from the front with its arms lowered."""
    from . import drawn_garment as dg
    from . import drawn_hair as dh
    body = dg.Body(bundle, arm=arm, stand_in=stand_in)
    parts = body.mannequin()
    y = np.concatenate([p["pos"] for p in parts])[:, 1]
    cam = {"size": float(np.ptp(y)) * 1.12, "cy": float(y.max() + y.min()) / 2, "cz": 0.0, "chin": float(y.max())}
    return dh.shaded(parts, cam, yaw, 1344)[0]


def fit(manifest: Dict[str, Any], drawn: Dict[str, float], work: Path, cfg: Dict[str, Any], stand_in: str = "", rounds: int = 6,
        log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Proportions for `manifest` (a character recipe) that make its body measure like the drawing."""
    import yaml
    from .character_compiler import compile_character
    from .schemas import SCALE_LIMITS
    want = {k: v / CLOTH.get(k, 1.0) for k, v in drawn.items()}
    p = dict(manifest.get("proportions") or {})
    history, best = [], None
    for n in range(rounds + 1):
        recipe = work / ("body_%d.yaml" % n)
        recipe.write_text(yaml.safe_dump({**manifest, "proportions": p}, sort_keys=False))
        bundle = work / ("body_%d" % n)
        compile_character(str(recipe), str(bundle))
        views = {"body": photograph(str(bundle), stand_in), "profile": photograph(str(bundle), stand_in, 90, 80)}
        shots = {k: work / ("%s_%d.png" % (k, n)) for k in views}
        for k, picture in views.items():
            Image.fromarray(picture).save(shots[k])
        joints = read(shots, cfg)
        got = {**measure(views["body"], joints["body"]), **measure_side(views["profile"], joints["profile"])}
        off = {k: got[k] / want[k] for k in want}
        miss = float(np.mean([abs(np.log(v)) for v in off.values()]))
        history.append({"proportions": dict(p), "off": {k: round(v, 3) for k, v in off.items()}, "miss": round(miss, 4)})
        log("[lumina] hero: body round %d is %.1f%% off on average (%s)" % (n, 100 * miss, ", ".join("%s %+.0f%%" % (k, 100 * (v - 1)) for k, v in off.items() if abs(v - 1) > 0.05)))
        wild = [k for k, v in off.items() if not 0.62 < v < 1.6]
        if wild and n >= 2:                                   # two rounds of corrections and still nowhere near: the measure is wrong, not the body
            log("[lumina] warning: hero: %s cannot be brought near the drawing (%s); look at that drawing before you believe the numbers" % (", ".join(wild), ", ".join("%d%%" % (100 * off[k]) for k in wild)))
        if best is None or miss < best[0]:
            best = (miss, n, dict(p))
        if n == rounds or miss < 0.012:
            break
        for scale, (key, pull) in ANSWERS.items():
            if key in off:
                lo, hi = NARROWER.get(scale) or SCALE_LIMITS[scale]
                p[scale] = round(float(np.clip(p.get(scale, 1.0) * off[key] ** -pull, lo, hi)), 4)
        p["deltoid_scale"] = round(1 + 0.5 * (p["upper_arm_thickness_scale"] - 1), 4)      # the shoulder cap follows the arm under it
        p["hand_scale"] = round(float(np.clip(1 + 0.4 * (p["lower_arm_thickness_scale"] - 1), 0.9, 1.15)), 4)
    return {"proportions": best[2], "round": best[1], "miss": best[0], "want": want, "history": history}


def draw_body(recipe: str, art: str, out_dir: str, config: Dict[str, Any], lora: Optional[Dict[str, Any]] = None, rounds: int = 6,
              log: Callable[[str], None] = print) -> Dict[str, Any]:
    """From artwork to `proportions`: writes proportions.yaml, review.png and report.json into the folder."""
    import yaml
    from .schemas import load_character_manifest, load_yaml
    if not config.get("motion"):
        raise ManifestError("draw-body: the generators file needs its `motion:` section (it names the pose reader)")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    checked = load_character_manifest(recipe)                 # refuses a wrong recipe, and knows where its files are
    m = {k: v for k, v in load_yaml(recipe).items() if k not in ("output", "face_portrait", "drawn_garments", "attachments")}
    m["base_body"] = checked["_source_path"]
    for k in ("body_template", "face_template"):
        if isinstance(m.get(k), str):
            m[k] = str((Path(recipe).resolve().parent / m[k]).resolve())
    drawings = suit(Path(art), out, config.get("comfy", ""), lora, log=log)
    joints = read({f.stem: f for f in drawings}, config["motion"])
    seen = {"suit": [], "side": []}
    for f in drawings:
        view = f.stem.split("_")[0]
        try:
            seen[view].append((measure if view == "suit" else measure_side)(np.asarray(Image.open(f).convert("RGB")), joints[f.stem]))
        except ManifestError as e:
            log("[lumina] warning: hero: %s is left out: %s" % (f.name, e))
    if not seen["suit"] or not seen["side"]:
        raise ManifestError("draw-body: no usable %s drawing of the suit in %s; delete them there and run again" % ("front" if not seen["suit"] else "side", out))
    drawn = {**agree(seen["suit"], log), **agree(seen["side"], log)}
    r = fit(m, drawn, out, config["motion"], rounds=rounds, log=log)
    (out / "proportions.yaml").write_text(yaml.safe_dump({"proportions": r["proportions"]}, sort_keys=False))
    sheet = Image.new("RGB", (2400, 800), "white")
    for i, f in enumerate(("suit_1.png", "body_%d.png" % r["round"], "side_1.png", "profile_%d.png" % r["round"])):
        sheet.paste(Image.open(out / f).convert("RGB").resize((800, 800)).crop((100, 0, 700, 800)), (i * 600, 0))
    sheet.save(out / "review.png")
    report = {"proportions": r["proportions"], "off_percent": round(100 * r["miss"], 1), "off": r["history"][r["round"]]["off"], "review": str(out / "review.png"), "needs_review": True}
    (out / "report.json").write_text(json.dumps({**report, "history": r["history"]}, indent=1) + "\n")
    return report
