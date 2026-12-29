# SPDX-License-Identifier: MPL-2.0
"""VFX_Gale_Impact: two blades of wind meet in one body and the gale behind them arrives. +Z is the way the wind blows.
First the cut (six frames), then the push, then a whirl that climbs round the one who was hit; no white ball that hides it all."""
from vfxkit.primitives import *

def recipe():
 ice=(236,255,250,255); teal=(56,224,206,255); deep=(6,62,82,235); amber=(255,184,92,255); cream=(250,232,196,255); rust=(176,92,58,255); dust=(212,194,176,175)
 layers=[]
 for k,(angle,color,late) in enumerate(((42,teal,0),(-42,amber,1))):
  layers+=[slice_line('Dark %d'%k,deep,3.3,width=.62,angle=angle,life=17,delay=late,blend='Blend'),
   slice_line('Cut %d'%k,color,3.2,width=.34,angle=angle,life=14,delay=late,emissive=1.7),
   slice_line('Edge %d'%k,ice,3.0,width=.10,angle=angle,life=11,delay=late,emissive=2.3)]
 layers+=[flash('Bite',ice,.95,life=3),
  distortion_ring('Shove',2.6,life=16,delay=2,strength=1.3),
  shock_ring('Floor wave',(222,246,236,120),1.7,life=18,delay=3,thickness=.13,ground=True,position=[0,-1.18,0])]
 # the whirl: it climbs, widens and tears
 for k,(y,r,lag) in enumerate(((-1.05,.62,2),(-.62,.74,3),(-.15,.86,5),(.34,1.0,7),(.82,1.16,9))):
  a=(k*83)%360; at=dict(sweep=(a,a+300),tilt=(82-4*(k%3),0,6*(k%2)-3),position=[0,y,.12],culling='Double')
  body=[slash_arc('Whirl dark %d'%k,deep,r,width=.30,life=34-k,delay=lag,blend='Blend',**at),
   slash_arc('Whirl %d'%k,amber if k==2 else teal,r,width=.21,life=31-k,delay=lag,emissive=1.35,flow=-.05,**at),
   slash_arc('Whirl edge %d'%k,ice,r*1.01,width=.06,life=25-k,delay=lag,emissive=2.1,**at)]
  for l,w in zip(body,(.30,.21,.055)):                       # a band keeps its width; it tears, it does not thin out
   l['ring']={**l['ring'],'inner':[r-w,0],'angle_fade':[50,30]}; l['cutoff']=dict(start=0,end=.6,easing='EaseInCubic')
  sheet=dict(body[1],name='Whirl sheet %d'%k,blend='Blend',emissive=1.0); [sheet.pop(x) for x in ('texture','alpha_texture','cutoff','alpha_scroll')]
  full=(255,186,96) if k==2 else (56,214,200)
  sheet['ring']={**sheet['ring'],'center_ratio':.7,'outer_color':[226,255,248,215],'center_color':[*full,185],'inner_color':[*((120,60,20) if k==2 else (10,96,120)),0]}; sheet['fade_out']=15
  layers+=[body[0],sheet,*body[1:]]
 layers+=[
  sprite('Blown through','T_Spark01',ice,color_end=teal,count=30,life=[10,20],billboard='DirectionalBillboard',position=[[-.45,.45],[-.8,.7],[-.3,.3]],delay=1,
   velocity=[[-.030,.030],[-.022,.034],[.09,.24]],scale_start=[.05,.6,1],scale_end=[.02,1.5,1],fade_in=0,fade_out=7,emissive=1.9),
  sprite('Feathers','T_Feather01',cream,color_end=rust,count=14,life=[38,66],delay=3,interval=1,blend='Blend',rotation=[0,0,[-180,180]],spin=[0,0,[-6,6]],
   scale_start=[.27,.27,1],scale_end=[.23,.23,1],position=[[-.5,.5],[-.7,.6],[-.2,.3]],velocity=[[-.020,.020],[.004,.036],[-.004,.040]],
   forces=[dict(type='Gravity',gravity=[0,-.0006,0]),dict(type='Turbulence',power=.0024,scale=4)],fade_in=1,fade_out=14),
  smoke('Blown dust',dust,count=16,size=(.30,.62),grow=2.1,life=(26,46),delay=3,rise=.0007,radius=(0,.35),position=[0,-1.1,.1])|dict(velocity=[[-.030,.030],[.002,.018],[.006,.062]])]
 return effect('Gale_Impact','Gale Impact','element','wind',1.5,layers,peak=.03,impact=1.0,light=(.7,1,.94),delivery=TARGETED,
  design='Two wind blades cross in the target, the gust shoves it back and a torn whirl climbs round it with dust and feathers.')
