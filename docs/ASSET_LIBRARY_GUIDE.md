# Lumina Asset Library Guide

For character work, start with [Building reusable characters](CHARACTER_WORKFLOW.md).

How to keep a reusable library of clean 3D parts (base bodies, hair cuts, outfits, gear) outside
any one game, and turn a 2D character drawing into a compiled Lumina character in three commands.
No Blender, no modelling: every part is an artist-made VRM or glTF, and Lumina only cuts, fits and
recolours it.

---

## 1. Library layout

One directory per library. It can live anywhere (its own repo, a shared drive); Lumina never assumes
a path, every command takes `--library`.

```
my_library/
  library.yaml                 optional: extra dirs to scan, e.g.
                               #   attachments_dirs: [../gear/compiled]
                               #   weapons_dirs: [../weapons/compiled]
  body_templates/<id>.yaml      reusable proportions, with per-character overrides (docs/BODY_SHAPING.md)
  bases/<id>/                  clean base bodies          (lumina-compile register-base)
     base_meta.json            sex, height, heads tall, face width, expressions, source SHA-256 + licence
     base.yaml                 recipe fragment every character on this base starts from (edit freely)
     thumb.png
  hair/<id>/                   artist hair cuts           (lumina-compile extract-hair)
     hair.glb                  hair meshes + textures + spring joints, head bone at the origin, +Z facing
     hair_meta.json            provenance, head frame (face width), spring chains, length/colour tags
     chains.json               the same chains for `lumina-compile attachment --spring-chains`
     thumb.png
  outfits/<id>/outfit_meta.json  {"id", "source": "<donor.vrm, relative>", "match": "<regex of meshes>", "tags": []}
  attachments/<id>/            compiled gear              (lumina-compile attachment)
  weapons/<id>/                compiled weapon props      (lumina-compile weapon)
```

A working example ships with the engine: `project/samples/library/` (two CC0 VRoid bases, nine
CC0 VRoid hair cuts, plus the sample KayKit gear and weapons through `library.yaml`).

### Licences

Record every source's licence before it goes in. `extract-hair` and `register-base` copy the VRM's
own embedded licence and the file's SHA-256 into the meta JSON, but the embedded field is only
what the author typed: check the store page too. Rules of thumb:

| Source | Typical terms | OK for a shipped game? |
|---|---|---|
| VRoid Studio sample models (pixiv) | CC0 for the beta set; the AvatarSample_A/B/C "Other" terms allow commercial use but forbid reselling the model as-is | yes (read the page) |
| Your own VRoid Studio exports | yours | yes |
| BOOTH / itch.io packs | per pack: many allow game use, many forbid redistribution of the raw model | usually, if the compiled bundle is not the raw model; read it |
| VRoid Hub downloads | per model "conditions of use" panel | only when commercial use is allowed |

---

## 2. Adding parts (about 5 minutes each)

### A base body
1. In VRoid Studio: make a neutral body (or open a sample), **Export → VRM (0.x or 1.0)**. Keep
   expressions on; the face's blend shapes become Lumina's expressions.
2. Register it:
   ```bash
   lumina-compile register-base --vrm path/Base_M.vrm --id base_m --sex male --out my_library/bases/base_m
   ```
   This writes `base_meta.json` (the numbers the part matcher compares against), a thumbnail and
   `base.yaml` (material profile rules and bake settings; VRoid names work out of the box).

### A hair cut
1. In VRoid Studio: put the hairstyle on any body, export the VRM. A BOOTH/itch `.vrm` works as it is.
2. Cut it out:
   ```bash
   lumina-compile extract-hair --vrm path/Donor.vrm --id short_parted --out my_library/hair/short_parted
   ```
   Every mesh whose node, mesh or material names match `--match` (default `(?i)hair`) is kept with
   its textures and spring-bone chains. VRoid's MToon hair colour is baked into the texture. Nothing
   is regenerated: the strands are the artist's own.
3. Optional, for runtime hot-swapping as a head attachment:
   ```bash
   lumina-compile attachment --source my_library/hair/short_parted/hair.glb --id hair_short_parted \
       --slot head --bone head --spring-chains my_library/hair/short_parted/chains.json --out gear/hair_short_parted
   ```

### An outfit (from another VRM on the same humanoid rig)
```json
{"id": "school_uniform", "source": "../../donors/Uniform.vrm", "match": "(?i)body", "tags": ["uniform"]}
```
The outfit graft swaps the base's matching meshes for the donor's, rebinding each vertex onto the
base skeleton through the shared humanoid bone names. It works best between bases of similar build.
The donor's skirt or coat springs are not carried over, so the garment follows the body rigidly.

### Gear and weapons
`lumina-compile attachment` (11 slots) and `lumina-compile weapon`.
Put the compiled bundles under `attachments/` and `weapons/`, or point `library.yaml` at them.

---

## 3. A hero in three commands

```bash
# 1. draft a recipe from the drawing (offline heuristics; add --vlm-url for a vision model)
lumina-compile match-parts --reference art/hero_front.png --face-reference art/hero_face.png \
    --library my_library --id hero --out heroes/hero --tag female \
    [--vlm-url http://<host>:8080/v1 --vlm-model <vision model>]

# 2. compile it (hair graft, proportions, outfit, then the usual Lumina bake)
lumina-compile character heroes/hero/character.yaml --out bundles/hero

# 3. transfer the drawing's colours onto the compiled atlases
lumina-compile paint-skin --bundle bundles/hero --reference art/hero_front.png \
    --face-reference art/hero_face.png --skin-id hero
```

Note the order: `paint-skin` repaints a *compiled* bundle, so it runs after `character`.

**Step 1** writes `character.yaml` (review it, as it's a draft), `match_report.json` (every
measurement, the hair ranking, and which fields came from the VLM or from the offline rules),
`catalog_sheet.png` and `match_debug.png` (the face box, the hair mask and the shoulder line the
offline rules measured). Useful `--tag`s: `male` or `female` (the most reliable hint), `long`,
`broad` or `slim`, `weapon:<archetype>`, or any attachment id. Without `--vlm-url`, or when the
endpoint fails, the draft is fully deterministic. With it, any id the model invents is discarded
and the offline pick is used instead.

**The recipe** is a normal `character.yaml` plus three optional blocks:

```yaml
base_body: ../../my_library/bases/base_f/Base_F.vrm   # alias of `source:`
hair:
  source: ../../my_library/hair/short_bob   # a hair bundle dir, its hair.glb, or a raw .vrm
  scale: 1.0          # on top of the automatic face-width fit (0.5..2.0)
  offset: [0, 0, 0]   # metres, head frame, +Z forward
outfit:
  source: ../../donors/Uniform.vrm
  match: "(?i)body"
proportions:
  height_m: 1.62        # soles stay on the ground
  shoulder_scale: 1.0   # 0.7..2.0; above 1.3 only for bodies under armour
  head_scale: 1.0       # 0.7..1.3; expressions and eye bones scale with it
```

**Step 3** options worth knowing (paint-skin v2):

| Option | What it does |
|---|---|
| (default) | Hair gets a root-to-tip gradient (deep roots, primary, a soft upper highlight band, lighter tips) laid along the strands through the mesh, with the strand linework kept. Brows and lashes take the hair's deep tone. Irises take the drawing's own iris, dark and highlight tones, with pupil contrast. Garments named top/bottom/shoe take the torso, legs and footwear colours. |
| `--face-decal mark.png [--face-decal-rect u,v,w,h]` | Composites a scar, freckles or face paint onto the face atlas (UV space). |
| `--decals decals.yaml` | `decals: [{material: "(?i)tops", image: crest.png, rect: [0.1, 0.2, 0.2, 0.2], opacity: 1}]`, for emblems and trims on outfits or gear. |
| `--uv-paint-endpoint URL --uv-paint-prompt "..." --lora name` | Sends matching atlases (`--uv-paint-materials`) to an external UV-space painter and composites the result inside the atlas alpha. The JSON contract is in `compiler/lumina_compiler/uv_paint.py`; `file://dir` serves fixtures offline. |
| `--no-hair-gradient` | Falls back to the v1 flat hair recolour. |

Swap hair later by editing `hair.source` and recompiling, or at runtime with
`LuminaStage.equip_attachment(slot, <hair attachment bundle>)` on a base compiled with its own hair
hidden (`hide_nodes: [Hair001]`).

---

## 4. Checking the result

`project/tests/roster_plate.gd` renders compiled characters wearing their skins. It takes every
input as an argument:

```bash
redot --path project --script res://tests/roster_plate.gd -- \
    --bundles /abs/bundles/hero,/abs/bundles/hero_alt --skins hero,hero --views front,bust34 --out /tmp/plate
```

`project/tests/hair_plate.gd` puts bases side by side wearing several hair attachments.
`scripts/compose_roster_plate.py` lays the stills out next to the original drawing. For a 60 fps
action clip, run `director/headless_capture.gd --choreography combo_3hit_1h --all-frames --caster-bundle <bundle> --skin <id>`
and encode it at `-framerate 60`.

## 5. Fitted garment templates (experimental)

Use the offline fitter for an unskinned garment mesh plus front and optional back drawings.
A reusable template supplies fit settings and optionally a base mesh. The character supplies
the base VRM, a full-body drawing, matching segmentation masks, and artwork for each layer.
The runtime loads the ordinary compiled skeleton and meshes. Adding a template requires no
runtime changes.

The [starter templates](../scripts/parts/templates/) contain fitting rules only. Supply your
own mesh in the layer or add a `mesh: meshes/boot.glb` default to your own template. Template
paths resolve from the recipe directory. A mesh defined in a template resolves from the
template directory. Local layer fields override defaults, with `flags` replacing the full list.

Example `fit.yaml` in the repository root, with project-specific inputs under `art/`:

```yaml
version: 1
base: art/base.vrm
figure: art/body.png
mask: art/masks.npy
names: art/names.json
arm_deg: 0
layers:
  - name: trousers
    template: scripts/parts/templates/trousers.yaml
    mesh: art/trousers.glb
    front: art/trousers.png
  - name: boots
    template: scripts/parts/templates/footwear.yaml
    mesh: art/boots.glb
    front: art/boots.png
    back: art/boots_back.png
    clear: 0.014
  - name: belt
    template: scripts/parts/templates/waist_band.yaml
    mesh: art/belt.glb
    front: art/belt.png
```

Use an ordered JSON list of mask names matching the first dimension of the NumPy mask
array (N × height × width). Layer names must match mask names. List inner layers first.
Use arm_deg 0 for T-pose fitting and layer clearance. Distances are metres.
The fitter needs NumPy, PyYAML, Pillow, SciPy, trimesh and xatlas, plus the geometry
backends for the selected operations (e.g. rtree for ray tests, fast-simplification
for decimation). Start with a low resolution preview.

```sh
python scripts/parts/fit_garment.py --recipe fit.yaml --tex 256 --out build/parts.glb
```

Add these fields to the character YAML beside the same base_body. Paths here resolve
from the character YAML. Use the exact exported mesh name and a humanoid bone present
in the fitted skin. Omit rigid_garments for ordinary deformable pieces.

```yaml
garments: [build/parts.glb]
rigid_garments:
  garment_belt: hips
```

A rigid binding preserves the rest offset. It suits a stiff belt or buckle. Test for
clipping against the abdomen and thighs. For paired items the fitter needs two distinct
mask regions to place separate copies. When it makes two copies, each excludes opposite-side
bones. A single connected mask does not trigger this correction.

### Review before baking textures

```sh
python scripts/parts/audit_garments.py character.yaml --sheet build/fit.png > build/fit.json
```

The same command accepts a compiled bundle directory instead of character.yaml. Each
probe rotates one thigh forward or one upper arm down by 60 degrees from the rest pose.
The sheet shows legs from the side and arms from the front. Each cell scales independently.
Orange marks projected triangles with at least one edge changing length by more than 20%,
including hidden triangles. JSON counts triangle edges separately, including shared edges
twice, excluding rest lengths below 1 mm. Motion is in model space before host scaling.

Compare the same garment across revisions. A hip-bound belt should remain still during a
thigh probe. A boot should move with its own leg without stretching toward the other one.
Flexible cloth will show some deformation. Inspect the flagged regions and check actual
battle poses for intersections, texture errors and silhouette quality. These probes do
not measure collisions or simulate cloth.

Refit when switching base bodies. The template can share a mesh across characters, but
proportions, placement and skinning must be checked for each body. This workflow does
not yet provide automatic tailoring to arbitrary body shapes or editable sewing patterns.
