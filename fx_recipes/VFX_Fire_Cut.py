# SPDX-License-Identifier: MPL-2.0
"""VFX_Fire_Cut: one dagger cut that trails fire. Thin, fast and saturated: three of them follow each other."""
from vfxkit.primitives import *

def recipe():
 hot=(255,206,104,255); orange=(255,96,12,255); red=(196,26,6,225)
 blade=slash_set((red,orange,hot),roll=0,radius=1.05,sweep=(118,262),life=13,offset=(0,0,.25))
 return effect('Fire_Cut','Fire Cut','slash','fire',.8,[
  # a dark, slightly larger crescent under the glow keeps the shape on a bright background
  *swing([slash_arc('Char edge',(70,8,6,235),1.10,sweep=(118,262),life=17,delay=1,width=.34,blend='Blend')],yaw=-24),
  *swing(blade,yaw=-24),
  billow('Fire curling off',[(0,(255,196,96,255)),(18,(255,112,20,255)),(50,(206,38,8,235)),(100,(50,10,6,0))],size=[.32,.62],life=[14,22],count=7,delay=3,interval=1,blend='Blend',
   position=[[-.85,.55],[-.7,.55],[.1,.3]],velocity=[[-.004,.004],[.010,.026],0],spin=[0,0,[-1.2,1.2]],
   alpha_texture='T_NoiseTile01',cutoff=dict(start=.05,end=.95,easing='EaseInQuadratic'),edge=dict(color=[255,120,24,255],threshold=.08,scaling=2)),
  flash('Bite',WHITE,.95,life=3,delay=2),
  radial_sparks('Sparks',12,hot,color_end=(255,60,6,255),distance=(.6,1.8),life=(9,18),length=(.22,.5),width=.04,delay=2,gravity=.0010),
  motes('Embers',10,orange,color_end=(200,20,0,255),life=(22,38),distance=(.2,1.0),delay=4,rise=.0009,radius=(.2,.7)),
 ],peak=.05,impact=.35,light=(1,.55,.2),delivery=MELEE,design='A thin white-hot crescent with a char-dark edge; fire curls off it and lifts away in embers.')
