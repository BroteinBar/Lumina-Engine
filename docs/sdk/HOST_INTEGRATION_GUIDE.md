# Lumina Runtime SDK — Minimal Host Integration Guide

See the [SDK field guide for authoring agents](AGENT_GUIDE.md) for a worked character, enemy, scene and art review workflow.

This guide explains how to embed the packaged **Lumina Runtime SDK** (`addons/lumina`, optionally with `addons/effekseer`) into a clean **Redot 26.2** or **Godot 4.5+** host game project.

Lumina is strictly game-decoupled: it owns **zero** HP, damage formulas, stats, turn order, inventory, or RPG UI. Host games drive `LuminaStage` purely through **Commands in** and **Signals out**.

---

## The shortest start

1. Make a new Redot project. Under Project Settings set *Physics Ticks per Second* to 60 (the default).
2. Copy `project/addons/lumina` and `project/addons/effekseer` from this repository into its `addons/`. Without the second, effects drawn in Effekseer are replaced by simpler ones.
3. Put a packed hero into `heroes/`: [one of the five](https://github.com/BroteinBar/Lumina-Engine/releases), or [your own](../BRING_YOUR_OWN_MODEL.md#pack-it).
4. On Linux with Effekseer, before you open the project for the first time: `mkdir -p .godot && echo res://addons/effekseer/effekseer.gdextension > .godot/extension_list.cfg`. It avoids a crash of Redot 26.2 during that first scan. Then `$REDOT --headless --path . --import`, once.
5. Give the main scene's node this script and press play:

```gdscript
extends Node

var stage: LuminaStage
var heroes: Array[LuminaHero] = []          # keep them as long as they are on the stage


func _ready() -> void:
	stage = (load("res://addons/lumina/stage/lumina_stage.tscn") as PackedScene).instantiate()
	add_child(stage)
	await get_tree().process_frame
	stage.hit_frame.connect(_on_hit)
	stage.action_completed.connect(func(_id, who): print(who, " is done: next turn"))
	for slot in ["left_0", "right_0"]:
		var hero := LuminaHero.open("res://heroes/ilka.zip")
		if hero == null or not hero.sound():
			push_error(LuminaHero.error)
			return
		hero.enter(stage, slot)
		heroes.append(hero)
	heroes[0].play(stage, heroes[0].skills()[0], {"target": "right_0"})


func _on_hit(_skill: StringName, from: StringName, to: StringName, index: int, _at: Vector3) -> void:
	print(from, " hits ", to, ", blow ", index)          # take the damage off here
```

The camera, the light and the stage come along. What follows is the detail: every setting, and the same without packed heroes.

---

## When you publish your game

- Say somewhere players can find it, in the credits or a licence file: *"Uses Lumina, under the Mozilla Public License 2.0. Source: https://github.com/BroteinBar/Lumina-Engine"*.
- Changed a file of `addons/lumina`? Then offer that changed file as well, for example in a public fork, and link to it instead.
- Your own scripts, art, story and heroes are yours, and nothing about them has to be open.
- `addons/effekseer` is MIT: keep its `LICENSE`.

## 1. Installing the SDK Archive

Copying the two folders, as above, is enough. If you want one archive to hand on, `python -m scripts.sdk.package_sdk` builds it ([how](PACKAGING_AND_REPRO.md)).

Extract the chosen archive directly into the root of your host project (next to `project.godot`):

- **Core variant (recommended default)**: `lumina-sdk-0.9.0-core.zip`
  - Pure typed GDScript + `.gdshader` / `.glsl`. Zero native binaries, zero third-party plugins.
  - Installs `addons/lumina/` and `lumina_sdk/` (manifest & license notices; `.gdignore` keeps Redot/Godot from importing metadata).
- **Opt-in Effekseer variant**: `lumina-sdk-0.9.0-effekseer.zip`
  - Adds `addons/effekseer/` (Effekseer for Godot 4 `1.70e.10`, MIT) for `type: effekseer` `.efkefc` VFX layers.
  - When Effekseer is absent (core variant), `LuminaEffekseerFx.available()` returns `false` and `LuminaStage` automatically renders each VFX entry's built-in `fallback` layer.

### Required & Recommended `project.godot` Settings

Lumina requires **zero autoloads** and **zero InputMap actions**.

| Setting | Status | Recommended Value | Notes |
|---|---|---|---|
| `config_version` | Mandatory | `5` (Redot 26.2 / Godot 4.5+) | Uses `class_name`, `CompositorEffect`, `GLTFDocument`. |
| `physics/common/physics_ticks_per_second` | Mandatory | `60` | Matches Lumina's deterministic 60 Hz choreography clock. |
| `rendering/renderer/rendering_method` | Recommended | `"forward_plus"` | Required for `LuminaContourCompositor` (`RenderingDevice`). Headless & Compatibility degrade cleanly to a no-op. |
| `rendering/anti_aliasing/quality/msaa_3d` | Recommended | `2` (4× MSAA) | Keeps colored ink outlines smooth; compositor runs at `POST_TRANSPARENT` under MSAA. |
| `rendering/anti_aliasing/quality/screen_space_aa` | Recommended | `1` (FXAA) | Smooths sub-pixel silhouette edges. |
| `editor_plugins/enabled` | Optional | `"res://addons/lumina/plugin.cfg"` | Optional; all runtime classes are global `class_name` scripts. Enable `"res://addons/effekseer/plugin.cfg"` if using the Effekseer editor/importers. |

For a fresh Linux native host on Redot 26.2, register the extension before
the first headless import. This avoids a teardown crash when the editor
hot-loads the extension during scanning. Preserve any existing registrations.

```bash
host=/path/to/host
mkdir -p "$host/.godot"
extension=res://addons/effekseer/effekseer.gdextension
grep -Fxq "$extension" "$host/.godot/extension_list.cfg" 2>/dev/null ||
    printf '%s\n' "$extension" >> "$host/.godot/extension_list.cfg"
```

The isolated SDK smoke runner does this automatically for the native
variant. The test host can supply an `effects/ToonHit.efkefc` fixture with
its dependencies and enable the editor plugin for import. The integration
test verifies native playback, twelve manual ticks, failure recovery,
three hits, seek and teardown. Headless playback does not verify pixels.

On a fresh host project, run a single import pass before running scripts so Redot/Godot imports `addons/lumina/rendering/shaders/lumina_contour.glsl` and populates `.godot/global_script_class_cache.cfg`:

```bash
$REDOT --headless --audio-driver Dummy --path /path/to/host --import --quit
```

---

## 2. Minimal Clean-Host Integration Example

Lumina loads compiled bundles (`.glb` + `lumina_rig.json` + textures), weapons, motion clips, and choreographies at runtime via `FileAccess` / `GLTFDocument` / `Image.load_from_file` — **no editor reimport of character assets and no `res://samples/` folder are required**.

Pass your own `weapons_root` and `motions_root` in `play_choreography(path, opts)` so the stage never looks for the dev repo's `res://samples/compiled/...` fallback defaults:

```gdscript
extends Node

const STAGE_SCENE := "res://addons/lumina/stage/lumina_stage.tscn"

var stage: LuminaStage


func _ready() -> void:
    stage = (load(STAGE_SCENE) as PackedScene).instantiate() as LuminaStage
    stage.auto_step = false  # Deterministic host-driven stepping (set true for 60 Hz physics auto-step)
    add_child(stage)
    await get_tree().process_frame

    # Connect public engine signals (zero combat math inside Lumina)
    stage.tick_advanced.connect(_on_tick_advanced)
    stage.hit_frame.connect(_on_hit_frame)
    stage.action_completed.connect(_on_action_completed)

    # Optional: configure formation preset ("duel_1v1", "diamond_4v4", "boss_4v1", or custom YAML/Dict)
    stage.set_formation_preset("duel_1v1")

    # Spawn compiled bundles from host-owned paths (res:// or absolute filesystem paths)
    stage.spawn_actor(&"left_0", "res://game_assets/characters/hero_a", &"default")
    stage.spawn_actor(&"right_0", "res://game_assets/characters/hero_b", &"default")
    stage.equip_weapon(&"left_0", "res://game_assets/weapons/sword_1h")

    # Play a choreography with explicit host-owned asset roots
    stage.play_choreography("res://game_assets/skills/slash.yaml", {
        "weapon_bundle_dir": "res://game_assets/weapons/sword_1h",
        "weapons_root": "res://game_assets/weapons",
        "motions_root": "res://game_assets/motions",
    })

    # Advance deterministic 60 Hz ticks under host control
    stage.step_tick(stage.get_duration_ticks() + 1)


func _on_tick_advanced(tick: int) -> void:
    pass


func _on_hit_frame(action_id: StringName, caster_slot: StringName, target_slot: StringName,
        hit_index: int, world_pos: Vector3) -> void:
    # Host applies its own RPG damage / status / KO rules here
    stage.trigger_target_reaction(target_slot, &"hit_heavy")


func _on_action_completed(action_id: StringName, caster_slot: StringName) -> void:
    # Host advances its turn queue here
    pass
```

### How much each hit deals, and an extra attack

Lumina never computes damage. `stage.get_hits()` says how a playing skill spreads it: `[{hit_index, tick, attack, share}, ...]`. On `hit_frame`, look up the `hit_index` and deal `share` of that `attack`'s damage.

A skill that sometimes strikes twice needs no second copy of its animation: give it **two endings**. Roll first, then play the ending that tells the result:

```gdscript
var twice := randf() < 0.30                                  # the host's rule, for instance "30% chance to repeat"
hero.play(stage, "cleave_double" if twice else "cleave_single")
# single: hits 1 and 2 with share 0.5 each. double: the same two, then hit 3 with attack 2 and share 1.0
```

For a complete 3-turn mock battle host built strictly on this contract, see `project/examples/minimal_turn_host/mock_battle_host.gd` in the main repository, and `tests/sdk_host/smoke_core.gd` for the isolated headless smoke driver.

---

## 3. Version & Compatibility Table

Note that the **runtime addon** and the **Python asset compiler** are versioned independently.

| Component / Format | Version | Notes |
|---|---|---|
| Runtime Addon (`addons/lumina/plugin.cfg`) | `0.9.0` | Pure typed GDScript + `.gdshader` / `.glsl`. |
| Python Asset Compiler (`pyproject.toml`) | `0.1.0` | Separate offline CLI (`lumina-compile`, Python >= 3.9). |
| Optional Effekseer Plugin (`addons/effekseer/plugin.cfg`) | `1.70e.10` | MIT; last EffekseerForGodot4 series compatible with Godot 4.4–4.5 / Redot 26.2. |
| SDK Manifest (`lumina_sdk/sdk_manifest.json`) | `schema_version: 1` | Per-file SHA-256, byte sizes, notices, runtime requirements. |
| Character / Creature Rig (`lumina_rig.json`) | `schema_version: 1` | Compiled by `lumina-compile character` / `creature`. |
| Weapon Bundle (`weapon_bundle.json`) | Format `1–2` | Format 2 supports skinned weapons, bone sockets, custom finger grips, and `parts`. |
| Modular Attachment (`attachment_bundle.json`) | `schema_version: 1` | Compiled by `lumina-compile attachment`. |
| Moves / Styles / Choreography YAML | Format `1` | Newer format versions are rejected cleanly by version name. |

### Engine & Platform Verification Matrix

| Target | Core Variant (`0.9.0`) | Effekseer Variant (`0.9.0` + `1.70e.10`) |
|---|---|---|
| **Redot `26.2.stable` (Linux x86_64, `--headless`)** | Verified (`--import` + smoke + caller scenario, `rc=0`) | Verified cold import and native scenario with registration before scanning. If the extension is first met in the middle of the scan, Redot 26.2 crashes on its way out: register it before (`scripts/first_import.py`). |
| **Linux x86_64 Forward+ GPU (Vulkan)** | Built for Forward+: every film and picture of the demonstration characters was made this way. | `bin/linux/libeffekseer.x86_64.so` is Lumina's patched deterministic build (`lumina-manual-update.patch`, glibc >= 2.34). |
| **Windows x86_64** | Pure GDScript (portable; **not tried yet**). | `bin/windows/libeffekseer.x86_64.dll` is **upstream 1.70e.10** (frame-clock playback until rebuilt from `third_party/effekseer_godot4/lumina-manual-update.patch` via `scripts/build_effekseer_windows.ps1` on Windows or `scripts/build_effekseer.sh --platform windows` with MinGW). |
| **Android arm64** | Pure GDScript. Eight fighters played on a Galaxy S20 ([numbers](../PERFORMANCE.md)). | `bin/android/libeffekseer.arm64.so` is **Lumina's patched 1.70e.10 build** (`lumina-manual-update.patch`, built with Android NDK 26.1 / API 24; plays on a Galaxy S20). |
| **Godot 4.5+** | Compatible target API (tests run on Redot `26.2.stable`). | Effekseer `1.70e.10` targets Godot 4.2–4.5 (1.80.x requires Godot 4.6). |

---

## 4. Extending Lumina Without Editing the Engine

All extension points live in the core documentation and work unchanged from an SDK host project:

- **[Interrupts](../INTERRUPTS.md)** — stopping a move half way, and what a fighting game still has to bring.
- **[System Overview](../SYSTEM_OVERVIEW.md)** — Full map of bodies, motion, weapons, effects, and review tooling.
- **[Extending Lumina](../EXTENDING.md)** — Detailed API guides for:
  - Skinned weapons & custom runtime part behaviors (`LuminaWeaponParts.register("role", MyPartScript)`).
  - Data-driven moves (`*.move.yaml`) and custom generator strikers/paths (`generate-moves --plugin <file>`).
  - Composable `*.fx.yaml` effect presets and custom host VFX layer types (`LuminaVfxTypes.register("my_fx", MyFxNode3D)`).
  - Authoring Effekseer `.efkefc` effects (Effekseer editor or `effekseer-vfx` recipes) with automatic `fallback` layers when Effekseer is not installed.
  - Non-humanoid skinned creatures (`lumina-compile creature`).
- **[Motion System](../MOTION_SYSTEM.md)** — Move phases, style profiles, and procedural generation rules.
- **[Character Workflow](../CHARACTER_WORKFLOW.md)** & **[Asset Library Guide](../ASSET_LIBRARY_GUIDE.md)** — Compiling reusable VRM characters, modular hair/outfits, and skins offline.

### Repeated battles in a separate project

Copy [the host example](../../examples/battle_host/) into a clean directory,
extract the core SDK there and add a battle.json like the following. Replace
the example paths with accessible absolute bundle directories and a choreography
file. The example uses trusted local configuration.

```json
{
  "actors": [
    {"slot":"left_0", "bundle":"/assets/hero", "skin":"default", "weapon":"/assets/sword"},
    {"slot":"right_0", "bundle":"/assets/opponent"}
  ],
  "motions_root":"/assets/motions",
  "choreography":"/assets/combo.yaml"
}
```

An optional formation string selects a stage preset. Import once with
`redot --headless --editor --import` then run
`redot --headless --script res://smoke_core.gd -- --report /tmp/battle.json`
from that directory. The example runs three load/play/remove cycles and
reports hit ticks and post-removal node counts. The integration test creates
the configuration and verifies all nine hits against local sample bundles.

For Windows staging use `scripts/build_effekseer_windows.ps1 -OutputDir C:\stage`
from an x64 developer shell. Use a fresh WorkDir for a clean build. The script
checks native command results, patch presence and x64 DLL headers. Windows
runtime loading and rendered effects still need verification.

Each actor entry may specify a positive `scale` multiplier (default 1) and
an optional `rig_kind` expectation (`humanoid` or `generic`). A creature
uses its compiled bundle in the same slot API. The report includes the
actual rig kind by slot. The isolated integration check uses a minimal
two-bone floating target to verify loading, hit delivery and teardown.
Use a rig-specific move for a creature that needs to animate its own limbs.

### Waiting between turns and returning from hits

Keep the stage ticking while the host decides whose turn comes next. With
`auto_step = false`, supply 60 simulation ticks per second. Leave the stage
unpaused. The host chooses the next action. Lumina poses the waiting roster
even when no choreography is loaded. To use a generated guard and opt into
recovery after the last action tick, add fields like these to a battle.json
actor entry.

```json
{
  "slot": "left_1",
  "bundle": "/assets/fighter",
  "style": "light_quick",
  "idle": {
    "phase_ticks": 17,
    "blend_in_ticks": 3,
    "recovery_ticks": 6,
    "after_action": true
  }
}
```

In a custom host, set the spawned actor's `style` and pass only the inner
dictionary to `stage.configure_idle(slot, settings)`. Check its boolean result.
Settings persist until reconfiguration or actor removal. Each call replaces
the settings. Unknown keys, non-boolean after_action and non-integral tick
counts outside the supported domain are rejected. Tick fields accept
integers from 0 through 3600.

| Control | Default | Behavior |
|---|---:|---|
| phase_ticks | 0 | Offsets the waiting loop. Vary this between actors to avoid synchronized breathing. |
| blend_in_ticks | 2 | Eases into a light or heavy recoil. Capped at half the hit duration. |
| recovery_ticks | 6 | Fades recoil back into the moving base pose and blends a cancelled strike into idle. Zero switches immediately. |
| after_action | false | Blends the final authored pose to idle after duration_ticks. Enable for a roster that stays on screen. |

Use a choreography return block for root travel. The after_action setting
controls bones. A hit interrupting a pursuit also eases the dash offset
back home. A second hit during recoil keeps the original recovery position.
KO holds while the current state machine runs. Starting or stopping a
choreography resets the state machines, so hosts must retain game-level KO
and turn state. For deterministic seek, put reactions in timeline hit events.
External calls to trigger_target_reaction are not recorded by the player.

Bundle motion files live in `moves/<move>__<style>.lumina_motion.json`.
The armed lookup starts with idle_stance. Unarmed actors skip it. Other
candidates are idle_unarmed and creature_idle. Light and heavy reactions
use react_hit_light and react_hit_heavy, with creature_react_hit as a fallback.
Provide clips matching the rig. Humanoids without clips use built-in poses.
The breathing layer fills missing torso channels in generated humanoid idles.
Generic rigs need authored clips for their own bone names.

Run `res://tests/multistage_check.gd` with `--frames <existing directory>`
after the script separator on a graphical display. Inspect waiting.png,
recoil.png and recovered.png. The same test verifies that an off-turn hit
at tick 18 leaves the acting fighter's combo at ticks 32, 57 and 91.

### Choosing a waiting pose and occasional gestures

The host can use the same settings outside combat. Keep advancing the stage
clock with no choreography loaded. The following actor settings play an
authored waiting loop and rotate through three short gestures.

```json
{
  "style": "light_quick",
  "idle": {
    "move": "idle_unarmed",
    "phase_ticks": 115,
    "gestures": ["look_left", "shift_weight", "look_right"],
    "after_action": true
  }
}
```

Omit `move` for automatic selection. If supplied, use an ASCII identifier
for a move compiled for the actor's rig and style. A missing file falls
back to automatic selection. Configure the style before sampling. Switching
weapons reselects the cached clip for the current grip.

| Actor | Automatic lookup, first available |
|---|---|
| Unarmed humanoid | idle_unarmed |
| One-handed weapon | idle_stance, idle_unarmed |
| Two-handed weapon | idle_two_handed, idle_stance, idle_unarmed |
| Floating creature | floating_orbit_idle, creature_idle |
| Winged creature | winged_hover_idle, creature_idle |
| Other generic rig | creature_idle |

Compile the [two-handed guard](../../project/samples/moves/idle_two_handed.move.yaml)
with the matching two-handed weapon and style. For example, run
`lumina-compile generate-moves --character <bundle> --profile <style.yaml> --weapon <weapon-bundle> --moves project/samples/moves/idle_two_handed.move.yaml --out <bundle>/moves`.
Include the generated JSON in the distributed bundle. A weapon change within
the same grip category needs an explicit move if it requires different hand
placement. Generic rigs use their own authored bone animation.

The optional `gestures` list accepts up to 32 entries. An empty list disables
gestures. A humanoid samples one entry every 240 ticks in list order with
a 72-tick ease-in, hold and release. Phase offsets affect both the underlying
loop and the gesture. A suppressed gesture leaves its time slot quiet.

| ID | Action |
|---|---|
| look_left, look_right | Turn the head up to 14 degrees in local space. |
| shift_weight | Lean the spine three degrees with planted feet. |
| adjust_grip | Rotate the primary wrist seven degrees while carrying a one-handed weapon. |

These are additive pose adjustments. Weight shifts do not move the pelvis or
feet. Grip adjustment does not animate individual fingers. Script full-body
actions on a timeline when the actor needs to change position or interact
with scenery.

### Ambient scenes and seated specials

Use [gathering.json](../../project/samples/ambient/gathering.json) as a starting
point. Spawn the humanoids first. An actor identifier must match its stage slot.
The host owns the furniture, anchors, room lighting and props. Pass positions
relative to the actor's parent. For a seat, measure the hip joint above the
cushion or other support. For standing and walking, use floor positions.

```gdscript
var director := LuminaAmbientDirector.new()
var config = JSON.parse_string(FileAccess.get_file_as_string("res://samples/ambient/gathering.json"))
if not config is Dictionary or not director.configure(config):
    push_error("Invalid ambient scene")
    return
stage.ambient = director
director.set_activity("left_0", "sit", Transform3D(Basis(Vector3.UP, .58), Vector3(-.68, .64, 0)))
director.set_activity("right_0", "sit", Transform3D(Basis(Vector3.UP, -.58), Vector3(.68, .64, 0)))
```

Keep the simulation ticking at 60 Hz. This director runs only when the stage
has no active choreography. Call stop_choreography after a battle to resume
the scene. Its clock pauses during playback. Only actors placed with
set_activity participate. The first placement snaps to its anchor.
Reconfiguring resets the schedule and placements. Reapply placements after
configuration or replacing an actor. Set stage.ambient to null to detach.

To leave a seat, call set_activity with stand, a clear standing anchor and a
duration such as 42 ticks. Once that completes, call it with walk, the end
transform and a positive travel time. The actor ends standing. Orient the
destination along the walk direction. The host supplies an unobstructed path.
The procedural stride does not solve foot contacts, obstacles or stairs.
Check different builds against the seat height. Hand motions need separately
mounted props or effects. The director does not attach them automatically.

Specials last 270 ticks including ease-in and release. The director emits
special_started(actor_id, action, tick) at onset. Use this signal to time
scene-specific effects. Each actor gets its own breathing phase. The seeded
scheduler selects one eligible actor per start, avoids consecutive selections
when another is ready, limits overlap and draws a fresh rest after each
selection. When blocked it retries in 60 ticks. A posture change cancels the
current special. The ordinary configure_idle gesture loop applies to actors
outside the director. Ambient scene choices belong in the director config.

Run the graphical smoke test with an existing output directory.

```sh
redot --path project --script res://tests/ambient_scene_check.gd -- /tmp/room --sequence
ffmpeg -framerate 15 -start_number 1 -i /tmp/room/frame_%04d.png -c:v libx264 -pix_fmt yuv420p /tmp/room/preview.mp4
```

The test uses the two compiled VRoid sample bundles. Omit --sequence for
key frames only. Omit the output directory for a headless placement check.

## Platform assets and graphics settings

Compile once and export a separate copy of the entire compiled tree, including dependencies.
Use fresh output directories outside the input root. The CLI leaves the source unchanged.

```sh
lumina-compile export-profile compiled --target mobile --out builds/mobile
lumina-compile export-profile compiled --target desktop --out builds/desktop
```

Mobile caps the longest albedo edge at 1024 pixels and desktop at 4096.
Override with `--albedo-cap 512` for a smaller build. Only oversized
`*_albedo.png`, `*_albedo.jpg` and `*_albedo.jpeg` are resampled. Meshes,
animation, masks and other data stay intact. Redot regenerates import metadata.
Include all linked attachments under the source root. The command does not follow
symlinks or collect dependencies from outside the tree. Renderer choice and
platform texture compression remain host export settings.

Call `stage.set_quality_profile("balanced")` after adding the stage to the tree.
It returns false on an unknown profile or a detached stage. No preset applies
automatically. Choose platform and quality independently.

| Runtime profile | 3D scale per axis | 3D MSAA | Impact streak fraction | Ink line | Hair and cloth |
| --- | ---: | ---: | ---: | --- | --- |
| performance | 0.70 | off | 0.50 | high | high |
| balanced | 0.85 | 2× | 0.75 | high | high |
| quality | 1.00 | 4× | 1.00 | high | high |
| phone_medium | 0.85 | 2× | 0.75 | medium | medium |
| phone_low | 0.70 | off | 0.50 | low | low |

Override scale with `stage.set_render_scale(0.8)` (0.5–1.0) or decorative hit
streak density with `stage.set_effect_density(0.6)` (0–1). Invalid values
return false without changing settings. Reapplying a profile resets both,
and the two settings below.

`stage.set_outline_detail(name)` and `stage.set_spring_detail(name)` take
`high`, `medium` or `low`, at any moment, for the fighters on stage and those
that come later. `stage.set_quality_profile` does not know these three names.

| | Ink line | Hair, coats, capes |
| --- | --- | --- |
| high | as made | every joint on every tick |
| medium | the same line, drawn after everything solid and without a `discard`; none on pieces under 0.10 hip heights (the diagonal of the piece at rest) | worked out every second tick, two ticks in one go, shown one tick behind; chains that carry nothing are left out |
| low | one colour per material, only on pieces from 0.30 hip heights up, none on glowing parts | as medium, but only pieces whose longest strand is 0.15 hip heights or more, and in them the strands with a fifth of that length; the rest eases to its rest pose. Cloth asks once for its own leg instead of testing the balls on both |

When a body turns by more than 0.12 radians or moves by more than 5 cm within
a tick, seen from the fighter's own place, as at a cut or in a whirl, its
springs are worked out on every tick for the next six. A very fast skill
therefore saves less than an idle. Moving or teleporting the fighter itself
does not count and does not reach the springs at all.

Limits. Medium and low are other motions than high, not the same one with less
precision: where a strand can fall to either side of a leg it may choose the
other one. The chain of a weapon always runs in full. Which chains carry
nothing is looked up when the setting is made and when equipment changes: a
`BoneAttachment3D` of your own on a hair or cloth bone must be there before.
A line that low leaves out is missing in a close-up too. Both calls
return `false` for an unknown name.
The 3D settings affect the entire viewport. Use a dedicated SubViewport to
isolate other 3D scenes. Keep 2D controls at the host's native canvas size.
Streak density applies to newly spawned hit impacts on this stage. The host
owns the frame cap and renderer. These controls leave pose sampling, camera
timing, hit events and audio unchanged. Hair and cloth change only with
`set_spring_detail` and the two phone profiles.

A phone that cannot keep up needs one more setting, in the host project:
`physics/common/max_physics_steps_per_frame = 2` (or
`Engine.max_physics_steps_per_frame` at the start). The stage ticks 60 times a
second, so a frame at 30 fps holds two ticks. By default Redot makes up for a
late frame with up to eight ticks in the next one, which makes that one later
still: on a Samsung S20 skills went up to 135 ms a frame, and with 2 the same
skills held 33 to 36 ms. The stage then plays a little slower instead of
stuttering. The engine does not set this itself, since it holds for the whole
game.

### Scripted ambient routes

After configuring the ambient director and placing a humanoid, use
`play_route(actor_id, steps, anchors)` to chain movement and gestures.
The host supplies named transforms in the actor parent's space. For example,
the [visit route](../../project/samples/ambient/visit.json) rises from a seat,
walks to a counter and presents an open hand.

```gdscript
var steps = JSON.parse_string(FileAccess.get_file_as_string("res://samples/ambient/visit.json"))
var anchors = {"aisle": aisle_transform, "counter": counter_transform}
if not director.play_route("left_0", steps, anchors):
    push_error("Check route fields, initial placement and named anchors")
```

A pose step needs pose (stand, walk or sit), anchor and ticks (1–36000).
An action step needs action and exactly 270 ticks. Each step can name a cue.
The host can listen for route_cue(actor_id, cue, tick) and route_finished(actor_id, tick).
The example emits footsteps at relative tick 42, offer at 114 and completion
at 384. Use special_started for actual gesture onset. A scripted action can
exceed the random scheduler's max_active setting. Random specials stay out of
the routed actor's way until completion. Other actors remain independent.

Anchor lookup and validation precede replacement. Calling set_activity directly
cancels a route. Removing the actor clears it. Stop battle playback before
advancing ambient time. The host chooses unobstructed paths and supplies props.
A cue alone does not create a prop, play audio or perform hand contact.

### Places, paired gestures and props

See [menu presentation and speech](AGENT_GUIDE.md#present-a-character-and-time-a-line) and [timed props and actor prewarming](AGENT_GUIDE.md#use-arm-ik-and-prepare-a-replacement) for the standalone host workflow.

Use [the sample room](../../project/samples/ambient/room.gd) with
[its schedule](../../project/samples/ambient/room.json). The sample host owns the
room geometry, UI modes, camera and item. The runtime exposes the same operations
to any game. The examples assume two configured actors and a map of named
Transform3D values in their common parent's coordinates.

```gdscript
director.place_at("left_0", "stool", "sit", anchors)
director.place_at("right_0", "bench", "sit", anchors)
director.gesture("left_0", "present_palm", "right_0", "nod")
```

Each place has one occupant per director. Query occupant(name) for the actor ID
or an empty string. A failed request keeps the previous place. A successful
move releases the old place and claims the destination when the step starts.
Routes validate all their named places at admission, then recheck at each
step. If another actor has claimed a later destination, route_blocked emits
the actor, name and tick and ends the route at the previous place. Direct
set_activity releases the named claim. Removing an actor frees its claims.
The host supplies clear paths, body orientation and compatible seating heights.

A gesture starts on settled seated or standing actors. Omit the last two
arguments for a solo gesture. Paired gestures share an onset, turn the heads
toward one another and supply eye targets when supported by the rig. Use
interrupt(id) for a hurry or skip input. It stops the pair, clears queued
steps and leaves a walking actor standing at its current position. It does
not select a reward, commit a purchase or decide the next screen.

```gdscript
var grip := Transform3D(Basis.IDENTITY, Vector3(0, -0.135, 0))
director.hold_prop(item, stage.get_actor("right_0"), "right", grip)
director.hold_prop(item, stage.get_actor("left_0"), "left", other_grip)
director.release_prop(item)
```

Use a host-owned Node3D already in the tree. The offset is local to a hand
bone. Rebinding the same node transfers it immediately, with one prop per
hand. Check the boolean return before advancing an exchange. No reaching IK,
finger closure or transfer arc is implied. Release preserves the last world
pose. Removing the holder or reconfiguring the director clears its binding.
The host manages visibility and disposal, including while battle playback
pauses ambient updates.

### Menu reference scenes

| Host context | Sample mode | Presentation | Host responsibility |
| --- | --- | --- | --- |
| Tavern | lobby | Two seats, random gestures and paired interaction | Select guests and supply seat anchors |
| Character detail | inspect | Closer camera, offset subject, acknowledgement | Select actor and reserve detail controls |
| Summoning | reveal | Centered, interruptible greeting | Resolve the result first and handle skip or close |
| Shop | offer | Present an item above the hand behind a counter | Set the item, price and confirmation UI |

Run `ambient_room_check.gd` in project/tests with an optional existing image
folder after `--`. To stage an isolated Android test, use
`scripts/face_mobile.py --ambient-room --albedo-cap 1024 .work/room-test BUNDLE_A BUNDLE_B`.
Use two compiled humanoid bundles. This exercises the sample modes in sequence,
returning to the lobby. It does not modify the game client.

---

## A hero in one file

`lumina-compile pack-hero hero.pack.yaml --out ilka.zip` puts a finished hero into one archive: character, hair, weapon, its way of standing, movements, skills and their effects. Nothing is
made anew; it takes seconds. [A short recipe](../BRING_YOUR_OWN_MODEL.md#pack-it); all of it is described at the top of `compiler/lumina_compiler/hero_pack.py`. A game opens the file while it runs, so a new hero is a download and not a new app:

```gdscript
var hero := LuminaHero.open("user://heroes/ilka.zip")      # null: LuminaHero.error says why
if hero == null or not hero.sound():                                # sound() reads every file: once, after the download
    return
hero.enter(stage, "left_0")
hero.play(stage, "crosswind", {"target": "right_0"})
hero.play(stage, "cleave", {"target": "right_0", "ending": "single", "ko_slots": ["right_0"]})   # an ending by name, and the target falls at the fatal hit
```

- `--target desktop` (the default) keeps painted pictures at 2048 pixels, `mobile` at 1024, `full` as they were made. At 1280 x 720 the three look the same even in close-ups.
- The same hero always gives the same file, byte for byte, and `hero.json` in it lists a SHA-256 for each file. Raise `pack` when you ship a change; compare it to know what to download.
- Only data gets in, and only under `res://heroes/<id>/`: `open` refuses an archive with a script or a path outside it. Still check the whole file against a hash from your own server first.
- Open packs before a fight, not in it: a hero takes about half a second to enter on a desktop. Keep the `LuminaHero` object while the hero is on stage.
- Edge smoothing, shadows and the renderer are settings of the game's project, not of the hero.

### Detail levels: high, medium, low

A hero is made once, as fine as it can be; the levels come out of the finished hero, with no recipe and no handwork:

```
lumina-compile pack-hero hero.pack.yaml --out hero.zip --target levels     # hero_high.zip, hero_medium.zip, hero_low.zip
lumina-compile pack-hero hero_full.zip --out hero_low.zip --target low     # one level, from a hero packed earlier with --target full
```

| | triangles, whole hero with hair and weapon | painted pictures | for |
|---|---|---|---|
| high | as made | 2048 | desktop, strong phones, showing a hero alone |
| medium | 60,000 at most | 1024 | phones |
| low | 25,000 at most | 512 | weak phones |

- All pieces share one tolerance, so flat cloth gives up most and a curl little. The answer printed by the command says how far anything strayed (`strayed_mm`) and what each piece kept.
- Never touched: the face and everything with face shapes, a body under 8,000 triangles (its triangles are its hands), pieces under 200 triangles.
- Points are taken away and never moved, so weights, colours and outline widths are the hero's own. Skills, movements and effects are the same files.
- A generated garment's picture is cut into thousands of scraps, and a point on a scrap's edge cannot go. Such a piece is joined, laid out in fewer patches and painted from its full picture. Its new pictures
  are called `<material>_albedo_medium.png`; what else shares the old picture shares the new one. Anything that repaints a garment by its old layout must be done before the hero is packed.
- The budgets and picture sizes are the tables at the top of `levels.py`. The first run needs a C++ compiler (`g++` or `clang++`) for about ten seconds.
- Limits seen at low, in close-up: painted shadow edges on cloth become straight-edged, and a thin brim can show a small notch. At battle distance neither could be seen. Layers hidden under other clothes are
  reduced like the rest and not removed: a skill may bring them to light.
