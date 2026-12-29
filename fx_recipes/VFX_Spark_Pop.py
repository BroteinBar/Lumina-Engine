# SPDX-License-Identifier: MPL-2.0
"""VFX_Spark_Pop: it was not a dud. A firework going off far too close."""
from vfxkit.primitives import *

def recipe():
 white=(255,252,232,255); gold=(255,192,64,255); orange=(255,112,24,255); pink=(255,72,120,255); red=(206,28,30,255)
 return effect('Spark_Pop','Spark Pop','element','fire',1.6,[
  shadow('Dark backing',(44,10,24,165),4.2,life=20,delay=2),
  flash('Bang',white,3.6,life=4,delay=0),
  glow('Bloom',(255,150,60,170),4.4,life=14,delay=1),
  shock_ring('Shock ring',(255,190,120,150),1.7,life=11,delay=1,thickness=.16),
  # the flower: long streaks that burst fast, hang, and droop like a chrysanthemum shell
  radial_sparks('Gold flower',30,(255,226,140,255),color_end=gold,distance=(1.5,2.3),life=(34,48),length=(.35,.8),width=.055,delay=1,gravity=.0009),
  radial_sparks('Pink flower',26,(255,190,205,255),color_end=pink,distance=(.8,1.5),life=(28,40),length=(.25,.55),width=.05,delay=5,gravity=.0008),
  radial_sparks('Ember flower',18,orange,color_end=red,distance=(1.9,2.8),life=(26,38),length=(.2,.5),width=.04,delay=2,gravity=.0011),
  billow('Fire puff',[(0,(255,236,170,255)),(14,(255,160,56,255)),(42,(240,76,28,250)),(74,(150,26,34,215)),(100,(40,14,24,0))],size=[.8,1.4],life=[18,26],count=6,delay=1,interval=1,blend='Blend',
   spawn=dict(shape='Sphere',radius=[.05,.5],rotate=False),velocity=[[-.012,.012],[-.004,.014],0],spin=[0,0,[-1.,1.]],
   alpha_texture='T_NoiseTile01',cutoff=dict(start=0,end=.95,easing='EaseInQuadratic'),edge=dict(color=[255,130,40,255],threshold=.07,scaling=2)),
  *[sparkle('Crackle %d'%k,c,s,count=n,life=10,delay=d)|dict(position=[[-1.7,1.7],[-1.0,1.5],[-.2,.3]]) for k,(c,s,n,d) in enumerate(((white,.5,5,14),(gold,.42,6,20),(pink,.40,6,26),(white,.34,6,33),(gold,.30,5,40)))],
  motes('Falling glitter',30,gold,color_end=pink,size=(.03,.075),life=(44,72),distance=(.8,2.4),delay=8,rise=-.0006,radius=(.2,1.2)),
  smoke('Party smoke',(120,92,108,175),count=5,size=(.5,.85),grow=2.0,life=(38,50),delay=12,radius=(.2,.9),speed=(.002,.008),rise=.0007),
 ],attach='body',peak=.02,impact=1,light=(1,.65,.35),delivery=TARGETED,design='A white bang, a gold and pink chrysanthemum of streaks that hang and droop, crackling glints and falling glitter.')
