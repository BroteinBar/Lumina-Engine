# What is not ours

Lumina's own code, documents and effects are under the [Mozilla Public License 2.0](LICENSE), copyright 2026 the Lumina contributors; each source file says so in its first lines, and files that cannot carry the line are covered all the same. The five demonstration characters are [free for everybody, CC0](project/samples/demo/LICENSE.md). These parts come from others and keep their licences.

## In this repository

| What | Where | From | Licence |
|---|---|---|---|
| **Seed-san** | `project/samples/raw/characters`, `compiled/characters/seed_san` | VirtualCast, Inc. | [VRM Public License 1.0](https://vrm.dev/licenses/1.0/). **Credit required: "Seed-san model by VirtualCast, Inc."** |
| VRoid sample bodies and hair | `project/samples/compiled/characters/vroid_*`, `attachments/hair_*`, `library`; the demonstration characters stand on two of them | pixiv Inc. (VRoid Project) | CC0, except `AvatarSample_A`, `_B`, `_C`: free to use, also commercially, not to be sold as they are. [File by file](project/samples/raw/README.md) |
| Animations | `project/samples/raw/motions/kaykit_cc0`, `compiled/motions` | [KayKit](https://kaylousberg.itch.io/), Kay Lousberg | CC0 |
| Staff, book, arrow | `project/samples/raw/weapons/kaykit_adventurers` | KayKit | CC0 |
| Fox | `project/samples/raw/creatures/Fox.glb` | PixelMannen; rigging and animation by tomkranis; conversion by @AsoboStudio and @scurest | model CC0; **the rest CC-BY 4.0, credit required** |
| Mana wolf | `project/samples/raw/creatures/mana_wolf.glb` | the khovax project | The Unlicense |
| Effekseer for Godot 4 | `project/addons/effekseer`, `third_party/effekseer_godot4` | Effekseer Project | MIT. Lumina's change is in the patch beside it |
| Effekseer sample effects | `project/samples/fx/effekseer/00_Version16`, `02_Tktk03` | Effekseer Project; Tktk | CC0 |
| Textures of our fire, stone and wind | `project/samples/fx/effekseer/{fire,stone,wind}/resources` | 東京AI映像合同会社 | MIT |
| meshoptimizer | `compiler/lumina_compiler/native/meshoptimizer` | Arseny Kapoulkine | MIT |
| xatlas | `compiler/lumina_compiler/native/xatlas` | Jonathan Young; based on thekla_atlas by Thekla, Inc. | MIT |

The art of the demonstration characters and the background `twilight_ruins` were drawn with Qwen-Image 2.1; every prompt is beside its pictures.

## Fetched on request

`scripts/fetch_sample_assets.py` downloads the VRoid files and checks each against a known hash.

## Not included

The AI models. You install them yourself; [docs/SETUP.md](docs/SETUP.md#3-the-models) lists each with its licence. What you make with Lumina is yours and Lumina claims nothing in it, but these models' own terms still hold.
