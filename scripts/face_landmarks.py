# SPDX-License-Identifier: MPL-2.0
"""Local RTMLib worker. Separately runnable in an existing pose environment (the compiler ships the code)."""

import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parents[1] / "compiler/lumina_compiler/face_landmarks_worker.py"), run_name="__main__")
