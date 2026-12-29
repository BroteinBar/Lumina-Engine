# SPDX-License-Identifier: MPL-2.0
from PIL import Image
import pytest

from lumina_compiler.export_profile import export_profile


def test_platform_copy(tmp_path):
    source = tmp_path / "compiled"
    bundle = source / "characters" / "sample"
    bundle.mkdir(parents=True)
    (bundle / "lumina_rig.json").write_text("{}")
    tex = bundle / "body_albedo.png"
    Image.new("RGBA", (2048, 512), (5, 10, 100, 50)).save(tex)
    original = tex.read_bytes()
    (bundle / "mask_ilm.png").write_bytes(original)
    for profile, width in [("mobile", 1024), ("desktop", 2048)]:
        out = tmp_path / profile
        stats = export_profile(source, out, profile)
        assert stats["resized"] == int(profile == "mobile")
        dest = out / tex.relative_to(source)
        with Image.open(dest) as im:
            assert im.size == (width, width // 4)
            assert im.getpixel((0, 0))[3] == 50
        assert dest.with_name("mask_ilm.png").read_bytes() == original
        assert tex.read_bytes() == original
        with pytest.raises(ValueError):
            export_profile(source, out, profile)
    with pytest.raises(ValueError):
        export_profile(source, source / "nested", "mobile")
    with pytest.raises(ValueError):
        export_profile(source, tmp_path / "bad", "mobile", 0)
