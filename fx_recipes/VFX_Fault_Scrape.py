# SPDX-License-Identifier: MPL-2.0
"""VFX_Fault_Scrape: the head of a maul dragged over stone, one short piece of the way: sparks and a scratch. Played several times along the drag."""
from vfxkit.primitives import *

def recipe():
 pale=(255,240,206,255); brass=(255,176,70,255); ember=(255,104,28,255)
 return effect('Fault_Scrape','Fault Scrape','element','physical',.6,[
  *spark_burst('Sparks',11,pale,ember,distance=(.35,1.25),life=(7,16),length=(.14,.40),delay=0,gravity=.0024,floor=.03),
  radial_sparks('Long sparks',4,brass,color_end=ember,distance=(.6,1.5),life=(8,14),length=(.25,.5),width=.022,hemisphere=True,gravity=.0016),
  flash('Touch',brass,.34,life=3,position=[0,.06,0]),
  smoke('Grit dust',(202,186,158,140),count=3,size=(.20,.36),grow=1.9,life=(18,30),delay=1,speed=(.004,.014),rise=.0003,radius=(0,.12),position=[0,.10,0])],
  attach='ground',peak=.03,impact=.2,light=(1,.7,.35),delivery=TARGETED,design='A short burst of sparks and grit where steel drags over stone.')
