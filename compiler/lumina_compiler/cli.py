# SPDX-License-Identifier: MPL-2.0
"""`lumina-compile` command line.

    lumina-compile character <character.yaml> [--out DIR]
    lumina-compile weapon <weapon.yaml> [--out DIR]
    lumina-compile attachment --source gear.glb|gear.gltf [--slot SLOT] [--bone BONE]
                              [--offset-pos X,Y,Z] [--offset-rot-deg RX,RY,RZ] [--scale S]
                              [--profile NAME=PROFILE]... [--spring-chains FILE] [--out DIR]
    lumina-compile motion <motion.yaml> [--out FILE] [--commercial-only]   # BVH/glTF -> .lumina_motion.json
    lumina-compile validate-choreography <file.yaml>... [--commercial-only] [--motions-dir DIR]
    lumina-compile bundle-all <samples_dir> [--commercial-only]   # every character, weapon and choreography under it
    lumina-compile hash <dir>                    # sha256 of every file, for determinism checks
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import sys
from typing import Dict, List, Optional

from . import GENERATOR
from .character_compiler import compile_character
from .forge.comfy import ComfyError
from .forge.mesh_gen import MeshGenError
from .motion_retargeter import choreography_commercial_errors, compile_motion
from .schemas import ManifestError, load_yaml, validate_choreography
from .weapon_compiler import compile_weapon


def hash_tree(root: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for dirpath, _dirs, files in os.walk(root):
        for f in sorted(files):
            path = os.path.join(dirpath, f)
            with open(path, "rb") as fh:
                out[os.path.relpath(path, root)] = hashlib.sha256(fh.read()).hexdigest()
    return dict(sorted(out.items()))


def validate_files(paths: List[str], commercial_only: bool = False, motions_dir: Optional[str] = None) -> int:
    bad = 0
    for p in paths:
        data = load_yaml(p)
        errs = validate_choreography(data, os.path.basename(p), p)
        if commercial_only:
            if not motions_dir:
                errs.append("%s: --commercial-only needs --motions-dir to resolve clip licences"
                            % os.path.basename(p))
            else:
                errs.extend(choreography_commercial_errors(data, motions_dir, os.path.basename(p)))
        if errs:
            bad += 1
            for e in errs:
                print("ERROR " + e, file=sys.stderr)
        else:
            print("ok    %s" % p)
    return 1 if bad else 0


def bundle_all(samples: str, commercial_only: bool = False) -> int:
    rc = 0
    for path in sorted(glob.glob(os.path.join(samples, "characters", "*", "character.yaml"))):
        compile_character(path)
    for path in sorted(glob.glob(os.path.join(samples, "weapons", "*", "weapon.yaml"))):
        compile_weapon(path)
    for path in sorted(glob.glob(os.path.join(samples, "motions", "*", "motion.yaml")) +
                       glob.glob(os.path.join(samples, "motions_cc0", "*", "motion.yaml"))):
        print(compile_motion(path, commercial_only=commercial_only))
    chor = sorted(glob.glob(os.path.join(samples, "choreography", "*.yaml")))
    rc |= validate_files(chor, commercial_only=commercial_only,
                         motions_dir=samples if commercial_only else None)
    return rc


def _vec3(text: Optional[str], where: str) -> Optional[List[float]]:
    if text is None:
        return None
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 3:
        raise ManifestError("%s: expected x,y,z" % where)
    try:
        return [float(p) for p in parts]
    except ValueError:
        raise ManifestError("%s: not three numbers" % where)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="lumina-compile", description=GENERATOR)
    sub = ap.add_subparsers(dest="cmd", required=True)
    from .export_profile import ALBEDO_CAPS, export_profile
    export = sub.add_parser("export-profile", help="copy compiled bundles with platform albedo limits")
    export.add_argument("source")
    export.add_argument("--target", choices=sorted(ALBEDO_CAPS), required=True)
    export.add_argument("--out", required=True)
    export.add_argument("--albedo-cap", type=int)
    hp = sub.add_parser("pack-hero", help="a finished hero, with weapon, moves, skills and effects -> one file the game opens while it runs")
    hp.add_argument("recipe", help="hero.pack.yaml, or a hero packed already with --target full; see hero_pack.py")
    hp.add_argument("--out", required=True, help="the .zip to write")
    hp.add_argument("--project", help="the project the skills' res:// paths belong to (default: this one)")
    hp.add_argument("--target", choices=["full", "desktop", "mobile", "high", "medium", "low", "levels"], default="desktop",
                    help="full, desktop, mobile: the hero as made, its painted pictures as made, 2048 or 1024. high, medium, low: the detail levels of levels.py; levels writes all three")
    im = sub.add_parser("import-model", help="somebody's finished 3D person, .glb or .gltf, with bones or without -> a hero every other command can use")
    im.add_argument("model")
    im.add_argument("--out", required=True, help="a folder for the hero: body.vrm, character.yaml, bones.yaml, motions/, bundle/")
    im.add_argument("--id")
    im.add_argument("--height", type=float, help="metres; without it a model between 0.8 and 2.2 units keeps its size, and centimetres are noticed")
    im.add_argument("--drop", default="", help="pieces to leave out, a pattern: 'Shield|2H_'. report.json lists them all")
    im.add_argument("--license", default="", help="whose it is and what you may do with it")
    im.add_argument("--bones", help="which bone is which; default: bones.yaml in the folder, written by the first run")
    im.add_argument("--style", default="light_quick", help="the style of its idle, hits, fall and death")
    im.add_argument("--no-compile", action="store_true", help="stop at body.vrm and character.yaml")
    im.add_argument("--config", help="generators file, for a model without bones")
    c = sub.add_parser("character")
    c.add_argument("manifest")
    c.add_argument("--out")
    ck = sub.add_parser("check-likeness", help="a compiled character beside its art: warnings with numbers, and pictures from every side without a display")
    ck.add_argument("--character", required=True, help="compiled bundle, with its attachments")
    ck.add_argument("--front", required=True, help="full figure from the front")
    ck.add_argument("--back")
    ck.add_argument("--side")
    ck.add_argument("--face", help="a clear picture of the face, for the sheet")
    ck.add_argument("--out", required=True)
    ck.add_argument("--config", help="generators file (or LUMINA_GENERATORS): its `face` section reads the art's pose")
    ar = sub.add_parser("draw-art", help="words -> front, back, side and face pictures of an original character, for whoever has no artwork (local image model)")
    ar.add_argument("recipe", help="see reference_art.py")
    ar.add_argument("--out", required=True)
    ar.add_argument("--config", help="generators file (or LUMINA_GENERATORS)")
    ar.add_argument("--seeds", type=int, default=6, help="pictures to choose from")
    ar.add_argument("--front", type=int, help="the front view chosen: draw back, side and face from it")
    cr = sub.add_parser("draw-creature", help="drawings of an animal or monster -> a painted body with bones for `creature` (local 3D, rigging and image models)")
    cr.add_argument("recipe", help="see drawn_creature.py")
    cr.add_argument("--out", required=True)
    cr.add_argument("--config", help="generators file (or LUMINA_GENERATORS), with `mesh:` and `rig:` sections")
    an = sub.add_parser("animate-creature", help="acts (stand, walk, roar, pounce, claw, bite, stagger) -> movement for a four-legged body: real steps, thrown leaps, a tail with weight")
    an.add_argument("recipe", nargs="+", help="see motion_gen/beast.py")
    an.add_argument("--character", required=True, help="compiled creature bundle")
    an.add_argument("--out", help="default: <bundle>/moves")
    dp = sub.add_parser("draw-portrait", help="character art -> the level front portrait `face_portrait` needs (local image model)")
    dp.add_argument("--reference", required=True, help="character sheet or any clear picture of the face")
    dp.add_argument("--out", required=True)
    dp.add_argument("--comfy", help="ComfyUI address, e.g. http://127.0.0.1:8188; left out, the generators file's")
    dp.add_argument("--config", help="generators file (or LUMINA_GENERATORS): its `comfy` and `face` sections")
    dp.add_argument("--details", help="art to take the irises and skin marks from: the largest clear face there is (default: --reference)")
    dp.add_argument("--no-keep", action="store_true", help="leave the drawing as the model made it")
    dp.add_argument("--lora", help="character LoRA by its ComfyUI name")
    dp.add_argument("--trigger", default="", help="the LoRA's trigger words")
    dp.add_argument("--strength", type=float, default=0.8)
    dp.add_argument("--seeds", type=int, default=4)
    dp.add_argument("--hair-back", action="store_true", help="draw the hair pinned back: for `face_portrait` when a fringe or side hair covers the face")
    dp.add_argument("--even-light", action="store_true", help="a second pass that takes the painted shadow off the face; it would stay there whichever way the light falls in the game")
    dp.add_argument("--as-drawn", action="store_true", help="for level front art: keep its own face to the pixel and change only the light; --words then says what else to change")
    dp.add_argument("--creases", action="store_true", help="with --even-light: the furrows and hollows drawn as lines stay; for a hard or old face")
    dp.add_argument("--words", default="", help="what the face must keep, in words: 'a short full ginger beard and moustache', 'a scar over the left brow'")
    db = sub.add_parser("draw-body", help="a character's artwork -> its build: drawn in a plain suit, measured, and the base body fitted to it (local image and pose models)")
    db.add_argument("recipe", help="character YAML with the base body, its clothes and hair hidden, and proportions: {height_m: ...}")
    db.add_argument("--art", required=True, help="full figure, front view")
    db.add_argument("--out", required=True, help="work folder; run again with the same folder to resume. Delete a drawing to redraw it")
    db.add_argument("--config", help="generators file (or LUMINA_GENERATORS), with a `motion:` section")
    db.add_argument("--lora")
    db.add_argument("--trigger", default="")
    db.add_argument("--strength", type=float, default=0.8)
    db.add_argument("--rounds", type=int, default=6)
    do = sub.add_parser("draw-outfit", help="a character's artwork -> its whole outfit, piece by piece, fitted to its own body (local image and 3D models)")
    do.add_argument("recipe", help="outfit.yaml: the pieces from the skin outwards")
    do.add_argument("--out", required=True)
    do.add_argument("--config", help="generators file (or LUMINA_GENERATORS)")
    do.add_argument("--lora")
    do.add_argument("--trigger", default="")
    do.add_argument("--strength", type=float, default=0.7)
    do.add_argument("--seeds", type=int, default=2, help="sculpts per piece; the cleanest is used")
    do.add_argument("--shapes-only", action="store_true", help="stop before painting, to check the fit first")
    dsu = sub.add_parser("draw-suit", help="front, side and back art of a figure in armour -> the whole suit sculpted at once, cut into plates, each stiff on its own bone (local image, 3D and pose models)")
    dsu.add_argument("recipe", help="suit.yaml: the art, the body that wears it, and the plates in words; see docs/DRAWN_CHARACTERS.md")
    dsu.add_argument("--out", required=True, help="work folder; run again to resume, delete a picture to have it drawn again")
    dsu.add_argument("--config", help="generators file (or LUMINA_GENERATORS)")
    dhd = sub.add_parser("draw-head", help="art of a face -> the depth of the head and neck, for `face_portrait: {head: ...}` (local image and 3D models)")
    dhd.add_argument("--art", required=True, help="the face from the front, with as much of the neck as there is")
    dhd.add_argument("--out", required=True, help="work folder; run again to resume. Delete bust.png to have it drawn again")
    dhd.add_argument("--words", default="", help="what hides the neck, or what the neck is like: 'the armour, a very thick muscular neck'")
    dhd.add_argument("--drawing", default="", help="a finished picture of the bust to sculpt from, instead of drawing one")
    dhd.add_argument("--pick", type=int, default=0, choices=(0, 1, 2, 3), help="the sculpt to keep; left out, the one whose features stand closest to the drawn ones")
    dhd.add_argument("--config", help="generators file (or LUMINA_GENERATORS), with a `mesh:` section")
    dnk = sub.add_parser("draw-neck", help="a bust with a bare neck -> its tendons, hollows and shadows drawn from the front and the side, for `face_portrait: {neck: ...}` (local image model)")
    dnk.add_argument("--bust", required=True, help="the head and bare neck from the front: `bust.png` of draw-head")
    dnk.add_argument("--style", required=True, help="the art of the face, whose way of drawing is followed")
    dnk.add_argument("--side", default="", help="the same bust in profile, looking to the left; left out, it is drawn")
    dnk.add_argument("--words", default="", help="what kind of neck: 'very thick'")
    dnk.add_argument("--seed", type=int, default=2)
    dnk.add_argument("--out", required=True, help="work folder; finished pictures are kept, delete one to have it drawn again")
    dnk.add_argument("--config", help="generators file (or LUMINA_GENERATORS)")
    da = sub.add_parser("draw-attack", help="a short recipe of poses, moves and beats -> a hero's own attack: drawn, moved, placed, timed and playable (local image and motion models)")
    da.add_argument("recipe", help="attack.yaml; start from project/samples/skills/three_cuts.attack.yaml")
    da.add_argument("--out", required=True, help="work folder; run again with the same folder to resume. Delete a pose picture to redraw it")
    da.add_argument("--config", help="generators file (or LUMINA_GENERATORS), with a `motion:` section")
    da.add_argument("--lora")
    da.add_argument("--trigger", default="")
    da.add_argument("--strength", type=float, default=0.8)
    da.add_argument("--seeds", type=int, default=2, help="drawings per pose; the first is used, the rest wait beside it")
    da.add_argument("--takes", type=int, default=4, help="movements per move; the cleanest is used")
    da.add_argument("--poses-only", action="store_true", help="stop once the poses are drawn: to look at them, and to free the graphics card for the movement")
    ra = sub.add_parser("restage-attack", help="an attack draw-attack has made + another look -> the same movements as a second hero's own; nothing is drawn")
    ra.add_argument("recipe", help="the attack.yaml it was made from, or an edited copy with the same moves")
    ra.add_argument("--work", required=True, help="the work folder draw-attack left")
    ra.add_argument("--look", help="a look file to use instead of the recipe's")
    ra.add_argument("--out", required=True, help="the skill.yaml to write")
    su = sub.add_parser("stage-ultimate", help="a recipe of scenes and clips -> a directed, playable ultimate, one file per ending")
    su.add_argument("recipe", help="ultimate.yaml; start from project/samples/skills/two_endings.ultimate.yaml")
    su.add_argument("--motions", required=True, help="folder with the clips draw-attack made, for the hero and the target")
    su.add_argument("--out", required=True)
    ov = sub.add_parser("vary-outfit", help="a finished outfit + new colours, edging and shoulder plates -> the same cut for a hero's second version")
    ov.add_argument("recipe", help="the fields are listed at the top of outfit_variant.py")
    ov.add_argument("--out", required=True, help="the new outfit.glb")
    cc = sub.add_parser("check-clothes", help="what res://tests/clothes_check.gd wrote -> how much of an inner garment comes through the one over it, pose by pose")
    cc.add_argument("folder")
    cc.add_argument("--outer", default="coat")
    cc.add_argument("--inner", default="suit")
    cc.add_argument("--every", type=int, default=1, help="look at every n-th pose only")
    pl = sub.add_parser("check-plan", help="a skill told beat by beat, before anything is made -> what a body could not do, and what it would look cheap without")
    pl.add_argument("plan", help="start from project/samples/skills/leap_and_slam.plan.yaml")
    pl.add_argument("--play", help="the finished play: is it poorer in camera and effects than the one it replaces?")
    pl.add_argument("--before", help="the play it replaces")
    ds = sub.add_parser("draw-skin", help="shadow shapes and muscle lines for bare arms, drawn on the hero's own body -> skin_shade.png for the recipe field `skin_shade`")
    ds.add_argument("character", help="compiled bundle without clothes")
    ds.add_argument("--front", required=True, help="the hero's own full-body art")
    ds.add_argument("--words", required=True, help="whose arms: 'Lean, strong arms of a young swordsman with warm brown skin'")
    ds.add_argument("--out", required=True)
    ds.add_argument("--config")
    ds.add_argument("--lora")
    ds.add_argument("--trigger", default="")
    ds.add_argument("--strength", type=float, default=0.7)
    ds.add_argument("--arm", type=float, default=65.0, help="how far the arms hang down, in degrees")
    cf = sub.add_parser("check-footwork", help="what `attack.gd --steps` wrote -> feet that jump or skate, weight that never moves, wrists bent too far")
    cf.add_argument("file")
    dh = sub.add_parser("draw-hair", help="a character's drawing -> hair fitted to its own head (local image and 3D models)")
    dh.add_argument("--character", required=True, help="compiled bundle with its hair hidden")
    dh.add_argument("--shaved", action="store_true", help="a shaved head: stubble as a thin even cap that ends at the drawn hairline")
    dh.add_argument("--cropped", action="store_true", help="hair cut close to the head: grown from the skull instead of sculpted, as deep as it is drawn; no sculptor needed")
    dh.add_argument("--spikes", type=float, help="1 keeps every drawn point a lock of its own, 1.5 draws the tips out, 0 lays the hair close; left out, the outline decides")
    dh.add_argument("--portrait", required=True, help="art that shows the hair")
    dh.add_argument("--hair", required=True, help="the hair in words: length, colour, cut, parting")
    dh.add_argument("--length", choices=["short", "long"], required=True, help="long = hangs below the jaw")
    dh.add_argument("--out", required=True, help="work folder; run again with the same folder to resume")
    dh.add_argument("--config", help="generators YAML (default: $LUMINA_GENERATORS)")
    dh.add_argument("--lora")
    dh.add_argument("--trigger", default="")
    dh.add_argument("--strength", type=float, default=0.8)
    dh.add_argument("--seeds", type=int, default=2, help="attempts per drawing and per sculpt")
    dh.add_argument("--triangles", type=int, default=14000)
    w = sub.add_parser("weapon")
    w.add_argument("manifest")
    w.add_argument("--out")
    att = sub.add_parser("attachment", help="rigid or spring-bone gear piece -> Lumina attachment bundle")
    att.add_argument("--source", required=True, help="gear .glb/.gltf")
    att.add_argument("--id", help="attachment id (default: source file stem)")
    att.add_argument("--slot", default="chest", help="canonical equipment slot")
    att.add_argument("--bone", help="canonical humanoid bone (default: the slot's canonical bone)")
    att.add_argument("--offset-pos", help="x,y,z placement offset in bone-local metres")
    att.add_argument("--offset-rot-deg", help="rx,ry,rz placement rotation in degrees")
    att.add_argument("--scale", type=float, default=1.0)
    att.add_argument("--profile", action="append", default=[],
                     help="material name -> Lumina profile override (repeatable, e.g. --profile shield=metal)")
    att.add_argument("--spring-chains", help="JSON file: list of {joints: [...]} spring chains (capes/tabards)")
    att.add_argument("--display-name")
    att.add_argument("--out")
    mo = sub.add_parser("motion")
    mo.add_argument("manifest")
    mo.add_argument("--out")
    mo.add_argument("--commercial-only", action="store_true",
                    help="reject clips whose licence is non-commercial (CC-BY-NC) or unknown")
    v = sub.add_parser("validate-choreography")
    v.add_argument("files", nargs="+")
    v.add_argument("--commercial-only", action="store_true",
                   help="also require every referenced clip's motion licence to be commercial-safe")
    v.add_argument("--motions-dir", help="samples dir containing motions/ and motions_cc0/ manifests")
    b = sub.add_parser("bundle-all")
    b.add_argument("samples")
    b.add_argument("--commercial-only", action="store_true")
    h = sub.add_parser("hash")
    h.add_argument("dir")
    f = sub.add_parser("forge", help="2D character drawing -> rigged, compiled Lumina character bundle")
    f.add_argument("--input", required=True, help="character illustration (PNG/JPG)")
    f.add_argument("--id", required=True, help="character id (letters, digits, underscores)")
    f.add_argument("--out", required=True, help="output folder for every stage and the compiled bundle")
    f.add_argument("--config", help="forge config YAML: model endpoints and stage settings")
    f.add_argument("--skip-normalize", action="store_true", help="the input already is a clean front A-pose sheet")
    f.add_argument("--from-stage", choices=["normalize", "mesh", "rig", "compile"], help="re-run from this stage on")
    f.add_argument("--pick-seed", type=int, help="use this A-pose candidate instead of the best-scoring one")
    f.add_argument("--display-name")
    f.add_argument("--license", default="unspecified: follows the rights of the input artwork")
    f.add_argument("--face-input", help="Forge v2: a ready 1024px front face portrait (adopted as-is; "
                                       "otherwise one is synthesized from the sheet)")
    f.add_argument("--lora", help="character LoRA for the portrait / turnaround generation (local file or "
                                  "a name on the ComfyUI host)")
    f.add_argument("--lora-strength", type=float, default=0.9, help="LoRA weight (default 0.9)")
    f.add_argument("--lora-trigger", help="trigger word the character LoRA expects")
    f.add_argument("--strict-inputs", action="store_true",
                   help="fail instead of warn when an input misses the forge input contract")
    xh = sub.add_parser("extract-hair", help="artist hair (meshes, textures, spring chains) of a VRM -> reusable hair bundle")
    xh.add_argument("--vrm", required=True, help="donor VRM (0.x or 1.0) or glTF with a humanoid head")
    xh.add_argument("--id", required=True, help="hair id (letters, digits, underscores)")
    xh.add_argument("--out", required=True, help="bundle dir: hair.glb, hair_meta.json, chains.json, thumb.png")
    xh.add_argument("--match", default=r"(?i)hair", help="regex picking the hair meshes (node, mesh or all-material names)")
    xh.add_argument("--face-match", default=r"(?i)face", help="regex picking the face mesh the head frame is measured on")
    xh.add_argument("--tag", action="append", default=[], help="catalog tag (repeatable)")
    rb = sub.add_parser("register-base", help="catalog a clean base body VRM for match-parts (meta, thumbnail, base.yaml)")
    rb.add_argument("--vrm", required=True)
    rb.add_argument("--id", required=True)
    rb.add_argument("--sex", required=True, choices=["male", "female"])
    rb.add_argument("--out", required=True, help="library/bases/<id>")
    rb.add_argument("--tag", action="append", default=[])
    rb.add_argument("--license")
    mp = sub.add_parser("match-parts", help="2D drawing + part library -> drafted character.yaml (VLM or offline)")
    mp.add_argument("--reference", required=True, help="2D character drawing (a front view or turnaround sheet)")
    mp.add_argument("--face-reference", help="face portrait for colour sampling")
    mp.add_argument("--library", required=True, help="asset library dir (bases/, hair/, outfits/, attachments/, weapons/)")
    mp.add_argument("--id", required=True)
    mp.add_argument("--out", required=True, help="hero dir: character.yaml, match_report.json, catalog_sheet.png")
    mp.add_argument("--tag", action="append", default=[], help="explicit hints: male/female, long, weapon:<archetype>, ids")
    mp.add_argument("--vlm-url", help="OpenAI-compatible endpoint, e.g. http://host:8080/v1")
    mp.add_argument("--vlm-model", default="", help="model name on that endpoint")
    mp.add_argument("--vlm-timeout", type=float, default=240.0)
    mp.add_argument("--offline", action="store_true", help="never call a VLM (deterministic heuristics + tags)")
    mp.add_argument("--display-name")
    p = sub.add_parser("paint-skin",
                       help="2D reference drawing -> recoloured UV skin (palette + textures) for a compiled VRM bundle")
    p.add_argument("--bundle", required=True, help="compiled character bundle dir (lumina_rig.json + textures/)")
    p.add_argument("--reference", required=True, help="2D anime character reference drawing (PNG/JPG)")
    p.add_argument("--skin-id", required=True, help="skin id (letters, digits, underscores)")
    p.add_argument("--face-reference", help="face portrait for precise skin & iris sampling")
    p.add_argument("--out", help="also mirror the skin artefacts (textures/skins/<id>, skins/<id>.yaml, lumina_rig.json) here")
    p.add_argument("--face-decal", help="v2: PNG composited onto the face atlas (scars, freckles, marks), UV space")
    p.add_argument("--face-decal-rect", default="0,0,1,1", help="u,v,w,h of the face decal in UV fractions")
    p.add_argument("--decals", help="v2: YAML with a decals: list {material: regex, image, rect?, opacity?}")
    p.add_argument("--no-hair-gradient", action="store_true", help="v1 hair repaint (no root-to-tip ramp)")
    p.add_argument("--uv-paint-endpoint", help="v2 hook: external UV-space painter (http(s):// or file://dir), "
                                               "see lumina_compiler/uv_paint.py for the JSON contract")
    p.add_argument("--uv-paint-materials", default=r"(?i)cloth|armor|metal", help="regex of materials sent to the painter")
    p.add_argument("--uv-paint-prompt", default="", help="prompt passed to the painter")
    p.add_argument("--lora", help="LoRA name passed to the painter")
    p.add_argument("--lora-strength", type=float, default=0.8)
    p.add_argument("--uv-paint-strength", type=float, default=0.35, help="how far the painter may move (0..1)")
    from .motion_gen import generate as motion_generate
    motion_generate.add_parser(sub)
    cr = sub.add_parser("creature", help="any skinned glTF body (monster, animal) -> bundle with a generic rig and body plan")
    cr.add_argument("source")
    cr.add_argument("--out", required=True)
    cr.add_argument("--id")
    cr.add_argument("--hip-height", type=float, help="override reference height in metres (raw GLB default 0.6)")
    cr.add_argument("--hints", help="YAML naming body-plan roles the inference should not guess")
    body = sub.add_parser("measure-body", help="Measure a VRM or compare a character recipe against its base")
    body.add_argument("source", help="VRM or character YAML")
    body.add_argument("--sheet", help="Save a front silhouette and skin widths as PNG")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "pack-hero":
            from .hero_pack import pack, pack_levels
            done = pack_levels(args.recipe, args.out, args.project) if args.target == "levels" else pack(args.recipe, args.out, args.project, args.target)
            print(json.dumps(done, indent=1))
            return 0
        if args.cmd == "export-profile":
            print(json.dumps(export_profile(args.source, args.out, args.target, args.albedo_cap)))
            return 0
        if args.cmd == "measure-body":
            from .anatomy import measure_body
            from .gltf_io import Gltf
            from .part_swap import compose_source
            from .schemas import load_character_manifest
            recipe = load_character_manifest(args.source) if args.source.lower().endswith((".yaml", ".yml")) else None
            base = Gltf.load(recipe["_source_path"] if recipe else args.source)
            result = {"version": 1, "base": measure_body(base, recipe["material_profiles"] if recipe else ())}
            if recipe:
                assembled, _ = compose_source(base, recipe, log=lambda msg: None)
                result["assembled"] = measure_body(assembled, recipe["material_profiles"])
            if args.sheet:
                from .anatomy import comparison_sheet
                views = [("Base", base, result["base"])]
                if recipe:
                    views.append(("Assembled", assembled, result["assembled"]))
                comparison_sheet(args.sheet, views)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        if args.cmd == "generate-moves":
            motion_generate.run(args)
            return 0
        if args.cmd == "creature":
            from .creature_compiler import compile_creature
            compile_creature(args.source, args.out, args.id, args.hip_height, args.hints)
            return 0
        if args.cmd == "import-model":
            from .model_import import import_model
            print(json.dumps(import_model(args.model, args.out, args.id, args.height, args.drop, args.license, args.bones, args.style, not args.no_compile, args.config), indent=1, sort_keys=True, ensure_ascii=False))
            return 0
        if args.cmd == "character":
            stats = compile_character(args.manifest, args.out)
            print(json.dumps({k: v for k, v in stats.items() if k != "materials"}, indent=1, sort_keys=True))
            return 0
        if args.cmd == "draw-outfit":
            from .drawn_hair import load_config
            from .outfit import draw_outfit
            lora = {"name": args.lora, "trigger": args.trigger, "strength": args.strength} if args.lora else None
            print(json.dumps(draw_outfit(args.recipe, args.out, load_config(args.config), lora, args.seeds, args.shapes_only), indent=1, sort_keys=True))
            return 0
        if args.cmd == "draw-attack":
            from .attack import draw_attack
            from .drawn_hair import load_config
            lora = {"name": args.lora, "trigger": args.trigger, "strength": args.strength} if args.lora else None
            print(json.dumps(draw_attack(args.recipe, args.out, load_config(args.config), lora, args.seeds, args.takes, poses_only=args.poses_only), indent=1))
            return 0
        if args.cmd == "restage-attack":
            from .attack import restage
            print(json.dumps(restage(args.recipe, args.work, args.out, args.look), indent=1))
            return 0
        if args.cmd == "stage-ultimate":
            from .ultimate import make
            print(json.dumps(make(args.recipe, args.motions, args.out), indent=1, sort_keys=True))
            return 0
        if args.cmd == "vary-outfit":
            from .outfit_variant import make
            print(json.dumps(make(args.recipe, args.out), indent=1))
            return 0
        if args.cmd == "draw-creature":
            from .drawn_creature import draw_creature
            from .drawn_hair import load_config
            print(json.dumps(draw_creature(args.recipe, args.out, load_config(args.config)), indent=1, sort_keys=True))
            return 0
        if args.cmd == "draw-suit":
            from .drawn_hair import load_config
            from .sculpted_suit import draw_suit
            print(json.dumps(draw_suit(args.recipe, args.out, load_config(args.config)), indent=1, sort_keys=True))
            return 0
        if args.cmd == "draw-head":
            from .drawn_hair import load_config
            from .drawn_head import draw as draw_head
            print(json.dumps(draw_head(args.art, args.out, load_config(args.config), args.words, args.drawing, args.pick), indent=1))
            return 0
        if args.cmd == "draw-neck":
            from .drawn_hair import load_config
            from .neck_paint import draw as draw_neck
            print(json.dumps(draw_neck(args.bust, args.style, args.out, load_config(args.config), args.side, args.words, args.seed), indent=1))
            return 0
        if args.cmd == "animate-creature":
            from .motion_gen.beast import animate
            animate(args.character, args.recipe, args.out)
            return 0
        if args.cmd == "draw-art":
            from .drawn_hair import load_config
            from .reference_art import draw as draw_art
            print(json.dumps(draw_art(args.recipe, args.out, load_config(args.config), args.seeds, args.front), indent=1))
            return 0
        if args.cmd == "check-clothes":
            from .outfit_check import moving
            rows = moving(args.folder, args.outer, args.inner, every=args.every)
            for r in rows:
                print("tick %4d  %6.1f cm2  %5.1f mm" % (r["tick"], r["cm2"], r["deepest_mm"]))
            worst = max(rows, key=lambda r: r["cm2"])
            print("worst: %.1f cm2 at tick %d" % (worst["cm2"], worst["tick"]))
            return 0
        if args.cmd == "check-plan":
            import yaml
            from . import choreography_plan as cp
            m = cp.load(args.plan)
            faults = cp.check(m)
            if args.play and args.before:
                faults += cp.poorer(*(yaml.safe_load(open(f, encoding="utf-8")) for f in (args.play, args.before)))
            if not faults:
                print(cp.told(m))
            for f in faults:
                print("warning: " + f)
            print("%d warning(s)" % len(faults))
            return 1 if faults else 0
        if args.cmd == "draw-skin":
            from .bare_skin import draw_skin
            from .drawn_hair import load_config
            lora = {"name": args.lora, "trigger": args.trigger, "strength": args.strength} if args.lora else None
            print(json.dumps(draw_skin(args.character, args.front, args.words, args.out, load_config(args.config), lora, args.arm), indent=1))
            return 0
        if args.cmd == "check-footwork":
            from .footwork import check
            rep = check(json.load(open(args.file, encoding="utf-8")))
            print(json.dumps(rep["numbers"], indent=1))
            for w in rep["warnings"]:
                print("warning: " + w)
            print("%d warning(s)" % len(rep["warnings"]))
            return 1 if rep["warnings"] else 0
        if args.cmd == "draw-hair":
            from .drawn_hair import draw_hair, load_config
            lora = {"name": args.lora, "trigger": args.trigger, "strength": args.strength} if args.lora else None
            rep = draw_hair(args.character, args.portrait, args.hair, args.length, args.out, load_config(args.config), lora,
                            args.seeds, args.triangles, args.spikes, cropped=args.cropped, shaved=args.shaved)
            print(json.dumps(rep, indent=1, sort_keys=True))
            return 0
        if args.cmd == "draw-body":
            from .drawn_hair import load_config
            from .hero_body import draw_body
            lora = {"name": args.lora, "trigger": args.trigger, "strength": args.strength} if args.lora else None
            print(json.dumps(draw_body(args.recipe, args.art, args.out, load_config(args.config), lora, args.rounds), indent=1, sort_keys=True))
            return 0
        if args.cmd == "check-likeness":
            from .drawn_hair import load_config
            from .likeness import character
            if args.config:
                load_config(args.config)
            rep = character(args.character, {k: v for k, v in (("front", args.front), ("back", args.back), ("side", args.side), ("face", args.face)) if v}, args.out)
            print(json.dumps({k: rep[k] for k in ("rows", "pictures", "changed")}, indent=1))
            return 0
        if args.cmd == "draw-portrait":
            from .portrait import as_drawn, draw
            from .drawn_hair import load_config
            if args.config or not args.comfy:
                args.comfy = args.comfy or load_config(args.config).get("comfy", "")
            rep = as_drawn(args.reference, args.out, args.comfy, args.seeds, args.words) if args.as_drawn else draw(args.reference, args.out, args.comfy, args.lora, args.trigger, args.strength, args.seeds, args.hair_back, details=args.details, keep=not args.no_keep, words=args.words, even_light=args.even_light, creases=args.creases)
            print(json.dumps({k: rep[k] for k in ("picked", "candidates", "kept", "needs_review")}, indent=1, sort_keys=True))
            return 0
        if args.cmd == "register-base":
            from .match_parts import register_base
            register_base(args.vrm, args.id, args.out, args.sex, args.tag, args.license)
            return 0
        if args.cmd == "match-parts":
            from .match_parts import match_parts
            rep = match_parts(args.reference, args.library, args.id, args.out, tags=args.tag,
                              face_reference=args.face_reference, vlm_url=args.vlm_url, vlm_model=args.vlm_model,
                              vlm_timeout=args.vlm_timeout, offline=args.offline, display_name=args.display_name)
            print(json.dumps({"mode": rep["mode"], "origin": rep["origin"],
                              "choice": {k: rep["choice"].get(k) for k in ("base_body", "hair_id", "proportions",
                                                                           "attachments", "weapon_archetype")}},
                             indent=1, sort_keys=True))
            return 0
        if args.cmd == "extract-hair":
            from .part_swap import extract_hair
            meta = extract_hair(args.vrm, args.id, args.out, match=args.match, face_match=args.face_match, tags=args.tag)
            print(json.dumps({k: meta[k] for k in ("id", "length", "joints", "materials", "frame")}, indent=1, sort_keys=True))
            return 0
        if args.cmd == "weapon":
            compile_weapon(args.manifest, args.out)
            return 0
        if args.cmd == "motion":
            r = compile_motion(args.manifest, args.out, commercial_only=args.commercial_only)
            print("motion %s: %d frames -> %s" % (r["id"], r["frames"], r["out"]))
            return 0
        if args.cmd == "validate-choreography":
            return validate_files(args.files, commercial_only=args.commercial_only,
                                  motions_dir=args.motions_dir)
        if args.cmd == "bundle-all":
            return bundle_all(args.samples, commercial_only=args.commercial_only)
        if args.cmd == "forge":
            from .forge.config import load_config
            from .forge.pipeline import run
            rep = run(args.input, args.id, args.out, load_config(args.config), skip_normalize=args.skip_normalize,
                      from_stage=args.from_stage, pick_seed=args.pick_seed, display_name=args.display_name,
                      license_text=args.license, face_input=args.face_input, lora=args.lora,
                      lora_strength=args.lora_strength, lora_trigger=args.lora_trigger,
                      strict_inputs=args.strict_inputs)
            print(json.dumps({"id": rep["id"], "bundle": os.path.join(args.out, "compiled", args.id),
                              "rig": {k: rep.get("rig", {}).get(k) for k in ("weights", "tpose_deformation", "materials")}},
                             indent=1, sort_keys=True, default=str))
            return 0
        if args.cmd == "attachment":
            from .attachment_compiler import compile_attachment
            prof_over: Dict[str, str] = {}
            for spec in args.profile:
                name, sep, prof = spec.partition("=")
                if not sep or not name or not prof:
                    raise ManifestError("--profile expects material_name=profile, got '%s'" % spec)
                prof_over[name] = prof
            chains = None
            if args.spring_chains:
                with open(args.spring_chains) as fh:
                    chains = json.load(fh)
            stats = compile_attachment(args.source, attachment_id=args.id, slot=args.slot, bone=args.bone,
                                        offset_pos=_vec3(args.offset_pos, "offset-pos") or (0.0, 0.0, 0.0),
                                        offset_rot_deg=_vec3(args.offset_rot_deg, "offset-rot-deg") or (0.0, 0.0, 0.0),
                                        scale=args.scale, profile_overrides=prof_over, spring_chains=chains,
                                        display_name=args.display_name, out_dir=args.out)
            print(json.dumps(stats, indent=1, sort_keys=True, default=str))
            return 0
        if args.cmd == "paint-skin":
            from .skin_transfer import paint_skin
            res = paint_skin(args.bundle, args.reference, args.skin_id, face_reference=args.face_reference,
                             out_dir=args.out, face_decal=args.face_decal,
                             face_decal_rect=[float(x) for x in args.face_decal_rect.split(",")],
                             decals=args.decals, hair_gradient=not args.no_hair_gradient,
                             uv_paint_endpoint=args.uv_paint_endpoint, uv_paint_materials=args.uv_paint_materials,
                             uv_paint_prompt=args.uv_paint_prompt, lora=args.lora, lora_strength=args.lora_strength,
                             uv_paint_strength=args.uv_paint_strength)
            print(json.dumps({"skin_id": res["skin_id"], "materials": [m["material"] for m in res["materials"]],
                              "palette": res["palette"], "post_passes": res["post_passes"]}, indent=1, sort_keys=True))
            return 0
        if args.cmd == "hash":
            for k, val in hash_tree(args.dir).items():
                print("%s  %s" % (val, k))
            return 0
    except (ManifestError, ComfyError, MeshGenError, ValueError, OSError) as exc:
        print("lumina-compile: error: %s" % exc, file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
