# SPDX-License-Identifier: MPL-2.0
"""Stage an isolated Redot Android debug project. No device operations."""

import argparse
import shutil
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "project"


def pack_file(archive, path, key, cap):
    """Limit albedo resolution in a review archive without altering the source bundle."""
    if cap and path.name.endswith("_albedo.png"):
        with Image.open(path) as source:
            if max(source.size) > cap:
                im = source.convert("RGBA")
                im.thumbnail((cap, cap), Image.Resampling.LANCZOS)
                data = BytesIO()
                im.save(data, "PNG")
                archive.writestr(key, data.getvalue())
                return
    archive.write(path, key)


def stage(folder, bundles, battle=False, cap=None, head=None, combo=False, pacing=False, realtime=False, soak_trials=0, reload_roster=False, mixed_intercept=False, compare_impacts=False, panel_probe=False, quality_trials=False, ambient_room=False, presentation=False):
    if presentation and (ambient_room or len(bundles) != 2 or battle or mixed_intercept or compare_impacts or panel_probe or quality_trials):
        raise ValueError("--presentation requires two humanoids without other modes")
    if ambient_room and (len(bundles) != 2 or battle or mixed_intercept or compare_impacts or panel_probe or quality_trials):
        raise ValueError("--ambient-room requires exactly two humanoids and no battle mode")
    if quality_trials:
        if reload_roster:
            raise ValueError("--quality-trials manages its own wave changes")
        panel_probe = True
    if panel_probe:
        compare_impacts = True
    if compare_impacts:
        mixed_intercept = realtime = True
    if mixed_intercept:
        battle = combo = True
    if reload_roster and not realtime:
        raise ValueError("--reload-roster requires --realtime")
    if soak_trials < 0 or (soak_trials and not realtime):
        raise ValueError("soak_trials requires realtime and a nonnegative count")
    if realtime and not battle:
        raise ValueError("--realtime requires --battle")
    if pacing and not battle:
        raise ValueError("--pacing requires --battle")
    if combo and not battle:
        raise ValueError("--combo requires --battle")
    if head and not battle:
        raise ValueError("--head requires --battle")
    if battle and (len(bundles) != 8 or len({b.resolve() for b in bundles}) != 8):
        raise ValueError("Battle review requires eight distinct bundles")
    folder = folder.resolve()
    if ROOT / ".work" not in folder.parents:
        raise ValueError("Choose a new staging directory under .work")
    folder.mkdir(parents=True, exist_ok=False)
    shutil.copytree(PROJECT / "addons", folder / "addons")
    if panel_probe:
        shutil.copy2(PROJECT / "samples/status_ring.tscn", folder / "status_ring.tscn")
    (folder / "tests").mkdir()
    for name in ("face_mobile.gd", "face_review.gd"):
        shutil.copy(PROJECT / "tests" / name, folder / "tests")
    config = (
        (PROJECT / "project.godot")
        .read_text()
        .replace("res://director/director_app.tscn", "res://main.tscn")
    )
    config = config.replace('config/name="Lumina"', 'config/name="Lumina Face Review"')
    config = config.replace('"forward_plus"', '"mobile"')
    if pacing or realtime:
        config += "\n[lumina_review]\n"
        if pacing:
            config += "pacing=true\n"
        if realtime:
            config += f"quality_trials={str(quality_trials).lower()}\npanel_probe={str(panel_probe).lower()}\ncompare_impacts={str(compare_impacts).lower()}\nrealtime=true\nsoak_trials={soak_trials}\nreload_roster={str(reload_roster).lower()}\n"
    (folder / "project.godot").write_text(config)
    (folder / "main.tscn").write_text("""[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://tests/face_mobile.gd" id="1"]

[node name="Review" type="Node"]
script = ExtResource("1")
""")
    (folder / "export_presets.cfg").write_text("""[preset.0]

name="Android"
platform="Android"
runnable=true
export_filter="all_resources"
include_filter="review.bin,battle.yaml,samples/compiled/motions/*.json"
exclude_filter="addons/effekseer/bin/linux/*,addons/effekseer/bin/windows/*"
export_path="../review.apk"

[preset.0.options]

gradle_build/use_gradle_build=false
architectures/armeabi-v7a=false
architectures/arm64-v8a=true
architectures/x86=false
architectures/x86_64=false
package/unique_name="org.lumina.facereview"
package/name="Lumina Face Review"
screen/immersive_mode=true
""")
    if presentation:
        shutil.copy2(PROJECT / "tests/presentation_probe.gd", folder / "tests")
        shutil.copy2(PROJECT / "samples/ambient/presentation.json", folder)
        preset = folder / "export_presets.cfg"
        preset.write_text(preset.read_text().replace("review.bin,battle.yaml", "review.bin,presentation.json")
                          .replace("org.lumina.facereview", "org.lumina.presentationcheck"))
    if ambient_room:
        samples = folder / "samples/ambient"
        samples.mkdir(parents=True)
        for name in ("room.gd", "room.json"):
            shutil.copy2(PROJECT / "samples/ambient" / name, samples / name)
        preset = folder / "export_presets.cfg"
        preset.write_text(preset.read_text().replace("review.bin,battle.yaml", "review.bin,samples/ambient/room.json"))
    if battle:
        clips = Path("samples/compiled/motions")
        (folder / clips).mkdir(parents=True)
        for name in ("2h_greatsword_cleave", "idle_ready"):
            shutil.copy(PROJECT / clips / (name + ".lumina_motion.json"), folder / clips)
        scenario = "marker_combo_4v4.yaml" if combo else "aoe_ultimate_4v4.yaml"
        if mixed_intercept:
            scenario = "mixed_intercept_4v4.yaml"
        shutil.copy(PROJECT / "samples/choreography" / scenario, folder / "battle.yaml")
    opponent_clips = {}
    if mixed_intercept:
        import yaml

        tracks = yaml.safe_load((folder / "battle.yaml").read_text())["tracks"]
        for cue in tracks["moves"]:
            if cue["actor"].startswith("right_"):
                index = 4 + int(cue["actor"].split("_")[1])
                filename = f"{cue['move']}__{cue['style']}.lumina_motion.json"
                opponent_clips.setdefault(index, set()).add(filename)
    with ZipFile(folder / "review.bin", "w", ZIP_DEFLATED) as z:
        for i, bundle in enumerate(bundles):
            key = bundle.parent.name if bundle.name == "bundle" else bundle.name
            for name in sorted(opponent_clips.get(i, ())):
                pack_file(z, bundle / "moves" / name, f"{i:02}_{key}/moves/{name}", cap)
            if compare_impacts and i >= 4:
                for clip in sorted((bundle / "moves").glob("*__*.lumina_motion.json")):
                    if clip.name not in opponent_clips.get(i, ()) and ("idle__" in clip.name or "react_hit__" in clip.name):
                        pack_file(z, clip, f"{i:02}_{key}/moves/{clip.name}", cap)
            if combo and i == 1:
                weapon = PROJECT / "samples/compiled/weapons/anime_sword_1h"
                for path in [weapon/"weapon.glb",weapon/"weapon_bundle.json",
                             *sorted((weapon/"textures").glob("*.png"))]:
                    pack_file(z,path,f"{i:02}_{key}/weapon/{path.relative_to(weapon)}",cap)
                for move in ("blade_horizontal_slash","blade_thrust","blade_overhead_cleave"):
                    clip = bundle/"moves"/(move+"__light_quick.lumina_motion.json")
                    pack_file(z,clip,f"{i:02}_{key}/moves/{clip.name}",cap)
            if head and i == 1:
                for path in [head / "attachment.glb", head / "attachment_bundle.json",
                             *sorted((head / "textures").glob("*.png"))]:
                    pack_file(z, path, f"{i:02}_{key}/head/{path.relative_to(head)}", cap)
            for path in [
                bundle / "model.glb",
                bundle / "lumina_rig.json",
                *sorted((bundle / "textures").glob("*.png")),
            ]:
                pack_file(z, path, f"{i:02}_{key}/{path.relative_to(bundle)}", cap)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--albedo-cap", type=int, choices=[256, 512, 1024])
    parser.add_argument("--presentation", action="store_true", help="Repeat the timed presentation and character swap probe")
    parser.add_argument("--ambient-room", action="store_true", help="Test a seated pair, inspection, reveal and shop offer")
    parser.add_argument("--quality-trials", action="store_true", help="Compare all three quality profiles twice on the panel probe")
    parser.add_argument("--panel-probe", action="store_true", help="Exercise status scenes and host panel layout on the mixed roster")
    parser.add_argument("--compare-impacts", action="store_true", help="Run paired idle and final-impact/camera trials with the mixed roster")
    parser.add_argument("--mixed-intercept", action="store_true", help="Stage the eight-actor creature and airborne combo benchmark")
    parser.add_argument("--reload-roster", action="store_true", help="Unload all actors and clear bundle cache after each realtime trial")
    parser.add_argument("--soak-trials", type=int, default=0, help="Run this many 30 FPS realtime trials instead of the pacing sweep")
    parser.add_argument("--realtime", action="store_true", help="Measure 60 Hz simulation separately from rendering")
    parser.add_argument("--pacing", action="store_true", help="Compare uncapped and 30 FPS battle trials")
    parser.add_argument("--combo", action="store_true", help="Profile the light three-stage battle")
    parser.add_argument("--battle", action="store_true")
    parser.add_argument("--head", type=Path, help="Attachment bundle for the second left fighter")
    parser.add_argument("folder", type=Path)
    parser.add_argument("bundles", nargs="+", type=Path)
    args = parser.parse_args()
    stage(args.folder, args.bundles, args.battle, args.albedo_cap, args.head, args.combo, args.pacing, args.realtime, args.soak_trials, args.reload_roster, args.mixed_intercept, args.compare_impacts, args.panel_probe, args.quality_trials, args.ambient_room, args.presentation)
