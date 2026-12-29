# SPDX-License-Identifier: MPL-2.0
"""VFX_Fault_Sweep: the maul arrives a second time, level, at the ribs. A blunt weapon does not cut, so there is no slash:
a flash, a pressed ring of air seen from the side, and chips that fly on. The arc is drawn by the ribbon behind the maul's head."""
from vfxkit.primitives import *

def recipe():
 pale=(255,246,222,255); brass=(255,182,76,245); moss=(120,196,110,235)
 return effect('Fault_Sweep','Fault Sweep','slash','physical',.8,[
  flash('Blow',pale,1.25,life=4),
  shock_ring('Pressed air',(255,232,190,200),0.85,life=11,delay=1,thickness=.26,rotation=[0,68,0]),
  distortion_ring('Shove',1.7,life=13,delay=0,strength=1.3),
  *spark_burst('Splinters',20,pale,(255,120,36,255),distance=(.8,2.6),life=(9,20),length=(.22,.62),delay=0,gravity=.0016),
  motes('Green flecks',9,moss,color_end=brass,size=(.05,.10),life=(18,34),distance=(.4,1.3),delay=1),
  debris('Chips',12,[[.4,2.2],[-.2,1.0],[-.7,.9]],color=(126,118,112,255),size=(.05,.13),life=(22,38),gravity=.0050,delay=0),
  smoke('Dust off him',(204,186,156,130),count=6,size=(.28,.55),grow=1.9,life=(20,36),delay=2,speed=(.010,.030),rise=.0004,radius=(.05,.3))],
  attach='impact',peak=.05,impact=1.0,light=(1,.84,.5),delivery=MELEE,design='A flash, a pressed ring of air and flying chips as a maul lands on the ribs.')
