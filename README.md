# Lumina

**From a drawing to an anime fighter that moves, on your own machine.** Lumina turns front, side, back and face drawings into a 3D character, animates attacks you describe in sentences, and plays them as a battle in [Redot](https://redotengine.org) or Godot 4. Free and open for everybody.

![The five demonstration characters, drawing on the left, in the engine on the right](docs/showcase/five.jpg)

| ![Crosswind](docs/showcase/ilka.webp) | ![Noonbell](docs/showcase/odalys.webp) |
|---|---|
| ![Faultline](docs/showcase/dunstan.webp) | ![First Gale](docs/showcase/ivo.webp) |

**Everything above can be made again from this repository**, and comes out alike but not identical where a model takes part: the drawings, the recipes and [the commands in order](project/samples/demo/REBUILD.md) are included. Before and after of each, and the full films: **[Showcase](docs/SHOWCASE.md)**.

> **Version 0.1, an early preview.** It works, and everything shown here was made with it. It is a set of commands for people (and coding agents) who do not mind a terminal. Expect rough edges, and recipes that change between versions.

## What is in it

| Part | What it does | Needs a graphics card? |
|---|---|---|
| **The addon** `project/addons/lumina` | Plays battles: cel shading, ink lines, cameras, hit timing, cloth and hair that swing, effects. It knows nothing about your game's rules: you send it commands, it sends back signals | Only to display |
| **The compiler** `lumina-compile` | Turns recipes and models into files the addon plays. Checks them, too | No |
| **The drawing steps** (`draw-…` commands) | Make faces, hair, clothes, armour, creatures and movement with open models you install yourself | Yes |

You can use the addon and the compiler alone, with [your own 3D models](docs/BRING_YOUR_OWN_MODEL.md). The drawing steps are for making characters from art.

## What your computer needs

Pick the row that fits. A larger card is faster, because nothing has to be moved in and out.

| Setup | Graphics memory | Main memory | Disk for models | What you can make |
|---|---|---|---|---|
| **Play and build** | none for AI | 8 GB | none | Battles in your game, [the five finished heroes](https://github.com/BroteinBar/Lumina-Engine/releases) (a download, 8 to 24 MB each), [your own 3D model](docs/BRING_YOUR_OWN_MODEL.md) with its bones (`import-model`), idles, hits and plain attacks (`generate-moves`), attacks from a [list of key poses](docs/POSE_ATTACKS.md) |
| **Small card, poses by list** | 6 GB at the least, 12 GB in comfort, nothing else using it | 16 GB | about 26 GB | All of the above, and characters from drawings: face, hair, clothes, armour. You set the body's proportions by hand; measuring them off the drawing (`draw-body`) needs the row below |
| **Small card, everything** | the same | 32 GB | about 47 GB | All of the above, and attacks from sentences (set `text_device: cpu`), poses read from drawings, creatures |
| **Large card** | 24 GB | 32 GB | about 47 GB | The same with nothing moved out of the way |

The memory each step really took is in [docs/SETUP.md](docs/SETUP.md#graphics-card). **How sure is 6 GB?** We made Ilka from her written description to a packed hero with every program held to 5.5 GB: 83 drawings, no failure, 64 minutes instead of 51. The whole card, driver included, stayed under 5.8 GB with [the settings for a small card](docs/SETUP.md#graphics-card). It was a 32 GB AMD card pretending to be a small one; we have no real 6 GB card. So: plausible, tight, and only on a card that does not also draw your screen. With 12 GB nothing had to be squeezed. The amounts of main memory are the measured use, rounded up to a common size. If you try one, please tell us how it went.

## Try it in ten minutes, without any AI model

You need Python 3.9 or later and [Redot 26.2](https://redotengine.org) (or Godot 4.5).

```sh
git clone https://github.com/BroteinBar/Lumina-Engine lumina && cd lumina
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test,forge]"
python scripts/fetch_sample_assets.py --only vroid     # free base bodies, checked against their hashes

export REDOT=/path/to/redot
python scripts/first_import.py                         # once: Redot has to learn the addon's classes
$REDOT --path project                                  # the Director: pick fighters, play the sample skills
```

## Put it into a game

Your game decides who hits whom and for how much. Lumina plays it and tells you when each hit lands.

Copy `project/addons/lumina` and `project/addons/effekseer` into your game's `addons/`, and download `ilka.zip` from the [releases](https://github.com/BroteinBar/Lumina-Engine/releases). [The guide starts with a whole small game](docs/sdk/HOST_INTEGRATION_GUIDE.md#the-shortest-start), 30 lines; this is the middle of it:

```gdscript
var hero := LuminaHero.open("user://heroes/ilka.zip")
hero.enter(stage, "left_0")                            # somebody else stands at "right_0"
stage.hit_frame.connect(_on_hit)                       # take the damage off here
hero.play(stage, "crosswind", {"target": "right_0"})
```

Do your players download heroes? Read [SECURITY.md](SECURITY.md) first.

It was built for turn-based battles of up to four against four. A move can also be **interrupted by a hit half way**, which is the first thing a fighting game needs; [what is there and what you would have to bring](docs/INTERRUPTS.md).

## Make a character

1. **Install the models**: [docs/SETUP.md](docs/SETUP.md) says which step needs which model, how big it is, on what card it ran and under which licence.
2. **Follow [the handbook](docs/HANDBOOK.md)** with one of the five demonstration characters. Their art, recipes and every mistake we made on the way are included.
3. **Then bring your own drawing.** Without one, `lumina-compile draw-art` makes the sheets from a description.

| The five | Teaches |
|---|---|
| **Ilka** | layered clothes, two blades, fast attacks |
| **Odalys** | a long robe, a big hat, long curly hair, thrown magic |
| **Ivo** | wings and a cape |
| **Dunstan** | full plate armour, a broad body, a two-handed maul |
| **Skarn** | a creature on four legs |

## Where to read on

| You want to | Read |
|---|---|
| put battles into your game | [Host integration guide](docs/sdk/HOST_INTEGRATION_GUIDE.md) |
| make a hero | [Handbook](docs/HANDBOOK.md), then [From a drawing to a character](docs/DRAWN_CHARACTERS.md) |
| make an attack from sentences | [Making attacks](docs/MAKING_ATTACKS.md) |
| make an attack without a movement model | [Attacks from poses](docs/POSE_ATTACKS.md) |
| make a monster | [Making creatures](docs/MAKING_CREATURES.md) |
| cut a move short when a hit lands | [Interrupts](docs/INTERRUPTS.md) |
| know why something is the way it is | [Field notes](docs/FIELD_NOTES.md): what was sent back, the measured cause, the cure |
| let a coding agent work here | [AGENTS.md](AGENTS.md) |
| find any other document | [docs/README.md](docs/README.md) |

## What to expect of version 0.1

- **Linux is where it was made.** The compiler is plain Python; Windows and macOS have not been tried.
- **Two version numbers.** The addon counts its own and is at 0.9; Lumina as a whole is at 0.1.
- **A character takes an afternoon.** Once through, with nothing drawn twice, Ilka took 51 minutes on a 32 GB card (Radeon AI PRO R9700) from her description to a packed hero with plain moves. Her own acrobatic attack took another 93 minutes: over a thousand tries at its movements, of which the best are kept. A plainer attack is quicker. The first try is rarely the one you keep, so plan for looking, and for making parts again. Nothing is one click.
- **Somebody has to judge.** The commands catch many faults of the image model, not all. A hero is finished when a person says so.
- **People move best.** Four-legged creatures work from a list of acts. Wings, snakes and many legs only have plain moves.
- **Phones:** a battle of eight held 30 pictures a second on a Galaxy S20. Android with OpenGL and MSAA needs [two small repairs to Redot 26.2](third_party/redot_patches/README.md), or MSAA switched off.

## Licence

**What you make with Lumina is yours.** Characters, attacks, packed heroes, pictures, films, games: we claim nothing in them, whether you give them away or sell them, and you need not name us. The small pieces of Lumina that a finished hero carries along, such as its standard movements, are yours to pass on in it, without a notice; only our wind, stone and fire effects carry [a notice for their textures](THIRD_PARTY.md).
We can only speak for ourselves: the AI models you install and any art or 3D model you bring in have their own terms.

**The code stays open: [Mozilla Public License 2.0](LICENSE).** Use it for anything, paid work included. If you pass Lumina on with changes to its files, those files stay under this licence and their source stays available, so that what makes the tool better reaches everybody. Your game around it can be closed and sold; [what it has to say about Lumina](docs/sdk/HOST_INTEGRATION_GUIDE.md#when-you-publish-your-game) is one line.

**The five characters are yours to use too**, as they are or changed, in anything, sold or not, without naming us: [CC0](project/samples/demo/LICENSE.md), drawings, recipes and finished heroes alike. Other sample assets and bundled libraries keep their own licences: see [THIRD_PARTY.md](THIRD_PARTY.md). The AI models are not included; each has its own licence, listed in [docs/SETUP.md](docs/SETUP.md). Please read them before you sell what you make.
