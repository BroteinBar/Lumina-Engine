# SPDX-License-Identifier: MPL-2.0
"""Measure rendered portrait differences and build a private local comparison gallery."""

import argparse
import html
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import numpy as np
from face_optimize import loss
from face_study import cheek_palette, ratios
from PIL import Image


def compare(root, models, python, only=None, baseline=None):
    studies = sorted(root.glob("*/report.json"))
    if only:
        studies = [s for s in studies if s.parent.name == only]
    dest = root / only if only and studies else root
    frames = {
        p.parent.name: root / "render" / p.parent.name / "front_neutral.png"
        for p in studies
    }
    if not frames or not all(p.is_file() for p in frames.values()):
        raise ValueError("Each study needs a render/<name>/front_neutral.png")
    prior = {}
    if baseline:
        prior = {
            name: baseline.resolve() / "render" / name / frame.name
            for name, frame in frames.items()
        }
        for path in prior.values():
            if not path.is_file():
                raise FileNotFoundError(path)
    points = dest / "render_landmarks.json"
    subprocess.run(
        [
            str(python),
            str(Path(__file__).with_name("face_landmarks.py")),
            "--models",
            *map(str, models),
            "--out",
            str(points),
            *map(str, frames.values()),
            *map(str, prior.values()),
        ],
        check=True,
    )
    measured = json.loads(points.read_text())
    summary = {}

    def link(path):
        return quote(os.path.relpath(path, dest))

    page = [
        """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Lumina • Facial studies</title>
<style>
body{margin:3vw;background:#101922;color:#ebf1f7;font:16px system-ui}h1{font-size:36px}
h2,a,summary{color:#ffcb80}section{margin:2em 0;border-top:1px solid #567;padding:1em 0}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(270px,100%),1fr));gap:1em}
figure{margin:0}img{display:block;width:100%;height:240px;object-fit:cover;border-radius:8px}
figcaption{margin:8px 0;color:#c1d1df}summary{cursor:pointer;padding:1em 0}
td,th{padding:6px 12px;text-align:right}th:first-child,td:first-child{text-align:left}
</style><h1>Lumina &nbsp; / &nbsp; Facial studies</h1>
<p>Open a frame for its original resolution. Ratios compare detected front landmarks. Stock hair and clothing remain visible in engine captures.</p>"""
    ]

    def thumb(path, label):
        return f'<figure><a href="{link(path)}"><img loading="lazy" src="{link(path)}"></a><figcaption>{html.escape(label)}</figcaption></figure>'

    for report in studies:
        folder = report.parent
        name = folder.name
        info = json.loads(report.read_text())
        ref = Path(info["references"]["neutral"])
        frame = frames[name]
        observed = ratios(measured[str(frame)]["points"])
        target = info["targets"]
        residuals = {k: float(observed[k] - target[k]) for k in target}
        neutral = np.asarray(Image.open(frame).convert("RGB"), float)
        rest = frame.with_name("front_return.png")
        drift = None
        if rest.exists():
            drift = float(
                np.mean(abs(np.asarray(Image.open(rest).convert("RGB")) - neutral))
            )
        bundle = folder / "bundle"
        summary[name] = {
            "loss": loss(target, observed),
            "template": info["template"],
            "targets": target,
            "rendered": observed,
            "residuals": residuals,
            "return_frame_mean_abs_rgb": drift,
            "bundle_bytes": sum(
                p.stat().st_size for p in bundle.rglob("*") if p.is_file()
            ),
            "visual_review": info["visual_review"],
        }
        page.append(
            f"<section><h2>{html.escape(name.title())} &nbsp; / &nbsp; {html.escape(info['template'])}</h2>"
        )
        tones = {}
        if info.get("points"):
            tones["Portrait"] = cheek_palette(ref, info["points"])
        if prior:
            tones["Previous"] = cheek_palette(
                prior[name], measured[str(prior[name])]["points"]
            )
        tones["Render"] = cheek_palette(frame, measured[str(frame)]["points"])
        samples = {k: v["skin_color"] for k, v in tones.items() if v}
        summary[name]["cheek_samples"] = samples
        page.append(
            "<p>Cheek samples · "
            + " · ".join(
                f'{label} <span style="background:{color};padding:0 1em"></span> {color}'
                for label, color in samples.items()
            )
            + "</p>"
        )
        previous = ""
        if prior:
            before = ratios(measured[str(prior[name])]["points"])
            old = loss(target, before)
            new = summary[name]["loss"]
            summary[name].update(
                baseline_loss=old, baseline_rendered=before, improved=new < old
            )
            page.append(
                f"<p>Relative RMS error · previous {old:.2%} · current {new:.2%}</p>"
            )
            previous = thumb(prior[name], "Previous front")
        page.append(
            '<div class="row">'
            + thumb(ref, "Reference")
            + previous
            + thumb(frame, "Front")
            + thumb(frame.with_name("quarter_neutral.png"), "Three-quarter")
            + thumb(frame.with_name("profile_neutral.png"), "Profile")
            + "</div>"
        )
        preview = folder / "study.png"
        geometry = (
            f'<a href="{link(preview)}">Geometry and expressions</a> · '
            if preview.exists()
            else ""
        )
        page.append(
            f'<p>{geometry}<a href="{link(folder / "recipe.yaml")}">Recipe</a> · <a href="{link(report)}">Fitting record</a></p>'
        )
        page.append(
            "<details><summary>Landmark comparison and expression frames</summary><table><tr><th>Ratio</th><th>Portrait</th><th>Render</th><th>Difference</th></tr>"
        )
        for k in target:
            page.append(
                f"<tr><td>{k.replace('_', ' ')}</td><td>{target[k]:.3f}</td><td>{observed[k]:.3f}</td><td>{residuals[k]:+.3f}</td></tr>"
            )
        page.append('</table><div class="row">')
        for image in sorted(frame.parent.glob("*.png")):
            if image != frame:
                page.append(thumb(image, image.stem.replace("_", " ")))
        page.append("</div></details></section>")
    (dest / "evaluation.json").write_text(json.dumps(summary, indent=2))
    (dest / "index.html").write_text("\n".join(page))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--models", nargs=2, required=True, type=Path)
    parser.add_argument("--pose-python", default=sys.executable)
    parser.add_argument("--only")
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    compare(
        args.root.resolve(), args.models, args.pose_python, args.only, args.baseline
    )
