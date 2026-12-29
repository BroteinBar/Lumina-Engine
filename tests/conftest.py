# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "compiler"))
sys.path.insert(0, ROOT)

from scripts import first_import  # noqa: E402
from scripts.engine import REDOT  # noqa: E402
from vrm_fixtures import write_character_tree, write_weapon_tree  # noqa: E402

SAMPLES = os.path.join(ROOT, "project", "samples")


def pytest_configure(config):
    """A fresh checkout: Redot scans the project once, or no script of the addon finds another."""
    if REDOT and not first_import.knows():
        ok, said = first_import.scan(REDOT)
        if not ok:
            pytest.exit("Redot could not scan the project:\n" + said[-3000:], returncode=3)


@pytest.fixture
def samples_root():
    return SAMPLES


@pytest.fixture
def vrm1_tree(tmp_path):
    return write_character_tree(str(tmp_path / "samples"), version=1)


@pytest.fixture
def vrm0_tree(tmp_path):
    return write_character_tree(str(tmp_path / "samples"), version=0)


@pytest.fixture
def weapon_tree(tmp_path):
    return write_weapon_tree(str(tmp_path / "samples"))


def quiet(_msg):
    pass
