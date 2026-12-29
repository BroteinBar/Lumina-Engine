# SPDX-License-Identifier: MPL-2.0
"""VFX_Spark_Mote: the spark itself, bobbing through the air like a firefly and dropping glitter."""
from vfxkit.primitives import *

def recipe():
 hot=(255,248,214,255); gold=(255,186,64,255); pink=(255,96,128,255)
 return effect('Spark_Mote','Spark Mote','projectile','fire',1.6,[
  held(glow('Warm halo',(255,120,30,120),.55,life=8),4),
  held(glow('Heart',(255,232,170,255),.17,life=6),3),
  sustain(sparkle('Glint',hot,.30,count=1,life=9),7),
  sustain(motes('Glitter trail',1,gold,color_end=pink,size=(.025,.055),life=(20,36),distance=(.02,.16),rise=-.0003,radius=(0,.03)),1.5)|dict(inherit=TRAIL),
  sustain(radial_sparks('Crackle',1,hot,color_end=(255,80,20,255),distance=(.08,.26),life=(6,10),length=(.05,.12),width=.016,gravity=.001),3)|dict(inherit=TRAIL),
 ],attach='projectile',flight=.9,delivery=dict(kind='projectile'),light=(1,.6,.25),design='A tiny golden spark with a warm halo that twinkles as it goes and sheds falling glitter.')
