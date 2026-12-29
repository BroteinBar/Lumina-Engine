# Lumina QA Preflight & Link Auditors

Read-only, deterministic preflight tooling for compiled Lumina character bundles, compiled motion clips, choreography clip dependencies, and Android review frame reports. See [QA_INVENTORIES.md](QA_INVENTORIES.md) for the base inventory and snapshot-diff tools (`bundle_inventory.py`, `compare_inventory.py`, `motion_inventory.py`).

## Tools

| Tool | Purpose | Exit Codes (`0` / `1` / `2`) | Tests |
|---|---|---|---|
| `scripts/qa/clip_dependencies.py` | Validates choreography YAML via `lumina_compiler.schemas.load_yaml` + `validate_choreography`, resolves `tracks.clips` against `<motions_root>/<clip>.lumina_motion.json`, rejects path escapes, reports missing clips with `actor` and `tick`. | `0` valid & resolved / `1` schema, missing, or unsafe clip / `2` missing path or bad YAML | `tests/test_clip_dependencies.py` |
| `scripts/qa/rig_links.py` | Checks `lumina_rig.json` against `model.glb` node/skin/IBM indices, humanoid mappings (distinguishing absent optional bones from broken references), spring chains, and node constraints. | `0` all links valid / `1` broken ref or missing required bone / `2` missing or malformed bundle | `tests/test_rig_links.py` |
| `scripts/qa/texture_links.py` | Detects missing textures, unsafe relative paths, filename case mismatches, and broken material/GLB texture references. Supports embedded GLB images; lists unused images as informational. | `0` all links valid / `1` missing, case mismatch, unsafe, or broken material / `2` missing or malformed bundle | `tests/test_texture_links.py` |
| `scripts/qa/frame_report.py` | Validates one or more Android review `metrics.json` reports, prints `median_ms`, `p95_ms`, deltas vs first report, `peak_draws`, and reported `video_bytes`/`video_mib`. Warns on mismatched `actors`/`frames`. Supports user budgets. | `0` valid & within budgets / `1` budget exceeded / `2` invalid file, schema, or values | `tests/test_frame_report.py` |
| `scripts/qa/preflight.py` | Aggregates `bundle_inventory`, `rig_links`, `texture_links`, and optional `motion_inventory` + `clip_dependencies` in one pass with direct Python calls (no shell subprocesses). | `0` all checks pass / `1` one or more check failures / `2` invalid CLI args or missing top-level path | `tests/test_preflight.py` |

---

## Verified Examples

### 1. One-pass preflight on a compiled character, motions, and choreographies

```bash
.venv/bin/python scripts/qa/preflight.py \
  project/samples/compiled/characters/seed_san \
  --motions-root project/samples/compiled/motions \
  --choreography project/samples/choreography \
  --out .work/qa/sample_preflight.json
```

Observed result: exit `0`, `checks_passed: 5`, `checks_failed: 0`, `failure_count: 0` across `seed_san`, all 20 compiled motions, and all 9 sample choreographies.

### 2. Standalone rig and texture link audits across all compiled sample characters

```bash
.venv/bin/python scripts/qa/rig_links.py \
  project/samples/compiled/characters/* \
  --root project/samples/compiled/characters \
  --out .work/qa/sample_rig_links.json

.venv/bin/python scripts/qa/texture_links.py \
  project/samples/compiled/characters/* \
  --root project/samples/compiled/characters \
  --out .work/qa/sample_texture_links.json
```

Observed result: exit `0` on all 5 compiled sample characters (`seed_san`, `vroid_female`, `vroid_female_bald`, `vroid_male`, `vroid_male_bald`) for both rig links and texture links.

### 3. Choreography clip dependency audit

```bash
.venv/bin/python scripts/qa/clip_dependencies.py \
  project/samples/choreography \
  --motions-root project/samples/compiled/motions \
  --root project/samples/choreography \
  --out .work/qa/sample_clip_dependencies.json
```

Observed result: exit `0`, `choreography_count: 9`, `passed_count: 9`, `failed_count: 0`.

### 4. Android frame metrics report with user budgets

```bash
.venv/bin/python scripts/qa/frame_report.py \
  baseline/metrics.json current/metrics.json \
  --max-median-ms 16.6 \
  --max-p95-ms 22.0 \
  --max-p95-delta-ms 2.0 \
  --max-peak-draws 220 \
  --max-video-mib 256
```

### 5. Run the complete QA test suite

```bash
.venv/bin/python -m pytest -q \
  tests/test_bundle_inventory.py \
  tests/test_compare_inventory.py \
  tests/test_motion_inventory.py \
  tests/test_clip_dependencies.py \
  tests/test_rig_links.py \
  tests/test_texture_links.py \
  tests/test_frame_report.py \
  tests/test_preflight.py
```

---

## Limitations

- **Static & structural only:** None of these scripts run Redot, load shaders, render frames, or verify visual/animation quality.
- **Dynamic `tracks.moves`:** `clip_dependencies.py` resolves static `tracks.clips` against `<motions_root>/<clip>.lumina_motion.json`; runtime-generated `tracks.moves` entries (e.g., `move_cleave_4v4.yaml`, `move_whip_4v4.yaml`) are listed under `move_references` as informational and are not resolved against static motion files.
- **Android metrics counters (`frame_report.py`):** `median_ms`/`p95_ms`/`max_ms` come from wall-clock `Time.get_ticks_usec()` around `frame_post_draw`, and `video_bytes` comes from `Performance.RENDER_VIDEO_MEM_USED`. Do **not** infer GPU-only execution time or unique physical VRAM/unified-memory usage from these counters.
- **Skin overrides:** `texture_links.py` audits `lumina_rig.json["materials"]` and `model.glb` images/textures/materials; custom texture paths inside `skins[*].material_overrides` are not currently traversed.
