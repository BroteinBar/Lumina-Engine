# Forge input contract

> **Older way, kept for reference.** `forge` builds a whole character in one go with Hunyuan3D, whose licence excludes the EU, the UK and South Korea. For new characters use the [`draw-…` commands](DRAWN_CHARACTERS.md).

What `lumina-compile forge` needs from its inputs to produce a sharp character, and what it checks.
The forge audits every input at the start of a run (`forge/input_validator.py`) and records the
measurements and warnings under `input_audit` in `forge_report.json`. With `--strict-inputs`, any
miss stops the run before the generative models are called.

The numbers below match the constants at the top of `input_validator.py`. Change both together.

## Why sizes matter

Every later stage can only lose detail. In Forge v1 the whole face came out of a 1024² full-body
A-pose, where it occupied about 80×63 px and had to be upscaled 6.3×. Hence:
- the face now gets its own input: a portrait, supplied or synthesized;
- the body sheet has a floor on how many pixels it gives the face when no portrait is available.

## 1. Primary character sheet — `--input`

| | Minimum | Recommended |
|---|---|---|
| Size | 1024 px tall | 1536×2048 or 2048×2048 |
| Framing | the whole figure, top of the hair to the soles, not touching the image edges | 4–10% margin all round |
| Figure area | 4–85% of the image | ~25–45% |
| Face crop, if no portrait is used | 256×256 px | 384 px or more |
| Sharpness (variance of the Laplacian on 0–255 luminance, inside the figure) | ≥ 40 | ≥ 500 (crisp anime linework) |
| Tonal range (luminance p98 − p2, inside the figure) | ≥ 0.45 | ≥ 0.7 |
| Background | flat: corner spread ≤ 6 (0–255), or a real alpha channel | transparent PNG |

Other guidance:
- **Lighting:** flat, neutral and even. Painted cast shadows end up baked into the texture and then
  fight the engine's own cel shading.
- **Silhouette:** unobscured. The input may be a dynamic battle pose, because stage 1 redraws it as
  an A-pose. A weapon held across the torso is fine; one that hides the face or a hand is not.
- **Linework:** crisp, without heavy blur, glow or film grain. Those read as texture noise.

## 2. Face portrait — `--face-input`, or synthesized

The forge synthesizes this with Qwen-Image 2.1, using the sheet as its reference picture (plus
`--lora` when given), unless `--face-input` supplies one.

| | Minimum | Recommended |
|---|---|---|
| Size | 512×512 | **1024×1024** |
| Pose | front-facing, symmetric, eyes on the viewer | head level, no tilt |
| Expression | neutral, eyes fully open, mouth closed | |
| Lighting | flat, even studio light | the engine's face SDF adds the shadows |
| Sharpness (Laplacian variance) | ≥ 40 | ≥ 500 |
| Framing | the whole face from crown to chin, with the hairline and ears | head and shoulders on a flat background |

The forge finds the eyes, brows, mouth and jaw on the portrait and warps it onto the canonical
head. That needs both eyes, the mouth and the chin line clearly visible: no hair across the eyes,
no hands near the face.

## 3. A-pose turnaround — front, side, back

Stage 1 synthesizes these from the sheet. Each view must have:
- **Height:** 1024–1536 px, all views from the same generation settings, with feet and crown on the
  same rows so the views line up vertically.
- **Cutout:** clean alpha, or a flat background that the deterministic cutout can lift.
- **Arms:** 35–50° below horizontal, symmetric, with clear gaps between arms and torso.
  - Qwen-Image 2.1 measured 55–59° in practice. The forge still accepts it, because the rig lifts
    the arms to a T-pose. The angle is recorded and scored.
- **Weapons:** none, hands empty.
- **Side view:** a true 90° profile. It constrains the mesh depth: the image-to-3D model guesses
  depth from the front view alone and tends to inflate the jaw, chest and shoulders.

## 4. Optional LoRA — `--lora`, `--lora-strength`, `--lora-trigger`

| Flag | Meaning |
|---|---|
| `--lora` | A Qwen-Image 2.1 LoRA in `.safetensors` (ComfyUI `LoraLoaderModelOnly` format). Either a file name already in the ComfyUI host's `models/loras/`, or a local path, which the forge copies there (`comfy.lora_dir` + `mesh.host` in the forge config). |
| `--lora-strength` | Model-only strength. Default 0.9. Useful range 0.6–1.0: below that, identity drifts; above it, the LoRA's training poses leak in. |
| `--lora-trigger` | The LoRA's trigger phrase, prefixed to every prompt. |

The LoRA, its trigger and every image arrive as arguments. The forge has no built-in knowledge of
any character.

## What the audit records

For every input it records:
- width, height and mode;
- `sharpness_laplacian_var`;
- `contrast_p2_p98`.

For sheets and views it also records:
- `figure_fill`, `figure_height_px`, `figure_cropped`;
- `background_std`, `has_alpha`.

For the sheet only: `face_box` and `face_pixel_budget`. The face box is the skin-coloured blob in
the top fifth of the figure, or anime proportions when no skin is found.

Each input also gets a list of `warnings`, one per floor it misses, plus an overall `ok`.
