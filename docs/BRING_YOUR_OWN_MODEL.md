# Bring your own 3D model

You have a finished 3D person: bought, downloaded, or made in Blender. One command makes it a Lumina hero. With bones in it this needs **no graphics card and no AI model**, and takes about a minute.

```sh
lumina-compile import-model knight.glb --out knight --license "CC0, KayKit"
```

No model at hand? [KayKit's Adventurers](https://kaylousberg.itch.io/kaykit-adventurers) are free (CC0), and the knight below is one of them. Take the `.glb` out of the download.

![A free KayKit knight after one command: as imported, waiting, gathering, striking, hit, and in one of its own clips](showcase/import_knight.jpg)

## What you get

| In the folder | What it is |
|---|---|
| `bundle/` | the compiled hero, with an idle, two hits, a fall and a death made for its own body |
| `motions/` | the model's own animations as Lumina clips, if it has any. Other heroes can play them too |
| `character.yaml` | its recipe. One line for each material says how it is shaded; change it and run `lumina-compile character character.yaml --out bundle` |
| `bones.yaml` | which of its bones is which part of a person |
| `body.vrm` | the model as an ordinary VRM: metres, looking along +z, arms straight out. Every other command that takes a body takes this one |
| `report.json` | what was found and changed. `missing` lists bones it can do without: eyes that are painted on have none |

Look at it before you go on. This opens a window; without a screen put `xvfb-run -a` in front:

```sh
"$REDOT" --path project --script res://tests/import_look.gd -- --heroes "$PWD/knight" --out "$PWD/look"
```

In the first picture the palms look down and the toes ahead. In the others nothing is torn at the shoulders and the feet are on the floor.

## Pack it

Write `knight/hero.pack.yaml`. The skill is a push of the hand that fits anybody; it is in this repository:

```yaml
version: 1
id: knight
character: bundle
style: light_quick
idle: {move: idle_commanding, after_action: true}
skills:
  push: {play: ../project/samples/demo/first_poses.yaml, motions: bundle/moves}
```

```sh
lumina-compile pack-hero knight/hero.pack.yaml --out knight.zip
```

Now [play it in a game](sdk/HOST_INTEGRATION_GUIDE.md#the-shortest-start). Then give it an attack of its own, from [a list of poses](POSE_ATTACKS.md) or [a description](MAKING_ATTACKS.md).

## A .vrm

It needs no import, only a recipe. [The sparring partner's](../project/samples/demo/sparring/character.yaml) fits most VRoid models: copy it, change `id`, `license` and `base_body`, then compile it and give it its idle and hits:

```sh
lumina-compile character mine.yaml --out mine/bundle
lumina-compile generate-moves --character mine/bundle --profile project/samples/styles/light_quick.style.yaml --moves project/samples/moves/{idle_commanding,react_hit_light,react_hit_heavy,knockdown,death}.move.yaml --out mine/bundle/moves
```

## What it reads

| | |
|---|---|
| **Files** | `.glb` and `.gltf`. From `.fbx`, `.blend`, `.obj` and others: open in Blender, export as glTF binary, compression off. A `.vrm` needs no import; [write it a recipe](#a-vrm) |
| **Skeletons by name** | Mixamo, Unreal, Unity, Blender (Rigify), 3ds Max Biped, Daz, KayKit, Quaternius, Ready Player Me, VRM |
| **Skeletons without useful names** | found by their shape: two legs, two arms, a head |
| **Size, direction, pose** | centimetres or metres, standing or lying, looking either way, arms out or down. All of it is put right |
| **Pieces hung on a bone** | helmets, swords, shields: they stay on it |
| **Hair, cape, skirt or tail bones** | swing by themselves, when their names say what they are |
| **Face shapes** | blinks, open mouths, smiles and frowns, when their names say so |

Tried with ten free models from five sources. The tests build small skeletons in each of these ways and check them all.

## When something is wrong

| You see | Do this |
|---|---|
| `no bone found for: leftHand` | open `bones.yaml`, write the bone's name behind `leftHand:` (all names are listed at the end of the file), run the command again |
| an arm or a leg moves wrongly | the same: the wrong bone is named there |
| three swords and four shields at once | some packs keep every choice in one file. `--drop 'Shield\|2H_\|Offhand'` leaves pieces out; `report.json` lists them all |
| too small or too large | `--height 1.75` |
| skin shaded like cloth, a coat like metal | change that material's `profile` in `character.yaml` and compile it again |
| `ink lines would cover 48% of its picture` | no fault. The model paints many parts with one small patch of colour, so lines cannot be drawn into it; it keeps its outline |

## Without bones

If the model has none, the rig model finds them: SkinTokens, set up as `rig:` in the [generators file](SETUP.md#keep-their-environments-apart). It needs a graphics card, about a minute, and luck. **This part is a try.** Two models whose bones we had taken out came back moving well. Give it one figure, upright, arms away from the body, no sword in its hand.
[Mixamo](https://www.mixamo.com) or Blender's Rigify are the other way.

## What does not come along

- **The photographic look.** Lumina draws every hero in its own style: colours and paintings are kept, normal, roughness and metal maps are not used.
- **Animals and monsters.** They have [their own command](MAKING_CREATURES.md).
- **A weapon you can swap.** A sword inside the model moves with the hand but has no trail and no grip. Drop it here and compile it with `lumina-compile weapon`.
- **Permission.** Mixamo's, a shop's or a friend's model has its own terms. Lumina writes down what you say with `--license` and checks nothing.
