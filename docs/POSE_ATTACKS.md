# Attacks without a movement model

Two ways, both on the processor alone. Neither needs a graphics card for anything but looking.

| | You write | Good for | Example |
|---|---|---|---|
| **A move file** | where the blade or the fist goes; the engine finds the joints | ordinary cuts, kicks, thrusts, casts, idles and reactions, for many heroes at once | the files in `project/samples/moves` |
| **A list of poses** | the joints, at a few moments | a signature attack, wings, anything the movement model does not know | `project/samples/demo/first_poses.yaml`, then First Gale (`ivo/first_gale.yaml`) |

A sentence (`draw-attack`) still gives the most natural bodies for people. It needs Kimodo: see [SETUP](SETUP.md#graphics-card).

## A move file

```sh
lumina-compile generate-moves --character hero --profile ../../styles/light_quick.style.yaml --moves ../../moves/blade_horizontal_slash.move.yaml
```

`--character` is the compiled bundle: `knight/bundle` after an import. The paths are as seen from a folder in `project/samples/demo`.

The style file decides how *this* fighter does it: tempo, weight, stance. [MOTION_SYSTEM.md](MOTION_SYSTEM.md) explains both.

## A list of poses

Copy `project/samples/demo/first_poses.yaml`. It is one push of the hand in five poses, on any two-legged character:

| Tick | Pose | Why |
|---|---|---|
| 0 | as they wait | it starts from what is on the screen |
| 24 | gather: low, turned away, the hand drawn back | half of the time goes here: a blow without it has no weight |
| 38 | strike: hips, back, chest, then the arm | 14 ticks, `ease_in`: it gets faster until it lands |
| 58 | hold, still giving a little | 20 ticks to see it; a pose that stops dead looks cut out |
| 92 | back to the first pose | whatever is not put back to zero stays bent |

Sixty ticks are a second. The hit is at 40, in `events`, just after the arm arrives.

### Which way things turn

Degrees, `[x, y, z]`, from a body that stands with its arms straight out to the sides. **Only what changes has to be written: a bone keeps its last value until another pose names it.**

| Bone | x | y | z |
|---|---|---|---|
| `hips`, `spine`, `chest` | + leans forward | + brings the right shoulder forward, - the left | tilts sideways |
| `head` | + nods down | turns as above. Give it the opposite of what hips, spine and chest add up to, or they look away from the enemy | tilts sideways |
| `leftUpperLeg`, `rightUpperLeg` | **-** lifts the thigh forward, + back | | outwards or inwards |
| `leftLowerLeg`, `rightLowerLeg` | + bends the knee | | |
| `rightUpperArm` | | + swings it to the front (76 points at the enemy), - to the back | + lowers it: 72 hangs down, 0 is level |
| `rightLowerArm` | | + bends the elbow | |
| `leftUpperArm`, `leftLowerArm` | | the same with the sign turned round | the same: **-72** hangs down |
| `root` (metres) | towards the enemy | up | towards the camera |

`root` moves the whole body, in metres: `[0.1, -0.04, 0]` is ten centimetres forward and four down.
Bent knees need a lower `root`, or the feet leave the ground.

`ease` says how a pose is reached: `ease_in` for a blow, `ease_out` for a landing or a hold, `ease_in_out` for a gather or a return, `flow` for a curve through several poses without a stop at each, `linear` or `step` when a machine moves.

`open` (0 to 1) turns them from the enemy towards the camera. The first example leaves it alone.

### Springs

Wings, capes and tails can be posed too: `"spring:wings_l_wings_l_shoulder": [0, 19, 26]`. What is not named keeps swinging by itself. First Gale does its wing beat this way.

### Look at it

`SPARRING` is the compiled bundle of whoever stands opposite, with its whole path. It may be the same hero.

```sh
lumina-compile validate-choreography first_poses.yaml
$REDOT --path project --script res://tests/attack.gd -- --play "$PWD/first_poses.yaml" --bundle "$PWD/hero" --target "$SPARRING" --motions "$PWD" --out "$PWD/review" --every 2
```

Look at the pictures one by one, then as a film. In this order:

1. **Do they look at the enemy** in every pose?
2. **Do the feet stay?** A foot that slides needs its own angles, or a smaller `root`.
3. **Does the gather go the other way** than the blow?
4. **Is the arm late?** If hand and hips arrive together it looks like a door.
5. **Does the end meet the beginning?** A jump there shows in every fight.

It cannot walk up to somebody: feet that travel need steps. Use a dash (`project/samples/motions/dash_in`), or let what is thrown do the travelling.
