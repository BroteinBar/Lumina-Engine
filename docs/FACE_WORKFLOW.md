# Local portrait fitting runbook

Use this alongside [facial controls](FACE_SHAPING.md). Keep every study in its own
directory under `.work/`. The study is an editable first pass. A person should
judge likeness and decide whether to promote the recipe to the game's library.

## Fit the face to the drawing

Start here for a character with a portrait. One recipe field shapes and paints the
head from the drawing, with no script or slider work per character.

```yaml
face_portrait:
  image: neutral.png             # level, front-facing, brows and eyes uncovered
  landmarks: face_portrait.json  # optional, copied from an earlier build's bundle
```

- It pulls the head mesh onto the drawn features, matches the eye opening, sizes and
  paints the iris, and paints skin, freckles, nose, mouth, brows and lid lines.
  Expressions pass through the same change. `strength` (0..1) scales the shape change;
  below 1 the base's eyes stay. `paint: false` keeps the base's textures.
- It runs after `face_shape`, `face_art` and `proportions`. Its paint replaces theirs.
- It needs the `forge` extra and a local detector. `LUMINA_POSE_PYTHON` names a Python with
  rtmlib and `LUMINA_FACE_MODELS` the folder with the YOLOX and RTMW models. Every build saves
  the points it used as `face_portrait.json`. Keep a copy beside the recipe to rebuild the
  same bytes without a detector.
- Check `face_portrait` in the compile output. `eyes: base` means the drawn irises could not
  be read (closed, covered or grey).
- Limits: heads with the VRoid face layout. Only the front view is fitted, so nose and brow depth
  stay the base's. A tilted or turned portrait blurs freckles and lashes. Hair is untouched.

## Prepare the inputs

Use the repository Python environment with the compiler dependencies and SciPy
(`forge` extra). The sample files are `HairSample_Male.vrm` and
`Sendagaya_Shino.vrm` in `project/samples/raw/vroid/`. Check source usage
terms before distributing derived assets. Reuse an existing local RTMLib
environment with CPU ONNX Runtime, Pillow and NumPy. Supply a YOLOX-M
HumanArt detector (640 square) and an RTMW whole-body pose model (384 high
by 288 wide). Both model arguments are existing files. No downloads are needed.

Collect a single centered neutral portrait with both eyes visible. Include a
body sheet, three-quarter and side views, blink, open mouth and shout if available.
If views are missing, use the original local adapter and approved design to
generate them. Log model, adapter, seed, prompt, settings and usage rights in the
study. Check the direction of each generated view. The neutral and body images drive automatic fitting.
For oblique views, supply the measurements below or review them manually.

Example study input in `.work/portraits/input.yaml`

```yaml
id: example
base: female
portrait: neutral.png
views:
  body: front_three_quarter_side.png
  blink: blink.png
  mouth: mouth_open.png
  shout: shout.png
notes: Check the eyebrow beneath the fringe against the angled view.
```

Paths in the study are relative to this input. Optional `template` selects a
face template by stem. Optional `body_template` points to a body YAML file.
Use `face_shape` to lock artistic decisions. Use `face_art` for palette,
design or UV overrides. Manual values take precedence. Keep a separate
directory per revision to preserve rejected fits.

## Optional side-view measurements

On a level drawing, mark nose tip, centre of the lip seam, lowest chin point
and the height of the eye centre. Use the same pixel coordinates throughout
each view. Record the image in `views`. Set yaw positive for a nose pointing
right and negative for left, between 20 and 90 degrees in magnitude. Omit
obscured features. Either view can be supplied alone.

```yaml
depth_landmarks:
  quarter:
    yaw: 35
    eye_y: 105
    nose: [147, 137]
    lip: [139, 165]
    chin: [126, 207]
  profile:
    yaw: 90
    eye_y: 105
    nose: [161, 137]
    lip: [149, 165]
    chin: [126, 207]
```

The fitter projects the centreline nose and lip relative to the chin,
normalized by eye-to-chin height. It adjusts unlocked nose, lip and chin
projection after the frontal fit. Compare `depth.before` and `depth.after`
against each target in the report. This orthographic estimate assumes a
level head. A lower combined error can hide disagreement between drawings.
Check the actual side renders before accepting the change.

## Run a study

Set `POSE_PYTHON`, `DETECTOR`, `POSE` and `REDOT_BIN` to local paths.
Import the Redot project once in the editor to populate the class cache.
Use a graphical session or virtual display that supports your renderer.

```sh
.venv/bin/python scripts/face_study.py .work/portraits/input.yaml \
  --out .work/portraits/example --resume \
  --models "$DETECTOR" "$POSE" --pose-python "$POSE_PYTHON" \
  --redot "$REDOT_BIN" --renderer gl_compatibility
```

- Omit `--redot` for a CPU preview. Add `--compile` for a bundle without runtime
  capture. Use `--renderer forward_plus` for the desktop production pass.
- The command saves a recipe, `study.png`, `report.json` and, when requested,
  `bundle/`. Redot saves PNGs in the sibling `render/example/` directory.
  With the models supplied, `evaluation.json` and `index.html` compare detected
  landmarks on the actual render with the source. Open the HTML locally.
  It links to private source images. Do not publish the study folder.
- `--resume` compares input hashes and the generated recipe before reusing the
  fit. It can compile an interrupted preview. Rendering and evaluation rerun
  when requested. Put changes into the input file before resuming. An edited
  generated recipe can be overwritten. Use a new directory for a clean build.
- To work without RTMLib, provide `points` as 68 zero-based iBUG pairs in
  portrait pixels, or `ratios` with one or more of `eye_h_over_w`,
  `eye_w_over_face_w`, `eye_gap_over_eye_w`, `jaw_w_over_face_w` and
  `chin_w_over_face_w`. Explicit ratios override detections. Set a ratio to
  null to exclude it. Omit the model arguments for manual operation.

The fitter samples median cheek colours between landmarks 3 and 33 and
between 13 and 33. It averages them when they agree and estimates a warmer
shadow. If either patch is outside the frame or the RGB distance exceeds 45,
it falls back to the palette extractor. Check `cheek_sample` against the
approved portrait, particularly for blush, painted faces, shadows or covered
cheeks. Set both `skin_color` and `shadow_color` in `face_art` to lock a palette.

The fitter derives the visible iris colour from the most chromatic pixels
inside both eye polygons. It falls back to the palette extractor if they
disagree strongly or landmarks are missing. Inspect dark irises, heterochromia,
bangs, markings and nonstandard skin colours. Override doubtful samples.

Each base has a `face_calibration.yaml` with RTMW ratios for its unmodified
800 × 450 front capture. The fitter uses the relative change in projected
mesh spans to estimate visible ratios. A broad jaw with narrow eyes or a
strong positive eye tilt can seed a specific template. Otherwise the fitter
ranks the templates by mean squared relative error. It tries progressively
smaller changes to opening, width, spacing, jaw width and chin width. With both lower-face ratios present it also adjusts jaw fullness.
It keeps improvements within the recipe limits. This score is a proxy.
The independent render measurement can disagree. Record the observed gaps
and rerun with a manual override if the drawing reads differently.

## Refine the fit in Redot

Use a completed study and its original input file. Choose a fresh output
directory. The command checks the input and recipe hashes, preserves manual
shape choices including presets, and leaves artwork and body settings alone.

```sh
.venv/bin/python scripts/face_optimize.py .work/portraits/example \
  --config .work/portraits/input.yaml --out .work/portraits/refinement \
  --models "$DETECTOR" "$POSE" --pose-python "$POSE_PYTHON" \
  --redot "$REDOT_BIN" --renderer gl_compatibility --rounds 2
```

Round zero recompiles the starting recipe. Each additional round adjusts
unlocked controls using the signed relative errors from the best front view.
Jaw fullness moves when jaw and chin widths both need the same direction.
Each trial gets a full compile and four neutral captures. A candidate needs a lower
root mean square relative error across the requested front ratios. With
`depth_landmarks`, the optimizer also refits unlocked depth controls on
each proposal. It rejects regressions in either annotated view. Check
`depth_rms` for each round. These values are projected offsets in units of
eye-to-chin height. The front measurement uses the actual render. A rejection
halves the next step. Repeated shapes end the search.

Open the private `index.html` to compare the portrait and trials. Check
`optimization.json` for individual measurements and `best_round` for the
bundle to review. `best.yaml` copies its recipe. Detector jitter can outweigh
small gains, and a better overall score can hide a worse individual feature.
Keep visual approval pending until the profile, battle and expression checks
pass. Run the full capture on the chosen bundle, replacing N with its round.

```sh
"$REDOT_BIN" --path project --audio-driver Dummy --rendering-method gl_compatibility \
  --script res://tests/face_capture.gd -- "$PWD/.work/portraits/review" \
  "$PWD/.work/portraits/refinement/round_N/bundle"
```

## Review and troubleshoot

1. Check the source, base, geometry and painted variants before using hair
   or equipment to judge identity. The CPU preview uses unlit textures and
   alpha cutoffs. Check mouth ink, gradients and seams again in Redot.
2. Look at rest, half and full closure, winks, gaze in four directions,
   vowels, emotions, combat poses and return to rest. Review the jaw at
   three-quarter and profile, the ears at the hairline, and the neck at
   small, average and bulky body settings. Check the battle view.
3. Check small visible differences in individual features. The frame return
   statistic includes hair and background movement. A low error alone cannot
   approve identity. If targets hit a limit, record the residual before
   considering another template or a new head. Never stretch the entire
   face to correct one feature.
4. For a new template, copy a version 1 template, change its shape or art
   values and test it on both bases. Keep game names out of the shared
   library. To add a base, verify axis conventions, shared face streams,
   material roles, blink names, ear shells and eye joint binds first.
   Capture a neutral reference with the same renderer and pose model.
5. For a lineup of individual controls use
   `.venv/bin/python scripts/face_lineup.py --catalog`. It writes 11 pages per
   base in `.work/face_lineup/{male,female}/`. Use `--page 0` through
   `--page 10` to repeat one page or `--resume` to skip existing pages.
   Regenerate changed pages after modifying the code.
6. For an entire batch, put studies in sibling folders and run the following
   commands. Each study needs a completed render before the comparison.

```sh
"$REDOT_BIN" --path project --script res://tests/face_capture.gd -- \
  "$PWD/.work/portraits/render" "$PWD"/.work/portraits/*/bundle
.venv/bin/python scripts/face_compare.py .work/portraits \
  --models "$DETECTOR" "$POSE" --pose-python "$POSE_PYTHON"
```

For an A/B review, add `--baseline .work/previous` to the comparison command.
Use matching study names, camera settings and renderer. The tool measures both
front views against the current targets in one detector run. Check
`baseline_loss`, `loss` and `improved` in `evaluation.json`. Inspect the earlier
and current fronts in the gallery. Compare the cheek swatches in the same lighting.
A missing swatch means landmarks were unavailable or a patch was rejected.
The gallery records measured RGB values under `cheek_samples`. These values
include lighting and any markings. Shape error is independent of colour. Keep the earlier recipe if a revised
silhouette introduces a jaw step, or the ink obscures the eyes during a blink.
Review mouth asymmetry during speech and on return to neutral.

Supply matching RGBA artwork for optional markings, cosmetics or facial hair.
Use the existing local UV paint hook or any local texture tool against the
base atlas. Keep the generated files with the study. If a layer is the wrong
size, fix its UV registration before compiling again.

## Android check

Stage an isolated ARM64 debug project with two baseline and two fitted bundles.
The Android SDK, matching Redot templates and a debug signing configuration
must already be available. Use a fresh staging directory each time.

```sh
.venv/bin/python scripts/face_mobile.py .work/phone-review \
  .work/portraits/base_a/bundle .work/portraits/fit_a/bundle \
  .work/portraits/base_b/bundle .work/portraits/fit_b/bundle
"$REDOT_BIN" --headless --editor --path .work/phone-review --import
"$REDOT_BIN" --headless --path .work/phone-review --export-debug Android "$PWD/.work/review.apk"
```

Install the debug build on an authorized test device with ADB. Launch
`org.lumina.facereview/com.godot.game.GodotApp`. Wait for `LUMINA_FACE done`
in the Redot log. Copy `files/results` with `adb exec-out run-as org.lumina.facereview tar -cf - files/results`
to a local archive. Verify all frames and metrics before removing the temporary
app. The package contains private bundles. Keep it local.

The harness renders one actor, warms up for 20 frames, then measures 120
frames while turning the actor and blending attack and victory expressions.
It records median and p95 elapsed frame intervals, draw calls, static memory,
video memory and texture memory. It clears the bundle cache between actors.
These are short, display-paced measurements. A full battle has different
costs. The Mobile renderer keeps mesh outlines and baked ink. Only Forward+
uses the additional compute contour pass.


### Review texture budgets

Add `--albedo-cap 512` to the staging command for a battle-distance trial.
The packer downsizes oversized albedo textures inside the archive only,
preserving aspect ratio and alpha. It leaves masks, face shadow maps,
models and the source bundles unchanged. Available caps are 256, 512
and 1024 pixels. Omit the option for full resolution. Compare identical
rosters and choreography on the same phone. Check facial detail up close
separately before choosing a production texture budget.

### Eight-actor battle

Pass `--battle` and eight distinct bundles to `scripts/face_mobile.py` in
left-team order followed by right-team order. Export and install as above.
This mode runs the bundled 210-tick area attack twice. The first run saves
four screenshots. The second measures one tick per rendered frame, including
effects and camera changes. Retrieve `files/results/metrics.json` and all
four PNGs. Check actor count, visible formation, reactions and effect coverage.
A benchmark tick is fixed at 1/60 second of simulation. At lower display rates
the sequence plays slower than real time. These runs do not measure thermal
performance or a shipping game's full scene.

## Independent local recipe trial

Give the local model the input section of this guide and a list of approved
files for a held-out character. Ask for a single JSON object using the input
fields above. Require actual files, omit unsupported measurements, and keep
unknown details in notes. Validate paths against the allowed source directory
and check the schema before running the study. Save the exact proposed input
and record any edits separately. Keep model output as data. Run the compiler,
captures and visual review separately. A valid input alone establishes only
that the model can prepare a recipe.

## Hair review sequence

1. Establish a bald beard benchmark with `scalp_sections: []`. Keep the
   same face and camera for the painted baseline, full beard, independent
   model proposal and battle version. Use separate output directories.
2. Supply a local vision model with the portrait, neutral, three-quarter,
   profile and speech frames. Request only the fields of the top-level
   `facial_hair` mapping from the [geometry guide](FACE_SHAPING.md#facial-hair-geometry).
   Parse JSON as data and validate it before compiling. Preserve the input
   and model response. Keep the model's candidate separate from the original.
3. Look for gaps from the ear to the jaw, a visible seam in the underside,
   duplicated tips, lip overlap during vowels and collar clearance during
   shout and defeat. Compare silhouette and movement at both detail levels.
   A short moustache-only test should leave the cheeks bare.
4. Use separate female references for short and long scalp cuts. Review
   the fringe in profile before judging likeness from the front. The default
   sample can leave an overhanging fringe and a visible clip after recolouring.
   Flare and wave affect lower locks and cannot fix the fringe. Inspect
   side locks against the eyes, lips and collar during a turn. Keep donor
   geometry experimental until these checks pass.

### Reference hair colours

In the study input, set `hair_sample: [left, top, right, bottom]` to a
rectangle in original portrait pixels, with right and bottom exclusive.
Use a lock containing the main colour and a highlight, clear of skin, hats,
background and ink outlines. The tool records median and 97th-percentile
RGB channel values in the report and uses them for scalp colour and sheen.
Explicit `scalp_style.color` and `scalp_style.highlight` take precedence.
The resulting paint strokes are generated procedurally. The swatch only
supplies colours. For a donor clip with a dedicated material, inspect the
material list and set a narrowly scoped `hide_materials` expression in the
study. Never remove a shared material without checking all views.

### Comparing Android frame pacing

Add `--pacing` to the `--battle` staging command for an uncapped, 30 FPS,
30 FPS, uncapped comparison. Include `--combo` for the marker combo.
Each trial runs one warm-up and one measured pass of 210 ticks. Collect
`metrics_0.json` through `metrics_3.json` from the results directory.
Each report includes the cap in `max_fps` (zero means uncapped). Without
`--pacing` the existing single report is still named `metrics.json`.

This harness advances one simulation tick per rendered frame. It measures
frame intervals with a controlled workload. A 30 FPS cap in a real host
requires preserving the 60 Hz simulation clock independently. Check hit
timing and perceived speed before adopting a host policy.
