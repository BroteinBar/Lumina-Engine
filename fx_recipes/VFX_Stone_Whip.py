# SPDX-License-Identifier: MPL-2.0
"""VFX_Stone_Whip: a tail as heavy as a tree comes round. It is played at the middle of the body, a moment before the blow: a wide flat arc runs over the ground from behind him,
round the far side and out in front (+X). What bursts where it arrives is VFX_Stone_Bite, played on the one who is hit."""
from vfxkit.primitives import *
import math

def recipe():
 pale=(255,250,232,255); moss=(140,204,88,235); slate=(40,42,56,235); sand=(206,186,150,190)
 flat=(90,0,0); sweep=(100,322)                             # seen from below: behind him is 90, the far side 180, in front 270. An arc only runs toward larger angles
 layers=[]
 for name,color,r,w,life,blend,y in (('Slate',slate,1.95,.40,24,'Blend',.30),('Moss',moss,1.92,.30,19,'Add',.33),('Edge',pale,1.90,.13,14,'Add',.36)):
  layers.append(slash_arc(name,color,r,width=w,sweep=sweep,life=life,delay=0,tilt=flat,blend=blend,position=[0,y,0],culling='Double',billboard='Fixed',emissive=1.4 if blend=='Add' else 1.0))
 for k in range(9):                                          # dust torn off the ground along the way, in the order the tail passes
  a=math.radians(78-206*k/8); x,z=-1.75*math.sin(a),-1.75*math.cos(a)
  layers.append(smoke('Trail %d'%k,sand,count=2,size=(.30,.55),grow=1.8,life=(20,34),delay=1+k,speed=(.004,.014),rise=.0005,radius=(0,.15),position=[x,.12,z]))
 return effect('Stone_Whip','Stone Whip','element','physical',1.1,layers,attach='caster_ground',peak=.15,impact=1.0,light=(1,.95,.8),delivery=MELEE,
  design='A wide flat arc of pale light and dust runs round over the ground after the tail.')
