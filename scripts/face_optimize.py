# SPDX-License-Identifier: MPL-2.0
"""Refine a face study using measurements from actual engine captures."""

import argparse
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import yaml
from face_study import (
    METRICS,
    RANGES,
    ROOT,
    Gltf,
    compile_character,
    depth_fit,
    detect,
    ratios,
    validate_face,
)


def loss(target, measured):
    errors = [(measured[k] / v - 1) ** 2 for k, v in target.items()]
    if not all(map(math.isfinite, errors)):
        raise ValueError("Non-finite landmark ratios")
    return math.sqrt(sum(errors) / len(errors))


def propose(shape, target, measured, locked, step):
    result = shape.copy()
    gains = {
        "lid_opening": 0.65,
        "eye_width": 0.6,
        "eye_spacing": 0.32,
        "jaw_width": 1.2,
        "chin_width": 1.3,
    }
    errors = {METRICS[k]: 1 - measured[k] / v for k, v in target.items()}
    if errors.get("jaw_width", 0) * errors.get("chin_width", 0) > 0:
        errors["jaw_fullness"] = (errors["jaw_width"] + errors["chin_width"]) / 2
        gains["jaw_fullness"] = 1.5
    for key, error in errors.items():
        if key in locked:
            continue
        lo, hi = RANGES[key]
        old = shape.get(key, 0)
        value = round(min(hi, max(lo, old + step * gains[key] * error)), 5)
        if value != old:
            result[key] = float(value)
    return result


def depth_errors(report):
    """RMS in eye-to-chin heights. Keep each annotated view separate."""
    errors = {}
    for key, value in report["targets"].items():
        errors.setdefault(key.split("_")[0], []).append(
            (report["after"][key] - value) ** 2
        )
    return {view: math.sqrt(sum(items) / len(items)) for view, items in errors.items()}


def optimize(recipe, target, locked, rounds, evaluate, out, depth=None):
    history = []
    best = None
    step = 1
    candidate = recipe
    for i in range(rounds + 1):
        folder = out / f"round_{i}"
        folder.mkdir()
        side = {}
        if depth is not None:
            shape, diagnostic = depth(candidate["face_shape"], i == 0)
            candidate = dict(candidate, face_shape=shape)
            side = depth_errors(diagnostic)
        path = folder / "recipe.yaml"
        path.write_text(yaml.safe_dump(candidate, sort_keys=False))
        measured = evaluate(path)
        score = loss(target, measured)
        # Frontal measurements come from renders. Never trade a worse
        # measured front for an improvement in a projected side estimate.
        accepted = best is None or (
            score < history[best]["loss"]
            and all(
                error <= history[best]["depth_rms"][view] + 1e-7
                for view, error in side.items()
            )
        )
        history.append(
            {
                "round": i,
                "loss": score,
                "depth_rms": side,
                "accepted": accepted,
                "rendered": measured,
                "recipe": str(path),
                "face_shape": candidate["face_shape"],
            }
        )
        if accepted:
            best = i
            recipe = candidate
            (out / "best.yaml").write_bytes(path.read_bytes())
        else:
            step *= 0.5
        report = {
            "targets": target,
            "best_round": best,
            "history": history,
            "visual_review": "pending",
        }
        (out / "optimization.json").write_text(json.dumps(report, indent=2))
        print(
            f"Round {i} RMS relative error {score:.2%}, best round {best}", flush=True
        )
        shape = propose(
            recipe["face_shape"], target, history[best]["rendered"], locked, step
        )
        if any(row["face_shape"] == shape for row in history):
            break
        candidate = dict(recipe, face_shape=shape)
    return report


def write_review(out, portrait, report):
    """Keep the original and all trials visible, including rejected trials."""
    import os
    from html import escape
    from urllib.parse import quote

    ref = quote(os.path.relpath(portrait, out))
    page = [
        """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Lumina · Portrait refinement</title>
<style>
body{background:#121823;color:#eef2fb;font:16px system-ui;margin:3vw}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:1em}
article{background:#202b39;padding:1em;border-radius:10px}
img{width:100%;height:240px;object-fit:contain}
h2,a,summary{color:#ffce87}summary{cursor:pointer;padding:.6em 0}
table{width:100%;font-variant-numeric:tabular-nums}td{text-align:right}
</style><h1>Portrait refinement</h1>
<p>Lower RMS error means closer landmark ratios. Check identity and expressions separately.</p><main>""",
        f'<article><h2>Reference</h2><a href="{ref}"><img src="{ref}" alt="Source portrait"></a></article>',
    ]
    for row in report["history"]:
        i = row["round"]
        status = (
            "Best score"
            if i == report["best_round"]
            else "Accepted"
            if row["accepted"]
            else "Rejected"
        )
        page.append(
            f"<article><h2>Round {i} · {status}</h2><p>RMS error {row['loss']:.2%}</p>"
        )
        for view in ("front", "quarter", "profile", "battle"):
            if view == "quarter":
                page.append("<details><summary>Other views</summary>")
            path = f"render/round_{i}/{view}_neutral.png"
            page.append(
                f'<a href="{path}"><img loading="lazy" src="{path}" alt="{view}"></a>'
            )
        page.append(
            "</details><table><tr><th>Ratio</th><th>Target</th><th>Render</th></tr>"
        )
        for k, target in report["targets"].items():
            page.append(
                f"<tr><td>{escape(k)}</td><td>{target:.3f}</td><td>{row['rendered'][k]:.3f}</td></tr>"
            )
        page.append(
            f'</table><p><a href="round_{i}/recipe.yaml">Recipe</a></p></article>'
        )
    (out / "index.html").write_text("\n".join(page + ["</main>"]), encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("study", type=Path)
    for key in ("config", "out", "redot"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--project", type=Path, default=ROOT / "project")
    p.add_argument("--renderer", default="gl_compatibility")
    p.add_argument("--models", type=Path, nargs=2, required=True)
    p.add_argument("--pose-python", default=sys.executable)
    p.add_argument("--rounds", type=int, default=3)
    args = p.parse_args()
    report = json.loads((args.study / "report.json").read_text())
    path = args.study / "recipe.yaml"
    config = args.config.resolve()
    for file, digest in [
        (config, report["inputs"].get(str(config))),
        (path, report["recipe_hash"]),
    ]:
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            p.error(f"Study mismatch for {file}. Regenerate the study first.")
    if args.rounds < 0:
        p.error("Expected a nonnegative round count")
    data = yaml.safe_load(config.read_text())
    locks = {"face_shape": data.get("face_shape", {})}
    validate_face(locks, "study", str(config.parent))
    out = args.out.resolve()
    out.mkdir(parents=True)

    def evaluate(path):
        bundle = path.parent / "bundle"
        compile_character(str(path), str(bundle))
        subprocess.run(
            [
                str(args.redot),
                "--path",
                str(args.project.resolve()),
                "--audio-driver",
                "Dummy",
                "--rendering-method",
                args.renderer,
                "--script",
                "res://tests/face_capture.gd",
                "--",
                str(out / "render"),
                str(bundle),
                "--quick",
            ],
            check=True,
        )
        image = out / "render" / path.parent.name / "front_neutral.png"
        return ratios(
            detect(image, args.models, path.parent / "points.json", args.pose_python)
        )

    recipe = yaml.safe_load(path.read_text())
    depth = None
    if "depth_landmarks" in data:
        source = Gltf.load(recipe["base_body"])

        def depth(shape, baseline):
            fixed = RANGES if baseline else locks["face_shape"]
            return depth_fit(source, shape, fixed, data["depth_landmarks"])

    result = optimize(
        recipe,
        report["targets"],
        locks["face_shape"],
        args.rounds,
        evaluate,
        out,
        depth,
    )
    write_review(out, report["references"]["neutral"], result)


if __name__ == "__main__":
    main()
