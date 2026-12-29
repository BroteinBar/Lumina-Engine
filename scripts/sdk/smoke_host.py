# SPDX-License-Identifier: MPL-2.0
"""Isolated headless host smoke runner for packaged Lumina SDK archives (Python 3.9+)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.engine import REDOT
from scripts.sdk.package_sdk import extract_archive

DEFAULT_REDOT_BIN = Path(REDOT)

SCRIPT_ERROR_RE = re.compile(
    r"SCRIPT ERROR:|Parse Error:|SHADER ERROR:|Failed to load script|Could not parse|Assertion failed",
    re.IGNORECASE,
)
RENDERER_ERROR_RE = re.compile(
    r"Cannot initialize Vulkan|No display|Unable to initialize display|VK_ERROR_INITIALIZATION_FAILED",
    re.IGNORECASE,
)
NATIVE_CRASH_RE = re.compile(r"handle_crash:\s*Program crashed with signal", re.IGNORECASE)


@dataclass
class SmokeResult:
    status: str  # ok | missing_binary | renderer_unavailable | native_crash | import_error | script_error | assertion_failed
    variant: str
    redot_bin: str
    host_dir: str
    import_rc: Optional[int] = None
    run_rc: Optional[int] = None
    report: Dict[str, object] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    import_log_path: Optional[str] = None
    run_log_path: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _find_redot_bin(explicit: Optional[Path]) -> Optional[Path]:
    if explicit is not None:
        return explicit if (explicit.is_file() and os.access(explicit, os.X_OK)) else None
    return DEFAULT_REDOT_BIN if DEFAULT_REDOT_BIN.is_file() else None


def _isolated_env(work_home: Path) -> Dict[str, str]:
    env = os.environ.copy()
    home_dir = work_home / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(home_dir)
    env["XDG_CONFIG_HOME"] = str(home_dir / ".config")
    env["XDG_DATA_HOME"] = str(home_dir / ".local" / "share")
    env["XDG_CACHE_HOME"] = str(home_dir / ".cache")
    return env


def run_isolated_smoke(
    archive_path: Path,
    host_template_dir: Path,
    redot_bin: Optional[Path] = None,
    work_dir: Optional[Path] = None,
    bundle_dir: Optional[Path] = None,
    choreography_path: Optional[Path] = None,
    weapon_dir: Optional[Path] = None,
    motions_root: Optional[Path] = None,
    timeout_sec: int = 120,
) -> SmokeResult:
    """Extract an SDK archive into an isolated temp host and execute headless Redot smoke tests."""
    resolved_bin = _find_redot_bin(redot_bin)
    cleanup_temp = work_dir is None
    base_dir = Path(tempfile.mkdtemp(prefix="lumina_sdk_host_")) if work_dir is None else work_dir.resolve()
    host_dir = base_dir / "host_project"
    if host_dir.exists():
        shutil.rmtree(host_dir)
    host_dir.mkdir(parents=True, exist_ok=True)

    try:
        manifest = extract_archive(archive_path, host_dir)
        variant = str(manifest.get("variant", "core"))

        # Copy isolated minimal host project files (project.godot + smoke_core.gd).
        for src in sorted(host_template_dir.iterdir()):
            if src.is_file() and not src.name.endswith(".import"):
                shutil.copy2(src, host_dir / src.name)

        if variant == "effekseer":
            # Redot 26.2 crashes on teardown when cold import hot-loads the extension.
            # Register it at startup in this fresh host before scanning resources.
            cache = host_dir / ".godot"
            cache.mkdir(exist_ok=True)
            (cache / "extension_list.cfg").write_text(
                "res://addons/effekseer/effekseer.gdextension\n", encoding="utf-8")
            effects = host_template_dir / "effects"
            if effects.is_dir():
                shutil.copytree(effects, host_dir / "effects", ignore=shutil.ignore_patterns("*.import"))

        if resolved_bin is None:
            return SmokeResult(
                status="missing_binary",
                variant=variant,
                redot_bin=str(redot_bin or DEFAULT_REDOT_BIN),
                host_dir=str(host_dir),
                errors=[f"Redot executable not found: {redot_bin or DEFAULT_REDOT_BIN}"],
            )

        env = _isolated_env(base_dir)
        logs_dir = base_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        import_log = logs_dir / "import.log"
        run_log = logs_dir / "smoke.log"
        report_json = logs_dir / "smoke_report.json"

        # 1. Headless import (generates .godot/ caches & imports lumina_contour.glsl cleanly).
        imp_cmd = [
            str(resolved_bin),
            "--headless",
            "--audio-driver",
            "Dummy",
            "--path",
            str(host_dir),
            "--import",
            "--quit",
        ]
        imp_proc = subprocess.run(
            imp_cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        import_log.write_text(imp_proc.stdout, encoding="utf-8")

        if imp_proc.returncode != 0:
            if RENDERER_ERROR_RE.search(imp_proc.stdout):
                status = "renderer_unavailable"
            elif NATIVE_CRASH_RE.search(imp_proc.stdout) or imp_proc.returncode < 0:
                status = "native_crash"
            else:
                status = "import_error"
            return SmokeResult(
                status=status,
                variant=variant,
                redot_bin=str(resolved_bin),
                host_dir=str(host_dir),
                import_rc=imp_proc.returncode,
                errors=[f"Headless --import exited with rc={imp_proc.returncode}"],
                import_log_path=str(import_log),
            )
        if SCRIPT_ERROR_RE.search(imp_proc.stdout):
            return SmokeResult(
                status="script_error",
                variant=variant,
                redot_bin=str(resolved_bin),
                host_dir=str(host_dir),
                import_rc=imp_proc.returncode,
                errors=["Script/shader error detected during headless --import"],
                import_log_path=str(import_log),
            )

        # 2. Headless smoke execution.
        run_cmd: List[str] = [
            str(resolved_bin),
            "--headless",
            "--audio-driver",
            "Dummy",
            "--path",
            str(host_dir),
            "--script",
            "res://smoke_core.gd",
            "--",
            "--variant",
            variant,
            "--report",
            str(report_json),
        ]
        if bundle_dir is not None:
            run_cmd.extend(["--bundle", str(bundle_dir.resolve())])
        if choreography_path is not None:
            run_cmd.extend(["--choreography", str(choreography_path.resolve())])
        if weapon_dir is not None:
            run_cmd.extend(["--weapon", str(weapon_dir.resolve())])
        if motions_root is not None:
            run_cmd.extend(["--motions-root", str(motions_root.resolve())])

        run_proc = subprocess.run(
            run_cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        run_log.write_text(run_proc.stdout, encoding="utf-8")

        parsed_report: Dict[str, object] = {}
        if report_json.is_file():
            try:
                parsed_report = json.loads(report_json.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                parsed_report = {}

        if RENDERER_ERROR_RE.search(run_proc.stdout) and run_proc.returncode != 0:
            return SmokeResult(
                status="renderer_unavailable",
                variant=variant,
                redot_bin=str(resolved_bin),
                host_dir=str(host_dir),
                import_rc=imp_proc.returncode,
                run_rc=run_proc.returncode,
                report=parsed_report,
                errors=["Renderer unavailable in headless environment"],
                import_log_path=str(import_log),
                run_log_path=str(run_log),
            )

        if NATIVE_CRASH_RE.search(run_proc.stdout) or run_proc.returncode < 0:
            return SmokeResult(
                status="native_crash",
                variant=variant,
                redot_bin=str(resolved_bin),
                host_dir=str(host_dir),
                import_rc=imp_proc.returncode,
                run_rc=run_proc.returncode,
                report=parsed_report,
                errors=[f"Native crash detected during smoke execution (rc={run_proc.returncode})"],
                import_log_path=str(import_log),
                run_log_path=str(run_log),
            )

        if SCRIPT_ERROR_RE.search(run_proc.stdout):
            return SmokeResult(
                status="script_error",
                variant=variant,
                redot_bin=str(resolved_bin),
                host_dir=str(host_dir),
                import_rc=imp_proc.returncode,
                run_rc=run_proc.returncode,
                report=parsed_report,
                errors=["Script/parse/shader error detected in smoke output"],
                import_log_path=str(import_log),
                run_log_path=str(run_log),
            )

        if run_proc.returncode != 0 or not parsed_report.get("ok", False):
            errs = list(parsed_report.get("errors", [])) if isinstance(parsed_report.get("errors"), list) else []
            if not errs:
                errs.append(f"Smoke script exited with rc={run_proc.returncode}")
            return SmokeResult(
                status="assertion_failed",
                variant=variant,
                redot_bin=str(resolved_bin),
                host_dir=str(host_dir),
                import_rc=imp_proc.returncode,
                run_rc=run_proc.returncode,
                report=parsed_report,
                errors=[str(e) for e in errs],
                import_log_path=str(import_log),
                run_log_path=str(run_log),
            )

        return SmokeResult(
            status="ok",
            variant=variant,
            redot_bin=str(resolved_bin),
            host_dir=str(host_dir),
            import_rc=imp_proc.returncode,
            run_rc=run_proc.returncode,
            report=parsed_report,
            errors=[],
            import_log_path=str(import_log),
            run_log_path=str(run_log),
        )
    finally:
        if cleanup_temp and base_dir.exists():
            shutil.rmtree(base_dir, ignore_errors=True)


def main(argv: Optional[Sequence[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Run isolated Redot headless smoke test on a Lumina SDK zip.")
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--host-template", type=Path, default=repo_root / "tests" / "sdk_host")
    parser.add_argument("--redot-bin", type=Path, default=None)
    parser.add_argument("--work-dir", type=Path, default=None)
    parser.add_argument("--bundle", type=Path, default=None, help="Optional caller-supplied compiled character bundle dir.")
    parser.add_argument("--choreography", type=Path, default=None, help="Optional caller-supplied choreography YAML.")
    parser.add_argument("--weapon", type=Path, default=None, help="Optional caller-supplied compiled weapon bundle dir.")
    parser.add_argument("--motions-root", type=Path, default=None, help="Optional caller-supplied compiled motions dir.")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args(argv)

    res = run_isolated_smoke(
        archive_path=args.archive,
        host_template_dir=args.host_template,
        redot_bin=args.redot_bin,
        work_dir=args.work_dir,
        bundle_dir=args.bundle,
        choreography_path=args.choreography,
        weapon_dir=args.weapon,
        motions_root=args.motions_root,
        timeout_sec=args.timeout,
    )
    print(json.dumps(res.to_dict(), indent=2, sort_keys=True))
    return 0 if res.status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
