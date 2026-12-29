# SPDX-License-Identifier: MPL-2.0
"""Local RTMLib worker. Separately runnable in an existing pose environment."""

import argparse
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs=2, type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("images", nargs="+", type=Path)
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.images = [i.resolve() for i in args.images]
    detector, pose = [str(p.resolve(strict=True)) for p in args.models]
    os.chdir(args.out.parent)
    from rtmlib import Wholebody
    model = Wholebody(
        det=detector, pose=pose, pose_input_size=(288, 384), backend="onnxruntime", device="cpu"
    )
    results = {}
    for path in args.images:
        pixels = np.asarray(Image.open(path).convert("RGB"))[:, :, ::-1].copy()
        points, scores = model(pixels)
        if not len(points):
            raise ValueError(f"{path}: no face found")
        best = int(np.argmax(scores[:, 23:91].mean(axis=1)))  # one head can come back as two overlapping subjects
        results[str(path)] = {"points": points[best, 23:91].tolist(), "scores": scores[best, 23:91].tolist(),
                              "body": points[best].tolist(), "body_scores": scores[best].tolist()}
    args.out.write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
