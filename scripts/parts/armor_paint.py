# SPDX-License-Identifier: MPL-2.0
"""Paint a ridged plate or paired arm guards in tailor UV space."""
import numpy as np
from PIL import Image, ImageColor


def enamel(kind, metal='#79899f', trim='#d8af62', size=512):
    if kind not in ('plate', 'pauldrons', 'bracers'):
        raise ValueError('expected plate, pauldrons or bracers')
    y, x = (np.indices((size, size))+.5)/size
    plate = kind == 'plate'
    u = x if plate else (x*2)%1
    # The plate seam is at the sternum, each cap crowns at mid-island.
    delta = np.minimum(u, 1-u) if plate else abs(u-.5)
    face = .78+.18*np.cos(2*np.pi*delta)+.12*np.exp(-((delta-.048)/.022)**2)
    if plate:
        seam = .64-.16*np.minimum(1,delta*7)
        edge = np.minimum(abs(y-seam), abs(y-.78))
        face += .16*np.exp(-((y-.37)/.18)**2)
    else:
        edge = abs(y-.72)
    border = np.minimum(y,1-y)
    if kind == 'pauldrons':
        border = np.minimum(border, np.minimum(u,1-u))
    rgb = np.array(ImageColor.getrgb(metal))*face[:,:,None]
    rgb[(edge < .026) | (border < .08)] *= .46
    gold = (edge < .008) | ((border > .021) & (border < .062))
    if plate:
        # Narrow raised centre and diamond clasp.
        gold |= (delta < .006) | (delta*5+abs(y-.31) < .115)
    rgb[gold] = ImageColor.getrgb(trim)
    rgb[(border > .045) & (border < .054)] *= 1.28
    return Image.fromarray(np.clip(rgb,0,255).astype('uint8'))
