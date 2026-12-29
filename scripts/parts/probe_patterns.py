# SPDX-License-Identifier: MPL-2.0
"""Exercise a tailored character's garments with repeatable sagittal leg poses."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from audit_garments import (GRAFT_GARMENT_PREFIX, Gltf, compose_source, load_character_manifest,
                            measure, parse_vrm, probe, read_prims_world)


POSES = {'rest': (), 'left lift': (60, 0), 'right lift': (0, 60),
         'stride': (32, -24, 12, 35), 'crouch': (60, 60, 95, 95),
         'knee': (0, 0, 80, 0)}


def inspect(recipe, sheet=None):
    m = load_character_manifest(str(recipe))
    g, _ = compose_source(Gltf.load(m['_source_path']), m, log=lambda _: None)
    parsed = parse_vrm(g)
    bones = parsed['humanoid']
    facing = -1 if parsed['version'] == 0 else 1
    world = g.node_world_matrices()
    meshes = {g.doc['meshes'][n['mesh']]['name'][len(GRAFT_GARMENT_PREFIX):]: i
              for i, n in enumerate(g.doc['nodes']) if 'mesh' in n and
              g.doc['meshes'][n['mesh']]['name'].startswith(GRAFT_GARMENT_PREFIX)}
    if not meshes:
        raise ValueError("no grafted garments")
    rest = {k: read_prims_world(g, i, world) for k, i in meshes.items()}
    report = {}
    if sheet:
        image = Image.new('RGB', (240*len(POSES), 420), '#192535')
        pen = ImageDraw.Draw(image)
    poses = dict(POSES)
    # A full in-place gait sweep. Positive flexion lifts the leading thigh.
    for step in range(24):
        phase = step*np.pi/12
        swing = 28*np.cos(phase)
        poses[f'walk_{step:02d}'] = (swing, -swing, 8+42*max(0, -np.sin(phase)),
                                    8+42*max(0, np.sin(phase)))
    for col, (label, angles) in enumerate(poses.items()):
        posed = world
        for key, angle in zip(('leftUpperLeg','rightUpperLeg','leftLowerLeg','rightLowerLeg'), angles):
            posed = probe(g, posed, int(bones[key]), 0, angle*facing*(-1 if 'Upper' in key else 1))
        report[label] = {}
        triangles = []
        for name, idx in meshes.items():
            parts = read_prims_world(g, idx, posed)
            result = measure(rest[name], parts)
            if label in ('left lift', 'right lift') and name == 'garment_trousers':
                # Pattern panels are emitted left first, then right.
                for a, b in zip(rest[name], parts):
                    fixed = int(label.startswith('left'))
                    delta = np.array_split(b['pos']-a['pos'], 2)[fixed]
                    result['opposite_mm'] = round(float(np.linalg.norm(delta, axis=1).max()*1000), 4)
            report[label][name] = result
            if not sheet or label not in POSES:
                continue
            for part in parts:
                v = part['pos']*[facing,1,facing]
                if col:
                    v = v[:,[2,1,0]]*[1,1,-1]
                corners = v[part['tris']]
                mat = g.doc['materials'][part['material']]['pbrMetallicRoughness']
                rgb = np.array(mat.get('baseColorFactor', [1]*4)[:3])**(1/2.2)
                shade = .65+.35*abs(part['nrm'][part['tris'],0 if col else 2].mean(1))
                xy = corners[:,:,:2]*[205,-205] + [240*col+(90 if col else 120),390]
                triangles.extend(zip(corners[:,:,2].mean(1), xy.reshape(-1,6).tolist(),
                                     (rgb*shade[:,None]*255).clip(0,255).astype(int).tolist()))
        if sheet and label in POSES:
            for _, points, color in sorted(triangles, key=lambda a:a[0]):
                pen.polygon(points, fill=tuple(color))
            pen.text((240*col+10,10),label,fill='white',font=ImageFont.truetype('DejaVuSans.ttf',16))
    if sheet:
        image.save(sheet)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('recipe', type=Path)
    parser.add_argument('--sheet', type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.recipe, args.sheet), indent=2))
