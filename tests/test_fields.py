# SPDX-License-Identifier: MPL-2.0
"""Unknown recipe fields are refused everywhere, and clips written by hand do not pass for generated ones."""

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

from lumina_compiler import fields, fx, schemas
from lumina_compiler.motion_gen import moves, provenance

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "project/samples"
sys.path.insert(0, str(ROOT / "scripts/qa"))
from motion_inventory import build_motion_inventory, origin_failures  # noqa: E402

FILES = {
    "weapon": (S / "weapons/anime_sword_1h/weapon.yaml", schemas.load_weapon_manifest),
    "skin": (S / "characters/seed_san/skins/moonlight_crimson.yaml", schemas.load_skin),
    "move": (S / "moves/blade_horizontal_slash.move.yaml", moves.load_move),
    "fx": (S / "fx/presets/arcane_orb.fx.yaml", fx.load_preset_file),
    "choreography": (S / "choreography/combo_3hit_1h.yaml", schemas.load_choreography),
    "character": (S / "characters/seed_san/character.yaml", schemas.load_character_manifest),
}


@pytest.mark.parametrize("kind", FILES)
def test_a_misspelled_field_is_refused_with_the_right_one(kind, tmp_path):
    path, load = FILES[kind]
    real = {"weapon": "sockets", "skin": "material_overrides", "move": "contact", "fx": "layers",
            "choreography": "approach", "character": "proportions"}[kind]
    data = yaml.safe_load(path.read_text())
    data[real + "s" if not real.endswith("s") else real[:-1]] = {}
    bad = tmp_path / path.name
    bad.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="did you mean '%s'" % real):
        load(str(bad))


@pytest.mark.parametrize("track, entry, ok", [
    ("camera", {"t": 0, "distnace": 3}, False),
    ("moves", {"t": 0, "camera_cue": []}, False),
    ("weapon", {"t": 0, "my_part_key": 1}, True),            # a weapon part may read any key
    ("vfx", {"t": 0, "type": "chain_lightning", "forks": 3}, True),   # a visual the host registered
    ("vfx", {"t": 0, "type": "hit_spark", "strenght": 1}, False),
])
def test_skill_entries(track, entry, ok):
    assert bool(fields.unknown_fields("choreography", {"tracks": {track: [entry]}})) is not ok


def test_every_shipped_file_is_clean():
    pats = {"weapon": "weapons/*/weapon.yaml", "skin": "**/skins/*.yaml", "move": "moves/*.yaml", "fx": "**/*.fx.yaml",
            "choreography": "choreography/*.yaml", "character": "**/character.yaml"}
    for kind, pat in pats.items():
        found = list(S.glob(pat))
        assert found, kind
        for p in found:
            assert fields.unknown_fields(kind, yaml.safe_load(p.read_text()), p.name) == []


def test_the_field_list_keeps_up_with_the_stage():
    """A field the stage reads from a track entry must be listed, or authors could not use it."""
    src = "".join(p.read_text() for p in sorted((ROOT / "project/addons/lumina/choreography").glob("lumina_*spec.gd"))) + \
        "".join(p.read_text() for p in sorted((ROOT / "project/addons/lumina/vfx").glob("*.gd")))
    read = set(re.findall(r'\b(?:e|entry|ev)(?:\.get\(|\.has\(|\[)"([a-z][a-z_0-9]*)"', src))
    # and what the camera rig, the timeline and the validator itself read, under whatever variable name
    for name in ("choreography/lumina_camera_rig.gd", "choreography/lumina_timeline_player.gd"):
        read |= set(re.findall(r'\b(?:s|cue|key)(?:\.get\(|\.has\(|\[)"([a-z][a-z_0-9]*)"(?!\] = )',
                               (ROOT / "project/addons/lumina" / name).read_text()))
    schema = (ROOT / "compiler/lumina_compiler/schemas.py").read_text()
    body = schema[schema.index("def validate_choreography"):schema.index("def load_choreography")]
    for names in re.findall(r"for \w+ in \(([^()]*)\):\n\s+if \w+ in e\b", body):
        read |= set(re.findall(r'"([a-z_0-9]+)"', names))
    read |= set(re.findall(r'"([a-z_0-9]+)" (?:not )?in e\b', body)) | set(re.findall(r'\be(?:\.get\(|\[)"([a-z_0-9]+)"', body))
    assert len(read) > 60 and sorted(read - fields.ENTRY) == []


def test_clip_origins(tmp_path):
    clip = {"schema_version": 1, "id": "a", "fps": 60.0, "frame_count": 2, "root": [[0, 0, 0]] * 2,
            "bones": {"hips": [[0, 0, 0, 1]] * 2}}
    by_hand = dict(clip)
    made = dict(clip)
    provenance.stamp(made, {"id": "slash"}, "quick")
    edited = json.loads(json.dumps(made))
    edited["root"][1][1] = 0.5
    declared = dict(clip, hand_authored="the owner asked for this exact pose")
    recorded = dict(clip, source="x.bvh", frames_used=[0, 2])
    want = {"hand_made": by_hand, "generated": made, "edited": edited, "declared": declared, "retargeted": recorded}
    for name, c in want.items():
        assert provenance.origin(c) == name
        (tmp_path / (name + ".lumina_motion.json")).write_text(json.dumps(c))
    flagged = origin_failures(build_motion_inventory([tmp_path], rel_root=tmp_path))
    assert [f.split(".")[0] for f in flagged] == ["edited", "hand_made"]


def test_generated_clips_carry_a_matching_stamp(tmp_path):
    body = S / "compiled/characters/seed_san"
    if not (body / "lumina_rig.json").is_file():
        pytest.skip("compile the samples first")
    from lumina_compiler.cli import main
    main(["generate-moves", "--character", str(body), "--profile", str(S / "styles/light_quick.style.yaml"),
          "--moves", str(S / "moves/idle_two_handed.move.yaml"), "--out", str(tmp_path)])
    clip = json.loads(next(tmp_path.glob("*.json")).read_text())
    assert provenance.origin(clip) == "generated" and clip["provenance"]["style"] == "light_quick"
