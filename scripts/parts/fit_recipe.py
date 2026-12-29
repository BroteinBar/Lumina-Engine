# SPDX-License-Identifier: MPL-2.0
"""Translate an ordered, versioned garment recipe to fit_garment arguments."""
import math
from pathlib import Path

import yaml


def fit_arguments(path):
    path = Path(path).resolve()
    recipe = yaml.safe_load(path.read_text())
    if not isinstance(recipe, dict) or recipe.get("version") != 1:
        raise ValueError("Expected a version 1 garment recipe")
    required = {"base", "figure", "mask", "names", "layers"}
    unknown = set(recipe) - required - {"version", "arm_deg", "glove_len"}
    if unknown or required - set(recipe):
        raise ValueError(f"Unknown keys {unknown}, missing keys {required - set(recipe)}")

    def source(filename, directory=path.parent):
        if not isinstance(filename, str) or not filename or ":" in filename:
            raise ValueError(f"Expected a local path, got {filename!r}")
        p = (directory / filename).resolve()
        if not p.is_file():
            raise ValueError(f"Missing input {p}")
        return str(p)

    def number(value):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"Expected a nonnegative number, got {value!r}")
        return str(value)

    args = []
    for key in ("base", "figure", "mask", "names"):
        args.extend(["--" + key, source(recipe[key])])
    if recipe.get("arm_deg", "auto") != "auto":
        args.extend(["--arm-deg", number(recipe["arm_deg"])])
    if "glove_len" in recipe:
        args.extend(["--glove-len", number(recipe["glove_len"])])
    if not isinstance(recipe["layers"], list) or not recipe["layers"]:
        raise ValueError("Expected a non-empty list of layers")
    seen = set()
    flags = {"pair", "loose", "tpose", "along_arm", "legs", "fitted", "hung", "over", "keep_layer"}
    for layer in recipe["layers"]:
        if not isinstance(layer, dict):
            raise ValueError("Expected a layer mapping")
        if "template" in layer:
            template = Path(source(layer["template"]))
            defaults = yaml.safe_load(template.read_text())
            if not isinstance(defaults, dict) or defaults.pop("version", None) != 1:
                raise ValueError(f"Expected a version 1 garment template in {template}")
            if set(defaults) - {"mesh", "clear", "fit_gap", "flags"}:
                raise ValueError(f"Unknown garment template fields in {template}")
            if "mesh" in defaults and "mesh" not in layer:
                defaults["mesh"] = source(defaults["mesh"], template.parent)
            layer = {**defaults, **layer}
            del layer["template"]
        if not {"name", "mesh", "front"} <= set(layer):
            raise ValueError("Each layer needs name, mesh and front")
        unknown = set(layer) - {"name", "mesh", "front", "back", "clear", "fit_gap", "flags"}
        if unknown:
            raise ValueError(f"Unknown layer keys {unknown}")
        name = layer["name"]
        if not isinstance(name, str) or not name.isidentifier() or name in seen:
            raise ValueError(f"Invalid or duplicate layer name {name!r}")
        seen.add(name)
        images = [source(layer[k]) for k in ("mesh", "front", "back") if k in layer]
        args.extend(["--garment", name + "=" + ":".join(images)])
        options = layer.get("flags", [])
        if not isinstance(options, list) or not all(isinstance(x, str) and x in flags for x in options):
            raise ValueError(f"Invalid flags for {name}")
        for option in options:
            args.extend(["--" + option.replace("_", "-"), name])
        for key in ("clear", "fit_gap"):
            if key in layer:
                args.extend(["--" + key.replace("_", "-"), name + "=" + number(layer[key])])
    return args
