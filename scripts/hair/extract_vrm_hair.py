# SPDX-License-Identifier: MPL-2.0
"""Extract a VRM's hair as a Lumina head attachment source (run inside Blender; generic, any VRM):

    blender -b -P extract_vrm_hair.py -- model.glb info.json <scale> out.glb

info.json comes from vrm_hair_info.py. The hair mesh (every mesh named *hair*) is kept with the
head bone and everything under it; weights on bones above the head (neck, chest) move onto the
head. The head becomes the root bone, at the origin, so the piece snaps onto any wearer's head
bone; a VRM 0.x model is turned to face +Z (Lumina's convention); `scale` fits it to the wearer's
head; the VRoid hair colours (MToon _Color) are baked into the hair textures. The result keeps its
skin, so the attachment compiler's spring chains (info.json "chains") drive it."""
import json
import math
import sys

import bpy
import numpy as np
from mathutils import Matrix

a = sys.argv[sys.argv.index("--") + 1:]
src, info_p, scale, out = a[0], a[1], float(a[2]), a[3]
info = json.load(open(info_p))

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == "ARMATURE")
hair = [o for o in scene.objects if o.type == "MESH" and "hair" in o.data.name.lower()]
for o in [o for o in scene.objects if o.type == "MESH" and o not in hair]:
    bpy.data.objects.remove(o, do_unlink=True)
head_name = info["head_node"]
if head_name not in arm.data.bones:
    head_name = next(b.name for b in arm.data.bones if b.name.lower().endswith("head"))
keep = {head_name} | {b.name for b in arm.data.bones[head_name].children_recursive}

# weights on bones above the head (neck, chest, ...) go to the head
for o in hair:
    vg_head = o.vertex_groups.get(head_name) or o.vertex_groups.new(name=head_name)
    for vg in list(o.vertex_groups):
        if vg.name in keep or vg.name == head_name:
            continue
        idx = vg.index
        for v in o.data.vertices:
            for gelem in v.groups:
                if gelem.group == idx and gelem.weight > 0:
                    vg_head.add([v.index], gelem.weight, "ADD")
        o.vertex_groups.remove(vg)

# the head becomes the root: drop every bone that is not the head or under it
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
head_world = (arm.matrix_world @ eb[head_name].head).copy()
eb[head_name].parent = None
for b in list(eb):
    if b.name not in keep:
        eb.remove(b)
bpy.ops.object.mode_set(mode="OBJECT")

# re-root at the origin, turn a VRM 0.x model to face +Z, fit the scale; bake it into the data
turn = Matrix.Rotation(math.pi, 4, "Z") if info.get("vrm_version", 0) == 0 else Matrix.Identity(4)
xf = Matrix.Scale(scale, 4) @ turn @ Matrix.Translation(-head_world)
for o in [arm] + hair:
    if o.parent is None:
        o.matrix_world = xf @ o.matrix_world
bpy.ops.object.select_all(action="DESELECT")
for o in [arm] + hair:
    o.select_set(True)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

# bake the VRoid hair colours (MToon _Color) into the textures each hair material samples
done = set()
for o in hair:
    for slot in o.material_slots:
        m = slot.material
        if m is None or m.name not in info.get("colors", {}) or not m.use_nodes:
            continue
        col = info["colors"][m.name]["color"][:3]
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image is not None and (n.image.name, m.name) not in done:
                img = n.image
                px = np.array(img.pixels[:], dtype=np.float32).reshape(-1, 4)
                px[:, :3] *= np.array(col, dtype=np.float32)        # both linear-space factors
                img.pixels[:] = px.ravel()
                img.update()
                img.pack()
                done.add((img.name, m.name))
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=True, export_skins=True,
                          export_yup=True, export_apply=False, export_animations=False)
print("EXTRACTED %s: %d hair meshes, %d bones, scale %.3f, colours baked into %d textures -> %s" % (
    info["source"], len(hair), len(keep), scale, len(done), out))
