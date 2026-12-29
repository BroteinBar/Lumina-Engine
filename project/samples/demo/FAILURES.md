# What went wrong with the five, and what cured it

One entry per failure worth learning from. Pictures: wrong ones first, the corrected one last.

## Artwork (`draw-art`, 2026-12-26)

**1. A woman drawn as a man.** `failures/01_woman_drawn_as_man.jpg`. "A broad, tall, muscular adult woman ... strong square jaw ... hair cropped very short": four men out of four. Several words that mostly go with men outweigh the one word that
says who it is. Cure: say it twice, early and in what one sees ("a female knight ... feminine face, long lashes ... chin length bob"), and put the wrong result into `never`. Four women out of four.
Then the first result was preferred: a broader man shows heavy armor better. He became Dunstan, described as a man.

**2. A beast on two legs, once in trousers.** `failures/02_beast_on_two_legs.jpg`. The views were asked for as "the same person, standing upright". Cause in the engine's own sentence, not in the recipe. Cure: a recipe with `body:` is a creature, drawn in
profile first, then `head_on`, `behind` and from `above`, and the word person never appears.

**3. The same seed is grainy again and again.** `failures/03_grainy_seed.jpg`. Of the views drawn from a picture, seed 2 gave a dirty background and grain on the cloth for four of the five characters; seeds 1 and 3 did not. Twice it also copied the
reference instead of turning it. The cause is not known. Cure: draw three, throw away what is grainy; paint from a grainy drawing is grainy too.

**4. Faces of an old television series.** `failures/04_old_tv_style.jpg`. "Clean modern anime game character art" gave small eyes and hard faces that do not suit the base heads. Cure: name what is seen ("large expressive eyes with detailed irises,
small nose and mouth"). This is now the default style.

**5. One row of plates became three.** Skarn, asked for one row twice. Not cured: all views agree with each other, so the recipe follows the picture. A detail that the model will not draw is cheaper to accept than to fight.

## Skarn's body (`draw-creature`, 2026-12-26)

Every run, failed ones too, is in `RUNS.jsonl` (`python scripts/step.py project/samples/demo/RUNS.jsonl` prints it).

**6. A torn body.** `failures/06_torn_body.jpg`. The sculptor's surface tool exists for NVIDIA cards only; a stand-in for it skipped every cell whose value was unknown, and the body had 9,000 open edges. Cure: unknown space that reaches the edge of
the box is outside, every other unknown pocket inside. No open edges since. Count them; do not judge by looking at the painted picture, the painter hides a lot.

**7. A crust instead of a skin, and a face beside the face.** `failures/07_crust_and_copied_pose.jpg`. Two faults at once. The sculptor hands over two skins, the body and a crust of little steps round it; "take the largest" took the crust. Cure: take
the *smooth* one. And the painter, shown a drawing from the same side, traced that drawing and ignored the shape (covered 56 to 69 % of it). Cure: show it the creature **from another side**. Nothing to trace, 93 to 99 %.

**8. Staring at the floor, sinking into it.** `failures/08_head_and_hips.jpg`. The engine's creature moves were made for short bodies. What he looks at was placed a fixed way from the hips, on a long body that is under his nose; and hips went down
without limit so that planted feet stayed in reach. Cure in the engine: measured from the head, and past half a leg the feet come along.

**9. Two legs and a leg for a tail.** The rigging model joins the hind legs to the root of the tail, and no sculpted body is the same left and right. The engine's reader expected both. Cure in the engine: what stands on the ground on opposite sides is
a pair of legs, and if one of a pair is a leg, so is the other.

**10. Tests that proved nothing.** Two tests written for number 8 also passed without the cure: their animal was too short to have the fault. Always take the cure out once and see the test fail.

**11. Versions.** Four runs died before doing anything: a library too new for the sculptor, an add-on that quietly upgraded another library, a part that asks for an NVIDIA package by name, and a time limit of our own. What works is in the handbook.

**12. "Very stiff and jumpy ... he should be facing the enemy."** `failures/12_stiff_and_jumpy.mp4`, the first reel, kept as it was sent. Measured: one leg bone turned 74 degrees in a single frame of the claw move, the tail stood still in 8 of 9 moves, he
glided to his target with his legs in a pose, and he waited 42 degrees off his enemy, an angle meant to flatter people. Tuning would not have helped: the moves were a few poses with nothing between them. Cure: `animate-creature`. Steps, thrown leaps,
a spine that bends with the walk, a head and tail on springs, one continuous clip. Sharpest turn now 19 degrees.

**13. The tail pulled a hind leg to pieces.** The rigging model had given the tip of the tail a tenth of the right hind leg's skin. Nobody could see it while the tail never moved: **a fault can hide behind another fault.** Cure: a bone moves only skin
that lies near it (1.7 % of all weights were taken off).

**14. A leg that snapped straight.** Planted at the ankle, with a stiff lower leg under it, the upper leg had to stretch until it jumped (40 degrees in a frame). Cure: the leg turns over the paw, and the last bit of stretch is taken softly.

**15. Straight through the target, twice.** `distance` in a staging is where the stage *puts* the fighters (2.2 m), not a wish. To begin further away give `at: -4.45`. And count from the nose, not from the hips.

**16. "Floaty and without weight."** Second version, `failures/16_floaty.jpg`. Every fall in it was right by the book, 9.81 m/s2, and that was the fault: filmed from eight metres off, a one metre animal in real gravity looks like a balloon. Cure: `heavy` (0.8 to 0.9)
nearly doubles gravity, so a leap is low and short; shoulders crash down first and the hips behind them; it stays down for a moment; every front paw takes a drop of the body when it lands. Dust and a shake of the camera say the rest.

**17. No jaw.** The rigging model gives a snout one bone. A roar with a shut mouth is a dog lifting its head. Cure: `mouth: {line: ...}`, the line of the lips read off the painting of his left side. The skin is cut along it, and both halves get an inside.

**18. Paper teeth.** `failures/18_paper_teeth.jpg`. For the bite two rows of glowing teeth were to fall shut round the target. They looked like a paper comb, then like diamonds, then blew out to white. Four films went into it. Cure: leave it out. He has
teeth of his own; the effect only shows what his bite does. **When the third version of an idea is still not good, the idea is wrong.** On the way: spikes of rock made with the block for ice crystals looked like ice (cure: matte, five-sided, darker where
they turn away), and dust that hid the animal (cure: a third fewer puffs, thinner).

**19. A woman twice as deep as drawn.** Ilka's side drawing had the grain of number 3, and the step that measures the build took the grain for her body: seat at its upper limit, 1.6. Cure: what counts as different from the page is measured on the page's
own edge; and a build that will not come near the drawing after two rounds is now a warning.

**20. Legs wrung like a towel.** First spin: the paws stayed where they were until the body had turned 80 degrees, and a bone turned 110 degrees in a frame. Cure: four short steps per paw instead of three, the first after 3 to 38 degrees, and a lifted paw
turns with the body it hangs from. Still the hastiest moment he has (67 degrees a frame, for one frame, in the air).

**21. An effect that was not there.** The arc of the tail was written from a large angle to a small one. The tool draws that as nothing and says nothing. An arc runs toward larger angles; to run the other way, turn it over.

## Ilka (2026-12-26)

**22. A dash like a stroll.** `failures/22_dash_like_a_stroll.png`, with its recipe beside it. She was to rush in low; she walked in upright with her fists at her chin. All five best takes of that beat scored below zero (-0.62 to -0.87), which was
the sign to read before any picture. Two causes, changed together, so their shares are not known. The words: "light-footed" and "nimble" say who she is, not what her body does. And `manner: light`: it takes points from every take that is wide, low or
leaning, in *every* beat of the move, and a dash is all three. Cure: no `manner`, and sentences that name the body: "crouches and dashes forward in a low lunge".

| The dash | Stroll | Lunge |
|---|---|---|
| Way and time | 1.2 m in 1.0 s | 1.5 m in 0.53 s |
| Hips above the floor | 0.93 m | 0.82 m |
| Fastest hand | 0.6 m/s | 2.2 m/s |
| Score of the best take | -0.62 | 0.04 |

**23. Better in one beat, weaker in another.** The same second run made her slashes wider (feet 0.41 m apart, not 0.24; hands 8.1 m/s, not 6.6) and her leap higher (0.47 s in the air, not 0.40). Her spin got weaker: the chest turned 243 degrees, not 301, and
the hands went 3.8 m/s, not 5.9. Not cured. Compare beat by beat; a run is not better or worse as a whole.

**24. A good stance taken for a bad one.** In the picture of the takes she seemed to wait with her feet together. Measured, they were 0.69 m apart, as in the first frame of her attack: the picture shows her from an angle at which one leg hides the other.
Cure: measure before throwing a take away.

**25. A jacket painted black.** The jacket is sand, its edge orange. Wiping the edge's colour out of the cloth wiped 98 % of the jacket, because sand and orange are neighbours in hue. Cure: only what is nearer to the edge's colour than to the cloth's
is wiped (16 %).

**26. The word "error" in good news.** One job waited for another by looking for "error" in its log and found `eye_opening_error_mm: 0.158`, a measurement. Both ran at once on one card and slowed each other. Cure: wait for the process to end.

**27. A crash that was one operation.** On AMD's gfx1151 (Radeon 8060S) the image service died as soon as it was given a picture, and drew well from words. The convolution that cuts a picture into tiles crashes in AMD's library there. Cure:
`forge/standins/comfy_gfx1151.py` starts the service with that one step done as a multiplication (largest difference 0.0001).

## Builds of Odalys and Ivo (`draw-body`, 2026-12-26)

**28. Wings for arms, hair for a chest.** `failures/28_wings_measured_as_arms.png` (above what was drawn, below what the engine took for the body). A build is measured on two drawings of the hero in a plain suit. Ivo's second one kept his wings, Odalys's long
hair hung beside her arms, and one side view was so grainy that nobody was found in it: a depth of nothing. All of it was averaged. The builds were 33 % and 36 % off. Cure: the suit drawing asks for hair tied at the nape, no wings and no tail; where two
drawings differ by more than 15 % the smaller number counts, because what is left in only ever adds; a drawing with nobody in it is left out, with a warning. Odalys: 1.2 % off.

**29. Clothes on a wrong body.** `failures/29_robe_on_a_wrong_body.png`. The engine had warned "cannot be brought near the drawing (247 %)", and the next step ran all the same: a quarter of an hour of clothes for the wrong woman. Read the warnings of a step before
starting the next one.

**30. Grain, number 3 again, now measured.** Clean pages measure 1 to 3, dirty ones 5 to 140, and nothing lies between (97 drawings). It grows with every picture made from a picture: the drawing of a robe alone, made from the drawing of the robe worn, was the
worst. Another seed cures it: 65 became 6, 55 became 5. Cure: `draw_clean` measures every body and clothing drawing, draws a dirty one again and keeps the bad ones in `grainy/`. Why the model does it is still not known.

## Clothes and hair of Ilka, Odalys and Ivo (2026-12-26)

**31. Wide sleeves torn off at the waist.** `failures/31_sculpted_bell_sleeves.png`. Odalys's drawings were right; the sculpted robe was not to be saved: the engine takes every sleeve in to the arm, and the sash tightened the part that hung beside the waist.
Cure: not another repair but another way. A closed robe is now grown from the body (`grown: true, closed: true`), with `bell: 0.26` for sleeves that hang that far below the wrist and belong to the arm alone.

**32. A tabard as a poncho.** `failures/32_tabard_as_a_poncho.png`. A piece that falls was closed round Ivo's arms. Cure: `panels: 0.33`, the same grown robe as one panel in front and one behind, open at the sides.

**33. Gloves in the air.** `failures/33_arms_hidden_under_nothing.png`. With a coat and gloves the engine hid the whole arm, sure that a sleeve reaches into a glove. Ilka's sleeves end at the elbow. `check-likeness` had said so in every run, "the art is #ebb877 and the character
#eeeeee": #eeeeee is the colour of the page, so there was nothing there. Cure: an arm is hidden only as far as sleeve and glove meet. **A colour that is the page's own means something is missing.**

**34. A fringe sunk into the brow.** `failures/34_hair_sunk_into_the_brow.png`. The head was larger than the sculpt's and swallowed the hair in front, its edge torn. Cure: `--spikes 1.12`. Its lower edge is still soft; from a battle camera one does not see it.

**35. A collar across the mouth.** A thin gold ring round the neck could not be told from the page once drawn, so it is built exactly (`kind: ring, bone: neck`). First it flew off where the chest falls away, then it lay on her chin, which counted as something to lie on.
Cure: one stiff ring, bent over the shoulders like a saddle, as low as it can lie on what is below the neck.

**36. Bare fingers in whole gloves.** `fingers: true` coloured a glove the base body already had, and did nothing, silently, on a base without one. Cure: the hands are cut out of the skin as gloves of their own.

Not cured yet: at a quick walk the lifted paws are a little hasty (35 degrees a frame).

**37. A crossed slash drawn over a downward swing.** In Crosswind, both hands rise together and drive down together. Check the blades without the graphic before choosing the effect. Use a single descending cut here and let the wind spread at the feet. The final hit keeps its original event ID `cross`. For review, capture every 60 Hz tick even when the source motion is 30 fps. Sampling alternate ticks can hide short flashes and the start of trails.

## Rejected attack previews, 26 December

* **Crosswind, 429-tick cut.** The return jumped to neutral during the last half-second. The first check stopped at the last authored tick. At 429 → 430 the planted blend gave way to ordinary recovery, moving the left ankle 30.2 cm, right ankle 21.5 cm and sword hand 24.6 cm in one tick. Record at least 60 more ticks and compare world positions across the boundary. Watch the exit in real time too.
* **First Gale, 138-tick cut.** Too simple and too little emphasis. The shoulders and wings did the work over planted legs. The two faint currents had little time to read before the impact ring covered the target. Test a weight-bearing load, wing-driven lift, visible air travel and a separate recoil and landing. Keep one damage event.
* **Noonbell, 132-tick cut.** Too simple and rigid. The hands moved between held positions above a stationary waist. The light sat beside the caster and the sigil did most of the storytelling. Lead the gesture with a weight shift, stagger the hands, follow the gathered light through release and let the torso and sleeves settle in sequence.

Replacement renders are review candidates until the artist accepts them. All motion and effects must play from the recipes in the stock player.

### Effects review, 26 December

* **Crosswind** accepted with the planted exit. Keep this cut unchanged.
* **First Gale, take 5** kept the lift and dive. The wind blades lacked force and the generic impact ring covered their crossing. An intermediate burst sent too many white spikes in every direction. Preserve the two colours, draw the impact along each cut and clear the centre quickly so the recoil reads.
* **Noonbell, take 6** kept the casting dynamics. The disc, plain pillars and generic star gave the light little sense of weight. The next test exposed the floor circle sliding after the recoiling target. Lock it at contact and check that the upward flare, floor ring and pillars share a centre.

### Motion review

* **First Gale, take 8** accepted. Retain the wing dive and two-colour slash impact.
* **Noonbell, take 8** rejected for stiffness. Repeated ease-in-out keys brought the wrist, shoulders and body to rest together. The short toss read as throwing a solid object. Carry the gesture through the keys, keep the chin up, let the free arm trail and give the light its own looping path. Check headroom and the target silhouette at the low point of the spiral.

### Noonbell motion source

* **Take 10** rejected. Smoothing the curves between authored poses still left the performance stiff. Retain the spiral, replace the body track with prompt-generated motion and time the light to the wrist in the rendered clip.
* A single long description can produce a raised arm held in place for most of the shot. Compare the wrist against the head, watch the opposite arm, torso and feet, and inspect the downbeat before choosing a take. A high peak alone is insufficient. Try separate short movement sentences when the lift and follow-through collapse into a single pose.

* **Noonbell, take 14** rejected. The conductor gesture looked awkward beside Crosswind, the cuffs obscured hands and the spark and brief hit lacked weight. Use connected motion beats, inspect both wrists through the lift, and time the light separately from the damage event. Increasing the sigil lifetime alone left the original 18-tick fade onset unchanged.

## Dunstan • Faultline

- The portrait redraws lost the beard shadow and made him younger. Compare
  the level face crop directly before accepting a redraw. Tiny isolated
  highlights can also yield a degenerate iris hull. Retry hue detection and
  keep the base eyes when there is no area to fit.
- The first side view appeared to connect. The measured maul segment missed
  the chest by 0.663 m on the slam and 0.410 m on the sweep. Changing the
  actor facing and then the held direction brought these to 0.012 m and
  0.005 m on the study with the chosen takes. The impact effect is anchored
  to the target and cannot prove a hit by itself.
- Rotating the whole clip carried the boots around the hips. The stage
  analyzer found 2.14 m of left slide and 3.15 m of right slide. Explicit
  floor marks brought the longest slides under 7 cm in the first step
  trial, but changing leg reach moved the second hit by several centimetres.
  Check the weight transfer and both contacts again after a stance change.

## Wind that is a picture of wind, 27 December

- **First Gale, take 8** was accepted for its movement, and its effects still felt "a little less" to the owner. Looked at frame by frame: both blades were flat cards that faced the camera and never changed
  size or shape on the way, both left from his breast and not from the wingbeat, nothing in the air or on the floor answered them, and blue against orange read as ice and fire. The camera also cut him off at the hit.
  Cure: five effects in three dimensions, one for each thing the wind does. `VFX_Gale_Gather` (drawn in), `Beat` (thrown), `Blade` twice (`travel`, a `rotation_deg` each, the second with `recolor`), `Wake` along the
  floor, `Impact`. The movement is untouched.
- On the way there: a blade made of streak textures alone is threadbare. Put one untextured sheet under them (`Ring` without `texture`), bright at the edge and gone at the back. Two rings that face the camera
  with an X in them are a gun sight, not a blow. Splinters do not pass for feathers: the feather is a picture of its own, drawn by `fx_recipes/textures/feather.py`.
- An effect whose build fails leaves the old one in place, and the film looks as if nothing had helped. The build script now stops there.

## Dunstan's armour, 27 December

The first version was typed in as numbers and looked like boxes. The owner was not satisfied. It is now drawn plate by plate and fitted by `draw-outfit`. What went wrong on the way, in order:

- **Grey plates over the green coat came back empty**: over several layers the model adds nothing. Cure: `bare: true`.
- **Shown his whole suit, it drew the breastplate** when asked for a knee guard. Cure: `art`, a crop of that plate alone, and `close`.
- **Grey steel on the grey dummy could not be told apart**: "the outline missed the body". Cure: grey pieces are drawn on a pink suit.
- **The hip plate split in two, the greaves had green strips down the sides**: plates drawn on the skin were cut to their outline on the padded surface, up to 8 cm further out,
  so the front and the side view no longer met. Outline and paint are now read on the bare body.
- **Knee guards 23 cm wide and grown together**: the other leg and the layers above counted as lying underneath. Only what is worn on that limb counts, and a cap keeps its drawn size in centimetres.
- **Shoulder, elbow and knee plates black**: the step that tidies a coloured rim goes by hue, and dark green is so near to neutral that the steel itself passed for rim.
- **A second green rim inside the hip plate, smeared elbows**: two drawings of one plate pasted together. A plate on a limb gets one rim along its real edge, a dome is painted from the side it faces.
- **Hair like curls, bald at the temples** in 3 settings of `--spikes`. Cure: `--cropped`.
- **Beard shaved, irises smudged, a shadow on one cheek** in the portraits. Cure: `--words`, `--no-keep` with a face this small in the art, `--even-light`.
- **Trousers half as bright in front as behind**: each side is drawn separately. Give the shade in the words ("very dark forest green").

## Dunstan's whole suit, 27 December: four stills to an accepted one

Plate by plate (above) was sent back: "the 3d model does not match well". The plates were good and the man was not: narrow, with the parts strapped on. `draw-suit` sculpts him whole. What the next stills were sent
back for, and what it was each time:

| The owner saw | Measured cause | Cure |
|---|---|---|
| Knees and calves thicker than drawn | The sculpt's calf was 0.117 of his height wide, the drawing's 0.095 | The sculpt is pulled onto the drawing's outline in three views; most of it now lies within about 1 pixel |
| Warped hip guard, wavy chest seam, melted arm and elbow plates | One cause for four faults: the drawing was stretched row by row to fit a sculpt that was off | The other way round: the sculpt gives way, the drawing is the paint and is moved only stiffly |
| A messy blob behind both shoulders | Three things. The rear rim of the shoulder guard was given to the back plate (a reach limit of 0.24 m, now 0.36). The idle held his arms otherwise than drawn. The suit was fitted without the roll the pose solver gives an upper arm when an elbow bends: 16 degrees | Fitted with the solver's own hinge rule (`as_bent`), idle taken from the drawing: upper arm 0.3 degrees off |

Also learned on the way:

- **The far leg in a side drawing pulls the near one out of shape.** It is painted out first (`near_side`). "Remove the far leg" took the armour off as well; "both legs exactly side by side, the near leg covers the far leg" worked.
- **The middle of a drawing is not the middle of its outline box**: 8 to 10 pixels off here, enough to bend a centre seam. `middle_of` looks for the line it is most nearly the same on both sides of.
- **A sculpt has hidden hollows.** Their walls came out as black rags at the hips. What no view sees is dropped.
- **Two pieces that touch must be moved together.** Fitted each for itself, the kneecap and the cloth behind it parted and showed slits.
- **Six complaints were two causes.** Measure before mending: each fault mended for itself would have been six patches.
- **Look at the date of a render before judging it.** Twice an old picture was taken for the new one.

Open: the green rim of the elbow guards is weak.

## Dunstan's face, 27 December

- **"It looks like a trim by his jawline"** (the owner, of the beard). It is painted from a picture taken from the front, and that shows nothing beyond the edge of the jaw; the fade to bare skin began right there.
  Now the last centimetre of it is laid on again beyond the edge, and thins out 2 to 4 cm under the chin. Laid on mirrored it made a herringbone, and with the edge drawn up to the nose it gave him a hairy nose.
- **Eyes nearly shut** in a close-up, though the check said 0.1 mm error: the shadow under his brow had been read as the iris, 0.77 of an eye height too high, and the check compared the eye with that reading.
  A check that shares its source with the thing it checks cannot fail. The full figure looked fine: **look at the face from one metre as well**.
- **Pale skin**: the step that takes painted shadow off asked for a "light tone" and got one. The tone of the art is now put back by numbers, not by words.
- **Chin in the collar**: the eyes stood 5 cm lower than drawn, with 18 cm from eyes to hair top against 13 in the art. The skull was too tall, not the neck alone too short: `crown_scale`.
- **"The face lacks his original definition, the thick neck isn't present, from the side views it looks incredibly deformed"** (the owner). Three causes:
  - The head had only ever been fitted from the front, by 68 points without depth. His profile was the base's: sloping forehead, sunken mouth, chin drawn down and forward. I had looked at the side view and still went on to the attack.
    Cure: `draw-head` sculpts his bust and the head's skin is laid onto it; it moved by up to 41 mm and now lies 0.5 mm off the sculpt.
  - The neck was scaled by a number (1.4). It now comes from the sculpt, about as wide as the jaw, and runs straight into the skull.
  - Evening out the light had wiped away the furrow, the forehead lines and the hollows of the cheeks. `--creases` keeps them.
- On the way there, each of these gave a monster before it gave a face:
  - The sculpt's landmarks carried over from the picture by its outline lay 2 cm too low (nose onto lip, chin onto neck). They are read off a render of the sculpt itself now.
  - The nearest place on a sculpt is the wrong one for a neck: next to the jaw that is the jaw. The neck is measured straight out from its own middle.
  - A sculpt's head is deeper than the skull, for it has its hair on. The neck behind it stood out like a hump until its depth was drawn in to match.
  - Smoothing the shape to get rid of folds took the cheekbones with it. Smooth the light (the normals), not the shape.
  - Thin sheets on the skin (brows, iris, teeth) are cut by any new curve under them and have to be laid down again.
  - Hair is fitted to a skull: a new head needs its hair made again.
  - Repeating a patch of drawn beard makes a carpet. The sideburn is made of strokes in the beard's own colours.
- **"There is a discrepancy between where his beard bottoms out and his neck"** (the owner). The beard stopped before the jaw did, and the bare rest of the jaw read as neck. It now runs to the jaw's edge and ends there in a dark
  line, with the jaw's shadow on the neck. The rule above, thinning out 2 to 4 cm under the chin, was wrong for him.
- **A narrow, V-shaped chin**, two causes: the redrawn portrait had another man's jaw (cure: `--as-drawn`), and the chin hung 4.6 mm below the drawn one, which makes a wide chin narrow at every height. Width at the bottom
  of the chin against the cheeks: drawn 0.30, was 0.21, now 0.28.
- **"We don't want it looking blobby"** (the owner, of the neck). It had the right shape in one flat tone. Its tendons, hollows and shadow are now drawn from two sides (`draw-neck`) and laid on.
  - Hidden places filled with the nearest colour turned black, for that is the ink of the jaw: they get a plain shadow.
  - The pink edge the skin shader puts between light and shadow ran across the painted neck as a stripe. It was a bald stripe along his jaw as well, for it is one flat colour laid over the hair. A painted neck or beard has none now (`terminator_scale`).
- **A white line under the lip**: the lower edge of the tooth strip, which leans forward. Teeth now stay 3 mm behind the skin everywhere.
- **"Dented or bruised"** (the owner, of his temple). The key light grazes the side of the face, and there the smallest hollow becomes an island of shadow. The side of the face takes its light as one even curve now; its shape is
  untouched.
- **Irises gone from the side**: they were a flat plate standing in front of the eye. They follow the ball now.

## Dunstan's Faultline as one movement, 27 December

- **First take**: hands up to 1.05 m apart on one shaft, the maul never over his head, and he never stood up again. The judge scored none of it. Wishes for a beat now: `grip`, `high`, `stand`, `bow`.
- **Second take**: his trunk folded flat in the slam and the gorget hid his face. `lean` looks at the mean; `bow` at the deepest moment.
- **The maul 0.4 m under the floor**, and floating at half a metre once that was corrected beforehand: his real hands sit 0.25 m higher than those of the body the movement was made on. The floor stops it while the game runs (`heavy_head`).
- **`swings: auto`** took the raise for a blow and whipped the head through his legs. For a move this long the recipe says where the weapon points (`blade`).
- **The left hand let go as the idle began**, and the tip jumped 0.38 m. The handover check looks at hands and feet, not at the weapon, so it passed.
- **The collar gaped, the back plate stood off like a hoop, his head sank out of sight.** Not the plates' fault: his neck bent up to 51 degrees and his back 40 inside solid steel. `hero: {plate: 18, collar: 11}` holds both,
  and he hinges at the hips. **Rule**: what a costume would not allow, the movement may not do.
- **Bare skin through the armhole**: under the collar's rim the neck is painted as cloth (`face_portrait: {neck: {cloth: ...}}`). A red patch stayed: the outline of the neck's open lower end, seen from inside, in skin tone.
- Effects: a flat cylinder has no lid and looks like wire; a ground effect tied to a crouching `caster.root` sinks into the floor.
- Brow ends cut off square: the base's strip is shorter than his drawn brow and is drawn out to it now. A blue arc over one eyelid: his iris is larger than the base's; the lids are brought in front of it.

### The owner's four points on that film

- **"The weapon is clipping the floor from the very start."** `heavy_head` took the head for a ball of 21 cm; it is a block 60 cm long, and its corners went in, in the idle too. It takes half sizes now:
  `[0.977, [0.147, 0.17, 0.302]]`. The lowest corner rests on the floor.
- **"A bit more acceleration... he also seems like he is struggling."** The raise took 62 ticks, then he hung nearly still for 28, and the speed within each part was even. Now 38, hardly a breath at the top, and every `curve`
  gains speed up to the blow (slam at tick 80, was 126; the head falls at 48 m/s, was 23). He also leaned back 24 to 29 degrees on the way home, as if the maul pulled him: `stiff_shell` lets hips lean back 8 at most. **Rule**: strong is quick from the first tick
  and upright; slow and leaning back is weak, however big the weapon.
- **"You can see through rings and gaps in the armor."** The cuirass is a barrel, the body in it slim, and the cloth followed the body. A padded coat fills the barrel now, up to the neck and down over the waist.
- **The shoulder guards stood off like wings.** They copied two thirds of the arm's whole turn, its spin about its own length included. See "The shoulder guards do not move with the arms" below for the cure that held.
- **"His rear arm is drawn behind his body."** The lower end of the shaft ran into his chest and the left hand went after it. The runtime now keeps the shaft and both hands ahead of the trunk (`girth` in the rig, measured when he is
  compiled), after everything else that moves the shaft, for reaching for the handle drew it back in.
- **The maul jumped a quarter of a metre** on single ticks, seen in the head's speed and not by eye. Two causes: with neither hand in reach the shaft went all the way to his chest, and stopped short of it on the first tick something
  was in reach; and the actor's heading turns on the tick the idle takes over, though his body does not. The shaft goes where the hands come nearest now, and his facing is read from his shoulders. **Rule**: print the speed of
  the weapon's tip per tick after every change to a hold; a lone peak is a jump.
- **"The shoulder guards do not move with the arms."** Four ways failed: two thirds of the arm's turn with its spin (wings), without its spin, 85 %, and little when low and much when high. A share of a turn always leaves the
  guard somewhere between shoulder and arm. It is strapped to the arm now and follows all the way; its outside points away from the body whatever the arm's own spin does.
- **"Hand grip is bad in places. Check the snapped wrist at the end."** The hand was turned by the weapon alone. Where forearm and shaft ran the same way the wrist broke by a right angle, 71 degrees and more. A round shaft turns in the
  fist, so now the knuckles go where the forearm comes from, the handle lies across the palm, the elbow swings out for the rest, and the arms stay a little bent (91 % of their length at most: a straight arm has nothing to give).
  Worst wrist 38 degrees, at the last blow.
- **Two hops of 15 cm** while he lowers the maul: the push out of his body set in within a tick or two. What the grip is moved by now changes evenly.
- **Sky through the collar** from behind: one looked in through the armhole and out over the far shoulder. The coat is high behind the neck now.

### After he was accepted all but the ending, 28 December

- **"When he walks backwards he is leaning backwards too."** Hips 8 degrees back, the most `plate` lets through: whoever walks back with a weight held out leans against it, and the model learned from such people. `leans` holds them 5 degrees forward.
- **"The hammer seems to spin in his hand for no reason."** A recipe could say where the shaft points and not how it is rolled. With the forearm along the shaft the roll follows from nothing. `faces` says it now.
- **"His idle grip looks nonsensical."** A maul held out at 45 degrees by bent arms. He sets it on its head now and leans on it. Four things were in the way: the hands a few millimetres too low, and the solver tipped the head onto a corner
  (the height comes from the head now); over that corner the hands must rise 4 cm, or it snaps 16 degrees in two ticks; the last step of his left foot dragged it 17 cm along, for its place was measured from his feet;
  and it turned 42 degrees with him where the idle takes over.
- **"He does a lot of shimmying after he has planted the hammer."** The idle was still the one of a man with a weight in his hands: his trunk turned 46 degrees to and fro, about a hammer that stood still. **Rule**: when a hold changes, look at
  the idle again for five seconds, not at one picture of it. `breathes` holds one pose. At 2 degrees nobody saw the breath in armour, at 4 one does.
- **A dark spot on the shoulder plate** in the new rest: the sleeve came through. It was the arming cloth, found by leaving out one layer at a time: drawing it further in made the spot smaller and never cured it. Leaving it out on the outside only did not either: what came through were faces
  on the inner side of the joint, which the raised arm pushes up. It ends 23 cm from the joint now (at 18 some lay just behind it: in the stance the suit is cut in they are further off than in the finished model), and where the padded coat lies, which also cleared a dark slit at his collar.

## Odalys's Noonbell made anew, 28 December

- **The cut before it**: the target was pushed 1.4 m out of the light that was to strike them (every hit knocks back: `knockback: 0`). The sun went out for two ticks between flight and descent. Only her arms worked; her body was held still by pose offsets.
- **First new movement**: "sinks to her knees and scoops" gave a kneel with the back folded past 90 degrees, and the arms never came over the head. Words for the lift alone ("rises onto her toes, arms high") gave the lift. `stand` and `bow` per beat hold her up.
- **A turn "in small steps"** was made because the turn hops. It hopped less, and the throw after it became a push at chest height. The livelier turn was kept: **a beat carries into the next, so a calmer one makes the next one calmer.**
- **Her face was gone when she looked up**, only hat brim and chin: a dancer throws her head back 50 degrees. `hero: {collar: 14}` holds any neck, not only one in steel.
- **Knees through the robe.** More padding (`leg_clearance`) only moved the place where they came out. The shader took cloth to the nearest side of a leg, which is behind the knee as soon as the knee is half through. In a closed skirt the way is always outwards now.
- **The hem flew up to her hips in the turn.** Heavier springs did not help: her own legs pushed it up. The bend per joint is limited after the legs have had their say (7 degrees; at 4.5 before the legs it still rose), and what of a leg then sticks out is covered as above.
- **Two suns for three ticks** at each hand-over of the light. A light is last seen two ticks before `t` + `duration`, so the next one begins there.
