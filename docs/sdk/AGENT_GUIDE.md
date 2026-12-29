# Lumina SDK field guide for authoring agents

Use this guide to turn a character sheet or scene brief into reproducible assets and a running presentation. Start with one actor and one action. Keep a working version while you change the next layer.

## Choose the workspace

- **Full checkout.** Read `AGENTS.md`, `docs/SYSTEM_OVERVIEW.md` and `docs/CHARACTER_WORKFLOW.md`. Use the Python compiler, library and QA tools here. Keep experiments under a fresh `.work/<study>/` and preserve original art, donor files and approved recipes.
- **Extracted SDK.** Look for `lumina_sdk/sdk_manifest.json` and `addons/lumina/stage/lumina_stage.tscn`. Use the runtime example below with compiled assets supplied by the host. The archive omits the compiler, samples and game data. Paths beginning with `docs/`, `scripts/` and `project/` refer to the matching source checkout.
- **Game project.** The host owns identities, rosters, combat outcomes, UI, inventory, rewards, sound selection and save data. Put these decisions in host data and adapters. Shared geometry, rig behavior and rendering belong in reusable libraries and Lumina.

Record the target screen, expected camera distance, required actions, platform, source permissions and what must stay recognizable. Check the asset library for compatible parts first. Prefer local tools and open weights. If a required source is missing, identify the missing file and continue with an approved stand-in for functional tests. Never report a stand-in as a likeness review.

## Build a working reference

The Bash blocks in this walkthrough share a shell. For an SDK-only runtime check, skip to “Stage and run the encounter” and use an already prepared study folder. Start at the checkout root with the compiler installed in `.venv`. Use a fresh working directory. This example expects local sample assets including Seed-san, the sword, KayKit quiver and compiled motions. Read `project/samples/raw/README.md` for sources and terms. The runtime license does not grant rights to redistribute sample art.

```bash
set -eu
export PATH="$PWD/.venv/bin:$PATH" PYTHONPATH=compiler:.
S=project/samples
W=.work/agent-demo
mkdir -p "$W"
python scripts/qa/authoring.py terms > "$W/terms.json"
python scripts/qa/authoring.py character "$S/characters/seed_san/character.yaml"
python scripts/qa/authoring.py skin "$S/characters/seed_san/skins/moonlight_crimson.yaml"
python scripts/qa/authoring.py weapon "$S/weapons/anime_sword_1h/weapon.yaml"
python scripts/qa/authoring.py choreography "$S/choreography/combo_3hit_1h.yaml"
lumina-compile character "$S/characters/seed_san/character.yaml" --out "$W/actors/seed_san"
lumina-compile weapon "$S/weapons/anime_sword_1h/weapon.yaml" --out "$W/weapons/anime_sword_1h"
python scripts/qa/preflight.py "$W/actors/seed_san" --motions-root "$S/compiled/motions" \
  --choreography "$S/choreography/combo_3hit_1h.yaml" --out "$W/preflight.json"
```

Read `terms.json` before creating a recipe. Use `python scripts/qa/authoring.py KIND FILE` directly. Supported kinds include character, skin, attachments, weapon, creature, style, move, fx, choreography, ambient and route. Inspect each JSON result and the process exit status. Schema validation alone cannot prove rig compatibility. Confirm `preflight.json` reports `ok: true` and examine references, warnings and clip dependencies.

### Adapt the character

Choose the smallest layer that solves the request. Change shared templates only when the behavior should carry over to other characters.

| Layer | Configuration and decision | Review in motion |
| --- | --- | --- |
| Body | Start from a compatible library base. Use `source` for a complete model or `base_body` for a composite. Set `proportions` in metres and scale multipliers. | Check front and profile silhouettes, shoulder width, torso taper, depth, limb reach and foot contact. |
| Outfit | With full-body art, start from `draw-outfit` (see `docs/DRAWN_CHARACTERS.md`). List the pieces from the skin outwards. Draw every overlapping piece separately. | Inspect `review.png` before painting, then `project/tests/wardrobe.gd` stills standing and moving. |
| Face | With a portrait, start from `face_portrait` (see `docs/FACE_WORKFLOW.md`) and adjust only what it leaves. Retain compatible expression targets. Use `face_shape` for geometry, `face_art` for supported eye, brow, color and UV details. | Inspect neutral, blink, asymmetric eye closure, expression and neck seams. Compare skin tone under fixed lighting. |
| Hair | When the art shows the hair, use `lumina-compile draw-hair` (see `docs/DRAWN_CHARACTERS.md`). Otherwise select a donor cut with its spring chains or use `scalp_sections` and `scalp_style` on compatible heads. Configure `facial_hair` independently. | Check scalp coverage, temples, profile, jaw wrap and motion after a sharp turn. |
| Clothing | Fit `garments` inside out on the matching source skeleton. Use `hide_materials` only after inspecting donor material names. Shaping follows grafting. | Test shoulders, deep bends, seated hips, raised legs, weapon swings and layer clearance across intended builds. |
| Skins | Declare skin paths in the character recipe, then use `material_overrides` for palettes or supported slot changes. Recompile changed data before runtime swaps. | Check each skin under the same pose, lighting and camera. |
| Gear | Use a bone attachment for rigid equipment, spring chains for secondary motion, skinned clothing for deforming layers and weapon sockets for grips and blade paths. | Check offsets at rest, two-handed contact, collisions, trails and removal. |

Optional composition example for a compatible local VRoid base. Save as `$W/fitting.yaml` so the relative paths resolve. A production recipe should inherit its base's matching material and skin choices.

```yaml
version: 1
id: fitting_study
base_body: ../../project/samples/raw/vroid/HairSample_Male.vrm
proportions: {height_m: 1.78, shoulder_scale: 1.04, head_scale: 0.98}
hair:
  source: ../../project/samples/library/hair/hairsample_male
  scale: 1.0
  offset: [0.0, 0.0, 0.0]
```

For a new local library, register the base with `lumina-compile register-base` and extract a donor cut with `lumina-compile extract-hair`. Inspect each command's `--help`. Use `lumina-compile match-parts --offline` with a front drawing, separate face reference and library to draft a recipe. Review the selections manually. Use `lumina-compile measure-body` with `--sheet` to compare the source and assembled body before painting. For new outfits start with `scripts/parts/starter_outfit.yaml` and the matching skeleton. Check the garment-specific probes in `docs/CLOTHING_PATTERNS.md`. An isolated flat drawing still needs geometry, binding and pose tests.

### Compile equipment

The hero example uses the sword's primary grip, blade base and tip sockets. The choreography selects the compiled weapon by ID. Keep the quiver's glTF, buffer and texture together when compiling.

```bash
lumina-compile attachment --source "$S/raw/attachments/kaykit_adventurers/quiver.gltf" \
  --id quiver --slot hips --bone hips --out "$W/gear/quiver"
```

For rigid items that must turn with the wrist, compile with `--slot left_hand` or `--slot right_hand`. The defaults are `leftHand` and `rightHand`. The existing `left_hand_shield` follows the lower arm. Adjust grip offsets in bone space. A rigid attachment has no independent weapon track or automatic trail. Keep the active weapon in the primary grip.

For permanent equipment, put its bundle reference and slot in the character's attachments list. For a loadout change call `equip_attachment` on the actor slot. Its second argument is a compiled folder. To remove it use the equipment slot, for example `stage.remove_attachment(&"left_0", &"hips")`. Keep a temporary shop item as a host-owned Node3D.

### Build enemies and bosses

A humanoid enemy can use the hero pipeline. For other forms choose a rig from support points and articulation. Inspect biped, quadruped, winged, serpentine, floating and multi-limbed cases in `docs/CREATURE_FORMS.md`. Confirm inferred roles on the actual mesh. A tail can change automatic classification. Set explicit hints when needed.

The following generates a local armored biped. The style and move paths assume the two-level working directory above.

```bash
python scripts/parts/generate_biped_golem.py --preset foundry \
  --out "$W/body.glb" --metrics-out "$W/metrics.json"
cat > "$W/creature.yaml" <<'YAML'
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
YAML
python scripts/qa/authoring.py creature "$W/creature.yaml"
lumina-compile creature "$W/creature.yaml" --out "$W/actors/foundry_test"
python scripts/qa/motion_inventory.py "$W/actors/foundry_test/moves" --out "$W/moves.json"
```

Check the assigned limbs and motion inventory. Keep generated moves under the actor they were generated for. Choose one of `rest_height` and `hip_height`. Account for formation scale once. The right boss slot in `boss_4v1` scales the model by 1.7. Test idle, strike, recoil, defeat, ground clearance and camera fit before adding detail. Boss phases, targeting and HP stay in the host.

## Author motion and effects

**Make motion with moves and styles, never with a script that writes clips.** A generated clip can be restyled, refitted to another body and shared with a variant. A hand-written one fits one character once. `preflight.py` fails a bundle whose `moves/` folder holds clips without a matching `generate-moves` stamp. If a move cannot express what you need, say which channel, phase or striker is missing and stop there. Record that as an engine request. A person can accept a deliberate hand-made clip by adding a `hand_authored` reason to it.

The same applies to characters. Build them from recipe fields and library parts. Do not patch or re-run the engine's tools with altered source for one character.

**A recipe field nobody reads is an error.** The checks and the compiler refuse unknown fields and suggest the closest one.

Generate one rig-specific move before expanding a move set. This exercise checks a style, a move and an independent effect preset. The duel below uses shared baked clips. It does not automatically play this new move or the example effect.

```bash
python scripts/qa/authoring.py style "$S/styles/light_quick.style.yaml"
python scripts/qa/authoring.py move "$S/moves/blade_horizontal_slash.move.yaml"
python scripts/qa/authoring.py fx "$S/fx/presets/arcane_orb.fx.yaml"
lumina-compile generate-moves --character "$W/actors/seed_san" \
  --profile "$S/styles/light_quick.style.yaml" --moves "$S/moves/blade_horizontal_slash.move.yaml" \
  --weapon "$W/weapons/anime_sword_1h" --out "$W/actors/seed_san/moves"
```

On a moves track select the same actor, move ID and style ID. Use a contact marker for the hit, sound and impact. Check actual weapon reach, follow-through, recovery and return to formation. For a multi-stage example inspect `project/samples/choreography/boss_relay.yaml`. Keep the attacker's generated moves beside its rig and provide every required weapon and actor.

## Stage and run the encounter

```bash
cp "$S/choreography/combo_3hit_1h.yaml" "$W/combo.yaml"
mkdir -p "$W/motions" "$W/stage"
cp "$S"/compiled/motions/*.lumina_motion.json "$W/motions/"
cp "$S"/stages/twilight_ruins/*.png "$S/stages/twilight_ruins/stage_theme.yaml" "$W/stage/"
```

The theme uses relative image paths. Arrange the backdrop, floor, foreground, camera and actor formation as a single composition. Use `project/samples/choreography/SCHEMA.md` for timeline fields. A clip plays baked motion. A move can resolve markers, hit reactions and effects against a specific rig and style. Use `docs/MOTION_SYSTEM.md` and `docs/CAMERA_VIEWPOINTS.md` for new motion and shot design.

Save the following as `guide_check.gd` in a clean Redot host with the SDK installed and imported. Pass the absolute compiled study directory as the first argument after `--`. For a shipped game, supply paths to the equivalent deployed content. The smoke test uses manual ticks for deterministic verification. During normal playback choose either automatic or manual stepping.

```gdscript
extends SceneTree

func _initialize() -> void:
    run.call_deferred()

func run() -> void:
    var base := OS.get_cmdline_user_args()[0]
    var stage: LuminaStage = load("res://addons/lumina/stage/lumina_stage.tscn").instantiate()
    stage.auto_step = false
    root.add_child(stage)
    await process_frame
    var hits := []
    stage.hit_frame.connect(func(_id, _src, _dst, _index, _pos): hits.append(stage.get_tick()))
    var ok := stage.set_formation_preset("duel_1v1")
    ok = ok and stage.set_stage_theme(base + "/stage/stage_theme.yaml")
    ok = ok and stage.spawn_actor(&"left_0", base + "/actors/seed_san") != null
    ok = ok and stage.spawn_actor(&"right_0", base + "/actors/foundry_test") != null
    ok = ok and stage.swap_skin(&"left_0", &"moonlight_crimson")
    ok = ok and stage.equip_attachment(&"left_0", base + "/gear/quiver")
    ok = ok and stage.play_choreography(base + "/combo.yaml", {
        "weapons_root": base + "/weapons", "motions_root": base + "/motions"})
    if ok:
        stage.step_tick(stage.get_duration_ticks())
    print("Guide hits ", hits)
    stage.queue_free()
    await process_frame
    LuminaBundleLoader.clear_cache()
    quit(0 if ok and hits == [36,54,70] else 1)
```

With `HOST` set to the host project folder and `redot` on PATH, run the check from the checkout root.

```bash
redot --headless --audio-driver Dummy --path "$HOST" --script res://guide_check.gd -- "$PWD/$W"
```

Expect `Guide hits [36, 54, 70]` and exit zero. This verifies setup and signal timing. For visual playback connect signals before play, let the stage advance at 60 simulation ticks/s, and inspect contact frames and recovery. If the weapon is missing, match the choreography weapon ID to its folder under `weapons_root`. For missing motion check the resolved clip ID, style and root before changing an animation.

### Map a game to the stage

- Place actors in physical slots. Resolve random, ally and enemy choices in the host. For simultaneous direct hits, omit `target` and set distinct `target_slots`. A parent interruption only drops pending dependent moves if `cancel_with_parent` is enabled. Keep independent replies scheduled.
- Pass `preserve_ko` when continuing turns. Use `revive_actor` for a confirmed revival and `replace_wave` between encounters. Wait for entrance ticks. Reapply external status snapshots on a historical seek.
- Send buffs and debuffs with `sync_statuses`. Register optional persistent scenes. Pass measured panel sizes and reserved UI rectangles to `layout_panels`. Let the game draw icons, counters and fallback details for omitted panels.
- Listen for `sfx_cue` and reconcile `active_audio_loops()` after seek or stop. The host resolves audio files. Use `hit_frame` for presentation timing and `action_completed` for progression.

### Build a reusable non-battle scene

Call `stop_choreography()` before advancing ambient time. Create a `LuminaAmbientDirector`, validate a configuration and assign it to `stage.ambient`. Use the same actor IDs in the schedule and stage. Validate these examples from the checkout.

```bash
python scripts/qa/authoring.py ambient "$S/ambient/room.json"
python scripts/qa/authoring.py route "$S/ambient/visit.json"
```

| Screen | Host supplies | Director controls |
| --- | --- | --- |
| Tavern | Barrel hip transforms, clear aisles, floor destinations | `place_at`, weighted gestures, cooldowns and `play_route` |
| Character detail | Chosen actor, camera and reserved detail pane | Standing pose and a solo `gesture` |
| Summoning | Confirmed result, reveal composition and skip input | Greeting and `interrupt` on skip |
| Shop | Counter, display anchor, item node and offer UI | `present_palm` gesture, `hold_prop` and `release_prop` |

Inspect `project/samples/ambient/room.gd` for the host implementation. Place actors before starting routes. Named places are exclusive. Respond to `route_blocked` if another actor claims a destination. Seated anchors specify hips. Standing and walking anchors specify the floor. Route cues can coordinate audio and props. Use a second hold_prop call for immediate rebinding or handoff for timed contact. Check the interaction from the player's camera.

### Present a character and time a line

From a configured ambient stage with a spawned humanoid, call the following in order. The host supplies the floor transform, actor ID, item and camera overrides. All durations use 60 ticks per second.

```gdscript
var actor := stage.get_actor(&"left_0")
var d := stage.ambient
if stage.present_actor(&"left_0", "reveal", Transform3D.IDENTITY, {"distance":4.5}):
    var cues := [{"tick":0,"mix":{"happy":0.6,"aa":0.8}},
                 {"tick":8,"mix":{"happy":0.6,"oh":0.5}},
                 {"tick":16,"mix":{"happy":0.6}}]
    if d.speak(actor,cues,30,"camera"):
        print("Start the host voice track on the next tick")
```

Use `inspect` for a slow orbit, `reveal` for a greeting with a 36-tick camera blend, and `offer` for a tighter shot with an open palm. The presets place the actor standing and replace the prior route. Call `stage.skip_presentation()` to interrupt the gesture and speech while keeping the focused shot. Call `stage.end_presentation()` to return to the stage camera. Handle audio cancellation, final results and item visibility in the host.

Speech cues require strictly increasing integer ticks in [0, duration) and nonempty maps of supported expression names to weights in [0, 1]. Check `actor.face.has_expression(name)` against the actual rig. A cue replaces the previous mix over two ticks. Gaze accepts `camera` or a configured partner ID. The previous named expression and gaze mode return after the line. Supply vowel timings from the host. Lumina does not transcribe audio or restore a prior multi-expression mix.

### Use arm IK and prepare a replacement

```gdscript
if d.hold_prop(cup,actor,"right",grip):
    d.drink(cup,90,Vector3(0,-0.10,0.16))
# From a later host cue after the drink and after positioning the giver
d.handoff(cup,receiver,"left",60,receiver_grip)
```

Use unarmed humanoids. The drink target locates the wrist in metres relative to the head in actor-facing axes. Tune the cup grip and wrist together. The receiver reaches for the giver's prop. A successful request reserves the receiving hand. At halfway, a wrist miss over 35 mm emits `transfer_failed(prop, receiver_id)` and the giver keeps the item. Otherwise the receiver takes it and settles into the requested grip. Check both hand angles and lip contact visually. The solver does not plan collision-free paths or animate individual fingers.

During a loading window call `stage.prewarm_actor(slot,bundle_dir,skin)`. Preparation is synchronous and holds one hidden actor per slot. Keep formation and style stable until activation. Call `stage.activate_prewarm(slot)` outside battle, then place the returned actor or start a presentation. Reapply gear and host state. A failed preparation leaves the current actor and any earlier prepared replacement intact. Cancel with `stage.discard_prewarm(slot)`. Release host props explicitly and clear shared caches only when all consumers are finished.

See `examples/ambient_host/ambient_check.gd` in the checkout. Run `PYTHONPATH=compiler:. .venv/bin/python -m pytest -q tests/test_sdk_host_integration.py::test_ambient_host` with Redot and the compiled sample character available. The test uses an extracted core SDK and records preparation and activation times separately.

### Author a timed menu sequence

Validate the sample with `python scripts/qa/authoring.py presentation project/samples/ambient/presentation.json` from the checkout. It contains 320 simulation ticks. Use `authoring.py terms` for the field catalog.

A recipe contains an `actor` slot and a nonempty `beats` array. Every beat selects a `mode` of `inspect`, `reveal` or `offer` and 1–36000 integer `ticks`. Optional `speech` uses the relative cues above. Optional `gaze` requires speech. A beat may specify one of `drink` or `handoff` by prop ID with at least four ticks. A handoff also needs a different `receiver` slot and targets its left hand. The host controls receiver placement and prop geometry.

```gdscript
stage.auto_step = false
var sequence := LuminaPresentation.new()
# Place both actors and bind the cup to the speaker before playback.
if sequence.start(stage, recipe, anchor, {"cup":cup}):
    print("Ready")
# In the host's fixed 60 Hz callback
if sequence.running() and not sequence.step():
    push_error("Presentation interrupted")
```

Keep the sequence alive between callbacks. Each step advances the stage once. Never double-step it. Runtime validation checks supported expressions and prop bindings. Listen for `transfer_failed` separately to detect an unreachable grip. A completed sequence retains its final shot. Call `stage.end_presentation()` to leave it. Call `sequence.cancel()` during playback before replacing the scene. Release or rebind props in the host. The sample probe moves the receiver at tick 240. Choose your own blocking and verify reach across body sizes.

### Navigate between battle and menus

Use `examples/navigation_host/navigation.gd` from the matching source checkout as a working host. Finish the battle action, stop choreography, clear stale statuses and unequip combat weapons before binding menu props. Configure the ambient director, place seats, then present the selected actor. End the presentation, release host props and detach the director before starting a new wave. The host supplies UI, sound playback and game outcomes. Verify the audio cue order independently from the displayed pose.

Allow a loading window for `replace_wave`. It constructs incoming actors synchronously even when the same bundle has been used before. For a single-slot change without a wave entrance, prepare the actor during a loading window, then activate it while choreography is stopped. Reapply loadout and presentation settings after replacing an actor. Track maximum frame intervals as well as the median. Brief pauses can disappear from a percentile summary.

## Refine art locally

1. Keep approved reference sheets and a baseline capture. Record source rights, model, adapters, seed, settings, camera, lighting and pose. Match silhouette and placement before painting details.
2. Classify the discrepancy. A static contour error suggests geometry or fit. Drift during motion suggests binding or secondary physics. A correct shape with a wrong color suggests palette, UVs, shader or lighting. Check each explanation against the same frames.
3. Change one control or part. Capture front, three-quarter, side and battle-distance comparisons. For faces add blink and emotion. For clothes add seated, stride and attack frames. For enemies include the largest motion and closest camera.
4. If the change misses the intended defect, revert the experiment or isolate a different layer. Preserve both observations. Request a human likeness and style review before promoting unapproved artwork.

Use `docs/ASSET_LIBRARY_GUIDE.md`, `docs/BODY_SHAPING.md`, `docs/FACE_SHAPING.md`, `docs/FACE_WORKFLOW.md` and `docs/CLOTHING_PATTERNS.md` for the specialist procedures.

## Export and hand off

Use fresh output directories. Export a self-contained compiled tree with all linked attachments. Keep raw art, study reports and generator inputs outside the export tree. For example, export the example's actor subtree alone to test platform copies. Supply weapons, gear, theme and choreography separately.

```bash
lumina-compile export-profile "$W/actors" --target mobile --out "$W/mobile-actors"
python -m scripts.sdk.package_sdk --out "$W/sdk" --variant core --strict-licenses --verify
```

The mobile and desktop targets cap oversized albedos at 1024 and 4096 pixels. Runtime profiles are independent. Try `stage.set_quality_profile("balanced")` after adding the stage to the tree. Confirm 2D UI size, frame timing and hit ticks on the actual target. Use the Effekseer variant only when needed. Preserve SDK notices and verify art licenses separately. Read `docs/sdk/HOST_INTEGRATION_GUIDE.md` for raw asset export filters and `docs/sdk/PACKAGING_AND_REPRO.md` for packaging.

Leave a short record in the study folder. Use explicit unknowns instead of assuming a pass.

```yaml
goal: ""
inputs_and_rights: []
changed_recipes: []
commands_and_outputs: []
numeric_checks: []
visual_observations: []
device_and_renderer: ""
remaining_defects: []
human_review_needed: []
next_test: ""
```

Review the diff for editor imports and private content. Keep project-specific data out of the reusable runtime. Report what was run, what was only inspected and which checks remain open.
