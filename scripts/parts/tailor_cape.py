# SPDX-License-Identifier: MPL-2.0
"""Author a pleated back attachment with a pinned yoke and four spring segments."""
import argparse
from pathlib import Path

import numpy as np

from tailor import Pattern, GlbBuilder, ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER
from lumina_compiler.attachment_compiler import compile_attachment


def cape(length=.93, width=.58):
    if not (.2 <= length <= 1.6 and .2 <= width <= 1.2):
        raise ValueError("cape length or width outside fitting range")
    names = ['Yoke'] + [f'Drape_{i}' for i in range(5)]
    t = np.r_[0, np.linspace(.16, 1, 5)]
    centers = np.stack([t*0, .145-length*t, -.159-.1*t-.043*np.sin(t*np.pi)], axis=1)
    world = np.repeat(np.eye(4)[None], len(names), axis=0)
    world[:, :3, 3] = centers
    p = Pattern(dict(joints=names, Wj=world))
    rows = []
    for i in range(5):
        for u in np.linspace(0, 1, 5 if i==4 else 4, endpoint=i==4):
            v = t[i]*(1-u)+t[i+1]*u
            center = centers[i]*(1-u)+centers[i+1]*u
            x = np.linspace(-1, 1, 33)
            z = .04*x*x + (.008+.013*v)*np.cos(5*np.pi*x)
            pts = center+np.stack([x*(.165*(1-v)+width*.5*v), .035*x*x*v, z], axis=1)
            rows.append((pts, {names[i]:1-u, names[i+1]:u}))
    p.panel(rows)
    attrs, faces = p.arrays()
    b = GlbBuilder()
    prim = dict(attributes={k:b.add_accessor(a, ARRAY_BUFFER, with_bounds=k=='POSITION')
                            for k,a in attrs.items()},
                indices=b.add_accessor(faces.ravel(), ELEMENT_ARRAY_BUFFER), material=0)
    nodes = []
    for i, name in enumerate(names):
        delta = centers[i]-centers[i-1] if i else centers[i]
        nodes.append(dict(name=name, translation=delta.tolist()))
        if i:
            nodes[i-1]['children'] = [i]
    nodes.append(dict(name='Mantle', mesh=0, skin=0))
    ibm = np.linalg.inv(world).transpose(0,2,1).reshape(-1,16).astype('f')
    skin = dict(skeleton=0, joints=list(range(len(names))),
                inverseBindMatrices=b.add_accessor(ibm, None, type_override='MAT4'))
    mat = dict(name='Mantle_CLOTH', doubleSided=True, pbrMetallicRoughness=dict(
        baseColorFactor=[.52,.19,.13,1], metallicFactor=0))
    doc = dict(asset=dict(version='2.0'), scene=0, scenes=[dict(nodes=[0,len(names)])],
               nodes=nodes, skins=[skin], materials=[mat], meshes=[dict(primitives=[prim])])
    return b.finish(doc), [dict(joints=names[1:], stiffness=2.8, drag=.68, gravity_power=.08)]


def export(out, length=.93, width=.58):
    data, chains = cape(length, width)
    out.mkdir(parents=True, exist_ok=True)
    source = out/'source.glb'
    source.write_bytes(data)
    return compile_attachment(str(source), attachment_id='mantle', slot='back',
                              spring_chains=chains, out_dir=str(out/'bundle'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--length', type=float, default=.93)
    parser.add_argument('--width', type=float, default=.58)
    args = parser.parse_args()
    export(args.out, args.length, args.width)
