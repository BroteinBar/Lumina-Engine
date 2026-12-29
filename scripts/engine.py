# SPDX-License-Identifier: MPL-2.0
"""Where Redot is, for every test and script: $REDOT, or `redot` or `godot` on the PATH. "" when there is none."""
import os
import shutil


def find(said=None):
    for x in (said, os.environ.get("REDOT"), "redot", "godot4", "godot"):
        found = x and shutil.which(os.path.expanduser(x))
        if found:
            return found
    return ""


REDOT = find()


if __name__ == "__main__":
    print(REDOT)
