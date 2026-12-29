# Local authoring and configuration checks

See the [SDK field guide for authoring agents](sdk/AGENT_GUIDE.md) for a worked character, enemy, scene and art review workflow.

Run from the repository root with the compiler environment active. The catalog
reads the same control tables as the compiler. It is a reference for built-in
terms. Host plugins can add their own motion and effect types.

```bash
python scripts/qa/authoring.py terms
python scripts/qa/authoring.py route project/samples/ambient/visit.json
python scripts/qa/authoring.py character project/samples/characters/vroid_male/character.yaml
python scripts/qa/authoring.py weapon project/samples/weapons/*/weapon.yaml
python scripts/qa/authoring.py style project/samples/styles/*.style.yaml
python scripts/qa/authoring.py move project/samples/moves/*.move.yaml
python scripts/qa/authoring.py fx project/samples/fx/presets/*.fx.yaml
python scripts/qa/authoring.py choreography project/samples/choreography/*.yaml
```

Each check prints one JSON object per path. Read `ok` and `error` for each file.
The process exits 1 if any file fails and continues through the other inputs.
Use `terms` alone for a single JSON dictionary. Preserve source assets, write
private recipes and reports under `.work/` and keep game choices in the host.

| Kind | Input and validation scope |
|---|---|
| `character` | Character manifest with source or base body. See [character workflow](CHARACTER_WORKFLOW.md) and [body shaping](BODY_SHAPING.md). |
| `skin` | Skin YAML including profile overrides and per-slot placement. |
| `attachments` | Standalone list of character attachment entries. Names and placement use the character manifest rules. |
| `weapon` | Weapon manifest, including required sockets, grip, fingers and part definitions. |
| `creature` | [Creature recipe](CREATURE_FORMS.md). Checks rig references and generates requested clips in temporary storage. |
| `style` | Resolves the base style, then checks the built-in traits, lead side and numeric controls. |
| `move` | Resolves phases with a neutral profile and checks easing. Generate against each intended rig to test reach and joint compatibility. |
| `fx` | Effect preset YAML, parameter declarations and layers. |
| `choreography` | Timeline YAML including move cues, pursuit, camera and FX expansion. |

Except for creature compilation, the checks run at the configuration level.
A successful check cannot guarantee that a file exists on another host, that
an emitter draws correctly, or that a moving weapon makes contact. Compile
the bundle, run `scripts/qa/rig_links.py` and review the actual motion in Redot.
Report the bundle IDs, input recipe paths, tested style, contact ticks, target
slots, measured errors and visual observations separately.

## Units and placement

World distances are metres. Choreography ticks run at 60 Hz. Generated move
phase durations use seconds. A body's neutral proportional multiplier is 1.
Face offsets are signed relative to the underlying mesh. For face artwork
quote hex values such as `"#904730"` and resolve image paths relative to the
recipe or template containing them. Freckle seeds are integers.

Use the named attachment slot to identify the equipped item. Use the bone to
place it. A generic skeleton can use the exact joint name in the runtime
override. Equipment extension is measured after scaling. See the
[choreography schema](../project/samples/choreography/SCHEMA.md) for approach,
pursuit and camera options.

## Verifying mobile playback

For a local Android test project use `scripts/face_mobile.py --battle --combo
--realtime --pacing` with a new directory under `.work/`, followed by eight
distinct local bundle paths. The second bundle must have the three light
sword clips for the combo. The script stages a project only. Use the local
Android export preset and a separate application ID for independent tests.
For a mixed-roster test include the creatures' generated move files under
their respective archive directories and add their move entries in the
staged battle YAML. The default combo stages only the attacker's clips.

Real-time mode advances the stage once per physics tick and records the
interval between completed display frames. Each trial warms up for 210
simulation ticks, then measures three 210-tick plays. Setup time and the
first display interval of each play are excluded from frame percentiles.
With pacing enabled the caps are uncapped, 30, 30, uncapped. Inspect
`LUMINA_RT` JSON in the application log or `user://results/realtime_N.json`.
Check hits for all three plays and compare elapsed time with 10.5 seconds
at 60 Hz. Small differences come from display and physics frame boundaries.
This test does not require taking screenshots during the timed pass.

### Preflight behavior

The standalone checker rejects unknown style and attachment fields, boolean
style numbers, the skin key `materials` (use `material_overrides`), unknown
contact phases and misspelled motion channels. Motion keys include `jaw` and
`step_<limb>` alongside the channel groups. Use finite positive phase lengths.
A hold can start its duration range at zero. The generator floors it to one frame.
Weapon schema checks allow source paths before the GLB has been staged.
Compile the weapon to verify the actual file. See the
[combat flags and equipment anchors](../project/samples/choreography/SCHEMA.md#airborne-pursuit-and-counters).

### Off-turn motion

Read [the host idle settings](sdk/HOST_INTEGRATION_GUIDE.md#waiting-between-turns-and-returning-from-hits)
before authoring turn sequences. The terms output exposes defaults under
`choreography.host_idle`. Put the settings in the host actor entry under
`idle`. Use a distinct phase_ticks for each copy of a common guard. Leave
off-turn actors without pose keys when they should keep their live stance.
Author a hit_frame event with target_reaction set to hit_light or hit_heavy
to make the flinch reproducible on seek.

The [idle action vocabulary](sdk/HOST_INTEGRATION_GUIDE.md#choosing-a-waiting-pose-and-occasional-gestures)
covers optional clip selection and timed gestures. Only pass `phase_ticks`,
`blend_in_ticks`, `recovery_ticks`, `after_action`, `move` and `gestures` to
configure_idle. The other host_idle terms describe allowed values and timing.
For a non-combat scene, select a purpose-built relaxed loop. The automatic
humanoid fallback is a battle stance.

### Ambient scene recipe

Run `python scripts/qa/authoring.py ambient project/samples/ambient/gathering.json`.
The input is JSON. The required actors map pairs each nonempty slot ID
with 1–32 action names. Repeated entries weight the draw. Allowed actions
are look_left, look_right, shift_weight, adjust_grip, nod, stretch, raise_hand
and present_palm. Choose adjust_grip only for a one-handed weapon. These are
humanoid gestures. Place actors separately with the [scene API](sdk/HOST_INTEGRATION_GUIDE.md#ambient-scenes-and-seated-specials).

| Optional field | Default | Meaning |
|---|---|---|
| seed | 0 | Integer from 0 to 2147483647. Supply a different seed for each new visit when desired. |
| first_ticks | [150, 360] | Delay before the first special |
| gap_ticks | [150, 480] | Delay between starts |
| rest_ticks | [360, 840] | Per-actor cooldown after a special finishes |
| max_active | 2 | Maximum simultaneous specials, integer from 1 to 32 |

Time ranges use inclusive integer bounds from 1 to 36000 at 60 ticks per
second. The supplied seed and actor list reproduce the same sequence when
the same host commands arrive on the same ticks. The director sorts actor
IDs before assigning independent breathing phases.

### Weighted ambient actions

A pool can mix names and objects. Weight is an integer from 1 to 1000
(default 1). Cooldown is an integer from 0 to 36000 ticks (default 0),
measured after the 270-tick action. The actor's rest period also applies.
A cooldown excludes that action for that actor, leaving other choices eligible.
Use one entry per action when setting a cooldown. Scripted gestures can override
the random schedule. Place names and local prop offsets are supplied by the host.

```json
{"actors":{"guest":[{"action":"nod","weight":3,"cooldown_ticks":480},"stretch"]}}
```

Validate the [room example](../project/samples/ambient/room.json) with
`python scripts/qa/authoring.py ambient project/samples/ambient/room.json`.
See the [menu reference scenes](sdk/HOST_INTEGRATION_GUIDE.md#menu-reference-scenes)
for the division of work between the director and game.
