# From drawings to a creature that moves

An animal or monster on four legs, made with open tools. The example is Skarn (`project/samples/demo/skarn`). What went wrong on the way, with pictures: [failures](../project/samples/demo/FAILURES.md).

```sh
lumina-compile draw-art art.yaml --out art --config generators.yaml            # only without artwork: choose a profile, then --front N
lumina-compile draw-creature body.yaml --out body --config generators.yaml     # sculpt, find the bones, paint: 5 to 10 minutes
lumina-compile creature creature.yaml --out bundle                             # for the engine
lumina-compile animate-creature skarn.beast.yaml --character bundle            # movement
lumina-compile stage-ultimate hunt.ultimate.yaml --motions bundle/moves --out play   # camera and hits, as for a hero
```

## Body

- The sculptor sees **one** picture. Give it a three-quarter view with every foot visible and apart (`art.quarter`).
- Look at `review.png`, and read the log: how far each try covers the drawn outlines, how much of the weights was taken off, how well each painting fits its shape. Below 85 % look at that painting.
- `creature` prints what it understood: `quadruped, leg_bl, leg_br, leg_fl, leg_fr, tail`. If it says anything else, stop there. Nothing built on a misread body can be right.

- **A mouth.** After the first run open `paint_left_*.png`, write down where the lips run (pixels, snout to corner) as `mouth: {line: [[60, 495], ..., [198, 471]]}` and run it again. It takes seconds, and the engine finds the new `jaw` by itself.

## Movement

Write what the animal **does**, not poses. `stand`, `walk`, `roar`, `pounce`, `claw`, `bite`, `spin` (once round, the tail strikes), `stagger`, one after the other without a seam:

```yaml
version: 1
id: skarn_hunt
acts:
- {do: stand, seconds: 0.8}
- {do: walk, by: 0.75, speed: 0.75}      # metres; minus walks backwards
- {do: pounce, by: 0.95, high: 0.32}
```

- **One continuous clip, seen by several cameras.** Separate moves that each start and end in a pose are what makes a creature jump.
- **It never glides.** To get somewhere it walks or leaps. Paws stand still until they are lifted.
- **It is heavy.** `heavy: 0.9`. Real gravity looks weightless from a battle camera.
- **It faces its enemy.** Waiting people are turned 42 degrees toward the camera. An animal three metres long then looks past everybody: `opened: 8`.
- **Measure from the hips and remember the nose.** Skarn's nose is about 1.3 m ahead of his hips, so his hips start 5.0 m before the target for 1.9 m of way.
- The line printed for each clip tells whether it is worth looking at: sharpest turn of a bone in a frame, how much tail and spine move, how far a standing paw slides.

| | First version, sent back: "very stiff and jumpy" | Now |
|---|---|---|
| Sharpest turn of a bone in one frame | 81 degrees | 35, a quick paw in the air |
| Tail | still in 8 of 9 moves | never still |
| To the target | glided | 1 stride, then a leap |
| Stands | 42 degrees off his enemy | 8 |

The older `generate-moves` recipes (`creature_*.move.yaml`) still work for any body and are fine for a crowd in the background.

## Force

A blow is felt through what happens round it. Skarn's hunt has, for every hit: a freeze (`hitstop` 7 to 12 ticks), a shake that is larger the heavier the blow, speed lines a few ticks before it, the world darkened to half, and an effect of his own element.
Pin what bursts to the one who is hit (`at: target.chest`) and what follows the body to the one who moves (`at: caster.root`): measured from the wrong one, a burst lands a metre off. The largest blow comes last, and only that one throws the target down.

## Not there yet

Turning part of the way, running, falling and dying, and any body that does not stand on four legs: wings, snakes and spiders still use the older moves.
