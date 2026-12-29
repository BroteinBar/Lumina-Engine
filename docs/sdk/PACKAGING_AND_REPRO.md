# Lumina SDK Packaging, Inventory & Reproduction Commands

This document covers the runtime inventory rules, packaging policies, and exact commands to reproduce and verify local Lumina SDK archives.

---

Both variants include the [authoring guide](AGENT_GUIDE.md) as `lumina_sdk/AGENT_GUIDE.md` when built from the full checkout. Its manifest entry covers the guide text. Compiler tools, samples and private studies remain outside the archive.

## 1. Runtime Dependency Inventory Summary

Scanned via `scripts/sdk/inventory.py` against `project/addons/lumina` (`v0.9.0`) and optional `project/addons/effekseer` (`v1.70e.10`):

| Category | Status | Details |
|---|---|---|
| Mandatory core addon (`addons/lumina/`) | **Mandatory** | **134 source files** (`.gd`, `.gd.uid`, `.gdshader`, `.gdshaderinc`, `.glsl`, `.tscn`, `plugin.cfg`, 8 built-in `*.fx.yaml` presets, 5 project-authored flipbook sheets + `.sheet.json` + `fx/textures/.gdignore`). Every hard `load()`/`#include`/`[ext_resource]` resolves strictly inside `res://addons/lumina/`. |
| Autoloads | **None** | `0` autoload singletons required. |
| InputMap actions | **None** | `0` input actions required (runtime never calls `Input` or `InputMap`). |
| Sample-only default paths | **Sample-only (overridable)** | `res://samples/compiled/weapons` (`lumina_stage.gd:94,1008`) and `res://samples/compiled/motions` (`lumina_timeline_player.gd:20`). Both are optional fallback strings overridden via `play_choreography(path, {"weapons_root": ..., "motions_root": ...})` and never loaded on stage startup. |
| Generated import artifacts | **Excluded** | `lumina_contour.glsl.import` (core) and `icon16.png.import`, `icon64.png.import` (Effekseer) embed dev-project `res://.godot/imported/...` hashes and are stripped; fresh host `--import` regenerates them cleanly. |
| Source UIDs & `.gdignore` | **Preserved** | All `*.uid` files and `addons/lumina/fx/textures/.gdignore` (required so `LuminaFlipbook` loads raw PNGs via `Image.load_from_file`) are preserved verbatim. |
| Optional Effekseer plugin (`addons/effekseer/`) | **Optional** | **30 files** (`plugin.cfg`, `plugin.gd`, `effekseer.gdextension`, `LICENSE` (MIT), editor/import GDScripts + `.uid`s, shaders, icons, and 3 native binaries: `linux.x86_64`, `windows.x86_64`, `android.arm64`). Accessed dynamically by `LuminaEffekseerFx` via `ClassDB.class_exists("EffekseerEmitter3D")`. |
| First-party Lumina license | **MPL 2.0 (`LICENSE`)** | `LICENSE` at the top of the repository is present and bundled as `lumina_sdk/LICENSE_LUMINA.txt` alongside `lumina_sdk/THIRD_PARTY_NOTICES.txt`. Both variants pass `--strict-licenses` with `"redistribution_cleared": true`. |

---

## 2. Hard Packaging Guardrails

`scripts/sdk/inventory.py` and `scripts/sdk/package_sdk.py` refuse to package (exit non-zero) when any of the following occur:

- Missing required core files (`plugin.cfg`, `lumina_stage.tscn`, core shaders, `fx/textures/.gdignore`) or missing required Effekseer files (including `addons/effekseer/LICENSE` in the `effekseer` variant).
- Any hard `res://` reference outside the packaged addon root(s).
- Any symlink file or symlink directory inside the addon tree (or ZipSlip `..` / absolute paths / symlink entries during `verify_archive` or `extract_archive`).
- Any local filesystem path leak (`/srv/`, `/home/...`, `/Users/...`, `C:\`) or sensitive/credential file (`.env*`, `*.key`, `*.pem`, `*secret*`, `*credential*`) inside the addon tree.
- Any non-commercial (`CC-BY-NC`) license marker inside packaged files.
- Missing core license when `--strict-licenses` is passed (or missing/unclear `addons/effekseer/LICENSE` in the `effekseer` variant).

### Determinism Guarantees

Archives are built with:
- Lexicographically sorted POSIX member paths.
- Fixed ZIP DOS timestamp `(2026, 1, 1, 0, 0, 0)`.
- Normalized Unix mode bits (`0o755` for native binaries/executables, `0o644` for regular files).
- Deterministic `ZIP_DEFLATED` (`compresslevel=9`) and `json.dumps(..., indent=2, sort_keys=True)`.

---

## 3. Commands to Reproduce Locally

All commands run from the top of the repository using Python 3.9+ (`.venv/bin/python`) and keep outputs strictly under `.work/sdk/`:

### Run Inventory Only
```bash
.venv/bin/python -m scripts.sdk.inventory --variant core
.venv/bin/python -m scripts.sdk.inventory --variant effekseer
```

### Build Core & Opt-In Effekseer Archives (Strict Licenses)
```bash
.venv/bin/python scripts/sdk/package_sdk.py --out .work/sdk/release --variant core --strict-licenses
.venv/bin/python scripts/sdk/package_sdk.py --out .work/sdk/release --variant effekseer --strict-licenses
```

### Rebuild Patched Effekseer Platform Binaries
```bash
# Linux x86_64 and Android arm64 (needs the Android NDK, tried with 26.1)
./scripts/build_effekseer.sh --platform linux
./scripts/build_effekseer.sh --platform android

# Windows x86_64 (cross-compile with MinGW on Linux, or run on Windows with MSVC)
./scripts/build_effekseer.sh --platform windows
# On Windows (Visual Studio x64 Native Tools PowerShell):
# .\scripts\build_effekseer_windows.ps1
```

### Verify Bit-Identical Reproducibility Across Fresh Directories
```bash
.venv/bin/python scripts/sdk/package_sdk.py --out .work/sdk/dist_a --variant core
.venv/bin/python scripts/sdk/package_sdk.py --out .work/sdk/dist_b --variant core
diff -u .work/sdk/dist_a/lumina-sdk-0.9.0-core.zip.sha256 .work/sdk/dist_b/lumina-sdk-0.9.0-core.zip.sha256
```

### Run Full SDK Packaging & Isolated Host Test Suite
```bash
.venv/bin/python -m pytest -q tests/test_sdk_*.py | tee .work/sdk/pytest_sdk.log
```

### Run Isolated Clean-Host Headless Redot Smoke Tests Directly
```bash
# Core variant (no Effekseer, no samples)
.venv/bin/python scripts/sdk/smoke_host.py \
  --archive .work/sdk/release/lumina-sdk-0.9.0-core.zip \
  --work-dir .work/sdk/smoke_core

# Core variant + external caller-supplied bundle & choreography (outside SDK distribution)
.venv/bin/python scripts/sdk/smoke_host.py \
  --archive .work/sdk/release/lumina-sdk-0.9.0-core.zip \
  --work-dir .work/sdk/smoke_scenario \
  --bundle project/samples/compiled/characters/seed_san \
  --weapon project/samples/compiled/weapons/anime_sword_1h \
  --motions-root project/samples/compiled/motions \
  --choreography project/samples/choreography/combo_3hit_1h.yaml
```
