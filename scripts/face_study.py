# SPDX-License-Identifier: MPL-2.0
"""Local portrait -> bounded character recipe, diagnostics and optional compile."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "compiler"))
from face_lineup import render
from lumina_compiler.character_compiler import compile_character
from lumina_compiler.face_recipe import RANGES, validate_face
from lumina_compiler.face_shape import face_layout, rest_shape
from lumina_compiler.gltf_io import Gltf
from lumina_compiler.part_swap import compose_source
from lumina_compiler.schemas import load_character_manifest
from lumina_compiler.skin_transfer import extract_palette

LIB = ROOT / "project/samples/library"
METRICS = {
    "eye_h_over_w": "lid_opening",
    "eye_w_over_face_w": "eye_width",
    "eye_gap_over_eye_w": "eye_spacing",
    "jaw_w_over_face_w": "jaw_width",
    "chin_w_over_face_w": "chin_width",
}


def ratios(points):
    p = np.asarray(points, float)
    if p.shape != (68, 2) or not np.isfinite(p).all():
        raise ValueError("Expected 68 finite XY landmarks")

    def d(a, b):
        return np.linalg.norm(p[a] - p[b])

    axis = p[45] - p[36]
    if min(d(0, 16), d(45, 36), d(36, 39), d(42, 45)) <= 0:
        raise ValueError("Degenerate landmarks")
    y = p @ np.array([-axis[1], axis[0]]) / d(45, 36)
    opening = np.mean(
        [abs(y[j : j + 2].mean() - y[j + 3 : j + 5].mean()) for j in (37, 43)]
    )
    eye = (d(36, 39) + d(42, 45)) / 2
    return dict(
        zip(
            METRICS,
            (
                opening / eye,
                eye / d(0, 16),
                d(39, 42) / eye,
                d(4, 12) / d(0, 16),
                d(6, 10) / d(0, 16),
            ),
        )
    )


def hair_palette(image, box):
    """Sample the main colour and bright streaks in an artist-selected lock."""
    if (
        not isinstance(box, list)
        or len(box) != 4
        or any(type(x) is not int for x in box)
    ):
        raise ValueError("hair_sample requires four integer pixel coordinates")
    x, y, right, bottom = box
    with Image.open(image) as im:
        if not (0 <= x < right <= im.width and 0 <= y < bottom <= im.height):
            raise ValueError("hair_sample must lie inside the portrait")
        pixels = np.asarray(im.crop(box).convert("RGB")).reshape(-1, 3)
    return {
        key: "#" + bytes(np.percentile(pixels, q, axis=0).astype("uint8")).hex().upper()
        for key, q in (("color", 50), ("highlight", 97))
    }


def cheek_palette(image, points):
    """Bilateral cheek samples inside the jaw, below the eyes and above the mouth."""
    p = np.asarray(points, float)
    rgb = np.asarray(Image.open(image).convert("RGB"))
    radius = max(2, round(np.linalg.norm(p[16] - p[0]) * 0.046))
    samples = []
    for i in (3, 13):
        x, y = np.rint(0.56 * p[i] + 0.44 * p[33]).astype(int)
        if (
            x < radius
            or y < radius
            or x + radius >= rgb.shape[1]
            or y + radius >= rgb.shape[0]
        ):
            return None
        patch = rgb[y - radius : y + radius + 1, x - radius : x + radius + 1].reshape(
            -1, 3
        )
        samples.append(np.median(patch, axis=0))
    if np.linalg.norm(samples[0] - samples[1]) > 45:
        return None
    lit = np.mean(samples, axis=0)
    return {
        key: "#%02X%02X%02X" % tuple(np.rint(value).astype(int))
        for key, value in (
            ("skin_color", lit),
            ("shadow_color", lit * [0.87, 0.76, 0.72]),
        )
    }


def eye_samples(image, points):
    """Sample inside the two eye polygons. Use bilateral agreement to reject occlusions."""
    source = Image.open(image).convert("RGB")
    colours = []
    p = np.asarray(points, float)
    for start in (36, 42):
        mask = Image.new("1", source.size)
        ImageDraw.Draw(mask).polygon([tuple(v) for v in p[start : start + 6]], fill=1)
        pixels = np.asarray(source)[np.asarray(mask)].astype(float)
        if len(pixels) < 16:
            return None
        chroma = np.ptp(pixels, axis=1)
        pick = pixels[chroma >= np.percentile(chroma, 80)]
        colours.append(np.median(pick, axis=0))
    if np.linalg.norm(colours[0] - colours[1]) > 100:
        return None
    return "#%02X%02X%02X" % tuple(np.rint(np.mean(colours, axis=0)).astype(int))


def seed_template(target, points):
    """Use large departures from neutral to avoid a round seed for a broad, angular face."""
    jaw = target.get("jaw_w_over_face_w", 0)
    opening = target.get("eye_h_over_w", 1)
    if jaw >= 0.81 and opening < 0.35:
        return "strong_broad"
    if points and opening < 0.35 and jaw > 0.75:
        p = np.asarray(points)
        rise = np.mean(p[[39, 42], 1] - p[[36, 45], 1])
        width = np.mean(abs(p[[39, 42], 0] - p[[36, 45], 0]))
        if rise > 0.10 * width:
            return "angular"
    return None


def detect(image, models, out, python):
    subprocess.run(
        [
            str(python),
            str(Path(__file__).with_name("face_landmarks.py")),
            "--models",
            *map(str, models),
            "--out",
            str(out),
            str(image),
        ],
        check=True,
    )
    return json.loads(out.read_text())[str(image)]["points"]


def measure(g, shape):
    """Projected eye white and lower silhouette proxies. No ears or hair."""
    parts, _, roles = face_layout(g)
    v = rest_shape(g, shape)[0]
    white = v[roles["EyeWhite"]]
    cx = (white[:, 0].min() + white[:, 0].max()) / 2
    right = white[white[:, 0] > cx]
    width = np.ptp(right[:, 0])
    ey = (white[:, 1].max() + white[:, 1].min()) / 2
    skin = max(
        (
            g.read_accessor(p["indices"])
            for p in parts
            if "Face_00_SKIN" in g.doc["materials"][p["material"]]["name"]
        ),
        key=len,
    )
    q = v[skin].reshape(-1, 3, 3)
    bottom = q[:, :, 1].min()

    def span(level):
        y = ey + (bottom - ey) * level
        a, b = q.reshape(-1, 3), np.roll(q, 1, axis=1).reshape(-1, 3)
        mask = (a[:, 1] > y) != (b[:, 1] > y)
        a, b = a[mask], b[mask]
        return np.ptp(
            a[:, 0] + (y - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1])
        )

    face = span(0)
    return dict(
        zip(
            METRICS,
            map(
                float,
                (
                    np.ptp(right[:, 1]) / width,
                    width / face,
                    2 * (right[:, 0].min() - cx) / width,
                    span(0.58) / face,
                    span(0.84) / face,
                ),
            ),
        )
    )


def depth_fit(g, shape, fixed, annotations):
    """Fit sagittal nose and lip offsets in oblique portraits relative to the chin."""
    if not isinstance(annotations, dict):
        raise ValueError("Expected a mapping of oblique views")
    targets = {}
    for view, marks in annotations.items():
        if view not in ("quarter", "profile"):
            raise ValueError("Expected quarter or profile depth landmarks")
        if not isinstance(marks, dict) or not {"yaw", "eye_y", "chin"} <= marks.keys():
            raise ValueError("Each depth view requires yaw, eye_y and chin")
        for key in ("chin", "nose", "lip"):
            if key in marks:
                xy = np.asarray(marks[key], dtype=float)
                if xy.shape != (2,) or not np.isfinite(xy).all():
                    raise ValueError("Expected finite XY landmark pairs")
        angle = float(marks["yaw"])
        if not 20 <= abs(angle) <= 90:
            raise ValueError("Expected signed yaw of 20 to 90 degrees")
        h = marks["chin"][1] - marks["eye_y"]
        if not np.isfinite(h) or h <= 0:
            raise ValueError("Chin must be below eye line")
        for feature in ("nose", "lip"):
            if feature in marks:
                value = (marks[feature][0] - marks["chin"][0]) / h
                if not abs(value) < 1:
                    raise ValueError("Invalid landmark offset")
                targets[view + "_" + feature] = float(value)
    if not targets:
        raise ValueError("Provide a nose or lip landmark")
    _, _, roles = face_layout(g)

    def predict(candidate):
        vertices = rest_shape(g, candidate)[0]
        eye = vertices[roles["EyeWhite"]]
        skin = vertices[roles["Face_00_SKIN"]]
        centre = (eye[:, 0].min() + eye[:, 0].max()) / 2
        line = (eye[:, 1].min() + eye[:, 1].max()) / 2
        height = line - skin[:, 1].min()
        mid = skin[np.abs(skin[:, 0] - centre) < 0.065 * height]
        level = (line - mid[:, 1]) / height
        chin = mid[level > 0.98, 2].min()
        offsets = {
            key: (chin - mid[(level > lo) & (level < hi), 2].min()) / height
            for key, lo, hi in (("nose", 0.20, 0.53), ("lip", 0.54, 0.78))
        }
        return {
            k: float(
                offsets[k.split("_")[1]]
                * np.sin(np.radians(float(annotations[k.split("_")[0]]["yaw"])))
            )
            for k in targets
        }

    def score(values):
        return float(np.mean([(values[k] - v) ** 2 for k, v in targets.items()]))

    before = best = predict(shape)
    for step in (0.04, 0.02, 0.01):
        for control in ("nose_projection", "lip_projection", "chin_projection"):
            if control in fixed:
                continue
            old = shape.get(control, 0)
            for sign in (-1, 1):
                candidate = dict(shape)
                candidate[control] = round(
                    float(np.clip(old + sign * step, *RANGES[control])), 5
                )
                values = predict(candidate)
                if score(values) < score(best):
                    shape, best = candidate, values
    return shape, {
        "targets": targets,
        "before": before,
        "after": best,
        "initial_mse": score(before),
        "final_mse": score(best),
    }


def fit(g, target, fixed=None, template=None, calibration=None):
    fixed = fixed or {}
    if (
        not target
        or set(target) - METRICS.keys()
        or any(not 0 < v < 4 for v in target.values())
    ):
        raise ValueError(f"Expected positive ratios from {list(METRICS)}")
    history = []
    # DWPose sees the visible contours, whereas the mesh includes covered
    # portions of the eye white. Compare changes relative to a neutral render.
    base = measure(g, {})
    gains = {k: float((calibration or base)[k] / v) for k, v in base.items()}

    def calibrated(s):
        return {k: v * gains[k] for k, v in measure(g, s).items()}

    def score(s):
        values = calibrated(s)
        return float(np.mean([((values[k] - v) / v) ** 2 for k, v in target.items()]))

    candidates = []
    for path in sorted((LIB / "face_templates").glob("*.yaml")):
        if template and path.stem != template:
            continue
        m = {"face_template": str(path), "face_shape": fixed}
        validate_face(m, "study", ".")
        candidates.append((score(m["face_shape"]), path, m["face_shape"]))
    if not candidates:
        raise ValueError("Unknown face template")
    loss, path, shape = min(candidates)
    for fraction in (0.5, 0.25, 0.125, 0.0625):
        history.append({"error": loss, "shape": shape})
        controls = [METRICS[key] for key in target]
        if "jaw_w_over_face_w" in target and "chin_w_over_face_w" in target:
            controls.append("jaw_fullness")
        for control in controls:
            if control in fixed:
                continue
            lo, hi = RANGES[control]
            base = shape.get(control, 0)
            for sign in (-1, 1):
                value = float(np.clip(base + sign * fraction * (hi - lo), lo, hi))
                candidate = {**shape, control: round(value, 5)}
                error = score(candidate)
                if error < loss:
                    loss, shape = error, candidate
    return (
        path,
        shape,
        dict(
            error=loss,
            iterations=history,
            estimated=calibrated(shape),
            raw_geometry=measure(g, shape),
            gains=gains,
            candidates={p.stem: l for l, p, s in candidates},
        ),
    )


def study(
    config, out, compile_bundle=False, resume=False, models=None, python=sys.executable
):
    config = config.resolve()
    data = yaml.safe_load(config.read_text())
    group = data["base"]
    if group not in ("male", "female"):
        raise ValueError("Expected male or female sample base")
    folder = LIB / "bases" / ("vroid_" + group)
    recipe = yaml.safe_load((folder / "base.yaml").read_text())
    source = (folder / recipe["base_body"]).resolve()
    ref = config.parent / data["portrait"]
    views = {k: config.parent / v for k, v in data.get("views", {}).items()}
    files = [
        config,
        source,
        ref,
        *views.values(),
        folder / "base.yaml",
        *sorted((LIB / "face_templates").glob("*.yaml")),
        *sorted((ROOT / "compiler/lumina_compiler").glob("*.py")),
        Path(__file__),
        Path(__file__).with_name("face_lineup.py"),
    ]
    calibration = folder / "face_calibration.yaml"
    if "body_template" in data:
        files.append((config.parent / data["body_template"]).resolve())
    files.extend(
        [calibration, Path(__file__).resolve().parents[1] / "compiler/lumina_compiler/face_landmarks_worker.py", *(models or [])]
    )
    from lumina_compiler.face_recipe import LAYERS

    for k in LAYERS:
        if k in data.get("face_art", {}):
            layer = (config.parent / data["face_art"][k]).resolve()
            files.append(layer)
            data["face_art"][k] = str(layer)
    hashes = {str(f): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    out.mkdir(parents=True, exist_ok=True)
    path, report = out / "recipe.yaml", out / "report.json"
    if resume and report.exists() and path.exists() and (out / "study.png").exists():
        previous = json.loads(report.read_text())
        if (
            previous["inputs"] == hashes
            and previous["recipe_hash"] == hashlib.sha256(path.read_bytes()).hexdigest()
        ):
            if not compile_bundle or all(
                (out / "bundle" / n).exists() for n in ("model.glb", "lumina_rig.json")
            ):
                return
            compile_character(str(path), str(out / "bundle"))
            return
    points = data.get("points")
    if models and not points:
        points = detect(ref, models, out / "points.json", python)
    target = ratios(points) if points else {}
    target.update(data.get("ratios", {}))
    target = {k: v for k, v in target.items() if v is not None}
    src = Gltf.load(str(source))
    override = {
        "face_shape": data.get("face_shape", {}),
        "face_art": data.get("face_art", {}),
    }
    validate_face(override, "study", str(config.parent))
    template, shape, result = fit(
        src,
        target,
        override["face_shape"],
        data.get("template") or seed_template(target, points),
        yaml.safe_load(calibration.read_text())["ratios"],
    )
    if "depth_landmarks" in data:
        shape, result["depth"] = depth_fit(
            src, shape, override["face_shape"], data["depth_landmarks"]
        )
    palette = extract_palette(str(views.get("body", ref)), str(ref))

    def color(key):
        return "#%02X%02X%02X" % tuple(
            np.rint(palette[key] * 255).clip(0, 255).astype(int)
        )

    sampled = eye_samples(ref, points) if points else None
    cheeks = cheek_palette(ref, points) if points else None
    if (
        "skin_color" in override["face_art"]
        and "shadow_color" not in override["face_art"]
    ):
        # A fixed base colour needs a matching shadow even for an occluded portrait.
        lit = bytes.fromhex(override["face_art"]["skin_color"][1:])
        override["face_art"]["shadow_color"] = (
            "#"
            + bytes(round(v * f) for v, f in zip(lit, (0.87, 0.76, 0.72))).hex().upper()
        )
    art = {
        "iris_color": sampled or color("iris_primary"),
        "skin_color": color("skin_lit"),
        "shadow_color": color("skin_shadow")
        if np.mean(palette["skin_shadow"]) < np.mean(palette["skin_lit"])
        else "#%02X%02X%02X"
        % tuple((palette["skin_lit"] * [212, 182, 168]).astype(int)),
        **(cheeks or {}),
        **override["face_art"],
    }
    recipe.update(
        version=1,
        id=data["id"],
        base_body=str(source),
        face_template=str(template),
        face_shape=shape,
        face_art=art,
    )
    for field in ("facial_hair", "hide_materials", "scalp_sections", "scalp_style", "hair_locks"):
        if field in data:
            recipe[field] = data[field]
    hair_sample = None
    if "hair_sample" in data:
        hair_sample = hair_palette(ref, data["hair_sample"])
        recipe["scalp_style"] = {**hair_sample, **recipe.get("scalp_style", {})}
    if "body_template" in data:
        recipe["body_template"] = str((config.parent / data["body_template"]).resolve())
    path.write_text(yaml.safe_dump(recipe, sort_keys=False))
    m = load_character_manifest(str(path))
    ink = {
        "brow_thickness",
        "brow_taper",
        "iris_scale",
        "pupil_scale",
        "lash_length",
        "lash_extension",
        "lash_thickness",
        "liner_weight",
    }
    geo, _ = compose_source(
        src, {"face_shape": {k: v for k, v in shape.items() if k not in ink}}
    )
    painted, _ = compose_source(src, m, log=lambda _: None)
    parts, _, roles = face_layout(src)
    w = src.read_accessor(parts[0]["attributes"]["POSITION"])[roles["EyeWhite"], :2]
    center = (w.min(0) + w.max(0)) / 2
    sheet = Image.new("RGB", (1080, 1040), "#111c28")
    pen = ImageDraw.Draw(sheet)
    font = ImageFont.truetype("DejaVuSans.ttf", 18)
    pen.text(
        (20, 12),
        data["id"].upper()
        + "    /    "
        + template.stem
        + "    /    unlit geometry study",
        font=font,
        fill="#ffc679",
    )
    stages = [
        (src, "Base"),
        (geo, "Shape"),
        (painted, "Paint"),
        (painted, "Three quarter"),
    ]
    expressions = [
        ("Half blink", 0.5, {}),
        ("Blink", 1, {}),
        ("Smile", 0, {"ALL_Joy": 0.65}),
        ("Vowel", 0, {"MTH_A": 1}),
        ("Profile", 0, {}),
        ("Anger", 0, {"ALL_Angry": 0.8}),
        ("Shout", 0, {"MTH_A": 0.9, "ALL_Angry": 0.5}),
        ("Smile + blink", 1, {"BRW_Joy": 0.5, "MTH_Joy": 0.5}),
    ]
    cache = {}
    for j in range(12):
        if j < 4:
            model, label = stages[j]
            blink, expr = 0, {}
        else:
            label, blink, expr = expressions[j - 4]
            model = painted
        x, y = 12 + 265 * (j % 4), 58 + 326 * (j // 4)
        pen.text((x + 5, y), label, font=font, fill="#edf4fc")
        tile = render(
            model,
            cache if model is painted else {},
            blink,
            center,
            portrait=True,
            yaw={3: 35, 8: 87}.get(j, 0),
            expression=expr,
        )
        sheet.paste(tile, (x, y + 30))
    sheet.save(out / "study.png")
    result.update(
        inputs=hashes,
        recipe_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
        references={k: str(v) for k, v in {"neutral": ref, **views}.items()},
        template=template.stem,
        points=points,
        targets=target,
        residuals={k: result["estimated"][k] - value for k, value in target.items()},
        iris_sample=sampled,
        cheek_sample=cheeks,
        hair_sample=hair_sample,
        visual_review="pending",
        notes=data.get("notes", ""),
    )
    report.write_text(json.dumps(result, indent=2))
    if compile_bundle:
        compile_character(str(path), str(out / "bundle"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compile", action="store_true")
    parser.add_argument(
        "--redot",
        type=Path,
        help="Compile, capture and evaluate this character in Redot",
    )
    parser.add_argument(
        "--renderer",
        choices=["gl_compatibility", "mobile", "forward_plus"],
        default="forward_plus",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--models", nargs=2, type=Path, metavar=("DETECTOR", "POSE"))
    parser.add_argument("--pose-python", default=sys.executable)
    args = parser.parse_args()
    study(
        args.config,
        args.out,
        args.compile or args.redot,
        args.resume,
        args.models,
        args.pose_python,
    )
    if args.redot:
        root = args.out.resolve().parent
        output = root / "render"
        subprocess.run(
            [
                str(args.redot.resolve()),
                "--path",
                str(ROOT / "project"),
                "--rendering-method",
                args.renderer,
                "--script",
                "res://tests/face_capture.gd",
                "--",
                str(output),
                str(args.out.resolve() / "bundle"),
            ],
            check=True,
        )
        if args.models:
            subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).with_name("face_compare.py")),
                    str(root),
                    "--models",
                    *map(str, args.models),
                    "--pose-python",
                    args.pose_python,
                    "--only",
                    args.out.resolve().name,
                ],
                check=True,
            )
