# Making a hero's attack

`lumina-compile draw-attack` turns one short recipe into a playable skill. It draws the poses, reads them in 3D, moves between
them, places the hero so the blade connects, and writes the timing, camera, hits and effects. Any person or model that can
write the recipe can make an attack. Start from `project/samples/skills/three_cuts.attack.yaml`.

    lumina-compile draw-attack my.attack.yaml --out work/my --config generators.yaml --lora my_hero.safetensors --trigger "my hero"

## Plan first

Before the recipe, write a plan and have it checked. It costs a minute; a skill that was not thought through costs a day. Copy `project/samples/skills/leap_and_slam.plan.yaml`.

    lumina-compile check-plan my.plan.yaml                                        # the plan
    lumina-compile check-plan my.plan.yaml --play new.yaml --before old.yaml      # later: is the new version poorer than the one it replaces?

Watch an accepted skill at full speed first and write down what it teaches. Then tell yours beat by beat. For every beat say **what pushes the body**: a foot, gravity, or the momentum of the beat
before. "He leaps back" is not a beat; "front foot pushes, one hop, lands on bent knees" is. The check knows when a chest is turned one way and the sword arm is on the other side, when a
body sets off at full speed from standing, when a leap has no landing, when nothing ever stops, and when one camera films it all. **Show the plan to whoever judges the result, and wait for a yes.**

When a version is sent back, change what was named and keep the rest. A version for judging never has less camera or fewer effects than the last one.

### Movement from prompts

The movement model learned from 700 hours of recorded people, fighting for games among them. **Told in words and left alone it moves with weight; pinned to many drawn poses it becomes a puppet.** Use prompts for
everything that steps, turns, leaps or swings, and drawn poses only for what a sentence cannot say.

    moves:
      double:
        said:                                     # [seconds, one sentence], beat by beat
          - [1.5, "An angry person charges forward and swings a big sword with full force."]
          - [1.0, "A person spins around with a sword and crouches low."]
          - [1.8, "A person leaps high into the air and chops down hard with both hands."]
        swings: auto                              # finds the blows and hangs the blade on the arm

**Better: beat by beat.** Give each beat a `kind` and several sentences. Many takes are made of one beat, the best is kept, and the next starts from its last frames:

    moves:
      double:
        manner: heavy                             # or light; left out, neither is preferred
        said:
          - {name: cut, kind: blow, seconds: 1.5, to: [0.1, 0.8], facing: [[0, -45], [1.45, -20]], keep: 0.2, takes: 36, say: ["An angry heavy man charges forward and swings a huge sword with his whole body."]}
          - {name: round, kind: load, seconds: 1.0, to: [0.12, 1.1], facing: [[0.25, 110], [0.55, 220], [0.95, 350]], say: ["A heavy man stomps around in a full turn, dragging a huge sword."]}

| Field | What it says |
|---|---|
| `kind` | `blow`, `load` (gathering, turning), `leap`, `hold`, `exit` (springing away), `walk` (an even pace, feet that stay where they stand, an upright back; give it about a second for every 0.8 metres and half a second for a turn, or he shuffles): what a good take of it is |
| `to` | where the hips end, `[to his left, ahead]` in metres from the start |
| `facing` | `[[second, degrees], ...]`, plus to his left. A fighter stands **side-on**: begin at about -45 for a right hand. Three waypoints lead him through a full turn |
| `rising` | for a blow: metres the hand should climb through it (1.2 is from the hips to over the head). Without it the score takes any direction |
| `hand_at` | `[ahead, up]` of the hips, in metres: where the weapon hand should stay in the second half of the beat. `[0.3, 0.6]` is aloft, `[0.45, 0.1]` leaning on a sword |
| `together` | metres the two hands may be apart: 0.3 for a blow with both hands on the grip. Without it the arms fly open and the blow looks like one hand's |
| `narrow` | metres the feet may land apart sideways: 0.18 for a walk. Without it a walk out of a fighting stance waddles |
| `stands` | how high the hips are at the end, in metres: 0.85 is up on his feet, 0.5 on one knee. Without it "gets up and walks" may stay a crouch |
| `keep` | cut the beat off so many seconds after the blow: the next one catches the body while it still turns |

**An extra attack is an ending of its own**, not the same animation again. Make the longer version first, then let the shorter one branch off it, so that both share every frame up to there:

      single:
        after: {move: double, second: 2.2}        # leaves the other move here; its own beats follow
        said: [{name: retreat, kind: exit, seconds: 1.5, to: [0, 0], say: ["A person jumps high backward and lands on both feet with bent knees."]}]

In the staging put the shared scenes in `scenes` and the rest in `endings`. Give every hit its part of the damage: `hit: {t: 10, share: 0.5, attack: 1}`; each attack's shares add up to 1, and the extra attack
is `attack: 2` with a whole of its own. Look for hits the movement already contains: a sword dragged round had swept through her shins long before anybody counted it.

`blade` beside `swings` says outright where the blade points for part of the move. The same recipe and seed give the same movement again, so a finished attack can be made anew from its recipe alone.

**An idle of his own, and a step into it.** Blending from a landing into a stance with other foot places looks like sliding. Let him wait in the stance he strikes from: the first frame of his own attack.

      idle:
        said: [{name: wait, kind: hold, seconds: 3.6, to: [0, 0], begins: {move: double, turned: 42}, loop: true, takes: 30, say: ["A cocky brawler stands in a loose wide stance, swaying from foot to foot."]}]
      double_ready:
        after: {move: double}                     # from its very end
        said: [{name: ready, kind: hold, seconds: 0.9, into: {move: double}, say: ["A person takes a small step into a wide fighting stance."]}]

`begins` waits in the first frames of that move, `turned` toward the camera as waiting heroes are; `loop` brings it back to them. `into` ends in them. Copy the idle's clip into the hero's bundle as
`moves/<idle>__<style>.lumina_motion.json`. In the staging play the clip up to its frame count minus 4, then `caster: {idle: exact}`: from there on he *is* in his idle, without any blending.
**A body with a long neck.** `hero: {stance: …, bends: 30}` lets no movement bend the back farther forward than that, spine and chest together, and brings the eyes ahead. Movements for hunched creatures bend 60 to 70 degrees, and a long neck goes on with that curve until the head hangs at the knees.

Asked in words alone for "a wide stance" the model gives a man standing upright: a stance is one of the few things a sentence cannot say.

**Say who does it, not only what.** A brawler's first take moved "like a ballerina, not a reckless swordsman", because every sentence said "a person" and takes were chosen for speed. "An angry heavy man", "a
drunk man staggers" and `manner: heavy` (wide along the fight, low, leaning, on his soles) made him a brawler. Decide the manner in the plan: rapier or tavern bench?

- Begin with who it is ("A person", "An angry person", "A videogame warrior"). One or two actions to a sentence. Every sentence stands by itself: "then he stops" means nothing to it.
- The words decide more than one expects: "jumps forward and slams" never left the ground in 6 takes, "leaps high into the air" did in 5 of 6.
- Takes differ widely. Ask for many (`--takes 12`); the liveliest one that still moves like a body is taken, and `<move>.takes.json` shows the numbers.
- What it makes belongs to whoever made it: the model's licence allows commercial use and claims no ownership of its output. Recordings from a shop (Mixamo) may be used in a game but not given away, so they
  serve here only as a yardstick: standing starts at 0.2 to 0.6 m/s, chests that turn 60 to 190 degrees in a blow.

## Steps

1. **Read the skill's name and what it does.** The attack must look like its name. Write one sentence of what the player sees.
   Basic attacks may have two to four beats; about 3 seconds is long for one.
2. **Write the recipe** (below) and run the command.
3. **Look at `review.png`** in the work folder: the drawings, then the movement as stick figures. A bad drawing makes bad
   movement. Delete `pose_<name>.png` to have it drawn again, copy a better `pose_<name>_try2.png` over it, or put in your own.
   Only what changed is made again. Changing beats alone takes seconds.
4. **Film it** with `project/tests/attack.gd` (`--play skill.yaml --motions motions`). It prints how far the blade was from the
   target's chest on every hit; under about 0.6 m reads as a hit.
   The movement models need about 16 GB of main memory for themselves. On a smaller machine add `--poses-only`, look at the pictures, stop ComfyUI and run the command again without it.
5. Change the beats, not `skill.yaml`: the command writes that file anew each time.

## The recipe

| Part | What to write |
|---|---|
| `hero.stance` | a full-body picture of the hero standing; `turned` is how far they are turned to the picture's right |
| `weapon` | `words` for the drawings, `length` in metres, `hand` |
| `look` | a file saying which effects show at `vanish`, `appear`, `dash`, `blade`, `cut`, `wound` and `finish` |
| `poses` | a name and words for each. `{gaze: as_drawn, words: ...}` when the hero should look somewhere other than ahead |
| `moves` | `gather` and `strike` poses, or one pose to `hold`; `words` for the movement; `gather_up` / `strike_up` metres off the ground |
| `beats` | in order: `do: cut` with a move, last `do: finish` with a held pose |

A cut can say `from: front` or `behind`, `through: true` (runs past the target), `swing: across`, `up`, `down` or `thrust`, and if
the chosen numbers are wrong: `gather`, `strike`, `after` (ticks, 60 a second), `gap`, `depth` (metres), `hitstop`, `strength`, `knockback`.
With a pair of weapons (`pair: true`), `hand: right`, `left` or `both` says which cuts: fire follows that blade, and a left-handed cut
is the drawn one mirrored, so it needs no new pictures. For the finish the second blade is put away, unless `free_hand: false`.

A finish can say `turn` (degrees; 180 = back to the target), `wait` (ticks before it goes off) and `after`.

### Walking up and hitting someone with a long weapon

A hero who vanishes between cuts never shows a step. One who stays in sight needs feet, weight and an arm that does the work. Write the whole attack as **one** `sequence`,
from the stance and back into it: clips glued together snap at the seam. Steps may say each thing by name:

    moves:
      double:
        back: 0.5                               # seconds from the last pose into the stance
        sequence:
          - {pose: step_in,     at: 0.43, forward: 0.88, aside: 0.55, weight: 0.6, turn: [35, 45]}
          - {pose: wind_one,    at: 0.75, hold: 0.13, plant: left, weight: 0.15, turn: [60, 95]}
          - {pose: contact_one, at: 1.03, plant: left, weight: 0.6, turn: [10, 0]}
          - {pose: cut_one,     at: 1.20, hold: 0.13, plant: left, weight: 0.85, turn: [-15, -65]}
        swings: [{wind: 0.88, hit: 1.03, done: 1.25}]
        two_hands: [[0, 0], [1.38, 0], [1.56, 1]]        # the second hand's part, 0 to 1, by the second

| Field | What it says |
|---|---|
| `forward`, `aside` | where the hips are, metres from the start; `aside` is to his own left. A right hand swings past her on his right: 0.4 to 0.6 aside brings the blade back to the middle |
| `plant` | this foot stays where the pose before left it (instead of `forward` and `aside`) |
| `weight` | 0 over the back foot, 1 over the front one. As far as the legs reach |
| `turn` | hips and chest in degrees: plus with the right shoulder back, minus with it in front. The chest turns further than the hips, which lead by themselves |
| `up` | metres off the ground: a leap |
| `swings` | when the arm is furthest back, when the blow lands, when the blade has come to rest. **The arm swings the blade**: it trails behind, and is let go at the blow |

**A blow is three poses: wind-up, contact, follow-through.** Without the contact pose the arm drops from back to front past the body and never reaches for the enemy. In the
contact pose the arm is straight, at shoulder height, weapon in line with it. **A leap needs a crouch before it**, and a way home worth seeing: a spring back and a low landing, not a walk.

Wind-up drawings: a right-handed hero facing right opens his chest **to us**. Say so. If you see his back, the drawing has put the weapon in the other hand.

Recorded blows by people (16 clips, measured, 11 without a full spin): hips turn 35 to 130 degrees, chest 60 to 190, chest against hips 25 to 120; the fast part of the hand's way lasts 0.17 to 0.45 s.
Poses read from side views have about half of that turn: `turn` gives it back.

### A heavy weapon set down, and a wait that only breathes

Seconds count from the start of the move; between two entries everything changes smoothly. All of it needs `two_hands`, except `leans` and `breathes`.

| Field | What it says |
|---|---|
| `faces: [[second, [left, up, ahead], sure]]` | where the front of the head looks. `blade` says only where the shaft points, and the head rolls about it as the forearm happens to lie: say it for every stretch in which a hammer is carried and not swung |
| `grip_at: [[second, [left, up, ahead], sure]]` | where the first hand holds it, metres from the floor between his feet at that second. It stays there when his feet step on. With a `heavy_head` the height is raised by itself to what the head needs, also while it tips over its corner |
| `hands_apart: [[second, metres]]` | how far apart the hands are on the shaft |
| `fists_turned: [[second, right, left]]` | 0 thumbs toward the head, as in a swing; 1 thumbs up on a hammer that stands on its head. Turn one after the other, a quarter of a second each, so that one hand always has it |
| `leans: [[second, degrees]]` | how far his hips tip forward, from the first entry to the last. The feet stay |
| `breathes: 4` | for a wait: its first frame, held, with the chest opening by so many degrees |

The attack begins and ends in the idle's hold, so all three are written to agree: `blade`, `faces`, `grip_at`, `hands_apart` and `fists_turned` at both ends of the attack and in the idle. An idle that `begins` turned (`turned: 42`)
is told from the turned body: a place `[l, u, a]` of the attack is `[l cos t + a sin t, u, a cos t - l sin t]` there. In the staging end on `idle: planted`; the hammer stays where it stands while he goes over into the idle.
`attack.gd --measure` prints where the front looks, where the shaft points and where the grip is, tick by tick. Example: `project/samples/demo/dunstan/faultline.attack.yaml`.

In a fresh checkout run `redot --headless --path project --import --quit` once first (`redot`: the path of your Redot or Godot program).

Then check it, without a display:

    redot --headless --path project --script res://tests/attack.gd -- --bundle ... --target ... --weapon ... --play play.yaml --motions DIR --steps steps.json
    lumina-compile check-footwork steps.json

It warns about feet that jump or skate, a body that snaps, weight and chest that stay put, and wrists bent too far. Zero warnings is where judging starts, not where it ends: **watch it at full size and full speed.**

### Staying in sight: `do: perform`

For a spell, a throw or a joke, use one beat, `do: perform`, with a move that has a `sequence`: `[pose, second it is reached, seconds held,
metres off the ground]`. The hero moves through all of them without a break, from their stance and back. Start from `tossed_spark.attack.yaml`.
When the last pose of a `sequence` has been held, the hero eases into their own idle (`settle_from` in the timeline): the arms go straight
to where the idle has them. Let the last pose lead there; a hand that ends by the hat stays by the hat.

`cues` make things happen `at` a pose or a second, shifted by `plus` ticks: `show` an event of the look file `where` (an anchor);
`throw` one so it `lands` at a second, in `hops`; `hit`; `face` (`of: target` for the other fighter); `turn` toward us (90 = facing the
viewer; it swings the whole body, feet included, so not in the middle of a planted pose); `shake`. Do not call a field `on`: YAML reads that word as true.

**Aim at the enemy.** A hero stands half open to the viewer, and drawings are rarely straight ahead, so a throw that looks right from the left team's front place can go
at the camera from another. `heading: 50` says the movement was drawn to go 50 degrees to the hero's left; the stage then turns the whole body so that it goes at
the enemy, from any place on either team. `watch: 0.6` turns the head that much of the way to the enemy as well. Measure with every hero pack, all 32 pairings at once:

```sh
redot --headless --path project --script res://tests/aim_check.gd -- --pack=/full/path/hero.zip
```

It prints the average of head, chest and body in degrees from the enemy, and fails when the head is more than 20 off or the places differ by more than 15. The `heading` to
write is what the head says minus what the body says. In a timeline written by hand the same is the `aim` track: `{t, actor, share: 0..1, heading}`.

## What makes it good

- **Gather and strike must differ** in height, twist and which leg carries the weight. If the gather already stands in the lunge,
  only the arm moves and it looks stiff in 3D, however good the drawing.
- **Say where the limbs are**, one by one, and "seen exactly from the side". Name the hand that holds the weapon.
- **Eyes ahead.** Drawn faces drift toward the viewer. The command asks for a profile and aims the head forward by itself.
- **Plant the feet unless the attack travels.** Ask for the same stance, both feet flat, in every pose, and set `plant: right` (or `left`)
  on the move: that foot then never leaves its spot. Lifted feet in a spell look like flailing.
- **Let the hit land before the pose ends.** The reaction should come out of the cast, not out of a return to idle.
- **Vary the beats**: one side, the other side, above. Do not repeat a height or a direction.
- **End on a held pose** with attitude, and let the damage show there.

## Limits

Built for one-handed weapons and wands, single or in pairs, carried by the fighter on the left. Cuts join by vanishing (`burn`); cuts
in plain sight, one after another, still need their choreography written by hand. The models it calls are named in the generators file's `comfy:`
and `motion:` sections and run outside Lumina.

## Check the hands

A film at battle distance hides a broken wrist. Measure instead, without pictures:

```sh
redot --headless --path project --script res://tests/wrist_check.gd -- --bundle hero --target foe --weapon blade --play skill.yaml --motions motions
```

It prints how far each hand bends from its forearm and which way each palm faces. A hand on a weapon stays under about 40 degrees.
Above that, look at it up close. With `blade_follow: forearm` a one-handed weapon is held by a wrist that gives 30 degrees and a handle
that lies diagonally across the palm; the blade then points up to 30 degrees off the arm's line, which is as straight as a real hand can hold it.
A hand that rests on something (a hat, a hip) needs `palms` in its idle move, or its palm may face away.

## What the engine does and what you do

Counted on an ultimate of 16 scenes with two endings. Everything in the first column is a command or happens by itself while the skill plays.

| The engine | You |
|---|---|
| draws every pose from your words, three pictures each (`draw-attack --seeds 3`) | **choose the picture**: count the arms, compare wind-up and strike, copy the better `_try` over `pose_<name>.png` |
| turns pictures into movement and picks the cleanest of four takes | stop the image service first if both share a machine; when a take is good write `take: N` into the recipe, because a second run can prefer another one |
| makes falls and other reactions from words alone (`told`) | copy the clips you want into one folder for `stage-ultimate` |
| cuts, places, turns and lights the scenes, one play per ending (`stage-ultimate`) | **write the story, the scenes, the cameras and the timing**. This is most of the work, and the part no command does |
| heats the blades, sheds fire, burns lines into the floor, throws the target down, keeps cloth off the legs and eyes in their sockets | say so in the recipe: `heat`, `blades`, `line`, `reaction`, `look_at` |
| measures: blade to chest on every tick, wrists, clothes breaking through | **look**: single frames at full size at every hit, hold and close-up. Every fault a person noticed in this skill had passed the numbers of that day |
| plays Effekseer effects | write new ones as short layer lists (`fx_recipes/`) and compile them with the separate `effekseer-vfx` tool, or use the ones shipped |

Film and check, for any play:

```sh
A="--play skill.yaml --motions motions --bundle hero --target foe --weapon blade"
redot --path project --script res://tests/attack.gd -- $A --out film --every 1 --measure                  # every frame, and the blade's distance to the chest
redot --path project --script res://tests/attack.gd -- $A --out close --every 18 --close leftHand,rightHand,leftFoot,rightFoot   # seams from two sides
redot --headless --path project --script res://tests/wrist_check.gd   -- $A                               # wrists
redot --headless --path project --script res://tests/clothes_check.gd -- $A --out clothes && lumina-compile check-clothes clothes
ffmpeg -framerate 60 -pattern_type glob -i 'film/f_*.png' -c:v libx264 -pix_fmt yuv420p film.mp4
```

The order that worked: story in words, poses, choose pictures, movement, scenes, film, fix one thing, film again. Expect ten films or more. A change
to the scenes costs a minute; a new pose costs ten.

## An ultimate: scenes instead of beats

`draw-attack` places a simple attack by itself. An ultimate is directed, so you say who does what, where they stand and where the camera is:

```sh
lumina-compile draw-attack caster.attack.yaml --out work/caster      # clips of the caster
lumina-compile draw-attack target.attack.yaml --out work/target      # clips of the one it is done to, if they need their own
mkdir -p work/motions && cp work/caster/motions/* work/target/motions/* work/motions/
lumina-compile stage-ultimate two_endings.ultimate.yaml --motions work/motions --out work/ultimate          # one play per ending
```

Copy `project/samples/skills/two_endings.ultimate.yaml` (a small one with two endings) or `project/samples/demo/ilka/crosswind.ultimate.yaml` (a finished one) and change it.

1. **Write the story in six or seven short sentences first**, each with a length in seconds. Something small and close, a burst, a full stop, the one big
   thing, silence, what it costs, how it ends. The full stop before the big thing makes it big.
2. **List the poses the story needs** and make the clips. A cut clip has 44 frames: stance 0, gather 14 to 18, strike 25, rest 38. A held pose has 50, held from 20 to 46.
3. **Write one scene per camera cut.** `ticks` are 60 to the second.

| Field | What it says |
|---|---|
| `caster`, `target` | `clip` and `frames: [from, to]`; `curve: [[tick, frame], ...]` to linger and then snap; `at` and `to` in metres before (-) or beyond (+) the target, `over: [tick, tick]`; `depth` toward the viewer; `turn: 180` faces back; `vanish`, `appear` in ticks; `puff` (size of the fire they come and go in); `ghosts` (true, or the name of a thinner set in the look file), `smear` for speed; `turn: along` faces the way they move; `at` and `to` also take `[along, toward the viewer]` or `star.0` to `star.4`; `line: {what, until}` leaves their path on the floor until a named scene; `heat` and `heat_reach` for the blades (below); `blades_point: [[left, up, ahead], [left, up, ahead]]` says for this scene where the right and the left blade point; `blend` ticks into the clip; `idle: true` on the caster: from here to the end they ease into their own idle |
| `shot` | `follow` caster, target or world; `eye` and `aim` in metres from there (x along the fight, y up, z toward the viewer); `fov`, `roll`; `drift` moves it slowly; `blend` glides from the last shot instead of cutting; `lasts` keeps the drift going through the scenes that follow, which then give no shot |
| `show` | events of the look file: `what`, tick `t`, `at` an anchor, `turned`, `offset` |
| `blades` | `over: [tick, tick]` during which the blades burn, `hand: right`, `left` or both, `as: blade_calm` for a smaller fire of the look file |
| `hit` | tick `t`, `strength`, `hitstop`, `reaction` (`none` when the target's own clip shows it); the host puts its damage number there |
| `ink`, `flash`, `lines`, `shake`, `dim`, `face` | the drawn frame, a flash, speed lines, camera shake, how dark the world is, expressions |

4. **Endings.** `endings:` holds scenes that follow the same body, one play each. The host already knows who wins, so it picks the play that
   tells it: the target lives and the blades go dark, or falls and they light again. Give an ending to a skill whose result changes something.
   `short: true` writes one ending more, `short`, for counters and follow-ups: it opens on the scene of the first hit and keeps
   every hit and the way home. `short: {of: single, skip: [grin]}` leaves scenes out. Look at it once: it is cut by rule, not directed.
   **The way home.** A skill is written for two who stand 2.2 metres apart; in a full formation it can be more than five. The engine adds the rest
   close to his own place, in a few ticks: right for a run, a glide for a walk. `way: [[tick, 0..1], ...]` on the caster says how much of it lies
   behind him. Let it go to 0 while he is in the air, or in one tick on a camera cut in the middle of a stride. His last frame must be his exact
   place, for both teams: `depth` back to 0, and no drift to the side in the clip. Measure all pairs; two fighters alone do not show it.
5. **Film it, then look at single frames at full size**, above all the frame of every hit: does the blade reach the body, is a hand bent, do feet
   slide, is a face hidden? Then watch at speed for what drags. Changing the scenes takes seconds; the clips stay.

### Blades that glow

Fire stuck onto a blade looks cheap: the steel under it never changes. Change the steel first. `heat: [[tick, value], ...]` on the caster makes the
weapon itself glow: 0 cold, 0.3 dull red, 0.6 orange, 1 white; one number, or `[right hand, left hand]`. It glides between the ticks of a scene and holds
until a later scene says otherwise. `heat_reach` is how far up from the grip the heat has crept: `[[0, 0], [24, 1]]` lets it climb the blade behind a white
front. Then add what the steel does to the air: in the look file, `blade` holds a `slash_ribbon` with `style: fire`, torn off the edge while it swings, and `blade_calm` a few
falling sparks for when it is still. Let the heat tell the story (hotter with every cut, cold when it is spent), and give no other flame to the blade.

### The same skill in other colours

A variant of a hero, or another element, needs no second set of effects. Write a look file that starts from another one:

```yaml
version: 1
like: fire.look.yaml        # everything it says, unless this file says otherwise
recolor: {core: [0.85, 0.26, 1.7], body: [0.02, 0.004, 0.05], edge: [0.22, 0.03, 0.70], deep: [0.05, 0.008, 0.19], glow: 0.6}
```

and name it as the recipe's `look`. Effekseer effects, glowing blades, blade fire, burning ghosts, floor lines and a body burning away all follow;
shapes and timing stay. `core` is the hottest part, `body` what covers (smoke, thick flame), `edge` the burning rims and sparks, `deep` the last of
it. `glow` (0 to 2) is how much soft inner light to keep. Overlapping light washes out to white, so a deep colour wants a dark, saturated `core` and `edge`
and a `glow` of about 0.6. A black flame with a burning rim: `body` near black, a bright `edge`, `glow` 0.35. Near 0 the inside is only smoke.

One effect keeps its own colours with `recolor: false` on its entry in the look file, or gets its own with a `recolor` of its own. Effects with custom
materials are not recoloured. A different element still deserves its own shapes; a recolour is for the same hero in another light.
Samples: `looks/fire.look.yaml` and `looks/dusk.look.yaml`.

### The picture itself cut in two

`cut: {t: 30, ticks: 62, angle_deg: 13, draw_ticks: 4, hold: 12, open_ticks: 18, close_ticks: 7, slide: 0.075, gap: 0.007}` in a scene slices the whole picture:
a line runs across it, waits, and the two halves slide apart along it, then snap together. `through: [x, y]` is where the line passes (0 to 1 of the picture),
`slide` and `gap` are in picture heights, `color` and `glow_color` its look. Once in a skill, for the blow everything led to.

### Faces of one's own

`faces: {cruel: {mouth.fun.right: 1.0, mouth.fun.left: 0.45, brow.angry: 0.85, eye.angry: 0.6}}` in an ultimate or a look file names an expression; `face: [{t: 8, expression: cruel,
blend_ticks: 14}]` uses it like any other. Parts are `brow.`, `eye.`, `mouth.` and `teeth.` plus what the head can do (`angry`, `joy`, `fun`, `sorrow`, `surprised`, `close`, `up`, `down`
and more), each with `.left` or `.right` for one side alone. A part the head does not have is named in a warning together with those it has. Uneven sides make a
smirk or a doubt; the same on both sides looks like a mask.
`mouth.grin` is a wide grin through shut teeth, for a head compiled with `bake: {face_grin: true}`: the shapes a head comes with part the teeth with the lips, so clenched teeth cannot be mixed
from them. Not above 1.0, or the back teeth come through the cheeks. With it comes `eye.stare`: lids wide open round an iris that is large and whole. `eye.surprised`
opens the lids too but shrinks the iris, which is shock and never a threat. Look at the hero's drawn faces before mixing one: whether the brows go up or down decides if it is a frightened face or a threat.
Sides need a head compiled with `bake: {face_sides: true}`; any other head uses half of the whole part. Weights go to 1.6: past 1 an expression stops being polite. In the
same entries `shade: 0.8` lays a shadow over the upper face, out of which the eyes shine, and `eye_glow` (0 to 12) says how strongly the burning eye of a mask burns, and above 1.5 lights up anybody's irises; both
glide from one entry to the next. A mask gets such an eye with `burning:` (`vary-outfit`). A real eye behind a mask is hidden by the mask's edge as soon as the camera moves aside.

### Dark

`dim` darkens the sky and the floor only. `fighters_dim: 0.6` takes the day off the fighters too; `fighters_tint` is the light that is left on them and `fighters_rim` what shines
from behind. Eyes keep their light. `dim_over` is how many ticks it takes, `dim_tint` the colour of the dark. For night go to 0.97 or more: at 0.90 an orange sky is still brown.

### In the air

`lift: [[tick, metres], ...]` raises the caster or the target during a scene, together with `at` and `to`; `depth: [from, to]`, or `[[tick, metres], ...]`, moves toward the viewer, `ease: ease_in` gathers speed.
Give a thrown target a limp movement of its own (`air.attack.yaml`, made from words alone). The throw's camera goes lower with every hit.

`tilt: [[tick, degrees], ...]` tips the whole body forward about its hips: a diver seen from below looks as if standing until the body follows its path (about 45).

When a target is thrown or falls by a reaction (`knockdown`, `ko`), give it a standing clip in that scene: it is what the target returns to.

### Darkness, and a change of scene

Two scenes under the same sky read as one, however good the cut. Put something between them. An eclipse can go out (`goes_out: 13`, its last ticks) and burst alight again
(`flares: 7`, its first), and with `dim: 1.0`, `dim_tint: [0, 0, 0]`, `fighters_dim: 1.0` and black `fighters_tint` and `fighters_rim` nothing at all is seen but what burns:
a fighter with a burning eye is then two eyes in the dark (`eye_glow`). Give an `eclipse` one tick more than its scenes, or it is missing from the last picture.

When an ultimate feels rushed, more ticks everywhere seldom help. Leave the quick hits quick and let one blow land slowly, then wait a breath before the next big thing.

### Hands that must be somewhere exact

A pose read from a drawing guesses the arm it cannot see, so arms crossed on the chest come out beside each other. Say where the wrists are:
`hands_at: [[0.38, 0.14, 0.52], [-0.38, 0.02, 0.76]]` is [right, left], each [to the hero's left, up, ahead] of the middle of the shoulder line, in shoulder widths.
It holds for that scene, on any body, over any clip. With `blades_point` the weapons cross too.
`blades_point: [[right hand's], [left hand's]]` is a direction as **the stage** sees it, [to the left of somebody who faces the enemy, up, toward the enemy], and stays that way when the clip turns the hero
round. For a hero on the left, his left is away from the viewer: `[0, 0, 1]` is a blade seen at full length, `[1, 0, 0]` one seen from its end, which shows nothing.

Hands that travel, one along a blade or both to a hilt: give either of them times, `hands_at: [[0, [right], [left]], [30, [right], [left]]]`, in ticks of the scene. They glide from each to the next,
and until the first tick the movement has them. Begin where the movement had the hands, or they jump.

`feet_at` does the same for the ankles, from the hips, in leg lengths: `[[-0.12, -0.93, -0.28], [0.12, -0.90, -0.34]]` is two straight legs together, trailing a little behind.
Only for a body that touches nothing.

A dive at the viewer is seen along the body, head first: `turn: 90`, a `tilt` that lays the body on the line of sight, and `turn_head: 1.0` with `look_at: camera` in the
scene's `face`, which arches the back and lifts the face until he looks at us. Values glide between keys, so repeat `turn_head: 1.0` on the scene's last tick and set 0.0 on the next scene's first.
Keep the head on the line from the camera through what is behind him and he stays in the middle of it all the way (`--lean 1` prints where the head is in the picture).

Three things make it a dive and not a fall. The legs are hidden behind the body (`feet_at` straight down the body's line), so there is one compact shape. The way speeds up
instead of easing in: a short breath far off, the whole distance in about a dozen ticks, and at the end on over the camera into the cut. And the air shows it: an effect of the look file
that follows him (`follow: true`), long flames torn backward and streaks racing past, with `lines` and a widening lens (`zoom`) on top. Long shapes say fast; round puffs only say burning.

A face lifted all the way, square to us, looks as if it poses for a photograph while the body dives. `turn_head: 0.6` keeps the brow low, and he looks up from under it; with `shade: 1.0`,
angry brows and a closed smirk that is a hunter.

### A launch

A body that rises evenly floats. Hold still on the blow (`hitstop: 9`), then cover most of the way in the first few ticks and slow down only when nobody sees it:
`lift: [[7, 2.05], [8, 2.55], [10, 3.9], [12, 5.2], [15, 6.9], [19, 8.8]]`. A `dash` shown on the target leaves its trail.

### The same attack for a second hero

`lumina-compile restage-attack three_cuts.attack.yaml --work work/three_cuts --look looks/dusk.look.yaml --out skill.yaml` writes an attack you have already made in another look, with the same
movements. Nothing is drawn. A dark flame gives off little light, so give its look a deeper `backdrop_dim` (0.85) and a dark `backdrop_tint`, or it looks weak beside the original.

### One slant through a dive, a fall and a cut

They read as one stroke only when they lean the same way. `redot --headless ... attack.gd -- ... --lean 1` prints, tick by tick, how the hero's body and way lean in the
picture, counted like `screen_cut`'s `angle_deg` (90 upright, above 90 leaning like a backslash; add 180 and the line is drawn from the top down). `turn` and `tilt` move the body, `at`, `to` and `lift` the way.

A `cut` may outlast its scene. Its line lies over everything and it slices the blast as well, so no fire hides it closing: leave it open under the finishing blast and end it
exactly where the shot changes (`close_ticks: 0`), while the flames of the next shot still cover what was cut.

### What comes off

On a `ko` a fighter loses what was not held on to: a drawn outfit's `hat` drifts down, weapons slip from the hands, bounce and lie still, the eyes close. It needs nothing in the recipe. A
bundle's rig can name other things or none (`loose`, see `lumina_loose_things.gd`).

### An eclipse, a shadow, copies of oneself

Entries for a look file: `eclipse` (a disc over the sun, `place`, `size`, `cover_ticks`, 1 for a shot that cuts to it; put it where that shot looks), `decal` with
`style: shadow` and a `path`, and `doubles` (dark copies that rise from the floor; all at once, or each with its own `rise_at`, `strike_at`, `deg`, `lift`).

### Strokes that draw a shape

`star: 1.5` sets the radius of a five-pointed star round the target. Five scenes, `at: star.0, to: star.1` up to `at: star.4, to: star.0`, all with `turn: along`,
draw it in one line that starts and ends in front of the target. Every stroke passes 0.31 of the radius from the middle, so the radius decides whether the blade
reaches: 1.5 brought it to about half a metre. Give the first scene the only `shot`, from above (eye 2.5 m up) with `lasts`, or the shape cannot be read.

### Knocked down, or down for good

`hit: {reaction: knockdown, knockback: 0.4}` throws the target off its feet, leaves it on the ground a moment and lets it get up; `reaction: ko` is the
same fall without getting up. Use one of them for the blow the whole skill leads to: a flinch cannot carry a column of fire. Leave the target without a
`clip` from that scene on.

**Which hit throws back, and which one kills.** Every hit records how it is taken (`reaction`) and how far it pushes (`knockback`, 0 to 3). Mark the hit
the target may die of with `fatal: true`; without a mark it is the last one. A game that knows the target dies plays the skill with
`ko_slots: [right_0]`: on that hit death takes the place of the knockdown or the flinch and keeps its push. So a skill needs a second ending only
when the picture differs, not to let somebody die. A pack lists all of it per ending under `hits`.

Everyone shares the two falls in `project/addons/lumina/motions/`. A hero's own go in the bundle as
`moves/react_knockdown.lumina_motion.json` and `moves/react_death.lumina_motion.json`; `reactions.attack.yaml` shows how to make them from words alone
(`told: seconds`, no drawings). When the endings differ in how the target takes the last hit, that scene belongs in `endings`, not in `scenes`.

### Hands that meet

A clip keeps where the upper arms point but not how they are turned, which suits a wide swing. Hands that cross, meet or touch something then
miss each other: write `arms: whole` on that move, and `blades_point` in the scene if the blades must cross.

### What went wrong the first time

- **Eyes in a close-up.** `face: [{t: 0, look_at: forward}]`: looking at a target far below or aside pushes the iris into the corner of a narrow eye.
- **Look at the clothes in every pose, not standing.** `clothes_check.gd`, then `lumina-compile check-clothes DIR`, says how much of the trousers or shirt comes
  through the coat on every tick. A few cm2 is nothing; the first version of this skill had 92.

- **Time the hit by measuring.** `res://tests/attack.gd ... --measure --every 1` prints the blade's distance to the chest on every tick; put `hit` on the smallest
  number and the cut two ticks before it. Guessed by eye, they were one to four ticks off.
- **The frame without colour** keeps only black figures on white. Anything bright eats them: a glowing X removed the target's whole body. Show a thin plain
  white stroke during `ink` and the glowing one when colour returns. To hold the frame, give it a scene of its own (30 ticks) in which nothing moves.

- **Metres from the target, except `follow: world`**, which counts from the middle of the stage: the target stands at about x = 1.1.
- **Distance.** At 0.7 m two fighters are inside each other. About 1.0 for a cut, 1.9 for a wind-up. For a thrust stop at 0.9 for the ink frame, so the
  blade is through and both outlines can still be told apart; let the hero run past in the next scene.
- **Fire hides the acting.** Flames sized for a dash cover a face in a close-up. Hold still with `blade_calm`, and give quick cuts a `puff` of 0.45.
- **A wind-up must not look like its strike.** Compare the two drawings. Both `_try` pictures are kept; copy the better one over `pose_<name>.png` before the movement is made.
  Count the arms.
- **Give the target poses of its own**: guarding, torn open, slack, thrown by the blast. `reaction: none` on a hit whose clip already shows it, or the engine's own flinch bends the pose.
- **Both arms visible in a standing pose.** An arm the drawing hides is guessed, usually straight out.
- **Nobody hangs in the air.** End a scene when its fire ends.
- "Eyes ahead" is levelled by the command: drawn heads read 15 to 20 degrees too high. A pose with `gaze: as_drawn` keeps its head.

## Controls for special cases

Each was needed by one of the demonstration characters. Look here when the ordinary fields do not reach.

### Reproducing a demonstration

Keep the original art, selected model takes and recipes. Rebuild into a separate
folder with the standard compiler. Play the result in the stock player. A test
harness may measure and record. If a helper has to rewrite a mesh, change a
compiled clip or drive a bone during playback, label that result experimental.
Move the behavior into a documented engine control and replay it before using it
as evidence of a working demo. Report which generated inputs were reused.
See [the demo build notes](../project/samples/demo/REBUILD.md).

* In a draw-attack move, `pose_offsets` maps shoulder, arm or hand bones to
  `{degrees: [x, y, z], release: [start, end]}`. The vector direction is the
  parent-space rotation axis and its magnitude is degrees. It is applied before
  the sampled rotation. Without release it lasts the whole move. Release is a
  smooth fade to zero over inclusive source frames. Left-hand variants reflect
  the rotation. Check the new weapon path and hand contacts after every edit.
* In a final stage-ultimate scene, `caster.idle: planted` blends the actor's
  root, facing and foot targets over the same interval as the bones. Set a
  generated idle with feet and enable idle after action. Start the blend after
  landing, with both poses already close in foot position. It cannot turn two
  distant stances into a natural step. Other idles retain their usual blend.
* In a choreography pose, quote a key such as
  `"spring:wings_l_wings_l_bow": [0, 3, 23]` inside `bones`. Use the actual
  joint names from the bundle's spring chains. These are parent-relative Euler
  degrees in the same YXZ order as other pose keys. Keys persist between poses.
  Return driven joints to zero at the end. Unkeyed joints keep simulating.
  Check spelling against the bundle because a missing channel has no effect.


### Hand-led effects and action exits

For a held light, use a VFX entry such as
`{t: 12, type: hit_spark, style: disc, at: caster.rightHand, follow: true, offset: [0, 0.12, 0], duration: 30}`.
Use `leftHand` or `rightHand` on the actor. For a throw, start another disc at tick 42
with the same anchor and offset, omit `follow` and set `to: target.chest`.
Both `disc` and `crescent` take a duration of at least two ticks. The destination
is sampled at launch. Offsets at either end (`offset`, `to_offset`) and the
midpoint displacement (`arc`) are world-space vectors in metres. Omit the arc
for straight travel. Use `angle_deg` to turn the graphic in the camera plane.
Schedule damage separately. See Noonbell for the transfer and First Gale for
two staggered crescents arriving on one hit. Scrub the whole path for face
occlusion, camera cropping and costume penetration.

For a planted return, inspect at least a second beyond the action. The stock
attack runner accepts `--steps steps.json --after 60 --max-handoff-metres 0.02`
to fail on a jump larger than 2 cm in the hips, ankles or right hand across
the last action tick and the first subsequent tick. Pick a tolerance appropriate
to the motion. Review the full exit visually too.

### Keeping an impact readable

Use `hit_spark` with `style: slice_burst` to extend a cut in the camera
plane. Set `angle_deg` to the strike direction and tint each cut to match its
source. A second burst one tick later makes a crossing strike. Use
`style: radiance` for a flare with an expanding corona and radial sparks.
Both accept the travel controls above. A short stationary flare at the
ground can overlap a longer one travelling upward from that same point.
These are camera-facing graphics. Check the angle again with a reverse camera.

On `aoe_sigils`, `lock_on_hit: true` freezes each circle and its pillars at the
target's ground position on contact. The default follows the target throughout.
Use `default_impact: false` when the recipe supplies its own flash, spark and
shake. This leaves hit delivery, target reactions and hitstop unchanged.
Start the contact graphics at the sigil's start tick plus its hit_tick. Later
effects anchored to the actor will sample its recoiling position.

### Continuous gestures and spiral travel

On successive pose keys, use `ease: flow` to carry movement through the
intermediate poses. Bone rotations use spherical cubic interpolation and
root position and stance opening use cubic curves, weighted by key times.
Space the keys by the intended speed. Let the torso turn first, then let
the elbow and wrist finish at different times. Curves can overshoot between
poses. Inspect joints, feet and sleeves. Keep explicit holds for a hard stop.

For a travelling disc, use `spiral_turns: -1.35` with `to` in place of `arc`.
The sign sets the direction around world Z. The path starts at the sampled
hand, contracts by the golden ratio per quarter turn, then eases the remaining
radius to zero over the last 22 percent of flight. The engine reconstructs
the ribbon from the same path on each tick. Use up to three turns in either
direction. Allow extra space above the destination and check the camera from
the first quarter turn to the end of the trail.

For a continuous performance use named beats in `said` as in Crosswind
and Noonbell. Each new beat carries the last frames of the previous one
into generation. Check the selected hand path against the clothed actor
before timing the release. Compare sleeve length to the shoulder-to-wrist
distance on that body. Check a lifted arm and a relaxed arm from both sides.

An `aoe_sigils` entry can set `sunbeam: true` for vertical shafts with
moving highlights. Set `sustain_ticks` to the positive number of ticks
before fading. An explicit sustain reserves ten additional ticks to fade.
The original hold defaults to 18 ticks. Damage still fires once.
`knockback: 0` keeps the targets inside the circle: they flinch where they stand.

One light that goes from hand to sky to target is several `hit_spark` discs, one taking over from the other. Give each the size the last one had
(`scale_from`) and let it begin two ticks before the last one is over (a light is last seen two ticks before `t` + `duration`), or it blinks out. `scale_to: 0` lets the last one shrink away.

On a hand-launched spiral, set `gesture_radius: 0.29` to move an unarmed
caster's wrist through the light's angular phase. This optional radius is in
metres (positive, at most 0.6). The elbow solver blends in and out during
flight, retaining the motion clip's wrist rotation. The loop stays wider
than the shrinking light for readability. Designed for a side-on battle
camera in world XY. Check both sleeve clearance and the final downbeat.

### Planting feet through a grounded turn

When the stage moves or turns the actor independently of the generated
motion, inspect a recording from above. Run the stock attack runner with
`--steps /absolute/path/steps.json` and then `lumina-compile check-footwork
/absolute/path/steps.json`. A planted ankle can travel in a circle even when
it looks still from the main camera.

A `clips` entry may give `left_steps`, `right_steps` or both. Each row is
`[local_tick, forward_m, depth_m, lift_to_next_m]`. Local ticks start at 0,
increase strictly and follow the stage clock at 60 Hz independently of the
clip's speed curve. Forward points toward the opponent and positive depth
toward the neutral camera. Distances start at the actor's formation origin
and follow external displacements such as knockback. A missing side keeps
its motion data.

```yaml
left_steps: [[0, 0, -0.20, 0], [30, 0, -0.20, 0.13], [48, 0.48, -0.24, 0]]
```

Here the left boot stays put for 30 ticks, lifts 13 cm at tick 39 and
lands at tick 48. Horizontal travel eases at both ends. The final mark
holds until another clip takes over. Match marks across a clip boundary.
Zero lift between different locations gives a deliberate slide.
The leg solver still has finite reach and may lower the hips for a wide
stance, so recheck weapon contact. Use this for grounded steps. For jumps,
let the airborne movement drive the legs. See [Faultline](../project/samples/demo/dunstan/faultline.yaml).
