# SPDX-License-Identifier: MPL-2.0
"""VFX_Wind_Cross: the last blow. Two cuts cross and stay in the air as an X for a breath; then the gust that belongs to them arrives."""
from vfxkit.primitives import *

def recipe():
 ice=(232,255,250,255); teal=(58,226,200,255); deep=(6,66,80,235); orange=(255,146,52,255); dust=(206,190,168,170)
 layers=[]
 for k,(angle,late) in enumerate(((52,0),(-52,3))):
  layers+=[slice_line('Dark %d'%k,deep,3.5,width=.34,angle=angle,life=36,delay=late,blend='Blend'),
   slice_line('Teal %d'%k,teal,3.3,width=.19,angle=angle,life=32,delay=late,emissive=1.6),
   slice_line('Ice %d'%k,ice,3.1,width=.07,angle=angle,life=28,delay=late,emissive=2.2)]
 layers+=[flash('Contact',WHITE,1.5,life=4,delay=3),
  shock_ring('Gust',(150,246,228,110),1.25,life=11,delay=5,thickness=.07),
  radial_sparks('Steel',20,orange,color_end=(255,80,16,255),distance=(1.0,2.8),life=(12,24),length=(.25,.65),width=.04,delay=4,gravity=.0010),
  wisps('Threads',teal,1.5,count=9,width=.10,sweep=(0,140),life=(18,34),delay=5,interval=1),
  smoke('Dust',dust,count=10,size=(.35,.7),grow=1.9,life=(26,44),delay=6,speed=(.010,.030),rise=.0010,radius=(.2,.8),position=[0,-.95,0])]
 return effect('Wind_Cross','Wind Cross','slash','wind',1.2,layers,peak=.12,impact=1.0,light=(.6,1,.92),delivery=MELEE,
  design='Two cuts cross into an X that hangs in the air, a gust bursts out of it and lifts dust and sparks.')
