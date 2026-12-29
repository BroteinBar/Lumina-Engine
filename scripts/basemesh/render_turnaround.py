# SPDX-License-Identifier: MPL-2.0
"""Clay turnaround of a base-mesh OBJ for shape review (run inside Blender, headless):

    blender -b -P render_turnaround.py -- body.obj out_dir [--samples 64] [--res 1100]

Renders front / three-quarter / side / back with an orthographic camera (no perspective distortion,
so proportions can be measured), a neutral grey clay material and a soft three-point rig. The OBJ
is in Lumina space (+Y up, facing +Z), metres."""
import math
import os
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
src, out = argv[0], argv[1]
samples = int(argv[argv.index("--samples") + 1]) if "--samples" in argv else 64
res = int(argv[argv.index("--res") + 1]) if "--res" in argv else 1100
subdiv = int(argv[argv.index("--subdiv") + 1]) if "--subdiv" in argv else 0   # Catmull-Clark levels (cages)
wire = "--wire" in argv          # overlay the once-subdivided cage's edges, as base-mesh sheets show topology
skin = "--skin" in argv          # a skin tone instead of grey clay
os.makedirs(out, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
GLTF = src.lower().endswith((".glb", ".gltf", ".vrm"))
if GLTF:
    # a glTF / VRM model as it is: every mesh with its own materials and textures; framing uses
    # world-space bounds (a skinned model keeps its axis change on the armature)
    bpy.ops.import_scene.gltf(filepath=src)
    meshes = [o for o in scene.objects if o.type == "MESH"]
    body = max(meshes, key=lambda o: len(o.data.vertices))
    bpy.context.view_layer.objects.active = body
else:
    bpy.ops.wm.obj_import(filepath=src, forward_axis="NEGATIVE_Z", up_axis="Y")
    body = bpy.context.selected_objects[0]
    bpy.context.view_layer.objects.active = body
    # the importer expresses the Y-up -> Z-up change as an object rotation: bake it into the vertices
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
if "--keep-normals" not in argv and not GLTF:          # a mesh with authored shading normals keeps them
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.normals_make_consistent(inside=False)
    bpy.ops.object.mode_set(mode="OBJECT")
if not GLTF:
    bpy.ops.object.shade_smooth()

mat = bpy.data.materials.new("clay")
mat.use_nodes = True
bsdf = mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.8, 0.5, 0.36, 1.0) if skin else (0.62, 0.6, 0.58, 1.0)
bsdf.inputs["Roughness"].default_value = 0.5
if skin:
    bsdf.inputs["Subsurface Weight"].default_value = 0.15
    bsdf.inputs["Subsurface Radius"].default_value = (0.02, 0.008, 0.005)
if "--keep-materials" in argv and body.data.materials:
    pass                    # the OBJ's own materials (e.g. a bridged head + body keeps its face texture)
else:
    body.data.materials.clear()
    body.data.materials.append(mat)
if wire:
    w = body.copy()
    w.data = body.data.copy()
    scene.collection.objects.link(w)
    wm = w.modifiers.new("sub1", "SUBSURF")
    wm.levels = wm.render_levels = 1
    wf = w.modifiers.new("wire", "WIREFRAME")
    wf.thickness = float(argv[argv.index("--wire-mm") + 1]) / 1000 if "--wire-mm" in argv else 0.0014
    wf.use_even_offset = True
    wf.offset = 1.0                # sit on the outside so the smooth surface never swallows it
    wmat = bpy.data.materials.new("wire")
    wmat.use_nodes = True
    wmat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.09, 0.07, 0.07, 1.0)
    w.data.materials.clear()
    w.data.materials.append(wmat)
if "--eyes" in argv:
    for k, epath in enumerate(argv[argv.index("--eyes") + 1].split(",")):
        bpy.ops.wm.obj_import(filepath=epath, forward_axis="NEGATIVE_Z", up_axis="Y")
        eye = bpy.context.selected_objects[0]
        bpy.context.view_layer.objects.active = eye
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        # pivot at the eyeball's centre so the iris cap is measured from it
        bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")
        bpy.ops.object.shade_smooth()
        eye.data.materials.clear()
        em = bpy.data.materials.new("eye_%d" % k)
        em.use_nodes = True
        nt = em.node_tree
        bs = nt.nodes["Principled BSDF"]
        bs.inputs["Roughness"].default_value = 0.15
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(tc.outputs["Object"], sep.inputs[0])
        nrm = nt.nodes.new("ShaderNodeVectorMath")
        nrm.operation = "NORMALIZE"
        nt.links.new(tc.outputs["Object"], nrm.inputs[0])
        nt.links.new(nrm.outputs[0], sep.inputs[0])
        # the eye looks along -Y (the body's front): iris = a cap around that axis, pupil inside it
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        neg = nt.nodes.new("ShaderNodeMath")
        neg.operation = "MULTIPLY"
        neg.inputs[1].default_value = -1.0
        nt.links.new(sep.outputs["Y"], neg.inputs[0])
        nt.links.new(neg.outputs[0], ramp.inputs["Fac"])
        cr = ramp.color_ramp
        cr.interpolation = "CONSTANT"
        cr.elements[0].position = 0.0
        cr.elements[0].color = (0.92, 0.92, 0.95, 1)
        cr.elements[1].position = 0.62     # anime irises are large
        cr.elements[1].color = (0.18, 0.32, 0.55, 1)
        el = cr.elements.new(0.90)
        el.color = (0.04, 0.05, 0.08, 1)
        nt.links.new(ramp.outputs["Color"], bs.inputs["Base Color"])
        eye.data.materials.append(em)
if "--parts" in argv:
    # more meshes in the same frame: path[:texture.png], comma-separated (a head on its body, ...)
    for k, spec in enumerate(argv[argv.index("--parts") + 1].split(",")):
        path, _, tex = spec.partition(":")
        bpy.ops.wm.obj_import(filepath=path, forward_axis="NEGATIVE_Z", up_axis="Y")
        part = bpy.context.selected_objects[0]
        bpy.context.view_layer.objects.active = part
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        bpy.ops.object.shade_smooth()
        part.data.materials.clear()
        if tex.startswith("#"):
            # a solid colour: "#rrggbb"
            pm = bpy.data.materials.new("part_%d" % k)
            pm.use_nodes = True
            rgb = [int(tex[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
            pm.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*lin, 1.0)
            part.data.materials.append(pm)
            tex = ""
        elif tex:
            pm = bpy.data.materials.new("part_%d" % k)
            pm.use_nodes = True
            img = pm.node_tree.nodes.new("ShaderNodeTexImage")
            img.image = bpy.data.images.load(tex)
            pb = pm.node_tree.nodes["Principled BSDF"]
            pm.node_tree.links.new(img.outputs["Color"], pb.inputs["Base Color"])
            pm.node_tree.links.new(img.outputs["Alpha"], pb.inputs["Alpha"])
            pb.inputs["Roughness"].default_value = 0.6
            part.data.materials.append(pm)
        elif not part.data.materials:
            part.data.materials.append(mat)
        ps = part.modifiers.new("subsurf", "SUBSURF")
        ps.levels = ps.render_levels = max(subdiv, 1)
if subdiv:
    proxy = None
    if "--keep-normals" in argv:
        # subdivision drops authored normals: keep an unsubdivided copy and transfer its custom
        # normals onto the subdivided surface (smooth silhouette AND the designed shading)
        proxy = body.copy()
        proxy.data = body.data.copy()
        scene.collection.objects.link(proxy)
        proxy.hide_render = True
        proxy.hide_viewport = True
    sm = body.modifiers.new("subsurf", "SUBSURF")
    sm.levels = sm.render_levels = subdiv
    sm.uv_smooth = "NONE"            # smoothed UVs drag texture islands (the eye art) onto the skin
    if proxy is not None:
        if hasattr(sm, "use_custom_normals"):
            sm.use_custom_normals = True   # subdivision interpolates the authored normals itself
        else:
            dt = body.modifiers.new("normals", "DATA_TRANSFER")
            dt.object = proxy
            dt.use_loop_data = True
            dt.data_types_loops = {"CUSTOM_NORMAL"}
            dt.loop_mapping = "POLYINTERP_LNORPROJ"
        print("NORMALS via", "subsurf.use_custom_normals" if hasattr(sm, "use_custom_normals") else "data transfer")

# Blender is Z-up: the OBJ's +Y up became +Z, the body faces -Y
if GLTF:
    from mathutils import Vector as _V
    pts = [o.matrix_world @ _V(c) for o in scene.objects if o.type == "MESH" for c in o.bound_box]
    height = max(p.z for p in pts)
    span = max(p.x for p in pts) - min(p.x for p in pts)
else:
    height = max(v.co.z for v in body.data.vertices)
    span = max(v.co.x for v in body.data.vertices) - min(v.co.x for v in body.data.vertices)

world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.16, 0.17, 0.19, 1.0)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.25


def light(name, energy, loc, size):
    d = bpy.data.lights.new(name, "AREA")
    d.energy = energy
    d.size = size
    o = bpy.data.objects.new(name, d)
    scene.collection.objects.link(o)
    o.location = loc
    o.rotation_euler = (Vector((0, 0, height * 0.55)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    return o


cam_d = bpy.data.cameras.new("cam")
cam_d.type = "ORTHO"
# square frame big enough for the height and the A-pose arm span
cam_d.ortho_scale = max(height, span) * 1.06
lo_z = 0.0 if GLTF else min(v.co.z for v in body.data.vertices)
frame_z = (height + lo_z) * 0.5     # centre on what is there (a torso stage has no lower legs)
if "--fit" in argv:
    cam_d.ortho_scale = max(height - lo_z, span) * 1.08
if "--head" in argv:           # a head close-up framed from the model's own height
    frame_z, cam_d.ortho_scale = height - 0.13, 0.34
if "--focus" in argv:          # --focus <centre height m> <frame size m>: a close-up (e.g. the head)
    i = argv.index("--focus")
    frame_z, cam_d.ortho_scale = float(argv[i + 1]), float(argv[i + 2])
if "--toon" in argv:
    # Lumina-like review look: two-tone cel shading on every material's colour, and an ink outline
    # from an inverted hull (front-facing shell faces are transparent, so only the rim shows)
    for o in [o for o in scene.objects if o.type == "MESH"]:
        for slot in o.material_slots:
            m = slot.material
            if m is None or not m.use_nodes or m.name.startswith("ink"):
                continue
            nt = m.node_tree
            bs = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
            outn = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
            if bs is None or outn is None:
                continue
            col_src = bs.inputs["Base Color"].links[0].from_socket if bs.inputs["Base Color"].is_linked else None
            # Cycles has no Shader-to-RGB: the light term is N . L for the key light, computed directly
            geo_n = nt.nodes.new("ShaderNodeNewGeometry")
            dot = nt.nodes.new("ShaderNodeVectorMath")
            dot.operation = "DOT_PRODUCT"
            dot.inputs[1].default_value = (-0.50, -0.66, 0.56)
            ramp = nt.nodes.new("ShaderNodeValToRGB")
            ramp.color_ramp.interpolation = "CONSTANT"
            ramp.color_ramp.elements[0].position = 0.0
            ramp.color_ramp.elements[0].color = (0.68, 0.62, 0.66, 1)
            ramp.color_ramp.elements[1].position = 0.18
            ramp.color_ramp.elements[1].color = (1, 1, 1, 1)
            mul = nt.nodes.new("ShaderNodeMix")
            mul.data_type = "RGBA"
            mul.blend_type = "MULTIPLY"
            mul.inputs["Factor"].default_value = 1.0
            nt.links.new(geo_n.outputs["Normal"], dot.inputs[0])
            nt.links.new(dot.outputs["Value"], ramp.inputs["Fac"])
            if col_src is not None:
                nt.links.new(col_src, mul.inputs[6])
            else:
                mul.inputs[6].default_value = bs.inputs["Base Color"].default_value
            nt.links.new(ramp.outputs["Color"], mul.inputs[7])
            em = nt.nodes.new("ShaderNodeEmission")
            nt.links.new(mul.outputs[2], em.inputs["Color"])
            if bs.inputs["Alpha"].is_linked:          # keep cut-outs (lashes, brows, hair tips)
                trs = nt.nodes.new("ShaderNodeBsdfTransparent")
                mixa = nt.nodes.new("ShaderNodeMixShader")
                nt.links.new(bs.inputs["Alpha"].links[0].from_socket, mixa.inputs[0])
                nt.links.new(trs.outputs[0], mixa.inputs[1])
                nt.links.new(em.outputs[0], mixa.inputs[2])
                nt.links.new(mixa.outputs[0], outn.inputs["Surface"])
            else:
                nt.links.new(em.outputs[0], outn.inputs["Surface"])
        ink = bpy.data.materials.new("ink")
        ink.use_nodes = True
        nt = ink.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        outn = nt.nodes.new("ShaderNodeOutputMaterial")
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        mix = nt.nodes.new("ShaderNodeMixShader")
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        bl = nt.nodes.new("ShaderNodeEmission")
        bl.inputs["Color"].default_value = (0.05, 0.03, 0.05, 1)
        nt.links.new(geo.outputs["Backfacing"], mix.inputs[0])
        # flipped shell faces toward the camera report as back-facing: those are transparent, the rim is ink
        nt.links.new(bl.outputs[0], mix.inputs[1])
        nt.links.new(tr.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], outn.inputs["Surface"])
        o.data.materials.append(ink)
        sol = o.modifiers.new("ink", "SOLIDIFY")
        sol.thickness = float(argv[argv.index("--ink-mm") + 1]) / 1000 if "--ink-mm" in argv else 0.0016
        sol.offset = 1.0
        sol.use_flip_normals = True
        sol.material_offset = len(o.data.materials) - 1
        sol.use_rim = False
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
# frame everything in the scene (a part such as a head can stand above the main mesh)
if "--parts" in argv and "--focus" not in argv:
    allv = [o.matrix_world @ v.co for o in scene.objects if o.type == "MESH" for v in o.data.vertices]
    top_all = max(v.z for v in allv)
    lo_all = min(v.z for v in allv)
    height = top_all
    frame_z = (top_all + lo_all) * 0.5
    cam_d.ortho_scale = max(top_all - lo_all, span) * 1.06
cam = bpy.data.objects.new("cam", cam_d)
scene.collection.objects.link(cam)
scene.camera = cam
rig = bpy.data.objects.new("rig", None)
scene.collection.objects.link(rig)
cam.parent = rig
for o in (light("key", 260, (-2.2, -3.0, 2.8), 2.0), light("fill", 70, (3.0, -2.0, 1.4), 3.0),
          light("rim", 220, (0.5, 3.2, 2.6), 1.5)):
    o.parent = rig

scene.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
for kind in ("OPTIX", "CUDA"):
    try:
        prefs.compute_device_type = kind
        prefs.get_devices()
        if any(d.type == kind for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == kind
            scene.cycles.device = "GPU"
            break
    except TypeError:
        continue
scene.cycles.samples = samples
scene.cycles.use_denoising = True
scene.render.resolution_x = res
scene.render.resolution_y = res
scene.render.film_transparent = False
scene.view_settings.view_transform = "AgX"

views = {"front": 0, "three_quarter": 35, "side": 90, "back": 180}
if "--views" in argv:
    keep = argv[argv.index("--views") + 1].split(",")
    views = {k: v for k, v in views.items() if k in keep}
# VRM 0.x models face -Z in glTF space (the opposite of glTF's front): --flip turns the views round
flip = 180.0 if "--flip" in argv else 0.0
for name, yaw in views.items():
    rig.rotation_euler = (0, 0, math.radians(yaw + flip))
    cam.location = (0, -6.0, frame_z)
    cam.rotation_euler = (math.radians(90), 0, 0)
    scene.render.filepath = os.path.join(out, name + ".png")
    bpy.ops.render.render(write_still=True)
print("TURNAROUND_DONE height=%.4f span=%.4f ortho=%.4f device=%s" % (height, span, cam_d.ortho_scale, scene.cycles.device))
