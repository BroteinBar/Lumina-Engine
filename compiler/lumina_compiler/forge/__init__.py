# SPDX-License-Identifier: MPL-2.0
"""Lumina character forge: any 2D character illustration -> a rigged, compiled Lumina bundle.

Four deterministic, scripted stages (see pipeline.py):

1. pose_normalize — an image model redraws the input as a clean, weapon-free, front-facing A-pose
   reference, cut out onto transparency;
2. mesh_gen + mesh_cleanup — an image-to-3D model builds a textured mesh from it, which is oriented,
   scaled, grounded, validated and split into face / hair / body material slots;
3. auto_rig — a humanoid skeleton is fitted from the mesh's own silhouettes, skinning weights are
   solved by diffusion over the surface, and the result is re-posed to the T-pose and written as a
   VRM 1.0 glTF;
4. the unmodified `lumina-compile character` contract compiles it like any hand-made VRM.

Nothing here knows about any particular game: the input drawing, the character id and every model
endpoint arrive from the command line or the forge config file.
"""
