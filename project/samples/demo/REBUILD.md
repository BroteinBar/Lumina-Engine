# Making the five again

Everything the five are made of is a recipe or a drawing in this folder. This page has the commands, in order. How they look when it works: [the showcase](../../../docs/SHOWCASE.md).

**What "again" means.** The image, shape and movement models do not give the same result on every card and version. Expect the same character, not the same file. What the compiler does with
their results is exact: the same input gives the same bytes. Look at every step, and take another seed when one is bad ([how to judge](../../../docs/HANDBOOK.md)).

## Before the first command

1. [Set up](../../../docs/SETUP.md) the models, and `export LUMINA_GENERATORS=...` in every shell.
2. `python scripts/fetch_sample_assets.py --only vroid` for the free base bodies.
3. Work in a copy, so that the recipes find the base bodies and each other:

```sh
mkdir -p .work/samples && cp -r project/samples/demo .work/samples/ && mkdir -p .work/samples/raw
ln -s "$PWD/project/samples/raw/vroid" .work/samples/raw/vroid
ln -s "$PWD/project/samples/styles" .work/samples/styles && ln -s "$PWD/project/samples/moves" .work/samples/moves
export PROJECT=$PWD/project SPARRING=$PWD/.work/samples/demo/sparring/built
cd .work/samples/demo
lumina-compile character sparring/character.yaml --out sparring/built      # the partner they fight in the films
cd ilka                                                                    # or ivo, odalys, dunstan, skarn
```

## Ilka, Ivo, Odalys: the body

The art sheets and body proportions are included. Reuse the selected portrait,
outfit drawings and hair bundle for a repeatable visual comparison. Keep the
results you picked: they are not part of the repository.

```sh
lumina-compile draw-portrait --reference art/face.png --details art/face.png --hair-back --out portrait
# Ivo: add  --seeds 6 --words 'thick heavy straight black eyebrows low and close over narrow eyes, a long straight nose with one hard shadow along its side, a strong angular jaw, a serious look of a grown man'
lumina-compile character bare.yaml --out bare
# Ilka only, before dressing
# lumina-compile draw-skin bare --front art/front.png --words 'Lean, strong arms of a young woman fighter with light brown skin' --out skin
lumina-compile draw-outfit outfit.yaml --out outfit
lumina-compile character dressed.yaml --out dressed
```

Then the hair, each with their own words:

```sh
# Ilka
lumina-compile draw-hair --character dressed --portrait art/face.png --hair 'short choppy ash blonde hair in soft layered pointed strands down to the jaw, a long swept side fringe over the forehead, longer on her left side, tucked behind the right ear, tapered at the nape' --length short --triangles 50000 --seeds 4 --spikes 1.12 --out hair_spikes
# Ivo
lumina-compile draw-hair --character dressed --portrait art/face.png --hair 'chin length straight black hair parted in the middle, falling in smooth pointed strands on both sides of the face, thick and slightly choppy at the ends' --length short --spikes 1.12 --triangles 50000 --seeds 4 --out hair
# Odalys
lumina-compile draw-hair --character dressed --portrait art/face.png --hair 'very long thick curly silver white hair falling over the shoulders and down the back to the waist in loose spiral curls, long curled locks in front of both shoulders, a centre parting' --length long --triangles 60000 --seeds 3 --spikes 1.12 --out hair3
```

Finish with `lumina-compile character hero.yaml --out hero`.

## Crosswind

The dagger is `blade.glb` in her folder; `make_blades.py` beside it is how it was built. The guard lives in the
idle and finale move recipes. The takes we picked are not in the repository (they are inside her packed hero), so
`draw-attack` makes new ones: the same attack, not the same frames.

```sh
lumina-compile weapon weapon.yaml --out blades
lumina-compile draw-attack crosswind.attack.yaml --out attack
lumina-compile stage-ultimate crosswind.ultimate.yaml --motions attack/motions --out play
mkdir -p hero/moves
cp attack/motions/ilka_idle.lumina_motion.json hero/moves/ilka_idle.lumina_motion.json
cp attack/motions/ilka_idle.lumina_motion.json hero/moves/ilka_idle__light_quick.lumina_motion.json
```

Set REDOT to the executable, PROJECT to the imported project and SPARRING to
the compiled target bundle, all absolute paths.

```sh
"$REDOT" --path "$PROJECT" --script res://tests/attack.gd -- --bundle "$PWD/hero" --weapon "$PWD/blades" --style light_quick --idle ilka_idle --target "$SPARRING" --target_style light_quick --target_idle idle_unarmed --motions "$PWD/attack/motions" --play "$PWD/play/end.yaml" --out "$PWD/review" --every 1 --after 60
```

Check the six hit ticks 78, 98, 126, 175, 194 and 282. The last small step
lands at 401. From there the planted blend runs to 429. The source motion is
30 fps and the action runs at 60 ticks per second. Capture every tick through the following second.
For a headless regression run add `--steps "$PWD/steps.json" --max-handoff-metres 0.02`
and keep `--after 60`. This checks the hips, both feet and the sword hand
from tick 429 to 430. Also watch the preceding half-second at normal speed.

## First Gale and Noonbell

The plan files describe intent. The adjacent YAML timelines use built-in
motion clips, pose, spring, camera, event and effect tracks. Set PLAY to
`first_gale.yaml` for Ivo, `noonbell.yaml` for Odalys or `../garment_fit.yaml`
for either outfit check. Use a different output folder for each capture.

```sh
MOTIONS="$PWD"
if [ "$PLAY" = noonbell.yaml ]; then
  lumina-compile draw-attack noonbell.attack.yaml --out attack
  MOTIONS="$PWD/attack/motions"
fi
lumina-compile validate-choreography "$PLAY"
"$REDOT" --path "$PROJECT" --script res://tests/attack.gd -- --bundle "$PWD/hero" --target "$SPARRING" --target_style light_quick --target_idle idle_unarmed --motions "$MOTIONS" --play "$PWD/$PLAY" --out "$PWD/review" --every 1
```

Ivo's two blades share one hit at tick 117. His wind is `fx_recipes/VFX_Gale_*.py`; its feather is made first, with
`python fx_recipes/textures/feather.py <effect project>/vfx/textures/processed/T_Feather01.png`. First Gale uses a shallow knee bend on
lift and landing. This short airborne attack does not certify a walk or sustained flight cycle.

For Odalys add `--style light_quick --idle odalys_idle` and film every tick up to 352. The light is in her hand from tick 36, thrown at 170, above
the target from 200 and falls at 220. Look at the two hand-overs of the light, at the hem and the knees in the turn (112 to 165) and at
the target, who must stay inside the circle.

## Dunstan

He needs all the models. He is 1.97 m tall.

```sh
lumina-compile draw-portrait --as-drawn --reference art/face.png \
  --words 'This is a man with short copper red stubble over the whole jaw and chin. The irises are light pale steel blue, clearly blue, instead of brown. One thin dark brown scar line, three centimetres long, starts high on the forehead above the eyebrow on the right side of the picture and runs straight down into that eyebrow' --out portrait
lumina-compile draw-head --art art/face.png --drawing art/bust.png --pick 2 --out head      # art/bust.png: the same face without the armour, neck bare
lumina-compile draw-neck --bust art/bust.png --side art/bust_side.png --style portrait/crop.png --words "very thick" --out neck
lumina-compile character broad.yaml --out broad
lumina-compile draw-hair --character broad --portrait art/face.png \
  --hair 'short thick copper red hair, combed up and back off the forehead in chunky pointed tufts, closely cropped at the sides and the nape, with a clean hairline and bare ears' \
  --length short --cropped --triangles 50000 --seeds 4 --out hair
lumina-compile draw-suit suit.yaml --out suit
lumina-compile character hero.yaml --out hero
lumina-compile generate-moves --character hero --profile ../../styles/heavy_deliberate.style.yaml --moves idle_dunstan.move.yaml
python -m lumina_compiler.platework maul.yaml --out maul.glb
lumina-compile weapon weapon.yaml --out weapon
lumina-compile draw-attack faultline.attack.yaml --out attack
lumina-compile stage-ultimate faultline.ultimate.yaml --motions attack/motions --out staged
mkdir -p review
"$REDOT" --path "$PROJECT" --script res://tests/attack.gd -- --bundle "$PWD/hero" --weapon "$PWD/weapon" --target "$SPARRING" --target_style light_quick --target_idle idle_unarmed --style heavy_deliberate --idle dunstan_idle --motions "$PWD/attack/motions" --play "$PWD/staged/end.yaml" --out "$PWD/review" --every 1 --after 90
```

Copy `attack/motions/dunstan_idle.lumina_motion.json` into `hero/moves/`, once under its own name and once as `dunstan_idle__heavy_deliberate.lumina_motion.json`, before filming.
His effects are `fx_recipes/VFX_Fault_*.py`.

Faultline is one continuous clip: raise, slam, drag, sweep, home. Making it takes about 40 minutes on the R9700; a change of `blade`, `faces`, `grip_at`, `leans`, `breathes`, `plate` or `collar` alone is applied to the finished takes in seconds.
The staging only bends the time in it and places the two contacts (ticks 126 and 208); read them again when the movement changes. `plate` and `collar` hold his back and neck to what steel allows. Look at the follow-through from behind:
that is where the plates gape first.

## Skarn

```sh
lumina-compile draw-creature body.yaml --out body                              # shape, paint and bones; about two minutes
lumina-compile creature creature.yaml --out bundle
lumina-compile animate-creature skarn.beast.yaml --character bundle            # the list of acts becomes movement
lumina-compile stage-ultimate hunt.ultimate.yaml --motions bundle/moves --out staged
mkdir -p review
"$REDOT" --path "$PROJECT" --script res://tests/attack.gd -- --bundle "$PWD/bundle" --style skarn --idle skarn_idle --target "$SPARRING" --target_style light_quick --target_idle idle_unarmed --motions "$PWD/bundle/moves" --play "$PWD/staged/end.yaml" --out "$PWD/review" --every 1
```

The shape and paint we chose are in `picked/`; `picked/review.png` shows what to compare yours with. More in [Making creatures](../../../docs/MAKING_CREATURES.md).

## One file for a game

```sh
lumina-compile generate-moves --character hero --profile ../../styles/light_quick.style.yaml --moves ../../moves/{react_hit_light,react_hit_heavy,knockdown,death}.move.yaml
lumina-compile pack-hero hero.pack.yaml --out ilka.zip
```

Dunstan's style is `heavy_deliberate`; Ivo also needs `../../moves/idle_commanding.move.yaml`. Skarn made his own with `animate-creature`. `hero.pack.yaml` in each folder expects the folder names used on this page.
How a game opens the file: [Host integration guide](../../../docs/sdk/HOST_INTEGRATION_GUIDE.md#a-hero-in-one-file).

## A film from the pictures

`attack.gd` with `--every 1` writes one numbered picture for each of the 60 ticks in a second. It needs a screen or `xvfb-run -a`, and a graphics card.

```sh
ffmpeg -framerate 60 -pattern_type glob -i 'review/f_*.png' -c:v libx264 -pix_fmt yuv420p -crf 20 film.mp4
```
