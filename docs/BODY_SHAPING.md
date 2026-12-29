# Measuring and shaping humanoid bodies

Use this offline step after selecting a VRM base and before committing to costume
geometry. It works on an upright, Y-up humanoid in a T-pose. Use the same base
for fitting and assembly. Keep the base unchanged and save settings in a character
recipe. The runtime consumes the usual compiled bundle.

## Start with a body template

The [sample library](../project/samples/library/body_templates/) has four builds
for each of two VRoid bases. Average uses neutral scale factors at a chosen
illustration height (male 1.78 m, female 1.65 m). These are art direction
references for this lineup, not population statistics. Petite tests shorter
stature (1.61 m and 1.49 m) with a slightly larger head relative to the body.
Thin and bulky keep the average height so the build is the variable. Bulky
emphasizes upper arms, thighs and shoulders with a smaller increase at the waist.

The male templates add a front-view V taper, strongest on the bulky build. Its
chest should be clearly wider than its waist with little widening at the hip.
Compare chest, waist and hip *skin widths* in the report, then inspect the
silhouette with the arms lowered. Shoulder joint span measures the pivots,
so it excludes the outer deltoids. These are art choices in the templates.
The compiler applies no sex-specific shaping.

With both VRoid samples fetched, run from the repository root:

```sh
python scripts/body_lineup.py --out .work/body_lineup
```

The script regenerates eight character recipes, JSON reports, triangle arrays and
`lineup.png` under the output directory. Copy a recipe before editing it.
The front views lower each arm 64 degrees from the T-pose and show only skin
and face geometry. Heights measure all geometry in the source rest pose,
including hair and footwear. Compare all figures at the same scale and check
the visible space around elbows, waist, knees and ankles.

A character selects one YAML file relative to its own manifest. Individual
proportion values override the template. For a manifest at the repository root:

```yaml
version: 1
id: fighter_study
base_body: project/samples/raw/vroid/Sendagaya_Shino.vrm
body_template: project/samples/library/body_templates/female_bulky.yaml
proportions:
  height_m: 1.72
  shoulder_scale: 1.12
```

The template itself contains only `version: 1` and a `proportions` mapping.
The name and directory are free choices. Templates select no mesh or rig.
Recheck the result when moving a template to another base. For a petite,
thin character, start with thin and override height and head scale.

## Reproduce the two-body study

Run from the repository root with the compiler environment activated and the
VRoid samples available. This recipe lives in `.work/anatomy/`. Paths in YAML
are relative to that directory.

```yaml
version: 1
id: study
base_body: ../../project/samples/raw/vroid/HairSample_Male.vrm
proportions:
  hip_scale: 1.06
  waist_scale: 0.92
  chest_scale: 1.08
  arm_length_scale: 1.08
  leg_length_scale: 1.05
```

Save as `.work/anatomy/study.yaml`. Repeat with `Sendagaya_Shino.vrm` in a separate
recipe and output directory. The study exaggerates several controls for visibility.
For fitting a new character, change one variable at a time.

```sh
lumina-compile measure-body project/samples/raw/vroid/HairSample_Male.vrm
lumina-compile measure-body .work/anatomy/study.yaml --sheet .work/anatomy/study.png > .work/anatomy/study.json
lumina-compile character .work/anatomy/study.yaml --out .work/anatomy/study
```

## Reading the report

Version 1 JSON contains `base` and, for recipes, `assembled`. All distances are in
metres in the source rest pose before host scaling. The sheet uses a common scale
for the two front projections, with each grounded on the same line. Check the
numbers for vertical drift.

- `geometry_height_m` and `floor_y_m` use the highest and lowest referenced mesh
  points. Hair, shoes and accessories can change them. They measure the whole silhouette.
- `joint_spans_m` measures straight-line distances between upper-arm pivots and
  between upper-leg pivots. `segments_m` measures each side separately from shoulder
  to elbow to wrist and from hip to knee to ankle.
- `landmark_lengths_m` reports the vertical distance between mean thigh and
  shoulder pivots, neck-to-head joint distance, and bilateral wrist-to-middle-distal
  and ankle-to-toes distances. These hand and foot measurements end at bone
  pivots. They exclude the fingertip and shoe tip. Missing landmarks yield
  `null` for their own measurements.
- `sections` intersects skin triangles with horizontal planes at 10%, 39% and 73%
  of the vertical interval from the mean thigh pivot to the mean upper-arm pivot.
  These are repeatable hip, waist and chest sampling levels. They are approximations
  for comparing meshes. Width and depth are bounding spans, not circumferences.
- Check `skin_materials` first. The existing material classifier and the recipe's
  `material_profiles` determine which surfaces count. Correct a mislabeled surface
  before acting on measurements. A plane with no skin intersection returns
  `skin: null`. Partial geometry, overlapping skin and arms crossing the torso
  can bias a non-null width.

## Choosing controls

| Recipe field | Effect |
|---|---|
| `hip_scale`, `waist_scale`, `chest_scale` | Adjust both width and depth around the torso centreline. Smoothly blend between levels. |
| `torso_taper_scale` | Adjust front width independently of depth. Above 1.0 broadens the rib cage and narrows the pelvis while preserving the sampled waist and shoulder pivots. Below 1.0 reverses the effect. |
| `arm_length_scale` | Stretch the horizontal shoulder-to-wrist region and carry hands outward. Requires near-horizontal arms. |
| `leg_length_scale` | Stretch vertically between the ankle and thigh levels, lifting the torso and preserving the floor. |
| `upper_arm_length_scale`, `lower_arm_length_scale` | Adjust shoulder to elbow and elbow to wrist independently along the T-pose arm axis. |
| `upper_leg_length_scale`, `lower_leg_length_scale` | Adjust the vertical hip-to-knee and knee-to-ankle spans independently. |
| `torso_length_scale` | Change the vertical thigh-to-shoulder span. Carry the outstretched arms with the shoulder line. |
| `neck_length_scale` | Adjust the vertical neck-to-head interval. Requires separate neck and head bones. |
| `crown_scale` | Height of the skull above the brows, 0.6 to 1.2. The face keeps its shape. VRoid skulls are tall; a realistic man needs about 0.7. Fit the hair afterwards. |
| `neck_thickness_scale` | Girth of the neck between the shoulders and the jaw, 0.7 to 1.6. |
| `hand_scale` | Resize hands and finger spacing around the wrists, blending into the forearms. |
| `foot_scale` | Resize feet around the ankles. Preserve the ground by carrying the ankles and body vertically. |
| `arm_thickness_scale`, `leg_thickness_scale` | Scale cross sections around each limb. Added volume favours upper arms and thighs and tapers at joints. Check tight sleeves, gloves and boots. |
| `upper_arm_thickness_scale`, `lower_arm_thickness_scale`, `upper_leg_thickness_scale`, `lower_leg_thickness_scale` | One half of a limb on its own, for a strong calf or a heavy upper arm. A half left out follows the whole-limb control. A loose sleeve moves out with the arm and keeps its clearance. |
| `shoulder_scale`, `head_scale` | Existing shoulder placement and head size controls. |
| `height_m` | Set an overall target height. This also rescales other distances, so remeasure after applying it. |

The torso, limb and surface factors default to 1.0. Lengths accept 0.8 through 1.2; hip, waist and chest
0.7 through 1.4; limb thickness, bust, seat and deltoid 0.7 through 1.6. These factors describe a spatial deformation. Measured
ratios may differ because the skeleton is angled and the mesh is sampled between
vertices. Clothing and other geometry in the same region deform with the body.
Inspect wide sleeves, rigid props, long hair and spring collisions individually.
Large changes may require a different base or a new fit.

## Length and reach

The compiler merges the body template and character overrides by field name.
A specific segment takes precedence over a whole-limb setting, including when
that segment comes from a template. The two values do not multiply. Leave
segment values out of a template to let the whole-limb controls drive both.
To reset an inherited segment explicitly, set that segment to the desired
factor. A value of 1.0 restores the base segment before overall height scaling.

For example, this recipe fragment makes the upper arm 8% longer and the
forearm 4% shorter. Its larger feet remain grounded.

```yaml
proportions:
  arm_length_scale: 1.08
  lower_arm_length_scale: 0.96
  upper_leg_length_scale: 0.98
  lower_leg_length_scale: 1.06
  torso_length_scale: 1.03
  neck_length_scale: 1.05
  hand_scale: 0.97
  foot_scale: 1.04
```

Use `height_m: null` to remove an inherited height target and see how much
stature the individual adjustments add. With a target, the full character
is scaled to compensate. Measurements report final distances in metres.
Angled bones can yield slightly different ratios from the axis-based controls.

Use the neutral T-pose for this step. Check sleeve and glove seams, grip
alignment, footwear, the jaw and the collar. Rebuild body-specific motion
after changing the length of any limb. Inspect planted feet and contact
positions in the battle view. The compiler does not resize the weapon or
automatically change its grip to compensate for a different palm size.

## Neck, shoulders and profile

These six controls shape the rest mesh independently of joint placement. They
work on both bases. A value of 1 preserves the incoming shape. Values either side
of it adjust a local region with a smooth falloff, so a 20% setting does not imply
a 20% change in total cross-section depth.

| Field | What to inspect |
|---|---|
| `neck_scale` | Neck thickness between the collar and jaw, from the front and side |
| `trapezius_scale` | Rise from the shoulder toward the neck, especially with a high collar |
| `deltoid_scale` | Shoulder cap volume where the sleeve meets the upper arm |
| `bust_scale` | Forward chest projection independently of back depth and rib cage width |
| `bust_volume_scale` | Bust size in every direction, so the round shape stays round. Use this for a fuller figure; `bust_scale` alone draws the form out into a cone |
| `seat_scale` | Rear pelvic projection independently of hip width and the front of the pelvis |

For example, to change the shoulder line without moving the weapon hand, keep
the base template and override only the relevant fields in the character YAML:

```yaml
proportions:
  neck_scale: 1.08
  trapezius_scale: 1.12
  deltoid_scale: 1.15
```

Use a side reference for bust and seat adjustments. If only the front drawing
is available, keep the template's depth settings and flag the missing view.
Check collars, armour, hanging hair and cloth that share the affected spatial
region. The deformation follows positions in the T-pose, so it can also affect
nearby accessories. There is no muscle simulation or automatic collider refit.

Run `python scripts/body_contours.py` after `python scripts/body_lineup.py`.
It reads the two generated bulky recipes and writes `contours.png` and six
measurement reports under `.work/body_lineup/`. All five factors vary together
for this range check. The front detail uses lowered arms and the side uses
the original T-pose. For an individual character, change one factor at a time
and compare `measure-body` results. Check waist depth, joint spans and the
opposite side of the torso for unwanted changes.

## Review loop

1. Verify baseline measurements and inspect the front silhouette. Check the original
   artwork for perspective and loose clothing before inferring body shape.
2. Compare the assembled dimensions against the intended change. Where skin is
   missing, record the gap and use another reference or base.
3. After changing the fit, run the [garment audit](ASSET_LIBRARY_GUIDE.md#5-fitted-garment-templates-experimental)
   on characters with fitted layers. Regenerate body-specific moves.
4. Inspect actual profile and three-quarter renders, expression extremes, a stride,
   a raised arm and a kick. A projection cannot reveal depth clipping or certify
   animation quality. Save the review record from the [character workflow](CHARACTER_WORKFLOW.md).

## Reading a build from drawings

`draw-body` fits these controls to a drawn hero without hand tuning (`lumina_compiler/hero_body.py`):

```sh
lumina-compile draw-body body.yaml --art hero_front.png --out work/body --config generators.yaml --lora hero.safetensors --trigger "hero words"
```

`body.yaml` names the base, hides its clothes and hair and gives `proportions: {height_m: ...}`. Copy `proportions.yaml` into the character.

1. `suit()` has the hero drawn in a plain fitted training suit, from the front and in profile. Clothes hide a build; do not
   measure through a coat.
2. `measure()` and `measure_side()` read joints and outline widths, all over the distance from shoulders to ankles, so size on
   the page does not matter.
3. `fit()` compiles the body, photographs it in the same views, measures it the same way and steps each control until they agree.
   About a minute a round; a broad fighter on the slim female base went from 22% off to 2% off in six rounds.

Lessons:

- Compile the body with **all** base clothes hidden (`hide_materials: "(?i)tops|bottoms|shoes|accessory|hair"`). VRoid bases have a
  whole body under them, only painted transparent. A shirt left on spoils the chest and seat readings and flares at the shoulder.
- Do not correct the target for limbs that "look thicker when drawn". An allowance learned from a slim hero made a strong one thin.
- A drawn figure stands a little turned, which widens the chest. The fit caps `chest_scale` for that reason and takes depth from the profile.
- Look at the result from three sides. The numbers can agree while a shape is wrong.
