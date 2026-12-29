# SPDX-License-Identifier: MPL-2.0
"""Every source file of ours says under which licence it is: the Mozilla licence counts file by file, and files get copied out alone."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OTHERS = ("project/addons/effekseer/", "compiler/lumina_compiler/native/meshoptimizer/", "compiler/lumina_compiler/native/xatlas/", "third_party/", "project/samples/raw/")


def test_every_file_of_ours_is_labelled():
    said = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True)
    if said.returncode:
        pytest.skip("not a git checkout")
    ours = [f for f in said.stdout.split("\0") if f.endswith((".py", ".gd", ".gdshader", ".gdshaderinc", ".sh", ".cpp")) and not f.startswith(OTHERS) and (ROOT / f).is_file()]
    bare = [f for f in ours if "SPDX-License-Identifier:" not in (ROOT / f).read_text(encoding="utf-8")[:300]]
    assert len(ours) > 300 and not bare, "no licence label at the top of: %s" % ", ".join(bare[:10])
