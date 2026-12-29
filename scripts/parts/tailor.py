# SPDX-License-Identifier: MPL-2.0
"""Build low-poly fitting patterns in the unshaped humanoid's T-pose."""
import argparse
import io
from pathlib import Path

import numpy as np
import yaml
from PIL import Image

from fit_garment import load_base, GlbBuilder, ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER


class Pattern:
    """A set of panel grids. Duplicate edges at UV seams, sharing rest positions."""

    def __init__(self, base):
        self.names = base["joints"]
        self.base = base
        self.fit = 0.
        self.under = []
        self.bones = dict(zip(self.names, base["Wj"][:, :3, 3]))
        self.vertices, self.faces, self.uv, self.weights = [], [], [], []

    def contour(self, points, center, bones, pad, axis=1, strength=1.):
        """Intersect panel rays with padded supporting planes of nearby skin."""
        if not self.fit:
            return points
        pos = self.base["P"]
        labels = np.asarray(self.names)[self.base["W"].argmax(axis=1)]
        near = np.isin(labels, bones) & (abs(pos[:,axis]-center[axis]) < .026)
        if near.sum() < 6:
            return points
        axes = [i for i in range(3) if i != axis]
        theta = np.arange(48)*np.pi/24
        directions = np.stack([np.cos(theta), np.sin(theta)], axis=0)
        samples = (pos[near]-center)[:,axes]
        supports = (samples @ directions).max(axis=0) + pad
        # Interpolate inner panels to this exact level. A loose waist must
        # leave room for the trousers even on a narrow body.
        if axis == 1:
            for rows in self.under:
                # Cover seams that fall just above or below an adjacent layer.
                level = np.clip(center[1], rows[-1][:,1].mean(), rows[0][:,1].mean())
                if abs(level-center[1]) > .028:
                    continue
                for high, low in zip(rows, rows[1:]):
                    top, bottom = high[:,1].mean(), low[:,1].mean()
                    if bottom <= level <= top and top > bottom:
                        u = (level-bottom)/(top-bottom)
                        inner = ((1-u)*low + u*high - center)[:,axes]
                        supports = np.maximum(supports, (inner @ directions).max(0)+.006)
                        break
        rays = (points-center)[:,axes]
        proj = rays @ directions
        factors = (supports / np.maximum(proj, 1e-8)).min(axis=1)
        # Limit changes where skin is sparse or the panel is intentionally open.
        factors = np.clip(factors, .57, 1.12)
        result = points.copy()
        result[:,axes] += rays*((factors-1)*self.fit*strength)[:,None]
        return result

    def panel(self, rows, flip=False, island=0, count=1):
        start = len(self.vertices)
        for i, (points, binding) in enumerate(rows):
            width = len(points)
            for k, point in enumerate(points):
                index = len(self.vertices)
                self.vertices.append(point)
                self.uv.append(((island + k/(width-1))/count, i/(len(rows)-1)))
                self.weights.append(binding)
                if i and k:
                    a = index - width - 1
                    for tri in ((a, a+1, index), (a, index, index-1)):
                        self.faces.append(tri[::-1] if flip else tri)
            if len(self.vertices)-start != width*(i+1):
                raise ValueError("inconsistent panel width")

    def arrays(self):
        v, f = np.array(self.vertices), np.array(self.faces)
        a, b, c = v[f].transpose(1, 0, 2)
        face = np.cross(b-a, c-a)
        if np.any(np.linalg.norm(face, axis=1) < 1e-10):
            raise ValueError("collapsed pattern triangle")
        # Weld normals across duplicated UV edges.
        _, ids = np.unique(v.round(7), axis=0, return_inverse=True)
        ids = ids.ravel()
        normals = np.zeros_like(v)
        for col in f.T:
            np.add.at(normals, ids[col], face)
        n = normals[ids]
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        joints = np.zeros((len(v), 4), np.uint16)
        weights = np.zeros((len(v), 4), np.float32)
        for i, binding in enumerate(self.weights):
            for k, (name, weight) in enumerate(binding.items()):
                joints[i, k] = self.names.index(name)
                weights[i, k] = weight
        return dict(POSITION=v.astype('f'), NORMAL=n.astype('f'), TEXCOORD_0=np.array(self.uv, 'f'),
                    JOINTS_0=joints, WEIGHTS_0=weights), f.astype(np.uint32)


def ring(center, width, depth, angles):
    return center + np.stack([width*np.cos(angles), np.zeros_like(angles),
                              depth*np.sin(angles)], axis=1)


TORSO = ('hips', 'spine', 'chest', 'upperChest', 'neck', 'leftShoulder',
         'rightShoulder', 'leftUpperLeg', 'rightUpperLeg')
SIDES = (('left', 1), ('right', -1))


def trousers(p, ease=1., cuff=.14):
    """Sew half-waist panels to individual legs along a shared crotch line."""
    p.rises = []
    hip = p.bones['hips']
    for island, (side, sign) in enumerate(SIDES):
        thigh, shin = side+'UpperLeg', side+'LowerLeg'
        top, knee, foot = (p.bones[k] for k in (thigh, shin, side+'Foot'))
        scale = (top[1]-foot[1])/.84
        split = top[1]-.066*scale
        outer = np.linspace(-np.pi/2, np.pi/2, 17)
        rise = []
        for y, x, z in [(hip[1]+.09*scale, .145, .104), (hip[1], .168, .116),
                         (top[1], .179, .119), (split, .179, .113)]:
            v = ring([hip[0], y, hip[2]], sign*x*scale, z*scale, outer)
            v = p.contour(v, np.array([hip[0], y, hip[2]]), TORSO, .008, strength=.85)
            rise.append((v, {'hips': 1}))
        p.rises.append([v for v, _ in rise])
        p.panel(rise, sign < 0, island, 4)
        edge = rise[-1][0]
        seam = np.vstack([edge, np.linspace(edge[-1], edge[0], 9)[1:]])
        leg = [(seam, {'hips': 1})]
        angles = np.r_[outer, np.linspace(np.pi/2, 3*np.pi/2, 9)[1:]]
        for t, radius, depth, upper, pelvis in [
                (.32, .087, .100, .70, .30), (.47, .079, .09, .96, .04),
                (.6, .074, .082, 1, 0), (.77, .065, .073, .94, 0),
                (.89, .061, .069, .85, 0), (1, .06, .067, .39, 0),
                (1.11, .06, .066, .19, 0), (1.24, .065, .072, .07, 0),
                (1.4, .064, .073, 0, 0), (1.58, .052, .061, 0, 0),
                (2-cuff-.045, .048, .053, 0, 0), (2-cuff, .04, .046, 0, 0)]:
            # Hold calf volume to the boot rim before the tucked section.
            station = t + .105*p.fit if t == 1.24 else t
            center = top+(knee-top)*t if t <= 1 else knee+(foot-knee)*(station-1)
            center[2] -= .018*scale*np.sin(np.pi*max(0, station-1))
            fullness = ease if t <= 1.24 else min(ease, .855 if t == 1.4 else .84)
            v = ring(center, sign*radius*scale*fullness, depth*scale*fullness, angles)
            if t == 1.24:
                v[:,0] += sign*.007*p.fit
            if t < 1.24:
                v = p.contour(v, center, [thigh, shin], .008 + .045*max(0, ease-1),
                              strength=min(1., (t-.2)*3))
            # Bound ease at the inseam so added fullness goes outward.
            v[:, 0] = hip[0]+sign*np.maximum(.009*scale if t >= 1.4 else .001, sign*(v[:, 0]-hip[0]))
            leg.append((v, {thigh: upper, shin: max(0., 1-upper-pelvis), 'hips': pelvis}))
        p.panel(leg, sign < 0, 2+island, 4)


def torso(p, kind, ease=1., collar=0., opening=None, length=1., flare=0., folds=0.):
    b = p.bones
    h, neck = b['hips'], b['neck']
    s = (neck[1]-h[1])/.43
    chest = 'upperChest' if 'upperChest' in b else 'chest'
    rows = []
    sections = [(1, .084, .086, chest), (.91, .176, .106, chest),
                (.76, .181, .137, chest), (.59, .163, .137, 'chest'),
                (.4, .145, .116, 'spine'), (.23, .159, .121, 'hips'),
                (.1, .18, .134, 'hips'), (-.08, .193, .14, 'hips')]
    if kind == 'belt':
        sections = [(.23, .178, .143, 'hips'), (.13, .188, .15, 'hips')]
    if kind == 'plate':
        # Bevelled neckline, curved breast, overlapping waist lame.
        sections = [(t, w, d, 'chest') for t,w,d in [
            (.95,.134,.105), (.918,.149,.113), (.885,.151,.108),
            (.79,.176,.138), (.705,.18,.149), (.61,.17,.139),
            (.54,.154,.124), (.51,.157,.132), (.48,.15,.121),
            (.39,.144,.119), (.35,.151,.127)]]
    if kind == 'coat':
        sections += [(-.36, .205, .153, 'hips'), (-.7, .24, .179, 'hips')]
    if collar:
        sections.insert(0, (1+collar, .10, .10, chest))
    if opening is None:
        opening = .32 if kind == 'coat' else 0
    for t, width, depth, bone in sections:
        if t < .1:
            t = .1+(t-.1)*length
        # Flare away from the jaw and lower the front tips of a standing collar.
        rim = flare if t > 1 else 0.
        gap = opening + .64*rim
        width += .028*rim
        angles = np.linspace(np.pi/2+gap, 2.5*np.pi-gap, 33)
        center = h + [0, t*s*.43, .014*s]
        extra = .023 if kind in ('coat', 'plate') else 0
        if kind == 'plate':
            bone = 'chest'
        points = ring(center, (width+extra)*s*ease, (depth+extra)*s*ease, angles)
        if kind == 'coat' and t <= -.25:
            # Transition from the fitted waist to a freer hem.
            points[:,[0,2]] += (center[[0,2]]-points[:,[0,2]])*p.fit*(.16 if t > -.6 else .10)
        if -.25 < t < 1:
            pad = {'shirt':.009, 'belt':.016, 'coat':.018, 'plate':.021}[kind]
            points = p.contour(points, center, TORSO, pad + .10*(ease-1),
                               strength=.6 if t > .85 else (.78 if t < 0 else 1.))
        if kind == 'plate':
            front = np.maximum(0, np.sin(angles))
            # Draw the upper edge into a shallow gorget and the lower into a point.
            points[:,1] -= s*(.036*max(0,(t-.79)/.16)*front**3 +
                              .050*max(0,(.61-t)/.26)*front**6)
            points[:,2] += s*front**7*(.012+.018*np.sin((t-.35)*np.pi/.60))
            points[:,0] = center[0]+(points[:,0]-center[0])*(1-.21*max(0,(t-.76)/.19))
            if t in (.918,.51,.35):
                points[:,[0,2]] += .009*s*np.stack([np.cos(angles),np.sin(angles)],1)
        # Let folds open below the belt. Keep the collar and belt contact fixed.
        if folds and t < .13:
            fall = min(1., (.13-t)/(.65 if kind == 'coat' else .24))
            wave = np.cos(8*angles+.45*fall)+.42*np.cos(5*angles-.6*fall)
            amount = folds*fall*s
            points[:, [0,2]] += (.010*amount*(wave+1.25))[:,None]*np.stack(
                [np.cos(angles), np.sin(angles)], axis=1)
            points[:,1] += amount*(.011*wave+.024*np.maximum(0,np.sin(angles))**6)
        points[:,1] -= .43*s*collar*rim*.75*np.maximum(0, np.sin(angles))
        rows.append((points, {bone: 1}))
    p.panel(rows)
    p.sections = [v for v, _ in rows]


def sleeves(p, length=.72, cuff=1., folds=0.):
    for i, (side, sign) in enumerate(SIDES):
        upper, lower = side+'UpperArm', side+'LowerArm'
        a, b, c = (p.bones[k] for k in (upper, lower, side+'Hand'))
        s = np.linalg.norm(c-a)/.45
        rows = []
        for t, r, w in [(-.115,.032,1),(-.052,.049,1),(.03,.062,1),(.12,.071,1),(.31,.065,1),(.44,.062,.82),
                        (.50,.062,.5),(.56,.061,.18),(length-.035,.056*cuff,0),(length,.06*cuff,0)]:
            center = a+(b-a)*2*t if t <= .5 else b+(c-b)*(2*t-1)
            points = ring(np.zeros(3), r*s, r*s, np.linspace(0, 2*np.pi, 25))
            if folds and .3 < t < .6:
                theta = np.linspace(0, 2*np.pi, len(points))
                gather = np.sin(29*t+1.3*np.sin(theta))
                points *= (1+.115*folds*gather)[:,None]
                points[:,1] = .009*folds*np.cos(theta+.4)
            v = center+points[:, [1,0,2]]
            if t >= .12:
                pad = .008 + (.045*(cuff-1) if t >= length-.035 else 0)
                v = p.contour(v, center, [upper, lower], pad, axis=0,
                              strength=.5 if t < .2 else .85)
            # Anchor the inset sleeve root to the torso to keep the seam covered.
            anchor = max(0., min(1., (.065-t)/.20))*p.fit
            chest = 'upperChest' if 'upperChest' in p.bones else 'chest'
            rows.append((v, {upper:w*(1-anchor), lower:(1-w)*(1-anchor), chest:anchor}))
        p.panel(rows, sign < 0, i, 2)


def boots(p, shaft=1., toe=1., style='plain'):
    for i, (side, sign) in enumerate(SIDES):
        shin, ankle = side+'LowerLeg', side+'Foot'
        knee, foot = p.bones[shin], p.bones[ankle]
        s = (knee[1]-foot[1])/.45
        rows = []
        for t, r, d, z, w in [(.62,.074,.089,-.015,1),(.55,.071,.086,-.016,1),
                              (.32,.06,.072,-.014,1),(.11,.052,.062,0,.94),
                              (0,.05,.066,.012,.52),(-.09,.051,.103,.045,.06),
                              (-.17,.056,.137,.074,0),(-.25,.058,.139,.074,0)]:
            if style == 'sandal' and t > -.17:
                continue
            if style == 'armored' and t > 0:
                r *= 1.09
                d *= 1.13
            if t > 0:
                t *= shaft
                # Short boots need a narrower ankle opening and earlier foot influence.
                r *= .79+.21*shaft
                d *= .79+.21*shaft
                w = min(w, .52+4*t)
            elif t < 0:
                # Shorten the toe box without shifting the rear heel.
                shift = (toe-1)*(d+z)/2
                d += shift
                z += shift
            center = foot+(knee-foot)*t+[0,0,z*s]
            # Keep the outer silhouette and compress the medial half only.
            points = ring(center, r*s, d*s, np.linspace(0,2*np.pi,25))
            room = sign*(center[0]-p.bones['hips'][0])-.003*s
            medial = sign*(points[:,0]-center[0]) < 0
            points[medial,0] = center[0]+(points[medial,0]-center[0])*np.clip(room/(r*s),0,1)
            if style == 'heel' and t == -.25:
                # A recessed arch with a small heel contact patch.
                lift = np.clip((points[:,2]-foot[2]+.025*s)/(.035*s),0,1)
                lift *= np.clip((foot[2]+.126*s-points[:,2])/(.076*s),0,1)
                points[:,1] += .029*s*lift
                center[1] += .019*s
            if style == 'armored' and t > .56*shaft:
                points[:,1] += .042*s*np.maximum(0,np.sin(np.linspace(0,2*np.pi,25)))**5
            rows.append((points, {shin:w, ankle:1-w}))
        p.panel(rows, False, i, 4)
        if style == 'sandal':
            # Cross straps span the instep and toe. Keep the ankle visible.
            angle = np.linspace(0,np.pi,17)
            for z, height, bias in ((.135,.049,0),(.047,.094,.032),(.047,.094,-.032)):
                bands = []
                for offset in (-.011,.011):
                    pts = foot+s*np.stack([.054*np.cos(angle),-.085+height*np.sin(angle),
                                           z+offset+sign*bias*np.cos(angle)],1)
                    bands.append((pts,{ankle:1}))
                p.panel(bands,False,i,4)
        # Give the sole a flat underside with an independent normal.
        edge = rows[-1][0]
        start = len(p.vertices)
        for j, v in enumerate([center, *edge[:-1]]):
            p.vertices.append(v)
            theta = (j-1)*np.pi/12
            p.uv.append([(2.5+i+(.48*np.cos(theta) if j else 0))/4,
                         .5+(.49*np.sin(theta) if j else 0)])
            p.weights.append({ankle: 1})
        for k in range(24):
            p.faces.append((start, start+1+k, start+1+(k+1)%24))


def guards(p, shoulder, ease=1.):
    """Rigid upper-arm caps or tapered forearm shells, independently bound."""
    for i, (side, sign) in enumerate(SIDES):
        bone = side+('UpperArm' if shoulder else 'LowerArm')
        end = side+('LowerArm' if shoulder else 'Hand')
        a, b = p.bones[bone], p.bones[end]
        scale = np.linalg.norm(b-a)/.22
        rows = []
        profile = ([(-.25,.052), (-.12,.089), (.05,.101), (.23,.096), (.31,.088), (.34,.098), (.45,.091), (.48,.094)]
                   if shoulder else [(.29,.068), (.33,.070), (.39,.063), (.81,.048), (.9,.051)])
        for t, r in profile:
            angles = np.linspace(-2.1, 2.1, 25) if shoulder else np.linspace(0, 2*np.pi, 25)
            pts = ring(np.zeros(3), r*scale*ease, r*scale*ease, angles)
            center = a+(b-a)*t
            v = center+pts[:, [1,0,2]]
            if t > 0:
                v = p.contour(v, center, [bone], .023 if shoulder else .016,
                              axis=0, strength=.65)
            if shoulder:
                v[:,0] -= sign*.023*scale*np.sin(angles)**2
                v[:,1] += .008*scale*np.cos(angles)**2
            rows.append((v, {bone:1}))
        p.panel(rows, sign < 0, i, 2)


def skirt(p, length=.94, flare=.65, folds=.6, split='none', flow=0., follow=0., knee=0.):
    """Waist to ankle panels. Preserve the waist, blend lower rows into leg and spring motion."""
    h = p.bones['hips']
    leg = h[1] - p.bones['leftFoot'][1]
    start = h[1]+.107*leg
    # Angles run from the front centre toward the wearer's right.
    cuts = {'none': [0, 2*np.pi], 'left': [-.58, 2*np.pi-.58],
            'right': [.58, 2*np.pi+.58], 'both': [-.58,.58,2*np.pi-.58]}[split]
    for island, (first, last) in enumerate(zip(cuts, cuts[1:])):
        rows, bindings = [], []
        for v in np.linspace(0,1,21):
            fall = np.clip((v-.18)/.82,0,1)
            gap = .19*fall**.65 if split != 'none' else 0.
            angle = np.linspace(first+gap,last-gap,49)
            width = .141+.036*min(v/.16,1)+flare*.153*fall
            depth = .113+.013*min(v/.16,1)+flare*.13*fall
            wave = folds*fall*(.016*np.cos(10*angle+.45*v)+.009*np.sin(6*angle))
            points = np.stack([h[0]-(width+wave)*np.sin(angle),
                               start-length*leg*v+.40*wave,
                               h[2]+(depth+wave)*np.cos(angle)],1)
            if v < .16:
                points = p.contour(points, np.array([h[0],points[:,1].mean(),h[2]]),
                                   TORSO, .015, strength=1-v/.16)
            rows.append((points, {'hips':1}))
            for a in angle:
                side = 'left' if np.sin(a)<0 else 'right'
                weight = min(fall*2,1)*.68*min(1,abs(np.sin(a))*3)
                # Allocate a share of the static pelvis weight to the leg.
                # Preserve the slit edges and avoid a hard side change at the centre.
                drive = follow*min(1,fall*3)*min(1,abs(np.sin(a))*3)
                thigh = weight*(1-flow) + drive*(1-weight*(1-flow))
                spring = weight*flow*(1-drive)
                binding = {'hips':max(0.,1-thigh-spring), side+'UpperLeg':thigh}
                if flow:
                    prefix = 'spring:J_Sec_'+side[0].upper()+'_Skirt'
                    lateral = np.sin(a)**2
                    binding[prefix+'Side'] = spring*lateral
                    binding[prefix+('Front' if np.cos(a)>=0 else 'Back')] = spring*(1-lateral)
                if knee:
                    # Keep four influences by assigning the spring share to the dominant driver.
                    share = thigh*knee*np.clip((v*length-.48)/.29,0,1)
                    binding = {'hips':binding['hips'], side+'UpperLeg':thigh-share,
                               side+'LowerLeg':share}
                    if flow:
                        driver = 'Side' if lateral>.5 else ('Front' if np.cos(a)>=0 else 'Back')
                        binding[prefix+driver] = spring
                bindings.append(binding)
        p.panel(rows, False, island, len(cuts)-1)
        p.weights[-len(bindings):] = bindings


def validate(layers):
    if not isinstance(layers, dict) or not layers:
        raise ValueError("expected a nonempty garment mapping")
    for kind, config in layers.items():
        if kind not in ('shirt', 'coat', 'belt', 'plate', 'boots', 'sleeves', 'trousers', 'pauldrons', 'bracers', 'skirt'):
            raise ValueError(f"unknown pattern {kind}")
        limits = {'ease': (.9, 1.25)}
        if kind == 'trousers':
            limits['cuff'] = (.05, .34)
        elif kind == 'sleeves':
            limits = {'length': (.62, 1.), 'cuff': (.85, 1.4)}
        elif kind in ('shirt', 'coat'):
            limits.update(flare=(0, 1), collar=(0, .25), opening=(0, .85), length=(.55, 1.5))
        elif kind == 'boots':
            limits = {'shaft': (.25,1.), 'toe': (.85,1.12)}
        if kind in ('shirt', 'coat', 'sleeves'):
            limits['folds'] = (0, 1)
        special = set()
        if kind == 'boots':
            special.add('style')
            if isinstance(config, dict) and config.get('style','plain') not in ('plain','armored','heel','sandal'):
                raise ValueError('unknown boot style')
        if kind == 'trousers':
            special.add('cover_legs')
            if isinstance(config,dict) and 'cover_legs' in config and (
                    type(config['cover_legs']) is not bool or (config['cover_legs'] and
                    ('boots' not in layers or not isinstance(layers['boots'],dict) or
                     layers['boots'].get('style') == 'sandal' or layers['boots'].get('shaft',1) != 1))):
                raise ValueError('cover_legs requires closed full-height boots')
        if kind == 'skirt':
            limits = {'length':(.35,1.14), 'flare':(0,1), 'flow':(0,1), 'follow':(0,1), 'knee':(0,1), 'folds':(0,1)}
            special.add('split')
            if isinstance(config, dict) and config.get('split','none') not in ('none','both','left','right'):
                raise ValueError("unknown skirt split")
        if kind != 'boots':
            limits['fit'] = (0, 1)
        if not isinstance(config, dict) or set(config)-limits.keys()-special-{'color', 'texture'}:
            raise ValueError(f"invalid {kind} options")
        if 'texture' in config and (not isinstance(config['texture'], str) or not config['texture']):
            raise ValueError(f"{kind} texture requires an image path")
        if 'color' in config and not isinstance(config['color'], str):
            raise ValueError(f"{kind} color must be a string")
        for key, (lo, hi) in limits.items():
            x = config.get(key, lo)
            if type(x) not in (float, int) or not lo <= x <= hi:
                raise ValueError(f"{kind}.{key} must be in [{lo}, {hi}]")


def build(base, layers, folder=Path(".")):
    validate(layers)
    builder = GlbBuilder()
    if layers.get('skirt', {}).get('flow', 0):
        keys = ['spring:J_Sec_'+side+'_Skirt'+part for side in 'LR' for part in ('Front','Side','Back')]
        missing = set(keys)-base.get('springs', {}).keys()
        if missing:
            raise ValueError("skirt flow requires six VRoid skirt springs")
        base = dict(base, joints=base['joints']+keys,
                    Wj=np.concatenate([base['Wj'], [base['springs'][k] for k in keys]]))
    bones = base['joints']
    nodes = [dict(name=k, translation=t.tolist()) for k,t in zip(bones,base['Wj'][:,:3,3])]
    ibm = np.repeat(np.eye(4)[None], len(nodes), axis=0)
    ibm[:,3,:3] = -base['Wj'][:,:3,3]
    skin = dict(joints=list(range(len(nodes))), inverseBindMatrices=builder.add_accessor(
        ibm.reshape(-1,16).astype('f'), None, type_override='MAT4'))
    meshes, materials, images, textures = [], [], [], []
    fitted = {}
    for kind in ('trousers','shirt','belt','coat','plate','sleeves','boots','pauldrons','bracers','skirt'):
        if kind not in layers:
            continue
        config = layers[kind]
        p = Pattern(base)
        options = dict(config)
        p.fit = options.pop('fit', 0.)
        if p.fit and not {'P', 'W'} <= base.keys():
            raise ValueError("fit needs a weighted body surface")
        for inner in ('trousers', 'shirt', 'belt'):
            if inner in fitted and kind in ('shirt','belt','coat','plate'):
                p.under.extend(fitted[inner].sections_list)
        options.pop('cover_legs', None)
        options.pop('texture', None)
        options.pop('color', None)
        if kind in ('shirt','belt','coat','plate'):
            torso(p, kind, **options)
        elif kind in ('pauldrons', 'bracers'):
            guards(p, kind == 'pauldrons', **options)
        else:
            {'sleeves':sleeves,'trousers':trousers,'boots':boots,'skirt':skirt}[kind](p, **options)
        fitted[kind] = p
        if kind == 'trousers':
            p.sections_list = p.rises
        elif kind in ('shirt', 'belt'):
            p.sections_list = [p.sections]
    for kind, config in layers.items():
        p = fitted[kind]
        texture = config.get('texture')
        color = Image.new('RGB', (1,1), config.get('color', '#ffffff' if texture else '#647389')).getpixel((0,0))
        attrs, faces = p.arrays()
        attributes = {k:builder.add_accessor(v, ARRAY_BUFFER, with_bounds=k=='POSITION')
                      for k,v in attrs.items()}
        prim = dict(attributes=attributes, indices=builder.add_accessor(faces.ravel(), ELEMENT_ARRAY_BUFFER),
                    material=len(materials))
        name = 'garment_'+kind
        nodes.append(dict(name=name, mesh=len(meshes), skin=0))
        meshes.append(dict(name=name, primitives=[prim]))
        rgb = np.array(color)/255
        linear = np.where(rgb<=.04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)
        materials.append(dict(name=name+'_CLOTH', doubleSided=True, pbrMetallicRoughness=dict(
            baseColorFactor=[*linear.tolist(),1], metallicFactor=0)))
        if texture:
            buf = io.BytesIO()
            with Image.open(folder/texture) as im:
                im.convert('RGB').save(buf, format='PNG')
            images.append(dict(bufferView=builder.add_bytes(buf.getvalue()), mimeType='image/png', name=name))
            textures.append(dict(source=len(images)-1))
            materials[-1]['pbrMetallicRoughness']['baseColorTexture'] = dict(index=len(textures)-1)
    extra = dict(images=images, textures=textures) if images else {}
    if layers.get('trousers',{}).get('cover_legs'):
        extra['extras'] = {'lumina_covered_legs':True}
    return builder.finish(dict(**extra, asset=dict(version='2.0'), scene=0,
                               scenes=[dict(nodes=list(range(len(nodes))))], nodes=nodes,
                               meshes=meshes, skins=[skin], materials=materials))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base')
    parser.add_argument('pattern', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    args.out.write_bytes(build(load_base(args.base), yaml.safe_load(args.pattern.read_text()), args.pattern.parent))
