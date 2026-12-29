# What went wrong, why, and what changed

A record of every hero or skill that was sent back, kept so that the engine learns and not only the person who made it. One entry per judgement of the owner. Write the cause only when it was
measured or shown; mark a guess as a guess. An entry is closed when the engine, a check or a guide prevents it, not when one hero was repaired by hand.

**Who is who.** Ilka, Odalys, Ivo, Dunstan and Skarn are the demonstration characters, in `project/samples/demo`. "The duellist", "the night duellist", "the brawler" and "the young mage" are heroes of a game that was made with Lumina;
they are not published, but what went wrong with them is worth as much. *Owner* is the person who judges.

## Three accepted characters had bad eyes, and nobody had looked closely (owner, 2026-12-28)

"There are definitely some eye issues there. Odalys looks cross eyed and the others have issues too." Found while making pictures for the showcase: every film had been judged from a distance.

| Seen | Measured | Cause | Now |
|---|---|---|---|
| Odalys looks cross-eyed | Of one iris a trapezoid was read, 47 pixels wide, of the other a sliver of 29, and both were stretched to a full iris | Brown eyes in cream whites on tanned skin: the glints were taken for the white. A better rule existed, but "both found, one less than 1.7 times the other" was good enough to stop before it | **Closed:** the two must be within a third of each other and fill 0.6 of their box; only when no rule manages that, the old test counts |
| Ilka's irises plain green, Ivo's plain black | | Both were compiled before the pupil was painted from the drawing, and never again | Compile again. **Rule:** before a release, make every accepted character again with the engine that is released |
| A hollow grey eye where a fringe lies over the eye | The hair's own picture had an eye on it; the bald head was clean | The drawing lies a little beside the lock it paints | Closed in `draw-hair` before this; the old hair had to be painted again. The drawings and the sculpt are kept, so it takes minutes |
| Hair lies over one iris, in the iris's own round shape | On the masks the eyes and brows hang from the hair | An iris is not skin, so it was taken for hair, and the lash line joins it to the fringe | **Closed:** near the head's own eyes and brows, whatever still looks like the bald head it was drawn over is no hair. Locks across an eye stay |
| Ivo's fringe ends in one straight block above the brows, and ears are covered | On the mask the skin between the strands counts as hair | Holes in the hair were filled, meant for the lights on it. A brow under a fringe closes the skin between two strands off, so that was a hole too; the thin tips were lost to the same cleaning | **Closed:** a hole stays open where the drawing shows the bald head or its colour is plainly skin, and thin tips grow back |
| A scrap of hair hangs over Ivo's eye, seen from one side | One connected piece, nowhere inside the head: not loose, not sunk | A black lock over a black brow looks like the brow, so the check above cut it in two | **Closed:** a lock that goes on below the brow is not cut there |
| Ivo's locks and the hair round his ear have saw teeth | The open edge turns by 41 degrees at every step | Edges were smoothed, and then the skin was cut out of the hair, face by face | **Closed:** smoothed again after the last cut: 18 degrees |
| The shaded side of a tan jacket is sage green | Shade over what it is a tone of: 0.46, 0.82, 1.30 for red, green, blue. It should be about the same for all three | The tone was made from the cloth's main colour (tan) and laid on in proportion to the mean of its picture, which orange borders had pulled to red. Every garment of two colours had it, more or less | **Closed:** the compiler writes the main colour down (`shade_of`) and the shader divides by that. 0.51, 0.46, 0.44. Compile older heroes again |
| A face looks made of flat pieces in `check-likeness` and smooth in the game | The bundle's normals are smooth; the check lit each triangle by itself | The check pictures were made like the guides for the image model, where nobody minds | **Closed:** lit as a game lights them. *Before mending a face for what a check shows, look at it in the engine* |
| A hero pack that passes the check brings a script along | Put the engine's own archive before the zip in one file: the check reads the zip, `load_resource_pack` mounts the other one, scripts and all | The engine tries its formats in turn and does not go by the ending | **Closed:** a pack has to be a zip from the first byte to the last. More in [SECURITY.md](../SECURITY.md) |
| Odalys's arms end in her dress: hands, and no sleeves | Half of each sleeve lay inside the skirt, up to 14 cm deep. Not an order of drawing: the skirt really was in front | Hands were brought out of a closed skirt, the sleeve round them was not. And the skirt was taken as it hangs at rest, while her thighs carried it forward by up to 65% | **Closed:** the compiler marks which points are sleeve; every tick the skirt's shape is read from its strands, and a sleeve inside it comes out on the side where the hand is. The pose stays as it was |
| Her two sleeves hang through each other when her hands meet | Seen in the first pictures of the row above, in the opening of her attack | Each sleeve was kept out of the skirt, and nothing kept it out of the other. Pressing both flat against a plane between them made thin points of them; and where one forearm passes over the other the plane tips over and throws an edge out sideways | **Closed** for arms side by side: a sleeve swings aside, more the lower it hangs, and only the rest is pressed. While one arm passes over the other the rule fades out, and for those few frames sleeves can still touch. Planned for 0.2: sleeves on strands of their own that give way to each other and remember which one lies on top |
| A gold dotted line runs down a blue skirt | 95 points of 60,000. Two causes were guessed and mended first (the sleeve cutting through; the lining's gold in the room between patches) and neither was it | Seen from the side the sleeve hangs before the skirt, and the skirt's outermost faces shared paint with the sleeve's rim | **Closed:** such faces take the cloth's colour beside them. *Find the points that have the colour before mending anything* |
| A thigh and an elbow come through her robe in the turn | The rule that leaves legs out under a robe existed; she had been compiled a day before it | Nobody had compiled her again. Her published recipe also had shorter sleeves than she wears | **Closed:** compiled again; shins and upper arms are left out too; the recipe is the one she was made from. **Rule:** after a rule about bodies changes, compile the demonstration heroes again |
| Dunstan holds his maul like a barbell, both palms up, until his first skill | After a skill the head stands on the floor. Before it the shaft lay across his arms | The hold his idle was made for was used while a skill played or ended, and not before the first one | **Closed:** the idle's hold counts from the first tick. All earlier stills of him had it wrong. *Look at a hero before he has done anything.* Open: a hand-written skill with neither a movement clip nor a weapon track still lifts the head off the floor |
| Brown trousers are drawn three times and then refused: "left out of every drawing" | 88 to 98% of good trousers were counted as bare legs (four of twelve heroes) | Skin was told by its warmth, and brown cloth is as warm | **Closed:** what is nearer to the garment's `colour` than to the drawn face is cloth. Good ones now 0 to 19%, truly bare ones still 71 to 97% |
| A 6 GB card is not enough for sculpting, though the sculptor holds only 4.7 GB | The whole card, not the program: 7.1 GB. The idle ComfyUI held 1.9 of it | Its buffers for moving models in pieces stay when the models go | **Closed:** `--disable-async-offload`: 78 MB left, 5.8 GB in all, drawings as fast as before. *Measure the card, not one program* |
| Every new drawing takes a minute or two, though the painting takes 4 seconds | Of 59 s for a new picture, 50 are the text reader looking at the reference: 15 s in one 3D convolution that cuts it into tiles, and everything twice | AMD's library is very slow at that convolution, though the tiles do not overlap; and ComfyUI also reads the unwanted words, which guidance 1 never looks at. The same operation had crashed another card two days before and was mended there only | **Closed:** `comfyui/lumina_fast_reader`. 63 s became 23, and 15 with the models kept on the card; two references 107 became 28. Mean difference of the drawings 0.3 of 255. *When a fault is mended on one machine, measure the same thing on the others* |
| An imported man has no eyes, and his face is one flat colour | Four of his pictures are called `baseColor`; one file on disk | The compiler named files after pictures without asking whether the name was taken, so the last one written won | **Closed:** a second one gets a number |
| An imported soldier runs lying on his back | His clip turns every bone but the root, which rests turned by 90 degrees | The clip reader began every still bone unturned instead of as it rests | **Closed.** It hit any Mixamo file saved by a program that lays its armature down |
| An imported knight's steel is black | Ink lines cover 48% of the painted part of his picture | The whole sword is one patch of colour a few pixels wide; every edge's line landed in it | **Closed:** over 30% a material gets no lines inside and says so. The five demonstration heroes stay under it |
| A brown coat is shaded like an eyebrow, a soldier called Vanguard like steel | `brow` is in *brown*, `guard` in *vanguard* | Name rules matched inside words | **Closed:** they look at what stands around it |
| In a game, all five packed heroes are bald | `hero.json` lists nothing they wear | The packer took the hair off, because its path means nothing on another machine, and only put back what the pack's own recipe named a second time. It said nothing | **Closed:** what the character's recipe put on comes along; what is not there is named in a warning. Found only by opening the files in an empty project |
| Sculpting needs 12 GB for a moment | 5.9 GB while it draws, 12.1 GB while the surface is read | TripoSG sorts tens of millions of points on the card, for an order nothing uses, with the drawing part still loaded | **Closed:** our own reader, same mesh (7.42 million triangles both), 4.5 GB. Half the grid also fits, but makes stairs on a nose |
| Ivo's face is somebody else's: rounder, younger, thin arched brows, hardly a nose | Nose 19% shorter and mouth 16% narrower than in his art | The model that draws the portrait was shown his forehead only: the face was looked for by its skin colour, and black hair cut it off at the brows. Odalys lost her mouth and chin the same way, Dunstan escaped because `--as-drawn` cuts differently | **Closed:** the face detector cuts out the whole head (`portrait/crop.png` shows what the model saw), and attempts are ranked by the proportions of the art. Same model, same seeds: 3% off |
| A head sculpted for Ivo has a lump for a chin and gaps at the ears | The skin moved up to 39 mm | `draw-head` was made for a square, bearded head; a slim one with hair pinned back confuses it | Rejected. A good portrait alone gives him his profile |
| Ivo's belt is a grey line on his tabard | The belt stood 8 mm inside the cloth; the report had said "tabard shows through belt" two days earlier | It went round the piece with the most points, the shirt | **Closed:** round a closed coat or tabard whenever there is one. **Rule:** a "shows through" of more than 50 cm2 is a fault, not a remark |
| A second Skarn from the same recipe: no tail | The tail hung one joint above the one the hind legs meet at | The rig model puts it there or on the hips, from one sculpt to the next, and only the hips were asked | **Closed:** `draw-creature` brings it to the hips |
| A fighter sinks into the floor in a sample fight | The clip rises 0.67 above its start and was entered at its highest point | A clip entered half way counts from where it is entered | Another clip, on its feet. For a leap use `root_from: clip` |

**Rule:** look at every face at arm's length, `res://tests/face_close.gd`, before a character is accepted. Take the hair off once: it tells which of the two is at fault.

## The brawler's ultimate, version 3 (owner, 2026-12-27): the blows are good, the ending still wrong

"If you zoomed the camera out more, you'd see the walk cycle is wrong and jerky." "In the kill version his face randomly clips about." "The smile in the living version is honestly confusing as a viewer."

- **The walk.** Measured from the side: the hips go between 0.5 and 1.0 m/s within one step, the left foot slides 0.28 m/s while it stands, and the head bent down after a low camera. A close shot had hidden all of it.
  **Rule:** judge a walk from the side, zoomed out to the feet, before it is staged. **Closed:** a beat of kind `walk` is scored on its pace, its
  standing feet and its stride. The first walk made with it had even steps that were far too small: 2.8 seconds for 1.2 metres. Give a walk the time it needs and no more.
- **Popping home.** The next version cut from the last pose to his place: "He just pops there." **Rule:** every skill ends with a way home that is seen, a walk or a spring back, and so does its short form.
- **A glide nobody had seen.** Found by us in the full formation: the ways home covered up to 56 cm in one tick, the walk slid three metres in under half a second, and he ended up to 20 cm beside his place on the
  right side. All films had two fighters. **Closed:** `way` says when the distance is covered; the leap home of the brawler's basic attack has it too.
- **A hitch between beats.** Measured: where the walk ended and the turn into the stance began, the hips fell from 0.7 to 0.24 m/s in one frame. **Closed:** seams that jolt are mended when the movement is made.
- **The face.** The head changed between looking ahead and looking at the camera within a few frames, twice.
- **Two endings told apart by a face.** A viewer who does not know the hero cannot read it. **Rule:** endings differ in something seen from across the field. Now the fire: it goes out with one swing if the enemy
  fell, and the blade still burns if they stand.

## The brawler's ultimate, version 2 (owner, 2026-12-27): better, not there yet

"The first hit is weak and barely looks like a thrust." "The third swing up looks weak now. Given the chop was two handed, this should be too." "The flame columns are around the enemy instead of on them."
"The sword is meant to be over his shoulder, but it goes to the side." "His actual walking is waddling." "Look at his character sheet for what the smile should look like." The chop and the columns were praised.

- **Weak blows.** Measured: at the hit the hands were 86 cm apart (sweep) and 90 to 120 cm (rip): blows with one hand and the arms flung open. **Closed:** a beat takes `together`, and `two_hands` holds the grip.
- **A blade seen from its end.** `blades_point` is [to his left, up, ahead]; it had been written as [ahead, up, to the viewer], so the rip and the sword on the shoulder pointed away from the camera. The guide says it now.
  A blade that lies on a shoulder has to follow the body: work out its direction from the shoulders frame by frame.
- **The waddle.** Measured: feet 40 to 50 cm apart sideways, hips swaying 15 cm, and the clip played a quarter too fast. **Closed:** a beat takes `narrow` (now 5 to 20 cm); two ticks for every frame of a walk.
- **A blow that stays on its knee** is weak whatever the arms do: `stands` at the end of a blow makes the legs drive it.
- **The face was made up, not looked up.** The sheet had every face drawn, and forbids a frightened one. **Closed:** `mouth.grin` (teeth shut), `eye.stare` (iris large and whole) and `eye_glow` for anybody. `eye.surprised`
  shrinks the iris to four fifths and hides half of it under the lid.

## The brawler's ultimate, version 1 (owner, 2026-12-27): sent back

"During the smirk his irises aren't drawn at all." "It needs a bit more than just one slash." "The stumbling backwards afterwards feels wrong." The columns of fire at the last hit were liked.

- **No irises.** Measured: he looks at the enemy with the chin down, so the eyes turned up by the full 4 degrees, and in a narrow eye the iris was wholly under the upper lid. **Closed:** upward they
  turn 1 degree at most (`EYE_LIMIT_UP_DEG`), for every hero.
- **One slash.** The plan said one blow and it was approved on paper; on the screen a single hit after four seconds of preparing was too little. Now three, each bigger than the last, and each leaves its own fire.
- **The end.** Kneeling and walking backwards read as weak, though the plan meant spent. Now he turns his back on the fire and walks to the viewer; the cooling blade shows the cost, and a cut takes him home.
- **Found on the way.** A camera that follows a falling enemy sinks through the floor: hold on the place (`follow: world`). A corner of the mouth that goes up alone needs `face_sides`. `watch` above 0.2 on
  somebody who stands behind him hides the face under the hair.

## A phone fight: who is not seen is not calculated, and nothing is read or built mid-fight (Galaxy S20, 2026-12-27)

Eight heroes, `phone_medium`, first 100 seconds, against the same fight before these changes:

| | Before | After |
|---|---|---|
| Middle frame | 22 to 26 ms | 17 to 19 ms |
| Slowest twentieth | 34 to 37 ms | 33 to 35 ms |
| Starting an ultimate | 114 to 146 ms | about 60 to 70 ms |

- **A hero faded out completely is hidden, and neither posed nor simulated** unless the skill moves it. A step with six of eight gone costs a third. Fading in tenths ended a rounding
  error above zero, so a test on "opacity is 0" never came true: small remainders now count as 0. Whoever the skill hits (`target_slots`) is never faded.
- **A skill's recipe took 80 to 95 ms to read** in our own YAML reader, at each ending's first play. `pack-hero` now writes it as JSON, which is still YAML, and the engine's own reader
  takes 1 to 4 ms. That reader could also build objects, so a pack may only use it for plain data; the rest goes the slow way. `LuminaHero.open` reads all recipes and movements.
- **The first fade, burn and glowing blade built new shader versions.** `LuminaHero.enter` builds them (`LuminaActor.warm`).
- **Still open: the first time an effect is drawn it stops the picture**, up to 390 ms in the first skill after launch. Play each skill once behind the loading screen.
- **Do not time frames with `delta`.** The engine cuts it off at `max_physics_steps_per_frame`, 50 ms in our test: "no frame over 50 ms" was that limit and not a result. Use
  `Time.get_ticks_usec()`.

## Memory: Android ended the game after three minutes (Galaxy S20, 2026-12-27)

Eight heroes, our longest phone test so far: the app grew from 0.8 to 6.4 GB and was killed. Every earlier test ended within a minute and only looked at speed. Redot's own
counters stayed at 93 MB: the loss is in the phone's OpenGL driver.

| Drawn, an empty stage | Lost per frame |
|---|---|
| Smaller picture (0.85) and smoothed edges (MSAA 2x): `phone_medium`, `balanced` | 222 to 318 KB, about 12 MB a second |
| Smaller picture alone | 0 |
| Smoothed edges at full size, no glow | 0 |
| Smoothed edges at full size, with glow | about the same as the first line |
| Glow, lights, heroes, skills, interface, without smoothed edges | 0 |

A first repair, smoothed edges at full size, still lost memory: the glow had not been part of that measurement. Measure the combination that ships, not its parts.
**Closed in the stage:** on a phone's OpenGL no profile smooths edges; those that asked for it draw at full size instead. A game must not set `msaa_3d` there itself.
A desktop card does not show it. **Test memory on a phone, for minutes,** with `RssAnon` from `/proc/<pid>/status`; the engine's counters miss it.

## The young mage's spark, seen from every place (owner, 2026-12-27): she does not look at the enemy

> "This may be something to check with each of the 8 positions to make sure when they attack they aim correctly at the enemy and not the camera."

Every hero had been judged from the left team's front place alone. Measured over all 32 pairings, degrees between head and enemy, average over wind-up and throw:

| Place | Before | Now | Cause |
|---|---|---|---|
| Left team | 0 to 50 | 0 | The body faced straight across the field, whichever enemy was meant |
| Right team | 58 to 122 | 0 to 1 | The throw is drawn turned to her left. On the left the opening to the camera takes that away again; on the right it adds to it |

`look_at: target` moved nothing but the eyes, by 8 degrees at most. **Closed for performances:** `heading`, `watch`, and `aim_check.gd` for any pack.

**The cause behind most of it was one, in the stage, not in the heroes** (the owner asked: "Is the aiming problem a per character issue?"). Skills are written for the front pair, and
steps, turn and camera were played as if everybody stood there. Hidden so far, because every film showed the front pair. Hits of the duellist's ultimate against others landed 2.5 to 6.4 m from
the enemy instead of 0.2 to 2.1. Now steps, turn and shots follow the line between the two (`_battle_line`). Measured over 32 pairings, with the old packs:

| | Hits as far as written | Both in the picture as often as from the front | Head, places apart |
|---|---|---|---|
| The duellist's ultimate | all ten | yes | 61 degrees before, 4 now |
| The night duellist's ultimate | not measured | not measured | 59 before, 0 now |
| The brawler's basic attack | second hit; the first within 0.4 m | yes | 69 before, 17 now |
| Three Cuts | the three cuts | yes | 80 before, 40 now |

What is left differs between left and right only: how far each movement was drawn to one side. `heading` takes that away, per skill; only the spark needs it badly.
**Two traps in measuring:** two packs of one hero share one folder in the game, the later one wins; and a headless window is square, so what is "in the picture" must be measured in a real one.

## Effects on a phone with OpenGL (2026-12-27): three faults, all closed

Found by filming a whole skill on the phone. Every still and every speed test before it had passed.

| Seen | Cause | Fixed by |
|---|---|---|
| Bodies and floor vanish while a fire flares, only with edge smoothing on | The effect copies the picture (a distortion) or its depth (a soft particle); the phone then loses the depth of the smoothed picture | Effects read neither on OpenGL; the Effekseer library was rebuilt |
| A blue or purple square where the air should shimmer | The copied colours come out wrong on OpenGL, on a desktop card too | Same: no distortion on OpenGL |
| White above the sky when the camera looks up | With glow on, OpenGL keeps the picture at a quarter of its brightness but fills in the background colour whole | A quarter of the background's energy in `lumina_stage.gd` |

What is lost on OpenGL: the heat shimmer, and smoke meets a body with a harder edge. Still open: from a low camera the plain background shows above the painted sky, on every renderer.

## Taking triangles out of finished heroes (2026-12-27)

Measured on two finished heroes of 221,000 and 384,000 triangles: over nine tenths are clothes and hair; the face has 3,000, the body 4,000.

| Seen | Measured | Cause | Now |
|---|---|---|---|
| Reduction stuck at 140,000 with 80 mm allowed | One coat's picture has 24,566 patches for 109,999 triangles | A point on a patch's edge may not go, and nearly all points were on one | Joined, laid out again, painted from the old picture. The same coat's hero reaches 60,000 with 1.3 mm |
| Joining made it worse at first | 185,000 left | The doubled points were still in the list handed over, and count as seams even when no triangle uses them | Only points in use are handed over |
| A hero stayed see-through when the character camera moved on to her | Opacity 0 and never raised again | Whoever is in focus is skipped by the fading, also when faded a moment before | **Closed:** `set_character_camera` brings her back; checked in `character_camera_check.gd` |

## The brawler's basic attack, first version (another model, from the guides alone, 2026-12-25): sent back

> "Pretty bad. The stance chosen to swing is awkward, as is the leg work. It almost looks like this was planned in 2D instead of 3D. The legs snap around poorly, and chest and arm placement seems wrong
> for a sword swing. The FX does look good, though there is an odd crescent on the second slash, despite it not arcing. This one looks almost like claymation."

| Seen | Measured | Why it happened | Open: what has to change |
|---|---|---|---|
| Planned in 2D | Weight over the front foot is 0.70 to 0.71 of the way from tick 24 to tick 58, through the whole wind-up and the whole cut. Feet stay 0.77 m apart all that time | Every pose was asked for "seen exactly from the side", as the guide teaches, and a swing is made from two drawings only. Both were drawn in the same wide lunge, so nothing in between could shift | Key poses must differ in the legs: weight back in the wind-up, over the front foot in the blow. A swing needs more than two poses, one of them seen from the front |
| Legs snap | Both feet jump 0.33 m in one tick, at tick 59 to 60, where the second clip starts | Two clips end and begin in different foot places, and the stage joins them with `blend_ticks: 4` and no step | A join between clips must keep the planted foot where it is, or step. Refuse or warn when a foot jumps |
| Feet skate | Both feet travel 0.5 m forward together in ticks 6 to 30 while standing 0.8 m apart, lifted 0.11 m at most | The approach (`at` to `to`) moves the whole body over the floor; the clip under it stands still | Moving in needs steps or a leap. Measure how far a planted foot slides, and warn |
| Weak swing | The hand's path is 2.4 m and 1.7 m, against 2.5 to 4.1 m in the duellist's three cuts. The sword stands upright on a bent elbow in the wind-up, like a torch | The wind-up drawing shows it so. `blade_follow: forearm` then keeps the blade in line with the forearm, right for a stiletto and wrong for a longsword | A long blade needs its own way of being held, with wrist and shoulder leading and the blade arriving last |
| Crescent on a cut that does not arc | `VFX_Fire_Cut` is one drawn crescent, made for the duellist's dagger and turned by hand (`turned: [0, 0, 52]`) | The guide offers it as "the cut". Nothing ties it to the blade's own path | The crescent comes from the path the blade really took, or it is not shown |
| Claymation | Not the paint: his clothes are no more airbrushed than the duellist's (vest 5 %, trousers 20 %; the duellist's coat 20 %). By eye, not measured: balloon trousers without a fold in their outline, bare arms in one flat tone without a shadow or a drawn muscle line, a blue sheen on one thigh | `loose` only pushes the cloth outward. Bare arms and dark plain clothes show little of the two-tone shading that a coat shows | Folds in the shape of loose cloth; a shadow edge and ink lines on bare limbs. Find a number for "reads as drawn" that separates the young mage from the brawler before changing anything |

**What came of it (2026-12-25).** Closed by the engine: skating and snapping feet (`stand`: feet are pinned where they stand and lifted when they travel; one `sequence` instead of glued clips), weight (`weight`),
the trunk (`turn`), the crescent (the fire ribbon follows the blade's own path; the drawn crescent is not used for long weapons), and `check-footwork`, which gives the other model's attack 5 warnings and the three accepted ones none.
Part of the clay look had a plain cause: **the picture model drew a whole mannequin where the right trouser leg was asked for, and it was stretched to fit.** His hand and a grey sleeve lay on his thigh, on the side the
camera sees. Paintings are now compared with their shape first (good ones overlap it by 0.59 or more, wrong ones by 0.53 or less), drawn again, or replaced by the other side mirrored.
Still open: bare arms are one flat tone; the vest frays at the armpit when the arm goes back; the shoulder plate is smaller than in the art.

## The brawler's basic attack, both endings (2026-12-26): accepted, with two notes

- "A random flame under his feet": a fire burst used as dust. An effect must be what it stands for. It went to where the burning blade hits.
- "He just kind of slides at the end": landing and idle had their feet in different places and were blended. Now a step into the stance, and an idle that begins in that very frame (`into`, `begins`, `idle: exact`).
  Four idles were refused before one fitted: bent double (the score liked leaning), a statue (it liked stillness), a man standing upright (words cannot say a stance), then his own striking stance.

## The brawler's guard and bare arms (2026-12-26)

- "Almost like claymation", bare arms: one even tone where his art has shadow shapes and ink lines. `draw-skin` draws them on his own body and keeps only the shadows, so the tone stays the face's.
- The guard: smeared where front and back drawings met, on the very side a battle camera sees -> drawn from the outer side too. A hole on top -> a tube round an arm has no lid; caps over joints are a shape of their own.
  A frayed edge -> three drawings never agree to the centimetre; a hard thing gets one curve through all of them. Reaching over the chest -> dark plate on dark vest; the drawn rim says where it ends.
- The brawler's recipe did not make the brawler's ending. Run again from the clean copy, everything matched up to 3.4 s and then differed by up to 28 cm: one beat had no `takes:` and had got its 12 from the command line.
  **A recipe is only proven when it has been run again from nothing and compared.**
- Twice a build was cut off by a time limit and the old file was judged as if it were the new one. **Check the date of what you are looking at.**

## The brawler's basic attack, fourth version (2026-12-25): "very interesting", "impressive", not yet him

> "His movements are very agile, like a ballerina, not a reckless swordsman. If this were someone with a rapier, it would be very fitting. The ending transition to neutral is jerky. The camera angle is initially not so great."

- The takes were picked for speed, turn and clean flights. **Nothing measured weight**, so the lightest bodies won: a pivot with both feet off the floor, a high leap, soft landings.
- A prompt says what is done and forgot to say **who does it and how**.
- Now: beats with a `manner`, and sentences that say who. The jerk at the end had a plain cause: the rebuilt hero had lost his idle movements, so the engine held the last frame and then snapped over in 5 ticks.
- **Three faults of the engine came out on the way**, all of them hidden as long as every movement began upright and square to the enemy:
  a movement that begins in a crouch was scaled by that first frame and hung 38 % too large in the air (`from_standing`); one that begins side-on was turned straight, the body went another way than the feet
  (`facing: as_is`); and legs that do not reach the floor in a wide stance left the feet hovering (the hips now sink until they do).
- The tool that repairs feet (`stand`) was made for pinned movement and spoiled natural steps. For prompted movement it now only stops a planted foot from drifting.
- A stance scored as "wide" in any direction gave a straddle toward the camera that looks like closed legs. Score what the player sees.

## The brawler's basic attack, third version (2026-12-25): sent back

> "In some ways we regressed. The dynamic camera was removed, it was good in the first one. FX were removed entirely, when I had only mentioned the one crescent. The outfit tears on wide swings, and the shoulder
> guard moves like a tattoo. The movements are puppeteered and have no grounding. The first swing is not grounded, even though it starts that way. In the second the torso twists the opposite way, and the rear arm is
> behind the body while still holding the sword. The leap back looks like a puppet being dragged: there is no real physics. The choreography feels a lot cheaper than the duellist's or the young mage's. There should be a planning step."

- **Never take away what was not complained about.** Camera and effects were left out to look at the movement alone, and that was sent as the next version. A version for judging keeps everything the last one had.
- **No grounding, measured.** In the first tick the body already moved at 3.7 m/s; recorded fighters start at about 0.2. In the leap the forward speed changed from -0.7 to 1.1 m/s *in the air* and the path
  was 94 mm off an arc. In the leap back it slowed from 5.7 to 2.9 m/s in the air. Cause: ten full-body poses pinned in three seconds, then pulled about by `weight`, `turn` and pinned feet. Each correction was
  right for a number and none of them knew what pushes a body. Told in words alone, the same model starts at 0.1 m/s, turns the chest up to 207 degrees and leaves a true arc by 7 to 11 mm.
  Change: `said`, a prompt for every beat and no pins; the plan names the push of every beat.
- **Chest one way, sword arm the other.** The coil before the leap asked for a right turn after a cut that ended left. `check-plan` refuses that.
- **The vest tore** because a sleeveless garment was weighed like the skin under it: the edge of its armhole was up to 55 % the arm's. Now nothing without sleeves goes with an arm (`bare_armed`).
- **The guard moved like a tattoo**: 100 % upper arm, 8 cm tall, 12 mm off the skin. `moves: rides` gives it a bone of its own that goes half the way with the arm.
- **The numbers of the regression**: 10 camera set-ups and 10 effects before, 1 and 1 after. `check-plan --play --before` compares them.

## The brawler's basic attack, second version (2026-12-25): sent back

> "The front leg does a weird kick back. The leap back looks weak for a game that shows action. The sword is moving as it is supposed to with the arms coming along for the ride, not in control."

| Seen | Cause | Now |
|---|---|---|
| Sword leads the arm | The recipe said where the blade points and the hand was put behind it | `swings`: the blade hangs on the forearm, trails it, and is let go at the blow |
| Arm does nothing in the blow | Forearm never pointed at the enemy: wind-up and follow-through were given, contact was not | The guide asks for three poses to a blow |
| Leg kicks out behind | The movement model folded a lifted leg under him | A travelling foot stays between its two spots; takes with a foot near hip height lose |
| Weak way home | He walked | A spring back and a low landing |
| Trunk hardly turned (found by measuring) | Side views lose about half of it | `turn`, and a warning under 60 degrees |

The lesson for whoever judges: the foot check passed this version. A check only knows what somebody has already been sent back for.

Why nobody caught it: the checks that model was given all passed (blade to chest 0.23 m, wrist steady, clothes clean). None of them looks at feet, weight or joins. It also could not film. And the first judge
(the coding agent) looked at thumbnails and praised it: judge movement at full size and full speed, next to a hero that was accepted.

What the duellist never tested: he vanishes and reappears between his cuts, so the engine has not yet had to walk anyone up to a foe and plant his feet.

Faults in guides and tools that a tester reported. Closed: `draw-attack --poses-only` stops after the poses, which a machine with one graphics card needs; `check-clothes` lists the garments when nothing is called
a coat. Open: `check-likeness` shows no right side; `attack.gd --headless --measure` needs `--out`; weights above 1 are for `faces:` only and the guide does not say so.

## The brawler, second model (another model, 2026-12-25): accepted except the plate

A hand-built shoulder plate was grey, boxy, and its rim sheared. Cause: no tool for pieces of their own. **Closed:** `kind: piece`. Open: the plate came out smaller than in the art.

## The brawler, first model (another model, 2026-12-24): sent back

Matted hair, bandages past the elbow, other boots, other irises, a plain sash. Causes were the engine's: the skull swallowed the locks, lengths were guessed by the sculptor, the painter erased marks.
**Closed:** separate locks and `--spikes`, `reach`, carried-over irises and scars, tied sashes, and `likeness:` lines that warn.

## The night duellist's ultimate, versions 1 to 10 (2026-12-24): accepted at 11

What was sent back and is now in the guide: two scenes under one sky read as one; nothing ever stopped, so it felt rushed; a launched body that rises evenly floats; a dive with visible legs is a fall, and one that slows
down is not a dive; round puffs say burning, long shapes say fast; a split healed on screen shows even through fire; a face held square to us poses.

## Brows through a fringe on OpenGL, 27 December

- On a Galaxy S20 with the OpenGL renderer and the "quality" setting, heroes had holes and part of the floor was gone. The log said `Could not create 3D back buffers, status: 36055`. Any 3D material that reads
  the depth or the screen picture makes the engine copy the anti-aliased frame halfway through, and that phone's driver refuses the copy. `lumina_hair_over_eyes` was the only one.
- On a desktop the same shader raised no error under OpenGL and did nothing at all, because depth is scaled differently there. It had never worked on that renderer.
- Cure: on OpenGL the brow is moved 8 cm toward the eye along the line of sight and the ordinary depth test decides. `project/tests/brow_renderer_check.gd` compares a frame with and without the effect.
- **Rule**: no `hint_depth_texture` or `hint_screen_texture` in a spatial shader without an OpenGL branch that does not have it.

## Knees that point sideways, 27 December

- Every generated stance turned a heavy hero's thighs 65 degrees outward. The solver took the hinge of the knee from the way the leg is bent at rest, and with wide hips over close feet that is a slope inward.
  Robes had hidden it; knee plates showed it. The rest bend now counts only when it goes the way a knee goes.

## The drawing is right, the sculpt is only near it, 27 December

- Four of six faults in a knight's armour (wavy seam, warped hip, arm and elbow plates) were one: his drawing was stretched to fit a sculpt whose widths were wrong. **Rule**: fit the sculpt to the drawing, never
  the drawing to the sculpt. Paint may be moved, stiffly; it may not be stretched.
- **Rule**: whatever is fitted in a pose must be fitted with the same joint rules the game moves by. Two ways of bending an elbow that agree on where the hand is can still differ by 16 degrees of roll, and
  a shoulder guard shows all of it.
- The whole list, with the measurements: `project/samples/demo/FAILURES.md`, "Dunstan's whole suit".

## A face fitted from the front is only right from the front, 27 December

- Dunstan's face passed every check from the front and was "incredibly deformed" from the side. Nothing in a front portrait says how far a brow, a mouth or a chin stands out, so nothing was wrong with the numbers.
- **Rule**: a face is judged at one metre from the front, 40 degrees, the side, the other side and behind, next to the drawn front and the drawn side, before anything is built on it (`project/tests/face_close.gd` films them).
- **Rule**: shape comes from a sculpt of the drawing, for armour and heads alike; a scale factor is for builds, not for likeness.

## The whole team stood too far left (2026-12-27)

After a skill between two fighters of the back row, everybody stayed shifted by a seventh of the picture, for good. The fighters were in place: the resting camera aims at the middle between attacker and target, and kept the last two after the skill was over. Between the front pair that middle is the middle of the field, so no duel ever showed it.
Now, with no skill playing, it aims at the middle of the field. `stop_choreography(24)` lets it glide there from the last shot in 24 ticks instead of jumping. **Check a resting picture after a skill, too, and not only the skill.**

### Every fighter was read from the file again (2026-12-27)

In a host's real battle a new wave of three stopped the picture for 0.84 seconds on an S20. Each fighter's model was parsed from its file anew, also when the same hero was already standing there. Now a body is
read once and kept (`LuminaBundleLoader`), and two of the same share their meshes: 280 ms became about 50 on a desktop for a body already known. **Open every hero of the later waves while loading, and let one
fighter enter per picture.** `clear_cache()` lets go of them.

### A room needs walls, not a card (2026-12-27)

A painted card behind the lane always faces the same way, and a formation camera lifts it off the floor so that its horizon line lands where the preset wants it. That is right for hills and sky. Indoors it is wrong:
columns slide over the floor and the picture ends at the sides. A theme layer with `room: true` puts the painting on four walls that stand on the floor (`distance` behind the lane, `width` and `depth` in metres,
`horizon` is the row where the wall meets the floor). The painting goes on mirrored around the corners, and walls are seen from the inside only.

**The high formation camera shows only the lowest two metres of a wall nine metres back.** Put what tells the place there: a desk, a fire, doors. Lamps and beams are for the close shots.

### Double speed did twice the work (2026-12-27)

An S20 that had been fighting for five minutes drew 56 pictures a second at normal speed and 25 at double speed, at Medium and at Low alike: moving the bodies was the cost, not drawing them. At double speed two
ticks fall into one picture and nobody sees the first. Fighters who only stand there now sit it out; those in the skill, blows and effects still go through every tick, so a fight comes out the same.

**Light the floor from the wall.** A fire painted on the wall and a plain floor look like two pictures. `floor: lights:` takes up to four pools, each `{at: [x, z], radius, color, strength}`: put a warm one before the
fire, a cool one before the windows and a weak one under the fighters.

**A polished floor mirrors the wall.** `floor: mirror: 0.95` in a stage with a `room` shows the painted back wall upside down in the floor. The resting camera hides lamps and high windows; their reflection brings them back into the picture. Lamps
shine in it, dark wood hardly does, and what stands high is drawn out and soft. Keep the floor's own `tint` dark (about 0.35), or the reflection turns it milky. It costs three reads of a picture that is in memory anyway.

**Furniture has the size of furniture.** A wall painting that fills 17 m makes a lantern three metres tall, and the camera cuts its head off. Shrink the furniture to people's size and let plain wall go on at both ends.

**Fading fighters went bald.** Seen on 2026-12-28 in the opening of an ultimate: with half their opacity gone, heroes stood there without hair and with their body showing through the coat. Every part was drawn see-through by itself, in no fixed order, so each layer showed the one below it. A fading fighter is now solid and loses pixels (`lumina_thinned_out` in the cel and the outline shader, the same pixels in both). It stays with the opaque things, which also costs a phone less. Fades here always run to 0 or 1, so nobody stands half dotted.

**Monsters came out of the painter up to twice as dark as their drawings**, and embers took shadow like cloth. `draw-creature` now brings the skin to the drawings' own tones (`as_light_as`), and `glow: [from, to]` marks a range of hue in the alpha channel of the skin, which the cel shader lets shine with `glow_strength`. The alpha goes down to 0.25 and never to 0: shrinking a picture throws away the colour of what is fully clear.

**A view from above is the weakest one the painter makes.** Asked for the brute from the top it drew the glowing chest where the head is, and the head came out orange. Look at `paint_top_*.png` before anything else, and at `review.png` for colours that are not on the drawing.

## Dressing a whole cast in a row, 28 December

One hero at a time, an odd drawing is seen and thrown away by hand. In a queue nobody looks, so every fault the image model makes has to be noticed by the command. What the first five heroes showed:

- **It draws more of the figure than it was given.** Handed a mannequin cut off at the knees, it drew one down to the boots, 25 % smaller. Hem, cuffs and hands lay a hand's width too high, and boots were painted on the back of a coat.
  Good drawings touch the lower edge of the page (0.999 of its height), these ended at 0.975 and 0.992. Now drawn again twice, then scaled back.
- **It hands the mannequin back undressed.** Its grey was taken for a grey shirt. Down the middle of such a figure 65 to 83 % is unchanged, on good drawings 32 % at most. Now drawn again.
- **It stops a long robe at the knees.** The drawing is stretched to the recipe's hem, and the stretched part ran off the page with the whole red border. The page grows with it now.
- **Cream is not dark enough to be cloth.** Lit folds are nearer to the page than the limit of 34, and 29 % of a side came out unpainted, in blotches. Cloth with such folds is now told by its outline.
- **Words of the first hero stay in the tool.** Every knight got green rims, because Dunstan's had been written into a prompt. **Rule**: what a prompt says about colours and materials comes from the recipe.
- A collar with two walls has no open edge, so the neck above it was cut away as "covered". Bare shins were dark: the free bases have stockings painted on (`bare_legs: true`).
- **Rule for a queue**: run it on a frozen copy of the engine, and check that the copy really was renewed. A refused update went unnoticed here and cost one coat, redrawn in 53 minutes.

### More of the same queue, 28 December

- **A bald patch in white hair.** Highlights as light as the page were taken for gaps between the locks. There is no gap where the bald guide head stands behind it.
- **Hair behind the head ended in a step at the height of the brow.** Seen from the side it is behind, seen from the front it is hidden: nobody had claimed it. It belongs to the hair down to the nape.
- **Grey trousers on a grey mannequin** came back undressed. Neutral grey cloth is drawn on the pink one.
- **A brown jacket with the shaded trousers in it.** Cloth goes to the piece whose colour it is nearest to, brightness left aside.
- **Blue eyes on a man with brown ones.** The whites of his eyes were cream on a tanned face, and no iris was found between them. White is what is pale beside this skin.
- **A shaved head** became a cap of locks. `draw-hair --shaved` lays 2.5 mm over the skull in one tone out of the drawings: asked to paint stubble, the image model draws a full head of hair, and the drawings' ink lines lie across it as seams.
- **The check was wrong, not the hero**: likeness sheets showed shoulder guards standing up and thighs bulging, for the check neither moved the guards nor spread the legs as in the art. **Rule**: before mending a hero for what a check shows, see him in the engine.

## What Dunstan taught, in one place (28 December 2026)

A broad man in full plate with a two-handed maul: the hardest of the five demo heroes. The story of each rejection is in [his failures](../project/samples/demo/FAILURES.md); this is what is left of it for the next one.

| Wanted | What did not work | What did |
|---|---|---|
| Armour that looks worn | Plates drawn and sculpted one at a time: no overlap, no proportion | The whole figure sculpted once, then cut into stiff plates (`draw-suit`) |
| No sky through the joints | Moving plates closer together | A padded coat under the breastplate, in the drawing's own cloth |
| No cloth through a shoulder guard | Drawing the cloth further in (0.2, 0.5): a smaller spot each time, never none; leaving it out on the outer side only | Leaving out one layer at a time until the spot went, then one ring round the joint at a time; no cloth within 23 cm of it |
| Shoulder guards that follow the arm | Half the joint's turn, as for other guards | The whole turn, outside always away from the body |
| A face right from every side | A portrait fitted from the front: right there, deformed in profile | His own head sculpted and the skin laid onto it (`draw-head`); the hair fitted again after it |
| A neck that is not a blob | The right shape in one flat tone | Tendons, hollows and shadow drawn from two sides (`draw-neck`), and an edge and a shadow where the beard ends |
| A heavy swing | Drawn full-body poses pinned close together: a puppet | Words beat by beat (`said`), and `blade` for where the weapon points |
| A maul that does not roll in the fists | Leaving the roll to the forearm | `faces` |
| Walking back upright | Hoping for another take: people who carry weight do lean back | `leans` |
| A wait that makes sense | A heavy weapon held out by bent arms | Set down on its head (`grip_at`, `hands_apart`, `fists_turned`), and `breathes` |

**Three habits worth more than the fixes**

- **Take things away to find the culprit.** Three cures for the dark spot were guesses at the place. Leaving out layers, then rings, named it in four short films.
- **A hold and its idle are one thing.** Change one and watch the other for five seconds.
- **Measure what the eye complains of, then keep the number.** "Shimmying" was 46 degrees of trunk turn; a calm wait has under 15.

**Do the older heroes need any of it?** Trunk turn in the waiting loop, same measure for all: Odalys 3 degrees, Ilka 13, Dunstan 1 (46 before), **the brawler 40**. The brawler holds his sword freely, so nothing slides against the floor as it did here, but he is worth watching with this in mind.
Heroes in cloth have no guards for the shoulder rule to act on.

Faces, filmed from 95 cm with `face_close.gd`, are another matter: **no hero but Dunstan has a sculpted head or a drawn neck.**

- **All of them** wear the base body's profile: a small pointed nose and a chin that falls back. From the front nothing is wrong.
- **The brawler** has the most to gain: a flat neck, an eye that stands white out of its socket in profile, and a glowing pink line along the edge of the shadow on his cheek and shoulder.
- That line is on Odalys's neck too, so it belongs to the shading of dark skin and not to a hero.
- **Odalys** has a scrap of hair lying on her cheek and dark holes in her curls; **the young mage** a torn lock on hers; **Ilka** dark scraps at the temple. That is hair, not face.
- **The duellist** is the cleanest.

## Monsters and formations, 28 December 2026

**The painting that covers a shape best is not always the right one.** For a figure in an open coat, the best fit from behind (81 %) had the ribs and belt buckle of the front painted on its back, and the best left side a blue arm; attempts one to four percent worse were right. Look at every `paint_<side>_s*.png` next to each other, and name the good one: `paintings: {back: 3, left: 3}`.

**`distance` in an ultimate is the gap the host sets up (2.2 m), not a wish.** Changing it moves nobody who stands `at: home`. A body with long arms needs `at: -2.85` on its scenes, behind an opening cut, and goes `to: home` at the end. For the target a minus is away from the attacker: `target: {at: 0, to: -0.6}` throws it back. An effect with a direction needs `facing: along` in the look, or it points the wrong way for whoever fights on the right.

**A blow that lands in the preview can fall short in a fight.** The preview puts the two at the distance the recipe was written for; a formation is wider and at an angle. Every scene of an attack needs `way: [[0, 1.0]]` (it is done at the enemy's place), the walk home lets go of it (`way: [[0, 1.0], [18, 1.0], [78, 0.0]]`), and the ready scene has `[[0, 0.0]]`. Watch each attack once in a real formation.

**Words about a part the sculpt does not have make the painter draw it.** "A long smooth tail" on a body with a stub gave ten paintings with a tail and legs in other places, none covering its shape. Describe the sculpt in `words`, not the idea, and say what is missing ("no tail"). Then delete the old `paint_*.png`: attempts are kept by name, whatever the words were.

**A skill for a whole team shows itself on the whole team.** `each: true` on an entry under `show` repeats it on every slot the host names in `reaches`, and those stay in the picture when everybody else is hidden. A heal has no hit: `takes_effect: 40` in a scene sends the host the `vfx_event` named `takes_effect`, so the numbers come with the light and not before it.

**The way home must be the clip's own steps.** Rejected as "a bit sloppy": a brute's walk back. The clip stepped 0.7 m, `to: home` and letting go of `way` carried it two metres and more, so it slid in a crouch while its feet did something else and its arms went through the hero. Let it rise where it struck, cut, and show the last steps at its own place (`way: [[0, 0.0]]`) starting exactly as far from home as the clip walks.

**The dead were led back into line.** A recipe that pushes the target and lets it return did the same with somebody who had just died. The stage now keeps whoever is knocked out for good where the blow threw them, until they are revived.

**A larger body walks farther in the same clip.** The brute's walk back is 1.38 m in its file and 1.55 m under a body its size, so it ended 14 cm behind its place and jumped back there. Start the last scene as far ahead as it really goes; a test that follows its place tick by tick finds this, the eye hardly does.

**A tall enemy lost its head in every hero's skill.** Shots are written for a target of 1.7 m; a giant stands 2.6 m. The stage now makes room by itself wherever the shot would have shown a person's head there: up by half of what is missing, wider by the other half. It needs `rest_height` in the bundle's `body_plan`, which `creature` writes. Do not raise the camera in the skills for it.

**A drawn creature's pack was three times too heavy.** Its model carried the painting a second time, and a prop as large as a hand had four pictures as large as a coat's. `pack-hero` leaves out the first and no longer paints any picture larger than it was; give props small pictures to begin with.

**A long neck goes on with the curve of the back.** Generated movements of hunched creatures bend the back 60 to 70 degrees; a person then still looks ahead, but a body with a neck of half a metre hung like a hook and stared at the floor, with its face and mane out of sight. `hero: {bends: 30}` in the attack recipe eases every movement into that limit and brings the eyes ahead. It is applied to what is there already: nothing is generated again.

**A sculpted monster looked cut out of paper.** Rejected: a thin monster made of ink. Its body is 0.3 to 0.45 m thick; three things hid that. The light was evened out over 4 % of the body, which is right for a sleeve and erased every rib and tendon (`evened: 0.012` in the body recipe brings them back). It had no highlight at all, though it is made of ink (`wet: 0.8` in the creature recipe: forms fall away darker, two hard lights wander over them). And it stood exactly side-on: a thin body with a long neck has to be `facing` us by 50 to 60 degrees where it waits. Judge a monster in the light of the battle and at full size, never in the studio alone.

**No cut hides where somebody stands.** Rejected: a brute's return, which began at another spot behind a camera cut. The eye remembers the place. `after: {move: blow, second: …}` with a `walk` to `[0, 0]` makes one movement from the blow to the own place, and it ends `into` the first pose of the attack, not of the idle: the idle's clip is stored turned toward the viewer and the stage turns it back.

**Four ways a walk home still snapped.** The walk was whole and the figure jumped 20 cm at its end all the same. (1) Its scenes had a `depth` and the waiting has none: whoever begins and ends at home stands there with `depth: 0`. (2) The wait was older than the attack it begins in; now a changed attack takes along every move that leaves it, runs into it or waits in it. (3) The movement model moved a flat foot 16 cm in two frames; a foot on the floor now stays until its next real step. (4) A body sculpted 25 cm behind its own middle steps aside whenever it turns; a monster on two legs is now stood with its hips over its place. `check-footwork` names the tick, and the two places on either side of it name the cause: hips and both feet moved alike is the staging, one foot alone is the movement.

**A skill tested in a duel says nothing about a battle.** Three monsters passed every check and still vanished home, by 0.4 m from the nearest place and 5.5 m from the farthest: in a duel the own place is already striking distance. Test in the formation the game uses, near and far. `travel: out` and `travel: home` cover the way while both feet are off the floor, in the same time from every place; a movement without a real leap is refused. A long step (a swordsman's spring back, one foot 4 cm up) is not a leap and cannot carry anybody five metres.

**A waiting pose that fades in drags the feet.** Found in heroes that were already accepted: a swordsman's feet crept 40 cm over the floor in two seconds after his ultimate, a mage's 30 cm after Spark. The stage now keeps both feet down while the waiting pose takes over and lets each take one small step (`_step_home`); under 10 cm nothing is done. A counter that leaves out scenes of the full attack must keep the one in which the hero steps back into the stance.

**One picture over a whole team.** `each: true` draws an effect on everybody, and four large ones on top of each other are a smear. `each: together` draws one in the middle of them all, wider the farther apart they stand; make it three metres wide for a single target.

**A monster on the right showed its back.** A body turned a little to its right shows its chest from the left side of the field and its back from the right one, and an enemy always stands on the right. `fights_from: right` in the attack recipe stores every movement as its mirror image; trails and hits then belong to the other hand. Not for somebody who holds something in one hand.

**The waiting pose turned round in one tick.** A wait made with `begins: {turned: 42}` is turned to the same hand on both sides of the field, while the stage opens the two sides to opposite ones: on the right the two added up instead of cancelling, and the brute turned 87 degrees between the last tick of its attack and the first of its wait. The stage now takes the side into account. Test from both sides.

**A hand went through the floor.** A crouch made for a person puts the longer arms of a monster into the ground. A hand that would pass the floor is now held on it and the elbow gives way, unless the whole body lies down.

**Bystanders came and went during one blow.** Whoever stood in front was judged anew in every frame, so with each move of the camera they faded and returned, often in front of the hit. Whoever has been in the way once now stays aside until the skill is ending.

**The struck snapped back to their place.** A skill pushed its target back and a later scene put them at 0 again, in one tick (0.35 to 0.75 m in every monster's attack), or led them there gliding. The skill now only says how far a blow drives somebody. The stage leaves them there until they have recovered and lets them step home on their own feet (`_walk_back`), also past the end of the skill.

**The struck changed their stance when a skill began and ended.** A target stood without the opening and the planted feet of its waiting pose, and turned some 40 degrees in one tick at both ends. Whoever is only struck now stands as they wait, and leaves that only as far as the blow shakes them.

**One of two equal heroes waited with the sword over his head.** A skill may say outright where the hands are (`hands_at`, `blade_point`), and one that was broken off never took it back; the rehearsal before a fight breaks off all of them. `reset` now gives the grip, the fingers and the heat of the blade back.

**A hot blade was cold from one tick to the next.** A skill cooled it to 0.3, held that and ended. A blade that was cooling when its last `heat` entry is past now goes on by itself, about two seconds from glowing to cold, also after the skill and while somebody else fights. A last entry that holds or rises keeps the heat until the skill ends.

**A wide body stood inside its target.** A brute landed with its hips 0.8 m from the target's chest, a person's distance; its head was 0.3 m away and its claws went 0.13 to 0.27 m past the chest. Measure how far the hand goes beyond the chest at the blow: that much, and the length of the fingers, a body can stand farther back.

**A dive ended inside the enemy.** Seen on a swordsman's first skill. `draw-attack` set the distance by where the blade lands and forgot that the dive carries the body on by a quarter of a metre: the hips came down 10 cm from the middle of the target, on the side away from the camera. He was also above it for 8 ticks only, 6 of them still burning in, and no higher than a large monster's shoulders. A drop now lands 0.95 m before the target on the camera's side, begins higher, and `aim: {clear, above}` makes room for an enemy taller than a person: farther away and from higher up. Look at such a skill against the largest and the smallest enemy.

**Running that ends in a slide.** `LuminaStage.jog(slots, metres)` brings everybody to their place with one shared stride (`samples/skills/everyone.attack.yaml`, `kind: run` and `stride: true`). Fading the run into the waiting pose dragged a foot by up to 0.9 m, and beginning on a better part of the stride did not cure it for a wide stance. What does: the foot that will stand farther back lands as the stopping begins and stays, the other swings over it to its place, then the first corrects itself. And a blade needs a direction of its own while running, or it waves with the arm.

**Strokes and writing drawn with formulas look cheap.** Noise and rectangles out of a script were sent back. What the eye rests on has to be painted: ask an image model for one white shape on black, three tries each, and cut it. A stroke is then uncovered from its beginning to its end instead of growing, and lies in the plane of the blow (`billboard='Fixed'` with `facing: along`).

**Loading somebody during a fight stopped the picture.** Opening a pack on a phone costs 0.35 to 0.75 s, most of it decoding pictures and mending their edges. `LuminaHero.open_beside(file, tree)` reads and decodes on other threads and takes at most a few milliseconds of each picture for the rest: on a Galaxy S20 two monsters came in 7 s of fighting, longest picture 47 ms. What is drawn for the first time ever is another matter: on a phone that had never shown them, single skills stopped the picture for 1 to 4 s, on the next start of the app for 0.16 s at most, because the driver keeps what it built. So measure on a wiped phone as well (`pm clear`), or old runs hide it. With the headless renderer models are read on the main thread: its materials may come from one thread only.

**Walking on without moving the camera.** `walk_on(slots, metres)` lets the party jog on the spot while the painted walls, the floor and the floor's lights go by; everything a fight measures from stays where it is. The painting repeats mirrored, so a walk of whole or half room widths ends on a wall that looks meant. A foot's distance from the stride may only shrink while that foot is in the air, or it slides. `jump_in(slots)` brings the next enemies from behind their own places.
