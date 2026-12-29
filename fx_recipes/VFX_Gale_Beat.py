# SPDX-License-Identifier: MPL-2.0
"""VFX_Gale_Beat: the wingbeat itself. The held air is thrown forward along +Z: a wall of pressure, sheets of wind from both wings, feathers left behind."""
from vfxkit.primitives import *

def recipe():
 ice=(232,255,250,255); teal=(58,226,204,250); deep=(6,70,88,220); amber=(255,184,92,250); cream=(250,232,196,255); rust=(176,92,58,255)
 layers=[flash('Release',ice,.8,life=3,delay=1),
  tilted_ring('Pressure',(190,255,240,190),1.9,life=15,delay=1,tilt=(0,24,0),thickness=.16),
  distortion_ring('Push',2.1,life=14,delay=0,strength=1.1)]
 for s,color in ((1,teal),(-1,amber)):                       # one sheet from each wing, sweeping from behind to the front
  at=dict(tilt=(78,0,16*s),sweep=(20,175) if s>0 else (340,185),position=[0,.15+.12*s,.1])
  layers+=[slash_arc('Sheet dark %d'%s,deep,1.62,width=.72,life=18,delay=1,blend='Blend',culling='Double',**at),
   slash_arc('Sheet %d'%s,color,1.60,width=.50,life=15,delay=1,culling='Double',emissive=1.4,flow=-.05,**at),
   slash_arc('Sheet edge %d'%s,ice,1.62,width=.11,life=11,delay=1,culling='Double',emissive=2.2,**at)]
 layers+=[
  sprite('Racing air','T_Spark01',ice,color_end=teal,count=22,life=[9,17],delay=1,billboard='DirectionalBillboard',position=[[-.9,.9],[-.7,.9],[-.5,.3]],
   velocity=[[-.004,.004],[-.008,.008],[.12,.24]],scale_start=[.05,.7,1],scale_end=[.02,1.6,1],fade_in=0,fade_out=6,emissive=1.8),
  sprite('Feathers','T_Feather01',cream,color_end=rust,count=11,life=[34,58],delay=2,interval=1,blend='Blend',rotation=[0,0,[-180,180]],spin=[0,0,[-5,5]],
   scale_start=[.27,.27,1],scale_end=[.23,.23,1],position=[[-.8,.8],[-.2,.8],[-.5,0]],velocity=[[-.012,.012],[-.004,.018],[.004,.040]],
   forces=[dict(type='Gravity',gravity=[0,-.0005,0]),dict(type='Turbulence',power=.0022,scale=4)],fade_in=1,fade_out=12)]
 return effect('Gale_Beat','Gale Beat','element','wind',1.35,layers,attach='body',peak=.05,impact=.5,light=(.7,1,.94),delivery=SELF,
  design='A wingbeat throws a wall of air forward, two sheets of wind and a scatter of feathers.')
