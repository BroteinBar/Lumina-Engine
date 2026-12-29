# Reusable clothing patterns

These offline fitting blocks test shape, seams, binding and layer order.
Use them before spending time on concept-art transfer. For existing mesh
and drawing inputs see [the asset library](ASSET_LIBRARY_GUIDE.md).

## Build a shared outfit

Start from [starter_outfit.yaml](../scripts/parts/starter_outfit.yaml).
From the repository root, with the local VRoid samples installed, run

```sh
mkdir -p .work/patterns
.venv/bin/python scripts/parts/tailor.py project/samples/raw/vroid/Sendagaya_Shino.vrm \
  scripts/parts/starter_outfit.yaml .work/patterns/outfit.glb
```

Generate once per unshaped source skeleton. For the male sample use
`HairSample_Male.vrm` and a different output path. Both samples share panel
order and UVs. Their bind positions differ. The tool assumes metres, a
humanoid T-pose, +X on the character's left after VRM normalization, and
the torso and limb proportions of these two reference bases.

Copy the matching base recipe, keeping its source path valid. Add a unique
character ID, version 1, an optional body template, and these fields next to
the outfit GLB. Check the donor's actual material names before hiding them.

```yaml
garments: [outfit.glb]
hide_materials: '(?i)tops|bottoms|shoes|accessory'
```

Lumina applies body shaping after garment grafting. Reuse the same GLB
across the four builds of each base. The starter uses solid sRGB colours.
Each layer accepts a quoted `color` string. Omit unwanted layers. The layer
names below are offline generators. New ones require no runtime changes.

| Key | Options | Binding and checks |
|---|---|---|
| trousers | ease 0.9–1.25, cuff 0.05–0.34 | Two half-rise panels share a crotch seam. Left and right legs have separate weights. Cuff measures the fraction of the shin above the ankle. Increasing ease adds volume above the boot. |
| shirt | ease 0.9–1.25 | Neck to hip shell. Check shoulders and waist after shaping. |
| sleeves | length 0.62–1 | Fraction along the upper arm and forearm, with 0.5 at the elbow. Separate shoulder openings can show during a reach. |
| belt | ease 0.9–1.25 | Rigid hips. Check shirt clearance in profile. |
| boots | colour only | Independent shin and ankle weights, flat sole. Inspect ankle flexion. |
| coat | ease 0.9–1.25 | Open front with flared hip-bound tails. Add sleeves separately. |
| plate | ease 0.9–1.25 | Chest-bound rigid shell. Shoulder guards are separate future pieces. |

Ease multiplies panel radii. There is no automatic correction for arbitrary
layer combinations. UV seams use coincident vertices. The surface is open at
garment boundaries. Fit and motion approval are separate from artwork approval.

## Probe the fit

```sh
.venv/bin/python scripts/parts/probe_patterns.py .work/patterns/actor.yaml \
  --sheet .work/patterns/poses.png > .work/patterns/poses.json
```

Use one generated outfit per probe with unique mesh names. The preview shows
garments alone at rest, during isolated lifts, in stride, in a crouch and
during a knee bend. The JSON adds 24 samples of an in-place gait. These are
joint rotations without foot locking, root motion or a collision solver.
`opposite_mm` assumes the tailor's left-first trouser layout. Compare only
the isolated lifts. Inspect any opposite-side drag and belt drift.
The strain measure counts triangle edges longer than or equal to 1 mm in
the rest mesh. Interior edges can be counted twice. Inspect bends where
length changes exceed 20%. This is a diagnostic threshold, not an automatic
acceptance rule. Check body visibility in compiled actor renders separately.

## Spring cape

```sh
.venv/bin/python scripts/parts/tailor_cape.py .work/patterns/cape --length .93 --width .58
```

The generated back attachment uses a chest-local yoke and four moving
segments. Length (0.2–1.6) and hem width (0.2–1.2) are metres.
Pass `--cape /absolute/path/to/cape/bundle` with `--views full_back,full_side`
to the existing Redot `res://tests/roster_plate.gd` capture. It checks equip,
chain discovery and a wind response over 20 ticks. Adjust attachment scale
and offsets for individual bodies. A single chain moves the whole width.
Hair, plate and leg collisions remain manual review items.

## What the first trial showed

Across eight bodies both isolated leg lifts left the opposite trouser half stationary, and the belt stayed fixed. Deep crouches showed the largest strain, up to 17.7% of the measured trouser edges: fix pelvis and knee weights before
adding artwork. The first cape went through the back plate; moving its yoke rearward helped. Check again during twists and with shorter hair.

## Painted panels, guards and face gear

The shirt and coat accept `collar` (0–0.25 torso heights), `opening` (0–0.85
radians per side) and `length` (0.55–1.5 hem multiplier). Sleeve `cuff`
scales the end radius from 0.85 to 1.4. Add `pauldrons: {}` and
`bracers: {}` for rigid upper-arm and forearm pairs. Both accept ease.
Check the reach pose for gaps between the shirt and the shoulder cap.

Use existing segmentation only after comparing the outfit with the intended
sheet. To transfer a drawing, run `scripts/parts/panel_paint.py spans.yaml
shirt.png` with the project Python and SciPy. A minimal spans file follows.

```yaml
source: front.png
base: '#334455'
panels:
  - angles: [90, 450]
    rows: [[0, 95, 109, 171], [0.5, 160, 99, 177], [1, 263, 88, 188]]
```

Rows specify UV height, source pixel Y, left X and right X. Trace inside
the outline. Use one panel per UV island in emission order. Use null for
an unpainted island. Angles specify which portion faces forward. Check UV
orientation and mirrored details. The back fades to the base colour.
Set `shirt: {texture: shirt.png}` in the pattern. Paths are relative to the
pattern YAML. Adding color multiplies the image by that tint.

For a detachable visor run `scripts/parts/tailor_mask.py mask.yaml OUT`.
Use an image path relative to the YAML, depth and curvature radius in metres
and rows of [head-local Y, left X, right X, image Y, left pixel X, right
pixel X]. Trace top to bottom. The rigid shell uses a painted eye slit,
without an emissive shader. Fit it to each head. Test using Redot script
`res://tests/clothing_capture.gd` with arguments `OUT BUNDLE... --head
OUT_MASK/bundle`. Only the last actor gets the mask. Check both yaw
directions, blink, open mouth and removal. The upper collar may intersect
the jaw and may pick up skin pixels from the reference.

Wider knee ring spacing and revised
hip and shin weights reduced the worst sampled walking result from 8.78%
to 6.25% and crouch from 17.66% to 13.29%. This supersedes the first
trial for those measurements. Inspect wrinkles and clipping separately.

### Standing collar and shoulder review

For shirts and coats with a standing collar, set `flare` from 0 to 1 to
widen the rim, open the front and lower the tips near the chin. For example,
`coat: {collar: 0.155, flare: 1, opening: 0.33, length: 1.32}`.
Zero preserves the straight collar. Inspect both jaw turns and the lining
at the far edge. A front texture can sample the background near the collar.
Keep source spans inside the garment. Shortened sleeve roots reduce the
peak above the shoulder when the arms hang down. Check the raised arm too.

Confirm the exposed eye closes
and the mouth opens. Reset secondary motion before selecting the expression
because the reset also clears facial weights. The mask stays rigid and its
eye colour is baked into the drawing. Review the inner collar edge, exposed
shoulder and wrist clearance before accepting these as finished costumes.

## Folds, trim and mask contours

Set `folds` between 0 and 1 on shirt, coat or sleeves. This adds rest-pose
geometry below the belt and around the elbow while preserving the UV layout.
It does not simulate fabric. For an open coat, set `trim: '#932f38'` in
the panel paint recipe to add narrow piping at the opening and hem. The
paint width is in pixels, so inspect it after changing texture resolution.
A mask recipe can include `relief`, one signed offset in metres for each
span, up to 0.015 in magnitude. Each offset raises or recesses the centre
of its row and fades to zero at both edges. Fit cheek and brow separately.

## Boot and cuff clearance

Run the following after compiling the pattern GLB and writing the character
recipe. The CLI composes the shaped character directly from that recipe.

```sh
.venv/bin/python scripts/parts/check_clearance.py .work/patterns/actor.yaml \
  --poses rest stride knee crouch 'left lift' 'right lift' \
  --out .work/patterns/clearance.json
```

The checker groups connected boot triangles using welded rest positions and
foot anchors. It tests crossings against the opposite boot and both trouser
legs. Counts are triangle pairs, not visible defects. A zero result can miss
coplanar contact, complete containment and clipping between pose samples.
Radial estimates use vertices weighted primarily to the corresponding leg.
They are rough horizontal sections, especially when the shin is tilted.
Check exposed skin in renders separately. The fitted boot now narrows on its
medial side. The lower trouser panel tapers under the boot opening.

## Battle check

Use `res://tests/clothing_battle.gd` with Redot and pass an output directory,
the path to `aoe_ultimate_4v4.yaml`, a head attachment directory (or a dash),
then eight bundle directories in formation order. The second left fighter
performs the attack and receives the attachment. Include the compiled
`2h_greatsword_cleave` and `idle_ready` clips under res://samples/compiled/motions.
Check the log for missing resources. The script advances 210 simulation
ticks and captures 12 frames. It is a visual motion check, not a benchmark.

## Fit to the body surface

Start from the updated starter outfit. Set `fit` per layer from 0 (original
bone-length sizing) to 1 (closest measured fit). Existing recipes without
this field keep their original dimensions. Boots use their own cuff and
medial clearance rules and do not take this control.

```yaml
trousers: {fit: 0.9, ease: 1.0}
shirt: {fit: 1, folds: 0.4}
sleeves: {fit: 1, length: 0.74, cuff: 1.02}
belt: {fit: 1}
coat: {fit: 1, opening: 0.33, length: 1.32, collar: 0.155, flare: 0.79}
```

Use about 0.7 for a relaxed tunic and 0.9–1 for fitted layers. Adjust
`ease` for volume and `fit` for how closely the panel follows the body.
At high fit values local body dimensions take precedence over nominal radii.
The fitter samples weighted skin within 26 mm of each ring, excluding
unrelated limbs. It estimates a convex outline in 48 directions and
intersects the panel rays with that outline plus garment allowance. Width
and depth can change independently. The waist checks the underlying rise,
shirt and belt in construction order regardless of YAML key order.
Sleeves and guards follow arm sections. The calf retains volume until the
boot opening. The compiler still applies the chosen body template after
grafting. Rebuild the outfit when changing source skeleton or layer stack.

This is a rest-pose fit. It cannot infer covered skin missing from the base,
recreate concavities, or guarantee clearance at elbows or in a twisted pose.
Regions with fewer than six nearby samples keep the nominal ring. Check
front, profile, three-quarter and reach views with clothing_capture.gd.
Use the same camera and body template for comparisons. Inspect the armhole,
back of the belt, coat over the hip and skin above the boot separately from
the garment-to-garment tests.

## Fitted bodice and flowing skirt

Use separate layers for the waist, sleeve and hem. This example targets
Sendagaya_Shino. Save it as a pattern YAML and run the build command above.

```yaml
shirt: {fit: 1, length: 0.66, color: "#ecd7be"}
belt: {fit: 1, ease: 1.08, color: "#af7e41"}
sleeves: {fit: 0.36, length: 0.98, cuff: 1.4, folds: 0.45, color: "#ecd7be"}
skirt: {fit: 1, length: 1.04, flare: 0.86, split: left, folds: 0.68, flow: 0.72, color: "#ecd7be"}
```

- Fit affects the top 16% of the skirt. Length spans 0.35–1.14 hip-to-foot
  distances, measured down from the raised waist. Flare and folds each
  range from 0 to 1. Try flare 0.38 and split both for a narrower column.
- Split accepts none, left, right or both, from the wearer's perspective.
  Both uses two equal UV islands, front then wraparound. Other cuts use one.
  For panel painting use approximately 57–123 and 123–417 degrees for both,
  or 57–417 for left. Avoid sampling background in a slit. Inspect the
  reverse side because a front panel cannot recover back embroidery.
- Flow defaults to 0 for ordinary hips and thigh weighting. It transfers
  a fraction (0–1) of moving weight to six existing VRoid skirt drivers
  named J_Sec_{L,R}_Skirt{Front,Side,Back}. The compiler resolves spring:
  names only against declared nonterminal chain joints. Missing drivers
  fail the build. Set flow to 0 on other rigs. The waist remains attached
  to the pelvis. Skinning and spring response cannot prevent leg penetration.
- Fitted sleeves anchor the inset cap to the chest. Keep the cuff independent
  from the shoulder. Pauldrons follow the upper arm and bracers start 29%
  along the forearm to leave space for elbow folds. Inspect both elbows
  and the armpits with each new pattern, especially with longer sleeves.

Run the probes against actor recipes referencing the regenerated garment.

```sh
.venv/bin/python scripts/parts/check_arm_fit.py path/to/actor.yaml --out .work/arms.json
.venv/bin/python scripts/parts/check_clearance.py path/to/actor.yaml --poses rest stride knee crouch 'left lift' 'right lift'
```

Report shirt/sleeve overlap separately from sleeve/guard crossings. An
overlapping armhole is intentional. These probes do not measure exposed skin,
coplanar surfaces or spring motion. Inspect reach and profile as well as
the moving silhouette. For Android use scripts/face_mobile.py with eight
distinct bundles, --battle and optionally --head ATTACHMENT_BUNDLE for
left_1. Compile the two motion clips in the sample choreography first.
The staging tool packages those clips and leaves the inputs unchanged.

## Turnarounds and movement review

- Keep skirt `follow` at its default 0 for the original binding. A value
  from 0 to 1 gives more of each side to the adjacent thigh, reducing
  spring influence and pelvis weight. Try `follow: 0.54` with `flow: 0.5`
  for a walking study. This improved stride in both local studies and
  increased crossings in high lifts. Never approve a dress from rest alone.
  Run `.venv/bin/python scripts/parts/check_skirt_fit.py path/to/actor.yaml --poses rest stride knee crouch 'left lift' 'right lift'`.
  Counts describe pairs of triangles, depend on tessellation and exclude
  simulated motion. Compare like topology and inspect runtime frames.
- Boots accept `shaft` (0.25–1) and `toe` (0.85–1.12), both defaulting to 1.
  A short boot such as `boots: {shaft: 0.31, toe: 0.9}` lowers the opening
  without changing sole height. Check the space above it against trousers.
  Sandals and high heels need separate patterns.
- Use `armor_paint.enamel('plate').save('plate.png')` from scripts/parts
  to generate trim for the curved chest pattern. The same function accepts
  pauldrons and bracers and optional metal and trim hex colours. Reference
  each generated PNG with the layer's texture key. The waist ridge is part
  of one rigid mesh. Highlights are painted into albedo.
- In a panel_paint YAML recipe, supply `back: back.png` next to `source`.
  Add `back_rows` alongside `rows` for any panel with rear artwork. Use
  coordinates in that image, ordered from the viewer's left to right.
  The sampler reverses the horizontal direction and blends the two views
  across each side. Avoid hair, hands and background inside either span.
  Panels without rear rows retain a plain lining. Run clothing_capture.gd
  for the rear and stride views as well as the existing pose set. Look for
  repeated motifs, skin exposure and inconsistent hem heights.

## Provisional S20 review budget

Use the same eight actors, 512-pixel albedo cap, debug export, clip set,
equipped mask, warm-up run and 210 measured frames for comparable results.
The current working target is a 30 FPS median and at least 24 FPS at the
95th percentile of frame times. The draw and allocation limits allow a
small margin above the original 125 calls and 557 MiB. These are study
targets for this scene, not engine limits. Keep all measured runs.

```sh
.venv/bin/python scripts/qa/frame_report.py baseline.json candidate.json \
  --max-median-ms 33.34 --max-p95-ms 41.67 --max-peak-draws 130 \
  --max-video-mib 576 --out report.json
```

Exit 1 indicates a budget violation. Inspect individual measurements.
Wall time includes scheduling and presentation. Reported video allocation
does not measure unique GPU memory. Repeat on the same device before
attributing a change to a particular garment.
The stride view reveals uncovered thigh skin even where boot-versus-trouser
tests pass. Review skin and garment intersections separately.

## Assemble an identity and a complete outfit

Run the assembler from the repository root with a new destination.

```sh
.venv/bin/python scripts/parts/assemble.py path/to/identity.yaml path/to/pattern.yaml .work/assembled
```

Use a base_body recipe with inline face and hair controls. The assembler
retains its identity, proportions and material profiles, replaces the
garments list, resolves pattern textures relative to the pattern file and
writes sample.glb, actor.yaml and bundle/. Use --draft for geometry probes.
The default additional hide expression targets VRoid clothes, shoes and
accessories. Use --hide '' to retain only the recipe's existing exclusions.
For other layouts specify an expression scoped to the materials being replaced.
Keep any nested file references absolute. Check any explicit hair or accessory
hide rules after assembly. A fitting study does not approve an outfit for that identity.

- Boots accept style plain, armored, heel or sandal. Armored raises the front
  of the greave. Heel recesses the arch without rotating the skeleton. Sandal
  omits the shaft and adds instep straps over the base foot. Inspect the
  underlying foot texture first, since painted socks remain visible.
- For opaque full-length trousers over closed full-height boots, opt in with
  `trousers: {fit: 1, cover_legs: true}`. The generated GLB marks leg
  coverage. Grafting filters triangles on shared body-skin primitives with
  mean thigh and shin weight at least 0.15. This changes the compiled
  indices only. Never use for open or removable garments. Inspect seams
  from behind and during a stride. This is visibility masking and does
  not establish geometric clearance.
- Skirt knee in [0,1] transfers a share of thigh motion to the shin below
  the knee and uses the dominant spring to stay within four influences.
  Default 0 preserves prior bindings. In the local motion study knee 0.88,
  follow 0.85 and flow 0.5 improved deep crouches but worsened stride and
  knee-only bends. Run the six-pose check before selecting a recipe.
  High lifts still require pose-dependent clearance. Keep the walking
  study and the crouch study separate.

## Motion-based skirt screening

Run `scripts/parts/check_skirt_motion.py actor.yaml CLIP.json [CLIP.json ...]`
with the local Python environment. It samples leg rotations at start,
strike, contact, recover and end. It substitutes fractional frame positions
for missing markers. Compare the same topology, clips and sampling points.
The test omits root movement, upper-body deformation, spring simulation and
intermediate frames. Zero sampled crossings cannot certify a whole move.

In one trial the wide dress used follow 0.14, knee 1 and flare 1.
The narrower trial used follow 0.5, knee 0.88 and flare 0.52. Against the
previous motion study, worst sampled kick crossings fell from 244 to 135
and 353 to 281. The heavy overhead cleave changed from 144 to 125 and
247 to 256 respectively. Keep the narrow variant experimental.

## Review with simulated springs

Use the contact review in [the motion guide](MOTION_SYSTEM.md#reproduce-a-contact-review)
with the dress wearer as caster. Pass the same compiled bundle and JSON to
`scripts/parts/check_skirt_capture.py BUNDLE CAPTURE.json`. The checker
uses captured global bone poses in skeleton space, including simulated
skirt joints, together with the compiled inverse bind matrices. It expects
one body and one skirt mesh. Counts describe crossing triangle pairs
by side at six sampled poses. They exclude facial morphs, shader offsets
and coplanar overlap. A zero count says nothing about intervening frames.

The local flight study found no sampled light-combo crossings on either
dress. At heavy contact tick 143, the wide dress had 257 crossing pairs
and the narrow one had 348. Give the heavy landing priority over more
rest-pose changes. Compare on identical meshes and frozen motion inputs.

The later jump study compares the same dresses with jump_pose 0.92.
At light tick 81 the wide and narrow dresses had 181 and 320 pairs.
A per-slot limit of 0.18 left two pairs on the narrow dress. At 0.10
both had zero across the six light samples. At heavy tick 126 the limit
reduced counts from 288 and 385 to 61 and 83. Heavy contact tick 143
still had 261 and 346. Treat 0.10 as a starting point for long garments,
not automatic collision handling. Test the base lunge and spring weights
before increasing tuck.

The local release study replayed the capped poses against three alternative
(follow, knee, flow) settings on each dress. Full follow with knee 1 and
flow 0.5 reduced heavy landing crossings to 232 and 297 but introduced
light landing crossings of 37 and 25. The other two variants also failed
the light baseline. Keep the existing recipes. Evaluate a pose-dependent
panel correction against both legs across the lunge and recovery before
changing default weights again.
