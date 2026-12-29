# From a drawing to a character: portrait, face, hair, outfit

Start here when a character has approved art. Five commands and two short recipes replace per-character scripts.
Finished characters to copy from are in [`project/samples/demo`](../project/samples/demo). To take the build from the art too,
run [`draw-body`](BODY_SHAPING.md#reading-a-build-from-drawings) first.
Every model involved runs locally. Look at the pictures at each step. The scores measure fit, not likeness.
A fresh checkout has no base bodies: run `python scripts/fetch_sample_assets.py --only vroid` once.

## Is it still the hero? The likeness lines

Every step compares its result with the art and prints lines like these (also under `likeness` in its `report.json`):

```
likeness: wraps, reach: the art has it from 0.20 to 2.00 along the arm (0 elbow, 1 wrist, 2 knuckles), here it runs from -0.26 to 1.03. `reach: [0.20, 2.00]` on this piece follows the art
likeness: boots, detail: its surface is 1.7 times as busy as in the art. `detail: 0.57` calms the paint
```

They are warnings. **Nothing is changed by them: what the recipe says is what is built.** For each line, look at the art, then either write the number it
names into the recipe and run again, or leave it because the difference is meant (say so in `notes:`). They read an average over the art, so a number is a good
start and not the last word. They cannot see everything: no line does not mean it is right.

At the end check the finished character the same way. This needs no display and no graphics card, and its two sheets are the pictures to hand over for review:

```sh
lumina-compile check-likeness --character compiled/hero --front art/front.png --back art/back.png --side art/side.png --face art/face.png \
  --out work/likeness --config generators.yaml      # likeness.png, likeness_face.png, likeness.json
```

It goes along every limb and says where a colour differs (`between 1.02 and 1.98 the art is #e4d8d2 and the character #92613a` is a bare palm that should be wrapped), whether
clothes are as wide as drawn, whether the head has its size, and whether the hair kept its points. The front art should show both whole arms.

## 1. A level portrait

```sh
lumina-compile draw-portrait --reference sheet.png --out work/portrait --comfy http://127.0.0.1:8188 \
  --lora hero.safetensors --trigger "hero words"
```

A redraw is a new face with eyes and skin of the model's own taste, so the hero's **irises and skin marks** (scars, war paint) are carried over from the art
afterwards, and so is the **tone of the skin**: redraws come back paler than the art, dark skin most of all. Give the largest clear picture of the face with `--details face.png` when the reference is small: below about 10 pixels an iris is a smudge, and the
command says so. `portrait_drawn.png` is the model's own version, `portrait.json` lists what was carried (`kept`), `--no-keep` turns it off. Do not paint a scar in by hand.
`--config generators.yaml` gives the address of the image service and the face reader in one go. Run it again with the same folder and words, and finished drawings are kept.

Skip this when the art already has a level front view with both brows showing. Compare `work/portrait/portrait.png`
with the art. Say what the face must keep, `--words "a short full ginger beard and moustache"`: a redraw shaves a short beard. Add `--hair-back` when a fringe or side hair covers the face: hair in the portrait would be painted on the skin. Add `--even-light` when the art is lit from one side: a second pass takes the painted shadow off the face, which
would otherwise stay on that cheek whichever way the light falls. Asking for even light in `--words` does nothing: those words are about what to keep. A compile warns when a portrait is tilted, turned, too small or has a covered brow.

## 2. Shape and paint the face

```yaml
hide_materials: "(?i)hair"           # the drawn hair replaces the base's
face_portrait: {image: work/portrait/portrait.png}
#   beard: true    his beard stays on his face, round the jaw and under the chin; left out, it is cleaned away with the hair
#   jaw: true      a broad or square drawn jaw: fitted to the outline of the head's own chin, which is a narrow point
#   head: work/head/head.npz   the depth of his own head and neck, from `draw-head`; see below
#   neck: {front: work/neck/front.png, side: work/neck/side.png}   its tendons, hollows and shadows, from `draw-neck`; see below
#   creases: 3.0   furrows and hollows drawn as lines come out this many times as dark; a texture swallows thin lines
proportions: {height_m: 1.75}        # hair counts toward height, so set this after hiding the old hair
```

**A portrait says nothing about depth.** A soft young face gets by with the base's own profile. A heavy brow, a long straight nose, a square jaw or a thick neck does not: from the front it looks right and from the side it
is somebody else. Sculpt the head for those, before the hair, which is fitted to it:

```sh
lumina-compile draw-head --art art/face.png --words "the armour, a very thick muscular neck" --out work/head
```

It draws a bust with the neck bare (`bust.png`: look at it, and delete it to have another), sculpts it three times and keeps the one whose features stand closest to the drawn ones. Look at all three
(`sculpt_1.png` ...): a blob under the chin does not show in that number, and `--pick 2` chooses. Add `--creases` to `draw-portrait --even-light` for such a face, or its furrows go with the shadow.

**An unpainted neck is a blob** next to a drawn face, however good its shape. Have it drawn in the style of the art, from the front and the side, and give both to `face_portrait: {neck: ...}`:

```sh
lumina-compile draw-neck --bust work/head/bust.png --style art/face.png --words "very thick" --out work/neck
```

Only light and dark are taken from the drawings, so the neck keeps the colour of the face.
Under a stiff collar add `cloth: [36, 52, 34]` to `neck`: below the collar's rim the skin becomes the cloth he wears under it, or bare skin shows through the gap when he bends.
In the attack recipe of somebody in steel, `hero: {plate: 18, collar: 11}` holds the bend of his back and neck to so many degrees: he hinges at the hips, and the plates stay on him.

**When the art already is a level front view of the face, keep it: `draw-portrait --as-drawn`.** A redraw is another face; Dunstan's came back with a jaw 8% narrower. This one only turns the light to the front,
changes what `--words` ask for (eye colour, a scar), and puts skin and beard back to the colours of the art. It takes the place of `--even-light --creases`.

Compile, then review front, three-quarter, profile, blink and shout. See [the face guide](FACE_WORKFLOW.md#fit-the-face-to-the-drawing).

## 3. Draw, sculpt and fit the hair

```sh
lumina-compile draw-hair --character compiled/hero --portrait sheet.png --length short \
  --hair "short black hair swept straight back, pointed hairline, ears uncovered" \
  --lora hero.safetensors --trigger "hero words" --config generators.yaml --out work/hair
```

- **Spiky hair**: every drawn point should come out as a lock of its own. When the hero's head is larger than the sculpt's, the hair is raised under its locks and not
  only where the skull pokes through; `--spikes 1.0` always does that, `--spikes 1.5` also draws the tips out, `--spikes 0` lays the hair close. Left out, the outline
  decides. A `hair, spikes` line means points were lost. For wild anime spikes start with `--spikes 1.2`; above 1.3 the hair gets clearly wider than drawn.
- **Hair cut close to the head**: `--cropped`. A sculptor gives hair a centimetre deep back as curls, torn at the temples and stepped at the nape. This grows it from the
  skull instead: a smooth cap down to the drawn hairline with pointed locks combed over it, painted by the same drawings. Needs no sculptor.
- **A shaved head**: `--shaved`. Stubble 2.5 mm deep in one tone out of the drawings, no locks.
- A head drawn smaller or larger than its guide is scaled back by itself, and the command says so. Folders sculpted before keep the drawings they were made from.
- `--length long` for hair that hangs below the jaw. Those lengths get spring chains.
- Describe length, colour, cut, parting and what stays uncovered. Leave out hats and clothes.
- Open `work/hair/review.png`: each drawing is above the same view of the result. `report.json` lists every attempt,
  the one picked and any problems. Run the same command again to resume. Use a new folder for new words or a changed head.
- If a drawing is wrong, delete that `draw_*` file and every `head_*.npz`, then run again. More `--seeds` gives more choice.
- The front drawing matters most: the hair is sculpted from it. Check that every lock you want is in the chosen `figure_front.png`.
- The finished hair is then painted from five sides over pictures of itself (`shape_*` in, `paint_*` out). If only the
  colour is wrong, delete the `paint_*` files and run again; the shape stays.
- Lengths are draped over the clothes the character wears, so compile the outfit before the hair.
- With `--length long` the hair down the back is built from the back drawing itself, tips and all, because the sculptor
  sees only the front. Check `hair_back.png`: its outline is the outline the character gets.

Then add it to the recipe and compile again:

```yaml
attachments:
  - {slot: hair, bundle: work/hair/hair_bundle}
```

The `hair` slot is separate from `head`, so a hat can be worn over it. Check that the hat covers the crown.

## 4. Draw, sculpt and fit the outfit

Compile the character once more with its own clothes hidden (`hide_materials`) and no hair. That is the body everything is
fitted to: use the same `proportions` as the final character. Then list the clothes from the skin outwards:

```yaml
version: 1
character: compiled/hero_bare
art: {front: hero_front.png, back: hero_back.png, side: hero_side.png}   # back and side are optional
arm: 50                              # degrees the arms hang below level in the artwork
pieces:
  - {name: boots, kind: shoes,  words: "plain black leather boots", top: 0.245}
  - {name: suit,  kind: fitted, words: "a black zip top and slim black trousers", hem: 0.165}
  - {name: belt,  kind: band,   height: 1.09, tall: 0.036, colour: "#1c1a1c", buckle: "#b0b2ba"}
  - {name: coat,  kind: coat,   words: "a long red coat worn open", colour: "#a8201c", lining: "#5a1214"}
  - {name: cuffs, kind: cuffs,  words: "long black leather gauntlets"}
  - {name: ring,  kind: ring,   bone: rightIndexProximal, colour: "#c49e54", gem: "#c8141e"}
```

```sh
lumina-compile draw-outfit outfit.yaml --config generators.yaml --out work/outfit \
  --lora hero.safetensors --trigger "hero words" --shapes-only
```

Look at `work/outfit/review.png`: your art is on the left, the result from four sides on the right. When the shapes are right,
run it again without `--shapes-only` to paint it. Then add it to the character's recipe:

```yaml
drawn_garments: [work/outfit/outfit.glb]
```

| Kind | For | How it is made |
|---|---|---|
| `shoes` | boots, shoes | one shoe drawn in profile, sculpted, mirrored |
| `fitted` | shirts, trousers, bodysuits | sculpted whole, follows the skin it lies on |
| `coat` | coats, robes, anything that hangs | sculpted alone, sleeves put on the arms, springs below the hips |
| `cuffs` | gauntlets, long gloves | sculpted from the glove, cut at the wrist, mirrored. `reach: [from, to]` says exactly where it begins and ends |
| `cuffs` with `grown: true` | bandages, wraps, fingerless gloves; `fingers: true` for whole gloves: the hand takes their colour | cut from the arm's own skin along `reach`, over the palm if it goes that far; fingers and thumb tip stay free |
| `hat` | hats, hoods worn for good | sculpted alone, sized by `wide` (metres), its rim above the brow or at `height` |
| `band`, `ring` | belts, rings | built to exact sizes; `rope: true` makes a band a laid rope with a knot and two ends; `sash: {...}` a folded cloth with a knot and hanging tails |

### Where a piece begins and ends is a number

A sculptor sees one glove on an empty page and has to guess how long it is. Do not leave it to the words ("up to just below the elbow"): give the number, and it is built to it.

- **Along an arm**: `reach: [from, to]`, where 0 is the elbow, 1 the wrist, 2 the knuckles, and below 0 the upper arm in lengths of the forearm. The same number fits
  every body. `[0.2, 2.0]` is a bandage from a hand's breadth below the elbow to the knuckles. Past the wrist it must be `grown: true`.
- **Legs and trunk**, in metres above the floor: `top` of a boot, `hem` of trousers, a shirt or a coat, `top` of trousers (their waist), `height` and `tall` of a band.
- `sleeve` on a coat or a shell shirt: metres past the shoulder.

To read them off the art, build the shapes once with any number and take the `reach`, `top` and `height` lines the command prints.

A sleeveless `shell` ends where the front and back drawings show the bare shoulder, not at the arm joint. Give `sleeve:` to set it yourself. `stand: [0.055, 0.02]` puts a stiff
collar on it (tall, leaning out), `loose: 0.03` gives trouser legs room and gathers them above the boot.

```yaml
  - {name: wraps, kind: cuffs, words: "tightly wound white cloth bandages", colour: "#e4e0d8", grown: true, reach: [0.2, 2.0]}
  - {name: sash, kind: band, height: 1.06, tall: 0.07, colour: "#9e1c1c", sash: {side: left, at: 38, tails: 0.42, wide: 0.085, ends: 2}}
```

### Anything else is a `piece`

A cape, a skirt, an apron, a hood, a breastplate, a shoulder plate: do not look for a kind of its own. Say what it goes round and whether it falls. Its outline and its paint come from
the drawing of it on your hero's own body, its shape from what lies under it. Nothing is sculpted, so it needs only the image model.

```yaml
  - {name: cape,     kind: piece, on: trunk, falls: true, words: "a long black cape with a torn hem", colour: "#222125", lining: "#1a191d"}
  - {name: shoulder, kind: piece, on: rightUpperArm, words: "a leather shoulder plate with a red rim", colour: "#463838", trims: ["#a83028"]}
```

| Field | Meaning |
|---|---|
| `on` | what it goes round: `trunk`, `head`, or one limb (`leftUpperArm`, `rightLowerLeg`, ...) |
| `colour`, `trims` | its main colour (needed) and its others. They tell it from the body in the drawing: if a part is missing, its colour is missing here |
| `falls: true` | cloth that comes straight down from the widest thing above it, and swings. Without it the piece lies close, as armour does |
| `wraps: true` | with `falls`: it closes round the sides. Without it, what the front drawing shows beside the body is taken for the inside of the back |
| `moves` | `stiff` (one hard thing), `bends` (with the body), `hangs` (on springs). Chosen for you: falling pieces hang, pieces on a limb are stiff, the rest bends |
| `room`, `thick` | metres it stands off, and its thickness. A plate also stands off as far as it is drawn past the body's edge |
| `pair: true` | the same on the other limb |
| `art: {front: knee.png, left: knee_side.png}` | a picture of this piece alone, cut from your art. Shown the whole figure, a model asked for a knee guard draws the breastplate |
| `close: 0.8` | its drawings show only that many metres round the limb or joint, so a small plate gets the whole picture and not 40 pixels of it. Keep both sides of the body in: 0.7 for a knee, 1.2 for an elbow |
| `views: [front, left]` | draw it from these sides only. A knee guard has no back, and asked for one the model puts a second guard there |
| `bare: true` | it is drawn on the bare body instead of over the clothes made before it. Its shape still lies over them. Use it for armour: over many layers the model often adds nothing. A grey piece is drawn on a pink suit, because grey steel cannot be told from a grey dummy. Its outline and its paint are read where it was drawn, on the skin, whatever is worn under it |
| `outward: 38` | a plate on a limb sits that many degrees further round to the outside than it was drawn (with `bare`). A model draws a hip plate across the front of the thigh however it is asked |
| `size: 1.4` | how large a cap over a joint is, 1 as it was drawn (with `bare`) |
| `match: true` | every drawing of the piece is brought to its `colour`. For cloth that came out greener from behind than from the front |
| `hem: 1.13` | on a `piece`: cut level at that height in metres. For a breastplate whose point would cover the belt. `top` does the same above: a collar drawn on a thick neck can stand in the chin |

When the front and the back were drawn in different sizes, the front decides. If your art shows a cape from the front and none from behind, describe its back in `back_words`.

`sash`: `side` is the hero's own left or right, `at` degrees from the front, `tails` metres the ends hang, `wide` metres across, `ends` how many. The tails swing by themselves.

Heights (`top`, `hem`, `height`) are metres above the floor. `colour` tells a piece from its neighbours in the drawings, so a
`coat` must have one. Give a coat or dress its `hem` when it comes out shorter than the art; its paint is stretched with it. Pieces go on in the order they are listed: boots before trousers go under them, after them over. Everything made stays in the folder: delete one file to have it made again.

Some bases have no body under their own top. Compile with that top kept, name it in the recipe (`stand_in: "(?i)tops"`),
and hide it in the finished character's recipe. Without it there is no chest to fit or follow.

A drawing with a confident stance needs one: generate `idle_commanding` with the hero's style and set the host's idle
`move` to it, or `idle_playful` for weight on one leg and a hand up by a hat. In a move, `hands_rest` is one place for both
hands or `{left: [...], right: [...]}`, and `palms: {left: [out, up, forward]}` says which way an open hand faces: toward the hat it holds, not away. A wide stance is also the best test of trousers and coats: feet together hides legs that are stuck to each other.

### A whole suit of armour: `draw-suit`

Plates drawn one at a time lose what makes a suit: how the shoulders stand against the waist, how the pieces overlap. `draw-suit` sculpts the whole
figure, fits the sculpt to the front, side and back drawings, uses those drawings as its paint, and cuts it into plates that are each stiff on their own bone.

```sh
lumina-compile character broad.yaml --out broad         # the body underneath, clothes and hair hidden
lumina-compile draw-suit suit.yaml --out suit           # suit/suit.glb, and suit/review.png to look at
lumina-compile character hero.yaml --out hero           # drawn_garments: [suit/suit.glb]
```

The worked example is [Dunstan's suit](../project/samples/demo/dunstan/suit.yaml). What decides the result:

- **Three drawings of one standing pose**, same armour, same height. The figure stands straight, arms a little away from the body. The side drawing may look left or right.
- **`plates`**: one entry per kind of plate, in the order they lie: what comes first covers what comes later. Each has `words`, a `flat` colour of its own
  for the map, and `on`: the bone or joint it rides on. One entry each for `head` and `cloth` is needed.
- **Words for the map are places, not looks**: "the round knee guards, only at the knee"; "the whole lower leg from below the knee to the ankle". Straps and
  buckles belong to the cloth; say so, or they become scraps of the nearest plate.
- **`half`**: which side of the drawing is used; the other is its mirror image. Take the one with nothing in front of it. For a suit that differs left and right say in `even: {front: ..., side: ..., back: ...}` how each drawing looks
  once both sides wear the same, and it is redrawn first (`even_*.png`: look at them). Take off there, too, what lies over the plates: a mantle, a hood, a braid. Name what must stay. The mantle comes back as a piece of `draw-outfit`.
- **What the painter must not lose** can be said: `leg_words: steel armour with green rims, straps and rivets` for the side drawing with one leg, `cloth_words: quilted` for the cloth on sleeves and thighs.
- **Look at the map first** (`map_*.png` in the work folder). A wrong colour there is a wrong cut later. Delete a picture to have it drawn again.
- **Stand him as he is drawn.** Give the idle the drawing's arms (`hands_rest`, and `elbows_rest`: the way a resting elbow points, `[out, up, forward]`) and
  feet (`stance_width`, `toe_out`). Plates look right in the pose they were fitted in; each degree away from it opens a gap somewhere.
- **What shows in those gaps is a padded coat**, made with the suit: it fills the breastplate from belt to collar, in the drawing's own cloth. Film the most violent move and look for sky inside his outline.
- **Shoulder guards** are strapped to the arm: they go where it points, all the way, their outside always away from the body. The other guards go half way with their joint.

### Grow what fits, sculpt only what stands off

A sculptor sees one picture. Thighs that touch in it become one lump, a sleeve melts to the ribs, and every fold gets the same soft clay. So close
clothes are not sculpted at all but grown from the character's own body, and the drawing supplies the folds as paint:

- `fitted` with `shell: true`: shirts, trousers, bodysuits. `room` is how far off the skin, `hem` where the legs end.
- `shoes` with `grown: true`: a boot with a straight shaft up to `top`, a folded cuff and a sole.
- `coat` with `grown: true, closed: true`: a robe closed all round, `hem` metres above the floor, `flare` metres wider there than at the hips. `bell: 0.26` gives it wide sleeves that end `sleeve` metres past the shoulder and
  hang 0.26 m below the wrist; they go with the arm and nothing else. `panels: 0.33` makes a tabard of it: one panel that wide in front, one behind, open at the sides.
  `trim_width: 0` on a grown coat keeps its border as it is drawn: the drawing is stretched until its hem lies on the coat's hem, and wide `trims` count as the coat. Any other width builds the border along the edge instead, and
  with none given the drawn trims are painted out (for cuffs made as pieces of their own). A closed robe can have a standing collar too (`stand`).
  Under a long closed robe the legs are left out down to 20 cm above its hem, and the upper arms inside bell sleeves. Sleeves hang outside the skirt in every pose, on the side where the hand is. Hands that a movement would put inside the skirt come to rest against it. The skirt always goes round the legs: what a knee would push through is laid over it, and the hem
  bends up no more than 7 degrees per joint, in a turn and in a hop as well (`swing` on its chains in the rig). Heavier cloth: `spring: {stiffness: 1.3, drag: 0.55, gravity_power: 0.5}`.
- `ring` with `bone: neck`: a flat metal collar, `inner` metres from the middle of the neck, `wide` across. It is built, not drawn.
- `coat` with `grown: true`: body and sleeves from the skin (`sleeve` metres past the shoulder), a flared skirt from the belt to `hem`, a folded collar and
  turned-back cuffs. The front is cut along the drawn edge. `toggles: [1.21, 1.13]` puts wooden pegs in rope loops at those heights.
- A `fitted` piece with its `hem` above the hips is a small thing, like a neckerchief: drawn and sculpted from close by, laid on the chest, with a band round the neck.

Use these first, above all for a broad or curvy body. Sculpt (leave the field out) only what no body gives: a hat, odd armour, a wild coat.
The command then looks from eight sides for skin or a shirt showing through what is worn over it, and for parts that float, and says so as warnings.

### Rules that came out of the first outfit

- **What overlaps is a separate piece.** A glove drawn together with a sleeve is sculpted as one lump. The command erases the
  gloves before the coat is redrawn alone, sculpts them by themselves, and tucks the sleeve inside.
- **Keep the character's own hands.** A sculpted hand has no finger joints, so grips and gestures would stop working.
- **Fit from the skin outwards.** Each piece clears only the outer side of the pieces under it.
- **Take clothes in, or they make the hero heavier.** Every safety margin adds bulk, mostly in depth, where the front drawing shows
  nothing. Measure body, shirt and coat at the same height: a fitted coat adds 3 to 5 cm to the depth of a chest, not 10. `room:` (metres
  off what is under it, try 0.006 for a shirt and 0.014 for a coat) takes a `fitted` piece or a `coat` in; `flare:` is the room at a coat's hem.
  Compare with the art at the same scale, front and side, before painting.
- **A tied belt draws the coat in.** `rope: true` does it by itself, `cinch: true` for any other band; `turns: 2` winds the rope twice. A pinched
  waist shows by contrast: when it looks straight although its width is right, widen the `flare` and check the belt's height against the art.
  A belt needs its shadow on the cloth and its own texture, or it looks painted on. `rope` brings both.
- **Look at one close-up at full size before calling an outfit done.** A sheet of small pictures hides frayed edges, stains and pinholes. When
  colours smear over an edge, suspect the fitting, not the paint: a drawing belongs to the shape it was drawn on, and `room` moves cloth by
  centimetres afterwards. The command remembers where each point lay (`was`).
- **Say what is closed.** An open front shows nothing behind it, so the sculptor leaves the back out. `vent: false` closes the back;
  `back_words` describes a piece from behind when its front has things the back must not get.
- **A strap or tab at a collar** comes back from the sculptor as a loose loop and from the painter as a smear, and close up the smear looks like the shirt
  breaking through. `straps: {colour: "#1b1b1f"}` on the coat paints the smear over, draws the loop in and lays real strap ends there.
- **Leave out sleeves nobody sees.** A shirt sleeve under a coat sleeve only thickens the arm: write "sleeveless".
- **Name the trims.** `trims: ["#5f3b22"]` lists the colours of toggles, straps and turned-back cuffs, or the coat's own colour is painted over them.
- **A vest and trousers in one piece: the legs may come back undressed.** The model draws the vest and leaves the grey mannequin below. The command looks for that, asks again
  twice, and then says so. Do not colour the drawing by hand: make two shell pieces, trousers first (`top: 1.08, hem: 0.20`), then the vest (`hem: 1.00`), each with only its own words.
- **Say per side what is where.** `words` goes to every side. A patch on the right thigh in it is painted on the left leg too: put it in the front's `words` and give the sides
  `side_words` and the back `back_words` without it.
- **A grown boot takes its sides from the first drawing**, the shoe in profile (`boots_alone.png`): laces, seams and scuffs are the drawing's own. Only its front is painted by
  the model. So look at that one picture; when it is wrong, delete it and run again.
- **Paint that is busier than the art** (cracked leather, glittering dust) comes from the painter, not from your words. `detail: 0.6` turns the fine drawing down and leaves folds and colours.
- **Tan and white cloth are not skin and page.** The command tells them apart by the drawn face and by the outlines. If a piece still
  loses its shirt or a scarf, look at `<piece>_cut.png`: what is missing there was never sculpted.
- **Paint from the first drawing, never from a redrawn one.** Each redraw adds grain and shifts colours. The front and back
  drawings are made on this very body, so they are the paint; only the sides are painted by the model.
- **A front drawing says nothing about depth.** Sculptors guess it: trouser legs miss the calves, coats stand far off the
  chest. The command centres legs and rests coats on the body. Always compare the 45 and 90 degree views with side art, and
  give it `side:` art when there is any.
- **Blend paint by the pixel.** When each triangle takes its colour from one picture, every seam is a saw edge.
- **Light the cloth's big shape, not its bumps.** A cel shader has one hard edge between light and dark, so each small lump
  near that edge becomes an island of the wrong tone. The command keeps the folds in the paint and gives the light normals
  evened out over 8 cm, worked out in the pose the piece was fitted in. Patches on a sleeve? Look at paint and light apart
  before changing either.
- **What no picture shows gets the piece's main colour**, not that of the buckle nearest to it.
- **Build small hard things.** Sculptors blur buckles and rings.
- **A collar takes the coat's plain colour**, on both sides. No drawing has it where the model has it, and it would pick up outlines and the scarf's shade.
- **Hide covered skin, and covered cloth.** What is gone cannot poke through in a move. The command does this by itself for skin, and for a
  shell shirt under a grown coat. An outfit that is clean with the arms out can still split at the armpit when they come down: look at it standing.
- **No display, no graphics card?** `check-likeness` above draws every side on the processor. Only motion needs the engine: with a card but no screen run it under `xvfb-run -a`, and
  `--headless` draws nothing at all.
- **Check it moving.** `project/tests/wardrobe.gd` takes stills of a dressed character standing, dashing, dodging and being hit,
  and of the hand closed on its `--weapon`. A handle should run through the fist: keep the tilt of `primary_grip` small.
- **Rebuild two unlike characters after a change to these tools.** A fix for a closed dress has twice spoiled an open coat.

## A second version of a finished outfit

`lumina-compile vary-outfit outfit.yaml --out work/outfit.glb` gives a finished outfit new colours without drawing or sculpting: the outside, the lining, the inside
of a stand-up collar, an edging. Folds and stitching stay. Say what the two sides were (`was`, `was_lining`), so a dark fold is not taken for lining.
`plates` (leather over the shoulders) is still rough. Two sides that were nearly the same colour can hide
faults of the first outfit: look at the sleeves and the collar again.

A grown coat (`grown: true`) can also have `stand: [tall, flare]`, a stiff collar that stands; `split: [from height, wide]`, a split behind; `points: 0.05`, front corners
that hang lower. With `stand` the coat is taken as worn wide open. A `fitted` shell takes `neck: 0.04` for a level collar that high above the neck joint.

`vary-outfit` also lays a `mask` on the face: a straight drawing of the face with the mask, the pixels of both irises, the mask's outline and its holes.

## The generators file

Pass it with `--config` or set `LUMINA_GENERATORS`.

```yaml
comfy: http://127.0.0.1:8188         # ComfyUI with Qwen-Image 2.1
mesh:
  host: gpu-box                      # leave out to run on this machine
  python: /path/to/venv/bin/python   # has TripoSG's requirements
  model_root: /path/to/TripoSG
  weights: /path/to/triposg-weights
  workdir: /tmp/lumina_hair
```

```yaml
face:                                # reads faces and poses in pictures: needed by the portrait, the face fit and the likeness lines
  python: /path/to/venv/bin/python   # has rtmlib
  models: /path/to/checkpoints       # yolox_m*.onnx and rtmw*384x288*.onnx
```

`lumina-compile character` has no `--config`: `export LUMINA_GENERATORS=generators.yaml` once and every command finds this section. `LUMINA_POSE_PYTHON` and
`LUMINA_FACE_MODELS` still win over it.

## Licences

Lumina is under the Mozilla Public License 2.0 and ships no model weights. TripoSG is MIT. Check the terms of the image model and any LoRA you use.
Do not swap in a sculptor whose licence restricts its output by country or use: the Hunyuan3D community licence
excludes the EU, the UK and South Korea, and that follows the meshes it makes. The older `forge` command still uses
Hunyuan3D, so do not use its meshes in a game that ships in those places.

## Limits

- Heads with the VRoid face layout. The front view is fitted, so nose and brow depth stay the base's.
- Short hair holds up in a close-up. Long curly hair reads well at battle distance, but its front side locks are still
  ragged up close. Expect this when `outline_miss` is above 0.14.
- Thin flyaway strands come out as solid locks. Very different hair on the left and right works, since
  both sides are drawn. Braids, buns and ponytails have not been tried.
- Spring chains do not collide with the shoulders. Check a turn, a bow and a heavy strike.
- A person still approves the likeness.

## Bare arms

The base body's skin has one even tone. Under clothes nobody sees it, but bare arms look like clay beside a drawing that has hard shadow shapes and an ink line for every muscle:

    lumina-compile draw-skin bare_bundle --front hero_front.png --words "Lean, strong arms of a young swordsman with warm brown skin" \
      --out work/skin --config generators.yaml --lora hero.safetensors --trigger "hero words"

It draws the arms on the hero's own body from four sides and keeps only what is darker than the lit skin, so the tone stays the face's. Look at `arms_*.png`; delete one to have it drawn again.
Bare shins or feet need `bare_legs: true` in the character recipe: the free bases have stockings and shorts painted on their skin.

Then in the hero's recipe: `skin_shade: work/skin/skin_shade.png` (and `skin_shade_strength`, 1.4 if left out; battle cameras are far away).

Shoulder plates, elbow and knee guards are **caps over a joint**, not sleeves: `on: rightShoulder`, `leftElbow`, `rightKnee`. A cap is closed on top, has one even rim, and with `trims: ["#a82824"]` the rim is painted
along its real edge (`trim_width`, 0.013 m). The rim also tells the plate from dark cloth behind it, so have it drawn all the way round. A shoulder cap rides half the way with the arm by itself.

A piece worn on an arm or a leg (`on: rightUpperArm`) is drawn from its **outer side** too, which is the side a battle camera sees. Say how many plates it has: "only one plate, no second plate below it".

## Testing a robe or tabard in motion

Keep the camera fixed and raise both arms without moving the legs. Repeat with
the arms at rest and a stride, watching the front and the back. Test a short
step before trying a lunge. Compare the same poses with the same camera.

* For a grown closed coat without panels, try `bodice_hold: 0.8` on that piece
  when raising the arms pulls the bodice out. The range is 0 to 1, default 0.
  It reduces upper-arm influence under the armpits before undoing the fitting
  pose. Bell sleeve vertices retain their own weights. Check the seam for a
  sharp corner at high settings. A bulge present with arms lowered needs a
  separate check of the body and the cut.
* At the outfit root, `leg_clearance: [0.01, 0.02]` adds metres to the hip
  and knee collision radii. The knee value continues along the shin. Both
  offsets default to zero and each accepts −0.04 through 0.06. They affect all
  leg colliders in this outfit. Excess clearance widens the hips. The runtime
  shader uses the largest and smallest radius of each segment, so check the
  result in motion if the knee becomes wider than the hip.
* Rebuild the outfit and character after changing these controls. New wings
  skip leg colliders even when exported with a long garment. Their spring
  motion alone does not produce an intentional wing stroke.

## Articulated plate and rigid weapons

For a suit that exists as a drawing use `draw-suit` ([guide](DRAWN_CHARACTERS.md#a-whole-suit-of-armour-draw-suit)). `platework` below is for
simple shapes given as numbers. It makes [Dunstan's maul](../project/samples/demo/dunstan/maul.yaml); his first armour was made with it too and was sent
back for looking like boxes. See the [rebuild commands](../project/samples/demo/REBUILD.md#dunstan).
Run `python -m lumina_compiler.platework` in the compiler environment.
With `--body`, it writes a skinned garment for the exact compiled study.
Omit that flag to produce a standalone prop for the weapon compiler.

- Give the recipe an `id`, a `palette` of RGB triples (0–255), and named
  `parts`. Each part has a `finish` palette key and two or more `rings`.
  Each ring is `[station, radius_a, radius_b, shift_a?, shift_b?]` in metres.
  Use strictly increasing stations and positive radii. The default axis Y
  has cross section X/Z. Axis X uses −Y/Z and axis Z uses X/−Y.
  `offset` translates the finished shape in XYZ before mirroring.
- `sides` defaults to 24. `power` 1 gives an ellipse, 0.4 a rounded rectangle.
  For armor, set `bone` to a humanoid joint at the rest pose. Use
  `pair: true` with the suffix `UpperArm`, for example, to build a left part
  and its reflected right counterpart, each rigidly weighted to its own joint.
- Armor with the default metal profile gets baked highlights and optional
  `studs: true`. Use `profile: cloth` for plain padding. The garment importer preserves the
  metal profile when it binds the plates to the character. Standalone props use solid palette materials.
- `covers` names the joints to mask. `underlayer` supplies a palette key for
  fitted cloth over that skin and `gloves` colors the hands. Rebuild after
  changing proportions. The rings keep their authored sizes. They do not
  resize automatically or resolve collisions. Test the armor in flexion
  and with the final grip, then measure both contacts in 3D.
