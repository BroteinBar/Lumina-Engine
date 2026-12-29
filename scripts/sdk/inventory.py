# SPDX-License-Identifier: MPL-2.0
"""Runtime inventory and policy scanner for Lumina SDK packaging (Python 3.9+)."""

from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

# Where an opened hero pack lies. Not a dependency: the pack brings the folder with it (LuminaHero).
HERO_HOME = "res://heroes/"

# Known sample-only defaults inside addons/lumina that are safe when a host omits res://samples/.
KNOWN_SAMPLE_DEFAULTS: Set[str] = {
    "res://samples/compiled/weapons",
    "res://samples/compiled/motions",
}

# Required files that must exist in addons/lumina for a valid core SDK.
REQUIRED_CORE_FILES: Tuple[str, ...] = (
    "addons/lumina/plugin.cfg",
    "addons/lumina/plugin.gd",
    "addons/lumina/stage/lumina_stage.tscn",
    "addons/lumina/stage/lumina_stage.gd",
    "addons/lumina/core/lumina_types.gd",
    "addons/lumina/core/lumina_bundle_loader.gd",
    "addons/lumina/rendering/lumina_material_factory.gd",
    "addons/lumina/rendering/shaders/lumina_common.gdshaderinc",
    "addons/lumina/rendering/shaders/lumina_cel.gdshader",
    "addons/lumina/rendering/shaders/lumina_outline.gdshader",
    "addons/lumina/rendering/shaders/lumina_contour.glsl",
    "addons/lumina/fx/textures/.gdignore",
)

REQUIRED_EFFEKSEER_FILES: Tuple[str, ...] = (
    "addons/effekseer/plugin.cfg",
    "addons/effekseer/plugin.gd",
    "addons/effekseer/effekseer.gdextension",
    "addons/effekseer/LICENSE",
)

TEXT_EXTENSIONS: Set[str] = {
    ".gd",
    ".gdshader",
    ".gdshaderinc",
    ".glsl",
    ".tscn",
    ".tres",
    ".cfg",
    ".gdextension",
    ".yaml",
    ".yml",
    ".json",
    ".uid",
    ".txt",
    ".md",
}

FORBIDDEN_DIR_NAMES: Set[str] = {
    ".godot",
    ".work",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".git",
    ".venv",
}

FORBIDDEN_FILE_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(r"^\.env(\..+)?$", re.IGNORECASE),
    re.compile(r".*\.(pem|key|p12|pfx|jks|keystore|pyc|pyo)$", re.IGNORECASE),
    re.compile(r".*(secret|credential|id_rsa|id_ed25519).*", re.IGNORECASE),
    re.compile(r"^\.DS_Store$"),
)

RES_REF_RE = re.compile(r"res://[A-Za-z0-9_./\-]+")
LOCAL_PATH_RE = re.compile(r"(?:/srv/|/home/[A-Za-z0-9_.\-]+/|/Users/[A-Za-z0-9_.\-]+/|[A-Za-z]:\\\\)")
NON_COMMERCIAL_RE = re.compile(r"\bCC[\s\-]*BY[\s\-]*NC\b|non[\-\s]?commercial\s+only", re.IGNORECASE)
HARD_LOAD_LINE_RE = re.compile(r"(?:^|\W)(?:preload|load)\s*\(|#include\s+\"|\[ext_resource\b")


@dataclass
class FileRecord:
    path: str  # POSIX path relative to host project root (e.g. addons/lumina/plugin.cfg)
    source_path: str  # Absolute source path on disk (never serialized into manifest)
    size: int
    sha256: str
    category: str
    executable: bool = False

    def to_manifest_entry(self) -> Dict[str, object]:
        return {
            "path": self.path,
            "size": self.size,
            "sha256": self.sha256,
            "category": self.category,
        }


@dataclass
class ResReference:
    source_file: str
    line: int
    target: str
    classification: str  # internal | sample_default_overrideable | external_hard_dependency | comment_only
    hard_load: bool


@dataclass
class LicenseFinding:
    component: str
    status: str  # present | missing | unclear
    spdx_or_summary: str
    license_file: Optional[str]
    notes: str


@dataclass
class InventoryReport:
    addon_version: str
    compiler_version: Optional[str]
    variant: str
    effekseer_version: Optional[str]
    files: List[FileRecord] = field(default_factory=list)
    excluded_generated_imports: List[str] = field(default_factory=list)
    res_references: List[ResReference] = field(default_factory=list)
    autoloads_required: List[str] = field(default_factory=list)
    input_actions_required: List[str] = field(default_factory=list)
    project_settings_used: List[str] = field(default_factory=list)
    effekseer_binaries: List[Dict[str, str]] = field(default_factory=list)
    licenses: List[LicenseFinding] = field(default_factory=list)
    blockers: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_json_dict(self) -> Dict[str, object]:
        return {
            "addon_version": self.addon_version,
            "compiler_version": self.compiler_version,
            "variant": self.variant,
            "effekseer_version": self.effekseer_version,
            "file_count": len(self.files),
            "files": [f.to_manifest_entry() for f in self.files],
            "excluded_generated_imports": self.excluded_generated_imports,
            "res_references": [asdict(r) for r in self.res_references],
            "autoloads_required": self.autoloads_required,
            "input_actions_required": self.input_actions_required,
            "project_settings_used": self.project_settings_used,
            "effekseer_binaries": self.effekseer_binaries,
            "licenses": [asdict(l) for l in self.licenses],
            "blockers": self.blockers,
            "warnings": self.warnings,
        }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_plugin_version(plugin_cfg: Path) -> str:
    if not plugin_cfg.is_file():
        raise FileNotFoundError(f"Missing plugin.cfg: {plugin_cfg}")
    parser = configparser.ConfigParser()
    parser.read(plugin_cfg, encoding="utf-8")
    if not parser.has_section("plugin") or not parser.has_option("plugin", "version"):
        raise ValueError(f"plugin.cfg missing [plugin] version: {plugin_cfg}")
    raw = parser.get("plugin", "version").strip()
    return raw.strip('"').strip("'")


def read_compiler_version(repo_root: Path) -> Optional[str]:
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.is_file():
        return None
    text = pyproject.read_text(encoding="utf-8")
    m = re.search(r'(?m)^\s*version\s*=\s*["\']([^"\']+)["\']', text)
    return m.group(1) if m else None


def classify_file(rel_posix: str) -> str:
    name = os.path.basename(rel_posix)
    if name == ".gdignore":
        return "gdignore"
    if name == "plugin.cfg":
        return "plugin_cfg"
    if name.upper().startswith("LICENSE") or name.upper().startswith("COPYING"):
        return "license"
    if rel_posix.endswith(".gd.uid") or rel_posix.endswith(".uid"):
        return "uid"
    if rel_posix.endswith(".gd"):
        return "script"
    if rel_posix.endswith(".gdshader"):
        return "shader"
    if rel_posix.endswith(".gdshaderinc"):
        return "shader_include"
    if rel_posix.endswith(".glsl"):
        return "compute_shader"
    if rel_posix.endswith(".tscn") or rel_posix.endswith(".tres"):
        return "scene"
    if rel_posix.endswith(".fx.yaml") or rel_posix.endswith(".yaml") or rel_posix.endswith(".yml"):
        return "preset"
    if rel_posix.endswith(".gdextension"):
        return "gdextension"
    if rel_posix.endswith((".so", ".dll", ".dylib")):
        return "native_binary"
    if rel_posix.endswith((".png", ".webp", ".svg")):
        return "texture"
    if rel_posix.endswith(".json"):
        return "metadata"
    return "other"


def _is_forbidden_filename(name: str) -> bool:
    return any(pat.match(name) for pat in FORBIDDEN_FILE_PATTERNS)


def _walk_addon_tree(
    addon_dir: Path,
    addon_name: str,
    report: InventoryReport,
) -> None:
    if not addon_dir.exists():
        report.blockers.append(f"Required addon directory missing: addons/{addon_name}")
        return
    if addon_dir.is_symlink():
        report.blockers.append(f"Symlink escape rejected at addon root: addons/{addon_name}")
        return

    resolved_root = addon_dir.resolve()
    for dirpath, dirnames, filenames in os.walk(addon_dir, topdown=True, followlinks=False):
        current_dir = Path(dirpath)
        dirnames.sort()
        filenames.sort()

        kept_dirs: List[str] = []
        for dname in dirnames:
            dpath = current_dir / dname
            rel_d = f"addons/{addon_name}/{dpath.relative_to(addon_dir).as_posix()}"
            if dpath.is_symlink():
                report.blockers.append(f"Symlink directory rejected: {rel_d}")
                continue
            if dname in FORBIDDEN_DIR_NAMES:
                report.warnings.append(f"Excluded cache/dev directory: {rel_d}")
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in filenames:
            fpath = current_dir / fname
            rel_posix = f"addons/{addon_name}/{fpath.relative_to(addon_dir).as_posix()}"

            if fpath.is_symlink():
                target = os.readlink(fpath)
                report.blockers.append(f"Symlink file rejected ({rel_posix} -> {target})")
                continue

            # Guard against any path resolving outside addon root.
            try:
                fpath.resolve().relative_to(resolved_root)
            except ValueError:
                report.blockers.append(f"Path escape outside addon root rejected: {rel_posix}")
                continue

            if fname.endswith(".import"):
                report.excluded_generated_imports.append(rel_posix)
                continue

            if _is_forbidden_filename(fname):
                report.blockers.append(f"Forbidden/sensitive file found in addon tree: {rel_posix}")
                continue

            cat = classify_file(rel_posix)
            is_exec = cat == "native_binary" or os.access(fpath, os.X_OK)
            report.files.append(
                FileRecord(
                    path=rel_posix,
                    source_path=str(fpath),
                    size=fpath.stat().st_size,
                    sha256=sha256_file(fpath),
                    category=cat,
                    executable=is_exec,
                )
            )


def _scan_text_file(
    rec: FileRecord,
    allowed_prefixes: Tuple[str, ...],
    report: InventoryReport,
) -> None:
    ext = Path(rec.path).suffix.lower()
    if ext not in TEXT_EXTENSIONS:
        return
    try:
        text = Path(rec.source_path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return

    is_license_file = rec.category == "license"
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        is_comment = stripped.startswith("#") or stripped.startswith("//") or stripped.startswith(";")

        # Local path leak check (ignore comments that do not contain hardcoded user paths,
        # but reject any /srv/ /home/ /Users/ C:\\ anywhere in shipped addon files).
        if not is_license_file and LOCAL_PATH_RE.search(line):
            report.blockers.append(
                f"Local filesystem path leak in {rec.path}:{lineno}: {stripped[:120]}"
            )

        # Reject non-commercial / CC-BY-NC redistribution markers inside SDK files.
        if NON_COMMERCIAL_RE.search(line):
            report.blockers.append(
                f"Non-commercial license marker rejected in {rec.path}:{lineno}: {stripped[:120]}"
            )

        # Check ProjectSettings / Input / Autoload usage (non-comment lines).
        if not is_comment:
            if "Input." in line or "InputMap." in line:
                report.input_actions_required.append(f"{rec.path}:{lineno}: {stripped[:80]}")
            for m_ps in re.finditer(r'(?:add_project_setting|ProjectSettings\.(?:get|set)_setting)\s*\(\s*"([^"]+)"', line):
                setting_name = m_ps.group(1)
                if setting_name not in report.project_settings_used:
                    report.project_settings_used.append(setting_name)

        # Scan all res:// references.
        for m in RES_REF_RE.finditer(line):
            target = m.group(0).rstrip(".,);:\"'")
            # Ignore bare res:// root fallback like `else "res://"`.
            if target in ("res://", HERO_HOME):
                continue
            hard_load = bool(HARD_LOAD_LINE_RE.search(line)) and not is_comment
            if any(target == p.rstrip("/") or target.startswith(p) for p in allowed_prefixes):
                cls = "internal"
            elif is_comment:
                cls = "comment_only"
            elif target in KNOWN_SAMPLE_DEFAULTS and not hard_load:
                cls = "sample_default_overrideable"
            else:
                cls = "external_hard_dependency"
                report.blockers.append(
                    f"Hard external resource reference outside SDK in {rec.path}:{lineno}: {target}"
                )
            report.res_references.append(
                ResReference(
                    source_file=rec.path,
                    line=lineno,
                    target=target,
                    classification=cls,
                    hard_load=hard_load,
                )
            )


def _audit_licenses(
    repo_root: Path,
    project_dir: Path,
    variant: str,
    core_license_override: Optional[Path],
    strict_licenses: bool,
    report: InventoryReport,
) -> None:
    # 1. Core Lumina first-party license check.
    candidates: List[Path] = []
    if core_license_override is not None:
        candidates.append(core_license_override)
    candidates.extend(
        [
            project_dir / "addons" / "lumina" / "LICENSE",
            repo_root / "LICENSE",
            repo_root / "LICENSE.txt",
            repo_root / "LICENSE.md",
        ]
    )
    found_core: Optional[Path] = None
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            found_core = cand
            break

    if found_core is not None:
        first_line = found_core.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        report.licenses.append(
            LicenseFinding(
                component="addons/lumina",
                status="present",
                spdx_or_summary=first_line or "Custom License",
                license_file=str(found_core),
                notes="First-party Lumina license file found and bundled.",
            )
        )
    else:
        msg = (
            "No root LICENSE or addons/lumina/LICENSE file exists in the repository. "
            "Redistribution terms for first-party Lumina core files are unspecified; "
            "treat archives built without a core LICENSE as local/internal only until a license is added."
        )
        report.licenses.append(
            LicenseFinding(
                component="addons/lumina",
                status="missing",
                spdx_or_summary="UNSPECIFIED (missing first-party LICENSE)",
                license_file=None,
                notes=msg,
            )
        )
        if strict_licenses:
            report.blockers.append(f"Missing required license notice for addons/lumina (--strict-licenses): {msg}")
        else:
            report.warnings.append(msg)

    # 2. Optional Effekseer third-party license check (mandatory when variant == effekseer).
    if variant == "effekseer":
        eff_lic = project_dir / "addons" / "effekseer" / "LICENSE"
        if not eff_lic.is_file() or eff_lic.stat().st_size == 0:
            report.blockers.append(
                "Missing required third-party license notice: addons/effekseer/LICENSE "
                "(refusing unlicensed redistribution of Effekseer)."
            )
            report.licenses.append(
                LicenseFinding(
                    component="addons/effekseer",
                    status="missing",
                    spdx_or_summary="MISSING",
                    license_file=None,
                    notes="Required MIT LICENSE file missing from addons/effekseer.",
                )
            )
        else:
            text = eff_lic.read_text(encoding="utf-8", errors="replace")
            if "MIT License" not in text or "Permission is hereby granted" not in text:
                report.blockers.append(
                    "Unclear third-party license in addons/effekseer/LICENSE (expected MIT License text)."
                )
                report.licenses.append(
                    LicenseFinding(
                        component="addons/effekseer",
                        status="unclear",
                        spdx_or_summary="UNCLEAR",
                        license_file=str(eff_lic),
                        notes="LICENSE file did not contain expected MIT License text.",
                    )
                )
            else:
                report.licenses.append(
                    LicenseFinding(
                        component="addons/effekseer",
                        status="present",
                        spdx_or_summary="MIT License (Copyright (c) 2020 Effekseer)",
                        license_file=str(eff_lic),
                        notes=(
                            "EffekseerForGodot4 1.80.7 (MIT). linux.x86_64 and android.arm64 include Lumina's "
                            "lumina-manual-update.patch; windows.x86_64 is upstream 1.70e.10 until rebuilt."
                        ),
                    )
                )


def _inventory_effekseer_binaries(report: InventoryReport) -> None:
    binary_notes = {
        "addons/effekseer/bin/linux/libeffekseer.x86_64.so": (
            "linux.x86_64",
            "Lumina patched 1.80.7 (deterministic manual_update + host shader clock; glibc >= 2.34)",
        ),
        "addons/effekseer/bin/windows/libeffekseer.x86_64.dll": (
            "windows.x86_64",
            "Upstream 1.70e.10 (frame-clock playback; rebuild from third_party/effekseer_godot4/lumina-manual-update.patch for deterministic manual_update)",
        ),
        "addons/effekseer/bin/android/libeffekseer.arm64.so": (
            "android.arm64",
            "Lumina patched 1.80.7 (deterministic manual_update + host shader clock; NDK 26.1, API 24)",
        ),
    }
    for rec in report.files:
        if rec.path in binary_notes:
            platform, note = binary_notes[rec.path]
            report.effekseer_binaries.append(
                {
                    "platform": platform,
                    "path": rec.path,
                    "size": str(rec.size),
                    "sha256": rec.sha256,
                    "build_status": note,
                }
            )


def scan_runtime(
    repo_root: Path,
    project_dir: Optional[Path] = None,
    variant: str = "core",
    core_license_override: Optional[Path] = None,
    strict_licenses: bool = False,
) -> InventoryReport:
    if variant not in ("core", "effekseer"):
        raise ValueError(f"Unsupported SDK variant: {variant!r} (expected 'core' or 'effekseer')")

    repo_root = repo_root.resolve()
    proj = (project_dir if project_dir is not None else repo_root / "project").resolve()

    lumina_cfg = proj / "addons" / "lumina" / "plugin.cfg"
    addon_version = read_plugin_version(lumina_cfg) if lumina_cfg.is_file() else "unknown"
    compiler_version = read_compiler_version(repo_root)

    eff_version: Optional[str] = None
    if variant == "effekseer":
        eff_cfg = proj / "addons" / "effekseer" / "plugin.cfg"
        eff_version = read_plugin_version(eff_cfg) if eff_cfg.is_file() else None

    report = InventoryReport(
        addon_version=addon_version,
        compiler_version=compiler_version,
        variant=variant,
        effekseer_version=eff_version,
    )

    if not lumina_cfg.is_file():
        report.blockers.append("Missing required plugin manifest: addons/lumina/plugin.cfg")

    _walk_addon_tree(proj / "addons" / "lumina", "lumina", report)
    if variant == "effekseer":
        _walk_addon_tree(proj / "addons" / "effekseer", "effekseer", report)

    report.files.sort(key=lambda r: r.path)
    report.excluded_generated_imports.sort()

    present_paths = {f.path for f in report.files}
    for req in REQUIRED_CORE_FILES:
        if req not in present_paths:
            report.blockers.append(f"Missing required core SDK file: {req}")
    if variant == "effekseer":
        for req in REQUIRED_EFFEKSEER_FILES:
            if req not in present_paths:
                report.blockers.append(f"Missing required Effekseer SDK file: {req}")

    allowed_prefixes: Tuple[str, ...] = (
        ("res://addons/lumina/", "res://addons/effekseer/")
        if variant == "effekseer"
        else ("res://addons/lumina/",)
    )
    for rec in report.files:
        _scan_text_file(rec, allowed_prefixes, report)

    if variant == "effekseer":
        _inventory_effekseer_binaries(report)

    _audit_licenses(repo_root, proj, variant, core_license_override, strict_licenses, report)

    report.project_settings_used.sort()
    report.input_actions_required.sort()
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Inventory Lumina runtime dependencies for SDK packaging.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--project-dir", type=Path, default=None)
    parser.add_argument("--variant", choices=("core", "effekseer"), default="core")
    parser.add_argument("--with-effekseer", action="store_true", help="Alias for --variant effekseer")
    parser.add_argument("--core-license", type=Path, default=None)
    parser.add_argument("--strict-licenses", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    variant = "effekseer" if args.with_effekseer else args.variant
    report = scan_runtime(
        repo_root=args.repo_root,
        project_dir=args.project_dir,
        variant=variant,
        core_license_override=args.core_license,
        strict_licenses=args.strict_licenses,
    )
    if args.as_json:
        print(json.dumps(report.to_json_dict(), indent=2, sort_keys=True))
    else:
        print(
            f"Lumina SDK Inventory | variant={report.variant} | addon={report.addon_version} "
            f"| compiler={report.compiler_version} | effekseer={report.effekseer_version}"
        )
        print(f"Files included: {len(report.files)}")
        print(f"Excluded generated .import files: {len(report.excluded_generated_imports)}")
        print(f"Blockers: {len(report.blockers)} | Warnings: {len(report.warnings)}")
        for b in report.blockers:
            print(f"  [BLOCKER] {b}")
        for w in report.warnings:
            print(f"  [WARN]    {w}")
    return 1 if report.blockers else 0


if __name__ == "__main__":
    sys.exit(main())
