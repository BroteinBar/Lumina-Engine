# SPDX-License-Identifier: MPL-2.0
"""VFX_Fault_Break: the crack from the first blow answers the second one. It runs on under the target and the floor on both sides of it heaves: broad stones tip up, hang, and fall back.
+X is away from him. Broad stones, not spikes: paving that breaks along a line. (They close to a blunt point: a flat cylinder has no lid and looks like wire.)"""
from vfxkit.primitives import *
import math

def recipe():
 pale=(255,246,218,255); brass=(255,184,80,255); ember=(255,112,30,255); rock=(132,126,122,255); dark=(40,34,34,255)
 layers=[
  decal('Fault','T_Crack01',(26,22,22,255),4.0,life=92,blend='Blend',position=[.3,.05,0],fade_out=30),
  decal('Light','T_Crack01',brass,3.9,life=24,position=[.3,.06,0],fade_out=17),
  decal('Glow left in it','T_Crack01',ember,3.85,life=64,delay=8,position=[.3,.055,0],fade_out=40),
  shock_ring('Ground wave',(240,222,186,220),3.2,life=17,delay=1,thickness=.24,ground=True,position=[.2,.08,0]),
  distortion_ring('Pressure',2.6,life=13,strength=1.0,ground=True,position=[.2,.12,0])]
 for k in range(8):                                          # in pairs along the line, further and later
  side=1 if k%2 else -1; far=k//2; tone=(148,140,132,255) if k%3 else (124,118,118,255); t=1+far*3
  layers.append(mesh('Slab %d'%k,'Cylinder',tone,62-3*far,radius=.23+.05*(k%3),radius2=.03,depth=.20+.05*(k%3),sides=5,rings=2,texture='T_NoiseTile01',culling='Double',falloff=dict(begin=[255,250,240,255],end=[58,54,60,255],pow=1.3,blend='Mul'),delay=t,blend='Blend',
   position=[-.75+.55*far+.12*side,.03,side*(.34+.10*far)],rotation=[side*(38+7*k%23),17*k,-14+9*(k%4)],scale_curve=[[0,.05],[7,1.10],[13,1],[58,.96],[100,.05]],fade_in=0,fade_out=8,emissive=1.0,z_test=True))
 layers+=[
  debris('Flags',20,[[-1.2,2.2],[.5,2.1],[-1.3,1.3]],color=rock,size=(.09,.26),life=(32,54),gravity=.0062,floor=.05,delay=1),
  debris('Grit',14,[[-1.0,1.8],[.3,1.4],[-1.2,1.2]],color=dark,size=(.05,.12),life=(24,40),gravity=.006,floor=.04,delay=2),
  smoke('Dust ring',(208,190,158,150),count=12,size=(.36,.74),grow=1.8,life=(26,44),delay=2,speed=(.022,.056),rise=.0003,radius=(.4,1.0),position=[.2,.16,0]),
  smoke('Dust along it',(184,168,140,120),count=6,size=(.45,.8),grow=1.8,life=(30,48),delay=4,interval=1,speed=(.006,.018),rise=.0009,radius=(.1,.8),position=[.5,.30,0])]
 return effect('Fault_Break','Fault Break','element','physical',1.6,layers,attach='ground',peak=.03,impact=1.0,light=(1,.82,.5),delivery=TARGETED,
  design='The crack runs on under the target; broad paving slabs tip up along it and fall back in dust.')
