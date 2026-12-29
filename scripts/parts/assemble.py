# SPDX-License-Identifier: MPL-2.0
"""Combine a base-body character recipe and a complete tailored outfit in a fresh directory."""
import argparse
from pathlib import Path
import yaml

from tailor import build, load_base
from lumina_compiler.character_compiler import compile_character


def assemble(character, pattern, out, hide="(?i:tops|bottoms|shoes|accessory)", draft=False):
    actor = yaml.safe_load(character.read_text())
    layers = yaml.safe_load(pattern.read_text())
    if "base_body" not in actor or "outfit" in actor or "rigid_garments" in actor:
        raise ValueError("requires a base_body recipe without outfit or rigid_garments")
    for key in ("base_body", "face_template", "body_template", "hair"):
        if isinstance(actor.get(key), str):
            actor[key] = str((character.parent / actor[key]).resolve())
    actor["garments"] = ["sample.glb"]
    if hide:
        previous = actor.get("hide_materials")
        actor["hide_materials"] = previous+"|"+hide if previous else hide
    mesh = build(load_base(actor["base_body"]), layers, pattern.parent)
    out.mkdir(parents=True, exist_ok=False)
    (out/"sample.glb").write_bytes(mesh)
    (out/"actor.yaml").write_text(yaml.safe_dump(actor))
    if not draft:
        compile_character(str(out/"actor.yaml"), str(out/"bundle"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("character","pattern","out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--hide", default="(?i:tops|bottoms|shoes|accessory)")
    assemble(**vars(parser.parse_args()))
