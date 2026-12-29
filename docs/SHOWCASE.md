# Showcase

Five characters, made with nothing but the commands in this repository. On the left what went in, a drawing; on the right what came out, **filmed in the engine while it ran**. No picture on this page was retouched.

All five are examples, and free for anybody to use in anything ([CC0](../project/samples/demo/LICENSE.md)). Finished and ready to play: [download them](https://github.com/BroteinBar/Lumina-Engine/releases).

**You can make every one of them yourself.** The drawings, recipes and prompts are in [`project/samples/demo`](../project/samples/demo), the commands in order are in [REBUILD.md](../project/samples/demo/REBUILD.md). The models that draw and sculpt do not
give the same result on every card, so expect the same character and not the same pixels. What went wrong on the way, with pictures, is in [FAILURES.md](../project/samples/demo/FAILURES.md).

## Ilka

![Ilka: the drawing, and the character in the engine](showcase/ilka_before_after.jpg)

**Shows:** layered clothes, bare arms, two curved blades.

![Ilka: Crosswind](showcase/ilka.webp)

**Crosswind** (wind): a rush in, a stab, two slices, a flip away and a leap that ends it. The movement was described in sentences, beat by beat. [Full film, 60 pictures a second](showcase/ilka.mp4) · [Recipes](../project/samples/demo/ilka)

## Odalys

![Odalys: the drawing, and the character in the engine](showcase/odalys_before_after.jpg)

**Shows:** a long robe that has to follow every step, a big soft hat, long curls.

![Odalys: Noonbell](showcase/odalys.webp)

**Noonbell** (light): she raises a small sun, throws it above the enemy, and it rings: five pillars of light. [Full film, 60 pictures a second](showcase/odalys.mp4) · [Recipes](../project/samples/demo/odalys)

## Ivo

![Ivo: the drawing, and the character in the engine](showcase/ivo_before_after.jpg)

**Shows:** wings with their own bones, a tabard, a short cape.

![Ivo: First Gale](showcase/ivo.webp)

**First Gale** (wind): he rises, spreads his wings, and one beat of them sends the gale. [Full film, 60 pictures a second](showcase/ivo.mp4) · [Recipes](../project/samples/demo/ivo)

## Dunstan

![Dunstan: the drawing, and the character in the engine](showcase/dunstan_before_after.jpg)

**Shows:** a full suit of plate, an adult face with a beard, a maul in both hands.

![Dunstan: Faultline](showcase/dunstan.webp)

**Faultline** (earth): he raises the maul, breaks the ground, drags it back and sweeps. One continuous movement. [Full film, 60 pictures a second](showcase/dunstan.mp4) · [Recipes](../project/samples/demo/dunstan)

## Skarn

![Skarn: the drawing, and the character in the engine](showcase/skarn_before_after.jpg)

**Shows:** a creature on four legs with stone plates along its back and a tail; the shape, the bones and the movement all begin at one drawing.

![Skarn: the hunt](showcase/skarn.webp)

**The hunt** (stone): he walks up, roars, springs, claws, bites and strikes with his tail. [Full film, 60 pictures a second](showcase/skarn.mp4) · [Recipes](../project/samples/demo/skarn)

## How the pictures were made

| Picture | Command |
|---|---|
| Standing, from five sides | `redot --path project --script res://tests/wardrobe.gd -- --bundle <hero> --out <folder> --w 1400 --h 1400`, with `--hair`, `--weapon`, `--style` and `--idle` where the character has them |
| The films | `res://tests/attack.gd ... --every 1`, then ffmpeg; the full line is in [REBUILD.md](../project/samples/demo/REBUILD.md) |

The partner they fight is [a plain VRoid body](../project/samples/demo/sparring/character.yaml), so that nothing distracts from the attack.
