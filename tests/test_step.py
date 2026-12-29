# SPDX-License-Identifier: MPL-2.0
"""step.py: a failure is written down with what it said, and nothing private goes with it."""
import json
import subprocess
import sys
from pathlib import Path

STEP = str(Path(__file__).parent.parent / "scripts/step.py")


def test_failures_are_kept_and_addresses_are_not(tmp_path):
    book = tmp_path / "runs.jsonl"
    say = "import sys; print('warning: thin ice'); print('at 192.168.7.8 in /home/somebody/x'); sys.exit(3)"
    r = subprocess.run([sys.executable, STEP, str(book), "ilka", "try", "--", sys.executable, "-c", say], capture_output=True, text=True)
    subprocess.run([sys.executable, STEP, str(book), "ilka", "none", "--", "no-such-program"], capture_output=True)
    rows = [json.loads(x) for x in book.read_text().splitlines()]
    assert r.returncode == 3 and [q["exit"] for q in rows] == [3, 127] and rows[0]["warnings"] == ["warning: thin ice"]
    assert "192.168" not in book.read_text() and "somebody" not in book.read_text() and "at MACHINE in ~/x" in rows[0]["said"]
