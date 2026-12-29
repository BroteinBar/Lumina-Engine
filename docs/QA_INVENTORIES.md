# Lumina QA Inventory Tools

Read-only, deterministic JSON inventory and comparison CLIs for compiled Lumina character bundles and compiled motion clips. All tools use `.venv/bin/python`, never modify input directories, and emit sorted-key JSON with relative identities (no host-specific absolute paths).

## Tools

| Tool | Purpose | Tests |
|---|---|---|
| `scripts/qa/bundle_inventory.py` | Deterministic JSON inventory of one or more compiled character folders (relative file sizes, texture dimensions/pixel totals, GLB mesh/primitive/vertex/triangle counts). | `tests/test_bundle_inventory.py` |
| `scripts/qa/compare_inventory.py` | Compares two `bundle_inventory.py` snapshots by relative `id`, lists added/removed bundles separately, and enforces explicit growth limits. | `tests/test_compare_inventory.py` |
| `scripts/qa/motion_inventory.py` | Deterministic JSON inventory and validator for compiled `.lumina_motion.json` clips (duration, tracked bones, key counts, timing/transform/nonfinite checks). | `tests/test_motion_inventory.py` |

---

## Exit Codes

| Tool | `0` | `1` | `2` |
|---|---|---|---|
| `bundle_inventory.py` | All bundles valid; JSON emitted | — | Missing path/rig/model, path escape, duplicate id, or malformed JSON/GLB/image (diagnostic on `stderr`) |
| `compare_inventory.py` | Comparison succeeded and all configured limits passed (`ok: true`) | Comparison succeeded, one or more configured limits or `--fail-on-added`/`--fail-on-removed` checks failed (`ok: false`) | Missing file, invalid JSON, unsupported schema version, duplicate id, or negative limit (diagnostic on `stderr`) |
| `motion_inventory.py` | All motion clips valid (`ok: true`, `invalid_count: 0`) | One or more motion clips failed schema, timing, transform, or finiteness checks (`ok: false`) | Missing input path, empty directory, or unreadable/non-JSON file (diagnostic on `stderr`) |

---

## Verified Examples

### 1. Inventory a compiled character bundle

```bash
.venv/bin/python scripts/qa/bundle_inventory.py \
  project/samples/compiled/characters/seed_san \
  --out .work/qa/sample_bundle_inventory.json
```

Observed summary on `project/samples/compiled/characters/seed_san`:
- `file_count: 29`, `total_bytes: 11082556`, `model_bytes: 7253680`
- `mesh_count: 5`, `primitive_count: 22`, `triangle_count: 45058`
- `texture_count: 27`, `total_texture_pixels: 11599872`

### 2. Compare two inventory snapshots with explicit budgets

```bash
.venv/bin/python scripts/qa/compare_inventory.py \
  .work/qa/baseline_bundles.json \
  .work/qa/current_bundles.json \
  --max-texture-pixel-growth-pct 10 \
  --max-model-bytes-growth-pct 15 \
  --max-primitive-growth 2 \
  --fail-on-removed \
  --out .work/qa/bundle_diff.json
```

Configurable limit flags:
- `--max-texture-pixel-growth <int>` / `--max-texture-pixel-growth-pct <float>`
- `--max-model-bytes-growth <int>` / `--max-model-bytes-growth-pct <float>`
- `--max-primitive-growth <int>` / `--max-primitive-growth-pct <float>`
- `--fail-on-added` / `--fail-on-removed`

### 3. Inventory and validate compiled motions

```bash
.venv/bin/python scripts/qa/motion_inventory.py \
  project/samples/compiled/motions \
  --root project/samples/compiled/motions \
  --out .work/qa/sample_motion_inventory.json
```

Observed summary on `project/samples/compiled/motions`:
- `motion_count: 20`, `valid_count: 20`, `invalid_count: 0`, `ok: true`
- Example clip (`1h_sword_slash`): `duration_sec: 1.0`, `fps: 60.0`, `frame_count: 61`, `tracked_bone_count: 19`, `total_bone_keys: 1159`

---

## Repeatable Baseline Procedure

1. **Capture a baseline snapshot** before making character or export changes:
   ```bash
   .venv/bin/python scripts/qa/bundle_inventory.py \
     project/samples/compiled/characters/* \
     --root project/samples/compiled/characters \
     --out .work/qa/baseline_bundles.json
   ```
2. **Capture a post-change snapshot** after recompiling:
   ```bash
   .venv/bin/python scripts/qa/bundle_inventory.py \
     project/samples/compiled/characters/* \
     --root project/samples/compiled/characters \
     --out .work/qa/current_bundles.json
   ```
3. **Compare against budgets**:
   ```bash
   .venv/bin/python scripts/qa/compare_inventory.py \
     .work/qa/baseline_bundles.json \
     .work/qa/current_bundles.json \
     --max-texture-pixel-growth-pct 10 \
     --max-model-bytes-growth-pct 15 \
     --max-primitive-growth 0 \
     --fail-on-removed
   ```
4. **Validate compiled motions**:
   ```bash
   .venv/bin/python scripts/qa/motion_inventory.py \
     project/samples/compiled/motions \
     --root project/samples/compiled/motions
   ```
5. **Run the QA inventory test suite**:
   ```bash
   .venv/bin/python -m pytest -q \
     tests/test_bundle_inventory.py \
     tests/test_compare_inventory.py \
     tests/test_motion_inventory.py
   ```

---

## Limitations

- **`bundle_inventory.py`:**
  - Counts `triangle_count` only for triangle-list primitives (`mode == 4`); other glTF primitive modes still count toward `primitive_count` and `vertex_count`.
  - Inspects external image files with standard extensions (`.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tga`) plus GLB-embedded `bufferView` images; does not decode compressed GPU-only container formats (e.g., `.ktx2`, `.dds`).
- **`compare_inventory.py`:**
  - Supports `schema_version == 1` snapshots only.
  - Growth limits apply to positive deltas (`current - baseline > limit`); reductions always pass. Any positive growth from a `0` baseline fails percentage limits (`--max-*-pct`).
- **`motion_inventory.py`:**
  - Validates `schema_version == 1` `.lumina_motion.json` clips.
  - Quaternion unit-norm tolerance is `0.05` (`|norm - 1.0| > 0.05` is flagged as malformed).
  - Caps per-track malformed-key reports at 3 entries per track to keep output bounded.
  - Performs structural and numerical validation only; does not assess retargeting quality, visual poses, or foot sliding.
