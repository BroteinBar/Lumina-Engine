# Demonstration characters

All five are made and accepted (28 December 2026). This page says why these five, what each had to prove and what "finished" means, for whoever adds a sixth.

Lumina belongs to no game. Its handbook must therefore teach with characters that everybody may have. These five are original, made for Lumina, and meant to be given away with everything they were made from.
Characters of a game that uses Lumina belong in that game's own repository.

**What counts, in this order:** it can be made again; it is written down; it looks good; there are five of them. Two finished and documented characters are worth more than five half-made ones.

## The five, in the order they are made

The order follows what the engine has already proven, so that the first ones come out whole.

| | Character | Shows | Proven already | New, may fail |
|---|---|---|---|---|
| 1 | **Dual-wielding fighter** (Ilka) | layered clothing, fitted gloves, a pair of weapons, rapid attacks | grown clothes, pairs, attacks in words | a face kept alike **without a trained LoRA**; quick cuts in plain sight, without vanishing |
| 2 | **Mage** (Odalys) | long hair, oversized accessories, flowing clothing, a projectile | long hair, hat, a thrown effect | a closed long robe over moving legs |
| 3 | **Winged or robed character** (Ivo) | overlapping garments, cape, wings, secondary motion | a cape as a `piece`, springs | wings: bones, folding, their own movement |
| 4 | **Armored warrior** (Dunstan) | rigid armor, articulated joints, a heavy weapon, grounded movement | shoulder cap, manner `heavy` | breastplate, arm and leg plates that never bend or cut into each other |
| 5 | **Nonhuman creature** (Skarn) | other anatomy, locomotion and attack | `creature` compiles any skinned body; bite, pounce, claw, tail moves | a body of our own: sculpted and rigged with open tools |

## A picture is required

Lumina makes a character *from a drawing*. Every step compares its result with it, so without one there is nothing to be true to. The handbook says so on its first page, with three ways to get one:

1. Use one of these five; their pictures are published with the samples.
2. Bring your own: front (both whole arms visible, held away from the body), back, side and face.
3. Have them drawn from words: `lumina-compile draw-art` (`compiler/lumina_compiler/reference_art.py`).

You already have a finished 3D model? [Bring your own](BRING_YOUR_OWN_MODEL.md).

## How much graphics memory

The handbook [has a table](HANDBOOK.md#can-my-graphics-card-run-it): every step, the open model it uses, the memory it was **measured** to use, and the smallest card it was made to run on. One step at a time, because no two models have to be loaded together.
Measured, not copied from model pages.

## Rules for all five

- **Original.** No name, outfit or pose of an existing character, and no artist's or franchise's name in a prompt. Compare the finished drawing with characters of well known games.
- **Free to pass on.** Base bodies only from files marked CC0 (see `project/samples/raw/README.md`); shapes from TripoSG, never from Hunyuan3D; no Mixamo movement. The licence of every ingredient is in `project/samples/raw/README.md` and in the recipes.
- **No trained LoRA needed.** Whoever downloads Lumina has none. If a character cannot be kept alike without one, that is a result to record.
- **Every path is relative**, and every number that decided the result is in the recipe, not on a command line.

## What each folder keeps

`project/samples/demo/<name>/`

| File | Content |
|---|---|
| `art/prompts.json` | every prompt with model, settings and seed |
| `art/` | the source drawings that were picked |
| recipes | body, clothes, hair, weapon, plan, attack, staging, pack |
| `picked/` | where there is one: drawings that cannot be made again exactly |
| `FAILURES.md` (one for all, in `demo/`) | at least three each: a picture of what went wrong, the measured cause, the correction, the picture after it |

## Finished means

1. Made again from nothing in an empty folder and compared; what came out different is stated.
2. One attack, an idle, a packed file that opens in an empty project.
3. A film, looked at in full size, and a person's yes.
4. Its lessons are in the handbook.

## Where it stands

| Character | Attack | Accepted | Packed file tried in an empty project | Made again from nothing |
|---|---|---|---|---|
| Ilka | Crosswind | 26 December | 28 December: enters, plays, hits | in progress |
| Skarn | the hunt | 26 December | 28 December: enters, plays, hits | 28 December: all of it, a close match |
| Ivo | First Gale | 28 December | 28 December: enters, plays, hits | 28 December: portrait, clothes and hair; the poses are written by hand |
| Odalys | Noonbell | 28 December | 28 December: enters, plays, hits | 28 December: hair and the last build; not the attack |
| Dunstan | Faultline | 28 December | 28 December: enters, plays, hits | not yet |

How to make each: [REBUILD.md](../project/samples/demo/REBUILD.md).

## After the five

- **Falling down and getting up.** Everyone who is hit shares one fall and one way of getting up, and both look poor. Seen in Skarn's film, true for every fight. One repair helps all.
- **Creatures from sentences.** See the handbook, "In development".
