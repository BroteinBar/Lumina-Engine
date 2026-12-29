# Working on Lumina

For coding agents, and good advice for people. The map of the code is [docs/SYSTEM_OVERVIEW.md](docs/SYSTEM_OVERVIEW.md); every document is listed in [docs/README.md](docs/README.md).

## Before you start

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test,forge]"
python scripts/fetch_sample_assets.py --only vroid
export REDOT=/path/to/redot               # every script and test looks here
python scripts/first_import.py            # once, and after every new `class_name`
pytest -q                                 # 15 to 25 minutes; note how many pass BEFORE you change anything
```

| Your task | Read first |
|---|---|
| Make a character | [Handbook](docs/HANDBOOK.md), all of parts 1 and 2 |
| Make or change an attack | [Making attacks](docs/MAKING_ATTACKS.md), then the handbook's part 2 |
| Something looks wrong | [Handbook, part 3](docs/HANDBOOK.md#3-troubleshooting), then search [the field notes](docs/FIELD_NOTES.md) |
| Put Lumina into a game | [Host guide](docs/sdk/HOST_INTEGRATION_GUIDE.md) |
| Change the engine | [What Lumina is made of](docs/SYSTEM_OVERVIEW.md) |

## Rules

1. **Nothing particular in the engine.** No hero, game, colour or path of one project in `compiler/` or `project/addons/lumina/`. It belongs in a recipe.
2. **A result must come from a recipe and a command.** If you had to change a file by hand, the engine lacks a control: add it, or say plainly that the result is an experiment.
3. **Look at the pictures, at full size, after every step.** A check that passes is where judging starts. Say what you saw and what you did not check, and keep that apart from what you measured.
4. **A person accepts a character.** Do not call your own work finished.
5. **Measure before you repair.** Write down the cause only if you measured or showed it; mark a guess as a guess. What was sent back goes into the field notes with its cause and its cure.
6. **Never change a test to make it pass.** If test and code disagree, say so.
7. **Do not edit the compiler, addon or tests while the test suite runs.** Some tests read them.
8. **Experiments go into `.work/`**, which git ignores. Redot writes many `.import` files: add files to git by name, never all at once.
9. **Stop programs by their process number**, never by a name pattern.
10. **Check licences** before you add a model, a movement or a picture: free to pass on and to sell with. No Mixamo movement, no meshes from Hunyuan3D, nothing marked non-commercial. Add it to [THIRD_PARTY.md](THIRD_PARTY.md).

Match the code around you: comments say *why*, names say what a thing is in the game. Write documents in short, plain sentences.
