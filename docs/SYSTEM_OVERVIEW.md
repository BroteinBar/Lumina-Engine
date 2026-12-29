# What Lumina is made of

Three parts, and files between them.

```
drawings, words ──> draw-… commands ──> pictures, shapes, movements ──┐
                    (open models, a graphics card)                     │
                                                                       ▼
                    recipes (YAML), VRM, glTF ──────────> lumina-compile ──> bundles, clips, plays ──> addon ──> your game
                                                          (Python only)                              (Redot / Godot)
```

| Part | Where | What it may know |
|---|---|---|
| **Addon** | `project/addons/lumina` | nothing about rules, damage or any hero |
| **Compiler and drawing commands** | `compiler/lumina_compiler` | nothing about any hero: what is particular stands in a recipe |
| **Samples** | `project/samples` | everything particular |
| **Director and checks** | `project/director`, `project/tests` | a viewer, a film maker, and scripts that measure |
| **Tools** | `scripts` | fetching, packing, building the effects library |

## The addon

| Folder | Holds |
|---|---|
| `stage/` | `LuminaStage`: places, turns, plays, hits, formations, cameras' home. **Start reading here** |
| `choreography/` | reading a play, stepping through it, the camera |
| `rigging/` | the body: states, springs, grips, legs, face, weapon parts |
| `rendering/` | cel shading, ink lines, light |
| `vfx/`, `fx/` | effects of our own; the bridge to Effekseer |
| `core/` | `LuminaHero` (a packed hero), loading, the YAML reader |

Time runs in ticks, 60 a second. The same play gives the same frames, and `seek_tick` gets anywhere by playing silently from the start.

## The compiler

`lumina-compile --help` lists every command; `cli.py` is the way in. The files are named after what they make: `attack.py`, `outfit.py`, `sculpted_suit.py`, `drawn_hair.py`, `drawn_creature.py`, `ultimate.py`, `hero_pack.py`. Steps that need another
Python environment live in `forge/workers` and are started from there, on this computer or over ssh.

## What exists

**Characters and bodies**
- A hero from drawings: [Handbook](HANDBOOK.md), [From a drawing to a character](DRAWN_CHARACTERS.md). A creature: [Making creatures](MAKING_CREATURES.md).
- [Body](BODY_SHAPING.md) and [face](FACE_SHAPING.md) controls for a base body, and [hair, clothes and gear from a library](ASSET_LIBRARY_GUIDE.md).
- Any skinned glTF body compiles with `lumina-compile creature`: its build is read from the skeleton, never from names ([Creature forms](CREATURE_FORMS.md)).

**Motion** (`docs/MOTION_SYSTEM.md`; a hero's own attacks from a recipe: `docs/MAKING_ATTACKS.md`)
- Moves are data: phases, channel keys and ranges, a striker and a path. Style profiles are data:
  tempo, weight/commitment, flourish, aggression, precision, stance, seed; a variant names its base.
- `lumina-compile generate-moves` turns body + style + move into a clip; body commitment is its own
  axis (a light fighter moves the weapon, a heavy one puts the body behind it).
- Generated clips are checked against reference measurements (a ceiling on twist, crouch, lunge).
- A skill's `moves` track plays each fighter's own clip in its style; hits, hitstop, reactions and
  effects land on the move's contact tick; an approach stops at the move's reach.
- Fighters idle and react with their own generated idles and reactions.
- Samples: over 30 moves (cleave, slash, thrust, polearm sweep, punch, kicks, whip lash, bow draw &
  release, staff cast, idles, reactions, knockdown, death; creature bite, pounce, charge, claw,
  roar, tail whip, idle, reaction, death), two styles.

**Weapons** (`docs/EXTENDING.md`)
- Format 2: skinned weapons, open archetype labels, any socket name, sockets on weapon bones, a
  weapon's own finger grip, `parts` by role. Runtime part behaviours are registered
  (`LuminaWeaponParts`): `chain` (spring-driven links: whip blades, flails) and `string` (bows).
- The whip blade is data only; a test proves no engine code refers to it.

**Effects**
- Effect presets (`*.fx.yaml`) compose layers; layer types are open (`LuminaVfxTypes.register`),
  unregistered ones are skipped, and an entry can carry a built-in `fallback`.
- `type: effekseer` plays Effekseer effects frame-exactly from the stage's tick (Lumina's build of
  the MIT plugin: `third_party/effekseer_godot4`), so replays and seeks reproduce them.
- **Effects are not limited to the samples.** New ones come from three places: authored in the
  Effekseer editor (MIT; Linux, Windows, macOS) — any texture, shape, timing or colour; written as
  code recipes with the `effekseer-vfx` tooling (compile, filmstrip, review); or a wholly new layer
  type a host registers. Per use, an effect takes colour, scale, speed, seed, start frame,
  triggers, a target point, an anchor or weapon socket to follow, and its own dynamic inputs.
- CC0 Effekseer samples (credited) and nine presets (`aura_buff`, `barrier_dome`,
  `toon_hit_burst`, `water_surge`, plus core-safe elemental/boss presets `fire_breath`,
  `frost_nova`, `shadow_pulse`, `stone_crush`, `arcane_orb`) ship in `project/samples/fx/`.

**Extending without engine changes** — `docs/EXTENDING.md`: new weapons, part behaviours,
moves, generator strikers and paths (`--plugin`), visual layer types, monsters. Every data format is
versioned; a newer file is refused by name, older ones convert.

**Play** ([host guide](sdk/HOST_INTEGRATION_GUIDE.md))
- Eight fighters, bosses, waves, status effects, several hit at once, endings chosen by the game, damage split over hits.
- Moves that a hit cuts short: [Interrupts](INTERRUPTS.md).
- Places outside battle: rooms with seats, walking, pairs that talk, showing one character off.

**Speed**: [measured numbers](PERFORMANCE.md).

What is missing stands in [the handbook, part 5](HANDBOOK.md#5-unfinished).
