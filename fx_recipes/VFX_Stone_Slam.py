# SPDX-License-Identifier: MPL-2.0
"""VFX_Stone_Slam: something very heavy comes down. The ground cracks, stone spikes break out of it in a fan toward +X, stand a moment and crumble."""
from vfxkit.primitives import *
import math

def recipe():
 pale=(255,246,218,255); sand=(214,190,146,255); rock=(124,120,122,255); dark=(58,56,64,255); moss=(150,214,92,255)
 layers=[
  shadow('Dark ground',(30,28,34,210),4.6,life=16,delay=0,billboard='Fixed',rotation=[-90,0,0],position=[.5,.04,0]),
  decal('Crack','T_Crack01',(40,34,34,255),4.6,life=88,blend='Blend',position=[.6,.05,0],fade_out=30),
  decal('Light in the crack','T_Crack01',moss,4.5,life=22,delay=1,position=[.6,.06,0],fade_out=16),
  flash('Impact',pale,3.4,life=4,position=[.5,.25,0]),
  shock_ring('Ground wave',(238,222,186,235),3.6,life=15,delay=1,thickness=.30,ground=True,position=[.4,.08,0]),
  shock_ring('Second wave',(196,176,140,170),5.0,life=22,delay=4,thickness=.16,ground=True,position=[.4,.08,0]),
  distortion_ring('Pressure',2.8,life=13,delay=0,strength=1.0,ground=True,position=[.4,.12,0])]
 for k in range(9):                                          # nearest first, the furthest ones largest: it runs away from him
  a=math.radians(-58+116*((k*4)%9)/8); r=.75+.17*k; tall=(.42+.09*k)*(1.0 if k%2 else .78); t=2+int(k*.9)
  wide=.13+.022*k; tone=(150,140,132,255) if k%3 else (126,120,124,255)
  common=dict(delay=t,blend='Blend',position=[.2+r*math.cos(a),0,r*math.sin(a)*.62],rotation=[math.degrees(math.sin(a))*.35,17*k,-20-1.5*k],
   scale_curve=[[0,.05],[9,1.12],[16,1],[74,1],[100,.30]],fade_in=0,fade_out=8,emissive=1.0,z_test=True)
  # rock, not ice: matte, five-sided, dark where it turns away; the light side is a second, thinner wedge of the same stone
  layers.append(mesh('Rock %d'%k,'Cylinder',tone,46-k,radius=wide,radius2=wide*.10,depth=tall,sides=5,rings=2,texture='T_NoiseTile01',culling='Double',
   falloff=dict(begin=[255,250,240,255],end=[58,54,66,255],pow=1.3,blend='Mul'),**common))
 layers+=[
  debris('Chunks',18,[[-.4,3.0],[.5,2.4],[-1.3,1.3]],color=rock[:3]+(255,),size=(.10,.30),life=(34,58),gravity=.0062,floor=.05,delay=1),
  debris('Clods',14,[[-1.0,2.2],[.3,1.5],[-1.4,1.4]],color=dark[:3]+(255,),size=(.06,.16),life=(26,44),gravity=.006,floor=.05,delay=2),
  *spark_burst('Chips',18,pale,(150,176,96,255),distance=(1.0,3.2),life=(9,20),length=(.25,.7),delay=1,gravity=.0022,floor=.04),
  smoke('Dust ring',(206,186,150,165),count=12,size=(.40,.80),grow=1.8,life=(24,42),delay=2,speed=(.022,.060),rise=.0003,radius=(.5,1.1),position=[.4,.18,0]),
  smoke('Dust plume',(178,160,132,135),count=5,size=(.5,.9),grow=1.8,life=(30,48),delay=5,interval=1,speed=(.006,.020),rise=.0010,radius=(.1,.8),position=[.9,.35,0])]
 return effect('Stone_Slam','Stone Slam','element','physical',1.6,layers,attach='ground',peak=.03,impact=1.0,light=(1,.9,.7),delivery=TARGETED,
  design='The ground cracks under a heavy landing; stone spikes run out of it in a fan, stand, and crumble in dust.')
