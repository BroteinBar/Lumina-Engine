# SPDX-License-Identifier: MPL-2.0
"""VFX_Gale_Gather: the air is drawn in before a wingbeat. Torn strands of wind close round the body again and again, each tighter than the last."""
from vfxkit.primitives import *

def recipe():
 ice=(226,255,248,255); teal=(64,222,204,230); deep=(8,74,92,190); gold=(255,206,128,220)
 layers=[]
 for k in range(6):                                          # one breath after another, from far out to the breast
  color=(teal,gold,ice)[k%3]; far=1.75-.10*k
  layers.append(wisps('Drawn in %d'%k,color,far,count=5,width=.24 if k%3 else .32,broken=.02,sweep=(0,150+12*k),life=(20,28),delay=k*6,interval=1,
   tilt=((62,118),(0,360),(-24,24)),size=1.0,size_curve=[[0,1.15],[60,.62],[100,.28]],position=[0,[-.55,.75],0]))
  layers.append(slash_arc('Dark strand %d'%k,deep,far*.92,width=.20,sweep=(50*k,50*k+250),life=24,delay=k*6,tilt=(80-5*(k%3),0,8*(k%2)-4),blend='Blend',
   position=[0,-.35+.22*k,0],size_curve=[[0,1.1],[100,.35]],culling='Double'))
 layers+=[
  glow('Held breath',(80,226,206,90),1.5,life=16,delay=30),
  motes('Down',16,(255,240,210,255),color_end=(255,206,140,255),size=(.03,.07),life=(22,34),distance=(-1.3,-.5),radius=(1.2,1.7),delay=2,interval=2)]
 return effect('Gale_Gather','Gale Gather','element','wind',1.1,layers,attach='body',peak=.5,impact=.1,light=(.6,1,.92),delivery=SELF,
  design='Torn strands of wind close round a winged body, tighter with every breath.')
