# SPDX-License-Identifier: MPL-2.0
"""Produce a platform copy of a compiled bundle tree, keeping relative dependencies intact."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from PIL import Image

ALBEDO_CAPS = {"mobile": 1024, "desktop": 4096}


def export_profile(source, destination, target, albedo_cap=None):
    """Copy compiled data to a fresh sibling tree. Only resize oversized albedos."""
    root, out = Path(source).resolve(), Path(destination).resolve()
    cap = ALBEDO_CAPS[target] if albedo_cap is None else albedo_cap
    if type(cap) is not int or cap < 1:
        raise ValueError("albedo cap must be a positive integer")
    if not root.is_dir() or out == root or root in out.parents or out.exists():
        raise ValueError("use a compiled directory and a new destination outside it")
    paths = sorted(root.rglob("*"))
    if any(p.is_symlink() for p in paths):
        raise ValueError("bundle trees must be self-contained without symbolic links")
    if not any(p.name in {"lumina_rig.json", "weapon_bundle.json", "attachment_bundle.json"} for p in paths):
        raise ValueError("no compiled bundles found")
    out.parent.mkdir(parents=True, exist_ok=True)
    stats = dict(target=target, albedo_cap=cap, resized=0, source_bytes=0, output_bytes=0)
    with TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / "compiled"
        for path in paths:
            if not path.is_file() or path.suffix == ".import" or ".godot" in path.relative_to(root).parts:
                continue
            dest = staged / path.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if path.stem.endswith("_albedo") and path.suffix.lower() in (".png", ".jpg", ".jpeg"):
                with Image.open(path) as image:
                    if max(image.size) > cap:
                        jpeg = path.suffix.lower() != ".png"
                        resized = image.convert("RGB" if jpeg else "RGBA")
                        resized.thumbnail((cap, cap), Image.Resampling.LANCZOS)
                        resized.save(dest, **({"quality": 95} if jpeg else {}))
                        stats["resized"] += 1
            if not dest.exists():
                shutil.copyfile(path, dest)
            stats["source_bytes"] += path.stat().st_size
            stats["output_bytes"] += dest.stat().st_size
        staged.rename(out)
    return stats
