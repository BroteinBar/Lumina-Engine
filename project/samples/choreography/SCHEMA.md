# Lumina choreography YAML (version 1) – field reference used by the sample files

Top level: `version`, `id`, `duration_ticks` (60 Hz int), `default_pose_fps`, `caster` (slot, e.g. `left_0`),
`target` (slot, e.g. `right_0`), optional `caster_weapon` (weapon id), `tracks`.
`tracks` has: `timing`, `pose`, `weapon`, `face`, `camera`, `lighting`, `vfx`, `cutin`, `events`
(any may be `[]`). `actor:` values are the roles `caster` / `target`. Every entry has an integer start tick `t`.
`settle_from` (optional tick): from here to the end the caster eases into its own idle, for actors whose idle continues after an action
(`configure_idle({"after_action": true})`). The arms go straight to the idle; the body follows the clip.
After `duration_ticks` the stage emits `action_completed` (id = choreography `id`).

## timing
`{t, pose_fps, hold_ticks?, hitstop_ticks?}` – segment starting at `t` (until next entry).
`pose_fps` quantizes pose sampling (sample tick = floor(t*fps/60)*60/fps). `hold_ticks`: pose sample time
is clamped to `t` for that many ticks (stepped anticipation). `hitstop_ticks`: ask the stage to
`trigger_hitstop(n)` (freeze spring bones / clip playback, micro shake). Pose keys are authored so poses
already hold during hitstop.

## pose
`{t, actor, ease?, smear?, root?, bones?}`. Interpolates from the previous key of the same actor to this key,
using `ease` (`linear|ease_in|ease_out|ease_in_out|step`, default `linear`) over (prev.t, t].
`root: [forward, up, depth]` meters relative to the formation slot; `forward` is toward the opponent.
`bones: {humanoid_name: [x,y,z]}` Euler degrees (YXZ) in VRM normalized T-pose space (+Y up, faces +Z,
+X rot pitches forward, arms: +Z rot lowers right arm / −Z lowers left arm, +Y swings right arm forward).
Bones are **sticky**: unlisted bones keep their last keyed value. `smear` 0..1 = squash/stretch smear amount.
Bones not given at all stay at rest.
`turn` (degrees, 0 = facing the opponent, 180 = back turned) and `burn` (0 whole, 1 burnt away along a glowing edge) are sticky
and interpolate too. To vanish and reappear elsewhere: `burn` to 1, a `step` key with the new `root` and `turn`, `burn` back to 0.

## aim

`{t, actor, share, heading}`: turns the body, and the movement with it, toward the enemy. `share` 0 leaves the stance (across the field, open to the viewer), 1 faces the
enemy, at a slant too; it glides between entries. `heading`: where the movement was drawn to go, degrees to the hero's own left, the same for both teams.

## weapon
`{t, actor, grip_mode?: one_handed|two_handed, finger_preset?, secondary_ik_weight?, blade_trail?: bool}`
Fields are sticky.

## face
`{t, actor, expression, weight?, blend_ticks?, look_at?: caster|target|camera|forward, blink?: auto|off, watch?: 0..1}`

`look_at` moves the eyes alone. `watch` turns the head after them, by that share of the way, and glides between entries; an entry may hold `watch` without an expression.

## clips: where the body is
By default a clip's root is measured from its `from` frame and carried into the next clip. `root_from: clip` takes it as the
clip has it instead: one entered in the middle of a crouch or a leap starts that low or that high, and nothing carries over.

## camera
`{t, space?, ...}` – spaces: `neutral_25d` (`distance`, `height`, side view centered on midpoint),
`midpoint` / `world` / `caster_relative` with either `pos`+`look_at` or `orbit:
{yaw_deg, pitch_deg, distance, height}` (yaw 0 = neutral side view, +yaw orbits toward the caster's front).
Optional: `fov`, `roll_deg`, `z_flatten`, `cut: true` (instant), `blend_ticks`, `ease`, `shake:
{amp, decay_ticks, freq}` (an entry may carry only `shake`). Unspecified fields are inherited.

## lighting
`{t, hero_light_yaw_deg?, backdrop_dim? 0..1, backdrop_tint?, blend_ticks?, ease?}`

## vfx (`type`)
- `slash_ribbon {actor, color, edge_color, width, duration, dissolve_ticks}` sweeps blade_base→blade_tip.
- `afterimage {actor, interval, duration, ghost_life, color, style?: fire}` leaves copies of the pose behind; `fire` makes them burning
  silhouettes that are eaten away. Colours are linear light, not what a colour picker shows.
- `hit_spark {at, style: star|cross|ring|shockwave, color, scale, duration}`; `at` = `caster|target` + `.chest|.root|.head`
  or `socket:blade_tip`, or a formation slot, e.g. `left_3.chest`.
- `vfx_burst {name, at, style, color?, scale, duration}` (dust/aura/debris); emits `vfx_event`.
- `impact_frame {mode: bw_ink|inverted|chromatic_flash, duration}`.
- `speedlines {style: radial|linear, color, intensity, direction_deg?, duration}`.
- `letterbox {amount, duration, ease_in_ticks, ease_out_ticks}`; `flash {color, alpha, duration}`.

## cutin
`{t, duration, actor, style: slash_banner, anchor, skew_deg, slide_in_ticks, slide_out_ticks, banner_color,
border_color, title, name, face_camera: {distance, height_offset, side_offset, fov, look_at}, speedlines, image?}`

## events (re-emitted by the stage signals)
- `hit_frame {id, source, target, hit_index, strength, hitstop_ticks, tags}`
  `knockback` (default 1) scales how far the target is pushed: near 0 for the early hits of a combo, so the next one still lands.
- `sfx_cue {cue, actor}`; `vfx_event {name, actor}`; `projectile_spawn {...}`
- A direct event or move hit can use a role or formation slot for `source` and `target`.
  With `target`, emit one signal. An additional `target_slots` list selects reaction recipients.
  Omit `target` and specify distinct occupied `target_slots` to emit one signal per slot in
  list order, sharing hit index and tick. Each uses its own chest position and knockback direction.
  Trace keys use `<id>_<slot>`. The compiler sorts expected traces by tick, signal and key.
  Use `target_reaction` of `hit_light`, `hit_heavy`, `guard`, `evade` or `ko`.
  Author one effect anchor per desired burst. See [boss_relay.yaml](boss_relay.yaml).

## moves (generated motion)
`{t, actor, move, style?, align: start|contact, blend_ticks, hit: {hit_frame fields}}`. Plays the
fighter's own generated clip for `move` in its style — `<character bundle>/moves/<move>__<style>`,
made by `lumina-compile generate-moves` (see docs/MOTION_SYSTEM.md). The style is the entry's
`style`, else `play_choreography(..., {styles: {slot: style}})`, else the fighter's own
(`LuminaActor.style`, the rig's `style`). `t` is the move's first tick, or with `align: contact` the
tick its contact lands on. A `hit` becomes a `hit_frame` event on the exact contact tick (its
`source` defaults to the move's actor), wherever that falls for the fighter's body and style. The
strike's first frame and the contact frame each start a `timing` segment, so stepped poses show
them on their own ticks. An `approach` with `gap: move` stops the actor at its first move's reach.

## — multi-unit (4v4) staging

**From any place to any other.** Write a skill for two who stand opposite each other, `left_0` against `right_0`. Between other places the stage plays it on the line
from the caster to the target: turned to it, the way across made longer early on, so that every hit lands as far from the enemy as written. `viewpoint` shots
turn and move with it, are mirrored for the right team, and go back when a shot that shows both would lose one. A play that names its `formation`, has an `approach` or
`moves`, or is meant for an ally is left as it is. The host can pass `bystanders: "gone"` or `"aside"` to `play` so that nobody else is in the way.

**Formation slots.** Any track entry whose `actor` (or `at`) names a formation slot — `left_0..3` /
`right_0..3` — drives that fighter instead of the `caster`/`target` roles. `left_0`/`right_0` are the
legacy 1v1 pair (byte-identical positions); slots 1..3 sit in a staggered, camera-open formation with
Z-depth offsets. A choreography may mix roles and slots freely; the runtime spawns exactly the slots
it references plus the two roles.

**`approach` / `return` (top-level blocks, optional).** Drive the per-actor combat FSM dash:
`{actor, toward, ticks: 1..120, arc: 0..1, gap, afterimage, dust, spark}`. `approach` dashes the
actor from its formation slot to `gap` metres in front of `toward` when the choreography starts;
`return` leaps it back to its home slot at the end (or when `auto_return` is on). Both are purely
visual — no HP or damage.

For a group return use `return: {actors: [right_0, left_1, left_2], ticks: 16, reset_root: true}`.
Choose either `actor` or `actors`. The latter requires distinct formation slots. Allow time for
reactions to finish before return starts. Fighters still flinching or knocked out skip the return.

**`projectiles` track.** `{t, actor, id, kind: bolt|arrow|crescent, target | target_slots,
travel_ticks: 1..240, hit_reaction, strength, hitstop_ticks, color, scale}`. One cel-shaded,
ink-outlined projectile per target slot launches from the actor's hand/weapon socket at tick `t`,
travels for `travel_ticks`, then emits `hit_frame` (keyed `<id>` for a single target, `<id>_<slot>`
per slot for `target_slots`) and fires `hit_reaction` on the target(s). Emits `projectile_spawned`
on the launch tick.

**`aoe_sigils` track.** `{t, id, target_slots: [slot, ...], hit_tick, reaction, ko_slots,
radius, pillar_height, color, hitstop_ticks, knockback}`. A ground magic circle + vertical cel energy pillars
ignite under every `target_slots` member at tick `t` (emits `vfx_event` keyed `<id>`); on the shared
hit tick (`t + hit_tick`) every target reacts in sync — `reaction` (default `hit_heavy`), or `ko`
for any slot listed in `ko_slots`. Emits one `hit_frame` per slot keyed `<id>_<slot>`.


### Attachment clearance

```yaml
approach: {actor: caster, toward: target, ticks: 10, gap: move, clearance_slot: left_hand_shield}
```

`clearance_slot` is optional and only valid on an approach with `gap: move`.
It selects a canonical attachment slot on the approaching actor. Equip the item
before play. Set `reach_extension_m` on the character's attachment entry or in
the runtime `equip_attachment` overrides. This is the extra distance from the
animated contact point to the fitted striking surface in final world metres.
Measure along the attack direction after scaling. Use a finite nonnegative number.
For example a shield projecting 31 cm past the wrist uses `reach_extension_m: 0.31`.
A missing, hidden or unconfigured item adds zero. A numeric gap already supplies
the whole stopping distance. Recheck the allowance after changing size or mounting.

`frame_actor` on a camera key or move camera cue takes `caster`, `target`, or a
formation slot. It requests bounded field-of-view widening for one actor. See
[the camera guide](../../../docs/CAMERA_VIEWPOINTS.md#framing-large-actors).

### Chained attacks against moving actors

Each generated move can name a `pursue` actor. The following keys are a fragment
of `tracks.moves` for a host with two opponents and matching generated clips.

```yaml
- t: 12
  actor: caster
  move: blade_horizontal_slash
  pursue: right_0
  pursuit_gap_m: 1.2
  root_motion: false
  hit: {at: contact, hit_index: 1}
- after: previous
  anchor_marker: end
  actor: caster
  move: blade_thrust
  pursue: right_1
  pursuit_gap_m: 1.35
  root_motion: false
  hit: {at: contact, hit_index: 2}
```

The actor eases from its current formation offset to the target's depth and
stops short along the battle axis. Each tick reads the target's previous
simulated root before stepping any actors. The dash ends at the move contact
marker. It holds its offset until another movement or return command.
An intervening hit can interrupt the dash. Pursuit windows for one actor
cannot overlap, and the target must be another spawned actor. A move trimmed
to begin on contact has no travel time and cannot pursue.

The default gap is the clip's forward reach multiplied by actor hip height.
Set `pursuit_gap_m` to a positive distance in final metres for a specific
weapon or a clip without usable forward reach. Root motion and pose offsets
are additive, so disable clip root motion for exact formation spacing.
The initial `approach.clearance_slot` allowance applies only to the initial
approach. Set the pursuit gap separately for equipment. Hits inherit the
pursuit target unless they explicitly declare one. Blade aim and camera
targets remain independent. Pursuit positions the actor and does not perform
collision detection, damage evaluation or airborne interception.

### Airborne pursuit and counters

```yaml
# Fields on a moves entry
actor: left_1
pursue: right_1
intercept_height: true
interruptible: true
```

Both flags default to false. Interception requires pursuit and recovery time after
contact. It adds the target's last simulated elevation above its formation origin
(including scaled hover clearance) to the attacker's animation. The lift eases in
to contact and returns to zero by the move end. The clip still contributes its own
vertical motion. This follows a root, so weapon contact with a specific body
part still depends on the authored clip and reach.

An incoming hit_light, hit_heavy or ko during an interruptible move stops
pursuit and suppresses later move-generated hits and effect launches. Simultaneous
hits on the interruption tick still trade. Existing effects and independent
timeline entries keep running. An interrupted ascent descends from its last lift.

### Equipment anchors

```yaml
- {t: 18, type: hit_spark, style: star, at: left_1.socket:blade_tip, follow: true}
- {t: 32, type: vfx_burst, name: block, at: target.attachment:left_hand_shield}
```

Use caster, target or a formation slot before the dot. Sockets are blade_tip,
blade_base, primary_grip and secondary_grip. Attachment names come from the
authoring slot list. The position is the equipment scene origin. An empty or
hidden attachment or missing weapon on a qualified anchor falls back to the chest.
The older unqualified socket syntax still targets the caster. Spark and burst
origins stay fixed unless follow is true. Inside a move use anchor for placement
and at for timing. Inline caster and target refer to that move's actor and
selected opponent.

### Host audio timing

```yaml
events:
  - {t: 4, type: sfx_loop, actor: caster, cue: charge, duration_ticks: 36}
  - {t: 40, type: sfx_cue, actor: target, cue: impact}
```

Place these entries under tracks.events. A loop starts on the given tick and
ends before start plus duration_ticks (positive integer), capped at action completion.
Use caster (default), target or an occupied slot. Repeating a cue on the same
actor restarts it. Light hit, heavy hit, KO, removal and stopping clear affected
loops. Loops appear in active_audio_loops() and produce no one-shot signal.
Silent seek reconstructs loops and suppresses skipped one-shots. See the
[host contract](../../../docs/BATTLES.md).

### Conditional follow-ups

`after` alone schedules a move independently. Set `cancel_with_parent: true`
on a move with `after` to drop it if its parent is interrupted before the child
starts. Set `interruptible: true` on the move that can receive the interrupt.
For a chain, opt in on each dependent link. Already started children continue.
In boss_relay.yaml, enabling the flag on both reply and assist allows a counter
at tick 27 to suppress both clips, pursuits and future cues. With defaults both
replies remain scheduled. Seeking reconstructs the chain from authored events.
