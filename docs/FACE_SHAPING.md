# Facial construction and review

Start with an expression-capable head. Use the drawing to specify the resting
shape, line work and expression poses separately. Keep the original mesh, UVs,
skin weights and expressions available as the baseline. The compiler supports 57 numeric controls and layered artwork on two VRoid bases. See the [local fitting runbook](FACE_WORKFLOW.md) for portrait analysis and engine verification.

## Recipe controls

Add this optional block alongside `proportions` in a character recipe. This
example narrows the eyes, raises the outside corners and lowers the inner brows.

```yaml
face_shape:
  lid_opening: -0.20
  outer_corner: 0.06
  inner_brow: -0.08
```

| Key | Inclusive range | Meaning |
|---|---|---|
| `lid_opening` | −0.32 to +0.12 | Negative moves the lid toward the authored blink by that fraction. Positive extrapolates away from it. |
| `outer_corner` | −0.10 to +0.10 | Vertical offset in eye widths, increasing toward the outer corner. Positive lifts the corner. |
| `inner_brow` | −0.14 to +0.14 | Vertical offset in eye widths at the inner end, fading toward the tail. Positive lifts the brow. |

All numeric shape controls default to zero. Positive sizes enlarge, positive
heights move upward, positive projections move forward and positive spacing
moves the pair apart. Sizes are fractional changes. Local offsets use the
original eye white width as a unit, with smooth falloff into adjacent surfaces.
The allowed magnitudes below are symmetric except for `lid_opening`.

| Range | Keys |
|---|---|
| −0.32 to +0.12 | `lid_opening` |
| −0.10 to +0.29 | `jaw_fullness` |
| ±0.14 | `inner_brow`, `eye_width`, `iris_scale`, `brow_length`, `mouth_width`, `ear_size` |
| ±0.10 | `outer_corner`, `brow_height`, `brow_arch`, `brow_spacing`, `jaw_width`, `chin_width`, `cheek_width` |
| ±0.08 | `inner_corner`, `upper_lid_curve`, `lower_lid_curve`, `eye_spacing`, `eye_height`, `brow_angle` |
| ±0.08 | `face_width`, `face_length`, `forehead_width`, `forehead_height`, `forehead_slope`, `temple_width` |
| ±0.08 | `cheek_height`, `cheek_projection`, `cheek_fullness`, `cheek_taper`, `jaw_height`, `jaw_angle`, `chin_length`, `chin_roundness`, `chin_projection`, `ear_height`, `ear_angle` |
| ±0.08 | `nose_length`, `nose_bridge`, `nose_projection`, `mouth_height`, `mouth_curve`, `mouth_corner`, `mouth_asymmetry`, `philtrum`, `lip_projection` |
| ±0.22 | `nose_width`, `pupil_scale`, `lip_upper`, `lip_lower` |
| ±0.40 | `brow_thickness`, `brow_taper`, `lash_length`, `lash_thickness`, `lash_extension`, `liner_weight` |

Positive lid curves lift the middle of the corresponding rim. Positive brow
angle raises its tail. Positive mouth curve lifts the middle, while mouth
corner raises the ends. Increasing the philtrum lowers the mouth, so avoid
cancelling it with mouth height. Positive jaw angle pushes the corner out. Positive `jaw_fullness` widens the sides between the corner and chin in eye widths. Use it for broad lower faces after checking the mouth and eye placement.
The fullness adjustment now blends farther up the cheek. Recheck existing
recipes that use it, especially in combination with high jaw width and angle.
A wider jaw can produce an outward step at the corner even as the landmark
score improves. Reduce jaw angle and cheek taper first if this happens.

Positive `mouth_asymmetry` raises the positive mesh X corner and lowers the
other. Reverse the sign to mirror the expression. For a restrained half smile
try these values on a neutral base and inspect them during speech.

```yaml
face_shape:
  mouth_corner: 0.035
  mouth_asymmetry: 0.02
  mouth_curve: -0.01
  brow_taper: 0.3
  liner_weight: 0.2
```

Positive `brow_taper` thickens the inner stroke and narrows the tail around
the existing arch. Negative values reverse the effect. This replaces the
previous opacity fade. Check the UV layout before using the control on a
new base. Both supported bases place the brow tips at the texture edges.

Positive forehead slope recedes, and positive ear angle moves the tip back.

Eye placement adjusts both joint pivots and inverse binds. The compiler shapes
rest and expression endpoints before body scaling, including normal deltas.
Blinking returns the eyelids to a sealed pose in the new socket. Full-face
emotions with separate mouth and brow targets blend toward those components
during automatic closure to avoid closing lids twice. The review harness uses
`LuminaFaceController.set_expression_mix(weights, blend_ticks)` to combine
speech and emotion. Character choices stay in the bundle.

### Templates and artwork

Use a path relative to the character YAML. The library contains `balanced`,
`soft`, `rounded`, `angular`, `sharp`, `mature`, `refined` and `strong_broad`.
Each template contains `version: 1` and optional `face_shape` and `face_art`
mappings. Within a layer the eye and brow presets apply first, then explicit
shape keys. Character settings apply after template settings. Zero resets an
inherited offset. Choose a neutral template when switching design families.

```yaml
face_template: face_templates/angular.yaml
face_shape:
  jaw_width: 0.04
  upper_lid_curve: -0.025
  iris_scale: -0.06
face_art:
  eye_template: sharp
  brow_template: heavy
  iris_color: "#B33A25"
  iris_ring: "#471E23"
  liner_color: "#221922"
  iris_gradient: 0.25
  pupil_shape: round
```

- Eye presets are `sharp`, `soft`, `rounded`, `narrow`, `mature`, `expressive`.
  Brow presets are `heavy`, `fine`, `arched`, `straight`.
- Quoted hex colours control `skin_color`, `shadow_color`, `iris_color`,
  `iris_ring`, `pupil_color`, `highlight_color`, `brow_color`, `lash_color`
  and `liner_color`. The matching VRoid body skin receives the same palette. UV overlays stay on the face. Check the neck seam in the final skin.
- `pupil_shape` supports round, oval or slit. `highlight_pattern` supports original, twin or none. Set `iris_gradient` in 0–1,
  `highlight_x` and `highlight_y` in ±0.12 of a texture half, `highlight_scale`
  in 0.5–1.5, `highlight_intensity` in 0–2 and `lash_density` in 0.5–2.
  The male sample has an empty lash atlas. Its liner carries lash settings.
- Optional paths to matching RGBA face UV artwork composite in this order
  from bottom to top — `blush`, `creases`, `nose`, `lips`, `under_eye`,
  `freckles`, `scars`, `facial_hair`, `makeup`, `markings`. The two sample
  face atlases are 1024 square. Generate or draw these layers locally against
  the base UVs. A portrait by itself cannot serve as a UV layer.

### Baked pigment and line work

Use these optional `face_art` fields for the shared sample UV layout. All
strengths run from 0 (off) to 1. The compiler bakes these before custom RGBA
layers. The body receives only the skin palette.

```yaml
face_art:
  freckle_density: 0.7
  freckle_seed: 34
  freckle_color: "#963818"
  nose_ink: 0.6
  nose_color: "#743C32"
  mouth_ink: 0.65
```

- The seed is an integer from 0 to 2147483647. Keep it fixed across outfits
  and poses. Density controls the number of specks on the nose and cheeks.
  For a particular mole or exact placement use the `freckles` RGBA layer.
- Nose ink adds a short lower contour. Mouth ink darkens the existing lip
  seam. Inspect an open vowel and a full smile before keeping either.
- `beard_opacity` and `beard_color` give a close-cropped painted beard and
  moustache. Inspect its join on both sides and around the lip. Use a custom
  `facial_hair` layer for another shape. A beard extending beyond the chin
  needs separate geometry.

Supported samples are HairSample_Male and Sendagaya_Shino. The implementation
assumes their Y-up, forward −Z orientation, indexed VRoid face materials,
shared position and morph streams and named blink targets. Missing required
roles or blinks produce an error. Check orientation before using another base.

Run `.venv/bin/python scripts/face_lineup.py` from the repository root to
generate `.work/face_lineup/male.png` and `female.png`. Each group shows
low, base and high across columns. Within a column read rest, half blink
then full blink. These unlit front projections sample source textures with
an alpha cutoff. Bright lash edges and colours can differ from engine shading.
Use the sheets for geometry review and check lighting and gaze in engine.

On both samples the low opening covers more iris, the raised corner gives
the upper lid a stronger slant and the low brow steepens the inner angle.
No iris was visible in the full blink rows. The regression tests compare
closed positions against the original full and unilateral blinks, excluding
the independently moved brow. They also check that the iris stays fixed.

## What the earlier heads teach us

- The separate Forge experiment in `compiler/lumina_compiler/forge/canonical_head.py`
  explores mapping artwork onto a head. Check the side view for stretched or
  misplaced lines whenever projecting a frontal drawing.
- In `scripts/basemesh/`, `face_fit.py` warps the front of an OBJ toward 68
  detected landmarks. Its anchors keep the brow line and cheek width fixed.
  `side_fit.py` handles profile work separately. An archived before/after render
  shows a wider mouth and narrower eyes, but also a pinched iris and an open
  mouth at rest. Check the actual contours after every fit.
- `male_from_female.py` shares the eye and brow design while changing the jaw,
  chin, skull and nose and enlarging the iris through UVs. Shared topology is
  useful. Keeping the same lids and eyebrows limits the identities it can express.
- Compiled VRM bodies follow a separate path. Their face meshes already
  contain skin, brows, lashes, liner, eye whites, irises, highlights and mouth
  surfaces. The two reviewed builds have 39 and 41 morph targets respectively,
  in different orders. Resolve semantic roles and expression names for each
  template. Never assume a particular primitive or morph index across bases.

## Measuring a drawn face

Numbers help to see which feature carries a likeness. Two drawn heroes who look nothing alike differed by .063 in how far
their eyes are open against their width, and by .11 in how wide the jaw is. The detector missed what the eye saw at once,
the length of the inked mouth: trace such a line by hand before you believe a measurement. Hair, lash tips and faint lips
all mislead it.

With zero-based 68-point landmarks, level the front view and use
distances 0–16 for face width, 4–12 for jaw, 6–10 for chin and 48–54 for
mouth. Average widths 36–39 and 42–45. For each eye take the vertical distance
between the mean upper and lower lid points (37,38 vs 40,41 and 43,44 vs
46,47). Divide mean opening by mean width. Mark obscured points unknown.
Record hand-traced values separately from detector results.

## Visual review by feature

Use the same controls on every compatible template. Let each template define
its neutral values, supported ranges, affected surfaces and anchor points.
Keep left and right linked by default. Test a single change at a time.

| Group | Independent choices | What should stay stable |
|---|---|---|
| Eye placement | Pair height, spacing, width | Head size and cheek outline |
| Lids | Opening, outer corner rise, upper arch, lower curvature | Iris diameter and gaze. Liner and lashes follow the rim. |
| Brows | Inner clearance, inclination, arch, thickness | Lid position. Thickness and taper can come from art. |
| Eye artwork | Iris diameter, pupil size, colour, highlights, liner weight, lash taper | Round iris under partial lid coverage. Keep highlights aligned during gaze. |
| Lower face | Cheek width, jaw corner width and height, chin width, chin length | Ear roots and neck seam. A flat chin can coexist with a tapered jaw. |
| Mouth | Width, vertical placement, resting curvature, line weight | Closed lip contact. Drive smiles, frowns and opening separately. |
| Profile | Forehead slope, bridge height, nose tip projection, chin projection | Approved front view. Require side evidence before tuning depth. |

## Local recipe procedure

1. Create a study under `.work/` with source IDs, base version, camera settings
   and separate notes for persistent features, expression changes and uncertain
   areas. Collect neutral front, three-quarter, profile, blink and open mouth.
   Generate missing views locally with the same character adapter and record
   seed and settings. Verify identity across views before using new angles.
2. Save matching baseline views with the hair hidden and restored. Lock camera,
   lighting and scale. Align on the eye midpoint and compare at equal cheek width.
   Record both corners, lid curves and brow clearance at the inner eye. Exclude
   decorative lash extensions when measuring the opening.
3. Begin with lids and brows. Compare low, default and high for each control on
   both bases. Then fit jaw, chin and mouth. Leave unsupported controls at base
   values and log them. Add painted accents after the silhouette reads clearly.
4. For a mesh edit, move all attached surfaces together. For a deformation F,
   rebuild each position delta d at vertex p as `F(p + d) - F(p)`. Check combined
   expressions separately. Preserve vertex correspondence, weights and UVs.
   Inspect normals, the neck join and the hairline from the side.
5. Compare rest, half blink, full blink, gaze left and right, smile, open vowel
   and shout. Reject exposed iris at full blink, floating lashes, stretched
   pupils, broken lip seals at rest or teeth clipping during speech. Return
   to neutral and check for drift. Repeat with hair and at battle distance.
6. Save the chosen settings, rejected variants and matched captures with the
   study. Record numeric differences separately from visual approval. Promote
   a control to the shared library only after it works across the tested bases.

## Facial hair geometry

Use a top-level `facial_hair` mapping in a study or character recipe. The
compiler builds tapered locks on the shaped VRoid face before body scaling.
The two sample heads use Y up and face negative Z. Check the bind pose before
using another head. Keep a character's chosen settings in its own recipe.

```yaml
scalp_sections: []
facial_hair:
  parts: [brows, sideburns, cheeks, chin, moustache]
  color: "#78726D"
  seed: 0
  detail: portrait
  length: 1.06
  width: 1.0
  volume: 1.05
  curl: -0.015
  taper: 1.0
```

Omitting `facial_hair` leaves the mesh unchanged. An empty mapping includes
the four beard sections. Brows are opt-in. List only `moustache` for a
standalone moustache or `brows` for thick raised eyebrows. Use a quoted
six-digit RGB colour. The compiler bakes a 512-square atlas with a distinct
stroke pattern per lock and a continuous band for the underlying volume.
Use an integer `seed` from 0 through 4294967295 for reproducible variation
in curvature, radius, length and brush strokes. Use the same seed in both
detail levels. Changing the selected groups can change the variation. The optional `face_art.facial_hair` field still takes a painted
RGBA layer. A light painted underlayer can fill thin gaps along the jaw.

| Control | Range | Effect |
|---|---|---|
| length | 0.4–1.6 | Scales the fall of cheek, sideburn and chin locks |
| width | 0.75–1.25 | Moves the locks toward or away from the centre |
| volume | 0.5–1.5 | Changes thickness and forward lift |
| curl | −0.2–0.2 | Positive values bend tips toward the neck |
| taper | 0.5–2 | Higher values thin the locks earlier |

All scales default to 1 and curl defaults to zero. Selecting chin,
cheeks and sideburns together activates the continuous jaw surface and its
underside. The compiler locates the closest triangles on the shaped skin or
brow and interpolates their expression deltas with barycentric weights.
Skinning uses the dominant attachment vertex. Free tips
follow the lower attachment region. There is no independent beard physics.
The full five-part set at `detail: portrait` adds 1,431 vertices and
2,232 triangles before compiler splits. For `detail: battle`, the compiler
reduces the sheet resolution and lock segments and removes the extra side
tufts, leaving 983 vertices and 1,488 triangles. These are separate builds.
There is no automatic runtime switch. Inspect the lip seam, open vowels, angry and surprised brows, and
the join below each ear. A long beard can enter a high collar. The profile
can expose separation between clumps. Check these in Redot as well as in
the unlit preview. Neither landmark loss nor texture colour checks measure
hair coverage.

### Scalp sections

Omit `scalp_sections` to preserve the source cut. An empty list removes all
hair-material primitives before beard generation. To clear bangs while
retaining the rest, try `scalp_sections: [sides, crown, back]`. Valid groups
are `fringe`, `sides`, `crown` and `back`. The compiler classifies whole
hair primitives by the lower end relative to eye position and span. It
preserves the existing weights and spring declarations. An empty group is
possible, especially when a single long lock runs from crown to back.
Inspect the composition report for available counts. This assumes a
compatible VRoid hair layout and hair material names. Check accessories
and the scalp for unwanted gaps. Mixing individual groups from different
donors remains future work.


### Scalp length, waves and colour

Test scalp hair on a separate short and long cut. Keep the beard benchmark
bald. A scalp recipe can start from the base or a compatible grafted cut.

```yaml
scalp_style:
  color: "#B2CBF0"
  length: 0.34
  flare: -0.12
  wave: 0
```

For longer waves try `length: 1.06`, `wave: 0.27` and `flare: 0.20`.
Length scales the part below the eye band from 0.32 to 1.3. Flare ranges
from −0.25 to 0.45 and wave amplitude from 0 to 0.4 in half eye-span units.
The colour replaces the material tint, preserving source texture detail.
No new fringe or accessory geometry is inferred. Accessories sharing a hair
material can inherit the tint. The deformation preserves original skin weights
and spring rest positions. Inspect shoulder clearance and motion after large
changes. Record separate front, oblique, profile and battle captures for each
cut. The section classifier relies on complete locks in separate primitives.

### Maturity and exposed scalp

Set `face_art.age_marks` between 0 and 1 to blend in forehead creases,
under-eye folds, shading around the eyes and nose, cheek lines and age
spots on the sample face UVs. Start at 0.5. Zero is the default. This is
a fixed layout with reproducible spots. Add individual asymmetry through
the existing `creases` and `markings` layers. Inspect the neutral, angry
and speaking face. These details follow the skin and do not deepen in
response to an expression.

When testing bald heads, explicitly set `scalp_sections: []`. The face
warp anchors the shared upper face and scalp boundary. The ink bake skips
open skin borders above eye level on a bald recipe. Inspect the turn from
front to profile under the same lighting to distinguish remaining shading
differences from a painted seam.

### Rounded bob

For a short cut with inward-turning ends, try this sample recipe.

```yaml
scalp_style:
  length: 0.36
  flare: -0.02
  tuck: 1.0
  color: "#B2CBF0"
```

The `tuck` range is 0 to 1. Zero preserves the original fall. Positive
values bring the lower locks toward a rounded contour and align their
ends below the jaw. The upper hair stays in place. Check for isolated
side strands crossing the chin. The review harness resets secondary
motion after each instantaneous change of viewing angle. Verify actual
turns separately with continuous playback.

### Painted locks and facial planes

The optional scalp highlight creates a 1024-square atlas with 64 variations
of directional strokes and broken specular bands. Locks beyond 64 reuse tiles.
This assumes the VRoid sample layout with long individual locks and UVs
running from roots to ends. Keep the scalp cap on its original texture.

```yaml
scalp_style:
  color: "#B8CAE7"
  highlight: "#F4F3F6"
  length: 0.36
  tuck: 1
  bangs: 0.24
  sweep: 0
  fringe_inset: 0.135
  tip_taper: 0.82
```

| Field | Range | Use |
|---|---|---|
| bangs | −0.25 to 0.48 | Lengthen the middle of the fringe with positive values |
| sweep | −0.95 to 0.95 | Move tips along the head's local X axis |
| fringe_inset | 0 to 0.24 | Bring tips closer to the forehead |
| tip_taper | 0 to 1 | Narrow terminal sections and stagger their ends |

The first three controls use half the eye span as their unit. All four
default to zero. Inspect the brow and eyelids at both extremes. Changes
retain the donor rig. A side sweep cannot change the location of the roots.
Use a separate donor or section if the natural part must move.

`face_art.plane_ink` from 0 to 1 adds angular shadow and highlight accents
around the sockets, nose and cheeks on the sample UV layout. Try 0.5 before
adding `age_marks`. These are painted accents that move with the face.
`facial_hair.texture_variation` from 0 to 1 alternates broader wedge shapes
and hooked points along the lower beard. Both controls default to zero.

### Curve-authored scalp locks

For a partial replacement on the Y-up, forward −Z VRoid samples, remove the
donor fringe and keep painted strands for skinning. Add this to a character recipe.

```yaml
scalp_sections: [crown, sides, back]
scalp_style: {color: '#465789', highlight: '#ccddee'}
hair_locks:
  - section: fringe
    motion: fixed
    points: [[0.16, 2.39, 0.68], [0.25, 1.97, -0.18], [0.3, 1.24, -0.53],
             [0.3, 0.56, -0.52], [0.25, 0.15, -0.4]]
    mirror: true
    radius: 0.24
    depth: 0.11
    twist: 12
    taper: 0.36
```

Use 1–64 curves of 3–16 XYZ points, root to tip. The eye-white bounding box
center is the origin. One unit is half its total width across both eyes.
Positive X appears on the viewer's left. Mirror reflects X and the rotation.
Section labels are fringe, crown, sides or back. The scalp filter acts on donor
geometry before these additions. Remove a generated section by omitting its curves.

Each curve uses five intervals per segment and eight faces around an open
ellipse. Radius (0.01–0.8) and depth (0.01–0.5) are half widths. Tilt sets
the facing angle around Y and twist adds rotation along the path (both ±180
degrees). Taper sets the fraction of the curve that narrows (0.1–1).
Keep roots buried and avoid sharp reversals. Check the profile for floating tips,
then inspect both eyes during blinks and the shoulders during turns.

The first retained painted hair mesh supplies its atlas and skin. The sweep
transports the cross section along bends, then rolls it by the requested twist.
Highlights vary slightly in height between neighboring tiles.

Choose motion per curve. Keep short bangs anchored for the first turn test.

- `inherit` (default) borrows the nearest donor tip's strand and blends
  weights by height. Separate locks may pick different chains.
- `fixed` binds all rings directly to the head. Use for bangs and crown layers.
- `spring` creates four head-local joints per copy on VRM 0. The first 38%
  of the curve stays anchored. Use on long sides and back layers. Set
  `stiffness` (0–10, default 2.5), `drag` (0–1, default 0.65),
  `hit_radius` (0–0.05 metres, default 0.006) and `collision` (default true)
  only on spring curves. Collision uses existing head collider groups if
  present. It adds no shoulder or strand-to-strand collision.

For example, add this second list entry under `hair_locks`.

```yaml
  - section: sides
    mirror: true
    motion: spring
    drag: 0.7
    points: [[0.48, 2.28, 0.55], [1, 1.64, -0.11], [1.29, 0.52, -0.14],
             [1.39, -0.66, 0.09], [1.22, -1.4, -0.05], [0.83, -1.58, 0.36]]
    radius: 0.20
    depth: 0.14
    twist: 20
```

Use `--quick --turn` with `project/tests/face_capture.gd` for four stills
and six turn samples. The actor rotates in both directions over 60 ticks
and settles for 30. Compare frames 0, 30, 60 and 90 for drift and check the
profile for gaps. The whole actor turns, so this does not test independent
neck rotation. Tight bends can fold. Retained donor geometry may protrude
through new locks. A fully bare head still needs a separate rigging path.
