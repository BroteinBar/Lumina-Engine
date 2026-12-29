# SPDX-License-Identifier: MPL-2.0
"""VFX_Fire_Ignite: the snap of the fingers. Every seam goes up at once in a tall twisting blaze."""
from vfxkit.primitives import *

def recipe():
 white=(255,248,220,255); yellow=(255,204,92,255); orange=(255,118,22,255); red=(200,34,8,255); G=-.95
 lines=[slice_line('Seam flare %d'%k,(255,226,150,255),2.3,width=.05,life=9,delay=2,angle=a,emissive=1.6) for k,a in enumerate((38,-32,86))]
 return effect('Fire_Ignite','Fire Ignite','element','fire',1.35,[
  shadow('Dark backing',(40,8,6,170),3.0,life=20,delay=3),
  *lines,
  flash('Snap',white,2.6,life=3,delay=3),
  wisps('Ground lick',(255,150,50,230),1.25,count=2,width=.4,sweep=(190,330),life=16,delay=5,tilt=(-90,0,0),size=1,position=[0,G+.05,0],flow=-.05),
  # the smoke is drawn first, so the fire burns in front of it
  billow('Smoke',[(0,(90,70,64,0)),(25,(84,66,62,215)),(65,(64,54,56,180)),(100,(44,40,46,0))],size=[1.0,1.9],life=[38,48],count=4,delay=14,interval=2,blend='Blend',
   flipbook=dict(x=4,y=4,frame_length=4,loop='Once'),spawn=dict(shape='Circle',radius=[.05,.4],rotate=False),position=[0,.5,0],velocity=[[-.003,.003],[.018,.034],0],spin=[0,0,[-.5,.5]],fade_out=10),
  billow('Blaze',[(0,(255,232,160,255)),(12,(255,160,48,255)),(40,(238,70,12,255)),(72,(150,26,8,225)),(100,(40,10,8,0))],size=[.85,1.45],life=[22,34],count=11,delay=4,interval=1,blend='Blend',
   spawn=dict(shape='Circle',radius=[.05,.45],rotate=False),position=[0,[-.75,.1],0],velocity=[[-.004,.004],[.030,.072],0],spin=[0,0,[-1.,1.]],
   alpha_texture='T_NoiseTile01',cutoff=dict(start=0,end=.9,easing='EaseInQuadratic'),alpha_scroll=[.015,-.02],edge=dict(color=[255,120,20,255],threshold=.07,scaling=2)),
  flame('Tall tongues',yellow,(180,20,4,0),size=[1.0,1.7],size_end=[.3,.5],count=7,delay=5,interval=2,life=[18,26],
   spawn=dict(shape='Circle',radius=[.15,.6],division=7,order='Random',rotate=False),position=[0,G,0],velocity=[0,[.012,.03],0],fade_in=1,fade_out=10),
  *spark_burst('Sparks',18,white,(255,64,0,255),distance=(1.0,2.6),life=(14,30),length=(.3,.8),delay=4,gravity=.0011,floor=.02),
  motes('Rising embers',30,orange,color_end=(214,22,0,255),life=(34,62),distance=(.4,1.9),delay=6,rise=.0010,radius=(.1,.8)),
  heat_haze('Heat haze',2.6,life=44,delay=6,strength=.4),
 ],attach='body',peak=.07,impact=.8,light=(1,.55,.2),delivery=TARGETED,design='Three seams flare white, then a tall twisting blaze climbs the target, breaks into tongues, embers and dark smoke.')
