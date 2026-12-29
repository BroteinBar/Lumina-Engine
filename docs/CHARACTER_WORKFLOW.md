# Building reusable characters

The goal is a character a player recognizes in a close-up, in motion and at battle
distance. Preserve the original artist's choices while making each useful part
available to future characters and games.

See [assemble an identity and outfit](CLOTHING_PATTERNS.md#assemble-an-identity-and-a-complete-outfit) for a reproducible fitting pass.

For a character with approved art, start with [from a drawing to a head](DRAWN_CHARACTERS.md). The slider and
hair-lock controls below are for characters without a drawing, or for small corrections.

## Where a change belongs

| If you need to change… | Put it here |
|---|---|
| One character's hair colour, fit, selected parts or artwork | That character's recipe and local source assets |
| A shape, material or fit rule several characters can share | A library part or template with documented defaults and provenance |
| How a new kind of part is fitted, weighted or verified | A general offline compiler or fitter operation with a small test |
| Something that must respond during playback, such as a moving chain | A reusable runtime behaviour, preferably through an existing extension point |
| Combat rules, hero IDs, roster data or game-specific locations | The host game or its external content library |

For example, a high collar changes the coat's silhouette. Start with a compatible
coat mesh or author that shape once. Keep the embroidery in the artwork. If the
collar clips the chin when the actor turns, inspect the fit and weights before
regenerating the drawing. A new coat style should require no runtime release.

Use a local tool when it can do the job. Prefer open weights for generation. Record
the model, adapter, seed, settings, source versions and usage terms with the work.
If an approach fails, capture the failing view and the attempts made before considering
a hosted service. Keep private source art local unless the owner authorizes sending it.

## What the tools support today

| Part | Working controls | Limits and design direction |
|---|---|---|
| Body | Select a VRM base. [Measure and shape it](BODY_SHAPING.md) with height, head, shoulders, torso, neck, limb segments, hands and feet. | Start in a T-pose. Check fit after changing proportions. Torso section scales affect width and depth together. Use `torso_taper_scale` for the front silhouette. Review [neck, shoulders and profile](BODY_SHAPING.md#neck-shoulders-and-profile) from two angles. |
| Face | Start with the [face comparison and review procedure](FACE_SHAPING.md). Preserve the base's topology, expression shapes and eyes. Use skin painting for colour and drawn details. | Head scale changes the whole head. Use [face templates and controls](FACE_SHAPING.md#recipe-controls) and the [portrait fitting runbook](FACE_WORKFLOW.md) for compatible VRoid bases. A new head needs compatible expressions and a clean neck join. |
| Hair | Extract or select a cut with its spring chains. The compiler fits it by face width, then applies recipe scale and offset. | Check hairline, scalp coverage, bangs, profile and movement. Use [facial hair geometry and scalp sections](FACE_SHAPING.md#facial-hair-geometry) to select groups on compatible heads. Mixing sections from different donors is still experimental work to come. |
| Clothing | Graft a compatible outfit or fit ordered layers from templates. Rigid pieces can follow one humanoid bone. | Fitting is experimental. The six starter templates supply rules. They require mesh inputs. [Shared fitting patterns](CLOTHING_PATTERNS.md) provide editable shells, split skirts with optional spring binding and a spring cape for the sample bodies. Check deep bends and layer clearance. |
| Accessories | Use attachment slots, bone bindings and offsets where supported. | Decide whether each piece is rigid, flexible or independently animated before fitting. |

The source of truth for character fields is [schemas.py](../compiler/lumina_compiler/schemas.py).
[part_swap.py](../compiler/lumina_compiler/part_swap.py) implements assembly. The
[scripts/basemesh](../scripts/basemesh/) directory holds the tools that fit a face or a
body to a drawing by its landmarks.

## Procedure for a person or local model

1. **Establish identity.** Pick approved face and full-body references. List the few
   features whose loss would make this person unrecognizable. Mark missing views
   explicitly. Use a character LoRA to fill gaps when available. Check generated
   angles against the approved drawing, especially asymmetry, proportions and costume.
2. **Choose the base.** Use the [body template lineup](BODY_SHAPING.md#start-with-a-body-template) to separate stature from build. Match the body silhouette and facial structure first.
   Compare the body without bulky clothing where possible. Preserve an unchanged
   baseline and record the exact recipe, source hashes and tool versions. Run
   `lumina-compile measure-body character.yaml --sheet body.png > body.json`
   before baking textures. Review the skin materials and missing sections.
   Check [length and reach](BODY_SHAPING.md#length-and-reach) before fitting gloves, boots or weapons.
3. **Fit the head and hair.** Compare neutral front, three-quarter and profile views.
   Check eye shape and spacing, jaw taper, hairline and silhouette. Check blink,
   open mouth and one strong expression. Distinguish an incorrect shape from a
   shadow or painted line by inspecting the mesh under neutral lighting.
4. **Dress in order.** Fit inner layers before outer ones. Use the same base VRM
   during fitting and assembly. Apply the [garment procedure](ASSET_LIBRARY_GUIDE.md#5-fitted-garment-templates-experimental).
   The current compiler grafts parts before applying proportions. Recheck the assembled
   result, since a good fit on the input base can change during this step.
5. **Check movement.** Run the garment audit if fitted meshes are present. Inspect
   a rest pose, stride, raised leg and overhead strike. Look for joints pulling the
   wrong piece, exposed body holes, stretching, clipping and broken spring chains.
   Compare the same camera, pose and lighting before and after one change.
6. **Review the compiled result.** Capture face close-ups and a battle-distance view.
   Record triangle counts and texture sizes. Verify mobile performance on a device
   before claiming a mobile budget. A low distortion score cannot establish likeness.
7. **Prove reuse.** Before calling a template general, try a second body shape.
   Record whether the experiment reused rules, geometry, textures or all three.
   Keep only reusable defaults in the library. Save the test character's decisions
   separately and present unresolved artistic choices for human review.

### Supported recipe example

This is a character YAML fragment. Resolve relative paths from the manifest's
directory. A recipe at the repository root can use the following sample inputs
once the VRM bases have been fetched. Preserve the material profiles from the
chosen base's `base.yaml` when preparing a production recipe.

```yaml
version: 1
id: fitting_study
base_body: project/samples/raw/vroid/HairSample_Male.vrm
proportions:
  height_m: 1.78
  shoulder_scale: 1.04
  head_scale: 0.98
hair:
  source: project/samples/library/hair/hairsample_male
  scale: 1.0
  offset: [0.0, 0.0, 0.0]
```

The schema accepts heights from 0.5 to 3.0 metres, head and shoulder scales from
0.7 to 1.3, and hair scale from 0.5 to 2.0. These are input bounds. Inspect the
result at the chosen values. See the [asset guide](ASSET_LIBRARY_GUIDE.md) for
registration, matching, painting and fitting commands.

### What to write down

Store working files under `.work/<study>/`. A short record like this is enough to
reproduce a decision. This example is a review note, separate from the compiler YAML.

```yaml
goal: Keep a stiff belt in place when the thigh lifts
inputs: [character.yaml, fit.yaml, sources.sha256]
changed: Bind garment_belt to hips
evidence: [before.json, after.json, before.png, after.png]
observed: Belt stayed still under both isolated thigh rotations
untested: [torso twist, abdomen clearance, battle camera]
next: Inspect the belt against the shirt during a crouch
```

## What a first fitting study taught

The initial study used two distinct VRoid bases and each character's own boot mesh
and artwork. The shared footwear rules reproduced each separately configured refit
byte for byte. This demonstrated reuse of the rules across two bodies. A shared
boot mesh across different body shapes still needs testing.

- Assigning each mirrored boot to its own side stopped the opposite leg pulling
  it across the stance. The comparison used isolated boot refits over existing
  trouser layers. The full outfit refit did not complete.
- A rigid hip binding eliminated up to 108.4 mm of belt motion in the compiled
  thigh probes. Check torso motion and intersections separately.
- Trouser legs still stretch and shoulders show distortion. Inspect the weights
  and geometry at the affected regions. Keep the pelvis transition flexible.
- For faces and hair, start with a reference and base comparison before investing
  in more generated meshes. Preserve the ability to blink, speak and turn the head.

For partial replacement of bangs and side locks, see [curve-authored scalp locks](FACE_SHAPING.md#curve-authored-scalp-locks).

### Deciding when to stop a fitting study

Pick one visible failure, a comparison pose and a pass condition before
changing a recipe. Use quick captures first. If the first correction leaves
the same defect, isolate its source (geometry, binding, paint or runtime)
before spending another full build. Record the winning recipe and residual
defects separately. Defer close-up polish that does not affect the current
battle test. Run the device benchmark when mesh, material or rig cost changes.

### Reviewing a fitted character with paired props

Keep a matching camera and pose from the last fitting. Check the hairline from
above and from the side, where a thin lock can float above the crown. A donor
rear section can still leave tufts at the temples. Inspect both shoulders,
glove openings and toes in stride and reach. Derive mirrored trim offsets from
the panel vertex count whenever the number of rings changes.

For unexpected color, compare the same crop with a solid garment material,
then inspect the source and compiled albedo. A clean solid pass alone does
not identify the cause. Keep the textured source available for a controlled
comparison. Short boot studies need separate leg coverage tests. The public
tailor still requires full shafts for covered legs.

For a mirrored weapon pair, compare reflected vertex positions in local
space, verify the tip socket against the actual curved tip, and inspect
both blades side by side as well as in each hand. A four-sided loft with a
half-step angular offset produces a rectangular cross section. Use vertices
on the axes for a diamond section so a luminous bevel can clear the core.
Check thin details with outlines disabled before raising emission. A secondary
guard on the mesh does not define an alternate runtime grip.

### Multi-layer costume, hat and studio capture checks

- **Head attachments and `head_scale`:** Rigid `head` attachments (hats,
  hoods, visors) do not automatically rescale with `proportions.head_scale`.
  When changing `head_scale`, match the attachment scale and vertical offset
  so the hair crown does not protrude through the hat band.
- **Outer belts over coats:** `tailor.py` builds `belt` before `coat`, so
  `coat` wraps outside `belt`. When a costume wears a belt outside a coat or
  tunic, place the outer belt panel on the coat's actual cinched waist ring
  and tuck any inner `shirt` layer inward at the waist so it does not poke
  through in profile or three-quarter views.
- **Contact shadows in studio captures:** `LuminaStage.spawn_actor()` places
  a floor contact shadow (`ContactShadow_<slot>`) at the formation slot. If a
  review script repositions `actor.global_position` after stepping the stage,
  recenter `ContactShadow_<slot>` under the actor so a stray shadow is not
  left off to the side.
- **Cloth contrast under cel shading:** Low-contrast albedo shading often
  flattens into a single cel band. Use stronger baked fold troughs, seam
  lines and ambient occlusion (or direct turnaround projection via
  `panel_paint.py`) when testing textured garments, and check thin emissive
  weapon tips with `inner_ink_strength: 0` if a dark crease dot appears.
