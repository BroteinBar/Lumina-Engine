# SPDX-License-Identifier: MPL-2.0
"""Generate moves for one body in one style.

    lumina-compile generate-moves (--character <bundle dir> | --rig <skinned .glb> [--hints hints.yaml])
        --profile <style.yaml> --moves <move.yaml> [<move.yaml> ...] [--weapon <weapon bundle dir>] [--out <dir>]

Each move becomes <out>/<move id>__<profile id>.lumina_motion.json (by default in the character
bundle's moves/ folder, which is where a choreography's `moves` track looks for it): an ordinary motion clip (full
rotations, root motion, foot contacts) plus the move's markers (phase starts, contact) and the
values the profile picked, so a result can be traced back to its choices.
"""
from __future__ import annotations

import argparse
import json
import os
from typing import List, Optional

import yaml

from .body_plan import generic_plan, humanoid_plan
from .moves import generate, load_move, load_profile, weapon_from_bundle
from .review import reference_check
from .skeleton import generic_from_gltf, humanoid_from_bundle


def body(character: Optional[str], rig: Optional[str], hints: Optional[str]):
    if character:
        sk = humanoid_from_bundle(character)
        return sk, humanoid_plan(sk)
    plan, sk = generic_plan(generic_from_gltf(rig), yaml.safe_load(open(hints)) if hints else None)
    return sk, plan


def load_plugins(paths) -> None:
    """Run each plugin file's `register(moves)` so it can add strikers and paths
    (moves.register_striker / moves.register_path) before anything is generated."""
    import importlib.util
    from . import moves as moves_module
    for k, path in enumerate(paths or []):
        spec = importlib.util.spec_from_file_location("lumina_motion_plugin_%d" % k, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not hasattr(mod, "register"):
            raise ValueError("plugin %s has no register(moves) function" % path)
        mod.register(moves_module)


def run(args: argparse.Namespace) -> List[str]:
    load_plugins(getattr(args, "plugin", None))
    sk, plan = body(args.character, args.rig, args.hints)
    prof = load_profile(args.profile)
    weapon = weapon_from_bundle(args.weapon) if args.weapon else None
    priors = json.load(open(args.priors)) if getattr(args, "priors", None) else None
    if not args.out:
        if not args.character:
            raise ValueError("--out is required with --rig (a character bundle defaults to <bundle>/moves)")
        args.out = os.path.join(args.character, "moves")
    os.makedirs(args.out, exist_ok=True)
    written = []
    for path in args.moves:
        move = load_move(path)
        clip = generate(sk, plan, move, prof, weapon)
        if priors and move.get("reference"):
            clip["reference_check"] = reference_check(sk, plan, clip, priors, str(move["reference"]))
            for w in clip["reference_check"]:
                print("[lumina] warning: %s: %s" % (clip["id"], w))
        out = os.path.join(args.out, clip["id"] + ".lumina_motion.json")
        json.dump(clip, open(out, "w"), separators=(",", ":"))
        written.append(out)
        print("[lumina] %s: %d frames, contact at %.0f%%, %s" % (clip["id"], clip["frame_count"], 100 * clip["markers"]["contact"],
              ", ".join("%s %.2fs" % (p["name"], p["duration"]) for p in clip["phases"])))
    return written


def add_parser(sub) -> None:
    g = sub.add_parser("generate-moves", help="moves + a style profile -> generated motion clips for one body")
    src = g.add_mutually_exclusive_group(required=True)
    src.add_argument("--character", help="compiled humanoid character bundle")
    src.add_argument("--rig", help="skinned glTF/GLB of any body (its plan is inferred)")
    g.add_argument("--hints", help="YAML naming body-plan roles the inference should not guess")
    g.add_argument("--profile", required=True)
    g.add_argument("--moves", nargs="+", required=True)
    g.add_argument("--weapon")
    g.add_argument("--plugin", action="append", help="Python file whose register(moves) adds strikers / paths")
    g.add_argument("--priors", help="reference measurements (scripts/motion_ref/measure.py): moves with a `reference:` "
                                    "kind are checked against them and warned about when implausible")
    g.add_argument("--out", help="default: <character bundle>/moves, where the stage looks for them")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="generate-moves")
    sub = ap.add_subparsers(dest="cmd")
    add_parser(sub)
    run(ap.parse_args(["generate-moves"] + list(argv or [])))


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
