# SPDX-License-Identifier: MPL-2.0
"""VFX_Fire_Wound: the glowing line a cut leaves on its target, waiting to be lit."""
from vfxkit.primitives import *

def recipe():
 return effect('Fire_Wound','Fire Wound','status','fire',1.3,[
  slice_line('Char',(60,8,6,235),1.05,width=.115,life=56,delay=0,blend='Blend',fade_out=8),
  slice_line('Seam',(255,104,18,255),.98,width=.062,life=56,delay=0,fade_out=6,emissive=1.6),
  slice_line('Core',(255,236,180,255),.9,width=.026,life=56,delay=0,fade_out=4,emissive=1.8),
  motes('Drip embers',9,(255,120,24,255),color_end=(190,20,0,255),life=(18,30),distance=(.05,.35),delay=3,rise=.0006,radius=(.05,.4))|dict(interval=5),
 ],peak=.02,impact=0,light=(1,.5,.2),delivery=TARGETED,design='A thin glowing seam with a charred border that smoulders and sheds embers.')
