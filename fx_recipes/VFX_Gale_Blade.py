# SPDX-License-Identifier: MPL-2.0
"""VFX_Gale_Blade: a blade of wind in flight along +Z. It opens as it flies, drags torn threads of air after it and bends what lies behind it.
Placed with `travel`; `recolor` or `color` tells two of them apart, `rotation_deg` z leans it."""
from vfxkit.primitives import *

def recipe():
 ice=(236,255,250,255); teal=(56,224,206,250); deep=(6,66,86,225)
 opens=dict(size_curve=[[0,.38],[25,.86],[60,1.12],[100,1.30]],culling='Double',sweep=(6,174),angle_easing=None)
 opens.pop('angle_easing')
 blades=[]
 def arc(name,color,r,w,life,back,**kw):
  a=slash_arc(name,color,r,width=w,life=life,position=[back+.72,0,0],**{**opens,**kw}); a['ring']={**a['ring'],'angle_fade':[62,62],'angle_start':[6,10],'angle_end':[130,174],'inner':[r-w,0]}
  a['cutoff']=dict(start=0,end=.22,easing='EaseInCubic'); a['fade_out']=6; return a
 blades+=[arc('Dark back',deep,1.00,.44,46,.03,blend='Blend'),
  arc('Air',teal,1.00,.30,44,0,emissive=1.15,flow=-.05,blend='Blend'),
  arc('Glow',(56,224,206,150),1.02,.42,44,0,flow=-.05,emissive=1.2),
  arc('Edge',ice,1.01,.075,44,0,emissive=2.4),
  arc('Bent light',WHITE,1.05,.55,44,0,texture='T_DistortHaze01',material='BackDistortion',distortion=.6)]
 # the body is one solid sheet, bright at its cutting edge and gone at its back: a texture alone leaves it threadbare
 solid=arc('Sheet',teal,1.00,.34,44,0,blend='Blend',emissive=1.0); [solid.pop(k) for k in ('texture','alpha_texture','cutoff','alpha_scroll') if k in solid]
 solid['ring']={**solid['ring'],'center_ratio':.72,'outer_color':[190,255,244,245],'center_color':[56,214,200,225],'inner_color':[10,96,120,0],'angle_fade':[70,70]}
 blades.insert(1,solid)
 for k in range(4):                                          # echoes that fall behind: the eye reads them as speed
  blades.append(arc('Echo %d'%k,(ice,teal)[k%2],.96-.10*k,.05-.006*k,30-2*k,.20+.20*k,delay=2+2*k,emissive=1.7-.25*k))
 trail=[
  sustain(sprite('Threads','T_Spark01',ice,color_end=teal,life=[9,15],billboard='DirectionalBillboard',position=[0,[-.85,.85],[-.35,.15]],
   velocity=[0,[-.003,.003],[-.050,-.020]],scale_start=[.035,.75,1],scale_end=[.012,1.2,1],fade_in=1,fade_out=6,emissive=1.6),1)|dict(inherit=TRAIL),
  sustain(wisps('Torn air',teal,.42,count=1,width=.10,sweep=(0,200),life=(14,22),size=(.6,1.2),position=[0,[-.6,.6],-.25]),2)|dict(inherit=TRAIL)]
 return effect('Gale_Blade','Gale Blade','projectile','wind',.8,swing(blades,90)+trail,attach='projectile',flight=.42,light=(.6,1,.92),delivery=dict(kind='projectile'),
  design='A crescent of wind that opens as it flies and drags threads of air behind it.')
