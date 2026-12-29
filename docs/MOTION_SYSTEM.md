# Motion system: vocabulary, style and generated moves

Lumina generates combat motion instead of replaying a fixed clip library. Every fighter, human or
creature, gets its own moves from a shared vocabulary and a style profile, so two fighters with the
same weapon (or two wolves) move differently, while a fighter and a variant of it can share a
profile and differ only where the variant says so.

Recorded motion (mocap, video-extracted motion) is reference: it is *measured* for plausible ranges
and timing, and generated moves are checked against those measurements. It is not played back.

## Layers

From the bottom up. Each layer only knows the one below it, and every name a game would recognise
lives in data, not code, so the vocabulary grows without engine changes.

### 1. Body plan (per rig, derived on import)

What a skeleton *has*, by role rather than by bone name:

| role | meaning |
|---|---|
| `pelvis` | the root of the body; root motion is its motion |
| `spine` | the chain from pelvis to chest/shoulders (any length) |
| `neck`, `head` | the chain from the chest to the head; `head` can strike (bite, headbutt, horn) |
| `jaw` | optional; opens for a bite or a roar |
| `leg` | a limb chain whose end bears weight at rest |
| `arm` | a limb chain whose end does not bear weight at rest |
| `tail` | a chain leaving the pelvis away from the facing direction |
| `wing` | a limb chain from the chest with a long span and no ground contact |
| `striker` | an end that can hit something: hands, weapon tip, feet, head, tail tip, claws |

Roles are inferred from the rest pose (which chains end near the ground, which way the head points,
which chain leaves backwards) and can be overridden by a hints file. Names are never trusted: a
quadruped's front legs are often named "arm". A VRM humanoid's plan comes from its humanoid map.

Every distance a move uses is in body units (leg length, reach, body length), so one move works on a
child-sized hero and a horse-sized beast.

### 2. Motion primitives (code)

Small, body-agnostic verbs. The only layer that is code.

- **Striker paths**: `arc` (around a pivot, in a plane, between two angles), `line` (a thrust, a
  jab, a pounce), `snap` (a short fast line that recoils), `spin`, `gather` (pull in), `release`
  (extend out), `hold`, `tremble`.
- **Body actions**: `coil` and `uncoil` (twist and lean storing and releasing energy), `shift`
  (weight to a support), `step`, `lunge`, `leap`, `crouch`, `rear` (front supports lift), `brace`,
  `wave` (an undulation down a chain: tails, serpents, wings), `recoil`.

Primitives run on whatever the body plan offers: a tail `arc` and a sword `arc` are the same code.

### 3. Moves (data)

A move is phases (anticipation, strike, contact, follow-through, recovery, or any subset), each
composing primitives on striker and body, plus what it targets (one, a line, an area, self) and
where in time the contact lands. "Slash", "bite", "tail sweep", "charge" and "slam" are all moves.
Moves declare *ranges* for their parameters, not single values.

Non-attack motion uses the same structure: idles, hit reactions, knockdowns, deaths, casts, buffs,
taunts, victory.

Generated humanoid guard poses can bend both knees without supplying a vertical root channel. During idle and approach the stage lowers the model until the lower ankle reaches its scaled bind height. It measures the ankle in actor space so the formation origin and dash arc stay intact. The next pose resets the adjustment. Authored clips, generic creature poses and seated ambient poses use their own placement. Use `tests/test_moves_track.py` to check both heavy and light contact timing with the standing ankle check enabled.

### 4. Style profiles (data)

Per fighter, per species or per individual: tempo, weight, flourish, aggression, precision, stance
width, lead side, elbow/knee style, preferred angles, signature quirks, and a seed. A profile picks
values inside each move's ranges, so the same move comes out differently per fighter. A variant
profile names its base and overrides a few fields. Any generated move can be pinned and edited.

### 5. Choreography

A skill strings moves together with camera, VFX, reactions and timing, as before. A move's contact
tick is known, so hits, effects and reactions align to it rather than to hand-picked tick numbers.

## How a move becomes motion

1. **Key goals per phase** from the move and the profile: where the striker is (in body units,
   relative to the body or the target), how coiled the torso is, where the weight sits, where the
   supports are planted.
2. **Overlapping action**: each body part reaches its goal with a delay down the drive order (hips,
   chest, shoulder, arm, hand, weapon), so the body leads and the striker trails. This, more than
   any pose, is what makes a swing look performed rather than solved.
3. **Paths, not angle interpolation**: between goals the striker follows its primitive's path (an arc
   is an arc), with the phase's timing curve: slow in, a two-to-three-frame strike, overshoot, settle.
4. **Pose solve per frame**: pelvis placement from the weight and the supports, twist and lean
   distributed down the spine, two-bone IK (with a pole: elbow out or tucked) for limbs, a chain
   solver for longer limbs and tails, supports kept planted, secondary chains following with lag.
5. **Output** is an ordinary motion clip (normalised rotations, root motion, contacts) plus the
   move's phase markers. The runtime steps it at the anime frame rate like any clip.

Generation is offline (the compiler), deterministic for a given profile, move and seed.

## Reference measurements

Recorded clips are dumped to joint positions (`scripts/motion_ref/fbx_dump.gd`) and measured:
anticipation and strike durations from the striker's speed profile, peak speeds, hip and chest
twist, lunge length, crouch depth, stance width, path plane and curvature. The results are
distributions per kind of move. Generated moves sample inside them, and a generated move that falls
far outside them is flagged.

## Review

Each generated move renders as a filmstrip from two angles plus numbers that can be checked without
judging by eye: the striker reaches the target on the contact tick, foot slide, grip drift, and a
variety score — the silhouette distance between two fighters' versions of the same move, which must
stay above a floor for "unique" to mean something.

## Chaining generated moves

[The three-hit sample](../project/samples/choreography/marker_combo_4v4.yaml)
uses one timeline for two fighting styles. Equip anime_sword_1h on left_1,
spawn the eight formation slots, and provide generated slash, thrust and
overhead cleave clips in the attacking bundle's moves directory. Pass
`{"styles":{"left_1":"light_quick"},"strict_clip_bounds":true}` as play
options. Repeat with heavy_deliberate. The actor's style controls clip
selection unless an entry specifies a style. An actor with no style needs
an explicit selection. The sample lasts 210 ticks for either style.

- Give the first move a tick and optional unique stage_id. Subsequent
  entries can replace t and align with after, naming an earlier stage or
  previous for the same formation slot. Relative stages resolve in file
  order. Use anchor_marker (default end) and integer gap_ticks to position
  the next stage. A negative gap can overlap moves. Check for overlaps.
- Trim using normalized from and to. Marker ticks scale to the retained
  interval. Markers outside it clamp to a boundary. Root motion and
  root_scale affect displacement. Nonlinear speed_curve stays on clips.
- Use hit or hits for hit_frame events. Camera, weapon, timing and face
  tracks can be scheduled with camera_cues, weapon_cues, timing_cues and
  face_cues. Set at to a clip marker, start, end or an integer offset from
  the stage start. Use offset_ticks to anticipate a camera cut. Current
  blade clips use recover for recovery. See [camera views](CAMERA_VIEWPOINTS.md).
  For hit_impact, impact_scale adjusts the visible geometry independently
  from strength. Default 1 preserves the original size.
- Use stop_choreography() to clear the active timeline and its effects.
  Rejected playback stops the previous timeline. A host should check the
  returned boolean before stepping. Explicit clip tails that exceed the
  timeline produce spec warnings by default. Opt into strict_clip_bounds
  for rejection. Generated durations require loading the character clips.
- This schedules contact events. It does not solve sword reach, foot
  locking, mid-combo target changes or automatic camera obstruction.

Run the offline check from the repository root, then run
`res://tests/multistage_check.gd` headlessly in the sample project.

```sh
.venv/bin/python scripts/qa/move_dependencies.py \
  project/samples/choreography/marker_combo_4v4.yaml \
  --default-bundle project/samples/compiled/characters/vroid_male \
  --style left_1=light_quick
```

The sample contact ticks are 32, 57 and 91 for light_quick, and 44, 90
and 143 for heavy_deliberate. Recheck after regenerating motions. The
Android review tool accepts --battle --combo for the 210-tick light
variant. Supply a second bundle with the three light moves. The tool
packs the sample sword, writes the observed hit ticks to metrics.json and
captures the three contact frames. Analyze the trace with
`scripts/qa/trace_report.py metrics.json`. Frame time includes presentation.

## Aerial contact and return

The marker combo now opts into a contact adjustment. Timing still comes
from the generated animation. Add these fields to an individual move.

```yaml
aim_blade: target
jump_height: 0.46
jump_pose: 0.92
```

- aim_blade accepts a live actor role or slot. It requires a weapon with blade_base and blade_tip sockets. The stage uses the target's
  chest anchor, finds a point on the blade at the same radial distance
  from the shoulder and rotates the upper arm toward it. The adjustment
  eases in and out within seven ticks of contact and caps at 56 degrees.
  This describes one-handed use. For a hand-driven two-handed blade,
  rotate at the primary wrist, let grip IK re-seat both hands, then correct
  residual error once within a shared 75 degree budget. Forearm-driven
  two-handed grips skip aiming. The same adjustment runs for
  ribbon samples. Outside reach or the angle limit a residual miss is
  expected. This is animation alignment only. Gameplay remains host-owned.
- jump_height adds a parabolic vertical offset in metres from the stage
  start to contact, releasing foot locks in flight. Its apex is relative
  to the clip root. Use a nonnegative value. An omitted value leaves the
  existing trajectory intact.
- jump_pose is a strength from 0 to 1, default 0. With positive height,
  it reserves up to 16% of the wind-up for a crouch, tucks the left
  knee and trails the right foot, then compresses over at most ten
  recovery ticks. The added rotations vanish at contact. For restrictive
  clothing pass `{"jump_pose_limits":{"left_1":0.10}}` in playback options.
  Values cap individual slots without changing hit markers or jump height.
  Zero keeps the original parabolic lift. Test each outfit in motion.
- Set reset_root to true in the return block to remove residual root
  travel during the return. The host must continue stepping past completion
  through the return duration to observe the final position.
- Dash afterimages emit on state-relative ticks 2, 5 and 8 if the dash is
  still active. Each lasts six ticks. Evade and return emit at tick 2.

### Reproduce a contact review

Run project/tests/contact_review.gd through headless Redot with six
arguments after -- in this order. Supply an output JSON, the marker combo
YAML, a caster bundle with generated moves, a target bundle, the sword
bundle and light_quick or heavy_deliberate. An optional seventh argument
caps jump_pose on left_1. Use anime_greatsword_2h to check offhand grip
error below 5 mm at each hit. This sample-specific test
requires three hits, a worst blade segment to chest distance below 5 cm,
a root apex above 30 cm, two overlapping dash ghosts at most with the
first at tick 2, and return and reverse-seek errors below 1 mm. It records
bone transforms at each wind-up midpoint and hit. Actor return error
measures root position only. Check sliding feet separately.

A debug profile on a Galaxy S20 covers ticks 0–209 of the
light combo. Two measurements peaked at 122 draws, down from 132. Both
p95 frame times exceeded the 41.67 ms study target. The return correction
was verified in headless playback after this mobile export.

In those two 210-frame traces, 16 and 22 frames exceeded 41.67 ms.
No slow tick repeated between runs. Median step times among slow frames
were 10.13 and 9.77 ms versus 12.35 and 11.57 ms overall. The interval
includes waiting for frame_post_draw. It cannot isolate GPU cost or
display scheduling. Compare controlled frame pacing settings on device
before changing another effect to address the tail.

### Six-body range check

Use the same three generated moves for the petite, average and bulky
variants of both humanoid bases. Keep the target, approach and chest
anchor fixed. Run the contact review with both fighting styles and both
swords for each body. The local release study measured 72 contacts across
24 runs. The worst one-handed miss was 19.72 mm on the petite male heavy
strike. Greatsword edge and offhand errors stayed below 1 mm at contact.
This tests retargeting a shared move set. Repeat with independently
generated moves and moving targets before generalizing the result.

### Host asset paths

Supply `motions_root` for clip IDs and `weapons_root` for weapon switches
on each play. A local sample folder is used only if present and the option
is omitted. Paths from a previous play are never inherited. A missing
motion clip fails playback before equipment or formation changes and
clears the timeline. A generated move resolves from its actor bundle.

### Redirecting a strike during a combo

Use the same formation slot for a move's `aim_blade` and its hit's `target`
to strike a different actor without changing the primary target role.
For example, the second move can use these fields.

```yaml
aim_blade: right_1
hits:
  - {at: contact, target: right_1, hit_index: 2}
```

Key the moving opponent on the pose track using that slot. Read the hit
position from the signal at contact. A batched call to `step_tick` can
advance beyond the hit before returning. Use `seek_tick` to review the
contact pose silently. The multistage regression tests a switch from
right_0 to right_1 and back. This verifies event targeting and replay.
Travel into reach still needs to be authored.

## A signature attack from drawn key poses

`lumina-compile draw-attack` does all of this from one recipe: see [Making a hero's attack](MAKING_ATTACKS.md). What follows is how it
works, for changing the command or doing a step by hand.

For a hero's own attack, the art can set the poses and a motion model can fill in between them:

1. **Draw three key poses** with the hero's own image model: the gather, the strike, the finish. Side view, facing right,
   whole body, both hands and feet in sight, no effects, the same weapon in each.
2. **Read them in 3D** (SAM 3D Body reads anime drawings well, joints hidden by a coat included).
3. **Fit the motion model's skeleton** to the limb directions. Level the floor by turning the legs only; turning the whole
   body lowers a drawn arm. Take the gaze from ears to eyes: ears to nose points at the floor.
4. **Let the motion model move between them** (Kimodo, full-body constraints at the key frames, the hero's own stance first
   and last), make several takes, and pick the one with the cleanest recovery.
5. **Import the BVH** with `lumina-compile motion` and `rest: t_pose` in its manifest. The file rests in a plain T-pose, so its
   rotations are used as they are: wrists, forearm twist and a level head come through. Leave `rest` out for other sources.
6. **Time it in the choreography**, not in the clip: `speed_curve` gathers slowly, hangs, and covers the strike in 3 to 5 ticks.
   Reach the strike pose a tick or two before the hit, so that hitstop freezes on it. Ease the actor's `open` toward 0 for the
   strike, or its turn toward the camera hides the reach.
7. **Film it** with `project/tests/attack.gd`; it prints the distance from blade to chest on each hit. Set `gap` from that.

**Several short cuts beat one long one.** A pose that is strong as a drawing can be stiff in the round: if the gather already
stands in the lunge, only the arm is left to move. Draw a gather and a strike that differ in height, twist and which leg carries
the weight. Give each cut its own clip that starts from the hero's stance (so heights are true), enter it at the gather with
`from` and `root_from: clip`, and hide the joins: `burn`, a `step` to a new `root` and `turn`, `burn` back. Hit on the tick the
blade passes the chest (`attack.gd --measure` prints the distance every tick), not on the drawn end pose.

Both models run outside Lumina and are optional. Record the licence of what they made in the motion's manifest.
