# SPDX-License-Identifier: MPL-2.0
"""VFX_Spark_Fizzle: the spark lands, and seems to go out. Pfft."""
from vfxkit.primitives import *

def recipe():
 return effect('Spark_Fizzle','Spark Fizzle','hit','fire',.85,[
  glow('Last glow',(255,130,40,150),.32,life=9,size_curve=[[0,1],[100,.1]]),
  smoke('Pfft',(150,140,150,200),count=3,size=(.10,.17),grow=2.1,life=(26,36),delay=4,interval=3,radius=(0,.04),speed=(.001,.003),rise=.0008),
  radial_sparks('Two last sparks',2,(255,220,150,255),color_end=(200,60,20,255),distance=(.1,.22),life=(10,16),length=(.05,.09),width=.015,delay=2,gravity=.0018),
 ],peak=.05,impact=0,light=(1,.6,.3),delivery=TARGETED,design='A shrinking glow and a small puff of smoke: a dud.')
