# SPDX-License-Identifier: MPL-2.0
"""Make a removable, curved head-local shell from traced portrait spans."""
import argparse
import io
from pathlib import Path

import numpy as np
from PIL import Image
import yaml

from tailor import Pattern, GlbBuilder, ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER
from lumina_compiler.attachment_compiler import compile_attachment


def shell(image, rows, depth, radius, relief=None):
    """Rows contain local Y, X limits (m), image Y and X limits (pixels)."""
    spans = np.asarray(rows, float)
    if (spans.ndim != 2 or spans.shape[1] != 6 or len(spans) < 2
            or not np.isfinite(spans).all() or np.any(np.diff(spans[:,0]) >= 0)
            or np.any(spans[:,1] >= spans[:,2]) or np.any(spans[:,3:] < 0)
            or np.any(spans[:,3] >= image.height) or np.any(spans[:,4:] >= image.width)
            or not 0 < depth < .5 or not np.abs(spans[:,1:3]).max() < radius < 1):
        raise ValueError('invalid mask span, image coordinate or curvature')
    relief = np.zeros(len(rows)) if relief is None else np.asarray(relief, float)
    if relief.shape != (len(rows),) or not np.all(np.abs(relief) <= .015):
        raise ValueError("relief requires one signed offset per row, up to 15 mm")
    p = Pattern(dict(joints=['head'], Wj=np.eye(4)[None]))
    grid, uv = [], []
    for y, left, right, py, px, end in spans:
        x = np.linspace(left,right,17)
        z = depth-radius+np.sqrt(radius**2-x**2)
        # Raised centre facet tapers back into both contact edges.
        z += relief[len(grid)]*(1-np.abs(np.linspace(-1,1,len(x))))
        grid.append((np.stack([x, np.full_like(x,y), z],1), {'head':1}))
        uv.extend([[u/image.width,py/image.height] for u in np.linspace(px,end,len(x))])
    p.panel(grid, flip=True)
    p.uv = uv
    attrs, faces = p.arrays()
    b = GlbBuilder()
    prim = dict(attributes={k:b.add_accessor(a, ARRAY_BUFFER, with_bounds=k=='POSITION')
                            for k,a in attrs.items() if k not in ('JOINTS_0','WEIGHTS_0')},
                indices=b.add_accessor(faces.ravel(),ELEMENT_ARRAY_BUFFER),material=0)
    buf = io.BytesIO()
    image.convert('RGB').save(buf,format='PNG')
    mat = dict(name='Visor', doubleSided=True, pbrMetallicRoughness=dict(
        baseColorTexture=dict(index=0),metallicFactor=0))
    return b.finish(dict(asset=dict(version='2.0'),scene=0,scenes=[dict(nodes=[0])],
                         nodes=[dict(name='Visor',mesh=0)],meshes=[dict(primitives=[prim])],
                         materials=[mat],textures=[dict(source=0)],
                         images=[dict(bufferView=b.add_bytes(buf.getvalue()),mimeType='image/png')]))


def export(recipe, out):
    cfg = yaml.safe_load(recipe.read_text())
    with Image.open(recipe.parent/cfg.pop('image')) as image:
        data = shell(image, **cfg)
    out.mkdir(parents=True,exist_ok=True)
    source = out/'source.glb'
    source.write_bytes(data)
    return compile_attachment(str(source), attachment_id='visor', slot='head',
                              profile_overrides={'Visor':'cloth'}, out_dir=str(out/'bundle'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('recipe',type=Path)
    parser.add_argument('out',type=Path)
    args = parser.parse_args()
    export(args.recipe,args.out)
