# Setting up

Three levels. Take only the one you need.

| Level | You can then | Needs |
|---|---|---|
| **1. Play** | run the addon and its samples, put battles into your game | Redot or Godot |
| **2. Compile** | turn models, weapons, recipes and movements into files the addon plays | Python, no graphics card |
| **3. Draw** | make characters, clothes, armour, creatures and attacks from art and words | a graphics card and the models below |

## 1 and 2: engine and compiler

- **Redot 26.2** is what everything was tested with. It belongs to the Godot 4.5 family; Godot 4.5 or later should work and is tried less often.
- **Python 3.9 or later.** `pip install -e ".[test,forge]"` brings numpy, Pillow, PyYAML, scipy and pytest.
- **A C++ compiler** (`g++` or `clang++`), only for `pack-hero --target levels`.
- **ffmpeg** if you want films out of the pictures.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test,forge]"
python scripts/fetch_sample_assets.py --only vroid
export REDOT=/path/to/redot                 # tests and scripts look here first
python scripts/first_import.py
pytest -q                                   # 15 to 25 minutes; tests without their model or program are skipped
```

See the compiler work without any AI model (half a minute):

```sh
lumina-compile character project/samples/demo/sparring/character.yaml --out .work/sparring
```

**Why `first_import.py`?** Redot keeps a list of the addon's classes in `project/.godot`, which is not in git. Until it has scanned the project once, every script fails with "Could not find type LuminaStage".
The script also registers the Effekseer extension before that scan, because Redot 26.2 crashes when it first meets it in the middle of one.

**Android** with the OpenGL renderer and MSAA needs [two small repairs to Redot 26.2](../third_party/redot_patches/README.md). Godot has the first of them from 4.8 on. Everything else runs on the ordinary engine.

## 3: the models

None is included, and none is downloaded behind your back.

| Model | For which commands | Size | Licence (read it yourself before you publish or sell) |
|---|---|---|---|
| [Qwen-Image 2.1 Turbo](https://docs.comfy.org/tutorials/image/qwen/qwen-image-2-1), int8, with its text encoder and VAE, in [ComfyUI](https://github.com/comfyanonymous/ComfyUI) | every `draw-…` command: all drawing and painting | 7.3 + 9.4 + 0.7 GB | its own, reported as a **research licence** with separate terms for commercial use |
| [TripoSG](https://github.com/VAST-AI-Research/TripoSG) | `draw-hair`, `draw-head`, `draw-suit`, `draw-creature`, sculpted clothes | 7.7 GB | MIT |
| [SAM 3D Body](https://github.com/facebookresearch/sam-3d-body) (DINOv3) | `draw-body`, and attacks from drawn poses | 2.7 GB | Meta's SAM licence; access is requested on Hugging Face |
| [Kimodo-SOMA-RP](https://research.nvidia.com/labs/sil/projects/kimodo) v1.2 | `draw-attack`: movement | 1.1 GB | NVIDIA Open Model License |
| [Llama 3 8B Instruct](https://huggingface.co/meta-llama/Meta-Llama-3-8B-Instruct) with two LLM2Vec adapters ([first](https://huggingface.co/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp), [second](https://huggingface.co/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised)) | reads the sentences for Kimodo | 16 + 0.3 GB | Meta's Llama 3 licence; access is requested |
| [rtmlib](https://github.com/Tau-J/rtmlib) (YOLOX-m, RTMW 384x288) | finds faces and joints in pictures; runs on the processor | small | Apache-2.0 |
| [SkinTokens](https://github.com/VAST-AI-Research/SkinTokens) | bones for a new creature, or for a 3D model without any | 1.6 GB | MIT (its code; read [the model's page](https://huggingface.co/VAST-AI/SkinTokens) too) |
| [Effekseer](https://effekseer.github.io) editor | only to draw new effects by hand | small | MIT |

The sizes are the models alone; every Python environment with PyTorch takes several gigabytes more.

### What goes where

| Model | Install by | Files, and the entry in the generators file that points to them |
|---|---|---|
| Qwen-Image 2.1 | ComfyUI's own guide | `diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors`, `text_encoders/qwen3vl_8b_int8_convrot.safetensors`, `vae/qwen_image_2.1_vae_bf16.safetensors`, in ComfyUI's `models/` |
| TripoSG | its README, then `pip install diso fast-simplification` | `model_root`: the code. `weights`: all of [VAST-AI/TripoSG](https://huggingface.co/VAST-AI/TripoSG) |
| SAM 3D Body | its INSTALL.md | `pose_code`: the code. `pose_weights`: all of [facebook/sam-3d-body-dinov3](https://huggingface.co/facebook/sam-3d-body-dinov3), `assets/` too |
| Kimodo | [its README](https://github.com/nv-tlabs/kimodo), in the environment of SAM 3D Body | `checkpoints`: a folder that holds the folder `Kimodo-SOMA-RP-v1.2` ([files](https://huggingface.co/nvidia/Kimodo-SOMA-RP-v1.2)) |
| Llama 3 and adapters | nothing to install | `text_encoders`: a folder with `meta-llama/Meta-Llama-3-8B-Instruct`, `McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp` and `McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised` |
| rtmlib | `pip install rtmlib onnxruntime` | `models`: a folder with `yolox_m*.onnx` and `rtmw*384x288*.onnx`; rtmlib fetches them into `~/.cache/rtmlib/hub/checkpoints` when it is first used |
| SkinTokens | its README | `code`: the code, with the weights where its `download.py` puts them |

`hf download NAME --local-dir FOLDER` fetches everything of one model. The versions we ran are in [the handbook](HANDBOOK.md#environments).

**A LoRA for your character is optional.** The five demonstration characters were made without one.

### Where to start

You do not need all of it on the first day.

1. **ComfyUI with Qwen-Image** gives you portraits, painted skin and *grown* clothes. That already makes a hero in cloth, with hair from the library (`match-parts`).
   Copy the folder [`comfyui/lumina_fast_reader`](../comfyui/lumina_fast_reader/__init__.py) into ComfyUI's `custom_nodes` and start ComfyUI again. A picture made from another picture then took 23 seconds instead of 63 on our card, and looks the same. Lumina finds it by itself and does without it when it is not there. With 24 GB or more, do not start ComfyUI with `--disable-smart-memory`: 15 seconds.
2. **Add TripoSG** for hair of their own, heads that are right from the side, armour, hats and creatures.
3. **Add SAM 3D Body and Kimodo** for your own attacks. Without them, `generate-moves` makes plain ones on the processor.

### Graphics card

One model at a time: no two have to be loaded together.

| Step | Uses when it may | Smallest that worked | Main memory |
|---|---|---|---|
| Drawing and painting (Qwen-Image) | 10.6 GB, more if free | **5.5 GB** | about 9 GB |
| Sculpting (TripoSG) | 8 GB | **4.7 GB** | about 6 GB |
| Reading a body or a pose (SAM 3D Body) | 5 GB | **4.0 GB** | up to 19 GB |
| Movement (Kimodo), sentences read on the card | 17 GB | 17 GB | about 11 GB |
| Movement (Kimodo), sentences read on the processor | 2 GB | **1.4 GB** | up to 16 GB |
| Bones for a creature (SkinTokens) | 12 GB | **5.3 GB** | about 12 GB |
| Compiling, checks, packing, `generate-moves`, attacks from a pose list | none | none | small |

These are what the programs held themselves; the driver takes about half a gigabyte more. They were measured by forbidding each program more than 5.3 GB on a 32 GB card; for the drawing step the card was filled until 5.5 GB were left, and the picture was the same to the last pixel. A whole character was then made that way, from its description to the packed hero without an attack: 83 drawings, 64 minutes. In an earlier try ComfyUI stopped at the eighth drawing with a page fault of the AMD driver (R9700, ROCm 7.2); it did not come back. Each command keeps what it has drawn, so restart ComfyUI and run it again.

**On a small card:**
- Close everything else that uses it, a browser included. With 6 GB the screen has to hang on another card or on the processor's own graphics.
- Start ComfyUI with `--disable-smart-memory --disable-async-offload`. Without the first, the models stay on the card and the picture finds no room at the end. Without the second, ComfyUI keeps up to 1.3 GB after it has let its models go, and sculpting then needs 7 GB in all instead of 5.8. Neither made a drawing slower here.
- Put `text_device: cpu` under `motion:` in the generators file. It cost no time here: 212 seconds against 226.
- Sculpting notices a card under 11 GB by itself and moves its drawing part out of the way. `LUMINA_SMALL_CARD=1` in the environment of its `python` asks for that on a larger one.
- Let ComfyUI go before the other models start. The commands ask it to by themselves.

**With little main memory**, leave out SAM 3D Body and Kimodo: they are what needs more than 16 GB.

**AMD works for every step**, tried on a Radeon AI PRO R9700 with ROCm 7.2: Dunstan was made on that card, movement included. The handbook has [the stand-ins and versions for AMD](HANDBOOK.md#without-an-nvidia-card).

### Keep their environments apart

The models want versions that contradict each other. Give each its own Python environment and tell Lumina where they are, in one file:

```yaml
# generators.yaml; leave a section out if you do not have that model
comfy: http://127.0.0.1:8188
mesh:                                 # TripoSG
  python: /path/to/venv-triposg/bin/python
  model_root: /path/to/TripoSG
  weights: /path/to/triposg-weights
  workdir: /path/to/scratch
motion:                               # Kimodo and SAM 3D Body
  python: /path/to/venv-motion/bin/python
  workdir: /path/to/scratch
  pose_code: /path/to/sam-3d-body
  pose_weights: /path/to/sam-3d-body-dinov3
  text_encoders: /path/to/textenc
  checkpoints: /path/to/kimodo-checkpoints
  # text_device: cpu                  # for a card under 24 GB: movement then takes 2 GB of it, not 17
face:                                 # rtmlib
  python: /path/to/venv-face/bin/python
  models: /path/to/checkpoints
rig:                                  # SkinTokens: only for creatures, and for models without bones
  python: /path/to/venv-skintokens/bin/python
  code: /path/to/SkinTokens
  workdir: /path/to/scratch
```

```sh
export LUMINA_GENERATORS=$PWD/generators.yaml
```

**Set that variable in every shell.** Without it, `character` leaves out the painted face without stopping.

A model may live on another computer: add `host: name` to its section and Lumina reaches it over ssh. Versions that worked are in [the handbook, part 4](HANDBOOK.md#4-what-you-need).

## When something does not run

| You see | Do |
|---|---|
| `Could not find type "LuminaStage"` | `python scripts/first_import.py` |
| Redot crashes on the first import | the same: it registers Effekseer first |
| The face is the base model's | `LUMINA_GENERATORS` is not set, or its `face` section is missing |
| Out of memory in movement | ComfyUI still holds the card. Stop it, run the step again; what is finished is kept |
| No pictures with `--headless` | it draws nothing. Use `xvfb-run -a` or a screen |

More in [the handbook, part 3](HANDBOOK.md#3-troubleshooting).
