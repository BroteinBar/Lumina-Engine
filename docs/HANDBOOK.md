# The Lumina handbook

For whoever makes the next hero, person or coding agent. It records how five characters were really made, how results are judged, what goes wrong, what has to be installed, and what is unfinished.

Read part 2 before you make anything and part 3 when something looks wrong. The guides explain each command in full; this document says what was used and why:
[characters](DRAWN_CHARACTERS.md), [creatures](MAKING_CREATURES.md), [attacks](MAKING_ATTACKS.md), [what was sent back](FIELD_NOTES.md).

| Part | Answers |
|---|---|
| [1. Recipes that worked](#1-recipes-that-worked) | What exactly was run for Ilka, Odalys, Ivo, Dunstan and Skarn? |
| [2. How to judge](#2-how-to-judge) | Is this good enough to show? |
| [3. Troubleshooting](#3-troubleshooting) | It looks wrong. What do I change? |
| [4. What you need](#4-what-you-need) | Models, environments, services, graphics cards |
| [5. Unfinished](#5-unfinished) | What is missing, patched for now, or true for one hero only? |

**You need a picture first.** Lumina makes a character from a drawing: front (both whole arms visible, held away from the body), back, side and face. Every step compares its result with it. Bring your own, take one of the published
[demonstration characters](DEMO_CHARACTERS.md), or have one drawn from words with `lumina-compile draw-art`.

**Words used here.** *Demo folder*: `project/samples/demo/<name>`, with the art, the recipes and every number. *Clip*: one movement of one body. *Staging*: the file that says which clip plays when, with camera, effects and hits.
*Take*: one of several tries at the same movement. *Tick*: 1/60 of a second.

---

# 1. Recipes that worked

Five characters, drawn for Lumina and given away with it. Copy the one that is nearest to yours.

| Who | Copy them for | Body | Clothes | Attack |
|---|---|---|---|---|
| [Ilka](../project/samples/demo/ilka) | layers of cloth, bare arms, a weapon in each hand | slim woman | grown (`outfit.yaml`) | Crosswind: fast, in one breath, with an ending of its own |
| [Odalys](../project/samples/demo/odalys) | a closed robe, a big hat, long curls | slim woman | grown (`outfit.yaml`) | Noonbell: thrown light, nobody touches anybody |
| [Ivo](../project/samples/demo/ivo) | wings, a cape, a tabard | man | grown, wings and cape as pieces | First Gale: poses written by hand, no movement model |
| [Dunstan](../project/samples/demo/dunstan) | full plate, a rugged face, a beard, a two-handed weapon | broad man, 1.97 m | a whole suit cut from one figure (`suit.yaml`) | Faultline: one heavy swing after another |
| [Skarn](../project/samples/demo/skarn) | anything on four legs | sculpted from its own art | none | a hunt, written as a list of acts |

All the commands, hero by hero, are in [REBUILD.md](../project/samples/demo/REBUILD.md). What was sent back on the way, with pictures, is in [FAILURES.md](../project/samples/demo/FAILURES.md): read the part about your nearest hero before you begin.

## Settings every hero shares

These are the engine's own defaults. Nobody has to type them.

| Generator | Settings |
|---|---|
| Pictures: Qwen-Image 2.1 Turbo, in ComfyUI | 8 steps, cfg 1.0, `euler`, scheduler `simple`, denoise 1.0, reference picture at 1024. Files: `qwen_image_2.1_turbo_int8_convrot`, `qwen3vl_8b_int8_convrot` (text), `qwen_image_2.1_vae_bf16` |
| A LoRA of the hero, **if you have one** | `--lora file --trigger "its words"`; strength 0.8 for portrait, body, hair and poses, 0.7 for clothes and bare arms. The five were made without |
| Shapes: TripoSG | 50 steps, guidance 7.0, half precision, then thinned out |
| Reading a drawn pose: SAM 3D Body (DINOv3) | nothing to set |
| Movement from words, beat by beat: Kimodo-SOMA-RP v1.2 | 100 steps, `cfg_type: separated`, weights 2.5 (words) and 2.0 (poses); every beat starts from the last 4 frames of the one before |
| Movement between drawn poses: the same model | weights 2.0 and 2.0 |

Seeds: portraits count from 8101, everything else from 1. For beats the seed is `1000 x beat + take` (branches add 10,000). On the same machine the same recipe gives the same movement, to the last rounded digit.
Another graphics card may give another picture or another take. **Keep the drawings and takes you picked, not only the words.**

**The number of takes is part of the recipe.** The best of 12 is another movement than the best of 4. Write `takes:` on every beat and `take:` on every move once it is chosen; do not leave them to the command line.

## The order, for a hero in cloth

Run it in a copy of the hero's demo folder that lies beside the others (`project/samples/demo/my_hero`): the paths in the recipes count from there.

```sh
export LUMINA_GENERATORS=$PWD/generators.yaml                                             # part 4. Without it the painted face is left out

lumina-compile draw-art art.yaml --out art                                                # 0 only if you have no drawings
lumina-compile draw-body body.yaml --art art/front.png --out body                         # 1 build, measured from the drawing
lumina-compile draw-portrait --reference art/face.png --details art/face.png --hair-back --out portrait     # 2 face
lumina-compile character bare.yaml --out bare                                             #   the bare body: no clothes, no hair
lumina-compile draw-skin bare --front art/front.png --words "..." --out skin              #   only for bare arms
lumina-compile draw-outfit outfit.yaml --out outfit --shapes-only                         # 3 clothes: shapes first
lumina-compile draw-outfit outfit.yaml --out outfit                                       #   then the paint
lumina-compile character dressed.yaml --out dressed                                       #   dressed, still without hair
lumina-compile draw-hair --character dressed --portrait art/face.png --hair "..." --length short --out hair    # 4 hair
lumina-compile character hero.yaml --out hero                                             # 5 all together
lumina-compile check-likeness --character hero --front art/front.png --back art/back.png --side art/side.png --face art/face.png --out likeness
lumina-compile weapon weapon.yaml --out weapon                                            #   what they hold
lumina-compile generate-moves --character hero --profile ../../styles/light_quick.style.yaml --moves ../../moves/{idle_stance,react_hit_light,react_hit_heavy,knockdown,death}.move.yaml   # 6
lumina-compile check-plan skill.plan.yaml                                                 # 7 the plan; show it, wait for a yes
lumina-compile draw-attack skill.attack.yaml --out attack                                 # 8 movement
lumina-compile stage-ultimate skill.ultimate.yaml --motions attack/motions --out play     # 9 camera, effects, hits
lumina-compile pack-hero hero.pack.yaml --out hero.zip                                    # 10 one file for a game
lumina-compile pack-hero hero.pack.yaml --out hero.zip --target levels                    #    or three: high, medium and low, for phones too
```

- **Look at `review.png` after every step**, at full size. A fault found at step 3 costs minutes; found at step 9 it costs a day.
- `bare.yaml` is the hero without `drawn_garments`, `attachments` and `skin_shade`; `dressed.yaml` has the clothes and no hair. Clothes come before hair because hair is draped over them.
- **Step 5 writes a fresh folder without movements.** Copy `moves/` back in, or run step 6 again.
- An idle that came out of the attack is copied by hand: `attack/motions/<hero>_idle.lumina_motion.json` to `hero/moves/`, under its own name. For filming a folder that is not packed, also as `<hero>_idle__<style>.lumina_motion.json`; `pack-hero` makes that copy itself.
- Before the first `redot ... --script res://tests/...` in a fresh checkout, run `python scripts/first_import.py`.
- How long steps took, once through with nothing redone (Ilka, AMD R9700, with the fast reader): body 5 minutes, portrait 2, skin 2, outfit 19, hair 16, each compile 1 to 3; 51 minutes from the first drawing to the packed hero. Held to 6 GB it took 64. An attack comes on top: 20 minutes to an hour and a half (Ilka's, with 1,150 takes), by the number of its beats and takes. Run them in the background without a time limit.

**A knight goes another way**: `draw-head`, `draw-neck`, `draw-suit` instead of `draw-outfit`, and hair before the suit. **A creature** has no body, face or clothes steps at all. Both are below.

## Ilka: layers, bare arms, two blades

- **Clothes**: seven pieces, all grown from her body: trousers, top, boots, belt, sash, jacket, gloves. Trousers and top are two pieces, because one piece came back with bare legs. The lengths (`top: 1.03`, `hem: 0.2`) come from the drawing, not from words.
- **Arms**: `draw-skin`, or bare arms look like clay beside a painted jacket.
- **Hair**: `--length short --spikes 1.12 --triangles 50000 --seeds 4`, and words that name every lock that matters: the long side fringe, the ear that is free, the taper at the nape.
- **Crosswind**: told in words, beat by beat: a rush in, a stab, a slice, a sweep, a flip away, and a leap that ends it. Six hits. The second half is a move of its own that leaves the first one at 1.85 seconds (`after`), so everything before it is shared.
  28 to 64 takes a beat. "Dashes forward in a low lunge" gave a dash; "nimble" gave a stroll.
- **Idle and ready** are made from the attack's own frames, so nothing slides when it starts or ends.

## Odalys: robe, hat, curls, thrown light

- **Robe**: a closed coat to the ankles (`hem: 0.1`). Her legs under it are left out down to 20 cm above the hem, so nothing comes through in a stride. Its sleeves are bells: they go with the arm and hang outside the skirt, whatever she does.
- **Hat and collar** are pieces of their own (`hat`, `ring`). The hair is fitted under them; check that the hat covers the crown.
- **Hair**: `--length long --triangles 60000 --seeds 3`. Long hair is built from the back drawing.
- **Noonbell**: seven beats, up to 128 takes for the blow, because an open throwing hand is rare in what the movement model knows. The light is one light: in her hand, thrown, above the target. Each disc begins two ticks before the last one ends, or it blinks out.

## Ivo: wings and a cape

- **Wings** are one piece of kind `wings`, cut from the drawing and hung on springs. **The cape** is a `piece` round the trunk. `draw-body` measures him in a plain suit without them. If it still draws wings there, they are measured as arms: look at `body/suit_*.png`.
- **First Gale**: written as a choreography with poses, not generated. The movement model knows people, and people have no wings. `"spring:<joint>"` keys in `bones` drive the wing beat; everything not keyed keeps swinging.
- The effect is the attack here. His first wind was a few pale lines and was sent back; the second has a gathering, a blade, a wake and an impact (`fx_recipes/VFX_Gale_*.py`).

## Dunstan: plate, a rugged face, a maul

The hardest of the five, and the one that taught the engine most. [Everything he taught, in one place.](FIELD_NOTES.md#what-dunstan-taught-in-one-place-28-december-2026)

- **Face**: a front portrait has no depth in it. `draw-head` sculpts the head from the drawing, `draw-neck` paints the neck, `--as-drawn` and `--creases` keep a hard face hard. `beard: true`, `jaw: true` and `bake: {face_sdf: false}` in the recipe.
- **Hair**: `--cropped`. Hair this short is too thin to sculpt.
- **Armour**: `draw-suit`. The whole figure is sculpted once and then cut into plates by a coloured map of the drawing. Plates made one by one looked like boxes. Half of him is built and mirrored, so nothing that hangs on one side only may be in the drawing (`even`).
- **Weapon**: `platework` from numbers (`maul.yaml`): a hard, simple shape.
- **Faultline**: `manner: heavy`, both hands on the shaft (`two_hands`), the head of the maul turned to where it strikes (`faces`). Between blows he sets the maul down and only breathes (`breathes: 4.0`): a generated idle wriggles by 40 degrees, and against a planted weapon everybody sees it.

## Skarn: four legs

- **Body**: `draw-creature` from five drawings and a length. It sculpts, paints, opens the mouth and finds the bones.
- **Movement**: `animate-creature skarn.beast.yaml`, a list of acts: stalk, roar, pounce, claw, bite, whip. One continuous movement, seen in six shots (`hunt.ultimate.yaml`).
- He is long. His hips start 4.95 m before the target, and every distance in his staging follows from that.
- The whole guide: [Making creatures](MAKING_CREATURES.md).

---

# 2. How to judge

## Rules before taste

1. **Look at full size and full speed.** Small pictures hide broken wrists, sliding feet and frayed edges. A version was praised from thumbnails and sent back by the owner in one line.
2. **Look beside something accepted.** Play Ilka's Crosswind or Dunstan's Faultline, then yours. The question is not "is it good" but "does it belong next to that".
3. **A passed check is where judging starts.** Every check in this engine was written after somebody had already been sent back for what it finds.
4. **Never send a version poorer than the last.** Change what was named and keep the rest. `check-plan --play new --before old` counts cameras and effects.
5. **Check the date of the file you are looking at.** Twice an old build was judged as the new one.
6. **Say what you saw, where, and what you did not check.** "Looks good" helps nobody.

## The character

Ask in this order. Stop at the first no.

| Question | Good | Not yet |
|---|---|---|
| Is it that hero, from across the room? | Outline, hair and main colours say so before the face does | You need the face to tell |
| Face | Irises, brows, scars as in the art; both eyes look at one thing | A pretty face of nobody in particular |
| Does it read as drawn? | Two tones with a hard edge, ink lines where folds and muscles are | One even tone: clay |
| Where does each piece begin and end? | Where the art has it, by number | "About there" |
| Is a hard thing hard? | One even rim, moves as one | Wavy edge, bends like skin, looks printed on |
| From the side, and from the camera's side? | As good as the front | A smear where two drawings meet |

**Look at the face at arm's length, not only in the film.** Three characters were accepted with bad eyes because every picture was taken from across the field:

```sh
redot --path project --script res://tests/face_close.gd -- --bundle <hero> --out <folder>      # --hair none for the bare head
```

## The movement

**Decide the manner first.** A brawler's fourth version was called very interesting, impressive, and "like a ballerina, not a reckless swordsman". Nothing in it was broken: it was the wrong man. Ask who this is, rapier or tavern bench,
and whether a stranger could tell from the outline alone.

| Question | Good | Not yet |
|---|---|---|
| What pushes him? | A foot, gravity, or the turn he is already in | He is moved |
| Where is the weight? | Back in the wind-up, over the front foot in the blow | It stays put |
| Who leads? | Hips, chest, arm, blade, in that order | The sword leads and the arm comes along |
| Is there a stop? | The big blow comes out of stillness, and something rests after it | All beats are equally fast |
| Does the victim take it? | It is thrown out of the blow at that very tick | It waits, then flinches |
| How does it end? | In his own stance, on his own feet | He slides into place |

Numbers from recorded people, to compare with: they set off at 0.2 to 0.6 m/s; hips turn 35 to 130 degrees in a blow and the chest 60 to 190; the fast part of the hand's way takes 0.17 to 0.45 s. A body in the air follows an arc:
within about 10 mm looks natural, 94 mm looked like a puppet.

## The staging

- **The name must be visible.** Write one sentence of what the player sees. If it fits another skill as well, it is not finished.
- **Every effect stands for something.** Fire at a brawler's feet was "dust" to its maker and a random flame to the owner. It belonged where the burning blade hits.
- **Effects follow the cause.** A crescent follows the path the blade took, or it is not shown.
- **Few hits, each different**: side, height, direction. Do not repeat one.
- **The camera explains, then impresses.** First we must see who hits whom. Then low for a leap, near for a grin, wide for a slam. One camera for everything looks cheap.
- **Long shapes say fast, round puffs say burning, stillness says important.**
- **When it feels rushed, do not slow everything down.** Keep the quick hits quick, let one land slowly, and wait a breath.

## Which take, which picture

- Pictures: count the arms and the weapons. The wind-up and the strike must differ in height, twist and the leg that carries the weight. Then choose the clearer outline, not the prettier face.
- Takes: the engine sorts them by its score. Watch the best three. The score has liked bent-double men (it rewarded leaning), statues (it rewarded stillness) and light feet (it did not know weight).
  When all three are wrong in the same way, the sentence or the score is wrong, and more takes will not help.
- After a second run compare beat by beat, with the numbers in `*.beats.json`. Ilka's second run had a far better dash and a weaker spin.
- The small figures in `review.png` are seen from one side. Feet that seem together may be 0.7 m apart: measure, or look from a second side.
- Write the choice into the recipe (`take: 3`). A second run may prefer another.

## When to stop and ask

Ask a person when the art contradicts itself, when a likeness depends on taste, when a plan is ready, and when something would change an accepted hero. Do not ask what the art already shows.

---

# 3. Troubleshooting

## Pictures and clothes

| You see | Cause | Do |
|---|---|---|
| A whole figure where one trouser leg was asked for | The picture model drew the wrong thing | The engine compares each painting with its shape (good ones overlap by 0.59 or more, wrong ones by 0.53 or less), draws again or mirrors. If a warning stays, look at that file, delete it, run again |
| Hands or grey cloth painted on a thigh | The same, in an older build | Rebuild with this version |
| Vest and trousers in one piece, legs come back grey | The model dressed only the top | Two pieces: trousers first, then the vest, each with only its own words |
| A body far too thick, "cannot be brought near the drawing" | Hair, wings or grain in the suit drawings was measured as body | Look at `body/suit_*.png` and `side_*.png`, delete the bad one, run again. Make no clothes before the warning is gone |
| A glove and sleeve melted together | They were drawn together | One piece each. What overlaps is separate |
| A bandage or boot of the wrong length | Length was left to words | `reach`, `top`, `hem`: a number from the `likeness:` lines |
| A patch on both legs | `words` goes to every side | Put it in `words`, and give `side_words` and `back_words` without it |
| Cloth busier than the art | The painter adds grain | `detail: 0.5` to `0.6` |
| The hero looks heavier than drawn | Every layer adds depth | Lower `room` (0.006 shirt, 0.014 coat) and compare from the side |
| Skin or shirt through a coat | Fitted in one pose, seen in another | `clothes_check.gd`, then `check-clothes` over the whole skill. A few cm2 is nothing |
| A sleeveless vest tears on a swing | It was weighed like the skin under it | Fixed: clothes without sleeves no longer follow the arm. Rebuild |
| A shoulder plate moves like a tattoo | It hung on the arm alone, too close | `on: rightShoulder`. It rides half the way with the arm |
| A plate with a hole on top | A tube round an arm has no lid | A cap: `on:` a joint (Shoulder, Elbow, Knee), not a limb |
| A plate spreading over dark cloth | Same colour as what is behind it | Give it a `trims` colour and have the rim drawn all the way round |
| Armour looks like boxes or loose shells | Plates were made one by one | `draw-suit`: the whole figure at once, then cut |
| A straight seam comes out wavy, plates look melted | The drawing was stretched to fit the sculpt | Fixed: the sculpt is fitted to the drawing. Rebuild with `draw-suit` |
| Armour thicker than drawn | The sculptor guesses widths | The same. Compare widths as a share of the height, not by eye |
| Shoulder guard gapes behind, cloth shows | He stands otherwise than he was fitted | Give the idle the drawing's `hands_rest` and `elbows_rest` |
| Two plates where the art has one | The words left it open | "ONE single ... no second plate below it" |
| Boots or hands painted on a coat, cuffs too high | The model drew the whole figure, smaller | Fixed: noticed and drawn again. Older folder: delete `<piece>_worn_*` and `<piece>_alone_*` and run again |
| The mannequin's grey on the hero | The model left the piece out | Fixed the same way. If the command still says so, make the piece's words plainer |
| A robe without its drawn border | The hem was drawn higher than it is worn | `trim_width: 0` keeps the border as drawn and brings it to the `hem` |
| Dark shins or feet under a short robe | Stockings painted on the base | `bare_legs: true` in the character recipe |
| A bump on both thighs of a suit | A dagger or pouch was mirrored with its half | `half:` is the hero's own left or right: take the empty side |
| Bare arms like clay | The base skin has one tone | `draw-skin` |

## Face and hair

| You see | Cause | Do |
|---|---|---|
| Other irises, no scar | A redraw is a new face | Give `--details` a large clear face. Irises and marks are carried over by themselves |
| A beard shaved off in the portrait | The redraw evens the face out | `--words "a short full ginger beard and moustache"` |
| The beard is in the portrait and not on the hero | It was cleaned away with the hair | `face_portrait: {beard: true}` |
| A beard that ends in a line along the jaw | The portrait shows nothing behind the edge | Fixed: `beard: true` carries it on under the chin |
| Skin paler than in the art | `--even-light` bleached it | Fixed: the tone of the art is put back |
| A pretty face of somebody else | The portrait was drawn from a bad cut-out of the art | Look at `portrait/crop.png`: the whole head must be on it. Then say what makes the face in `--words`: brows, eyes, nose, jaw |
| A pointed chin under a square drawn jaw | The base head's chin | `face_portrait: {jaw: true}` |
| Right from the front, deformed from the side | A front portrait has no depth in it | `draw-head`, then `face_portrait: {head: ...}`; fit the hair again after it |
| A thin neck under a heavy head | The base's neck | The same: the neck comes from the sculpt too |
| The jaw is narrower than drawn, the face is somebody else | The portrait was drawn anew | `draw-portrait --as-drawn` |
| The neck looks like a blob, or the beard runs into it | Nothing is drawn on the neck | `draw-neck`, then `face_portrait: {neck: ...}`; `beard: true` ends the beard at the jaw with an edge and a shadow |
| A hard face came out smooth | `--even-light` took the furrows with the shadow | `draw-portrait --creases`, and `face_portrait: {creases: 3.0}` |
| An iris that looks crumpled from the side | It copied every bend of the white behind it | Fixed: it is one smooth bowl |
| A tall forehead, the chin in the collar | VRoid skulls are tall, necks short | `crown_scale` 0.7, `neck_length_scale`; fit the hair again |
| A brown patch on the temple from the side | The baked face shadow is made for soft anime faces | `bake: {face_sdf: false}` for a rugged man |
| Eyes nearly shut, a drawn eye on the cheek below | The shadow under a heavy brow was read as the iris | Fixed: an iris must lie between the lids, and the two must match |
| One cheek in shadow all the time | The art is lit from the side and the portrait copies it | `--even-light` |
| A cape over one shoulder is baked into the armour of both | Half a suit is built and mirrored | `even` in `suit.yaml`, the cape as its own piece |
| Trousers missing, only their patch is drawn | The words name a detail, and only the detail is drawn | Say only the cloth |
| A shaved head gets locks | Hair is always combed | `draw-hair --shaved` |
| Cropped hair comes out as curls, with torn temples | It is too thin to sculpt | `draw-hair --cropped` |
| Hair painted on the forehead | The portrait showed the fringe | `--hair-back` |
| Matted, rounded spikes | The skull swallowed the locks | `--spikes 1.2`. Above 1.3 the hair gets wider than drawn |
| Eyes vanish into a corner in a close-up | Looking at something far aside | `look_at: forward` in that scene |

## Movement

| You see | Cause | Do |
|---|---|---|
| A puppet, no weight | Many full-body poses pinned in a short time | Tell it in words, beat by beat (`said`), nothing pinned |
| Right movement, wrong person | "A person" in every sentence | Say who: "An angry heavy man". Set `manner` |
| A dash like a stroll | `manner: light` counts against low, wide and leaning bodies in every beat; "nimble" says who, not how | Leave `manner` out, name the body: "dashes forward in a low lunge" |
| Every take of a beat scores below zero | Usually sentence and beat do not fit. A quiet beat (`hold`) or a turn can score below zero and still be good | Look at it first; if it is wrong, change the sentence, not the number of takes |
| He never leaves the ground | "jumps forward and slams" gave no jump in 6 takes | "leaps high into the air" did in 5 of 6 |
| The next sentence makes no sense to it | "then he stops" | Every sentence stands alone, one or two actions, under 25 words |
| He should stand wide and stands upright | Words cannot say a stance | Begin in a frame that has it: `begins: {move: ...}` |
| The sword leads, the arm follows | The blade's direction was written, the hand put behind it | `swings`. Use `blade` only for a stretch the arm cannot do |
| An arm that never reaches the enemy | Wind-up and follow-through, no contact pose | Three poses to a blow |
| Feet snap where two clips meet | Glued clips with other foot places | One `sequence`, or beats |
| Feet slide while he moves in | The body was pushed over the floor | Steps or a leap; `at: home` and let the clip travel |
| A slide at the end | Landing and idle have different foot places | An idle from his own attack, `into`, `begins`, `idle: exact` |
| He leans back while he walks back | The movement model learned from people who carry something | `leans` for that stretch |
| The weapon rolls in his hands | `blade` gives the shaft and nothing gives the roll | `faces` |
| An idle hold that looks weak | A heavy weapon held out at an angle by bent arms | Set it down: `grip_at`, `fists_turned`, the shaft upright |
| He wriggles about a planted weapon | A generated idle turns the trunk by 40 degrees | `breathes` |
| A jerk at the end | The rebuilt hero lost his `moves/` | Copy `moves/` back after compiling |
| Hangs in the air, or too large | The clip begins in a crouch and was measured by it | Fixed (`from_standing`). Rebuild the clip |
| Chest one way, sword arm the other | A coil against the turn he is in | Change the beat. `check-plan` refuses it |
| Crossed arms lie side by side | A drawing hides one arm and it is guessed | `hands_at`, `arms: whole`, `blades_point` |

## Staging

| You see | Cause | Do |
|---|---|---|
| The hit comes too early or late | Timed by eye | `attack.gd --measure --every 1`; put the hit on the smallest distance |
| White blobs of fire | Overlapping light | Darker, more saturated `core` and `edge`, `glow` about 0.6 |
| A launched body floats | It rises evenly | Hold on the blow, then most of the way in a few ticks |
| Two scenes read as one | The same sky | Put something between them: darkness, a burst |
| A dive looks like a fall | Legs visible, slows down | `feet_at` behind the body, speed up to the end |

## Machines

| You see | Cause | Do |
|---|---|---|
| The same recipe gives another ending | A number was given on the command line and not in the recipe (a `hold` beat: 12 takes) | Compare `<move>.plan.json` and `<move>.beats.json` of both runs; write the number into the recipe |
| Nothing new after a long run | The run was cut off. `draw-outfit` saves the result at the very end | No time limit, in the background; check the file's date. Finished drawings are kept, so run it again |
| Out of memory in movement | ComfyUI still holds the card | One at a time: `draw-attack --poses-only`, look at the pictures, stop ComfyUI, then run it again without the switch. Finished poses are kept |
| `check-clothes` finds no garment called `coat` | The hero has none | `--outer vest --inner trousers` |
| `--headless` gives no pictures | It draws nothing | `xvfb-run -a`; use `--headless` only to measure |
| Tests fail that passed a minute ago | Files changed while the tests ran | Leave engine, addon and tests alone during a run |

When the table does not help: change **one** thing, keep both results, compare. If the second try with the same idea fails, the idea is wrong. Write what you saw, what you measured and what cured it into the field notes.

---

# 4. What you need

## Models

| Model | For | Size on disk | Licence, to be checked again before you ship |
|---|---|---|---|
| Qwen-Image 2.1 Turbo (int8), its text encoder and VAE | every drawing and painting | 7.3 + 9.4 + 0.7 GB | the model's own licence; read it for your use |
| A LoRA of your hero (optional) | closer likeness | trained outside Lumina | belongs to the art. The five were made without |
| TripoSG | shapes of clothes and hair | 7.7 GB | MIT |
| SAM 3D Body (DINOv3) | drawn pose to 3D pose | 2.7 GB | Meta's SAM licence |
| Kimodo-SOMA-RP v1.2 | movement | 1.1 GB | NVIDIA Open Model License: commercial use allowed, no claim on what it makes |
| Llama 3 8B with two LLM2Vec adapters | Kimodo's text encoder | adapters 0.3 GB, plus the base model; fills nearly all of a 16 GB machine's main memory | Meta's Llama 3 licence, access has to be requested |
| rtmlib with YOLOX-m and RTMW 384x288 | faces and poses in pictures | small, runs on the processor | Apache-2.0 code |
| VRoid sample bodies | base bodies | fetched by `scripts/fetch_sample_assets.py --only vroid` | each file says its own |

**Do not ship** meshes from Hunyuan3D (its licence excludes the EU, the UK and South Korea; the old `forge` command uses it), nor Mixamo movement in anything given away. Mixamo served only as a yardstick.

## Can my graphics card run it?

One step at a time: no two of these have to be loaded together. **Measured** means that the memory was really taken away from the card, not that a setting asked for less.

| Step | Open model | Uses when it may | Smallest that worked | Main memory |
|---|---|---|---|---|
| Every drawing and painting | Qwen-Image 2.1 Turbo int8, in ComfyUI | 10.6 GB; up to 26 GB with everything kept on the card | **5.5 GB free**; the same picture to the last pixel | what does not fit on the card waits here: about 9 GB |
| Sculpted shapes (hair; clothes that stand off) | TripoSG | 8 GB | **4.7 GB** | about 6 GB |
| Bones for a creature | SkinTokens | 12 GB | **5.3 GB** | about 12 GB |
| Reading a body or a drawn pose | SAM 3D Body | 5 GB | **4.0 GB** | up to 19 GB |
| Movement | Kimodo, with a Llama 3 text encoder | 17 GB; 2 GB with `text_device: cpu` | **1.4 GB** with `text_device: cpu` | up to 16 GB |
| Compiling, staging, checks, packing | none | no card needed | no card needed | |

Drawing, by free memory on the card, 1024 x 1024 pixels (AMD R9700, 2026-12-26, without a LoRA; the first picture includes loading). These were taken before the [fast reader](SETUP.md): with it, a first picture from a picture took 23 seconds instead of 63 on the 32 GB card, and 15 with the models kept there. It has not been timed on a card with little memory.

| Free | From words, first / next | From a picture, first / next |
|---|---|---|
| 32 GB | 17 s / 8 s | 59 s / 8 s |
| 11.4 GB | 16 s / 8 s | 61 s / 9 s |
| 9.4 GB | 17 s / 7 s | 62 s / 9 s |
| 7.5 GB | 16 s / 8 s | 63 s / 12 s |
| 5.5 GB | 17 s / 10 s | 65 s / 14 s |

ComfyUI does the sharing by itself. `--reserve-vram` is a wish and not a limit: told to leave 24 of 32 GB alone, it still used 10.2. A slower card, a slower bus or little main memory will cost more time; other cards were not tried.

## Environments

| Where | What was used |
|---|---|
| Compiler | Python 3.9 or later; numpy 2.0.2, Pillow 11.3, PyYAML 6.0, scipy 1.13. No graphics card |
| Films and runtime | Redot 26.2 (Godot 4.5 family), Effekseer addon, ffmpeg |
| ComfyUI | PyTorch 2.14 with ROCm 7.2 on the picture machine. Any ComfyUI that runs Qwen-Image 2.1 will do |
| TripoSG | its own environment: PyTorch 2.7.1 with CUDA 12.6, `diso` |
| Movement | its own environment: Python 3.12, PyTorch 2.7.1 with CUDA 12.6, `kimodo`, `py-soma-x`, MotionCorrection, the packages of SAM 3D Body |
| Face reader | its own environment: rtmlib 0.0.16, onnxruntime |

Keep them apart: their requirements contradict each other. The compiler reaches the last three through the generators file, on this machine or over ssh.

## Without an NVIDIA card

TripoSG and SkinTokens ran on an AMD R9700 (PyTorch 2.14, ROCm 7.2, Python 3.11) on 2026-12-26: four bodies sculpted in about a minute, 39 to 46 bones found in 17 seconds. What exists for CUDA only has a stand-in in `compiler/lumina_compiler/forge/standins`:
put that folder on `PYTHONPATH`. Also needed: `diffusers==0.35.2`, `transformers` 4.57, `huggingface_hub` below 1.0 (do not install gradio, it raises it), and in SkinTokens' code the word `flash_attention_2` replaced by `sdpa` (two places).

**Movement runs there too** (Dunstan's attack, 2026-12-28; PyTorch 2.14, ROCm 7.2, Python 3.12). Install PyTorch from the ROCm index first, then `kimodo`, `py-soma-x` from its repository, Kimodo's `MotionCorrection` folder (it wants `cmake`, `ninja` and
`pybind11`), `networkx==3.2.1`, `peft` and the packages SAM 3D Body lists. Use the same stand-ins. If the computer has a second, built-in graphics chip, set `HIP_VISIBLE_DEVICES=0`. Keep 30 GB of main memory free.

## The generators file

```yaml
comfy: http://127.0.0.1:8188          # may be a tunnel
mesh:                                 # leave `host` out to run here
  # host: gpu-box                   # only if it runs on another machine, over ssh
  python: /path/to/venv/bin/python
  model_root: /path/to/TripoSG
  weights: /path/to/triposg
  workdir: /path/to/scratch
motion:
  python: /path/to/venv-motion/bin/python
  workdir: /path/to/scratch
  pose_code: /path/to/sam-3d-body-code
  pose_weights: /path/to/sam-3d-body-dinov3
  text_encoders: /path/to/textenc
  checkpoints: /path/to/kimodo-ckpt
face:
  python: /path/to/venv/bin/python    # has rtmlib
  models: /path/to/checkpoints
rig:                                  # creatures only
  python: /path/to/venv/bin/python    # has SkinTokens' packages
  code: /path/to/SkinTokens
```

## Which step needs what

| Step | Pictures | Shapes | Movement | Card for display |
|---|---|---|---|---|
| draw-portrait, draw-skin | yes | | | |
| draw-head | yes | yes | | |
| draw-neck | yes | | | |
| draw-body | yes | | pose reader | |
| draw-hair, sculpted clothes | yes | yes | | |
| grown clothes, `piece` | yes | cleaning only, on the processor | | |
| draw-attack from drawn poses | yes | | yes | |
| draw-attack from words (`said`, `told`) | | | yes | |
| character, stage-ultimate, all checks, pack-hero | | | | |
| filming | | | | yes, or `xvfb-run` with a card |

## The machines the five were made on

| Machine | Did | Notes |
|---|---|---|
| Work machine: 32 threads, 251 GB, no card used | compiling, checks, tests | the full test suite takes 16 to 22 minutes when nothing else runs |
| Picture machine: Radeon AI PRO R9700, Radeon 8060S, 121 GB shared | ComfyUI on the R9700, films on the 8060S | a guard stopped ComfyUI below 25 GB of free main memory, because the two share it |
| Movement machine: Tesla V100, 32 GB, only 15 GB of main memory | TripoSG, SAM 3D Body, Kimodo | the text encoder fills the main memory. **One job at a time, never together with ComfyUI** |


---

# 5. Unfinished

## State of version 0.1

| Character | Attack | Accepted | Not done |
|---|---|---|---|
| Ilka | Crosswind | 26 December 2026 | dark scraps of hair at the temple in a close-up |
| Odalys | Noonbell | 28 December | a scrap of hair on the cheek and dark holes in the curls in a close-up |
| Ivo | First Gale | 28 December | he only hops; flying is not made |
| Dunstan | Faultline | 28 December | |
| Skarn | the hunt | 26 December | |

On dark skin a thin pink line can glow along the edge of a shadow. That is a fault of the shading, seen on Odalys's neck, and still open.

## Next, in this order

1. **The ready stance.** Wanted: idle, then a short movement into ready, then ready, when it is the hero's turn and a skill is being chosen. `into` and `begins` make both clips, and the game has to choose between them. Not built: the switch in the runtime.
2. **Every hero's own fall.** All share two falls today, and they look poor.
3. **Moves that join a running play**, for games where two people attack independently. See [Interrupts](INTERRUPTS.md).
4. **One command for the whole build** that stops for each look.
5. **Fur, braids, hoods over hair, glasses.** Not proven.

## In development

How movement is made depends on the body, and the parts are not equally far:

| Body | How | State |
|---|---|---|
| People | sentences, beat by beat (`said`) | works; the model behind it knows human bodies only |
| Four legs, with or without a tail | a list of acts (`animate-creature`) | works; only acts that exist: stand, walk, roar, pounce, claw, bite, spin, stagger |
| Wings, snakes, many legs, floating things | the older key-pose moves (`generate-moves`) | plain; fit for the background |

The aim is one way for all: describe it in a sentence, whatever the body. Models that take any skeleton and a sentence have begun to appear, but those looked at in December 2026 either forbid commercial use, need bought data, or fail often by their
authors' own word. Freely usable recordings of animals are the scarce thing. Nothing of this is started.

## Temporary workarounds

| What | Why | The proper answer |
|---|---|---|
| Copy `moves/` back after every compile | The compiler writes the folder anew | keep what it did not make |
| An own idle is copied by hand to `moves/<idle>__<style>.lumina_motion.json` | No command does it | let `draw-attack` install it |
| `check-clothes --outer --inner` | It looks for a coat by name, and lists the names when there is none | find the outer piece itself |
| The steps are run by hand | Every one needs a look | one command that stops for each look |
| `sash`, `trims` and lengths typed after the first build | Warnings only suggest | fine as it is: the person decides |

## True for one hero only

Do not copy these to somebody else.

- **Dunstan** wears a head sculpted from his own drawing, proportions for a man of 1.97 m, and a suit cut to that very body.
- **Ivo's** attack is keyed to the names of his own wing joints.
- **Skarn's** distances follow from his length.
- An idle is turned the way the stage opens a waiting hero (42 degrees). Another stage angle needs another number.

## Known gaps in guides and checks

- `check-likeness` shows no right side.
- Weights above 1 work in `faces:` only.
- `attack.gd --headless --measure` wants an `--out`.
- Signs in a staging differ. For the `caster`, negative `at` is before the target and positive is past it. For the `target`, negative is pushed away from the hero.
- **An earlier edition was tested on 26 December 2026**: another model, in a fresh checkout and without help, made an accepted hero again from art and recipes to a packed file in 2 hours 50 minutes, with movements equal to the accepted ones to 0.0001.
  It named nine places where the text failed it; all nine were corrected. Part 1 has been rewritten since, and nobody has yet followed it from the start.

## Leaving it for the next one

Commit the recipe, the picked drawings and the picked takes together: a recipe alone does not bring back the pictures. Add one entry to the field notes for whatever was sent back. Say what you did not check. If something here
turned out wrong, correct it here.
