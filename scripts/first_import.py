#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Lets Redot scan the project once, so that it knows the addon's classes. Needed after a fresh checkout and after new `class_name` scripts.

    python scripts/first_import.py [path/to/redot]        # or set REDOT

The Effekseer extension is registered first: Redot 26.2 crashes on its way out when it finds it during the scan."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts.engine import find  # noqa: E402

PROJECT = os.path.join(ROOT, "project")
EXTENSION = "res://addons/effekseer/effekseer.gdextension"


def knows(project=PROJECT):
    cache = os.path.join(project, ".godot", "global_script_class_cache.cfg")
    return os.path.isfile(cache) and "LuminaStage" in open(cache, encoding="utf-8").read()


def scan(program, project=PROJECT):
    known = os.path.join(project, ".godot", "extension_list.cfg")
    os.makedirs(os.path.dirname(known), exist_ok=True)
    text = open(known, encoding="utf-8").read() if os.path.isfile(known) else ""
    if EXTENSION not in text.split("\n") and os.path.isfile(os.path.join(project, EXTENSION[6:])):
        with open(known, "a", encoding="utf-8") as f:
            f.write(("" if not text or text.endswith("\n") else "\n") + EXTENSION + "\n")
    run = subprocess.run([program, "--headless", "--audio-driver", "Dummy", "--path", project, "--import", "--quit"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return knows(project), run.stdout.decode("utf-8", "replace")


if __name__ == "__main__":
    program = find(sys.argv[1] if len(sys.argv) > 1 else None)
    if not program:
        sys.exit("No Redot or Godot found. Give its path, or set REDOT.")
    ok, said = scan(program)
    if not ok:
        sys.exit("The scan did not finish:\n" + said[-3000:])
    print("Ready: Redot knows Lumina's classes.")
