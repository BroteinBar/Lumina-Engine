# Creature and boss forms: shared language, rigs and compilation

Lumina compiles any skinned glTF/GLB body into a generic character bundle (`lumina-compile creature`)
without trusting bone names or tying the engine to any game's roster. This document defines the
shared vocabulary for non-humanoid monsters and bosses so artists, riggers and motion authors speak
the same language.

## 1. Body archetypes

`body_plan.py` infers a creature's structural **archetype** and default **locomotion** from its rest
pose (any field can be overridden in `hints.yaml`):

| Archetype | Structure | Default locomotion | Typical motion primitives |
|---|---|---|---|
| `biped` | 2 ground supports, optional arms/weapon/tail (brutes, constructs, golems, imps, skeletal casters) | `grounded` | `arc`, `line`, `draw`, `hand`, `limb`, `none` |
| `quadruped` | 4 ground supports, spine, neck/head, optional jaw/tail (wolves, hounds, beasts) | `grounded` | `head` (bite/charge/pounce), `limb` (claw), `tail`, `none` |
| `winged` | Paired wide lateral upper limbs (`role: wing`), 0 or 2+ ground supports, optional jaw/tail (wyverns, dragons, avians) | `flight` (0 legs) or `grounded` (2+ legs) | `wing` (`flap`, `curl`), `head` (swoop/bite), `tail` |
| `serpentine` | 0 legs, multi-segment spine/neck/tail chain, optional jaw/fins (eels, sea serpents, worms) | `slither` | `head` + `wave` undulation (`serpent_coil_strike`) |
| `floating` | 0 legs, compact core or torso with 0+ trailing chains or orbiting features (wisps, wraiths, spirits) | `hover` | `none` + `rise` / `wave` (`floating_pulse_cast`) |
| `multi_limbed` | 6+ ground supports (arachnids, beetles, centipede-like bosses) | `grounded` | `head`, `limb` (numbered pairs `leg_fl`, `leg_f2l`, ...), `none` |

## 2. Scale classes

Choose one recipe measurement. Both use metres before formation scaling.

- `rest_height` fits the active scene's skinned and rigid triangles in the upright rest pose.
  It includes hats, horns, wings and props. The runtime places the lowest point at
  `body_plan.hover_height` (default 0.6 for hover, otherwise zero). This is a fixed rest
  offset. Motion can change the clearance. Use this option to compare unlike skeletons.
- `hip_height` uses the pelvis to lowest leg effector span, or a skeleton reference span
  for legless bodies. The default remains 0.6. The CLI flag `--hip-height` overrides a
  recipe's sizing mode. Use this option to preserve body size across accessory changes.

`scale_class` is descriptive. Formation multipliers also scale clearance. The built-in
boss slot multiplies size by 1.7, so divide the desired staged height by 1.7 when setting
`rest_height` there. The following are art direction ranges for reference sizing.

| Scale class | Multiplier | Reference height | Usage |
|---|---:|---:|---|
| `small` | `0.6–0.8×` | `0.45–0.75 m` | Wisps, imps, hatchlings, swarm units |
| `standard` | `1.0×` | `0.85–1.05 m` | Humanoid-sized foes, hounds, wraiths |
| `heavy` | `1.1–1.5×` | `1.10–1.55 m` | Brutes, golems, armored sentinels, eels |
| `colossal` / `boss` | `1.5–2.0×` | `1.55–2.20 m` | Boss golems, wyverns, sea serpents, statue guardians |

## 3. Surface and material vocabulary

`creature_compiler.py` maps glTF PBR materials into Lumina cel profiles and preserves emissive cues:

- **Matte / organic / stone / scales** (`metallicFactor < 0.5`): compiled as `cloth` (matte cel
  gouache, clean colored ink). Override `outline_width` in `hints.yaml` for colossal stone/iron
  silhouettes (`0.45–0.65`) vs small wispy forms (`0.15–0.25`).
- **Metal / riveted armor / blades** (`metallicFactor >= 0.5`): compiled as `metal` (hard specular
  accent).
- **Eyes** (material name containing `eye`): compiled as `eye`.
- **Emissive cores, runes, bioluminescent stripes, glowing eyes**: any non-zero glTF
  `emissiveFactor` is preserved as `emissive_color` in `lumina_rig.json`. Keep glowing cores and
  eyes on a dedicated material slot so cel shading never muddies them.
- **Translucent smoke, flame, spirits**: set glTF `alphaMode: BLEND` and keep outer wisps separate
  from the opaque core mesh.

## 4. Declarative creature recipes (`creature.yaml`) and `hints.yaml`

Just as humanoid characters compile from a declarative `character.yaml` recipe, any monster or boss
can compile from a **`creature.yaml` recipe** (`lumina-compile creature my_creature.yaml --out <dir>`),
combining `base_rig`, `body_plan` overrides, per-material `profile`/`tint`/`emissive_color`/`outline_width`,
and optional `style` + `moves` generation in one reproducible file:

```yaml
version: 1
id: frost_caster_skeleton
base_rig: path/to/base_rig.glb     # resolved relative to this recipe file
rest_height: 1.55
scale_class: standard              # small | standard | heavy | colossal
body_plan:
  archetype: biped                 # biped | quadruped | winged | serpentine | floating | multi_limbed
  locomotion: grounded             # grounded | hover | flight | slither
  hover_height: 0.0                # metres above floor for hover/flight rest pose
  pelvis: hips                     # optional bone name override
  head: head                       # optional bone name override
  jaw: jaw                         # optional bone name override
  orbit_bones: []                  # secondary prop pivots spun by the `orbit` move channel
  roles:
    wing_l: arm                    # override inferred limb role (leg | arm | wing | tail)
    wing_r: arm
materials:
  body_mat:
    profile: cloth
    tint: [0.92, 0.94, 1.0, 1.0]
    outline_width: 0.4
  core_glow:
    emissive_color: [0.35, 0.85, 1.0]
style: path/to/heavy_deliberate.style.yaml
moves:
  - path/to/creature_idle.move.yaml
  - path/to/creature_react_hit.move.yaml
  - path/to/creature_death.move.yaml
```

For quick one-off GLB compiles without a full recipe, you can still pass `--hints hints.yaml`
directly to `lumina-compile creature <rig.glb> --out <dir> --hints hints.yaml`.

## 5. Starter moves for non-humanoid forms

All starter definitions live under `project/samples/moves/` and work across any style profile:

- **Quadruped / beast**: `creature_idle`, `creature_bite_lunge`, `creature_claw_swipe`,
  `creature_pounce`, `creature_charge`, `creature_roar`, `creature_tail_whip`,
  `creature_react_hit`, `creature_death`
- **Winged**: `winged_hover_idle`, `winged_swoop_strike`
- **Serpentine**: `serpent_coil_strike`
- **Floating / elemental**: `floating_orbit_idle`, `floating_pulse_cast`
- **Elemental & boss FX presets** (`project/samples/fx/presets/`): `fire_breath`, `frost_nova`,
  `shadow_pulse`, `stone_crush`, `arcane_orb` (all core-safe built-in layers, no Effekseer required)

## 6. Art and rigging checklist for new monsters

1. **Readable 3/4 silhouette**: keep wings, dorsal fins, horns, hammer arms and coiled tails clear
   of the face/core from a 3/4 side battle camera.
2. **Minimum rig per archetype**:
   - `floating` orb/wisp: 1–3 bones (`root` + optional orbiting prop bones or trailing tail).
   - `serpentine`: 5–9 spine/neck/tail bones + optional `jaw` child of `head`.
   - `winged`: pelvis + spine + neck/head + paired 3-bone wings (extended laterally in rest pose so
     auto-inference classifies them as `wing`).
   - `multi_limbed`: paired 3-bone legs along the thorax/pelvis; `body_plan.py` automatically
     numbers extra pairs (`leg_fl`, `leg_f2l`, ...) without collisions.
3. **Verify offline before staging**: compile with `lumina-compile creature`, generate moves with
   `lumina-compile generate-moves`, and validate outputs with `scripts/qa/motion_inventory.py`.

## 7. Choosing creature bases

Use original, locally generated rigged bases as the default sample source. Keep external
packs as optional interoperability tests. The proposed starter set includes a segmented
biped, a hovering core, a long articulated spine and a winged body. A construct and a
flesh biped can share a locomotion plan while using different mesh construction. An
encounter boss can reuse any of these bodies with a separate host recipe.

1. Pick the family by support points, articulation and motion. Specify the required
   joints, neutral axes, sockets, rest scale and a small test move set first.
2. Build a simple mesh and rig together. Test two different silhouettes per family.
   Share clips only after comparing bone names and rest geometry. Keep generated
   motions beside the bundle that generated them. Identical move IDs can collide
   when different skeletons write to one directory.
3. Use local concept sheets to fit proportions, modular meshes, UVs and materials.
   A generated part must follow the existing rig through its motion range.
4. Check idle, attack, reaction and defeat at the same camera distance as a humanoid.
   Then repeat in the intended formation. Compare contact, floor clearance, wingspan
   and headroom. A successful import or saved screenshot alone cannot establish fit.
5. Keep external trials local by default. Record the exact source, revision, checksum,
   bundled license and intended use for each. Review redistribution separately before
   adding a pack or assigning a license to original samples.

### Findings from the skeleton trial

The local KayKit skeleton trial exposed an ambiguity between T-pose arms and wings.
Inspect the preflight plan, set explicit pelvis and head hints if helper bones are
present, and override the detected limb roles as in section 4. Generic biped moves
now lower unposed, straight lateral two-bone arms. Regenerate clips after changing
roles. Wing channels and already bent rest poses retain their own behavior.

The generic branch of `scripts/qa/rig_links.py` checks the body plan against the GLB.
Also inspect the rendered materials. An emissive value in the compiled manifest alone
does not demonstrate that the runtime shader reproduces the source glow.

## Procedural biped constructs

Run from the repository root with the compiler environment active. Both presets produce
original rigid plates on the same 22 joints. Choose `stone` for chipped blocks, moss and
fists or `foundry` for layered armor, vents and a furnace. The output is a starting mesh
for silhouette and motion review. It has flat material regions and no painted UV atlas.

```bash
mkdir -p .work/construct
python scripts/parts/generate_biped_golem.py --preset foundry \
  --out .work/construct/body.glb --metrics-out .work/construct/metrics.json
```

Save the following as `.work/construct/body.yaml`.

```yaml
version: 1
id: foundry_test
base_rig: body.glb
rest_height: 2.55
body_plan: {archetype: biped, locomotion: grounded, arm_clavicles: true}
materials:
  energy_core: {profile: emissive, outline_width: 0.0}
style: ../../project/samples/styles/heavy_deliberate.style.yaml
moves:
  - ../../project/samples/moves/creature_idle.move.yaml
  - ../../project/samples/moves/creature_hammer.move.yaml
```

```bash
PYTHONPATH=compiler python -m lumina_compiler.cli creature .work/construct/body.yaml --out .work/construct/bundle
redot --path project --rendering-method gl_compatibility --script res://tests/construct_check.gd \
  -- "$PWD/.work/construct/bundle" "$PWD/.work/construct"
```

The render check needs a display, the compiled male sample and round shield. It tests
the heavy move in `boss_4v1`, records four frames and seeks back to contact at tick 48.
It checks joint projection, wrist proximity to the target, replay and attachment drift.
Check silhouette edges and shield overlap by eye. The approach uses the first move's reach plus
0.31 m for the equipped shield. Recheck it when changing the weapon or proportions.
The test cancels the slot's 1.7× scale because the recipe already specifies final height.

- Set shoulder and hip widths in metres. Leg, torso and arm ratios use base height.
  Change `--plate-bulk` for thickness and `--arm-splay-deg` for arm clearance.
  Recompile after each change and check limb inference, ground clearance and collisions.
- Use `arm_clavicles: true` only for arms with a leading clavicle followed by upper arm,
  forearm and wrist. The solver rotates the clavicle before solving the two arm bones.
  A named arm such as `striker: arm_fr` targets its effector. The optional `fist_height`
  parameter sets the aim height in leg lengths. Turn the attacker toward the target with
  pose `open: 0` before contact.
- Pass an exact skeleton joint through the attachment's `bone` override, for example
  `{"bone": "hand_r"}`. Semantic names take precedence. The five exported socket
  nodes are authoring references. Runtime equipment binds to their parent joints.
- The compiler derives cel colors from the linear mean of the base texture multiplied
  by its color factor and recipe tint. Use a dedicated `emissive` profile with the
  desired visible albedo for luminous parts. Bloom depends on the renderer and scene.
- For floating rigs, place orbit pivots at the core and offset the weighted vertices
  by the orbit radius. A pivot at the satellite center only spins the satellite.
  Set the floating archetype explicitly if a trailing chain resembles a serpent.

## Recipe handoff for local agents

Start with an existing rig, the source glTF and a new recipe under `.work/`.
The strict authoring check is optional. It leaves existing bundles untouched and
runs the real compiler in a temporary directory. Run these commands from the
repository root in the compiler environment.

```bash
python scripts/qa/creature_recipe.py --terms
python scripts/qa/creature_preflight.py .work/construct/body.glb
python scripts/qa/creature_recipe.py --recipe .work/construct/body.yaml
```

1. Read the JSON vocabulary before choosing keys. Paths resolve from the recipe
   directory. Use the preflight plan to identify joint names, materials and limb IDs.
2. Choose one height reference. Use `rest_height` to include armor in floor
   placement and camera framing. A formation scale multiplier applies afterward.
3. Preserve the inferred limb ID when overriding its role. For example a wing
   reassigned to an arm still uses `wing_l` as its striker ID. Check the returned
   `ik` list and `effector` against the intended elbow and wrist. `side` is +1
   for left and −1 for right in the aligned body frame, with +Y up and +Z forward.
4. Add the style and moves together. A successful check exits 0 and returns
   `ok`, resolved `body_plan`, generated `clips` and material names. A rejected
   recipe exits 1 with an error. Correct the recipe and rerun before producing
   a persistent bundle. The strict vocabulary uses the documented scale classes.
   The regular compiler still accepts custom labels.
5. Validate the compiled bundle with `scripts/qa/rig_links.py`. Record observed
   contact, clearance and framing separately from compiler results. Neither
   structural test approves appearance or guarantees collision-free movement.

For choreography fields see [camera framing](CAMERA_VIEWPOINTS.md) and
[attachment clearance](../project/samples/choreography/SCHEMA.md#attachment-clearance).

### Active creature turn regression

Run Redot against project with `--script res://tests/creature_turn_check.gd`
and pass the following arguments after `--` in order.

1. A heavy_deliberate biped bundle with creature_hammer, creature_idle and creature_react_hit.
2. A heavy_deliberate serpent bundle with serpent_coil_strike, creature_idle and creature_react_hit.
3. A light_quick floating bundle with floating_orbit_idle.
4. Optionally, an existing frame directory on a graphical display. Pass an empty string for headless playback.
5. Optionally, a humanoid bundle containing heavy_deliberate idle_unarmed, idle_stance and idle_two_handed clips.

The test uses an explicit return block to restore formation. It plays a
successful contact and a tick-30 counter for each attacker, seeks to the
same pose and checks that the waiting observer continues its loop. The
serpent fixture allows 0.40 m past the head joint for the snout. Adjust
that distance for different meshes in the choreography.

For an extended turn check append two arguments after the humanoid bundle.
The first contains winged_swoop_strike and winged_hover_idle. The second
contains creature_bite_lunge and creature_idle. Both need heavy_deliberate
clips and creature_react_hit. The local winged and eight-legged fixtures
made contact at ticks 38 and 50 respectively. Both counter cases cancelled
the pending attack at tick 30 and returned to the original root position.
Inspect captured silhouettes separately from the hit signals. These fixtures
exercise rig motion and timing with simplified geometry.
