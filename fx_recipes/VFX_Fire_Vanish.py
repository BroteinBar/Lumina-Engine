# SPDX-License-Identifier: MPL-2.0
"""VFX_Fire_Vanish: the puff of fire a body leaves when it gutters out like a candle, or is lit again."""
from vfxkit.primitives import *

def recipe():
 hot=(255,226,150,255); orange=(255,122,24,255); red=(196,34,8,255)
 return effect('Fire_Vanish','Fire Vanish','element','fire',.75,[
  # one tall, narrow licking flame: alpha-blended reds under it, so it reads on a bright sky
  billow('Flame body',[(0,(255,170,70,0)),(8,(255,150,50,255)),(35,(226,58,12,250)),(70,(120,20,8,200)),(100,(30,8,6,0))],size=[.8,1.25],life=[16,22],count=8,delay=0,interval=1,blend='Blend',
   spawn=dict(shape='Circle',radius=[.02,.22],rotate=False),position=[0,[.25,1.25],0],velocity=[[-.003,.003],[.014,.040],0],spin=[0,0,[-.9,.9]],
   alpha_texture='T_NoiseTile01',cutoff=dict(start=.05,end=.95,easing='EaseInQuadratic'),alpha_scroll=[.01,-.03],edge=dict(color=[255,120,24,255],threshold=.08,scaling=2)),
  flame('Tongues',orange,(150,16,4,0),size=[.8,1.3],size_end=[.2,.35],count=8,delay=0,interval=1,life=[13,19],
   spawn=dict(shape='Circle',radius=[.05,.3],division=6,order='Random',rotate=False),position=[0,[.1,.8],0],velocity=[0,[.018,.040],0],fade_in=1,fade_out=8),
  glow('Heat',(255,96,20,120),1.7,life=9,delay=0,position=[0,.9,0]),
  motes('Embers',22,orange,color_end=(210,24,0,255),life=(22,40),distance=(.3,1.3),delay=1,rise=.0012,radius=(.05,.45)),
  radial_sparks('Sparks',7,hot,color_end=red,distance=(.6,1.3),life=(9,14),length=(.18,.36),width=.035,delay=1,gravity=.0010),
  smoke('Wick smoke',(58,46,46,150),count=3,size=(.35,.55),grow=1.9,life=(24,32),delay=8,radius=(.02,.15),speed=(.002,.008),rise=.0010),
 ],attach='ground',peak=.03,impact=.1,light=(1,.5,.2),delivery=SELF,design='A narrow flame gulps upward where the body was, breaks into tongues and embers, and leaves a thread of candle smoke.')
