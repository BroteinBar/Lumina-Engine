#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Check dependency closure of a Lumina Godot/Redot addon directory.

Read-only toward all inputs. Scans source files (.gd, .tscn, .tres, .gdshader,
.gdshaderinc, .glsl, .cfg) and classifies every `res://` reference into:
  - mandatory: preload(), load(), ResourceLoader.load(), extends "...", [ext_resource], #include
  - optional_default: overridable default strings (e.g. var/const/opts.get defaults)
  - dynamic_string: template/prefix strings combined dynamically (trailing /, %, +, format)
  - comment: references inside comments (ignored for closure)

Fails (exit 1) if any mandatory reference is missing on disk or escapes outside the
allowed addon prefix(es). Optional external defaults (e.g. res://samples/) are reported
separately as warnings unless --strict-defaults is set.

Exit codes:
  0 — mandatory dependency closure is clean inside allowed addon root(s)
  1 — broken or external mandatory dependency (or external default under --strict-defaults)
  2 — missing addon directory or invalid CLI arguments
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCHEMA_VERSION = 1
SCAN_EXTS = {".gd", ".tscn", ".tres", ".gdshader", ".gdshaderinc", ".glsl", ".cfg"}

RES_STR_RE = re.compile(r'(["\'])(res://[^"\']*)\1')
MANDATORY_GD_RE = re.compile(
    r'\b(?:preload|load|ResourceLoader\.load)\s*\(\s*(["\'])(res://[^"\']+)\1'
    r'|\bextends\s+(["\'])(res://[^"\']+)\3'
)
EXT_RESOURCE_RE = re.compile(r'\[ext_resource\b[^\]]*\bpath=(["\'])(res://[^"\']+)\1')
INCLUDE_RE = re.compile(r'^\s*#include\s+(["\'])([^"\']+)\1')
DEFAULT_ASSIGN_RE = re.compile(
    r'(?:\b(?:var|const)\b[^=:\n]*(?::=|=)|\.get\s*\([^,\n]+,)\s*(["\'])(res://[^"\']+)\1'
)


class AddonPathsError(ValueError):
    """Raised when the addon directory does not exist or arguments are invalid."""


def _split_line_comment(line: str, ext: str, in_block_comment: bool) -> Tuple[str, str, bool]:
    """Split a line into (code_part, comment_part, next_in_block_comment)."""
    if ext in (".gdshader", ".gdshaderinc", ".glsl"):
        code_chars: List[str] = []
        comm_chars: List[str] = []
        i = 0
        n = len(line)
        in_str: Optional[str] = None
        while i < n:
            ch = line[i]
            if in_block_comment:
                if ch == "*" and i + 1 < n and line[i + 1] == "/":
                    comm_chars.append("*/")
                    in_block_comment = False
                    i += 2
                    continue
                comm_chars.append(ch)
                i += 1
                continue
            if in_str:
                code_chars.append(ch)
                if ch == "\\" and i + 1 < n:
                    code_chars.append(line[i + 1])
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
                i += 1
                continue
            if ch in ('"', "'"):
                in_str = ch
                code_chars.append(ch)
                i += 1
                continue
            if ch == "/" and i + 1 < n and line[i + 1] == "/":
                comm_chars.append(line[i:])
                break
            if ch == "/" and i + 1 < n and line[i + 1] == "*":
                in_block_comment = True
                comm_chars.append("/*")
                i += 2
                continue
            code_chars.append(ch)
            i += 1
        return "".join(code_chars), "".join(comm_chars), in_block_comment

    # GDScript / .tscn / .tres / .cfg: '#' or ';' outside quotes
    comment_char = ";" if ext in (".cfg", ".tscn", ".tres") else "#"
    in_str = None
    for i, ch in enumerate(line):
        if in_str:
            if ch == "\\" and i + 1 < len(line):
                continue
            if ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'"):
            in_str = ch
            continue
        if ch == comment_char:
            return line[:i], line[i:], False
    return line, "", False


def _is_dynamic_res(res_path: str, code_line: str) -> bool:
    if res_path.endswith("/") or "%" in res_path or "{" in res_path:
        return True
    # Concatenation directly adjacent to the quoted literal
    escaped = re.escape(res_path)
    if re.search(rf'["\']{escaped}["\']\s*(?:\+|\.path_join\b|%)', code_line):
        return True
    return False


def _classify_target(res_path: str, addon_prefix: str, addon_dir: Path) -> Tuple[str, Optional[bool]]:
    """Return (scope, exists_on_disk) where scope is 'internal' | 'sample' | 'host_external'."""
    if res_path.startswith(addon_prefix):
        rel = res_path[len(addon_prefix):]
        if not rel or ".." in Path(rel).parts:
            return "internal", False
        target = (addon_dir / rel).resolve()
        try:
            target.relative_to(addon_dir.resolve())
        except ValueError:
            return "host_external", None
        return "internal", target.exists()
    if res_path.startswith("res://samples/"):
        return "sample", None
    return "host_external", None


def scan_addon_closure(
    addon_dir: Path,
    *,
    addon_prefix: str = "res://addons/lumina/",
    strict_defaults: bool = False,
) -> Dict[str, Any]:
    """Scan an addon directory and classify all resource references."""
    if not addon_dir.is_dir():
        raise AddonPathsError(f"addon directory not found: {addon_dir}")
    if not addon_prefix.startswith("res://") or not addon_prefix.endswith("/"):
        raise AddonPathsError(f"addon_prefix must start with 'res://' and end with '/', got {addon_prefix!r}")

    mandatory: List[Dict[str, Any]] = []
    optional_defaults: List[Dict[str, Any]] = []
    dynamic_strings: List[Dict[str, Any]] = []
    comments: List[Dict[str, Any]] = []
    errors: List[str] = []
    warnings: List[str] = []

    files_scanned = 0
    for fpath in sorted(addon_dir.rglob("*")):
        if not fpath.is_file() or fpath.suffix.lower() not in SCAN_EXTS:
            continue
        files_scanned += 1
        rel_file = fpath.relative_to(addon_dir).as_posix()
        ext = fpath.suffix.lower()
        text = fpath.read_text(encoding="utf-8", errors="replace")

        in_block = False
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            code, comm, in_block = _split_line_comment(raw_line, ext, in_block)

            # Comments
            for m in RES_STR_RE.finditer(comm):
                comments.append({"file": rel_file, "line": lineno, "path": m.group(2)})
            # Also bare res:// in comments without quotes
            if "res://" in comm and not RES_STR_RE.search(comm):
                for bm in re.finditer(r"res://[^\s,;)\]]+", comm):
                    comments.append({"file": rel_file, "line": lineno, "path": bm.group(0)})

            if not code.strip():
                continue

            seen_on_line: set[str] = set()

            # Shader #include
            if ext in (".gdshader", ".gdshaderinc", ".glsl"):
                im = INCLUDE_RE.match(code)
                if im:
                    inc_target = im.group(2)
                    if inc_target.startswith("res://"):
                        res_p = inc_target
                    else:
                        # Relative shader include resolved against current file's folder
                        rel_inc = (fpath.parent / inc_target).resolve()
                        try:
                            sub = rel_inc.relative_to(addon_dir.resolve()).as_posix()
                            res_p = addon_prefix + sub
                        except ValueError:
                            res_p = f"res://{inc_target}"
                    scope, exists = _classify_target(res_p, addon_prefix, addon_dir)
                    rec = {
                        "exists": exists,
                        "file": rel_file,
                        "kind": "include",
                        "line": lineno,
                        "path": res_p,
                        "scope": scope,
                    }
                    mandatory.append(rec)
                    seen_on_line.add(res_p)
                    if scope != "internal":
                        errors.append(f"{rel_file}:{lineno}: mandatory #include escapes addon ({res_p})")
                    elif not exists:
                        errors.append(f"{rel_file}:{lineno}: missing mandatory #include ({res_p})")
                    continue

            # [ext_resource] in .tscn/.tres
            if ext in (".tscn", ".tres"):
                for em in EXT_RESOURCE_RE.finditer(code):
                    res_p = em.group(2)
                    scope, exists = _classify_target(res_p, addon_prefix, addon_dir)
                    mandatory.append({
                        "exists": exists,
                        "file": rel_file,
                        "kind": "ext_resource",
                        "line": lineno,
                        "path": res_p,
                        "scope": scope,
                    })
                    seen_on_line.add(res_p)
                    if scope != "internal":
                        errors.append(f"{rel_file}:{lineno}: mandatory ext_resource escapes addon ({res_p})")
                    elif not exists:
                        errors.append(f"{rel_file}:{lineno}: missing mandatory ext_resource ({res_p})")

            # GDScript mandatory preload/load/extends
            for mm in MANDATORY_GD_RE.finditer(code):
                res_p = mm.group(2) or mm.group(4)
                if not res_p or res_p in seen_on_line:
                    continue
                if _is_dynamic_res(res_p, code):
                    scope, _ = _classify_target(res_p, addon_prefix, addon_dir)
                    dynamic_strings.append({"file": rel_file, "line": lineno, "path": res_p, "scope": scope})
                    seen_on_line.add(res_p)
                    continue
                scope, exists = _classify_target(res_p, addon_prefix, addon_dir)
                mandatory.append({
                    "exists": exists,
                    "file": rel_file,
                    "kind": "preload_or_extends",
                    "line": lineno,
                    "path": res_p,
                    "scope": scope,
                })
                seen_on_line.add(res_p)
                if scope != "internal":
                    errors.append(f"{rel_file}:{lineno}: mandatory resource escapes addon ({res_p})")
                elif not exists:
                    errors.append(f"{rel_file}:{lineno}: missing mandatory resource ({res_p})")

            # Optional default strings (var/const/opts.get defaults)
            for dm in DEFAULT_ASSIGN_RE.finditer(code):
                res_p = dm.group(2)
                if res_p in seen_on_line:
                    continue
                scope, exists = _classify_target(res_p, addon_prefix, addon_dir)
                if _is_dynamic_res(res_p, code):
                    dynamic_strings.append({"file": rel_file, "line": lineno, "path": res_p, "scope": scope})
                    seen_on_line.add(res_p)
                    continue
                optional_defaults.append({
                    "exists": exists,
                    "file": rel_file,
                    "line": lineno,
                    "path": res_p,
                    "scope": scope,
                })
                seen_on_line.add(res_p)
                if scope != "internal":
                    msg = f"{rel_file}:{lineno}: optional default references {scope} path ({res_p})"
                    warnings.append(msg)
                    if strict_defaults:
                        errors.append(msg)

            # Any remaining res:// literals on the code line
            for rm in RES_STR_RE.finditer(code):
                res_p = rm.group(2)
                if res_p in seen_on_line:
                    continue
                scope, exists = _classify_target(res_p, addon_prefix, addon_dir)
                if _is_dynamic_res(res_p, code):
                    dynamic_strings.append({"file": rel_file, "line": lineno, "path": res_p, "scope": scope})
                else:
                    optional_defaults.append({
                        "exists": exists,
                        "file": rel_file,
                        "line": lineno,
                        "path": res_p,
                        "scope": scope,
                    })
                    if scope != "internal":
                        msg = f"{rel_file}:{lineno}: non-mandatory string references {scope} path ({res_p})"
                        warnings.append(msg)
                        if strict_defaults:
                            errors.append(msg)
                seen_on_line.add(res_p)

    return {
        "addon_prefix": addon_prefix,
        "comment_count": len(comments),
        "comments": comments,
        "dynamic_string_count": len(dynamic_strings),
        "dynamic_strings": dynamic_strings,
        "errors": errors,
        "files_scanned": files_scanned,
        "mandatory": mandatory,
        "mandatory_count": len(mandatory),
        "ok": len(errors) == 0,
        "optional_default_count": len(optional_defaults),
        "optional_defaults": optional_defaults,
        "schema_version": SCHEMA_VERSION,
        "warnings": warnings,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("addon_dir", type=Path, help="Path to addon directory (e.g. project/addons/lumina)")
    parser.add_argument(
        "--prefix",
        default="res://addons/lumina/",
        help="Expected res:// prefix for internal addon resources (default: res://addons/lumina/)",
    )
    parser.add_argument(
        "--strict-defaults",
        action="store_true",
        help="Treat external optional default strings (e.g. res://samples/) as errors",
    )
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    try:
        report = scan_addon_closure(args.addon_dir, addon_prefix=args.prefix, strict_defaults=args.strict_defaults)
    except AddonPathsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
