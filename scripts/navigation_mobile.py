# SPDX-License-Identifier: MPL-2.0
"""Stage the reference navigation host with the same isolated Android harness as face_mobile."""
import argparse
import shutil
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

if __package__:
    from .face_mobile import PROJECT, ROOT, stage
else:
    from face_mobile import PROJECT, ROOT, stage


def prepare(folder: Path, cycles: int) -> None:
    if not 1 <= cycles <= 100:
        raise ValueError("Choose 1..100 cycles")
    compiled = PROJECT / "samples/compiled"
    stage(folder, [compiled / "characters" / name for name in ("vroid_male", "vroid_female")], cap=1024)
    shutil.copy2(ROOT / "examples/navigation_host/navigation.gd", folder)
    shutil.copy2(PROJECT / "samples/status_ring.tscn", folder)
    shutil.copy2(PROJECT / "samples/choreography/combo_3hit_1h.yaml", folder / "battle.yaml")
    with ZipFile(folder / "review.bin", "a", ZIP_DEFLATED) as archive:
        weapon = compiled / "weapons/anime_sword_1h"
        for path in [weapon / "weapon.glb", weapon / "weapon_bundle.json", *sorted((weapon / "textures").glob("*.png"))]:
            archive.write(path, "weapon/" + path.relative_to(weapon).as_posix())
        for path in sorted((compiled / "motions").glob("*.lumina_motion.json")):
            archive.write(path, "motions/" + path.name)
    preset = folder / "export_presets.cfg"
    preset.write_text(preset.read_text().replace("org.lumina.facereview", "org.lumina.navigationcheck")
                      .replace("Lumina Face Review", "Lumina Navigation Check"))
    with (folder / "project.godot").open("a") as config:
        config.write(f"\n[lumina_review]\nnavigation_cycles={cycles}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--cycles", type=int, default=24)
    args = parser.parse_args()
    prepare(args.folder, args.cycles)
