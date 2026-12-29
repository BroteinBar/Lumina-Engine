# SPDX-License-Identifier: MPL-2.0
"""VFX_Spark_Flick: a wand tip lets go of one spark. As little as a match being struck."""
from vfxkit.primitives import *

def recipe():
 hot=(255,244,200,255); gold=(255,190,70,255); pink=(255,90,120,255)
 return effect('Spark_Flick','Spark Flick','hit','fire',.5,[
  sparkle('Twinkle',hot,.42,count=1,life=12,delay=0),
  glow('Tip glow',(255,150,50,150),.5,life=10),
  radial_sparks('Strike sparks',7,hot,color_end=(255,90,20,255),distance=(.15,.45),life=(8,14),length=(.08,.18),width=.02,delay=0,gravity=.0012),
  motes('Glitter',6,gold,color_end=pink,size=(.02,.045),life=(12,22),distance=(.05,.25),delay=1,rise=.0002,radius=(0,.05)),
 ],peak=.02,impact=.05,light=(1,.7,.3),delivery=SELF,design='One small twinkle at the wand tip with a few match sparks.')
