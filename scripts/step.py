# SPDX-License-Identifier: MPL-2.0
"""Runs one step of making a character and never lets its end go unnoticed.

    python scripts/step.py RUNS.jsonl CHARACTER STEP -- lumina-compile draw-hair ...

One line per run goes into RUNS.jsonl: when, how long, the command, how it ended, its warnings, and the last lines of what it said if it failed.
Failed runs stay in the file after a later one succeeds: they are what the next person learns from. `python scripts/step.py RUNS.jsonl` prints them as a table."""
import datetime
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path


def private(text):
    """The record is meant to be passed on: no addresses of machines, no home folders."""
    text = re.sub(r"\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}\b", "MACHINE", text)
    return re.sub(r"/(?:home|Users)/[^/\s\"']+", "~", text)


def table(book):
    for r in map(json.loads, Path(book).read_text().splitlines()):
        print("%s  %-8s %-22s %6.0f s  %s" % (r["at"], r["who"], r["step"], r["seconds"], "ok" if r["exit"] == 0 else "FAILED: " + (r.get("said") or ["?"])[-1][:140]))
        for w in r.get("warnings", []):
            print("      " + w[:200])


def main(argv):
    if len(argv) == 1:
        return table(argv[0])
    book, who, step, dashes, *cmd = argv
    if dashes != "--" or not cmd:
        sys.exit(__doc__)
    t, lines = time.time(), []
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        for line in p.stdout:
            print(line, end="", flush=True)
            lines.append(line.rstrip())
        code = p.wait()
    except KeyboardInterrupt:
        p.wait()
        code = 130
    except OSError as e:
        lines.append(str(e))
        code = 127
    row = {"at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "who": who, "step": step, "seconds": round(time.time() - t, 1), "exit": code,
           "command": " ".join(shlex.quote(c) for c in cmd),
           "warnings": list(dict.fromkeys(x.strip() for x in lines if re.search(r"warning:|likeness:", x)))[:20]}
    if code:
        row["said"] = [x for x in lines if x.strip()][-12:]
    with open(book, "a") as f:
        f.write(private(json.dumps(row)) + "\n")
    sys.exit(code if 0 <= code < 256 else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
