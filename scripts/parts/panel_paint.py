# SPDX-License-Identifier: MPL-2.0
"""Resample horizontal garment spans from a turnaround onto tailor panel UVs."""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor
from scipy.ndimage import map_coordinates
import yaml


def paint(source, panels, base, size=512, trim=None, back=None):
    """Each row is [UV height, source y, left x, right x]. Coordinates are pixels."""
    if not panels or size % len(panels):
        raise ValueError('texture width must divide evenly between panels')
    src = np.asarray(source.convert('RGBA'), dtype=float)
    color = np.array(ImageColor.getrgb(base), dtype=float)
    if color.shape != (3,):
        raise ValueError('base must be an RGB colour')
    width = size//len(panels)
    u = (np.arange(width)+.5)/width
    v = (np.arange(size)+.5)/size
    rear = np.asarray(back.convert('RGBA'), dtype=float) if back is not None else None

    def project(src, rows, direction):
        rows = np.asarray(rows, dtype=float)
        if (rows.ndim != 2 or rows.shape[1] != 4 or len(rows) < 2
                or not np.isfinite(rows).all() or np.any(np.diff(rows[:,0]) <= 0)
                or rows[0,0] != 0 or rows[-1,0] != 1
                or np.any(rows[:,1:] < 0) or np.any(rows[:,1] >= src.shape[0])
                or np.any(rows[:,2:] >= src.shape[1])):
            raise ValueError('panel rows must span 0 to 1 in order and stay inside source')
        y, left, right = (np.interp(v,rows[:,0],col)[:,None] for col in rows[:,1:].T)
        x = left + (right-left)*(.5+.5*direction)
        pixel = np.stack([map_coordinates(channel, [np.broadcast_to(y,x.shape),x],
                                          order=1, mode='nearest') for channel in src.transpose(2,0,1)], -1)
        return color+(pixel[:,:,:3]-color)*(pixel[:,:,3:]/255)

    result = []
    for panel in panels:
        if not panel:
            result.append(np.broadcast_to(color, (size,width,3)))
            continue
        start, stop = panel.get('angles', [0, 360])
        theta = np.deg2rad(start+(stop-start)*u)
        front = project(src, panel['rows'], np.cos(theta))
        if 'back_rows' in panel:
            if rear is None:
                raise ValueError('back_rows requires a back image')
            # Rear artwork is viewed from the opposite direction.
            far = project(rear, panel['back_rows'], -np.cos(theta))
            blend = np.clip(.5+2*np.sin(theta), 0, 1)
            blend = blend*blend*(3-2*blend)
            result.append(far+(front-far)*blend[None,:,None])
        else:
            result.append(color+(front-color)*np.clip(np.sin(theta)*4,0,1)[None,:,None])
    atlas = np.concatenate(result, axis=1)
    if trim:
        # Inset piping on both opening edges and a turned hem, per UV island.
        edge = np.tile(np.minimum(u, 1-u)*width, len(panels))
        dist = np.minimum(edge[None,:], (1-v[:,None])*size)
        atlas[dist < 6] *= .56
        atlas[(dist >= 2) & (dist < 4)] = ImageColor.getrgb(trim)
    return Image.fromarray(atlas.clip(0,255).astype('uint8'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('recipe', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    config = yaml.safe_load(args.recipe.read_text())
    with Image.open(args.recipe.parent/config.pop('source')) as source:
        if 'back' in config:
            with Image.open(args.recipe.parent/config['back']) as rear:
                config['back'] = rear.copy()
        paint(source, **config).save(args.out)
