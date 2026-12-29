# SPDX-License-Identifier: MPL-2.0
"""Lumina deterministic asset compiler.

Compiles VRM 1.0 / VRM 0.x avatars and rigid weapon props into plain glTF 2.0
bundles (``model.glb`` + ``lumina_rig.json`` + baked anime textures) that the
Lumina Redot/Godot runtime can load without any third-party VRM plugin.
"""
from __future__ import annotations

from PIL import EpsImagePlugin

EpsImagePlugin.gs_binary = False                              # a "picture" that is PostScript inside would start Ghostscript, which runs it as a program

__version__ = "0.1.0"
GENERATOR = "lumina-compiler %s" % __version__

__all__ = ["__version__", "GENERATOR"]
