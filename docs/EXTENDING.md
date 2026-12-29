# Extending Lumina without changing it

A new hero, a new kind of weapon or a new monster is content. This is what each needs, and where
the engine's extension points are when content alone is not enough.

## A new weapon

A `weapon.yaml` (format version 2) and a model:

- `archetype` is a label. A known one (`1h_sword`, `2h_greatsword`, `polearm`, `staff`, `dagger`,
  `axe`, `bow`) supplies defaults for grip mode, finger preset and holding hand; any other label
  gets one-handed, a sword grip and the right hand, and every default can be set directly.
- `fingers` gives the weapon its own grip (curl degrees per finger) when no preset fits.
- `sockets` may have any name; a socket with `bone:` rides one of the weapon's bones, so a trail or
  an effect on it follows a flexible blade's tip.
- The model may be skinned. `parts` say what its pieces do, by role:
  - `chain`: a run of the weapon's bones that trails the hand on the spring solver (whip blades,
    flails, chain weapons) — `joints`, `stiffness`, `drag`, `gravity_power`, `gravity_dir`;
  - `string`: a string between two points pulled at a third by a hand (bows) — `top`, `bottom`,
    `nock`, `draw_length`, `drawn_by`; the weapon track's `draw` pulls it;
  - any other role passes through the compiler untouched for a behaviour the host registers.

The sample whip blade (`project/samples/weapons/lumina_whip_blade/`) is the worked example: a
skinned segmented blade, a label the engine has no defaults for, its own finger curls, a tip socket
on its last bone and one `chain` part. No engine code refers to it (`tests/test_extensibility.py`
checks this).

A weapon with `pair: true` is held twice, once in each hand, the second by the same rules mirrored; its sockets are `other_blade_tip`
and so on, and the weapon track's `other_hand: false` puts it away. `heavy_head: [metres up the shaft, [half width, half height, half length]]` (or one radius) keeps a maul's head on the floor instead of in it, its shaft ahead of the body, and both fists closed round the shaft with the wrists straight.
`attack.gd --measure` prints how far each wrist is bent, per tick: past 45 degrees it looks broken.
`blade_follow` and `blade_tilt_deg` in the weapon file keep it held
one way at rest and in every attack. Give a small blade as much depth as width: a flat one turns into another weapon edge-on.

## A new kind of weapon part (runtime)

Extend `LuminaWeaponPart` and register it before weapons are equipped:

```gdscript
class_name GlowRunePart
extends LuminaWeaponPart

func set_state(state: Dictionary) -> void:   # the weapon track's merged state for the tick
    ...
func apply() -> void:                          # after the grip has placed the weapon
    ...
func step(frozen: bool, wind: Vector3) -> void:   # with the springs (time-based work)
    ...

# at startup
LuminaWeaponParts.register("glow_rune", GlowRunePart)
```

Any weapon declaring a part with `role: glow_rune` then gets one. A role nobody registered is
skipped with a warning, so content made for a newer game still loads in an older one. The grip
offers `solve_arm`, `palm`, `apply_fingers` and `arm_ok` to parts that move a hand.

## A new move

A `*.move.yaml` (see `docs/MOTION_SYSTEM.md`): phases, channel keys and ranges, a striker and, for
a weapon, a path. Most new moves compose the registered strikers (`weapon`, `hand`, `limb`, `head`,
`tail`, `none`) and paths (`arc`, `line`). A move whose weapon has a `chain` part only generates the
hand's path; the chain's trailing comes from the part at runtime (`whip_lash.move.yaml`).

A channel of the move's own goes into a drive-order group with `channel_groups: {spin: body}`.

## A new striker or path (generator)

A plugin file with a `register(moves)` function, loaded with `generate-moves --plugin <file>`:

```python
def _palm_up(ctx, goals, W, P, ch):
    ...                                    # set goals.limbs[...] from the channel values ch

def register(moves):
    moves.register_striker("palm_up", _palm_up)     # a move then says striker: palm_up
    moves.register_path("spiral", _spiral)          # or striker: weapon, path: spiral
```

A weapon path places the weapon with `ctx._hold_weapon(goals, W, P, ch, grip, blade_dir, edge_dir)`.
An unknown striker or path is reported by name with the registered ones listed.

## A new kind of visual effect layer (runtime)

FX presets (`*.fx.yaml`) and the choreography `vfx` track take any lower-case layer type. The
built-in ones are drawn by Lumina; any other is a Node3D script registered by the host:

```gdscript
# setup(stage, entry, tick, seq) -> bool, step_tick(), is_finished(), set_impact_mode(mode)
LuminaVfxTypes.register("lightning_chain", LightningChainFx)
```

A type nobody registered is skipped with a warning. An entry may carry a `fallback` (any built-in
entry) to show when its type cannot (an optional runtime missing).

## Effekseer effects

`type: effekseer` plays an Effekseer effect (`.efkefc`) through the optional plugin in
`addons/effekseer` (MIT; Lumina's build in `third_party/effekseer_godot4`, which steps effects
frame-exactly from the stage's tick, so replays and seeks reproduce them). Fields: `effect`, `at`
(an anchor or `socket:<name>`), `follow`, `offset`, `rotation_deg`, `facing`, `scale`, `color`,
`speed`, `seed`, `start_frame` (skip an effect's lead-in), `duration`, `dynamic_inputs`, `triggers`,
`target_at`, `stop_at`, `fallback`. New effects are authored in the Effekseer editor (MIT, runs on
Linux, Windows and macOS) or as code; `project/samples/fx/` has CC0 samples and presets using them.

### Making effects in code

`fx_recipes/*.py` are effects written as short layer lists and compiled with the `effekseer-vfx` tooling (MIT). Its compiler is
listed for Mac and Windows only, but it uses nothing except Effekseer's managed `EffekseerCore.dll`, which also runs on Linux with
the .NET runtime (checked 2026-12-23 with Effekseer 1.80.7 and .NET 10). What fire needed on a bright stage:

- **Paint the body, light only the core.** Additive layers wash out to white against a sunset. Alpha-blended flame in saturated
  reds under a small additive core reads anywhere. Dim the backdrop (`backdrop_dim` about 0.5) for the length of the skill.
- **Fire on a blade is left in the air**, not carried: `VFX_Blade_Fire` follows `socket:blade_tip` and its flames inherit the
  place only when they are born, so each swing draws itself. End it with `stop_at`.
- **Better than fire on a blade: a blade that is hot.** `heat` on the weapon track makes the steel glow (docs/MAKING_ATTACKS.md); a
  `slash_ribbon` with `style: fire` (`hand: left` for a pair's second blade) is the flame it sheds.
- **Turn a cut to match the swing**: `facing: none` and `rotation_deg` in screen terms; 180 about X reverses its sweep.

## Effects on a move

A move file or a skill's `moves` entry can list effects keyed to the move's own moments:
`fx: [{at: contact, fx: toon_hit_burst}, {at: strike, type: effekseer, effect: ..., anchor:
"socket:blade_tip", follow: true}]`. `at` is a marker (`contact`, a phase name) or a tick offset; the
stage places each on the exact tick for that fighter's body and style.

## A new monster

`lumina-compile creature <model.glb>` reads the body plan from the skeleton (supports, spine,
neck, head, jaw, tails, limbs); a hints YAML names any role the inference should not guess.
Creature moves use the same strikers (`head`, a limb by name, `tail`, `none`).

## Formats and versions

Every data format carries a version: weapons 1–2 (version 1 files, including the old bow `string:`
block, are converted on load), moves and styles 1, choreography 1. A file newer than the engine
reads is refused with its version named rather than misread.

## Giving something back

Lumina is under the Mozilla Public License 2.0, and what you send in comes under it too. A new source file begins with `# SPDX-License-Identifier: MPL-2.0` (`//` in shaders); a test checks it.

## Reading the compiler's code

The geometry code uses the short names of its field: `V` points (one row each), `F` or `tri` triangles, `N` normals, `UV` places in the
picture, `J` joints or bone numbers, `W` weights (or, for a skeleton, world matrices), `g` a glTF file, `m` a mask or a recipe. Lengths are metres, Y is up, a hero looks along +Z.
