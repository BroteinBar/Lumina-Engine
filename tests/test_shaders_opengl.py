# SPDX-License-Identifier: MPL-2.0
"""OpenGL phones cannot copy the frame halfway through a 3D pass."""
from pathlib import Path

SHADERS = Path(__file__).parents[1] / "project" / "addons" / "lumina" / "rendering" / "shaders"


def under_opengl(text):
    """The lines an OpenGL build keeps."""
    out, keep = [], [True]
    for line in text.splitlines():
        if line.startswith("#if CURRENT_RENDERER"):
            keep.append("==" in line)
        elif line.startswith("#if"):
            keep.append(True)
        elif line.startswith("#else"):
            keep[-1] = not keep[-1]
        elif line.startswith("#endif"):
            keep.pop()
        elif all(keep):
            out.append(line)
    return "\n".join(out)


def test_no_3d_shader_reads_the_frame_under_opengl():
    checked = 0
    for f in SHADERS.glob("*.gdshader"):
        text = f.read_text()
        if "shader_type spatial" in text:
            checked += 1
            kept = under_opengl(text)
            assert "hint_depth_texture" not in kept and "hint_screen_texture" not in kept, f.name
    assert checked > 2
